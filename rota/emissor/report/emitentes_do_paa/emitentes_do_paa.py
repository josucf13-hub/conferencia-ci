"""Emitentes do caminho PAA (autônomo) com CPF, nome e situação do vínculo: o mínimo para a CNTA conferir
quem emite pelo PAA dela (#70, LGPD). Só quem tem Vínculo PAA; nenhum dado de Nota, certificado ou endereço."""

import frappe
from frappe import _

from rota.emissor import painel
from rota.nucleo import auditoria


def execute(filters=None):
	painel.exigir()
	emitente, vinculo, caminhoneiro = (frappe.qb.DocType(d) for d in ("Emitente", "Vinculo PAA", "Caminhoneiro"))
	linhas = (
		frappe.qb.from_(emitente)
		.join(vinculo).on(vinculo.name == emitente.vinculo_paa)
		.left_join(caminhoneiro).on(caminhoneiro.pessoa == emitente.pessoa)
		.select(vinculo.cpf, caminhoneiro.nome, vinculo.situacao, vinculo.serie, vinculo.ativo_em)
		.orderby(caminhoneiro.nome).run(as_dict=True)
	)  # fmt: skip
	for linha in linhas:
		linha["ativo"] = int(linha.situacao == "Ativo")
		linha["serie"] = linha.serie or None  # a SEFAZ só dá a série quando o vínculo fica ativo
	auditoria.registrar("Painel da CNTA lido", mudanca={"relatorio": "Emitentes do PAA", "linhas": len(linhas)})
	return colunas(), linhas


def colunas():
	return [
		{"fieldname": "cpf", "label": _("CPF"), "fieldtype": "Data", "width": 140},
		{"fieldname": "nome", "label": _("Nome"), "fieldtype": "Data", "width": 320},
		{"fieldname": "situacao", "label": _("Situação do vínculo"), "fieldtype": "Data", "width": 160},
		{"fieldname": "serie", "label": _("Série"), "fieldtype": "Int", "width": 80},
		{"fieldname": "ativo_em", "label": _("Ativo desde"), "fieldtype": "Datetime", "width": 190},
		{"fieldname": "ativo", "label": _("Ativo"), "fieldtype": "Check", "width": 70},
	]
