"""A frase "Não pedimos dados de saúde nem a sua localização" passou a dizer que é para emitir nota: o Frete lê a posição. Troca
o texto só no site que está com um rascunho nosso e ainda não revisado; o que a equipe já editou no Desk fica."""

import frappe

from rota.nucleo.doctype.texto_legal.texto_legal import PRIVACIDADE, RASCUNHO, rascunho


def execute():
	if frappe.db.exists("Texto Legal", {"name": PRIVACIDADE, "versao": RASCUNHO, "revisado": 0}):
		frappe.get_doc("Texto Legal", PRIVACIDADE).update(rascunho(PRIVACIDADE)).save(ignore_permissions=True)
