"""CIOT e Vale-Pedágio (#97).

Quem gera (a Empresa contratante, ou a Transportadora com mais de 3 caminhões) faz isso no parceiro dela e digita o número
aqui; o da Transportadora pode sair pelo app (`ciot_gerado`, #113). O app não paga nada. Quem gera e o piso são previstos na
contratação e refeitos na hora do CIOT (`_conferir`), que é o que vale.

O CIOT é do caminhão: outro veículo ou outros eixos pedem outro (Portaria SUROC 6/2026, art. 6º, § 2º), e o anterior fica
"A encerrar" até quem gerou marcar. Nada aqui muda com a troca do motorista.
"""

from datetime import date
from math import ceil

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime, today

from rota.emissor import ciot as ciot_do_emissor
from rota.emissor.doctype.nota.nota import VALE_PEDAGIO, pendencias_do_vale_pedagio
from rota.frete import agenda, carga as cargas, ciot_gerado, complementar, contratacao, contratado, dividida, jornada, nota as notas, papel, periodo, piso, repassado
from rota.frete.carga import Num
from rota.frete.contratacao import DOCTYPE, _avisar, _gravar, _rota, _travado, _travar, ciots, faltam
from rota.nucleo import auditoria, formatos, jobs, produtor
from rota.nucleo.documentos import mascarado, so_digitos, so_documento

QUEM_GERA = {
	"Contratante": "Neste Frete, é o contratante que gera e digita o CIOT.",
	"Contratado": "Neste Frete, é a Transportadora que gera o próprio CIOT.",
}
ABAIXO_DO_PISO = "Valor abaixo do piso da ANTT"
A_ENCERRAR = (
	"O CIOT do caminhão anterior precisa ser cancelado no parceiro até 24 horas antes do início informado nele, ou encerrado "
	"depois disso (Portaria SUROC 6/2026, art. 18). Marque no app quando fizer."
)
ENCERRE = "A entrega do Frete de {0} terminou. Encerre o CIOT {1} no parceiro em que ele foi gerado e marque no app, no Detalhe da Carga."
DO_CANCELADO = {  # o que quem gerou faz com o CIOT do Frete cancelado (#108)
	"A cancelar": "Cancele o CIOT {0} no parceiro em que ele foi gerado, até 24 horas antes do início informado nele (Portaria SUROC 6/2026, art. 18), e marque no app. Se a ANTT recusar, marque também: ele fica a encerrar.",
	"A encerrar": "Encerre o CIOT {0} no parceiro em que ele foi gerado e marque no app.",
}
LEMBRETE = "Lembrete de encerrar o CIOT enviado"
DIAS_DO_LEMBRETE = (1, 3)  # como no MDF-e (`eventos.lembrar_encerrar`); a pendência fica na tela até marcar
RODANDO = ("A caminho da coleta", "Na coleta", "Carregado", "Em trânsito", "Na entrega", "Interrompida")
KM_POR_HORA = 50  # só sem o servidor de rota: a data de fim sugerida sai da distância do Frete
# categCombVeic do MDF-e pelos eixos do conjunto, como na Nota; acima de 10 é 14.
CATEGORIA = {2: "02", 3: "04", 4: "06", 5: "07", 6: "08", 7: "10", 8: "11", 9: "12", 10: "13"}


# --- os dois lados ---


@frappe.whitelist(methods=["POST"])
def abrir(frete: str):
	"""O CIOT e o Vale-Pedágio deste Frete, com quem gera e o piso conferidos agora."""
	f, lado = _do_frete(frete)
	return _visao(_conferir(ciot_gerado.acertar(f)), lado)


# --- quem gera o CIOT ---


@frappe.whitelist(methods=["POST"])
def registrar(frete: str, numero: str, placas: str, documento: str | None = None, fim: str | None = None):
	"""O CIOT que a pessoa gerou no parceiro dela. `placas`: o caminhão que ela viu ao gerar. De novo, corrige."""
	f, lado = _do_frete(frete)
	f = _conferir(f)  # grava e avisa antes: a recusa daqui para baixo não desfaz
	fim = _data_de_fim(f, fim)  # fora da trava: a sugestão pergunta ao servidor de rota
	f = _travado(_registrar, f.name, cargas.chave(f), lado, so_digitos(numero), placas, so_documento(documento), fim)
	if f.flags.ciot_novo and f.carga and f.situacao == "Contratado":
		notas.avisar_quem_averba(f, _carga(f), so_digitos(numero))
	elif f.flags.ciot_novo:
		notas.montar_se_der(f.name)  # no externo o caminhão pode ter carregado sem ele; na troca, o MDF-e novo espera por ele
	return _visao(f, lado)


