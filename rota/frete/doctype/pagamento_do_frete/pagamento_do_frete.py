import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import estadia, pagamento


class PagamentodoFrete(Document):
	def validate(self):
		"""Quem marca é o Contratado, pelo app (rota.frete.pagamento). No Desk a equipe só desfaz o Recebi do toque errado."""
		if self.is_new() or self.flags.do_app or not self.has_value_changed("situacao"):
			return
		if (self.get_doc_before_save().situacao, self.situacao) != (pagamento.RECEBIDO, pagamento.A_PAGAR):
			frappe.throw(_("Só o Recebido volta para A pagar por aqui. O Não recebido se decide em Pagamentos contestados."))
		if not (self.correcao or "").strip() or not self.has_value_changed("correcao"):
			frappe.throw(_("Escreva o motivo da correção."))
		self.update({"informado_por": None, "marcado_em": None, "resultado": pagamento.sem_apagar_a_divida(self, None)})

	def on_update(self):
		if pagamento.e_estadia(self.parcela):
			estadia.ao_pagar(self.frete, self.parcela, self.situacao == pagamento.RECEBIDO)
		if not self.flags.do_app and self.situacao == pagamento.A_PAGAR and self.has_value_changed("situacao"):
			pagamento.avisar_a_correcao(self)
