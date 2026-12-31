"""A agenda de quem dirige (#96): bloqueia o Frete que não cabe com o descanso obrigatório, diz por que e aceita revisão.

A conta é de `jornada`; aqui ficam os Fretes já fechados com o CPF, o tempo de estrada, os parâmetros do Desk, o texto e o
pedido de revisão por uma pessoa (LGPD, art. 20). O app só recusa o Frete: nenhum texto diz a hora de dirigir ou descansar.

Quem contrata chama `preparar` fora da trava (é o servidor de rota) e `exigir` dentro dela, com o que `preparar` devolveu.
O tempo de cada Viagem é o dos `eixos` do Documento da Carga: quem chama põe neles os do caminhão escolhido.
"""

from math import ceil

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime

from rota.frete import carga as cargas, contratado, dividida, filas, jornada, papel, trajeto
from rota.frete.carga import Num
from rota.nucleo import auditoria, formatos
from rota.nucleo.documentos import so_digitos

DOCTYPE = "Revisao da Agenda"
ATIVOS = ("Contratado", "Em execução", "Cancelamento pendente")
REFEICAO = 60  # minutos (CLT, art. 235-C, § 2º)
MUDOU = "A sua agenda mudou agora. Confira os seus Fretes e tente de novo."


class AgendaBloqueada(frappe.ValidationError):
	pass


# --- o que o app faz ---


@frappe.whitelist(methods=["POST"])
def pedir_revisao(carga: str, pedido: str | None = None, veiculo: str | None = None, reboques: list | str | None = None, junto: str | None = None):
	"""O Caminhoneiro bloqueado pede que uma pessoa confira. A Carga não fica reservada. `veiculo`, `reboques` e `junto`: os escolhidos."""
	c = contratado.de(papel.ativo())
	if not c.caminhoneiro:
		frappe.throw(_("Só quem dirige pede a revisão da própria agenda."), frappe.PermissionError)
	doc = papel.abrir(cargas.DOCTYPE, carga)
	doc.eixos, doc.flags.junto = contratado.eixos(c, doc, veiculo, reboques), junto
	return pedir(c, doc, pedido)


def pedir(c, doc, pedido):
	"""O pedido de revisão da agenda de quem dirige por `c`. Quem chama já conferiu quem pede."""
	b = _bloqueio(c, doc, preparar(c, doc))
	feita = _revisao(c, doc)
	if not b or _vale(feita, b, "Liberada"):
		frappe.throw(_("Esta Carga cabe na sua agenda agora. Atualize a tela e tente de novo."))
	if _vale(feita, b, "Aberta") or _vale(feita, b, "Mantida"):
		frappe.throw(_("Você já pediu esta revisão."))
	r = frappe.get_doc(DOCTYPE, feita.name) if feita else frappe.new_doc(DOCTYPE)
	agora = now_datetime()
	r.update({
		"carga": doc.name, **_de_quem(c), "situacao": "Aberta", "motivo": b.motivo, "fretes": "\n".join(b.fretes),
		"eixos": doc.eixos,
		"pedido": (pedido or "").strip()[:500], "pedido_em": agora, "decidir_ate": filas.prazo(_parametros().prazo_da_revisao, agora),
		"resposta": None, "decidido_em": None, "decidido_por": None,
	})  # fmt: skip
	_gravar(r)
	auditoria.registrar("Revisão de agenda pedida", documento=r)
	return situacao(c, doc)


@frappe.whitelist(methods=["POST"])
def salvar_jornada(horas: Num | None = None):
	"""O Gestor baixa a jornada dos motoristas empregados da Empresa; vazio volta ao teto do Desk."""
	eu = papel.ativo()
	if eu.papel != "Gestor":
		frappe.throw(_("Só o Gestor muda a jornada dos motoristas."), frappe.PermissionError)
	horas, teto = flt(horas, 1), _parametros().jornada_do_empregado
	if horas and not 1 <= horas <= teto:
		frappe.throw(_("Escolha de 1 a {0} horas. A Empresa só pode baixar o teto.").format(_horas(teto)))
	frappe.db.set_value("Empresa", eu.empresa, "jornada_do_motorista", horas)
	auditoria.registrar("Jornada do motorista mudou", {"horas": horas}, documento=frappe.get_doc("Empresa", eu.empresa))
	return {"jornada": horas or teto}


