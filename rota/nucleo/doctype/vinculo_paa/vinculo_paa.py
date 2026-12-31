import frappe
from frappe import _
from frappe.model.document import Document


class VinculoPAA(Document):
	def get_password(self, fieldname="password", raise_exception=True):
		# Nem o System Manager baixa as chaves (frappe.client.get_password): só vinculo_paa.carregar abre.
		if fieldname == "envelope":
			frappe.throw(_("As chaves do vínculo não saem do servidor."), frappe.PermissionError)
		return super().get_password(fieldname, raise_exception)
