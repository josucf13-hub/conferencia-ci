"""Frete externo (#107): o que o Caminhoneiro fechou fora do app e registra para acompanhar a Viagem e o recebimento.

Não tem Carga: o `Frete` guarda as Paradas e o que se leva, com `carga` e `contratante` vazios, e nasce Contratado. O resto
do Frete lê tudo por `carga.do_frete`. O piso, a agenda e a falta de documento só avisam.

Quem contratou não tem conta: o nome e o CPF ou CNPJ dele são dado de terceiro. Ficam em campos que ninguém lê pela API
genérica, saem só para o dono do Frete, e não vão para aviso, auditoria nem log.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from rota.emissor import ciot as ciot_do_emissor
from rota.frete import agenda, cadastro, carga as cargas, ciot as ciots, contratacao, contratado, despesa, divisao as divisoes, guarda, mesma_pessoa, papel, periodo, piso, trajeto, volta_vazia
from rota.frete.carga import Num
from rota.frete.contratacao import _gravar, _travado, _travar
from rota.nucleo import auditoria, formatos
from rota.nucleo.documentos import documento_valido, so_digitos, so_documento

DOCTYPE = "Frete"
MODALIDADE = "Externo"
PRAZO_ACEITO = 365  # dias úteis: acima dos 30 da lei o app avisa e registra o que foi combinado
SEM_CIOT = "Falta o CIOT. Peça a quem contratou, que é quem gera: ele é obrigatório no MDF-e."
VALE_PEDAGIO = "O Vale-Pedágio é obrigação de quem contratou. Se a rota tem pedágio, peça antes de sair."
SEM_ROTA = "O app não conseguiu medir a rota agora, e por isso não conferiu o piso da ANTT nem a sua agenda."


@frappe.whitelist()
def abrir(frete: str | None = None):
	"""Os caminhões, para registrar; com o `frete`, também ele, com o documento de quem contratou. Só para quem registrou."""
	eu = _caminhoneiro()
	f = _meu(frete, eu) if frete else None
	return {
		"veiculos": contratado.veiculos(contratado.de(eu)),
		"frete": f and {
			**contratacao._visao(f, eu), "contratante_documento": frappe.db.get_value(DOCTYPE, f.name, "externo_documento"),
			"paradas": [{"municipio": p.municipio, "uf": p.uf} for p in f.paradas],
		},
	}


@frappe.whitelist(methods=["POST"])
def registrar(
	nome: str, documento: str, paradas: list | str, tipo_carga: str, produto: str, peso_kg: Num, valor: Num, quem_paga: str,
	forma_de_pagamento: str, prazo_dias_uteis: Num = 0, ncm: str | None = None, ciot: str | None = None, veiculo: str | None = None,
	reboques: list | str | None = None, divisao: list | str | None = None, conferir: Num = 0,
):  # fmt: skip
	"""{"frete", "avisos"}: o Frete já Contratado, com a Viagem, e o que a pessoa precisa saber. `divisao`: com várias coletas ou
	entregas (#115), o peso de cada coleta para cada entrega, com o ajuste do valor e o motivo, se houver. Com `conferir`, nada se
	registra: sai {"divisao", "avisos"}, como o valor se divide e o que falta para o piso."""
	eu = _caminhoneiro()
	c = contratado.de(eu)
	nome, documento, numero = " ".join(nome.split()), so_documento(documento), so_digitos(ciot)
	if not 2 <= len(nome) <= 140:
		frappe.throw(_("Escreva o nome de quem contratou."))
	if not documento_valido(documento):
		frappe.throw(_("Confira o CPF ou o CNPJ de quem contratou."))
	if (ciot or "").strip() and not ciot_do_emissor.digitado(numero, documento):
		frappe.throw(_("O CIOT tem 12 números. Confira, ou deixe em branco e informe depois."))
	if tipo_carga.startswith(cargas.PERIGOSA):
		frappe.throw(_("Carga perigosa ainda não é atendida pelo app. Este Frete não foi registrado."))
	paradas, conjunto = cargas._paradas(paradas), contratado.conjunto(c, veiculo, reboques)
	cargas._tipo_e_eixos(tipo_carga, conjunto.eixos)
	linhas = divisoes.montar(paradas, divisao, conjunto.eixos)
	combinado = _combinado(produto, ncm, cargas._peso(peso_kg, linhas), valor, quem_paga, forma_de_pagamento, prazo_dias_uteis)
	f = frappe.new_doc(DOCTYPE)
	f.update({
		"situacao": "Contratado", "modalidade": MODALIDADE, **contratado.campos(c), "contratado_em": now_datetime(), **conjunto, **combinado,
		"condutor_cpf": contratado.condutor(c), "tipo_carga": tipo_carga, "externo_nome": nome, "externo_documento": documento,
		"ciot_quem_gera": "Contratante", "adiantamento": 0, "paradas": paradas, "divisao": divisoes.dividir(combinado["valor"], linhas),
		# Vazios, e não None: no None o Frappe poria o que a pessoa logada tem.
		"carga": "", "contratante": "", "transportadora": "", "mesma_pessoa": mesma_pessoa.no_externo(contratado.por_documento(documento), c),
	})  # fmt: skip
	avisos = _medir(f)
	if cint(conferir):
		return {"divisao": divisoes.visao(f), "avisos": avisos}
	f.update(contratado.total(c, cargas.do_externo(f), f.valor))
	f = _travado(_registrar, f)
	if numero:
		ciots.registrar(f.name, numero, f.placas)
	return {"frete": contratacao._visao(frappe.get_doc(DOCTYPE, f.name), eu), "avisos": [*avisos, *_faltam(f, c, numero)]}


def _registrar(f):
	# A trava é a de toda contratação: o Frete que se fecha agora com o mesmo CPF precisa enxergar este na agenda.
	_travar(None, f.condutor_cpf, [f.veiculo, *frappe.parse_json(f.reboques)])
	quem = frappe.db.get_value("Empresa", {"cnpj": f.externo_documento}) if len(f.externo_documento) == 14 else None
	periodo.exigir_livre(f, quem or "")  # o Frete por fora também quebra a reserva do contrato por período (#116)
	f = frappe.copy_doc(f)  # a transação pode se repetir, e o documento só se insere uma vez
	_gravar(f)
	contratacao._criar_viagem(f, f)
	auditoria.registrar("Frete externo registrado", {"valor": f.valor, "piso": f.piso, "eixos": f.eixos}, documento=f)
	return f


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: o Frete externo é só da pessoa, e o contratante dele nem tem conta: sai inteiro, com as fotos
	e todas as despesas. A Nota autorizada fica, pela guarda legal, e o Frete com processo em andamento também (#124)."""
	donos = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	if donos:
		apagar_de(donos)


def apagar_de(caminhoneiros):
	meus = {"caminhoneiro": ["in", caminhoneiros]}
	despesa.apagar_de_vez(despesa.DOCTYPE, _nomes(despesa.DOCTYPE, meus))
	guarda.apagar(_nomes(DOCTYPE, {**meus, "carga": ["is", "not set"], "processo_em_andamento": 0}))


# --- por dentro ---


def _nomes(doctype, filtros):
	return frappe.db.get_values(doctype, filtros, "name", pluck=True)


def _caminhoneiro():
	eu = papel.ativo()
	if not eu.caminhoneiro:
		frappe.throw(_("Só o Caminhoneiro registra Frete externo."), frappe.PermissionError)
	return eu


def _meu(frete, eu):
	f = papel.achar(DOCTYPE, frete)
	if not f or f.carga or f.caminhoneiro != eu.caminhoneiro:
		frappe.throw(_("Este Frete externo não é seu."), frappe.PermissionError)
	return f


def _combinado(produto, ncm, peso_kg, valor, quem_paga, forma_de_pagamento, prazo_dias_uteis):
	produto, ncm, peso_kg, prazo = produto.strip(), so_digitos(ncm), flt(peso_kg), cint(prazo_dias_uteis)
	if not produto:
		frappe.throw(_("Informe o produto."))
	if ncm and len(ncm) != 8:
		frappe.throw(_("NCM inválido. São 8 números. Se não sabe, deixe em branco."))
	if peso_kg <= 0:
		frappe.throw(_("Informe o peso da carga."))
	if not 0 <= prazo <= PRAZO_ACEITO:
		frappe.throw(_("Informe em quantos dias úteis depois da entrega você recebe. À vista é 0."))
	meta = frappe.get_meta(cargas.DOCTYPE)
	for campo, escolhido in (("quem_paga", quem_paga), ("forma_de_pagamento", forma_de_pagamento)):
		if escolhido not in meta.get_field(campo).options.split("\n"):
			frappe.throw(_("Escolha {0}.").format(meta.get_field(campo).label.lower()))
	return {
		"produto": produto, "ncm": ncm, "peso_kg": peso_kg, "valor": cargas._valor(valor), "quem_paga": quem_paga,
		"forma_de_pagamento": forma_de_pagamento, "prazo_dias_uteis": prazo,
	}  # fmt: skip


def _medir(f):
	"""A rota e o piso, que ficam no Frete. Sem servidor de rota ou sem coeficiente, o Frete segue sem eles."""
	try:
		km = trajeto.distancia(f.paradas, f.eixos)[0]
		# A volta vazia do contêiner (`volta_vazia`), até a coleta. Nos outros tipos o aviso fica só com a ida.
		f.km_da_volta = volta_vazia.da_carga(f.paradas, f.tipo_carga, f.eixos, exigir=False)["km_da_volta"]
		calculo = piso.calcular(f.tipo_carga, f.eixos, km, km_da_volta=f.km_da_volta)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return [_(SEM_ROTA)]
	f.update({"distancia_km": km, "km_do_valor": km, "eixos_do_valor": f.eixos, **piso.campos(calculo)})
	if f.valor >= calculo.piso:
		return []
	return [_("O valor de {0} está abaixo do piso mínimo da ANTT para esta rota e este caminhão: {1} ({2}). O Frete foi registrado assim mesmo.").format(
		formatos.reais(f.valor), formatos.reais(calculo.piso), cargas._conta(km, calculo)
	)]  # fmt: skip


def _faltam(f, c, ciot):
	avisos = []
	try:
		if f.distancia_km and (bloqueio := agenda.situacao(c, cargas.do_externo(f))):
			avisos.append(bloqueio["motivo"])
	except frappe.ValidationError:
		frappe.clear_last_message()
		avisos.append(_("O app não conseguiu conferir a sua agenda agora."))
	if f.prazo_dias_uteis > cargas.PRAZO_MAXIMO:
		avisos.append(_("O prazo combinado passa dos 30 dias úteis da lei (Lei 13.703, art. 7º, § 12)."))
	faltam = [v["nome"] for v in cadastro.situacao(c.caminhoneiro)["validacoes"] if v["situacao"] != cadastro.EM_ORDEM]
	if faltam:
		avisos.append(_("Falta deixar em ordem: {0}. Veja na tela Frete.").format(", ".join(faltam)))
	return [*avisos, *([] if ciot else [_(SEM_CIOT)]), _(VALE_PEDAGIO), *contratado.avisos(c)]