# --- para o resto do Frete ---


def preparar(c, doc):
	"""Os minutos de estrada entre as Paradas da agenda com a Carga dentro: {(lugar, lugar, eixos): minutos}. None sem quem dirige."""
	cpf = contratado.condutor(c)
	if not cpf:
		return None
	docs = _cargas(_fechados(cpf, doc), doc)
	# A ordem não depende do tempo de estrada: a cadeia inteira vai num pedido só, ou num por número de eixos.
	ordem = jornada.ordem([_viagem(d, lambda de, para, eixos: 0) for d in docs.values()])
	paradas = [p for v in ordem for p in docs[v.nome].paradas]
	lugares = [_lugar(p) for p in paradas]
	return {
		(de, para, eixos): ceil(t.segundos / 60)
		for eixos in {d.eixos for d in docs.values()}
		for de, para, t in zip(lugares, lugares[1:], trajeto.trechos(paradas, eixos)[0])
	}


def estrada(doc):
	"""Os minutos de direção da primeira à última Parada, com os `eixos` do `doc`."""
	return sum(ceil(t.segundos / 60) for t in trajeto.trechos(doc.paradas, doc.eixos)[0])


def exigir(c, doc, tempos):
	"""Recusa o Frete que não cabe na agenda, a não ser que uma pessoa já tenha liberado com esta mesma agenda."""
	if doc.flags.externo:  # no Frete externo (#107) a agenda só avisa, na hora de registrar
		return
	b = _bloqueio(c, doc, tempos)
	if b and not _vale(_revisao(c, doc), b, "Liberada"):
		frappe.throw(b.motivo, AgendaBloqueada)


def situacao(c, doc):
	"""{"motivo", "revisao"} para a tela: o motivo só quando bloqueia. None se cabe, ou se quem dirige ainda não se sabe."""
	b = _bloqueio(c, doc, preparar(c, doc))
	if not b:
		return None
	r = _revisao(c, doc)
	revisao = next((r for s in ("Aberta", "Liberada", "Mantida") if _vale(r, b, s)), None)
	return {
		"motivo": None if revisao and revisao.situacao == "Liberada" else b.motivo,
		"revisao": revisao and {k: revisao[k] for k in ("situacao", "resposta", "decidir_ate")},
	}


def regras(empresa=None, empregado=None):
	"""As Regras da jornada: a CLT para o motorista empregado, com o teto da `empresa` dele; para os outros, a do TAC.
	Sem dizer se é `empregado`, o de uma Empresa conta como se fosse."""
	p = _parametros()
	diaria, empregado = p.direcao_em_24h, bool(empresa) if empregado is None else empregado
	if empregado:
		da_empresa = empresa and flt(frappe.db.get_value("Empresa", empresa, "jornada_do_motorista"))
		diaria = min(p.jornada_do_empregado, da_empresa or p.jornada_do_empregado)
	return jornada.Regras(
		diaria=int(diaria * 60), continua=int(p.direcao_continua * 60), pausa=cint(p.pausa_minutos), ciclo=int(p.pausa_a_cada * 60),
		descanso=int(p.descanso * 60), espera_conta=bool(empregado), refeicao=REFEICAO if empregado else 0,
	)  # fmt: skip


# --- por dentro ---


