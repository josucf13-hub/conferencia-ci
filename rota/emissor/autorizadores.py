"""Autorizadores do CT-e e do MDF-e: quem recebe cada documento, autorizar, consultar pela chave e
registrar evento. É o único lugar que fala com SEFAZ e SVRS; o resto do Emissor só vê `Resposta`.

O MDF-e vai sempre à SVRS. O CT-e vai ao autorizador da UF do emitente, pela tabela Autorizador
(semeada em `semear`). Os endereços e as UFs saíram do portal da SVRS, Cte/Servicos e Mdfe/Servicos;
veja pesquisa/nota-emissao.md.
"""

import base64
import copy
import gzip
import http.client
import os
import re
import secrets
import ssl
import tempfile
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import frappe
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, Encoding, PrivateFormat
from frappe import _
from frappe.utils import get_system_timezone, now_datetime
from lxml import etree

from rota.emissor import caminho, dfe, recusas, rejeicoes
from rota.emissor.dfe import UF_IBGE
from rota.emissor.montador import Montador
from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import carregar_a1

QRCODE_MDFE = "https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode"  # o mesmo na homologação e na produção
SVRS = "SVRS"
MDFE = "SVRS MDF-e"  # a linha dos endereços do MDF-e, que vai sempre à SVRS
ASMX = "{servico}/{servico}.asmx"

# sigla: (nome, UFs do CT-e, QR Code homologação, QR Code produção, endereço homologação, endereço produção)
# Endereços dos portais Cte/Servicos e Mdfe/Servicos da SVRS (23/12/2026); {servico} é o nome do serviço.
TABELA = {
	"MT": (
		"SEFAZ MT", "MT", "https://homologacao.sefaz.mt.gov.br/cte/qrcode", "https://www.sefaz.mt.gov.br/cte/qrcode",
		"https://homologacao.sefaz.mt.gov.br/ctews2/services/{servico}", "https://cte.sefaz.mt.gov.br/ctews2/services/{servico}",
	),
	"MS": (
		"SEFAZ MS", "MS", "http://www.dfe.ms.gov.br/cte/qrcode", "http://www.dfe.ms.gov.br/cte/qrcode",
		"https://homologacao.cte.ms.gov.br/ws/{servico}", "https://producao.cte.ms.gov.br/ws/{servico}",
	),
	"MG": (
		"SEFAZ MG", "MG",
		"https://portalcte.fazenda.mg.gov.br/portalcte/sistema/qrcode.xhtml",
		"https://portalcte.fazenda.mg.gov.br/portalcte/sistema/qrcode.xhtml",
		"https://hcte.fazenda.mg.gov.br/cte/services/{servico}", "https://cte.fazenda.mg.gov.br/cte/services/{servico}",
	),
	"PR": (
		"SEFAZ PR", "PR", "http://www.fazenda.pr.gov.br/cte/qrcode", "http://www.fazenda.pr.gov.br/cte/qrcode",
		"https://homologacao.cte.fazenda.pr.gov.br/cte4/{servico}", "https://cte.fazenda.pr.gov.br/cte4/{servico}",
	),
	"SVSP": (
		"SEFAZ Virtual de São Paulo", "SP,AP,PE,RR",
		"https://homologacao.nfe.fazenda.sp.gov.br/CTeConsulta/qrCode",
		"https://nfe.fazenda.sp.gov.br/CTeConsulta/qrCode",
		"https://homologacao.nfe.fazenda.sp.gov.br/CTeWS/WS/{servico}.asmx",
		"https://nfe.fazenda.sp.gov.br/CTeWS/WS/{servico}.asmx",
	),
	# O RS autoriza na própria SVRS, que atende também as UFs sem autorizador próprio.
	SVRS: (
		"SEFAZ Virtual do Rio Grande do Sul", "RS",
		"https://dfe-portal.svrs.rs.gov.br/cte/qrCode", "https://dfe-portal.svrs.rs.gov.br/cte/qrCode",
		f"https://cte-homologacao.svrs.rs.gov.br/ws/{ASMX}", f"https://cte.svrs.rs.gov.br/ws/{ASMX}",
	),
	MDFE: (
		"SVRS, MDF-e", "", QRCODE_MDFE, QRCODE_MDFE,
		f"https://mdfe-homologacao.svrs.rs.gov.br/ws/{ASMX}", f"https://mdfe.svrs.rs.gov.br/ws/{ASMX}",
	),
}  # fmt: skip
CAMPOS = ("nome", "ufs_cte", "qrcode_cte_homologacao", "qrcode_cte_producao", "url_homologacao", "url_producao")

