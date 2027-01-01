"""Repassar o Frete a um TAC (#114): a Transportadora Contratada publica o repasse, e quem aceita leva a Carga.

O repasse é uma Carga da Transportadora, com valor e piso próprios: Mural, convite, contratação, CIOT, Vale-Pedágio, Viagem,
pagamento e cancelamento são os de qualquer Frete. O que é só dele está aqui: de que Frete vem (`frete_pai`), quem vê e o que
muda no pai quando alguém fecha. Um nível só: quem leva é um Caminhoneiro, e Caminhoneiro não repassa.

O valor e o CIOT de um lado não chegam ao outro. O Embarcador não vê o repasse nem no Mural. Até fechar, o anúncio diz o
município, e não o endereço da coleta e da entrega, que diria quem é o Embarcador.
"""

from itertools import zip_longest

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from rota.emissor import por_referencia
from rota.emissor.doctype.nota.nota import EDITAVEL
from rota.frete import carga as cargas, contratacao, contratado, divisao, moderacao, papel, periodo, repassado, volta_vazia
from rota.frete.carga import Num
from rota.nucleo import auditoria, formatos
from rota.nucleo.doctype.apolice import apolice
from rota.nucleo.documentos import so_digitos

ENDERECO = "O endereço aparece depois de fechar o Frete."
DA_CARGA = ("tipo_carga", "produto", "ncm", "peso_kg")
# Lei 11.442/2007, art. 13, § 4º, II: "deverá ser firmado pelo contratante do serviço, por viagem, em nome do TAC subcontratado".
AVISOS = (
	"Você paga o TAC no prazo combinado com ele, mesmo que o Embarcador ainda não tenha pago você.",
	"O CIOT e o Vale-Pedágio do TAC são seus, e o que você já gerou para este Frete é cancelado quando ele fechar.",
	"O seguro da carga (RCTR-C e RC-DC) é o seu. O RC-V desta viagem também: contrate em nome do TAC. Lei 11.442, art. 13, § 4º.",
	"Você responde pela carga perante o Embarcador como se levasse. Lei 11.442, art. 8º.",
)
SEM_SEGURO = "Informe primeiro o seguro da carga (RCTR-C e RC-DC), na tela Empresa. No repasse ao TAC ele é seu. Lei 11.442, art. 13, § 4º."
JA_TEM_QUEM_DIRIGE = "Este Frete já tem motorista, ou o caminhão já saiu. O repasse é só para a Viagem que ainda está A atribuir."
DO_CONTRATO = "Este Frete é de um contrato por período: quem leva é o caminhão reservado. Para levar com outro, peça a troca em Contratos por período."
LEVE_VOCE = "Neste caso a carga parada na estrada segue num caminhão da Transportadora, e não vai a outro TAC."
JA_REPASSADO = "Este Frete já está repassado. Acompanhe em Minhas Cargas."


# --- a Transportadora ---


@frappe.whitelist(methods=["POST"])
def abrir(frete: str):
	"""O que a tela mostra antes de publicar: a Carga, os eixos, o piso do repasse e o que a Transportadora assume."""
	eu = cargas._publicador()
	f, doc = _do_pai(frete, eu)
	return {
		"frete": f.name, "rota": contratacao._rota(doc), "impedimento": _impedimento(f, eu), "avisos": [_(a) for a in AVISOS],
		**{k: doc.get(k) for k in (*DA_CARGA, "eixos", "veiculo_exigido", "coleta_inicio", "coleta_fim", "distancia_km")},
		"carga": _aberta(f.name), **(_a_que_parou(f, doc) if repassado.parou_na_estrada(f.name) else {"na_estrada": False}),
	}  # fmt: skip


def _a_que_parou(f, doc):
	"""O que vai no repasse da carga parada na estrada (#110), e o que o caminhão anterior já entregou, que fica neste Frete."""
	falta = _o_que_falta(f, doc)
	vao, saiu_em = {x.entrega.name for x in falta}, {p.parada: p.saiu_em for p in frappe.get_doc(repassado.VIAGEM, {"frete": f.name}).paradas}
	return {
		"na_estrada": True, "peso_kg": sum(x.peso_kg for x in falta), "entregas": [p.as_dict(no_nulls=True) for p in doc.paradas if p.name in vao],
		"feitas": [{"municipio": p.municipio, "uf": p.uf, "entregue_em": saiu_em[p.name]} for p in doc.paradas if p.tipo == "Entrega" and p.name not in vao],
	}  # fmt: skip


def _o_que_falta(f, doc):
	"""As linhas da divisão com a entrega por fazer: o que o caminhão que parou deixou na estrada."""
	feitas = {p.parada for p in frappe.get_doc(repassado.VIAGEM, {"frete": f.name}).paradas if p.saiu_em}
	return sorted((x for x in divisao.do_frete(f, doc) if x.entrega.name not in feitas), key=lambda x: x.entrega.ordem)


