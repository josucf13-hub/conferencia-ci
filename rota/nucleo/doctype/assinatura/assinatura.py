from frappe.model.document import Document

from rota.nucleo import adaptadores


class Assinatura(Document):
	def onload(self):
		self.set_onload("simulado", adaptadores.simulado())
