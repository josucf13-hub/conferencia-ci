import frappe
from frappe import _
from frappe.model.document import Document

from rota.nucleo import adaptadores


class Assinatura(Document):
	def validate(self):
		if not self.patrocinador and not (self.cnpj and self.emitente):
			frappe.throw(_("A Assinatura precisa do CNPJ e do Emitente."), frappe.MandatoryError)

	def onload(self):
		self.set_onload("simulado", adaptadores.simulado())
