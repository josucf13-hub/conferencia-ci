"""O adaptador real dos autorizadores (#55) contra um servidor HTTPS local com TLS mútuo, certificado
fictício e respostas no formato oficial (validadas nos XSD de rota/emissor/xsd/). Nunca a SEFAZ.

O ambiente fica em Homologação e a tabela Autorizador aponta para o servidor local: o Emissor escolhe a
classe pelo registro do #75, como faria de verdade.
"""

import base64
import datetime
import gzip
import io
import ipaddress
import os
import ssl
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import quote

import frappe
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from cryptography.x509.oid import NameOID
from frappe.tests import IntegrationTestCase
from lxml import etree

from rota.emissor import autorizadores, correcao, dfe, emissao, eventos, homologacao, rejeicoes, test_eventos
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_varias_coletas import dois_compradores_em_uberlandia
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import enviar_a1, pendencias
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.tests.certificados import CONFIG, OID_CNPJ, cadeia, gerar_a1
from rota.tests.escritas import aparece

SOAP = "http://www.w3.org/2003/05/soap-envelope"
CTE = "cte-nt2026005-sn-1.01/"
MDFE = "mdfe-300b-nt2025001-1.04/"
# serviço no endereço: (tipo, XSD do pedido, XSD do retorno)
SERVICOS = {
	"CTeRecepcaoSincV4": ("CT-e", CTE + "cte_v4.00.xsd", CTE + "retCTe_v4.00.xsd"),
	"CTeRecepcaoSimpV4": ("CT-e", CTE + "cteSimp_v4.00.xsd", CTE + "retCTeSimp_v4.00.xsd"),
	"CTeConsultaV4": ("CT-e", CTE + "consSitCTe_v4.00.xsd", CTE + "retConsSitCTe_v4.00.xsd"),
	"CTeStatusServicoV4": ("CT-e", CTE + "consStatServCTe_v4.00.xsd", CTE + "retConsStatServCTe_v4.00.xsd"),
	"MDFeRecepcaoSinc": ("MDF-e", MDFE + "mdfe_v3.00.xsd", MDFE + "retMDFe_v3.00.xsd"),
	"MDFeConsulta": ("MDF-e", MDFE + "consSitMDFe_v3.00.xsd", MDFE + "retConsSitMDFe_v3.00.xsd"),
	"MDFeStatusServico": ("MDF-e", MDFE + "consStatServMDFe_v3.00.xsd", MDFE + "retConsStatServMDFe_v3.00.xsd"),
	"CTeRecepcaoEventoV4": ("CT-e", CTE + "eventoCTe_v4.00.xsd", CTE + "retEventoCTe_v4.00.xsd"),
	"MDFeRecepcaoEvento": ("MDF-e", MDFE + "eventoMDFe_v3.00.xsd", MDFE + "retEventoMDFe_v3.00.xsd"),
}
NS = {"CT-e": dfe.NS_CTE, "MDF-e": dfe.NS_MDFE}
OUTRA_CHAVE = "52270111222333000181570010000000991000000990"


