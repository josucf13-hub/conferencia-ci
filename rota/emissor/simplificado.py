"""CT-e Simplificado: um CT-e só para várias entregas do mesmo tomador (Ajuste SINIEF 09/07, cl. 3ª-B, com a redação dos
Ajustes 17/24, 4/26 e 26/26). O app sugere quando dá, diz por que não quando não dá, e quem emite pode ficar no comum.

Mesmo CFOP, mesma tributação e mesmo benefício (§ 1º, V a VII) saem das outras condições: o app tira os três do estado de
início, do de término, de quem paga e de haver NF-e (tributos.cfop e tributos.grupo_do_icms). O imposto próprio de uma carga
o app não vê, e a tela pergunta antes de ligar.
"""

import frappe
from frappe import _

from rota.emissor import nfse
from rota.emissor.situacao import SAIU


def quem_paga(doc, g):
	"""O participante que paga o CT-e desta entrega."""
	return {"0": g.remetente, "3": g.destinatario, "4": g.tomador}.get(g.toma)


def cabe(doc):
	"""Se a Nota chega a ter a opção: mais de uma entrega, com CT-e emitido pelo app."""
	return len(doc.entregas) > 1 and not nfse.na_cidade(doc) and not doc.na_nff()


def recusas(doc):
	"""Por que esta Nota não sai no Simplificado; vazio quando todas as condições batem."""
	from rota.emissor.doctype.nota.nota import SAIU

	grupos, motivos = doc.grupos(), []
	if len({(quem_paga(doc, g) or {}).get("documento") for g in grupos}) > 1:
		motivos.append(_("quem paga o frete tem de ser o mesmo em todas as entregas"))
	if all(len({(g[papel] or {}).get("documento") for g in grupos}) == 1 for papel in ("remetente", "destinatario")):
		motivos.append(_("precisa haver mais de um remetente ou mais de um destinatário"))
	if not all(g.nfes for g in grupos):
		motivos.append(_("todas as cargas precisam de NF-e"))
	if any(g.valor_estadia for g in grupos):  # o contador ainda vai dizer como a Estadia entra no Simplificado
		motivos.append(_("não pode haver Estadia da coleta, que só sai no CT-e comum"))
	if doc.outra_coleta:  # quem criou a Nota pela referência avisa: a entrega nova ficaria fora do CT-e único
		motivos.append(_("o caminhão já tem de ter coletado em todas as cidades"))
	if any(d.tipo == "CT-e" and d.grupo and d.situacao in SAIU for d in doc.documentos):
		motivos.append(_("nenhuma entrega pode já ter saído no CT-e comum"))
	if len({g.origem["uf"] for g in grupos}) > 1:
		motivos.append(_("todas as coletas têm de ser no mesmo estado"))
	if len({g.destino["uf"] for g in grupos}) > 1:
		motivos.append(_("todas as entregas têm de terminar no mesmo estado"))
	# MOC do MDF-e: entre estados a chave do CT-e entra uma vez só no MDF-e (F28, 668), e toda cidade de descarga precisa de um
	# documento (F26, 616). Com duas cidades, uma ficaria de fora; no comum, cada chave vai na cidade dela (ADR 0010).
	entre_estados = {g.origem["uf"] for g in grupos} != {g.destino["uf"] for g in grupos}
	if entre_estados and len({g.destino["cod_mun"] for g in grupos}) > 1:
		motivos.append(_("de um estado para outro, o CT-e único só serve se tudo descarrega na mesma cidade"))
	if doc.trecho and doc.participante("Expedidor") and doc.participante("Recebedor"):
		motivos.append(_("no trecho do meio, entre dois depósitos, a SEFAZ só aceita o CT-e comum"))  # tpServ vai de 0 a 2 no leiaute
	if doc.subcontratacao:
		cidades = {}
		for g in grupos:
			cidades.setdefault(g.cte_transportadora, set()).add((g.origem["cod_mun"], g.destino["cod_mun"]))
		if any(len(c) > 1 for chave, c in cidades.items() if chave):  # MOC do CT-e, G025, rejeição 543
			motivos.append(_("a SEFAZ não aceita o mesmo CT-e da transportadora em duas cidades"))
	return motivos


def soma(gs, campo):
	return round(sum(g[campo] or 0 for g in gs), 2)


def somado(gs):
	"""As entregas de um CT-e como uma só: o que o CT-e inteiro diz. A de um CT-e comum volta como veio."""
	if len(gs) == 1:
		return gs[0]
	somas = {c: soma(gs, c) for c in ("valor_frete", "valor_pedagio", "peso", "valor_carga")}
	return frappe._dict(gs[0], grupo=None, destino=gs[-1].destino, cep_descarga=gs[-1].cep_descarga, nfes=[n for g in gs for n in g.nfes], **somas)


def itens(doc):
	"""As entregas de cada `det` do CT-e: uma por item, menos as que vão no mesmo CT-e da transportadora entre as mesmas cidades,
	que são um item só (a chave dela não pode repetir: MOC do CT-e, G025)."""
	por_item = {}
	for g in doc.grupos():
		chave = (g.cte_transportadora, g.origem["cod_mun"], g.destino["cod_mun"]) if doc.subcontratacao else g.grupo
		por_item.setdefault(chave, []).append(g)
	return list(por_item.values())


def descargas(doc, no_caminhao, chave):
	"""As cidades de descarga do MDF-e, no formato de emissao.dados_da_nota: a chave do CT-e vai em cada cidade, com as NF-e de
	lá como prestação parcial. Entre estados a cidade é uma só (`recusas`), e a parcial só entra quando parte da carga ainda vai
	ser coletada."""
	locais = {}
	for g in no_caminhao:
		locais.setdefault(g.destino["cod_mun"], {**g.destino, "ctes": [chave], "parcial": []})["parcial"] += g.nfes
	if len(locais) == 1 and len(no_caminhao) == len(doc.entregas):
		next(iter(locais.values()))["parcial"] = []
	return locais


def para_a_tela(doc):
	"""{pode, motivos} para sugerir ou explicar; None quando a Nota nem tem a opção ou um CT-e já saiu."""
	if not cabe(doc) or any(d.tipo == "CT-e" and d.situacao in SAIU for d in doc.documentos):
		return None
	motivos = recusas(doc)
	return {"pode": not motivos, "motivos": motivos}


def pendencias(doc):
	if not doc.simplificado:
		return []
	motivos = recusas(doc)
	return [_("o CT-e comum no lugar do Simplificado: {0}").format("; ".join(motivos))] if motivos else []
