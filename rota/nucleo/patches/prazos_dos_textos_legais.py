import frappe

from rota.nucleo.doctype.texto_legal.texto_legal import RASCUNHO, do_repositorio


def execute():
	"""Horário do telefone e respostas em dias corridos, nos rascunhos que o repositório já tinha gravado. Texto revisado, ou
	editado no Desk, fica como está. Quem já aceitou os Termos tem os 30 dias de aviso, que o próprio registro conta."""
	for endereco in ("termos", "cobranca"):
		atual = frappe.db.get_value("Texto Legal", endereco, ["versao", "revisado"], as_dict=True)
		if not atual or atual.revisado or atual.versao not in ("1.0, de 30/12/2026", "1.1, de 31/12/2026"):
			continue
		doc = frappe.get_doc("Texto Legal", endereco)
		doc.update({"texto": do_repositorio(endereco), "versao": RASCUNHO})
		doc.save(ignore_permissions=True)
