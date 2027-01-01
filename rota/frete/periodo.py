"""Contrato por período (#116): a Empresa reserva um caminhão do Contratado, com preço por km ou por rota.

A Empresa propõe, o Contratado aceita com o caminhão que escolhe, e o contrato fica Ativo até o fim do período ou até o aviso
de um dos lados. Cada Carga da Empresa no contrato vira Frete direto, por `contratacao._fechar`, com CIOT, piso e pagamento
próprios. O valor de cada Viagem é o maior entre o preço combinado e o piso da rota, refeito no dia do CIOT (`ciot._conferir`).

Enquanto Ativo, nenhuma outra Empresa contrata o caminhão: todo Frete que recebe um caminhão passa por `exigir_livre`,
dentro da trava do Veículo. A mesma linha é travada por quem aceita o contrato e por quem aceita a troca.
"""

from datetime import date

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime

from rota.emissor.liberacao import UFS
from rota.frete import agenda, carga as cargas, contratacao, contratado, divisao as divisoes, moderacao, papel, piso, ponto, tabela_da_estadia
from rota.frete.carga import Num
from rota.nucleo import auditoria, avisos, formatos, jobs

DOCTYPE = "Contrato por Periodo"
PROPOSTO, ATIVO, ENCERRADO = "Proposto", "Ativo", "Encerrado"
CONTRATANTE, CONTRATADO = "Contratante", "Contratado"
KM, ROTA = "Km", "Rota"
DIAS_DE_AVISO = 3  # o padrão de Parametros do Frete, no site que ainda não o gravou
FIM, AVISO, RECUSADA, RETIRADA, SEM_RESPOSTA, CONTA = (
	"Fim do período", "Aviso de um dos lados", "Proposta recusada", "Proposta retirada", "Proposta sem resposta", "Conta excluída",
)  # fmt: skip
# Rascunho até o jurídico confirmar: a reserva com exclusividade pode ser lida como a do art. 4º, § 1º, da Lei 11.442/2007.
TERMOS = (
	"Do aceite até o contrato terminar, este caminhão só pega Frete desta Empresa. Os outros caminhões do Contratado continuam livres.",
	"Cada Carga da Empresa vira um Frete direto, sem candidatura, com CIOT e pagamento próprios.",
	"Em cada Viagem vale o maior entre o preço combinado e o piso da ANTT da rota no dia do CIOT.",
	"Trocar o caminhão precisa do aceite da Empresa.",
	"Qualquer lado encerra antes, sem multa, com aviso de {0}. Os Fretes já fechados vão até o fim.",
)
DO_CAMINHAO = ("veiculo", "reboques", "placas", "eixos")
SEM_TROCA = dict.fromkeys(("troca_veiculo", "troca_reboques", "troca_placas", "troca_eixos"))


# --- a proposta ---


@frappe.whitelist(methods=["POST"])
def propor(
	documento: str, inicio: str, fim: str, eixos: Num, veiculo_exigido: str, preco_por: str, forma_de_pagamento: str,
	prazo_dias_uteis: Num, adiantamento: Num | None = None, valor_km: Num | None = None, rotas: list | str | None = None,
):  # fmt: skip
	"""A Empresa propõe a um Contratado, pelo CPF ou CNPJ. `adiantamento` é a parte do valor de cada Viagem, em %."""
	eu = cargas._publicador()
	c = contratacao.convidado(frappe._dict(empresa=eu.empresa), documento)
	contratacao._exigir_sem_bloqueio(frappe._dict(empresa=eu.empresa), c, pela_empresa=True)
	x = frappe.get_doc({
		"doctype": DOCTYPE, "situacao": PROPOSTO, "contratante": eu.empresa, **contratado.campos(c),
		"proposto_por": frappe.db.get_value("Pessoa", {"usuario": frappe.session.user}),
		"aviso_dias": cint(frappe.get_cached_doc("Parametros do Frete").aviso_do_contrato) or DIAS_DE_AVISO,
		**_periodo(inicio, fim), **_do_veiculo(eixos, veiculo_exigido), **_preco(preco_por, valor_km, rotas),
		**_pagamento(forma_de_pagamento, prazo_dias_uteis, adiantamento),
	})  # fmt: skip
	contratacao._gravar(x)
	auditoria.registrar("Contrato por período proposto", {"inicio": str(x.inicio), "fim": str(x.fim)}, documento=x)
	_avisar(x, CONTRATADO, "convite", _("Proposta de contrato por período"), _("Uma Empresa quer reservar um caminhão seu de {0} a {1}. Leia e responda em Contratos por período.").format(formatos.data(x.inicio), formatos.data(x.fim)))
	return _visao(x, CONTRATANTE)