def cadeia_do_servidor():
	"""(raiz em PEM, arquivo PEM com certificado, cadeia e chave) do servidor 127.0.0.1. Com AKI e SKI,
	que o ssl do Python 3.13+ exige na verificação estrita, como os certificados ICP-Brasil têm."""
	agora = datetime.datetime.now(datetime.UTC)

	def emitir(nome, chave, emissor, chave_emissor, ac):
		construtor = (
			x509.CertificateBuilder()
			.subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nome)]))
			.issuer_name(emissor.subject if emissor else x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nome)]))
			.public_key(chave.public_key())
			.serial_number(x509.random_serial_number())
			.not_valid_before(agora - datetime.timedelta(days=1))
			.not_valid_after(agora + datetime.timedelta(days=30))
			.add_extension(x509.BasicConstraints(ca=ac, path_length=None), critical=True)
			.add_extension(x509.SubjectKeyIdentifier.from_public_key(chave.public_key()), critical=False)
			.add_extension(
				x509.AuthorityKeyIdentifier.from_issuer_public_key(chave_emissor.public_key()), critical=False
			)
		)
		if ac:
			uso = x509.KeyUsage(False, False, False, False, False, True, True, False, False)
		else:
			uso = x509.KeyUsage(True, False, True, False, False, False, False, False, False)
			construtor = construtor.add_extension(
				x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False
			).add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
		return construtor.add_extension(uso, critical=True).sign(chave_emissor, hashes.SHA256())

	chave_raiz = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	raiz = emitir("RAIZ FICTICIA DO AUTORIZADOR", chave_raiz, None, chave_raiz, True)
	chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	cert = emitir("autorizador ficticio", chave, raiz, chave_raiz, False)
	caminho = os.path.join(tempfile.mkdtemp(), "servidor.pem")
	with open(caminho, "wb") as arquivo:
		arquivo.write(cert.public_bytes(Encoding.PEM))
		arquivo.write(chave.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
	return raiz.public_bytes(Encoding.PEM).decode(), caminho


def _retorno(tipo, servico, cstat, motivo, chave=None, protocolo=None):
	"""O XML de retorno no formato do MOC, já validado no XSD oficial."""
	ns, versao = NS[tipo], "4.00" if tipo == "CT-e" else "3.00"
	p = "CTe" if tipo == "CT-e" else "MDFe"
	agora = "2026-12-23T10:00:00-03:00"

	def el(pai, nome, texto=None, **atributos):
		filho = etree.SubElement(pai, f"{{{ns}}}{nome}", atributos)
		filho.text = texto
		return filho

	def prot(pai):
		inf = el(el(pai, f"prot{p}", versao=versao), "infProt")
		for nome, valor in (("tpAmb", "2"), ("verAplic", "RS20261223"), (f"ch{p}", chave), ("dhRecbto", agora)):
			el(inf, nome, valor)
		if protocolo:
			el(inf, "nProt", protocolo)
			el(inf, "digVal", base64.b64encode(b"0" * 20).decode())
		el(inf, "cStat", cstat)
		el(inf, "xMotivo", motivo)

	if servico.endswith(("RecepcaoSincV4", "RecepcaoSimpV4", "RecepcaoSinc")):
		raiz = etree.Element(f"{{{ns}}}ret{p}{'Simp' if 'Simp' in servico else ''}", versao=versao, nsmap={None: ns})
		el(raiz, "tpAmb", "2")
		el(raiz, "cUF", chave[:2])
		el(raiz, "verAplic", "RS20261223")
		el(raiz, "cStat", cstat)
		el(raiz, "xMotivo", motivo)
		if protocolo or cstat in ("539", "611"):  # recebido e processado: o resultado vem no protocolo
			prot(raiz)
	elif "Consulta" in servico:
		raiz = etree.Element(f"{{{ns}}}retConsSit{p}", versao=versao, nsmap={None: ns})
		for nome, valor in (("tpAmb", "2"), ("verAplic", "RS20261223"), ("cStat", cstat), ("xMotivo", motivo)):
			el(raiz, nome, valor)
		el(raiz, "cUF", chave[:2])
		if protocolo:
			prot(raiz)
			raiz.find(f".//{{{ns}}}infProt/{{{ns}}}cStat").text = "100"
	elif "Evento" in servico:
		raiz = etree.Element(f"{{{ns}}}retEvento{p}", versao=versao, nsmap={None: ns})
		inf = el(raiz, "infEvento")
		for nome, valor in (("tpAmb", "2"), ("verAplic", "RS20261223"), ("cOrgao", chave[:2]), ("cStat", cstat), ("xMotivo", motivo)):
			el(inf, nome, valor)
		if protocolo:
			for nome, valor in (
				(f"ch{p}", chave), ("tpEvento", "110111"), ("xEvento", "Cancelamento"), ("nSeqEvento", "1"),
				("dhRegEvento", agora), ("nProt", protocolo),
			):
				el(inf, nome, valor)
	else:
		raiz = etree.Element(f"{{{ns}}}retConsStatServ{p}", versao=versao, nsmap={None: ns})
		for nome, valor in (("tpAmb", "2"), ("verAplic", "RS20261223"), ("cStat", cstat), ("xMotivo", motivo)):
			el(raiz, nome, valor)
		el(raiz, "cUF", "43")
		el(raiz, "dhRecbto", agora)
	validar_xml(etree.tostring(raiz), SERVICOS[servico][2])
	return raiz


class Autorizador(BaseHTTPRequestHandler):
	"""O autorizador de mentira: guarda o que recebeu e responde pelo roteiro do teste."""

	def log_message(self, *args):
		pass

	def do_GET(self):
		servico = self.path.split("/")[-1].removesuffix("?wsdl")
		tipo = SERVICOS[servico][0]
		ns = f"http://www.portalfiscal.inf.br/{tipo.replace('-', '').lower()}/wsdl/{servico}"
		corpo = f'<definitions xmlns="http://schemas.xmlsoap.org/wsdl/" targetNamespace="{ns}"/>'.encode()
		self._responder(200, corpo, "text/xml")

	def do_POST(self):
		servico = self.path.split("/")[-1]
		tipo, xsd_pedido, _xsd = SERVICOS[servico]
		envelope = etree.fromstring(self.rfile.read(int(self.headers["Content-Length"])))
		dados = envelope.find(f"{{{SOAP}}}Body")[0]
		recepcao = servico.endswith(("RecepcaoSincV4", "RecepcaoSimpV4", "RecepcaoSinc"))
		pedido = etree.fromstring(gzip.decompress(base64.b64decode(dados.text))) if recepcao else dados[0]
		validar_xml(etree.tostring(pedido), xsd_pedido)
		assert not recepcao or pedido.findtext(".//{*}ide/{*}tpAmb") == "2"  # o endereço de homologação só recebe XML de homologação (252)
		ns = NS[tipo]
		if recepcao:
			chave = pedido[0].get("Id")[-44:]  # infCte ou infMDFe (o MDF-e também leva o chCTe)
		else:
			chave = pedido.findtext(f".//{{{ns}}}chCTe") or pedido.findtext(f".//{{{ns}}}chMDFe")
		self.server.recebidos.append({
			"servico": servico, "chave": chave, "cnpj": self._cnpj_do_cliente(), "dados": dados,
			"tipo": self.headers["Content-Type"],
		})  # fmt: skip
		passo = self.server.roteiro.get(servico, [("ok",)])
		acao = passo.pop(0) if len(passo) > 1 else passo[0]
		if acao[0] == "http500":  # o servidor fora devolve a página de erro com o XML que recebeu
			return self._responder(500, b"<cStat>999</cStat><xMotivo>Erro interno</xMotivo>" + etree.tostring(pedido), "text/xml")
		ret = self._ret(servico, tipo, chave, ("ok",) if acao[0] in ("demorar", "cortada", "pagina", "outra chave") else acao)
		if acao[0] == "demorar":  # autorizou, mas a resposta chega depois que o cliente desistiu
			time.sleep(acao[1])
		corpo = etree.tostring(
			etree.fromstring(
				f'<soap12:Envelope xmlns:soap12="{SOAP}"><soap12:Body><r xmlns="{dados.nsmap[None]}"/></soap12:Body>'
				"</soap12:Envelope>"
			)
		)
		raiz = etree.fromstring(corpo)
		raiz[0][0].append(ret)
		conteudo = etree.tostring(raiz)
		if acao[0] == "cortada":  # a SEFAZ autorizou, e o que chegou parou no meio
			conteudo = conteudo[: len(conteudo) // 2]
		elif acao[0] == "pagina":  # o proxy da SEFAZ devolve a página de aviso com HTTP 200
			conteudo = b"<html><body><p>Servico indisponivel<br></body></html>"
		elif acao[0] == "outra chave":  # a resposta do pedido de outra pessoa
			conteudo = conteudo.replace(chave.encode(), OUTRA_CHAVE.encode())
		self._responder(200, conteudo, "application/soap+xml; charset=utf-8")

	def _ret(self, servico, tipo, chave, acao):
		autorizados = self.server.autorizados
		if acao[0] == "codigo":
			return _retorno(tipo, servico, *acao[1:], chave)
		if "Evento" in servico:
			if acao[0] == "rejeitar":
				return _retorno(tipo, servico, "220", "Rejeição: Prazo de Cancelamento Superior ao Previsto na Legislação", chave)
			self.server.eventos.append((tipo, chave))
			return _retorno(tipo, servico, "135", emissao.TIPOS[tipo]["moc"]["evento"], chave, f"2{len(self.server.eventos):014d}")
		if "Status" in servico:
			return _retorno(tipo, servico, "107", "Serviço em Operação")
		if "Consulta" in servico:
			if chave in autorizados:
				return _retorno(tipo, servico, "100", emissao.TIPOS[tipo]["moc"]["autorizado"], chave, autorizados[chave])
			return _retorno(tipo, servico, "217", emissao.TIPOS[tipo]["moc"]["nao_consta"], chave)
		if acao[0] == "rejeitar":
			return _retorno(tipo, servico, *emissao.TIPOS[tipo]["moc"]["duplicidade"], chave)
		if chave in autorizados:
			return _retorno(tipo, servico, "204", "Rejeição: Duplicidade de " + tipo.replace("-", ""), chave)
		autorizados[chave] = f"1{len(autorizados):014d}"
		return _retorno(tipo, servico, "100", emissao.TIPOS[tipo]["moc"]["autorizado"], chave, autorizados[chave])

	def _cnpj_do_cliente(self):
		der = self.connection.getpeercert(binary_form=True)
		san = x509.load_der_x509_certificate(der).extensions.get_extension_for_class(x509.SubjectAlternativeName)
		valor = next(o.value for o in san.value if isinstance(o, x509.OtherName) and o.type_id == OID_CNPJ)
		return valor[2:].decode()

	def _responder(self, status, corpo, tipo):
		self.send_response(status)
		self.send_header("Content-Type", tipo)
		self.send_header("Content-Length", str(len(corpo)))
		self.end_headers()
		self.wfile.write(corpo)


class PedeDepois(Autorizador):
	"""Como o IIS no TLS 1.3 com o certificado exigido só no endereço do serviço: pede depois do handshake (RFC 8446, 4.6.2)."""

	def do_POST(self):
		try:
			self.connection.verify_client_post_handshake()
		except ssl.SSLError:  # o cliente não avisou no handshake que responde a esse pedido
			return self._responder(403, b"", "text/html")
		self.rfile = io.BytesIO(self.rfile.read(int(self.headers["Content-Length"])))
		self.connection.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")  # o pedido do certificado vai junto
		self.connection.settimeout(0.5)
		try:
			self.connection.recv(1)  # só chega o certificado, que não é dado do HTTP
		except TimeoutError:
			pass
		self.connection.settimeout(None)
		super().do_POST()


class Servidor:
	"""Mixin: o autorizador local com TLS mútuo (exige o certificado do cliente, da AC fictícia)."""

	atendente, pede_depois = Autorizador, False

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		raiz, ac, _chave = cadeia()
		contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
		contexto.minimum_version = ssl.TLSVersion.TLSv1_2
		cls.raiz_do_servidor, arquivo = cadeia_do_servidor()
		contexto.load_cert_chain(arquivo)
		contexto.verify_mode = ssl.CERT_REQUIRED
		contexto.load_verify_locations(cadata=(raiz.public_bytes(Encoding.PEM) + ac.public_bytes(Encoding.PEM)).decode())
		contexto.post_handshake_auth = cls.pede_depois
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), cls.atendente)
		cls.servidor.socket = contexto.wrap_socket(cls.servidor.socket, server_side=True)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
		cls.url = f"https://127.0.0.1:{cls.servidor.server_address[1]}"

	@classmethod
	def tearDownClass(cls):
		cls.servidor.shutdown()
		cls.servidor.server_close()
		super().tearDownClass()

	def apontar_para_o_servidor(self):
		self.servidor.recebidos, self.servidor.roteiro, self.servidor.autorizados = [], {}, {}
		self.servidor.eventos = []
		self.enderecos = frappe.get_all("Autorizador", fields=["name", "url_homologacao"])
		for linha in self.enderecos:
			frappe.db.set_value("Autorizador", linha.name, "url_homologacao", f"{self.url}/{quote(linha.name)}/{{servico}}")
		self.confiar_no_servidor()
		frappe.db.set_single_value(CONFIG, "ambiente", "Homologação")
		frappe.db.commit()  # nosemgrep
		self.addCleanup(self.voltar_ao_simulado)
		# Só os autorizadores saem do Simulado: LCR, cifra e o resto continuam nos falsos do #75.
		so_autorizadores = {
			integracao: amb if integracao.startswith("autorizador_") else {**amb, "Homologação": amb["Simulado"]}
			for integracao, amb in adaptadores.integracoes().items()
		}
		registro = patch.object(adaptadores, "integracoes", return_value=so_autorizadores)
		registro.start()
		self.addCleanup(registro.stop)

	def confiar_no_servidor(self):
		"""Raízes da Configuração: a ICP-Brasil fictícia (dos A1) e a do servidor local."""
		frappe.db.set_single_value(CONFIG, "raizes_icp_brasil", cadeia()[0].public_bytes(Encoding.PEM).decode() + self.raiz_do_servidor)

	def voltar_ao_simulado(self):
		frappe.db.rollback()
		for linha in self.enderecos:
			frappe.db.set_value("Autorizador", linha.name, "url_homologacao", linha.url_homologacao)
		frappe.db.set_single_value(CONFIG, "ambiente", "Simulado")
		frappe.db.commit()  # nosemgrep

	def recebidos(self, servico):
		return [r for r in self.servidor.recebidos if r["servico"] == servico]