# Códigos e textos do MOC Online (moc.sped.fazenda.pr.gov.br, CT-e 4.00 e MDF-e 3.00b), conferidos em 23/12/2026.
# 150: CT-e autorizado fora do prazo de 168 horas; também é autorizado.
AUTORIZADOS = ("100", "150")
NAO_CONSTA = "217"
# A consulta achou outra chave no mesmo número (MOC: L05 e L06 no CT-e, G05 e G06 no MDF-e): o documento consultado não
# existe lá. O reenvio traz a recusa 539.
NUMERO_DE_OUTRO = ("216", "600")
# 204: a mesma chave já foi autorizada (o primeiro envio chegou); a consulta traz o protocolo.
DUPLICIDADE = "204"
EVENTO_VINCULADO = "135"
EM_OPERACAO = "107"  # cStat do status do serviço: "Serviço em Operação"
DUPLICIDADE_EVENTO = "631"
# O que a consulta diz do documento achado (MOC, Final do Processamento da consulta): 101 no CT-e e no MDF-e, 132 só no MDF-e.
DEPOIS_DE_AUTORIZADO = {"101": "Cancelado", "132": "Encerrado"}
PARALISADO = {"108": "Serviço Paralisado Momentaneamente (curto prazo)", "109": "Serviço Paralisado sem Previsão"}
CONSULTA_PARALISADA = {f"Autorizou, e a consulta responde {c}": c for c in PARALISADO}  # respostas do simulador
TEXTO_DUPLICIDADE_EVENTO = "Rejeição: Duplicidade de evento"


@dataclass
class Resposta:
	cstat: str
	motivo: str
	protocolo: str | None = None
	xml: str | None = None  # protCTe, protMDFe ou retEvento como veio, para o proc (dfe.proc, dfe.proc_evento)

	@property
	def autorizado(self):
		return self.cstat in AUTORIZADOS

	@property
	def nao_consta(self):
		return self.cstat in (NAO_CONSTA, *NUMERO_DE_OUTRO)


class SemResposta(Exception):
	"""O autorizador não respondeu a tempo. O documento pode ter sido autorizado: consulte pela chave."""


def _so_a_situacao(chave, resposta):
	"""A resposta da consulta, se ela fala do documento. O resto é recusa do pedido de consulta: o documento pode estar autorizado."""
	if resposta.autorizado or resposta.nao_consta or resposta.cstat in DEPOIS_DE_AUTORIZADO:
		return resposta
	raise SemResposta(chave)


def _no_ar(chave, resposta):
	"""A resposta do envio ou do evento. Com o serviço paralisado, a SEFAZ nem olhou o pedido."""
	if resposta.cstat in PARALISADO:
		raise SemResposta(chave)
	return resposta


# O tomador registra a prestação em desacordo (610110) e pode cancelar o registro (610111): MOC do CT-e, Eventos Específicos.
DESACORDO, CANCELAMENTO_DO_DESACORDO = "610110", "610111"
SEM_DESACORDO = "Sem desacordo de quem paga"


def desacordo_vale(ret):
	"""Se, na resposta da consulta do CT-e, há um desacordo registrado que não foi cancelado."""
	tipos = [
		inf.findtext("{*}tpEvento") for inf in ret.iterfind(".//{*}retEventoCTe/{*}infEvento") if inf.findtext("{*}cStat") in ("134", "135", "136")
	]  # fmt: skip
	return tipos.count(DESACORDO) > tipos.count(CANCELAMENTO_DO_DESACORDO)


def autorizador_do_cte(uf):
	"""A linha da tabela Autorizador que recebe o CT-e de um emitente da UF."""
	for linha in frappe.db.get_values("Autorizador", {}, ["sigla", "ufs_cte"], as_dict=True):
		if uf in (linha.ufs_cte or "").replace(" ", "").split(","):
			return linha.sigla
	return SVRS


def url_qrcode(tipo, uf, ambiente):
	if tipo == "MDF-e":
		return QRCODE_MDFE
	campo = "qrcode_cte_producao" if ambiente == 1 else "qrcode_cte_homologacao"
	return frappe.db.get_value("Autorizador", autorizador_do_cte(uf), campo) or TABELA[SVRS][2]


