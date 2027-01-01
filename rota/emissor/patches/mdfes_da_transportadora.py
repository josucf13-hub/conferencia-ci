import frappe


def execute():
	"""O MDF-e da transportadora sai dos três campos da Nota para a tabela, que aceita um por UF de descarga (30/12/2026)."""
	if not frappe.db.has_column("Nota", "mdfe_transportadora_chave"):
		return
	n = frappe.qb.DocType("Nota")
	chave, pdf, xml = n.mdfe_transportadora_chave, n.mdfe_transportadora_pdf, n.mdfe_transportadora_xml
	for nota, chave_, pdf_, xml_ in frappe.qb.from_(n).select(n.name, chave, pdf, xml).where(chave.isnotnull() | pdf.isnotnull()).run():
		if not (chave_ or pdf_) or frappe.db.exists("MDF-e da Transportadora", {"parent": nota}):
			continue
		frappe.get_doc({
			"doctype": "MDF-e da Transportadora", "parent": nota, "parenttype": "Nota", "parentfield": "mdfes_da_transportadora",
			"idx": 1, "chave": chave_, "pdf": pdf_, "xml": xml_,
		}).db_insert()  # fmt: skip
