"""Central de avisos (#121): cada aviso num lugar só, pelos canais que a pessoa escolheu, uma vez por ocasião.

A central é chamada como as outras partes a chamam (`avisos.avisar`), e o que se confere é o que a pessoa percebe: a tela
Avisos e o que chegou no celular, no e-mail e no WhatsApp simulados.
"""

import threading
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import add_days, add_to_date, get_test_client, get_url, now_datetime

from rota.nucleo import adaptadores, app_nativo, avisos
from rota.nucleo.test_app_nativo import OAUTH, NoApp

CELULAR = "61977770076"


class ComAvisos(NoApp):
	def setUp(self):
		super().setUp()
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição do login gravou
		self.pessoa, self.eu.usuario = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, ["name", "usuario"])
		self.limpar()

	def tearDown(self):
		frappe.db.rollback()
		self.limpar()
		super().tearDown()

	def limpar(self):
		for doctype in ("Aviso", "Celular do Aviso", "Notificacao Simulada", "E-mail Simulado", "WhatsApp Simulado", "Alerta"):
			frappe.db.delete(doctype)
		frappe.db.set_single_value(adaptadores.CONFIG, {"whatsapp_ativo": 0, "alertas_destino": None})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # as requisições leem por outra conexão

	def avisar(self, ocasiao="frete:1", tipo="viagem", assunto="Frete: chegou", texto="O caminhão chegou.", **dados):
		avisos.avisar([self.pessoa], tipo, ocasiao, assunto, texto, **dados)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como quem avisa faz; as requisições leem por outra conexão

	def como(self, funcao, *args, **dados):
		frappe.set_user(self.eu.usuario)
		try:
			return funcao(*args, **dados)
		finally:
			frappe.set_user("Administrator")

	def na_central(self):
		return [a["texto"] for a in self.como(avisos.meus)["avisos"]]

	def por_email(self, email=None, assunto="Frete:%"):
		return frappe.get_all("E-mail Simulado", {"destino": email or self.eu.email, "assunto": ["like", assunto]}, pluck="texto")

	def notificacoes(self, token="token-ficticio-do-ze"):
		return frappe.get_all("Notificacao Simulada", {"token": token}, pluck="texto")

	def com_whatsapp(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "whatsapp_ativo", 1)
		frappe.get_doc({"doctype": "Caminhoneiro", "pessoa": self.pessoa, "cpf": self.eu.cpf, "celular": CELULAR, "whatsapp_aceito": 1}).insert(ignore_permissions=True)

	def revogar(self, renovacao):
		dados = {"client_id": app_nativo.CLIENTES["frete"], "token": renovacao, "token_type_hint": "refresh_token"}
		return make_request(get_test_client().post, (urljoin(get_url(), f"{OAUTH}.revoke_token"),), {"data": dados})

	def registrar(self, app=None, token="token-ficticio-do-ze", ator=None):
		app = app or self.no_app(ator or self.eu)
		resposta = self.api(app, "avisos.registrar_celular", token=token, sistema="android")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		frappe.db.rollback()
		return app


