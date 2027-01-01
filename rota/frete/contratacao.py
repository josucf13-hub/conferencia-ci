"""Contratar pelo Mural ou por convite (#95): Candidatura, Aceite imediato e Convite viram um Frete Contratado.

Toda contratação passa por `_fechar`: confere o que não precisa de trava (quem pode, o plano, a rota com os eixos reais),
abre uma transação nova, trava a Carga, o CPF de quem dirige e o caminhão, nesta ordem, e só então lê e grava. Como a
trava vem antes de qualquer leitura, o que se lê depois dela já é o que a contratação anterior gravou.

`junto`, em toda ação de quem leva, é o Frete dele que já está no caminhão e com que ele quer dividir (#117).

Toda ação começa por `papel.ativo()`. O Frete e a Candidatura só são gravados pelo servidor (`_gravar`).
"""

from functools import partial

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime, today

from rota.emissor import ciot_da_viagem
from rota.frete import agenda, carga as cargas, contratado, dividida, divisao as divisoes, empregado, empresa_de_teste, limite, mesma_pessoa, moderacao, papel, periodo, piso, prioridade, repassado, repasse, tabela_da_estadia, trajeto
from rota.frete.carga import Num
from rota.nucleo import auditoria, avisos, formatos, jobs, papel_ativo

DOCTYPE = "Frete"
CANDIDATURA = "Candidatura"
CIOT = "CIOT do Frete"
VIAGEM = "Viagem"
# O que `_gravar` aceita: o Frete e o que nasce dele. Outro DocType grava com a permissão de quem está logado.
QUEM_GRAVA_E_O_SERVIDOR = {
	"Frete", "Candidatura", "Viagem", "Registro da Parada", "Recusa da Viagem", "Consulta de Posicao", "Abertura do DACTE",
	"Convite do Recebedor", "Recebedor", "Ocorrencia", "Carga Recusada", "Cancelamento do Frete", "Recurso do Frete", "Estadia",
	"Pagamento do Frete", "Contestacao do Pagamento", "Conta do Contratado", "Avaliacao do Frete", "Contestacao da Reputacao",
	"Contrato por Periodo", "Despesa da Viagem", "Ocorrencia sem Movimento", "Ponto do Trajeto", "File",
}  # fmt: skip
EM_ABERTO = ("Contratado", "Em execução", "Cancelamento pendente")  # contratado e ainda não acabou
RECUSADO_OU_VENCIDO = "Convite recusado ou vencido"
PRAZO_DO_CONVITE = 24  # horas, ou o fim da janela da coleta, se vier antes
TENTATIVAS = 3
INDISPONIVEL = "Esta Carga não está mais disponível."
SEM_CONTRATANTE = "Esta Empresa não pode fechar Frete novo agora."  # o motivo (plano) é só dela
SEM_CONTRATADO = "Este Contratado não pode fechar Frete agora. Escolha outro."  # o motivo é só dele
LISTA = [
	"name", "carga", "situacao", "modalidade", "contratante", "caminhoneiro", "transportadora", "valor", "total",
	"convite_vence_em", "motivo_do_cancelamento", "contratado_em", "vale_pedagio", "mesma_pessoa",
]  # fmt: skip


# --- quem vai levar a Carga ---


@frappe.whitelist(methods=["POST"])
def condicoes(carga: str, veiculo: str | None = None, reboques: list | str | None = None, junto: str | None = None):
	"""O que o Contratado confere antes de se candidatar ou aceitar: pagamento, total, caminhões, seguro e o que impede.

	A agenda conta com o caminhão e os reboques escolhidos.
	"""
	eu = papel.ativo()
	doc = papel.abrir(cargas.DOCTYPE, carga)
	c = contratado.de(eu)
	minha = frappe.db.get_value(CANDIDATURA, {"carga": carga, **_filtro(c)}, ["name", "situacao", "valor"], as_dict=True)
	fechada = contratado.cnta_fechada(c)
	dividir = dividida.condicoes(c, doc, veiculo, reboques, junto)
	doc.flags.junto = dividir and dividir["junto"]
	return {
		"abaixo_do_piso": _abaixo_do_piso(c, doc, veiculo, reboques), "muda_os_eixos": eu.papel != "Operador",  # o servidor recusa o Operador
		"tipo": "Transportadora" if c.transportadora else "Caminhoneiro",
		"impedimento": contratado.impedimento(c),
		"pode_pedir_aviso": fechada,
		"aviso_pedido": fechada and bool(frappe.db.exists("Caminhoneiro", {"name": c.caminhoneiro, "aviso_cnta": 1, "avisado_em": ["is", "not set"]})),
		"avisos": contratado.avisos(c, repasse=bool(doc.carga_pai)), "repasse": repasse.condicoes(doc),
		"agenda": _agenda(c, doc, veiculo, reboques), "empregado": empregado.situacao(doc.empresa, c),
		"mesma_pessoa": mesma_pessoa.aviso(doc.empresa, c),
		"veiculos": contratado.veiculos(c),
		"adiantamento": doc.adiantamento, "prazo_dias_uteis": doc.prazo_dias_uteis, "forma_de_pagamento": doc.forma_de_pagamento,
		**contratado.total(c, doc, doc.valor),
		"candidatura": minha, "dividir": dividir,
	}  # fmt: skip


@frappe.whitelist(methods=["POST"])
def candidatar(carga: str, valor: Num, veiculo: str | None = None, reboques: list | str | None = None, junto: str | None = None):
	"""O Contratado se oferece, pelo valor que viu e com o caminhão que vai usar. De novo, atualiza a Candidatura."""
	c = contratado.de(papel.ativo())
	return _candidatar_se(_no_mural(carga, "Candidatura"), c, valor, veiculo, reboques, junto)


def _candidatar_se(doc, c, valor, veiculo, reboques, junto=None):
	carga = doc.name
	_outra_empresa(doc, c)
	_exigir_que_possa(c)
	conjunto = contratado.conjunto(c, veiculo, reboques)
	exigir_os_eixos(doc, conjunto)
	km = _distancia(doc, conjunto.eixos)
	doc.eixos, doc.flags.junto = conjunto.eixos, junto
	agenda.exigir(c, doc, agenda.preparar(c, doc))
	nome, nova = _travado(_candidatar, carga, c, valor, conjunto, km, junto)
	if nova and not prioridade.esconde_candidatos(doc):  # o e-mail diria à Empresa que há um membro da Entidade (#118)
		_avisar(
			contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "candidatura", nova, _("Candidatura nova"),
			_("Há uma candidatura nova para a Carga de {0}. Veja os candidatos em Minhas Cargas.").format(_rota(doc)), tela="frete/minhas",
		)  # fmt: skip
	return {"name": nome, "situacao": "Enviada", "aviso": _texto_do_piso(c, doc, conjunto, km, valor)}