@frappe.whitelist(methods=["POST"])
def aceitar(contrato: str, veiculo: str | None = None, reboques: list | str | None = None):
	"""O Contratado aceita com o caminhão que vai ficar reservado."""
	x = _meu(contrato, CONTRATADO)
	contratacao._exigir_que_possa(x)
	conjunto = contratado.conjunto(x, veiculo, reboques)
	_exigir_os_eixos(x, conjunto)
	x = contratacao._travado(_aceitar, x.name, conjunto)
	_avisar(x, CONTRATANTE, "convite", _("Contrato por período aceito"), _("O contrato de {0} a {1} foi aceito. Publique as Cargas nele: cada uma vira Frete direto.").format(formatos.data(x.inicio), formatos.data(x.fim)))
	return _visao(x, CONTRATADO)


def _aceitar(contrato, conjunto):
	x = _travar(contrato, [conjunto.veiculo], PROPOSTO)
	contratacao._exigir_sem_bloqueio(frappe._dict(empresa=x.contratante), x)
	_exigir_reservavel(x, conjunto)
	x.update({"situacao": ATIVO, "aceito_em": now_datetime(), **_reservado(conjunto)})
	contratacao._gravar(x)
	auditoria.registrar("Contrato por período aceito", {"placas": x.placas}, documento=x)
	return x


# --- encerrar ---


@frappe.whitelist(methods=["POST"])
def encerrar(contrato: str, situacao: str | None = None):
	"""Qualquer lado. A proposta acaba na hora; o contrato Ativo, depois do aviso. Os Fretes fechados não mudam. `situacao` é a
	que a tela mostrou: retirar a proposta não encerra o contrato que o outro lado acabou de aceitar."""
	x = _meu(contrato)
	lado = x.flags.lado
	x = contratacao._travado(_encerrar, x.name, lado, situacao)
	outro = CONTRATADO if lado == CONTRATANTE else CONTRATANTE
	if x.situacao == ENCERRADO:
		texto = _("A Empresa retirou a proposta de contrato por período.") if lado == CONTRATANTE else _("A proposta de contrato por período foi recusada. Você pode propor a outro Contratado.")
		_avisar(x, outro, "convite", _("A proposta de contrato acabou"), texto)
	else:
		quem = _("A Empresa") if lado == CONTRATANTE else _("O Contratado")
		_avisar(x, outro, "frete", _("O contrato por período vai terminar antes"), _("{0} encerrou o contrato por período, sem multa. Ele vale até {1}. Os Fretes já fechados vão até o fim.").format(quem, formatos.data_hora(x.termina_em)))
	return _visao(x, lado)


def _encerrar(contrato, lado, vista):
	x = _travar(contrato, (), PROPOSTO, ATIVO)
	if vista and x.situacao != vista:
		frappe.throw(_("Este contrato já foi respondido. Atualize a tela."))
	if x.situacao == PROPOSTO:
		x.update({"situacao": ENCERRADO, "motivo": RETIRADA if lado == CONTRATANTE else RECUSADA, "termina_em": now_datetime()})
	else:
		if x.aviso_de:
			frappe.throw(_("O aviso já foi dado. O contrato vale até {0}.").format(formatos.data_hora(x.termina_em)))
		x.update({"aviso_de": lado, "termina_em": min(get_datetime(x.termina_em), add_days(now_datetime(), x.aviso_dias))})
	contratacao._gravar(x)
	auditoria.registrar("Contrato por período: encerrado antes" if x.aviso_de else x.motivo, {"termina_em": str(x.termina_em)}, documento=x)
	return x


# --- trocar o caminhão ---


@frappe.whitelist(methods=["POST"])
def pedir_troca(contrato: str, veiculo: str, reboques: list | str | None = None):
	"""O Contratado pede outro caminhão. O de agora continua reservado até a Empresa aceitar."""
	x = _meu(contrato, CONTRATADO)
	conjunto = contratado.conjunto(x, veiculo, reboques)
	_exigir_os_eixos(x, conjunto)
	x = contratacao._travado(_pedir_troca, x.name, conjunto)
	_avisar(
		x, CONTRATANTE, "frete", _("O Contratado quer trocar o caminhão do contrato"),
		_("No contrato por período, o Contratado quer trocar o caminhão {0} por {1} ({2} eixos). Aceite ou recuse em Contratos por período.").format(formatos.placas(x.placas), formatos.placas(x.troca_placas), x.troca_eixos),
		_("O Contratado quer trocar o caminhão do contrato por período. Aceite ou recuse em Contratos por período."),
	)  # fmt: skip
	return _visao(x, CONTRATADO)


