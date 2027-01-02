"""Cancelar um Frete (#108): quem pode, o motivo com a culpa, e o que acontece com a Viagem, a Carga e o CIOT.

Até o check-in na coleta, qualquer lado cancela. Depois, só o Gestor da Empresa que contratou, menos quando o caminhão passa
24 horas sem ser carregado, ou quando a tabela do piso subiu, o caminhão trocou na estrada e a Empresa não completou (#110): aí o
Contratado sai sem culpa. O Frete externo (#107) quem cancela é sempre quem o registrou, sem culpa de
ninguém e sem Carga a devolver. Tudo passa pela trava da Carga, a mesma do Cheguei e do pagamento.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, now_datetime

from rota.frete import avaliacao, carga as cargas, carga_recusada, ciot, ciot_gerado, contratacao, contratado, dividida, divisao, estadia, filas, interrupcao, nota as notas_do_frete, papel, piso, ponto, recurso, repassado, repasse, trajeto, viagem as viagens, volta_vazia
from rota.frete.ciot import _do_frete
from rota.frete.contratacao import _avisar, _gravar, _rota, _travado, _travar, ciots, travar_com_o_filho
from rota.nucleo import auditoria, avisos, formatos, jobs, modelos_de_email, municipios
from rota.nucleo.documentos import so_digitos
from rota.nucleo.empresa import exigir_emissao

DOCTYPE = "Cancelamento do Frete"
COM_QUEM_EMITE, ABERTA, MANTIDO, DESFEITO, CONCLUIDO = "Com quem emite", "Aberta", "Mantido", "Desfeito", "Concluído"
ANDANDO = (COM_QUEM_EMITE, ABERTA)
PENDENTE = "Cancelamento pendente"
CANCELAR_NFSE = "Cancelar a NFS-e"
A_FAZER, FEITA = "A fazer", "Feita"
SEM_CARREGAR = "24 horas sem carregar"
DO_PAI = "Carga da Transportadora cancelada"  # o Frete dela caiu e levou o do TAC (#114): ninguém escolhe este motivo
# A Reputação (#120) lê daqui a culpa e quem cancelou: a posta no outro lado espera 48 horas e pode ser contestada.
CULPA = {
	"Caminhoneiro desistiu": "Contratado", "Veículo indisponível": "Contratado", "Carga cancelada": "Publicador",
	"Dados da carga errados": "Publicador", "Força maior": "Ninguém", SEM_CARREGAR: "Ninguém", ciot.ABAIXO_DO_PISO: "Ninguém", DO_PAI: "Ninguém",
}  # fmt: skip
ESPERA = timedelta(hours=24)
AVISO = timedelta(hours=4)  # antes das 24 horas: dá tempo de carregar
PARA_DIZER = timedelta(hours=48)  # quem leva diz em que cidade estava; depois disso, os lados combinam
PARA_LER = timedelta(minutes=10)  # a conta cresce com o tempo de estrada: o valor da tela já conta estes minutos
FOLGA = 1.25  # quem anda mais depressa que a rota calculada não perde km
ANTES_DO_LIMITE = timedelta(hours=2)  # o caso chega à equipe com tempo de falar com quem emite


# --- os dois lados ---


@frappe.whitelist(methods=["POST"])
def abrir(frete: str):
	"""O que a pessoa pode fazer agora neste Frete, e o cancelamento, se já houve."""
	f, lado = _parte(frete)
	return _visao(f, lado)


@frappe.whitelist(methods=["POST"])
def conferir(frete: str, novo_destino: str | None = None):
	"""Com a mercadoria na estrada, o que a Empresa paga se cancelar agora: {conta, por_km}, ou None se não há trecho nem volta.

	Com o caminhão ainda sem sair com a carga, a conta é a da ida e da volta até a coleta (`conta_do_vazio`), sem `por_km`.
	Ela conta até PARA_LER adiante, e `cancelar` confere o que a Empresa viu. É a conta que o cancelamento faz. Ela é None se o app não sabe onde o caminhão está ou se o servidor de rota não responde; aí vale `por_km`, o da volta."""
	return _previa(frete, novo_destino, PARA_LER)


def _previa(frete, novo_destino, adiante):
	f, lado = _parte(frete, "Contratante")
	v = _viagem(f)
	c = frappe._dict(lado=lado, carga=f.carga, novo_destino=_cep(novo_destino))
	if f.situacao not in ("Contratado", "Em execução"):
		return None
	agora = now_datetime()
	if _deve_o_vazio(f, v, lado):
		conta = conta_do_vazio(f, v, agora + adiante, previa=True)
		return {"conta": conta and _conta(c.update(conta, vazio=1), f), "por_km": None}
	if not _na_estrada(f, v):
		return None
	if _parado_com_parte(v):
		return {"conta": {"estado": "Sem local"}, "por_km": None}
	conta = conta_do_trecho(f, v, agora, agora, None, True, lambda lugar: _volta(c, f, v, lugar))
	return {"conta": conta and _conta(c.update(conta), f), "por_km": valor_da_volta(f, 1)}


def _exigir_o_que_viu(frete, novo_destino, visto):
	"""O valor da tela é um teto: se agora passa dele, a Empresa lê o novo antes de confirmar."""
	r = _previa(frete, novo_destino, timedelta(minutes=1))  # a conta que vale sai logo depois desta
	conta = r and r["conta"] or {}
	if r is None or conta.get("estado") == "Sem local":
		return
	if not conta or flt(conta["valor_devido"] + ((conta.get("volta") or {}).get("valor") or 0), 2) > flt(visto, 2):
		frappe.throw(_("O valor mudou enquanto você decidia. Veja a conta nova e confirme de novo."))


@frappe.whitelist(methods=["POST"])
def cancelar(frete: str, motivo: str, novo_destino: str | None = None, valor_visto: float | None = None):
	"""Cancela com um motivo da lista. Já cancelado, pelo outro lado ou por um toque repetido, devolve como está.

	`novo_destino`: o CEP para onde a Empresa manda a mercadoria que já está na estrada; vazio, ela volta para a coleta.
	`valor_visto`: o que a tela disse que a Empresa paga, zero se não disse nada; vazio, o app não soube fazer a conta."""
	f, lado = _parte(frete)
	if valor_visto is not None and lado == "Contratante":
		_exigir_o_que_viu(frete, novo_destino, valor_visto)
	f, c = _travado(_cancelar, f.name, cargas.chave(f), lado, papel.ativo().papel, motivo, _cep(novo_destino), flt(valor_visto) if lado == "Contratante" else 0)
	for x, y in ((f, c), *(c.flags.do_filho or ())) if c else ():
		_fazer_a_conta(y.name)
		_avisar_os_lados(x, y)
	return _visao(f, lado)


@frappe.whitelist(methods=["POST"])
def cancelar_carga(carga: str):
	"""A Empresa tira do Mural a Carga que publicou. Com algum caminhão já fechado, saem só os que faltam, e os Fretes seguem."""
	eu = cargas._publicador()
	cargas._da_empresa(carga, eu)
	doc, caem = _travado(_cancelar_carga, carga)
	for x in caem:
		_avisar(contratado.pessoas(x), "candidatura", f"carga-cancelada:{x.name}", _("A Carga foi cancelada"), _("A Empresa cancelou a Carga de {0}. Ela não precisa mais de você, e nada conta contra você.").format(_rota(doc)), tela="frete/fretes")
	return cargas._visao(doc, eu)


def _cancelar_carga(carga):
	travar_com_o_filho(carga)
	doc = frappe.get_doc(cargas.DOCTYPE, carga)
	if doc.situacao == "Cancelada":
		return doc, []
	if doc.situacao not in cargas.ABERTAS:
		frappe.throw(_("Esta Carga não está mais no Mural. Se ela já foi contratada, cancele o Frete em Meus Fretes."))
	if fechados := cargas.fechados(carga):
		doc.update({"situacao": "Contratada", "caminhoes": fechados, "motivo_da_pausa": None})
	else:
		doc.update({"situacao": "Cancelada", "motivo_da_pausa": None})
	cargas._gravar(doc)
	caem = repasse.soltar_quem_espera(carga)
	if doc.devolucao_de:  # a mercadoria continua no caminhão: a Empresa escolhe outro destino (#111)
		carga_recusada.ao_reabrir(carga)
	auditoria.registrar("Carga cancelada pela Empresa", documento=doc)
	return doc, caem


@frappe.whitelist(methods=["POST"])
def devolvida(frete: str):
	"""A Empresa diz que a mercadoria já coletada voltou: só então a Carga reabre. De novo, não muda nada."""
	f, lado = _parte(frete, "Contratante")
	_travado(_devolvida, f.name, cargas.chave(f))
	return _visao(f, lado)


@frappe.whitelist(methods=["POST"])
def cancelei_nfse(frete: str):
	"""Quem emite diz que cancelou a NFS-e onde ela foi emitida: o Emissor ainda não faz esse cancelamento."""
	f, lado = _parte(frete, "Contratado")
	if f.transportadora:
		exigir_emissao(f.transportadora)
	f, c = _travado(_cancelei_nfse, f.name, cargas.chave(f))
	if c:
		_avisar_os_lados(f, c)
	return _visao(f, lado)


@frappe.whitelist(methods=["POST"])
def dizer_onde(frete: str, municipio: str, uf: str):
	"""A Empresa cancelou antes do Cheguei: quem leva diz em que cidade o caminhão estava, e dela saem os km da ida."""
	f, lado = _parte(frete, "Contratado")
	cod_mun = municipios.codigo(municipio, uf)
	if nome := _travado(_dizer_onde, f.name, cargas.chave(f), cod_mun):
		_fazer_a_conta(nome)
		doc = cargas.do_frete(cargas.chave(f))
		_avisar(contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "cancelamento", f"onde-estava:{nome}", _("Conta da ida e da volta"), _(
			"Quem levava o Frete de {0} informou onde o caminhão estava quando a sua Empresa cancelou. Veja a conta no app. Se não concordar, conteste em 48 horas."
		).format(_rota(doc)), tela=f"frete/cancelar?f={f.name}")  # fmt: skip
	return _visao(f, lado)


def _dizer_onde(frete, carga, cod_mun):
	_travar(carga)
	c = frappe.get_doc(DOCTYPE, {"frete": frete, "situacao": ["!=", DESFEITO]})
	if c.estava_em:
		return None
	if not _falta_dizer_onde(c):
		frappe.throw(_("Esta conta não espera mais a cidade. Combinem entre vocês os km."))
	c.estava_em = cod_mun
	_gravar_do_app(c)
	auditoria.registrar("Cidade informada para a conta do cancelamento", {"cod_mun": cod_mun}, documento=c)
	return c.name


def _falta_dizer_onde(c):
	return bool(c.vazio and c.conta == A_FAZER and not c.espera_desde and not c.estava_em)


def _parte(frete, so=None):
	"""O Frete e o lado de quem está logado. No externo (#107) só há quem leva, que cancela quando quiser."""
	f, lado = _do_frete(frete, so)
	return f, lado if f.carga else "Contratado"


def _cancelei_nfse(frete, carga):
	_travar(carga)
	f = frappe.get_doc(contratacao.DOCTYPE, frete)
	nome = frappe.db.get_value(DOCTYPE, {"frete": frete, "situacao": ["in", ANDANDO], "acao": CANCELAR_NFSE})
	if not nome:
		if f.situacao == "Cancelado":
			return f, None
		frappe.throw(_("Este Frete não espera o cancelamento de uma NFS-e."))
	c = frappe.get_doc(DOCTYPE, nome)
	c.nfse_cancelada = 1
	auditoria.registrar("NFS-e marcada como cancelada", documento=f)
	_avancar(c, f, _viagem(f))
	return f, c


def _devolvida(frete, carga):
	_travar(carga)
	nome = frappe.db.get_value(DOCTYPE, {"frete": frete, "situacao": ["in", (CONCLUIDO, MANTIDO)], "espera_devolucao": 1})
	if not nome:
		frappe.throw(_("Este Frete não espera a devolução da mercadoria."))
	c = frappe.get_doc(DOCTYPE, nome)
	if c.devolvida_em:
		return
	c.devolvida_em = now_datetime()
	_gravar_do_app(c)
	_devolver_a_carga(c)
	auditoria.registrar("Mercadoria do Frete cancelado devolvida", documento=c)


def _cep(cep):
	if not (cep := so_digitos(cep)):
		return None
	if not ponto.do_cep(cep):
		frappe.throw(_("Não achamos o CEP {0}. Confira o CEP do novo destino.").format(formatos.cep(cep)))
	return cep


def _cancelar(frete, carga, lado, papel_, motivo, novo_destino=None, valor_visto=0):
	travar_com_o_filho(carga)
	f = frappe.get_doc(contratacao.DOCTYPE, frete)
	if f.situacao in (PENDENTE, "Cancelado"):
		return f, None
	v = _viagem(f)
	motivos, impedimento = _motivos(f, v, lado, papel_)
	if impedimento:
		frappe.throw(impedimento, frappe.PermissionError)
	if motivo not in motivos:
		frappe.throw(_("Escolha um dos motivos da lista."))
	c = _abrir(f, v, lado, motivo, CULPA[motivo] if f.carga else "Ninguém", novo_destino, valor_visto)
	c.flags.do_filho = _cancelar_o_filho(f, c)  # depois: com o pai já caindo, a queda do filho não reabre a Viagem dele
	return f, c


def _cancelar_o_filho(f, c):
	"""Cancelar o Frete da Transportadora cancela o do TAC (#114), ou tira do Mural o repasse que ninguém fechou. O TAC nunca
	tem culpa: é da Transportadora, se foi ela mesma que desistiu do Frete dela. A culpa que o Embarcador põe nela fica só no
	Frete deles, onde ela pode contestar (#120)."""
	repasse.encerrar_o_anuncio(f.name)
	filho = f.transportadora and frappe.db.get_value(contratacao.DOCTYPE, {"frete_pai": f.name, "situacao": ["in", ("Contratado", "Em execução")]})
	if not filho:
		return ()
	ff = frappe.get_doc(contratacao.DOCTYPE, filho)
	return ((ff, _abrir(ff, _viagem(ff), "Contratante", DO_PAI, "Publicador" if (c.lado, c.culpa) == ("Contratado", "Contratado") else "Ninguém", c.novo_destino)),)


def _abrir(f, v, lado, motivo, culpa, novo_destino=None, valor_visto=0):
	agora, coleta, vazio = now_datetime(), _coleta(v), _deve_o_vazio(f, v, lado, motivo)
	conta = "Sem local" if _parado_com_parte(v) else A_FAZER if vazio or (v and v.trajeto_em) else None
	c = frappe.get_doc({
		"doctype": DOCTYPE, "frete": f.name, "carga": f.carga, "contratante": f.contratante, **contratado.campos(f),
		"lado": lado, "motivo": motivo, "culpa": culpa, "pedido_em": agora, "situacao": COM_QUEM_EMITE,
		"espera_desde": coleta.chegou_em, "espera_ate": coleta.saiu_em or (coleta.chegou_em and agora),
		"espera_devolucao": bool(f.carga and coleta.saiu_em and not interrupcao.levaram_a_carga(repassado.execucao(v)[0])), "conta": conta, "vazio": vazio, "valor_visto": valor_visto,
		"novo_destino": novo_destino if lado == "Contratante" and v and v.trajeto_em else None,
	})  # fmt: skip
	auditoria.registrar("Cancelamento do Frete pedido", {"motivo": motivo, "culpa": c.culpa, "lado": lado}, documento=f)
	interrupcao.ao_cancelar(v)
	carga_recusada.ao_cancelar(v)
	_avancar(c, f, v)
	return c


# --- os documentos ---


def _avancar(c, f, v):
	"""Dentro da trava: sem documento a resolver, o Frete cancela agora; com ele, espera quem emite, com a hora limite."""
	if v:
		notas_do_frete.sair_da_nota(v)
	nota = divisao.soltar(v)
	if c.nfse_cancelada and nota["acao"] in (None, CANCELAR_NFSE):  # o Emissor não sabe: quem emite cancelou fora dele
		nota.update(acao=None, ficam=[d for d in nota["ficam"] if not d.startswith("NFS-e")])
	acao = nota["acao"]
	c.update({"acao": acao, "parou_em": nota["parou_em"]})
	if not acao:
		c.update(_concluir(c, f, nota["ficam"]))
		return _gravar_do_app(c)
	horas = flt(frappe.get_cached_doc("Parametros do Frete").prazo_do_cancelamento) or 24
	c.limite = min(q for q in (c.limite or get_datetime(c.pedido_em) + timedelta(hours=horas), nota["ate"]) if q)
	if f.situacao != PENDENTE:
		f.update({"situacao": PENDENTE, "motivo_do_cancelamento": c.motivo, "culpa": c.culpa})
		_gravar(f)
	if c.situacao == COM_QUEM_EMITE and now_datetime() >= get_datetime(c.limite) - ANTES_DO_LIMITE:
		c.update({"situacao": ABERTA, "decidir_ate": c.limite})
	_gravar_do_app(c)


def _concluir(c, f, ficam, situacao=CONCLUIDO):
	"""O Frete cai. Devolve o que muda no Cancelamento, para quem chama gravar."""
	v = _viagem(f)
	coletada = bool(_coleta(v).saiu_em)  # também no roubo, em que não há o que devolver
	for linha in v.paradas if v else ():  # parado, sem Liberado: a espera vai até o pedido, como na tela
		if linha.chegou_em and not linha.saiu_em:
			estadia.acertar_a_espera(f, v, linha, _chegada(v, linha), c.pedido_em)
	if not ficam:
		estadia.sair_da_nota(f.name)
	if f.carga and not dividida.largar_o_ciot(f, v, cancelado=True):  # o CIOT do externo é de quem contratou, no parceiro dele
		ciot.a_encerrar(f, "A encerrar" if coletada else "A cancelar")  # depois da coleta, o CIOT não se cancela
	contratacao.derrubar(f, c.motivo, c.culpa, "Recusada" if c.lado == "Contratante" else "Retirada")
	if f.carga and not coletada:
		_devolver_a_carga(c)
	if o := dividida.outra_viagem(v):  # a outra Empresa do caminhão segue (#117)
		frappe.db.after_commit.add(lambda: (notas_do_frete.montar_de_novo(o.frete), dividida.avisar_que_ficou_so(o.frete)))
	auditoria.registrar("Frete cancelado", {"motivo": c.motivo, "culpa": c.culpa}, documento=f)
	return {
		"situacao": situacao, "concluido_em": now_datetime(),
		"para_o_contador": _("O Frete foi cancelado, mas continua valendo: {0}. Mostre ao contador, que vê o imposto e a receita.").format("; ".join(ficam)) if ficam else None,
	}  # fmt: skip


def _devolver_a_carga(c):
	v = _viagem(frappe.get_doc(contratacao.DOCTYPE, c.frete))
	if v and any(p.tipo == "Entrega" and p.saiu_em for p in repassado.execucao(v)[0].paradas):
		return _tirar_este_caminhao(c)
	doc, pausada = cargas.reabrir(c.carga)
	if pausada:
		frappe.db.after_commit.add(lambda: cargas._avisar(doc))


def _tirar_este_caminhao(c):
	"""Uma entrega já foi feita: a Carga inteira não volta ao Mural, e a Empresa publica outra só com o que falta."""
	doc = frappe.get_doc(cargas.DOCTYPE, c.carga)
	restam, fechados = doc.caminhoes - 1, cargas.fechados(c.carga)
	doc.caminhoes = max(restam, 1)
	if doc.situacao in ("Contratada", cargas.PARCIAL) and restam <= fechados:
		doc.situacao = "Contratada" if fechados else "Cancelada"
	cargas._gravar(doc)
	if restam > fechados:  # ainda espera os outros caminhões
		cargas.reabrir(c.carga)
	pessoas = contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por)
	texto = _("O Frete de {0} foi cancelado depois de uma entrega feita. A Carga não volta inteira ao Mural: publique outra só com o que falta entregar.").format(_rota(doc))
	frappe.db.after_commit.add(lambda: _avisar(pessoas, "cancelamento", f"falta-entregar:{c.frete}", _("Publique o que falta entregar"), texto, tela="frete/publicar"))