def _abaixo_do_piso(c, doc, veiculo, reboques):
	"""Com o conjunto escolhido, o que impede de fechar por este valor; None sem conjunto completo, que a tela pede à parte."""
	if not veiculo:
		return None
	try:
		conjunto = contratado.conjunto(c, veiculo, reboques)
		return _texto_do_piso(c, doc, conjunto, _distancia(doc, conjunto.eixos), doc.valor)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return None


def _texto_do_piso(c, doc, conjunto, km, valor):
	calculo = piso.calcular(doc.tipo_carga, conjunto.eixos, km, km_da_volta=doc.km_da_volta)
	if flt(valor, 2) >= calculo.piso or dividida.pode(doc, c):
		return None
	return _("Com {0} eixos, o piso da ANTT é {1}, acima do valor da Carga. A Empresa só fecha com você se subir o valor.").format(conjunto.eixos, formatos.reais(calculo.piso))


def _candidatar(carga, c, valor, conjunto, km, junto):
	_travar(carga)
	doc = _aberta(carga, valor)
	_exigir_sem_bloqueio(doc, c)
	periodo.exigir_livre(conjunto, doc.empresa)
	exigir_outro_caminhao(carga, conjunto)
	if junto:
		dividida.entrar(doc, c, conjunto, junto)
	# A Escolhida é a do caminhão que ele já leva: para outro caminhão da mesma Carga nasce outra (#115).
	existente = frappe.db.get_value(CANDIDATURA, {"carga": carga, "situacao": ["!=", "Escolhida"], **_filtro(c)})
	candidatura = frappe.get_doc(CANDIDATURA, existente) if existente else frappe.new_doc(CANDIDATURA)
	ja_enviada = existente and candidatura.situacao == "Enviada"
	candidatura.update({
		"carga": carga, "contratante": doc.empresa, **contratado.campos(c), "situacao": "Enviada", "valor": doc.valor,
		**conjunto, "distancia_km": km, "junto": junto,
	})  # fmt: skip
	_gravar(candidatura)
	auditoria.registrar("Candidatura enviada", {"valor": doc.valor}, documento=candidatura)
	return candidatura.name, None if ja_enviada else f"candidatura:{candidatura.name}:{candidatura.modified}"


@frappe.whitelist(methods=["POST"])
def retirar(candidatura: str):
	"""O Contratado desiste da Candidatura que ainda não foi escolhida."""
	c = contratado.de(papel.ativo())
	doc = papel.achar(CANDIDATURA, candidatura)
	if not doc or not _e_dele(doc, c):
		frappe.throw(_("Esta Candidatura não é sua."), frappe.PermissionError)
	_travado(_retirar, candidatura, doc.carga)
	return {"name": candidatura, "situacao": "Retirada"}


def _retirar(candidatura, carga):
	_travar(carga)
	doc = frappe.get_doc(CANDIDATURA, candidatura)
	if doc.situacao != "Enviada":
		frappe.throw(_("Esta Candidatura já foi respondida ou retirada."))
	doc.situacao = "Retirada"
	_gravar(doc)
	auditoria.registrar("Candidatura retirada", documento=doc)


@frappe.whitelist(methods=["POST"])
def aceitar(carga: str, valor: Num, veiculo: str | None = None, reboques: list | str | None = None, junto: str | None = None):
	"""Aceite imediato: o primeiro que aceita leva. `valor` é o que a pessoa viu na tela. Quem também está na Empresa que
	contrata (#122) não aprova a si mesmo: se ela tem outro Gestor, o aceite vira Candidatura, e volta {"aprovacao": True}."""
	eu = papel.ativo()
	doc, c = _no_mural(carga, "Aceite imediato"), contratado.de(eu)
	if mesma_pessoa.falta_outro_gestor(doc.empresa, c):
		return {**_candidatar_se(doc, c, valor, veiculo, reboques, junto), "aprovacao": True}
	frete = _fechar(doc, c, valor, veiculo, reboques, junto=junto)
	_avisar(
		contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "candidatura", f"aceita:{frete.name}", _("Carga aceita"),
		_("A Carga de {0} foi aceita e virou Frete. Veja quem vai levar em Minhas Cargas.").format(_rota(doc)) + _da_espera(frete), tela="frete/minhas",
	)  # fmt: skip
	return _visao(frete, eu)


@frappe.whitelist(methods=["POST"])
def responder(frete: str, aceita: Num, valor: Num | None = None, veiculo: str | None = None, reboques: list | str | None = None, junto: str | None = None):
	"""O convidado aceita ou recusa. Recusar não conta contra ele."""
	eu = papel.ativo()
	c = contratado.de(eu)
	convite = papel.achar(DOCTYPE, frete)
	if not convite or not _e_dele(convite, c):
		frappe.throw(_("Este convite não é seu."), frappe.PermissionError)
	_convite_aberto(convite)
	doc = frappe.get_doc(cargas.DOCTYPE, convite.carga)
	if cint(aceita):
		frete = _fechar(doc, c, valor, veiculo, reboques, convite=convite.name, junto=junto)
		ocasiao, assunto, texto = "aceito", _("Convite aceito"), _("O convite para a Carga de {0} foi aceito e virou Frete.")
	else:
		frete = _travado(_encerrar_convite, convite.name, doc.name)
		ocasiao, assunto, texto = "recusado", _("Convite recusado"), _("O convite para a Carga de {0} foi recusado. Convide outro Contratado em Minhas Cargas.")
	_avisar(contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "convite", f"convite-{ocasiao}:{convite.name}", assunto, texto.format(_rota(doc)) + (_da_espera(frete) if cint(aceita) else ""), tela="frete/minhas")
	return _visao(frete, eu)


def _da_espera(frete):
	"""No aceite e no convite quem fecha é o Contratado: é aqui que a Empresa conhece a capacidade."""
	p = tabela_da_estadia.parado(frete.capacidade_kg, frete.estadia_tonelada_hora)
	if not p or not p["por_hora"]:
		return ""
	return " " + _("O conjunto leva {0} t. Depois de {1} horas parado na coleta ou na entrega, cada hora custa {2}. Se a capacidade não está certa, conteste no app, na Viagem, antes de o caminhão sair.").format(
		tabela_da_estadia.toneladas(p["capacidade_kg"]), cint(p["carencia_horas"]), formatos.reais(p["por_hora"])
	)


# --- a Empresa que publicou ---