def _pedir_troca(contrato, conjunto):
	x = _travar(contrato, [conjunto.veiculo], ATIVO)
	_exigir_reservavel(x, conjunto)
	if (x.placas, x.eixos) == (conjunto.placas, conjunto.eixos):
		frappe.throw(_("Este já é o caminhão do contrato."))
	x.update({f"troca_{k}": conjunto[k] for k in DO_CAMINHAO})
	contratacao._gravar(x)
	auditoria.registrar("Contrato por período: troca de caminhão pedida", {"de": x.placas, "para": x.troca_placas}, documento=x)
	return x


@frappe.whitelist(methods=["POST"])
def responder_troca(contrato: str, placas: str, aceita: Num):
	"""A Empresa aceita ou recusa o caminhão `placas`, o que ela viu na tela."""
	x = _meu(contrato, CONTRATANTE)
	x = contratacao._travado(_responder_troca, x.name, [x.veiculo, x.troca_veiculo], placas, cint(aceita))
	if cint(aceita):
		texto = _("A Empresa aceitou, e o caminhão do contrato por período agora é {0}. Num Frete já fechado, troque também o caminhão no Detalhe da Carga, se for levar com ele.").format(formatos.placas(x.placas))
	else:
		texto = _("A Empresa não aceitou a troca. O caminhão do contrato por período continua {0}.").format(formatos.placas(x.placas))
	_avisar(x, CONTRATADO, "frete", _("Resposta à troca do caminhão"), texto, _("A Empresa respondeu ao pedido de troca do caminhão do contrato por período. Veja no app."))
	return _visao(x, CONTRATANTE)


def _responder_troca(contrato, veiculos, placas, aceita):
	x = _travar(contrato, [v for v in veiculos if v], ATIVO)
	if not x.troca_veiculo or x.troca_veiculo not in veiculos or x.troca_placas != placas:
		frappe.throw(_("Este pedido de troca não vale mais. Atualize a tela."))
	antes = x.placas
	if aceita:
		conjunto = contratado.conjunto(x, x.troca_veiculo, x.troca_reboques)
		if (conjunto.placas, conjunto.eixos) != (x.troca_placas, x.troca_eixos):
			frappe.throw(_("O cadastro deste caminhão mudou. O Contratado precisa pedir a troca de novo."))
		_exigir_reservavel(x, conjunto)
		x.update(_reservado(conjunto))
	x.update(SEM_TROCA)
	contratacao._gravar(x)
	auditoria.registrar("Contrato por período: troca de caminhão {0}".format("aceita" if aceita else "recusada"), {"de": antes, "para": placas}, documento=x)
	return x


# --- cada Carga vira Frete direto ---


@frappe.whitelist(methods=["POST"])
def calcular_valor(
	contrato: str, paradas: list | str, tipo_carga: str, volta_vazia: str | None = None, volta_contratada: Num | None = None, volta_cep: str | None = None,
):  # fmt: skip
	"""O valor desta Viagem pelo contrato e de onde ele vem, para a Empresa ver antes de fechar. Nada é gravado."""
	x = _em_uso(contrato, cargas._publicador())
	paradas = cargas._paradas(paradas)
	_exigir_no_periodo(x, paradas)
	tipo_carga, eixos = cargas._tipo_e_eixos(tipo_carga, x.eixos)
	calculo = cargas._piso_da_rota(paradas, tipo_carga, eixos, cargas._volta(paradas, tipo_carga, eixos, volta_vazia, volta_contratada, volta_cep, exigir=False))
	return {**_valor(x, paradas, calculo["distancia_km"], calculo["piso"]), **{k: calculo[k] for k in ("piso", "piso_da_volta", "km_da_volta", "destino_da_volta")}, "explicacao": _explicar(x, paradas, calculo)}


