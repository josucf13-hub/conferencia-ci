"""O adaptador real do DFeDistPAA e do DFeManSitPAA (#64b) contra uma SVRS de mentira local, com TLS mútuo,
certificados fictícios e mensagens nos XSD oficiais do PAA (rota/emissor/xsd/paa-1.02). Nunca a SVRS.

O ambiente fica em Homologação e o endereço do PAA na Configuração aponta para o servidor local; só o PAA sai
do Simulado (cifra, LCR e o resto continuam nos falsos do #75).
"""

import base64
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import frappe
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding
from frappe.tests import IntegrationTestCase
from lxml import etree

from rota.emissor.test_autorizadores import cadeia_do_servidor
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores, vinculo_paa
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import enviar_a1, pendencias
from rota.nucleo.test_certificado import SENHA
from rota.nucleo.test_configuracao import CNPJ_CNTA
from rota.tests.certificados import CONFIG, OID_CNPJ, cadeia, gerar_a1

SOAP = "http://www.w3.org/2003/05/soap-envelope"
NS = "http://www.portalfiscal.inf.br/paa"
XSD = "paa-1.02/"
# serviço no endereço: (XSD do pedido, XSD do retorno, namespace do WSDL)
SERVICOS = {
	"dfeDistPAA": (XSD + "distPAA_v1.00.xsd", XSD + "retDistPAA_v1.00.xsd", NS + "/wsdl/DFeDistPAA"),
	"dfeManSitPAA": (XSD + "ManSitPAA_v1.00.xsd", XSD + "retManSitPAA_v1.00.xsd", NS + "/wsdl/DFeManSitPAA"),
}
CAMPOS = (
	"ambiente", "paa_ativo", "cnta_cnpj", "cnta_razao_social", "cnta_a1_cnpj", "cnta_a1_validade", "cnta_a1_titular",
	"raizes_icp_brasil", "paa_url_homologacao",
)  # fmt: skip
CPF = "52998224725"  # fictícios, com dígitos válidos
CPF_DESFEITO = "11144477735"


