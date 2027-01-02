"""A Ocorrência e a Viagem interrompida (#109).

Quem leva a carga, quem dirige e a Empresa que contratou abrem a Ocorrência, e o outro lado é avisado. A de quem leva entra
pela mesma fila sem sinal do Cheguei, com a hora refeita pelo servidor. Acidente, roubo ou pane com o caminhão carregado na
estrada deixam a Viagem "Interrompida", de onde só se sai por um de três caminhos:

- quem leva diz que seguiu (`retomar`), com o mesmo caminhão ou, depois de `ciot.trocar_caminhao`, com outro dele (#110): aí só
  com o MDF-e e o CIOT novos;
- o Gestor da Empresa conclui com o que foi feito (`concluir_parcial`): o trecho rodado é pago pela conta do #108. No Transbordo
  (`transbordar`), na mesma transação o restante da carga vai ao Mural como outra Carga, e segue noutro Frete;
- o Gestor cancela o Frete, por `rota.frete.cancelamento`, que avisa aqui (`ao_cancelar`).

A Recusa (#111) não para a Viagem: segura a Parada até a carga ter destino. O caso dela fica em `rota.frete.carga_recusada`, e a
Empresa escolhe aqui: publicar a devolução (`devolver`) ou indicar outro lugar (`onde_deixar`).

No Frete externo (#107) não há Empresa no app: quem o registrou escolhe e encerra sozinho, sem aviso e sem recurso.
Avaria e falta nunca mexem no valor do frete: o que os dois lados acertarem fica como valor a pagar por fora. O DocType não
tem papel do app: tudo sai daqui, e quem só dirige (#112) nunca recebe valor.
No repasse (#114) a Ocorrência que para a Viagem é a do Frete do TAC, e quem escolhe é a Transportadora. O Embarcador é avisado
e a vê no Frete dele, sem valor, sem a resolução dos dois e sem o CIOT.
"""

import hashlib

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from rota.emissor import por_referencia
from rota.emissor.ciot import passou_da_antt
from rota.frete import atribuicao, cancelamento, carga as cargas, carga_recusada, ciot, contratado, dividida, divisao, estadia, nota as notas, pagamento, papel, recurso, repassado, repasse, viagem as viagens
from rota.frete.carga import Num
from rota.frete.contratacao import _avisar, _gravar, _rota, _travado, _travar, ciots, faltam
from rota.frete.interrupcao import (
	ABERTA, ACORDADO, CONTRATADO, CONTRATANTE, DOCTYPE, ENCERRADA, IMPRECISA, PARCIAL, PROPOSTO, RECUSADO, ROUBO, SIMULADA, encerrar_por, parada_na, que_parou, responder_ate,
)  # fmt: skip
from rota.nucleo import auditoria, formatos, jobs
from rota.nucleo.doctype.pessoa.pessoa import logada

PARAM = ("Acidente", ROUBO, "Pane")  # docs/fluxos.md, jornada 9
NA_ESTRADA = ("Em trânsito", "Na entrega")  # só nestas a Ocorrência interrompe a Viagem
COM_ACORDO = ("Avaria", "Falta")
TEXTO_MAXIMO = 2000
DO_REPASSE = "Este Frete é um repasse. Termine com o que foi feito: a sua Viagem volta para \"A atribuir\", e você põe um caminhão seu ou repassa a outro TAC."
MDFE_ABERTO = "O MDF-e também continua aberto. Quem emitiu só o encerra se o caminhão não for mais seguir, no município onde ele parou. Se ele seguir, o mesmo MDF-e vale."
MDFE_ENCERRADO = "O MDF-e desta Viagem foi encerrado. Para o caminhão seguir, é preciso outro. Primeiro, quem dirige toca em O caminhão seguiu viagem: a Viagem continua parada, e o app prepara a Nota. Depois, quem emite abre a Nota e toca em Emitir. Com o MDF-e autorizado, quem dirige toca de novo."
SO_O_GESTOR = "Só o Gestor da Empresa que contratou faz isto."


# --- o que o app faz ---


@frappe.whitelist(methods=["POST"])
def ver(frete: str):
	"""As Ocorrências da Viagem deste Frete, o que a pessoa pode fazer agora e o que falta com o MDF-e e o CIOT."""
	v = viagens.do_frete(frete)
	return _visao(v, _quem(v))


@frappe.whitelist(methods=["GET"])
def foto(ocorrencia: str):
	papel.ativo_ou_motorista()  # antes de procurar, como em viagem.foto
	doc = papel.achar(DOCTYPE, ocorrencia)
	v = doc and _da_viagem(doc.viagem)
	if not v or not viagens._do_embarcador(v):
		_quem(v)
	if not doc.foto:
		frappe.throw(_("Esta Ocorrência não tem foto."), frappe.DoesNotExistError)
	viagens.mostrar_foto(doc)


@frappe.whitelist(methods=["POST"])
def abrir(
	viagem: str, tipo: str, descricao: str, id_local: str, parada: str | None = None, boletim: str | None = None, foto: str | None = None,
	foto_hash: str | None = None, relogios: dict | str | None = None, posicao: dict | str | None = None,
	recusaram: str | None = None,
):  # fmt: skip
	"""Abre a Ocorrência. Pode chegar horas depois e mais de uma vez: o `id_local` repetido devolve a que já está.
	`recusaram`: na Recusa, "Total" ou "Parcial"."""
	recebido, v = now_datetime(), papel.achar(viagens.DOCTYPE, viagem)
	eu = _quem(v)
	descricao = (descricao or "").strip()
	if tipo not in _tipos():
		frappe.throw(_("Escolha o que aconteceu."))
	if not descricao or len(descricao) > TEXTO_MAXIMO:
		frappe.throw(_("Conte o que aconteceu, em até {0} letras.").format(TEXTO_MAXIMO))
	dados = frappe._dict(
		tipo=tipo, descricao=descricao, id_local=id_local, parada=parada, recusaram=recusaram, boletim=_boletim(boletim) if tipo == ROUBO else None, recebido_em=recebido,
		imagem=viagens._imagem(foto, foto_hash) if foto else None, relogios=frappe.parse_json(relogios),
		# A posição só prova onde o caminhão está se vem de quem está nele.
		posicao=viagens._posicao(frappe.parse_json(posicao)) if eu.dirijo else None,
	)  # fmt: skip
	v, nova = _travado(_abrir, v.name, cargas.chave(v), eu, dados)
	if nova and tipo == carga_recusada.RECUSA:
		for d in (v, repassado.outra_viagem(v)):
			# Quem emite registra o insucesso nos CT-e desta entrega.
			for nota, grupos in notas.grupos_da(d, parada if d is v else repassado._par(v, d, parada)) if d else ():
				_travado(por_referencia.informar_tentativa, nota["referencia"], nova.hora, dados.imagem, [g for g in grupos if g])
	if nova:
		_avisar_a_abertura(v, nova, eu)
		if nova.interrompeu and (o := dividida.outra_viagem(v, andando=True)):  # o caminhão é um só (#117); o que aconteceu, só quem contratou esta lê
			_avisar_a_empresa(o, f"caminhao-parou:{nova.name}", _("A Viagem parou"), _(
				"O caminhão do Frete de {0} parou na estrada. Antes de mexer na sua carga, fale com quem leva. Veja no app, em Ocorrências, o que fazer com os documentos. O app avisa quando ele voltar a andar."
			))  # fmt: skip
	return _visao(v, eu)


