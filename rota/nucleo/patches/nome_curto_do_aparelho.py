"""O Aparelho guardava o User-Agent; fica só o nome curto, como nos registros novos."""

import frappe

from rota.nucleo.aparelho import nome_curto


def execute():
	for nome, navegador in frappe.get_all("Aparelho", {"descricao": ["like", "%/%"]}, ["name", "descricao"], as_list=True):
		frappe.db.set_value("Aparelho", nome, "descricao", nome_curto(navegador), update_modified=False)