def _bloqueio(c, doc, tempos):
	"""{"motivo", "fretes"} se a Carga não cabe entre os Fretes já fechados com o CPF de quem dirige."""
	cpf = contratado.condutor(c)
	if not cpf:
		return None
	fechados = _fechados(cpf, doc)
	docs = _cargas(fechados, doc)
	nova_doc, agora = docs[doc.name], now_datetime().replace(second=0, microsecond=0)
	sem_tempo = []

	def minutos(*perna):
		if perna[0] == perna[1]:
			return 0
		if perna not in tempos:
			sem_tempo.append(perna)
		return tempos.get(perna, 0)

	def vazio(a, b):
		return minutos(_lugar(docs[a.nome].paradas[-1]), _lugar(docs[b.nome].paradas[0]), docs[b.nome].eixos)

	viagens = {nome: _viagem(d, minutos) for nome, d in docs.items()}
	nova = viagens.pop(doc.name)
	r = regras(c.get("transportadora"), c.get("empregado"))
	b = jornada.conferir(viagens.values(), nova, vazio, r, agora)
	motivo = None
	if nova_doc.flags.juntas and not sem_tempo:  # com outra Empresa no caminhão (#117), cada Parada das duas é conferida
		lugares = [_lugar(p) for p in nova_doc.paradas]
		janelas = [(get_datetime(p.janela_inicio), get_datetime(p.janela_fim)) for p in nova_doc.paradas]
		if perdida := jornada.perde(r, agora, janelas, [minutos(de, para, nova_doc.eixos) for de, para in zip(lugares, lugares[1:])]):
			motivo = _motivo_da_janela(nova_doc.paradas[perdida[0]], perdida[1])
	if not b and not motivo:
		if sem_tempo:  # outro Frete entrou na agenda depois do `preparar`: sem o tempo de estrada não dá para dizer que cabe
			frappe.throw(_(MUDOU), AgendaBloqueada)
		return None
	for f in fechados:
		dele = next(d for nome, d in docs.items() if f.carga in (nome, *(d.flags.juntas or ())))
		dele.flags.alheio = c.get("de_fora") and (f.caminhoneiro or None, f.transportadora or None) != (c.caminhoneiro or None, c.transportadora or None)
	return frappe._dict(motivo=motivo or _motivo(b, docs, doc, r, c.get("de_fora")), fretes=sorted(f.name for f in fechados), eixos=doc.eixos)


def _fechados(cpf, doc):
	"""Os Fretes em aberto que este CPF dirige, de qualquer Contratado, com os eixos do caminhão de agora."""
	# O entregue nas últimas 24 h ainda conta: a direção dele e o descanso depois dele. Mais antigo, não pesa mais.
	return frappe.db.sql(
		"""select f.name, coalesce(nullif(f.carga, ''), f.name) as carga, f.eixos, f.caminhoneiro, f.transportadora, f.dividida,
			(select p.saiu_em from `tabParada da Viagem` p where p.parent = v.name and p.tipo = 'Coleta' order by p.ordem desc limit 1) as saiu, v.entregue_em as entregou
		from `tabFrete` f left join `tabViagem` v on v.frete = f.name
		where f.condutor_cpf = %(cpf)s and coalesce(nullif(f.carga, ''), f.name) != %(carga)s and (f.situacao in %(ativos)s or f.situacao = 'Concluído')
			and (v.entregue_em > %(ontem)s or (v.entregue_em is null and f.situacao in %(ativos)s))""",
		{"cpf": cpf, "carga": doc.name, "ativos": ATIVOS, "ontem": add_to_date(now_datetime(), hours=-24)}, as_dict=True,
	)  # fmt: skip


def _cargas(fechados, doc):
	"""A nova por último: no empate de janela, `jornada.ordem` dá a mesma ordem em `preparar` e em `_bloqueio`. As duas Cargas do
	mesmo caminhão (#117) contam como uma viagem só, e a nova entra na do Frete `doc.flags.junto`."""
	docs, no_caminhao = {}, {}
	for f in fechados:
		docs[f.carga] = cargas.do_frete(f.carga)
		docs[f.carga].eixos = f.eixos or docs[f.carga].eixos
		# Quem leva de volta a carga recusada já está na entrega dela (#111).
		entregou = f.entregou or (now_datetime() if doc.devolucao_de and f.carga == doc.devolucao_de else None)
		docs[f.carga].flags.update(saiu=f.saiu, entregou=entregou)  # o que o Caminhoneiro registrou (#100)
		if f.dividida:
			no_caminhao.setdefault(f.dividida, []).append(f)
	nova = doc
	for fretes in no_caminhao.values():
		com_a_nova = doc.flags.junto in [f.name for f in fretes]
		if len(fretes) + com_a_nova > 1:
			junta = dividida.num_so([*(docs.pop(f.carga) for f in fretes), *([doc] if com_a_nova else [])])
			if com_a_nova:
				nova = junta
			else:
				docs[junta.name] = junta
	return {**docs, doc.name: nova}