def _nao_vai_ao_tac(f, doc):
	"""Por que a carga parada na estrada com várias entregas (#110) não vai a outro TAC, ou None. Nestes casos ela segue num
	caminhão da Transportadora."""
	falta = _o_que_falta(f, doc)
	carregou = {doc.paradas[0].name, *(p.parada for p in frappe.get_doc(repassado.VIAGEM, {"frete": f.name}).paradas if p.saiu_em)}  # a primeira coleta foi feita, e espera quem vier
	# shortcut: o repasse da estrada tem uma coleta só, a de onde o caminhão parou; mudar se ele puder ainda passar na coleta que falta.
	if any(x.coleta.name not in carregou for x in falta):
		return _("Ainda há coleta por fazer neste Frete.")
	# shortcut: um CT-e do TAC se liga a um CT-e da Transportadora, no Emissor; mudar quando a entrega da Nota aceitar mais de um CT-e anterior.
	if len({x.entrega.name for x in falta}) < len(falta):
		return _("Uma das entregas que faltam recebe carga de mais de uma coleta.")
	# shortcut: a Nota do TAC se liga a uma Nota da Transportadora, com uma averbação; mudar quando se ligar a mais de uma.
	if len({x.coleta.uf for x in falta}) > 1:
		return _("As entregas que faltam vieram de coletas de mais de um estado.")
	# shortcut: a NFS-e de dentro da cidade não se liga ao CT-e do outro lado; mudar quando houver par para ela.
	if any(divisao.mesma_cidade(x.coleta, x.entrega) for x in falta):
		return _("Uma das entregas que faltam é na mesma cidade da coleta.")
	return None


@frappe.whitelist(methods=["POST"])
def publicar(
	frete: str, valor: Num, forma_de_pagamento: str, prazo_dias_uteis: Num, modalidade: str = "Candidatura", adiantamento: Num | None = None,
	eixos: Num | None = None, veiculo_exigido: str | None = None, estadia_tonelada_hora: Num | None = None, mdfe_de_quem_leva: Num = 0,
	paradas: list | str | None = None,
):  # fmt: skip
	"""Publica o repasse, com o valor do TAC. O piso é o dele: o valor que a Transportadora recebe não entra na conta. `paradas`:
	só quando o caminhão anterior parou na estrada (#110), a coleta de onde a carga está e a janela nova de cada entrega que falta. A
	que ele já fez fica no Frete da Transportadora, com o canhoto e o CT-e dela."""
	eu = cargas._publicador()
	moderacao.exigir_quem_age(eu.empresa)
	f, da_dona = _do_pai(frete, eu)
	if motivo := _impedimento(f, eu):
		frappe.throw(motivo)
	if modalidade == "Aceite imediato":
		cargas._exigir_preenchidos(prazo_dias_uteis, adiantamento)
	na_estrada = repassado.parou_na_estrada(f.name)
	if na_estrada and not paradas:
		frappe.throw(_("A carga está onde o caminhão parou. Informe o lugar e a janela da coleta."))
	paradas = cargas._paradas(paradas if na_estrada else [p.as_dict() for p in da_dona.paradas])
	falta = _o_que_falta(f, da_dona) if na_estrada and da_dona.divisao else []
	entregas = [x.entrega for x in falta] or da_dona.paradas[-1:]
	if [p["cep"] for p in paradas[1 if falta else -1:]] != [so_digitos(p.cep) for p in entregas]:
		frappe.throw(_("O repasse leva a carga à mesma entrega. Confira o CEP da entrega.") if len(entregas) == 1 else _("O repasse leva a carga às mesmas entregas que faltam, na mesma ordem. Confira o CEP de cada uma."))
	if falta and any(divisao.mesma_cidade(paradas[0], p) for p in paradas[1:]):
		# shortcut: o TAC emitiria NFS-e, que não se liga ao CT-e da Transportadora; mudar quando houver par para ela.
		frappe.throw(_("O caminhão parou na cidade de uma entrega que falta. {0}").format(_(LEVE_VOCE)))
	tipo_carga, eixos = cargas._tipo_e_eixos(da_dona.tipo_carga, cint(eixos) or da_dona.eixos)
	campos = cargas._campos(
		veiculo_exigido=veiculo_exigido or da_dona.veiculo_exigido, valor=valor, quem_paga="Outro", forma_de_pagamento=forma_de_pagamento,
		prazo_dias_uteis=prazo_dias_uteis, modalidade=modalidade, adiantamento=adiantamento, estadia_tonelada_hora=estadia_tonelada_hora,
		seguro_proprio=1, seguro_apolice=apolice.da("empresa", eu.empresa).apolice, **{k: da_dona.get(k) for k in DA_CARGA if k != "tipo_carga"},
	)  # fmt: skip
	if falta:  # a coleta 1 é onde o caminhão parou, e cada Parada guarda a ordem dela no Frete da Transportadora
		campos["peso_kg"] = sum(x.peso_kg for x in falta)
		pesos = [{"coleta": 1, "entrega": i, "peso_kg": x.peso_kg} for i, x in enumerate(falta, 2)]
		for p, no_pai in zip(paradas, [1, *(x.ordem for x in entregas)]):
			p["ordem_no_pai"] = no_pai
	else:
		pesos = [{"coleta": x.coleta, "entrega": x.entrega, "peso_kg": x.peso_kg} for x in da_dona.divisao]
	linhas = divisao.montar(paradas, pesos, eixos)
	# A última entrega e o lugar a que o caminhão volta são os da Carga da Transportadora: a volta do TAC é a mesma.
	volta = {k: da_dona.get(k) for k in volta_vazia.CAMPOS}
	calculo = cargas._piso_da_rota(paradas, tipo_carga, eixos, volta)
	cargas._exigir_o_piso(campos["valor"], calculo["piso"], calculo["conta"])
	doc = frappe.get_doc({
		"doctype": cargas.DOCTYPE, "empresa": eu.empresa, "situacao": "Publicada", "publicada_em": now_datetime(),
		"publicado_por": frappe.db.get_value("Pessoa", {"usuario": frappe.session.user}), "tipo_carga": tipo_carga, "eixos": eixos,
		# O CEP inteiro diria a rua. O lugar da estrada em que o caminhão parou não é de ninguém.
		"paradas": [p if na_estrada and p["tipo"] == "Coleta" else {**p, "endereco": _(ENDERECO), "cep": f"{p['cep'][:5]}000"} for p in paradas],
		"distancia_km": calculo["distancia_km"], "distancia_fonte": calculo["distancia_fonte"], "piso": calculo["piso"],
		"piso_da_volta": calculo["piso_da_volta"], "tabela_do_piso": calculo["tabela"], **volta, "frete_pai": f.name, "carga_pai": f.carga, "mdfe_de_quem_leva": cint(mdfe_de_quem_leva), **campos,
		"divisao": divisao.dividir(campos["valor"], linhas),
	})  # fmt: skip
	contratacao._travado(_publicar, doc, f.name, f.carga)
	return cargas._visao(doc, eu)


