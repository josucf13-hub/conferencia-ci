"""Avaliar, ver a própria Reputação e contestar (#120). A conta da Reputação está em rota.frete.reputacao.

Cada lado do Frete concluído avalia o outro uma vez, nos critérios dele. Ninguém vê a nota do outro antes de os dois avaliarem
ou de o prazo acabar: assim uma nota não responde à outra. Quem age pela Empresa é o Gestor. Nenhum papel do app lê os
DocTypes daqui pela API genérica: só as ações.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_to_date, get_datetime, now_datetime

from rota.frete import contratacao, contratado, filas, mesma_pessoa, moderacao, pagamento, papel, reputacao
from rota.frete.ciot import _do_frete
from rota.frete.contratacao import _avisar, _gravar, _travado, _travar
from rota.frete.reputacao import AVALIACAO, CANCELAMENTO, CONTESTACAO, CRITERIOS, OUTRO
from rota.nucleo import auditoria, avisos, formatos, jobs

# O prazo conta do vencimento do pagamento final, porque quem leva avalia "pagamento em dia". Mais 14 dias: dá para quem
# está na estrada voltar e responder.
DIAS_PARA_AVALIAR = 14
JANELA = timedelta(days=90)  # a maior: 30 dias úteis para pagar e os 14 dias
DIAS_PARA_CONTESTAR = moderacao.DIAS_DO_RECURSO  # a avaliação; a culpa num cancelamento, reputacao.PRAZO_DA_CULPA


# --- o que o app faz ---


@frappe.whitelist()
def minha():
	"""A Reputação de quem está logado, os Fretes que falta avaliar, as avaliações recebidas e a culpa que o outro lado pôs."""
	return _visao(_quem())


@frappe.whitelist(methods=["POST"])
def avaliar(frete: str, notas: dict | str):
	"""A nota de 1 a 5 em cada critério do lado de quem avalia. De novo, fica a primeira."""
	eu = _quem()
	f, lado = _do_frete(frete)
	if _travado(_avaliar, f.name, f.carga, lado, frappe.parse_json(notas)):
		for avaliou in OUTRO:
			_avisar_o_avaliado(frappe.get_doc(AVALIACAO, _nome(f.name, avaliou)))
	return _visao(eu)


def _avaliar(frete, carga, lado, notas):
	"""True se com esta nota as duas apareceram."""
	_travar(carga)
	if frappe.db.exists(AVALIACAO, _nome(frete, lado)):
		return False
	f = frappe.get_doc(contratacao.DOCTYPE, frete)
	ate, impedimento = _prazo(f, lado)
	if impedimento:
		frappe.throw(impedimento)
	_conferir_notas(notas, lado)
	agora = now_datetime()
	da_outra = frappe.db.exists(AVALIACAO, _nome(frete, OUTRO[lado]))
	doc = frappe.get_doc({
		"doctype": AVALIACAO, "frete": frete, "carga": carga, "lado": lado, "contratante": f.contratante, **contratado.campos(f),
		"avaliada_em": agora, "aparece_em": agora if da_outra else ate, **notas,
	})  # fmt: skip
	_gravar(doc)
	auditoria.registrar("Frete avaliado", {"lado": lado}, documento=doc)
	if da_outra:
		frappe.db.set_value(AVALIACAO, da_outra, "aparece_em", agora)
	return bool(da_outra)


@frappe.whitelist(methods=["POST"])
def contestar(sobre: str, registro: str, texto: str):
	"""Quem foi avaliado, ou ficou com a culpa num cancelamento, pede a decisão de uma pessoa. De novo, fica a primeira."""
	eu = _quem()
	visao = _visao(eu)
	item = next((x for x in (*visao["recebidas"], *visao["culpas"]) if (x["sobre"], x["name"]) == (sobre, registro)), None)
	if not item:
		frappe.throw(_("Isto não é sobre você nem sobre a sua Empresa."), frappe.PermissionError)
	texto = (texto or "").strip()
	if not texto:
		frappe.throw(_("Escreva o que aconteceu e por que não concorda."))
	_travado(_contestar, frappe.db.get_value(sobre, registro, "carga"), item, texto)
	return _visao(eu)


def _contestar(carga, item, texto):
	_travar(carga)
	if frappe.db.exists(CONTESTACAO, item["name"]):
		return
	if now_datetime() > item["contestar_ate"]:
		frappe.throw(_("O prazo para contestar acabou em {0}.").format(formatos.data_hora(item["contestar_ate"])))
	doc = frappe.get_doc(item["sobre"], item["name"])
	pedido = frappe.get_doc({
		"doctype": CONTESTACAO, "sobre": doc.doctype, "registro": doc.name, "frete": doc.frete, "carga": doc.carga, "lado": item["lado"],
		"contratante": doc.contratante, **contratado.campos(doc), "situacao": "Aberta", "pedido": texto, "pedido_em": now_datetime(),
		"decidir_ate": moderacao.prazo_da_equipe(),
	})  # fmt: skip
	_gravar(pedido)
	auditoria.registrar("Reputação contestada", {"sobre": doc.doctype}, documento=pedido)


# --- a equipe e os avisos ---


def avisar_a_decisao(doc):
	"""No on_update da Contestacao, com a decisão já conferida. O fundamento é de quem contestou: o outro lado sabe só o fim."""
	auditoria.registrar("Reputação contestada decidida", {"situacao": doc.situacao}, documento=doc)
	o_que = _("a avaliação") if doc.sobre == AVALIACAO else _("a culpa no cancelamento")
	fim = _("Ela conta na Reputação.") if doc.situacao == "Mantida" else _("Ela não conta mais na Reputação.")
	texto = _("A plataforma decidiu sobre {0} do Frete de {1}: {2}. {3}").format(o_que, _rota(doc.carga), _(doc.situacao).lower(), fim)
	assunto, ocasiao = _("Decisão sobre a contestação"), f"reputacao:{doc.name}:{doc.decidido_em}"
	avisos.avisar(_pessoas(doc, doc.lado), "plataforma", ocasiao, assunto, f"{texto} {doc.resposta}", f"{texto} {_(filas.LEIA_NO_APP)}", tela="frete/avisos")
	avisos.avisar(_pessoas(doc, OUTRO[doc.lado]), "plataforma", ocasiao, assunto, texto, tela="frete/reputacao")


def avisar():
	"""Job de hora em hora: a nota que apareceu porque o prazo acabou. A central recusa a segunda da mesma nota."""
	if not papel.ligado():
		return
	agora = now_datetime()
	recentes = {"aparece_em": ["between", (add_to_date(agora, days=-DIAS_PARA_CONTESTAR), agora)]}
	nomes = frappe.db.get_values(AVALIACAO, recentes, "name", pluck=True)
	jobs.um_a_um("Avaliação não avisada", nomes, lambda nome: _avisar_o_avaliado(frappe.get_doc(AVALIACAO, nome)))


def _avisar_o_avaliado(doc):
	ate = add_to_date(doc.aparece_em, days=DIAS_PARA_CONTESTAR)
	texto = _("O outro lado do Frete de {0} avaliou você. Veja as notas na tela Reputação. Se não concordar, conteste até {1}.").format(_rota(doc.carga), formatos.data_hora(ate))
	_avisar(_pessoas(doc, OUTRO[doc.lado]), "frete", f"avaliado:{doc.name}", _("Você foi avaliado"), texto, tela="frete/reputacao")


def aviso_da_culpa(c, lado):
	"""O que o aviso do cancelamento (#108) diz a mais ao `lado` que ficou com a culpa posta pelo outro; None nos demais casos."""
	if c.culpa != reputacao.CULPA_DE[lado] or c.lado == lado or not c.concluido_em:
		return None
	return _("O motivo põe a culpa em você. Se não concordar, conteste até {0} na tela Reputação: até lá, ela não conta na sua Reputação.").format(
		formatos.data_hora(get_datetime(c.concluido_em) + reputacao.PRAZO_DA_CULPA)
	)


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: saem as avaliações que a pessoa recebeu e o que ela escreveu para contestar. As que ela deu ficam,
	porque são a Reputação do outro lado. Quem volta com o mesmo CPF começa sem nenhuma."""
	donos = [("caminhoneiro", x) for x in frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)]
	donos += [("contratante", x) for x in contratacao._da_pessoa(emitentes)]  # o produtor rural (#123)
	for campo, dono in donos:
		lado = "Contratante" if campo == "contratante" else "Contratado"
		dele = {campo: dono, "lado": lado}
		if contestacoes := frappe.db.get_values(CONTESTACAO, dele, "name", pluck=True):
			frappe.db.delete("Version", {"ref_doctype": CONTESTACAO, "docname": ["in", contestacoes]})
			frappe.db.delete(CONTESTACAO, dele)
		frappe.db.delete(AVALIACAO, {campo: dono, "lado": OUTRO[lado]})


# --- por dentro ---


def _quem():
	"""O papel ativo, só de quem é parte: o Caminhoneiro ou o Gestor, que fala pela Empresa."""
	eu = papel.ativo()
	if eu.papel not in ("Caminhoneiro", "Gestor"):
		frappe.throw(_("Só o Gestor avalia e contesta pela Empresa."), frappe.PermissionError)
	return eu


def _nome(frete, lado):
	return f"{frete}-{lado}"


def _donos(eu):
	"""De quem é a Reputação que a pessoa cuida: {campo: dono} e o lado em que está."""
	if eu.caminhoneiro:
		return [({"caminhoneiro": eu.caminhoneiro}, "Contratado")]
	return [({"contratante": eu.empresa}, "Contratante"), ({"transportadora": eu.empresa}, "Contratado")]


def _conferir_notas(notas, lado):
	if not isinstance(notas, dict) or set(notas) != set(CRITERIOS[lado]) or any(type(n) is not int or not 1 <= n <= 5 for n in notas.values()):
		frappe.throw(_("Dê uma nota de 1 a 5 em cada item: {0}.").format(", ".join(CRITERIOS[lado].values())))


def _prazo(f, lado):
	"""(até quando dá para avaliar, por que não dá agora)."""
	if f.situacao != "Concluído" or not f.carga:  # sem Carga é Frete externo (#107)
		return None, _("Só dá para avaliar um Frete contratado pelo app e concluído.")
	if f.mesma_pessoa or mesma_pessoa.em_comum(f.contratante, f):  # marcado ao fechar, ou alguém mudou de lado depois (#122)
		return None, _(mesma_pessoa.NAO_CONTA)
	if lado == "Contratante" and f.caminhoneiro and not frappe.db.get_value("Caminhoneiro", f.caminhoneiro, "cpf") or (
		lado == "Contratado" and not frappe.db.get_value("Empresa", f.contratante, "razao_social")
	):  # a exclusão da conta apaga estes campos
		return None, _("Quem você avaliaria não está mais no app.")
	final = next(p for p in pagamento._parcelas(f) if p.parcela == pagamento.FINAL)
	vence, agora = get_datetime(final.vence_em), now_datetime()
	ate = add_to_date(max(vence, get_datetime(f.concluido_em)), days=DIAS_PARA_AVALIAR)
	if agora > ate:
		return ate, _("O prazo para avaliar este Frete acabou em {0}.").format(formatos.data(ate))
	if lado == "Contratado" and final.situacao == pagamento.A_PAGAR and agora <= vence:
		return ate, _("Avalie depois de marcar o pagamento final: uma das notas é sobre ele.")
	return ate, None


def _visao(eu):
	donos = _donos(eu)
	reputacoes = [reputacao.de(**dono) for dono, _lado in donos]
	return {
		"reputacoes": [r for i, r in enumerate(reputacoes) if not i or r["concluidos"] or r["avaliacoes"]],  # a Empresa que nunca levou Carga só vê um lado
		"a_avaliar": [x for dono, lado in donos for x in _a_avaliar(dono, lado)],
		"recebidas": [x for dono, lado in donos for x in _recebidas(dono, lado)],
		"culpas": [_contestavel(c, CANCELAMENTO, lado, c.contestar_ate, motivo=c.motivo, conta=c.conta) for dono, lado in donos for c in reputacao.culpas(**dono) if not c.assumida],
	}  # fmt: skip


def _a_avaliar(dono, lado):
	filtros = {**dono, "situacao": "Concluído", "concluido_em": [">", now_datetime() - JANELA]}
	itens = []
	for nome in frappe.db.get_values(contratacao.DOCTYPE, filtros, "name", pluck=True, order_by="concluido_em asc"):
		f = frappe.get_doc(contratacao.DOCTYPE, nome)
		ate, impedimento = _prazo(f, lado)
		if impedimento or frappe.db.exists(AVALIACAO, _nome(nome, lado)):
			continue
		outro = contratado.perfil(f)["nome"] if lado == "Contratante" else frappe.db.get_value("Empresa", f.contratante, "razao_social")
		itens.append({"frete": nome, "lado": lado, "rota": _rota(f.carga), "outro_lado": outro, "criterios": CRITERIOS[lado], "ate": ate})
	return itens


def _recebidas(dono, lado):
	criterios = CRITERIOS[OUTRO[lado]]
	filtros = {**dono, "lado": OUTRO[lado], "aparece_em": ["<=", now_datetime()]}
	linhas = frappe.db.get_values(AVALIACAO, filtros, ["name", "frete", "carga", "aparece_em", *criterios], as_dict=True, order_by="aparece_em desc")
	return [
		_contestavel(x, AVALIACAO, lado, add_to_date(x.aparece_em, days=DIAS_PARA_CONTESTAR), notas={r: x[c] for c, r in criterios.items()})
		for x in linhas
	]


def _contestavel(x, sobre, lado, ate, **dele):
	c = frappe.db.get_value(CONTESTACAO, x.name, ["situacao", "decidir_ate", "resposta"], as_dict=True)
	return {
		"sobre": sobre, "name": x.name, "frete": x.frete, "lado": lado, "rota": _rota(x.carga), **dele,
		"contestar_ate": ate, "pode_contestar": not c and now_datetime() <= ate, "contestacao": c,
	}  # fmt: skip


def _pessoas(doc, lado):
	return contratado.pessoas(doc) if lado == "Contratado" else contratado.pessoas_da_empresa(doc.contratante)


def _rota(carga):
	return contratacao._da_carga(carga)["rota"]
