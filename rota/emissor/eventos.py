"""Eventos da Nota depois de emitida (#60): cancelar, encerrar o MDF-e (o botão "Descarreguei"), incluir
condutor, carta de correção, insucesso na entrega (#111) e o cancelamento dele; na NFS-e, só cancelar. São ações públicas da Nota, como emitir: a requisição confere permissão,
aparelho (#63), situação, dados e certificado e põe o evento na fila; o worker monta, assina com o A1,
valida nos XSD oficiais do evento e do detalhe e registra no autorizador do documento (autorizadores.py).

Tipos, descrições, sequências e cStat: MOC Online, CT-e 4.00 (RecepcaoEventoGeral e
RecepcaoEventosEspecificos) e MDF-e 3.00b (RecepcaoEventoGeral, RecepcaoEventoCancelamento e
EventosEspecificos), conferidos em 23/12/2026. O evento da NFS-e e as fontes dele estão em nfse.py.
"""

import base64
import hashlib
import re
from datetime import datetime
from typing import NamedTuple

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate, now_datetime
from lxml import etree

from rota.emissor import acoes, caminho, ciot, dfe, emissao, envio, modelos_de_email, nff, nfse, quem_pode, rejeicoes
from rota.emissor.autorizadores import EVENTO_VINCULADO, SemResposta
from rota.emissor.dfe import UF_IBGE
from rota.emissor.montador import Montador
from rota.emissor.situacao import AUTORIZADO, NA_NFF, SO_CTE, Codigo, Motivo
from rota.emissor.validacao_xml import PASTA_XSD, validar_xml
from rota.nucleo import adaptadores, auditoria, formatos, municipios, whatsapp
from rota.nucleo.documentos import cpf_valido, so_digitos


class Evento(NamedTuple):
	tipo: str  # tpEvento
	descricao: str  # descEvento
	detalhe: str  # leva o prefixo do documento: evCancCTe, evCancMDFe
	depois: str | None = None  # a situação do documento depois do evento


# Os documentos de cada ação, a ordem e os prazos estão em acoes.py. A NFS-e tem tpEvento e leiaute próprios (nfse.py).
ACOES = {
	"Cancelar": Evento("110111", "Cancelamento", "evCanc", "Cancelado"),
	"Encerrar": Evento(acoes.ENCERRAMENTO, "Encerramento", "evEnc", "Encerrado"),
	"Incluir condutor": Evento("110114", "Inclusao Condutor", "evIncCondutor"),
	"Carta de correção": Evento(acoes.CARTA_DE_CORRECAO, "Carta de Correção", "evCCe"),
	acoes.INSUCESSO: Evento(acoes.INSUCESSO_DO_CTE, "Insucesso na Entrega do CT-e", "evIE"),
	acoes.CANCELAR_INSUCESSO: Evento(acoes.CANCELAMENTO_DO_INSUCESSO, "Cancelamento do Insucesso de Entrega do CT-e", "evCancIE"),
}
# 631 (duplicidade): o mesmo evento já chegou num envio que ficou sem resposta.
# shortcut: guarda o XML deste envio; do primeiro, só o protocolo, que vem no texto do motivo.
REGISTRADO = (EVENTO_VINCULADO, "631", nfse.CANCELADA[0])
SEM_RESPOSTA = "O autorizador não respondeu. Tente de novo em alguns minutos."
SEM_RESPOSTA_DA_NFSE = (
	"O Emissor Nacional não respondeu e ainda não dá para saber se a NFS-e foi cancelada. Espere alguns minutos e toque "
	"em Cancelar de novo: o app confere antes de pedir outra vez."
)
MDFE_ABERTO = "Sem o certificado válido, o MDF-e aberto desta Nota não encerra."
# Ajuste SINIEF 09/07, cl. 14ª (CT-e), e Ajuste SINIEF 21/10, cl. 13ª (MDF-e): só cancela "desde que não tenha
# iniciado" a prestação ou o transporte. Depois disso, o MDF-e encerra onde o caminhão está (cl. 14ª do 21/10).
VIAGEM_INICIADA = (
	"Com a viagem começada, a lei não deixa cancelar o CT-e nem o MDF-e, mesmo dentro do prazo (Ajuste SINIEF 09/07, "
	"cláusula décima quarta; Ajuste SINIEF 21/10, cláusula décima terceira). Encerre o MDF-e no município onde o "
	"caminhão parou."
)
LOCAL_INVALIDO = "O código IBGE do município onde o caminhão parou não é da UF informada. Confira os 7 números e a UF."
# Lembrete do MDF-e aberto (#61, história 96): no dia seguinte à emissão e no 3º dia.
DIAS_DO_LEMBRETE = (1, 3)
LEMBRETE = "Lembrete de encerrar o MDF-e enviado"
TEXTO_DO_LEMBRETE = (
	"O MDF-e da viagem de {0} para {1} (placa {2}) ainda está aberto. Se já descarregou, abra a Nota no app "
	"e toque em Descarreguei. Enquanto ele estiver aberto, a SEFAZ pode recusar o próximo MDF-e desta placa.\n"
	"Para não receber este lembrete, desligue em Eu."
)


