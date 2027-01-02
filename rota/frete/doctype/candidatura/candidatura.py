from frappe.model.document import Document

from rota.frete.contratado import conferir_um_so


class Candidatura(Document):
	def validate(self):
		conferir_um_so(self)
