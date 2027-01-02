"""O Emissor se chamava Fechou Nota. Os modelos de e-mail que já estão no Desk trocam de nome antes do `semear`, para
não sobrar um par de cada nem se perder o que a equipe editou."""

import frappe

ANTES, AGORA = "Fechou Nota", "Nota Fácil Caminhoneiro"
TEXTOS = ("subject", "response", "response_html")


def execute():
	for modelo in frappe.get_all("Email Template", {"name": ["like", f"{ANTES}: %"]}, ["name", *TEXTOS]):
		novo = modelo.name.replace(ANTES, AGORA, 1)
		if frappe.db.exists("Email Template", novo):  # já semeado com o nome novo: não para o migrate
			continue
		frappe.rename_doc("Email Template", modelo.name, novo, force=True, show_alert=False)
		com_o_nome = {c: modelo[c].replace(ANTES, AGORA) for c in TEXTOS if ANTES in (modelo[c] or "")}
		if com_o_nome:
			frappe.db.set_value("Email Template", novo, com_o_nome, update_modified=False)