def _publicar(doc, frete, carga_pai):
	contratacao.travar_com_o_filho(carga_pai)
	_exigir_livre(frete)
	doc.set("__islocal", 1)  # a transação repetida insere de novo
	doc.name = None
	cargas._gravar(doc)
	auditoria.registrar("Frete repassado no Mural", {"valor": doc.valor, "piso": doc.piso}, documento=doc)


@frappe.whitelist(methods=["POST"])
def retirar(frete: str):
	"""A Transportadora desiste do repasse que ninguém fechou ainda. A Viagem continua dela, "A atribuir"."""
	eu = cargas._publicador()
	f, _doc = _do_pai(frete, eu)
	contratacao._travado(_retirar, f.name, f.carga)
	return abrir(frete)


def _retirar(frete, carga_pai):
	contratacao.travar_com_o_filho(carga_pai)
	if repassado.filho_de(frete):
		frappe.throw(_("Um TAC já fechou este repasse. Para desfazer, cancele o Frete dele."))
	encerrar_o_anuncio(frete)


def encerrar_o_anuncio(frete):
	"""O repasse aberto sai do Mural, com os convites e as Candidaturas. Quem chama travou as duas Cargas."""
	nome = _aberta(frete)
	if not nome:
		return
	doc = frappe.get_doc(cargas.DOCTYPE, nome)
	doc.update({"situacao": "Cancelada", "motivo_da_pausa": None})
	cargas._gravar(doc)
	soltar_quem_espera(nome)
	auditoria.registrar("Repasse retirado do Mural", documento=doc)


def soltar_quem_espera(nome):
	"""A Carga saiu do Mural: os convites sem resposta e as Candidaturas abertas caem. Devolve o que caiu."""
	caem = []
	for convite in frappe.db.get_values(contratacao.DOCTYPE, {"carga": nome, "situacao": "Convidado"}, "name", pluck=True):
		caem.append(contratacao._encerrar_convite(convite, nome))
	for candidatura in frappe.db.get_values(contratacao.CANDIDATURA, {"carga": nome, "situacao": "Enviada"}, "name", pluck=True):
		x = frappe.get_doc(contratacao.CANDIDATURA, candidatura)
		x.situacao = "Recusada"
		contratacao._gravar(x)
		caem.append(x)
	return [x for x in caem if x]


# --- ao fechar (contratacao) ---


def ao_contratar(doc):
	"""Um TAC fecha o repasse, com as duas Cargas travadas: confere o pai de novo, solta o CIOT que ele tinha e põe na Carga
	o endereço, que agora o TAC precisa saber."""
	from rota.frete import ciot  # ciot importa contratacao

	f = frappe.get_doc(repassado.FRETE, doc.frete_pai)
	if f.situacao != "Contratado" or _viagem(f.name) != repassado.A_ATRIBUIR:
		frappe.throw(_(contratacao.INDISPONIVEL))
	tinha = ciot._atual(f)
	ciot.a_encerrar(f, "A cancelar", _("Frete repassado a um TAC"))
	contratacao._gravar(f)
	da_dona = {p.ordem: p for p in frappe.get_doc(cargas.DOCTYPE, doc.carga_pai).paradas}
	for p in doc.paradas:
		if p.endereco != _(ENDERECO):  # a coleta de onde o caminhão parou (#110)
			continue
		no_pai = da_dona[p.ordem_no_pai or p.ordem]
		p.update({"endereco": no_pai.endereco, "cep": no_pai.cep})
	return frappe._dict(frete=f.name, ciot=tinha and not tinha.referencia and tinha.numero)


