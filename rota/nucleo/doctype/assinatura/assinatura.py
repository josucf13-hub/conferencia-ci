import frappe
from frappe.model.document import Document

from rota.nucleo.plano import asaas, atraso


class Assinatura(Document):
	def onload(self):
		self.set_onload("simulado", isinstance(asaas.adaptador(self), asaas.Simulado))
		self.set_onload("atrasada", self.situacao == "Assinada" and bool(atraso.atrasada(self)))


@frappe.whitelist(methods=["GET"])
def atrasadas():
	"""Para a lista do Desk: a cobrança mora na tabela filha, que a lista não lê."""
	frappe.only_for("System Manager")
	return atraso.atrasadas()
