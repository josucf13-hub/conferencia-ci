from frappe.model.document import Document

from rota.nucleo.plano import asaas


class Assinatura(Document):
	def onload(self):
		self.set_onload("simulado", isinstance(asaas.adaptador(self), asaas.Simulado))