def _lugar(parada):
	"""O ponto confirmado (#94b), e não só o CEP: numa cidade de CEP único, dois locais ficam a quilômetros um do outro."""
	return so_digitos(parada.cep), flt(parada.latitude), flt(parada.longitude)


def _viagem(doc, minutos):
	lugares = [_lugar(p) for p in doc.paradas]
	coleta, entrega = doc.paradas[0], doc.paradas[-1]
	return jornada.Viagem(
		doc.name, get_datetime(coleta.janela_inicio), get_datetime(coleta.janela_fim),
		get_datetime(entrega.janela_inicio), get_datetime(entrega.janela_fim),
		direcao=sum(minutos(de, para, doc.eixos) for de, para in zip(lugares, lugares[1:])), saiu=doc.flags.saiu, entregou=doc.flags.entregou,
	)  # fmt: skip


def _motivo_da_janela(parada, chega):
	return _("As duas cargas não cabem no mesmo caminhão. Mesmo saindo na primeira hora, com as pausas e o descanso obrigatórios, a chegada à {0} de {1}/{2} seria em {3}, depois do fim da janela, {4}.").format(
		parada.tipo.lower(), parada.municipio, parada.uf, formatos.data_hora(chega), formatos.data_hora(get_datetime(parada.janela_fim))
	)


def _motivo(b, docs, doc, r, de_fora):
	outro = docs.get(b.anterior if b.seguinte == doc.name else b.seguinte)
	if b.anterior and outro.flags.alheio:  # quem atribui não fica sabendo dos Fretes que a pessoa leva para outros (#112)
		conta = _("Quem dirige já tem outro compromisso perto desse horário, e o descanso obrigatório não caberia entre os dois.")
	elif not b.anterior:
		conta = _("Mesmo saindo na primeira hora da coleta, com as pausas e o descanso obrigatórios, a chegada à entrega seria em {0}, depois do fim da janela, {1}.").format(
			formatos.data_hora(b.chega), formatos.data_hora(b.limite)
		)
	elif b.seguinte == doc.name:
		conta = _("O Frete de {0} pode terminar só em {1}. Com o descanso obrigatório e a estrada até a coleta, a chegada seria em {2}, depois do fim da janela, {3}.").format(
			_rota(docs[b.anterior]), formatos.data_hora(b.termina), formatos.data_hora(b.chega), formatos.data_hora(b.limite)
		)
	else:
		conta = _("Com esta Carga, a chegada à coleta do Frete de {0} seria em {1}, depois do fim da janela, {2}.").format(
			_rota(docs[b.seguinte]), formatos.data_hora(b.chega), formatos.data_hora(b.limite)
		)
	criterio = _("A conta usa o pior horário de cada janela, {0} horas seguidas de descanso e até {1} horas de direção em 24 horas.").format(
		_horas(r.descanso / 60), _horas(r.diaria / 60)
	)
	return " ".join((_("Esta Carga não cabe na agenda de quem dirige.") if de_fora else _("Esta Carga não cabe na sua agenda."), conta, criterio))


def _revisao(c, doc):
	campos = ["name", "situacao", "resposta", "decidir_ate", "fretes", "eixos"]
	return frappe.db.get_value(DOCTYPE, {"carga": doc.name, **_de_quem(c)}, campos, as_dict=True)


def _de_quem(c):
	return {"motorista": c.motorista} if c.get("motorista") else {"caminhoneiro": c.caminhoneiro}


def _vale(revisao, b, situacao):
	"""A revisão vale para a agenda que a pessoa conferiu: Frete novo ou outros eixos depois dela pedem outra."""
	if not revisao or (revisao.situacao, revisao.eixos) != (situacao, b.eixos):
		return False
	return set(b.fretes) <= set((revisao.fretes or "").split("\n"))


def _gravar(doc):
	doc.flags.do_app = True
	# Exceção listada em ci/regras.py: o Caminhoneiro só lê a própria revisão; quem grava é o servidor.
	doc.save(ignore_permissions=True)


def _parametros():
	return frappe.get_cached_doc("Parametros do Frete")


def _horas(n):
	return f"{flt(n, 1):g}".replace(".", ",")


def _rota(doc):
	return _("{0}/{1} para {2}/{3}").format(doc.municipio_origem, doc.uf_origem, doc.municipio_destino, doc.uf_destino)
