import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import empresa_de_teste


class Carga(Document):
	def validate(self):
		"""Origem, destino e janela da coleta saem das Paradas, para o Mural filtrar sem abrir cada Carga."""
		coletas = [p for p in self.paradas if p.tipo == "Coleta"]
		entregas = [p for p in self.paradas if p.tipo == "Entrega"]
		if not coletas or not entregas:
			frappe.throw(_("A Carga precisa de pelo menos uma coleta e uma entrega."))
		self.update({
			"municipio_origem": coletas[0].municipio, "uf_origem": coletas[0].uf,
			"municipio_destino": entregas[-1].municipio, "uf_destino": entregas[-1].uf,
			"coleta_inicio": coletas[0].janela_inicio, "coleta_fim": coletas[0].janela_fim,
		})  # fmt: skip
		self._derrubar_o_ponto_do_cep_antigo()
		if self.so_para and not empresa_de_teste.de_teste(self.empresa):
			frappe.throw(_("Só a Empresa de teste publica uma Carga para uma pessoa só."))

	def _derrubar_o_ponto_do_cep_antigo(self):
		"""O ponto foi confirmado para o CEP de antes (#94b): mudou só o CEP, a confirmação cai."""
		antes = {p.name: p for p in (self.get_doc_before_save() or frappe._dict(paradas=[])).paradas}
		for p in self.paradas:
			velha = antes.get(p.name)
			if velha and p.cep != velha.cep and (p.latitude, p.longitude) == (velha.latitude, velha.longitude):
				p.latitude = p.longitude = None