# --- o que o app chama ---


@frappe.whitelist(methods=["POST"])
def cancelar(nota: str, justificativa: str, viagem_iniciada: int, codigo: str | None = None):
	"""A tela pergunta antes se a viagem já começou (#60): começada, não cancela, encerra. A NFS-e não tem essa trava e
	pede o `codigo` do motivo (nfse.MOTIVOS)."""
	if cint(viagem_iniciada):
		frappe.throw(_(VIAGEM_INICIADA))
	return pedir_assinado(nota, "Cancelar", {"justificativa": justificativa, **({"codigo": codigo} if codigo else {})})


@frappe.whitelist(methods=["POST"])
def encerrar(nota: str, chave: str | None = None, local: dict | None = None):
	"""O "Descarreguei": encerra o MDF-e no último município de descarga dele, com a data de hoje. Na Nota com
	um MDF-e por UF (#57), `chave` escolhe qual; sem ela, todos. Viagem interrompida: `local` ({"uf", "cod_mun"})
	é onde o caminhão parou (#60)."""
	return pedir_assinado(nota, "Encerrar", {k: v for k, v in (("chave", chave), ("local", local)) if v})


@frappe.whitelist(methods=["POST"])
def incluir_condutor(nota: str, nome: str, cpf: str):
	return pedir_assinado(nota, "Incluir condutor", {"nome": nome, "cpf": cpf})


@frappe.whitelist(methods=["POST"])
def corrigir(nota: str, grupo: str, campo: str, valor: str, chave: str | None = None):
	"""Carta de correção do CT-e. A SEFAZ recusa (681) os campos que a CC-e não pode mudar. Com vários CT-e
	(#57), `chave` escolhe qual; sem ela, todos."""
	dados = {"grupo": grupo, "campo": campo, "valor": valor}
	return pedir_assinado(nota, "Carta de correção", {**dados, "chave": chave} if chave else dados)


@frappe.whitelist(methods=["POST"])
def insucesso(
	nota: str, motivo: str, tentativa_em: str | None = None, foto: str | None = None, justificativa: str | None = None,
	chave: str | None = None, nfes: list | str | None = None,
):  # fmt: skip
	"""A entrega não deu certo (#111). `motivo`: 1 recebedor não encontrado, 2 recusa do recebedor, 3 endereço inexistente ou 4 outro,
	com a `justificativa`. `foto` da tentativa, em base64: só o hash dela vai à SEFAZ, e o app não a guarda. Sem a hora, vale agora.
	`nfes`: as que não foram entregues, se não todas as do CT-e."""
	dados = {"motivo": motivo, "tentativa_em": tentativa_em, "foto": foto, "justificativa": justificativa, "chave": chave, "nfes": nfes}
	return pedir_assinado(nota, acoes.INSUCESSO, dados)


@frappe.whitelist(methods=["POST"])
def cancelar_insucesso(nota: str, chave: str | None = None):
	"""O registro foi um erro (evento 110191). O CT-e continua valendo, e a entrega pode ser registrada de novo."""
	return pedir_assinado(nota, acoes.CANCELAR_INSUCESSO, {"chave": chave})


