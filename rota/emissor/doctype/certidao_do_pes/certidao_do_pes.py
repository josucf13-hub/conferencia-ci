import frappe
from frappe import _
from frappe.model.document import Document


class CertidaodoPES(Document):
	def validate(self):
		if not (self.arquivo or "").lower().endswith(".pdf"):
			frappe.throw(_("Anexe a certidão em PDF."))
		if not self.is_new() and self.has_value_changed("validade"):
			self.avisada_em = None  # renovada: o aviso dos 30 dias vale de novo
