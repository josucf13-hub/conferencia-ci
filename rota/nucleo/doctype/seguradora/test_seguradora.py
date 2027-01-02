"""A lista de seguradoras: a carga que vai no app, o que o Desk muda e o que a pessoa vê."""

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import listas
from rota.nucleo.doctype.seguradora.seguradora import semear

YELUM = "61550141000172"


class TestSeguradora(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete("Seguradora")
		semear()

	def test_a_carga_traz_o_nome_antigo_a_origem_e_a_data(self):
		self.assertEqual(frappe.db.count("Seguradora"), 18)
		[yelum] = [s for s in listas.seguradoras() if s.cnpj == YELUM]
		self.assertEqual((yelum.nome, yelum.razao_social, yelum.nomes_antigos), ("Yelum", "YELUM SEGUROS S.A", "Liberty Seguros"))
		doc = frappe.get_doc("Seguradora", YELUM)
		self.assertIn("Receita Federal", doc.origem)
		self.assertEqual(str(doc.conferido_em), "2027-01-01")

	def test_o_que_o_desk_muda_fica_e_a_desmarcada_some_do_app(self):
		frappe.get_doc("Seguradora", YELUM).update({"nome": "Outro nome", "ativo": 0}).save()
		semear()
		self.assertEqual(frappe.db.get_value("Seguradora", YELUM, ["nome", "ativo"]), ("Outro nome", 0))
		self.assertEqual(len(listas.seguradoras()), 17)
		self.assertNotIn(YELUM, [s.cnpj for s in listas.seguradoras()])

	def test_cnpj_entra_sem_pontos_e_o_errado_nao_entra(self):
		nova = {"doctype": "Seguradora", "nome": "Fictícia", "razao_social": "SEGURADORA FICTICIA SA"}
		self.assertEqual(frappe.get_doc({**nova, "cnpj": "11.222.333/0001-81"}).insert().name, "11222333000181")
		self.assertRaisesRegex(frappe.ValidationError, "CNPJ inválido", frappe.get_doc({**nova, "cnpj": "11222333000180"}).insert)
