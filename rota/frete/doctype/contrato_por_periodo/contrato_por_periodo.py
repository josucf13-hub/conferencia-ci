from frappe.model.document import Document

from rota.frete.contratado import conferir_um_so


class ContratoporPeriodo(Document):
	def validate(self):
		conferir_um_so(self)
