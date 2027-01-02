"""Publicar Carga e o Mural (#93).

A Empresa publica uma Carga com as coletas e, depois, as entregas; o app calcula o piso da ANTT pela distância da rota de
caminhão e não deixa publicar abaixo dele. O Caminhoneiro e a Transportadora veem as Cargas no Mural. Tabela do piso
nova recalcula as Cargas abertas e pausa as que ficaram abaixo.

Toda ação começa por `papel.ativo()`. A Carga só é gravada pelo servidor, depois de conferida (`_gravar`).
"""

from itertools import combinations

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime

from rota.emissor.liberacao import UFS
from rota.frete import contratado, divisao as divisoes, empresa_de_teste, moderacao, papel, piso, ponto, prioridade, reputacao, tabela_da_estadia, trajeto, volta_vazia
from rota.nucleo import auditoria, avisos, formatos, jobs, parecer
from rota.nucleo.adaptadores import FUNCAO
from rota.nucleo.documentos import so_digitos

DOCTYPE = "Carga"
PARCIAL = "Parcialmente contratada"  # vários caminhões, e ainda falta algum (#115)
ABERTAS = ("Publicada", "Pausada", PARCIAL)
NO_MURAL = ("Publicada", PARCIAL)
POR_PERIODO = "Contrato por período"  # publicada por `periodo.publicar` (#116)
MODALIDADES = ("Candidatura", "Aceite imediato", "Convite", POR_PERIODO)
FORA_DO_MURAL = ("Convite", POR_PERIODO)
AVISO_DO_VALOR = "mais IBS e CBS, se houver"
NO_MURAL_POR_VEZ, MAIS_NO_MURAL = 50, 500  # shortcut: quem quer além de 500 usa os filtros; passar a pedir por página se isso acontecer
PRAZO_MAXIMO = 30  # dias úteis para quitar: Lei 13.703, art. 7º, § 12
PERIGOSA = "Perigosa"
MAXIMO_DE_PARADAS = 20  # é o que cabe na tela e na rota; subir se um Embarcador pedir
MAXIMO_DE_CAMINHOES = 50
RESUMO = [
	"name", "empresa", "modalidade", "municipio_origem", "uf_origem", "municipio_destino", "uf_destino", "coleta_inicio",
	"coleta_fim", "tipo_carga", "eixos", "veiculo_exigido", "produto", "peso_kg", "valor", "distancia_km", "situacao",
	"motivo_da_pausa", "piso", "piso_da_volta", *volta_vazia.CAMPOS, "caminhoes", "aceita_dividir",
]  # fmt: skip


Num = int | float | str  # o JSON da API traz número ou texto


def dividida_ligada():
	"""A chave da Carga dividida (#117) no Desk, desligada até o jurídico e o parceiro do CIOT responderem."""
	return bool(cint(frappe.get_cached_doc("Parametros do Frete").carga_dividida)) and not parecer.falta(parecer.CARGA_DIVIDIDA)


def pendencias():
	"""rota_pendencias_de_producao: a Carga dividida ligada sem o parecer (#127)."""
	ligada = cint(frappe.db.get_single_value("Parametros do Frete", "carga_dividida")) and parecer.falta(parecer.CARGA_DIVIDIDA, "Produção")
	return [{"item": parecer.o_que_falta(parecer.CARGA_DIVIDIDA), "trava": FUNCAO, "quem": "o advogado", "link": "/desk/parecer"}] if ligada else []


def aceita_dividir_o_caminhao(doc):
	"""A Empresa marcou que a Carga pode ir com a de outra, e a chave está ligada: o piso se confere na viagem inteira."""
	return bool(cint(doc.get("aceita_dividir")) and dividida_ligada())


# --- o que a Empresa faz ---


@frappe.whitelist(methods=["POST"])
def sugerir_ponto(cep: str):
	"""O ponto do CEP, com o tamanho da área dele, e os locais que a Empresa já confirmou nesse CEP."""
	eu = papel.ativo()  # a Empresa, na Carga; o Caminhoneiro, no Frete externo (#107)
	cep = so_digitos(cep)
	sugerido = ponto.do_cep(cep)
	return {
		"sugerido": sugerido and {**sugerido, "area": ponto.tamanho(sugerido.raio_m)},
		"guardados": _locais_guardados(eu.empresa, cep),
	}


@frappe.whitelist(methods=["POST"])
def marcar_ponto(cep: str, latitude: Num | None = None, longitude: Num | None = None, colado: str | None = None):
	"""Confere o ponto de onde a pessoa está ou o que ela colou do mapa. Longe do CEP só avisa; nada é gravado."""
	papel.ativo()
	latitude, longitude = ponto.conferir(*(ponto.ler(colado) if colado else (latitude, longitude)))
	return {"latitude": latitude, "longitude": longitude, "aviso": ponto.longe(so_digitos(cep), latitude, longitude)}