def _abrir(viagem, carga, eu, dados):
	_travar(carga)
	v = _da_viagem(viagem)
	if frappe.db.exists(DOCTYPE, {"viagem": viagem, "id_local": dados.id_local}):
		return v, None
	if not v.iniciada_em or v.situacao == "Cancelada":
		frappe.throw(_("A Ocorrência é de uma Viagem que já começou. Esta está em \"{0}\".").format(v.situacao))
	if dados.parada and dados.parada not in {p.parada for p in v.paradas}:
		frappe.throw(_("Esta Parada não é desta Viagem."))
	h = viagens.hora_do_registro(v, dados.recebido_em, dados.relogios) if dados.relogios else frappe._dict(hora=dados.recebido_em, offline=False, alterado=False)
	p, parou = dados.posicao, eu.lado == CONTRATADO and dados.tipo in PARAM and v.situacao in NA_ESTRADA and not repassado.filho_de(v.frete)
	motivos = [motivo for motivo, vale in (
		("Sem sinal", h.offline), (viagens.RELOGIO_MUDADO, h.alterado), (viagens.SEM_POSICAO, eu.dirijo and not p),
		(IMPRECISA, p and p.precisao > _raio()), (SIMULADA, p and p.simulada),
	) if vale]  # fmt: skip
	o = frappe.get_doc({
		"doctype": DOCTYPE, "frete": v.frete, "carga": v.carga, "viagem": v.name, "parada": dados.parada, "contratante": v.contratante,
		"caminhoneiro": v.caminhoneiro, "transportadora": v.transportadora, "tipo": dados.tipo, "lado": eu.lado, "aberta_por": logada(),
		"descricao": dados.descricao, "boletim": dados.boletim, "hora": h.hora, "offline": h.offline, "recebido_em": dados.recebido_em,
		"motivos": "; ".join(motivos), "interrompeu": parou, "id_local": dados.id_local, "relogios": frappe.as_json(dados.relogios or {}),
		"foto_hash": hashlib.sha256(dados.imagem).hexdigest() if dados.imagem else None,
		**({"latitude": p.latitude, "longitude": p.longitude, "precisao_m": p.precisao} if p else {}),
	})  # fmt: skip
	if parou:
		v.situacao = "Interrompida"
		_gravar(v)
	_gravar(o)
	if o.tipo == carga_recusada.RECUSA:
		carga_recusada.abrir(v, o, dados.recusaram)
	if dados.imagem:
		viagens.guardar_foto(o, dados.imagem, "ocorrencia")
	auditoria.registrar("Ocorrência aberta", {"tipo": o.tipo, "lado": o.lado, "parou": bool(parou), "motivos": o.motivos}, documento=o)
	return v, o


@frappe.whitelist(methods=["POST"])
def informar_boletim(ocorrencia: str, boletim: str):
	"""O número do boletim do roubo sai depois do fato: quem leva completa quando tiver."""
	o, v, eu = _minha(ocorrencia)
	if eu.lado != CONTRATADO or o.tipo != ROUBO:
		frappe.throw(_("O boletim é da Ocorrência de roubo ou furto, e quem informa é quem leva a carga."))
	boletim = _boletim(boletim)
	if not boletim:
		frappe.throw(_("Escreva o número do boletim."))
	_travado(_informar_boletim, o.name, cargas.chave(v), boletim)
	return _visao(v, eu)


def _informar_boletim(ocorrencia, carga, boletim):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	o.boletim = boletim
	_gravar(o)


@frappe.whitelist(methods=["POST"])
def retomar(viagem: str, relogios: dict | str | None = None, id_local: str | None = None):
	"""O caminhão seguiu: a Viagem volta a andar, e a Ocorrência continua aberta até a Empresa encerrar. De novo, não muda
	nada. `id_local` vem da fila do aparelho e não faz falta: a situação já impede contar duas vezes."""
	recebido, v = now_datetime(), papel.achar(viagens.DOCTYPE, viagem)
	eu = _quem(v)
	if eu.lado != CONTRATADO:
		frappe.throw(_("Quem diz que o caminhão seguiu é quem leva a carga."), frappe.PermissionError)
	if v.carga and v.situacao == "Interrompida" and not v.troca and not notas.todos_os_documentos(v):
		_travado(notas.pedir_outro_mdfe, v.name, cargas.chave(v))
		notas.montar_se_der(v.frete)
	v, o = _travado(_retomar, v.name, cargas.chave(v), recebido, frappe.parse_json(relogios))
	for d in (v, _do_pai(v), dividida.outra_viagem(v, andando=True)) if o else ():
		if d:
			_avisar_a_empresa(d, f"ocorrencia-seguiu:{o.name}", _("A Viagem seguiu"), _("O caminhão do Frete de {0} voltou a andar em {1}."), formatos.data_hora(o.retomada_em))
	return _visao(v, eu)


def _retomar(viagem, carga, recebido, relogios):
	_travar(carga)
	v, o = _da_viagem(viagem), None
	if v.situacao != "Interrompida":
		if parada_na(v, retomada_em=["is", "set"]) and v.situacao not in viagens.ENCERRADAS:
			return v, None
		frappe.throw(_("Com a Viagem em \"{0}\", não dá para seguir. Fale com quem contratou.").format(v.situacao))
	if frappe.db.get_value("Frete", v.frete, "situacao") != "Em execução":
		frappe.throw(_("Este Frete está com o cancelamento pendente. A Viagem só segue se ele for desfeito."))
	if not (o := que_parou(v)):
		frappe.throw(_("Quem diz que o caminhão seguiu é o Caminhoneiro que está levando a carga."), frappe.PermissionError)
	if v.carga and (falta := _falta_para_seguir(v)):
		frappe.throw(" ".join([_("A carga só volta a andar com os documentos novos autorizados."), *falta]))
	if v.troca != notas.PEDIDA:  # no externo (#107) o app só lembra, e a Nota segue esperando
		v.troca = None
	o.retomada_em = viagens.hora_do_registro(v, recebido, relogios, o.hora).hora if relogios else recebido
	v.situacao = "Na entrega" if any(p.situacao == "Chegou" for p in v.paradas) else "Em trânsito"
	_gravar(v)
	_gravar(o)
	auditoria.registrar("Viagem retomada", {"hora": str(o.retomada_em)}, documento=v)
	return v, o


