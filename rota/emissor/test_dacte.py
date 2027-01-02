"""DACTE (MOC CT-e 4.00, Anexo II) e DAMDFE (MOC MDF-e 3.00b, Anexo II) lidos só do XML autorizado.

Os XML são os que a emissão no Simulado monta e valida nos XSD oficiais; nada de XML feito à mão aqui.
"""

import io
from datetime import datetime

import frappe
import lxml.html

from rota.emissor import dacte, dfe, tributos
from rota.emissor.test_emissao import Emissao, pango
from rota.emissor.test_tributos import Aliquotas
from rota.nucleo import certificado

# MOC CT-e 4.00, Anexo II, 2.17.2 (e MOC MDF-e 3.00b, Anexo II, 2.2.2): a chave de exemplo 09758364,
# START C, 09 75 83 64, DV 48 e STOP, em larguras alternadas de barra e espaço.
EXEMPLO_MOC = "2 1 1 2 3 2 2 2 1 2 1 3 2 4 1 2 1 1 1 1 4 2 1 2 1 1 1 4 2 2 3 1 3 1 2 1 2 3 3 1 1 1 2"


def modulos_do_moc(larguras):
	return "".join(("1" if i % 2 == 0 else "0") * int(n) for i, n in enumerate(larguras.split()))


def quadro(html, id_):
	return " ".join(lxml.html.fromstring(html).get_element_by_id(id_).text_content().split())


def modulos_do_svg(html):
	"""Relê as barras desenhadas: cada rect é uma barra preta de `width` módulos a partir de `x`."""
	svg = lxml.html.fromstring(html).get_element_by_id("barras")
	total = int(svg.get("viewbox").split()[2])
	modulos = ["0"] * total
	for rect in svg.iter("rect"):
		x, w = int(rect.get("x")), int(rect.get("width"))
		modulos[x : x + w] = "1" * w
	return "".join(modulos)


class TestCodigoDeBarras(frappe.tests.UnitTestCase):
	def test_code128c_do_exemplo_do_moc(self):
		self.assertEqual(dacte.code128c("09758364"), modulos_do_moc(EXEMPLO_MOC))


