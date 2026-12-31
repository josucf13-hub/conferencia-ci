"""Visão geral do Desk (#77): a lista "O que falta para produção" sai do que está vazio ou simulado, e só a equipe a lê."""

import frappe
from frappe.utils import add_days, getdate
from frappe.tests import IntegrationTestCase

from rota.emissor import visao_geral
from rota.nucleo import adaptadores


def itens():
	return {p["item"]: p["trava"] for p in visao_geral.o_que_falta()}


class TestOQueFalta(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")

	def test_no_simulado_lista_o_ambiente_os_precos_e_as_chaves_desligadas(self):
		frappe.db.set_single_value(
			adaptadores.CONFIG, {"ambiente": "Simulado", "plano_preco_veiculo": None, "cobranca_ativa": 0}
		)
		falta = itens()
		self.assertEqual(falta["Ambiente: Simulado"], "")
		self.assertIn("Cobrança (Asaas): desligado no Desk", falta)
		self.assertIn("Preço por mês, por veículo de tração", falta)
		self.assertEqual(falta["e-CNPJ A1 da CNTA: envie pelo botão Enviar A1"], "CNTA")

	def test_chave_ligada_e_preco_preenchido_saem_da_lista(self):
		frappe.db.set_single_value(adaptadores.CONFIG, {"plano_preco_veiculo": 11.11, "cobranca_ativa": 1})
		falta = itens()
		self.assertNotIn("Cobrança (Asaas): desligado no Desk", falta)
		self.assertNotIn("Preço por mês, por veículo de tração", falta)

	def test_quem_nao_e_da_equipe_nao_le(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			visao_geral.o_que_falta()

	def test_o_bloco_e_as_contagens_estao_na_pagina_inicial(self):
		pagina = frappe.get_doc("Workspace", visao_geral.WORKSPACE)
		self.assertEqual([b.custom_block_name for b in pagina.custom_blocks], [visao_geral.BLOCO])
		self.assertEqual(
			sorted(c.label for c in pagina.charts), ["Assinaturas por situação", "Certificados por situação", "Notas por situação"]
		)
		self.assertTrue(frappe.db.exists("Custom HTML Block", visao_geral.BLOCO))

	def test_assinaturas_atrasadas_conta_so_quem_passou_dos_7_dias(self):
		antes = visao_geral.assinaturas_atrasadas()["value"]
		for dias in (10, 3):  # só a de 10 dias passou do prazo; a de 3 ainda emite
			frappe.get_doc({
				"doctype": "Assinatura", "cnpj": frappe.generate_hash(length=14), "emitente": "x", "situacao": "Assinada",
				"teste_ate": add_days(getdate(), -30),
				"cobrancas": [{"situacao": "Vencida", "vencimento": add_days(getdate(), -dias), "valor": 1}],
			}).insert(ignore_permissions=True, ignore_links=True)  # fmt: skip
		self.assertEqual(visao_geral.assinaturas_atrasadas()["value"], antes + 1)
