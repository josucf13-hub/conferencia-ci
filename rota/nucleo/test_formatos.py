import datetime

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import formatos


class TestFormatos(IntegrationTestCase):
	def test_cada_formato_do_brasil(self):
		for formatar, cru, lido in (
			(formatos.documento, "52998224725", "529.982.247-25"),
			(formatos.documento, "529.982.247-25", "529.982.247-25"),
			(formatos.documento, "11222333000181", "11.222.333/0001-81"),
			(formatos.documento, "12ABC34501DE35", "12.ABC.345/01DE-35"),
			(formatos.telefone, "61982052355", "(61) 98205-2355"),
			(formatos.telefone, "5561982052355", "(61) 98205-2355"),
			(formatos.telefone, "6133334444", "(61) 3333-4444"),
			(formatos.cep, "74000000", "74000-000"),
			(formatos.placa, "ABC1234", "ABC-1234"),
			(formatos.placa, "ABC1D23", "ABC1D23"),
			(formatos.chave, "52261299888777000166570010000007771123456789", "5226 1299 8887 7700 0166 5700 1000 0007 7711 2345 6789"),
			(formatos.numero, 8500, "8.500"),
			(formatos.numero, 8500.5, "8.500,5"),
			(formatos.numero, 0, "0"),
			(formatos.peso, 32000, "32.000 kg"),
			(formatos.reais, 4500, "R$ 4.500,00"),
			(formatos.reais, "1234567.891", "R$ 1.234.567,89"),
			(formatos.percentual, 12.5, "12,5%"),
			(formatos.pix, "11222333000181", "11.222.333/0001-81"),
			(formatos.pix, "33444555000172", "33.444.555/0001-72"),  # o dígito não bate, mas 14 posições só podem ser CNPJ
			(formatos.pix, "12ABC34501DE35", "12.ABC.345/01DE-35"),
			(formatos.pix, "+5561982052355", "(61) 98205-2355"),
			(formatos.pix, "ze@exemplo.com", "ze@exemplo.com"),
			(formatos.data, "2027-01-04", "04/01/2027"),
			(formatos.data_hora, datetime.datetime(2026, 12, 30, 8, 5), "30/12/2026 08:05"),
		):
			with self.subTest(cru=cru):
				self.assertEqual(formatar(cru), lido)

	def test_o_que_nao_tem_o_tamanho_certo_volta_como_veio(self):
		"""Nunca some nem se corta um dado: a pessoa vê o que está guardado."""
		self.assertEqual(formatos.documento("123"), "123")
		self.assertEqual(formatos.placa("-"), "-")
		self.assertEqual(formatos.chave(None), "")
		self.assertEqual(formatos.data(None), "")

	def test_a_data_nao_depende_da_configuracao_do_site(self):
		antes = frappe.db.get_default("date_format")
		self.addCleanup(frappe.db.set_default, "date_format", antes)
		frappe.db.set_default("date_format", "mm-dd-yyyy")
		self.assertEqual(formatos.data("2027-01-04"), "04/01/2027")
