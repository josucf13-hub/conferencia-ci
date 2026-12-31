"""XML do CT-e e do MDF-e nos XSD oficiais, com a assinatura conferida por outra implementação (signxml)."""

import datetime
import unittest
from zoneinfo import ZoneInfo

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml import DigestAlgorithm, SignatureConfiguration, SignatureMethod, XMLVerifier

from rota.emissor import assinatura, dfe
from rota.emissor.validacao_xml import XMLInvalido

BRASILIA = ZoneInfo("America/Sao_Paulo")
CNPJ = "11222333000181"


class TestChaveValida(unittest.TestCase):
	def test_so_a_chave_possivel_vale(self):
		def chave(uf="52", aamm="2612", de_quem=CNPJ, modelo="55", numero="000000123", tipo="1"):
			base = f"{uf}{aamm}{de_quem}{modelo}001{numero}{tipo}00001237"
			return base + dfe.digito(base)

		self.assertTrue(dfe.chave_valida(chave(), "55"))
		self.assertTrue(dfe.chave_valida(chave(de_quem="00052998224725"), "55"))  # produtor rural com CPF
		self.assertTrue(dfe.chave_valida(chave(de_quem="12ABC34501DE35"), "55"))  # CNPJ com letras
		for errada in (
			{"uf": "99"}, {"aamm": "2600"}, {"aamm": "2613"}, {"aamm": "0412"}, {"aamm": "9901"}, {"de_quem": "0" * 14},
			{"de_quem": "11222333000182"}, {"modelo": "57"}, {"numero": "0" * 9}, {"tipo": "0"},
		):  # fmt: skip
			with self.subTest(**errada):
				self.assertFalse(dfe.chave_valida(chave(**errada), "55"))
		self.assertFalse(dfe.chave_valida(chave()[:-1] + str((int(chave()[-1]) + 1) % 10), "55"))


def a1_ficticio():
	chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"TRANSPORTES FICTICIOS LTDA:{CNPJ}")])
	agora = datetime.datetime.now(datetime.UTC)
	certificado = (
		x509.CertificateBuilder()
		.subject_name(nome)
		.issuer_name(nome)
		.public_key(chave.public_key())
		.serial_number(x509.random_serial_number())
		.not_valid_before(agora - datetime.timedelta(days=1))
		.not_valid_after(agora + datetime.timedelta(days=30))
		.sign(chave, hashes.SHA256())
	)
	return chave, certificado


def endereco(cod_mun="5208707", municipio="Goiânia", uf="GO", cep="74000000"):
	return {
		"logradouro": "Rua Fictícia", "numero": "10", "bairro": "Centro",
		"cod_mun": cod_mun, "municipio": municipio, "uf": uf, "cep": cep,
	}  # fmt: skip


