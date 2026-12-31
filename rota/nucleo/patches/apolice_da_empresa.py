"""A apólice saiu dos campos da Empresa (#87) para o DocType Apolice (#85). O Frappe não apaga a coluna de
um campo removido, então ela ainda está lá para ser copiada."""

import frappe


def execute():
	if not frappe.db.has_column("Empresa", "apolice"):
		return
	for linha in frappe.db.sql(
		"select name, seguradora, seguradora_cnpj, apolice from `tabEmpresa` where coalesce(apolice, '') != ''",
		as_dict=True,
	):
		if frappe.db.exists("Apolice", {"empresa": linha.name}):
			continue
		campos = {c: linha[c] for c in ("seguradora", "seguradora_cnpj", "apolice")}
		try:
			frappe.get_doc({"doctype": "Apolice", "empresa": linha.name, **campos}).insert(ignore_permissions=True)
		except frappe.ValidationError as erro:  # fora dos tamanhos do MDF-e: a Empresa digita de novo; o migrate segue
			frappe.log_error(f"Apólice da Empresa {linha.name} não copiada", str(erro))  # o motivo, sem os valores
