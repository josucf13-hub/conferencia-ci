"""Termos de uso, política de privacidade e os outros textos legais: um registro por texto, com página pública própria
(rota/web.py) e versão. O rascunho vem de textos/*.md e só entra quando o texto ainda não existe: o do Desk nunca é trocado."""

import hashlib
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, getdate, md_to_html, now_datetime, sbool, today

from rota.nucleo import adaptadores, auditoria, formatos
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada, logada

TERMOS = "termos"
TERMO_DO_A1 = "certificado-a1"
RASCUNHO = "1.3, de 01/01/2027"
PRIVACIDADE = "privacidade"
# Só aparece com o Frete ligado, dentro de /privacidade: não tem página própria. Os prazos são os de rota/frete/test_privacidade.py.
DO_FRETE = "privacidade-do-frete"
VERSOES = {PRIVACIDADE: "1.4, de 01/01/2027", DO_FRETE: "1.2, de 01/01/2027"}  # os outros estão no RASCUNHO
TITULOS = {
	TERMOS: "Termos de uso",
	PRIVACIDADE: "Política de privacidade",
	"cobranca": "Cobrança, teste grátis, cancelamento e arrependimento",
	"certificado-a1": "Termo de guarda e uso do certificado A1",
	"tratamento-de-dados": "Contrato de tratamento de dados pessoais",
	"cookies": "Aviso de cookies",
}
TODOS = {**TITULOS, DO_FRETE: "Privacidade no Frete"}
DIAS_DE_AVISO = 30  # Termos de uso, seção 14
ACEITE = "Leia e aceite os Termos de uso antes de fazer uma Nota nova."


class TextoLegal(Document):
	def validate(self):
		antes = self.get_doc_before_save()
		if not antes:
			return
		if antes.texto != self.texto:
			if antes.versao == self.versao:
				frappe.throw(_("Você mudou o texto. Mude também a versão, para cada aceite dizer qual texto a pessoa leu."))
			if antes.revisado:
				self.revisado = 0
		if antes.versao != self.versao and antes.vale_desde == self.vale_desde:
			self.vale_desde = add_days(today(), DIAS_DE_AVISO)

	def on_update(self):
		antes = self.get_doc_before_save() or frappe._dict()
		mudanca = {
			campo: {"de": antes.get(campo), "para": self.get(campo)}
			for campo in ("titulo", "versao", "vale_desde", "revisado", "texto")
			if str(antes.get(campo) or "") != str(self.get(campo) or "")
		}
		if mudanca:  # guarda também o texto da versão anterior
			auditoria.registrar("Texto legal alterado", mudanca=mudanca, documento=self)

	def on_trash(self):
		frappe.throw(_("Os textos legais não se apagam. Publique outra versão."))

	def html(self):
		"""O texto como a pessoa lê, com quem opera o app."""
		texto = self.texto
		for nome, valor in _quem_opera().items():
			texto = texto.replace(f"{{{nome}}}", frappe.utils.escape_html(valor or _("(a preencher)")))
		return texto

	def em_revisao(self):
		return adaptadores.ambiente() != "Produção" or not self.revisado


def _quem_opera():
	o, config = frappe.get_cached_doc("Operadora do App"), frappe.get_cached_doc(adaptadores.CONFIG)
	partes = (o.logradouro, o.numero, o.complemento, o.bairro, o.municipio, o.uf, o.cep and _("CEP {0}").format(formatos.cep(o.cep)))
	return {
		"razao_social": o.razao_social,
		"cnpj": formatos.documento(o.cnpj) if o.cnpj else None,
		"endereco": ", ".join(p for p in partes if p),
		"email": o.email,
		"telefone": formatos.telefone(o.telefone) if o.telefone else None,
		"encarregado": config.dpo_nome,
		"encarregado_email": config.dpo_email,
	}


def rascunho(endereco):
	"""O texto do repositório, com a versão dele."""
	texto = (Path(__file__).parent / "textos" / f"{endereco}.md").read_text()
	return {"versao": VERSOES.get(endereco, RASCUNHO), "texto": md_to_html(texto)}


