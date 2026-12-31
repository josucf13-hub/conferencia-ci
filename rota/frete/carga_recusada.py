"""A carga recusada na entrega (#111): o destino dela, e o que a Parada, a Carga e o Frete da devolução precisam saber dele.

Quem leva abre a Ocorrência "Recusa" na entrega, da carga toda ou de uma parte. A Parada só fecha quando a carga tem destino, e
até lá a Estadia conta. A Empresa que contratou escolhe, por `rota.frete.ocorrencia`:

- a devolução: um Frete novo, pago por ela e acima do piso, oferecido primeiro a quem trouxe a carga. Se ele recusa ou o
  convite vence, ela publica ou convida outro caminhão;
- outro lugar para deixar a carga. Em outro município, só com outro MDF-e na mesma Nota.

Sem resposta em 5 horas corridas, o caso vai para a equipe no Desk, e a Empresa ainda pode responder antes dela. No Frete externo
(#107) quem o registrou diz sozinho onde deixou, sem prazo. No repasse (#114) o caso é do Frete do TAC, e quem escolhe é a
Transportadora. Quem chama as funções daqui já travou a Carga, salvo onde diz o contrário.
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, flt, get_datetime, now_datetime

from rota.emissor.liberacao import UFS
from rota.frete import carga as cargas, contratacao, contratado, dividida, divisao, empregado, filas, nota as notas, papel, ponto, repassado
from rota.frete.contratacao import _avisar, _rota, _travado, _travar
from rota.frete.doctype.viagem.viagem import ENCERRADAS
from rota.frete.interrupcao import CONTRATADO
from rota.nucleo import auditoria, avisos
from rota.nucleo.documentos import so_digitos

DOCTYPE = "Carga Recusada"
RECUSA = "Recusa"  # o tipo da Ocorrência
TOTAL, PARCIAL = "Total", "Parcial"
COM_A_EMPRESA, OFERTA, COM_A_PLATAFORMA = "Com a Empresa", "Oferta feita", "Com a plataforma"
COM_DESTINO, RECEBIDA, CANCELADA = "Com destino", "Recebida", "Cancelada"
SEM_DESTINO = (COM_A_EMPRESA, OFERTA, COM_A_PLATAFORMA)
DEVOLUCAO, OUTRO_CAMINHAO, OUTRO_LUGAR = "Devolução", "Outro caminhão", "Outro lugar"
PRAZO = 5  # horas corridas, até a equipe mudar em Parâmetros do Frete


# --- o caso ---


def abrir(v, o, recusaram):
	"""Junto com a Ocorrência, na mesma transação. Um caso por entrega."""
	linha = _linha(v, o.parada)
	if o.lado != CONTRATADO or repassado.filho_de(v.frete):
		frappe.throw(_("Quem registra a carga recusada é quem está com ela na entrega."))
	if recusaram not in (TOTAL, PARCIAL):
		frappe.throw(_("Diga se recusaram a carga toda ou só uma parte."))
	if not linha or linha.tipo != "Entrega" or linha.situacao != "Chegou":
		frappe.throw(_("A carga é recusada na entrega. Escolha a Parada da entrega, depois do Cheguei e antes do Liberado."))
	if recusaram == TOTAL and frappe.db.exists("Registro da Parada", {"viagem": v.name, "parada": o.parada, "tipo": ["in", ("Canhoto", "Confirmação")]}):
		frappe.throw(_("Quem recebe já assinou esta entrega. Se recusaram uma parte, registre só ela."))
	if da_parada(v, o.parada):
		frappe.throw(_("A recusa nesta entrega já foi registrada."))
	caso = frappe.get_doc({
		"doctype": DOCTYPE, "ocorrencia": o.name, "viagem": v.name, "frete": v.frete, "carga": v.carga, "parada": o.parada,
		"contratante": v.contratante, **contratado.campos(v), "recusaram": recusaram, "situacao": COM_A_EMPRESA,
		"responder_ate": _novo_prazo() if v.carga else None,
	})  # fmt: skip
	_gravar(caso)
	return caso


def da_parada(v, parada):
	return _um({"viagem": v.name, "parada": parada, "situacao": ["!=", CANCELADA]})


def da_ocorrencia(ocorrencia):
	return _um({"ocorrencia": ocorrencia})


def sem_destino(v):
	"""Alguma entrega desta Viagem espera o destino da carga recusada."""
	return bool(frappe.db.exists(DOCTYPE, {"viagem": v.name, "situacao": ["in", SEM_DESTINO]}))


def exigir_destino(v):
	if sem_destino(v):
		frappe.throw(_("Há carga recusada sem destino nesta Viagem. Escolha antes para onde ela vai."))


# --- a Parada ---


def ninguem_recebeu(v, linha):
	"""Recusaram tudo, e a carga já tem destino: não há comprovante a esperar."""
	return bool(frappe.db.exists(DOCTYPE, {"viagem": v.name, "parada": linha.parada, "recusaram": TOTAL, "situacao": COM_DESTINO}))


def conferir_a_parada(v, linha, tipo):
	"""O comprovante e o Liberado na entrega com carga recusada. Quem assina depois de recusar tudo recebeu a carga: a oferta cai."""
	caso = da_parada(v, linha.parada)
	if not caso:
		return
	if tipo != "Saída":
		if caso.recusaram == TOTAL and caso.situacao == COM_DESTINO:
			frappe.throw(_("A carga foi recusada e já tem destino: {0}. O comprovante desta entrega não vale mais.").format(_(caso.destino).lower()))
		if caso.recusaram == TOTAL and caso.situacao in SEM_DESTINO:
			_fechar(caso, RECEBIDA)
		return
	if caso.situacao in SEM_DESTINO:
		if not v.carga:
			frappe.throw(_("A carga recusada ainda não tem destino. Diga na Ocorrência onde ela vai ficar."))
		frappe.throw(_("A carga recusada ainda não tem destino, e o caminhão só é liberado com ele. A espera continua contando para a Estadia."))
	if v.carga and (falta := _falta_o_mdfe(v, caso)):  # no externo (#107) o app só lembra
		frappe.throw(falta)


def ao_liberar(v, linha):
	"""A situação da Parada, se houve recusa nela."""
	caso = da_parada(v, linha.parada)
	if not caso or caso.situacao != COM_DESTINO:
		return None
	if v.troca != notas.PEDIDA:  # no externo (#107) o caminhão sai antes do MDF-e novo, e a Nota segue esperando
		v.troca = None
	return "Concluída com ressalva" if caso.recusaram == PARCIAL else "Recusada"


def _falta_o_mdfe(v, caso):
	"""A carga só segue para outro município com o MDF-e novo da mesma Nota. No externo é um lembrete, e quem emitiu fora do app também lê."""
	if caso.destino != OUTRO_LUGAR or (v.troca != notas.PEDIDA and notas.todos_os_documentos(v)):
		return None
	if not v.troca:
		return None if v.carga or not _noutro_municipio(v, caso.parada, caso.cod_mun) else _("A carga vai para {0}/{1}. Se o documento dela saiu fora do app, encerre lá o MDF-e antigo e emita outro para o novo destino antes de seguir.").format(caso.municipio, caso.uf)
	if v.troca == notas.PEDIDA:
		texto = _("A carga vai para {0}/{1}, e falta o MDF-e novo. Quem emitiu abre a Nota e encerra o MDF-e antigo no município desta entrega.").format(caso.municipio, caso.uf)
		return texto if v.carga else " ".join([texto, _("Faça isso antes do Liberado: depois da última entrega a Viagem termina, e o app não prepara outro.")])
	return _("A carga vai para {0}/{1}, e falta o MDF-e novo. Quem emite abre a Nota, confere e toca em Emitir.").format(caso.municipio, caso.uf)


def _lembrete(v, caso):
	"""O que falta para a carga seguir. No externo (#107) continua valendo com o caminhão já fora da entrega."""
	saiu = _linha(v, caso.parada).saiu_em
	return caso.situacao == COM_DESTINO and (not saiu or (not v.carga and v.troca and v.situacao not in ENCERRADAS)) and _falta_o_mdfe(v, caso) or None


def _noutro_municipio(v, parada, cod_mun):
	entrega = next(p for p in cargas.do_frete(cargas.chave(v)).paradas if p.name == parada)
	return cod_mun != (entrega.cod_mun or ponto.cod_mun(entrega.cep, entrega.municipio, entrega.uf))


def descargas(v):
	"""{ordem da entrega: para onde ela vai}, para o MDF-e novo da mesma Nota; vazio se as entregas são as de sempre."""
	caso = _um({"viagem": v.name, "situacao": COM_DESTINO, "destino": OUTRO_LUGAR})
	return {_linha(v, caso.parada).ordem: {k: caso.get(k) for k in ("cod_mun", "municipio", "uf", "cep")}} if caso else {}


# --- o destino ---


def exigir_que_responda(caso):
	"""A Empresa responde enquanto a carga não tem destino, uma resposta por vez."""
	if not caso or caso.situacao not in SEM_DESTINO:
		frappe.throw(_("Esta carga não espera mais um destino."))
	if caso.devolucao and frappe.db.exists("Frete", {"carga": caso.devolucao, "situacao": "Convidado"}):
		frappe.throw(_("Há um convite aberto para a devolução desta carga. Espere a resposta dele."))


def as_que_voltam(carga, caso):
	"""As linhas da Divisão da entrega que recusou (#115), na ordem das coletas."""
	return [x for x in divisao.do_frete(carga, carga) if not caso or x.entrega.name == caso.parada]


def quem_trouxe(caso, contratante):
	"""O Contratado que trouxe a carga, se a devolução ainda pode ser oferecida primeiro a ele; senão, None."""
	c = frappe._dict(contratado.campos(caso))
	if caso.oferta_recusada_em or contratado.impedimento(c):
		return None
	try:
		empregado.exigir_que_nao_seja(contratante, c, True)
	except frappe.ValidationError:  # a Empresa não lê o motivo: só publica para outro caminhão
		frappe.clear_last_message()
		return None
	return c


def devolver(caso, nova, c):
	"""Grava a Carga da devolução no lugar da anterior, já com o convite a quem trouxe (`c`), se é a vez dele."""
	_retirar_a_oferta(caso)
	cargas._gravar(nova)
	caso.devolucao = nova.name
	convite = None
	if c:
		convite = contratacao._convidar(nova.name, c)
		caso.update({"situacao": OFERTA, "responder_ate": None, "decidir_ate": None})
	_gravar(caso)
	auditoria.registrar("Devolução publicada", {"valor": nova.valor, "piso": nova.piso, "a_quem_trouxe": bool(c)}, documento=nova)
	return convite


def apontar_o_lugar(caso, lugar):
	"""Outro lugar para deixar a carga, pela Empresa ou pela equipe. Quem chama grava o caso."""
	uf, municipio, endereco, cep = (lugar.uf or "").strip().upper(), (lugar.municipio or "").strip(), (lugar.endereco or "").strip(), so_digitos(lugar.cep or "")
	if len(cep) != 8 or uf not in UFS or not municipio or not endereco:
		frappe.throw(_("Informe o CEP, a UF, o município e o endereço de onde a carga vai ficar."))
	if not (cod_mun := ponto.cod_mun(cep, municipio, uf)):
		frappe.throw(_("Não achamos {0}/{1}. Confira o nome do município e a UF.").format(municipio, uf))
	v = frappe.get_doc("Viagem", caso.viagem)
	muda, da_entrega = _noutro_municipio(v, caso.parada, cod_mun), [nota for nota, _grupos in notas.grupos_da(v, caso.parada)]
	if muda and v.carga:
		if any(nota["na_cidade"] for nota in da_entrega):
			frappe.throw(_("Este frete é dentro da cidade e saiu com NFS-e. Para levar a carga a outro município, publique a devolução."))
		# As entregas que faltam nas outras Notas têm o MDF-e delas, e a SEFAZ não aceita dois da mesma placa para a mesma UF (611, #115).
		nela = {nota["nota"] for nota in da_entrega}
		falta = lambda w: any(  # noqa: E731
			x.entrega.uf == uf and not _linha(w, x.entrega.name).saiu_em
			for linhas, nota in notas._notas(w) if not nota["na_cidade"] and nota["nota"] not in nela for x in linhas
		)  # fmt: skip
		if (o := dividida.outra_viagem(v)) and falta(o):  # a Empresa não fica sabendo para onde vai a outra carga (#117)
			frappe.throw(_("Este caminhão não pode levar a carga para {0} agora. Escolha outro lugar ou publique a devolução.").format(uf))
		if falta(v):
			frappe.throw(_("Este caminhão ainda tem outra entrega em {0}, com outro MDF-e, e a SEFAZ não aceita dois para o mesmo estado. Escolha outro lugar ou publique a devolução.").format(uf))
	# No externo (#107), só se o CT-e saiu pelo app; o que segura o MDF-e novo é a própria Nota, que diz qual encerrar antes.
	if muda and (v.carga or any(nota["ctes"] and not nota["na_cidade"] for nota in da_entrega)):
		v.troca = notas.PEDIDA
		contratacao._gravar(v)
	_retirar_a_oferta(caso)
	caso.update({
		"situacao": COM_DESTINO, "destino": OUTRO_LUGAR, "cep": cep, "uf": uf, "municipio": municipio, "cod_mun": cod_mun, "endereco": endereco,
		"devolucao": None, "responder_ate": None,
	})  # fmt: skip
	auditoria.registrar("Destino da carga recusada", {"destino": OUTRO_LUGAR, "cod_mun": cod_mun}, documento=caso)


def ao_recusarem(carga):
	"""O convite desta Carga foi recusado ou venceu. Se era o de quem trouxe, a Empresa tem outro prazo para responder."""
	if caso := _um({"devolucao": carga, "situacao": OFERTA}):
		caso.update({"situacao": COM_A_EMPRESA, "oferta_recusada_em": now_datetime(), "responder_ate": _novo_prazo()})
		_gravar(caso)


def ao_contratar(doc, frete):
	"""Alguém fechou a devolução: a carga tem destino."""
	if doc.devolucao_de and (caso := _um({"devolucao": doc.name, "situacao": ["in", SEM_DESTINO]})):
		mesmo = (caso.caminhoneiro or None, caso.transportadora or None) == (frete.caminhoneiro or None, frete.transportadora or None)
		caso.update({"situacao": COM_DESTINO, "destino": DEVOLUCAO if mesmo else OUTRO_CAMINHAO, "responder_ate": None, "decidir_ate": None})
		_gravar(caso)


def ao_reabrir(carga):
	"""O Frete da devolução caiu antes da coleta: se o caminhão ainda está na entrega, a carga volta a esperar destino."""
	caso = _um({"devolucao": carga, "situacao": COM_DESTINO})
	if caso and not _linha(frappe.get_doc("Viagem", caso.viagem), caso.parada).saiu_em:
		caso.update({"situacao": COM_A_EMPRESA, "destino": None, "oferta_recusada_em": now_datetime(), "responder_ate": _novo_prazo()})
		_gravar(caso)


def ao_cancelar(v):
	"""O Frete da carga recusada foi cancelado: quem diz o destino é o cancelamento (#108)."""
	for nome in frappe.db.get_values(DOCTYPE, {"viagem": v.name, "situacao": ["in", SEM_DESTINO]}, "name", pluck=True) if v else ():
		_fechar(frappe.get_doc(DOCTYPE, nome), CANCELADA)


def ao_desfazer(v):
	"""A plataforma desfez o cancelamento: a carga recusada volta a esperar a Empresa."""
	caso = _um({"viagem": v.name, "situacao": CANCELADA})
	if caso and not _linha(v, caso.parada).saiu_em:
		caso.update({"situacao": COM_A_EMPRESA, "responder_ate": _novo_prazo()})
		_gravar(caso)


def esperar_o_liberado(v):
	"""Quem leva a própria devolução sai antes da entrega que recusou: as duas esperas não contam ao mesmo tempo."""
	de = v.carga and frappe.db.get_value(cargas.DOCTYPE, v.carga, "devolucao_de")
	antes = de and frappe.db.get_value("Viagem", {"carga": de, "condutor": v.condutor, "situacao": ["not in", ENCERRADAS]})
	if antes:
		frappe.throw(_("Toque antes em Liberado na entrega que recusou a carga. A devolução começa depois dele."))


# --- o prazo ---


def vencer():
	"""Job a cada 5 minutos, sem trava de quem chama: a Empresa não respondeu no prazo, e o caso vai para a fila da equipe."""
	if not papel.ligado():
		return
	filtros = {"situacao": COM_A_EMPRESA, "responder_ate": ["<", now_datetime()]}
	for nome, frete, carga in frappe.db.get_values(DOCTYPE, filtros, ["name", "frete", "carga"]):
		try:
			if not (caso := _travado(_levar_a_equipe, nome, carga or frete)):
				continue
			texto = _("A Empresa não disse em {0} horas para onde vai a carga recusada do Frete de {1}. O caso está com a plataforma, que fala com os dois lados. O caminhão espera na entrega, e a Estadia continua contando. A Empresa ainda pode responder no app.")
			_avisar(_os_lados(caso), "ocorrencia", f"recusa-plataforma:{nome}:{caso.decidir_ate}", _("Carga recusada sem resposta"), texto.format(f"{_horas():g}", _da_rota(caso)), tela=f"frete/ocorrencia?f={caso.frete}")
		except Exception:  # um caso com problema não prende os outros
			frappe.db.rollback()
			frappe.log_error(f"Carga recusada sem resposta não foi para a equipe: {nome}")


def _levar_a_equipe(nome, carga):
	_travar(carga)
	caso = frappe.get_doc(DOCTYPE, nome)
	if caso.situacao != COM_A_EMPRESA or get_datetime(caso.responder_ate) >= now_datetime():
		return None
	caso.update({"situacao": COM_A_PLATAFORMA, "decidir_ate": now_datetime()})
	_gravar(caso)
	auditoria.registrar("Carga recusada foi para a plataforma", documento=caso)
	return caso


def avisar_a_decisao(caso):
	"""No on_update do Desk: o aviso sai junto com a decisão."""
	auditoria.registrar("Carga recusada decidida pela plataforma", {"destino": caso.destino}, documento=caso)
	texto, fora = _onde_deixar(caso, _("A plataforma indicou onde deixar a carga recusada do Frete de {0}: {1}, {2}/{3}."))
	avisos.avisar(
		_os_lados(caso), "plataforma", f"recusa-decidida:{caso.name}", _("Destino da carga recusada"),
		f"{texto} " + _("O que a plataforma conferiu: {0}").format(caso.resposta), f"{fora} {_(filas.LEIA_NO_APP)}", tela="frete/avisos",
	)  # fmt: skip


def avisar_o_lugar(caso):
	"""A Empresa indicou onde deixar. Fora da trava."""
	textos = _onde_deixar(caso, _("A Empresa indicou onde deixar a carga recusada do Frete de {0}: {1}, {2}/{3}."))
	_avisar(contratado.pessoas(caso) if caso.carga else [], "ocorrencia", f"recusa-lugar:{caso.name}", _("Destino da carga recusada"), *textos, tela=f"frete/ocorrencia?f={caso.frete}")


def _onde_deixar(caso, texto):
	"""O do app e o de fora, sem o endereço."""
	return [f"{texto.format(_da_rota(caso), onde, caso.municipio, caso.uf)} {_proximo_passo(caso)}" for onde in (caso.endereco, _("endereço no app"))]


def _proximo_passo(caso):
	if frappe.db.get_value("Viagem", caso.viagem, "troca") == notas.PEDIDA:
		return _("Quem emitiu encerra o MDF-e no município da entrega e emite o novo pela mesma Nota. O caminhão só é liberado com ele.")
	return _("O caminhão já pode ser liberado na entrega.")


# --- a tela ---


def da_tela(o, eu):
	"""O caso na Ocorrência. Sem valor nenhum: o da devolução está na Carga dela, que só os dois lados abrem."""
	if not (caso := da_ocorrencia(o.name)):
		return None
	v = frappe.get_doc("Viagem", caso.viagem)
	responde = eu.decide and caso.situacao in SEM_DESTINO and caso.situacao != OFERTA
	das_notas = [n for d in (v, repassado.outra_viagem(v)) if d for n in divisao.lidas(d)]
	convite = caso.situacao == OFERTA and not eu.so_dirijo and frappe.db.get_value("Frete", {"carga": caso.devolucao, "situacao": "Convidado"})
	return {
		**{k: caso.get(k) for k in ("recusaram", "situacao", "responder_ate", "destino", "cep", "uf", "municipio", "endereco")},
		"pode_devolver": bool(responde and v.carga), "pode_indicar": bool(responde), "primeiro": not caso.oferta_recusada_em,
		"devolucao": None if eu.so_dirijo else caso.devolucao, "convite": convite or None,
		"falta": _lembrete(v, caso),
		"falta_o_insucesso": any(n["falta_o_insucesso"] for n in das_notas),
	}


def da_viagem(v, linha):
	"""O que a tela da Viagem mostra na Parada."""
	caso = linha.tipo == "Entrega" and da_parada(v, linha.parada)
	if not caso:
		return None
	return {
		"recusaram": caso.recusaram, "situacao": caso.situacao, "destino": caso.destino, "responder_ate": caso.responder_ate,
		"falta": _lembrete(v, caso),
	}  # fmt: skip


# --- por dentro ---


def _gravar(caso):
	caso.flags.do_app = True
	contratacao._gravar(caso)


def _um(filtros):
	nome = frappe.db.get_value(DOCTYPE, filtros, "name", order_by="creation desc")
	return frappe.get_doc(DOCTYPE, nome) if nome else None


def _linha(v, parada):
	return next((p for p in v.paradas if p.parada == parada), None)


def _horas():
	return flt(frappe.get_cached_doc("Parametros do Frete").prazo_da_carga_recusada) or PRAZO


def _novo_prazo():
	return add_to_date(now_datetime(), hours=_horas())


def _fechar(caso, situacao):
	_retirar_a_oferta(caso)
	caso.update({"situacao": situacao, "responder_ate": None, "decidir_ate": None})
	_gravar(caso)


def _retirar_a_oferta(caso):
	"""A Carga da devolução que ninguém fechou sai, com o convite aberto dela."""
	if not caso.devolucao or not (doc := frappe.get_doc(cargas.DOCTYPE, caso.devolucao)).situacao in cargas.ABERTAS:
		return
	caso.devolucao = None
	# Antes do convite: sem a Carga, a recusa dele não volta a este caso. Pelo banco, porque o Desk chama no meio do validate.
	frappe.db.set_value(DOCTYPE, caso.name, "devolucao", None, update_modified=False)
	for nome in frappe.db.get_values("Frete", {"carga": doc.name, "situacao": "Convidado"}, "name", pluck=True):
		if convite := contratacao._encerrar_convite(nome, doc.name):
			texto = _("A oferta da devolução de {0} não vale mais. Você não precisa responder.").format(_rota(doc))
			avisos.avisar(contratado.pessoas(convite), "convite", f"convite-retirado:{nome}", _("Oferta retirada"), texto, tela="frete/fretes")
	doc.reload()
	doc.situacao = "Cancelada"
	cargas._gravar(doc)


def _os_lados(caso):
	return [*contratado.pessoas(caso), *contratado.pessoas_da_empresa(caso.contratante, frappe.db.get_value(cargas.DOCTYPE, caso.carga, "publicado_por"))]


def _da_rota(caso):
	return _rota(cargas.do_frete(cargas.chave(caso)))
