"""O Frete pai e o Frete filho (#114): quem leva a Carga da Transportadora, e o que da Viagem dele aparece no Frete dela.

A Viagem é do filho: é nela que ficam os registros, as fotos e os pontos. A do pai só repete as situações e as horas, na mesma
transação, e volta para "A atribuir" se o filho cair. As Paradas das duas têm a mesma ordem, menos na carga de várias entregas que
parou na estrada (#110): o filho leva só o que falta, e cada Parada dele guarda a ordem dela no pai (`ordem_no_pai`). Valor e CIOT
não passam de um lado ao outro: aqui não se lê nenhum deles.
"""

import frappe

from rota.emissor import por_referencia

FRETE, VIAGEM = "Frete", "Viagem"
SUBCONTRATADA, A_ATRIBUIR = "Subcontratada", "A atribuir"
ANTES_DA_SAIDA = (A_ATRIBUIR, "Aguardando Motorista", "Atribuída")
PENDENTE = "Cancelamento pendente"
HORAS = ("iniciada_em", "trajeto_em", "entregue_em")


def filho_de(frete):
	"""O Frete de quem leva a Carga deste, se a Transportadora repassou. No pai que caiu, o último que levava. O que terminou no
	caminho (#110) não leva mais nada: o resto é de quem vier no lugar."""
	for nome in frappe.db.get_values(FRETE, {"frete_pai": frete, "situacao": ["not in", ("Convidado", "Cancelado")]}, "name", order_by="creation desc", pluck=True):
		if not terminou_no_caminho(nome):
			return nome
	if frappe.db.get_value(FRETE, frete, "situacao") in (PENDENTE, "Cancelado"):
		return frappe.db.get_value(FRETE, {"frete_pai": frete, "contratado_em": ["is", "set"]}, order_by="creation desc")
	return None


def terminou_no_caminho(frete):
	return bool(frappe.db.exists("Ocorrencia", {"frete": frete, "caminho": "Conclusão parcial"}))


def parou_na_estrada(frete):
	"""Um TAC levou a carga deste Frete até algum lugar do caminho e terminou ali (#110): quem assume carrega lá."""
	filhos = frappe.db.get_values(FRETE, {"frete_pai": frete}, "name", order_by="creation asc", pluck=True)
	return any(terminou_no_caminho(x) for x in filhos)


def pai_de(frete):
	return frappe.db.get_value(FRETE, frete, "frete_pai")


def viagem_do_filho(v):
	filho = filho_de(v.frete)
	return frappe.get_doc(VIAGEM, {"frete": filho}) if filho else None


def outra_viagem(v):
	"""A do outro Frete do repasse, se há um. Quem terminou no caminho (#110) não tem mais."""
	if pai := pai_de(v.frete):
		return None if terminou_no_caminho(v.frete) else frappe.get_doc(VIAGEM, {"frete": pai})
	return viagem_do_filho(v)


def execucao(v, parada=None):
	"""(Viagem, Parada) em que os registros são feitos: as do filho, se há um. A entrega que ele já recebeu feita (#110) é do pai."""
	filho = viagem_do_filho(v)
	if not filho:
		return v, parada
	par = parada and _par(v, filho, parada)
	return (v, parada) if parada and not par else (filho, par)


def ordens_no_pai(carga):
	"""{ordem na Carga do repasse: ordem na da Transportadora}, só quando não são as mesmas: a que sai da estrada com o que falta (#110)."""
	return {p.ordem: p.ordem_no_pai for p in carga.paradas if p.ordem_no_pai}


def pares(pai, filho):
	"""[(Parada da Viagem do pai, a mesma na do filho)]. O que foi entregue antes de o filho assumir não tem par."""
	no_pai = ordens_no_pai(frappe.get_doc("Carga", filho.carga))
	do_filho = {no_pai.get(q.ordem, q.ordem): q for q in filho.paradas}
	return [(p, do_filho[p.ordem]) for p in pai.paradas if p.ordem in do_filho]


def _par(de, para, parada):
	"""A mesma Parada na outra Viagem do repasse, ou None."""
	juntas = pares(para, de) if pai_de(de.frete) == para.frete else [(q, p) for p, q in pares(de, para)]
	return next((la.parada for la, ca in juntas if ca.parada == parada), None)