@frappe.whitelist(methods=["POST"])
def concluir_parcial(ocorrencia: str, resolucao: str | None = None):
	"""A Viagem parada termina com o que foi feito, e o app mostra quanto se deve. De novo, não muda nada."""
	o, v, eu = _minha(ocorrencia)
	if not eu.decide:
		frappe.throw(_(SO_O_GESTOR), frappe.PermissionError)
	v, o, agora = _travado(_concluir_parcial, o.name, cargas.chave(v), (resolucao or "").strip()[:TEXTO_MAXIMO])
	if agora:
		_depois_da_parcial(v, o)
	return _visao(v, eu)


def _depois_da_parcial(v, o):
	_fazer_a_conta(o.name)
	f = frappe.get_doc("Frete", v.frete)
	ciot.pedir_o_encerramento(f)
	if f.frete_pai:
		cancelamento._avisar_do_pai(f, o, _avisar)
	_avisar(
		[*contratado.pessoas(f), *contratado.pessoas_que_emitem(f)] if v.carga else [], "ocorrencia", f"ocorrencia-parcial:{o.name}", _("A Viagem terminou no caminho"),
		_("A Empresa encerrou a Viagem de {0} com o que foi feito. Veja no app o valor do trecho, o que fazer com os documentos e até quando você pode recorrer.").format(_rota(_carga(v))), tela=f"frete/ocorrencia?f={v.frete}",
	)  # fmt: skip


@frappe.whitelist(methods=["POST"])
def restante(ocorrencia: str):
	"""O que a tela de publicar já traz preenchido. No Transbordo (#110), a mesma carga e a mesma entrega: a Empresa informa onde o
	caminhão parou, as janelas e o valor. Na devolução (#111), a coleta é onde recusaram, e a entrega, onde a carga foi coletada."""
	o, v, eu = _minha(ocorrencia)
	if not eu.decide:
		frappe.throw(_(SO_O_GESTOR), frappe.PermissionError)
	doc = _carga(v)
	campos = ("tipo_carga", "eixos", "veiculo_exigido", "produto", "ncm", "peso_kg", "quem_paga", "forma_de_pagamento", "prazo_dias_uteis", "seguro_proprio", "seguro_apolice")
	if o.tipo == carga_recusada.RECUSA:
		caso = carga_recusada.da_ocorrencia(o.name)
		linhas = carga_recusada.as_que_voltam(doc, caso)
		coleta, entrega = (p.as_dict(no_nulls=True) for p in (linhas[0].entrega, linhas[0].coleta))
		return {
			**{c: doc.get(c) for c in campos}, "peso_kg": sum(x.peso_kg for x in linhas), "coleta": {**coleta, "tipo": "Coleta"}, "entrega": {**entrega, "tipo": "Entrega"}, "rota": _rota(doc),
			"a_quem_trouxe": bool(caso and carga_recusada.quem_trouxe(caso, v.contratante)), "impedimento": _impede_a_devolucao(caso, v),
		}  # fmt: skip
	faltam_, linhas = _a_bordo(v, doc)
	varias = {"paradas": [p.as_dict(no_nulls=True) for p in faltam_], "divisao": linhas} if len(faltam_) > 1 else {}  # (#115)
	feitas = {p.parada for p in v.paradas if p.saiu_em}
	por_carregar = [f"{p.municipio}/{p.uf}" for p in doc.paradas if p.tipo == "Coleta" and p.name not in feitas]
	return {
		**{c: doc.get(c) for c in campos}, "peso_kg": sum(x["peso_kg"] for x in linhas), "entrega": (faltam_ or doc.paradas)[-1].as_dict(no_nulls=True), **varias, "rota": _rota(doc),
		"impedimento": _impede_o_transbordo(o, v), "por_carregar": por_carregar,
	}  # fmt: skip


def _a_bordo(v, carga):
	"""(as entregas que faltam do que o caminhão parado leva, o peso de cada uma), com a ordem na Carga do Transbordo: a coleta 1 é onde ele
	parou. A coleta que ele não fez não tem o que passar a outro caminhão: a Empresa a publica numa Carga nova (#115)."""
	feitas, pesos = {p.parada for p in v.paradas if p.saiu_em}, {}
	for x in divisao.do_frete(frappe.get_doc("Frete", v.frete), carga):
		if x.coleta.name in feitas and x.entrega.name not in feitas:
			pesos[x.entrega.name] = pesos.get(x.entrega.name, 0) + x.peso_kg
	paradas = [p for p in carga.paradas if p.name in pesos]
	return paradas, [{"coleta": 1, "entrega": i, "peso_kg": pesos[p.name]} for i, p in enumerate(paradas, 2)]


def transbordar(ocorrencia, nova):
	"""`nova` é a Carga já conferida por `carga.publicar`. Numa transação só, a Viagem parada termina com o que foi feito, e o
	restante da carga vai ao Mural. Depois de uma conclusão parcial sem Transbordo, só publica."""
	o, v, eu = _minha(ocorrencia)
	if not eu.decide:
		frappe.throw(_(SO_O_GESTOR), frappe.PermissionError)
	v, o, agora = _travado(_transbordar, o.name, cargas.chave(v), nova)
	if agora:
		_depois_da_parcial(v, o)


def _transbordar(ocorrencia, carga, nova):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	viagem = _da_viagem(o.viagem)
	if motivo := _impede_o_transbordo(o, viagem):
		frappe.throw(motivo)
	antes = frappe.get_doc(cargas.DOCTYPE, carga)
	faltam_, linhas = _a_bordo(viagem, antes)
	if any(nova.get(c) != antes.get(c) for c in ("tipo_carga", "ncm")) or [p.cep for p in nova.paradas[1:]] != [p.cep for p in faltam_] or flt(nova.peso_kg) > sum(x["peso_kg"] for x in linhas):
		frappe.throw(_("O Transbordo leva o restante da mesma carga à mesma entrega. Confira o tipo, o NCM, o peso e o CEP da entrega."))
	v, o, agora = _concluir_parcial(ocorrencia, carga, _("Transbordo: o restante da carga segue com outro transportador."))
	nova.set("__islocal", 1)  # a transação repetida insere de novo
	nova.update({"name": None, "transbordo_de": o.frete})
	cargas._gravar(nova)
	auditoria.registrar("Transbordo publicado", {"frete": o.frete, "valor": nova.valor, "piso": nova.piso}, documento=nova)
	return v, o, agora


