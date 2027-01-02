"""Registro de adaptadores por ambiente e a resposta do simulador escolhida pelo operador (#75)."""

from unittest.mock import patch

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
			ambiente = "Simulado" if integracao in adaptadores.DO_EMITENTE else None
			self.assertIsInstance(adaptadores.adaptador(integracao, ambiente), adaptadores.Simulador, integracao)

	def test_no_simulado_a_integracao_com_os_campos_preenchidos_atende_de_verdade(self):
		"""Campo preenchido liga a de verdade; faltando um, segue no falso. A SEFAZ nunca sai de campo preenchido."""
		config = frappe.get_doc(adaptadores.CONFIG)
		config.db_set({c: None for n in adaptadores.integracoes() for c in adaptadores.simulador(n).campos if c != "helpdesk_segredo_api"})
		com_campos = {n: adaptadores.simulador(n).campos for n in adaptadores.integracoes() if adaptadores.simulador(n).campos}
		self.assertEqual(set(com_campos), {"helpdesk", "ocr", "armazenamento", "trilha", "calculadora", "rota_de_caminhao", "mapa"})
		for integracao, campos in com_campos.items():
			with self.subTest(integracao=integracao):
				frappe.db.set_single_value(adaptadores.CONFIG, {c: "https://exemplo.test" for c in campos[1:]})
				if len(campos) > 1:
					self.assertTrue(issubclass(adaptadores.classe(integracao), adaptadores.Simulador))
				frappe.db.set_single_value(adaptadores.CONFIG, campos[0], "https://exemplo.test")
				self.assertTrue(issubclass(adaptadores.classe(integracao), adaptadores.Real))
				frappe.db.set_single_value(adaptadores.CONFIG, {c: None for c in campos})
		frappe.db.set_single_value(adaptadores.CONFIG, "calculadora_url", "https://exemplo.test")
		self.assertIsInstance(adaptadores.adaptador("calculadora", "Simulado"), adaptadores.Real)
		self.assertIsInstance(adaptadores.adaptador("autorizador_cte", "Simulado"), adaptadores.Simulador)
		self.assertRegex(adaptadores.quem_atende(), r"^De verdade: Calculadora de Tributos \(Receita\)\. Pelo certificado")

	def test_o_piloto_da_calculadora_nunca_sai_do_site_de_testes(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "calculadora_url", "https://piloto-cbs.tributos.gov.br/servico/calculadora-consumo/api")
		for ambiente in ("Simulado", "Homologação"):
			with self.subTest(ambiente=ambiente), patch("requests.post") as rede, patch("requests.get", rede):
				achada = adaptadores.adaptador("calculadora", ambiente)
				self.assertTrue(isinstance(achada, adaptadores.Simulador) or not achada.url)
				rede.assert_not_called()
		with patch.object(frappe.local, "conf", frappe._dict(frappe.conf, allow_tests=0)):
			self.assertIsInstance(adaptadores.adaptador("calculadora", "Simulado"), adaptadores.Real)

	def test_cep_e_cnpj_sao_de_verdade_fora_do_site_de_testes(self):
		with patch.object(frappe.local, "conf", frappe._dict(frappe.conf, allow_tests=0)):
			self.assertIsInstance(adaptadores.adaptador("consulta"), adaptadores.Real)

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

	def test_a_falha_escolhida_nao_prende_os_avisos_em_tempo_real(self):
		"""O commit de quem gasta a escolha zerava a fila do rollback: a lista de avisos ficava presa e nada mais saía."""
		adaptadores.escolher_resposta("email", "Falha no envio")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		adaptadores.proxima_resposta("email")
		frappe.publish_realtime("desfeito", {"n": 1}, user="Administrator", after_commit=True)
		frappe.db.rollback()  # o que a resposta de falha provoca
		with patch("frappe.realtime.emit_via_redis") as sai:
			frappe.publish_realtime("nota", {"n": 2}, user="Administrator", after_commit=True)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual([c.args[:2] for c in sai.call_args_list], [("nota", {"n": 2})])
