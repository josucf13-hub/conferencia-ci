"""As duas Empresas de teste: quem são, quando existem e o selo que a tela mostra. O que elas fazem está em `empresa_automatica`.

Só com a chave `frete_empresa_automatica` no site_config e fora da Produção. Com a chave ou com uma delas no banco, o site não passa
à Produção (`pendencias`, em `rota_pendencias_de_producao`).
"""

import frappe
from frappe import _

from rota.frete import papel
from rota.nucleo import adaptadores

CHAVE = "frete_empresa_automatica"
DOCTYPE = "Carga Automatica"
PAGA, NAO_PAGA = "00TESTE1000153", "00TESTE2000106"  # fictícios, com letras e o dígito certo
EMPRESAS = {PAGA: "EMPRESA DE TESTE", NAO_PAGA: "EMPRESA DE TESTE QUE NÃO PAGA"}  # a dívida confirmada para uma só


def ligada():
	return bool(frappe.conf.get(CHAVE)) and adaptadores.ambiente() in ("Simulado", "Homologação") and papel.ligado()


def de_teste(empresa):
	return frappe.db.get_value("Empresa", empresa, "cnpj") in EMPRESAS


def selos(cargas):
	"""{Carga: o que a tela diz dela}. Sem a chave não pergunta nada ao banco."""
	if not cargas or not ligada():
		return {}
	linhas = frappe.db.get_values(DOCTYPE, {"carga": ["in", list(cargas)]}, ["carga", "situacao"], as_dict=True)
	return {
		x.carga: {
			"situacao": x.situacao,
			"longe": _("No teste, é normal o app avisar que você está longe do local."),
			"averbacao": "9" + "".join(c for c in x.carga if c.isdigit()).zfill(11),
			"equipe": _("Aqui a Empresa responde sozinha. O que depende da nossa equipe espera uma pessoa decidir."),
		}
		for x in linhas
	}  # fmt: skip


def selo(carga):
	return selos([carga]).get(carga) if carga else None


def pendencias():
	"""Trava qualquer passagem à Produção, mesmo com o Frete desligado."""
	if not (frappe.conf.get(CHAVE) or frappe.db.exists("Empresa", {"cnpj": ["in", list(EMPRESAS)]})):
		return []
	return [{
		"item": _("Empresa de teste: tire a chave {0} do site_config e use um site sem as Empresas {1} e {2}").format(CHAVE, *EMPRESAS.values()),
		"trava": adaptadores.FUNCAO, "quem": "a operadora", "link": "/desk/empresa",
	}]  # fmt: skip