def devolver(ocorrencia, nova):
	"""`nova` é a Carga já conferida por `carga.publicar`, com o valor no piso. A primeira oferta é de quem trouxe a carga, na mesma
	transação; se ele recusou ou não pode fechar Frete, ela sai para outro caminhão."""
	o, v, eu = _minha(ocorrencia)
	if not eu.decide:
		frappe.throw(_(SO_O_GESTOR), frappe.PermissionError)
	convite = _travado(_devolver, o.name, cargas.chave(v), nova)
	if convite:
		_avisar(
			contratado.pessoas(convite), "convite", f"convite:{convite.name}", _("Devolução paga da carga recusada"),
			_("A Empresa oferece primeiro a você levar de volta a carga recusada, de {0}, num Frete novo e pago. Você pode recusar. Responda em Meus Fretes até {1}.").format(_rota(nova), formatos.data_hora(convite.convite_vence_em)), tela="frete/fretes",
		)  # fmt: skip


def _devolver(ocorrencia, carga, nova):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	v, caso = _da_viagem(o.viagem), carga_recusada.da_ocorrencia(ocorrencia)
	if motivo := _impede_a_devolucao(caso, v):
		frappe.throw(motivo)
	carga_recusada.exigir_que_responda(caso)
	antes = frappe.get_doc(cargas.DOCTYPE, carga)
	volta = carga_recusada.as_que_voltam(antes, caso)
	if any(nova.get(c) != antes.get(c) for c in ("tipo_carga", "ncm")) or nova.paradas[0].cep != volta[0].entrega.cep or flt(nova.peso_kg) > sum(x.peso_kg for x in volta):
		frappe.throw(_("A devolução sai da entrega que recusou, com a mesma carga. Confira o tipo, o NCM, o peso e o CEP da coleta."))
	c = carga_recusada.quem_trouxe(caso, v.contratante)
	if c and nova.modalidade != "Convite":
		frappe.throw(_("A primeira oferta da devolução é de quem trouxe a carga. Publique como Convite: o app convida ele."))
	nova.set("__islocal", 1)  # a transação repetida insere de novo
	nova.update({"name": None, "devolucao_de": carga})
	return carga_recusada.devolver(caso, nova, c)


def _impede_a_devolucao(caso, v):
	if not v.carga:
		return _("O Frete externo não tem devolução pelo app.")
	if not caso:
		return _("Esta Ocorrência não é de carga recusada.")
	return None


@frappe.whitelist(methods=["POST"])
def onde_deixar(ocorrencia: str, cep: str, uf: str, municipio: str, endereco: str):
	"""A Empresa indica outro lugar para deixar a carga recusada; no Frete externo, quem o registrou."""
	o, v, eu = _minha(ocorrencia)
	if not eu.decide:
		frappe.throw(_(SO_O_GESTOR), frappe.PermissionError)
	caso = _travado(_onde_deixar, o.name, cargas.chave(v), frappe._dict(cep=cep, uf=uf, municipio=municipio, endereco=endereco))
	carga_recusada.avisar_o_lugar(caso)
	notas.montar_se_der(v.frete)  # o MDF-e pode já estar encerrado
	return _visao(v, eu)


def _onde_deixar(ocorrencia, carga, lugar):
	_travar(carga)
	caso = carga_recusada.da_ocorrencia(ocorrencia)
	carga_recusada.exigir_que_responda(caso)
	carga_recusada.apontar_o_lugar(caso, lugar)
	carga_recusada._gravar(caso)
	return caso


def _impede_o_transbordo(o, v):
	"""Por que o restante desta carga não vai a outro transportador agora, ou None."""
	if not v.carga:
		return _("O Frete externo não tem Transbordo pelo app.")
	if repassado.pai_de(v.frete):
		return _(DO_REPASSE)
	if o.tipo == ROUBO:
		return _("Levaram a carga: não há o que passar a outro caminhão.")
	if o.caminho != PARCIAL and not _parada(o):
		return _('Esta Viagem não está mais parada. Ela está em "{0}".').format(v.situacao)
	if _o_transbordo(o.frete):
		return _("O restante desta carga já foi publicado.")
	return None


def _o_transbordo(frete):
	"""A Carga que leva o restante da deste Frete, se ainda vale. A que venceu no Mural sem ninguém não impede outra."""
	c = frappe.db.get_value(cargas.DOCTYPE, {"transbordo_de": frete, "situacao": ["not in", ("Cancelada", "Vencida")]}, ["name", "situacao", "coleta_fim"], order_by="creation desc", as_dict=True)
	return c.name if c and (c.situacao not in cargas.ABERTAS or c.coleta_fim > now_datetime()) else None


def _concluir_parcial(ocorrencia, carga, resolucao):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	v = _da_viagem(o.viagem)
	if o.caminho == PARCIAL:
		return v, o, False
	atual = que_parou(v)
	carga_recusada.exigir_destino(v)
	if v.situacao != "Interrompida" or not atual or atual.name != o.name:
		frappe.throw(_('Esta Viagem não está mais parada. Ela está em "{0}".').format(v.situacao))
	f = frappe.get_doc("Frete", v.frete)
	if f.situacao != "Em execução":
		frappe.throw(_("Este Frete está em \"{0}\": não dá para concluir com o que foi feito.").format(f.situacao))
	agora = now_datetime()
	for linha in v.paradas:  # parado na entrega, sem Liberado: a espera vai até ele parar
		if linha.chegou_em and not linha.saiu_em:
			estadia.acertar_a_espera(f, v, linha, cancelamento._chegada(v, linha), o.hora)
	encerrar_por(o, PARCIAL, resolucao, agora, conta=cancelamento.A_FAZER)  # antes da Viagem: no repasse, é o que solta a do pai
	v.update({"situacao": "Entregue", "entregue_em": agora})
	_gravar(v)
	viagens.concluir(v, parcial=True)
	auditoria.registrar("Viagem interrompida concluída com o que foi feito", documento=o)
	return v, o, True