def nota_mudou(aviso):
	"""O gancho `rota_nota_mudou` do Emissor, no meio da transação dele: só pede a releitura."""
	frappe.enqueue(reler, queue="default", referencia=aviso["referencia"], enqueue_after_commit=True)


def reler(referencia):
	if (viagem := divisao.viagem_da(referencia)) and (frete := frappe.db.get_value(contratacao.VIAGEM, viagem, "frete")):
		if nome := frappe.db.get_value(DOCTYPE, {"frete": frete, "situacao": ["in", ANDANDO]}):
			_reconferir(nome)


def _reconferir(nome):
	f, c = _travado(_reler, nome, cargas.chave(frappe.db.get_value(DOCTYPE, nome, ["name", "carga", "frete"], as_dict=True)))
	_fazer_a_conta(nome)
	if c:
		_avisar_os_lados(f, c)


def _reler(nome, carga):
	"""(Frete, Cancelamento se ele mudou de etapa). Compara dentro da trava: o gancho e o job juntos avisam uma vez."""
	_travar(carga)
	c = frappe.get_doc(DOCTYPE, nome)
	f = frappe.get_doc(contratacao.DOCTYPE, c.frete)
	if c.situacao not in ANDANDO:
		return f, None
	antes = (c.situacao, c.acao)
	_avancar(c, f, _viagem(f))
	return f, c if (c.situacao, c.acao) != antes else None