class TestDacteEDamdfe(Emissao):
	def cnpj(self, n):
		return f"{n[:2]}.{n[2:5]}.{n[5:8]}/{n[8:12]}-{n[12:]}"

	def test_dacte_segue_o_moc_com_emitente_partes_tomador_imposto_rntrc_e_codigo_de_barras(self):
		nota = self.emitir_e_processar(self.nova_nota())
		cte = self.documento(nota, "CT-e")
		emitente = self.emitente()
		html = dacte.html(nota, cte)

		self.assertRegex(quadro(html, "emitente"), r"CEP \d{5}-\d{3}")
		self.assertNotRegex(html, r"CEP \d{8}")
		self.assertIn(self.cnpj(emitente.cnpj), quadro(html, "emitente"))
		self.assertIn("101234562", quadro(html, "emitente"))  # IE
		self.assertIn("Rua Fictícia, 10", quadro(html, "emitente"))
		self.assertIn("33.444.555/0001-81", quadro(html, "remetente"))
		self.assertIn("102233446", quadro(html, "remetente"))
		self.assertIn("44.555.666/0001-81", quadro(html, "destinatario"))
		self.assertIn("0012345670053", quadro(html, "destinatario"))
		self.assertIn("33.444.555/0001-81", quadro(html, "tomador"))  # toma3 = 0: o remetente
		self.assertIn("90", quadro(html, "imposto"))  # CST do ICMSSN
		self.assertIn("12345678", quadro(html, "rodoviario"))  # RNTRC da empresa
		self.assertIn("Soja em grãos", quadro(html, "carga"))
		self.assertIn("1.500,00", quadro(html, "prestacao"))
		self.assertIn("32.000,0000", quadro(html, "carga"))
		self.assertIn(" ".join(cte.chave[i : i + 4] for i in range(0, 44, 4)), quadro(html, "chave"))
		self.assertIn("EMITIDO EM AMBIENTE DE HOMOLOGAÇÃO - SEM VALOR FISCAL", quadro(html, "protocolo"))

		barras = modulos_do_svg(html)
		self.assertEqual(len(barras), 10 + 11 * 24 + 13 + 10)  # margem, START, 22 pares, DV, STOP, margem
		self.assertEqual(barras[10:21], "11010011100")  # START C
		self.assertEqual(barras[-23:-10], "1100011101011")  # STOP
		self.assertEqual(barras[10:-10], dacte.code128c(cte.chave))

	def test_damdfe_traz_as_chaves_dos_cte_veiculo_condutor_ciot_seguro_e_percurso(self):
		nota = self.emitir_e_processar(self.nova_nota())
		cte, mdfe = self.documento(nota, "CT-e"), self.documento(nota, "MDF-e")
		html = dacte.html(nota, mdfe)

		self.assertIn(cte.chave, quadro(html, "documentos"))
		self.assertIn("101234562", quadro(html, "emitente"))
		self.assertIn("12345678", quadro(html, "emitente"))  # RNTRC
		self.assertIn("GO", quadro(html, "uf_carregamento"))
		self.assertIn("MG", quadro(html, "uf_descarregamento"))
		self.assertIn("1", quadro(html, "qtd_cte"))
		self.assertIn("32.000,0000", quadro(html, "peso"))
		self.assertIn("ABC1D23", quadro(html, "veiculo"))
		self.assertIn("ZE DA ESTRADA", quadro(html, "condutor"))
		self.assertIn("123456789012", quadro(html, "ciot"))
		self.assertIn("SEGURADORA FICTICIA", quadro(html, "seguro"))
		self.assertIn("APOL123", quadro(html, "seguro"))
		self.assertIn("Goiânia", quadro(html, "percurso"))
		self.assertIn("Uberlândia", quadro(html, "percurso"))
		self.assertIn(mdfe.protocolo, quadro(html, "protocolo"))
		self.assertEqual(modulos_do_svg(html)[10:-10], dacte.code128c(mdfe.chave))

	def test_o_documento_sai_do_xml_autorizado_mesmo_com_a_nota_editada_depois(self):
		nota = self.emitir_e_processar(self.nova_nota())
		frappe.db.set_value("Nota", nota.name, {"produto": "Milho", "valor_frete": 9999, "ciot": "999999999999"})
		nota.reload()
		for tipo in ("CT-e", "MDF-e"):
			with self.subTest(tipo=tipo):
				html = dacte.html(nota, self.documento(nota, tipo))
				self.assertIn("Soja em grãos", html)
				self.assertNotIn("Milho", html)
				self.assertNotIn("9.999", html)
				self.assertNotIn("999999999999", html)

	def test_pdf_em_a4_retrato(self):
		if not pango():
			self.skipTest("WeasyPrint sem o Pango nesta máquina; no CI roda")
		from pypdf import PdfReader

		nota = self.emitir_e_processar(self.nova_nota())
		for tipo in ("CT-e", "MDF-e"):
			with self.subTest(tipo=tipo):
				pagina = PdfReader(io.BytesIO(dacte.pdf(nota, self.documento(nota, tipo)))).pages[0]
				largura, altura = float(pagina.mediabox.width), float(pagina.mediabox.height)
				self.assertAlmostEqual(largura, 595.28, delta=1)  # 210 mm
				self.assertAlmostEqual(altura, 841.89, delta=1)  # 297 mm


class TestDacteDoRegimeNormal(Aliquotas, Emissao):
	def setUp(self):
		super().setUp()
		self.como(self.eu, certificado.salvar_emitente, regime="3")
		frappe.db.commit()  # nosemgrep

	def test_imposto_traz_cst_base_aliquota_e_valor_do_icms_e_o_ibs_e_a_cbs(self):
		self.aliquota(uf_fim="MG", cst="00", aliquota=12)
		nota = self.emitir_e_processar(self.nova_nota())
		imposto = quadro(dacte.html(nota, self.documento(nota, "CT-e")), "imposto")
		for esperado in ("00", "1.500,00", "12,00", "180,00"):  # ICMS00 do test_tributos
			self.assertIn(esperado, imposto)
		# CBS de teste até 28/02/2027; depois, a da resposta gravada da Calculadora
		cbs = ("0,90", "11,88") if datetime.now(dfe.BRASILIA).date() < tributos.INICIO_GTRIBSN else ("11,20", "147,84")
		for esperado in ("000", "000001", "1.320,00", *cbs):
			self.assertIn(esperado, imposto)