class TestAutorizadorReal(Servidor, Emissao):
	def setUp(self):
		super().setUp()
		self.apontar_para_o_servidor()

	def test_em_homologacao_a_nota_sai_por_soap_com_tls_mutuo_e_o_a1_do_emitente(self):
		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		cte, mdfe = self.documento(nota, "CT-e"), self.documento(nota, "MDF-e")
		self.assertEqual((cte.cstat, mdfe.cstat), ("100", "100"))
		self.assertEqual(cte.protocolo, self.servidor.autorizados[cte.chave])
		for documento, leiaute in ((cte, dfe.CTE), (mdfe, dfe.MDFE)):
			self.conferir_proc(documento, leiaute)
		# GO não tem autorizador próprio: o CT-e vai à SVRS; o MDF-e, sempre à SVRS.
		[envio_cte] = self.recebidos("CTeRecepcaoSincV4")
		[envio_mdfe] = self.recebidos("MDFeRecepcaoSinc")
		emitente = self.emitente()
		self.assertEqual((envio_cte["chave"], envio_cte["cnpj"]), (cte.chave, emitente.cnpj))
		self.assertEqual((envio_mdfe["chave"], envio_mdfe["cnpj"]), (mdfe.chave, emitente.cnpj))
		self.assertEqual(envio_cte["dados"].tag, "{http://www.portalfiscal.inf.br/cte/wsdl/CTeRecepcaoSincV4}cteDadosMsg")
		self.assertIn("application/soap+xml", envio_cte["tipo"])
		self.assertIn('action="http://www.portalfiscal.inf.br/cte/wsdl/CTeRecepcaoSincV4/cteRecepcao"', envio_cte["tipo"])
		# Na homologação, o nome do remetente é o exigido pela regra 646 do MOC.
		self.assertIn(dfe.NOME_HOMOLOGACAO, cte.xml)

	def test_o_simplificado_vai_no_servico_dele_e_o_resto_e_igual(self):
		nota = self.emitir_e_processar(self.nova_nota(**dois_compradores_em_uberlandia(simplificado=1)))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		cte = self.documento(nota, "CT-e")
		[envio] = self.recebidos("CTeRecepcaoSimpV4")
		self.assertEqual((envio["chave"], self.recebidos("CTeRecepcaoSincV4")), (cte.chave, []))
		self.assertIn('action="http://www.portalfiscal.inf.br/cte/wsdl/CTeRecepcaoSimpV4/cteRecepcaoSimp"', envio["tipo"])
		self.conferir_proc(cte, dfe.CTE)  # cteSimpProc no XSD oficial
		self.assertIn("<cteSimpProc ", dfe.proc(dfe.CTE, cte.xml, cte.protocolo_xml))
		self.assertEqual(etree.fromstring(cte.xml).findtext(".//{*}toma/{*}xNome"), dfe.NOME_HOMOLOGACAO)  # regra G002, 938

	def test_o_qrcode_aponta_para_o_endereco_do_portal(self):
		# Copiados de dfe-portal.svrs.rs.gov.br, CTe/Servicos e MDFe/Servicos, em 31/12/2026: homologação e produção (regras G213, G118 e F115).
		svrs, sp = "https://dfe-portal.svrs.rs.gov.br/cte/qrCode", "nfe.fazenda.sp.gov.br/CTeConsulta/qrCode"
		mg = "https://portalcte.fazenda.mg.gov.br/portalcte/sistema/qrcode.xhtml"
		portal = {
			"MT": ("https://homologacao.sefaz.mt.gov.br/cte/qrcode", "https://www.sefaz.mt.gov.br/cte/qrcode"),
			"MS": ("http://www.dfe.ms.gov.br/cte/qrcode",) * 2, "MG": (mg, mg), "PR": ("http://www.fazenda.pr.gov.br/cte/qrcode",) * 2,
			"SP": (f"https://homologacao.{sp}", f"https://{sp}"), "PE": (f"https://homologacao.{sp}", f"https://{sp}"), "GO": (svrs, svrs), "RS": (svrs, svrs),
		}  # fmt: skip
		for uf, enderecos in portal.items():
			self.assertEqual(tuple(autorizadores.url_qrcode("CT-e", uf, a) for a in (2, 1)), enderecos, uf)
			self.assertEqual(autorizadores.url_qrcode("MDF-e", uf, 1), "https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode")

	def test_em_mato_grosso_o_simplificado_tem_outro_caminho(self):
		"""Portal da SVRS e Portal Nacional do CT-e, conferidos em 30/12/2026: o resto fica em ctews2, e ele, em cte-ws."""
		frappe.db.set_value("Autorizador", "MT", "url_homologacao", autorizadores.TABELA["MT"][4])
		real = autorizadores.AutorizadorCTe("autorizador_cte")
		self.assertTrue(real._url("MT", "CTeRecepcaoSimpV4").endswith("/cte-ws/services/CTeRecepcaoSimpV4"))
		self.assertTrue(real._url("MT", "CTeRecepcaoSincV4").endswith("/ctews2/services/CTeRecepcaoSincV4"))

	def test_sem_resposta_consulta_pela_chave_e_nao_reenvia_o_que_ja_foi_autorizado(self):
		self.servidor.roteiro["CTeRecepcaoSincV4"] = [("demorar", 1.5), ("ok",)]
		with patch.object(autorizadores.AutorizadorCTe, "tempo", 0.5):
			nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(len(self.recebidos("CTeRecepcaoSincV4")), 1)
		self.assertEqual(len(self.recebidos("CTeConsultaV4")), 1)
		self.assertEqual(self.documento(nota, "CT-e").envios, 1)
		self.conferir_proc(self.documento(nota, "CT-e"), dfe.CTE)  # o protCTe veio do retConsSitCTe

	def test_resposta_que_nao_da_para_ler_ou_de_outro_documento_vale_como_falta_de_resposta(self):
		"""Cortada, página no lugar do XML ou a de outra chave: o CT-e pode estar autorizado, e a consulta é que diz."""
		for acao in ("cortada", "pagina", "outra chave"):
			with self.subTest(acao=acao):
				self.servidor.roteiro["CTeRecepcaoSincV4"] = [(acao,), ("ok",)]
				antes = len(self.recebidos("CTeRecepcaoSincV4"))
				nota = self.emitir_e_processar(self.nova_nota())

				cte = self.documento(nota, "CT-e")
				self.assertEqual((nota.situacao, cte.protocolo), ("Autorizada", self.servidor.autorizados[cte.chave]), nota.motivo_situacao)
				self.assertNotIn(OUTRA_CHAVE, cte.protocolo_xml)
				self.assertEqual(len(self.recebidos("CTeRecepcaoSincV4")) - antes, 1)
				self.viagem_acabou(nota.name)

	def test_consulta_que_nao_da_para_ler_deixa_a_nota_esperando(self):
		self.servidor.roteiro.update({"CTeRecepcaoSincV4": [("cortada",), ("ok",)], "CTeConsultaV4": [("cortada",), ("outra chave",), ("ok",)]})
		nota = self.emitir_e_processar(self.nova_nota())
		for _vez in range(2):
			self.assertEqual((nota.situacao, self.documento(nota, "CT-e").situacao), ("Emitindo", "Enviado"), nota.motivo_situacao)
			self.como(self.eu, emissao.processar, nota.name)
			nota.reload()
		self.assertEqual((nota.situacao, self.documento(nota, "CT-e").envios), ("Autorizada", 1), nota.motivo_situacao)

	def test_evento_com_resposta_cortada_ou_de_outro_documento_e_falta_de_resposta(self):
		nota = self.emitir_e_processar(self.nova_nota())
		for acao in ("cortada", "outra chave"):
			self.servidor.roteiro["CTeRecepcaoEventoV4"] = [(acao,)]
			with self.subTest(acao=acao), self.assertRaises(autorizadores.SemResposta):
				self.como(self.eu, eventos.anotar_evento, nota, self.documento(nota, "CT-e"), "Cancelar", {"justificativa": "a carga não embarcou no dia"})

	def test_consulta_que_nao_fala_do_documento_nao_e_resposta_final(self):
		"""108 e 109 (MOC, grupo B), ou qualquer recusa da própria consulta: o CT-e pode estar autorizado, e a Nota não se abre."""
		for codigo in ("108", "109", "656"):
			with self.subTest(codigo=codigo):
				self.servidor.roteiro.update({
					"CTeRecepcaoSincV4": [("demorar", 1.5), ("ok",)], "CTeConsultaV4": [("codigo", codigo, "Serviço Paralisado"), ("ok",)],
				})  # fmt: skip
				with patch.object(autorizadores.AutorizadorCTe, "tempo", 0.5):
					nota = self.emitir_e_processar(self.nova_nota())
				cte = self.documento(nota, "CT-e")
				self.assertEqual((nota.situacao, cte.situacao), ("Emitindo", "Enviado"), nota.motivo_situacao)

				self.como(self.eu, emissao.processar, nota.name)
				nota.reload()
				depois = self.documento(nota, "CT-e")
				self.assertEqual((nota.situacao, depois.xml, depois.envios), ("Autorizada", cte.xml, 1), nota.motivo_situacao)
				self.viagem_acabou(nota.name)

	def test_numero_que_ja_e_de_outro_documento_vira_recusa_e_nao_espera_sem_fim(self):
		"""216 e 600 na consulta (MOC: L05 e L06 no CT-e, G05 e G06 no MDF-e): o número é de outro documento. Este não
		existe lá, e o reenvio traz a recusa 539, que a Nota explica."""
		for codigo in ("216", "600"):
			with self.subTest(codigo=codigo):
				self.servidor.roteiro.update({
					"CTeRecepcaoSincV4": [("cortada",), ("codigo", "539", "Rejeição: Duplicidade de CT-e, com diferença na Chave de Acesso")],
					"CTeConsultaV4": [("codigo", codigo, "Rejeição: Chave de Acesso difere da existente em BD")],
				})  # fmt: skip
				nota = self.emitir_e_processar(self.nova_nota())
				self.assertEqual((nota.situacao, nota.motivo_cstat), ("Rejeitada", "539"), nota.motivo_situacao)

	def test_pergunta_do_desacordo_com_a_sefaz_parada_pede_para_tentar_de_novo(self):
		nota = self.emitir_e_processar(self.nova_nota())
		self.servidor.roteiro["CTeConsultaV4"] = [("codigo", "108", "Serviço Paralisado Momentaneamente (curto prazo)")]
		with self.assertRaisesRegex(frappe.ValidationError, "não respondeu"):
			self.pela_fila(self.eu, correcao.preparar, nota.name, "valor_a_mais", valor=1200)

	def test_servico_paralisado_ao_autorizar_espera_e_nao_rejeita(self):
		self.servidor.roteiro["CTeRecepcaoSincV4"] = [("codigo", "108", "Serviço Paralisado Momentaneamente (curto prazo)")] * 2 + [("ok",)]

		nota = self.emitir_e_processar(self.nova_nota())

		cte = self.documento(nota, "CT-e")
		self.assertEqual((nota.situacao, cte.situacao), ("Emitindo", "Enviado"), nota.motivo_situacao)
		self.como(self.eu, emissao.processar, nota.name)
		nota.reload()
		self.assertEqual((nota.situacao, self.documento(nota, "CT-e").xml), ("Autorizada", cte.xml), nota.motivo_situacao)

	def test_servico_paralisado_no_evento_e_falta_de_resposta(self):
		nota = self.emitir_e_processar(self.nova_nota())
		self.servidor.roteiro["CTeRecepcaoEventoV4"] = [("codigo", "109", "Serviço Paralisado sem Previsão")]
		with self.assertRaises(autorizadores.SemResposta):
			self.como(self.eu, eventos.anotar_evento, nota, self.documento(nota, "CT-e"), "Cancelar", {"justificativa": "a carga não embarcou no dia"})

	def test_o_substituto_pergunta_do_desacordo_na_fila_com_o_a1_de_verdade(self):
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		pedido = (self.eu, correcao.preparar, nota.name, "valor_a_mais")

		with self.assertRaisesRegex(frappe.ValidationError, "desacordo"):  # a consulta veio sem o registro de quem paga
			self.pela_fila(*pedido, valor=1200)
		self.assertEqual((self.a1_no_job, len(self.recebidos("CTeConsultaV4"))), (1, 1))

		with patch.object(autorizadores, "desacordo_vale", return_value=True):
			nova = self.emitir_e_processar(self.pela_fila(*pedido, valor=1200))
		self.assertEqual((nova.situacao, nova.cte_substituido), ("Autorizada", self.documento(nota, "CT-e").chave), nova.motivo_situacao)

	def test_erro_do_autorizador_vai_ao_error_log_sem_cpf_nem_nome(self):
		self.servidor.roteiro["CTeRecepcaoSincV4"] = [("http500",)]
		http500 = {"method": ["like", "CT-e: % HTTP 500"]}
		antes = frappe.get_all("Error Log", http500, pluck="name")
		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(self.documento(nota, "CT-e").situacao, "Enviado")  # sem resposta: consulta depois
		logs = frappe.get_all("Error Log", {**http500, "name": ["not in", antes or [""]]}, ["error"])
		# O envio e o reenvio, depois que a consulta diz que o CT-e não consta: um registro por chamada, e não o mesmo erro em dobro.
		self.assertEqual((len(logs), len(self.recebidos("CTeRecepcaoSincV4"))), (2, 2))
		for log in logs:
			self.assertIn("cStat: 999; xMotivo: Erro interno", log.error)
			self.assertFalse(aparece(self.eu.cpf, log.error))
			self.assertFalse(aparece(self.emitente().cnpj, log.error))
			self.assertNotIn("<", log.error)  # nada do XML, que traz nomes e documentos

	def conferir_proc(self, documento, leiaute):
		"""O protocolo guardado é o do servidor, sem o envelope SOAP, e forma o proc no XSD oficial."""
		self.assertNotIn("soap", documento.protocolo_xml)
		raiz = etree.fromstring(dfe.proc(leiaute, documento.xml, documento.protocolo_xml).encode())
		self.assertEqual(raiz.findtext(".//{*}infProt/{*}nProt"), self.servidor.autorizados[documento.chave])

	autorizada, pedir = test_eventos.TestEventos.autorizada, test_eventos.TestEventos.pedir

	def test_evento_guarda_o_ret_evento_como_veio(self):
		nota = self.pedir(self.autorizada(), "Encerrar")

		self.assertEqual(nota.situacao, "Encerrada", nota.motivo_situacao)
		[evento] = nota.eventos
		self.assertNotIn("soap", evento.retorno)
		raiz = etree.fromstring(dfe.proc_evento(dfe.MDFE, evento.xml, evento.retorno).encode())
		self.assertEqual(raiz.findtext("{*}retEventoMDFe/{*}infEvento/{*}nProt"), evento.protocolo)

	def test_rejeicao_do_mdfe_fica_na_nota_em_linguagem_simples(self):
		self.servidor.roteiro["MDFeRecepcaoSinc"] = [("rejeitar",)]
		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertEqual(nota.motivo_situacao, rejeicoes.explicar("MDF-e", "611", dfe.MDFE["moc"]["duplicidade"][1]))

	def test_nao_habilitado_uso_indevido_e_erro_da_sefaz_dizem_o_que_fazer_e_o_mesmo_cte_sai_depois(self):
		recusas = {"203": "Rejeição: Emissor não habilitado para emissão do CT-e", "678": "Rejeição: Uso indevido", "999": "Rejeição: Erro não catalogado"}
		for codigo, texto in recusas.items():
			with self.subTest(codigo=codigo):
				self.servidor.roteiro["CTeRecepcaoSincV4"] = [("codigo", codigo, texto), ("ok",)]
				enviados = len(self.recebidos("CTeRecepcaoSincV4"))
				nota = self.emitir_e_processar(self.nova_nota())
				self.assertEqual((nota.situacao, nota.motivo_cstat), ("Rejeitada", codigo))
				self.assertEqual(nota.motivo_situacao, rejeicoes.explicar("CT-e", codigo, texto))
				self.assertEqual(len(self.recebidos("CTeRecepcaoSincV4")), enviados + 1)  # não insiste sozinho: a 678 bloqueia quem repete
				numero = self.documento(nota, "CT-e").numero
				nota = self.emitir_e_processar(nota.name)
				self.assertEqual((nota.situacao, self.documento(nota, "CT-e").numero), ("Autorizada", numero), nota.motivo_situacao)
				self.encerrada(nota.name)  # para a próxima viagem poder sair

	def test_duplicidade_204_consulta_e_guarda_o_protocolo_da_primeira_autorizacao(self):
		nota = self.emitir_e_processar(self.nova_nota())
		cte = self.documento(nota, "CT-e")

		# O mesmo XML de novo, como no reenvio depois de um primeiro envio que chegou sem resposta.
		resposta = adaptadores.adaptador("autorizador_cte", "Homologação").autorizar(cte.chave, cte.xml)

		self.assertEqual((resposta.cstat, resposta.protocolo), ("100", self.servidor.autorizados[cte.chave]))
		self.assertEqual(len(self.recebidos("CTeConsultaV4")), 1)

	def test_servidor_sem_tls_mutuo_valido_nao_vira_autorizacao(self):
		frappe.db.set_single_value(CONFIG, "raizes_icp_brasil", cadeia()[0].public_bytes(Encoding.PEM).decode())
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Emitindo")
		self.assertIn("não respondeu", nota.motivo_situacao)
		self.assertEqual(self.servidor.recebidos, [])

	def test_testar_mostra_o_status_de_cada_autorizador_com_o_a1_da_plataforma(self):
		frappe.db.set_single_value(CONFIG, "ambiente", "Simulado")  # o Enviar A1 salva a Configuração
		enviar_a1("plataforma", base64.b64encode(gerar_a1(gerar_cnpj(), SENHA)).decode(), SENHA)
		self.confiar_no_servidor()
		frappe.db.set_single_value(CONFIG, "ambiente", "Homologação")
		frappe.db.commit()  # nosemgrep
		self.addCleanup(self.sem_a1_da_plataforma)

		texto = autorizadores.AutorizadorCTe("autorizador_cte").testar()
		self.assertIn("SEFAZ Virtual do Rio Grande do Sul: 107 Serviço em Operação", texto)
		self.assertIn("SEFAZ MT: 107 Serviço em Operação", texto)
		self.assertNotIn("namespace", texto)
		self.assertIn("SVRS, MDF-e: 107 Serviço em Operação", autorizadores.AutorizadorMDFe("autorizador_mdfe").testar())
		self.assertEqual(autorizadores.AutorizadorCTe("autorizador_cte").fora(), [])  # o alerta (#73) usa o mesmo status
		self.assertEqual(autorizadores.AutorizadorMDFe("autorizador_mdfe").fora(), [])

	def sem_a1_da_plataforma(self):
		frappe.db.delete("__Auth", {"doctype": CONFIG, "fieldname": "plataforma_a1_envelope"})
		for campo in ("titular", "cnpj", "validade"):
			frappe.db.set_single_value(CONFIG, f"plataforma_a1_{campo}", None)
		frappe.db.commit()  # nosemgrep