@frappe.whitelist(methods=["POST"])
def calcular_piso(
	paradas: list | str, tipo_carga: str, eixos: Num, divisao: list | str | None = None, valor: Num | None = None,
	volta_vazia: str | None = None, volta_contratada: Num | None = None, volta_cep: str | None = None,
):  # fmt: skip
	"""O piso desta rota, para a Empresa ver antes de publicar. Com várias coletas ou entregas, também como o `valor` se divide
	entre elas; sem o valor, como o piso se divide."""
	_publicador()
	paradas = _paradas(paradas)
	tipo_carga, eixos = _tipo_e_eixos(tipo_carga, eixos)
	calculo = _piso_da_rota(paradas, tipo_carga, eixos, _volta(paradas, tipo_carga, eixos, volta_vazia, volta_contratada, volta_cep, exigir=False))
	linhas = divisoes.dividir(flt(valor) or calculo["piso"], divisoes.montar(paradas, divisao, eixos))
	return {**calculo, "estadia": tabela_da_estadia.combinada(0), "divisao": linhas, "pode_dividir": dividida_ligada()}


@frappe.whitelist(methods=["POST"])
def publicar(
	paradas: list | str, tipo_carga: str, eixos: Num, veiculo_exigido: str, produto: str, ncm: str, peso_kg: Num,
	valor: Num, quem_paga: str, forma_de_pagamento: str, prazo_dias_uteis: Num, modalidade: str = "Candidatura",
	adiantamento: Num | None = None, seguro_proprio: Num = 0, seguro_apolice: str | None = None,
	prioridade_entidade: str | None = None, prioridade_horas: Num | None = None, estadia_tonelada_hora: Num | None = None,
	transbordo: str | None = None, devolucao: str | None = None, divisao: list | str | None = None, caminhoes: Num = 1, aceita_dividir: Num = 0,
	volta_vazia: str | None = None, volta_contratada: Num | None = None, volta_cep: str | None = None, id_local: str | None = None,
):  # fmt: skip
	"""Publica a Carga no Mural, se o valor chegar ao piso. Com a rota longe do piso, diz o valor certo. `transbordo`: a
	Ocorrência que parou outro Frete da Empresa; esta Carga é o restante da dele, e aquela Viagem termina no caminho (#110).
	`devolucao`: a Ocorrência da carga recusada na entrega; esta Carga a leva de volta, e a primeira oferta é de quem trouxe (#111).
	`divisao`: o peso que vai de cada coleta para cada entrega, com o ajuste do valor e o motivo, se houver. `caminhoes`: quantos
	Fretes esta Carga pede, um por veículo; o peso, o valor e as Paradas são os de cada caminhão (#115). `aceita_dividir`: o
	caminhão pode levar também a carga de outra Empresa, e o valor pode ficar abaixo do piso desta rota sozinha (#117).
	`volta_vazia`, `volta_contratada` e `volta_cep`: a volta vazia que a ANTT manda pagar (`volta_vazia.da_carga`).
	`id_local`: o código do envio. Repetido, porque a resposta se perdeu, devolve a Carga que já nasceu."""
	eu = _publicador()
	if repetida := ja_publicada(id_local, eu):
		return _visao(repetida, eu)
	moderacao.exigir_quem_age(eu.empresa)
	if modalidade == "Aceite imediato":
		_exigir_preenchidos(prazo_dias_uteis, adiantamento)
	paradas = _paradas(paradas)
	tipo_carga, eixos = _tipo_e_eixos(tipo_carga, eixos)
	linhas = divisoes.montar(paradas, divisao, eixos)
	campos = _campos(
		veiculo_exigido=veiculo_exigido, produto=produto, ncm=ncm, peso_kg=_peso(peso_kg, linhas), valor=valor, quem_paga=quem_paga,
		forma_de_pagamento=forma_de_pagamento, prazo_dias_uteis=prazo_dias_uteis, modalidade=modalidade,
		adiantamento=adiantamento, seguro_proprio=seguro_proprio, seguro_apolice=seguro_apolice,
		estadia_tonelada_hora=estadia_tonelada_hora,
	)  # fmt: skip
	janela = prioridade.janela(prioridade_entidade, prioridade_horas, campos["modalidade"], paradas[0]["janela_inicio"])
	volta = _volta(paradas, tipo_carga, eixos, volta_vazia, volta_contratada, volta_cep)
	calculo = _piso_da_rota(paradas, tipo_carga, eixos, volta)
	if cint(aceita_dividir) and (volta["km_da_volta"] or transbordo or devolucao or campos["modalidade"] == POR_PERIODO or not dividida_ligada()):
		frappe.throw(_("A Carga dividida ainda não está liberada.") if not dividida_ligada() else _("Esta Carga não pode ir com a de outra Empresa."))
	if not cint(aceita_dividir):
		_exigir_o_piso(campos["valor"], calculo["piso"], calculo["conta"])
	doc = frappe.get_doc({
		"doctype": DOCTYPE, "empresa": eu.empresa, "situacao": "Publicada", "publicada_em": now_datetime(),
		"publicado_por": frappe.db.get_value("Pessoa", {"usuario": frappe.session.user}),
		"tipo_carga": tipo_carga, "eixos": eixos, "paradas": paradas, "distancia_km": calculo["distancia_km"],
		"distancia_fonte": calculo["distancia_fonte"], "piso": calculo["piso"], "piso_da_volta": calculo["piso_da_volta"], "tabela_do_piso": calculo["tabela"], **volta, **campos, **janela,
		"id_local": id_local or None,
		"divisao": divisoes.dividir(campos["valor"], linhas), "caminhoes": _caminhoes(caminhoes, transbordo or devolucao), "aceita_dividir": cint(aceita_dividir),
	})  # fmt: skip
	if transbordo or devolucao:
		from rota.frete import ocorrencia  # ocorrencia importa este módulo

		ocorrencia.transbordar(transbordo, doc) if transbordo else ocorrencia.devolver(devolucao, doc)
	else:
		_gravar(doc)
		auditoria.registrar("Carga publicada", {"valor": doc.valor, "piso": doc.piso}, documento=doc)
	return _visao(doc, eu)


