import unittest

from rota.emissor.validacao_xml import PASTA_XSD, XMLInvalido, validar_xml

MINIMO = "teste-helper/minimo.xsd"
NS = 'xmlns="http://rota.localhost/teste"'


class TestValidacaoXML(unittest.TestCase):
	def test_xml_conforme_o_esquema_passa(self):
		validar_xml(f"<nota {NS}><numero>7</numero></nota>", MINIMO)

	def test_xml_fora_do_esquema_falha_dizendo_onde(self):
		with self.assertRaises(XMLInvalido) as erro:
			validar_xml(f"<nota {NS}><numero>zero</numero></nota>".encode(), MINIMO)
		self.assertIn("numero", str(erro.exception))
		self.assertTrue(erro.exception.erros)

	def test_esquema_inexistente_falha_com_o_caminho(self):
		with self.assertRaises(FileNotFoundError) as erro:
			validar_xml("<x/>", "nao-existe/x.xsd")
		self.assertIn("nao-existe/x.xsd", str(erro.exception))

	def test_cte_vazio_nao_passa_no_xsd_oficial(self):
		with self.assertRaises(XMLInvalido) as erro:
			validar_xml(
				'<CTe xmlns="http://www.portalfiscal.inf.br/cte"/>', "cte-nt2026005-sn-1.01/cte_v4.00.xsd"
			)
		self.assertIn("infCte", str(erro.exception))

	def test_todos_os_xsd_do_repositorio_compilam(self):
		esquemas = sorted(p.relative_to(PASTA_XSD).as_posix() for p in PASTA_XSD.rglob("*.xsd"))
		self.assertGreater(len(esquemas), 100)
		for esquema in esquemas:
			with self.subTest(esquema=esquema):
				# XML vazio: só interessa que o esquema compile, não que o documento passe.
				with self.assertRaises(XMLInvalido):
					validar_xml("<vazio/>", esquema)
