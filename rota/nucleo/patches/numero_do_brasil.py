"""O site do Brasil que ficou com o número no padrão do Frappe (1,234.56) passa a 1.234,56 no Desk e nos relatórios. O
site novo já nasce assim (rota.nucleo.trilha.site_do_brasil); outro formato escolhido no Desk fica como está."""

import frappe


def execute():
	ler = frappe.db.get_single_value
	if ler("System Settings", "country") == "Brazil" and ler("System Settings", "number_format") in (None, "", "#,###.##"):
		frappe.db.set_single_value("System Settings", "number_format", "#.###,##")
		frappe.db.set_default("number_format", "#.###,##")