def semear():
	"""Cria as linhas que faltam na tabela Autorizador e preenche campos vazios. Roda no install e no migrate;
	não muda o que já está preenchido."""
	for sigla, valores in TABELA.items():
		linha = frappe.db.get_value("Autorizador", sigla, CAMPOS, as_dict=True)
		if not linha:
			frappe.get_doc({"doctype": "Autorizador", "sigla": sigla, **dict(zip(CAMPOS, valores))}).db_insert()
			continue
		vazios = {c: v for c, v in zip(CAMPOS, valores) if v and not linha[c]}
		if vazios:
			frappe.db.set_value("Autorizador", sigla, vazios, update_modified=False)


# --- simuladores: o mesmo falso dos testes e do ambiente Simulado (#75) ---


VERSAO_SIMULADOR = "SIMULADO"
DS = "http://www.w3.org/2000/09/xmldsig#"


def _protocolo():
	"""15 algarismos, como o TProt dos leiautes (o nProt do cancelamento e do encerramento é validado nele)."""
	return f"9{secrets.randbelow(10**14):014d}"


def _agora():
	return datetime.now(ZoneInfo("America/Sao_Paulo")).replace(microsecond=0).isoformat()


def recebido_em(xml):
	"""A hora da autorização pela SEFAZ (dhRecbto do protCTe ou protMDFe), no fuso do site: é dela que contam os
	prazos, mesmo que o app só tenha sabido depois. Sem a hora no protocolo, a de agora: o documento autorizado não se perde."""
	dh = xml and etree.fromstring(xml.encode() if isinstance(xml, str) else xml, PARSER_SEGURO).findtext(".//{*}dhRecbto")
	try:
		return datetime.fromisoformat(dh).astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
	except (TypeError, ValueError):
		return now_datetime()


