from frappe.model.document import Document

from rota.nucleo import adaptadores


class RespostadoSimulador(Document):
	@property
	def servico(self):
		"""O nome para a equipe; `integracao` é o do código, que fica gravado."""
		return adaptadores.simulador(self.integracao).nome if self.integracao in adaptadores.integracoes() else self.integracao
