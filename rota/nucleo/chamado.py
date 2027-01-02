"""Chamado pelo Helpdesk do ERP (spec #51, ticket #74).

O caminhoneiro abre o chamado pelo app, que manda um e-mail em nome dele ao Helpdesk do ERP; a equipe responde de
lá, direto no e-mail dele. Vão só nome, e-mail, texto e um link interno para o Emitente e a Nota: CPF e chave de
acesso saem do texto, e XML ou chave privada são recusados. Foto e PDF vão como anexos do mesmo e-mail
(anexos_do_chamado), sem cópia no app. O pedido do titular de dados (LGPD) vai pelo mesmo
canal, com o prazo no assunto.
"""

import html
import re

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, get_fullname, get_url_to_form, getdate, now_datetime

from rota.nucleo import adaptadores, anexos_do_chamado, correio, formatos, helpdesk
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.documentos import cpf_valido, so_digitos

TIPOS = ("Suporte", "Titular de dados")
# LGPD, art. 19, II: "no prazo de até 15 (quinze) dias, contado da data do requerimento do titular".
PRAZO_TITULAR_DIAS = 15
POR_HORA = 20  # envios por pessoa, com as novas tentativas
CHAVE_DE_ACESSO = re.compile(r"(?<!\d)(?:\d[ .]?){43}\d(?!\d)")
CPF = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")
XML_OU_CHAVE_PRIVADA = re.compile(r"<[?!/a-zA-Z][^>]*>|-----BEGIN ")


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=POR_HORA, seconds=60 * 60, ip_based=False, user_based=True)
def abrir(
	texto: str, tipo: str = "Suporte", emitente: str | None = None, nota: str | None = None, pedido: str | None = None,
	anexos_secret: list[str] | None = None,
):  # fmt: skip
	"""`pedido`: o id que o aparelho gerou para este envio. Tocar duas vezes não abre dois chamados.
	`anexos_secret`: fotos e PDF em base64; com "secret" no nome, o Frappe não os copia para o Error Log."""
	pessoa = _pessoa()
	if tipo not in TIPOS:
		frappe.throw(_("Tipo de chamado inválido."))
	texto = _sem_dados_sensiveis(texto)
	email = _email(pessoa)
	if not email:
		frappe.throw(_("Falta o seu e-mail: é por ele que a resposta chega."))
	if pedido and (feito := _ja_enviado(pessoa, pedido)):
		return {**feito, "email": email}
	anexos = anexos_do_chamado.conferir(anexos_secret or [])
	# Sem Emitente pedido, vai o da pessoa: o caminhoneiro não lê o Emitente pelas permissões do Frappe.
	meus = _emitentes(pessoa)
	links = []
	if emitente := emitente or next(iter(meus), None):
		links.append(_link("Emitente", emitente, emitente in meus))
	if nota:
		links.append(_link("Nota", nota, frappe.db.exists("Nota", nota) and frappe.has_permission("Nota", "read", doc=nota)))  # nosemgrep: unchecked-frappe-permission-call  # _link recusa quando dá False

	assunto = html.unescape(texto.splitlines()[0])[:80]  # texto puro: no assunto do e-mail, &amp; apareceria escrito
	prazo = None
	if tipo == "Titular de dados":
		prazo = add_days(getdate(), PRAZO_TITULAR_DIAS)
		assunto = _("LGPD, titular de dados: responder até {0}. {1}").format(formatos.data(prazo), assunto)

	nome = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa}, "nome") or get_fullname()
	paragrafos = [_("Aberto pelo app por {0}.").format(html.escape(nome)), *texto.splitlines(), *links]
	descricao = "".join(f"<p>{p}</p>" for p in paragrafos if p.strip())
	doc = frappe.get_doc(
		{"doctype": "Chamado", "pessoa": pessoa, "assunto": assunto, "tipo": tipo, "prazo": prazo, "enviado_em": now_datetime(), "id_local": pedido}
	)
	frappe.db.savepoint("chamado")
	try:
		doc.insert(ignore_permissions=True)
	except frappe.UniqueValidationError:  # os dois toques chegaram juntos: vale o primeiro
		if feito := _ja_enviado(pessoa, pedido):
			frappe.clear_last_message()
			return {**feito, "email": email}
		raise
	try:
		correio.chamado(frappe.db.get_single_value(adaptadores.CONFIG, "helpdesk_email"), assunto, descricao, nome, email, doc.name, anexos)
	except Exception:
		# Nem entrou na fila (falta a conta de envio): o Chamado não fica sem o e-mail, nem para quem trata o erro (plano).
		frappe.db.rollback(save_point="chamado")
		frappe.clear_last_message()
		frappe.log_error("Chamado: o e-mail para o Helpdesk não entrou na fila", defer_insert=True)
		frappe.throw(_("Não conseguimos receber o chamado agora. O que você escreveu e anexou continua aqui: tente de novo em alguns minutos."))
	return {"prazo": prazo, "email": email}