def _registrar(frete, carga, lado, numero, placas, documento, fim):
	_travar(carga)
	f = _sem_o_ciot(frete) if carga != frete else _em_aberto(frete)
	atual = _atual(f)
	quem = atual.gerado_por if atual else contratado.gera_o_ciot(f)
	if quem != lado:
		frappe.throw(_(QUEM_GERA[quem]))
	_mesmo_caminhao(f, placas)
	if atual and trocou(f) and frappe.db.get_value("Viagem", {"frete": frete}, "troca") == notas.NA_NOTA:
		frappe.throw(_("A Nota já recebeu este CIOT. Para corrigir, fale com quem emite: ele muda na própria Nota."))
	dividida.exigir_que_gere(f)
	if atual and atual.referencia:
		frappe.throw(_("O app já pediu o CIOT deste caminhão à ANTT. Espere a resposta aqui no Frete."))
	documento = documento or _documento(f, lado)
	if not ciot_do_emissor.digitado(numero, documento):
		frappe.throw(_("O CIOT tem 12 números, e quem gerou tem CPF ou CNPJ. Confira o que o parceiro mostrou."))
	if any(x.numero == numero for x in f.ciots if x is not atual):
		frappe.throw(_("O CIOT {0} é do caminhão anterior. Outro caminhão pede outro CIOT.").format(numero))
	if not atual and f.carga and not dividida.com_duas(f):  # com duas Empresas no caminhão (#117), quem confere a viagem inteira é quem leva
		_exigir_o_piso(f)
	f.flags.ciot_novo = not atual
	linha = atual or f.append("ciots", {})
	linha.update({
		"numero": numero, "documento": documento, "situacao": "Registrado", "gerado_por": lado, "placas": f.placas,
		"eixos": f.eixos, "fim_previsto": fim, "registrado_em": now_datetime(),
	})  # fmt: skip
	_gravar(f)
	auditoria.registrar("CIOT digitado no Frete", {"ciot": numero, "placas": f.placas}, documento=f)
	return f


def _exigir_o_piso(f):
	falta = _piso(f).piso - flt(f.valor, 2)
	if falta > 0:
		frappe.throw(
			_("O piso da ANTT deste Frete agora é {0}, e o valor combinado é {1}. Faltam {2}. O CIOT só sai com o complemento.").format(
				formatos.reais(flt(f.valor, 2) + falta), formatos.reais(f.valor), formatos.reais(falta)
			)
		)


@frappe.whitelist(methods=["POST"])
def encerrei(frete: str, numero: str):
	"""Quem gerou diz que já cancelou ou encerrou no parceiro o CIOT que estava a encerrar."""
	f, lado = _do_frete(frete)
	return _visao(_travado(_encerrei, f.name, cargas.chave(f), lado, numero), lado)


def _encerrei(frete, carga, lado, numero):
	return _marcar(frete, carga, lado, numero, "A encerrar", "Encerrado")


@frappe.whitelist(methods=["POST"])
def cancelei(frete: str, numero: str, recusou: Num = 0):
	"""O Frete caiu antes da coleta (#108): quem gerou cancelou o CIOT no parceiro, ou a ANTT recusou e ele fica a encerrar."""
	f, lado = _do_frete(frete)
	return _visao(_travado(_marcar, f.name, cargas.chave(f), lado, numero, "A cancelar", "A encerrar" if cint(recusou) else "Cancelado"), lado)


def _marcar(frete, carga, lado, numero, de, para):
	_travar(carga)
	f = frappe.get_doc(DOCTYPE, frete)
	linha = next((x for x in f.ciots if (x.numero, x.situacao, x.gerado_por) == (numero, de, lado) and not x.referencia), None)
	if not linha:
		frappe.throw(_("Este CIOT não está {0}, ou não foi você que gerou.").format(_(de).lower()))
	linha.update({"situacao": para, "encerrado_em": None if para == "A encerrar" else now_datetime()})
	_gravar(f)
	auditoria.registrar("CIOT marcado como {0}".format(para.lower()), {"ciot": numero}, documento=f)
	return f


def a_encerrar(f, situacao="A encerrar", motivo=None):
	"""O CIOT de agora não vale mais ou já cumpriu o papel: quem gerou precisa cancelar ou encerrar. Quem chama grava."""
	if atual := _atual(f):
		atual.situacao = situacao
		if atual.referencia:
			ciot_gerado.largar(f, atual, motivo)


