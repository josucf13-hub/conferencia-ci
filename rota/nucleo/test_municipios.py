import frappe
from frappe.tests import UnitTestCase

from rota.nucleo import municipios


class TestMunicipios(UnitTestCase):
	def test_acha_o_codigo_pelo_nome_sem_acento_nem_maiuscula(self):
		self.assertEqual(municipios.codigo("GOIANIA", "go"), "5208707")
		self.assertEqual(municipios.codigo("Santa Bárbara d'Oeste", "SP"), "3545803")
		self.assertEqual(municipios.codigo("SANTA BARBARA D OESTE", "SP"), "3545803")

	def test_o_nome_que_so_existe_num_estado_ja_traz_o_estado(self):
		doc = frappe._dict(municipio="goiania", uf=None)
		municipios.preencher(doc, "municipio", "uf", "cod_mun")
		self.assertEqual((doc.municipio, doc.uf, doc.cod_mun), ("Goiânia", "GO", "5208707"))

	def test_o_nome_repetido_sem_estado_fica_por_completar(self):
		doc = frappe._dict(municipio="Bom Jesus", uf=None)
		municipios.preencher(doc, "municipio", "uf", "cod_mun")
		self.assertEqual((doc.uf, doc.cod_mun), (None, None))
		with self.assertRaisesRegex(frappe.ValidationError, "Bom Jesus existe em 5 estados: PB, PI, RN, RS, SC"):
			municipios.codigo("Bom Jesus", None)

	def test_texto_que_nao_e_cidade_nao_passa_nem_sem_estado(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Você quis dizer Uberlândia"):
			municipios.preencher(frappe._dict(municipio="Uberlandya", uf=None), "municipio", "uf", "cod_mun")

	def test_sugere_o_nome_parecido_e_recusa_cidade_de_outra_uf(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Você quis dizer Uberlândia"):
			municipios.codigo("Uberlandya", "MG")
		with self.assertRaisesRegex(frappe.ValidationError, "Não achamos Goiânia em MG"):
			municipios.codigo("Goiânia", "MG")