@frappe.whitelist(methods=["POST"])
def encerrar(ocorrencia: str, resolucao: str):
	"""O Gestor de quem contratou encerra com uma resolução; no Frete externo, quem o registrou."""
	o, v, eu = _minha(ocorrencia)
	if not eu.decide:
		frappe.throw(_(SO_O_GESTOR), frappe.PermissionError)
	resolucao = (resolucao or "").strip()
	if not resolucao or len(resolucao) > TEXTO_MAXIMO:
		frappe.throw(_("Escreva como a Ocorrência foi resolvida."))
	o, agora = _travado(_encerrar, o.name, cargas.chave(v), resolucao)
	if agora:
		_avisar_o_contratado(v, f"ocorrencia-encerrada:{o.name}", _("Ocorrência encerrada"), _("A Empresa encerrou a Ocorrência do Frete de {0}. Leia a resolução no app."))
	return _visao(v, eu)


def _encerrar(ocorrencia, carga, resolucao):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	if o.situacao == ENCERRADA:
		return o, False
	if _parada(o):
		frappe.throw(_("A Viagem está parada por esta Ocorrência. Escolha antes o que fazer com ela, ou espere o caminhão seguir."))
	if o.tipo == carga_recusada.RECUSA:
		carga_recusada.exigir_destino(_da_viagem(o.viagem))
	if o.acordo == PROPOSTO:
		frappe.throw(_("Há um valor proposto sem resposta nesta Ocorrência. Respondam antes de encerrar."))
	o.update({"situacao": ENCERRADA, "resolucao": resolucao, "encerrada_em": now_datetime()})
	_gravar(o)
	auditoria.registrar("Ocorrência encerrada", {"tipo": o.tipo}, documento=o)
	return o, True


# --- a que ninguém resolve (rota.frete.sem_movimento) ---


@frappe.whitelist(methods=["POST"])
def ainda_aberta(ocorrencia: str):
	"""A resposta de uma parte ao aviso de Ocorrência sem movimento: sai da fila da equipe, e a contagem recomeça. Fora da fila,
	não muda nada."""
	o, v, eu = _da_parte(ocorrencia)
	if _travado(_responder_ao_aviso, o.name, cargas.chave(v), eu.lado):
		_avisar_o_outro(v, eu.lado, f"ocorrencia-ainda-aberta:{o.name}:{now_datetime()}", _("Ocorrência ainda não resolvida"), _("O outro lado respondeu que a Ocorrência do Frete de {0} ainda não foi resolvida. Ela continua aberta. Veja no app."))
	return _visao(v, eu)


def _responder_ao_aviso(ocorrencia, carga, lado):
	_travar(carga)
	if not responder_ate(ocorrencia):
		return False
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	_gravar(o)  # só muda o `modified`, de onde conta o prazo
	auditoria.registrar("Ocorrência ainda não resolvida", {"lado": lado}, documento=o)
	return True


@frappe.whitelist(methods=["POST"])
def reabrir(ocorrencia: str):
	"""Qualquer parte desfaz o encerramento sem solução, enquanto o Frete estiver guardado: no fim do prazo os dois saem juntos."""
	o, v, eu = _da_parte(ocorrencia)
	if _travado(_reabrir, o.name, cargas.chave(v), eu.lado):
		_avisar_o_outro(v, eu.lado, f"ocorrencia-reaberta:{o.name}:{now_datetime()}", _("Ocorrência reaberta"), _("O outro lado reabriu a Ocorrência do Frete de {0}. Veja no app."))
	return _visao(v, eu)


def _reabrir(ocorrencia, carga, lado):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	if o.situacao == ABERTA:
		return False
	if not o.sem_solucao:
		frappe.throw(_("Só se reabre a Ocorrência que a nossa equipe encerrou sem solução registrada."))
	o.update({"situacao": ABERTA, "sem_solucao": 0, "resolucao": None, "encerrada_em": None})
	_gravar(o)
	auditoria.registrar("Ocorrência reaberta", {"lado": lado}, documento=o)
	return True


def _da_parte(ocorrencia):
	o, v, eu = _minha(ocorrencia)
	if eu.so_dirijo:
		frappe.throw(_("Quem responde é quem contratou ou quem leva a carga."), frappe.PermissionError)
	return o, v, eu


# --- avaria e falta: só por acordo dos dois lados ---


@frappe.whitelist(methods=["POST"])
def propor(ocorrencia: str, valor: Num):
	"""Um lado propõe quanto o Contratado paga pela avaria ou pela falta. Só vale quando o outro aceita, e nunca sai do frete."""
	o, v, eu = _do_acordo(ocorrencia)
	valor = cargas._valor(valor)
	o = _travado(_propor, o.name, cargas.chave(v), eu.lado, valor)
	_avisar_o_outro(v, eu.lado, f"ocorrencia-proposta:{o.name}:{o.modified}", _("Valor proposto na Ocorrência"), _("O outro lado propôs um valor pela avaria ou falta no Frete de {0}. Leia e responda no app."))
	return _visao(v, eu)


def _propor(ocorrencia, carga, lado, valor):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	if o.situacao != ABERTA or o.acordo == ACORDADO:
		frappe.throw(_("Esta Ocorrência já tem acordo ou já foi encerrada."))
	o.update({"acordo": PROPOSTO, "valor_do_acordo": valor, "proposto_por": lado})
	_gravar(o)
	auditoria.registrar("Valor proposto na Ocorrência", {"valor": valor, "lado": lado}, documento=o)
	return o


@frappe.whitelist(methods=["POST"])
def responder(ocorrencia: str, aceito: Num, valor: Num):
	"""O outro lado aceita ou recusa. `valor` é o que ele leu na tela: se a proposta mudou no meio, nada se acorda."""
	o, v, eu = _do_acordo(ocorrencia)
	o = _travado(_responder, o.name, cargas.chave(v), eu.lado, bool(cint(aceito)), flt(valor, 2))
	texto = _("O outro lado aceitou o valor proposto na Ocorrência do Frete de {0}. Ele é acertado por fora e não sai do frete.") if o.acordo == ACORDADO else _(
		"O outro lado recusou o valor proposto na Ocorrência do Frete de {0}. Nada mudou no frete."
	)  # fmt: skip
	_avisar_o_outro(v, eu.lado, f"ocorrencia-resposta:{o.name}:{o.modified}", _("Resposta ao valor da Ocorrência"), texto)
	return _visao(v, eu)


