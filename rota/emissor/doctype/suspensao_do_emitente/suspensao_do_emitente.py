from frappe.model.document import Document

from rota.emissor import suspensao


class SuspensaodoEmitente(Document):
	def validate(self):
		if self.is_new():
			suspensao.preparar(self)
		else:
			suspensao.mudar(self)

	def after_insert(self):
		suspensao.aplicar(self)

	def on_update(self):
		if not self.flags.in_insert:
			suspensao.depois_de_mudar(self)
