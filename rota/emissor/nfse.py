"""NFS-e do frete dentro da cidade (#66): pelo Emissor Nacional (Sefin Nacional), assinada com o A1 do Emitente.

- Serviço: subitem 16.02 da lista anexa à LC 116/2003, "Outros serviços de transporte de natureza municipal",
  código de tributação nacional 160201 (lista oficial em gov.br/nfse, Códigos de Tributação Nacional e NBS).
- O ISS é devido onde o transporte é executado (LC 116/2003, art. 3º, XIX): cLocPrestacao é a cidade do frete.
  No município do convênio a alíquota vem dos parâmetros municipais e a DPS não leva pAliq (documentação do
  pAliq no tiposComplexos_v1.02.xsd).
- IBS e CBS: CST e cClassTrib pela Calculadora (tributos.da_nfse) no regime normal; o Simples entra em 2027. Com eles
  vão a NBS e o cIndOp do transporte de carga. O que a Sefin Nacional recusaria: recusas.py e docs/regras-de-recusa.md.
- API: Manual dos Contribuintes, Guia das APIs do Emissor Público Nacional, v1.2: POST /nfse, HEAD e GET
  /dps/{id}. Parâmetros municipais no ADN, outro host: manual dos municípios, API do Emissor Público, v1.3
  (14/12/2026), GET /parametrizacao/{cMun}/convenio e /{cMun}/{codigoServico}/{competencia}/aliquota.
  Conferência em pesquisa/nfse-api-conferida.md.
- Cancelamento (evento 101101), conferido em 26/12/2026 nas fontes de gov.br/nfse:
  - Anexo II do leiaute, v1.02 de 08/12/2026 (documentacao-atual/anexo-ii-sefin-adn-pedregevt-evt-snnfse-v1.02-20261208.xlsx):
    o autor é o emitente, a assinatura é obrigatória, o evento é único por NFS-e e o prazo é do município emissor:
    "Não pode ocorrer cancelamento de NFS-e fora do prazo limite [...] conforme parametrização do município" (E0822).
  - API: o mesmo Manual dos Contribuintes, item 1.5: POST /nfse/{chaveAcesso}/eventos e GET
    /nfse/{chaveAcesso}/eventos/{tipoEvento}/{numSeqEvento} (número 1 no evento único).
  - A API de Parâmetros Municipais (manual dos municípios, item 1.1.2) não tem consulta do prazo de cancelamento:
    o app só sabe que passou pela recusa. Sem prazo do município, vale o teto de 730 dias (Perguntas Frequentes, 9.2).
  - A solicitação de análise fiscal (e101103) não sai pelo app: além do evento, "o emitente deverá protocolar pedido
    junto ao ente federativo de sua jurisdição" (Resolução CGNFS-e 3/2023, art. 10), e a decisão chega por outro evento.
"""

import base64
import gzip
import http.client
import json
import secrets
import zlib
from datetime import datetime
from decimal import Decimal
from functools import cached_property
from urllib.parse import urlsplit

import frappe
from frappe import _
from lxml import etree

from rota.emissor import autorizadores, caminho, dfe, recusas, rejeicoes, tributos
from rota.emissor.autorizadores import NAO_CONSTA, Resposta, SemResposta
from rota.emissor.montador import Montador
from rota.emissor.situacao import AUTORIZADO
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores, certificado
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import carregar_a1

