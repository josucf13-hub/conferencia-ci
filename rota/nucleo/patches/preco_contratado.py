import frappe

from rota.nucleo import adaptadores
from rota.nucleo.plano.valor import CONTRATADO


def execute():
	"""Quem já tinha assinado fica com o preço de hoje; daqui em diante a tabela nova só vale para quem assinar."""
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	precos = {contratado: config.get(campo) or 0 for campo, contratado in CONTRATADO.items()}
	frappe.db.set_value("Assinatura", {"situacao": "Assinada", "preco_veiculo": 0}, precos, update_modified=False)
