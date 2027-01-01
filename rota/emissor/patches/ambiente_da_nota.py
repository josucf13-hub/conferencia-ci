import frappe

from rota.nucleo import adaptadores


def execute():
	"""O ambiente passa a ficar gravado na Nota e no documento (31/12/2026). Os de antes nasceram todos no do site."""
	documento, nota = frappe.qb.DocType("Documento da Nota"), frappe.qb.DocType("Nota")
	ambiente = adaptadores.ambiente()
	frappe.qb.update(documento).set(documento.ambiente, ambiente).where(documento.ambiente.isnull()).run()
	com_documento = frappe.qb.from_(documento).select(documento.parent)
	frappe.qb.update(nota).set(nota.ambiente, ambiente).where(nota.ambiente.isnull() & nota.name.isin(com_documento)).run()
