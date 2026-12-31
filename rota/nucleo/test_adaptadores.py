"""Registro de adaptadores por ambiente e a resposta do simulador escolhida pelo operador (#75)."""

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import adaptadores
from rota.nucleo.test_entrar import Login


class TestRegistro(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_no_simulado_toda_integracao_responde_pelo_simulador(self):
		self.assertTrue(adaptadores.integracoes())
		for integracao in adaptadores.integracoes():
			self.assertIsInstance(adaptadores.adaptador(integracao), adaptadores.Simulador, integracao)

	def test_trocar_o_ambiente_troca_o_adaptador_sem_mudar_codigo(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "ambiente", "Produção")
		self.assertNotIsInstance(adaptadores.adaptador("email"), adaptadores.Simulador)
		self.assertIsNone(adaptadores.marca())

	def test_ambiente_sem_adaptador_registrado_explica_e_nao_finge(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "ambiente", "Produção")
		so_simulado = {"so_simulado": {"Simulado": ["rota.nucleo.correio.EmailSimulado"]}}
		with (
			self.patch_hooks({"rota_adaptadores": so_simulado}),
			self.assertRaisesRegex(frappe.ValidationError, "Ainda não há adaptador de E-mail"),
		):
			adaptadores.adaptador("so_simulado")

	def test_o_simulado_marca_tudo_sem_valor_fiscal(self):
		self.assertEqual(adaptadores.marca(), "SIMULADO, SEM VALOR FISCAL")

	def test_resposta_fora_da_lista_do_simulador_e_recusada(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Entregar, Falha no envio"):
			adaptadores.escolher_resposta("email", "Autorizar")


class TestRespostaEscolhida(Login):
	"""O operador escolhe a próxima resposta no Desk; o app segue o caminho dela uma vez."""

	def tearDown(self):
		frappe.db.rollback()
		adaptadores.escolher_resposta("email", "Entregar")
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	def test_falha_no_envio_escolhida_nao_manda_o_codigo_e_vale_uma_vez(self):
		adaptadores.escolher_resposta("email", "Falha no envio")
		frappe.db.commit()  # nosemgrep

		# O envio é depois da resposta: a falha vai para o Error Log, e a pessoa pede outro código.
		self.assertEqual(self.chamar("pedir_codigo", cpf=self.cpf, email=self.email).json["message"], {"enviado": True})
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": self.email}))

		self.assertEqual(self.chamar("pedir_codigo", cpf=self.cpf, email=self.email).status_code, 200)
		self.assertTrue(self.codigo_recebido())
