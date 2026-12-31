"""Piso mínimo do frete da ANTT (#93): piso = distância x CCD + CC, por tipo de carga e número de eixos.

Resolução ANTT 5.867/2020, art. 5º, § 1º, Tabela A (carga lotação). Os coeficientes são dado cadastrado no Desk, com
vigência e fonte (Tabela do Piso): a ANTT republica por Portaria e não há fonte que o app leia sozinho.
"""

import csv
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import getdate

from rota.nucleo import adaptadores

TABELA = "Tabela do Piso"
SEM_TABELA = "Ainda não há tabela do piso da ANTT cadastrada. A equipe da plataforma precisa cadastrar a Portaria vigente."
CENTAVO = Decimal("0.01")


def vigente(em=None):
	"""A Tabela do Piso que vale em `em` (hoje): a de maior início de vigência já começada."""
	return frappe.db.get_value(
		TABELA, {"vigencia_inicio": ["<=", getdate(em)]}, "name", order_by="vigencia_inicio desc, creation desc"
	)


def calcular(tipo_carga, eixos, km, tabela=None):
	"""{piso, tabela, ccd, cc, eixos_da_tabela}. Lê a tabela direto: ela é dado público da ANTT, e quem pergunta é o app."""
	tabela = tabela or vigente()
	if not tabela:
		frappe.throw(_(SEM_TABELA))
	linhas = frappe.db.get_values(
		"Coeficiente do Piso",
		{"parent": tabela, "parenttype": TABELA, "tipo_carga": tipo_carga},
		["eixos", "ccd", "cc"],
		as_dict=True,
	)
	if not linhas:
		frappe.throw(_("A tabela do piso não tem coeficiente para o tipo de carga {0}.").format(tipo_carga))
	# Sem a coluna dos eixos informados: a imediatamente inferior; sem inferior, a superior (Res. 5.867/2020, art. 5º, § 5º).
	abaixo = [linha for linha in linhas if linha.eixos <= eixos]
	linha = max(abaixo, key=lambda x: x.eixos) if abaixo else min(linhas, key=lambda x: x.eixos)
	piso = (Decimal(str(km)) * Decimal(str(linha.ccd)) + Decimal(str(linha.cc))).quantize(CENTAVO, ROUND_HALF_UP)
	return frappe._dict(piso=float(piso), tabela=tabela, ccd=float(linha.ccd), cc=float(linha.cc), eixos_da_tabela=linha.eixos)


def pendencias():
	"""rota_pendencias_de_producao: sem a tabela da ANTT nenhuma Carga publica, e tabela fictícia não vale em produção."""
	tabela = vigente()
	if tabela and not frappe.db.get_value(TABELA, tabela, "ficticia"):
		return []
	return [{"item": _("Tabela do Piso: cadastre a Portaria da ANTT vigente, com os valores oficiais"), "trava": adaptadores.FRETE}]


PORTARIA_22 = {
	"csv": "dados/piso_antt_portaria_suroc_22_2026_tabela_a.csv",
	"vigencia_inicio": "2026-09-30",
	"fonte": "Portaria SUROC 22/2026 (DOU 29/09/2026, Edição Extra A, p. 1 a 3), Tabela A",
}


def carregar(csv_, vigencia_inicio, fonte, ficticia=0):
	"""Cadastra uma Tabela do Piso de um CSV n,tipo_carga,eixos,ccd,cc. O seed e a equipe (bench execute) usam."""
	with open(csv_, newline="", encoding="utf-8") as arquivo:  # nosemgrep: frappe-security-file-traversal  # caminho do repositório, nunca da requisição
		linhas = [
			{"tipo_carga": r["tipo_carga"], "eixos": int(r["eixos"]), "ccd": float(r["ccd"]), "cc": float(r["cc"])}
			for r in csv.DictReader(arquivo)
		]
	return frappe.get_doc(
		{"doctype": TABELA, "vigencia_inicio": vigencia_inicio, "fonte": fonte, "ficticia": ficticia, "coeficientes": linhas}
	).insert()


def carregar_portaria_22():
	"""A Tabela A da Portaria SUROC 22/2026, em vigor desde 30/09/2026 (research/piso-antt-coeficientes.csv, #12)."""
	p = PORTARIA_22
	return carregar(Path(__file__).parent / p["csv"], p["vigencia_inicio"], p["fonte"])