@frappe.whitelist(methods=["POST"])
def mudar_valor(carga: str, valor: Num, divisao: list | str | None = None):
	"""Valor novo de uma Carga publicada ou pausada, com a mesma regra do piso. Pausada pelo piso volta ao Mural. `divisao` são os
	ajustes entre as entregas, com o motivo (#115); sem ela, os de antes ficam. Os Fretes já fechados não mudam."""
	eu = _publicador()
	moderacao.exigir_quem_age(eu.empresa)
	doc = _da_empresa(carga, eu)
	if moderacao.retirada(carga):
		frappe.throw(_("Este anúncio foi retirado do Mural pela plataforma. {0}").format(_(moderacao.CONTESTAR)))
	if doc.situacao not in ABERTAS:
		frappe.throw(_("Só dá para mudar o valor de uma Carga publicada ou pausada."))
	if doc.contrato:
		frappe.throw(_("O valor desta Carga é o do contrato por período. Ele é refeito quando o Frete fecha e no dia do CIOT."))
	if get_datetime(doc.coleta_fim) <= now_datetime():
		frappe.throw(_("A janela da coleta já passou. Publique a Carga de novo."))
	valor = _valor(valor, doc.adiantamento)
	calculo = piso.calcular(doc.tipo_carga, doc.eixos, doc.distancia_km, km_da_volta=doc.km_da_volta)
	if not aceita_dividir_o_caminhao(doc):
		_exigir_o_piso(valor, calculo.piso, _conta(doc.distancia_km, calculo))
	if divisao is not None:
		divisoes.ajustar(doc, divisao)
	divisoes.dividir(valor, doc.divisao)
	doc.update({"valor": valor, **piso.campos(calculo), "situacao": aberta(doc.name), "motivo_da_pausa": None})
	_gravar(doc)
	auditoria.registrar("Valor da Carga mudou", {"valor": valor, "piso": calculo.piso}, documento=doc)
	return _visao(doc, eu)


@frappe.whitelist()
def minhas():
	"""As Cargas da Empresa, em qualquer situação."""
	eu = _publicador()
	cargas = frappe.get_list(DOCTYPE, filters={"empresa": eu.empresa}, fields=RESUMO, order_by="creation desc")
	return _resumos(cargas)


# --- o que todo mundo vê ---


@frappe.whitelist()
def mural(uf_origem: str | None = None, uf_destino: str | None = None, tipo_carga: str | None = None, eixos: Num | None = None, valor_minimo: Num | None = None, limite: Num | None = None):
	"""As primeiras Cargas abertas a Candidatura ou Aceite imediato, de todas as Empresas. Convite e Contrato por período não aparecem."""
	papel.ativo()
	filtros = {"situacao": ["in", NO_MURAL], "modalidade": ["not in", FORA_DO_MURAL], "coleta_fim": [">", now_datetime()]}
	if bloqueadas := moderacao.empresas_bloqueadas():
		filtros["empresa"] = ["not in", bloqueadas]
	for campo, valor in (("uf_origem", uf_origem), ("uf_destino", uf_destino), ("tipo_carga", tipo_carga)):
		if valor:
			filtros[campo] = valor
	if cint(eixos):
		filtros["eixos"] = cint(eixos)
	if flt(valor_minimo):
		filtros["valor"] = [">=", flt(valor_minimo)]
	quantas = cint(limite) if cint(limite) > 0 else NO_MURAL_POR_VEZ
	return _resumos(frappe.get_list(DOCTYPE, filters=filtros, fields=RESUMO, order_by="coleta_inicio asc, creation asc, name asc", limit=min(quantas, MAIS_NO_MURAL)))


@frappe.whitelist()
def ler(carga: str):
	"""O detalhe da Carga: paradas, valor, piso, modalidade e a Empresa."""
	eu = papel.ativo()
	return _visao(papel.abrir(DOCTYPE, carga), eu)


# --- ganchos (hooks.py) ---


def consulta(user=None, doctype=None):
	"""permission_query_conditions: a Empresa vê as suas; os demais, o Mural e as dos Fretes deles (#95)."""
	usuario = user or frappe.session.user
	if papel._da_equipe(usuario):
		return ""
	eu = papel.quem(usuario)
	if not eu:
		return "1 = 0"
	mural_ = f"(`tabCarga`.`situacao` in ('Publicada', 'Parcialmente contratada') and `tabCarga`.`modalidade` not in ('Convite', 'Contrato por período') and {prioridade.condicao(eu)} and ifnull(`tabCarga`.`so_para`, '') in ('', {frappe.db.escape(_dono(eu))}))"
	if eu.empresa:  # o repasse é só para o TAC, e o Embarcador veria nele quanto a Transportadora paga (#114)
		mural_ += " and ifnull(`tabCarga`.`carga_pai`, '') = ''"
	lado, dono = ("caminhoneiro", eu.caminhoneiro) if eu.caminhoneiro else ("transportadora", eu.empresa)
	do_frete = f"`tabCarga`.`name` in (select `carga` from `tabFrete` where `{lado}` = {frappe.db.escape(dono)} and `situacao` != 'Cancelado')"
	minha = f"`tabCarga`.`empresa` = {frappe.db.escape(eu.empresa)} or " if eu.empresa else ""
	do_contrato = f"`tabCarga`.`contrato` in (select `name` from `tabContrato por Periodo` where `{lado}` = {frappe.db.escape(dono)})"  # para ver a agenda (#116)
	return f"({minha}{mural_} or {do_frete} or {do_contrato})"


