"""Corrigir um CT-e já autorizado quando não dá mais para cancelar: o complementar, para o valor que faltou, e o substituto,
para o valor a mais, quem paga ou a carga. A carta de correção, para o resto do texto, está em eventos.py.

Sai uma Nota só com o documento (`so_estadia`, a mesma marca do complementar do frete fechado): sem MDF-e nem CIOT, com as partes
do CT-e corrigido. Ela não se edita: `preparar` de novo troca os dados enquanto não foi autorizada.

Fontes, lidas em 30/12/2026: Ajuste SINIEF 09/07, cláusulas décima sétima e décima sétima-A (desacordo de quem paga em 45 dias,
substituto em 60, um só e sem cancelamento); Ato Conjunto RFB/CGIBS 12/2026, arts. 54 a 58; MOC Online do CT-e, Regras de
Validação, G076 a G101 (substituição) e G160 a G177 (complementar).
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_months, flt, now_datetime

from rota.emissor import acoes, fila, nff, quem_pode, simplificado, suspensao
from rota.emissor.autorizadores import SemResposta
from rota.emissor.doctype.nota.nota import EDITAVEL, PONTAS, PRAZO_DO_SUBSTITUTO
from rota.emissor.situacao import AUTORIZADA, AUTORIZADO, SO_CTE
from rota.nucleo import adaptadores, auditoria, formatos

PRAZO_DO_DESACORDO = timedelta(days=45)
COMPLEMENTARES = 10  # por CT-e (regra G167)
A_MENOS, A_MAIS, QUEM_PAGA, CARGA = "valor_a_menos", "valor_a_mais", "quem_paga", "carga"
# O motivo vai no CT-e substituto, na frase que o Ajuste SINIEF 09/07 manda escrever.
MOTIVOS = {
	A_MENOS: "valor do frete informado a menor",
	A_MAIS: "valor do frete informado a maior",
	QUEM_PAGA: "tomador informado erroneamente",
	CARGA: "peso ou valor da carga informado com erro",
}
VALEM = (AUTORIZADA, "Encerrada", SO_CTE)
SEM_DESACORDO = (
	"A SEFAZ ainda não tem o desacordo de quem paga o frete. Sem ele, ela recusa o CT-e substituto. Peça o registro a quem paga "
	"e tente de novo."
)
COMBINADA = "O valor e quem paga desta Nota foram combinados no frete fechado, e não mudam por aqui. Se algo saiu errado, abra um chamado em Ajuda."
FALTA_O_MDFE = (
	"O MDF-e desta viagem ainda não saiu, e ele leva este CT-e. Se o caminhão não saiu, cancele a Nota e faça outra certa. "
	"Se o prazo de cancelar passou, emita o MDF-e primeiro e corrija depois."
)
# O que a correção repete do CT-e, na Nota e em cada parte.
DA_NOTA = ("toma", "ind_ie_toma", "subcontratacao", "trecho", "produto", "declaracao")
PARTES = {"Remetente": "remetente", "Destinatário": "destinatario"}


def quadro(doc):
	"""Para cada CT-e autorizado da Nota: até quando complementa ou substitui, por que não, e a correção que já existe."""
	if doc.situacao not in VALEM or doc.cte_complementado or (doc.tac_documento and not doc.eh_o_tac()):
		return []
	return [_do_cte(doc, g, cte) for g, cte in _ctes(doc)]


def _ctes(doc):
	grupos = {grupo: simplificado.somado(gs) for grupo, gs in doc.ctes()}
	return [(grupos[d.grupo or None], d) for d in doc.autorizados("CT-e") if (d.grupo or None) in grupos]


def _do_cte(doc, g, cte):
	feitas = [n for n in _notas(cte.chave) if n.saiu]
	complementos = [n for n in feitas if n.cte_complementado]
	ate, agora = cte.autorizado_em + PRAZO_DO_SUBSTITUTO, now_datetime()
	sem_substituto = sem_complementar = None
	if len(feitas) > len(complementos):
		sem_substituto = sem_complementar = _("Este CT-e já foi substituído. O que vale é o novo.")
	elif complementos:
		sem_substituto = _("Este CT-e já tem complementar, e a SEFAZ não aceita mais o substituto.")
	elif agora > ate:
		sem_substituto = _("Passou o prazo: o CT-e substituto sai até 60 dias depois da autorização do CT-e errado.")
	if doc.referencia:  # o valor e quem paga foram combinados fora daqui, e a Nota nova não levaria a Estadia nem o pedágio
		sem_substituto = sem_complementar = _(COMBINADA)
	if not sem_complementar and doc.simplificado:
		sem_complementar = _("O CT-e Simplificado não aceita complementar. O valor certo sai num CT-e substituto.")
	elif not sem_complementar and len(complementos) >= COMPLEMENTARES:
		sem_complementar = _("Este CT-e já tem 10 complementares, o máximo que a SEFAZ aceita.")
	elif not sem_complementar and cte.autorizado_em < add_months(agora, -12):
		sem_complementar = _("Passou o prazo: a SEFAZ aceita o complementar até 12 meses depois do CT-e.")
	espera = _falta_o_mdfe(doc)
	sem_substituto, sem_complementar = sem_substituto or espera, sem_complementar or espera
	desacordo_ate = cte.autorizado_em + PRAZO_DO_DESACORDO
	return {
		"chave": cte.chave, "numero": cte.numero, "grupo": g.grupo,
		"valor": flt(g.valor_frete) + sum(flt(n.valor_frete) for n in complementos), "peso": g.peso, "valor_carga": g.valor_carga,
		"substituto_ate": ate, "desacordo_ate": desacordo_ate, "sem_substituto": sem_substituto, "sem_complementar": sem_complementar,
		"pagadores": {codigo: p.nome for codigo, p in _pagadores(doc, g).items()},
		"em_curso": next((n.name for n in _notas(cte.chave) if n.situacao in (*EDITAVEL, "Emitindo")), None),
		"feitas": [{"nota": n.name, "tipo": "Complementar" if n.cte_complementado else "Substituto"} for n in feitas],
		"mensagem": _(
			"Olá. O CT-e número {0} saiu com erro. Para eu corrigir, registre na SEFAZ, até {1}, o evento Prestação do Serviço em "
			"Desacordo deste CT-e: {2}. Quem tem CNPJ assina com o certificado da empresa; pessoa física entra com a conta gov.br."
		).format(cte.numero, formatos.data(desacordo_ate), formatos.chave(cte.chave)),
	}  # fmt: skip


def _falta_o_mdfe(doc):
	"""Por que esperar, se ainda sai um MDF-e do app nesta viagem: ele leva a chave, o peso e o valor da Nota, e iria com o CT-e trocado."""
	if doc.mdfe_da_transportadora() or nff.fora_do_app(doc):
		return None
	if doc.situacao == AUTORIZADA and (proxima := doc.proxima_coleta()):
		return _("Falta a coleta em {0}, e o MDF-e de lá leva este CT-e. Corrija depois dela.").format(proxima["municipio"])
	return _(FALTA_O_MDFE) if doc.situacao == SO_CTE else None


def _notas(chave):
	"""As Notas que corrigem o CT-e da chave; `saiu`: com o CT-e delas autorizado."""
	nota = frappe.qb.DocType("Nota")
	notas = (
		frappe.qb.from_(nota).select(nota.name, nota.situacao, nota.valor_frete, nota.cte_complementado, nota.cte_substituido)
		.where((nota.cte_substituido == chave) | (nota.cte_complementado == chave)).orderby(nota.creation)
	).run(as_dict=True)  # fmt: skip
	for n in notas:
		n.saiu = bool(frappe.db.exists("Documento da Nota", {"parent": n.name, "tipo": "CT-e", "situacao": AUTORIZADO}))
	return notas


def _pagadores(doc, g):
	"""Para quem dá para passar o frete: outra parte do mesmo CT-e, no estado de quem pagava (Ato Conjunto 12/2026, art. 56, II)."""
	atual = simplificado.quem_paga(doc, g)
	if doc.subcontratacao or not atual:
		return {}
	partes = {c: p for c, p in (("0", g.remetente), ("3", g.destinatario)) if p and p.documento != atual.documento and p.uf == atual.uf}
	if doc.simplificado:  # um tomador só: a parte tem de ser a mesma em todas as entregas (cl. 3ª-B)
		todos = {c: {(x[papel] or {}).get("documento") for x in doc.grupos()} for c, papel in (("0", "remetente"), ("3", "destinatario"))}
		return {c: p for c, p in partes.items() if len(todos[c]) == 1}
	return partes


@frappe.whitelist(methods=["POST"])
def preparar(
	nota: str, motivo: str, chave: str | None = None, valor: float | None = None, toma: str | None = None,
	peso: float | None = None, valor_carga: float | None = None,
):  # fmt: skip
	"""Pede a Nota da correção na fila: saber do desacordo de quem paga abre o A1. Devolve o pedido, para a tela acompanhar."""
	doc = frappe.get_doc("Nota", nota)
	quem_pode.conferir("Corrigir", doc)
	suspensao.exigir_ativo(doc.emitente)  # a correção é um CT-e novo: suspenso, não sairia ao Emitir
	return fila.pedir(
		"rota.emissor.correcao.montar", nota=nota, motivo=motivo, chave=chave, valor=valor, toma=toma, peso=peso, valor_carga=valor_carga,
	)  # fmt: skip


def montar(nota, motivo, chave=None, valor=None, toma=None, peso=None, valor_carga=None):
	"""O job de `preparar`: a Nota com o CT-e complementar ou substituto, pronta para emitir; devolve o nome dela. `valor` é o
	frete certo, inteiro."""
	doc = frappe.get_doc("Nota", nota)
	quem_pode.conferir("Corrigir", doc)
	if motivo not in MOTIVOS:
		frappe.throw(_("Escolha o que saiu errado."))
	_travar(nota)  # dois toques não preparam duas correções
	ctes = [(g, d) for g, d in _ctes(doc) if not chave or d.chave == chave] if doc.situacao in VALEM and not doc.cte_complementado else []
	if len(ctes) != 1:
		frappe.throw(_("Escolha qual CT-e desta Nota corrigir.") if ctes else _("Esta Nota não tem CT-e autorizado para corrigir."))
	g, cte = ctes[0]
	situacao = _do_cte(doc, g, cte)
	if recusa := situacao["sem_complementar" if motivo == A_MENOS and not doc.simplificado else "sem_substituto"]:
		frappe.throw(recusa)
	dados = _dados(doc, g, cte, situacao, motivo, valor, toma, peso, valor_carga)
	# O valor a menor do Simplificado é substituto e sai sem ele (cl. 3ª-B, § 4º). O MOC ainda o cobra (G056): a recusa 739 explica.
	if motivo != A_MENOS:
		_exigir_desacordo(cte.chave, cte.ambiente)
		_travar(nota)  # abrir o A1 grava a auditoria e solta a trava de cima
	existente = _do_cte(doc, g, cte)["em_curso"]
	nova = frappe.get_doc("Nota", existente) if existente else frappe.new_doc("Nota")
	if nova.situacao == "Emitindo":
		frappe.throw(_(acoes.ESPERE))
	da_empresa = doc.da_frota()
	# Vazio, e não None: no None o Frappe poria o Caminhoneiro ou a Empresa de quem está logado.
	nova.update({"caminhoneiro": "" if da_empresa else doc.caminhoneiro, "empresa": doc.empresa if da_empresa else "", **dados["livres"]})
	nova.flags.correcao = dados["do_sistema"]
	nova.save()
	auditoria.registrar(
		"Correção do CT-e preparada", mudanca={"chave": cte.chave, "motivo": motivo, "nova": nova.name}, documento=doc,
	)  # fmt: skip
	return nova.name


def _travar(nota):
	"""Um pedido por vez. Quem esperou lê o que o outro gravou: a foto do banco (REPEATABLE READ) só se refaz em outra transação."""
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # nada foi gravado ainda
	frappe.db.get_value("Nota", nota, "name", for_update=True)


def _dados(doc, g, cte, situacao, motivo, valor, toma, peso, valor_carga):
	"""{"livres": os campos comuns, "do_sistema": os que só o app preenche} da correção, ou a recusa do que a SEFAZ não aceitaria."""
	livres = {c: doc.get(c) for c in DA_NOTA}
	for ponta in ("origem", "destino"):
		livres.update({f"{ponta}_{c}": v for c, v in g[ponta].items()})
	livres.update({
		"peso": g.peso, "valor_carga": g.valor_carga, "valor_frete": g.valor_frete, "cep_carga": g.cep_carga, "cep_descarga": g.cep_descarga,
		"cte_transportadora": g.cte_transportadora,
		"nfes": [{"chave": c} for c in g.nfes],
	})  # fmt: skip
	do_sistema = {
		"ambiente": cte.ambiente, "so_estadia": 1, "cte_complementado": None, "cte_substituido": cte.chave, "valor_substituido": g.valor_frete, "correcao_motivo": _(MOTIVOS[motivo]),
	}  # fmt: skip
	valor, peso, valor_carga = flt(valor, 2), flt(peso), flt(valor_carga, 2)
	if motivo == A_MENOS and doc.simplificado:
		if valor <= flt(g.valor_frete):
			frappe.throw(_("O valor certo do frete precisa ser maior que {0}, o que já está no CT-e.").format(formatos.reais(g.valor_frete)))
		livres["valor_frete"] = valor
	elif motivo == A_MENOS:
		if valor <= situacao["valor"]:
			frappe.throw(_("O valor certo do frete precisa ser maior que {0}, o que já está no CT-e.").format(formatos.reais(situacao["valor"])))
		livres["valor_frete"] = flt(valor - situacao["valor"], 2)
		do_sistema.update({"cte_complementado": cte.chave, "cte_substituido": None, "valor_substituido": 0})
	elif motivo == A_MAIS:
		if not 0 < valor < flt(g.valor_frete):
			frappe.throw(_("O valor certo do frete precisa ser menor que {0}, o que já está no CT-e.").format(formatos.reais(g.valor_frete)))
		livres["valor_frete"] = valor
	elif motivo == QUEM_PAGA:
		if toma not in _pagadores(doc, g):
			frappe.throw(_("Escolha o remetente ou o destinatário deste CT-e, no mesmo estado de quem pagava. Para outro caso, fale com o seu contador."))
		livres.update({"toma": toma, "ind_ie_toma": "1"})
	else:
		if peso <= 0 or valor_carga <= 0 or (peso, valor_carga) == (flt(g.peso), flt(g.valor_carga, 2)):
			frappe.throw(_("Informe o peso e o valor da carga certos."))
		livres.update({"peso": peso, "valor_carga": valor_carga})
	if doc.simplificado:
		return {"livres": livres | _todas_as_entregas(doc, livres, _(MOTIVOS[motivo])), "do_sistema": do_sistema}
	partes = {papel: g[campo] for papel, campo in PARTES.items()} | {papel: doc.participante(papel) for papel in PONTAS}
	if livres["toma"] == "4":
		partes["Tomador"] = doc.participante("Tomador")
	livres["participantes"] = [{**_copia(p), "papel": papel} for papel, p in partes.items() if p]
	return {"livres": livres, "do_sistema": do_sistema}


def _todas_as_entregas(doc, livres, motivo):
	"""O substituto do Simplificado repete as entregas e as NF-e (G062 e G063). Frete, peso e valor da carga seguem a proporção que
	já valia: no CT-e, só o frete vai por entrega."""
	entregas = [_copia(e) for e in doc.entregas]
	for campo in ("valor_frete", "peso", "valor_carga"):
		total, antes = flt(livres[campo], 2), sum(flt(e[campo]) for e in entregas)
		for e in entregas[:-1]:
			e[campo] = flt(total * flt(e[campo]) / antes, 2) if antes else 0
		entregas[-1][campo] = flt(total - sum(e[campo] for e in entregas[:-1]), 2)
	for e in entregas:
		e["ajuste_motivo"] = motivo  # o frete já vem dividido: a Nota não recalcula
	return {"simplificado": 1, "entregas": entregas, "participantes": [_copia(p) for p in doc.participantes]}


def _copia(linha):
	return {f.fieldname: linha.get(f.fieldname) for f in linha.meta.fields if f.fieldtype not in frappe.model.no_value_fields}


def _exigir_desacordo(chave, ambiente):
	try:
		registrado = adaptadores.adaptador("autorizador_cte", ambiente).desacordo(chave)
	except SemResposta:
		frappe.throw(_("A SEFAZ não respondeu se quem paga registrou o desacordo. Tente de novo em alguns minutos."))
	if not registrado:
		frappe.throw(_(SEM_DESACORDO))


def no_cte(doc):
	"""O que vai no XML do substituto: o CT-e trocado, se muda quem paga e a frase do Ajuste SINIEF 09/07, cl. 17ª, III, "c"."""
	if not doc.cte_substituido:
		return {}
	numero, emissao = frappe.db.get_value("Documento da Nota", {"tipo": "CT-e", "chave": doc.cte_substituido}, ["numero", "emissao"])
	return {
		"cte_substituido": doc.cte_substituido,
		"altera_tomador": doc.correcao_motivo == _(MOTIVOS[QUEM_PAGA]),
		"observacao": f"Este documento substitui o CT-e {numero} de {formatos.data(emissao)} em virtude de {doc.correcao_motivo}.",
	}
