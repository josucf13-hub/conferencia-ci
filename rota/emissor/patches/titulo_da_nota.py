import frappe


def execute():
	"""O título da Nota no Desk (Nota.before_save) nas que já existiam."""
	frappe.db.sql(
		"""update `tabNota` set titulo = if(ifnull(origem_municipio, '') != '' and ifnull(destino_municipio, '') != '',
			concat(origem_municipio, ' a ', destino_municipio), 'Nota sem o trajeto') where ifnull(titulo, '') = ''"""
	)