def pode(doc, ptype=None, user=None):
	"""has_permission."""
	usuario = user or frappe.session.user
	if papel._da_equipe(usuario):
		return True
	eu = papel.quem(usuario)
	if not eu:
		return False
	if eu.empresa and doc.empresa == eu.empresa:
		return True
	if ptype not in (None, "read"):
		return False
	if doc.situacao in NO_MURAL and doc.modalidade not in FORA_DO_MURAL and prioridade.aberta_para(doc, eu) and e_para(doc, eu) and not (eu.empresa and doc.carga_pai):
		return True
	if doc.flags.externo:
		return doc.flags.externo == eu.caminhoneiro
	lado = {"caminhoneiro": eu.caminhoneiro} if eu.caminhoneiro else {"transportadora": eu.empresa}
	if doc.contrato and frappe.db.exists("Contrato por Periodo", {"name": doc.contrato, **lado}):
		return True
	return bool(frappe.db.exists("Frete", {"carga": doc.name, "situacao": ["!=", "Cancelado"], **lado}))


def _dono(x):
	return x.caminhoneiro or x.get("empresa") or x.get("transportadora")


def e_para(doc, x):
	"""A Carga da Empresa de teste é de uma pessoa só; as outras são de todos. `x`: o papel ativo ou o Contratado."""
	return not doc.so_para or doc.so_para == _dono(x)


def consulta_das_paradas(user=None, doctype=None):
	"""permission_query_conditions da Parada da Carga: as de quem pode ler a Carga, também pela API genérica."""
	condicao = consulta(user)
	return f"`tabParada da Carga`.`parent` in (select `name` from `tabCarga` where {condicao})" if condicao else ""


def vencer():
	"""Job de hora em hora: a Carga aberta cuja janela de coleta passou fica Vencida e sai do Mural."""
	nomes = frappe.get_list(DOCTYPE, filters={"situacao": ["in", ABERTAS], "coleta_fim": ["<", now_datetime()]}, pluck="name")
	jobs.um_a_um("Carga não vencida", nomes, _vencer)


def _vencer(nome):
	doc = frappe.get_doc(DOCTYPE, nome)
	doc.update({"situacao": "Vencida", "motivo_da_pausa": None})
	_gravar(doc)


def retirar_do_mural(nome, motivo):
	"""Denúncia aceita pela equipe (#98): a Carga aberta fica Pausada, e a Empresa não a devolve ao Mural."""
	doc = frappe.get_doc(DOCTYPE, nome)
	if doc.situacao in ABERTAS:
		_retirar(doc, motivo)
		_gravar(doc)


def devolver_ao_mural(nome):
	"""A equipe reviu a denúncia. Se o piso subiu enquanto isso, a Carga segue Pausada pelo piso."""
	doc = frappe.get_doc(DOCTYPE, nome)
	if doc.situacao == "Pausada":
		abaixo = flt(doc.valor, 2) < flt(doc.piso, 2) and not aceita_dividir_o_caminhao(doc)
		doc.update({"situacao": "Pausada" if abaixo else aberta(nome), "motivo_da_pausa": _texto_da_pausa(doc) if abaixo else None})
		_gravar(doc)


def recalcular_pisos():
	"""Tabela do Piso nova (ou que passou a valer): refaz o piso das Cargas abertas, pausa as que ficaram abaixo e avisa."""
	if not papel.ligado():
		return
	jobs.um_a_um("Piso da Carga não refeito", frappe.get_list(DOCTYPE, filters={"situacao": ["in", ABERTAS]}, pluck="name"), _recalcular)


def _recalcular(nome):
	doc = frappe.get_doc(DOCTYPE, nome)
	mudou, pausou = _refazer_o_piso(doc)
	if mudou:
		_gravar(doc)
	if pausou:
		_registrar_a_pausa(doc)
		_avisar(doc)


def reabrir(nome):
	"""O Frete caiu antes da coleta (#97): a Carga volta à modalidade de onde veio, pausada se ficou abaixo do piso.
	Devolve (Carga, pausou); quem chama avisa depois de gravar."""
	doc = frappe.get_doc(DOCTYPE, nome)
	if doc.carga_pai:  # o repasse acabou: a Viagem da Transportadora volta para "A atribuir", e ela decide de novo (#114)
		doc.situacao = "Cancelada"
		_gravar(doc)
		return doc, False
	if doc.situacao in ("Contratada", PARCIAL):  # com vários caminhões, a pausada e a vencida ficam como estão
		doc.situacao = aberta(nome)
	_mudou, pausou = _refazer_o_piso(doc)
	if moderacao.retirada(nome):  # denúncia aceita com o Frete fechado (#98): não volta ao Mural
		pausou = False
		_retirar(doc, frappe.db.get_value(moderacao.DENUNCIA, {"carga": nome, "situacao": "Procedente"}, "resposta"))
	_gravar(doc)
	if pausou:
		_registrar_a_pausa(doc)
	if doc.devolucao_de:
		from rota.frete import carga_recusada  # importa este módulo

		carga_recusada.ao_reabrir(nome)
	return doc, pausou