def avisar_quem_leva(filho):
	"""O Embarcador sabe quem leva a Carga dele, e a Transportadora, o que fazer com o CIOT que já tinha. Nenhum aviso leva
	valor nem CIOT do outro lado."""
	from rota.frete import ciot

	pai = filho.flags.pai
	f = frappe.get_doc(repassado.FRETE, pai.frete)
	doc = frappe.get_doc(cargas.DOCTYPE, f.carga)
	rota, quem = contratacao._rota(doc), contratado.nome(filho)
	texto = _("A Transportadora passou o Frete de {0} para {1}. Você acompanha a Viagem no app como antes.")
	contratacao._avisar(
		contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "viagem", f"quem-leva:{filho.name}", _("Quem vai levar a sua Carga"),
		texto.format(rota, _("{0}, caminhão {1}").format(quem, formatos.placas(filho.placas))), texto.format(rota, _("um TAC. O nome e o caminhão estão no app")), tela=f"frete/viagem?f={f.name}",
	)  # fmt: skip
	if pai.ciot:
		contratacao._avisar(
			contratado.pessoas_que_emitem(f), "documento", f"ciot-do-repassado:{pai.ciot}", _("Cancele o CIOT"),
			_("O Frete de {0} foi repassado a um TAC, e o CIOT da viagem é o dele.").format(rota) + " " + _(ciot.DO_CANCELADO["A cancelar"]).format(pai.ciot), tela="frete/fretes",
		)  # fmt: skip


# --- as duas Notas (nota) ---


TRANSPORTADORA, TAC, QUEM_PAROU = "Transportadora", "TAC", "quem parou na estrada"
CTE, MDFE, AVERBACAO, ENCERRAR = "CT-e", "MDF-e", "averbação", "o encerramento do MDF-e do caminhão que parou"
SUA_VEZ, ESPERA_ELA, ESPERA_ELE = "Sua vez", "Aguardando a Transportadora", "Aguardando quem leva"
FALTA_ENCERRAR = "Falta encerrar o MDF-e do caminhão que parou na estrada. O trajeto só começa com o MDF-e novo autorizado, e o app avisa quando ele sair."
ENCERRE_O_SEU = "O MDF-e do caminhão que parou ainda está aberto. Abra a Nota, toque em Encerrar e encerre no município onde ele parou. Depois emita o MDF-e novo, só com o que falta entregar."
ENCERRE_O_QUE_PAROU = "O MDF-e do Frete que parou na estrada ainda está aberto, e a SEFAZ recusa outro com a mesma placa (rejeição 611). Abra a Nota daquele Frete, toque em Encerrar e encerre no município onde o caminhão parou."


ESPERE_ENCERRAR = "Espere {0} encerrar o MDF-e da viagem que parou na estrada. Os documentos novos só saem depois, e o app avisa."
# As mesmas duas situações na lista do que falta na Nota.
FALTA_O_SEU = "encerrar a viagem que parou na estrada: abra a Nota dela, toque em Encerrar e escolha o município onde o caminhão parou"
FALTA_O_DE_OUTRO = "{0} encerrar a viagem que parou na estrada: espere, o app avisa quando você puder emitir"


def subcontratado(f, documento, na_cidade):
	"""O que a Nota do TAC tem a mais: o serviço é subcontratado, o seguro da carga é da Transportadora (`documento`) e o
	MDF-e é o dela, a não ser que ela tenha deixado com ele. A chave do CT-e dela chega depois, por `ligar`."""
	if not f.frete_pai or na_cidade:
		return {}
	return {
		"subcontratacao": 1, "mdfe_transportadora": "Não, eu gerencio a viagem" if f.mdfe_de_quem_leva else "Sim",
		"seguro_responsavel": "2", "seguro_documento": documento, "averbacao": None,
		**{c: v for c, v in (apolice.da("empresa", f.contratante) or {}).items() if c in apolice.CAMPOS},
	}  # fmt: skip


def ligar(frete):
	"""Leva de uma Nota à outra o que a próxima precisa, e avisa de quem é a vez: o CT-e da Transportadora, o CT-e do TAC e o
	MDF-e. Só passam as chaves e o seguro, nunca o arquivo nem o valor. Repetir não muda nada."""
	pai = repassado.pai_de(frete)
	# Quem parou na estrada (#110) encerrou o MDF-e dele: a vez é de quem assumiu.
	filho = frete if pai and not repassado.terminou_no_caminho(frete) else repassado.filho_de(pai or frete)
	if not filho:
		return
	passo = contratacao._travado(_ligar, filho, frappe.db.get_value(repassado.FRETE, filho, "carga"))
	if passo:
		_avisar_a_vez(filho, *passo)


