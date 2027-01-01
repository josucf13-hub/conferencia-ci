"""Pendência 54c: os 300 MB do CSV da ANTT deixam de valer para todo upload_file; o anexo da Tabela do RNTRC passa
pelo `anexar`. Volta ao limite do Frappe o que o after_migrate antigo pôs."""

import frappe


def execute():
	if frappe.db.get_single_value("System Settings", "max_file_size") == 300:
		frappe.db.set_single_value("System Settings", "max_file_size", 0)