# --- por dentro ---


def _gravar(doc):
	if doc.flags.externo:
		raise ValueError("O Frete externo não tem Carga para gravar")
	# Exceção listada em ci/regras.py: a Empresa só lê a Carga; quem grava é o servidor, depois de conferir o piso.
	doc.save(ignore_permissions=True)


def fechados(nome):
	"""Quantos caminhões já fecharam esta Carga."""
	return frappe.db.count("Frete", {"carga": nome, "contratado_em": ["is", "set"], "situacao": ["!=", "Cancelado"]})


def aberta(nome):
	"""A situação da Carga que ainda espera caminhão."""
	return PARCIAL if fechados(nome) else "Publicada"


def _retirar(doc, motivo):
	doc.update({"situacao": "Pausada", "motivo_da_pausa": _("Retirada do Mural pela plataforma. {0}").format(motivo)})


def _refazer_o_piso(doc):
	"""O piso de agora na Carga aberta, sem gravar. Devolve (mudou, pausou)."""
	try:
		calculo = piso.calcular(doc.tipo_carga, doc.eixos, doc.distancia_km, km_da_volta=doc.km_da_volta)
	except frappe.ValidationError:
		frappe.clear_last_message()  # a tabela nova não cobre este tipo: fica com o piso de antes
		return False, False
	if (calculo.tabela, calculo.piso) == (doc.tabela_do_piso, flt(doc.piso, 2)):
		return False, False
	pelo_piso = doc.situacao == "Pausada" and doc.motivo_da_pausa == _texto_da_pausa(doc)
	doc.update(piso.campos(calculo))
	if doc.contrato:  # vale o maior entre o combinado e o piso: não pausa (#116)
		doc.valor = max(flt(doc.valor, 2), calculo.piso)
		divisoes.dividir(doc.valor, doc.divisao)
	pausou = doc.situacao in NO_MURAL and flt(doc.valor, 2) < calculo.piso and not aceita_dividir_o_caminhao(doc)
	if pausou:
		doc.situacao = "Pausada"
	if pausou or pelo_piso:  # a que já estava pausada pelo piso passa a dizer o valor de agora
		doc.motivo_da_pausa = _texto_da_pausa(doc)
	return True, pausou


def _registrar_a_pausa(doc):
	auditoria.registrar("Carga pausada pelo piso", {"valor": doc.valor, "piso": doc.piso}, documento=doc)


def ja_publicada(id_local, eu):
	"""A Carga desta Empresa que já nasceu deste envio, ou None."""
	nome = id_local and frappe.db.get_value(DOCTYPE, {"empresa": eu.empresa, "id_local": id_local})
	return frappe.get_doc(DOCTYPE, nome) if nome else None


def _publicador():
	eu = papel.ativo()
	if not eu.empresa:
		frappe.throw(_("Só uma Empresa publica Carga."), frappe.PermissionError)
	return eu


def chave(x):
	"""O nome que identifica e trava a Carga do Frete, da Viagem ou de um registro deles. O Frete externo (#107) não tem
	Carga: é o nome do próprio Frete."""
	return x.carga or x.get("frete") or x.name


def do_frete(chave):
	"""A Carga desta `chave`, ou o Frete externo com a mesma forma, só em memória. Quem chama já conferiu a permissão."""
	if frappe.db.exists(DOCTYPE, chave):
		return frappe.get_doc(DOCTYPE, chave)
	return do_externo(frappe.get_doc("Frete", chave))


def do_externo(f):
	coleta, entrega = f.paradas[0], f.paradas[-1]
	doc = frappe.get_doc({
		"doctype": DOCTYPE, "name": f.name, "eixos": f.eixos, "situacao": "Contratada", "municipio_origem": coleta.municipio, "uf_origem": coleta.uf,
		"municipio_destino": entrega.municipio, "uf_destino": entrega.uf, "coleta_inicio": coleta.janela_inicio, "coleta_fim": coleta.janela_fim,
		**{k: f.get(k) for k in ("tipo_carga", "produto", "ncm", "peso_kg", "valor", "distancia_km", "quem_paga", "forma_de_pagamento", "prazo_dias_uteis")},
	})  # fmt: skip
	doc.paradas, doc.divisao = f.paradas, f.divisao
	doc.flags.externo = f.caminhoneiro
	return doc


def _da_empresa(carga, eu):
	doc = papel.achar(DOCTYPE, carga)
	if not doc or doc.empresa != eu.empresa:
		frappe.throw(_("Esta Carga é de outra Empresa."), frappe.PermissionError)
	return doc