def acompanhar():
	"""Job a cada 5 minutos: os documentos do Frete com cancelamento pendente, o caso que vai para a equipe e a conta do
	trecho que não saiu."""
	if not papel.ligado():
		return
	_avisar_perto_das_24_horas()
	for acao, filtro in ((_reconferir, {"situacao": ["in", ANDANDO]}), (_fazer_a_conta, {"conta": A_FAZER, "situacao": ["not in", (*ANDANDO, DESFEITO)]})):
		jobs.um_a_um("Cancelamento do Frete não relido", frappe.db.get_values(DOCTYPE, filtro, "name", pluck=True), acao)


def _avisar_perto_das_24_horas():
	"""A Empresa sabe antes que o Contratado vai poder sair sem culpa. Uma vez por Viagem."""
	nomes = frappe.db.get_values(contratacao.VIAGEM, {"situacao": "Na coleta", "carga": ["is", "set"]}, "name", pluck=True)
	jobs.um_a_um("Aviso das 24 horas na coleta", nomes, _avisar_se_perto)


def _avisar_se_perto(nome):
	v = frappe.get_doc(contratacao.VIAGEM, nome)
	if _coleta(v).saiu_em:  # já com carga a bordo, em outra coleta (#115)
		return
	livre = _coleta(v).chegou_em + ESPERA
	if now_datetime() < livre - AVISO:
		return
	doc = frappe.get_doc(cargas.DOCTYPE, v.carga)
	_avisar(  # a cada volta do job: a central recusa a segunda da mesma Viagem
		contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "cancelamento", f"esperando-na-coleta:{v.name}", _("Caminhão esperando na coleta"),
			_("O caminhão do Frete de {0} está na coleta e ainda não foi carregado. A partir de {1}, quem leva pode cancelar sem culpa.").format(_rota(doc), formatos.data_hora(livre)), tela=f"frete/viagem?f={v.frete}",
		)  # fmt: skip