def pedir_o_encerramento(f):
	"""Aviso a quem gerou cada CIOT ainda a encerrar deste Frete (#102). True se havia algum."""
	por_lado = {}
	do_app = ciot_gerado.pedir_o_encerramento(f, today())
	for x in ciots(f.name, "A encerrar"):
		if x.referencia:
			continue
		por_lado.setdefault(x.gerado_por, []).append(x.numero)
	doc = _carga(f)
	for lado, numeros in por_lado.items():
		pessoas = contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por) if lado == "Contratante" else contratado.pessoas(f)
		_avisar(pessoas, "documento", f"encerrar-ciot:{f.name}:{' '.join(numeros)}:{today()}", _("Encerre o CIOT"), _(ENCERRE).format(_rota(doc), ", ".join(numeros)), tela="frete/fretes")
	return bool(por_lado) or do_app


# --- a Empresa que contratou ---


@frappe.whitelist(methods=["POST"])
def completar(frete: str, valor: Num):
	"""O valor novo do Frete que ficou abaixo do piso na hora do CIOT."""
	f, lado = _do_frete(frete, "Contratante")
	f = _conferir(f)
	valor, doc = flt(valor, 2), _carga(f)
	f = _travado(_completar, f.name, cargas.chave(f), valor, contratado.total(f, doc, valor))
	_preparar_o_complementar(f)
	_avisar(contratado.pessoas(f), "frete", f"completou:{f.name}:{f.modified}", _("A Empresa completou o valor"), _("O Frete de {0} passou a {1}.").format(_rota(doc), formatos.reais(valor)), tela=f"frete/carga?c={f.carga}")
	return _visao(f, lado)


def _completar(frete, carga, valor, previsto):
	_travar(carga)
	f = _sem_o_ciot(frete)
	dividida.exigir_uma_so(f, _("O valor de cada uma já está combinado."))
	calculo = _piso(f)
	if _atual(f) or flt(f.valor, 2) >= calculo.piso:
		frappe.throw(_("O valor deste Frete não está abaixo do piso da ANTT."))
	cargas._exigir_o_piso(valor, calculo.piso, cargas._conta(f.distancia_km, calculo))
	antes = f.valor
	f.update({**previsto, **piso.campos(calculo), "eixos_do_valor": f.eixos, "km_do_valor": f.distancia_km})
	_gravar(f)
	complementar.valor_mudou(f)
	auditoria.registrar("Valor do Frete completado até o piso", {"de": antes, "para": valor, "piso": calculo.piso}, documento=f)
	return f


def _preparar_o_complementar(f):
	"""Fora da transação do valor: se a Nota falhar, o valor fica, e o job de `complementar` tenta de novo."""
	if f.complementos:
		complementar._sem_derrubar(lambda x: complementar.acompanhar_o_frete(x.name), f)


@frappe.whitelist(methods=["POST"])
def informar_pedagio(frete: str, placas: str, fornecedor: str, comprovante: str, valor: Num):
	"""O Vale-Pedágio comprado para este caminhão, com os campos que o MDF-e pede (Lei 10.209/2001, arts. 1º e 3º)."""
	f, lado = _do_frete(frete, "Contratante")
	dados = frappe._dict(
		vale_pedagio_fornecedor=so_documento(fornecedor), vale_pedagio_comprovante=so_digitos(comprovante), vale_pedagio_valor=flt(valor, 2),
		vale_pedagio_pagador=_documento(f, lado), vale_pedagio_categoria=CATEGORIA.get(max(f.eixos, 2), "14"),
	)  # fmt: skip
	pendencias = pendencias_do_vale_pedagio(dados)
	if not dados.vale_pedagio_comprovante:  # na Nota é opcional; aqui é o número que a Empresa veio informar
		pendencias.append(_("o número do comprovante do vale-pedágio"))
	if pendencias:
		frappe.throw(_("Confira {0}.").format("; ".join(pendencias)))
	return _com_o_pedagio(_travado(_gravar_pedagio, f.name, cargas.chave(f), placas, "Informado", dados), lado)


@frappe.whitelist(methods=["POST"])
def sem_pedagio(frete: str, placas: str):
	"""A Empresa declara que a rota não tem pedágio."""
	f, lado = _do_frete(frete, "Contratante")
	return _com_o_pedagio(_travado(_gravar_pedagio, f.name, cargas.chave(f), placas, "Rota sem pedágio", {}), lado)


def _com_o_pedagio(f, lado):
	notas.montar_se_der(f.name)  # o caminhão já podia estar liberado, esperando só isto (#101)
	return _visao(f, lado)


