from frappe.model.document import Document

from rota.frete import repassado

ENCERRADAS = ("Entregue", "Cancelada")


class Viagem(Document):
	def on_update(self):
		repassado.espelhar(self)  # a do Frete filho aparece na do pai (#114)