@frappe.whitelist(methods=["GET"])
def mdfe_abertos(veiculo: str | None = None):
	"""Notas com MDF-e ainda aberto: a tela pede para encerrar antes de criar outra.

	O Caminhoneiro vê as dele (um veículo de tração). Na Empresa, só as do `veiculo` escolhido (#61): os
	outros caminhões da frota seguem sem aviso. As permissões da Nota escondem a frota de outro. Com coleta
	faltando (#57), `proxima_coleta` diz a cidade: a tela manda abrir a Nota em vez de encerrar dali.
	"""
	abertas = quem_pode.notas_que_le(
		[
			["veiculo", "=", veiculo] if veiculo else ["caminhoneiro", "is", "set"],
			["Documento da Nota", "tipo", "=", "MDF-e"],
			["Documento da Nota", "situacao", "=", AUTORIZADO],
		],
		fields=["name", "origem_municipio", "destino_municipio", "situacao"],
		order_by="creation asc",
	)
	for a in abertas:
		a.proxima_coleta = emissao.falta_coletar(frappe.get_doc("Nota", a.name))
	return abertas


def lembrar_encerrar():
	"""Todo dia às 8h (#61): MDF-e ainda aberto no dia seguinte à autorização e no 3º dia vira um lembrete ao
	Caminhoneiro, se ele não desligou em Eu. Cada lembrete sai uma vez, mesmo se o job rodar de novo. O MDF-e
	feito na Nota Fiscal Fácil conta do dia em que a chave dele foi lida (#65). Vai pelo canal do login: o
	WhatsApp de quem aceitou, com o canal ligado, e o e-mail de reserva (#76).
	"""
	hoje = getdate()
	abertos = frappe.get_list(  # o scheduler roda como Administrator
		"Nota",
		filters=[
			["caminhoneiro", "is", "set"],
			["Documento da Nota", "tipo", "=", "MDF-e"],
			["Documento da Nota", "situacao", "=", AUTORIZADO],
			["Documento da Nota", "autorizado_em", ">=", add_days(hoje, -max(DIAS_DO_LEMBRETE))],
		],
		fields=[
			"name", "caminhoneiro", "veiculo", "origem_municipio", "destino_municipio", "`tabDocumento da Nota`.autorizado_em",
			"`tabDocumento da Nota`.name as mdfe", "`tabDocumento da Nota`.grupo",
		],
	)  # fmt: skip
	na_nff = frappe.get_list(
		"Nota",
		filters={"caminhoneiro": ["is", "set"], "situacao": ["in", [SO_CTE, NA_NFF]], "mdfe_nff_em": [">=", add_days(hoje, -max(DIAS_DO_LEMBRETE))]},
		fields=["name", "caminhoneiro", "veiculo", "origem_municipio", "destino_municipio", "mdfe_nff_em as autorizado_em", "mdfe_nff_chave"],
	)  # fmt: skip
	for doc in abertos + na_nff:
		dia = (hoje - getdate(doc.autorizado_em)).days
		quem = frappe.db.get_value("Caminhoneiro", doc.caminhoneiro, ["pessoa", "lembrete_mdfe"], as_dict=True)
		if dia not in DIAS_DO_LEMBRETE or not quem.lembrete_mdfe:
			continue
		# Um por MDF-e (a Nota com um MDF-e por UF tem vários, #57): o evento aponta a linha dele; o da NFF, a Nota.
		referencia = ("Documento da Nota", doc.mdfe) if doc.get("mdfe") else ("Nota", doc.name)
		enviados = frappe.db.count("Evento de Auditoria", {
			"acao": LEMBRETE, "referencia_tipo": referencia[0], "referencia_nome": referencia[1],
			"momento": [">=", doc.autorizado_em],
		})  # fmt: skip
		if enviados > DIAS_DO_LEMBRETE.index(dia):  # este já foi (os de um MDF-e cancelado antes não contam)
			continue
		caminhao = formatos.placa(frappe.db.get_value("Veiculo", doc.veiculo, "placa")) if doc.veiculo else ""
		texto = _(nff.LEMBRETE if doc.get("mdfe_nff_chave") else TEXTO_DO_LEMBRETE)
		chave_nff = formatos.chave(doc.get("mdfe_nff_chave"))
		origem, destino = _percurso(doc) if doc.get("grupo") else (doc.origem_municipio, doc.destino_municipio)
		try:
			whatsapp.ou_email(
				quem.pessoa,
				frappe.db.get_value("Pessoa", quem.pessoa, "email"),
				modelos_de_email.ENCERRAR_MDFE,
				{
					"origem": origem, "destino": destino, "placa": caminhao or "-", "nota": doc.name,
					"chave_nff": chave_nff,
				},
				texto.format(origem, destino, caminhao, chave_nff),
				whatsapp.LEMBRETE,
				[origem, destino, caminhao or "-"],
			)
		except frappe.ValidationError:  # um lembrete que não sai não segura o dos outros
			frappe.log_error(f"Lembrete do MDF-e da Nota {doc.name}")
			continue
		auditoria.registrar(LEMBRETE, mudanca={"dia": dia, "nota": doc.name}, documento=frappe.get_doc(*referencia))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # cada e-mail enviado fica registrado, mesmo se o próximo falhar


