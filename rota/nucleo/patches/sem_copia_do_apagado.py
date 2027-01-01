import frappe

TIPOS = ("Veiculo", "Motorista", "Apolice", "Foto da DANFE")


def execute():
	"""O Frappe guardava em Deleted Document uma cópia do que a pessoa apagou (Política de privacidade: apagado é apagado)."""
	frappe.db.delete("Deleted Document", {"deleted_doctype": ["in", TIPOS]})