def _responder(ocorrencia, carga, lado, aceito, valor):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, ocorrencia)
	if o.situacao != ABERTA or o.acordo != PROPOSTO:
		frappe.throw(_("Não há valor esperando resposta nesta Ocorrência."))
	if o.proposto_por == lado:
		frappe.throw(_("Quem responde é o outro lado."), frappe.PermissionError)
	if flt(o.valor_do_acordo, 2) != valor:
		frappe.throw(_("O valor proposto mudou para {0}. Leia de novo antes de responder.").format(formatos.reais(o.valor_do_acordo)))
	o.update({"acordo": ACORDADO, "acordado_em": now_datetime()} if aceito else {"acordo": RECUSADO})
	_gravar(o)
	auditoria.registrar("Acordo registrado na Ocorrência" if aceito else "Valor recusado na Ocorrência", {"valor": o.valor_do_acordo, "lado": lado}, documento=o)
	return o


def _do_acordo(ocorrencia):
	o, v, eu = _minha(ocorrencia)
	if not eu.assina:
		frappe.throw(_("Só o Caminhoneiro ou o Gestor acerta valor."), frappe.PermissionError)
	if o.tipo not in COM_ACORDO or not o.carga:
		frappe.throw(_("Só avaria e falta de um Frete contratado pelo app têm valor a acertar."))
	return o, v, eu


# --- a conta do trecho ---


def acompanhar():
	"""Job a cada 5 minutos: a conta do trecho que esperava o servidor de rota ou o encerramento do MDF-e."""
	if not papel.ligado():
		return
	jobs.um_a_um("Conta do trecho não feita", frappe.db.get_values(DOCTYPE, {"conta": cancelamento.A_FAZER}, "name", pluck=True), _fazer_a_conta)


# --- por dentro ---


def _fazer_a_conta(nome):
	"""Fora da trava, porque pergunta ao servidor de rota. A conta é a do cancelamento: uma só para os dois (#108)."""
	o = frappe.get_doc(DOCTYPE, nome)
	v, f = _da_viagem(o.viagem), frappe.get_doc("Frete", o.frete)
	# `Viagem.documentos_autorizados` volta a 0 com o MDF-e encerrado: quem diz se a Nota saiu são os documentos dela.
	saiu = any(d["situacao"] in ("Autorizado", "Encerrado") for n in divisao.lidas(v) for d in n["documentos"])
	nota = _travado(divisao.soltar, v) if saiu else {"acao": None, "parou_em": None}
	aberto, encerrou_em = repasse.onde_encerrou(f, o.decidida_em)
	# Sem a localização do trajeto: quem a ligou só concordou em usá-la na conta do Frete cancelado (#108).
	if conta := cancelamento.conta_do_trecho(f, v, o.decidida_em, None, nota["parou_em"] or encerrou_em, nota["acao"] == "Encerrar" or aberto):
		_travado(_gravar_a_conta, nome, cargas.chave(o), conta)


def _gravar_a_conta(nome, carga, conta):
	_travar(carga)
	o = frappe.get_doc(DOCTYPE, nome)
	if o.conta == cancelamento.A_FAZER:  # a decisão de um recurso pode ter chegado antes
		o.update({**conta, "conta_em": now_datetime()})
		_gravar(o)


def _parada(o):
	return bool(o.interrompeu and not o.retomada_em and not o.caminho)


def _da_viagem(nome):
	return frappe.get_doc(viagens.DOCTYPE, nome)


def _carga(v):
	return cargas.do_frete(cargas.chave(v))


def _raio():
	return cint(frappe.get_cached_doc("Parametros do Frete").raio_da_parada) or viagens.RAIO


def _tipos():
	return frappe.get_meta(DOCTYPE).get_field("tipo").options.split("\n")


def _boletim(texto):
	return " ".join((texto or "").split())[:60] or None


def _minha(ocorrencia):
	o = papel.achar(DOCTYPE, ocorrencia)
	v = o and _da_viagem(o.viagem)
	return o, v, _quem(v)


def _quem(v):
	"""O lado de quem está logado e o que ele pode: `dirijo` agora; `so_dirijo`, sem ver valor (#112); `assina` valor pelo lado
	dele; `decide` o que fazer com a Viagem parada e encerra. Quem não é parte é recusado."""
	eu = papel.ativo_ou_motorista()
	if not v:
		papel.recusar()
	dirijo = atribuicao.dirige_agora(v)
	contratante = bool(eu.empresa) and v.contratante == eu.empresa
	dono = v.caminhoneiro == eu.caminhoneiro if eu.caminhoneiro else bool(eu.empresa) and v.transportadora == eu.empresa
	if not (dirijo or contratante or dono):
		papel.recusar()
	assina = (contratante or dono) and eu.papel in ("Caminhoneiro", "Gestor")
	return frappe._dict(
		lado=CONTRATANTE if contratante else CONTRATADO, dirijo=dirijo, so_dirijo=not (contratante or dono), assina=assina,
		decide=assina and (contratante if v.carga else dono),
	)  # fmt: skip


def _avisar_a_abertura(v, o, eu):
	"""O outro lado, e o dono do caminhão quando quem abriu foi o motorista. Fora do app, nem o tipo nem o que foi escrito."""
	if not v.carga:  # no externo (#107) não há a quem avisar, e ele mesmo abriu ou o motorista dele
		return _avisar(contratado.pessoas(v) if eu.so_dirijo else [], "ocorrencia", f"ocorrencia:{o.name}", *_textos_da_abertura(v, o), tela=f"frete/ocorrencia?f={v.frete}")
	if eu.lado == CONTRATADO and (pai := _do_pai(v)):
		_avisar_a_empresa(pai, f"ocorrencia:{o.name}", _("Ocorrência nova"), _("Há uma Ocorrência nova com o caminhão que leva a Carga de {0}. Quem resolve é a Transportadora. Veja no app."))
	for d in (v, _do_pai(v)) if o.tipo == carga_recusada.RECUSA else ():
		if d and any(n["falta_o_insucesso"] for n in divisao.lidas(d)):
			_avisar(contratado.pessoas_que_emitem(d), "documento", f"insucesso:{o.name}", _("Registre o insucesso na entrega"), _(
				"A entrega do Frete de {0} não deu certo. Quem emitiu o CT-e abre a Nota e toca em Insucesso na entrega. A hora já está lá."
			).format(_rota(_carga(d))), tela=f"frete/viagem?f={d.frete}")  # fmt: skip
	pessoas = contratado.pessoas(v) if eu.lado == CONTRATANTE else [*_da_empresa(v), *(contratado.pessoas(v) if eu.so_dirijo else [])]
	_avisar(pessoas, "ocorrencia", f"ocorrencia:{o.name}", *_textos_da_abertura(v, o), tela=f"frete/ocorrencia?f={v.frete}")