# --- o trecho feito ---


def valor_do_trecho(f, km, entregue=0, com_a_volta_vazia=True):
	"""O que se deve pelos `km` rodados: a parte do valor do Frete, nunca abaixo do piso da ANTT desses km (com a parte fixa de
	carga e descarga contada uma vez) nem acima do valor do Frete. A Viagem interrompida usa a mesma conta (#109). `entregue`: a parte das entregas já
	concluídas, que vale inteira; os km contam sobre o resto (#115). Com duas Empresas no caminhão (#117) a carga é fracionada, e o
	piso, que é o da lotação, não vale para cada uma. A volta vazia que a ANTT manda pagar entra na mesma parte dos km, porque o
	caminhão volta de onde parou; `com_a_volta_vazia`: falso se ele volta com a mercadoria, que é a volta de `valor_da_volta`."""
	total = flt(f.valor, 2) if com_a_volta_vazia else volta_vazia.so_a_ida(f)
	entregue, parte = entregue and entregue * total / f.valor, min(flt(km) / flt(f.distancia_km), 1)
	trecho = flt(entregue + (total - entregue) * parte, 2)
	km_da_volta = flt(f.km_da_volta) * parte if com_a_volta_vazia else 0
	do_piso = 0 if dividida.com_duas(f) else piso.calcular(cargas.do_frete(cargas.chave(f)).tipo_carga, f.eixos, km, f.tabela_do_piso, km_da_volta).piso
	return {"valor_do_trecho": trecho, "piso_do_trecho": do_piso, "valor_devido": min(max(trecho, do_piso), total)}