class TestCertificadoDepoisDoHandshake(Servidor, Emissao):
	atendente, pede_depois = PedeDepois, True

	def setUp(self):
		super().setUp()
		self.apontar_para_o_servidor()

	def test_a_nota_sai_quando_o_servidor_so_pede_o_certificado_depois(self):
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual({r["cnpj"] for r in self.servidor.recebidos}, {self.emitente().cnpj})


class TestEmissaoDiaria(Servidor, Emissao):
	"""O job diário da homologação, contra o mesmo autorizador local."""

	def setUp(self):
		super().setUp()
		self.apontar_para_o_servidor()
		self.modelo = self.emitir_e_processar(self.nova_nota())
		self.encerrada(self.modelo.name)
		frappe.db.set_single_value(CONFIG, "plataforma_a1_cnpj", self.emitente().cnpj)
		frappe.db.set_single_value(CONFIG, "alertas_destino", "alertas@exemplo.test")
		frappe.db.commit()  # nosemgrep
		self.addCleanup(self.sem_emitente_de_teste)

	def sem_emitente_de_teste(self):
		frappe.db.rollback()
		frappe.db.set_single_value(CONFIG, "plataforma_a1_cnpj", None)
		frappe.db.set_single_value(CONFIG, "alertas_destino", None)
		frappe.db.delete("E-mail Simulado", {"destino": "alertas@exemplo.test"})
		frappe.db.delete("Alerta", {"alvo": homologacao.ALERTA})
		frappe.db.commit()  # nosemgrep

	def que_ficou_aberta(self):
		notas = frappe.get_all("Nota", {"emitente": self.modelo.emitente}, pluck="name")
		return frappe.db.get_value("Documento da Nota", {"parent": ["in", notas], "tipo": "MDF-e", "situacao": "Autorizado"}, "parent")

	def test_emite_e_cancela_o_mdfe_e_depois_o_cte(self):
		homologacao.emissao_diaria()

		nova = frappe.get_last_doc("Nota", {"emitente": self.modelo.emitente})
		self.assertNotEqual(nova.name, self.modelo.name)
		self.assertEqual(nova.situacao, "Autorizada", nova.motivo_situacao)
		cte, mdfe = self.documento(nova, "CT-e"), self.documento(nova, "MDF-e")
		self.assertEqual(self.servidor.eventos, [("MDF-e", mdfe.chave), ("CT-e", cte.chave)])
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": "alertas@exemplo.test"}))

	def test_cancelamento_rejeitado_vira_alerta(self):
		self.servidor.roteiro["MDFeRecepcaoEvento"] = [("rejeitar",)]
		homologacao.emissao_diaria()

		self.assertTrue(frappe.db.exists("E-mail Simulado", {"destino": "alertas@exemplo.test"}))
		self.assertEqual(self.servidor.eventos, [])
		self.assertIn("Cancelamento do MDF-e: 220", frappe.db.get_value("Alerta", {"alvo": homologacao.ALERTA}, "motivo"))

	def test_emissao_diaria_que_volta_a_dar_certo_fecha_o_alerta(self):
		self.servidor.roteiro["MDFeRecepcaoEvento"] = [("rejeitar",), ("ok",)]
		homologacao.emissao_diaria()
		homologacao.emissao_diaria()  # o MDF-e que não cancelou segue aberto, e com ele o próximo não sai (F85, 611)
		self.assertFalse(frappe.db.get_value("Alerta", {"alvo": homologacao.ALERTA}, "resolvido_em"))

		self.encerrada(self.que_ficou_aberta())
		homologacao.emissao_diaria()

		self.assertTrue(frappe.db.get_value("Alerta", {"alvo": homologacao.ALERTA}, "resolvido_em"))
		assuntos = frappe.get_all("E-mail Simulado", {"destino": "alertas@exemplo.test"}, pluck="assunto", order_by="creation")
		self.assertEqual(assuntos, [f"Alerta: {homologacao.ALERTA}", f"Resolvido: {homologacao.ALERTA}"])

	def test_o_job_esta_na_agenda_diaria(self):
		self.assertIn("rota.emissor.homologacao.emissao_diaria", frappe.get_hooks("scheduler_events")["daily"])

	def test_fora_da_homologacao_nao_faz_nada(self):
		frappe.db.set_single_value(CONFIG, "ambiente", "Simulado")
		frappe.db.commit()  # nosemgrep
		homologacao.emissao_diaria()
		self.assertEqual(frappe.db.count("Nota", {"emitente": self.modelo.emitente}), 1)