def _tipo_e_eixos(tipo_carga, eixos):
	if tipo_carga not in frappe.get_meta(DOCTYPE).get_field("tipo_carga").options.split("\n"):
		frappe.throw(_("Escolha o tipo de carga."))
	if tipo_carga.startswith(PERIGOSA):
		frappe.throw(
			_("Carga perigosa ainda não é atendida pelo app. Por enquanto o Frete leva só carga que não é perigosa. Esta Carga não foi publicada.")
		)
	eixos = cint(eixos)
	if not 2 <= eixos <= 9:
		frappe.throw(_("Informe de 2 a 9 eixos."))
	return tipo_carga, eixos


def _volta(paradas, tipo_carga, eixos, resposta, contratada, cep, exigir=True):
	return volta_vazia.da_carga(paradas, tipo_carga, eixos, resposta, contratada, cep, exigir)


def _piso_da_rota(paradas, tipo_carga, eixos, volta):
	km, fonte = trajeto.distancia(paradas, eixos)
	calculo = piso.calcular(tipo_carga, eixos, km, km_da_volta=volta["km_da_volta"])
	dados = frappe.db.get_value(piso.TABELA, calculo.tabela, ["fonte", "vigencia_inicio"], as_dict=True)
	return {
		"distancia_km": km, "distancia_fonte": fonte, "piso": calculo.piso, "tabela": calculo.tabela, "fonte": dados.fonte,
		"piso_da_volta": calculo.volta, "km_da_volta": volta["km_da_volta"], "destino_da_volta": volta["destino_da_volta"],
		"distancia_de_teste": trajeto.de_teste(fonte), "vigencia_inicio": dados.vigencia_inicio, "conta": _conta(km, calculo),
	}  # fmt: skip


def _conta(km, calculo):
	por_km = f"{calculo.ccd:.4f}".replace(".", ",")
	ida = _("{0} km x R$ {1} por km + {2}").format(formatos.numero(km), por_km, formatos.reais(calculo.cc))
	if not calculo.volta:
		return ida
	return _("ida: {0}; volta vazia: {1} km x 92% de R$ {2} por km").format(ida, formatos.numero(calculo.km_da_volta), por_km)


def _exigir_o_piso(valor, piso_, conta):
	if flt(valor, 2) < piso_:
		frappe.throw(
			_("O valor de {0} está abaixo do piso mínimo da ANTT para esta Carga: {1} ({2}). Informe pelo menos {1}.").format(
				formatos.reais(valor), formatos.reais(piso_), conta
			)
		)


def _paradas(paradas):
	paradas = frappe.parse_json(paradas) if isinstance(paradas, str) else paradas
	tipos = [p.get("tipo") for p in paradas or []]
	if tipos != sorted(tipos, key=str) or set(tipos) != {"Coleta", "Entrega"}:  # todas as coletas vêm antes da primeira entrega
		frappe.throw(_("Informe pelo menos uma coleta e, depois, uma entrega. Todas as coletas vêm antes da primeira entrega."))
	if len(paradas) > MAXIMO_DE_PARADAS:
		frappe.throw(_("Uma Carga leva até {0} Paradas.").format(MAXIMO_DE_PARADAS))
	limpas = []
	for ordem, p in enumerate(paradas, 1):
		nome = p["tipo"].lower()
		if tipos.count(p["tipo"]) > 1:
			nome += f" {ordem if p['tipo'] == 'Coleta' else ordem - tipos.count('Coleta')}"
		cep = so_digitos(p.get("cep"))
		if len(cep) != 8:
			frappe.throw(_("CEP da {0} inválido. São 8 números.").format(nome))
		if (p.get("uf") or "").upper() not in UFS:
			frappe.throw(_("Escolha a UF da {0}.").format(nome))
		if not (p.get("municipio") or "").strip() or not (p.get("endereco") or "").strip():
			frappe.throw(_("Informe o município e o endereço da {0}.").format(nome))
		if p.get("latitude") in (None, "") or not p.get("longitude"):  # latitude 0 existe: é o equador, em Macapá
			frappe.throw(_("Confirme o local exato da {0} no mapa antes de continuar.").format(nome))
		latitude, longitude = ponto.conferir(p["latitude"], p["longitude"])
		inicio, fim = _janela(p, nome)
		limpas.append({
			"ordem": ordem, "tipo": p["tipo"], "cep": cep, "uf": p["uf"].upper(), "municipio": p["municipio"].strip(),
			"cod_mun": ponto.cod_mun(cep, p["municipio"], p["uf"].upper()),
			"endereco": p["endereco"].strip(), "latitude": latitude, "longitude": longitude, "janela_inicio": inicio, "janela_fim": fim, "tem_internet": cint(p.get("tem_internet")),
		})  # fmt: skip
	# Na Nota com várias entregas o município não se corrige mais: o caminhão carregado ficaria sem documento.
	if perdida := next((p for p in limpas if not p["cod_mun"]), None) if len(limpas) > 2 else None:
		frappe.throw(_("Não achamos o município {0}/{1}. Escreva o nome completo, sem abreviar.").format(perdida["municipio"], perdida["uf"]))
	if limpas[0]["janela_fim"] <= now_datetime():
		frappe.throw(_("A janela da coleta já passou."))
	for antes, depois in zip(limpas, limpas[1:]):
		if depois["janela_fim"] <= antes["janela_inicio"]:
			frappe.throw(_("A janela da {0} precisa terminar depois do começo da janela da {1}.").format(depois["tipo"].lower(), antes["tipo"].lower()))
	if any(divisoes.mesma_cidade(a[0], b[0]) for a, b in combinations(divisoes.cidades(limpas), 2)):  # cada cidade é uma etapa da Nota: o caminhão sai dela com documento
		frappe.throw(_("Deixe as coletas da mesma cidade em seguida: o caminhão sai de cada cidade com os documentos dela."))
	return limpas


