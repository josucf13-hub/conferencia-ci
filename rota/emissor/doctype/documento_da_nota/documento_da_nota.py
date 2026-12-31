import frappe

from rota.nucleo.isolamento import Isolado


class DocumentodaNota(Isolado):
	pass


def on_doctype_update():
	# Um número por emitente, tipo e série, mesmo com dois workers reservando ao mesmo tempo.
	frappe.db.add_unique("Documento da Nota", ["emitente", "tipo", "serie", "numero"], "numero_unico")