class TestPendencias(IntegrationTestCase):
	def test_com_os_enderecos_semeados_o_autorizador_real_nao_vira_pendencia(self):
		config = frappe.get_doc(adaptadores.CONFIG)
		faltas = " ".join(p["item"] for p in pendencias(config, "Homologação"))
		self.assertNotIn("SEFAZ, CT-e", faltas)
		self.assertNotIn("SEFAZ, MDF-e", faltas)

	def test_sem_endereco_o_autorizador_aponta_a_linha_que_falta(self):
		frappe.db.set_value("Autorizador", "MT", "url_producao", None)
		faltas = " ".join(p["item"] for p in pendencias(frappe.get_doc(adaptadores.CONFIG), "Produção"))
		self.assertIn("SEFAZ, CT-e: MT: faltam os endereços dos serviços", faltas)
		frappe.db.rollback()

	def test_semear_preenche_so_o_que_esta_vazio(self):
		frappe.db.set_value("Autorizador", "PR", {"url_homologacao": None, "nome": "Nome trocado no Desk"})
		autorizadores.semear()
		linha = frappe.db.get_value("Autorizador", "PR", ["nome", "url_homologacao"], as_dict=True)
		self.assertEqual(linha.nome, "Nome trocado no Desk")
		self.assertEqual(linha.url_homologacao, "https://homologacao.cte.fazenda.pr.gov.br/cte4/{servico}")
		frappe.db.rollback()