def _ligar(filho, carga):
	contratacao._travar(carga)
	f = frappe.get_doc(repassado.FRETE, filho)
	vf, vp = (frappe.get_doc(repassado.VIAGEM, {"frete": x}) for x in (filho, f.frete_pai))
	if f.situacao == "Cancelado" or repassado.terminou_no_caminho(filho):
		return None
	passos = [_ligar_as_duas(f, vf, vp, dele, dela) for dele, dela in _pares(vf, vp) if dele and dela]
	return next((p for p in passos if p), None)


def _pares(vf, vp):
	"""[(a Nota de quem leva, a da Transportadora)] de cada parte da carga (#115). Dentro da cidade não há o que ligar."""
	pares = [[por_referencia.ler(r) if r else None for r in refs] for refs in _referencias_em_par(vf, vp)]
	f = frappe.db.get_value(repassado.FRETE, vf.frete, ["name", "frete_pai", "placas", "caminhoneiro", "transportadora", "contratado_em", "mdfe_de_quem_leva"], as_dict=True)
	for _dele, dela in pares:
		if dela:
			dela["encerra"] = _quem_encerra(f, dela)
	return [(dele, dela) for dele, dela in pares if (dele or dela) and not (dele or dela)["na_cidade"]]


def _quem_encerra(f, dela):
	"""De quem é o MDF-e do caminhão que parou na estrada (#110), se está aberto e segura o de quem assumiu; None se não segura.
	O dela segura sempre que o novo também é dela. O outro, só com a mesma placa: a SEFAZ recusaria o segundo (611)."""
	na_placa = _pararam_com_a_placa(f)
	if dela["mdfe_aberto"] and _foi_antes(f.contratado_em, dela):
		dela["mdfes"] = []  # não serve a quem assumiu
		if na_placa or not f.mdfe_de_quem_leva:
			return TRANSPORTADORA
	aberto = next((x for x in na_placa if _ainda_aberto(x)), None)
	return aberto and (TAC if _o_mesmo(aberto, f) else QUEM_PAROU)


def _foi_antes(quando, nota):
	"""O MDF-e que vale nesta Nota é de antes de `quando`, a hora em que outro caminhão entrou ou este parou. As duas horas são do relógio do app: `autorizado_em` é a da SEFAZ,
	sem fração de segundo."""
	return bool(frappe.db.exists("Documento da Nota", {"parent": nota["nota"], "tipo": "MDF-e", "situacao": "Autorizado", "creation": ["<", quando]}))


def onde_encerrou(f, parou):
	"""(o MDF-e da Transportadora com que o TAC de `f` rodou ainda está aberto?, o município em que ela o encerrou, se não é o de uma
	entrega). O TAC sem localização só tem esse lugar para a conta do trecho, e o MDF-e não é da Nota dele. `parou`: a hora em que ele parou."""
	if not f.frete_pai or f.mdfe_de_quem_leva:
		return False, None
	vp = frappe.get_doc(repassado.VIAGEM, {"frete": f.frete_pai})
	notas = divisao.lidas(vp)
	if any(nota["mdfe_aberto"] and _foi_antes(parou, nota) for nota in notas):
		return True, None
	destinos = {str(p.cod_mun) for p in frappe.get_doc(cargas.DOCTYPE, vp.carga).paradas if p.tipo == "Entrega"}
	return False, next((nota["encerrado_em"] for nota in reversed(notas) if nota["encerrado_em"] and nota["encerrado_em"] not in destinos), None)


def _pararam_com_a_placa(f):
	"""Os outros Fretes do mesmo repasse que terminaram na estrada com o mesmo caminhão: vale a placa, não o cadastro."""
	outros = frappe.db.get_values(repassado.FRETE, {"frete_pai": f.frete_pai, "name": ["!=", f.name], "contratado_em": ["is", "set"]}, ["name", "placas", "caminhoneiro", "transportadora"], as_dict=True, order_by="contratado_em desc")
	return [x for x in outros if _placa(x) == _placa(f) and repassado.terminou_no_caminho(x.name)]


def _placa(f):
	return (f.placas or "").split(",")[0]


def _ainda_aberto(f):
	return any(nota["mdfe_aberto"] for nota in divisao.lidas(frappe.get_doc(repassado.VIAGEM, {"frete": f.name})))


def _o_mesmo(a, b):
	return (a.caminhoneiro, a.transportadora) == (b.caminhoneiro, b.transportadora)


def do_que_saiu(v, nota):
	"""True na Nota da Transportadora que ainda está com o caminhão do TAC que saiu, e o MDF-e dele aberto, quando ela mesma leva."""
	return bool(nota["ligada"] and nota["mdfe_aberto"]) and not repassado.pai_de(v.frete) and not repassado.filho_de(v.frete)


def falta_encerrar(v):
	"""O que dizer a quem quer sair com o MDF-e do caminhão que parou ainda aberto; None nos outros casos."""
	return _(FALTA_ENCERRAR) if vez(v).get("falta") == ENCERRAR else None


