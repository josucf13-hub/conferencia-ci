import frappe
from frappe.tests import UnitTestCase

from rota.nucleo import municipios


class TestMunicipios(UnitTestCase):
	def test_acha_o_codigo_pelo_nome_sem_acento_nem_maiuscula(self):
		self.assertEqual(municipios.codigo("GOIANIA", "go"), "5208707")
		self.assertEqual(municipios.codigo("Santa Bárbara d'Oeste", "SP"), "3545803")
		self.assertEqual(municipios.codigo("SANTA BARBARA D OESTE", "SP"), "3545803")

	def test_a_busca_mostra_as_cidades_da_uf_e_todas_quando_ela_nao_tem(self):
		self.assertEqual(municipios.buscar("uberl", "MG"), [{"municipio": "Uberlândia", "uf": "MG"}])
		self.assertEqual({c["uf"] for c in municipios.buscar("goian", "MG")}, {"MG"})
		self.assertIn({"municipio": "Goiânia", "uf": "GO"}, municipios.buscar("goiânia", "SC"))
		self.assertEqual(municipios.buscar("Goiânia", "GO"), [])  # já é ela
		self.assertEqual(municipios.buscar("go"), [])
		self.assertLessEqual(len(municipios.buscar("santa")), 6)

	def test_sugere_o_nome_parecido_e_recusa_cidade_de_outra_uf(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Você quis dizer Uberlândia"):
			municipios.codigo("Uberlandya", "MG")
		with self.assertRaisesRegex(frappe.ValidationError, "Não achamos Goiânia em MG"):
			municipios.codigo("Goiânia", "MG")