def valor_da_volta(f, km):
	"""A volta à coleta ou o novo destino, que só a Empresa que cancelou paga e que soma por fora do trecho (#109): o mesmo valor
	por km, nunca abaixo do piso do deslocamento. A parte fixa de carga e descarga já entrou no trecho."""
	pelos_km = flt(volta_vazia.so_a_ida(f) * flt(km) / flt(f.distancia_km), 2)
	if dividida.com_duas(f):  # como em `valor_do_trecho`
		return pelos_km
	p = piso.calcular(cargas.do_frete(cargas.chave(f)).tipo_carga, f.eixos, km, f.tabela_do_piso)
	return max(pelos_km, flt(p.piso - p.cc, 2))


def _fazer_a_conta(nome):
	"""Fora da trava, porque pergunta ao servidor de rota. Com ele fora do ar, o job tenta de novo por um dia."""
	c = frappe.get_doc(DOCTYPE, nome)
	if c.conta != A_FAZER:
		return
	f = frappe.get_doc(contratacao.DOCTYPE, c.frete)
	v = _viagem(f)
	if c.vazio:
		if conta := conta_do_vazio(f, v, get_datetime(c.pedido_em), c.estava_em):
			if c.valor_visto and conta["conta"] == FEITA:  # a conta pode sair horas depois, e o que a Empresa aceitou é o teto
				conta["valor_devido"] = min(conta["valor_devido"], c.valor_visto)
			_travado(_gravar_a_conta, nome, cargas.chave(c), conta)
		return
	# Enquanto pende, o encerramento do MDF-e ainda pode dizer onde o caminhão parou.
	# No repasse (#114) só um dos dois Fretes tem o MDF-e, e o lugar vale para os dois.
	outro = frappe.db.get_value(DOCTYPE, {"frete": _do_outro_lado(f), "situacao": ["!=", DESFEITO]}, ["parou_em", "situacao"], as_dict=True, order_by="creation desc") or frappe._dict()
	aberto, encerrou_em = (False, None) if outro else repasse.onde_encerrou(f, c.pedido_em)  # caiu só o do TAC, e o dela segue
	pende = c.situacao in ANDANDO or outro.situacao in ANDANDO or aberto
	if conta := conta_do_trecho(f, v, c.pedido_em, c.pedido_em, c.parou_em or outro.parou_em or encerrou_em, pende, lambda lugar: _volta(c, f, v, lugar)):
		_travado(_gravar_a_conta, nome, cargas.chave(c), conta)


def conta_do_trecho(f, v, desde, ate, parou_em, espera_o_lugar, mais=lambda lugar: {}):
	"""A conta do Frete que terminou no caminho, cancelado ou com a conclusão parcial (#109). None: ainda não dá, tente depois.

	`ate`: a hora em que o caminhão parou; None não olha a localização do trajeto. `desde`: de quando se conta o dia que o servidor de rota tem para responder.
	`mais`: o que entra na mesma conta a partir do lugar em que ele parou."""
	if not f.distancia_km:  # o externo registrado com o servidor de rota fora do ar: não há de que tirar a parte
		return {"conta": "Sem local"}
	carga = cargas.do_frete(cargas.chave(f))
	paradas, feita = carga.paradas, repassado.execucao(v)[0]  # no repasse (#114), quem rodou foi o TAC
	if v.paradas[-1].chegou_em:
		lugar, passou = paradas[-1], None
	elif lugar := _onde_parou(feita, ate, parou_em):
		# A entrega concluída vale inteira: a rota passa por ela antes de chegar ao lugar em que ele parou.
		feitas = {v.paradas[0].parada, *(p.parada for p in v.paradas if p.saiu_em)}
		passou = [*(p for p in paradas if p.name in feitas), lugar]
	else:
		return None if espera_o_lugar else {"conta": "Sem local"}
	try:
		km = trajeto.distancia(passou, f.eixos)[0] if passou else f.distancia_km
		volta = mais(lugar)
		return {"conta": FEITA, "ate_onde": lugar.get("ate_onde") or _("a entrega"), "km": km, **valor_do_trecho(f, km, _entregue(f, carga, v) if passou else 0, "valor_da_volta" not in volta), **volta}
	except frappe.ValidationError:
		frappe.clear_last_message()
		return None if now_datetime() < get_datetime(desde) + ESPERA else {"conta": "Sem local"}


def _deve_o_vazio(f, v, lado, motivo=None):
	"""O caminhão saiu para a coleta e não pegou a estrada com a carga: a Empresa que cancela paga a ida rodada e a volta. Também
	quando quem leva esperou 24 horas sem carregar. Quem leva e desiste não recebe.
	shortcut: com duas Empresas no caminhão (#117) não há conta, porque a ida serve às duas; rever antes de ligar a Carga dividida."""
	return bool(f.carga and v and v.iniciada_em and not v.trajeto_em and (lado == "Contratante" or motivo == SEM_CARREGAR) and not dividida.com_duas(f) and not _parado_com_parte(v))