class AutorizadorSimulado(adaptadores.Simulador):
	tipo = ""
	respostas_fora = (rejeicoes.FORA_DO_AR,)

	def autorizar(self, chave, xml):
		"""Resposta do autorizador, ou SemResposta. O que ficou autorizado responde depois na consulta."""
		self._exigir_no_ar(chave)
		# A consulta vem depois do envio: a escolha vale até o operador trocar, como a de fora do ar.
		resposta = "Sem resposta, mas autorizou" if self._escolhida() in CONSULTA_PARALISADA else self.proxima_resposta()
		envio = self._envio(chave)
		envio.envios = (envio.envios or 0) + 1
		if resposta == "Sem resposta":
			self._guardar(envio)
			raise SemResposta(chave)
		if resposta.startswith("Rejeição"):
			codigo = resposta.split()[-1]
			envio.cstat, envio.motivo = codigo, rejeicoes.texto_do_moc(self.tipo, codigo)
			envio.protocolo = envio.protocolo_xml = None
		elif not envio.protocolo and (codigo := recusas.recusa(xml)):  # o que a SEFAZ recusaria de verdade neste XML
			envio.cstat, envio.motivo = codigo, recusas.textos()[self.tipo, codigo][1]
		elif not envio.protocolo:
			envio.cstat, envio.motivo = AUTORIZADOS[0], self.leiaute["moc"]["autorizado"]
			envio.protocolo = _protocolo()
			envio.protocolo_xml = self._prot(envio, xml)
		self._guardar(envio)
		if resposta == "Sem resposta, mas autorizou":
			raise SemResposta(chave)
		return Resposta(envio.cstat, envio.motivo, envio.protocolo, envio.protocolo_xml)

	def consultar(self, chave):
		"""Situação do documento no autorizador. Nunca recebido: cStat 217."""
		self._exigir_no_ar(chave)
		if codigo := CONSULTA_PARALISADA.get(self._escolhida()):
			return _so_a_situacao(chave, Resposta(codigo, PARALISADO[codigo]))
		envio = frappe.db.get_value(
			"Envio Simulado", chave, ["chave", "cstat", "motivo", "protocolo", "protocolo_xml"], as_dict=True
		)
		if not envio or not envio.cstat:
			return Resposta(NAO_CONSTA, self.leiaute["moc"]["nao_consta"])
		# Autorizado antes de o simulador guardar o protocolo: monta um agora, sem o digVal.
		prot = envio.protocolo_xml or (self._prot(envio) if envio.protocolo else None)
		return Resposta(envio.cstat, envio.motivo, envio.protocolo, prot)

	def desacordo(self, chave):
		"""Quem paga registrou o desacordo? No Simulado, sim, a não ser que se escolha a resposta contrária no Desk."""
		self._exigir_no_ar(chave)
		return self.proxima_resposta() != SEM_DESACORDO

	def registrar_evento(self, chave, evento, xml):
		"""Cancelamento, encerramento e os outros eventos (#60). Guarda o Id do evento; o mesmo Id de novo é
		duplicidade (631), como no autorizador. "Recusar o evento" responde a rejeição do MOC para o tipo."""
		self._exigir_no_ar(chave)
		resposta = self.proxima_resposta()
		if resposta == "Sem resposta":
			raise SemResposta(chave)
		if resposta.startswith("Rejeição"):
			codigo = resposta.split()[-1]
			return Resposta(codigo, rejeicoes.texto_do_moc(self.tipo, codigo))
		evento_ = etree.fromstring(xml.encode() if isinstance(xml, str) else xml, PARSER_SEGURO)
		identificador = evento_[0].get("Id")
		if resposta == "Recusar o evento":
			return Resposta(*self.leiaute["moc"]["rejeicao_evento"][identificador[2:8]])
		envio = self._envio(chave)
		if identificador in (envio.eventos or ""):
			return Resposta(DUPLICIDADE_EVENTO, TEXTO_DUPLICIDADE_EVENTO)
		envio.eventos = "\n".join(linha for linha in [envio.eventos, f"{evento} {identificador}"] if linha)
		self._guardar(envio)
		if resposta == "Sem resposta, mas autorizou":
			raise SemResposta(chave)
		protocolo = _protocolo()
		return Resposta(EVENTO_VINCULADO, self.leiaute["moc"]["evento"], protocolo, self._ret_evento(evento_, protocolo))

	def _exigir_no_ar(self, chave):
		"""Fora do ar não se gasta como as outras respostas: vale até o operador escolher outra no Desk."""
		if self._escolhida() == rejeicoes.FORA_DO_AR:
			raise SemResposta(chave)

	def _escolhida(self):
		return frappe.db.get_value(
			"Resposta do Simulador", {"parent": adaptadores.CONFIG, "integracao": self.integracao}, "resposta"
		)

	def _prot(self, envio, assinado=None):
		"""protCTe ou protMDFe no leiaute oficial. O digVal é o DigestValue da assinatura recebida."""
		digest = assinado and etree.fromstring(assinado.encode() if isinstance(assinado, str) else assinado, PARSER_SEGURO).findtext(f".//{{{DS}}}DigestValue")
		p = self.leiaute["prefixo"]
		return self._montar(f"prot{p}", "infProt", (
			("tpAmb", "1" if adaptadores.ambiente() == "Produção" else "2"), ("verAplic", VERSAO_SIMULADOR),
			(f"ch{p}", envio.chave), ("dhRecbto", _agora()), ("nProt", envio.protocolo), ("digVal", digest),
			("cStat", envio.cstat), ("xMotivo", envio.motivo),
		))  # fmt: skip

	def _ret_evento(self, evento_, protocolo):
		"""retEventoCTe ou retEventoMDFe no leiaute oficial, com os campos do evento recebido."""
		ns, p = self.leiaute["ns"], self.leiaute["prefixo"]
		inf = evento_[0]
		do_evento = {c: inf.findtext(f"{{{ns}}}{c}") for c in ("tpAmb", "cOrgao", f"ch{p}", "tpEvento", "nSeqEvento")}
		return self._montar(f"retEvento{p}", "infEvento", (
			("tpAmb", do_evento["tpAmb"]), ("verAplic", VERSAO_SIMULADOR), ("cOrgao", do_evento["cOrgao"]),
			("cStat", EVENTO_VINCULADO), ("xMotivo", self.leiaute["moc"]["evento"]), (f"ch{p}", do_evento[f"ch{p}"]),
			("tpEvento", do_evento["tpEvento"]), ("xEvento", inf.findtext(f".//{{{ns}}}descEvento")),
			("nSeqEvento", do_evento["nSeqEvento"]), ("dhRegEvento", _agora()), ("nProt", protocolo),
		))  # fmt: skip

	def _montar(self, raiz, filho, campos):
		m = Montador(self.leiaute["ns"], do_leiaute=False)
		el = m.raiz(raiz, versao=self.leiaute["versao"])
		inf = m(el, filho)
		for nome, valor in campos:
			if valor:
				m(inf, nome, valor)
		return etree.tostring(el).decode()

	def _envio(self, chave):
		if frappe.db.exists("Envio Simulado", chave):
			return frappe.get_doc("Envio Simulado", chave)
		return frappe.new_doc("Envio Simulado").update({"chave": chave, "tipo": self.tipo})

	def _guardar(self, envio):
		if envio.is_new():
			envio.name = envio.chave
			envio.db_insert()
		else:
			envio.db_update()
		# O que o autorizador recebeu não volta atrás se o worker desfizer a transação dele.
		frappe.db.commit()  # nosemgrep