NS = "http://www.sped.fazenda.gov.br/nfse"
VERSAO = "1.02"
ESQUEMA = "nfse-1.02-20261208/DPS_v1.02.xsd"
DPS = {
	"esquema": ESQUEMA, "ns": NS, "integracao": "emissor_nacional", "serie": "serie_dps",
	"ultimo_numero": "ultimo_numero_dps", "pdf": "DANFSe",
}  # fmt: skip
SERVICO = "160201"
# Anexo VIII do leiaute (correlação, v01.02.00 de 26/10/2026), item 16.02: o transporte rodoviário de carga é o cIndOp 070101,
# "local da entrega ou retirada do bem", e a NBS muda com a carga. As chaves são o tpCarga do MDF-e.
OPERACAO = "070101"
NBS = {
	"01": "105011110", "02": "105011120", "03": "105011230", "05": "105011210",
	"07": "105011459", "08": "105011459", "09": "105011459", "10": "105011459", "11": "105011459",
}  # fmt: skip
NBS_DAS_OUTRAS = "105011900"  # "cargas não classificados em subposições anteriores"
SIMPLES_ANEXO_III = 6  # %, a 1ª faixa do Anexo III da LC 123/2006, onde fica o frete municipal
VER_APLIC = dfe.VERSAO_PROCESSO
GERADA = ("100", "NFS-e gerada")  # cStat 100 do TStat do leiaute
CANCELAMENTO = "101101"  # código do evento de cancelamento (Anexo II, planilha de tipos de evento)
ESQUEMA_DO_EVENTO = "nfse-1.02-20261208/pedRegEvento_v1.02.xsd"
# O evento da NFS-e não tem cStat no leiaute (TCInfEvento): o app guarda o nome do grupo do XSD no lugar.
CANCELADA = (f"e{CANCELAMENTO}", "Cancelamento de NFS-e registrado")
MOTIVOS = ("1", "2", "9")  # TSCodJustCanc: erro na emissão, serviço não prestado, outros
JA_TEM_EVENTO = "E0840"
NAO_GERADA = "A DPS não gerou NFS-e no Emissor Nacional"
SIMPLES = {"1": ("3", "1"), "2": ("3", "2"), "3": ("1", None), "4": ("2", None)}  # CRT: opSimpNac, regApTribSN
QUEM_PAGA = {"1": "expedidor", "2": "recebedor", "3": "destinatario", "4": "tomador"}  # toma do CT-e; o resto, o remetente
FORA = "Município fora do Emissor Nacional"
FORA_TEXTO = (
	"O município de código IBGE {0} não emite a NFS-e pelo Emissor Nacional para o seu regime: a prefeitura usa "
	"sistema próprio. Emita a NFS-e deste frete no site da prefeitura; o app faz a NFS-e só pelo Emissor Nacional."
)
# No PAA a CNTA é procuradora do TAC no Emissor Nacional (spec #51). Perguntas frequentes da NFS-e v1.5 (23/11/2026),
# 17.7: "Sem a procuração, a nota é rejeitada com o erro E0718"; 28.2: concedida no Portal de Serviços da Receita.
SEM_PROCURACAO = "E0718"
SEM_PROCURACAO_NO_EVENTO = "E0815"
TEXTO_SEM_PROCURACAO, PASSO_A_PASSO = rejeicoes.TABELA["NFS-e"][SEM_PROCURACAO][1:]  # o texto fica na tabela (#59)
SEM_ALIQUOTA_ISS = (
	"A NFS-e não saiu: {0} não tem a alíquota do ISS do subitem 16.02 nos parâmetros do Emissor Nacional. "
	"Confira com a prefeitura; a Nota fica guardada."
)
CIOT_OBRIGATORIO = (
	"O CIOT é obrigatório também no frete dentro da cidade, e quem gera é quem contratou o frete. A NFS-e sai "
	"mesmo sem ele; quando o número chegar, complete aqui na Nota."
)
CIOT_MENSAGEM = (
	"Olá! Para o frete de {0} em {1}, preciso do número do CIOT, que é gerado por quem contrata o frete. Pode me "
	"enviar o número e o CPF ou CNPJ de quem gerou? Obrigado."
)
# A dispensa da pessoa física (Resolução ANTT 5.862/2019, art. 8º) foi revogada pela Resolução 6.078/2026.
CIOT_DE_PESSOA_FISICA = (
	"Quem contratou este frete é pessoa física e também precisa gerar o CIOT: a dispensa acabou em 2026 (Resolução "
	"ANTT 6.078/2026). Mande a mensagem abaixo; a Nota sai quando você digitar o número."
)
CIOT_MENSAGEM_PF = (
	"Olá! Para o frete de {0} em {1}, preciso do número do CIOT. Desde 2026, a pessoa física que contrata caminhoneiro "
	"também precisa gerar o CIOT (Resolução ANTT 6.078/2026), por uma instituição de pagamento autorizada pela ANTT. "
	"Pode me enviar o número e o CPF de quem gerou? Obrigado."
)


FORA_DO_TESTE = (
	"O teste com a homologação da SEFAZ é só do CT-e e do MDF-e. A NFS-e do frete dentro da cidade ainda não faz parte dele: "
	"faça uma Nota entre duas cidades."
)


def na_cidade(doc):
	"""Origem e destino no mesmo município: sai só a NFS-e, sem CT-e nem MDF-e."""
	return bool(doc.get("origem_cod_mun")) and doc.get("origem_cod_mun") == doc.get("destino_cod_mun")


def cobrado(doc):
	"""O que a NFS-e cobra: o frete ou, na Nota complementar (#106), a Estadia ou a diferença do frete."""
	return doc.get("valor_estadia") or doc.get("valor_frete") if doc.get("so_estadia") else doc.get("valor_frete")


def fora_do_emissor(emitente, cod_mun):
	"""O aviso, se a NFS-e do emitente não pode sair pelo Emissor Nacional na cidade do frete; senão None."""
	dados = emitente and frappe.db.get_value(
		"Emitente", emitente, ["name", "cnpj", "cpf", "regime", "codigo_municipio"], as_dict=True
	)
	if not dados:
		return None  # sem emitente, as pendências já pedem o A1
	if recusa := caminho.do(emitente).recusa_da_nfse():
		return recusa
	# MEI e, desde 01/11/2026, ME/EPP saem mesmo se a cidade não liberou o emissor (E0039, Anexo I de 10/12/2026). O CRT 2 fica
	# de fora: a regra o dispensa, mas a mensagem dela só fala de quem apura o ISS pelo Simples. O autônomo com CPF tem o CRT 4
	# no CT-e, mas na NFS-e é não optante.
	simples = bool(dados.cnpj) and tributos.crt(dados) in ("1", "4")
	emissor = adaptadores.adaptador("emissor_nacional", ambiente := certificado.ambiente_do(emitente))
	if certificado.so_no_teste(ambiente) and not emissor.url:
		return _(FORA_DO_TESTE)
	for municipio in dict.fromkeys(m for m in (dados.codigo_municipio, cod_mun) if m):  # o do emitente e o do frete
		if not emissor.no_convenio(emitente, municipio, simples):
			return _(FORA_TEXTO).format(municipio)
	return None


