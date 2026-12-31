import frappe
from frappe import _
from frappe.model.document import Document


class Certificado(Document):
	def get_password(self, fieldname="password", raise_exception=True):
		# Nem o System Manager baixa o envelope (frappe.client.get_password): só certificado.carregar abre.
		if fieldname == "envelope":
			frappe.throw(_("O certificado A1 não sai do servidor."), frappe.PermissionError)
		return super().get_password(fieldname, raise_exception)