@frappe.whitelist()
def candidatos(carga: str):
	"""Quem se candidatou: o perfil, os eixos, o piso com eles e o total com imposto de cada um."""
	doc = cargas._da_empresa(carga, cargas._publicador())
	if prioridade.esconde_candidatos(doc):
		return []
	campos = ["name", "situacao", "caminhoneiro", "transportadora", "valor", "eixos", "distancia_km", "veiculo", "reboques"]
	ordem = "name asc" if doc.candidatos_em else "creation asc"  # com prioridade, a ordem de chegada diria quem é membro (#118)
	resposta = []
	for x in frappe.db.get_values(CANDIDATURA, {"carga": carga, "situacao": ["in", ("Enviada", "Escolhida")]}, campos, as_dict=True, order_by=ordem):
		calculo = piso.calcular(doc.tipo_carga, x.eixos, x.distancia_km, km_da_volta=doc.km_da_volta)
		resposta.append({
			"name": x.name, "situacao": x.situacao, "eixos": x.eixos, "perfil": contratado.perfil(x),
			"piso": calculo.piso, "abaixo_do_piso": flt(doc.valor, 2) < calculo.piso and not dividida.pode(doc, x), **contratado.total(x, doc, doc.valor),
			"parado": tabela_da_estadia.parado(contratado.capacidade_de_agora(x), doc.estadia_tonelada_hora),
			"mesma_pessoa": bool(mesma_pessoa.em_comum(doc.empresa, x)),
		})  # fmt: skip
	return resposta


@frappe.whitelist(methods=["POST"])
def escolher(candidatura: str, capacidade_kg: Num | None = None):
	"""A Empresa contrata um candidato. Os outros ficam Recusados. `capacidade_kg` é a que ela viu: a Estadia sai dela."""
	eu = cargas._publicador()
	x = papel.achar(CANDIDATURA, candidatura)
	doc = cargas._da_empresa(x.carga if x else "", eu)
	if x.situacao != "Enviada" or prioridade.esconde_candidatos(doc):
		frappe.throw(_("Esta Candidatura não está mais aberta."))
	if flt(doc.valor, 2) < flt(x.valor, 2):
		frappe.throw(_("O valor da Carga baixou depois desta Candidatura, de {0} para {1}. O candidato precisa se candidatar de novo.").format(formatos.reais(x.valor), formatos.reais(doc.valor)))
	if capacidade_kg is not None and flt(capacidade_kg) != contratado.capacidade_de_agora(x):
		frappe.throw(_("A capacidade do caminhão mudou no cadastro do candidato. Abra os candidatos de novo e confira antes de contratar."))
	outros = frappe.db.get_values(CANDIDATURA, {"carga": doc.name, "situacao": "Enviada", "name": ["!=", x.name]}, ["caminhoneiro", "transportadora"], as_dict=True)
	try:
		frete = _fechar(doc, x, doc.valor, x.veiculo, x.reboques, candidatura=x.name, pela_empresa=True, junto=x.junto)
	except agenda.AgendaBloqueada as motivo:  # a agenda é só dele: a Empresa não vê o motivo, e ele fica sabendo
		agenda_nao_deixou(x, doc, motivo)
		frappe.throw(_(SEM_CONTRATADO))
	_avisar(contratado.pessoas(x), "candidatura", f"escolhido:{frete.name}", _("Você foi escolhido"), _("A sua candidatura para a Carga de {0} foi aceita. Veja em Meus Fretes.").format(_rota(doc)), tela="frete/fretes")
	for outro in outros if frappe.db.get_value(cargas.DOCTYPE, doc.name, "situacao") == "Contratada" else ():  # ainda cabe caminhão (#115)
		_avisar(contratado.pessoas(outro), "candidatura", f"nao-escolhida:{frete.name}", _("Candidatura não escolhida"), _("A Carga de {0} foi fechada com outro Contratado. Há outras no Mural.").format(_rota(doc)), tela="frete/mural")
	return _visao(frete, eu)


def agenda_nao_deixou(x, doc, motivo):
	"""A Empresa fechou, e a agenda de quem dirige barrou: desfaz e avisa só a pessoa. `x`: a Candidatura ou o contrato."""
	frappe.clear_last_message()
	frappe.db.rollback()
	texto = _("A Empresa escolheu você para a Carga de {0}, e o app não fechou o Frete. {1} Você pode pedir a revisão de uma pessoa na tela da Carga.")
	_avisar(  # grava: o aviso fica, mesmo com a recusa de quem chama
		contratado.pessoas(x), "candidatura", f"agenda:{doc.name}:{x.name}:{motivo}", _("A sua agenda não deixou fechar"), texto.format(_rota(doc), str(motivo)),
		texto.format(_rota(doc), _("O motivo está no app, em Avisos.")), tela="frete/avisos",  # o motivo conta os outros Fretes da pessoa
	)  # fmt: skip


@frappe.whitelist(methods=["POST"])
def convidar(carga: str, documento: str):
	"""Oferta da Carga de Convite a um Contratado, pelo CPF ou CNPJ. Um convite aberto para cada caminhão que falta."""
	eu = cargas._publicador()
	doc = cargas._da_empresa(carga, eu)
	if doc.modalidade != "Convite":
		frappe.throw(_("Esta Carga não é de Convite."))
	c = convidado(doc, documento)
	frete = _travado(_convidar, carga, c)
	_avisar(
		contratado.pessoas(c), "convite", f"convite:{frete.name}", _("Você recebeu um convite"),
		_("Uma Empresa convidou você para levar uma Carga de {0}. Responda em Meus Fretes até {1}.").format(
			_rota(doc), formatos.data_hora(frete.convite_vence_em)
		), tela="frete/fretes",
	)  # fmt: skip
	return _visao(frete, eu)


def convidado(doc, documento):
	"""O Contratado com este CPF ou CNPJ, se a Empresa de `doc` pode contratar e ele pode fechar Frete."""
	_exigir_o_plano_da_empresa(doc, pela_empresa=True)
	limite.contar(doc.empresa)
	c = contratado.por_documento(documento)
	if not c:
		frappe.throw(_("Não achamos este CPF ou CNPJ no app. Confira o número ou peça para a pessoa se cadastrar."))
	_outra_empresa(doc, c)
	mesma_pessoa.exigir_outro_gestor(doc.empresa, c)
	if contratado.impedimento(c):
		frappe.throw(_(SEM_CONTRATADO))
	return c