def _referencias_em_par(vf, vp):
	from rota.frete import nota as notas

	dele, dela = divisao.referencias(vf), divisao.referencias(vp)
	no_pai = repassado.ordens_no_pai(frappe.get_doc(cargas.DOCTYPE, vf.carga))
	if not no_pai:
		return zip_longest(dele, dela)
	# O que falta da carga que parou (#110) cabe numa Nota de cada lado (`_nao_vai_ao_tac`): a dela é a que tem estas entregas.
	partes = notas.partes(frappe.get_doc(repassado.FRETE, vp.frete), frappe.get_doc(cargas.DOCTYPE, vp.carga))
	parte = next(i for i, linhas in enumerate(partes) if any(x.entrega.ordem in no_pai.values() for x in linhas))
	return [(dele[0], dela[parte] if parte < len(dela) else None)]


def _grupos_em_par(vf, vp, dele, dela):
	"""{grupo do CT-e dele: o do dela}. A numeração é a mesma nos dois, menos na carga que parou na estrada (#110): lá o par é a entrega."""
	no_pai = repassado.ordens_no_pai(frappe.get_doc(cargas.DOCTYPE, vf.carga))
	if not no_pai:
		return {grupo: grupo for grupo in dela["ctes"]}
	from rota.frete import nota as notas

	dela_por_ordem = {x.entrega.ordem: g for linhas, n in notas._notas(vp) if n["nota"] == dela["nota"] for g, x in zip(divisao.grupos(vp, n), linhas)}
	return {g: dela_por_ordem[no_pai[x.entrega.ordem]] for linhas, n in notas._notas(vf) for g, x in zip(divisao.grupos(vf, n), linhas)}


def _ligar_as_duas(f, vf, vp, dele, dela):
	from rota.frete import nota as notas

	# A Nota dela é de antes: tem o caminhão de quem saiu, ou o mesmo caminhão num Frete novo, com o MDF-e que ele rodou já encerrado (#110).
	rodou = not vf.trajeto_em and not dela["mdfe_aberto"] and (dela["situacao"] == "Encerrada" or (dela["situacao"] == "Autorizada" and not f.mdfe_de_quem_leva))
	if (dela["veiculo"] != f.veiculo or rodou) and not vf.troca:
		_com_quem_leva_agora(vp, dela, mdfe_liberado=0, **notas.quem_leva(frappe.get_doc(repassado.FRETE, f.frete_pai), vp))
	if not _saiu_o_cte(dele):  # depois do CT-e dele, a chave do dela não muda mais
		novas = {grupo: dela["ctes"][no_dela] for grupo, no_dela in _grupos_em_par(vf, vp, dele, dela).items() if no_dela in dela["ctes"] and grupo not in dele["ctes"]}
		por_referencia.informar(dele["referencia"], **({"ctes": novas} if dele["entregas"] else {"cte_transportadora": novas.get("")}))
	elif f.mdfe_de_quem_leva:
		if not _mdfes(dele) and not dela["encerra"]:  # sem a averbação, o MDF-e dele espera
			por_referencia.informar(dele["referencia"], **dela["seguro"])
	else:
		por_referencia.informar(dele["referencia"], mdfes=_mdfes(dela))
	por_referencia.informar(dela["referencia"], mdfe_liberado=int(_saiu_o_cte(dele) and not dela["encerra"]))
	passo = _passo(dela, dele, f.mdfe_de_quem_leva)
	return passo and (*passo, f":{dela['referencia']}:{dela['entregas']}" if dela["entregas"] else "")


def levar_ela_mesma(v):
	"""O TAC saiu depois de a Nota dela existir, e ela carregou com o caminhão dela: a mesma Nota passa a ser só dela."""
	if any(nota["ligada"] for nota in divisao.lidas(v)) and not repassado.filho_de(v.frete):
		contratacao._travado(_levar_ela_mesma, v.name, v.carga)


def _levar_ela_mesma(viagem, carga):
	from rota.frete import nota as notas

	contratacao._travar(carga)
	v = frappe.get_doc(repassado.VIAGEM, viagem)
	f = frappe.get_doc(repassado.FRETE, v.frete)
	for nota in divisao.lidas(v):
		if nota["ligada"]:
			_com_quem_leva_agora(v, nota, mdfe_liberado=0, **notas._condutor(f), **notas.quem_leva(f, v))


def _com_quem_leva_agora(v, nota, **campos):
	"""O caminhão que assumiu entra na Nota da Transportadora, a da Viagem `v`. Se o MDF-e do anterior já rodou (#110), só depois de
	encerrado, e sai outro com os mesmos CT-e, menos os já entregues; enquanto está aberto, nada muda, e o encerramento chama de novo."""
	from rota.frete import nota as notas

	entregues = notas.ja_entregues(v, nota)
	if (nota["mdfe_aberto"] and nota["situacao"] == "Autorizada") or (entregues and len(entregues) == len(nota["ctes"])):  # ou nada desta Nota segue viagem
		return
	# O MDF-e de antes era do TAC que saiu (`mdfe_de_quem_leva`), e agora é dela: sai o primeiro dela, sem o que ele entregou.
	agora_e_dela = not campos["mdfe_de_quem_leva"] and not nota["mdfe_aberto"] and (nota["situacao"] == "Autorizada" or (entregues and nota["situacao"] == "Só CT-e autorizado"))
	if not _mdfes(nota) and not agora_e_dela:
		por_referencia.informar(nota["referencia"], **campos)
	elif nota["situacao"] == "Encerrada" or agora_e_dela:
		por_referencia.refazer_mdfe(nota["referencia"], entregues=entregues, **campos)