def conta_do_vazio(f, v, ate, estava_em=None, previa=False):
	"""A ida rodada até `ate` e a volta igual, pelo valor por km do piso. Com a carga já no caminhão, mais a parte fixa de carga e
	descarga. Nunca passa do valor do Frete; a Estadia é por fora.

	A ida vai de onde ele saiu até a coleta ou, antes do Cheguei, até a cidade que quem leva informou (`estava_em`). Ela nunca
	passa dos km que cabem no tempo desde a saída: a posição vem do celular de quem recebe. `previa`: sem a cidade, devolve o
	máximo. None: falta a cidade ou o servidor de rota não respondeu, tente depois."""
	feita, coleta, carga = repassado.execucao(v)[0], _coleta(v), cargas.do_frete(cargas.chave(f))  # no repasse (#114), quem rodou foi o TAC
	saida = frappe.db.get_value("Ponto do Trajeto", {"viagem": feita.name, "hora": feita.iniciada_em}, ["latitude", "longitude"], as_dict=True)
	informada = None if saida or not feita.saida_cod_mun else ponto.do_municipio(feita.saida_cod_mun)
	estava = ponto.do_municipio(estava_em) if estava_em and not coleta.chegou_em else None
	if not (saida := saida or informada) or (estava_em and not coleta.chegou_em and not estava):
		return {"conta": "Sem local"}
	if not (coleta.chegou_em or estava or previa):
		return None if now_datetime() < ate + PARA_DIZER else {"conta": "Sem local"}
	try:
		((km, segundos),), _quem = trajeto.trechos([saida, carga.paradas[0]], f.eixos)
		rodados = trajeto.distancia([saida, estava], f.eixos)[0] if estava else km
	except frappe.ValidationError:
		frappe.clear_last_message()
		return None if now_datetime() < ate + (PARA_DIZER + ESPERA if estava_em else ESPERA) else {"conta": "Sem local"}
	if segundos:
		km *= min(((coleta.chegou_em or ate) - get_datetime(feita.iniciada_em)).total_seconds() * FOLGA / segundos, 1)
	km = flt(max(min(km, rodados), 0), 1)
	p = piso.calcular(carga.tipo_carga, f.eixos, 2 * km, f.tabela_do_piso)
	dos_km = flt(p.piso - p.cc, 2)
	total = p.piso if coleta.saiu_em else dos_km
	return {
		"conta": FEITA, "ate_onde": _("a coleta") if coleta.chegou_em else _cidade(estava), "saiu_de": _cidade(informada), "km": km,
		"valor_do_trecho": dos_km, "piso_do_trecho": total, "valor_devido": min(total, flt(f.valor, 2)),
	}  # fmt: skip


def _cidade(p):
	return p and f"{p.municipio}/{p.uf}"


def _entregue(f, carga, v):
	"""A parte do frete das entregas concluídas (#115); zero com uma entrega só."""
	feitas = {p.parada for p in v.paradas if p.saiu_em}
	return flt(sum(x.valor for x in divisao.do_frete(f, carga) if x.entrega.name in feitas), 2) if f.divisao else 0


def _volta(c, f, v, lugar):
	"""Só a Empresa que cancelou com o caminhão carregado deve a volta, e só se há mercadoria a levar."""
	if c.lado != "Contratante" or not f.carga or interrupcao.levaram_a_carga(repassado.execucao(v)[0]):
		return {}
	coleta = next(p for p in cargas.do_frete(c.carga).paradas if p.tipo == "Coleta")
	destino = ponto.do_cep(c.novo_destino).update(cep=c.novo_destino) if c.novo_destino else coleta
	km = trajeto.distancia([lugar, destino], f.eixos)[0]
	return {"destino_da_volta": f"{destino.municipio}/{destino.uf}", "km_da_volta": km, "valor_da_volta": valor_da_volta(f, km)}


def _onde_parou(v, ate, parou_em):
	"""O lugar da Ocorrência que parou a Viagem (#109); sem ele, o último ponto do trajeto até `ate`; sem a localização
	ligada, o município em que o MDF-e foi encerrado."""
	parou = interrupcao.que_parou(v)
	if p := interrupcao.lugar(parou):
		return p.update(ate_onde=_("onde a Viagem parou")) or p
	if ate:
		filtros = {"viagem": ["in", dividida.juntas(v.name)], "relogio_nao_conferido": 0, "hora": ["between", (v.trajeto_em, parou.hora if parou else ate)]}
		if p := frappe.db.get_value("Ponto do Trajeto", filtros, ["latitude", "longitude"], as_dict=True, order_by="hora desc"):
			return p.update(ate_onde=_("o último ponto da localização")) or p
	p = parou_em and ponto.do_municipio(parou_em)
	return p and (p.update(ate_onde=_("{0}/{1}, onde o MDF-e foi encerrado").format(p.municipio, p.uf)) or p)


def _do_outro_lado(f):
	return f.frete_pai or repassado.filho_de(f.name)


def _gravar_a_conta(nome, carga, conta):
	_travar(carga)
	c = frappe.get_doc(DOCTYPE, nome)
	if c.conta == A_FAZER:
		c.update({**conta, "conta_em": now_datetime()})
		_gravar_do_app(c)


# --- a equipe ---


def aplicar_a_decisao(c):
	"""No on_update do Cancelamento, com a decisão já conferida e a Carga travada no validate."""
	f = frappe.get_doc(contratacao.DOCTYPE, c.frete)
	v = _viagem(f)
	if c.situacao == MANTIDO:
		nota = divisao.soltar(v)
		c.db_set({**_concluir(c, f, nota["ficam"], MANTIDO), "parou_em": nota["parou_em"]})
	else:
		f.update({"situacao": "Em execução", "motivo_do_cancelamento": None, "culpa": None})
		_gravar(f)
		interrupcao.ao_desfazer(v)  # parada como estava: a Empresa escolhe de novo (#109)
		carga_recusada.ao_desfazer(v)
		if f.transportadora and not v.motorista and not repassado.filho_de(f.name):  # o TAC saiu enquanto o caso corria (#114)
			repassado.soltar(f, v)
		viagens.concluir(v)  # entregue enquanto o caso corria
		auditoria.registrar("Cancelamento do Frete desfeito", documento=f)
	_avisar_os_lados(f, c, avisos.avisar)  # o Desk grava o aviso junto com a decisão