def _convidar(carga, c):
	_travar(carga)
	doc = _aberta(carga)
	_exigir_sem_bloqueio(doc, c, pela_empresa=True)
	if frappe.db.count(DOCTYPE, {"carga": carga, "situacao": "Convidado"}) >= doc.caminhoes - cargas.fechados(carga):
		frappe.throw(_("Já há um convite aberto para esta Carga. Espere a resposta ou o prazo dele acabar."))
	frete = frappe.get_doc({
		"doctype": DOCTYPE, "carga": carga, "situacao": "Convidado", "modalidade": doc.modalidade, "contratante": doc.empresa,
		"convite_vence_em": min(add_to_date(now_datetime(), hours=PRAZO_DO_CONVITE), get_datetime(doc.coleta_fim)), **contratado.campos(c),
	})  # fmt: skip
	_gravar(frete)
	auditoria.registrar("Convite enviado", documento=frete)
	return frete


# --- os dois lados ---


@frappe.whitelist()
def meus(todos: Num = 0):
	"""Os Fretes e os convites de quem está logado, dos dois lados, e as Candidaturas dele. `todos`: também os antigos."""
	from rota.frete import lista  # ele importa este módulo

	eu = papel.ativo()
	deles, antigos = lista.dos_fretes(LISTA, todos)
	fretes = [_visao(f, eu) for f in deles]
	campos = ["name", "carga", "situacao", "valor"]
	minhas = frappe.get_list(CANDIDATURA, _filtro(contratado.de(eu)), campos, order_by="creation desc")
	return {"fretes": fretes, "candidaturas": [{**x, **_da_carga(x.carga)} for x in minhas], "antigos": antigos}


@frappe.whitelist()
def da_carga(carga: str):
	"""Os Fretes desta Carga que a pessoa pode ver, do mais novo ao mais antigo, com quem leva e o combinado."""
	eu = papel.ativo()
	nomes = frappe.get_list(DOCTYPE, {"carga": carga}, pluck="name", order_by="creation desc")
	return [_visao(frappe.get_doc(DOCTYPE, n), eu) for n in nomes]


# --- ganchos (hooks.py) ---


def consulta(user=None, doctype=None):
	"""permission_query_conditions do Frete e da Candidatura: a Empresa contratante e o Contratado, e mais ninguém."""
	usuario = user or frappe.session.user
	if papel._da_equipe(usuario):
		return ""
	eu = papel.quem(usuario)
	if not eu:
		return "1 = 0"
	if eu.caminhoneiro:
		return f"`tab{doctype}`.`caminhoneiro` = {frappe.db.escape(eu.caminhoneiro)}"
	empresa = frappe.db.escape(eu.empresa)
	contratante = f"`tab{doctype}`.`contratante` = {empresa}"
	if doctype == CANDIDATURA:  # com prioridade de Entidade, a hora da Candidatura diria quem é membro: só pela tela (#118)
		contratante += " and `tabCandidatura`.`carga` not in (select `name` from `tabCarga` where `candidatos_em` is not null)"
	return f"(({contratante}) or `tab{doctype}`.`transportadora` = {empresa})"


def pode(doc, ptype=None, user=None):
	"""has_permission do Frete e da Candidatura."""
	usuario = user or frappe.session.user
	if papel._da_equipe(usuario):
		return True
	eu = papel.quem(usuario)
	if not eu:
		return False
	if eu.caminhoneiro:
		return doc.caminhoneiro == eu.caminhoneiro
	if doc.transportadora == eu.empresa:
		return True
	com_prioridade = doc.doctype == CANDIDATURA and frappe.db.get_value(cargas.DOCTYPE, doc.carga, "candidatos_em")
	return doc.contratante == eu.empresa and not com_prioridade