def aviso_ciot(doc):
	"""Sem CIOT, a NFS-e sai mesmo assim: o app explica e dá a mensagem pronta para quem contratou. A pessoa física
	costuma não saber que é ela quem gera: para ela a mensagem explica, e aparece também no frete entre cidades."""
	pessoa_fisica = len(doc.pagador()[1] or "") == 11
	if doc.ciot or doc.so_estadia or not (na_cidade(doc) or (pessoa_fisica and not doc.empresa)):
		return None
	return {
		"texto": _(CIOT_OBRIGATORIO if na_cidade(doc) else CIOT_DE_PESSOA_FISICA),
		"mensagem": _(CIOT_MENSAGEM_PF if pessoa_fisica else CIOT_MENSAGEM).format(
			doc.produto or _("carga"), doc.origem_municipio or ""
		),
	}


def passo_a_passo(doc):
	"""O passo a passo da procuração (com o CNPJ de quem assina: a CNTA ou a operadora) aparece até a primeira NFS-e sair e de novo
	se vier E0718 (ou E0815, no cancelamento). Fora disso, None."""
	via = na_cidade(doc) and doc.emitente and caminho.do(doc.emitente)
	if not (via and via.pela_procuracao):
		return None
	recusada = doc.motivo_cstat in (SEM_PROCURACAO, SEM_PROCURACAO_NO_EVENTO)
	ja_saiu = frappe.db.exists("Documento da Nota", {"emitente": doc.emitente, "tipo": "NFS-e", "situacao": AUTORIZADO})
	if ja_saiu and not recusada:
		return None
	cnpj = frappe.db.get_single_value(adaptadores.CONFIG, f"{via.procuradora}_cnpj")
	return {"cnpj": cnpj, "de_novo": recusada, "pela_cnta": via.paa and not via.so_cpf}


def tributos_da_dps(doc, emitente, emissao):
	"""`ibscbs` e `total_tributos` de montar_dps. No regime normal a base do IBS e da CBS sai sem o ISS, pela alíquota municipal.

	Total aproximado dos tributos (Lei 12.741/2012): o MEI não informa (E0710); ME/EPP e não optante não podem deixar de
	informar (E0712 e E0713). Do Simples vai a alíquota efetiva; dos outros, o ISS da cidade, o IBS e a CBS."""
	regime, aliquota = tributos.crt(emitente), None
	nao_optante = regime == "3" or tributos.no_paa(emitente)
	if nao_optante:
		emissor = adaptadores.adaptador("emissor_nacional", doc.ambiente or certificado.ambiente_do(emitente.name))
		aliquota = emissor.aliquota(emitente.name, doc.origem_cod_mun, SERVICO, emissao.date())
		if aliquota is None and regime == "3":
			frappe.throw(_(SEM_ALIQUOTA_ISS).format(doc.origem_municipio))
	saida = tributos.da_nfse(doc, emitente, emissao, aliquota, cobrado(doc))
	p = saida.pop("aliquotas")
	if nao_optante:
		do_municipio = Decimal(str(aliquota or 0)) + p["IBSMun"]
		total = {"pTotTrib": {"pTotTribFed": p["CBS"], "pTotTribEst": p["IBSUF"], "pTotTribMun": do_municipio}}
	elif regime == "4":
		total = {"indTotTrib": None}
	else:
		total = {"pTotTribSN": emitente.aliquota_simples or SIMPLES_ANEXO_III}
	return {**saida, "total_tributos": total}


