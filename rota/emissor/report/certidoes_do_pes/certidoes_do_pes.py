"""Certidões do PES da CNTA, com os dias até vencer e a marca das que vencem em 30 dias ou já venceram (#70)."""

import frappe
from frappe import _
from frappe.utils import date_diff, today

from rota.emissor import painel


def execute(filters=None):
	painel.exigir()
	linhas = frappe.get_list("Certidao do PES", fields=["tipo", "validade"], order_by="validade asc")
	for linha in linhas:
		linha["dias"] = date_diff(linha.validade, today())
		linha["situacao"] = _("Vencida") if linha.dias < 0 else _("A vencer") if linha.dias <= painel.AVISO_DIAS else _("Vigente")
		linha["a_vencer"] = int(linha.dias <= painel.AVISO_DIAS)
	return colunas(), linhas


def colunas():
	return [
		{"fieldname": "tipo", "label": _("Tipo"), "fieldtype": "Data", "width": 260},
		{"fieldname": "validade", "label": _("Validade"), "fieldtype": "Date", "width": 110},
		{"fieldname": "dias", "label": _("Dias"), "fieldtype": "Int", "width": 70},
		{"fieldname": "situacao", "label": _("Situação"), "fieldtype": "Data", "width": 110},
		{"fieldname": "a_vencer", "label": _("A vencer ou vencida"), "fieldtype": "Int", "width": 90},
	]
