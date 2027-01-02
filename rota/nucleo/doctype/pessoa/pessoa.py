import frappe
from frappe import _
from frappe.model.document import Document

ENTRE = "Entre com o seu CPF."


def logada(*campos):
	"""A Pessoa do usuário da sessão, ou None: o nome dela ou, com `campos`, um dict com eles."""
	return frappe.db.get_value("Pessoa", {"usuario": frappe.session.user}, list(campos) or "name", as_dict=bool(campos))


def exigir_logada(*campos, mensagem=ENTRE):
	"""A Pessoa logada (dict com name e os `campos`), ou PermissionError com a `mensagem`."""
	pessoa = logada("name", *campos)
	if not pessoa:
		frappe.throw(_(mensagem), frappe.PermissionError)
	return pessoa


class Pessoa(Document):
	pass
