"""Porta de entrada de toda ação do Frete: a chave "Frete ligado" e o papel ativo de quem está logado (#92).

Toda ação do app começa por `ativo()`. Todo DocType do Frete que o app lê entra em `permission_query_conditions`
(`consulta`) e em `has_permission` (`pode`) no hooks.py: assim a API genérica do Frappe também obedece à chave e ao
papel ativo, em cada registro (ADR 0004).
"""

import frappe
from frappe import _

from rota.nucleo import motorista, papel_ativo, parecer
from rota.nucleo.adaptadores import CONFIG
from rota.nucleo.doctype.pessoa.pessoa import logada

DESLIGADO = "O Frete ainda não está aberto."
NAO_E_SEU = "Isto não existe, ou não é seu."
SEM_PAPEL = "Faça primeiro o seu cadastro, na tela Documentos ou na tela Empresa."


def ligado():
	"""Em Produção, só com os três pareceres do Frete: a chave gravada direto no banco não abre nada."""
	return bool(frappe.db.get_single_value(CONFIG, "frete_ligado")) and not any(parecer.falta(f) for f in parecer.DO_FRETE)


def ativo():
	"""{"papel": Caminhoneiro, Gestor ou Operador, "caminhoneiro" ou "empresa": o dono dos registros}, ou recusa."""
	if not ligado():
		frappe.throw(_(DESLIGADO), frappe.PermissionError)
	eu = _do_usuario(frappe.session.user)
	if not eu and papel_ativo.ligado() and papel_ativo.papeis(logada() or ""):
		frappe.throw(_(papel_ativo.TROQUE), frappe.PermissionError)
	if not eu:
		frappe.throw(_(SEM_PAPEL), frappe.PermissionError)
	return eu


def ativo_ou_motorista():
	"""Como `ativo`, mas aceita também quem só dirige para outros (#112), que não tem papel: volta vazio, e quem chama
	confere que a Viagem é dele."""
	if not ligado() or not motorista.dirige():
		return ativo()
	return _do_usuario(frappe.session.user) or frappe._dict()


def achar(doctype, nome):
	"""O registro com este nome, ou None. Quem chama recusa com a mesma frase o que é de outro e o que não existe: o nome
	da Carga é em sequência, e a diferença diria quais existem."""
	return frappe.get_doc(doctype, nome) if frappe.db.exists(doctype, nome) else None


def abrir(doctype, nome):
	"""O registro que a pessoa pode ler, ou a recusa igual para o que é de outro e para o que não existe."""
	doc = achar(doctype, nome)
	if not doc or not frappe.has_permission(doctype, "read", doc):
		recusar()
	return doc


def recusar():
	frappe.throw(_(NAO_E_SEU), frappe.PermissionError)


def _do_usuario(usuario):
	pessoa = frappe.db.get_value("Pessoa", {"usuario": usuario})
	if not pessoa:
		return None
	if papel_ativo.ligado():  # vários papéis (#122); com o de Motorista ou o de Entidade, não há Carga nem Frete próprios
		eu = papel_ativo.atual(pessoa)
		return eu if eu and (eu.caminhoneiro or eu.empresa) else None
	if caminhoneiro := frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa}):
		return frappe._dict(papel="Caminhoneiro", caminhoneiro=caminhoneiro)
	return frappe.db.get_value(
		"Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo"}, ["papel", "empresa"], as_dict=True, order_by="creation asc"
	)


def quem(usuario):
	"""O papel ativo de `usuario`, sem recusar: None com o Frete desligado ou sem cadastro."""
	return (ligado() and _do_usuario(usuario)) or None


def _recorte(usuario, doctype):
	"""(campo, dono) que o papel ativo do `usuario` vê no `doctype`; None se não vê nada."""
	eu = ligado() and _do_usuario(usuario)
	campo = eu and ("caminhoneiro" if eu.caminhoneiro else "empresa")
	return (campo, eu[campo]) if campo and frappe.get_meta(doctype).has_field(campo) else None


def _da_equipe(usuario):
	return "System Manager" in frappe.get_roles(usuario)


def consulta(user=None, doctype=None):
	"""permission_query_conditions."""
	usuario = user or frappe.session.user
	if _da_equipe(usuario):
		return ""
	recorte = _recorte(usuario, doctype)
	return f"`tab{doctype}`.`{recorte[0]}` = {frappe.db.escape(recorte[1])}" if recorte else "1 = 0"


def pode(doc, ptype=None, user=None):
	"""has_permission."""
	usuario = user or frappe.session.user
	if _da_equipe(usuario):
		return True
	recorte = _recorte(usuario, doc.doctype)
	return bool(recorte) and doc.get(recorte[0]) == recorte[1]
