"""Retomada da conta pelo dono do CPF (#63 e #62, decisão do Josué em 23/12/2026), pelo HTTP de verdade.

Um intruso cadastrou primeiro o CPF com o e-mail dele e mandou um arquivo de chaves qualquer antes de a
SVRS ter o CPF no feed: os códigos iam para ele e o aparelho dele ficou registrado. O dono retoma sem
estar logado, com a prova e um código no e-mail novo. Fronteiras falsas só nos adaptadores do Simulado (DFeDistPAA, revogação, cifra e e-mail).
"""

import base64
import json
import random
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import get_test_client, get_url
from frappe.utils.password import update_password

from rota.nucleo import aparelho, auditoria, certificado, retomada, test_cadastro, test_vinculo_paa, vinculo_paa
from rota.nucleo.test_aparelho import NoAparelho, Navegador
from rota.nucleo.test_app_nativo import NoApp
from rota.nucleo.test_certificado import gerar_cnpj
from rota.nucleo.test_entrar import Login, gerar_cpf, novo_ip
from rota.nucleo.test_vinculo_paa import CONFIG, arquivo_de_chaves, gerar_chaves
from rota.tests.certificados import gerar_a1

SENHA = "senha-ficticia-do-a1"


class TestRetomada(Login):
	entrar = test_cadastro.TestCadastro.entrar
	# Pelo módulo: a classe importada pelo nome faria o unittest rodar os testes dela de novo aqui.
	zerar_feed = test_vinculo_paa.TestVinculoPAA.zerar_feed
	tac_cpf = test_vinculo_paa.TestVinculoPAA.tac_cpf
	api = test_vinculo_paa.TestVinculoPAA.api
	enviar = test_vinculo_paa.TestVinculoPAA.enviar
	meu = test_vinculo_paa.TestVinculoPAA.meu
	pes_vincula = test_vinculo_paa.TestVinculoPAA.pes_vincula
	ler_feed = test_vinculo_paa.TestVinculoPAA.ler_feed
	no_celular_novo = NoAparelho.no_celular_novo
	no_app, codigo, autorizar, token, com_token, renovar = (
		NoApp.no_app, NoApp.codigo, NoApp.autorizar, NoApp.token, NoApp.com_token, NoApp.renovar,
	)  # fmt: skip

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(CONFIG, "paa_ativo", 1)
		self.zerar_feed()
		self.intruso = self.eu = self.entrar()
		self.intruso.navegador = Navegador()
		self.tac_cpf(self.intruso)
		self.assertEqual(self.enviar(gerar_chaves()).status_code, 200)  # antes do feed: fica "Chaves enviadas"
		self.assertTrue(self.usuario_logado_de(self.intruso))
		intruso = frappe.db.get_value("Pessoa", {"cpf": self.intruso.cpf})
		update_password(intruso, "481729", "Pessoa", "pin")  # o PIN que o intruso criou
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão
		self.dono = SimpleNamespace(
			cliente=get_test_client(),
			cpf=self.intruso.cpf,
			email=f"dono-{frappe.generate_hash(length=8)}@exemplo.com",
			# O Evento de Auditoria não se apaga (cadeia de hash): IP e CPF novos a cada teste, para o limite.
			ip=novo_ip(),
			navegador=Navegador(),
		)
		self.emails.append(self.dono.email)

	def tearDown(self):
		frappe.db.rollback()
		pessoas = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")
		vinculos = frappe.get_all("Vinculo PAA", {"cpf": ["in", self.cpfs]}, pluck="name")
		frappe.db.delete("__Auth", {"doctype": "Vinculo PAA", "name": ["in", vinculos]})
		frappe.db.delete("Vinculo PAA", {"name": ["in", vinculos]})
		for tabela in ("Emitente", "Aparelho", "Caminhoneiro"):
			frappe.db.delete(tabela, {"pessoa": ["in", pessoas]})
		self.zerar_feed()
		frappe.db.set_single_value(CONFIG, {"paa_ativo": 0, "raizes_icp_brasil": None})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown do Login começa com rollback
		super().tearDown()

	def chamar_retomada(self, metodo, ator, **dados):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão e precisa ver a raiz fictícia e o feed
		resposta = make_request(
			ator.cliente.post,
			(urljoin(get_url(), f"/api/method/rota.nucleo.retomada.{metodo}"),),
			{
				"json": {"cpf": ator.cpf, "chave_aparelho": ator.navegador.publica(), **dados},
				"headers": {"X-Forwarded-For": ator.ip, "User-Agent": "Teste/1.0"},
			},
		)
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição gravou
		return resposta

	def retomar(self, ator=None, cpf=None, email=None, **prova):
		ator = ator or self.dono
		return self.chamar_retomada("retomar", ator, cpf=cpf or ator.cpf, email=email or ator.email, **prova)

	def confirmar(self, ator=None, email=None):
		"""O `ator` confirma com o último código que chegou ao `email` (o dele, se não disser)."""
		ator = ator or self.dono
		return self.chamar_retomada("confirmar", ator, codigo=self.codigo_recebido(email or ator.email))

	def a1(self, cpf):
		return {"pfx_secret": base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, cpf=cpf)).decode(), "password": SENHA}

	def chaves(self, chave):
		return {"arquivo_secret": arquivo_de_chaves(chave)[0]}

	def usuario_logado_de(self, ator):
		resposta = make_request(ator.cliente.get, (urljoin(get_url(), "/api/method/frappe.auth.get_logged_user"),))
		return resposta.json.get("message") if resposta.status_code == 200 else None

	def pessoa(self):
		return frappe.get_doc("Pessoa", {"cpf": self.dono.cpf})

	def aparelhos(self):
		return dict(frappe.get_all("Aparelho", {"pessoa": self.pessoa().name}, ["chave_publica", "situacao"], as_list=True))

	def assert_ultimo_codigo_foi_para(self, ator):
		frappe.db.rollback()  # leitura nova: enxerga o que o HTTP gravou
		self.assertEqual(frappe.get_last_doc("Codigo de Acesso", {"cpf": self.dono.cpf}).destino, ator.email)

	def assert_nada_mudou(self):
		self.assertEqual(self.pessoa().email, self.intruso.email)
		self.assertTrue(self.usuario_logado_de(self.intruso))
		self.assertIsNone(self.usuario_logado_de(self.dono))
		self.assertEqual(self.aparelhos(), {self.intruso.navegador.publica(): "Ativo"})
		self.assertFalse(auditoria.contar(["Conta retomada"], "2000-01-01", "cpf", self.dono.cpf))

	def assert_conta_passou_ao_dono(self, resposta, prova, apagados=()):
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(resposta.json["message"]["destino"][0], "d")
		self.assert_nada_mudou()  # a prova sozinha não troca nada: falta o código do e-mail novo
		resposta = self.confirmar()
		self.assertEqual(resposta.status_code, 200, resposta.text)
		pessoa = self.pessoa()
		self.assertEqual(pessoa.email, self.dono.email)
		self.assertEqual(self.usuario_logado_de(self.dono), pessoa.usuario)
		self.assertIsNone(self.usuario_logado_de(self.intruso), "a sessão do intruso cai")
		self.assertFalse(aparelho.tem_pin(pessoa.name))  # o PIN do intruso não vale mais
		self.assertEqual(
			self.aparelhos(),
			{self.intruso.navegador.publica(): "Desconectado", self.dono.navegador.publica(): "Ativo"},
		)
		aviso = frappe.get_last_doc("E-mail Simulado", {"destino": self.intruso.email})
		self.assertIn(f"provou com o {prova}", aviso.texto)
		self.assertIn("Esse e-mail não é meu", aviso.texto)
		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Conta retomada", "referencia_nome": self.pessoa().name})
		self.assertEqual(
			json.loads(evento.mudanca),
			{"email_anterior": self.intruso.email, "email_novo": self.dono.email, "prova": prova, "apagados_do_cadastro": [*apagados]},
		)
		self.assertEqual(evento.cpf, self.dono.cpf)  # no campo próprio, que sai com os 6 meses
		# O próximo código vai para o dono, e o que o intruso já tinha pedido não entra mais.
		self.cliente, self.ip = self.dono.cliente, self.dono.ip
		self.assertEqual(self.chamar("pedir_codigo", cpf=self.dono.cpf).status_code, 200)
		self.assert_ultimo_codigo_foi_para(self.dono)
		self.assertEqual(self.chamar("entrar", cpf=self.dono.cpf, codigo=self.codigo_recebido(self.dono.email)).status_code, 200)

	# --- testes ---

	def test_cpf_ja_cadastrado_por_outra_pessoa_o_dono_retoma_com_o_a1_dele(self):
		self.assert_conta_passou_ao_dono(self.retomar(**self.a1(self.dono.cpf)), "certificado")

	def test_a_retomada_apaga_o_pix_e_o_celular_que_o_intruso_pos_no_cadastro(self):
		do_intruso = {"pix": "intruso@exemplo.com", "banco": "001", "agencia": "0001", "celular": "61977776666", "whatsapp_aceito": 1}
		caminhoneiro = frappe.get_doc("Caminhoneiro", {"cpf": self.dono.cpf})
		caminhoneiro.db_set({"nome": "ZE DA ESTRADA", "rntrc": "12345678", **do_intruso})
		notas = {}  # a Nota copia a conta do cadastro: a que o intruso começou sairia com o PIX dele
		for situacao in ("Rascunho", "Autorizada"):
			nota = frappe.get_doc({"doctype": "Nota", "name": frappe.generate_hash(length=10), "caminhoneiro": caminhoneiro.name})
			nota.update({"situacao": situacao, "pagamento_pix": "intruso@exemplo.com", "pagamento_banco": "001", "pagamento_agencia": "0001"})
			nota.db_insert()
			notas[situacao] = nota.name
		dele = frappe.get_doc({"doctype": "Empresa", "name": frappe.generate_hash(length=10), "pix": "intruso@exemplo.com"})
		equipe = {"doctype": "Membro da Empresa", "name": dele.name, "empresa": dele.name, "cpf": self.dono.cpf, "pessoa": caminhoneiro.pessoa, "papel": "Gestor", "situacao": "Ativo"}
		dele.db_insert()
		frappe.get_doc(equipe).db_insert()
		self.addCleanup(lambda: (frappe.db.delete("Nota", {"name": ["in", [*notas.values()]]}), frappe.db.delete("Empresa", dele.name), frappe.db.delete("Membro da Empresa", dele.name), frappe.db.commit()))  # nosemgrep
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão
		self.assert_conta_passou_ao_dono(self.retomar(**self.a1(self.dono.cpf)), "certificado", [*do_intruso, "onde a Empresa recebe"])
		self.assertIsNone(frappe.db.get_value("Empresa", dele.name, "pix"))
		contas = {s: frappe.db.get_value("Nota", n, ["pagamento_pix", "pagamento_banco", "pagamento_agencia"]) for s, n in notas.items()}
		self.assertEqual(contas, {"Rascunho": (None, None, None), "Autorizada": ("intruso@exemplo.com", "001", "0001")})
		caminhoneiro.reload()
		self.assertEqual([caminhoneiro.get(campo) or None for campo in do_intruso], [None] * len(do_intruso))
		self.assertEqual((caminhoneiro.nome, caminhoneiro.rntrc), ("ZE DA ESTRADA", "12345678"))

	def test_a_retomada_encerra_os_dois_apps_instalados_do_intruso(self):
		apps = [self.no_app(self.intruso, qual) for qual in ("frete", "nota")]
		for app in apps:
			self.assertTrue(self.usuario_logado_de(app))
		self.retomar(**self.a1(self.dono.cpf))

		self.assertEqual(self.confirmar().status_code, 200)

		for app in apps:
			self.assertIsNone(self.usuario_logado_de(app))
			self.assertNotIn("access_token", self.renovar(app).json)

	def test_cpf_ja_cadastrado_por_outra_pessoa_o_dono_retoma_com_o_arquivo_de_chaves_do_paa(self):
		chave = gerar_chaves()
		self.pes_vincula(chave)  # o dono faz o vínculo no PES, com o gov.br dele
		self.ler_feed()

		self.assert_conta_passou_ao_dono(self.retomar(**self.chaves(chave)), "arquivo de chaves")

		# O mesmo arquivo, pelo envio normal, ativa o vínculo neste aparelho.
		self.assertEqual(self.enviar(chave, ator=self.dono).status_code, 200)
		self.assertEqual(self.meu(self.dono)["situacao"], "Ativo")

	def test_a1_de_outro_responsavel_nao_verifica_nem_retoma_a_conta(self):
		# Logado: o intruso manda um A1 válido de um CNPJ dele, com o CPF dele como responsável.
		resposta = self.api_certificado(self.intruso, **self.a1(gerar_cpf()))
		self.assertEqual(self.mensagem(resposta, 417), certificado.OUTRO_RESPONSAVEL)
		resposta = self.api_certificado(self.intruso, **self.a1(None))
		self.assertEqual(self.mensagem(resposta, 417), certificado.SEM_RESPONSAVEL)
		self.assertEqual(self.pessoa().situacao, "Não verificada")
		self.assertFalse(frappe.db.exists("Emitente", {"pessoa": self.pessoa().name, "cnpj": ["is", "set"]}))

		# Sem login: quem tem o A1 de outro responsável não toma a conta deste CPF.
		resposta = self.retomar(**self.a1(gerar_cpf()))
		self.assertEqual(self.mensagem(resposta, 400), certificado.OUTRO_RESPONSAVEL)
		self.assert_nada_mudou()
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": self.dono.email}))
		self.assertTrue(auditoria.contar(["Retomada recusada"], "2000-01-01", "cpf", self.dono.cpf))

	def test_email_errado_nao_troca_a_conta(self):
		# O dono digita o e-mail errado: o código vai para um estranho, que não sabe o que é.
		estranho = SimpleNamespace(
			cliente=get_test_client(),
			cpf=self.dono.cpf,
			email=f"estranho-{frappe.generate_hash(length=8)}@exemplo.com",
			ip="198.51.100.7",
			navegador=Navegador(),
		)
		self.emails.append(estranho.email)
		resposta = self.retomar(email=estranho.email, **self.a1(self.dono.cpf))
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(resposta.json["message"]["destino"][0], "e")

		# Sem o código confirmado, nada muda, e o código do estranho não abre a conta em lugar nenhum.
		self.assert_nada_mudou()
		self.cliente, self.ip = estranho.cliente, estranho.ip
		codigo = self.codigo_recebido(estranho.email)
		self.assertEqual(self.chamar("entrar", cpf=self.dono.cpf, codigo=codigo).status_code, 401)
		self.assertEqual(self.confirmar(estranho).json["message"]["erro"], "Código errado.")  # outro aparelho
		self.assert_nada_mudou()
		self.assertIsNone(self.usuario_logado_de(estranho))
		# O intruso segue recebendo os códigos de login enquanto o dono não confirma.
		self.cliente, self.ip = self.intruso.cliente, self.intruso.ip
		self.assertEqual(self.chamar("pedir_codigo", cpf=self.dono.cpf).status_code, 200)
		self.assert_ultimo_codigo_foi_para(self.intruso)

		# O dono percebe e retoma de novo, com o e-mail certo.
		self.assert_conta_passou_ao_dono(self.retomar(**self.a1(self.dono.cpf)), "certificado")
		self.assertIsNone(self.usuario_logado_de(estranho))

	def test_arquivo_de_chaves_que_nao_confere_nao_retoma_e_nao_diz_se_o_cpf_tem_vinculo(self):
		sem_feed = self.retomar(**self.chaves(gerar_chaves()))
		self.pes_vincula(gerar_chaves())  # a SVRS tem outra chave para este CPF
		self.ler_feed()
		outra_chave = self.retomar(**self.chaves(gerar_chaves()))

		self.assertEqual(self.mensagem(sem_feed, 400), vinculo_paa.NAO_CONFERE)
		self.assertEqual(self.mensagem(outra_chave, 400), vinculo_paa.NAO_CONFERE)
		self.assertEqual(self.pessoa().email, self.intruso.email)

	def test_a_recusa_e_a_mesma_com_ou_sem_conta_no_cpf(self):
		prova = self.a1(gerar_cpf())
		com_conta = self.retomar(**prova)
		self.cpfs.append(outro := gerar_cpf())
		sem_conta = self.retomar(cpf=outro, **prova)
		self.assertEqual((com_conta.status_code, com_conta.json), (sem_conta.status_code, sem_conta.json))

	def test_tentativas_tem_limite_por_ip_e_o_bloqueio_vira_evento_sem_travar_o_dono(self):
		rede = f"2001:db8:{random.randrange(65536):x}:{random.randrange(65536):x}"
		for i in range(retomada.TENTATIVAS_POR_IP):  # quem sabe o CPF tenta sem prova, cada vez de um endereço da mesma rede
			self.intruso.ip = f"{rede}::{i + 1:x}"
			self.assertEqual(self.retomar(self.intruso, cpf=self.dono.cpf).status_code, 400)
		self.intruso.ip = f"{rede}:ffff::1"
		self.assertEqual(self.retomar(self.intruso, cpf=self.dono.cpf).status_code, 429)
		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Login bloqueado"}, order_by="name desc")
		self.assertEqual(json.loads(evento.mudanca)["motivo"], "retomada: limite por ip")
		self.assertEqual(evento.ip, self.intruso.ip)  # a trilha guarda o endereço inteiro
		# O dono, de outra rede e com a prova certa, retoma a conta.
		self.assert_conta_passou_ao_dono(self.retomar(**self.a1(self.dono.cpf)), "certificado")

	def test_a_tentativa_conta_antes_de_abrir_o_arquivo(self):
		with patch.object(certificado, "ler_a1", side_effect=SystemError):  # o arquivo que derruba a leitura
			self.retomar(**self.a1(self.dono.cpf))
		self.assertEqual(auditoria.contar(retomada.TENTATIVAS, "2000-01-01", "cpf", self.dono.cpf), 1)

	# --- apoio ---

	def api_certificado(self, ator, **dados):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão e precisa ver a raiz fictícia
		resposta = make_request(
			ator.cliente.post,
			(urljoin(get_url(), "/api/method/rota.nucleo.certificado.enviar"),),
			{"json": dados, "headers": {"X-Forwarded-For": ator.ip, "User-Agent": "Teste/1.0"}},
		)
		frappe.db.rollback()
		return resposta

	def mensagem(self, resposta, status):
		self.assertEqual(resposta.status_code, status, resposta.text)
		if status == 417:
			return frappe.parse_json(json.loads(resposta.json["_server_messages"])[0])["message"]
		return resposta.json["message"]["erro"]
