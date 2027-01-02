from frappe.model.document import Document

from rota.frete import avaliacao, filas


class ContestacaodaReputacao(Document):
	def validate(self):
		"""A equipe decide pelo formulário do Desk; a contestação entra por rota.frete.avaliacao."""
		if not self.is_new() and self.has_value_changed("situacao"):
			filas.decidir(self)

	def on_update(self):
		if not self.flags.in_insert and self.has_value_changed("situacao"):
			avaliacao.avisar_a_decisao(self)