class TestCentral(ComAvisos):
	def test_o_aviso_aparece_na_central_e_vai_por_email(self):
		self.avisar()
		self.assertEqual(self.na_central(), ["O caminhão chegou."])
		[email] = self.por_email()
		self.assertIn("O caminhão chegou.", email)

	def test_a_central_diz_quantos_nao_foram_lidos_e_ler_zera(self):
		self.avisar("1")
		self.avisar("2")
		tela = self.como(avisos.meus)
		self.assertEqual((tela["nao_lidos"], [a["lido"] for a in tela["avisos"]]), (2, [False, False]))
		self.como(avisos.lidos, tela["avisos"][0]["quando"])
		tela = self.como(avisos.meus)
		self.assertEqual((tela["nao_lidos"], [a["lido"] for a in tela["avisos"]]), (0, [True, True]))

	def test_cada_pessoa_so_ve_e_le_os_seus(self):
		self.avisar()
		outro = self.entrar()
		frappe.db.rollback()
		outro.usuario = frappe.db.get_value("Pessoa", {"cpf": outro.cpf}, "usuario")
		self.eu, eu = outro, self.eu
		self.assertEqual(self.na_central(), [])
		self.como(avisos.lidos, str(now_datetime()))
		self.eu = eu
		self.assertEqual(self.como(avisos.meus)["nao_lidos"], 1)

	def test_com_a_tela_o_email_leva_o_botao_dela_e_o_texto_de_fora(self):
		self.avisar(tipo="entrega", assunto="Confirme a entrega", texto="Maria da Doca pediu para confirmar.", fora="Uma pessoa pediu para confirmar.", tela="frete/entrega")
		self.assertEqual(self.na_central(), ["Maria da Doca pediu para confirmar."])
		[email] = frappe.get_all("E-mail Simulado", {"destino": self.eu.email, "assunto": "Confirme a entrega"}, ["texto", "html"])
		self.assertIn("Uma pessoa pediu para confirmar.", email.texto)
		self.assertNotIn("Maria", email.texto + email.html)
		self.assertIn(f'href="{frappe.utils.get_url("/emissor/frete/entrega")}"', email.html)
		self.assertIn("<div>Fechou Frete</div>", email.html)

	def test_quem_nao_tem_conta_recebe_so_por_email_e_o_texto_nao_fica_guardado(self):
		avisos.avisar_por_email("doca@exemplo.com", "link:1", "Frete: confirme", "Abra /entrega?c=segredo", "frete/entrega?c=segredo")
		self.assertIn("c=segredo", self.por_email("doca@exemplo.com")[0])
		[linha] = frappe.get_all("Aviso", fields=["*"])
		self.assertNotIn("segredo", str(linha))
		self.assertNotIn("doca@exemplo.com", str(linha))


class TestEscolha(ComAvisos):
	"""Histórias 94 e 95 da #91."""

	def escolher(self, tipo, canal, ligado):
		return self.como(avisos.escolher, tipo, canal, ligado)

	def test_cada_tipo_sai_so_por_onde_a_pessoa_escolheu(self):
		self.registrar()
		self.com_whatsapp()
		self.avisar("antes")
		self.assertEqual([len(self.por_email()), len(self.notificacoes()), frappe.db.count("WhatsApp Simulado", {"numero": CELULAR})], [1, 1, 0])
		for canal, ligado in (("email", False), ("celular", False), ("whatsapp", True)):
			self.escolher("viagem", canal, ligado)
		self.avisar("depois")
		self.assertEqual([len(self.por_email()), len(self.notificacoes()), frappe.db.count("WhatsApp Simulado", {"numero": CELULAR})], [1, 1, 1])
		self.assertEqual(len(self.na_central()), 2)
		self.avisar("outro tipo", tipo="convite")  # a escolha é de cada tipo
		self.assertEqual([len(self.por_email()), len(self.notificacoes())], [2, 2])

	def test_fora_da_central_quando_a_pessoa_desliga_o_app(self):
		self.escolher("viagem", "app", False)
		self.avisar()
		self.assertEqual((self.na_central(), self.como(avisos.meus)["nao_lidos"], len(self.por_email())), ([], 0, 1))

	def test_cancelamento_ocorrencia_e_nota_rejeitada_nao_se_desligam(self):
		self.registrar()
		for tipo in ("cancelamento", "ocorrencia", "nota_rejeitada"):
			for canal in ("app", "celular", "email"):
				with self.subTest(tipo, canal=canal), self.assertRaisesRegex(frappe.ValidationError, "não se desliga"):
					self.escolher(tipo, canal, False)
		# nem mexendo no que está guardado
		frappe.db.set_value("Pessoa", self.pessoa, "avisos", frappe.as_json({"cancelamento": []}))
		self.avisar(tipo="cancelamento")
		self.assertEqual([len(self.na_central()), len(self.por_email()), len(self.notificacoes())], [1, 1, 1])
		fixos = {t["tipo"] for t in self.como(avisos.preferencias)["tipos"] if t["fixo"]}
		self.assertLessEqual({"cancelamento", "ocorrencia", "nota_rejeitada"}, fixos)

	def test_a_tela_mostra_o_que_vale_e_nao_aceita_tipo_nem_canal_inventado(self):
		tela = self.escolher("viagem", "email", False)
		self.assertEqual(next(t["canais"] for t in tela["tipos"] if t["tipo"] == "viagem"), ["app", "celular"])
		self.assertFalse(tela["whatsapp"])  # o canal está desligado no Desk
		for tipo, canal in (("inventado", "email"), ("viagem", "pombo")):
			with self.subTest(tipo), self.assertRaisesRegex(frappe.ValidationError, "inválido"):
				self.escolher(tipo, canal, True)
		self.assertEqual(self.api(self.eu, "avisos.preferencias", get=True).status_code, 200)

	def test_whatsapp_so_com_o_aceite_da_pessoa(self):
		self.com_whatsapp()
		self.escolher("viagem", "whatsapp", True)
		frappe.db.set_value("Caminhoneiro", {"pessoa": self.pessoa}, "whatsapp_aceito", 0)
		self.avisar()
		self.assertEqual(frappe.db.count("WhatsApp Simulado"), 0)


