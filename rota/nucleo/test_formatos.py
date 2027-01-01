import datetime

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import formatos
from rota.tests.escritas import aparece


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
			(formatos.placas, "ABC1234, DEF1D23", "ABC-1234, DEF1D23"),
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

	def test_o_campo_sai_no_formato_dele_sem_perder_casa(self):
		"""O que Baixar meus dados mostra: a latitude vai até a nona casa do banco, e o ano não ganha ponto."""
		for campo, tipo, cru, lido in (
			("latitude", "Float", -16.686891234, "-16,686891234"),
			("peso_kg", "Float", 28000, "28.000"),
			("cap_kg", "Int", 30000, "30.000"),
			("distancia_m", "Int", 1200, "1.200"),
			("ano_mes", "Data", "202612", "202612"),
			("numero", "Int", 12345, "12345"),
			("troca_placas", "Data", "ABC1234, DEF1D23", "ABC-1234, DEF1D23"),
			("externo_documento", "Data", "12ABC34501DE35", "12.ABC.345/01DE-35"),
			("placas", "Data", None, ""),
		):
			with self.subTest(campo):
				self.assertEqual(formatos.do_campo(campo, tipo, cru), lido)

	def test_a_varredura_enxerga_o_dinheiro_e_a_coordenada_como_a_tela_mostra(self):
		"""Quem procura o valor de outra pessoa só como está no banco não o acha no arquivo nem na tela (31/12/2026)."""
		self.assertTrue(aparece("5123.45", "Você recebeu R$ 5.123,45."))
		self.assertTrue(aparece("-16.3512", "Posição: -16,3512"))
		self.assertFalse(aparece("5123.45", "Você recebeu R$ 5.123,46."))
		self.assertFalse(aparece("ana@exemplo.com", "R$ 0,00"))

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