def dados(**mudancas):
	"""Um frete de Goiânia (GO) a Uberlândia (MG), no formato de pesquisa/nota-emissao.md."""
	d = {
		"ambiente": 2,
		"emissao": datetime.datetime(2026, 12, 23, 10, 0, tzinfo=BRASILIA),
		"serie": 1,
		"numero": 1,
		"codigo": 12345678,
		"cfop": "6353",
		"icms": {"ICMSSN": {"CST": "90", "indSN": "1"}},
		"url_qrcode": "https://dfe-portal.svrs.rs.gov.br/cte/qrCode",
		"emitente": {
			"cnpj": CNPJ, "ie": "101234562", "nome": "TRANSPORTES FICTICIOS LTDA", "crt": "1",
			"endereco": endereco(),
		},  # fmt: skip
		"origem": {"cod_mun": "5208707", "municipio": "Goiânia", "uf": "GO"},
		"destino": {"cod_mun": "3170206", "municipio": "Uberlândia", "uf": "MG"},
		"toma": "0",
		"ind_ie_toma": "1",
		"remetente": {"documento": "33444555000181", "ie": "102233446", "nome": "REMETENTE FICTICIO", **endereco()},
		"destinatario": {
			"documento": "44555666000181", "ie": "0012345670053", "nome": "DESTINATARIO FICTICIO",
			**endereco("3170206", "Uberlândia", "MG", "38400000"),
		},  # fmt: skip
		"valor_frete": "1500",
		"valor_carga": "48000.5",
		"produto": "Soja em grãos",
		"peso": "32000",
		"nfes": ["52261233444555000181550010000012371000012376"],
		"rntrc": "12345678",
		"ctes": [],
		"percurso": [],
		"ciot": "123456789012",
		"ciot_documento": "33444555000181",
		"pagamento": {"nome": "REMETENTE FICTICIO", "documento": "33444555000181", "pix": "33444555000181"},
		"veiculo": {"placa": "ABC1D23", "tara": 9000, "tp_rod": "03", "tp_car": "02", "uf": "GO"},
		"condutor": {"nome": "JOAO FICTICIO", "cpf": "12345678909"},
		"seguro": {
			"responsavel": "2", "documento_responsavel": "33444555000181", "seguradora": "SEGURADORA FICTICIA",
			"cnpj_seguradora": "55666777000181", "apolice": "APOL123", "averbacoes": ["AVERB456"],
		},  # fmt: skip
		"tipo_carga": "01",
		"ncm": "12019000",
		"cep_carga": "74000000",
		"cep_descarga": "38400000",
	}
	d.update(mudancas)
	return d


def verificar(xml, certificado):
	"""Confere a assinatura com o signxml, que não compartilha código com assinatura.py."""
	config = SignatureConfiguration(
		signature_methods=frozenset({SignatureMethod.RSA_SHA1}),
		digest_algorithms=frozenset({DigestAlgorithm.SHA1}),
		require_x509=False,
		expect_references=1,
	)
	return XMLVerifier().verify(
		xml, x509_cert=certificado.public_bytes(Encoding.PEM).decode(), expect_config=config
	)


class TestChave(unittest.TestCase):
	def test_digito_da_chave_de_exemplo(self):
		# Chave de exemplo publicada da NF-e (mesmo cálculo no CT-e e no MDF-e): DV 0 quando o resto é 0 ou 1.
		base = "5206043300991100250655012000000780026730161"
		self.assertEqual(dfe.digito(base), "5")

	def test_chave_tem_44_digitos_com_uf_mes_cnpj_modelo_serie_numero(self):
		d = dados()
		chave = dfe.chave("GO", d["emissao"], CNPJ, "57", 1, 42, 12345678)
		self.assertEqual(len(chave), 44)
		self.assertEqual(chave[:6], "522612")
		self.assertEqual(chave[6:20], CNPJ)
		self.assertEqual(chave[20:22], "57")
		self.assertEqual(chave[22:25], "001")
		self.assertEqual(chave[25:34], "000000042")
		self.assertEqual(chave[-1], dfe.digito(chave[:-1]))

	def test_codigo_numerico_nunca_igual_ao_numero(self):
		for _ in range(50):
			self.assertNotEqual(dfe.novo_codigo(1), 1)