def _textos_da_abertura(v, o):
	assunto = _("A Viagem parou") if o.interrompeu else _("Ocorrência nova")
	fora = _("Há uma Ocorrência nova no Frete de {0}.").format(_rota(_carga(v)))
	if o.tipo == carga_recusada.RECUSA and v.carga:
		fora += " " + _("A Empresa que contratou precisa responder no app até {0}. O caminhão espera na entrega, e a Estadia conta.").format(formatos.data_hora(carga_recusada.da_ocorrencia(o.name).responder_ate))
	if o.interrompeu:
		fora += " " + _("O caminhão parou, e a Empresa que contratou escolhe o que fazer.")
	return assunto, f"{fora} {_(o.tipo)}: {o.descricao}", f"{fora} {_('Leia no app.')}"


def _avisar_a_empresa(v, ocasiao, assunto, texto, *partes):
	_avisar(_da_empresa(v), "ocorrencia", ocasiao, assunto, texto.format(_rota(_carga(v)), *partes), tela=f"frete/ocorrencia?f={v.frete}")


def _avisar_o_contratado(v, ocasiao, assunto, texto):
	_avisar(contratado.pessoas(v) if v.carga else [], "ocorrencia", ocasiao, assunto, texto.format(_rota(_carga(v))), tela=f"frete/ocorrencia?f={v.frete}")


def _avisar_o_outro(v, lado, *aviso):
	(_avisar_a_empresa if lado == CONTRATADO else _avisar_o_contratado)(v, *aviso)


def _da_empresa(v):
	return contratado.pessoas_da_empresa(v.contratante, v.carga and frappe.db.get_value(cargas.DOCTYPE, v.carga, "publicado_por"))


def _do_pai(v):
	"""A Viagem do Frete da Transportadora com o Embarcador (#114), se este é o do TAC."""
	pai = repassado.pai_de(v.frete)
	return frappe.get_doc(viagens.DOCTYPE, {"frete": pai}) if pai else None


def _do_filho(v, filho, f, eu):
	"""As do Frete do TAC, para ler no Frete da Transportadora: sem valor nem o que os dois lados de lá combinaram."""
	if not filho:
		return []
	eu = frappe._dict(eu, so_dirijo=True, decide=False, lado=CONTRATANTE)
	linhas = frappe.db.get_values(DOCTYPE, {"viagem": filho.name}, "*", as_dict=True, order_by="hora desc, creation desc")
	return [{**_da_tela(o, f, eu, False), "resolucao": None, "parada": o.parada and repassado._par(filho, v, o.parada), "do_repasse": True} for o in linhas]


def _visao(v, eu):
	v.reload()
	filho = repassado.viagem_do_filho(v)
	f, doc = frappe.get_doc("Frete", v.frete), _carga(v)
	locais = {p.name: p for p in doc.paradas}
	linhas = frappe.db.get_values(DOCTYPE, {"viagem": v.name}, "*", as_dict=True, order_by="hora desc, creation desc")
	correndo = f.situacao == "Em execução"
	return {
		"frete": f.name, "viagem": v.name, "rota": _rota(doc), "situacao": v.situacao, "situacao_do_frete": f.situacao, "externo": not v.carga,
		**{k: eu[k] for k in ("lado", "dirijo", "so_dirijo", "decide", "assina")},
		"paradas": [{"parada": p.parada, "ordem": p.ordem, "tipo": p.tipo, "situacao": p.situacao, "municipio": locais[p.parada].municipio, "uf": locais[p.parada].uf} for p in v.paradas],
		"pode_abrir": bool(v.iniciada_em) and v.situacao != "Cancelada", "pode_retomar": eu.lado == CONTRATADO and v.situacao == "Interrompida" and correndo and not filho,
		"carga": None if eu.so_dirijo else v.carga, "pode_trocar": eu.lado == CONTRATADO and not eu.so_dirijo and v.situacao == "Interrompida" and correndo and not filho and not dividida.com_duas(f), "troca": v.troca,
		"o_que_fazer": _o_que_fazer(v, f, eu.lado), "ocorrencias": [*_do_filho(v, filho, f, eu), *(_da_tela(o, f, eu, correndo) for o in linhas)],
		"repasse": bool(repassado.pai_de(f.name)),
		"recurso": None if eu.so_dirijo else recurso.do_frete(f, eu.lado),
	}  # fmt: skip


def _da_tela(o, f, eu, correndo):
	campos = ("name", "tipo", "lado", "parada", "hora", "offline", "motivos", "descricao", "boletim", "situacao", "interrompeu", "retomada_em", "caminho", "resolucao", "encerrada_em")
	aberta, parada = o.situacao == ABERTA, _parada(o)
	visto = {
		**{k: o[k] for k in campos}, "foto": bool(o.foto), "parada_agora": parada, "pode_escolher": parada and eu.decide and correndo,
		"pode_encerrar": aberta and not parada and eu.decide, "pede_boletim": o.tipo == ROUBO and not o.boletim and eu.lado == CONTRATADO,
		"recusa": carga_recusada.da_tela(o, eu) if o.tipo == carga_recusada.RECUSA else None,
	}  # fmt: skip
	if eu.so_dirijo:
		return visto
	transbordo = eu.decide and o.interrompeu and not o.retomada_em
	tem_acordo = o.tipo in COM_ACORDO and bool(o.carga)
	return {
		**visto, "conta": cancelamento._conta(o, f), "responder_ate": responder_ate(o.name), "pode_reabrir": bool(o.sem_solucao and not aberta),
		"pode_transbordar": bool(transbordo and (correndo or o.caminho == PARCIAL) and not _impede_o_transbordo(o, _da_viagem(o.viagem))),
		"transbordo": _o_transbordo(o.frete) if eu.lado == CONTRATANTE and o.caminho == PARCIAL else None,
		"acordo": {"situacao": o.acordo, "valor": o.valor_do_acordo, "proposto_por": o.proposto_por, "acordado_em": o.acordado_em} if o.acordo else None,
		"pode_propor": tem_acordo and aberta and eu.assina and o.acordo != ACORDADO,
		"pode_responder": tem_acordo and aberta and eu.assina and o.acordo == PROPOSTO and o.proposto_por != eu.lado,
		# Quem espera o adiantamento vencido não está atrasado por culpa dele (#104).
		"espera_o_adiantamento_desde": pagamento.espera_sem_culpa(f.name) if o.tipo == "Atraso" else None,
	}  # fmt: skip