def pendencias_da_exclusao(pessoa, emitentes):
	"""rota_pendencias_da_exclusao: o Caminhoneiro (#124) e o produtor rural (#123) só excluem a conta depois dos Fretes deles."""
	pendencias = []
	caminhoneiros = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	if caminhoneiros and (seus := frappe.db.count(DOCTYPE, {"caminhoneiro": ["in", caminhoneiros], "situacao": ["in", EM_ABERTO]})):
		pendencias.append(_("Você tem {0} Frete em aberto. Termine a Viagem ou cancele o Frete em Meus Fretes para excluir a conta.").format(seus))
	abertos = sum(frappe.db.count(DOCTYPE, {"contratante": e, "situacao": ["in", ("Convidado", *EM_ABERTO)]}) for e in _da_pessoa(emitentes))
	if abertos:
		pendencias.append(_("Você tem {0} Frete em aberto como contratante. Espere ele terminar para excluir a conta.").format(abertos))
	return pendencias


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: as Cargas abertas do produtor rural saem do Mural de vez."""
	for empresa in _da_pessoa(emitentes):
		for nome in frappe.db.get_values(cargas.DOCTYPE, {"empresa": empresa, "situacao": ["in", cargas.ABERTAS]}, "name", pluck=True):
			doc = frappe.get_doc(cargas.DOCTYPE, nome)
			doc.situacao = "Cancelada"
			cargas._gravar(doc)
			auditoria.registrar("Carga cancelada com a conta", documento=doc)


def _da_pessoa(emitentes):
	"""A Empresa do produtor rural: a única cujo Emitente é da pessoa."""
	return frappe.db.get_values("Empresa", {"emitente": ["in", emitentes]}, "name", pluck=True) if emitentes else []


def vencer():
	"""Job de hora em hora: o convite sem resposta no prazo vira Cancelado sem culpa, e a Candidatura cai com a Carga vencida."""
	convites = frappe.get_list(DOCTYPE, {"situacao": "Convidado", "convite_vence_em": ["<", now_datetime()]}, ["name", "carga"], as_list=True)
	jobs.um_a_um("Convite não vencido", convites, _vencer_o_convite)
	jobs.um_a_um("Candidatura não vencida", frappe.get_list(CANDIDATURA, {"situacao": "Enviada"}, ["name", "carga"], as_list=True), _vencer_a_candidatura)


def _vencer_o_convite(convite):
	nome, carga = convite
	if _travado(_encerrar_convite, nome, carga):
		doc = frappe.get_doc(cargas.DOCTYPE, carga)
		_avisar(
			contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "convite", f"convite-vencido:{nome}", _("Convite vencido"),
			_("O convite para a Carga de {0} venceu sem resposta. Convide outro Contratado em Minhas Cargas.").format(_rota(doc)), tela="frete/minhas",
		)  # fmt: skip


def _vencer_a_candidatura(candidatura):
	nome, carga = candidatura
	if frappe.db.get_value(cargas.DOCTYPE, carga, "situacao") in ("Vencida", "Cancelada"):
		doc = frappe.get_doc(CANDIDATURA, nome)
		doc.situacao = "Vencida"
		_gravar(doc)


# --- fechar o Frete ---


def _fechar(doc, c, valor, veiculo, reboques, candidatura=None, convite=None, pela_empresa=False, junto=None):
	"""O Frete Contratado. `valor` é o que quem aceita viu; se mudou no meio do caminho, ele confere de novo."""
	valor = flt(valor, 2)
	_outra_empresa(doc, c)
	_exigir_o_plano_da_empresa(doc, pela_empresa)
	if pela_empresa and contratado.impedimento(c):
		frappe.throw(_(SEM_CONTRATADO))
	elif not pela_empresa:
		_exigir_que_possa(c)
	try:
		conjunto = contratado.conjunto(c, veiculo, reboques)
	except frappe.ValidationError:
		if not pela_empresa:
			raise
		frappe.clear_last_message()
		frappe.throw(_(SEM_CONTRATADO))
	exigir_os_eixos(doc, conjunto)
	km = _distancia(doc, conjunto.eixos)
	previsto = contratado.total(c, doc, valor)
	doc.eixos, doc.flags.junto = conjunto.eixos, junto
	tempos = agenda.preparar(c, doc)
	frete = _travado(_contratar, doc.name, contratado.condutor(c), c, valor, conjunto, km, previsto, tempos, candidatura, convite, junto)
	pedir_o_que_falta(frete, doc)
	if doc.carga_pai:
		repasse.avisar_quem_leva(frete)
	return frete


def exigir_os_eixos(doc, conjunto):
	"""No Aceite imediato, a Empresa não escolhe quem leva: o conjunto tem os eixos pedidos, também na troca (#97)."""
	if doc.modalidade == "Aceite imediato" and conjunto.eixos < doc.eixos:
		frappe.throw(
			_("Esta Carga pede {0} eixos ({1}), e o seu caminhão com os reboques tem {2}. No Aceite imediato só fecha quem tem os eixos pedidos.").format(
				doc.eixos, doc.veiculo_exigido, conjunto.eixos
			)
		)


def _contratar(carga, cpf, c, valor, conjunto, km, previsto, tempos, candidatura, convite, junto=None):
	_travar(carga, cpf, [conjunto.veiculo, *frappe.parse_json(conjunto.reboques)])
	doc = _aberta(carga, valor)
	if doc.contrato:
		periodo.exigir_ativo(doc.contrato)
	pela_empresa = bool(candidatura or doc.contrato)
	_exigir_sem_bloqueio(doc, c, pela_empresa)
	periodo.exigir_livre(conjunto, doc.empresa, doc.contrato, pela_empresa)
	exigir_outro_caminhao(carga, conjunto, cpf)
	marca = dividida.entrar(doc, c, conjunto, junto, pela_empresa)
	pai = doc.carga_pai and repasse.ao_contratar(doc)
	pedidos, doc.eixos, doc.flags.junto = doc.eixos, conjunto.eixos, junto
	agenda.exigir(c, doc, tempos)
	doc.eixos = pedidos  # a agenda conta o caminhão; a Carga, gravada abaixo, guarda os eixos que a Empresa pediu
	if contratado.conjunto(c, conjunto.veiculo, conjunto.reboques) != conjunto:
		frappe.throw(_("O cadastro do caminhão mudou agora. Confira e tente de novo."))
	mesma_pessoa.exigir_outro_gestor(doc.empresa, c, _quem_aprovou(doc, convite))
	calculo = piso.calcular(doc.tipo_carga, conjunto.eixos, km, km_da_volta=doc.km_da_volta)
	if flt(valor, 2) < calculo.piso and not marca:  # na Carga dividida, o piso se confere na viagem inteira, ao fechar o caminhão (#117)
		frappe.throw(
			_("Com os {0} eixos do caminhão, o piso mínimo da ANTT é {1} ({2}), e a Carga paga {3}. O Frete só fecha se a Empresa subir o valor para pelo menos {1}.").format(
				conjunto.eixos, formatos.reais(calculo.piso), cargas._conta(km, calculo), formatos.reais(valor)
			)
		)
	frete = frappe.get_doc(DOCTYPE, convite) if convite else frappe.new_doc(DOCTYPE)
	if convite:
		_convite_aberto(frete)
	frete.update({
		"carga": carga, "situacao": "Contratado", "modalidade": doc.modalidade, "contrato": doc.contrato, "contratante": doc.empresa, **contratado.campos(c),
		"frete_pai": doc.frete_pai, "mdfe_de_quem_leva": doc.mdfe_de_quem_leva,
		"contratado_em": now_datetime(), **conjunto, "distancia_km": km, "condutor_cpf": cpf, **previsto,
		**piso.campos(calculo), "km_da_volta": doc.km_da_volta, "eixos_do_valor": conjunto.eixos, "km_do_valor": km,
		"ciot_quem_gera": contratado.gera_o_ciot(c),
		**{k: doc.get(k) for k in ("adiantamento", "forma_de_pagamento", "prazo_dias_uteis", "quem_paga", "estadia_tonelada_hora")},
		"mesma_pessoa": bool(mesma_pessoa.em_comum(doc.empresa, c)), "divisao": divisoes.visao(doc), "dividida": marca,
	})  # fmt: skip
	_gravar(frete)
	_criar_viagem(frete, doc)
	doc.situacao = cargas.PARCIAL if cargas.fechados(carga) < doc.caminhoes else "Contratada"  # um Frete por caminhão (#115)
	cargas._gravar(doc)
	# Enquanto falta caminhão, as outras Candidaturas continuam abertas.
	filtro = {"name": candidatura or ""} if doc.situacao == cargas.PARCIAL else {}
	for nome in frappe.db.get_values(CANDIDATURA, {"carga": carga, "situacao": "Enviada", **filtro}, "name", pluck=True):
		x = frappe.get_doc(CANDIDATURA, nome)
		x.situacao = "Escolhida" if nome == candidatura else "Recusada"
		_gravar(x)
	if candidatura and frappe.db.get_value(CANDIDATURA, candidatura, "situacao") != "Escolhida":
		frappe.throw(_("Esta Candidatura não está mais aberta."))
	auditoria.registrar("Frete contratado", {"valor": frete.valor, "piso": frete.piso, "eixos": frete.eixos}, documento=frete)
	from rota.frete import carga_recusada  # importa este módulo

	carga_recusada.ao_contratar(doc, frete)
	frete.flags.pai = pai
	return frete


def _quem_aprovou(doc, convite):
	"""O CPF de quem já aprovou este Contratado pela Empresa: ao convidar ou ao propor o contrato por período."""
	if convite:
		return frappe.db.get_value("Pessoa", {"usuario": frappe.db.get_value(DOCTYPE, convite, "owner")}, "cpf")
	return doc.contrato and frappe.db.get_value("Pessoa", frappe.db.get_value(periodo.DOCTYPE, doc.contrato, "proposto_por"), "cpf")


def _criar_viagem(f, doc):
	"""A Viagem nasce com o Frete (#100): Atribuída quando só o próprio Caminhoneiro pode dirigir; senão, "A atribuir" (#112)."""
	dele = f.condutor_cpf and frappe.db.get_value("Caminhoneiro", f.caminhoneiro, ["pessoa as condutor", "nome as condutor_nome"], as_dict=True)
	_gravar(frappe.get_doc({
		"doctype": VIAGEM, "frete": f.name, "carga": f.carga, "situacao": "Atribuída" if f.condutor_cpf else "A atribuir",
		"contratante": f.contratante, **contratado.campos(f), **(dele or {}),
		"paradas": [{"ordem": p.ordem, "tipo": p.tipo, "parada": p.name} for p in doc.paradas],
	}))  # fmt: skip


def derrubar(f, motivo, culpa, candidatura="Retirada"):
	"""O Frete contratado caiu: ele, a Viagem e a Candidatura escolhida. Quem chama está dentro da trava e cuida da Carga."""
	f.update({"situacao": "Cancelado", "motivo_do_cancelamento": motivo, "culpa": culpa})
	_gravar(f)
	_cancelar_viagem(f)
	dele = frappe.db.get_values(CANDIDATURA, {"carga": f.carga, "situacao": "Escolhida", **_filtro(f)}, ["name", "veiculo"], as_dict=True)
	for escolhida in sorted(dele, key=lambda x: x.veiculo != f.veiculo)[:1]:  # a dos outros caminhões da Carga fica (#115)
		x = frappe.get_doc(CANDIDATURA, escolhida.name)
		x.situacao = candidatura
		_gravar(x)


def _cancelar_viagem(f):
	if nome := frappe.db.get_value(VIAGEM, {"frete": f.name}):  # Frete fechado antes do #100 não tem
		v = frappe.get_doc(VIAGEM, nome)
		v.situacao = "Cancelada"
		_gravar(v)
		if v.motorista and v.condutor:
			rota = _rota(cargas.do_frete(cargas.chave(v)))
			texto = _("A Viagem de {0} foi cancelada. Você não precisa fazer nada.").format(rota)
			avisos.avisar([papel_ativo.destino(v.condutor, "motorista")], "cancelamento", f"viagem-cancelada:{v.name}", _("Viagem cancelada"), texto, tela="frete/motorista")


def guardar_os_pontos(frete):
	"""Os pontos do trajeto (#103) esperam enquanto houver Ocorrência, cancelamento, recurso aberto ou processo em andamento,
	que a equipe marca no Frete (#124): a prova pode estar neles. Cada um destes chama ao ser gravado, e o último a fechar
	solta. No repasse (#114) os pontos são os do TAC, e o caso de um dos Fretes segura os dois. Na Carga dividida (#117) cada
	Empresa segura só o dela (`dividida.separar_os_pontos`)."""
	fretes = [f for f in (frete, repassado.pai_de(frete) or repassado.filho_de(frete)) if f]
	processo = frappe.db.exists(DOCTYPE, {"name": ["in", fretes], "processo_em_andamento": 1})
	aberto = processo or any(frappe.db.exists(doctype, {"frete": ["in", fretes], "situacao": ["in", situacoes]}) for doctype, situacoes in (
		("Ocorrencia", ["Aberta"]), ("Cancelamento do Frete", ["Com quem emite", "Aberta"]), ("Recurso do Frete", ["Aberta"]),
	))  # fmt: skip
	frappe.db.set_value(VIAGEM, {"frete": ["in", fretes]}, "guardar_pontos", int(bool(aberto)), update_modified=False)


def _encerrar_convite(frete, carga):
	"""Recusado ou vencido: Cancelado sem culpa de ninguém. A Carga segue aberta. None se já foi respondido."""
	_travar(carga)
	doc = frappe.get_doc(DOCTYPE, frete)
	if doc.situacao != "Convidado":
		return None
	doc.update({"situacao": "Cancelado", "motivo_do_cancelamento": RECUSADO_OU_VENCIDO, "culpa": "Ninguém"})
	_gravar(doc)
	auditoria.registrar(RECUSADO_OU_VENCIDO, documento=doc)
	from rota.frete import carga_recusada  # importa este módulo

	carga_recusada.ao_recusarem(carga)
	return doc


def _travado(acao, *args):
	"""Roda `acao` numa transação só dela, que começa por `_travar`, e grava.

	A transação é nova porque o MariaDB recusa travar uma linha que mudou depois da primeira leitura (erro 1020,
	innodb_snapshot_isolation). O mesmo erro sai quando outro Evento de Auditoria entra no meio: aí tenta de novo.
	"""
	for tentativa in range(TENTATIVAS):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # começa outra transação; até aqui só houve conferência
		try:
			resposta = acao(*args)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # contratado antes do e-mail, que pode falhar
			return resposta
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			if tentativa == TENTATIVAS - 1:
				raise


def _travar(carga, cpf=None, veiculos=()):
	"""As linhas travadas, sempre nesta ordem: a Carga do repasse, a Carga da Transportadora (#114), o CPF de quem dirige (a
	Pessoa) e o caminhão com os reboques. Quem mexe no Frete filho trava também o pai, porque um muda com o outro. Na Carga
	dividida (#117) os dois Fretes mudam juntos, e a trava em comum é a Pessoa de quem dirige: entra mesmo sem o `cpf`."""
	if carga and not frappe.db.sql("select name from `tabCarga` where name = %s for update", carga):
		frappe.db.sql("select name from `tabFrete` where name = %s for update", carga)  # o externo (#107), que não tem Carga
	elif carga:  # com a trava, para a transação não fixar a leitura antes de ter as duas linhas
		pai, recusada, divide = frappe.db.sql("select carga_pai, devolucao_de, aceita_dividir from `tabCarga` where name = %s for update", carga)[0]
		if recusada:  # a devolução muda junto com o caso da carga recusada (#111)
			(pai,) = frappe.db.sql("select carga_pai from `tabCarga` where name = %s for update", recusada)[0]
		if pai:
			frappe.db.sql("select name from `tabCarga` where name = %s for update", pai)
		if divide and not cpf:
			frappe.db.sql(
				"""select p.name from `tabFrete` f join `tabPessoa` p on p.cpf = f.condutor_cpf
				where f.carga = %s and f.dividida is not null order by p.name for update""", carga
			)  # fmt: skip
	if cpf:
		frappe.db.sql("select name from `tabPessoa` where cpf = %s for update", cpf)
	if veiculos:
		frappe.db.sql("select name from `tabVeiculo` where name in %s order by name for update", [tuple(veiculos)])


# --- o que falta antes da saída e da coleta (#97) ---


def travar_com_o_filho(carga):
	"""Do lado do pai, quem também mexe no repasse trava a Carga dele antes: a mesma ordem de `_travar` no filho."""
	frappe.db.sql("select name from `tabCarga` where carga_pai = %s order by name for update", carga)
	_travar(carga)


def ciots(frete, situacao):
	"""Os CIOTs deste Frete nesta situação. Quem chama já conferiu a permissão."""
	campos = ["numero", "documento", "placas", "gerado_por", "fim_previsto", "referencia", "motivo"]
	lista = frappe.db.get_values(CIOT, {"parent": frete, "parenttype": DOCTYPE, "situacao": situacao}, campos, as_dict=True, order_by="idx asc")
	for x in lista:
		if x.referencia and situacao in ("A cancelar", "A encerrar"):  # o que já foi pedido à ANTT (#113)
			lido = ciot_da_viagem.ler(x.referencia)
			x.update({"pendente": lido["pendente"], "mdfe_aberto": lido["mdfe_aberto"]})
	return lista


def faltam(f):
	"""Sem o CIOT o caminhão não sai para a coleta; sem o Vale-Pedágio, não carrega."""
	if f.situacao not in ("Contratado", "Em execução"):
		return []
	if f.transportadora and repassado.filho_de(f.name):  # repassado (#114): o CIOT e o Vale-Pedágio são os do filho
		return []
	if (da_dividida := dividida.faltam(f)) is not None:
		return da_dividida
	# No externo (#107) o Vale-Pedágio é obrigação de quem contratou, que não usa o app.
	return [*([] if ciots(f.name, "Registrado") else ["CIOT"]), *([] if f.vale_pedagio or not f.carga else ["Vale-Pedágio"])]


def pedir_o_que_falta(f, doc):
	"""Avisa quem gera o CIOT e quem contratou, cada um do que é dele."""
	if dividida.aberta(f) or dividida.do_ciot(f) != f.name:  # o caminhão ainda não fechou, ou o CIOT é com a outra Empresa (#117)
		return
	falta = faltam(f)
	da_empresa = [x for x in falta if x == "Vale-Pedágio" or f.ciot_quem_gera == "Contratante"]
	do_contratado = [x for x in falta if x not in da_empresa]
	for pessoas, itens in ((contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), da_empresa), (contratado.pessoas(f), do_contratado)):
		if not itens:
			continue
		o_que = _("CIOT e o Vale-Pedágio") if len(itens) > 1 else itens[0]
		texto = _("O caminhão do Frete de {0} está definido. Falta você informar o {1}, no Detalhe da Carga.").format(_rota(doc), o_que)
		if itens is do_contratado and f.forma_de_pagamento == "PIX" and ciot_da_viagem.ligado():  # o app gera (#113)
			texto = _("Falta o CIOT do Frete de {0}. O app gera quando quem pode emitir pela Transportadora escolher quem dirige, ou no toque em Gerar CIOT, no Detalhe da Carga.").format(_rota(doc))
		if "CIOT" in itens:
			texto += " " + _("Sem o CIOT, o caminhão não sai para a coleta.")
		if dividida.com_duas(f):
			texto += " " + _("Este caminhão leva mais uma carga: o CIOT é o de carga fracionada, com mais de um contratante, e não o de lotação. O pedágio já vai rateado, sem Vale-Pedágio.")
		if "Vale-Pedágio" in itens:
			texto += " " + _("O Vale-Pedágio precisa estar informado até o caminhão chegar à coleta.")
		_avisar(pessoas, "documento", f"falta:{f.name}:{f.placas}:{' '.join(itens)}:{today()}", _("Falta o {0}").format(o_que), texto, tela=f"frete/carga?c={f.carga}")