def onde_se_fez(v, filho=None):
	"""[(Parada, a Viagem em que os registros dela estão, a mesma Parada lá)]. A que outro caminhão fez antes de sair (#110) está na
	Viagem dele, com as mesmas horas."""
	do_filho = {p.parada: q for p, q in pares(v, filho)} if filho else {}
	outras = [
		frappe.get_doc(VIAGEM, {"frete": x}) for x in frappe.db.get_values(FRETE, {"frete_pai": v.frete, "contratado_em": ["is", "set"]}, "name", pluck=True)
		if not filho or x != filho.frete
	] if v.transportadora else []  # fmt: skip
	antes = {(p.parada, q.saiu_em): (d, q) for d in outras for p, q in pares(v, d) if q.saiu_em}
	return [(p, filho, do_filho[p.parada]) if p.parada in do_filho else (p, *antes.get((p.parada, p.saiu_em), (v, p))) for p in v.paradas]


def no_pai(v, parada):
	"""(Viagem do pai, linha da mesma Parada), ou None se este Frete não é um repasse."""
	pai = pai_de(v.frete)
	if not pai:
		return None
	d = frappe.get_doc(VIAGEM, {"frete": pai})
	nome = _par(v, d, parada)
	return d, next(p for p in d.paradas if p.parada == nome)


def placas(f):
	"""As do conjunto que roda: no Frete repassado, o do TAC."""
	filho = filho_de(f.name)
	return frappe.db.get_value(FRETE, filho, "placas") if filho else f.placas


def capacidade(f):
	"""A do veículo que está na Parada: a Estadia do pai conta com o caminhão do filho (Lei 11.442/2007, art. 11, § 7º)."""
	filho = filho_de(f.name)
	return frappe.db.get_value(FRETE, filho, "capacidade_kg") if filho else f.capacidade_kg


def espelhar(v):
	"""No on_update da Viagem do filho, com as duas Cargas já travadas (`contratacao._travar`)."""
	from rota.frete.contratacao import _gravar  # contratacao importa este módulo

	pai = pai_de(v.frete)
	f = pai and frappe.get_doc(FRETE, pai)
	if not f or f.situacao == "Cancelado":
		return
	d = frappe.get_doc(VIAGEM, {"frete": pai})
	if v.situacao == "Cancelada" or terminou_no_caminho(v.frete):
		if not v.has_value_changed("situacao"):
			return  # já soltou: o pai pode estar com outro caminhão
		_mudar_convites(v, d)
		if f.situacao != PENDENTE:  # com o pai também a cancelar, as horas dele ainda servem à conta
			soltar(f, d)
		return
	if v.flags.in_insert:
		_mudar_convites(d, v)
	d.update({"situacao": SUBCONTRATADA if v.situacao in ANTES_DA_SAIDA else v.situacao, **{c: v.get(c) for c in HORAS}})
	for p, q in pares(d, v):
		p.update({c: q.get(c) for c in ("situacao", "chegou_em", "saiu_em")})
	_gravar(d)
	if f.situacao == "Contratado" and v.iniciada_em:
		f.situacao = "Em execução"
		_gravar(f)


def _mudar_convites(de, para):
	"""O convite de quem recebe segue a Viagem em que se confirma a entrega."""
	for nome, parada in frappe.db.get_values("Convite do Recebedor", {"viagem": de.name}, ["name", "parada"]):
		if par := _par(de, para, parada):  # o da entrega já feita fica onde está (#110)
			frappe.db.set_value("Convite do Recebedor", nome, {"viagem": para.name, "parada": par})


def soltar(f, d):
	"""O filho caiu, ou terminou no caminho (#110): o pai volta a ter uma Viagem "A atribuir", como antes do repasse."""
	from rota.frete import divisao
	from rota.frete.contratacao import _gravar

	d.update({"situacao": A_ATRIBUIR, "previsao_de": None, "documentos_autorizados": 0, **dict.fromkeys(HORAS)})
	# Com várias Paradas (#115), o que o caminhão que terminou no caminho já fez continua feito: o outro carrega onde ele parou.
	feitas = [p for p in d.paradas[1:] if p.saiu_em] if f.divisao and parou_na_estrada(f.name) else []
	for p in d.paradas:
		if p in feitas:
			continue
		p.update({"situacao": "Pendente", **dict.fromkeys(("chegou_em", "saiu_em", "previsao", "atraso_avisado_em"))})
	_gravar(d)
	if f.situacao == "Em execução":
		f.situacao = "Contratado"
		_gravar(f)
	for referencia in [r for r in divisao.referencias(d) if r]:  # o MDF-e dela espera o CT-e de quem vier no lugar
		por_referencia.informar(referencia, mdfe_liberado=0)