def b64(inteiro):
	return base64.b64encode(inteiro.to_bytes((inteiro.bit_length() + 7) // 8)).decode()


class SVRSFalsa(BaseHTTPRequestHandler):
	"""DFeDistPAA e DFeManSitPAA de mentira, pelo MOPAA v1.02 (itens 4 e 5). Responde por janela de 50 NSU depois do
	ultNSU pedido; sem nada na janela, 117 com o ultNSU pedido e o maior NSU da base (ultNSUSVD)."""

	def log_message(self, *args):
		pass

	def do_GET(self):
		servico = self.path.split("/")[-1].removesuffix(".asmx?wsdl")
		ns = self.server.wsdl.get(servico, SERVICOS[servico][2])
		self._responder(
			200, f'<definitions xmlns="http://schemas.xmlsoap.org/wsdl/" targetNamespace="{ns}"/>'.encode()
		)

	def do_POST(self):
		servico = self.path.split("/")[-1].removesuffix(".asmx")
		envelope = etree.fromstring(self.rfile.read(int(self.headers["Content-Length"])))
		dados = envelope.find(f"{{{SOAP}}}Body")[0]
		pedido = dados[0]
		validar_xml(etree.tostring(pedido), SERVICOS[servico][0])
		self.server.recebidos.append({"servico": servico, "cnpj": self._cnpj_do_cliente(), "pedido": pedido})
		ret = self._distribuir(pedido) if servico == "dfeDistPAA" else self._manter(pedido)
		validar_xml(etree.tostring(ret), SERVICOS[servico][1])
		raiz = etree.fromstring(
			f'<soap12:Envelope xmlns:soap12="{SOAP}"><soap12:Body><r xmlns="{dados.nsmap[None]}"/></soap12:Body></soap12:Envelope>'
		)
		raiz[0][0].append(ret)
		self._responder(200, etree.tostring(raiz), "application/soap+xml; charset=utf-8")

	def _distribuir(self, pedido):
		if self.server.rejeitar:
			return self._ret("retDistPAA", "495", "Rejeição: Solicitante não autorizado ao serviço")
		ult = int(pedido.findtext(f"{{{NS}}}ultNSU"))
		base = self.server.vinculos
		maior = f"{max([v['nsu'] for v in base], default=0):015d}"
		janela = [v for v in base if ult < v["nsu"] <= ult + 50]
		if not janela:
			return self._ret(
				"retDistPAA", "117", "Nenhum vínculo localizado", ultNSU=f"{ult:015d}", ultNSUSVD=maior
			)
		ret = self._ret(
			"retDistPAA", "118", "Vínculo localizado", ultNSU=f"{janela[-1]['nsu']:015d}", ultNSUSVD=maior
		)
		lote = etree.SubElement(ret, f"{{{NS}}}lotePAA")
		for v in janela:
			inf = etree.SubElement(lote, f"{{{NS}}}infPAA", NSUPAA=f"{v['nsu']:015d}")
			n = v["chave"].private_numbers()
			publica = {"Modulus": b64(n.public_numbers.n), "Exponent": b64(n.public_numbers.e)}
			privada = {
				**publica,
				"P": b64(n.p),
				"Q": b64(n.q),
				"DP": b64(n.dmp1),
				"DQ": b64(n.dmq1),
				"InverseQ": b64(n.iqmp),
				"D": b64(n.d),
			}
			self._campos(
				inf,
				CNPJPAA=CNPJ_CNTA,
				**{v["tipo"]: v["doc"]},
				dSit="2026-12-20",
				codSit=v["cod_sit"],
				serie=v["serie"],
			)
			chaves = etree.SubElement(inf, f"{{{NS}}}gChavesPAA")
			for grupo, campos in (("gChavePrivada", privada), ("gChavePublica", publica)):
				self._campos(
					etree.SubElement(etree.SubElement(chaves, f"{{{NS}}}{grupo}"), f"{{{NS}}}RSAKeyValue"),
					**campos,
				)
		return ret

	def _manter(self, pedido):
		cpf = pedido.findtext(f"{{{NS}}}CPFEmit")
		do_cpf = [v for v in self.server.vinculos if v["doc"] == cpf]
		if not do_cpf:
			return self._ret(
				"retManSitPAA",
				"314",
				"Rejeição: Não existe vínculo entre o PAA e o Contribuinte informado",
				dhResp="2026-12-25T10:00:00",
			)
		if do_cpf[-1]["cod_sit"] != "1":
			return self._ret(
				"retManSitPAA",
				"315",
				"Rejeição: Contribuinte já está desvinculado do PAA",
				dhResp="2026-12-25T10:00:00",
			)
		nsu = max(v["nsu"] for v in self.server.vinculos) + 1
		self.server.vinculos.append(
			{**do_cpf[-1], "nsu": nsu, "cod_sit": "2"}
		)  # 2: desvinculado por comando do PAA
		return self._ret(
			"retManSitPAA",
			"100",
			"Alteração de vínculo do PAA homologada",
			dhResp="2026-12-25T10:00:00",
			NSUPAA=f"{nsu:015d}",
		)

	def _ret(self, raiz, cstat, motivo, **campos):
		ret = etree.Element(f"{{{NS}}}{raiz}", versao="1.00", nsmap={None: NS})
		self._campos(ret, verAplic="SVRS-PAA-FALSA", cStat=cstat, xMotivo=motivo, **campos)
		return ret

	def _campos(self, pai, **campos):
		for nome, valor in campos.items():
			etree.SubElement(pai, f"{{{NS}}}{nome}").text = str(valor)

	def _cnpj_do_cliente(self):
		der = self.connection.getpeercert(binary_form=True)
		san = x509.load_der_x509_certificate(der).extensions.get_extension_for_class(
			x509.SubjectAlternativeName
		)
		return next(o.value for o in san.value if isinstance(o, x509.OtherName) and o.type_id == OID_CNPJ)[
			2:
		].decode()

	def _responder(self, status, corpo, tipo="text/xml"):
		self.send_response(status)
		self.send_header("Content-Type", tipo)
		self.send_header("Content-Length", str(len(corpo)))
		self.end_headers()
		self.wfile.write(corpo)


class TestDFeDistPAAReal(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		raiz, ac, _chave = cadeia()
		contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
		contexto.minimum_version = ssl.TLSVersion.TLSv1_2
		cls.raiz_do_servidor, arquivo = cadeia_do_servidor()
		contexto.load_cert_chain(arquivo)
		contexto.verify_mode = ssl.CERT_REQUIRED
		contexto.load_verify_locations(
			cadata=(raiz.public_bytes(Encoding.PEM) + ac.public_bytes(Encoding.PEM)).decode()
		)
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), SVRSFalsa)
		cls.servidor.socket = contexto.wrap_socket(cls.servidor.socket, server_side=True)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
		cls.url = f"https://127.0.0.1:{cls.servidor.server_address[1]}/PRPAASVD/{{servico}}/{{servico}}.asmx"

	@classmethod
	def tearDownClass(cls):
		cls.servidor.shutdown()
		cls.servidor.server_close()
		super().tearDownClass()

	def setUp(self):
		super().setUp()
		self.servidor.recebidos, self.servidor.vinculos, self.servidor.rejeitar, self.servidor.wsdl = (
			[],
			[],
			False,
			{},
		)
		antes = frappe.db.get_singles_dict(CONFIG)
		self.addCleanup(self.restaurar, {c: antes.get(c) for c in CAMPOS})
		# Só o PAA sai do Simulado: cifra, LCR e o resto continuam nos falsos do #75.
		so_paa = {
			integracao: amb if integracao == "dfedistpaa" else {**amb, "Homologação": amb["Simulado"]}
			for integracao, amb in adaptadores.integracoes().items()
		}
		registro = patch.object(adaptadores, "integracoes", return_value=so_paa)
		registro.start()
		self.addCleanup(registro.stop)
		frappe.db.set_single_value(
			CONFIG, {"paa_ativo": 1, "cnta_cnpj": CNPJ_CNTA, "cnta_razao_social": "CNTA FICTICIA"}
		)
		enviar_a1(
			"cnta",
			base64.b64encode(gerar_a1(CNPJ_CNTA, SENHA, "CNTA FICTICIA", cpf="12345678909")).decode(),
			SENHA,
		)
		frappe.db.set_single_value(CONFIG, {
			"ambiente": "Homologação", "paa_url_homologacao": self.url,
			"raizes_icp_brasil": cadeia()[0].public_bytes(Encoding.PEM).decode() + self.raiz_do_servidor,
		})  # fmt: skip
		self.zerar_feed()

	def restaurar(self, antes):
		frappe.db.rollback()
		frappe.db.set_single_value(CONFIG, {k: v for k, v in antes.items() if v})
		vazios = [k for k, v in antes.items() if not v]
		if vazios:
			frappe.db.delete("Singles", {"doctype": CONFIG, "field": ("in", vazios)})
		frappe.db.delete("__Auth", {"doctype": CONFIG, "fieldname": "cnta_a1_envelope"})
		frappe.clear_document_cache(CONFIG, CONFIG)
		self.zerar_feed()

	def zerar_feed(self):
		frappe.db.delete("Espelho PAA", {"cpf": ["in", (CPF, CPF_DESFEITO)]})
		frappe.db.set_single_value(
			vinculo_paa.CURSOR, {"ult_nsu": "0", "max_nsu": None, "proxima_leitura": None}
		)
		frappe.db.commit()  # nosemgrep

	def vincula(self, nsu, doc=CPF, cod_sit="1", serie="971", tipo="CPFEmit"):
		chave = rsa.generate_private_key(public_exponent=65537, key_size=1024)  # MOPAA item 4: RSA 1024
		self.servidor.vinculos.append(
			{"nsu": nsu, "doc": doc, "tipo": tipo, "cod_sit": cod_sit, "serie": serie, "chave": chave}
		)
		return chave

	def pedidos(self, servico="dfeDistPAA"):
		return [r for r in self.servidor.recebidos if r["servico"] == servico]

	def test_le_o_feed_da_svrs_com_o_e_cnpj_da_cnta_e_espelha_situacao_serie_e_chave_publica(self):
		chave = self.vincula(1)
		self.vincula(2, doc="11222333000181", tipo="CNPJEmit")  # vínculo de CNPJ: não é do autônomo
		self.vincula(3, doc=CPF_DESFEITO, cod_sit="0")  # 0: desvinculado pelo contribuinte

		vinculo_paa.ler_dfedistpaa()

		pedido = self.pedidos()[0]
		self.assertEqual(pedido["cnpj"], CNPJ_CNTA)  # o TLS sai com o e-CNPJ da CNTA
		self.assertEqual(pedido["pedido"].findtext(f"{{{NS}}}CNPJPAA"), CNPJ_CNTA)
		self.assertEqual(pedido["pedido"].findtext(f"{{{NS}}}ultNSU"), "000000000000000")
		espelho = frappe.get_doc("Espelho PAA", CPF)
		self.assertEqual((espelho.situacao, espelho.serie, espelho.cod_sit), ("Ativo", 971, "1"))
		self.assertEqual(espelho.impressao, vinculo_paa.impressao(chave.public_key()))
		self.assertEqual(frappe.db.get_value("Espelho PAA", CPF_DESFEITO, "situacao"), "Desfeito")
		cursor = frappe.get_doc(vinculo_paa.CURSOR)
		self.assertEqual((int(cursor.ult_nsu), cursor.ultimo_cstat), (3, "117"))
		self.assertEqual(self.pedidos()[1]["pedido"].findtext(f"{{{NS}}}ultNSU"), "000000000000003")
		d = b64(chave.private_numbers().d)
		self.assertFalse(frappe.db.exists("Error Log", {"error": ["like", f"%{d[:40]}%"]}))

	def test_117_com_o_maior_nsu_a_mais_de_50_anda_50_e_pede_de_novo_sem_esperar(self):
		self.vincula(120)  # salto de NSU na SVD (MOPAA item 4): a janela dos primeiros pedidos vem vazia

		vinculo_paa.ler_dfedistpaa()

		pedidos = [int(p["pedido"].findtext(f"{{{NS}}}ultNSU")) for p in self.pedidos()]
		self.assertEqual(pedidos, [0, 50, 100, 120])
		self.assertEqual(frappe.db.get_value("Espelho PAA", CPF, "situacao"), "Ativo")
		self.assertTrue(
			frappe.db.get_single_value(vinculo_paa.CURSOR, "proxima_leitura")
		)  # em dia: espera 3 minutos

	def test_desfazer_manda_o_mansitpaa_e_o_feed_traz_o_cpf_desvinculado_pelo_paa(self):
		self.vincula(1)
		vinculo_paa.ler_dfedistpaa()

		adaptadores.adaptador("dfedistpaa").desfazer(CPF)
		adaptadores.adaptador("dfedistpaa").desfazer(CPF)  # 315, já desvinculado: não é erro

		pedido = self.pedidos("dfeManSitPAA")[0]
		self.assertEqual(pedido["cnpj"], CNPJ_CNTA)
		campos = {c: pedido["pedido"].findtext(f"{{{NS}}}{c}") for c in ("CNPJPAA", "CPFEmit", "tpMan")}
		self.assertEqual(campos, {"CNPJPAA": CNPJ_CNTA, "CPFEmit": CPF, "tpMan": "1"})
		frappe.db.set_single_value(vinculo_paa.CURSOR, "proxima_leitura", None)
		vinculo_paa.ler_dfedistpaa()
		self.assertEqual(frappe.db.get_value("Espelho PAA", CPF, ["situacao", "cod_sit"]), ("Desfeito", "2"))

	def test_desfazer_cpf_sem_vinculo_na_svrs_avisa_a_rejeicao(self):
		with self.assertRaisesRegex(frappe.ValidationError, "314"):
			adaptadores.adaptador("dfedistpaa").desfazer(CPF)

	def test_rejeicao_495_nao_anda_o_cursor_e_fica_no_error_log(self):
		self.servidor.rejeitar = True

		vinculo_paa.ler_dfedistpaa()

		self.assertEqual(frappe.db.get_single_value(vinculo_paa.CURSOR, "ult_nsu"), "0")
		self.assertTrue(frappe.db.exists("Error Log", {"error": ["like", "%cStat 495%"]}))

	def test_testar_confere_o_namespace_do_wsdl_dos_dois_servicos(self):
		self.assertNotIn("outro namespace", adaptadores.adaptador("dfedistpaa").testar())
		self.servidor.wsdl["dfeManSitPAA"] = "http://outro"
		self.assertIn(
			"dfeManSitPAA: o WSDL publica outro namespace, http://outro",
			adaptadores.adaptador("dfedistpaa").testar(),
		)

	def test_o_dfedistpaa_sai_da_lista_de_producao_e_a_homologacao_pede_o_endereco(self):
		config = frappe.get_doc(CONFIG)
		config.ambiente = "Produção"
		itens = [p["item"] for p in pendencias(config, "Produção")]
		self.assertFalse([i for i in itens if i.startswith("DFeDistPAA")], itens)
		config.ambiente, config.paa_url_homologacao = "Homologação", None
		itens = [p["item"] for p in pendencias(config, "Homologação")]
		self.assertIn("Vínculo do autônomo (PAA): falta o endereço de homologação, que a SVRS não publica", itens)