def _gravar_pedagio(frete, carga, placas, tipo, dados):
	_travar(carga)
	f = frappe.get_doc(DOCTYPE, frete)
	if f.situacao not in ("Contratado", "Em execução"):
		frappe.throw(_("Este Frete não está mais em andamento."))
	if dividida.aberta(f):
		frappe.throw(_("Quem leva ainda não fechou o caminhão. O Vale-Pedágio só é pedido se ele for só com a sua carga."))
	dividida.exigir_uma_so(f, _("O pedágio já vai rateado no valor a pagar, sem Vale-Pedágio."))
	_mesmo_caminhao(f, placas)
	# Antes de carregar, a Nota que existe é a de um TAC que saiu (#114): ao carregar, ela recebe este Vale-Pedágio.
	v = frappe.db.get_value("Viagem", {"frete": frete}, ["nota_referencia", "situacao", "troca", "trajeto_em"], as_dict=True)
	antes_de_carregar = v.situacao in (*repassado.ANTES_DA_SAIDA, "A caminho da coleta", "Na coleta") and not v.trajeto_em
	if v.nota_referencia and v.troca != notas.PEDIDA and not antes_de_carregar:
		frappe.throw(_("A Nota deste Frete já está montada com o Vale-Pedágio informado. Para corrigir, fale com quem emite: ele muda na própria Nota."))
	f.update({**dict.fromkeys(VALE_PEDAGIO), "vale_pedagio": tipo, **dados})
	_gravar(f)
	auditoria.registrar("Vale-Pedágio do Frete", {"vale_pedagio": tipo, "comprovante": f.vale_pedagio_comprovante}, documento=f)
	return f


# --- quem leva ---


@frappe.whitelist(methods=["POST"])
def trocar_caminhao(frete: str, veiculo: str, reboques: list | str | None = None):
	"""Outro caminhão, ou outros reboques, antes da saída ou com a Viagem parada na estrada (#110): refaz o piso e pede outro
	CIOT e outro Vale-Pedágio. Na estrada, também outro MDF-e, e quem dirige continua o mesmo.

	Se com ele o Frete não cabe na agenda (#96), nada muda e a tela volta com a "agenda": o motivo e a revisão.
	"""
	f, lado = _do_frete(frete, "Contratado")
	doc = _carga(f)
	conjunto = contratado.conjunto(f, veiculo, reboques)
	contratacao.exigir_os_eixos(doc, conjunto)
	km = contratacao._distancia(doc, conjunto.eixos)
	doc.eixos, tempos, c = conjunto.eixos, None, contratado.quem_dirige(f)
	if conjunto.eixos != f.eixos and f.situacao == "Contratado":  # só os eixos mudam a rota: trocar por um caminhão igual não refaz a conta
		tempos = agenda.preparar(c, doc)
	try:
		f, anterior = _travado(_trocar, f.name, cargas.chave(f), conjunto, km, f.condutor_cpf, doc, tempos)
	except agenda.AgendaBloqueada:
		frappe.db.rollback()
		if not (bloqueio := agenda.situacao(c, doc)):  # a agenda mudou no meio e agora cabe: a mensagem pede para repetir
			raise
		frappe.clear_last_message()
		return {**_visao(f, lado), "agenda": bloqueio}
	avisar_a_troca(f, doc, anterior)
	if f.situacao != "Contratado":
		pedir_o_encerramento(f)
	ciot_gerado.ao_atribuir(f.name)
	return _visao(_conferir(frappe.get_doc(DOCTYPE, f.name)), lado)


def avisar_a_troca(f, doc, anterior):
	texto = _("O Contratado trocou o caminhão do Frete de {0}. O caminhão novo pede outro CIOT e outro Vale-Pedágio.").format(_rota(doc))
	if anterior == "Contratante" and f.situacao == "Contratado":  # na estrada, o CIOT antigo só se encerra
		texto += " " + _(A_ENCERRAR)
	if flt(f.valor, 2) < f.piso and not periodo.sobe_sozinho(f):  # no contrato por período o valor sobe sozinho até o piso (#116)
		texto += " " + _("Com ele, o piso da ANTT é {0}, e o Frete paga {1}. Você decide se completa a diferença.").format(formatos.reais(f.piso), formatos.reais(f.valor))
	_avisar(contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "frete", f"caminhao:{f.name}:{f.modified}", _("O caminhão mudou"), texto, tela=f"frete/carga?c={doc.name}")


