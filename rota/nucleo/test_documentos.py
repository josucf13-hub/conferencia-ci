import base64

from frappe.tests import IntegrationTestCase

from rota.nucleo import certificado, documentos
from rota.nucleo.test_certificado import SENHA
from rota.tests.certificados import gerar_a1


class TestDocumentos(IntegrationTestCase):
	def test_o_cnpj_com_letras_vale_com_ou_sem_pontos(self):
		# O exemplo da Receita (IN RFB 2.229/2024): 12.ABC.345/01DE-35.
		self.assertEqual(documentos.so_documento("12.abc.345/01de-35"), "12ABC34501DE35")
		self.assertEqual(documentos.so_documento(None), "")
		self.assertTrue(documentos.cnpj_valido("12ABC34501DE35"))
		self.assertTrue(documentos.documento_valido("12ABC34501DE35"))
		for errado in ("12ABC34501DE36", "12ABC34501DE3A", "12ABC34501DE3", "12abc34501de35", "AAAAAAAAAAAAAA", "00000000000000"):
			self.assertFalse(documentos.cnpj_valido(errado), errado)
		self.assertTrue(documentos.cnpj_valido("11222333000181"))

	def test_o_certificado_com_o_cnpj_com_letras_e_lido(self):
		self.assertEqual(certificado.ler_a1(base64.b64encode(gerar_a1("12ABC34501DE35", SENHA)).decode(), SENHA).cnpj, "12ABC34501DE35")