def montar_dps(d):
	"""(chave, raiz) da DPS, sem assinatura. A chave guardada é o Id sem o literal "DPS" (42 posições)."""
	emitente, endereco = d["emitente"], d["emitente"]["endereco"]
	documento = emitente["cnpj"]
	inscricao = ("1" if len(documento) == 11 else "2") + documento.rjust(14, "0")
	identificador = f"DPS{endereco['cod_mun']}{inscricao}{d['serie']:05d}{d['numero']:015d}"
	raiz = _el.raiz("DPS", versao=VERSAO)
	inf = _el(raiz, "infDPS", Id=identificador)
	for nome, valor in (
		("tpAmb", d["ambiente"]), ("dhEmi", d["emissao"].isoformat()), ("verAplic", VER_APLIC),
		("serie", d["serie"]), ("nDPS", d["numero"]), ("dCompet", d["emissao"].date().isoformat()),
		("tpEmit", 1), ("finNFSe", 0), ("cLocEmi", endereco["cod_mun"]),
	):  # fmt: skip
		_el(inf, nome, valor)
	prest = _el(inf, "prest")
	_pessoa(prest, documento)
	if emitente.get("im"):
		_el(prest, "IM", emitente["im"])
	regime = _el(prest, "regTrib")
	# O autônomo do PAA (CRT 4 no CT-e, regra 229) é pessoa física: na DPS, não optante, e não MEI (TSOpSimpNac).
	op_simp_nac, apuracao = ("1", None) if len(documento) == 11 else SIMPLES[emitente["crt"]]
	_el(regime, "opSimpNac", op_simp_nac)
	if apuracao:
		_el(regime, "regApTribSN", apuracao)
	_el(regime, "regEspTrib", 0)
	tomador = d[QUEM_PAGA.get(d["toma"], "remetente")]
	_pessoa(_el(inf, "toma"), tomador["documento"], tomador["nome"])
	_el(inf, "indDest", 0)  # o destinatário do serviço é o próprio tomador
	serv = _el(inf, "serv")
	_el(_el(serv, "locPrest"), "cLocPrestacao", d["origem"]["cod_mun"])
	codigo = _el(serv, "cServ")
	_el(codigo, "cTribNac", SERVICO)
	if d.get("ibscbs"):  # E0322: com IBS e CBS, a NBS é obrigatória
		_el(codigo, "cNBS", NBS.get(d["tipo_carga"], NBS_DAS_OUTRAS))
	descricao = _("Estadia do caminhão no frete dentro de {1} ({2})") if d.get("so_estadia") and d.get("valor_estadia") else _("Frete de {0} dentro de {1} ({2})")
	_el(codigo, "xDescServ", descricao.format(d["produto"], d["origem"]["municipio"], d["origem"]["uf"]))
	if d["ciot"]:
		_el(_el(serv, "infoCompl"), "xInfComp", f"CIOT {d['ciot']} gerado por {d['ciot_documento'] or ''}".strip())
	valores = _el(inf, "valores")
	_el(_el(valores, "vServPrest"), "vServ", format(Decimal(str(cobrado(d) or 0)), ".2f"))
	trib = _el(valores, "trib")
	municipal = _el(trib, "tribMun")
	_el(municipal, "tribISSQN", 1)  # operação tributável
	_el(municipal, "tpRetISSQN", 1)  # não retido
	total = _el(trib, "totTrib")
	for nome, valor in d["total_tributos"].items():
		if isinstance(valor, dict):
			parte = _el(total, nome)
			for esfera, percentual in valor.items():
				_el(parte, esfera, format(Decimal(str(percentual)), ".2f"))
		else:
			_el(total, nome, 0 if valor is None else format(Decimal(str(valor)), ".2f"))
	if d.get("ibscbs"):
		ibscbs = _el(inf, "IBSCBS")
		if d["ibscbs"]["CST"] == tributos.TRIBUTADO[0]:  # E0859 e E0860: só na operação tributada, e nela é obrigatório
			_el(ibscbs, "cIndOp", OPERACAO)
		grupo = _el(_el(ibscbs, "valores"), "trib")
		_el(grupo, "CST", d["ibscbs"]["CST"])
		_el(grupo, "cClassTrib", d["ibscbs"]["cClassTrib"])
	return identificador[3:], raiz


def validar(raiz, _tipo=None):
	validar_xml(etree.tostring(raiz), ESQUEMA)


def montar_cancelamento(nfse, autor, ambiente, momento, codigo, motivo):
	"""O pedido de registro do evento 101101, sem assinatura. `nfse` é a chave de acesso (50 posições) e `autor`, o
	CNPJ ou CPF do emitente. O Id não leva sequência: o evento é único (Anexo II)."""
	raiz = _el.raiz("pedRegEvento", versao=VERSAO)
	inf = _el(raiz, "infPedReg", Id=f"PRE{nfse}{CANCELAMENTO}")
	_el(inf, "tpAmb", ambiente)
	_el(inf, "verAplic", VER_APLIC)
	_el(inf, "dhEvento", momento.isoformat())
	_el(inf, "CNPJAutor" if len(autor) == 14 else "CPFAutor", autor)
	_el(inf, "chNFSe", nfse)
	detalhe = _el(inf, f"e{CANCELAMENTO}")
	_el(detalhe, "xDesc", "Cancelamento de NFS-e")
	_el(detalhe, "cMotivo", codigo)
	_el(detalhe, "xMotivo", motivo)
	return raiz


def _nfse(chave):
	"""A chave de acesso da NFS-e gerada pela DPS `chave`: é ela que o evento leva."""
	return frappe.db.get_value("Documento da Nota", {"chave": chave, "tipo": "NFS-e"}, "protocolo")