class TestTextoFora(ComAvisos):
	def test_o_dado_pessoal_fica_so_na_central(self):
		self.registrar()
		self.com_whatsapp()
		self.como(avisos.escolher, "entrega", "whatsapp", True)
		self.avisar(tipo="entrega", texto="Maria da Doca pediu para confirmar.", fora="Uma pessoa pediu para confirmar.")
		self.assertEqual(self.na_central(), ["Maria da Doca pediu para confirmar."])
		fora = [*self.por_email(), *self.notificacoes(), *frappe.get_all("WhatsApp Simulado", pluck="texto")]
		self.assertEqual(len(fora), 3)
		for texto in fora:
			self.assertIn("Uma pessoa pediu", texto)
			self.assertNotIn("Maria", texto)


class TestUmaVezSo(ComAvisos):
	def test_a_mesma_ocasiao_nao_chega_duas_vezes(self):
		self.registrar()
		for _vez in range(2):
			self.avisar("frete:1")
		self.avisar("frete:1", texto="O mesmo fato, contado de outro jeito.")
		self.assertEqual([len(self.na_central()), len(self.por_email()), len(self.notificacoes())], [1, 1, 1])
		self.avisar("frete:2")
		self.assertEqual([len(self.na_central()), len(self.por_email()), len(self.notificacoes())], [2, 2, 2])

	def test_o_job_que_roda_de_novo_nao_manda_outra_vez(self):
		self.avisar()
		[nome] = frappe.get_all("Aviso", pluck="name")
		avisos.enviar(nome)
		avisos.conferir()
		self.assertEqual(len(self.por_email()), 1)

	def noutra_conexao(self, funcao):
		"""Como o worker: conexão, transação e commit próprios."""

		def rodar():
			frappe.init(site)
			frappe.connect()
			try:
				funcao()
				frappe.db.commit()  # nosemgrep: frappe-manual-commit  # outra conexão
			except Exception as erro:
				erros.append(erro)
			finally:
				frappe.destroy()

		site, erros = frappe.local.site, self.erros
		thread = threading.Thread(target=rodar)
		thread.start()
		return thread

	def test_duas_execucoes_ao_mesmo_tempo_mandam_uma_vez(self):
		self.erros = []
		with patch.object(avisos, "_mandar"):  # o job ainda não rodou
			self.avisar()
		[nome] = frappe.get_all("Aviso", pluck="name")
		mandando, pode_terminar, chamadas = threading.Event(), threading.Event(), []

		def lento(*dados):
			chamadas.append(dados)
			mandando.set()
			pode_terminar.wait(20)

		with patch.object(avisos.correio, "enviar", lento), patch.object(frappe, "in_test", False):
			primeira = self.noutra_conexao(lambda: avisos.enviar(nome))
			self.assertTrue(mandando.wait(20))
			segunda = self.noutra_conexao(lambda: avisos.enviar(nome))  # no meio do envio da primeira
			segunda.join(20)
			self.assertFalse(segunda.is_alive())
			pode_terminar.set()
			primeira.join(20)
		frappe.db.rollback()
		self.assertEqual((self.erros, len(chamadas), frappe.db.get_value("Aviso", nome, "situacao")), ([], 1, "Enviado"))

	def test_dois_avisos_iguais_ao_mesmo_tempo_viram_um(self):
		"""O banco recusa o segundo e desfaz a transação dele: quem avisa repete, como em rota/frete (contratacao._avisar)."""
		self.erros = []
		dados = ([self.pessoa], "viagem", "frete:1", "Frete: chegou", "O caminhão chegou.")
		with patch.object(avisos, "_mandar"):
			avisos.avisar(*dados)  # gravado, mas ainda sem commit
			outra = self.noutra_conexao(lambda: avisos.avisar(*dados))
			outra.join(1)
			self.assertTrue(outra.is_alive())  # espera a primeira terminar
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # solta a outra
			outra.join(20)
		frappe.db.rollback()
		self.assertEqual([type(e) for e in self.erros], [frappe.QueryDeadlockError])
		avisos.avisar(*dados)
		self.assertEqual((frappe.db.count("Aviso"), len(self.na_central())), (1, 1))


