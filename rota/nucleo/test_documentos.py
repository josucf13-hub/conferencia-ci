"""CPF e CNPJ (numérico e com letras)."""

import base64
import unittest

from frappe.tests import IntegrationTestCase

from rota.nucleo import certificado, documentos
from rota.nucleo.documentos import cnpj_valido, completar_cnpj, documento_valido
from rota.nucleo.test_certificado import SENHA
from rota.tests.certificados import gerar_a1


class TestSemBanco(unittest.TestCase):
	def test_cnpj_alfanumerico_do_exemplo_da_receita(self):
		# IN RFB 2229/2024, perguntas e respostas do CNPJ alfanumérico: 12.ABC.345/01DE tem os dígitos 3 e 5.
		self.assertEqual(completar_cnpj("12ABC34501DE"), "12ABC34501DE35")
		self.assertTrue(cnpj_valido("12ABC34501DE35"))
		self.assertFalse(cnpj_valido("12ABC34501DE36"))
		self.assertFalse(cnpj_valido("12abc34501de35"))  # letra minúscula não é CNPJ

	def test_cnpj_e_cpf_numericos_continuam_como_eram(self):
		self.assertTrue(documento_valido("11222333000181"))
		self.assertFalse(documento_valido("11222333000182"))
		self.assertTrue(documento_valido("52998224725"))
		self.assertFalse(documento_valido("52998224724"))
		self.assertFalse(documento_valido("11111111111"))
		self.assertFalse(documento_valido(None))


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
