"""Visão geral do Desk (#77): a lista "O que falta para produção" sai do que está vazio ou simulado, e só a equipe a lê."""

import frappe
from frappe.utils import add_days, getdate
from frappe.tests import IntegrationTestCase

from rota.emissor import visao_geral
from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import QUEM_PREENCHE
from rota.nucleo.doctype.assinatura.assinatura import atrasadas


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
		self.assertIn("Preencher o ambiente: hoje é Simulado, e para abrir ele passa a Produção", falta)
		self.assertIn("Cobrança (Asaas): ligar, depois dos preços e da chave", falta)
		self.assertIn("Preencher Preço por mês, por veículo de tração", falta)

	def test_cada_item_diz_quem_faz_onde_e_se_e_para_agora(self):
		frappe.db.set_single_value(adaptadores.CONFIG, {"ambiente": "Simulado", "calculadora_url": None, "plano_preco_veiculo": None, "dpo_nome": None})
		frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
		por_link = {p["link"]: p for p in visao_geral.o_que_falta()}
		for campo, quem, quando in (
			("calculadora_url", "a equipe técnica", "Agora"),
			("plano_preco_veiculo", "a operadora", "Antes de abrir para clientes"),
			("dpo_nome", "a operadora", "Antes de abrir para clientes"),
		):
			with self.subTest(campo=campo):
				p = por_link[f"/desk/configuracao-do-emissor#{campo}"]
				self.assertEqual((p["quem"], p["quando"]), (quem, quando))
		self.assertEqual(por_link["/desk/texto-legal"]["quem"], "o advogado")
		self.assertEqual([p["quando"] for p in visao_geral.o_que_falta()], sorted((p["quando"] for p in visao_geral.o_que_falta())))

	def test_quem_preenche_e_o_mesmo_na_configuracao_e_na_visao_geral(self):
		vazios = ("helpdesk_email", "ocr_bucket", "asaas_chave", "nfse_servico_codigo")
		frappe.db.set_single_value(adaptadores.CONFIG, {"ambiente": "Simulado", "cobranca_ativa": 1, **dict.fromkeys(vazios)})
		frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
		lista = visao_geral.o_que_falta()
		for campo in vazios:
			with self.subTest(campo=campo):
				achados = [p["quem"] for p in lista if p["link"].endswith(f"#{campo}")]
				self.assertEqual(achados, [QUEM_PREENCHE[campo]])
				item = next(p["item"] for p in lista if p["link"].endswith(f"#{campo}"))
				self.assertTrue(item.startswith("Preencher "), item)
				self.assertEqual(item.count("Asaas"), int(campo == "asaas_chave"), item)
		self.assertEqual(QUEM_PREENCHE["helpdesk_email"], "a equipe técnica")
		self.assertIn("Preencher Helpdesk: E-mail que recebe os chamados", [p["item"] for p in lista])

	def test_o_que_e_da_cnta_so_conta_com_o_paa_ligado(self):
		da_cnta = lambda: {i for i, trava in itens().items() if trava == "CNTA" or i.startswith("ICMS do autônomo")}
		for ligado in (0, 1):
			frappe.db.set_single_value(adaptadores.CONFIG, "paa_ativo", ligado)
			frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
			with self.subTest(ligado=ligado):
				self.assertEqual("e-CNPJ A1 da CNTA: envie pelo botão Enviar A1" in da_cnta(), bool(ligado))
				self.assertEqual(bool(da_cnta()), bool(ligado))

	def test_chave_ligada_e_preco_preenchido_saem_da_lista(self):
		frappe.db.set_single_value(adaptadores.CONFIG, {"plano_preco_veiculo": 11.11, "cobranca_ativa": 1})
		falta = itens()
		self.assertNotIn("Cobrança (Asaas): ligar, depois dos preços e da chave", falta)
		self.assertNotIn("Preencher Preço por mês, por veículo de tração", falta)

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
		antes, criadas = visao_geral.assinaturas_atrasadas()["value"], []
		for dias in (10, 3):  # só a de 10 dias passou do prazo; a de 3 ainda emite
			frappe.get_doc({
				"doctype": "Assinatura", "cnpj": frappe.generate_hash(length=14), "emitente": "x", "situacao": "Assinada",
				"teste_ate": add_days(getdate(), -30),
				"cobrancas": [{"situacao": "Vencida", "vencimento": add_days(getdate(), -dias), "valor": 1}],
			}).insert(ignore_permissions=True, ignore_links=True)  # fmt: skip
			criadas.append(frappe.get_last_doc("Assinatura").name)
		self.assertEqual(visao_geral.assinaturas_atrasadas()["value"], antes + 1)
		self.assertEqual([n in atrasadas() for n in criadas], [True, False])
		# o formulário diz o mesmo que a lista
		for nome, esperado in zip(criadas, (True, False), strict=True):
			doc = frappe.get_doc("Assinatura", nome)
			doc.run_method("onload")
			self.assertEqual((doc.get_onload("atrasada"), doc.situacao), (esperado, "Assinada"))
