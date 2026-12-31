from frappe.model.document import Document

from rota.frete import carga as cargas, contratacao, filas, sem_movimento


class OcorrenciasemMovimento(Document):
	def validate(self):
		"""A equipe encerra pelo formulário do Desk; o caso entra e sai da fila por rota.frete.sem_movimento."""
		if self.is_new() or self.flags.do_app or not self.has_value_changed("situacao"):
			return
		contratacao._travar(cargas.chave(sem_movimento.ocorrencia_do(self)))  # uma resposta pode estar chegando agora
		sem_movimento.conferir_o_encerramento(self)
		filas.decidir(self)

	def on_update(self):
		if not self.flags.in_insert and not self.flags.do_app and self.has_value_changed("situacao"):
			sem_movimento.encerrar(self)
