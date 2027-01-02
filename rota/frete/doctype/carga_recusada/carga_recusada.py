import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import carga as cargas, carga_recusada, filas
from rota.frete.contratacao import _travar


class CargaRecusada(Document):
	def validate(self):
		"""A equipe decide pelo formulário do Desk; o resto entra por rota.frete.carga_recusada."""
		if self.is_new() or self.flags.do_app or not self.has_value_changed("situacao"):
			return
		_travar(cargas.chave(self))  # a mesma trava do app: a Empresa ainda pode responder agora
		if frappe.db.get_value(self.doctype, self.name, "situacao") != carga_recusada.COM_A_PLATAFORMA:
			frappe.throw(_("Este caso não está com a plataforma. A Empresa que contratou ainda responde, ou a carga já tem destino."))
		if self.situacao != carga_recusada.COM_DESTINO or self.destino != carga_recusada.OUTRO_LUGAR:
			frappe.throw(_("Para decidir, escolha a situação Com destino e o destino Outro lugar, com o endereço."))
		filas.decidir(self)
		carga_recusada.apontar_o_lugar(self, self)

	def on_update(self):
		if not self.flags.in_insert and not self.flags.do_app and self.has_value_changed("situacao"):
			carga_recusada.avisar_a_decisao(self)