def _trocar(frete, carga, conjunto, km, cpf, doc, tempos):
	"""O ponto único em que um Frete contratado muda de caminhão, com a Carga, quem dirige e o caminhão travados."""
	_travar(carga, cpf, [conjunto.veiculo, *frappe.parse_json(conjunto.reboques)])
	f = frappe.get_doc(DOCTYPE, frete)
	# shortcut: com duas cargas o caminhão não troca, nem na estrada; mudar os dois Fretes juntos quando o piloto pedir.
	na_estrada = _("O app não troca o caminhão com as duas cargas na estrada, nem depois de uma delas ser cancelada. Fale com as duas Empresas.")
	dividida.exigir_uma_so(f, _("Para levar em outro caminhão, cancele uma delas ou fale com as duas Empresas.") if f.situacao == "Contratado" else na_estrada)
	v = f.situacao == "Em execução" and frappe.get_doc("Viagem", {"frete": frete})
	parada = v and v.situacao == "Interrompida" and not repassado.filho_de(frete)
	if parada:
		_exigir_caminhao_parado(frete, conjunto)
	else:
		f = _antes_da_saida(frete)
	if tempos:
		agenda.exigir(contratado.quem_dirige(f), doc, tempos)
	if contratado.conjunto(f, conjunto.veiculo, conjunto.reboques) != conjunto:
		frappe.throw(_("O cadastro do caminhão mudou agora. Confira e tente de novo."))
	if (f.placas, f.eixos) == (conjunto.placas, conjunto.eixos):
		frappe.throw(_("Este já é o caminhão deste Frete."))
	periodo.exigir_livre(conjunto, f.contratante or "", f.contrato)
	if f.carga:
		contratacao.exigir_outro_caminhao(f.carga, conjunto, None, f.name)
	antes, anterior = f.placas, _atual(f)
	a_encerrar(f, "A cancelar" if anterior and anterior.referencia and not parada else "A encerrar", ciot_gerado.TROCOU)
	f.update({**conjunto, "distancia_km": km, "vale_pedagio": None, **dict.fromkeys(VALE_PEDAGIO)})
	calculo = _piso(f)
	f.update(piso.campos(calculo))
	_gravar(f)
	if parada:
		v.troca = notas.PEDIDA
		_gravar(v)
	auditoria.registrar("Caminhão do Frete trocado", {"de": antes, "para": f.placas, "piso": f.piso}, documento=f)
	return f, anterior and anterior.gerado_por


@frappe.whitelist(methods=["POST"])
def desistir(frete: str):
	"""O Contratado sai sem culpa do Frete que ficou abaixo do piso e a Empresa não completou. A Carga volta."""
	f, lado = _do_frete(frete, "Contratado")
	if not f.carga:
		frappe.throw(_("O Frete externo se cancela em Meus Fretes."))
	f = _conferir(f)
	f, doc, pausada = _travado(_desistir, f.name, cargas.chave(f))
	_avisar(
		contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "cancelamento", f"desistiu:{f.name}", _("O Contratado desistiu"),
		_("O Frete de {0} ficou abaixo do piso da ANTT, e o Contratado desistiu, sem culpa de ninguém. A Carga voltou para Minhas Cargas.").format(_rota(doc)), tela="frete/minhas",
	)  # fmt: skip
	if pausada:
		cargas._avisar(doc)
	return _visao(f, lado)


def _desistir(frete, carga):
	_travar(carga)
	f = _antes_da_saida(frete)
	if f.dividida and not dividida.cobra_o_piso(f):
		frappe.throw(_("O caminhão ainda pode ir com outra carga, ou já vai. Desistir sem culpa por causa do piso só vale quando ele vai só com esta e a Empresa não completou."))
	if _atual(f) or flt(f.valor, 2) >= _piso(f).piso:
		frappe.throw(_("Desistir sem culpa só vale quando o valor está abaixo do piso da ANTT e o CIOT ainda não saiu."))
	if not _abaixo_sem_a_troca(f):
		frappe.throw(_("A diferença para o piso veio da troca do caminhão. Volte ao caminhão combinado ou espere a Empresa completar."))
	contratacao.derrubar(f, ABAIXO_DO_PISO, "Ninguém")
	doc, pausada = cargas.reabrir(carga)
	auditoria.registrar(ABAIXO_DO_PISO, {"valor": f.valor, "piso": f.piso}, documento=f)
	return f, doc, pausada


# --- gancho (hooks.py) ---


def consulta(user=None, doctype=None):
	"""permission_query_conditions do CIOT do Frete: os de quem pode ler o Frete, também pela API genérica."""
	condicao = contratacao.consulta(user, DOCTYPE)
	return f"`tabCIOT do Frete`.`parent` in (select `name` from `tabFrete` where {condicao})" if condicao else ""


def avisar_na_vespera():
	"""Job das 8 horas: a coleta abre amanhã e falta o CIOT ou o Vale-Pedágio."""
	if not papel.ligado():
		return
	amanha = add_days(today(), 1)
	filtros = {"situacao": ["in", ("Contratada", *cargas.ABERTAS)], "coleta_inicio": ["between", [amanha, amanha]]}
	nomes = frappe.get_list(cargas.DOCTYPE, filtros, pluck="name")
	jobs.um_a_um("Aviso da véspera da coleta", frappe.get_list(DOCTYPE, {"carga": ["in", nomes], "situacao": "Contratado"}, pluck="name"), _avisar_o_que_falta)


def _avisar_o_que_falta(frete):
	if dividida.aberta(frappe._dict(name=frete)):
		dividida.avisar_na_vespera(frappe.get_doc(DOCTYPE, frete))
		return
	f = _conferir(frappe.get_doc(DOCTYPE, frete))
	contratacao.pedir_o_que_falta(f, _carga(f))


