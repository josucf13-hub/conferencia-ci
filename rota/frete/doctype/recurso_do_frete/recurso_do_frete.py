import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import carga as cargas, contratacao, filas, recurso


class RecursodoFrete(Document):
	def validate(self):
		"""A equipe decide pelo formulário do Desk; o pedido entra por rota.frete.recurso."""
		if self.is_new() or self.flags.do_app or not self.has_value_changed("situacao"):
			return
		contratacao._travar(cargas.chave(self))  # a conta do trecho pode estar saindo agora
		if self.get_doc_before_save().situacao != recurso.ABERTA:
			frappe.throw(_("Este recurso já foi decidido."))
		recurso.conferir_a_decisao(self)
		filas.decidir(self)

	def on_update(self):
		if not self.flags.in_insert and not self.flags.do_app and self.has_value_changed("situacao"):
			recurso.aplicar_a_decisao(self)
		contratacao.guardar_os_pontos(self.frete)
