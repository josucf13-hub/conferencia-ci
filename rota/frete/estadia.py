"""A Estadia (#105): o que se deve quando o caminhão espera mais de 5 horas numa Parada. Uma por Parada e por Frete.

Nasce no Liberado, na mesma trava da Carga. Com a chegada e a saída no raio e com sinal, não aceita contestação, e a da
coleta entra na primeira Nota. Registro contestável dá à Empresa 48 horas; a equipe decide em 5 dias úteis, no Desk, e o
valor fica fora da primeira Nota, para o documento complementar (#106). Dentro da cidade também fica: pede NFS-e própria.

O valor sai da `tabela_da_estadia` e da capacidade do conjunto, copiada para o Frete ao fechar: nunca do aparelho
nem do peso levado. Nenhum papel do app lê o DocType: só as telas da Viagem e de Pagamentos. Quem registra pode ser o
Motorista (#112), que não vê valor; o aviso, a conta e o acerto são de quem tem o caminhão.
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime

from rota.frete import carga as cargas, contratado, divisao, filas, moderacao, papel, repassado, tabela_da_estadia
from rota.frete.contratacao import _avisar, _da_carga, _gravar, _travado, _travar, pode, travar_com_o_filho
from rota.frete.doctype.viagem.viagem import ENCERRADAS
from rota.nucleo import auditoria, avisos, formatos

DOCTYPE, VIAGEM = "Estadia", "Viagem"
CONTANDO, VALENDO, CONTESTADA, NEGADA = "Contando", "Valendo", "Contestada", "Negada"  # Contando só existe na tela
PARCELA = "Estadia da"
NO_DOCUMENTO, A_ACERTAR, PAGA = "No documento", "A acertar", "Paga"
HORAS_PARA_CONTESTAR = 48
DA_CONTA = ("horas", "capacidade_kg", "valor_tonelada_hora", "carencia_horas", "desconto_horas", "valor")


# --- o que o app faz ---


@frappe.whitelist(methods=["POST"])
def contestar(estadia: str, motivo: str):
	"""A Empresa contesta a Estadia de registro sem sinal ou fora do raio, em 48 horas. De novo, não muda nada."""
	eu = papel.ativo()
	e = papel.achar(DOCTYPE, estadia)
	if not e or not pode(e):
		frappe.throw(_("Esta Estadia não é de um Frete seu."), frappe.PermissionError)
	if eu.empresa != e.contratante:
		frappe.throw(_("Só a Empresa que contratou contesta a Estadia."))
	motivo = (motivo or "").strip()
	if not motivo:
		frappe.throw(_("Escreva por que a espera registrada não está certa."))
	e, nova = _travado(_contestar, e.name, cargas.chave(e), motivo)
	if nova:
		_avisar(contratado.pessoas(e), "pagamento", f"estadia-contestada:{e.name}", _("A Empresa contestou a Estadia"), _(
			"A Empresa contestou a Estadia de {0} na {1} do Frete de {2}. A plataforma decide pelo registro até {3}. Só a Estadia "
			"fica esperando: o resto do pagamento segue como combinado."
		).format(formatos.reais(e.valor), e.tipo.lower(), _da_carga(cargas.chave(e))["rota"], formatos.data_hora(e.decidir_ate)), tela=f"frete/viagem?f={e.frete}")  # fmt: skip
	return _da_tela(e, eu)


def _contestar(estadia, carga, motivo):
	_travar(carga)
	e = frappe.get_doc(DOCTYPE, estadia)
	if e.contestada_em:
		return e, False
	if not e.contestar_ate:
		frappe.throw(_("Esta Estadia não aceita contestação: a chegada e a saída foram registradas no local, com sinal, ou ela ainda não tem valor."))
	if e.situacao not in (VALENDO, CONTESTADA) or now_datetime() > get_datetime(e.contestar_ate):
		frappe.throw(_("A contestação é aceita em até 48 horas depois do Liberado. O prazo foi até {0}.").format(formatos.data_hora(e.contestar_ate)))
	e.update({
		"situacao": CONTESTADA, "contestacao": motivo, "contestada_em": now_datetime(),
		"decidir_ate": moderacao.prazo_da_equipe(), **dict.fromkeys(("resposta", "decidido_em", "decidido_por")),  # a da capacidade, se já saiu, está em Avisos
	})  # fmt: skip
	_gravar_do_app(e)
	auditoria.registrar("Estadia contestada", {"valor": e.valor}, documento=e)
	return e, True


@frappe.whitelist(methods=["POST"])
def contestar_capacidade(viagem: str, parada: str, motivo: str):
	"""A Empresa contesta a capacidade do conjunto até o caminhão sair daquela Parada. Ele sai do mesmo jeito; a Estadia que
	houver fica fora da Nota até a equipe conferir o documento. De novo, não muda nada."""
	eu = papel.ativo()
	v = papel.achar(VIAGEM, viagem)
	f = v and frappe.get_doc("Frete", v.frete)
	if not f or not pode(f):
		frappe.throw(_("Esta Viagem não é de um Frete seu."), frappe.PermissionError)
	if not eu.empresa or eu.empresa != f.contratante:  # o externo (#107) não tem contratante no app
		frappe.throw(_("Só a Empresa que contratou contesta a capacidade."))
	motivo = (motivo or "").strip()
	if not motivo:
		frappe.throw(_("Escreva por que a capacidade não está certa."))
	linha, nova = _travado(_contestar_capacidade, v.name, cargas.chave(v), parada, motivo)
	if nova:
		_avisar(contratado.pessoas(f), "pagamento", f"capacidade-contestada:{linha.name}", _("A Empresa contestou a capacidade"), _(
			"A Empresa contestou a capacidade de {0} t do caminhão do Frete de {1}, na {2}. O caminhão sai normalmente. Se houver Estadia, "
			"ela fica fora da Nota, e você manda a foto do documento do caminhão pelo app, na Viagem."
		).format(tabela_da_estadia.toneladas(repassado.capacidade(f)), _da_carga(cargas.chave(v))["rota"], linha.tipo.lower()), tela=f"frete/viagem?f={f.name}")  # fmt: skip
	return capacidade(v, f, linha, eu)


def _contestar_capacidade(viagem, carga, parada, motivo):
	travar_com_o_filho(carga)
	v = frappe.get_doc(VIAGEM, viagem)
	linha = next((p for p in v.paradas if p.parada == parada), None)
	if not linha:
		frappe.throw(_("Esta Parada não é desta Viagem."))
	if linha.capacidade_contestada_em:
		return linha, False
	if not _aberta(v, linha):
		frappe.throw(_("O caminhão já saiu daqui: a capacidade só se contesta até a saída dele."))
	if not repassado.capacidade(frappe.get_doc("Frete", v.frete)):
		frappe.throw(_("Falta a capacidade do veículo no cadastro: sem ela, o app não calcula a Estadia."))
	linha.update({"capacidade_contestada_em": now_datetime(), "contestacao_da_capacidade": motivo})
	_gravar(v)
	auditoria.registrar("Capacidade contestada", {"parada": linha.tipo}, documento=v)
	return linha, True


@frappe.whitelist(methods=["POST"])
def mandar_documento(estadia: str, foto: str, foto_hash: str):
	"""O Contratado manda a foto do documento do caminhão, e uma de cada reboque. Só quem mandou e a equipe abrem o arquivo:
	a Estadia não tem permissão para mais ninguém, e a tela só diz quantas chegaram."""
	eu = papel.ativo()
	e = papel.achar(DOCTYPE, estadia)
	if not e or not pode(e) or e.contratante == eu.empresa:
		frappe.throw(_("Só quem tem o caminhão manda o documento dele."), frappe.PermissionError)
	from rota.frete.viagem import _imagem  # a Viagem importa a Estadia

	_travado(_guardar_documento, e.name, cargas.chave(e), _imagem(foto, foto_hash))
	return _da_tela(e, eu)


def _guardar_documento(estadia, carga, imagem):
	_travar(carga)
	e = frappe.get_doc(DOCTYPE, estadia)
	if not _espera_documento(e):
		frappe.throw(_("Esta Estadia não espera documento do caminhão."))
	if _documentos(e.name) > contratado.MAXIMO_DE_REBOQUES:
		frappe.throw(_("Já há {0} fotos: a do caminhão e a de cada reboque.").format(contratado.MAXIMO_DE_REBOQUES + 1))
	_gravar(frappe.get_doc({
		"doctype": "File", "file_name": f"documento-{frappe.generate_hash(length=10)}.jpg", "is_private": 1, "content": imagem,
		"attached_to_doctype": DOCTYPE, "attached_to_name": e.name,
	}))  # fmt: skip
	auditoria.registrar("Documento do caminhão enviado", documento=e)


# --- o que o resto do Frete chama ---


def medir(v, linha, saida):
	"""No Liberado de uma Parada, com a Carga já travada: a Estadia, se a espera passou das horas livres. No Frete repassado
	(#114) o mesmo check-in conta duas vezes: a que a Transportadora paga ao TAC e a que ela cobra do Embarcador."""
	for d, p in [par for par in ((v, linha), repassado.no_pai(v, linha.parada)) if par]:
		# A carga trocada de caminhão onde o TAC anterior parou (#110) não é espera na coleta do Embarcador.
		if p.tipo != "Coleta" or not repassado.parou_na_estrada(d.frete):
			_medir(d, p, saida, v.name, linha.parada)


def _medir(v, linha, saida, onde, parada):
	"""`onde` e `parada`: a Viagem e a Parada em que quem dirige fez os registros."""
	f = frappe.get_doc("Frete", v.frete)
	if not tabela_da_estadia.vigente(linha.chegou_em):
		frappe.log_error(f"Estadia sem tabela: {f.name}")  # a saída não se perde; o registro guarda as duas horas
		return
	conta = tabela_da_estadia.calcular(linha.chegou_em, linha.saiu_em, repassado.capacidade(f), f.estadia_tonelada_hora)
	if not conta:
		return
	chegada = frappe.db.get_value(
		"Registro da Parada", {"viagem": onde, "parada": parada, "tipo": "Chegada"}, ["contestavel", "motivos"], as_dict=True
	)
	motivos = [f"{nome}: {r.motivos}" for nome, r in ((_("Chegada"), chegada), (_("Saída"), saida)) if r and r.contestavel]
	if not f.carga:  # no externo (#107) não há quem conteste
		motivos = []
	e = frappe.get_doc({
		"doctype": DOCTYPE, "frete": f.name, "placas": repassado.placas(f), "carga": f.carga, "viagem": v.name, "parada": linha.parada, "tipo": linha.tipo,
		"contratante": f.contratante, "caminhoneiro": f.caminhoneiro, "transportadora": f.transportadora,
		"chegou_em": linha.chegou_em, "saiu_em": linha.saiu_em, **conta, "situacao": VALENDO if conta["valor"] else A_ACERTAR,
		"contestavel": bool(motivos), "motivos": "; ".join(motivos), **(_da_capacidade(linha) if conta["valor"] else {}),
		# A Empresa só soube quando o registro chegou ao servidor; com sinal, é a hora da própria saída.
		"contestar_ate": add_to_date(saida.recebido_em, hours=HORAS_PARA_CONTESTAR) if motivos and conta["valor"] else None,
	})  # fmt: skip
	_gravar_do_app(e)
	auditoria.registrar("Estadia calculada", {"valor": e.valor, "horas": e.horas, "contestavel": e.contestavel}, documento=e)


def acertar_a_espera(f, v, linha, chegou_em, ate):
	"""O Frete caiu com o caminhão parado (#108), sem Liberado: a espera até o pedido fica "A acertar", com o valor da
	tabela e sem documento. A conta é a mesma; a chegada contestável só fica à vista, porque quem acerta são as partes."""
	conta = tabela_da_estadia.calcular(chegou_em, ate, repassado.capacidade(f), f.estadia_tonelada_hora)
	if not conta:
		return
	feito, parada = repassado.execucao(v, linha.parada)
	chegada = frappe.db.get_value("Registro da Parada", {"viagem": feito.name, "parada": parada, "tipo": "Chegada"}, ["contestavel", "motivos"], as_dict=True)
	motivos = f"{_('Chegada')}: {chegada.motivos}" if f.carga and chegada and chegada.contestavel else ""
	e = frappe.get_doc({
		"doctype": DOCTYPE, "frete": f.name, "placas": repassado.placas(f), "carga": f.carga, "viagem": v.name, "parada": linha.parada, "tipo": linha.tipo,
		"contratante": f.contratante, "caminhoneiro": f.caminhoneiro, "transportadora": f.transportadora,
		"chegou_em": chegou_em, "saiu_em": ate, **conta, "situacao": A_ACERTAR, "contestavel": bool(motivos), "motivos": motivos, **(_da_capacidade(linha) if conta["valor"] else {}),
	})  # fmt: skip
	_gravar_do_app(e)
	auditoria.registrar("Estadia calculada", {"valor": e.valor, "horas": e.horas, "contestavel": e.contestavel}, documento=e)


def sair_da_nota(frete):
	"""A Nota não vale mais e não haverá outra (#108): a Estadia que estava nela continua devida, sem documento."""
	for nome in frappe.db.get_values(DOCTYPE, {**_da_nota(frete), "situacao": NO_DOCUMENTO}, "name", pluck=True):
		_mudar(frappe.get_doc(DOCTYPE, nome), A_ACERTAR)


def do_cancelado(frete):
	"""O que se deve de Estadia no Frete cancelado, para o acerto (#108). A contestada espera a equipe; a negada não se deve."""
	campos = ["tipo", "situacao", "horas", "valor", "viagem", "parada"]
	achadas = frappe.db.get_values(DOCTYPE, {"frete": frete, "situacao": ["!=", NEGADA]}, campos, as_dict=True, order_by="chegou_em asc")
	for e in achadas:
		e.parcela = parcela(e)
		del e["viagem"], e["parada"]
	return achadas


def avisar(v, parada):
	"""Depois do Liberado: os dois lados sabem o valor, e a Empresa, até quando pode contestar."""
	pai = repassado.no_pai(v, parada)
	if pai:
		avisar(pai[0], pai[1].parada)
	e = frappe.db.get_value(DOCTYPE, {"frete": v.frete, "parada": parada}, "*", as_dict=True)
	if not e:
		return
	onde, rota = e.tipo.lower(), _da_carga(cargas.chave(e))["rota"]
	if e.situacao == A_ACERTAR:
		texto = _("O caminhão do Frete de {0} ficou parado {1} na {2}, mais que as {3} horas livres. Falta a capacidade do veículo no cadastro, e o app não calculou a Estadia. Acertem o valor entre vocês.").format(rota, _duracao(e.horas), onde, cint(e.carencia_horas))
	else:
		texto = _("O caminhão do Frete de {0} ficou parado {1} na {2}. A Estadia é de {3}. A conta está na tela da Viagem.").format(rota, _duracao(e.horas), onde, formatos.reais(e.valor))
	assunto = _("Estadia na {0}").format(onde)
	do_dono = " " + _("A Empresa contestou a capacidade de {0} t. Mande a foto do documento do caminhão pelo app, na Viagem. A plataforma decide até {1}.").format(
		tabela_da_estadia.toneladas(e.capacidade_kg), formatos.data_hora(e.decidir_ate)
	) if _espera_documento(e) else ""
	_avisar(contratado.pessoas(e), "pagamento", f"estadia:{e.name}", assunto, texto + do_dono, tela=f"frete/viagem?f={e.frete}")
	if pai:
		texto += " " + _("Você paga o TAC no prazo combinado com ele, sem esperar o Embarcador.")
	if e.contestar_ate:
		assunto = _("Estadia que você pode contestar")
		texto += " " + _("Atenção neste registro: {0}. Se ele não está certo, conteste até {1}, no app, na Viagem.").format(e.motivos, formatos.data_hora(e.contestar_ate))
	_avisar(_da_empresa(e), "pagamento", f"estadia-empresa:{e.name}", assunto, texto, tela=f"frete/viagem?f={e.frete}")


def para_a_nota(f, linhas):
	"""Quanto o CT-e de cada uma das `linhas` leva: a Estadia da coleta que ninguém pode contestar, dividida entre os CT-e dela
	pelo critério do frete. Sem linhas (dentro da cidade), nada. Quem chama já travou a Carga e monta a Nota."""
	por_linha = [0.0] * len(linhas)
	filtros = {**_da_nota(f.name), "situacao": ["in", [VALENDO, NO_DOCUMENTO, PAGA]]}
	for nome in frappe.db.get_values(DOCTYPE, filtros, "name", pluck=True):
		e = frappe.get_doc(DOCTYPE, nome)
		dela = [i for i, x in enumerate(linhas) if x.coleta.name == e.parada]
		if not dela:
			continue
		for i, valor in zip(dela, divisao.partes(e.valor, [linhas[i].peso_kg * linhas[i].distancia_km for i in dela])):
			por_linha[i] = flt(por_linha[i] + valor, 2)
		if e.situacao == VALENDO:
			_mudar(e, NO_DOCUMENTO)
	return por_linha


def na_nota(frete):
	"""{parcela: valor} do que já está no total da primeira Nota, pago ou não."""
	achadas = frappe.db.get_values(DOCTYPE, {**_da_nota(frete), "situacao": ["in", [NO_DOCUMENTO, PAGA]]}, ["viagem", "tipo", "parada", "valor"], as_dict=True, order_by="creation asc")
	return {parcela(e): flt(e.valor, 2) for e in achadas}


def parcela(e):
	"""O nome da parcela dela em Pagamentos: "Estadia da coleta", com o número da Parada quando há mais de uma do tipo (#115)."""
	nome = f"{PARCELA} {e.tipo.lower()}"
	paradas = frappe.db.get_values("Parada da Viagem", {"parent": e.viagem, "tipo": e.tipo}, "parada", order_by="idx asc", pluck=True)
	return nome if len(paradas) == 1 else f"{nome} {paradas.index(e.parada) + 1}"


def ao_pagar(frete, da_parcela, recebido):
	"""O Recebi da Estadia de uma Parada, e a correção da equipe que o desfaz."""
	for nome in frappe.db.get_values(DOCTYPE, {"frete": frete, "situacao": NO_DOCUMENTO if recebido else PAGA}, "name", pluck=True):
		e = frappe.get_doc(DOCTYPE, nome)
		if parcela(e) == da_parcela:
			_mudar(e, PAGA if recebido else NO_DOCUMENTO)


def visao(f, linha, eu):
	"""A Estadia da Parada, para os dois lados: a gravada, ou a que está contando com o caminhão ainda lá. Quem só dirige não
	pode receber isto: quem chama confere (`viagem._visao`)."""
	if not linha.chegou_em:
		return None
	if linha.saiu_em or f.situacao in ("Cancelado", "Concluído"):  # concluído sem Liberado: a conclusão parcial (#109)
		e = frappe.db.get_value(DOCTYPE, {"frete": f.name, "parada": linha.parada}, "*", as_dict=True)
		return e and _da_tela(e, eu)
	if not (t := tabela_da_estadia.vigente(linha.chegou_em, f.estadia_tonelada_hora)):
		return None
	agora = now_datetime()
	capacidade = repassado.capacidade(f)
	conta = tabela_da_estadia.calcular(linha.chegou_em, agora, capacidade, f.estadia_tonelada_hora) or {
		**t, "horas": flt((agora - get_datetime(linha.chegou_em)).total_seconds() / 3600, 4), "capacidade_kg": capacidade, "valor": 0,
	}  # fmt: skip
	return {
		**{k: conta[k] for k in DA_CONTA}, "situacao": CONTANDO,
		"conta_desde": add_to_date(linha.chegou_em, seconds=round(t.carencia_horas * 3600)),
	}  # fmt: skip


def capacidade(v, f, linha, eu):
	"""A capacidade do conjunto e a hora parada, à vista dos dois lados desde o Frete fechado. Quem só dirige não recebe."""
	kg = repassado.capacidade(f)
	p = kg and tabela_da_estadia.parado(kg, f.estadia_tonelada_hora)
	if not p:
		return None
	da_empresa = bool(eu.empresa) and f.contratante == eu.empresa
	return {
		**p, "contestacao": linha.contestacao_da_capacidade, "saiu": bool(linha.saiu_em),
		"pode_contestar": da_empresa and _aberta(v, linha) and not linha.capacidade_contestada_em,
	}


def refazer(e):
	"""A equipe conferiu o documento e diz a capacidade: a mesma conta, com ela."""
	conta = tabela_da_estadia.calcular(e.chegou_em, e.saiu_em, e.capacidade_decidida_kg, e.valor_tonelada_hora)
	e.update({"capacidade_kg": conta["capacidade_kg"], "valor": conta["valor"]})


def avisar_a_decisao(e):
	"""A equipe decidiu no Desk: os dois lados leem o texto dela. O número decidido vale para a Parada que ainda vem, se o caminhão
	é o mesmo: o documento conferido é o do que esperou, e não o do que entrou no lugar (#110)."""
	if e.has_value_changed("capacidade_kg"):
		frappe.db.set_value("Frete", {"name": repassado.filho_de(e.frete) or e.frete, "placas": e.placas}, "capacidade_kg", e.capacidade_kg, update_modified=False)
	auditoria.registrar("Contestação da Estadia decidida", {"situacao": e.situacao, "valor": e.valor}, documento=e)
	texto = _("A Estadia de {0} na {1} do Frete de {2} vale.") if e.situacao == VALENDO else _("A Estadia de {0} na {1} do Frete de {2} não vale.")
	texto = texto.format(formatos.reais(e.valor), e.tipo.lower(), _da_carga(cargas.chave(e))["rota"]) + " "
	avisos.avisar(
		[*contratado.pessoas(e), *_da_empresa(e)], "plataforma", f"estadia-decidida:{e.name}:{e.decidido_em}", _("Decisão sobre a Estadia"),
		texto + _("O que a plataforma conferiu: {0}").format(e.resposta), texto + _(filas.LEIA_NO_APP), tela="frete/avisos",
	)  # fmt: skip


# --- por dentro ---


def _aberta(v, linha):
	"""Vale o que o servidor sabe: se o Liberado ficou sem sinal, a Empresa que contestou antes de ele chegar contestou a tempo."""
	return not linha.saiu_em and v.situacao not in ENCERRADAS


def _da_capacidade(linha):
	"""A capacidade contestada na Parada passa para a Estadia que nasceu nela. Como a do registro contestável, ela não entra na
	primeira Nota nem depois de decidida."""
	if not linha.capacidade_contestada_em:
		return {}
	return {"situacao": CONTESTADA, "contestavel": 1, "contestacao_da_capacidade": linha.contestacao_da_capacidade, "decidir_ate": moderacao.prazo_da_equipe()}


def _espera_documento(e):
	return e.situacao == CONTESTADA and bool(e.contestacao_da_capacidade)


def _documentos(estadia):
	return frappe.db.count("File", {"attached_to_doctype": DOCTYPE, "attached_to_name": estadia})


def _da_nota(frete):
	"""A da coleta sem contestação possível: só ela entra na primeira Nota. As outras, e a do frete dentro da cidade, saem na
	Nota só delas, que é a `nota_referencia` (#106)."""
	return {"frete": frete, "tipo": "Coleta", "contestavel": 0, "nota_referencia": ["is", "not set"]}


def _da_tela(e, eu):
	da_empresa = bool(eu.empresa) and e.contratante == eu.empresa
	campos = ("name", "situacao", *DA_CONTA, "contestavel", "motivos", "contestar_ate", "contestacao", "contestacao_da_capacidade", "decidir_ate", "resposta")
	return {
		**{k: e.get(k) for k in campos},
		"documentos": _documentos(e.name) if e.contestacao_da_capacidade else 0, "pode_mandar_documento": not da_empresa and _espera_documento(e),
		"pode_contestar": da_empresa and e.situacao in (VALENDO, CONTESTADA) and not e.contestada_em and bool(e.contestar_ate) and now_datetime() <= get_datetime(e.contestar_ate),
	}  # fmt: skip


def _mudar(e, situacao):
	e.situacao = situacao
	_gravar_do_app(e)


def _gravar_do_app(e):
	e.flags.do_app = True
	_gravar(e)


def _da_empresa(e):
	return contratado.pessoas_da_empresa(e.contratante, e.carga and frappe.db.get_value(cargas.DOCTYPE, e.carga, "publicado_por"))


def _duracao(horas):
	minutos = round(horas * 60)
	return f"{minutos // 60} h {minutos % 60:02d} min" if minutos % 60 else f"{minutos // 60} h"