def _falta_para_seguir(v, so_a_nota=False):
	"""O que falta para a carga andar com o caminhão que assumiu na estrada (#110), em frases. Vazio: já pode."""
	f = frappe.get_doc("Frete", v.frete)
	falta = [] if so_a_nota else [_("Falta {0} do caminhão novo ({1}).").format({"CIOT": _("o CIOT"), "Vale-Pedágio": _("o Vale-Pedágio")}[x], formatos.placas(f.placas)) for x in faltam(f)]
	if notas.todos_os_documentos(v) and v.troca != notas.PEDIDA:
		return falta
	if v.troca == notas.NA_NOTA:
		return [*falta, _("Quem emite abre a Nota, confere e toca em Emitir: sai o MDF-e do caminhão novo, e o CT-e continua o mesmo.")]
	if any(x["mdfe_aberto"] for d in (v, repassado.outra_viagem(v)) if d for x in divisao.lidas(d)):
		falta.append(_("Quem emitiu abre a Nota e encerra o MDF-e do caminhão que parou, no município onde ele está."))
	return falta or [_("O app ainda está preparando a Nota do caminhão novo. Tente de novo em alguns minutos.")]


def _a_antt_encerra(frete, aberto, depois=""):
	"""O prazo do CIOT que ninguém encerra (Portaria SUROC 6/2026, arts. 18, I, e 20, II), com a data de fim informada nele.
	`aberto` e `depois` só valem dentro do prazo: passado ele, o app não sabe se o CIOT continua aberto."""
	fim = next((x.fim_previsto for x in ciots(frete, "Registrado")), None)
	if passou_da_antt(fim):
		return _("Parar a Viagem não encerra o CIOT. Já passaram 5 dias do término previsto ({0}), e a ANTT já pode ter encerrado sozinha: quem gerou o CIOT confere com o parceiro.").format(formatos.data(fim))
	prazo = _("Se ninguém encerrar, a ANTT encerra sozinha 5 dias depois do término previsto{0}.").format(f" ({formatos.data(fim)})" if fim else "")
	return " ".join(x for x in (aberto, prazo, depois) if x)


def _com_duas_cargas(v, f, o, lado):
	"""O caminhão da Carga dividida (#117) parou, por esta Viagem ou pela outra (`o`): com quem falar, e o CIOT e o MDF-e, que são
	os mesmos para as duas. À Empresa, nada da outra."""
	da_empresa = lado == CONTRATANTE
	fale = _("Antes de mexer na sua carga, fale com quem leva.") if da_empresa else _("Antes de mexer na carga, fale com cada Empresa que tem carga nele.")
	frases = [_("Este caminhão saiu para levar a carga de duas Empresas, e o app não troca o caminhão na estrada. {0}").format(fale)]
	if da_empresa and v.situacao in NA_ESTRADA:
		frases.append(_("A sua Viagem não está parada no app. Se a sua carga não puder seguir, peça a quem leva para abrir uma Ocorrência nela: aí você escolhe o que fazer."))
	elif not da_empresa and o and {v.situacao, o.situacao} & {*NA_ESTRADA}:
		frases.append(_("Cada carga tem a sua Viagem no app. Se nenhuma das duas puder seguir, abra uma Ocorrência em cada Viagem: a Empresa só escolhe o que fazer na que está parada."))
	do_ciot = dividida.do_ciot(f)
	gerei = da_empresa and do_ciot == f.name
	quem = _("você, que o gerou") if gerei else _("a Empresa que o gerou")
	retifique = _("veja a retificação com o parceiro antes") if gerei else _("a Empresa que o gerou vê a retificação com o parceiro antes")
	return [
		*frases,
		_a_antt_encerra(
			do_ciot, _("O CIOT é um só para as duas cargas e continua aberto: parar a Viagem não o encerra. Quem encerra é {0}, e só depois que os dois Fretes terminarem.").format(quem),
			_("Se a parada for passar disso, {0}.").format(retifique),
		),  # art. 20, I; o 18, da lotação, não fala em retificar
		*([_(MDFE_ABERTO) + " " + _("Encerrar vale para todas as cargas que estão nele.")] if any(n["mdfe_aberto"] for n in divisao.lidas(v)) else []),
	]  # fmt: skip


def _do_mdfe(v):
	"""O MDF-e do caminhão parado, como está agora; nada, se o app não tem nenhum (na mesma cidade, ou o externo emitido por fora)."""
	notas_ = [n for d in (v, repassado.outra_viagem(v)) if d for n in divisao.lidas(d)]
	if any(n["mdfe_aberto"] for n in notas_):
		return [_(MDFE_ABERTO)]
	return [_(MDFE_ENCERRADO)] if any(d["tipo"] == "MDF-e" and d["situacao"] == "Encerrado" for n in notas_ for d in n["documentos"]) else []


def _o_que_fazer(v, f, lado):
	"""O que quem emitiu faz com o MDF-e e o CIOT. Só parar a Viagem não encerra nenhum dos dois."""
	parou, o = que_parou(v), dividida.outra_viagem(v, andando=True)
	if f.situacao == "Em execução" and v.situacao not in viagens.ENCERRADAS and "Interrompida" in (v.situacao, o and o.situacao) and not v.troca and dividida.com_duas(f):
		return _com_duas_cargas(v, f, o, lado)
	if v.situacao == "Interrompida":
		if f.situacao != "Em execução":
			return [_("O cancelamento do Frete foi pedido. Veja em Cancelamento o que falta fazer com os documentos.")]
		quem = repassado.viagem_do_filho(v) or v
		if quem.troca:
			return _falta_para_seguir(quem, so_a_nota=quem is not v) or [_("Os documentos do caminhão novo estão autorizados. Quem leva já pode tocar em O caminhão seguiu viagem.")]
		return [
			*([_a_antt_encerra(f.name, _("O CIOT continua aberto: parar a Viagem não o encerra."))] if not repassado.filho_de(f.name) else []),
			*_do_mdfe(v),
		]  # fmt: skip
	if not parou or parou.caminho != PARCIAL:
		return []
	if o:
		nao_encerre = _("Não encerre agora, por causa deste Frete, o CIOT nem o MDF-e que também leva a outra carga: os dois ainda valem para ela.")
		return [nao_encerre if lado == CONTRATANTE else _("A outra carga deste caminhão continua na Viagem dela. {0}").format(nao_encerre)]
	return [
		*([_("Quem emitiu abre a Nota e encerra o MDF-e no município onde o caminhão parou. O CT-e continua valendo.")] if any(n["mdfe_aberto"] for n in divisao.lidas(v)) else []),
		*([_("O CIOT ainda precisa ser encerrado por quem o gerou.")] if ciots(f.name, "A encerrar") else []),
	]  # fmt: skip
