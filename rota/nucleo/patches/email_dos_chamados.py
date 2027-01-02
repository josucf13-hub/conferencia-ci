import frappe

from rota.nucleo.adaptadores import CONFIG


def execute():
	"""O padrão de um campo novo não entra na Configuração que já foi salva."""
	if not frappe.db.get_single_value(CONFIG, "helpdesk_email"):
		padrao = frappe.get_meta(CONFIG).get_field("helpdesk_email").default
		frappe.db.set_single_value(CONFIG, "helpdesk_email", padrao, update_modified=False)