def _cancelada(nfse, xml):
	"""A Resposta do evento registrado, com o XML como veio. Evento de outra nota ou de outro tipo não cancela esta."""
	inf = xml and etree.fromstring(xml.encode(), autorizadores.PARSER_SEGURO).find("{*}infEvento")
	pedido = inf.find("{*}pedRegEvento/{*}infPedReg") if etree.iselement(inf) else None
	if pedido is None or pedido.findtext("{*}chNFSe") != nfse or pedido.find(f"{{*}}e{CANCELAMENTO}") is None:
		frappe.log_error("NFS-e: evento devolvido não é o cancelamento pedido", f"{len(xml or '')} bytes")
		raise SemResposta(nfse)
	return Resposta(*CANCELADA, inf.get("Id"), xml)


_el = Montador(NS, do_leiaute=False)


def _pessoa(pai, documento, nome=None):
	_el(pai, "CNPJ" if len(documento) == 14 else "CPF", documento)
	if nome:
		_el(pai, "xNome", nome)


def _chave_de_acesso(chave, numero):
	"""50 posições, como o TSIdNFSe sem o "NFS": município, ambiente gerador, inscrição, número, AAMM, código e
	dígito. Só no simulador: a chave de verdade quem gera é a Sefin Nacional."""
	base = f"{chave[:7]}2{chave[7:22]}{numero:013d}{frappe.utils.nowdate()[2:7].replace('-', '')}{secrets.randbelow(10**9):09d}"
	return base + dfe.digito(base)


def nfse_do_simulador(nfse, dps):
	"""A NFS-e (NFSe_v1.02.xsd) com a DPS dentro, como a Sefin Nacional devolve. Falta só a assinatura da Sefin, que o
	simulador não tem. O nome e o endereço do emitente são fictícios: a DPS não os leva."""
	dps = etree.fromstring(dps, autorizadores.PARSER_SEGURO)
	raiz = _el.raiz("NFSe", versao=VERSAO)
	inf = _el(raiz, "infNFSe", Id=f"NFS{nfse}")
	for nome, valor in (
		("xLocEmi", "SIMULADO"), ("xLocPrestacao", "SIMULADO"), ("nNFSe", dps.findtext(".//{*}nDPS")),
		("xTribNac", "Transporte de carga dentro do município"), ("verAplic", autorizadores.VERSAO_SIMULADOR),
		("ambGer", 2), ("tpEmis", 1), ("cStat", GERADA[0]),
		("dhProc", datetime.now().astimezone().replace(microsecond=0).isoformat()), ("nDFSe", 1),
	):  # fmt: skip
		_el(inf, nome, valor)
	emit = _el(inf, "emit")
	_pessoa(emit, dps.find(".//{*}prest")[0].text, "EMITENTE DO SIMULADOR")
	endereco = _el(emit, "enderNac")
	for nome, valor in (
		("xLgr", "RUA FICTICIA"), ("nro", "1"), ("xBairro", "CENTRO"), ("cMun", dps.findtext(".//{*}cLocEmi")),
		("UF", autorizadores.UF_DO_CODIGO[dps.findtext(".//{*}cLocEmi")[:2]]), ("CEP", "70000000"),
	):  # fmt: skip
		_el(endereco, nome, valor)
	_el(_el(inf, "valores"), "vLiq", dps.findtext(".//{*}vServ"))
	inf.append(dps)
	return etree.tostring(raiz).decode()


# --- simulador: o mesmo falso dos testes e do ambiente Simulado (#75) ---


