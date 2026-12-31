import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import estadia, filas


class Estadia(Document):
	def validate(self):
		"""A equipe decide a contestada pelo formulário do Desk; o resto entra por rota.frete.estadia."""
		if self.is_new() or self.flags.do_app or not self.has_value_changed("situacao"):
			return
		if self.get_doc_before_save().situacao != estadia.CONTESTADA:
			frappe.throw(_("Aqui só se decide a Estadia contestada."))
		if self.situacao not in (estadia.VALENDO, estadia.NEGADA):
			frappe.throw(_("Escolha Valendo ou Negada."))
		if self.contestacao_da_capacidade and not (self.situacao == estadia.NEGADA and self.contestacao):
			if self.situacao == estadia.NEGADA:
				frappe.throw(_("Só a capacidade foi contestada, e a espera continua devida: escolha Valendo e diga a capacidade."))
			if (self.capacidade_decidida_kg or 0) <= 0:
				frappe.throw(_("Diga a capacidade que você conferiu no documento, em kg."))
			estadia.refazer(self)
		filas.decidir(self)

	def on_update(self):
		if not self.flags.in_insert and not self.flags.do_app and self.has_value_changed("situacao"):
			estadia.avisar_a_decisao(self)
