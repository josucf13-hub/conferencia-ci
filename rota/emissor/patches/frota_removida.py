"""A Nota aberta que ficou com um veículo ou um motorista já removido não abria mais. Ela larga o que saiu e pede outro."""

import frappe

from rota.emissor.doctype.nota.nota import EMITIVEL


def execute():
	for nome in frappe.get_list("Nota", {"situacao": ["in", EMITIVEL]}, pluck="name"):
		nota = frappe.get_doc("Nota", nome)
		usados = [("Veiculo", nota.veiculo), ("Motorista", nota.motorista), *(("Veiculo", r.reboque) for r in nota.reboques)]
		if removidos := [usado for doctype, usado in usados if usado and not frappe.db.exists(doctype, usado)]:
			nota.largar(*removidos)