def lembrar_a_encerrar():
	"""Job das 8 horas: o Frete concluiu há 1 ou 3 dias e o CIOT ainda está a encerrar. Um lembrete por dia desses."""
	if not papel.ligado():
		return
	inicio = add_days(getdate(), -max(DIAS_DO_LEMBRETE))
	concluidos = frappe.get_list(DOCTYPE, {"situacao": "Concluído", "concluido_em": [">=", inicio]}, ["name", "concluido_em"], as_list=True)
	jobs.um_a_um("Lembrete de encerrar o CIOT", concluidos, _lembrar)


def _lembrar(concluido):
	nome, quando = concluido
	nome = dividida.do_ciot(frappe._dict(name=nome))  # com duas cargas (#117), o CIOT pode estar no Frete que concluiu antes
	dia = (getdate() - getdate(quando)).days
	enviados = frappe.db.count("Evento de Auditoria", {"acao": LEMBRETE, "referencia_tipo": DOCTYPE, "referencia_nome": nome})
	if dia not in DIAS_DO_LEMBRETE or enviados > DIAS_DO_LEMBRETE.index(dia):
		return
	f = frappe.get_doc(DOCTYPE, nome)
	if pedir_o_encerramento(f):
		auditoria.registrar(LEMBRETE, {"dia": dia}, documento=f)


# --- por dentro ---


def _do_frete(frete, so=None):
	"""O Frete e o lado de quem está logado. `so`: o único lado que pode fazer isto."""
	eu = papel.ativo()
	f = papel.abrir(DOCTYPE, frete)
	lado = "Contratante" if eu.empresa and f.contratante == eu.empresa else "Contratado"
	if not f.carga:  # o externo (#107): quem contratou não usa o app, e o Caminhoneiro digita pelos dois
		lado = so or "Contratante"
	if so and lado != so:
		frappe.throw(_("Só quem contratou faz isto.") if so == "Contratante" else _("Só quem leva a Carga faz isto."), frappe.PermissionError)
	return f, lado


def _em_aberto(frete):
	"""O Frete externo (#107), em que o CIOT pode chegar com o caminhão já rodando."""
	f = frappe.get_doc(DOCTYPE, frete)
	if f.situacao not in ("Contratado", "Em execução"):
		frappe.throw(_("Este Frete já terminou."))
	return f


def trocou(f):
	"""O caminhão mudou com a Viagem na estrada (#110), e os documentos novos ainda não deixaram a carga seguir."""
	return f.situacao == "Em execução" and bool(frappe.db.get_value("Viagem", {"frete": f.name}, "troca"))


def _sem_o_ciot(frete):
	"""O Frete, lido depois da trava, na hora em que o CIOT se gera: antes da saída, ou com outro caminhão na estrada."""
	f = frappe.get_doc(DOCTYPE, frete)
	return f if trocou(f) else _antes_da_saida(frete)


def _exigir_caminhao_parado(frete, conjunto):
	"""Na estrada o caminhão novo assume agora: não pode estar levando outra carga."""
	for x in (conjunto.veiculo, *frappe.parse_json(conjunto.reboques)):
		fretes = frappe.db.sql(
			"""select f.name from `tabViagem` v join `tabFrete` f on f.name = v.frete
			where f.name != %(frete)s and (f.veiculo = %(x)s or json_contains(f.reboques, json_quote(%(x)s))) and v.situacao in %(rodando)s""",
			{"frete": frete, "x": x, "rodando": RODANDO}, pluck=True,
		)  # fmt: skip
		if any(not repassado.filho_de(f) for f in fretes):  # no repassado (#114) quem roda é o caminhão do filho
			frappe.throw(_("O veículo de placa {0} está em outra Viagem agora. Escolha outro.").format(formatos.placa(frappe.db.get_value("Veiculo", x, "placa"))))


def _antes_da_saida(frete):
	"""O Frete, lido depois da trava, se o caminhão ainda não saiu para a coleta."""
	f = frappe.get_doc(DOCTYPE, frete)
	if f.situacao != "Contratado":
		frappe.throw(_("Só dá para fazer isto com o Frete contratado e antes de o caminhão sair."))
	if repassado.filho_de(f.name):  # #114: o CIOT, o caminhão e o Vale-Pedágio são os do Frete de quem leva
		frappe.throw(_("A Transportadora passou este Frete a um TAC. O CIOT, o caminhão e o Vale-Pedágio são os do Frete dele."))
	return f


def _mesmo_caminhao(f, placas):
	if (placas or "").strip() != f.placas:
		frappe.throw(_("O caminhão deste Frete mudou: agora é {0}. Confira antes de informar.").format(formatos.placas(f.placas)))


