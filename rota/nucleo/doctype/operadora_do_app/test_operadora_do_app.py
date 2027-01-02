"""Operadora do app (#77): vazia, entra no que falta para produção; preenchida, os e-mails, a cobrança e os termos
dizem quem opera o app. Só dados fictícios."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import correio, modelos_de_email
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import pendencias
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import DOCTYPE, com_operadora, contato, identificacao
from rota.nucleo.documentos import completar_cnpj
from rota.web import TelaEmissor

FICTICIA = {
	"razao_social": "OPERADORA FICTICIA DE TESTE LTDA", "cnpj": completar_cnpj("907310980001"),
	"logradouro": "Rua de Teste", "numero": "1", "bairro": "Centro", "municipio": "Brasília", "uf": "DF",
	"cep": "70000000", "email": "atendimento-teste@example.com", "telefone": "+55 61 0000-0000",
	"empresa_erp": "Empresa fictícia de teste", "contato_tecnico": "Pessoa Ficticia",
}  # fmt: skip


def preencher(**dados):
	frappe.get_doc(DOCTYPE).update({**FICTICIA, **dados}).save()


def limpar():
	frappe.db.delete("Singles", {"doctype": DOCTYPE})
	frappe.clear_document_cache(DOCTYPE, DOCTYPE)


def faltas():
	return [p["item"] for p in pendencias(frappe.get_doc("Configuracao do Emissor"), "Produção")]


class TestOperadora(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()
		limpar()

	def test_vazia_cada_campo_entra_no_que_falta_e_nada_vai_nos_textos(self):
		limpar()
		self.assertIn("Operadora do app: Razão social", faltas())
		self.assertIn("Operadora do app: Empresa no ERP", faltas())
		self.assertEqual(identificacao(), "")
		self.assertEqual(com_operadora("Plano"), "Plano")

	def test_o_contato_do_atendimento_vai_na_pagina_do_app_antes_de_entrar(self):
		limpar()
		self.assertIsNone(contato())
		preencher(telefone="+55 61 3333-4444")
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		pagina = TelaEmissor("emissor/entrar").render().get_data(as_text=True)
		dados = json.loads(pagina.split("globalThis.rota = ")[1].split(";</script>")[0])
		quem = dados["suporte"].pop("empresa")
		self.assertEqual(dados["suporte"], {"email": "atendimento-teste@example.com", "telefone": "(61) 3333-4444", "ligar": "+556133334444"})
		# Lei DF 4.660/2011, art. 1º: CNPJ, endereço, telefone e e-mail na página principal.
		for parte in ("CNPJ 90.731.098/0001-", "Rua de Teste, 1, Centro, Brasília/DF", "atendimento-teste@example.com", "(61) 3333-4444"):
			self.assertIn(parte, quem)

	def test_telefone_que_a_sefaz_recusaria_nao_entra(self):
		with self.assertRaises(frappe.ValidationError):
			preencher(telefone="0000-0000")

	def test_preenchida_sai_do_que_falta_e_vai_no_rodape_do_email_e_na_cobranca(self):
		preencher()
		self.assertFalse([f for f in faltas() if f.startswith("Operadora do app")])
		quem = identificacao()
		self.assertEqual(
			quem,
			"OPERADORA FICTICIA DE TESTE LTDA, CNPJ 90.731.098/0001-"
			+ FICTICIA["cnpj"][-2:]
			+ ", Rua de Teste, 1, Centro, Brasília/DF. Atendimento: atendimento-teste@example.com (61) 0000-0000",
		)
		self.assertEqual(com_operadora("Plano Bom Trecho"), f"Plano Bom Trecho ({quem})")

		correio.enviar("destino-teste-77@example.com", modelos_de_email.CNTA_ABRIU, {})
		texto = frappe.db.get_value("E-mail Simulado", {"destino": "destino-teste-77@example.com"}, "texto")
		self.assertIn(f"\n\n{quem}\n\nTermos de uso: ", texto)

	def test_trocar_a_operadora_troca_os_textos_sem_versao_nova(self):
		preencher()
		preencher(razao_social="OUTRA OPERADORA FICTICIA LTDA")
		self.assertTrue(identificacao().startswith("OUTRA OPERADORA FICTICIA LTDA, CNPJ"))

	def test_cnpj_invalido_e_recusado(self):
		with self.assertRaises(frappe.ValidationError):
			preencher(cnpj="11111111111111")