class Simulado(autorizadores.AutorizadorSimulado):
	"""Guarda o que recebeu em Envio Simulado, pela chave da DPS. A consulta responde como o HEAD /dps/{id}:
	gerou ou não gerou. "Município fora do Emissor Nacional" vale até o operador escolher outra resposta."""

	nome = "NFS-e (Emissor Nacional)"
	tipo = "NFS-e"
	respostas = ("Gerar a NFS-e", "Sem resposta, mas gerou", "Sem resposta", FORA, rejeicoes.FORA_DO_AR)
	respostas += tuple(f"Rejeição {c}" for c in rejeicoes.TABELA["NFS-e"])
	aliquota_iss = Decimal("2.00")  # a mínima da LC 116/2003, art. 8º-A

	def autorizar(self, chave, xml):
		self._exigir_no_ar(chave)
		resposta = self.proxima_resposta()
		envio = self._envio(chave)
		envio.envios = (envio.envios or 0) + 1
		if resposta == "Sem resposta":
			self._guardar(envio)
			raise SemResposta(chave)
		if resposta.startswith("Rejeição"):
			codigo = resposta.split()[-1]
			return Resposta(codigo, rejeicoes.texto_do_moc(self.tipo, codigo))
		if not envio.protocolo and (codigo := recusas.recusa(xml)):  # o que a Sefin Nacional recusaria de verdade nesta DPS
			return Resposta(codigo, recusas.textos()[self.tipo, codigo][1])
		if not envio.protocolo:
			envio.cstat, envio.motivo = GERADA
			envio.protocolo = _chave_de_acesso(chave, int(chave[-15:]))
		self._guardar(envio)
		if resposta == "Sem resposta, mas gerou":
			raise SemResposta(chave)
		return Resposta(envio.cstat, envio.motivo, envio.protocolo, nfse_do_simulador(envio.protocolo, xml))

	def consultar(self, chave):
		self._exigir_no_ar(chave)
		envio = frappe.db.get_value("Envio Simulado", chave, ["cstat", "motivo", "protocolo"], as_dict=True)
		if not (envio and envio.protocolo):
			return Resposta(NAO_CONSTA, _(NAO_GERADA))
		dps = frappe.db.get_value("Documento da Nota", {"chave": chave, "tipo": "NFS-e"}, "xml")
		return Resposta(envio.cstat, envio.motivo, envio.protocolo, dps and nfse_do_simulador(envio.protocolo, dps))

	def registrar_evento(self, chave, evento, xml):
		"""O segundo cancelamento da mesma NFS-e é recusado com E0840, como na Sefin Nacional."""
		self._exigir_no_ar(chave)
		resposta = self.proxima_resposta()
		if resposta == "Sem resposta":
			raise SemResposta(chave)
		envio = self._envio(chave)
		if resposta.startswith("Rejeição") or envio.eventos:
			codigo = resposta.split()[-1] if resposta.startswith("Rejeição") else JA_TEM_EVENTO
			return Resposta(codigo, rejeicoes.texto_do_moc(self.tipo, codigo))
		pedido = etree.fromstring(xml.encode(), autorizadores.PARSER_SEGURO)
		envio.eventos = f"{evento} {pedido[0].get('Id')}"
		envio.protocolo_xml = self._evento(pedido)
		self._guardar(envio)
		if resposta == "Sem resposta, mas gerou":
			raise SemResposta(chave)
		return _cancelada(envio.protocolo, envio.protocolo_xml)

	def consultar_evento(self, chave):
		self._exigir_no_ar(chave)
		envio = frappe.db.get_value("Envio Simulado", chave, ["eventos", "protocolo", "protocolo_xml"], as_dict=True)
		return _cancelada(envio.protocolo, envio.protocolo_xml) if envio and envio.eventos else None

	def _evento(self, pedido):
		"""O evento (evento_v1.02.xsd) com o pedido dentro. Sem a assinatura da Sefin, que o simulador não tem."""
		raiz = _el.raiz("evento", versao=VERSAO)
		inf = _el(raiz, "infEvento", Id=f"EVT{pedido[0].get('Id')[3:]}001")
		for nome, valor in (
			("verAplic", autorizadores.VERSAO_SIMULADOR), ("ambGer", 2), ("nSeqEvento", "001"),
			("dhProc", datetime.now().astimezone().replace(microsecond=0).isoformat()), ("nDFSe", 1),
		):  # fmt: skip
			_el(inf, nome, valor)
		inf.append(pedido)
		return etree.tostring(raiz).decode()

	def no_convenio(self, emitente, cod_mun, simples):
		escolhida = frappe.db.get_value(
			"Resposta do Simulador", {"parent": adaptadores.CONFIG, "integracao": self.integracao}, "resposta"
		)
		return escolhida != FORA

	def aliquota(self, emitente, cod_mun, servico, competencia):
		return self.aliquota_iss


# --- adaptador real: REST com TLS mútuo e o A1 do emitente (Manual dos Contribuintes, APIs, v1.2) ---


# Os endereços que os manuais publicam (item 1.5 e 1.6 da API do Emissor Público, v1.3), sem o "/docs/index" do
# Swagger, e os parâmetros municipais de produção, da lista em gov.br/nfse (apis-prod-restrita-e-producao).
ENDERECOS = {
	"emissor_nacional_url_homologacao": "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional",
	"emissor_nacional_parametros_url_homologacao": "https://adn.producaorestrita.nfse.gov.br/parametrizacao",
	"emissor_nacional_url_producao": "https://sefin.nfse.gov.br/v2",  # o Ambiente 2, do leiaute 1.02 do XSD
	"emissor_nacional_parametros_url_producao": "https://adn.nfse.gov.br/parametrizacao",
	"calculadora_url": tributos.CALCULADORA_PILOTO,
}


def enderecos_padrao():
	"""Preenche os endereços publicados que ainda estiverem vazios. Roda no install e no migrate."""
	vazios = {c: v for c, v in ENDERECOS.items() if not frappe.db.get_single_value(adaptadores.CONFIG, c)}
	if vazios:
		frappe.db.set_single_value(adaptadores.CONFIG, vazios)


def _gzip_b64(xml):
	return base64.b64encode(gzip.compress(xml.encode() if isinstance(xml, str) else xml)).decode()


def _ler(recebido):
	"""(o XML, a raiz dele) do gzip em base64 que a Sefin devolveu, ou (None, None) se veio cortado ou não é XML."""
	try:
		xml = gzip.decompress(base64.b64decode(recebido)).decode()
		return xml, etree.fromstring(xml.encode(), autorizadores.PARSER_SEGURO)
	except (ValueError, OSError, EOFError, zlib.error, etree.XMLSyntaxError):
		return None, None