@frappe.whitelist(methods=["POST"])
def publicar(
	contrato: str, paradas: list | str, tipo_carga: str, produto: str, ncm: str, peso_kg: Num, quem_paga: str,
	seguro_proprio: Num = 0, seguro_apolice: str | None = None, estadia_tonelada_hora: Num | None = None,
	divisao: list | str | None = None, volta_vazia: str | None = None, volta_contratada: Num | None = None, volta_cep: str | None = None,
	id_local: str | None = None,
):  # fmt: skip
	"""{"carga", "frete", "motivo"}: a Carga nasce já com o Frete. Se ele não fechou, `motivo` diz por que, e a Carga espera
	em Minhas Cargas, fora do Mural, para fechar depois (`fechar`)."""
	eu = cargas._publicador()
	if repetida := cargas.ja_publicada(id_local, eu):
		frete = frappe.db.get_value(contratacao.DOCTYPE, {"carga": repetida.name, "situacao": ["!=", "Cancelado"]})
		return {"carga": repetida.name, "frete": frete, "motivo": None} if frete else _fechar(repetida, _em_uso(contrato, eu))
	moderacao.exigir_quem_age(eu.empresa)
	x = _em_uso(contrato, eu)
	paradas = cargas._paradas(paradas)
	_exigir_no_periodo(x, paradas)
	tipo_carga, eixos = cargas._tipo_e_eixos(tipo_carga, x.eixos)
	linhas = divisoes.montar(paradas, divisao, eixos)
	volta = cargas._volta(paradas, tipo_carga, eixos, volta_vazia, volta_contratada, volta_cep)
	calculo = cargas._piso_da_rota(paradas, tipo_carga, eixos, volta)
	valor = _valor(x, paradas, calculo["distancia_km"], calculo["piso"])
	campos = cargas._campos(
		veiculo_exigido=x.veiculo_exigido, produto=produto, ncm=ncm, peso_kg=cargas._peso(peso_kg, linhas), quem_paga=quem_paga, modalidade=cargas.POR_PERIODO, contrato=x.name,
		forma_de_pagamento=x.forma_de_pagamento, prazo_dias_uteis=x.prazo_dias_uteis, seguro_proprio=seguro_proprio,
		seguro_apolice=seguro_apolice, estadia_tonelada_hora=estadia_tonelada_hora, **valor,
	)  # fmt: skip
	doc = frappe.get_doc({
		"doctype": cargas.DOCTYPE, "empresa": eu.empresa, "situacao": "Publicada", "publicada_em": now_datetime(),
		"publicado_por": frappe.db.get_value("Pessoa", {"usuario": frappe.session.user}), "tipo_carga": tipo_carga, "eixos": eixos, "id_local": id_local or None,
		"paradas": paradas, "distancia_km": calculo["distancia_km"], "distancia_fonte": calculo["distancia_fonte"], "piso": calculo["piso"],
		"piso_da_volta": calculo["piso_da_volta"], "tabela_do_piso": calculo["tabela"], **volta, **campos, "divisao": divisoes.dividir(valor["valor"], linhas),
	})  # fmt: skip
	cargas._gravar(doc)
	auditoria.registrar("Carga publicada", {"valor": doc.valor, "piso": doc.piso}, documento=doc)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a Carga fica, mesmo que o Frete não feche logo abaixo
	return _fechar(doc, x)


@frappe.whitelist(methods=["POST"])
def fechar(carga: str):
	"""O Frete direto da Carga do contrato que ainda não fechou, ou que voltou de um cancelamento, com a conta de agora."""
	eu = cargas._publicador()
	doc = cargas._da_empresa(carga, eu)
	if not doc.contrato:
		frappe.throw(_("Esta Carga não é de um Contrato por período."))
	x = _em_uso(doc.contrato, eu)
	_exigir_no_periodo(x, doc.paradas)
	km = contratacao._distancia(doc, x.eixos)
	calculo = piso.calcular(doc.tipo_carga, x.eixos, km, km_da_volta=doc.km_da_volta)
	return _fechar(contratacao._travado(_acertar, doc.name, {
		"eixos": x.eixos, "distancia_km": km, **piso.campos(calculo), **_valor(x, doc.paradas, km, calculo.piso),
	}), x)  # fmt: skip


def _acertar(carga, campos):
	contratacao._travar(carga)
	doc = contratacao._aberta(carga)
	doc.update(campos)
	cargas._gravar(doc)
	return doc


def _fechar(doc, x):
	try:
		frete = contratacao._fechar(doc, x, doc.valor, x.veiculo, x.reboques, pela_empresa=True)
	except frappe.ValidationError as motivo:
		if isinstance(motivo, agenda.AgendaBloqueada):
			contratacao.agenda_nao_deixou(x, doc, motivo)
			motivo = _(contratacao.SEM_CONTRATADO)
		else:
			frappe.clear_last_message()
			frappe.db.rollback()
		return {"carga": doc.name, "frete": None, "motivo": str(motivo)}
	_avisar(
		x, CONTRATADO, "candidatura", _("Carga nova no seu contrato por período"),
		_("A Carga de {0} virou Frete no seu contrato por período, por {1}, com coleta a partir de {2}. Veja em Meus Fretes.").format(
			contratacao._rota(doc), formatos.reais(frete.valor), formatos.data_hora(doc.coleta_inicio)
		), ocasiao=frete.name, tela="frete/fretes",
	)  # fmt: skip
	return {"carga": doc.name, "frete": frete.name, "motivo": None}


# --- os dois lados ---


@frappe.whitelist()
def meus():
	"""Os contratos de quem está logado, dos dois lados, e os veículos dele, para aceitar ou pedir a troca."""
	eu = papel.ativo()
	nomes = frappe.get_list(DOCTYPE, pluck="name", order_by="creation desc")
	return {
		"contratos": [_visao(x, _lado(x, eu)) for x in (frappe.get_doc(DOCTYPE, n) for n in nomes)],
		"veiculos": contratado.veiculos(contratado.de(eu)), "pode_propor": bool(eu.empresa),
	}


