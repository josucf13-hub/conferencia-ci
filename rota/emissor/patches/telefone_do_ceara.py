"""O telefone da SEFAZ do Ceará mudou (www.ce.gov.br/sefaz, lido em 01/01/2027). O migrate não mexe no passo a passo já conferido."""

import frappe


def execute():
	passos = frappe.db.get_value("Passo a Passo da UF", "CE", "passos") or ""
	if "(85) 3209-2200" in passos:
		frappe.db.set_value("Passo a Passo da UF", "CE", "passos", passos.replace("(85) 3209-2200", "(85) 3108-2200"))
