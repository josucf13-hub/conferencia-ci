"""O índice novo só entra sozinho em site novo: o JSON do DocType não mudou, e o migrate não o relê."""

from rota.nucleo.doctype.evento_de_auditoria.evento_de_auditoria import on_doctype_update


def execute():
	on_doctype_update()