class TestDepoisDoCommit(ComAvisos):
	def test_o_aviso_so_sai_se_o_fato_foi_gravado(self):
		with patch.object(frappe, "in_test", False), patch("frappe.utils.background_jobs.get_queue") as fila:
			fila.return_value.count = 0
			enfileirados = fila.return_value.enqueue_call
			avisos.avisar([self.pessoa], "viagem", "frete:1", "Frete: chegou", "O caminhão chegou.")
			enfileirados.assert_not_called()
			frappe.db.rollback()  # o fato não valeu
			self.assertEqual(frappe.db.count("Aviso"), 0)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # nada ficou para sair
			enfileirados.assert_not_called()
			avisos.avisar([self.pessoa], "viagem", "frete:1", "Frete: chegou", "O caminhão chegou.")
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # agora valeu
			enfileirados.assert_called_once()
		self.assertEqual(enfileirados.call_args.kwargs["kwargs"]["method"], avisos.enviar)

	def test_sem_a_fila_o_fato_fica_e_o_aviso_sai_depois(self):
		with patch.object(avisos, "_mandar"):  # a fila perdeu o job
			self.avisar()
		avisos.conferir()
		self.assertEqual(self.por_email(), [])  # acabou de entrar: a fila ainda pode estar com ele
		frappe.db.set_value("Aviso", {"pessoa": self.pessoa}, "creation", add_to_date(now_datetime(), minutes=-6), update_modified=False)
		avisos.conferir()
		self.assertEqual(len(self.por_email()), 1)

	def test_a_falha_de_um_canal_nao_desfaz_o_fato_nem_cala_os_outros_e_a_plataforma_ve(self):
		self.registrar()
		frappe.db.set_single_value(adaptadores.CONFIG, "alertas_destino", "equipe@exemplo.com")
		adaptadores.escolher_resposta("email", "Falha no envio")
		frappe.db.set_value("Pessoa", self.pessoa, "pin_erros", 3)  # o fato
		self.avisar()
		self.assertEqual(frappe.db.get_value("Pessoa", self.pessoa, "pin_erros"), 3)
		self.assertEqual([len(self.na_central()), len(self.por_email()), len(self.notificacoes())], [1, 0, 1])
		self.assertEqual(frappe.db.get_value("Aviso", {"pessoa": self.pessoa}, ["situacao", "falhas"]), ("Falhou", "email"))
		avisos.conferir()
		avisos.conferir()
		self.assertEqual(frappe.db.count("Alerta", {"alvo": "Envio de avisos", "resolvido_em": ["is", "not set"]}), 1)
		self.assertEqual(len(self.por_email("equipe@exemplo.com", "Alerta:%")), 1)
		frappe.db.set_value("Aviso", {"pessoa": self.pessoa}, "modified", add_to_date(now_datetime(), hours=-2), update_modified=False)
		avisos.conferir()
		self.assertFalse(frappe.db.exists("Alerta", {"alvo": "Envio de avisos", "resolvido_em": ["is", "not set"]}))

	def test_o_envio_que_parou_no_meio_vira_falha_e_nao_outro_envio(self):
		self.avisar()
		frappe.db.set_value("Aviso", {"pessoa": self.pessoa}, {"situacao": "Enviando", "modified": add_to_date(now_datetime(), minutes=-31)}, update_modified=False)
		avisos.conferir()
		self.assertEqual(frappe.db.get_value("Aviso", {"pessoa": self.pessoa}, "situacao"), "Falhou")
		self.assertEqual(len(self.por_email()), 1)


