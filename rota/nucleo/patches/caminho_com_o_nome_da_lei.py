"""O caminho do Caminhoneiro deixa de levar o nome de categoria: TAC CNPJ misturava MEI e ETC (decisão de 30/12/2026)."""

import frappe

from rota.nucleo.adaptadores import CERTIFICADO_PROPRIO, CNTA


def execute():
	for antes, agora in (("TAC CNPJ", CERTIFICADO_PROPRIO), ("TAC CPF", CNTA)):
		frappe.db.set_value("Caminhoneiro", {"caminho": antes}, "caminho", agora, update_modified=False)