def _peso(peso_kg, linhas):
	"""Com várias coletas ou entregas, o peso é a soma do que vai em cada uma."""
	return sum(x["peso_kg"] for x in linhas) if linhas else peso_kg


def _caminhoes(caminhoes, na_estrada):
	caminhoes = cint(caminhoes)
	if not 1 <= caminhoes <= MAXIMO_DE_CAMINHOES:
		frappe.throw(_("Informe de 1 a {0} caminhões.").format(MAXIMO_DE_CAMINHOES))
	if caminhoes > 1 and na_estrada:
		frappe.throw(_("Esta carga já estava num caminhão só: publique para um caminhão."))
	return caminhoes


def _locais_guardados(empresa, cep):
	"""Os locais das Cargas desta Empresa neste CEP, um por endereço, do mais novo ao mais antigo: vale o último ponto."""
	# shortcut: olha as 100 Paradas mais novas do CEP e mostra 5 locais; guardar à parte se uma Empresa passar disso.
	linhas = frappe.db.sql(
		"""select p.endereco, p.municipio, p.uf, p.latitude, p.longitude
		from `tabParada da Carga` p join `tabCarga` c on c.name = p.parent
		where c.empresa = %s and p.cep = %s and p.longitude < 0 and ifnull(c.carga_pai, '') = ''
		order by c.creation desc, p.idx limit 100""",
		(empresa, cep), as_dict=True,
	)  # fmt: skip
	por_endereco = {}
	for linha in linhas:
		por_endereco.setdefault(linha.endereco.casefold(), linha)
	return list(por_endereco.values())[:5]


def _janela(parada, nome):
	try:
		inicio, fim = get_datetime(parada.get("janela_inicio")), get_datetime(parada.get("janela_fim"))
	except (ValueError, TypeError):
		inicio = fim = None
	if not inicio or not fim or fim <= inicio:
		frappe.throw(_("Informe a janela da {0}: o fim precisa ser depois do início.").format(nome))
	return inicio, fim


def _exigir_preenchidos(prazo, adiantamento):
	"""No Aceite imediato ninguém conversa antes de fechar: prazo e adiantamento precisam estar ditos, mesmo que zero."""
	if prazo in (None, ""):
		frappe.throw(_("Aceite imediato precisa do prazo para quitar, em dias úteis. À vista é 0."))
	if adiantamento in (None, ""):
		frappe.throw(_("Aceite imediato precisa do adiantamento. Sem adiantamento, informe 0."))


def _campos(**c):
	"""Os campos soltos da Carga, conferidos."""
	for nome, rotulo in (("veiculo_exigido", "o veículo exigido"), ("produto", "o produto")):
		c[nome] = (c[nome] or "").strip()
		if not c[nome]:
			frappe.throw(_("Informe {0}.").format(rotulo))
	c["ncm"] = so_digitos(c["ncm"])
	if len(c["ncm"]) != 8:
		frappe.throw(_("NCM inválido. São 8 números."))
	c["peso_kg"] = flt(c["peso_kg"])
	if c["peso_kg"] <= 0:
		frappe.throw(_("Informe o peso da carga."))
	c["adiantamento"] = flt(c["adiantamento"], 2)
	c["valor"] = _valor(c["valor"], c["adiantamento"])
	c["prazo_dias_uteis"] = _prazo(c["prazo_dias_uteis"])
	c["estadia_tonelada_hora"] = _estadia(c["estadia_tonelada_hora"])
	meta = frappe.get_meta(DOCTYPE)
	for nome in ("quem_paga", "forma_de_pagamento"):
		if c[nome] not in meta.get_field(nome).options.split("\n"):
			frappe.throw(_("Escolha {0}.").format(meta.get_field(nome).label.lower()))
	if c["modalidade"] not in MODALIDADES:
		frappe.throw(_("Escolha a modalidade."))
	if (c["modalidade"] == POR_PERIODO) != bool(c.get("contrato")):
		frappe.throw(_("Escolha o contrato por período em que a Carga entra."))
	c["seguro_proprio"] = cint(c["seguro_proprio"])
	c["seguro_apolice"] = (c["seguro_apolice"] or "").strip() or None if c["seguro_proprio"] else None
	return c


def _prazo(dias):
	dias = cint(dias)
	if not 0 <= dias <= PRAZO_MAXIMO:
		frappe.throw(_("A quitação do frete é em até 30 dias úteis (Lei 13.703, art. 7º, § 12)."))
	return dias


def _estadia(combinada):
	"""O valor por tonelada e hora combinado, nunca menor que o da ANTT (#105). Zero: vale o da tabela."""
	combinada = flt(combinada, 2)
	if combinada:
		t = tabela_da_estadia.vigente() or frappe.throw(_("Ainda não há Valor da Estadia cadastrado. Deixe em branco."))
		if combinada < t.valor_tonelada_hora:
			frappe.throw(_("A Estadia não pode ser menor que {0} por tonelada e hora, o valor da ANTT.").format(formatos.reais(t.valor_tonelada_hora)))
	return combinada


