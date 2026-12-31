"""Chamado pelo Helpdesk do ERP (spec #51, ticket #74).

O caminhoneiro abre e acompanha o chamado pelo app; a equipe atende no Helpdesk do ERP. O ticket
leva só nome, texto e um link interno para o Emitente e a Nota: CPF e chave de acesso saem do
texto, e XML ou chave privada são recusados. O pedido do titular de dados (LGPD) vai pelo mesmo
canal, com o prazo no assunto.
"""

import html
import re

import frappe
from frappe import _
from frappe.utils import add_days, get_fullname, get_url_to_form, getdate

from rota.nucleo import formatos, helpdesk
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.documentos import cpf_valido, so_digitos

TIPOS = ("Suporte", "Titular de dados")
# LGPD, art. 19, II: "no prazo de até 15 (quinze) dias, contado da data do requerimento do titular".
PRAZO_TITULAR_DIAS = 15
CHAVE_DE_ACESSO = re.compile(r"(?<!\d)(?:\d[ .]?){43}\d(?!\d)")
CPF = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")
XML_OU_CHAVE_PRIVADA = re.compile(r"<[?!/a-zA-Z][^>]*>|-----BEGIN ")


@frappe.whitelist(methods=["POST"])
def abrir(texto: str, tipo: str = "Suporte", emitente: str | None = None, nota: str | None = None):
	pessoa = _pessoa()
	if tipo not in TIPOS:
		frappe.throw(_("Tipo de chamado inválido."))
	texto = _sem_dados_sensiveis(texto)
	# Sem Emitente pedido, vai o da pessoa: o caminhoneiro não lê o Emitente pelas permissões do Frappe.
	meus = _emitentes(pessoa)
	links = []
	if emitente := emitente or next(iter(meus), None):
		links.append(_link("Emitente", emitente, emitente in meus))
	if nota:
		links.append(_link("Nota", nota, frappe.db.exists("Nota", nota) and frappe.has_permission("Nota", "read", doc=nota)))  # nosemgrep: unchecked-frappe-permission-call  # _link recusa quando dá False

	assunto = texto.splitlines()[0][:80]
	prazo = None
	if tipo == "Titular de dados":
		prazo = add_days(getdate(), PRAZO_TITULAR_DIAS)
		assunto = _("LGPD, titular de dados: responder até {0}. {1}").format(formatos.data(prazo), assunto)

	nome = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa}, "nome") or get_fullname()
	paragrafos = [_("Aberto pelo app por {0}.").format(html.escape(nome)), *texto.splitlines(), *links]
	descricao = "".join(f"<p>{p}</p>" for p in paragrafos if p.strip())
	ticket = helpdesk.adaptador().abrir(assunto, descricao)

	frappe.get_doc(
		{"doctype": "Chamado", "pessoa": pessoa, "ticket": ticket, "assunto": assunto, "tipo": tipo, "prazo": prazo}
	).insert(ignore_permissions=True)
	return {"ticket": ticket, "prazo": prazo}


@frappe.whitelist(methods=["GET", "POST"])
def meus():
	# shortcut: os 20 últimos, sem paginação; pagina quando alguém tiver mais que isso.
	chamados = frappe.get_all(
		"Chamado",
		filters={"pessoa": _pessoa()},
		fields=["ticket", "assunto", "tipo", "prazo", "creation as aberto_em"],
		order_by="creation desc",
		limit=20,
	)
	if chamados:
		situacoes = helpdesk.adaptador().situacoes([c.ticket for c in chamados])
		for c in chamados:
			c.situacao = situacoes.get(c.ticket, "Aberto")
	return chamados


@frappe.whitelist(methods=["GET", "POST"])
def ver(ticket: str | int):  # o Helpdesk numera o ticket; a lista o devolve como texto
	chamado = frappe.db.get_value(
		"Chamado", {"pessoa": _pessoa(), "ticket": ticket}, ["ticket", "assunto", "tipo", "prazo"], as_dict=True
	)
	if not chamado:
		frappe.throw(_("Chamado não encontrado."), frappe.PermissionError)
	return {**chamado, **helpdesk.adaptador().consultar(ticket)}


def _pessoa():
	return exigir_logada(mensagem="Entre no app para abrir um chamado.").name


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
