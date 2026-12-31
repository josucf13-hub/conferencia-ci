from frappe.model.document import Document

from rota.frete import contratacao, sem_movimento


class Ocorrencia(Document):
	def on_update(self):
		sem_movimento.ao_mudar(self)
		contratacao.guardar_os_pontos(self.frete)