def _gerada(nfse, dados):
	"""O XML da NFS-e `nfse` como a Sefin devolveu, ou None. Não derruba a autorização: a nota já existe lá, e
	emissao.buscar_protocolo pede o XML de novo. Aqui não se valida no XSD, para um leiaute novo não impedir a guarda legal."""
	if not dados.get("nfseXmlGZipB64"):
		return None
	xml, raiz = _ler(dados["nfseXmlGZipB64"])
	inf = None if raiz is None else raiz.find("{*}infNFSe")
	if inf is None or inf.get("Id") != f"NFS{nfse}":
		frappe.log_error("NFS-e: o XML devolvido não é o da nota gerada")
		return None
	return xml


class EmissorNacional(autorizadores.AutorizadorReal):
	"""Fala com a Sefin Nacional. Sem resposta, erro de rede ou HTTP 5xx: SemResposta (consulte antes de
	reenviar). Os endereços vêm da Configuração do Emissor, um por ambiente.

	Campos, formatos e recusas conferidos no Swagger oficial (Sefin e parâmetros municipais) e em respostas reais, em
	31/12/2026.
	"""

	tipo = "NFS-e"

	def __init__(self, integracao, url=None):
		super().__init__(integracao)
		if url:
			self.url = url.rstrip("/")

	url = cached_property(lambda self: self._endereco("url"))
	url_parametros = cached_property(lambda self: self._endereco("parametros_url"))

	def _endereco(self, qual):
		sufixo = "producao" if self.tp_amb == 1 else "homologacao"
		return (frappe.db.get_single_value(adaptadores.CONFIG, f"emissor_nacional_{qual}_{sufixo}") or "").rstrip("/")

	@classmethod
	def pendencias(cls, config):
		producao = config.get("ambiente") == "Produção"
		sufixo = "producao" if producao else "homologacao"
		faltas = []
		if not config.get(f"emissor_nacional_url_{sufixo}"):
			faltas.append(_("Emissor Nacional: falta o endereço do ambiente escolhido"))
		if not config.get(f"emissor_nacional_parametros_url_{sufixo}"):
			faltas.append(
				_("Emissor Nacional: falta o endereço dos parâmetros municipais (ADN) de produção")
				if producao
				else _("Emissor Nacional: falta o endereço dos parâmetros municipais (ADN) do ambiente escolhido")
			)
		return faltas

	def autorizar(self, chave, xml):
		status, dados = self._json("POST", "/nfse", self._certificado(chave), {"dpsXmlGZipB64": _gzip_b64(xml)})
		if status in (200, 201) and dados.get("chaveAcesso"):
			_xml, raiz = _ler(dados.get("nfseXmlGZipB64") or "")
			dps = None if raiz is None else raiz.find(".//{*}infDPS")
			if dps is not None and dps.get("Id") != f"DPS{chave}":  # a nota de outra DPS não é esta: a consulta diz qual é
				frappe.log_error("NFS-e: a resposta traz a nota de outra DPS")
				raise SemResposta(chave)
			return Resposta(*GERADA, dados["chaveAcesso"], _gerada(dados["chaveAcesso"], dados))
		return self._recusa(chave, status, dados)

	def registrar_evento(self, chave, evento, xml):
		nfse = _nfse(chave)
		corpo = {"pedidoRegistroEventoXmlGZipB64": _gzip_b64(xml)}
		status, dados = self._json("POST", f"/nfse/{nfse}/eventos", self._certificado(chave), corpo)
		if status in (200, 201) and dados.get("eventoXmlGZipB64"):
			return _cancelada(nfse, _ler(dados["eventoXmlGZipB64"])[0])
		return self._recusa(chave, status, dados)

	def consultar_evento(self, chave):
		"""O cancelamento já registrado, ou None. Sem o XML na resposta também é None: pedir de novo não duplica,
		porque o evento é único e a Sefin recusa o segundo (E0840)."""
		nfse = _nfse(chave)
		status, dados = self._json("GET", f"/nfse/{nfse}/eventos/{CANCELAMENTO}/1", self._certificado(chave))
		if status == 200 and dados.get("eventoXmlGZipB64"):
			return _cancelada(nfse, _ler(dados["eventoXmlGZipB64"])[0])
		if status != 404:
			frappe.log_error(f"NFS-e: consulta do evento HTTP {status}", autorizadores.resumo_json(dados))
		if status >= 500:  # sem saber se já cancelou, não pede de novo
			raise SemResposta(chave)
		return None

	def _recusa(self, chave, status, dados):
		"""A recusa da Sefin Nacional; qualquer outra coisa fora do esperado conta como sem resposta."""
		erros = dados.get("erros") or [e for e in [dados.get("erro")] if e]  # no POST /nfse é lista; no resto, um objeto
		if 400 <= status < 500 and erros:
			textos = [" ".join(t for t in (e.get("descricao"), e.get("complemento")) if t) for e in erros]
			outros = [f"{e.get('codigo')}: {texto}" for e, texto in zip(erros[1:], textos[1:], strict=True)]
			return Resposta(str(erros[0].get("codigo") or status), "; ".join([textos[0], *outros]))
		frappe.log_error(f"NFS-e: Emissor Nacional HTTP {status}", autorizadores.resumo_json(dados))
		raise SemResposta(chave)

	def consultar(self, chave):
		par = self._certificado(chave)
		status, _dados = self._json("HEAD", f"/dps/DPS{chave}", par)
		if status == 404:
			return Resposta(NAO_CONSTA, _(NAO_GERADA))
		status, dados = self._json("GET", f"/dps/DPS{chave}", par)
		if status != 200 or not dados.get("chaveAcesso"):
			raise SemResposta(chave)
		nfse = dados["chaveAcesso"]  # a consulta pela DPS só dá a chave; o XML vem por GET /nfse/{chaveAcesso} (item 1.3)
		try:
			_status, dados = self._json("GET", f"/nfse/{nfse}", par)
		except SemResposta:  # a nota existe: sai autorizada, e emissao.buscar_protocolo pede o XML depois
			dados = {}
		return Resposta(*GERADA, nfse, _gerada(nfse, dados))

	def no_convenio(self, emitente, cod_mun, simples):
		status, dados = self._parametros(f"/{cod_mun}/convenio", self._carregar(emitente, cod_mun))
		if status == 404:
			return False
		if status != 200:
			raise SemResposta(cod_mun)
		# Sem convênio (404) ninguém emite, nem o Simples: a exceção da E0037 é só para os códigos 99.
		# Os campos valem 1 (sim), 0 (não) ou -1, que o contrato não explica: na situação, só o 0 barra.
		convenio = dados.get("parametrosConvenio") or {}
		return simples or (convenio.get("aderenteEmissorNacional") == 1 and convenio.get("situacaoEmissaoPadraoContribuintesRFB") != 0)

	def aliquota(self, emitente, cod_mun, servico, competencia):
		codigo = f"{servico[:2]}.{servico[2:4]}.{servico[4:]}.000"  # nove dígitos; 000: sem desdobramento do município
		recurso = f"/{cod_mun}/{codigo}/{competencia.isoformat()}/aliquota"
		status, dados = self._parametros(recurso, self._carregar(emitente, cod_mun))
		if status not in (200, 404):
			raise SemResposta(cod_mun)
		linha = next(iter((dados.get("aliquotas") or {}).get(codigo) or []), {})
		return None if linha.get("Aliq") is None else Decimal(str(linha["Aliq"]))

	def testar(self):
		"""Convênio de Brasília com o A1 do Emitente de teste da plataforma."""
		try:
			status, dados = self._parametros("/5300108/convenio", carregar_a1("plataforma"))
		except SemResposta:
			return _("Emissor Nacional: não respondeu. O detalhe ficou no Error Log.")
		return _("Emissor Nacional: HTTP {0}, convênio de Brasília: {1}").format(
			status, _("sim") if (dados.get("parametrosConvenio") or {}).get("aderenteEmissorNacional") == 1 else _("não")
		)

	def fora(self):
		"""O Testar não falha quando o Emissor Nacional não responde: só diz. O alerta (#73) precisa da falha."""
		try:
			self._parametros("/5300108/convenio", carregar_a1("plataforma"))
		except SemResposta:
			return [_("Emissor Nacional: não respondeu")]
		return []

	# --- por dentro ---

	def _carregar(self, emitente, cod_mun):
		return caminho.do(emitente).abrir(f"Parâmetros municipais {cod_mun}")

	def _parametros(self, recurso, par):
		if not self.url_parametros:
			frappe.throw(_("Falta o endereço dos parâmetros municipais (ADN) na Configuração do Emissor."))
		return self._json("GET", recurso, par, base=self.url_parametros)

	def _json(self, metodo, recurso, par, corpo=None, base=None):
		"""(status HTTP, JSON da resposta ou {}). Sem resposta: SemResposta."""
		if not (base or self.url):
			frappe.throw(_("Falta o endereço do Emissor Nacional na Configuração do Emissor."))
		url = urlsplit(base or self.url)
		conexao = http.client.HTTPSConnection(url.hostname, url.port, timeout=self.tempo, context=self._tls(*par))
		cabecalho = {"Accept": "application/json", **({"Content-Type": "application/json"} if corpo else {})}
		try:
			conexao.request(metodo, url.path + recurso, corpo and json.dumps(corpo).encode(), cabecalho)
			resposta = conexao.getresponse()
			conteudo = resposta.read()
		except (OSError, http.client.HTTPException) as erro:
			frappe.log_error(f"NFS-e: Emissor Nacional {metodo} {recurso} sem resposta", repr(erro))
			raise SemResposta(recurso) from erro
		finally:
			conexao.close()
		if resposta.status >= 500:
			frappe.log_error(f"NFS-e: Emissor Nacional HTTP {resposta.status}", f"{len(conteudo)} bytes")
			raise SemResposta(recurso)
		try:
			return resposta.status, json.loads(conteudo) if conteudo else {}
		except ValueError:
			return resposta.status, {}
