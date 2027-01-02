"""Configuração do Emissor no Desk: ambiente, pendências para ligar, A1 da plataforma e da CNTA (#75)."""

import base64
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import FrappeAPITestCase

from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import (
	bloqueios,
	carregar_a1,
	enviar_a1,
	pendencias,
	testar_conexao,
)
from rota.tests.certificados import gerar_a1

CONFIG = "Configuracao do Emissor"


def configuracao():
	return frappe.get_doc(CONFIG)


class TestAmbiente(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_o_simulador_mostra_o_nome_do_servico_e_grava_o_do_codigo(self):
		linhas = frappe.get_doc(adaptadores.CONFIG).respostas_simulador
		self.assertEqual({r.integracao: r.servico for r in linhas}["autorizador_cte"], "SEFAZ, CT-e")
		self.assertFalse([r.servico for r in linhas if r.servico == r.integracao])

	def test_o_padrao_e_o_simulado(self):
		self.assertEqual(configuracao().ambiente, "Simulado")
		self.assertEqual(adaptadores.ambiente(), "Simulado")

	def test_ir_para_homologacao_sem_certificado_e_recusado_e_explica_o_que_falta(self):
		config = configuracao()
		config.ambiente = "Homologação"
		with self.assertRaises(frappe.ValidationError) as recusa:
			config.save()
		self.assertIn("A1 do Emitente de teste", str(recusa.exception))
		self.assertEqual(adaptadores.ambiente(), "Simulado")


CNPJ_PLATAFORMA = "11222333000181"
CNPJ_CNTA = "11444777000161"
SENHA = "senha-ficticia"


def enviar(qual, pfx, senha=SENHA):
	return enviar_a1(qual, base64.b64encode(pfx).decode(), senha)


class TestEnviarA1(IntegrationTestCase):
	"""O A1 da plataforma e o da CNTA: lidos em memória, conferidos, cifrados e descartados."""

	def tearDown(self):
		frappe.db.rollback()

	def test_a1_valido_fica_cifrado_e_so_o_titular_e_a_validade_aparecem(self):
		arquivos = frappe.db.count("File")
		enviar("plataforma", gerar_a1(CNPJ_PLATAFORMA, SENHA, "PLATAFORMA DE TESTE LTDA"))
		config = configuracao()
		self.assertEqual(config.plataforma_a1_cnpj, CNPJ_PLATAFORMA)
		self.assertEqual(config.plataforma_a1_titular, "PLATAFORMA DE TESTE LTDA")
		self.assertTrue(config.plataforma_a1_validade)
		self.assertEqual(frappe.db.count("File"), arquivos)
		chave, certificado = carregar_a1("plataforma")
		self.assertEqual(chave.public_key().public_numbers(), certificado.public_key().public_numbers())

	def test_senha_errada_explica_sem_guardar_nada(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Senha errada"):
			enviar("plataforma", gerar_a1(CNPJ_PLATAFORMA, SENHA), "outra")
		self.assertFalse(configuracao().plataforma_a1_cnpj)

	def test_a1_vencido_e_recusado(self):
		with self.assertRaisesRegex(frappe.ValidationError, "vencido"):
			enviar("plataforma", gerar_a1(CNPJ_PLATAFORMA, SENHA, dias=-10))

	def test_a1_da_cnta_precisa_ser_do_cnpj_da_cnta(self):
		frappe.db.set_single_value(CONFIG, "cnta_cnpj", CNPJ_CNTA)
		with self.assertRaisesRegex(frappe.ValidationError, "não é da CNTA"):
			enviar("cnta", gerar_a1(CNPJ_PLATAFORMA, SENHA))
		enviar("cnta", gerar_a1(CNPJ_CNTA, SENHA))
		self.assertEqual(configuracao().cnta_a1_cnpj, CNPJ_CNTA)

	def test_arquivo_que_nao_e_certificado_e_recusado(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Senha errada ou arquivo"):
			enviar("plataforma", b"isto nao e um pfx")


def preencher_homologacao(config):
	enviar("plataforma", gerar_a1(CNPJ_PLATAFORMA, SENHA))
	config = configuracao()
	config.update(
		{
			"emissor_nacional_url_homologacao": "https://nfse-restrita.exemplo.test/",
			"emissor_nacional_parametros_url_homologacao": "https://adn-restrita.exemplo.test/parametrizacao",
			"calculadora_url": "https://calculadora.exemplo.test/",
			"helpdesk_email": "suporte@exemplo.test",
			"helpdesk_url": "https://helpdesk.exemplo.test/",
			"helpdesk_chave_api": "chave-ficticia",
			"helpdesk_segredo_api": "segredo-ficticio",
			"vault_chave_ocid": "ocid1.key.oc1.sa-saopaulo-1.ficticia",
			"vault_endpoint_cripto": "https://cripto-ficticio.kms.sa-saopaulo-1.oraclecloud.com",
			"storage_namespace": "nsficticio",
			"storage_bucket": "guarda-legal-ficticia",
			"ocr_bucket": "ocr-fotos-ficticio",  # #69
		}
	)
	if not frappe.db.exists("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}):
		frappe.get_doc(
			{
				"doctype": "Email Account",
				"email_account_name": "Envio de teste",
				"email_id": "envio@exemplo.test",
				"enable_outgoing": 1,
				"default_outgoing": 1,
				"smtp_server": "smtp.exemplo.test",
				"password": "senha-ficticia",
			}
		).insert(ignore_permissions=True)
	return config


class TestTrocarDeAmbiente(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_homologacao_com_tudo_preenchido_liga_e_some_com_os_emails_simulados(self):
		frappe.get_doc({"doctype": "E-mail Simulado", "destino": "a@exemplo.test", "assunto": "Código 123456"}).insert(
			ignore_permissions=True
		)
		config = preencher_homologacao(configuracao())
		config.ambiente = "Homologação"
		# Integração ainda sem adaptador real (o autorizador, até o #59) trava o ambiente; aqui finge que já tem.
		prontas = {
			i: {"Homologação": "rota.nucleo.adaptadores.Real", **c} for i, c in adaptadores.integracoes().items()
		}
		with patch.object(adaptadores, "integracoes", return_value=prontas):
			config.save()
		self.assertEqual(adaptadores.ambiente(), "Homologação")
		self.assertEqual(frappe.db.count("E-mail Simulado"), 0)

	def test_pendencias_de_producao_separam_tac_cnpj_de_tac_cpf(self):
		config = configuracao()
		config.raizes_icp_brasil = None  # o migrate já põe as do ITI; aqui, a Configuração sem nenhuma
		faltas = pendencias(config, "Produção")
		trava = {p["item"]: p["trava"] for p in faltas}
		self.assertEqual(trava["e-CNPJ A1 da CNTA: envie pelo botão Enviar A1"], "CNTA")
		self.assertEqual(trava["Resposta da SVRS sobre o grupo de ICMS do autônomo"], "CNTA")
		self.assertEqual(trava["Tabela de ICMS das 27 UFs revisada pelo contador"], "Certificado próprio")
		self.assertEqual(trava["OCI Vault: OCID da chave mestra"], "Certificado próprio")
		self.assertEqual(trava["Raízes ICP-Brasil (PEM)"], "Certificado próprio")

	def test_o_que_trava_so_o_tac_cpf_nao_segura_a_producao_com_o_paa_desligado(self):
		config = configuracao()
		self.assertFalse([p for p in bloqueios(config, "Produção") if p["trava"] == "CNTA"])
		config.paa_ativo = 1
		self.assertTrue([p for p in bloqueios(config, "Produção") if p["trava"] == "CNTA"])

	def test_o_que_falta_para_o_frete_aparece_e_so_trava_com_o_frete_ligado(self):
		config = configuracao()
		config.paa_ativo = 1  # nem com o PAA ligado o Frete desligado trava
		do_frete = lambda itens: [p["item"] for p in itens if p["trava"] == "Frete"]
		falta = do_frete(pendencias(config, "Produção"))
		self.assertIn("CNH (Datavalid): falta o contrato com o Serpro e com a gerenciadora de consentimento (GCC)", falta)
		self.assertEqual(do_frete(bloqueios(config, "Produção")), [])

		config.frete_ligado = 1
		self.assertEqual(do_frete(bloqueios(config, "Produção")), falta)


class TestAuditoria(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def ultimo_evento(self):
		return frappe.get_last_doc("Evento de Auditoria", filters={"acao": "Configuração do Emissor alterada"}, order_by="name desc")

	def test_mudanca_vira_evento_de_auditoria_sem_o_valor_do_segredo(self):
		config = configuracao()
		config.helpdesk_url = "https://helpdesk.exemplo.test/"
		config.helpdesk_segredo_api = "segredo-que-nao-aparece"
		config.save()
		mudanca = self.ultimo_evento().mudanca
		self.assertIn("https://helpdesk.exemplo.test/", mudanca)
		self.assertIn('"helpdesk_segredo_api": "alterado"', mudanca)
		self.assertNotIn("segredo-que-nao-aparece", mudanca)

	def test_envio_do_a1_vira_evento_sem_a_chave(self):
		enviar("plataforma", gerar_a1(CNPJ_PLATAFORMA, SENHA))
		mudanca = self.ultimo_evento().mudanca
		self.assertIn(CNPJ_PLATAFORMA, mudanca)
		self.assertNotIn("PRIVATE KEY", mudanca)
		self.assertNotIn(SENHA, mudanca)


class TestTestarConexao(IntegrationTestCase):
	def test_no_simulado_o_botao_explica_que_nada_sai_para_a_rede(self):
		self.assertIn("Nada sai para a rede", testar_conexao("email"))

	def test_fora_do_simulado_sem_configuracao_explica_o_que_falta(self):
		frappe.db.set_single_value(CONFIG, "ambiente", "Produção")
		try:
			self.assertIn("por e-mail para", testar_conexao("helpdesk"))
			self.assertIn("falta a chave mestra e o endereço do cofre, na Configuração do Emissor", testar_conexao("cifra"))
		finally:
			frappe.db.rollback()


class TestSegredosPelaAPI(FrappeAPITestCase):
	"""Nem o Administrator recebe o A1 ou o segredo do Helpdesk pela API."""

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("__Auth", {"doctype": CONFIG})
		for campo in ("plataforma_a1_titular", "plataforma_a1_cnpj", "plataforma_a1_validade", "raizes_icp_brasil"):
			frappe.db.set_single_value(CONFIG, campo, None)
		frappe.db.commit()  # nosemgrep

	def test_a1_e_segredo_nao_voltam_pela_api(self):
		enviar("plataforma", gerar_a1(CNPJ_PLATAFORMA, SENHA))
		config = configuracao()
		config.helpdesk_segredo_api = "segredo-ficticio"
		config.save()
		frappe.db.commit()  # nosemgrep
		for caminho, dados in (
			(f"/api/resource/{CONFIG}/{CONFIG}", {}),
			(f"/api/v2/document/{CONFIG}/{CONFIG}", {}),
			("/api/method/frappe.desk.form.load.getdoc", {"doctype": CONFIG, "name": CONFIG}),
		):
			resposta = self.get(urljoin(self.site_url, caminho), {"sid": self.sid, **dados})
			self.assertEqual(resposta.status_code, 200, caminho)
			self.assertIn(CNPJ_PLATAFORMA, resposta.text, caminho)
			for segredo in ("PRIVATE KEY", "envelope", '"chave"', "segredo-ficticio", SENHA):
				self.assertNotIn(segredo, resposta.text, caminho)
