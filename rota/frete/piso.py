"""Piso mínimo do frete da ANTT (#93): piso = distância x CCD + CC, por tipo de carga e número de eixos.

Resolução ANTT 5.867/2020, art. 5º, § 1º, Tabela A (carga lotação). Os coeficientes são dado cadastrado no Desk, com
vigência e fonte (Tabela do Piso): a ANTT republica por Resolução ou Portaria, e `fontes_oficiais` lê o ato todo dia.
"""

import csv
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import flt, getdate

from rota.nucleo import adaptadores

TABELA = "Tabela do Piso"
SEM_TABELA = "Ainda não há tabela do piso da ANTT cadastrada. A equipe da plataforma precisa cadastrar a tabela vigente."
CENTAVO = Decimal("0.01")
VOLTA = Decimal("0.92")  # Resolução ANTT 5.867/2020, art. 5º, § 6º


def vigente(em=None):
	"""A Tabela do Piso que vale em `em` (hoje): a de maior início de vigência já começada."""
	return frappe.db.get_value(
		TABELA, {"vigencia_inicio": ["<=", getdate(em)]}, "name", order_by="vigencia_inicio desc, creation desc"
	)


def calcular(tipo_carga, eixos, km, tabela=None, km_da_volta=0):
	"""{piso, volta, km_da_volta, tabela, ccd, cc, eixos_da_tabela}. `piso` já soma a `volta`, a parte da volta vazia obrigatória (`volta_vazia`). Lê a tabela direto: ela é dado público da ANTT, e quem pergunta é o app."""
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
	volta = (VOLTA * Decimal(str(flt(km_da_volta))) * Decimal(str(linha.ccd))).quantize(CENTAVO, ROUND_HALF_UP)
	return frappe._dict(piso=float(piso + volta), volta=float(volta), km_da_volta=flt(km_da_volta), tabela=tabela, ccd=float(linha.ccd), cc=float(linha.cc), eixos_da_tabela=linha.eixos)


def campos(calculo):
	"""O que a Carga e o Frete guardam da conta."""
	return {"piso": calculo.piso, "piso_da_volta": calculo.volta, "tabela_do_piso": calculo.tabela}


def pendencias():
	"""rota_pendencias_de_producao: sem a tabela da ANTT nenhuma Carga publica, e tabela fictícia não vale em produção."""
	tabela = vigente()
	if tabela and not frappe.db.get_value(TABELA, tabela, "ficticia"):
		return []
	return [{"item": _("Tabela do Piso: cadastre a da Resolução ou Portaria da ANTT vigente, com os valores oficiais"), "trava": adaptadores.FRETE, "quem": "a operadora", "link": "/desk/tabela-do-piso"}]


PORTARIA_22 = {
	"csv": "dados/piso_antt_portaria_suroc_22_2026_tabela_a.csv",
	"vigencia_inicio": "2026-09-30",
	"fonte": "Portaria SUROC 22/2026 (DOU 29/09/2026, Edição Extra A, p. 1 a 3), Tabela A",
}
# O ato vale "após decorridos 3 (três) dias úteis de sua publicação" (art. 2º), sem dizer a data. Pela LC 95/1998, art. 8º,
# § 1º, é 06/01/2027; sem contar 05/01 (ponto facultativo federal em Brasília), 07/01. Fica o dia 07, porque trocar cedo
# deixaria a Carga longa abaixo do piso: a equipe confere no ANTTlegis e corrige no Desk.
RESOLUCAO_6097 = {
	"csv": "dados/piso_antt_resolucao_6097_2026_tabela_a.csv",
	"vigencia_inicio": "2027-01-07",
	"fonte": "Resolução ANTT 6.097/2026 (DOU 31/12/2026, Seção 1), Tabela A",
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


def carregar_ato(ato):
	return carregar(Path(__file__).parent / ato["csv"], ato["vigencia_inicio"], ato["fonte"])


def carregar_oficiais():
	"""As tabelas da ANTT que vêm com o app, cada uma com a sua vigência. A que já está no site fica como a equipe deixou."""
	for ato in (PORTARIA_22, RESOLUCAO_6097):
		if not frappe.db.exists(TABELA, {"fonte": ato["fonte"]}):
			carregar_ato(ato)
