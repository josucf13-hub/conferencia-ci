"""Documentos fiscais do caminho PAA autorizados e rejeitados por mês e UF do emitente, só contagens: sem
valor, NF-e, tomador nem chave (#70). Conta o documento (CT-e, MDF-e, NFS-e), que é o que a SVRS autoriza.

Autorizado é o que tem data de autorização (continua contado se for cancelado ou encerrado depois). Rejeitado
é o que está rejeitado agora, no mês da última mudança: o reenvio depois da correção sai da conta."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.query_builder.functions import Count

from rota.emissor import painel
from rota.nucleo.doctype.emitente.emitente import onde_paa


def execute(filters=None):
	painel.exigir()
	conta = defaultdict(lambda: {"autorizados": 0, "rejeitados": 0})
	documento, nota, emitente = (frappe.qb.DocType(d) for d in ("Documento da Nota", "Nota", "Emitente"))
	base = (
		frappe.qb.from_(documento)
		.join(nota).on((nota.name == documento.parent) & (documento.parenttype == "Nota"))
		.join(emitente).on(emitente.name == nota.emitente)
		.where(onde_paa(emitente))
	)  # fmt: skip
	for campo, coluna, onde in (
		("autorizados", documento.autorizado_em, documento.autorizado_em.isnotnull()),
		("rejeitados", documento.modified, documento.situacao == "Rejeitado"),
	):
		mes = frappe.qb.functions("DATE_FORMAT", coluna, "%Y-%m")
		for m, uf, n in base.where(onde).select(mes, emitente.uf, Count("*")).groupby(mes, emitente.uf).run():
			conta[(m, uf or _("Sem UF"))][campo] = n
	linhas = [{"mes": f"{m[5:]}/{m[:4]}", "uf": uf, **v} for (m, uf), v in sorted(conta.items())]
	return colunas(), linhas, None, grafico(linhas)


def grafico(linhas):
	meses = list(dict.fromkeys(l["mes"] for l in linhas))  # já em ordem de data
	soma = lambda campo: [sum(l[campo] for l in linhas if l["mes"] == m) for m in meses]  # noqa: E731
	return {
		"data": {
			"labels": meses,
			"datasets": [
				{"name": _("Autorizados"), "values": soma("autorizados")},
				{"name": _("Rejeitados"), "values": soma("rejeitados")},
			],
		},
		"type": "bar",
	}


def colunas():
	return [
		{"fieldname": "mes", "label": _("Mês"), "fieldtype": "Data", "width": 90},
		{"fieldname": "uf", "label": _("UF"), "fieldtype": "Data", "width": 70},
		{"fieldname": "autorizados", "label": _("Autorizados"), "fieldtype": "Int", "width": 120},
		{"fieldname": "rejeitados", "label": _("Rejeitados"), "fieldtype": "Int", "width": 120},
	]