# --- para o resto do Frete ---


def exigir_livre(conjunto, contratante, contrato=None, pela_empresa=False):
	"""Recusa o caminhão reservado por outra Empresa, e o Frete do `contrato` com outro caminhão que não o dele. Quem chama já
	travou o Veículo. `contratante`: a Empresa, ou vazio quando ela não usa o app."""
	x = _reserva(conjunto.veiculo)
	if x and x.contratante != contratante:
		texto = _("O caminhão {0} está reservado para uma Empresa, por contrato por período, até {1}. Leve com outro caminhão.")
		frappe.throw(_(contratacao.SEM_CONTRATADO) if pela_empresa else texto.format(formatos.placa(_tracao(conjunto.placas)), formatos.data_hora(x.termina_em)))
	do_contrato = contrato and _ativo(contrato)
	if do_contrato and (do_contrato.placas, do_contrato.eixos) != (conjunto.placas, conjunto.eixos):  # mais eixos sobem o piso
		frappe.throw(_("Este Frete é de um contrato por período, e o caminhão dele é {0} ({1} eixos). Para levar com outro, o Contratado pede a troca em Contratos por período, e a Empresa precisa aceitar.").format(formatos.placas(do_contrato.placas), do_contrato.eixos))


def ativo(contrato):
	return bool(contrato and _ativo(contrato))


def exigir_ativo(contrato):
	if not _ativo(contrato):
		frappe.throw(_("Este contrato por período não está ativo. Publique a Carga em outra modalidade."))


def sobe_sozinho(f):
	"""O valor do Frete do contrato acompanha o piso. Se, depois do fim do contrato, o Contratado trocou por um caminhão com
	mais eixos do que a Empresa aceitou, quem decide se completa é ela, como em todo Frete."""
	return bool(f.contrato) and cint(f.eixos) <= cint(frappe.db.get_value(DOCTYPE, f.contrato, "eixos"))


def refazer_o_valor(f, doc, piso_):
	"""O que muda no Frete `f` do contrato com o `piso_` do dia do CIOT; vazio se o valor é o mesmo. `doc` é a Carga."""
	valor = _valor(frappe.get_doc(DOCTYPE, f.contrato), doc.paradas, f.distancia_km, piso_)
	if valor["valor"] == flt(f.valor, 2):
		return {}
	return {**contratado.total(f, doc, valor["valor"]), "adiantamento": valor["adiantamento"], "eixos_do_valor": f.eixos, "km_do_valor": f.distancia_km}


# --- ganchos (hooks.py) ---


def consulta_das_rotas(user=None, doctype=None):
	"""permission_query_conditions da Rota do Contrato: as de quem pode ler o contrato, também pela API genérica."""
	condicao = contratacao.consulta(user, DOCTYPE)
	return f"`tabRota do Contrato`.`parent` in (select `name` from `tabContrato por Periodo` where {condicao})" if condicao else ""


def vencer():
	"""Job de hora em hora: a proposta sem resposta e o contrato que chegou ao fim ficam Encerrados. A reserva já acabou na
	hora certa: quem confere olha `termina_em`."""
	nomes = frappe.get_list(DOCTYPE, {"situacao": ["!=", ENCERRADO], "termina_em": ["<=", now_datetime()]}, pluck="name")
	jobs.um_a_um("Contrato por período não encerrado", nomes, _vencer_e_avisar)


def _vencer_e_avisar(nome):
	if not (x := contratacao._travado(_vencer, nome)):
		return
	if x.motivo == SEM_RESPOSTA:
		_avisar(x, CONTRATANTE, "convite", _("A proposta de contrato acabou"), _("A proposta de contrato por período venceu sem resposta."))
		return
	texto = _("O contrato por período do caminhão {0} terminou. Os Fretes já fechados vão até o fim, e o caminhão está livre para outras Empresas.")
	for lado in (CONTRATANTE, CONTRATADO):
		_avisar(x, lado, "frete", _("O contrato por período terminou"), texto.format(formatos.placa(x.placa)), _("O contrato por período terminou. Os Fretes já fechados vão até o fim."))