def _atual(f):
	return next((x for x in f.ciots if x.situacao in ("Registrado", "Gerando")), None)


def _carga(f):
	return cargas.do_frete(cargas.chave(f))


def _documento(f, lado):
	if not f.carga:
		return frappe.db.get_value(DOCTYPE, f.name, "externo_documento")
	return produtor.documento(f.contratante if lado == "Contratante" else f.transportadora)


def _piso(f, eixos=None, km=None):
	tipo = _carga(f).tipo_carga
	try:
		return piso.calcular(tipo, eixos or f.eixos, km or f.distancia_km, km_da_volta=f.km_da_volta)
	except frappe.ValidationError:  # a tabela nova não cobre este tipo: vale a de antes, como na Carga aberta
		frappe.clear_last_message()
		return piso.calcular(tipo, eixos or f.eixos, km or f.distancia_km, f.tabela_do_piso, f.km_da_volta)


def _abaixo_sem_a_troca(f):
	"""O valor estaria abaixo do piso mesmo com o caminhão combinado: a culpa não é de quem trocou."""
	return flt(f.valor, 2) < _piso(f, f.eixos_do_valor, f.km_do_valor).piso


def desiste_na_estrada(f):
	"""Com o caminhão já trocado (#110), o CIOT novo só sai com o valor no piso, e a falta veio da tabela: sem o complemento, quem
	leva cancela sem culpa, como antes da saída."""
	return trocou(f) and not (_atual(f) or ciots(f.name, "Gerando") or repassado.filho_de(f.name)) and flt(f.valor, 2) < flt(f.piso, 2) and _abaixo_sem_a_troca(f)


def _conferir(f):
	"""A conta que vale: quem gera o CIOT e o piso, agora. Se mudou, grava e avisa os dois lados, uma vez."""
	if not (f.situacao == "Contratado" or trocou(f)) or _atual(f) or not f.carga or repassado.filho_de(f.name) or dividida.aberta(f) or dividida.com_duas(f):
		return f
	calculo, doc = _piso(f), _carga(f)
	novo = periodo.refazer_o_valor(f, doc, calculo.piso) if periodo.sobe_sozinho(f) else {}  # fora da trava: a prévia do imposto é um serviço
	if novo and trocou(f):  # na estrada o adiantamento já venceu, e o CT-e que saiu só se corrige para mais
		novo = {**novo, "adiantamento": f.adiantamento} if novo["valor"] > flt(f.valor, 2) else {}
	if not novo and (contratado.gera_o_ciot(f), calculo.tabela, calculo.piso) == (f.ciot_quem_gera, f.tabela_do_piso, flt(f.piso, 2)):
		return f
	f, mudou, abaixo = _travado(_refazer_a_conta, f.name, cargas.chave(f), novo)
	_preparar_o_complementar(f)
	avisos = []
	if novo:
		avisos.append((
			"valor-do-contrato", _("Mudou o valor da Viagem do contrato"),
			_("O Frete de {0} passou a {1}. No contrato por período vale o maior entre o preço combinado e o piso da ANTT da rota no dia do CIOT, que agora é {2}.").format(
				_rota(doc), formatos.reais(f.valor), formatos.reais(f.piso)
			),
		))  # fmt: skip
	if mudou:
		avisos.append(("quem-gera", _("Mudou quem gera o CIOT"), _("No Frete de {0}, a conta foi refeita na hora do CIOT. {1}").format(_rota(doc), _(QUEM_GERA[f.ciot_quem_gera]))))
	if abaixo:
		avisos.append((
			"abaixo-do-piso", _("Valor abaixo do piso da ANTT"),
			_("O piso da ANTT do Frete de {0} agora é {1}, e o valor combinado é {2}. O CIOT só sai se a Empresa completar a diferença. Sem o complemento, quem leva pode desistir sem culpa.").format(
				_rota(doc), formatos.reais(f.piso), formatos.reais(f.valor)
			),
		))  # fmt: skip
	for ocasiao, assunto, texto in avisos:
		_avisar([*contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), *contratado.pessoas(f)], "frete", f"{ocasiao}:{f.name}:{f.modified}", assunto, texto, tela=f"frete/carga?c={f.carga}")
	return f


def _refazer_a_conta(frete, carga, novo):
	_travar(carga)
	f = _sem_o_ciot(frete)
	calculo, quem = _piso(f), contratado.gera_o_ciot(f)
	mudou = quem != f.ciot_quem_gera
	f.update(novo)
	abaixo = flt(f.valor, 2) < calculo.piso != flt(f.piso, 2)
	f.update({"ciot_quem_gera": quem, **piso.campos(calculo)})
	_gravar(f)
	auditoria.registrar("CIOT: conta refeita", {"quem_gera": quem, "piso": calculo.piso, "valor": f.valor}, documento=f)
	if novo:
		complementar.valor_mudou(f)
	return f, mudou, abaixo