def _saiu_o_cte(nota):
	"""Os CT-e de todas as entregas saíram."""
	return bool(nota and nota["ctes"]) and len(nota["ctes"]) >= nota["entregas"]


def _mdfes(nota):
	"""As chaves dos MDF-e que valem agora, um por estado de descarga."""
	if not nota or nota["situacao"] in ("Só CT-e autorizado", "Emitindo", *(EDITAVEL if nota["entregas"] else ())):
		return []  # o que há é o encerrado, ou o de antes de outra coleta (#115), e o do caminhão que assumiu ainda não saiu (#110)
	return nota["mdfes"]


def _passo(dela, dele, mdfe_de_quem_leva):
	"""(de quem é a vez, o que falta emitir), ou None com tudo autorizado."""
	if not _saiu_o_cte(dela):
		return TRANSPORTADORA, CTE
	if _saiu_o_cte(dele) and _mdfes(dele if mdfe_de_quem_leva else dela):
		return None
	if dela["encerra"]:  # antes do CT-e de quem assumiu: sem o MDF-e, ele ficaria com o CT-e e sem poder sair
		return dela["encerra"], ENCERRAR
	if not _saiu_o_cte(dele):
		return TAC, CTE
	if not mdfe_de_quem_leva:
		return TRANSPORTADORA, MDFE
	return (TAC, MDFE) if dela["seguro"]["averbacao"] else (TRANSPORTADORA, AVERBACAO)


def vez(v):
	"""{"vez", "falta"} na Nota de cada um dos dois, enquanto falta documento no repasse, e o motivo quando falta encerrar o antigo (#110)."""
	outra = repassado.outra_viagem(v)
	if not outra:
		return _na_vez(True, ENCERRAR) if any(do_que_saiu(v, nota) for nota in divisao.lidas(v)) else {}
	do_tac = bool(repassado.pai_de(v.frete))
	pares = _pares(*((v, outra) if do_tac else (outra, v)))
	if not pares:
		return {}
	f = frappe.get_doc(repassado.FRETE, v.frete if do_tac else outra.frete)
	passo = next((p for dele, dela in pares if (p := _passo(dela, dele, f.mdfe_de_quem_leva))), None)
	if not passo:
		return {"vez": None, "falta": None}
	minha = passo[0] == (TAC if do_tac else TRANSPORTADORA)
	if passo[1] == ENCERRAR:
		return _na_vez(minha, ENCERRAR, passo[0], None if minha else _nome_de_quem_encerra(f, passo[0], do_tac))
	return {"vez": SUA_VEZ if minha else ESPERA_ELA if do_tac else ESPERA_ELE, "falta": passo[1]}


def mdfe_que_segura(referencia):
	"""Hook `rota_mdfe_que_segura` do Emissor: a mesma resposta de `vez`, na lista do que falta na Nota (#110)."""
	for nome in divisao.viagens_da(referencia):
		passo = vez(frappe.get_doc(repassado.VIAGEM, nome))
		if passo.get("falta") == ENCERRAR:
			return [_(FALTA_O_DE_OUTRO).format(passo["de_quem"]) if passo["de_quem"] else _(FALTA_O_SEU)]
	return []


def _nome_de_quem_encerra(f, quem, do_tac):
	"""O TAC sabe o nome da Transportadora, e ela, o de quem contratou. Um TAC não fica sabendo o nome do outro."""
	if quem == TRANSPORTADORA:
		return frappe.db.get_value("Empresa", f.contratante, "razao_social")
	if do_tac:
		return _("quem levava esta carga antes, com este mesmo caminhão,")
	return frappe.db.get_value("Caminhoneiro", next(x.caminhoneiro for x in _pararam_com_a_placa(f) if _ainda_aberto(x)), "nome")


def _na_vez(minha, falta, quem=TRANSPORTADORA, de_quem=None):
	espera = ESPERA_ELA if quem == TRANSPORTADORA else f"Aguardando {QUEM_PAROU}"
	motivo = _(ENCERRE_O_SEU if quem == TRANSPORTADORA else ENCERRE_O_QUE_PAROU) if minha else _(ESPERE_ENCERRAR).format(de_quem)
	return {"vez": SUA_VEZ if minha else espera, "falta": falta, "motivo": motivo, "de_quem": de_quem}