def _vencer(contrato):
	x = _travar(contrato)
	if x.situacao == ENCERRADO or get_datetime(x.termina_em) > now_datetime():
		return None
	x.update({"motivo": SEM_RESPOSTA if x.situacao == PROPOSTO else AVISO if x.aviso_de else FIM, "situacao": ENCERRADO})
	contratacao._gravar(x)
	auditoria.registrar("Contrato por período encerrado", {"motivo": x.motivo}, documento=x)
	return x


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: os contratos do Caminhoneiro e os do produtor rural acabam com a conta, e o outro lado sabe."""
	donos = (
		("caminhoneiro", frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True), CONTRATANTE),
		("contratante", contratacao._da_pessoa(emitentes), CONTRATADO),
	)
	for campo, nomes, outro in donos:
		for nome in nomes and frappe.db.get_values(DOCTYPE, {campo: ["in", nomes], "situacao": ["!=", ENCERRADO]}, "name", pluck=True):
			x = frappe.get_doc(DOCTYPE, nome)
			x.update({"situacao": ENCERRADO, "motivo": CONTA, "termina_em": now_datetime(), **SEM_TROCA})
			contratacao._gravar(x)
			auditoria.registrar("Contrato por período encerrado", {"motivo": CONTA}, documento=x)
			avisos.avisar(_pessoas(x, outro), "frete", f"contrato-conta:{x.name}", _("O contrato por período terminou"), _("O outro lado do contrato por período excluiu a conta, e o contrato terminou agora."), tela="frete/contratos")


# --- por dentro ---


def _meu(contrato, so=None):
	"""O contrato, com o lado de quem está logado em `flags.lado`. `so`: o único lado que pode fazer isto."""
	eu = papel.ativo()
	x = papel.abrir(DOCTYPE, contrato)
	x.flags.lado = _lado(x, eu)
	if so and x.flags.lado != so:
		frappe.throw(_("Só a Empresa que propôs faz isto.") if so == CONTRATANTE else _("Só o Contratado faz isto."), frappe.PermissionError)
	return x


def _lado(x, eu):
	return CONTRATANTE if eu.empresa and x.contratante == eu.empresa else CONTRATADO


def _travar(contrato, veiculos=(), *situacoes):
	"""O contrato, lido depois da trava dele e da dos `veiculos`, nesta ordem, se ainda está numa das `situacoes`."""
	frappe.db.sql("select name from `tabContrato por Periodo` where name = %s for update", contrato)
	contratacao._travar(None, None, veiculos)
	x = frappe.get_doc(DOCTYPE, contrato)
	if situacoes and (x.situacao not in situacoes or get_datetime(x.termina_em) <= now_datetime()):
		frappe.throw(_("Este contrato já foi respondido ou terminou. Atualize a tela."))
	return x


def _ativo(contrato):
	filtros = {"name": contrato, "situacao": ATIVO, "termina_em": [">", now_datetime()]}
	return frappe.db.get_value(DOCTYPE, filtros, ["name", "placas", "eixos"], as_dict=True)


def reservado(veiculo):
	"""Alguma Empresa tem este caminhão por contrato, mesmo que seja a da Carga: ele não divide a carga com outra (#117)."""
	return bool(_reserva(veiculo))


def _reserva(veiculo):
	"""O contrato Ativo que reserva este Veículo, ou a mesma placa cadastrada de novo pelo mesmo dono."""
	v = frappe.db.get_value("Veiculo", veiculo, ["placa", "caminhoneiro", "empresa"], as_dict=True)
	achado = frappe.db.sql(
		"""select name, contratante, termina_em from `tabContrato por Periodo` where situacao = %(ativo)s and termina_em > %(agora)s
		and (veiculo = %(veiculo)s or (placa = %(placa)s and ifnull(caminhoneiro, '') = %(caminhoneiro)s and ifnull(transportadora, '') = %(empresa)s))""",
		{"ativo": ATIVO, "agora": now_datetime(), "veiculo": veiculo, "placa": v.placa, "caminhoneiro": v.caminhoneiro or "", "empresa": v.empresa or ""}, as_dict=True,
	)  # fmt: skip
	return achado[0] if achado else None


def _exigir_reservavel(x, conjunto):
	"""Dentro da trava do Veículo: o cadastro ainda é o que a pessoa viu, e nenhum outro contrato reserva o caminhão."""
	if contratado.conjunto(x, conjunto.veiculo, conjunto.reboques) != conjunto:
		frappe.throw(_("O cadastro do caminhão mudou agora. Confira e tente de novo."))
	reserva = _reserva(conjunto.veiculo)
	if reserva and reserva.name != x.name:
		frappe.throw(_("O caminhão {0} já está reservado em outro contrato por período, até {1}.").format(formatos.placa(_tracao(conjunto.placas)), formatos.data_hora(reserva.termina_em)))


def _exigir_os_eixos(x, conjunto):
	if conjunto.eixos < x.eixos_pedidos:
		frappe.throw(_("O contrato pede {0} eixos ({1}), e o seu caminhão com os reboques tem {2}.").format(x.eixos_pedidos, x.veiculo_exigido, conjunto.eixos))


def _em_uso(contrato, eu):
	"""O contrato Ativo da Empresa, com o caminhão ainda igual ao que ela aceitou."""
	x = papel.achar(DOCTYPE, contrato)
	if not x or x.contratante != eu.empresa:
		frappe.throw(_("Este contrato é de outra Empresa."), frappe.PermissionError)
	exigir_ativo(contrato)
	try:
		conjunto = contratado.conjunto(x, x.veiculo, x.reboques)
		igual = (conjunto.placas, conjunto.eixos) == (x.placas, x.eixos)
	except frappe.ValidationError:  # saiu da frota
		frappe.clear_last_message()
		igual = False
	if not igual:
		frappe.throw(_("O Contratado mudou o cadastro do caminhão deste contrato. Ele precisa pedir a troca em Contratos por período, e você aceita ou não."))
	return x


def _exigir_no_periodo(x, paradas):
	inicio = get_datetime(paradas[0].get("janela_inicio"))
	if not get_datetime(x.inicio) <= inicio <= get_datetime(x.termina_em):
		frappe.throw(_("A coleta precisa começar dentro do contrato: de {0} até {1}.").format(formatos.data(x.inicio), formatos.data_hora(x.termina_em)))


def _reservado(conjunto):
	return {**{k: conjunto[k] for k in DO_CAMINHAO}, "placa": _tracao(conjunto.placas), **SEM_TROCA}


def _tracao(placas):
	return placas.split(", ")[0]  # `contratado.conjunto` põe o caminhão primeiro


def _valor(x, paradas, km, piso_):
	"""{valor, adiantamento} de uma Viagem: o maior entre o preço combinado e o piso da rota."""
	valor = max(flt(_combinado(x, paradas, km), 2), flt(piso_, 2))
	return {"valor": valor, "adiantamento": flt(valor * flt(x.adiantamento) / 100, 2)}


def _explicar(x, paradas, calculo):
	"""De onde vem o valor da Viagem, para a Empresa ler antes de fechar."""
	combinado = flt(_combinado(x, paradas, calculo["distancia_km"]), 2)
	if x.preco_por == KM:
		texto = _("O contrato paga {0} por km, e a Viagem tem {1} km.").format(formatos.reais(x.valor_km), formatos.numero(calculo["distancia_km"]))
	else:
		de, para = paradas[0], paradas[-1]
		texto = _("O contrato paga {0} pela rota de {1}/{2} para {3}/{4}.").format(formatos.reais(combinado), de["municipio"], de["uf"], para["municipio"], para["uf"])
		if len(paradas) > 2:
			texto += " " + _("Com várias Paradas, vale a rota da primeira coleta até a última entrega, e parada no meio não soma preço.")
	if combinado < flt(calculo["piso"], 2):
		texto += " " + _("O piso da ANTT do caminho todo é maior, e o valor subiu até ele: {0} ({1}).").format(formatos.reais(calculo["piso"]), calculo["conta"])
	if calculo["piso_da_volta"]:
		texto += " " + _("O piso já soma {0} da volta vazia até {1}, com {2} km.").format(formatos.reais(calculo["piso_da_volta"]), calculo["destino_da_volta"], formatos.numero(calculo["km_da_volta"]))
	return texto


def _combinado(x, paradas, km):
	if x.preco_por == KM:
		return flt(x.valor_km) * flt(km)
	# shortcut: vale a rota da primeira coleta até a última entrega, e parada no meio não soma preço; mudar se o contrato ganhar preço por entrega.
	coleta, entrega = paradas[0], paradas[-1]
	procurada = _chave(coleta.get("municipio"), coleta.get("uf"), entrega.get("municipio"), entrega.get("uf"))
	for r in x.rotas:
		if _chave(r.municipio_origem, r.uf_origem, r.municipio_destino, r.uf_destino) == procurada:
			return r.valor
	frappe.throw(_("O contrato não tem preço para a rota de {0}/{1} para {2}/{3}.").format(coleta.get("municipio"), coleta.get("uf"), entrega.get("municipio"), entrega.get("uf")))


def _chave(de, uf_de, para, uf_para):
	return ponto._so_letras(de), uf_de, ponto._so_letras(para), uf_para


def _periodo(inicio, fim):
	try:
		inicio, fim = date.fromisoformat(inicio), date.fromisoformat(fim)
	except ValueError:
		inicio = None
	if not inicio or inicio < getdate() or fim < inicio:
		frappe.throw(_("Informe o período: o início a partir de hoje, e o fim depois dele."))
	return {"inicio": inicio, "fim": fim, "termina_em": f"{fim} 23:59:59"}


def _do_veiculo(eixos, veiculo_exigido):
	eixos, veiculo_exigido = cint(eixos), (veiculo_exigido or "").strip()
	if not 2 <= eixos <= 9:
		frappe.throw(_("Informe de 2 a 9 eixos."))
	if not veiculo_exigido:
		frappe.throw(_("Informe o veículo exigido."))
	return {"eixos_pedidos": eixos, "veiculo_exigido": veiculo_exigido}


def _preco(preco_por, valor_km, rotas):
	if preco_por == KM:
		if flt(valor_km, 2) <= 0:
			frappe.throw(_("Informe o valor por km."))
		return {"preco_por": KM, "valor_km": flt(valor_km, 2)}
	rotas = frappe.parse_json(rotas) or []
	if preco_por != ROTA or not rotas:
		frappe.throw(_("Informe o preço por km ou pelo menos uma rota com o preço."))
	limpas = []
	for r in rotas:
		cidades = {k: (r.get(k) or "").strip() for k in ("municipio_origem", "municipio_destino")}
		ufs = {k: (r.get(k) or "").strip().upper() for k in ("uf_origem", "uf_destino")}
		if not all(cidades.values()) or not all(uf in UFS for uf in ufs.values()) or flt(r.get("valor"), 2) <= 0:
			frappe.throw(_("Em cada rota, informe o município e a UF da coleta e da entrega, e o valor."))
		limpas.append({**cidades, **ufs, "valor": flt(r["valor"], 2)})
	chaves = {_chave(r["municipio_origem"], r["uf_origem"], r["municipio_destino"], r["uf_destino"]) for r in limpas}
	if len(chaves) < len(limpas):
		frappe.throw(_("A mesma rota aparece duas vezes. Deixe um preço para cada uma."))
	return {"preco_por": ROTA, "rotas": limpas}


def _pagamento(forma, prazo, adiantamento):
	if forma not in frappe.get_meta(DOCTYPE).get_field("forma_de_pagamento").options.split("\n"):
		frappe.throw(_("Escolha a forma de pagamento."))
	if prazo in (None, ""):
		frappe.throw(_("Informe o prazo para quitar cada Viagem, em dias úteis. À vista é 0."))
	if not 0 <= flt(adiantamento) <= 100:
		frappe.throw(_("O adiantamento é uma parte do valor de cada Viagem, de 0 a 100%."))
	return {"forma_de_pagamento": forma, "prazo_dias_uteis": cargas._prazo(prazo), "adiantamento": flt(adiantamento, 2)}


def _pessoas(x, lado):
	return contratado.pessoas_da_empresa(x.contratante, x.proposto_por) if lado == CONTRATANTE else contratado.pessoas(x)


def _avisar(x, lado, tipo, assunto, texto, fora=None, ocasiao=None, tela="frete/contratos"):
	contratacao._avisar(_pessoas(x, lado), tipo, f"contrato:{ocasiao or f'{x.name}:{x.modified}'}", assunto, texto, fora, tela=tela)


def _parado(x, veiculo, reboques):
	"""A capacidade do conjunto e a hora parada pela tabela, que a Empresa vê antes de aceitar o caminhão: a Carga do contrato
	vira Frete direto. A Carga pode combinar mais por hora."""
	do_caminhao = frappe._dict(caminhoneiro=x.caminhoneiro, transportadora=x.transportadora, veiculo=veiculo, reboques=reboques)
	return tabela_da_estadia.parado(contratado.capacidade_de_agora(do_caminhao)) if veiculo else None


def _visao(x, lado):
	dias = _("1 dia") if x.aviso_dias == 1 else _("{0} dias").format(x.aviso_dias)
	campos = [
		"name", "situacao", "motivo", "inicio", "fim", "termina_em", "aviso_dias", "aviso_de", "veiculo_exigido", "eixos_pedidos", "placas", "eixos", "veiculo",
		"troca_placas", "troca_eixos", "preco_por", "valor_km", "forma_de_pagamento", "prazo_dias_uteis", "adiantamento",
	]  # fmt: skip
	return {
		"parado": _parado(x, x.veiculo, x.reboques), "troca_parado": _parado(x, x.troca_veiculo, x.troca_reboques),
		**{k: x.get(k) for k in campos}, "lado": lado, "reboques": frappe.parse_json(x.reboques) or [], "ativo": ativo(x.name),
		"fretes": frappe.get_list(contratacao.DOCTYPE, {"contrato": x.name}, ["name", "carga", "situacao", "valor", "contratado_em"], order_by="creation desc"),
		"rotas": [{k: r.get(k) for k in ("municipio_origem", "uf_origem", "municipio_destino", "uf_destino", "valor")} for r in x.rotas],
		"contratante_nome": frappe.db.get_value("Empresa", x.contratante, "razao_social"),
		"contratado": contratado.perfil(x) if x.aceito_em else contratado.perfil_do_convidado(x),
		"termos": [_(t).format(dias) for t in TERMOS],
	}  # fmt: skip
