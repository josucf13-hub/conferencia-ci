import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import filas, pagamento
from rota.nucleo import formatos


class ContestacaodoPagamento(Document):
	def validate(self):
		"""A equipe decide pelo formulário do Desk; o resto entra por rota.frete.pagamento."""
		if self.is_new() or self.flags.do_app or not self.has_value_changed("situacao"):
			return
		antes = self.get_doc_before_save().situacao
		if antes == pagamento.COM_A_EMPRESA:
			frappe.throw(_("O prazo da Empresa para pagar ou enviar o comprovante vai até {0}.").format(formatos.data_hora(self.responder_ate)))
		if antes == pagamento.RECEBIDO:
			frappe.throw(_("Quem recebe já marcou que recebeu. Não há o que decidir."))
		if self.situacao in (pagamento.COM_A_EMPRESA, pagamento.RECEBIDO):
			frappe.throw(_("Escolha Dívida confirmada, Pago no prazo ou Pago com atraso."))
		filas.decidir(self)

	def on_update(self):
		if not self.flags.in_insert and not self.flags.do_app and self.has_value_changed("situacao"):
			pagamento.aplicar_a_decisao(self)