class TestXML(unittest.TestCase):
	def setUp(self):
		self.chave, self.certificado = a1_ficticio()

	def assinado(self, montar, tipo, d):
		chave, raiz = montar(d)
		assinatura.assinar(raiz, self.chave, self.certificado)
		dfe.validar(raiz, tipo)
		return chave, etree.fromstring(etree.tostring(raiz))

	def test_cte_assinado_passa_no_xsd_e_a_assinatura_confere(self):
		chave, xml = self.assinado(dfe.montar_cte, dfe.CTE, dados())
		self.assertEqual(xml[0].get("Id"), f"CTe{chave}")
		verificado = verificar(xml, self.certificado)
		self.assertEqual(verificado.signed_xml.get("Id"), f"CTe{chave}")
		self.assertIn(chave, xml.findtext(f"{{{dfe.NS_CTE}}}infCTeSupl/{{{dfe.NS_CTE}}}qrCodCTe"))

	def test_mdfe_assinado_passa_no_xsd_e_a_assinatura_confere(self):
		cte, _ = dfe.montar_cte(dados())
		chave, xml = self.assinado(dfe.montar_mdfe, dfe.MDFE, dados(
			ctes=[cte], percurso=[], url_qrcode="https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode"
		))  # fmt: skip
		verificar(xml, self.certificado)
		ns = {"m": dfe.NS_MDFE}
		self.assertEqual(xml.xpath("//m:infCTe/m:chCTe/text()", namespaces=ns), [cte])
		self.assertEqual(xml.xpath("//m:infCIOT/m:CIOT/text()", namespaces=ns), ["123456789012"])
		self.assertEqual(xml.xpath("//m:seg/m:nAver/text()", namespaces=ns), ["AVERB456"])
		self.assertEqual(xml.xpath("//m:infLocalDescarrega/m:CEP/text()", namespaces=ns), ["38400000"])

	def test_vale_pedagio_pago_por_cpf_passa_no_xsd_do_modal(self):
		vale = {"fornecedor": "11222333000181", "pagador": "12345678909", "comprovante": "", "valor": "12.5", "categoria": "02"}
		_chave, xml = self.assinado(dfe.montar_mdfe, dfe.MDFE, dados(vale_pedagio=vale))
		ns = {"m": dfe.NS_MDFE}
		self.assertEqual(xml.xpath("//m:valePed/m:disp/m:CPFPg/text()", namespaces=ns), ["12345678909"])
		self.assertEqual(xml.xpath("//m:valePed/m:disp/m:nCompra", namespaces=ns), [])  # comprovante opcional
		self.assertEqual(xml.xpath("//m:valePed/m:categCombVeic/text()", namespaces=ns), ["02"])

	def test_xml_alterado_depois_de_assinar_nao_confere(self):
		_chave, xml = self.assinado(dfe.montar_cte, dfe.CTE, dados())
		xml.find(f".//{{{dfe.NS_CTE}}}vTPrest").text = "1.00"
		with self.assertRaises(Exception):
			verificar(xml, self.certificado)

	def test_sem_assinatura_o_xsd_recusa(self):
		_chave, raiz = dfe.montar_cte(dados())
		with self.assertRaises(XMLInvalido) as erro:
			dfe.validar(raiz, dfe.CTE)
		self.assertIn("Signature", str(erro.exception))

	def test_campo_fora_do_leiaute_e_recusado_antes_de_enviar(self):
		with self.assertRaises(XMLInvalido):
			self.assinado(dfe.montar_cte, dfe.CTE, dados(cfop="9999"))

	def test_na_homologacao_remetente_e_destinatario_levam_o_nome_exigido_pelas_regras_646_e_649(self):
		ns = {"c": dfe.NS_CTE}
		_chave, xml = self.assinado(dfe.montar_cte, dfe.CTE, dados(ambiente=2))
		for parte in ("rem", "dest"):
			self.assertEqual(xml.xpath(f"//c:{parte}/c:xNome/text()", namespaces=ns), [dfe.NOME_HOMOLOGACAO])
		_chave, xml = self.assinado(dfe.montar_cte, dfe.CTE, dados(ambiente=1))
		self.assertEqual(xml.xpath("//c:rem/c:xNome/text()", namespaces=ns), [dados()["remetente"]["nome"]])

	def test_regime_normal_leva_icms_da_tabela_e_ibscbs_no_xsd(self):
		d = dados()
		d["emitente"]["crt"] = "3"
		d["icms"] = {"ICMS20": {"CST": "20", "pRedBC": "20.00", "vBC": "1200.00", "pICMS": "12.00", "vICMS": "144.00"}}
		valores = {"vBC": "1356.00", "gIBSUF": {"pIBSUF": "0.05", "vIBSUF": "0.68"},
			"gIBSMun": {"pIBSMun": "0.05", "vIBSMun": "0.68"}, "vIBS": "1.36", "gCBS": {"pCBS": "11.20", "vCBS": "151.87"}}  # fmt: skip
		d["ibscbs"] = {"CST": "000", "cClassTrib": "000001", "gIBSCBS": valores}
		_chave, xml = self.assinado(dfe.montar_cte, dfe.CTE, d)
		ns = {"c": dfe.NS_CTE}
		self.assertEqual(xml.xpath("//c:imp/c:ICMS/c:ICMS20/c:vICMS/text()", namespaces=ns), ["144.00"])
		self.assertEqual(xml.xpath("//c:imp/c:IBSCBS/c:gIBSCBS/c:gCBS/c:vCBS/text()", namespaces=ns), ["151.87"])
		self.assertEqual(xml.xpath("//c:emit/c:CRT/text()", namespaces=ns), ["3"])

	def test_total_do_dfe_acompanha_o_ibscbs_e_so_soma_o_imposto_a_partir_de_marco_de_2027(self):
		"""MOC do CT-e, rejeições 360 (falta o vTotDFe) e 365 (soma); NT 2027.001, seção 6: até 28/02/2027 não soma."""
		valores = {"vBC": "1500.00", "gIBSUF": {"pIBSUF": "0.05", "vIBSUF": "0.75"},
			"gIBSMun": {"pIBSMun": "0.05", "vIBSMun": "0.75"}, "vIBS": "1.50", "gCBS": {"pCBS": "10.40", "vCBS": "156.00"}}  # fmt: skip
		cheio = {"CST": "000", "cClassTrib": "000001", "gIBSCBS": valores}
		so_classe = {"CST": "410", "cClassTrib": "410015"}
		fevereiro = datetime.datetime(2027, 2, 28, 23, 59, tzinfo=BRASILIA)
		marco = datetime.datetime(2027, 3, 1, 0, 0, tzinfo=BRASILIA)
		for emissao, grupo, total in (
			(fevereiro, cheio, ["1500.00"]), (marco, cheio, ["1657.50"]), (marco, so_classe, ["1500.00"]), (marco, None, []),
		):  # fmt: skip
			with self.subTest(emissao=emissao, grupo=grupo):
				_chave, xml = self.assinado(dfe.montar_cte, dfe.CTE, dados(emissao=emissao, ibscbs=grupo))
				self.assertEqual(xml.xpath("//c:imp/c:vTotDFe/text()", namespaces={"c": dfe.NS_CTE}), total)

	def test_total_do_dfe_conta_a_estadia_e_o_pedagio_que_estao_no_total_da_prestacao(self):
		"""A 365 compara com o vTPrest inteiro, e não só com o frete."""
		classe = {"CST": "410", "cClassTrib": "410015"}
		for a_mais, total in (({"valor_estadia": "300"}, "1800.00"), ({"valor_pedagio": "80.50"}, "1580.50"), ({"valor_estadia": "300", "valor_pedagio": "80.50"}, "1880.50")):
			with self.subTest(a_mais=a_mais):
				_chave, xml = self.assinado(dfe.montar_cte, dfe.CTE, dados(ibscbs=classe, **a_mais))
				ns = {"c": dfe.NS_CTE}
				self.assertEqual([xml.xpath(f"//c:{campo}/text()", namespaces=ns) for campo in ("vTPrest", "vTotDFe")], [[total], [total]])

	def test_veiculo_de_terceiro_leva_o_emitente_como_contratante_e_o_tipo_do_transportador(self):
		"""MOC do MDF-e: F65 (741), F18 (743), F19 (744), F20 (745) e F64 (740)."""
		ns = {"m": dfe.NS_MDFE}
		for documento, tipo, contratante in (
			("11144477735", ["2"], [CNPJ]), ("33444555000181", ["1"], [CNPJ]), (CNPJ, [], []), (None, [], []),
		):  # fmt: skip
			with self.subTest(documento=documento):
				d = dados()
				if documento:
					d["veiculo"]["proprietario"] = {"documento": documento, "nome": "DONO FICTICIO", "rntrc": "87654321"}
				_chave, xml = self.assinado(dfe.montar_mdfe, dfe.MDFE, d)
				self.assertEqual(xml.xpath("//m:ide/m:tpTransp/text()", namespaces=ns), tipo)
				self.assertEqual(xml.xpath("//m:infContratante/m:CNPJ/text()", namespaces=ns), contratante)
				self.assertEqual(len(xml.xpath("//m:veicTracao/m:prop", namespaces=ns)), len(tipo))

	def test_veiculo_de_terceiro_com_duas_cargas_leva_um_contratante_e_os_dois_pagamentos(self):
		"""Duas empresas na viagem (#117): a F65 só aceita o emitente em infContratante; quem paga continua em infPag."""
		ns, d = {"m": dfe.NS_MDFE}, dados()
		d["veiculo"]["proprietario"] = {"documento": "11144477735", "nome": "DONO FICTICIO", "rntrc": "87654321"}
		empresas = ("33444555000172", "11222333000181")
		d["pagamento"] = {"contratantes": [{**d["pagamento"], "nome": f"EMPRESA {i}", "documento": cnpj, "valor_frete": "750"} for i, cnpj in enumerate(empresas)]}
		_chave, xml = self.assinado(dfe.montar_mdfe, dfe.MDFE, d)
		self.assertEqual(xml.xpath("//m:infContratante/m:CNPJ/text()", namespaces=ns), [CNPJ])
		self.assertEqual(xml.xpath("//m:infPag/m:CNPJ/text()", namespaces=ns), [*empresas])

	def test_icms_em_outra_uf_isento_e_retido_passam_no_xsd(self):
		for grupo in (
			{"ICMSOutraUF": {"CST": "90", "vBCOutraUF": "1500.00", "pICMSOutraUF": "12.00", "vICMSOutraUF": "180.00"}},
			{"ICMS45": {"CST": "40"}},
			{"ICMS60": {"CST": "60", "vBCSTRet": "1500.00", "vICMSSTRet": "180.00", "pICMSSTRet": "12.00"}},
			{"ICMS00": {"CST": "00", "vBC": "1500.00", "pICMS": "7.00", "vICMS": "105.00"}},
			{"ICMS90": {"CST": "90", "vBC": "1500.00", "pICMS": "12.00", "vICMS": "180.00"}},
		):
			with self.subTest(grupo=next(iter(grupo))):
				d = dados(icms=grupo)
				d["emitente"]["crt"] = "3"
				self.assinado(dfe.montar_cte, dfe.CTE, d)

	def test_tac_do_paa_sai_com_cpf_crt_4_sem_ie_e_ibscbs_so_com_cst_e_classificacao(self):
		d = dados(ibscbs={"CST": "410", "cClassTrib": "410015"})
		d["emitente"].update(cnpj="12345678909", ie=None, crt="4")
		chave, xml = self.assinado(dfe.montar_cte, dfe.CTE, d)
		ns = {"c": dfe.NS_CTE}
		self.assertEqual(xml.xpath("//c:emit/c:CPF/text()", namespaces=ns), ["12345678909"])
		self.assertEqual(xml.xpath("//c:emit/c:IE", namespaces=ns), [])
		self.assertEqual(chave[6:20], "00012345678909")
		ibscbs = xml.xpath("//c:imp/c:IBSCBS", namespaces=ns)[0]
		self.assertEqual([etree.QName(f).localname for f in ibscbs], ["CST", "cClassTrib"])
		self.assertEqual(xml.xpath("//c:tpRegimeIBSCBS", namespaces=ns), [])
