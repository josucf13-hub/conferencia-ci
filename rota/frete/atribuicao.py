"""Quem dirige cada Viagem (#112): a Transportadora, ou o Caminhoneiro com 2 ou 3 caminhões, atribui; o Motorista
aceita ou recusa em até 2 horas.

A atribuir, Aguardando Motorista e Atribuída são as situações antes da saída. Enquanto o Motorista não aceita, ninguém
dirige: `Frete.condutor_cpf` só é preenchido no aceite, então a resposta de um não ocupa a agenda do outro. Atribuir,
aceitar e trocar passam pela mesma trava (Carga, CPF de quem dirige, caminhão) e conferem a agenda dentro dela. Depois da
saída o app não troca quem dirige.

O Motorista não tem papel no Frete: ele só vê o que `_para_o_motorista` e `viagem._visao` escolhem, sem valor nenhum.
A exceção é o DACTE que ele mostra na fiscalização (`fiscalizacao.py`).

Quem tem a marca "empregado" na frota que mandou a Viagem confirma, ou diz que não pode ir e por quê. O motivo pode ser
saúde, dado sensível (LGPD, art. 5º, II): fica só em Recusa da Viagem, cifrado, para nem a equipe ler no Desk. Aviso e
auditoria não o levam, e as recusas de todos os motivos somem juntas em 7 dias, para a falta de uma não dizer que era saúde.
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, now_datetime
from frappe.utils.password import decrypt, encrypt

from rota.frete import agenda, cadastro, carga as cargas, ciot, ciot_gerado, contratacao, contratado, dividida, empregado, filas, moderacao, papel, repasse
from rota.frete.carga import Num
from rota.frete.contratacao import _avisar, _gravar, _rota, _travado, _travar
from rota.frete.doctype.viagem.viagem import ENCERRADAS
from rota.nucleo import auditoria, avisos, formatos, jobs, motorista as motoristas, papel_ativo
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.doctype.texto_legal import texto_legal

VIAGEM, FRETE, RECUSA = "Viagem", "Frete", "Recusa da Viagem"
MOTIVOS = ("Saúde", "Descanso", "Documento", "Outro")
DIAS_DA_RECUSA = 7  # o Gestor escolhe outra pessoa e acerta a escala da semana; daí em diante o app não precisa do motivo
A_ATRIBUIR, AGUARDANDO, ATRIBUIDA = "A atribuir", "Aguardando Motorista", "Atribuída"
ANTES_DA_SAIDA = (A_ATRIBUIR, AGUARDANDO, ATRIBUIDA)
HORAS_PARA_RESPONDER = 2
NINGUEM = {"motorista": None, "condutor": None, "condutor_nome": None, "atribuida_por": None, "responder_ate": None}
JA_SAIU = (
	"O caminhão já saiu, e o app ainda não troca quem dirige no meio da Viagem. Se outra pessoa vai assumir com o MDF-e "
	"autorizado, quem emite inclui o condutor na tela da Nota."
)
MUDOU = "Esta atribuição não vale mais. Atualize a tela."


# --- quem tem o caminhão ---


@frappe.whitelist(methods=["POST"])
def opcoes(viagem: str):
	"""Quem pode dirigir, com qual caminhão e como está a atribuição."""
	v = _minha(viagem)
	f = frappe.get_doc(FRETE, v.frete)
	dono, campos = _dono(v), ["name", "nome", "acesso", "pessoa"]
	lista = frappe.db.get_values(motoristas.DOCTYPE, dono, campos, as_dict=True, order_by="nome asc") if _escolhe(v) else []
	return {
		"viagem": v.name, "frete": v.frete, "situacao": v.situacao, "pode_mudar": v.situacao in ANTES_DA_SAIDA,
		"eu_dirijo": bool(v.caminhoneiro), "atual": v.condutor_nome, "motorista": v.motorista, "responder_ate": v.responder_ate,
		"motoristas": [
			{"name": m.name, "nome": m.nome, "situacao": m.acesso or "Sem convite", "aviso": _impede(m.pessoa, m.nome) if m.acesso == "Ativo" else None}
			for m in lista
		],
		"veiculos": contratado.veiculos(f), "veiculo": f.veiculo, "reboques": frappe.parse_json(f.reboques) or [], "placas": f.placas,
		"recusas": _recusas(v), "ciot": ciot_gerado.visao(f),
	}  # fmt: skip


@frappe.whitelist(methods=["POST"])
def atribuir(viagem: str, motorista: str | None = None, veiculo: str | None = None, reboques: list | str | None = None, destinatario: str | None = None):
	"""Escolhe quem dirige e, se vier `veiculo`, com qual caminhão. Sem `motorista`, o próprio Caminhoneiro. O CIOT que o app
	gera sai no mesmo toque (#113); `destinatario` é o CPF ou CNPJ de quem recebe, que a ANTT pede.

	Se não cabe na agenda de quem dirige, nada muda e a tela volta com a "agenda": o motivo e a revisão.
	"""
	v, destinatario = _minha(viagem), ciot_gerado.o_destinatario(destinatario)
	f, doc = frappe.get_doc(FRETE, v.frete), cargas.do_frete(cargas.chave(v))
	quem = _quem(v, motorista)
	conjunto = contratado.conjunto(f, veiculo, reboques) if veiculo else None
	if conjunto and (conjunto.placas, conjunto.eixos) == (f.placas, f.eixos):
		conjunto = None
	if not conjunto and v.condutor == quem.pessoa and v.motorista == quem.motorista and not _venceu(v):
		ciot_gerado.ao_atribuir(v.frete, destinatario)
		return opcoes(viagem)  # já é dele: o toque repetido não derruba o aceite
	km = None
	if conjunto:
		contratacao.exigir_os_eixos(doc, conjunto)
		km = contratacao._distancia(doc, conjunto.eixos)
	doc.eixos = conjunto.eixos if conjunto else f.eixos
	c = contratado.motorista_de(v, quem.cpf)
	tempos = agenda.preparar(c, doc)
	antes = v.condutor
	try:
		v, anterior = _travado(_atribuir, v.name, cargas.chave(v), quem, conjunto, km, c, doc, tempos, logada())
	except agenda.AgendaBloqueada:
		frappe.db.rollback()
		if not (bloqueio := agenda.situacao(c, doc)):  # mudou no meio e agora cabe: a mensagem pede para repetir
			raise
		frappe.clear_last_message()
		return {**opcoes(viagem), "agenda": bloqueio}
	if conjunto:
		ciot.avisar_a_troca(frappe.get_doc(FRETE, v.frete), doc, anterior)
	if antes and antes not in (quem.pessoa, logada()):
		_avisar_que_saiu(antes, v, doc)
	if v.situacao == AGUARDANDO:
		texto = _("{0} escolheu você para levar uma Carga de {1}, com coleta a partir de {2}. Aceite ou recuse no app até {3}.")
		dono = motoristas.nome_do_dono(frappe._dict(empresa=v.transportadora, caminhoneiro=v.caminhoneiro))
		resto = (_rota(doc), formatos.data_hora(doc.coleta_inicio), formatos.data_hora(v.responder_ate))
		_avisar(
			[papel_ativo.destino(quem.pessoa, "motorista")], "cancelamento", f"atribuida:{v.name}:{v.responder_ate}", _("Você tem uma Viagem para aceitar"),
			texto.format(dono, *resto), texto.format(_("Quem tem o caminhão"), *resto), tela="frete/motorista",
		)  # fmt: skip
	ciot_gerado.ao_atribuir(v.frete, destinatario)
	return opcoes(viagem)


def _atribuir(viagem, carga, quem, conjunto, km, c, doc, tempos, por):
	_travar(carga, quem.cpf, [conjunto.veiculo, *frappe.parse_json(conjunto.reboques)] if conjunto else ())
	v = frappe.get_doc(VIAGEM, viagem)
	repasse.exigir_sem_repasse(v.frete)
	if dividida.aberta(frappe._dict(name=v.frete)) or dividida.com_duas(frappe._dict(name=v.frete)):
		frappe.throw(_("Este Frete é de Carga dividida: quem dirige é você mesmo, no caminhão combinado."))
	if v.situacao not in ANTES_DA_SAIDA:
		frappe.throw(_(JA_SAIU) if v.situacao not in ENCERRADAS else _("Esta Viagem já terminou."))
	if _quem(v, quem.motorista, travar=True) != quem:
		frappe.throw(_("O cadastro do motorista mudou agora. Confira e tente de novo."))
	anterior = None
	if conjunto:
		_f, anterior = ciot._trocar(v.frete, carga, conjunto, km, quem.cpf, doc, None)
	contratacao.exigir_outro_caminhao(carga, None, quem.cpf, v.frete)
	agenda.exigir(c, doc, tempos)
	f = frappe.get_doc(FRETE, v.frete)
	sozinho = quem.pessoa == por  # quem atribui a si mesmo já aceitou
	v.update({
		"situacao": ATRIBUIDA if sozinho else AGUARDANDO, "motorista": quem.motorista, "condutor": quem.pessoa, "condutor_nome": quem.nome,
		"atribuida_por": por, "responder_ate": None if sozinho else add_to_date(now_datetime(), hours=HORAS_PARA_RESPONDER),
	})  # fmt: skip
	f.condutor_cpf = quem.cpf if sozinho else None
	_gravar(f)
	_gravar(v)
	auditoria.registrar("Viagem atribuída" if sozinho else "Viagem oferecida ao motorista", {"motorista": quem.motorista}, documento=v, cpf=quem.cpf)
	return v, anterior


@frappe.whitelist(methods=["POST"])
def pedir_revisao(viagem: str, motorista: str | None = None, pedido: str | None = None, veiculo: str | None = None, reboques: list | str | None = None):
	"""A agenda de quem dirige barrou: quem atribui, ou o próprio Motorista, pede que uma pessoa confira (LGPD, art. 20)."""
	v = papel.achar(VIAGEM, viagem)
	if v and e_de_quem_dirige(v, AGUARDANDO):
		c = _do_condutor(v)
	else:
		v = _minha(viagem)
		c = contratado.motorista_de(v, _quem(v, motorista).cpf)
	doc = cargas.do_frete(cargas.chave(v))
	f = frappe.get_doc(FRETE, v.frete)
	doc.eixos = contratado.conjunto(f, veiculo, reboques).eixos if veiculo else f.eixos
	return agenda.pedir(c, doc, pedido)


# --- o Motorista ---


@frappe.whitelist(methods=["GET"])
def minhas():
	"""O que a pessoa logada tem para aceitar e para dirigir, e a CNH dela. Sem valor, conta nem Nota."""
	papel.ativo_ou_motorista()
	pessoa = logada()
	nomes = frappe.db.get_values(VIAGEM, {"condutor": pessoa, "motorista": ["is", "set"], "situacao": ["not in", ENCERRADAS]}, "name", pluck=True, order_by="creation asc")
	recusas = frappe.db.get_values(RECUSA, {"pessoa": pessoa}, ["name", "motivo", "creation", "viagem"], as_dict=True, order_by="creation desc")
	if papel_ativo.fora_de(papel_ativo.MOTORISTA):  # o de quem dirige para outros é outro papel (#122)
		nomes, recusas = [], []
	return {
		"viagens": [_para_o_motorista(frappe.get_doc(VIAGEM, n)) for n in nomes],
		"recusas": [
			{"name": r.name, "motivo": decrypt(r.motivo), "quando": r.creation, "rota": _rota(cargas.do_frete(cargas.chave(frappe.db.get_value(VIAGEM, r.viagem, ["name", "frete", "carga"], as_dict=True))))}
			for r in recusas
		],
		"dias_da_recusa": DIAS_DA_RECUSA,
		"cnh": cadastro.cnh_de(pessoa) if motoristas.dirige() else None,
		"dirijo_para": motoristas.onde_dirijo(),
	}


@frappe.whitelist(methods=["POST"])
def responder(viagem: str, aceita: Num, motivo: str | None = None):
	"""O Motorista aceita ou recusa. Aceito, a Viagem é dele; recusado, volta para "A atribuir". O empregado, quando não pode
	ir, diz o `motivo`, um dos MOTIVOS e sem detalhe; dos outros, o motivo não se pergunta nem se guarda."""
	papel.ativo_ou_motorista()
	v = papel.achar(VIAGEM, viagem)
	if not v or not e_de_quem_dirige(v, AGUARDANDO):
		frappe.throw(_(MUDOU), frappe.PermissionError)
	doc = cargas.do_frete(cargas.chave(v))
	if cint(aceita):
		texto_legal.exigir(moderacao.ACEITE)
		if motivo := _impedimento(v.condutor):
			frappe.throw(motivo)
		doc.eixos = frappe.db.get_value(FRETE, v.frete, "eixos")
		c = _do_condutor(v)
		tempos = agenda.preparar(c, doc)
		try:
			v = _travado(_aceitar, v.name, cargas.chave(v), c, doc, tempos)
		except agenda.AgendaBloqueada:
			frappe.db.rollback()
			if not (bloqueio := agenda.situacao(c, doc)):
				raise
			frappe.clear_last_message()
			return {**minhas(), "agenda": {"viagem": viagem, **bloqueio}}
		assunto, texto = _("O motorista aceitou"), _("{0} aceitou dirigir a Viagem de {1}.")
	else:
		if empregado_da_frota := _empregado_da_frota(v):
			if motivo not in MOTIVOS:
				frappe.throw(_("Escolha o motivo: saúde, descanso, documento ou outro."))
		v = _travado(_recusar, v, motivo if empregado_da_frota else None)
		if not v:
			frappe.throw(_(MUDOU), frappe.PermissionError)
		assunto, texto = _("O motorista recusou"), _("{0} recusou a Viagem de {1}. Escolha outra pessoa no app.")
		if empregado_da_frota:
			assunto, texto = _("O motorista não pode ir"), _("{0} não pode levar a Viagem de {1}. Veja no app, na Viagem, e escolha outra pessoa.")
	_avisar(
		_quem_atribuiu(v), "viagem", f"resposta:{v.name}:{v.modified}", assunto,
		texto.format(v.flags.quem or v.condutor_nome, _rota(doc)), texto.format(_("O motorista"), _rota(doc)), tela=f"frete/viagem?f={v.frete}",
	)  # fmt: skip
	return minhas()


def _aceitar(viagem, carga, c, doc, tempos):
	_travar(carga, c.condutor_cpf)
	v = frappe.get_doc(VIAGEM, viagem)
	if not e_de_quem_dirige(v, AGUARDANDO) or _venceu(v):
		frappe.throw(_(MUDOU), frappe.PermissionError)
	contratacao.exigir_outro_caminhao(carga, None, c.condutor_cpf, v.frete)
	agenda.exigir(c, doc, tempos)
	v.update({"situacao": ATRIBUIDA, "responder_ate": None})
	f = frappe.get_doc(FRETE, v.frete)
	f.condutor_cpf = c.condutor_cpf
	_gravar(f)
	_gravar(v)
	auditoria.registrar("Viagem aceita pelo motorista", {"motorista": v.motorista}, documento=v, cpf=c.condutor_cpf)
	return v


def _devolver(viagem, carga, condutor, ate, acao):
	"""Volta para "A atribuir", se ainda é a mesma atribuição; None se já mudou."""
	_travar(carga)
	v = frappe.get_doc(VIAGEM, viagem)
	if v.situacao not in (AGUARDANDO, ATRIBUIDA) or (v.condutor, v.responder_ate) != (condutor, ate):
		return None
	v.flags.update(quem=v.condutor_nome, por=v.atribuida_por)
	v.update({"situacao": A_ATRIBUIR, **NINGUEM})
	f = frappe.get_doc(FRETE, v.frete)
	f.condutor_cpf = None
	_gravar(f)
	_gravar(v)
	auditoria.registrar(acao, documento=v)
	return v


def _recusar(v, motivo):
	"""Na mesma transação: a Viagem volta e, do empregado, fica o motivo."""
	recusa = {"doctype": RECUSA, "viagem": v.name, "motorista": v.motorista, "pessoa": v.condutor}
	v = _devolver(v.name, cargas.chave(v), v.condutor, v.responder_ate, "Viagem recusada pelo motorista")
	if v and motivo:
		_gravar(frappe.get_doc({**recusa, "motivo": encrypt(motivo)}))
	return v


# --- ganchos e job (hooks.py) ---


def apagar_recusas():
	"""Job diário: as recusas de todos os motivos, no mesmo prazo."""
	frappe.db.delete(RECUSA, {"creation": ["<", add_to_date(now_datetime(), days=-DIAS_DA_RECUSA)]})


def vencer():
	"""Job a cada 5 minutos: sem resposta em 2 horas, a Viagem volta para quem atribuiu."""
	vencidas = frappe.db.get_values(VIAGEM, {"situacao": AGUARDANDO, "responder_ate": ["<=", now_datetime()]}, ["name", "carga", "frete", "condutor", "responder_ate"], as_dict=True)
	jobs.um_a_um("Atribuição vencida", [(x.name, x) for x in vencidas], lambda x: _vencer(x[1]))


def _vencer(x):
	if v := _travado(_devolver, x.name, cargas.chave(x), x.condutor, x.responder_ate, "Viagem sem resposta do motorista"):
		texto, resto = _("{0} não respondeu em {1} horas, e a Viagem de {2} voltou para você. Escolha quem dirige no app."), (HORAS_PARA_RESPONDER, _rota(cargas.do_frete(cargas.chave(v))))
		_avisar(
			_quem_atribuiu(v), "viagem", f"sem-resposta:{v.name}:{x.responder_ate}", _("O motorista não respondeu"),
			texto.format(v.flags.quem, *resto), texto.format(_("O motorista"), *resto), tela=f"frete/viagem?f={v.frete}",
		)  # fmt: skip


def motorista_sai(motorista):
	"""rota_motorista_sai: quem está na estrada termina a Viagem antes; a que ainda não saiu volta para "A atribuir"."""
	abertas = frappe.db.get_values(
		VIAGEM, {"motorista": motorista, "situacao": ["not in", ENCERRADAS]}, ["name", "carga", "frete", "situacao", "condutor", "responder_ate"], as_dict=True
	)
	if any(x.situacao not in ANTES_DA_SAIDA for x in abertas):
		frappe.throw(_("Este motorista está com uma Viagem em andamento. Espere a entrega para tirar o acesso dele."))
	for x in abertas:
		if v := _travado(_devolver, x.name, cargas.chave(x), x.condutor, x.responder_ate, "Motorista saiu antes da Viagem"):
			doc = cargas.do_frete(cargas.chave(v))
			texto = _("{0} não dirige mais para você, e a Viagem de {1} espera outra pessoa. Escolha no app.")
			_avisar(
				_quem_atribuiu(v), "cancelamento", f"motorista-saiu:{v.name}:{v.modified}", _("Escolha outro motorista"),
				texto.format(v.flags.quem, _rota(doc)), texto.format(_("O motorista"), _rota(doc)), tela=f"frete/viagem?f={v.frete}",
			)  # fmt: skip
			_avisar_que_saiu(x.condutor, v, doc)
	# Travado o cadastro, a atribuição que chegasse agora espera e já não o encontra na frota.
	frappe.db.get_value(motoristas.DOCTYPE, motorista, "name", for_update=True)
	if frappe.db.get_value(VIAGEM, {"motorista": motorista, "situacao": ["not in", ENCERRADAS]}, "name", for_update=True):
		frappe.throw(_("Este motorista acabou de receber outra Viagem. Tente de novo."))
	for doctype in (agenda.DOCTYPE, RECUSA):
		frappe.db.delete(doctype, {"motorista": motorista})
	empregado.ao_sair(motorista)


def pendencias_da_exclusao(pessoa, emitentes):
	"""rota_pendencias_da_exclusao: ninguém apaga a conta no meio da estrada, nem com um motorista seu nela."""
	na_estrada = {"motorista": ["is", "set"], "situacao": ["not in", (*ANTES_DA_SAIDA, *ENCERRADAS)]}
	pendencias = []
	if frappe.db.exists(VIAGEM, {**na_estrada, "condutor": pessoa}):
		pendencias.append(_("Você está com uma Viagem em andamento como motorista. Termine a entrega para excluir a conta."))
	caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa})
	if caminhoneiro and frappe.db.exists(VIAGEM, {**na_estrada, "caminhoneiro": caminhoneiro}):
		pendencias.append(_("Um motorista seu está com uma Viagem em andamento. Espere a entrega para excluir a conta."))
	return pendencias


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: o nome de quem dirigiu sai das Viagens dele."""
	frappe.db.set_value(VIAGEM, {"condutor": pessoa}, "condutor_nome", None)


def avisar_da_revisao(r):
	"""A equipe decidiu a revisão da agenda de um Motorista: sabem ele e quem tem o caminhão."""
	m = frappe.db.get_value(motoristas.DOCTYPE, r.motorista, ["nome", "pessoa", "empresa", "caminhoneiro"], as_dict=True)
	if not m:
		return
	texto = _("liberou {0} para a Carga {1}. Atribua, ou aceite, a Viagem no app.") if r.situacao == "Liberada" else _("manteve o bloqueio de {0} para a Carga {1}.")
	dono = frappe._dict(transportadora=m.empresa, caminhoneiro=m.caminhoneiro)
	conferiu = _("Uma pessoa da nossa equipe conferiu a agenda e {0}")
	avisos.avisar(
		[*contratado.pessoas(dono), papel_ativo.destino(m.pessoa, "motorista")], "plataforma", f"{r.name}:{r.decidido_em}", _("Revisão da agenda do motorista"),
		conferiu.format(texto.format(m.nome, r.carga)) + f"\n\n{r.resposta}",
		conferiu.format(texto.format(_("o motorista"), r.carga)) + f"\n\n{_(filas.LEIA_NO_APP)}", tela="frete/avisos",
	)  # fmt: skip


# --- para o resto do Frete ---


def dirige_agora(v, em_qualquer_papel=False):
	"""A pessoa logada é quem dirige esta Viagem? Antes do aceite, ninguém dirige; fora da frota, também não."""
	pessoa = logada()
	if not em_qualquer_papel and not _do_papel(v):
		return False
	if not pessoa or v.situacao in (A_ATRIBUIR, AGUARDANDO) or pessoa != pessoa_que_dirige(v):
		return False
	return not v.motorista or bool(frappe.db.exists(motoristas.DOCTYPE, {"name": v.motorista, "pessoa": pessoa, "acesso": "Ativo"}))


def _do_papel(v):
	"""Com vários papéis (#122), a Viagem na frota de outro é do papel de Motorista, e a própria, do de Caminhoneiro."""
	return not papel_ativo.fora_de(papel_ativo.MOTORISTA if v.motorista else papel_ativo.CAMINHONEIRO)


def pessoa_que_dirige(v):
	"""A Pessoa ao volante. As Viagens de antes do #112 não têm `condutor`: é o próprio Caminhoneiro."""
	return v.condutor or (v.caminhoneiro and frappe.db.get_value("Caminhoneiro", v.caminhoneiro, "pessoa"))


def e_de_quem_dirige(v, situacao):
	return bool(v.condutor) and v.condutor == logada() and v.situacao == situacao and _do_papel(v)


def motorista_a_avisar(v):
	"""[Pessoa] de quem dirige, quando não é o próprio Contratado: ele já recebe os avisos dele."""
	return [papel_ativo.destino(v.condutor, "motorista")] if v.motorista and v.situacao not in (A_ATRIBUIR, AGUARDANDO) else []


# --- por dentro ---


def _minha(viagem):
	"""A Viagem de quem tem o caminhão: o Contratado do Frete, e não a Empresa que contratou."""
	eu, v = papel.ativo(), papel.achar(VIAGEM, viagem)
	if not v or not (v.caminhoneiro == eu.caminhoneiro if eu.caminhoneiro else v.transportadora == eu.empresa):
		frappe.throw(_("Só quem tem o caminhão escolhe quem dirige."), frappe.PermissionError)
	return v


def _venceu(v):
	return v.situacao == AGUARDANDO and get_datetime(v.responder_ate) <= now_datetime()


def _dono(v):
	return {"empresa": v.transportadora} if v.transportadora else {"caminhoneiro": v.caminhoneiro}


def _escolhe(v):
	return bool(v.transportadora) or motoristas.tem_mais_de_um_caminhao(v.caminhoneiro)


def _quem(v, motorista, travar=False):
	"""{motorista, pessoa, cpf, nome} de quem vai dirigir, com as mesmas travas do aceite de um Frete."""
	if motorista:
		filtros = {"name": motorista, **_dono(v), "acesso": "Ativo"}
		m = _escolhe(v) and frappe.db.get_value(motoristas.DOCTYPE, filtros, ["name as motorista", "pessoa", "cpf", "nome"], as_dict=True, for_update=travar)
		if not m:
			frappe.throw(_("Escolha um motorista seu que já aceitou o convite."))
	elif v.caminhoneiro:
		m = frappe.db.get_value("Caminhoneiro", v.caminhoneiro, ["pessoa", "cpf", "nome"], as_dict=True)
		m.motorista = None
	else:
		frappe.throw(_("Escolha quem dirige."))
	if motivo := _impede(m.pessoa, m.nome):
		frappe.throw(motivo)
	return m


def _impedimento(pessoa):
	"""Por que esta pessoa não dirige agora, em palavras para ela."""
	cnh = cadastro.cnh_de(pessoa)
	return cnh["texto"] if cnh["situacao"] != cadastro.EM_ORDEM else moderacao.impedimento(pessoa=pessoa)


def _impede(pessoa, nome):
	"""O mesmo, para quem atribui: sem o dado da CNH nem o motivo do bloqueio, que são da pessoa."""
	motivo = _impedimento(pessoa)
	if not motivo or pessoa == logada():
		return motivo
	return _("{0} não pode dirigir agora: há uma pendência no cadastro. O motivo aparece para {0} no app.").format(nome)


def _empregado_da_frota(v):
	return bool(v.motorista and frappe.db.get_value(motoristas.DOCTYPE, v.motorista, "empregado"))


def _recusas(v):
	"""Quem não pôde levar esta Viagem. O motivo é só do Gestor, ou do Caminhoneiro dono: o Operador sabe quem, e não por quê."""
	recusas = frappe.db.get_values(RECUSA, {"viagem": v.name}, ["motorista", "motivo", "creation"], as_dict=True, order_by="creation desc")
	le = recusas and papel.ativo().papel != "Operador"
	return [{"nome": frappe.db.get_value(motoristas.DOCTYPE, r.motorista, "nome"), "motivo": decrypt(r.motivo) if le else None, "quando": r.creation} for r in recusas]


def _do_condutor(v):
	return contratado.motorista_de(v, frappe.db.get_value("Pessoa", v.condutor, "cpf"))


def _para_o_motorista(v):
	doc, f = cargas.do_frete(cargas.chave(v)), frappe.get_doc(FRETE, v.frete)
	entrega = doc.paradas[-1]
	return {
		"name": v.name, "frete": v.frete, "situacao": v.situacao, "responder_ate": v.responder_ate, "rota": _rota(doc), "placas": f.placas,
		"dono": motoristas.nome_do_dono(frappe._dict(_dono(v))), "coleta_inicio": doc.coleta_inicio, "coleta_fim": doc.coleta_fim,
		"entrega_inicio": entrega.janela_inicio, "entrega_fim": entrega.janela_fim, "distancia_km": f.distancia_km, "empregado": _empregado_da_frota(v),
	}  # fmt: skip


def _quem_atribuiu(v):
	c = frappe._dict(transportadora=v.transportadora, caminhoneiro=v.caminhoneiro)
	return contratado.pessoas_da_empresa(v.transportadora, v.flags.por or v.atribuida_por) if v.transportadora else contratado.pessoas(c)


def _avisar_que_saiu(pessoa, v, doc):
	_avisar([papel_ativo.destino(pessoa, "motorista")], "cancelamento", f"nao-e-mais-sua:{v.name}:{v.modified}", _("A Viagem não é mais sua"), _("A Viagem de {0} passou para outra pessoa ou foi desfeita. Você não precisa fazer nada.").format(_rota(doc)), tela="frete/avisos")
