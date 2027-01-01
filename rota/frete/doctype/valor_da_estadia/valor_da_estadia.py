import frappe
from frappe import _
from frappe.model.document import Document


class ValordaEstadia(Document):
	def validate(self):
		if self.valor_tonelada_hora <= 0:
			frappe.throw(_("Informe o valor por tonelada e hora."))
		if not 0 <= self.desconto_horas <= self.carencia_horas:
			frappe.throw(_("As horas que se descontam vão de zero até as horas livres."))
