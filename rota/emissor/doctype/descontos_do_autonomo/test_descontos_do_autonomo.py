"""Quanto cai na conta do autônomo: os exemplos da norma, o teto do mês, a pessoa física e a tabela do ano que virou."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from rota.emissor.doctype.descontos_do_autonomo import descontos_do_autonomo as descontos

EMPRESA, OUTRA, PESSOA = "11222333000181", "11444777000161", "52998224725"


class TestDescontosdoAutonomo(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete(descontos.DOCTYPE)
		descontos.semear()
		self.do_mes, self.hoje = [], "2026-12-30"
		for alvo, valor in (
			("no_paa", lambda e: e == "CPF"), ("logada", lambda: "eu"), ("_do_mes", lambda d: self.do_mes), ("today", lambda: self.hoje),
		):  # fmt: skip
			p = patch.object(descontos, alvo, valor)
			p.start()
			self.addCleanup(p.stop)
		p = patch.object(descontos.frappe.db, "get_value", self._get_value)
		self._original = frappe.db.get_value
		p.start()
		self.addCleanup(p.stop)
		self.dono = "eu"

	def _get_value(self, doctype, *args, **kwargs):
		return self.dono if doctype == "Emitente" else self._original(doctype, *args, **kwargs)

	def quadro(self, valor, quem=EMPRESA, emitente="CPF"):
		return descontos.quadro(frappe._dict(name="N", emitente=emitente, valor_frete=valor, pagador=lambda: ("X", quem)))

	def test_a_empresa_desconta_inss_sest_senat_e_nada_de_imposto_ate_50_mil(self):
		lido = self.quadro(5000)
		self.assertEqual(lido["linhas"], [["INSS", 110], ["SEST/SENAT", 25], ["Imposto de renda", 0]])
		self.assertEqual((lido["recebe"], lido["por_conta"]), (4865, False))
		self.assertEqual(dict(self.quadro(50000)["linhas"])["Imposto de renda"], 0)

	def test_de_pessoa_fisica_cai_o_frete_inteiro_e_ele_recolhe_20_por_cento(self):
		lido = self.quadro(5000, PESSOA)
		self.assertEqual(lido["linhas"], [["INSS", 200], ["SEST/SENAT", 25]])
		self.assertEqual((lido["recebe"], lido["por_conta"]), (5000, True))
		self.assertIn(descontos.POR_CONTA, lido["textos"])

	def test_o_inss_para_no_teto_do_mes_somando_todos_os_que_pagaram(self):
		self.assertEqual(dict(self.quadro(60000)["linhas"])["INSS"], 932.31)
		self.do_mes = [(OUTRA, 40000)]  # já contou 8.000 dos 8.475,55
		self.assertEqual(self.quadro(5000)["linhas"][:2], [["INSS", 52.31], ["SEST/SENAT", 11.89]])
		self.do_mes = [(OUTRA, 90000)]
		self.assertEqual(self.quadro(5000)["linhas"][:2], [["INSS", 0], ["SEST/SENAT", 0]])

	def test_o_imposto_de_renda_soma_so_o_que_a_mesma_empresa_pagou_no_mes(self):
		# 10% de 60.000 = 6.000; menos 932,31 de INSS = 5.067,69; 27,5% menos 908,73 = 484,88; redução de 179,75.
		self.assertEqual(dict(self.quadro(60000)["linhas"])["Imposto de renda"], 305.13)
		self.do_mes = [(EMPRESA, 50000)]
		self.assertEqual(dict(self.quadro(10000)["linhas"])["Imposto de renda"], 305.13)
		self.do_mes = [(OUTRA, 50000)]
		self.assertEqual(dict(self.quadro(10000)["linhas"])["Imposto de renda"], 0)

	def test_so_o_autonomo_ve_e_so_com_valor_e_quem_paga(self):
		self.assertIsNone(self.quadro(5000, emitente="CNPJ"))
		self.assertIsNone(self.quadro(0))
		self.assertIsNone(self.quadro(5000, None))
		self.dono = "outra pessoa"  # a Empresa que preparou a Nota não vê: a conta usa as outras notas dele
		self.assertIsNone(self.quadro(5000))

	def test_virou_o_ano_o_quadro_diz_de_que_ano_e_e_a_equipe_ve_a_pendencia(self):
		self.assertFalse(descontos.pendencias())
		self.hoje = "2027-01-02"
		self.assertIn("A tabela é a de 2026. A de 2027 ainda não foi cadastrada, e o valor pode mudar.", self.quadro(5000)["textos"])
		[falta] = descontos.pendencias()
		self.assertIn("2027", falta["item"])
		self.assertFalse(falta["trava"])

	def test_as_faixas_vao_em_ordem_e_so_a_ultima_fica_sem_limite(self):
		tabela = frappe.get_last_doc(descontos.DOCTYPE)
		tabela.faixas[0].ate = 9999
		self.assertRaises(frappe.ValidationError, tabela.save)