def _percurso(linha):
	"""De onde a onde vai o MDF-e da UF `grupo`: a primeira coleta e a última descarga dele (#57)."""
	grupos = dict(frappe.get_doc("Nota", linha.name).ufs_de_descarga())[linha.grupo]
	return grupos[0].origem["municipio"], grupos[-1].destino["municipio"]


def pedir_assinado(nota, acao, dados, assinatura_do_aparelho=None):
	doc = frappe.get_doc("Nota", nota)
	aparelho_ = quem_pode.exigir(acao, doc, assinatura_do_aparelho)
	acoes.exigir(doc, acao, dados.get("chave"))
	if acao == acoes.INSUCESSO:
		dados = _conferir_insucesso(doc, dados)
	elif acao == acoes.CANCELAR_INSUCESSO:
		dados = _conferir_cancelamento_do_insucesso(doc, dados)
	dados = _conferir(acao, dados, da_nfse=bool(doc.autorizados("NFS-e")))
	_conferir_certificado(doc)
	antes = doc.situacao
	aviso = _aviso_do_vinculo(doc)
	doc.db_set({"situacao": "Emitindo", **envio.vigiar(antes, acao), **envio.campos_do_motivo(aviso and Motivo(aviso, Codigo.SEM_VINCULO))})
	auditoria.registrar(
		"Evento da Nota pedido", mudanca={"acao": acao, **dados, **({"aviso": aviso} if aviso else {})},
		documento=doc, aparelho=aparelho_,
	)  # fmt: skip
	envio.enfileirar(processar_evento, doc.name, acao=acao, antes=antes, dados=dados, enqueue_after_commit=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # põe o job na fila e solta a trava da auditoria antes de montar a tela
	return emissao.ler(doc.name)


# --- worker ---


def processar_evento(nota, acao, antes, dados):
	"""Registra o evento em cada documento da ação. Recusa ou silêncio: a Nota volta à situação de antes, com o motivo."""
	doc = frappe.get_doc("Nota", nota)
	resposta = None
	for documento in acoes.alvos(doc, acao, dados.get("chave")):
		resposta, motivo = registrar(doc, documento, acao, dados)
		if motivo:  # se um MDF-e já cancelou e o CT-e não, ela não fica Autorizada
			return _devolver(doc, antes, motivo)
	# O CIOT gerado pelo app vai junto com o último MDF-e: descarregar num estado não fecha a viagem (#89, #57).
	if acao in ("Encerrar", "Cancelar") and AUTORIZADO not in acoes.situacoes(doc, "MDF-e"):
		ciot.junto(doc, acao, dados.get("justificativa"))
	if resposta is None:  # sem documento autorizado, só o CIOT (#89 a); a recusa da ANTT fica em ciot_aberto
		return envio.mudar_situacao(doc, "Cancelada")
	envio.mudar_situacao(doc, _depois(doc, antes), Motivo(f"{resposta.cstat}: {resposta.motivo}", Codigo.REGISTRADO, resposta.cstat))


def _devolver(doc, antes, motivo):
	envio.mudar_situacao(doc, SO_CTE if acoes.meio_cancelada(doc) else antes, motivo)


def devolver(doc):
	"""O trabalho do evento morreu sem gravar a resposta. Se o autorizador já tinha registrado, o segundo pedido volta como
	duplicado, que vale como registrado (REGISTRADO)."""
	sem_resposta = _(SEM_RESPOSTA_DA_NFSE if doc.autorizados("NFS-e") else SEM_RESPOSTA)
	_devolver(doc, doc.situacao_antes, Motivo(sem_resposta, Codigo.SEM_RESPOSTA))


def registrar(doc, documento, acao, dados):
	"""(a Resposta, None) com o evento registrado e anotado na Nota, ou (None, o Motivo de não ter sido)."""
	sem_resposta = _(SEM_RESPOSTA_DA_NFSE if documento.tipo == "NFS-e" else SEM_RESPOSTA)
	resposta, motivo = envio.tentar(doc, sem_resposta, anotar_evento, doc, documento, acao, dados)
	if not motivo and resposta.cstat not in REGISTRADO:
		motivo = Motivo(rejeicoes.explicar(documento.tipo, resposta.cstat, resposta.motivo), Codigo.RECUSADO, resposta.cstat)
	return (None, motivo) if motivo else (resposta, None)


def anotar_evento(doc, documento, acao, dados):
	da_nfse = documento.tipo == "NFS-e"
	tp_evento = nfse.CANCELAMENTO if da_nfse else ACOES[acao].tipo
	sequencia = 1 + sum(1 for e in doc.eventos if e.chave == documento.chave and e.tipo_evento == tp_evento)
	xml = evento(documento, acao, dados, sequencia, doc)
	autorizador = adaptadores.adaptador(emissao.TIPOS[documento.tipo]["integracao"], documento.ambiente)
	if da_nfse:
		resposta = _registrar_na_nfse(autorizador, documento.chave, acao, xml)
	else:
		resposta = autorizador.registrar_evento(documento.chave, acao, xml)
	if resposta.cstat in REGISTRADO:
		linha = doc.append(
			"eventos",
			{
				"chave": documento.chave, "tipo_evento": tp_evento, "descricao": acao, "sequencia": sequencia,
				"cstat": resposta.cstat, "motivo": resposta.motivo, "protocolo": resposta.protocolo or _protocolo_no_motivo(resposta),
				"registrado_em": now_datetime(), "xml": xml, "retorno": resposta.xml,
				"cod_mun": (dados.get("local") or _destino(doc, documento))["cod_mun"] if acao == "Encerrar" else None,
			},
		)  # fmt: skip
		linha.name = frappe.generate_hash(length=12)
		linha.db_insert()
		if ACOES[acao].depois:
			emissao.gravar_documento(documento, situacao=ACOES[acao].depois)
		auditoria.registrar(
			"Evento da Nota registrado",
			mudanca={"acao": acao, "chave": documento.chave, "cstat": resposta.cstat, "protocolo": resposta.protocolo},
			documento=doc,
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o que o autorizador registrou não pode se perder
	return resposta


def evento(documento, acao, dados, sequencia=1, doc=None):
	"""O XML do evento assinado pelo caminho do emitente, validado no XSD do evento e no do detalhe (o detalhe é `any` no
	leiaute do evento). Também serve à emissão diária de teste na homologação."""
	if documento.tipo == "NFS-e":
		return _cancelamento_da_nfse(documento, dados, doc)
	leiaute = emissao.TIPOS[documento.tipo]
	ns, versao, prefixo = leiaute["ns"], leiaute["versao"], leiaute["prefixo"]
	tp_evento, descricao, inicio_do_detalhe, _depois_ = ACOES[acao]
	nome_do_detalhe = inicio_do_detalhe + prefixo

	el = Montador(ns, do_leiaute=False)
	raiz = el.raiz(f"evento{prefixo}", versao=versao)
	inf = el(raiz, "infEvento", Id=f"ID{tp_evento}{documento.chave}{sequencia:03d}")
	el(inf, "cOrgao", documento.chave[:2])  # shortcut: UF do emitente; conferir no primeiro envio real
	el(inf, "tpAmb", str(adaptadores.tp_amb(documento.ambiente)))
	via = caminho.do(documento.emitente)
	el(inf, *via.autor(documento.chave))
	el(inf, f"ch{prefixo}", documento.chave)
	el(inf, "dhEvento", datetime.now(emissao.BRASILIA).replace(microsecond=0).isoformat())
	el(inf, "tpEvento", tp_evento)
	el(inf, "nSeqEvento", str(sequencia))
	detalhe = el(el(inf, "detEvento", versaoEvento=versao), nome_do_detalhe)
	el(detalhe, "descEvento", descricao)
	if acao in ("Cancelar", "Encerrar", acoes.INSUCESSO, acoes.CANCELAR_INSUCESSO):
		el(detalhe, "nProt", documento.protocolo)
	if acao == "Cancelar":
		el(detalhe, "xJust", dados["justificativa"])
	elif acao == "Encerrar":
		el(detalhe, "dtEnc", datetime.now(emissao.BRASILIA).date().isoformat())
		destino = dados.get("local") or _destino(doc, documento)  # a coleta seguinte encerra onde está (#57)
		el(detalhe, "cUF", UF_IBGE[destino["uf"]])
		el(detalhe, "cMun", destino["cod_mun"])
	elif acao == "Incluir condutor":
		condutor = el(detalhe, "condutor")
		el(condutor, "xNome", dados["nome"])
		el(condutor, "CPF", dados["cpf"])
	elif acao == "Carta de correção":
		correcao = el(detalhe, "infCorrecao")
		el(correcao, "grupoAlterado", dados["grupo"])
		el(correcao, "campoAlterado", dados["campo"])
		el(correcao, "valorAlterado", dados["valor"])
		el(detalhe, "xCondUso", _condicao_de_uso())
	elif acao == acoes.INSUCESSO:
		el(detalhe, "dhTentativaEntrega", dados["tentativa_em"])
		el(detalhe, "tpMotivo", dados["motivo"])
		if dados["justificativa"]:
			el(detalhe, "xJustMotivo", dados["justificativa"])
		el(detalhe, "hashTentativaEntrega", dados["hash"])
		el(detalhe, "dhHashTentativaEntrega", dados["hash_em"])
		for nfe in dados["nfes"].split():
			el(el(detalhe, "infEntrega"), "chNFe", nfe)
	elif acao == acoes.CANCELAR_INSUCESSO:
		el(detalhe, "nProtIE", dados["protocolo"])
	esquema = f"{leiaute['pacote']}/{{0}}_v{versao}.xsd"
	validar_xml(etree.tostring(detalhe), esquema.format(nome_do_detalhe))
	via.assinar(raiz, f"Evento {tp_evento} {documento.chave}", evento=True)
	validar_xml(etree.tostring(raiz), esquema.format(f"evento{prefixo}"))
	return frappe.safe_decode(etree.tostring(raiz))


def _cancelamento_da_nfse(documento, dados, doc):
	emitente = frappe.db.get_value("Emitente", documento.emitente, ["cnpj", "cpf"], as_dict=True)
	raiz = nfse.montar_cancelamento(
		documento.protocolo, emitente.cnpj or emitente.cpf, adaptadores.tp_amb(documento.ambiente),
		datetime.now(emissao.BRASILIA).replace(microsecond=0), dados["codigo"], dados["justificativa"],
	)  # fmt: skip
	caminho.do(documento.emitente).assinar_nfse(raiz, f"Evento {nfse.CANCELAMENTO} {documento.chave}", doc)
	validar_xml(etree.tostring(raiz), nfse.ESQUEMA_DO_EVENTO)
	return frappe.safe_decode(etree.tostring(raiz))


def _registrar_na_nfse(autorizador, chave, acao, xml):
	"""Consulta antes de pedir e de novo se a resposta não veio. Na NFS-e o segundo pedido volta E0840, que também serve
	a outros eventos da nota: só a consulta diz que o cancelamento chegou."""
	if registrado := autorizador.consultar_evento(chave):
		return registrado
	try:
		return autorizador.registrar_evento(chave, acao, xml)
	except SemResposta:
		if registrado := autorizador.consultar_evento(chave):
			return registrado
		raise


# --- apoio ---


def _destino(doc, documento):
	"""Onde o MDF-e encerra: a última descarga da UF dele (sem entregas, o destino da Nota)."""
	grupos = next((gs for uf, gs in doc.ufs_de_descarga() if uf == (documento.get("grupo") or None)), None)
	return grupos[-1].destino if grupos else {"uf": doc.destino_uf, "cod_mun": doc.destino_cod_mun}


def _depois(doc, antes):
	"""Cancelada ou Encerrada só quando todos os CT-e (ou a NFS-e) ou todos os MDF-e da Nota foram (#57)."""
	for tipo, fim, nota in (("CT-e", "Cancelado", "Cancelada"), ("NFS-e", "Cancelado", "Cancelada"), ("MDF-e", "Encerrado", "Encerrada")):
		situacoes = acoes.situacoes(doc, tipo)
		if fim in situacoes and AUTORIZADO not in situacoes:
			return nota
	return antes


def _conferir(acao, dados, da_nfse=False):
	"""Os dados da ação nos limites do leiaute, com a mensagem para a pessoa antes de sair para a SEFAZ."""
	local = dados.pop("local", None)
	dados = {k: (v or "").strip() for k, v in dados.items()}
	if local:
		dados["local"] = _local(frappe.parse_json(local))
	if acao == "Cancelar" and not 15 <= len(dados["justificativa"]) <= 255:
		frappe.throw(_("Escreva o motivo do cancelamento, de 15 a 255 letras."))
	if da_nfse:
		if dados.get("codigo") not in nfse.MOTIVOS:
			frappe.throw(_("Escolha por que você quer cancelar: erro na emissão, serviço não prestado ou outro motivo."))
		if not re.fullmatch(r"[ -ÿ]+", dados["justificativa"]):  # TSString do leiaute: uma linha, sem emoji
			frappe.throw(_("Escreva o motivo em uma linha só, com letras, números e pontuação simples, sem emoji."))
	if acao == "Incluir condutor":
		dados["cpf"] = so_digitos(dados["cpf"])
		if len(dados["cpf"]) != 11 or not 2 <= len(dados["nome"]) <= 60:
			frappe.throw(_("Informe o nome (até 60 letras) e o CPF do condutor."))
		if not cpf_valido(dados["cpf"]):
			frappe.throw(_("Confira o CPF do condutor: um dos números não bate."))
	if acao == "Carta de correção":
		if not (0 < len(dados["grupo"]) <= 20 and 0 < len(dados["campo"]) <= 20 and 0 < len(dados["valor"]) <= 500):
			frappe.throw(_("Informe o grupo e o campo do CT-e (até 20 letras cada) e o valor certo (até 500)."))
	return dados


def _o_cte(doc, acao, chave):
	ctes = acoes.alvos(doc, acao, chave)
	if len(ctes) > 1:
		frappe.throw(_("Esta Nota tem mais de um CT-e. Escolha o da entrega que não deu certo."))
	return ctes[0]


def _conferir_insucesso(doc, dados):
	"""As regras O05 a O17 e Q18 do MOC Online do CT-e que o app sabe antes de enviar (lidas em 26 e 30/12/2026). O leiaute do MOC
	pede o hash da foto, que o XSD deixa em branco."""
	dados = frappe._dict(dados)
	cte = _o_cte(doc, acoes.INSUCESSO, dados.chave)
	raiz = etree.fromstring(cte.xml.encode())
	if raiz.findtext(".//{*}tpCTe") == "1":  # O05: o complementar não tem entrega
		frappe.throw(_("Este CT-e só completa o valor de outro. Registre no CT-e do frete."))
	motivo, justificativa = str(dados.motivo or ""), (dados.justificativa or "").strip()
	if motivo not in ("1", "2", "3", "4"):
		frappe.throw(_("Escolha por que a entrega não deu certo."))
	if motivo == "4" and not 25 <= len(justificativa) <= 250:
		frappe.throw(_("Escreva o que aconteceu, de 25 a 250 letras."))
	agora = datetime.now(emissao.BRASILIA).replace(microsecond=0, tzinfo=None)
	try:
		quando = get_datetime(dados.tentativa_em or cte.get("tentativa_em") or agora).replace(microsecond=0)
	except (ValueError, AttributeError):
		quando = None
	if not quando or not get_datetime(cte.emissao) <= quando <= agora:
		frappe.throw(_("Confira a hora da tentativa: depois da emissão do CT-e e antes de agora."))
	hash_, hash_em = (hash_da_tentativa(cte.chave, dados.foto), agora) if dados.foto else (cte.get("tentativa_hash"), cte.get("tentativa_hash_em"))
	if not hash_:
		frappe.throw(_("Mande a foto da tentativa de entrega. A SEFAZ recebe só um código dela."))
	tag = "chNFe" if dfe.eh_simplificado(raiz) else "chave"
	dele = [n.text for n in raiz.findall(f".//{{*}}infNFe/{{*}}{tag}")] if raiz.findtext(".//{*}tpServ") == "0" else []  # O09 e O10
	if len(raiz.findall(".//{*}det")) > 1 and dele and not dados.nfes:  # várias entregas num CT-e só: o app não adivinha qual falhou
		frappe.throw(_("Escolha as NF-e que não foram entregues."))
	nfes = dados.nfes or dele
	nfes = nfes.split() if isinstance(nfes, str) else nfes
	if set(nfes) - set(dele):
		frappe.throw(_("Há uma NF-e que não é desta Nota. Escolha as que não foram entregues."))
	iso = lambda q: get_datetime(q).replace(microsecond=0, tzinfo=emissao.BRASILIA).isoformat()  # noqa: E731
	return {
		"chave": cte.chave, "motivo": motivo, "justificativa": justificativa if motivo == "4" else "", "tentativa_em": iso(quando),
		"hash": hash_, "hash_em": iso(hash_em), "nfes": " ".join(dict.fromkeys(nfes)),
	}  # fmt: skip


def hash_da_tentativa(chave, foto):
	"""SHA-1 em base64 da chave do CT-e com a foto em base64, como o leiaute pede."""
	return base64.b64encode(hashlib.sha1(f"{chave}{foto}".encode()).digest()).decode()  # noqa: S324


def _conferir_cancelamento_do_insucesso(doc, dados):
	cte = _o_cte(doc, acoes.CANCELAR_INSUCESSO, dados.get("chave"))
	protocolo = acoes.insucesso_registrado(doc, cte.chave).protocolo
	if not protocolo:
		frappe.throw(_("A SEFAZ confirmou o registro sem mandar o número dele, e sem o número não dá para cancelar. Abra um chamado em Ajuda."))
	return {"chave": cte.chave, "protocolo": protocolo}


def _protocolo_no_motivo(resposta):
	"""A duplicidade (631) traz o protocolo do primeiro registro no texto: [nProt:999999999999999][dhRegEvento: ...]."""
	achado = re.search(r"nProt: ?(\d{15})", resposta.motivo or "") if resposta.cstat == "631" else None
	return achado and achado[1]


def _local(local):
	"""Onde o caminhão parou: a SEFAZ recusa município de outra UF (614) ou inexistente (714)."""
	uf = (local.get("uf") or "").strip().upper()
	if local.get("municipio"):  # a tela manda a cidade; o código vem da lista do IBGE
		cod_mun = municipios.codigo(local["municipio"], uf)
		return {"uf": municipios.nome(cod_mun)[1], "cod_mun": cod_mun}
	cod_mun = so_digitos(local.get("cod_mun") or "")
	if uf not in UF_IBGE or len(cod_mun) != 7 or cod_mun[:2] != UF_IBGE[uf]:
		frappe.throw(_(LOCAL_INVALIDO))
	return {"uf": uf, "cod_mun": cod_mun}


def _aviso_do_vinculo(doc):
	"""No PAA com o vínculo fora de Ativo, o evento sai mesmo assim (regra PAA03) e o app avisa."""
	if doc.autorizados("NFS-e"):  # a NFS-e sai com a procuração, não com o vínculo
		return None
	return caminho.do(doc.emitente).aviso_do_evento()


def _conferir_certificado(doc):
	"""Vencido ou revogado: o evento não sai. Com MDF-e aberto, a mensagem diz que ele não encerra."""
	try:
		caminho.do(doc.emitente).conferir(evento=True)
	except frappe.ValidationError as erro:
		if not doc.autorizados("MDF-e"):
			raise
		frappe.clear_last_message()
		frappe.throw(f"{erro} {_(MDFE_ABERTO)}")


def _condicao_de_uso():
	"""O texto fixo de xCondUso, lido do próprio XSD oficial (a primeira opção, com acentos)."""
	xsd = etree.parse(str(PASTA_XSD / emissao.TIPOS["CT-e"]["pacote"] / "evCCeCTe_v4.00.xsd"))
	return xsd.xpath("//xs:element[@name='xCondUso']//xs:enumeration/@value", namespaces={"xs": "http://www.w3.org/2001/XMLSchema"})[0]
