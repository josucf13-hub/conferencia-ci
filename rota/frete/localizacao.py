"""A localização no trajeto (#103): opcional, só entre o Liberado da primeira coleta e o Cheguei da última entrega. O ponto da
saída para a coleta fica na mesma tabela, mas quem grava é `viagem._guardar_a_saida`, e a Empresa não o vê.

O app do Frete manda pontos em lote, a cada 15 minutos ou 5 km, também depois de ficar sem sinal. O servidor recusa o que
não é da Viagem, de quem dirige ou desta janela; a hora de cada ponto é a de `rota.frete.hora`, como no Cheguei (#100). A
Empresa só recebe a última posição quando pede, com o trajeto aberto, e cada pedido atendido fica em Consulta de Posicao,
fora da trilha de auditoria (docs/fluxos.md), para quem dirige ver.

A previsão de chegada e o atraso saem de um job, nunca da tela, e existem também para quem não compartilha: sem ponto, a
conta parte da hora da última saída. Por isso a Empresa não tem como saber quem recusou.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import add_months, add_to_date, cint, get_datetime, get_system_timezone, now_datetime
from rq.timeouts import JobTimeoutException

from rota.frete import agenda, atribuicao, carga as cargas, contratado, dividida, hora as horas, jornada, papel, repassado, trajeto, viagem as viagens
from rota.frete.contratacao import _avisar, _rota, _travado, _travar
from rota.frete.pagamento import espera_sem_culpa
from rota.nucleo import auditoria, formatos, motorista, papel_ativo
from rota.nucleo.doctype.pessoa.pessoa import logada

# Versão da explicação em front/src/localizacao-texto.ts. Mudou lá, muda aqui: quem aceitou outra aceita de novo (#108).
TEXTO = "2026-12-25.2"
# O de quem tem a marca "empregado" em alguma frota: diz tudo o que o outro diz, e que a empresa pode perceber a falta.
TEXTO_DO_EMPREGADO = "2026-12-25.3"
PONTO = "Ponto do Trajeto"
CONSULTA = "Consulta de Posicao"
CAMPOS = (
	"name", "creation", "modified", "owner", "modified_by", "viagem", "hora", "hora_do_aparelho", "recebido_em", "latitude",
	"longitude", "precisao_m", "simulada", "relogio_nao_conferido", "id_local",
)  # fmt: skip
LOTE = 200  # pontos por envio: uns 2 dias de estrada sem sinal
FOLGA = timedelta(seconds=horas.FOLGA)  # a saída e o ponto chegam por contas diferentes: o erro de cada uma
DIAS = 30  # até a equipe mudar em Parâmetros do Frete
MESES_DA_CONSULTA = 6
TOLERANCIA = timedelta(minutes=15)  # só avisa o atraso que passa disto
REFAZER = timedelta(minutes=15)  # a rota é pedida de novo só com um ponto deste tanto mais novo que o da última conta
SEM_CONTA = (*viagens.ENCERRADAS, "Interrompida")
QUEDAS = 3  # sem resposta da rota tantas vezes, a rodada para de perguntar: cada uma pode levar 23 segundos dos 5 minutos do job


# --- quem dirige ---


@frappe.whitelist(methods=["POST"])
def escolher(ligada: bool, texto: str):
	"""A escolha de quem dirige, com a versão do texto que ele leu. Quem liga e desliga é o aparelho; aqui fica a prova."""
	pessoa = _quem_dirige()
	caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa})
	de_quem = frappe.get_doc("Caminhoneiro", caminhoneiro) if caminhoneiro else frappe.get_doc("Pessoa", pessoa)
	if cint(ligada) and texto not in _textos(pessoa):
		frappe.throw(_("A explicação sobre a localização mudou. Atualize o app e leia a nova antes de aceitar."))
	frappe.db.set_value("Pessoa", pessoa, "localizacao_texto", texto if cint(ligada) else None)
	acao = "Localização no trajeto ligada" if cint(ligada) else "Localização no trajeto desligada"
	auditoria.registrar(acao, {"texto": texto[:20]}, documento=de_quem)
	return {"ligada": cint(ligada)}


@frappe.whitelist(methods=["POST"])
def enviar(viagem: str, pontos: list | str, envio: dict | str):
	"""Um lote de pontos: {id_local, latitude, longitude, precisao, simulada, registro, ancora}. `envio`: a marca do envio.

	`recebidos`: os pontos que valem; o repetido conta de novo aqui, e uma vez só no banco. O resto do lote o aparelho também
	pode apagar: nunca vai valer. `continua` diz se o trajeto segue aberto. Sem o aceite do texto de agora, nada entra (#108),
	e `aceitar` diz ao aparelho para parar até a pessoa ler: ela pode ter sido marcada como empregada depois.
	"""
	recebido = now_datetime()
	v, _eu = viagens._de_quem_dirige(viagem, em_qualquer_papel=True)  # sai em segundo plano: a troca de papel não apaga o trajeto (#122)
	pontos, envio = frappe.parse_json(pontos), frappe.parse_json(envio)
	if not isinstance(pontos, list) or len(pontos) > LOTE:
		frappe.throw(_("Envio inválido."))
	inicio, fim = _janela(v)
	if o := dividida.outra_viagem(v, andando=True):  # o aparelho manda os pontos do caminhão por uma das duas Viagens (#117)
		inicio, fim = min((q for q in (inicio, _janela(o)[0]) if q), default=None), None
	if v.situacao == "Cancelada" and not o:
		return {"recebidos": 0, "continua": False}
	pessoa = logada()
	if frappe.db.get_value("Pessoa", pessoa, "localizacao_texto") not in _textos(pessoa):
		return {"recebidos": 0, "continua": False, "aceitar": True}
	if not inicio:  # o Liberado ainda está a caminho: o aparelho guarda os pontos e tenta depois
		frappe.throw(_("A Viagem ainda não saiu da primeira coleta."))
	linhas = [x for p in pontos if (x := _linha(v.name, p, envio, recebido, inicio, fim))]
	if linhas:
		frappe.db.bulk_insert(PONTO, list(CAMPOS), linhas, ignore_duplicates=True)
	return {"recebidos": len(linhas), "continua": not fim}


@frappe.whitelist(methods=["GET"])
def tela():
	"""Quem consultou a posição de quem está logado nos últimos 6 meses, e por quantos dias os pontos ficam."""
	pessoa = _quem_dirige()
	consultas = frappe.db.get_values(
		CONSULTA, {"condutor": pessoa}, ["name", "quando", "consultou", "papel", "carga", "viagem"], as_dict=True,
		order_by="quando desc", limit=None if papel_ativo.ligado() else 50,
	)  # fmt: skip
	if papel_ativo.ligado():  # só as Viagens do papel ativo (#122)
		do_motorista = not papel_ativo.fora_de(papel_ativo.MOTORISTA)
		consultas = [c for c in consultas if bool(frappe.db.get_value(viagens.DOCTYPE, c.viagem, "motorista")) == do_motorista][:50]
	return {
		"dias": _dias(), "empregado": motorista.empregado(pessoa),
		"consultas": [
			{
				"name": c.name, "quando": c.quando, "papel": c.papel, "empresa": frappe.db.get_value("Empresa", c.consultou, "razao_social"),
				"rota": _rota(frappe.get_cached_doc(cargas.DOCTYPE, c.carga)),
			}
			for c in consultas
		],
	}  # fmt: skip


# --- a Empresa ---


@frappe.whitelist(methods=["POST"])
def ver(viagem: str):
	"""A última posição, para a Empresa do Frete, com o trajeto aberto. Entregou a posição, registra quem viu.

	Sem posição, a resposta é a mesma para quem não compartilha, para quem está sem sinal e para o trajeto fechado.
	"""
	eu = papel.ativo()
	v = papel.abrir(viagens.DOCTYPE, viagem)
	if not eu.empresa:
		frappe.throw(_("Só a Empresa do Frete consulta a posição."), frappe.PermissionError)
	v, _parada = repassado.execucao(v)  # os pontos são os de quem leva (#114), e é ele que sabe quem olhou
	inicio, fim = _janela(v)
	p = _ultimo(v.name, inicio) if inicio and not fim and v.situacao not in viagens.ENCERRADAS else None
	if not p:
		return {"posicao": None}
	c = frappe.get_doc({
		"doctype": CONSULTA, "viagem": v.name, "carga": v.carga, "caminhoneiro": v.caminhoneiro, "condutor": atribuicao.pessoa_que_dirige(v), "consultou": eu.empresa,
		"papel": eu.papel, "pessoa": frappe.db.get_value("Pessoa", {"usuario": frappe.session.user}), "quando": now_datetime(),
		"posicao_de": p.hora,
	})  # fmt: skip
	viagens._gravar(c)
	return {"posicao": p}


# --- jobs ---


def prever():
	"""A cada 5 minutos: a previsão de cada Parada que falta e um aviso à Empresa por atraso."""
	if not papel.ligado():
		return
	quedas = 0
	# A conta mais antiga primeiro: o que uma rodada não alcança, a seguinte alcança.
	# get_values, e não get_list: o coalesce que a lista põe em volta da situação faz o banco ler todas as Viagens já entregues.
	for nome in frappe.db.get_values(viagens.DOCTYPE, {"situacao": ["not in", SEM_CONTA]}, "name", order_by="previsao_de asc, creation asc", pluck=True):
		try:
			try:
				_prever(nome, quedas < QUEDAS)
			except trajeto.ForaDoAr:
				frappe.clear_last_message()
				quedas += 1
				_prever(nome, False)  # o atraso pelo horário não depende da rota
		except JobTimeoutException:
			raise
		except Exception:  # uma Viagem com problema não prende as outras
			frappe.db.rollback()
			frappe.log_error(f"Previsão de chegada: {nome}")


def _prever(nome, com_rota):
	v = frappe.get_doc(viagens.DOCTYPE, nome)
	if repassado.filho_de(v.frete):  # a conta é a da Viagem de quem leva (#114)
		return
	doc = cargas.do_frete(cargas.chave(v))
	locais = {p.name: p for p in doc.paradas}
	de = _partida(v, locais)
	novas = _calcular(v, locais, de) if com_rota and de and _refazer(v, de) else {}
	mudou = novas or any(_mudou_o_atraso(p, locais[p.parada]) for p in v.paradas if not p.chegou_em)
	atrasadas = _travado(_gravar_previsao, v, novas, de, locais) if mudou else []
	if atrasadas:
		_avisar_atraso(doc, atrasadas, locais, espera_sem_culpa(v.frete), dividida.segurou(v))
		if pai := repassado.pai_de(v.frete):  # o Embarcador sabe do atraso, e não do adiantamento do TAC
			_avisar_atraso(frappe.get_doc(cargas.DOCTYPE, doc.carga_pai), atrasadas, locais, espera_sem_culpa(pai))


def _partida(v, locais):
	"""De onde e de quando a conta parte: o último ponto ou, sem ele, a última Parada de onde o caminhão saiu."""
	saidas = [p for p in v.paradas if p.saiu_em]
	if not saidas:
		return None
	saiu = max(get_datetime(q) for q in (saidas[-1].saiu_em, v.trajeto_em) if q)
	p = _ultimo(v.name)
	if p and p.hora > saiu:
		return frappe._dict(hora=p.hora, lugar=p, saida=False)
	return frappe._dict(hora=saiu, lugar=locais[saidas[-1].parada], saida=True)


def _refazer(v, de):
	feita = v.previsao_de and get_datetime(v.previsao_de)
	return not feita or (de.hora != feita if de.saida else de.hora - feita >= REFAZER)


def _calcular(v, locais, de):
	"""{Parada: hora}, com as pausas e o descanso da lei. Sem rota: fica a previsão anterior, e o próximo job tenta."""
	faltam = [p for p in v.paradas if not p.chegou_em]
	if not faltam:
		return {}
	if o := dividida.outra_viagem(v, andando=True):  # o caminhão passa também pelas Paradas da outra carga (#117)
		faltam, locais = _das_duas(v, o, locais)
	try:
		trechos, _quem = trajeto.trechos([de.lugar, *(locais[p.parada] for p in faltam)], frappe.db.get_value("Frete", v.frete, "eixos"))
	except trajeto.ForaDoAr:
		raise
	except frappe.ValidationError:
		frappe.clear_last_message()
		return {}
	cpf = frappe.db.get_value("Frete", v.frete, "condutor_cpf")
	regras, minutos, previsoes = agenda.regras(v.transportadora, contratado.motorista_de(v, cpf).empregado if cpf else None), 0, {}
	# shortcut: parte descansado e sem o tempo parado em cada entrega; somar os dois quando a Estadia medir a espera (#105).
	for p, t in zip(faltam, trechos):
		minutos += t.segundos / 60
		previsoes[p.name] = jornada.dirigir(regras, de.hora, minutos)
	return previsoes


def _das_duas(v, o, locais):
	outra = cargas.do_frete(cargas.chave(o))
	por_parada = {p.parada: p for x in (v, o) for p in x.paradas}
	paradas = dividida.num_so([frappe._dict(name=x, paradas=ps, flags={}) for x, ps in ((v.name, list(locais.values())), (o.name, outra.paradas))]).paradas
	return [por_parada[p.name] for p in paradas if not por_parada[p.name].chegou_em], {p.name: p for p in paradas}


def _gravar_previsao(v, novas, de, locais):
	"""Dentro da trava do Cheguei: relê a Viagem, grava e devolve só as Paradas que entraram em atraso agora."""
	_travar(cargas.chave(v))
	v = frappe.get_doc(viagens.DOCTYPE, v.name)
	if v.situacao in SEM_CONTA:
		return []
	atrasadas = []
	for p in v.paradas:
		if p.chegou_em:
			continue
		p.previsao = novas.get(p.name) or p.previsao
		mudancas = {"previsao": p.previsao}
		if _mudou_o_atraso(p, locais[p.parada]):
			entrou = not p.atraso_avisado_em
			p.atraso_avisado_em = mudancas["atraso_avisado_em"] = now_datetime() if entrou else None
			if entrou:
				atrasadas.append(p)
		frappe.db.set_value(p.doctype, p.name, mudancas, update_modified=False)
	if novas:
		frappe.db.set_value(v.doctype, v.name, "previsao_de", de.hora, update_modified=False)
	return atrasadas


def _mudou_o_atraso(p, local):
	"""Entrou em atraso, com a tolerância, ou voltou para dentro da janela. O vaivém no limite não gera aviso novo."""
	chega, limite = viagens.chegada_prevista(p), get_datetime(local.janela_fim)
	return chega <= limite if p.atraso_avisado_em else chega > limite + TOLERANCIA


def _avisar_atraso(doc, atrasadas, locais, espera, outra_segurou=False):
	linhas = [
		_("{0} em {1}/{2}, marcada até {3}: {4}.").format(
			p.tipo, locais[p.parada].municipio, locais[p.parada].uf, formatos.data_hora(locais[p.parada].janela_fim),
			_("previsão de {0}").format(formatos.data_hora(p.previsao)) if p.previsao and get_datetime(p.previsao) > now_datetime() else _("ainda sem a chegada"),
		)
		for p in atrasadas
	]  # fmt: skip
	texto = _("Frete de {0}. O caminhão deve chegar depois do horário combinado. {1} Acompanhe em Meus Fretes.").format(_rota(doc), " ".join(linhas))
	if espera:  # #104: quem para à espera do adiantamento vencido não está em falta
		texto += " " + _("Quem leva marcou que o adiantamento, vencido em {0}, não caiu. A espera por ele não conta como atraso de quem leva.").format(formatos.data_hora(espera))
	if outra_segurou:  # sem dizer onde nem de quem
		texto += " " + _("O caminhão leva mais uma carga e foi liberado tarde em outra Parada. Essa espera não conta como atraso de quem leva.")
	ocasiao = "atraso:" + ":".join(f"{p.name}:{p.atraso_avisado_em}" for p in atrasadas)
	_avisar(contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "viagem", ocasiao, _("Atraso na chegada"), texto, tela="frete/fretes")


def apagar():
	"""Todo dia: os pontos do trajeto no prazo e as consultas de mais de 6 meses. Os registros de Cheguei e Liberado ficam.

	`guardar_pontos` na Viagem segura os dois enquanto houver Ocorrência ou processo. Desmarcado, o prazo já vencido
	apaga no dia seguinte.
	"""
	limite = add_to_date(now_datetime(), days=-_dias())
	dividida.separar_os_pontos(ate=limite)
	vencidas = frappe.db.sql(
		"""select p.viagem from `tabPonto do Trajeto` p join `tabViagem` v on v.name = p.viagem
		where v.situacao in %s and v.guardar_pontos = 0
		group by p.viagem, v.entregue_em having coalesce(v.entregue_em, max(p.recebido_em)) < %s""",
		(viagens.ENCERRADAS, limite), pluck=True,
	)  # fmt: skip
	if vencidas:
		frappe.db.delete(PONTO, {"viagem": ["in", vencidas]})
	frappe.db.sql(
		"""delete c from `tabConsulta de Posicao` c left join `tabViagem` v on v.name = c.viagem
		where c.quando < %s and ifnull(v.guardar_pontos, 0) = 0""",
		add_months(now_datetime(), -MESES_DA_CONSULTA),
	)


# --- por dentro ---


def _quem_dirige():
	"""A Pessoa logada, se é Caminhoneiro ou Motorista de alguém (#112)."""
	eu = papel.ativo_ou_motorista()
	if not eu.caminhoneiro and not motorista.dirige():
		frappe.throw(_("Só quem dirige usa a localização no trajeto."), frappe.PermissionError)
	return logada()


def _textos(pessoa):
	"""As versões que valem para a pessoa."""
	return (TEXTO_DO_EMPREGADO,) if motorista.empregado(pessoa) else (TEXTO, TEXTO_DO_EMPREGADO)


def _janela(v):
	"""(Liberado da primeira coleta, Cheguei da última entrega), cada um vazio enquanto não aconteceu. A Viagem concluída com o
	que foi feito (#110) não tem esse Cheguei: acaba quando foi concluída."""
	saiu = next(p.saiu_em for p in v.paradas if p.tipo == "Coleta")
	chegou = v.paradas[-1].chegou_em or v.entregue_em
	return saiu and get_datetime(saiu), chegou and get_datetime(chegou)


def _linha(viagem, p, envio, recebido, inicio, fim):
	"""Os valores de um ponto, na ordem de CAMPOS, ou None se ele não vale."""
	try:
		lugar, id_local = viagens._posicao(p), str(p["id_local"])
		# O piso fica um dia antes da janela: assim o ponto de fora aparece como de fora, em vez de encostar nela.
		h = horas.reconstruir(recebido, inicio - timedelta(days=1), {**p, "envio": envio})
		do_aparelho = datetime.fromtimestamp(float(p["registro"]["relogio"]) / 1000, ZoneInfo(get_system_timezone())).replace(tzinfo=None)
	except (KeyError, TypeError, ValueError, OverflowError, OSError):
		return None
	if not lugar or not 0 < len(id_local) <= 140:
		return None
	# Relógio mudado: como no Cheguei, a hora encosta no último fato que o servidor conhece.
	quando = max(h.hora, inicio) if h.alterado else h.hora
	if quando < inicio - FOLGA or (fim and quando > fim + FOLGA):
		return None
	eu = frappe.session.user
	return (
		frappe.generate_hash(length=20), recebido, recebido, eu, eu, viagem, quando, do_aparelho, recebido, round(lugar.latitude, 6),
		round(lugar.longitude, 6), lugar.precisao, lugar.simulada, int(h.alterado), id_local,
	)  # fmt: skip


def _ultimo(viagem, desde=None):
	"""O ponto mais novo pela hora em que foi feito, e não pela ordem de chegada. Sem hora confiável, não serve de último. Na Carga
	dividida (#117) ele pode estar na outra Viagem: `desde` corta o que é de antes de esta carga entrar no caminhão."""
	campos = ["latitude", "longitude", "precisao_m", "simulada", "hora"]
	return frappe.db.get_value(PONTO, {"viagem": ["in", dividida.juntas(viagem)], "relogio_nao_conferido": 0, **({"hora": [">=", desde]} if desde else {})}, campos, as_dict=True, order_by="hora desc")


def _dias():
	return cint(frappe.get_cached_doc("Parametros do Frete").dias_dos_pontos) or DIAS
