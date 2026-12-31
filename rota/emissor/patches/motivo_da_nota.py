"""A Nota passa a guardar o código do motivo, e não só a frase. Nas que já existem, ele sai da frase que o app gravou."""

import re

import frappe

from rota.emissor import eventos
from rota.emissor.situacao import Codigo


def execute():
	for nome, motivo in frappe.get_list(
		"Nota", {"motivo_situacao": ["is", "set"], "motivo_codigo": ["is", "not set"]}, ["name", "motivo_situacao"], as_list=True
	):
		codigo, cstat = ler(motivo)
		if codigo:
			valores = {"motivo_codigo": codigo, "motivo_cstat": cstat}
			frappe.db.set_value("Nota", nome, valores, update_modified=False)


def ler(motivo):
	"""(código, cStat) da frase; (None, None) nas que são só do app."""
	if "não respondeu" in motivo and "tenta de novo sozinho" in motivo:
		return str(Codigo.SEM_RESPOSTA), None
	if achado := re.match(r"(?:(?:CT-e da entrega|MDF-e da descarga em) [^:]+: )?(e?E?\d{3,6}): ", motivo):
		return str(Codigo.REGISTRADO if achado[1] in eventos.REGISTRADO else Codigo.RECUSADO), achado[1]
	return None, None