def _fim_sugerido(f):
	"""O pior caso: sai no fim da janela da coleta, roda com o descanso e espera a janela da entrega acabar."""
	doc = _carga(f)
	doc.eixos = f.eixos
	try:
		minutos = agenda.estrada(doc)
	except frappe.ValidationError:
		frappe.clear_last_message()
		minutos = ceil(f.distancia_km / KM_POR_HORA * 60)
	regras = agenda.regras(f.transportadora, contratado.quem_dirige(f).empregado if f.condutor_cpf else None)
	outro = dividida.outro(f)  # o CIOT da Carga dividida (#117) vale até a última entrega do caminhão
	ultima = max(getdate(d.paradas[-1].janela_fim) for d in (doc, *([_carga(outro)] if outro else [])))
	rodando = getdate(jornada.dirigir(regras, get_datetime(doc.coleta_fim), minutos))
	# A ANTT não aceita mais de 90 dias entre o início e o término (Portaria SUROC 6/2026, art. 14).
	return min(max(rodando, ultima), add_days(getdate(doc.coleta_inicio), ciot_do_emissor.MAXIMO_DIAS))


def _data_de_fim(f, fim):
	if not fim:
		return _fim_sugerido(f)
	try:
		fim = date.fromisoformat(fim)
	except ValueError:
		fim = None
	if not fim or fim < getdate(_carga(f).coleta_inicio):
		frappe.throw(_("Confira a data de fim do CIOT: ela não pode ser antes da coleta."))
	return fim


def _visao(f, lado):
	atual = next(iter(ciots(f.name, "Registrado")), None)
	quem = atual.gerado_por if atual else f.ciot_quem_gera
	v = f.situacao == "Em execução" and frappe.db.get_value("Viagem", {"frete": f.name}, ["situacao", "troca"], as_dict=True)
	parada, trocado = v and v.situacao == "Interrompida", bool(v and v.troca)  # na estrada, com o caminhão antigo ou já com o novo (#110)
	antes, externo, com_o_tac = f.situacao == "Contratado", not f.carga, bool(repassado.filho_de(f.name))
	lado = "Contratante" if externo else lado  # quem registrou digita pelos dois, também depois de trocar o caminhão
	gerando = bool(ciots(f.name, "Gerando"))
	da_dividida = dividida.retrato(f, lado == "Contratante")
	falta = max(flt(flt(f.piso) - flt(f.valor), 2), 0) if (antes or trocado) and not (atual or gerando or com_o_tac) and not externo and (not da_dividida or dividida.cobra_o_piso(f)) else 0
	if atual and quem != lado:
		atual.documento = mascarado(atual.documento)  # o CPF do produtor rural (#123)
	sugerir = (antes or externo or trocado) and not (atual or gerando or com_o_tac) and quem == lado and (not da_dividida or da_dividida["gera_o_ciot"] and not da_dividida["aberta"])  # só quem vai digitar o CIOT espera pelo servidor de rota
	return {
		"name": f.name, "situacao": f.situacao, "lado": lado, "placas": f.placas, "eixos": f.eixos, "faltam": faltam(f),
		"quem_gera": quem, "sou_eu": quem == lado, "ciot": atual, "fim_sugerido": _fim_sugerido(f) if sugerir else None, "documento": _documento(f, quem) if quem == lado else None,
		"a_encerrar": [x for x in ciots(f.name, "A encerrar") if x.gerado_por == lado],
		"a_cancelar": [x for x in ciots(f.name, "A cancelar") if x.gerado_por == lado],
		"gerando": gerando, "app": ciot_gerado.visao(f) if quem == lado == "Contratado" and not com_o_tac else None, "repassado": com_o_tac,
		"valor": f.valor, "piso": f.piso, "piso_da_volta": f.piso_da_volta, "km_da_volta": f.km_da_volta, "falta_para_o_piso": falta, "pode_desistir": falta > 0 and _abaixo_sem_a_troca(f),
		"vale_pedagio": {
			"tipo": f.vale_pedagio, "fornecedor": f.vale_pedagio_fornecedor, "comprovante": f.vale_pedagio_comprovante,
			"valor": flt(f.vale_pedagio_valor),
		},
		"externo": externo, "veiculos": contratado.veiculos(f) if (antes or parada and not com_o_tac) and (externo or lado == "Contratado") else [],
		"troca": v.troca if v else None, "parada": bool(parada), "dividida": da_dividida, "pedagio": f.pedagio,
		"veiculo": f.veiculo, "reboques": frappe.parse_json(f.reboques) or [],
	}  # fmt: skip