# --- por dentro ---


def _gravar(doc):
	if doc.doctype not in QUEM_GRAVA_E_O_SERVIDOR:
		frappe.throw(_("{0} não se grava por aqui.").format(_(doc.doctype)), frappe.PermissionError)
	# O caminhão pode sair do cadastro depois; as placas e os eixos ficam copiados.
	doc.flags.ignore_links = True
	# Exceção listada em ci/regras.py, só para estes DocTypes: os dois lados só leem; quem grava é o servidor, depois de conferir.
	doc.save(ignore_permissions=True)


def _filtro(c):
	return {"caminhoneiro": c.caminhoneiro} if c.caminhoneiro else {"transportadora": c.transportadora}


def _e_dele(doc, c):
	return doc.caminhoneiro == c.caminhoneiro if c.caminhoneiro else doc.transportadora == c.transportadora


def _no_mural(carga, modalidade):
	doc = papel.achar(cargas.DOCTYPE, carga)
	if not doc or doc.modalidade != modalidade or doc.situacao not in cargas.NO_MURAL or not prioridade.aberta_para(doc, papel.quem(frappe.session.user)):
		frappe.throw(_(INDISPONIVEL))
	return doc


def _aberta(carga, valor=None):
	"""A Carga, lida depois da trava, se ainda dá para contratar pelo `valor` que a pessoa viu."""
	doc = frappe.get_doc(cargas.DOCTYPE, carga)
	if doc.situacao == "Pausada" and not moderacao.retirada(carga):
		frappe.throw(_("Esta Carga está pausada até a Empresa subir o valor para o piso da ANTT."))
	if doc.situacao not in cargas.NO_MURAL:
		frappe.throw(_(INDISPONIVEL))
	if get_datetime(doc.coleta_fim) <= now_datetime():
		frappe.throw(_("A janela da coleta já passou."))
	if valor is not None and flt(valor, 2) != flt(doc.valor, 2):
		frappe.throw(_("O valor desta Carga agora é {0}. Confira e tente de novo.").format(formatos.reais(doc.valor)))
	return doc