class SimuladoCTe(AutorizadorSimulado):
	nome = "SEFAZ, CT-e"
	tipo, leiaute = "CT-e", dfe.CTE
	respostas = (
		"Autorizar", "Sem resposta, mas autorizou", "Sem resposta", rejeicoes.FORA_DO_AR, "Recusar o evento", SEM_DESACORDO,
		*CONSULTA_PARALISADA,
		*(f"Rejeição {c}" for c in rejeicoes.TABELA["CT-e"]),
	)  # fmt: skip


class SimuladoMDFe(AutorizadorSimulado):
	nome = "SEFAZ, MDF-e"
	tipo, leiaute = "MDF-e", dfe.MDFE
	respostas = (
		"Autorizar", "Sem resposta, mas autorizou", "Sem resposta", rejeicoes.FORA_DO_AR, "Recusar o evento",
		*CONSULTA_PARALISADA,
		*(f"Rejeição {c}" for c in rejeicoes.TABELA["MDF-e"]),
	)  # fmt: skip


# --- adaptadores reais: SOAP 1.2 com TLS mútuo e o A1 do emitente (MOC, Visão Geral e Web Services) ---

SOAP = "http://www.w3.org/2003/05/soap-envelope"
WSDL = "http://www.portalfiscal.inf.br/{0}/wsdl/{1}"
UF_DO_CODIGO = {codigo: uf for uf, codigo in UF_IBGE.items()}
PARSER_SEGURO = etree.XMLParser(no_network=True, resolve_entities=False)