@frappe.whitelist(methods=["GET", "POST"])
def meus():
	# shortcut: os 20 últimos, sem paginação; pagina quando alguém tiver mais que isso.
	pessoa = _pessoa()
	chamados = frappe.get_all(
		"Chamado",
		filters={"pessoa": pessoa},
		fields=["name", "ticket", "assunto", "tipo", "prazo", "enviado_em", "creation"],
		order_by="creation desc",
		limit=20,
	)
	for c in chamados:
		c.enviado_em = c.enviado_em or c.creation  # os antigos, de antes do e-mail
		del c["creation"]
	return {"email": _email(pessoa), "chamados": chamados}


@frappe.whitelist(methods=["GET", "POST"])
def ver(ticket: str | int):  # só os antigos têm número; o Helpdesk numera o ticket; a lista o devolve como texto
	chamado = frappe.db.get_value(
		"Chamado", {"pessoa": _pessoa(), "ticket": ticket}, ["ticket", "assunto", "tipo", "prazo"], as_dict=True
	)
	if not chamado:
		frappe.throw(_("Chamado não encontrado."), frappe.PermissionError)
	return {**chamado, **helpdesk.adaptador().consultar(ticket)}


def _pessoa():
	return exigir_logada(mensagem="Entre no app para abrir um chamado.").name


def _email(pessoa):
	return frappe.db.get_value("Pessoa", pessoa, "email")


def _ja_enviado(pessoa, pedido):
	return frappe.db.get_value("Chamado", {"pessoa": pessoa, "id_local": pedido}, ["prazo"], as_dict=True, for_update=True)


def _sem_dados_sensiveis(texto):
	texto = str(texto or "").strip()
	if not texto:
		frappe.throw(_("Escreva o que aconteceu."))
	if XML_OU_CHAVE_PRIVADA.search(texto):
		frappe.throw(_("Não cole XML nem arquivo de certificado no chamado. Diga só o número da Nota."))
	texto = CHAVE_DE_ACESSO.sub(_("[chave removida]"), texto)
	texto = CPF.sub(lambda m: _("[CPF removido]") if cpf_valido(so_digitos(m.group())) else m.group(), texto)
	return html.escape(texto)


def _emitentes(pessoa):
	"""Os Emitentes da pessoa e o da Empresa em que ela está, o mais recente primeiro."""
	proprios = frappe.get_all("Emitente", {"pessoa": pessoa}, pluck="name", order_by="modified desc")
	empresas = frappe.get_all("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo"}, pluck="empresa")
	return [*proprios, *frappe.get_all("Empresa", {"name": ["in", [*empresas, ""]], "emitente": ["is", "set"]}, pluck="emitente")]


def _link(doctype, nome, pode):
	# Mesmo erro para o que não existe e o que é de outro, para não revelar o que existe.
	if not pode:
		frappe.throw(_("{0} não encontrado.").format(_(doctype)), frappe.PermissionError)
	url = html.escape(get_url_to_form(doctype, nome))
	return f'{_(doctype)}: <a href="{url}">{html.escape(nome)}</a>'