def _agenda(c, doc, veiculo, reboques):
	"""O bloqueio da agenda para a tela. Com o servidor de rota fora, a tela abre sem ele e a conta sai ao fechar."""
	if doc.situacao not in cargas.NO_MURAL:
		return None
	try:
		doc.eixos = contratado.eixos(c, doc, veiculo, reboques)
		return agenda.situacao(c, doc)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return None


def exigir_outro_caminhao(carga, conjunto, cpf=None, frete=None):
	"""Na Carga de vários caminhões (#115), cada Frete é de um caminhão e de quem dirige um só."""
	ativos = {"carga": carga, "situacao": ["in", ("Contratado", "Em execução", "Cancelamento pendente")], "name": ["!=", frete or ""]}
	if conjunto and frappe.db.exists(DOCTYPE, {**ativos, "veiculo": conjunto.veiculo}):
		frappe.throw(_("Este caminhão já leva outra parte desta Carga. Escolha outro."))
	if cpf and frappe.db.exists(DOCTYPE, {**ativos, "condutor_cpf": cpf}):
		frappe.throw(_("Quem dirige já leva outro caminhão desta Carga. Escolha outro motorista."))


def _convite_aberto(frete):
	if frete.situacao != "Convidado":
		frappe.throw(_("Este convite já foi respondido ou venceu."))
	if get_datetime(frete.convite_vence_em) <= now_datetime():
		frappe.throw(_("Este convite venceu. Peça outro à Empresa."))