# --- as regras ---


def _parado_com_parte(v):
	"""24 horas em outra coleta, já com parte da carga: o app não cobra valor nenhum, e os dois lados combinam [ABERTO, com o Josué]."""
	p = next((p for p in v.paradas if p.tipo == "Coleta" and not p.saiu_em), None) if v else None
	return bool(p and p.chegou_em and _coleta(v).saiu_em and now_datetime() >= _chegada(v, p) + ESPERA)


def _motivos(f, v, lado, papel_):
	"""(os motivos que a pessoa pode usar agora, por que não pode nenhum)."""
	if f.situacao not in ("Contratado", "Em execução"):
		return [], _("Só dá para cancelar um Frete contratado e ainda não entregue.")
	coleta = _coleta(v)
	todos = [m for m in CULPA if m not in (SEM_CARREGAR, ciot.ABAIXO_DO_PISO, DO_PAI)]
	if not coleta.chegou_em:
		return todos, None
	if papel_ == "Operador":
		return [], _("Depois que o caminhão chegou na coleta, só o Gestor cancela.")
	if lado == "Contratante" or not f.carga:
		return todos, None
	so_o_gestor = _("Depois que o caminhão chegou na coleta, só o Gestor da Empresa que contratou cancela.")
	if coleta.saiu_em:
		return ([ciot.ABAIXO_DO_PISO], None) if ciot.desiste_na_estrada(f) else ([], so_o_gestor)
	livre = coleta.chegou_em + ESPERA
	if now_datetime() >= livre:
		return [SEM_CARREGAR], None
	return [], so_o_gestor + " " + _("Se o caminhão não for carregado até {0}, você sai sem culpa.").format(formatos.data_hora(livre))


def _coleta(v):
	"""{"chegou_em", "saiu_em"} da coleta, vazios enquanto não aconteceram. Se só o relógio do aparelho sustenta a hora da
	chegada, vale a hora em que o servidor recebeu: as 24 horas contam do que ele sabe."""
	p = next((p for p in v.paradas if p.tipo == "Coleta"), None) if v else None
	if not p or not p.chegou_em:
		return frappe._dict()
	return frappe._dict(chegou_em=_chegada(v, p), saiu_em=p.saiu_em and get_datetime(p.saiu_em))


def _chegada(v, p):
	feita, parada = repassado.execucao(v, p.parada)
	r = frappe.db.get_value("Registro da Parada", {"viagem": feita.name, "parada": parada, "tipo": "Chegada"}, ["motivos", "recebido_em"], as_dict=True)
	return get_datetime(r.recebido_em if r and viagens.RELOGIO_MUDADO in (r.motivos or "") else p.chegou_em)


# --- por dentro ---


def _viagem(f):
	nome = frappe.db.get_value(contratacao.VIAGEM, {"frete": f.name})  # Frete fechado antes do #100 não tem
	return nome and frappe.get_doc(contratacao.VIAGEM, nome)


def _na_estrada(f, v):
	"""O caminhão saiu da coleta com a mercadoria, que não foi roubada: há trecho a pagar e volta a fazer (CC, art. 748)."""
	return bool(f.carga and v and v.trajeto_em and not interrupcao.levaram_a_carga(repassado.execucao(v)[0]))


def _gravar_do_app(c):
	c.flags.do_app = True
	_gravar(c)


def _visao(f, lado):
	f.reload()
	v = _viagem(f)
	motivos, impedimento = _motivos(f, v, lado, papel.ativo().papel)
	c = frappe.db.get_value(DOCTYPE, {"frete": f.name, "situacao": ["!=", DESFEITO]}, "*", as_dict=True, order_by="creation desc")
	return {
		"frete": f.name, "situacao": f.situacao, "lado": lado, "rota": contratacao._da_carga(cargas.chave(f))["rota"], "externo": not f.carga, "motivos": {m: CULPA[m] for m in motivos},
		"impedimento": impedimento, "na_estrada": _na_estrada(f, v), "deve_o_vazio": _deve_o_vazio(f, v, lado),
		"recurso": recurso.do_frete(f, lado), "cancelamento": c and _do_cancelamento(c, f, v, lado),
		**{chave: [x for x in ciots(f.name, situacao) if x.gerado_por == lado] for chave, situacao in (("a_encerrar", "A encerrar"), ("a_cancelar", "A cancelar"))},
	}  # fmt: skip


def _do_cancelamento(c, f, v, lado):
	campos = ["lado", "motivo", "culpa", "pedido_em", "concluido_em", "situacao", "acao", "limite", "resposta", "espera_desde", "espera_ate", "espera_devolucao", "devolvida_em"]
	dele = {"para_o_contador": c.para_o_contador, "nota": _nota_da_tela(v)}
	return {
		**{k: c.get(k) for k in campos}, "conta": _conta(c, f), "estadias": estadia.do_cancelado(f.name) if f.situacao == "Cancelado" else [], "o_que_falta": _o_que_falta(c, bool(v and v.trajeto_em)) if c.situacao in ANDANDO else None,
		**(dele if lado == "Contratado" else {}),
	}  # fmt: skip


def _conta(c, f):
	if not c.conta:
		return None
	if c.conta != FEITA:
		return {"estado": c.conta, **({"vazio": True, "falta_a_cidade": _falta_dizer_onde(c)} if c.vazio else {})}
	if c.vazio:
		return {
			"estado": c.conta, "vazio": True, "km": c.km, "ate_onde": c.ate_onde, "saiu_de": c.saiu_de, "valor_dos_km": c.valor_do_trecho,
			"parte_fixa": flt(c.piso_do_trecho - c.valor_do_trecho, 2), "valor_devido": c.valor_devido, "valor_do_frete": f.valor,
		}  # fmt: skip
	return {
		"estado": c.conta, "ate_onde": c.ate_onde, "km": c.km, "km_total": f.distancia_km, "valor_do_frete": f.valor,
		"valor_do_trecho": c.valor_do_trecho, "piso_do_trecho": c.piso_do_trecho, "valor_devido": c.valor_devido,
		"volta": {"destino": c.destino_da_volta, "km": c.km_da_volta, "valor": c.valor_da_volta, "novo_destino": bool(c.novo_destino)} if c.valor_da_volta else None,
	}  # fmt: skip


