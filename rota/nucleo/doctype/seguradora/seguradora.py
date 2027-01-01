"""As seguradoras que vendem o seguro do transportador: a pessoa escolhe pelo nome e o app preenche o CNPJ.

Não é lista oficial: a Susep não deixa programas lerem a dela. A carga inicial (carga.json) é o levantamento da equipe em
ORIGEM; dali em diante a tabela é mantida no Desk.
"""

import json
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document

from rota.nucleo.documentos import cnpj_valido, so_documento

CONFERIDO_EM = "2027-01-01"
ORIGEM = (
	"Levantamento da nossa equipe: seguradora que vende o seguro do transportador (RCTR-C ou RC-DC), pelos documentos dela, "
	"e CNPJ conferido na base da Receita Federal (ativo, matriz, atividade de seguro)."
)


class Seguradora(Document):
	def before_naming(self):
		self.cnpj = so_documento(self.cnpj)  # o nome do registro é o CNPJ: sem pontos, não entra duas vezes

	def validate(self):
		if not cnpj_valido(self.cnpj):
			frappe.throw(_("CNPJ inválido: confira os números."))


def semear():
	"""As que ainda não estão na tabela; não mexe no que o Desk já mudou. Install e migrate."""
	tem = set(frappe.get_all("Seguradora", pluck="name"))
	for cnpj, dados in json.loads(Path(__file__).with_name("carga.json").read_text(encoding="utf-8")).items():
		if cnpj not in tem:
			frappe.get_doc({"doctype": "Seguradora", "cnpj": cnpj, "origem": ORIGEM, "conferido_em": CONFERIDO_EM, **dados}).insert()