def _outra_empresa(doc, c):
	if doc.carga_pai and not c.caminhoneiro:  # um nível só: quem leva o repasse não repassa (#114)
		frappe.throw(_("Esta Carga é de uma Transportadora que repassa o frete a um TAC. Uma Empresa não leva."))
	if c.transportadora and c.transportadora == doc.empresa:
		frappe.throw(_("Esta Carga é da sua própria Empresa."))
	# Hoje o produtor rural não é Caminhoneiro (#123); se um dia puder, ninguém contrata a si mesmo.
	cpf = frappe.db.get_value("Empresa", doc.empresa, "cpf")
	if cpf and c.caminhoneiro and frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "cpf") == cpf:
		frappe.throw(_("Ninguém contrata a si mesmo: esta Carga é do mesmo CPF."))


def _exigir_que_possa(c):
	if motivo := contratado.impedimento(c):
		frappe.throw(motivo)


def _exigir_sem_bloqueio(doc, c, pela_empresa=False):
	"""O bloqueio de Frete novo (#98) e a dívida (#104), relidos depois da trava: de quem age, da Empresa da Carga e do Contratado. Só o dono lê o motivo."""
	moderacao.exigir_quem_age()
	if not cargas.e_para(doc, c):
		frappe.throw(_(INDISPONIVEL))
	if motivo := moderacao.impedimento(empresa=doc.empresa) or moderacao.divida(doc.empresa):
		frappe.throw(motivo if pela_empresa else _(SEM_CONTRATANTE))
	if motivo := contratado.bloqueio(c):
		frappe.throw(_(SEM_CONTRATADO) if pela_empresa else motivo)
	empregado.exigir_que_nao_seja(doc.empresa, c, pela_empresa)


def _exigir_o_plano_da_empresa(doc, pela_empresa):
	if motivo := contratado.plano_bloqueado(frappe.db.get_value("Empresa", doc.empresa, "emitente")):
		frappe.throw(motivo if pela_empresa else _(SEM_CONTRATANTE))


def _distancia(doc, eixos):
	"""A rota pelos eixos reais. Com os mesmos da publicação, a rota é a mesma."""
	return doc.distancia_km if eixos == doc.eixos else trajeto.distancia(doc.paradas, eixos)[0]


def _rota(doc):
	return _("{0}/{1} para {2}/{3}").format(doc.municipio_origem, doc.uf_origem, doc.municipio_destino, doc.uf_destino)


def _da_carga(carga):
	"""O resumo que acompanha o Frete ou a Candidatura. Quem chama já leu um dos dois pela permissão."""
	doc = frappe.db.get_value(
		cargas.DOCTYPE, carga,
		["valor", "coleta_inicio", "coleta_fim", "situacao", "municipio_origem", "uf_origem", "municipio_destino", "uf_destino"], as_dict=True,
	) or cargas.do_frete(carga)  # fmt: skip
	return {"rota": _rota(doc), "coleta_inicio": doc.coleta_inicio, "coleta_fim": doc.coleta_fim, "aberta": doc.situacao in cargas.NO_MURAL, "valor": doc.valor}


def contratante_nome(f):
	"""Do externo (#107), só para o dono do Frete: a pessoa não tem conta, e o campo não sai pela API genérica."""
	return frappe.db.get_value("Empresa", f.contratante, "razao_social") if f.carga else frappe.db.get_value(DOCTYPE, f.name, "externo_nome")


def _visao(f, eu):
	from rota.frete import complementar  # ele importa este módulo

	contratante = eu.empresa and f.contratante == eu.empresa
	da_carga = _da_carga(cargas.chave(f))
	campos = [*LISTA, "placas", "eixos", "ibs", "cbs", "piso", "piso_da_volta", "km_da_volta", "adiantamento", "forma_de_pagamento", "prazo_dias_uteis"]
	return {
		**da_carga, **{k: f.get(k) for k in campos}, "valor": f.valor or da_carga["valor"],
		"lado": "Contratante" if contratante else "Contratado",
		"viagem": frappe.db.get_value(VIAGEM, {"frete": f.name}, "situacao"),
		# Cancelado depois de sair, o Caminhoneiro ainda lança e lê o que gastou: a Viagem não abre mais, e este é o caminho.
		"despesas_de": frappe.db.get_value(VIAGEM, {"frete": f.name, "iniciada_em": ["is", "set"]}) if eu.caminhoneiro and f.situacao == "Cancelado" else None,
		"cancelamento": bool(frappe.db.exists("Cancelamento do Frete", {"frete": f.name, "situacao": ["!=", "Desfeito"]})),
		"faltam": faltam(f), **{
			chave: [x for x in ciots(f.name, situacao) if (x.gerado_por == "Contratante") == bool(contratante)]
			for chave, situacao in (("a_encerrar", "A encerrar"), ("a_cancelar", "A cancelar"))
		},
		"contratante_nome": contratante_nome(f), "repasse": repasse.visao(f, eu), "estadias_a_emitir": [] if contratante else complementar.pendentes(f.name),
		"divisao": [{**x, "coleta": x.coleta.ordem, "entrega": x.entrega.ordem} for x in divisoes.do_frete(f, cargas.do_frete(cargas.chave(f)))] if f.get("divisao") else [],  # soma o valor deste Frete, como os CT-e
		"contratado": contratado.perfil(f) if f.contratado_em else contratado.perfil_do_convidado(f),
		"parado": tabela_da_estadia.parado(repassado.capacidade(f), f.estadia_tonelada_hora) if f.get("capacidade_kg") else None,
		"dividida": dividida.retrato(f, bool(contratante)), "pedagio": f.get("pedagio"), "teste": empresa_de_teste.selo(f.carga),
	}  # fmt: skip


def _avisar(*aviso, tela, modelo=None):
	"""avisos.avisar numa transação só dela, depois do Frete gravado: o que vier a falhar na resposta não leva o aviso."""
	_travado(partial(avisos.avisar, *aviso, tela=tela, modelo=modelo))