def _o_que_falta(c, saiu):
	if c.acao == "Esperar":
		return _("A SEFAZ ainda não respondeu sobre os documentos. Quando ela responder, o app diz o que fazer.")
	if c.acao == "Cancelar":
		return _("Quem emite abre a Nota e cancela o CT-e e o MDF-e, antes de o caminhão sair.")
	if c.acao == CANCELAR_NFSE:
		return _("Quem emite cancela a NFS-e onde ela foi emitida e marca aqui.")
	if saiu:
		return _("Quem emite abre a Nota e encerra o MDF-e no município onde o caminhão parou. O CT-e continua valendo.")
	return _("O MDF-e não se cancela mais. Quem emite abre a Nota e encerra o MDF-e, e o CT-e continua valendo.")


def _avisar_os_lados(f, c, avisar=_avisar):
	"""Depois de gravado. O aviso de cancelamento não se desliga (#121). `modified` separa as etapas do mesmo caso, até a que
	se repete quando a SEFAZ recusa: quem chama só chega aqui quando a etapa mudou."""
	doc = cargas.do_frete(cargas.chave(f))
	rota, limite = _rota(doc), c.limite and formatos.data_hora(c.limite)
	da_empresa, fora = contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), None
	if c.situacao in (MANTIDO, DESFEITO):
		assunto = _("Decisão sobre o cancelamento")
		texto = _("O cancelamento do Frete de {0} foi mantido pela plataforma: o Frete está cancelado. {1}") if c.situacao == MANTIDO else _(
			"O cancelamento do Frete de {0} foi desfeito pela plataforma: o Frete volta a correr. {1}"
		)  # fmt: skip
		texto, fora = texto.format(rota, c.resposta), texto.format(rota, _(filas.LEIA_NO_APP))
	elif c.situacao == CONCLUIDO:
		assunto, texto = _("Frete cancelado"), _("O Frete de {0} foi cancelado. Motivo: {1}. Veja no app o que ficou por resolver.").format(rota, c.motivo)
	else:
		falta = _o_que_falta(c, bool(frappe.db.get_value(contratacao.VIAGEM, {"frete": f.name}, "trajeto_em")))
		if c.situacao == ABERTA:
			assunto = _("Cancelamento com a plataforma")
			texto = _("Os documentos do Frete de {0} ainda não foram resolvidos, e a plataforma vai decidir sobre o cancelamento. O prazo vai até {1}.").format(rota, limite)
		else:
			assunto = _("Cancelamento pendente")
			texto = _("O cancelamento do Frete de {0} foi pedido. Motivo: {1}. Ele só vale depois de resolvidos os documentos, até {2}.").format(rota, c.motivo, limite)
		texto += " " + falta
	na_hora = c.situacao == CONCLUIDO and not c.limite and c.motivo != DO_PAI  # quem cancelou já viu na tela
	if f.frete_pai and f.situacao == "Cancelado":
		_avisar_do_pai(f, c, avisar)
	for lado, pessoas in (("Contratante", da_empresa), ("Contratado", [*contratado.pessoas(f), *contratado.pessoas_que_emitem(f)])):
		do_ciot = [ciot_gerado.o_que_fazer(x, situacao) if x.referencia else _(ciot.DO_CANCELADO[situacao]).format(x.numero) for situacao in ciot.DO_CANCELADO for x in ciots(f.name, situacao) if x.gerado_por == lado]
		if not (na_hora and c.lado == lado):
			culpa = avaliacao.aviso_da_culpa(c, lado)
			inteiro = [" ".join([x, *(do_ciot if f.situacao == "Cancelado" else []), *([culpa] if culpa else [])]) if x else None for x in (texto, fora)]
			avisar(pessoas, "cancelamento", f"cancelamento:{c.name}:{c.situacao}:{c.modified}", assunto, *inteiro, tela=f"frete/cancelar?f={f.name}", modelo=modelos_de_email.DECISAO if fora else None)


def _nota_da_tela(v):
	"""A Nota que o botão abre. Com várias (#115), a que ainda tem o que resolver."""
	notas = divisao.lidas(v) if v else []
	return next((n["nota"] for n in notas if n["mdfe_aberto"] or n["situacao"] == "Emitindo"), notas[0]["nota"] if notas else None)


def _avisar_do_pai(f, c, avisar):
	"""O TAC saiu e o Frete da Transportadora continua (#114): ela decide quem leva, e o Embarcador sabe que mudou."""
	pai = frappe.get_doc(contratacao.DOCTYPE, f.frete_pai)
	if pai.situacao != "Contratado":
		return
	doc = frappe.get_doc(cargas.DOCTYPE, pai.carga)
	texto = _("O TAC que levava o Frete de {0} saiu. A Viagem voltou para A atribuir: escolha um motorista seu ou repasse de novo.").format(_rota(doc))
	if any(nota["mdfe_aberto"] for nota in divisao.lidas(_viagem(pai))):
		texto += " " + _("O MDF-e da sua Nota é o do caminhão que saiu. Cancele ou encerre antes de outro caminhão seguir.")
	avisar([*contratado.pessoas(pai), *contratado.pessoas_que_emitem(pai)], "cancelamento", f"tac-saiu:{c.name}", _("O TAC saiu"), texto, tela=f"frete/viagem?f={pai.name}")
	avisar(
		contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "viagem", f"quem-leva-saiu:{c.name}", _("Muda quem leva a sua Carga"),
		_("Quem ia levar a sua Carga de {0} saiu. O Frete com a Transportadora continua, e ela vai pôr outro caminhão. O app avisa quando fechar.").format(_rota(doc)), tela=f"frete/viagem?f={pai.name}",
	)  # fmt: skip
