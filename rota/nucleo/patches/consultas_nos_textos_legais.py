"""Os textos contam a consulta à SEFAZ e à ANTT com o certificado, o CNPJ.ws, a foto do CRLV-e e o motorista da frota (01/01/2027)."""

import frappe

from rota.nucleo.doctype.texto_legal.texto_legal import RASCUNHO, do_repositorio


def execute():
	"""Só o rascunho que o repositório gravou: o revisado ou editado no Desk fica. Quem aceitou os Termos tem os 30 dias de aviso."""
	for endereco in ("termos", "certificado-a1", "privacidade", "tratamento-de-dados"):
		atual = frappe.db.get_value("Texto Legal", endereco, ["versao", "revisado"], as_dict=True)
		if not atual or atual.revisado or atual.versao not in ("1.0, de 30/12/2026", "1.1, de 31/12/2026", "1.2, de 01/01/2027"):
			continue
		doc = frappe.get_doc("Texto Legal", endereco)
		doc.update({"texto": do_repositorio(endereco), "versao": RASCUNHO})
		doc.save(ignore_permissions=True)
