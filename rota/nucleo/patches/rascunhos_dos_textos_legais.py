import frappe
from frappe.utils import today

from rota.nucleo.doctype.texto_legal.texto_legal import RASCUNHO, do_repositorio

MUDARAM = ("privacidade", "cobranca", "certificado-a1")  # os Termos não mudaram: versão nova pediria o aceite de todos


def execute():
	"""O after_migrate só cria o texto que falta: o rascunho que mudou no repositório chega por aqui. Texto revisado,
	ou editado no Desk (que obriga a trocar a versão), fica como está."""
	for endereco in MUDARAM:
		atual = frappe.db.get_value("Texto Legal", endereco, ["versao", "revisado"], as_dict=True)
		if not atual or atual.revisado or atual.versao != "1.0, de 30/12/2026":
			continue
		doc = frappe.get_doc("Texto Legal", endereco)
		doc.update({"texto": do_repositorio(endereco), "versao": RASCUNHO, "vale_desde": today()})
		doc.save(ignore_permissions=True)