class TestCelular(ComAvisos):
	def test_a_notificacao_e_so_do_app_do_frete(self):
		for ator in (self.eu, self.no_app(self.eu, "nota")):
			resposta = self.api(ator, "avisos.registrar_celular", token="token-ficticio-do-ze", sistema="android")
			self.assertEqual(resposta.status_code, 403, resposta.text)
		self.registrar()
		self.avisar()
		self.assertEqual(self.notificacoes(), ["O caminhão chegou."])

	def assertMudo(self, ocasiao):
		frappe.db.rollback()
		antes = frappe.db.count("Notificacao Simulada")
		self.avisar(ocasiao)
		self.assertEqual(frappe.db.count("Notificacao Simulada"), antes)

	def test_a_sessao_renovada_continua_recebendo_e_a_saida_dela_cala_o_celular(self):
		app = self.registrar()
		renovado = self.renovar(app)
		self.assertEqual(renovado.status_code, 200, renovado.text)
		frappe.db.rollback()
		self.avisar("1")
		self.assertEqual(len(self.notificacoes()), 1)
		# o que o app chama ao sair; a sessão de antes continua "Active" no Frappe e não pode segurar o celular
		sair = self.revogar(renovado.json["refresh_token"])
		self.assertEqual(sair.status_code, 200, sair.text)
		self.assertMudo("2")
		avisos.limpar()
		self.assertEqual(frappe.db.count("Celular do Aviso"), 0)

	def test_bloquear_os_aparelhos_apaga_o_celular_na_hora(self):
		self.registrar()
		avisos.app_nativo.encerrar_sessoes(self.eu.usuario)  # perda ou roubo, saída da equipe, outro celular e retomada
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como a requisição faz no fim
		self.assertEqual(frappe.db.count("Celular do Aviso"), 0)
		self.assertMudo("1")

	def test_quem_entra_depois_no_mesmo_celular_nao_recebe_os_avisos_de_quem_estava(self):
		self.registrar()
		outra = self.entrar()
		self.registrar(ator=outra)  # o mesmo endereço: é o mesmo aparelho
		self.assertEqual(frappe.get_all("Celular do Aviso", pluck="pessoa"), [frappe.db.get_value("Pessoa", {"cpf": outra.cpf})])
		self.assertMudo("1")

	def test_o_endereco_novo_do_mesmo_celular_substitui_o_velho(self):
		app = self.registrar()
		self.registrar(app, token="token-novo")
		self.avisar()
		self.assertEqual((self.notificacoes(), len(self.notificacoes("token-novo"))), ([], 1))

	def test_o_app_removido_do_celular_apaga_o_endereco_sem_virar_falha(self):
		self.registrar()
		adaptadores.escolher_resposta("celular", "App removido do celular")
		self.avisar()
		self.assertEqual((frappe.db.count("Celular do Aviso"), frappe.db.get_value("Aviso", {"pessoa": self.pessoa}, "situacao")), (0, "Enviado"))

	def test_a_falha_da_notificacao_aparece_para_a_plataforma(self):
		self.registrar()
		adaptadores.escolher_resposta("celular", "Falha no envio")
		self.avisar()
		self.assertEqual(frappe.db.get_value("Aviso", {"pessoa": self.pessoa}, ["situacao", "falhas"]), ("Falhou", "celular"))
		self.assertEqual(len(self.por_email()), 1)


class TestGuarda(ComAvisos):
	def test_avisos_somem_em_90_dias(self):
		self.avisar("velho")
		frappe.db.set_value("Aviso", {"pessoa": self.pessoa}, "creation", add_days(now_datetime(), -91), update_modified=False)
		self.avisar("novo")
		avisos.limpar()
		self.assertEqual(len(self.na_central()), 1)

	def test_a_conta_excluida_leva_os_avisos_as_escolhas_e_o_celular(self):
		self.registrar()
		self.avisar()
		self.como(avisos.escolher, "viagem", "email", False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição lê por outra conexão
		resposta = self.api(self.eu, "conta.excluir")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		frappe.db.rollback()
		self.assertEqual([frappe.db.count(d) for d in ("Aviso", "Celular do Aviso", "Notificacao Simulada")], [0, 0, 0])
		self.assertIsNone(frappe.db.get_value("Pessoa", self.pessoa, "avisos"))
		self.avisar("depois")
		self.assertEqual(frappe.db.count("Aviso"), 0)
		self.cpf_de_volta(self.pessoa)
