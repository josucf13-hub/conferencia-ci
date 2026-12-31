import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import cancelamento, carga as cargas, filas
from rota.frete.contratacao import _travar, guardar_os_pontos
from rota.nucleo import formatos


class CancelamentodoFrete(Document):
	def validate(self):
		"""A equipe decide pelo formulário do Desk; o resto entra por rota.frete.cancelamento."""
		if self.is_new() or self.flags.do_app or not self.has_value_changed("situacao"):
			return
		_travar(cargas.chave(self))  # a mesma trava do app: quem emite pode estar resolvendo agora
		antes = self.get_doc_before_save().situacao
		if antes == cancelamento.COM_QUEM_EMITE:
			frappe.throw(_("Quem emite tem até {0} para resolver os documentos.").format(formatos.data_hora(self.limite)))
		if antes != cancelamento.ABERTA:
			frappe.throw(_("Este cancelamento já terminou."))
		if self.situacao not in (cancelamento.MANTIDO, cancelamento.DESFEITO):
			frappe.throw(_("Escolha Mantido ou Desfeito."))
		filas.decidir(self)

	def on_update(self):
		if not self.flags.in_insert and not self.flags.do_app and self.has_value_changed("situacao"):
			cancelamento.aplicar_a_decisao(self)
		guardar_os_pontos(self.frete)
