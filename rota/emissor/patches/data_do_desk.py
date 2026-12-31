"""Até 26/12/2026 o menu, a Visão geral e os cartões do Desk saíram com `modified` no futuro (até 09/01/2027). No site que
os importou, o migrate pula os arquivos de agora, que têm data menor. Com a data antiga, ele importa de novo."""

import frappe


def execute():
	for doctype in ("Sidebar", "Workspace", "Number Card"):
		filtro = {"module": ["in", frappe.get_module_list("rota")]}
		frappe.db.set_value(doctype, filtro, "modified", "2000-01-01", update_modified=False)