def semear():
	"""after_migrate: cria os textos que faltam, com o rascunho do repositório, sem marcar como revisado."""
	for endereco, titulo in TODOS.items():
		if not frappe.db.exists("Texto Legal", endereco):
			frappe.get_doc(
				{"doctype": "Texto Legal", "endereco": endereco, "titulo": titulo, **rascunho(endereco)}
			).insert(ignore_permissions=True)


def _frete_ligado():
	return bool(frappe.db.get_single_value(adaptadores.CONFIG, "frete_ligado"))


def parte_do_frete():
	"""O que o Frete acrescenta à política de privacidade, ou None com ele desligado."""
	return _texto(DO_FRETE) if _frete_ligado() else None


def pendencias():
	"""Hook rota_pendencias_de_producao: cada texto que falta ou que o advogado ainda não revisou."""
	prontos = set(frappe.get_all("Texto Legal", {"revisado": 1}, pluck="name"))
	if not _frete_ligado():
		prontos.add(DO_FRETE)  # não aparece a ninguém: não trava a produção do Emissor
	return [
		{"item": _("Texto legal: {0}, revisado por advogado").format(titulo), "trava": adaptadores.CERTIFICADO_PROPRIO}
		for endereco, titulo in TODOS.items()
		if endereco not in prontos
	]


def _texto(endereco):
	return frappe.get_cached_doc("Texto Legal", endereco) if frappe.db.exists("Texto Legal", endereco, cache=True) else None


def aceite_do_a1(aceito):
	"""O que o envio do certificado grava na trilha: a versão e o hash do termo que a pessoa aceitou. Sem o aceite, recusa."""
	termo = _texto(TERMO_DO_A1)
	if not termo:
		return {}
	if not sbool(aceito):
		frappe.throw(_("Antes de enviar o certificado, leia e aceite o Termo de guarda e uso do certificado A1."))
	return {"termo_do_certificado": termo.versao, "termo_do_certificado_hash": _hash(termo)}


def _hash(texto):
	return hashlib.sha256(texto.html().encode()).hexdigest()


def falta_aceitar():
	"""Os Termos que a pessoa logada ainda não aceitou, ou None. `ja_aceitou`: aceitou uma versão anterior."""
	pessoa, termos = logada("termos_versao"), _texto(TERMOS)
	if not (pessoa and termos) or pessoa.termos_versao == termos.versao:
		return None
	return {"versao": termos.versao, "ja_aceitou": bool(pessoa.termos_versao), "vale_desde": termos.vale_desde}


@frappe.whitelist(methods=["GET"])
def pendente():
	return {"falta": falta_aceitar()}


@frappe.whitelist(methods=["POST"])
def aceitar(versao: str):
	"""O aceite dos Termos de uso, com a versão que a pessoa leu, a hora e o hash do texto. A política é só ciência."""
	pessoa, termos = exigir_logada("cpf"), _texto(TERMOS)
	if not termos or versao != termos.versao:
		frappe.throw(_("Os Termos de uso mudaram agora há pouco. Abra de novo, leia e aceite."))
	aceite = {
		"termos_versao": termos.versao,
		"termos_aceitos_em": now_datetime(),
		"termos_hash": _hash(termos),
	}
	frappe.db.set_value("Pessoa", pessoa.name, aceite)
	politica = frappe.db.get_value("Texto Legal", "privacidade", "versao")
	auditoria.registrar(
		"Termos de uso aceitos", mudanca={**aceite, "politica_de_privacidade": politica}, documento=frappe.get_doc("Pessoa", pessoa.name)
	)
	return pendente()


def exigir(recusa=ACEITE):
	"""Para criar, preparar e emitir Nota e, no Frete, para o que cria obrigação. Quem aceitou a versão anterior segue até a nova valer; encerrar, cancelar e baixar
	nunca dependem disto."""
	falta = falta_aceitar()
	if falta and not (falta["ja_aceitou"] and falta["vale_desde"] and getdate(falta["vale_desde"]) > getdate()):
		frappe.throw(_(recusa), title=_("Termos de uso"))