def _avisar_a_vez(filho, quem, falta, da_etapa=""):
	if (quem, falta) == (TRANSPORTADORA, CTE):  # é o primeiro, e ela já soube que a Nota está pronta
		return
	f = frappe.get_doc(repassado.FRETE, filho)
	encerre = _("O caminhão do Frete de {0} parou na estrada, e o MDF-e dele ainda está aberto. Abra a Nota, toque em Encerrar e encerre no município onde ele parou. Só depois saem os documentos novos.")
	textos = {
		**{(x, ENCERRAR): encerre for x in (TRANSPORTADORA, TAC, QUEM_PAROU)},
		(TAC, CTE): _("O CT-e da Transportadora do Frete de {0} saiu, e a chave dele já está na sua Nota. Confira e toque em Emitir."),
		(TAC, MDFE): _("A averbação do seguro da Transportadora do Frete de {0} já está na sua Nota. Toque em Emitir para sair o MDF-e."),
		(TRANSPORTADORA, MDFE): _("O CT-e de quem leva o Frete de {0} saiu. Falta o MDF-e, que é seu. Confira a averbação do seguro e toque em Emitir."),
		(TRANSPORTADORA, AVERBACAO): _("O CT-e de quem leva o Frete de {0} saiu, e o MDF-e é dele. Falta o número da averbação do seu seguro. Informe na sua Nota."),
	}  # fmt: skip
	if quem == TRANSPORTADORA:
		f = frappe.get_doc(repassado.FRETE, f.frete_pai)
	elif falta == ENCERRAR:  # a Nota a encerrar é a do Frete que parou
		f = frappe.get_doc(repassado.FRETE, next(x.name for x in _pararam_com_a_placa(f) if _ainda_aberto(x)))
	rota = contratacao._rota(frappe.get_doc(cargas.DOCTYPE, f.carga))
	contratacao._avisar(contratado.pessoas_que_emitem(f), "documento", f"sua-vez:{filho}:{quem}:{falta}{da_etapa}", _("É a sua vez na Nota"), textos[quem, falta].format(rota), tela=f"frete/viagem?f={f.name}")


# --- o que cada um vê ---


def visao(f, eu):
	"""O repasse no Frete, conforme quem olha. O Embarcador só vê quem leva; o TAC, só que a Transportadora o contratou."""
	if f.contratante == eu.empresa and not pai_visivel(f):
		return _quem_leva(f)
	if f.transportadora and f.transportadora == eu.empresa:
		filho = repassado.filho_de(f.name)
		return {**(_quem_leva(f) or {}), "filho": filho, "carga": _aberta(f.name), "pode": not filho and not _impedimento(f, eu)}
	pai = pai_visivel(f)
	return {"da_transportadora": True, "pai": pai if f.contratante == eu.empresa else None} if pai else None


def pai_visivel(f):
	return frappe.db.get_value(repassado.FRETE, f.name, "frete_pai")


def _quem_leva(f):
	filho = repassado.filho_de(f.name)
	if not filho:
		return None
	ff = frappe.get_doc(repassado.FRETE, filho)
	return {"quem_leva": contratado.nome(ff), "placas": ff.placas}


def condicoes(doc):
	"""O que o TAC precisa saber antes de aceitar um repasse."""
	return {"mdfe_de_quem_leva": bool(doc.mdfe_de_quem_leva)} if doc.carga_pai else None


# --- por dentro ---


def _do_pai(frete, eu):
	f = papel.achar(repassado.FRETE, frete)
	if not f or not f.transportadora or f.transportadora != eu.empresa:
		frappe.throw(_("Só a Transportadora contratada repassa este Frete."), frappe.PermissionError)
	if not f.carga:
		frappe.throw(_("O Frete externo não se repassa pelo app."))
	return f, frappe.get_doc(cargas.DOCTYPE, f.carga)


def _aberta(frete):
	"""A Carga do repasse ainda no Mural, ou à espera de um convite."""
	return frappe.db.get_value(cargas.DOCTYPE, {"frete_pai": frete, "situacao": ["in", cargas.ABERTAS]})


def _viagem(frete):
	return frappe.db.get_value(repassado.VIAGEM, {"frete": frete}, "situacao")


def _impedimento(f, eu):
	if _aberta(f.name) or repassado.filho_de(f.name):
		return _(JA_REPASSADO)
	if f.situacao != "Contratado" or _viagem(f.name) != repassado.A_ATRIBUIR:
		return _(JA_TEM_QUEM_DIRIGE)
	if periodo.ativo(f.contrato):
		return _(DO_CONTRATO)
	if f.divisao and repassado.parou_na_estrada(f.name) and (motivo := _nao_vai_ao_tac(f, frappe.get_doc(cargas.DOCTYPE, f.carga))):
		return f"{motivo} {_(LEVE_VOCE)}"
	return None if apolice.da("empresa", eu.empresa) else _(SEM_SEGURO)


def _exigir_livre(frete):
	if _aberta(frete) or repassado.filho_de(frete):
		frappe.throw(_(JA_REPASSADO))
	if frappe.db.get_value(repassado.FRETE, frete, "situacao") != "Contratado" or _viagem(frete) != repassado.A_ATRIBUIR:
		frappe.throw(_(JA_TEM_QUEM_DIRIGE))


def exigir_sem_repasse(frete):
	"""Com o repasse no Mural, ou já fechado, a Transportadora não põe motorista, caminhão nem CIOT dela na Viagem."""
	if repassado.filho_de(frete):
		frappe.throw(_("Este Frete foi repassado a um TAC. Quem leva, o caminhão e o CIOT são os dele."))
	if _aberta(frete):
		frappe.throw(_("Este Frete está no Mural para um TAC. Para levar você mesmo, retire antes o repasse."))