def _valor(valor, adiantamento=0):
	valor = flt(valor, 2)
	if valor <= 0:
		frappe.throw(_("Informe o valor do frete."))
	if flt(adiantamento) < 0:
		frappe.throw(_("O adiantamento não pode ser negativo."))
	if flt(adiantamento) > valor:
		frappe.throw(_("O adiantamento não pode ser maior que o valor do frete."))
	return valor


def _texto_da_pausa(doc):
	return _("O piso da ANTT passou a ser {0} e o valor anunciado é {1}. Informe pelo menos {0} para voltar ao Mural.").format(
		formatos.reais(doc.piso), formatos.reais(doc.valor)
	)


def _avisar(doc):
	"""Quem publicou e os Gestores da Empresa recebem o valor certo."""
	assunto = _("Sua Carga {0} foi pausada").format(doc.name)
	texto = _("A Carga {0} ({1}/{2} para {3}/{4}) foi pausada. {5}").format(
		doc.name, doc.municipio_origem, doc.uf_origem, doc.municipio_destino, doc.uf_destino, doc.motivo_da_pausa
	)
	avisos.avisar(contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "frete", f"pausada:{doc.name}:{doc.piso}:{doc.valor}", assunto, texto, tela=f"frete/carga?c={doc.name}")


def _resumos(cargas):
	nomes = dict(frappe.db.get_values("Empresa", {"name": ["in", {c.empresa for c in cargas}]}, ["name", "razao_social"])) if cargas else {}
	selos = empresa_de_teste.selos([c.name for c in cargas])
	return [{**_resumo(c, nomes.get(c.empresa)), "teste": selos.get(c.name)} for c in cargas]


def _resumo(c, empresa_nome):
	"""Uma Carga no Mural e em Minhas Cargas. O valor sai sempre com o aviso dos tributos."""
	return {
		**{k: c[k] for k in RESUMO}, "empresa_nome": empresa_nome,
		"valor_anuncio": f"{formatos.reais(c['valor'])}, {_(AVISO_DO_VALOR)}", "origem": f"{c['municipio_origem']}/{c['uf_origem']}",
		"destino": f"{c['municipio_destino']}/{c['uf_destino']}",
	}  # fmt: skip


def _ve_o_ponto(doc, eu):
	"""O ponto exato só sai para a Empresa dona e para quem fechou o Frete; os demais veem o endereço, como sempre."""
	if eu.empresa and doc.empresa == eu.empresa:
		return True
	lado = {"caminhoneiro": eu.caminhoneiro} if eu.caminhoneiro else {"transportadora": eu.empresa}
	return bool(frappe.db.exists("Frete", {"carga": doc.name, "contratado_em": ["is", "set"], "situacao": ["!=", "Cancelado"], **lado}))


def _visao(doc, eu):
	paradas = [p.as_dict(no_nulls=True) for p in doc.paradas]
	if not _ve_o_ponto(doc, eu):
		paradas = [{k: v for k, v in p.items() if k not in ("latitude", "longitude")} for p in paradas]
	campos = [*RESUMO, "ncm", "distancia_fonte", "seguro_proprio", "seguro_apolice", "quem_paga", "adiantamento", "forma_de_pagamento", "prazo_dias_uteis", "publicada_em"]
	return {
		**_resumo(doc.as_dict(), frappe.db.get_value("Empresa", doc.empresa, "razao_social")), **{k: doc.get(k) for k in campos},
		"paradas": paradas, "divisao": divisoes.visao(doc),
		"caminhoes_fechados": fechados(doc.name) if cint(doc.caminhoes) > 1 else None,
		"tabela_do_piso": frappe.db.get_value(piso.TABELA, doc.tabela_do_piso, ["fonte", "vigencia_inicio"], as_dict=True),
		"estadia": tabela_da_estadia.combinada(doc.estadia_tonelada_hora),
		"distancia_de_teste": trajeto.de_teste(doc.distancia_fonte), "minha": doc.empresa == eu.empresa,
		# A Empresa sabe quando vê os candidatos; o membro, até quando vê antes dos outros. Mais ninguém (#118).
		"candidatos_em": doc.candidatos_em if doc.empresa == eu.empresa and prioridade.esconde_candidatos(doc) else None,
		"prioridade_ate": doc.prioridade_ate if doc.empresa != eu.empresa and not prioridade.aberta_para(doc, None) else None,
		"retirada": moderacao.retirada(doc.name),
		"transbordo": bool(doc.transbordo_de),  # quem leva pergunta ao contador se o CT-e é de redespacho (#110)
		"devolucao": bool(doc.devolucao_de),  # e qual NF-e acompanha a volta (#111)
		"repasse": bool(doc.carga_pai), "mdfe_de_quem_leva": bool(doc.mdfe_de_quem_leva),
		"repasse_do_frete": doc.frete_pai if doc.empresa == eu.empresa else None,
		"reputacao": reputacao.de(contratante=doc.empresa), "teste": empresa_de_teste.selo(doc.name),
	}  # fmt: skip
