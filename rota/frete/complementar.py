"""A Estadia que ficou fora da primeira Nota (#106): a da entrega, a da coleta que se podia contestar e as do frete dentro da
cidade. Sai num CT-e complementar de valor ou, dentro da cidade, numa NFS-e só dela.

O app prepara a Nota quando o valor fecha e avisa quem emite. Nada sai sozinho: quem emite é ele, com um toque, no Emissor. O
original e o Frete seguem como estão, com ou sem ela.

Também sai por aqui a diferença do frete que subiu com o documento já autorizado: o caminhão trocado na estrada refez o piso
e a Empresa completou (`valor_mudou`). Ela não é parcela à parte: entra no pagamento final.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, get_datetime, getdate, now_datetime
from rq.timeouts import JobTimeoutException

from rota.emissor import por_referencia
from rota.emissor.suspensao import dias_uteis
from rota.frete import carga as cargas, contratacao, contratado, divisao, estadia, nota as notas, pagamento, papel, repassado
from rota.frete.contratacao import _avisar, _travado, _travar
from rota.nucleo import auditoria, formatos
from rota.nucleo.empresa import FaltaTerminar

DOCTYPE = estadia.DOCTYPE
DIAS_PARA_EMITIR = 3  # spec #91, história 74
MARCA = "/c"  # na referência da Nota do complemento do frete: FRETE/c1/1
CAMPOS = [
	"name", "frete", "carga", "viagem", "parada", "tipo", "situacao", "valor", "contestavel", "saiu_em", "contestada_em", "contestar_ate", "decidido_em", "caminhoneiro",
	"transportadora", "nota_referencia", "emitir_ate", "lembrete_em",
]  # fmt: skip


def preparar_as_do(frete):
	"""Depois do Liberado, fora da transação dele: se a Nota falhar, a prova fica, e o job tenta de novo. No repasse (#114), a
	do pai também: cada um emite a sua."""
	for nome in [n for n in (frete, repassado.pai_de(frete)) if n]:
		for e in _estadias({"frete": nome, "nota_referencia": ["is", "not set"]}):
			_sem_derrubar(preparar, e)


def preparar(e):
	"""Monta a Nota da Estadia que já fechou e avisa quem emite. De novo, não faz nada."""
	if not _fechou_em(e) or not _original(e) or not _travado(_preparar, e.name, cargas.chave(e)):
		return
	e = _ler(e.name)
	texto = _("A Estadia de {0} na {1} do Frete de {2} já pode sair no documento. {3}: abra a Nota no app e toque em Emitir até {4}.")
	_avisar_quem_emite(e, "complementar", _("A Nota da Estadia está pronta"), texto)


def _preparar(nome, carga):
	_travar(carga)
	e = frappe.get_doc(DOCTYPE, nome)
	fechou, original = _fechou_em(e), _original(e)
	if e.nota_referencia or not fechou or not original:
		return False
	vez = 1
	while por_referencia.ler(f"{e.name}/{vez}"):  # a anterior foi cancelada
		vez += 1
	e.update({"nota_referencia": f"{e.name}/{vez}", "emitir_ate": add_days(fechou, DIAS_PARA_EMITIR), "lembrete_em": None})
	nota, grupos = original
	por_referencia.complementar(nota["referencia"], e.nota_referencia, e.valor, _dividida(e.valor, grupos) if nota["entregas"] else None)
	estadia._gravar_do_app(e)
	auditoria.registrar("Nota da Estadia preparada", {"nota": e.nota_referencia, "valor": e.valor}, documento=e)
	return True


def _fechou_em(e):
	"""Quando o valor da Estadia ficou certo: no Liberado; no fim das 48 horas, se ninguém contestou; ou na decisão da equipe.
	None se ainda pode mudar, se não vale ou se é a "A acertar", que não tem documento."""
	if e.situacao != estadia.VALENDO or not flt(e.valor):
		return None
	fechou = max((quando for quando in (e.saiu_em, e.decidido_em, None if e.contestada_em else e.contestar_ate) if quando), default=None)
	return fechou if fechou and fechou <= now_datetime() else None


def _original(e):
	"""(a Nota do frete, {grupo do CT-e: peso vezes distância}) da Parada, se os documentos dela valem e não levam esta Estadia; senão None.
	Também None se quem emitiria excluiu a conta (#124): o job não monta outra Nota com os dados que saíram."""
	if _saiu_do_app(e):
		return None
	# shortcut: a entrega que recebe de coletas de dois estados está em duas Notas, e a Estadia dela sai toda na primeira (#115).
	achadas = sorted(notas.grupos_da(frappe.get_doc(estadia.VIAGEM, e.viagem), e.parada), key=lambda x: x[0]["na_cidade"])  # com CT-e e NFS-e, vai no CT-e
	if not achadas:
		return None
	nota, grupos = achadas[0]
	if not (e.tipo == "Entrega" or e.contestavel or nota["na_cidade"]) or nota["simplificado"]:  # shortcut: o Simplificado não tem complementar; mudar quando o contador disser em que documento a Estadia sai
		return None
	documento = "NFS-e" if nota["na_cidade"] else "CT-e"
	valem = {d["grupo"] or "" for d in nota["documentos"] if (d["tipo"], d["situacao"]) == (documento, "Autorizado")}
	return (nota, grupos) if set(grupos) <= valem else None


def _saiu_do_app(x):
	return not x.transportadora and frappe.db.get_value("Pessoa", frappe.db.get_value("Caminhoneiro", x.caminhoneiro, "pessoa"), "situacao") == "Excluída"


def _dividida(valor, grupos):
	"""A Estadia da Parada entre os CT-e dela, pelo critério do frete."""
	return {grupo: parte for grupo, parte in zip(grupos, divisao.partes(valor, grupos.values())) if parte}


# --- a Nota da Estadia mudou ---


def mudou(aviso):
	"""O gancho `rota_nota_mudou` do Emissor, no meio da transação dele: só pede a releitura."""
	frappe.enqueue(reler, queue="default", referencia=aviso["referencia"], enqueue_after_commit=True)


def reler(referencia):
	e = next(iter(_estadias({"nota_referencia": referencia}, situacao=None)), None)
	if not e:
		frete = referencia.partition(MARCA)[0]
		return acompanhar_o_frete(frete) if MARCA in referencia and frappe.db.exists("Frete", frete) else None
	_travado(_reler, e.name, cargas.chave(e))
	nota = por_referencia.ler(referencia)
	if nota and nota["situacao"] == "Rejeitada":
		texto = _("A Nota da Estadia de {0} na {1} do Frete de {2} foi rejeitada. Veja o motivo na Nota, no app, e emita de novo até {4}.")
		_avisar_quem_emite(e, f"complementar-rejeitada:{nota['rejeicoes']}", _("A Nota da Estadia foi rejeitada"), texto, "nota_rejeitada")


def _reler(nome, carga):
	"""Autorizada, a Estadia entra no a pagar. Cancelada antes de receber, sai dele e volta a esperar outra Nota."""
	_travar(carga)
	e = frappe.get_doc(DOCTYPE, nome)
	nota = por_referencia.ler(e.nota_referencia)
	if nota and nota["autorizada"] and e.situacao == estadia.VALENDO:
		_na_parcela(e)
		estadia._mudar(e, estadia.NO_DOCUMENTO)
	elif nota and nota["situacao"] == "Cancelada" and e.situacao == estadia.NO_DOCUMENTO:
		# shortcut: a já recebida ou contestada fica como está; se isso acontecer na prática, a equipe corrige o Recebi antes.
		aberta = frappe.db.get_value(pagamento.DOCTYPE, {"frete": e.frete, "parcela": estadia.parcela(e), "situacao": pagamento.A_PAGAR})
		if aberta:
			frappe.db.delete(pagamento.DOCTYPE, {"name": aberta})
			auditoria.registrar("Nota da Estadia cancelada", {"nota": e.nota_referencia, "parcela": aberta}, documento=e)
			e.update({"nota_referencia": None, "emitir_ate": None})
			estadia._mudar(e, estadia.VALENDO)


def _na_parcela(e):
	"""A parcela própria, com o total do documento. Vence no prazo combinado, contado da autorização; o pagamento final não muda."""
	f, total = frappe.get_doc("Frete", e.frete), por_referencia.total(e.nota_referencia)
	vence = dias_uteis(getdate(total["emitida_em"]), min(cint(f.prazo_dias_uteis), cargas.PRAZO_MAXIMO))
	p = frappe.new_doc(pagamento.DOCTYPE)
	p.update({
		"frete": f.name, "carga": f.carga, "parcela": estadia.parcela(e), "contratante": f.contratante, "caminhoneiro": f.caminhoneiro,
		"transportadora": f.transportadora, "valor": total["total"], "vence_em": pagamento._fim_do_dia(vence), "situacao": pagamento.A_PAGAR,
	})  # fmt: skip
	pagamento._gravar_do_app(p)


def virou_empresa(caminhoneiro, empresa, motorista):
	"""rota_virou_empresa: a Estadia só vira parcela quando a Nota dela sai, e na Empresa ele não a vê mais. Espera a contestada e a
	que ainda tem Nota a completar; a do Simplificado e a do CT-e cancelado nunca terão, e prenderiam a conta."""
	dele = {"caminhoneiro": caminhoneiro}
	no_prazo = {**dele, "saiu_em": [">", add_months(now_datetime(), -12)]}  # como em `conferir`
	if _estadias(dele, estadia.CONTESTADA) or any(_original(e) for e in _estadias(no_prazo)):
		frappe.throw(_("Você tem Estadia ainda sem documento. Emita a Nota dela, ou espere a resposta da contestação, antes de passar a conta para a Empresa."), FaltaTerminar)


# --- o job ---


def conferir():
	"""Job a cada 5 minutos: prepara a que fechou (48 horas, decisão da equipe, documento do frete que saiu depois), relê a que
	espera e lembra quem emite um dia antes do fim do prazo."""
	if not papel.ligado():
		return
	for e in _estadias({"saiu_em": [">", add_months(now_datetime(), -12)]}):  # MOC do CT-e, regra G161a: não se complementa o mais antigo
		_sem_derrubar(_acompanhar if e.nota_referencia else preparar, e)
	for f in frappe.db.get_values("Frete", {"complementos": ["is", "set"], "situacao": ["!=", "Cancelado"], "modified": [">", add_months(now_datetime(), -12)]}, ["name"], as_dict=True, order_by="creation asc"):
		_sem_derrubar(lambda x: acompanhar_o_frete(x.name), f)


def _acompanhar(e):
	reler(e.nota_referencia)
	if not e.lembrete_em and add_days(e.emitir_ate, -1) <= now_datetime() and _travado(_lembrar, e.name, cargas.chave(e)):
		texto = _("Falta emitir a Nota da Estadia de {0} na {1} do Frete de {2}. O prazo acaba em {4}. Abra a Nota no app e toque em Emitir.")
		_avisar_quem_emite(e, "complementar-prazo", _("Falta emitir a Nota da Estadia"), texto)


def _lembrar(nome, carga):
	_travar(carga)
	e = frappe.get_doc(DOCTYPE, nome)
	if e.situacao != estadia.VALENDO or e.lembrete_em or not e.nota_referencia or not _original(e):
		return False
	e.lembrete_em = now_datetime()
	estadia._gravar_do_app(e)
	return True


# --- a diferença do frete que subiu com o documento já autorizado ---


def valor_mudou(f):
	"""O valor do Frete `f` mudou, já gravado: a Nota montada recebe o novo, que o CT-e que ainda vai sair e o MDF-e do caminhão
	novo levam. Do CT-e que já saiu, a diferença fica em `complementos`, à espera de um complementar. Quem chama tem as travas."""
	v = frappe.db.get_value(estadia.VIAGEM, {"frete": f.name})
	v, linhas = v and frappe.get_doc(estadia.VIAGEM, v), _complementos(f)
	antes = len(linhas)
	for entregas, nota in notas._notas(v) if v else ():
		faltam = por_referencia.mudar_o_valor(nota["referencia"], dict(zip(divisao.grupos(v, nota), (x.valor for x in entregas))))
		if faltam:
			linhas.append({
				"referencia": f"{f.name}{MARCA}{len(linhas) + 1}/1", "original": nota["referencia"], "grupos": faltam,
				"valor": flt(sum(faltam.values()), 2), "emitir_ate": str(add_days(now_datetime(), DIAS_PARA_EMITIR)),
			})  # fmt: skip
	if len(linhas) > antes:
		f.complementos = frappe.as_json(linhas)
		contratacao._gravar(f)


def acompanhar_o_frete(nome):
	"""Prepara o que falta, avisa quem emite, lembra um dia antes do prazo e avisa a recusa. De novo, não repete."""
	f = frappe.db.get_value("Frete", nome, ["name", "carga", "complementos", "caminhoneiro", "transportadora"], as_dict=True)
	if any(_por_preparar(c) for c in _complementos(f)):
		_travado(_preparar_do_frete, nome, cargas.chave(f))
	for c in _complementos(frappe.db.get_value("Frete", nome, ["complementos"], as_dict=True)):
		nota = por_referencia.ler(c["referencia"])
		if not nota or nota["autorizada"] or nota["situacao"] == "Cancelada":
			continue
		avisos = [("complemento", _("A Nota do complemento está pronta"), _("O valor do Frete de {0} subiu {1} depois do documento autorizado. A diferença já está pronta para sair num documento complementar: abra a Nota no app e toque em Emitir até {2}."), "documento")]
		if nota["situacao"] == "Rejeitada":
			avisos.append((f"complemento-rejeitado:{nota['rejeicoes']}", _("A Nota do complemento foi rejeitada"), _("A Nota do complemento do Frete de {0}, de {1}, foi rejeitada. Veja o motivo na Nota, no app, e emita de novo até {2}."), "nota_rejeitada"))
		elif add_days(get_datetime(c["emitir_ate"]), -1) <= now_datetime():
			avisos.append(("complemento-prazo", _("Falta emitir a Nota do complemento"), _("Falta emitir a Nota do complemento do Frete de {0}, de {1}. O prazo acaba em {2}. Abra a Nota no app e toque em Emitir."), "documento"))
		rota = contratacao._da_carga(cargas.chave(f))["rota"]
		for ocasiao, assunto, texto, tipo in avisos:
			_avisar(contratado.pessoas_que_emitem(f), tipo, f"{ocasiao}:{c['referencia']}", assunto, texto.format(rota, formatos.reais(c["valor"]), formatos.data_hora(c["emitir_ate"])), tela="frete/fretes")


def _preparar_do_frete(nome, carga):
	_travar(carga)
	f = frappe.get_doc("Frete", nome)
	linhas = _complementos(f)
	faltam = [c for c in linhas if _por_preparar(c)]
	if f.situacao == "Cancelado" or _saiu_do_app(f) or not faltam:
		return
	for c in faltam:
		if por_referencia.ler(c["referencia"]):  # a anterior foi cancelada
			base, _barra, vez = c["referencia"].rpartition("/")
			c["referencia"] = f"{base}/{cint(vez) + 1}"
		por_referencia.complementar(c["original"], c["referencia"], c["valor"], None if "" in c["grupos"] else c["grupos"], campo="valor_frete")
		auditoria.registrar("Nota do complemento do frete preparada", {"nota": c["referencia"], "valor": c["valor"]}, documento=f)
	f.complementos = frappe.as_json(linhas)
	contratacao._gravar(f)


def _por_preparar(c):
	"""Falta a Nota, e o documento que ela completa vale. O CT-e Simplificado não tem complementar: o aumento só vai ao pagamento."""
	original = por_referencia.ler(c["original"])
	if not original or original["simplificado"] or not _sem_nota(c):
		return False
	return set(c["grupos"]) <= {d["grupo"] or "" for d in original["documentos"] if d["tipo"] in ("CT-e", "NFS-e") and d["situacao"] == "Autorizado"}


def _sem_nota(c):
	nota = por_referencia.ler(c["referencia"])
	return not nota or nota["situacao"] == "Cancelada"


def _complementos(f):
	return frappe.parse_json(f.complementos) or []


def referencias_do_frete(f):
	"""As Notas dos complementos do Frete, para o que ele cobra. Relido: a lista de quem está logado vem sem o campo de nível 1."""
	return [c["referencia"] for c in _complementos(frappe.db.get_value("Frete", f.name, ["complementos"], as_dict=True))]


# --- a tela ---


def visao(nome, emito):
	"""A Nota da Estadia na tela da Viagem. Quem contratou vê a situação; o nome, que abre a Nota, só o lado que emite."""
	e = _ler(nome)
	nota = e and _nota_da_tela(e)
	if not nota:
		return None
	pendente = {"emitir_ate": e.emitir_ate if e.situacao == estadia.VALENDO else None}
	return {"situacao": nota["situacao"], "nota": nota["nota"], "motivo": nota["motivo"], **pendente} if emito else {"situacao": nota["situacao"]}


def pendentes(frete):
	"""As que faltam emitir neste Frete, para Meus Fretes de quem emite."""
	achadas = [(e, _nota_da_tela(e)) for e in _estadias({"frete": frete, "nota_referencia": ["is", "set"]})]
	complementos = _complementos(frappe.db.get_value("Frete", frete, ["complementos"], as_dict=True))
	do_frete = [(c, nota) for c in complementos if (nota := por_referencia.ler(c["referencia"])) and not nota["autorizada"] and nota["situacao"] != "Cancelada"]
	return [
		*({"tipo": e.tipo, "valor": e.valor, "emitir_ate": e.emitir_ate, "nota": nota["nota"]} for e, nota in achadas if nota),
		*({"tipo": "Frete", "valor": c["valor"], "emitir_ate": c["emitir_ate"], "nota": nota["nota"]} for c, nota in do_frete),
	]


def _nota_da_tela(e):
	"""A que espera um original que deixou de valer não aparece: não há o que emitir."""
	if not e.nota_referencia or (e.situacao == estadia.VALENDO and not _original(e)):
		return None
	return por_referencia.ler(e.nota_referencia)


# --- por dentro ---


def _estadias(filtros, situacao=estadia.VALENDO):
	filtros = {**filtros, **({"situacao": situacao, "valor": [">", 0]} if situacao else {})}
	return frappe.db.get_values(DOCTYPE, filtros, CAMPOS, as_dict=True, order_by="creation asc")


def _ler(nome):
	return frappe.db.get_value(DOCTYPE, nome, CAMPOS, as_dict=True)


def _avisar_quem_emite(e, ocasiao, assunto, texto, tipo="documento"):
	nota = por_referencia.ler(e.nota_referencia)
	qual = _("A NFS-e só dela está pronta") if nota and nota["na_cidade"] else _("O CT-e complementar está pronto")
	rota = contratacao._da_carga(cargas.chave(e))["rota"]
	_avisar(
		contratado.pessoas_que_emitem(e), tipo, f"{ocasiao}:{e.nota_referencia}", assunto,
		texto.format(formatos.reais(e.valor), e.tipo.lower(), rota, qual, formatos.data_hora(e.emitir_ate)), tela="frete/fretes",
	)  # fmt: skip


def _sem_derrubar(acao, e):
	try:
		acao(e)
	except JobTimeoutException:  # o tempo do job acabou: os que faltam ficam para a próxima volta
		frappe.db.rollback()
		raise
	except Exception:
		frappe.db.rollback()
		frappe.clear_last_message()
		titulo = f"Nota da Estadia não montada: {e.name}"
		if not frappe.db.exists("Error Log", {"method": titulo, "creation": [">", add_days(now_datetime(), -1)]}):
			frappe.log_error(titulo)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o rollback de quem chama não leva o registro do erro