class AutorizadorReal(adaptadores.Real):
	"""Fala com o autorizador. Sem resposta, erro de rede ou HTTP fora de 200: SemResposta (consulte antes de
	reenviar). O certificado sai do Emitente do documento; o Testar usa o A1 do Emitente de teste."""

	tipo = sigla = ""
	leiaute = {}  # dfe.CTE ou dfe.MDFE
	ns = property(lambda self: self.leiaute["ns"])
	versao = property(lambda self: self.leiaute["versao"])
	prefixo = property(lambda self: self.leiaute["prefixo"])
	servicos = {}  # serviço: (nome no endereço, método SOAP)
	tempo = 30  # segundos até desistir da resposta
	campo = property(lambda self: "url_producao" if self.tp_amb == 1 else "url_homologacao")

	def __init__(self, integracao):
		super().__init__(integracao)
		self.raizes = frappe.db.get_single_value(adaptadores.CONFIG, "raizes_icp_brasil")

	@classmethod
	def pendencias(cls, config):
		siglas = [MDFE] if cls.tipo == "MDF-e" else [s for s in TABELA if s != MDFE]
		faltas = []
		for sigla in siglas:
			linha = frappe.db.get_value("Autorizador", sigla, ["url_homologacao", "url_producao"], as_dict=True)
			if not (linha and linha.url_homologacao and linha.url_producao):
				faltas.append(_("{0}: faltam os endereços dos serviços na tabela Autorizador").format(sigla))
		return faltas

	# --- a interface que o Emissor usa, a mesma dos simuladores ---

	def autorizar(self, chave, xml):
		lote = base64.b64encode(gzip.compress(xml.encode() if isinstance(xml, str) else xml)).decode()
		ret = self._chamar(chave, "autorizar simplificado" if dfe.eh_simplificado(xml) else "autorizar", lote)
		resposta = _no_ar(chave, self._resposta(chave, ret, ret.find(f".//{{{self.ns}}}infProt")))
		if resposta.cstat == DUPLICIDADE:
			return self.consultar(chave)
		return resposta

	def _situacao(self, chave):
		pedido = self._xml(f"consSit{self.prefixo}", tpAmb=self.tp_amb, xServ="CONSULTAR", **{f"ch{self.prefixo}": chave})
		return self._chamar(chave, "consultar", pedido)

	def desacordo(self, chave):
		"""Quem paga registrou a prestação em desacordo e não cancelou: a consulta traz os eventos do CT-e (MOC, CTeConsultaProtocolo)."""
		ret = self._situacao(chave)
		_so_a_situacao(chave, Resposta(self._texto(ret, "cStat"), self._texto(ret, "xMotivo")))
		return desacordo_vale(ret)

	def consultar(self, chave):
		ret = self._situacao(chave)
		# O cStat de fora é a situação atual (101 se cancelado); o protocolo é o da autorização.
		prot = ret.find(f"{{{self.ns}}}prot{self.prefixo}")
		self._conferir_chave(chave, prot)
		return _so_a_situacao(chave, Resposta(
			self._texto(ret, "cStat"), self._texto(ret, "xMotivo"), self._texto(ret, "nProt"),
			None if prot is None else _como_veio(prot),
		))  # fmt: skip

	def registrar_evento(self, chave, evento, xml):
		"""`xml` é o evento já assinado (#60). `evento` é só o nome, para o log."""
		ret = self._chamar(chave, "evento", xml if isinstance(xml, str) else xml.decode())
		return _no_ar(chave, self._resposta(chave, ret, ret.find(f".//{{{self.ns}}}infEvento")))

	def testar(self):
		"""Status do serviço em cada autorizador, com o A1 do Emitente de teste da plataforma, e o namespace de
		cada serviço conferido no WSDL que o próprio autorizador publica."""
		par = carregar_a1("plataforma")
		linhas = []
		for sigla, nome in self._siglas():
			try:
				ret = self._status(sigla, par)
				linha = f"{nome}: {self._texto(ret, 'cStat')} {self._texto(ret, 'xMotivo')}"
				diferentes = [s for s in self.servicos if self._namespace_publicado(sigla, s, par) != self._ns(s)]
				if diferentes:
					linha += _(". O WSDL publica outro namespace em: {0}").format(", ".join(self.servicos[s][0] for s in diferentes))
				linhas.append(linha)
			except SemResposta:
				linhas.append(_("{0}: não respondeu. O detalhe ficou no Error Log.").format(nome))
		return "\n".join(linhas)

	def fora(self):
		"""Os autorizadores que não respondem ao status ou respondem outro cStat que não 107 (#73)."""
		par = carregar_a1("plataforma")
		fora = []
		for sigla, nome in self._siglas():
			try:
				ret = self._status(sigla, par)
			except SemResposta:
				fora.append(_("{0}: não respondeu").format(nome))
				continue
			if self._texto(ret, "cStat") != EM_OPERACAO:
				fora.append(f"{nome}: {self._texto(ret, 'cStat')} {self._texto(ret, 'xMotivo')}")
		return fora

	def _siglas(self):
		for sigla in [MDFE] if self.tipo == "MDF-e" else [s for s in TABELA if s != MDFE]:
			yield sigla, frappe.db.get_value("Autorizador", sigla, "nome")

	def _status(self, sigla, par):
		campos = {"tpAmb": self.tp_amb}
		if self.tipo == "CT-e":
			ufs = frappe.db.get_value("Autorizador", sigla, "ufs_cte")
			campos["cUF"] = UF_IBGE[ufs.split(",")[0].strip()]
		campos["xServ"] = "STATUS"
		return self._enviar(sigla, "status", self._xml(f"consStatServ{self.prefixo}", **campos), par)

	# --- por dentro ---

	def _xml(self, raiz, **campos):
		m = Montador(self.ns, do_leiaute=False)
		el = m.raiz(raiz, versao=self.versao)
		for nome, valor in campos.items():
			m(el, nome, valor)
		return etree.tostring(el).decode()

	def _chamar(self, chave, servico, corpo):
		via = self._caminho(chave)
		sigla = MDFE if self.tipo == "MDF-e" else SVRS if via.sempre_svrs else autorizador_do_cte(UF_DO_CODIGO[chave[:2]])
		return self._enviar(sigla, servico, corpo, via.abrir(f"Envio {self.tipo} {chave}"))

	def _caminho(self, chave):
		return caminho.do(frappe.db.get_value("Documento da Nota", {"chave": chave}, "emitente"))

	def _certificado(self, chave):
		return self._caminho(chave).abrir(f"Envio {self.tipo} {chave}")

	def _ns(self, servico):
		# shortcut: namespace pela convenção do MOC (wsdl/<serviço>); o Testar confere no WSDL publicado.
		return WSDL.format(self.tipo.replace("-", "").lower(), self.servicos[servico][0])

	def _namespace_publicado(self, sigla, servico, par):
		return self._http(sigla, servico, "GET", None, {}, par, "?wsdl").get("targetNamespace")

	def _http(self, sigla, servico, metodo, corpo, cabecalho, par, sufixo=""):
		"""O XML da resposta. Sem resposta, com erro HTTP, cortada ou com uma página no lugar do XML: SemResposta."""
		nome = self.servicos[servico][0]
		url = urlsplit(self._url(sigla, nome))
		conexao = http.client.HTTPSConnection(url.hostname, url.port, timeout=self.tempo, context=self._tls(*par))
		try:
			conexao.request(metodo, url.path + sufixo, corpo, cabecalho)
			resposta = conexao.getresponse()
			conteudo = resposta.read()
		except (OSError, http.client.HTTPException) as erro:
			frappe.log_error(f"{self.tipo}: {sigla} {nome} sem resposta", repr(erro))
			raise SemResposta(sigla) from erro
		finally:
			conexao.close()
		if resposta.status != 200:
			frappe.log_error(f"{self.tipo}: {sigla} {nome} HTTP {resposta.status}", _resumo(conteudo))
			raise SemResposta(sigla)
		try:
			return etree.fromstring(conteudo, PARSER_SEGURO)
		except etree.XMLSyntaxError as erro:
			frappe.log_error(f"{self.tipo}: {sigla} {nome} não devolveu XML", _resumo(conteudo))
			raise SemResposta(sigla) from erro

	def _url(self, sigla, nome):
		modelo = frappe.db.get_value("Autorizador", sigla, self.campo)
		if not modelo:
			frappe.throw(_("Falta o endereço do autorizador {0} na tabela Autorizador.").format(sigla))
		if (sigla, nome) == ("MT", "CTeRecepcaoSimpV4"):  # só MT põe o Simplificado noutro caminho (Portal da SVRS, 30/12/2026)
			modelo = modelo.replace("/ctews2/", "/cte-ws/")
		return modelo.format(servico=nome)

	def _enviar(self, sigla, servico, corpo, par):
		ns, metodo = self._ns(servico), self.servicos[servico][1]
		envelope = (
			f'<soap12:Envelope xmlns:soap12="{SOAP}"><soap12:Body>'
			f'<{self.dados} xmlns="{ns}">{corpo}</{self.dados}></soap12:Body></soap12:Envelope>'
		)
		cabecalho = {"Content-Type": f'application/soap+xml; charset=utf-8; action="{ns}/{metodo}"'}
		resposta = self._http(sigla, servico, "POST", envelope.encode(), cabecalho, par)
		nome = self.servicos[servico][0]
		ret = resposta.find(f".//{{{self.ns}}}{self.retorno[servico]}")
		if ret is None:
			frappe.log_error(f"{self.tipo}: {sigla} {nome} sem {self.retorno[servico]}", _resumo(etree.tostring(resposta)))
			raise SemResposta(sigla)
		return ret

	def _tls(self, chave_privada, certificado_):
		"""TLS 1.2 ou mais, com o A1 como certificado do cliente e as raízes ICP-Brasil da Configuração."""
		contexto = ssl.create_default_context()
		contexto.minimum_version = ssl.TLSVersion.TLSv1_2
		contexto.post_handshake_auth = True  # no TLS 1.3, o servidor pode pedir o certificado só depois do handshake
		if self.raizes:
			contexto.load_verify_locations(cadata=self.raizes)
		# O ssl da biblioteca padrão só lê o certificado por caminho (load_cert_chain não aceita bytes). A chave vai
		# cifrada com uma senha de uso único; no Linux (produção), num memfd, em memória, sem tocar o disco.
		senha = secrets.token_bytes(32)
		pem = certificado_.public_bytes(Encoding.PEM) + chave_privada.private_bytes(
			Encoding.PEM, PrivateFormat.PKCS8, BestAvailableEncryption(senha)
		)
		if hasattr(os, "memfd_create"):
			descritor = os.memfd_create("a1", os.MFD_CLOEXEC)
			try:
				with os.fdopen(os.dup(descritor), "wb") as arquivo:
					arquivo.write(pem)
				contexto.load_cert_chain(f"/proc/self/fd/{descritor}", password=senha)
			finally:
				os.close(descritor)
			return contexto
		# shortcut: fora do Linux (o macOS do desenvolvimento) não há memfd; vai num arquivo 0600 apagado em
		# seguida, com a chave cifrada. Trocar quando o ssl aceitar o certificado em memória.
		with tempfile.TemporaryDirectory() as pasta:
			arquivo_pem = os.path.join(pasta, "a1.pem")
			with os.fdopen(os.open(arquivo_pem, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as arquivo:
				arquivo.write(pem)
			contexto.load_cert_chain(arquivo_pem, password=senha)
		return contexto

	def _texto(self, el, campo):
		return el.findtext(f".//{{{self.ns}}}{campo}")

	def _conferir_chave(self, chave, protocolo):
		"""O protocolo (infProt, infEvento ou quem os leva) de outro documento não diz nada deste."""
		if protocolo is not None and self._texto(protocolo, "nProt") and self._texto(protocolo, f"ch{self.prefixo}") not in (None, chave):
			frappe.log_error(f"{self.tipo}: a resposta é de outro documento")
			raise SemResposta(chave)

	def _resposta(self, chave, ret, protocolo):
		"""Com protocolo (infProt, infEvento), vale o cStat dele; sem, o do retorno (rejeição do lote)."""
		self._conferir_chave(chave, protocolo)
		fonte = ret if protocolo is None else protocolo
		xml = None if protocolo is None else _como_veio(protocolo.getparent())  # protCTe, protMDFe ou retEvento
		return Resposta(self._texto(fonte, "cStat"), self._texto(fonte, "xMotivo"), self._texto(fonte, "nProt"), xml)


def _resumo(conteudo):
	"""O que vai ao Error Log da resposta fora do esperado: tamanho, cStat e xMotivo, sem o XML, que traz CPF e
	nome de quem está no documento. Números de 11 dígitos ou mais (CPF, CNPJ, chave) saem mascarados."""
	achados = {c: re.search(rb"<(?:\w+:)?%s>([^<]{0,255})<" % c.encode(), conteudo or b"") for c in ("cStat", "xMotivo")}
	partes = [f"{len(conteudo or b'')} bytes"]
	partes += [f"{c}: {m.group(1).decode(errors='replace')}" for c, m in achados.items() if m]
	return re.sub(r"\d{11,}", "***", "; ".join(partes))


def resumo_json(dados):
	"""O que vai ao Error Log da resposta JSON fora do esperado (Emissor Nacional, ANTT): só os nomes dos
	campos, sem os valores, que trazem CPF e nome de quem está no documento."""
	return f"campos: {', '.join(sorted(dados))}" if isinstance(dados, dict) else type(dados).__name__


def _como_veio(el):
	"""O elemento fora do envelope SOAP, sem as declarações de namespace que ele herdou e não usa."""
	copia = copy.deepcopy(el)
	etree.cleanup_namespaces(copia)
	return etree.tostring(copia).decode()


class AutorizadorCTe(AutorizadorReal):
	nome, tipo, leiaute, dados = "SEFAZ, CT-e", "CT-e", dfe.CTE, "cteDadosMsg"
	servicos = {
		"autorizar": ("CTeRecepcaoSincV4", "cteRecepcao"),
		"autorizar simplificado": ("CTeRecepcaoSimpV4", "cteRecepcaoSimp"),
		"consultar": ("CTeConsultaV4", "cteConsultaCT"),
		"status": ("CTeStatusServicoV4", "cteStatusServicoCT"),
		"evento": ("CTeRecepcaoEventoV4", "cteRecepcaoEvento"),
	}
	retorno = {
		"autorizar": "retCTe", "autorizar simplificado": "retCTeSimp", "consultar": "retConsSitCTe",
		"status": "retConsStatServCTe", "evento": "retEventoCTe",
	}  # fmt: skip


class AutorizadorMDFe(AutorizadorReal):
	nome, tipo, leiaute, dados = "SEFAZ, MDF-e", "MDF-e", dfe.MDFE, "mdfeDadosMsg"
	servicos = {
		"autorizar": ("MDFeRecepcaoSinc", "mdfeRecepcao"),
		"consultar": ("MDFeConsulta", "mdfeConsultaMDF"),
		"status": ("MDFeStatusServico", "mdfeStatusServicoMDF"),
		"evento": ("MDFeRecepcaoEvento", "mdfeRecepcaoEvento"),
	}
	retorno = {"autorizar": "retMDFe", "consultar": "retConsSitMDFe", "status": "retConsStatServMDFe", "evento": "retEventoMDFe"}
