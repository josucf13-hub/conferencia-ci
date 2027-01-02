"""Os apps instalados (#99, #126): OAuth 2 com PKCE no lugar do cookie, pelo HTTP de verdade.

A pessoa entra com CPF e código na página do app aberta no navegador do celular, toca em voltar ao app, e o
código de autorização vira o token que o app guarda no cofre do sistema. São dois apps, `frete` e `nota`, cada um
com o próprio cliente OAuth e a própria chave de emissão; o navegador ocupa o lugar do app `nota`.
"""

import base64
import hashlib
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import frappe
import pymysql
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_public_key
from frappe.auth import validate_auth
from frappe.tests.test_api import ThreadWithReturnValue, make_request
from frappe.utils import get_test_client, get_url
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from rota.nucleo import aparelho, app_nativo
from rota.nucleo.patches import app_do_aparelho
from rota.nucleo.test_aparelho import PIN, Navegador, NoAparelho
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.tests.certificados import gerar_a1

VERIFICADOR = "verificador-ficticio-do-app-com-mais-de-43-caracteres"
DESAFIO_PKCE = base64.urlsafe_b64encode(hashlib.sha256(VERIFICADOR.encode()).digest()).decode().rstrip("=")
OAUTH = "/api/method/frappe.integrations.oauth2"


class NoApp(NoAparelho):
	def autorizar(self, cliente, app="frete", **mudancas):
		dados = {
			"client_id": app_nativo.CLIENTES[app], "redirect_uri": app_nativo.VOLTAS[app], "response_type": "code", "scope": "all",
			"state": "estado", "code_challenge": DESAFIO_PKCE, "code_challenge_method": "S256", **mudancas,
		}  # fmt: skip
		dados = {campo: valor for campo, valor in dados.items() if valor}
		return make_request(cliente.get, (urljoin(get_url(), f"{OAUTH}.authorize?{urlencode(dados)}"),))

	def codigo(self, cliente, app="frete"):
		resposta = self.autorizar(cliente, app)
		self.assertEqual(resposta.status_code, 302, resposta.text)
		volta = urlsplit(resposta.headers["Location"])
		self.assertEqual(f"{volta.scheme}://{volta.netloc}", app_nativo.VOLTAS[app])
		self.assertEqual(parse_qs(volta.query)["state"], ["estado"])
		return parse_qs(volta.query)["code"][0]

	def token(self, app="frete", **dados):
		dados = {"client_id": app_nativo.CLIENTES[app], "redirect_uri": app_nativo.VOLTAS[app], **dados}
		return make_request(get_test_client().post, (urljoin(get_url(), f"{OAUTH}.get_token"),), {"data": dados})

	def no_app(self, ator, app="frete"):
		"""A mesma pessoa no app instalado: entra pelo navegador e volta com o token."""
		navegador = self.no_celular_novo(ator)
		resposta = self.token(app, grant_type="authorization_code", code=self.codigo(navegador.cliente, app), code_verifier=VERIFICADOR)
		self.assertEqual(resposta.status_code, 200, resposta.text)
		return self.com_token(ator, resposta.json, app)

	def com_token(self, ator, token, app="frete"):
		cliente = get_test_client()  # sem o cookie do navegador
		com_bearer = lambda metodo: lambda url, headers=None, **resto: metodo(
			url, headers={**(headers or {}), "Authorization": f"Bearer {token['access_token']}"}, **resto
		)
		return SimpleNamespace(
			cliente=SimpleNamespace(get=com_bearer(cliente.get), post=com_bearer(cliente.post)),
			cpf=ator.cpf, email=ator.email, ip=ator.ip, navegador=Navegador(), token=token, app=app,
		)  # fmt: skip

	def renovar(self, app):
		return self.token(app.app, grant_type="refresh_token", refresh_token=app.token["refresh_token"])

	def emitir(self, ator, assinatura, acao="Emitir", referencia="NOTA-1", cookie=None):
		"""A checagem do aparelho dentro de uma requisição com o token do app, como a ação da Nota faz. `cookie`: a
		pessoa cuja sessão do navegador vai junto."""
		if not hasattr(ator, "token"):
			return super().emitir(ator, assinatura, acao, referencia)
		frappe.db.rollback()
		cabecalhos = {"Authorization": f"Bearer {ator.token['access_token']}", aparelho.CABECALHO: assinatura or ""}
		de_antes = getattr(frappe.local, "request", None)
		frappe.local.request = Request(EnvironBuilder(method="POST", headers=cabecalhos).get_environ())
		try:
			if cookie:
				frappe.session.update({"user": frappe.db.get_value("Pessoa", {"cpf": cookie.cpf}, "usuario"), "sid": "sid-do-navegador"})
			validate_auth()
			return aparelho.exigir(acao, referencia)
		finally:
			frappe.local.request = de_antes
			frappe.set_user("Administrator")

	def ativas(self, ator):
		"""As chaves que emitem pela pessoa, por app."""
		frappe.db.rollback()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": ator.cpf})
		return sorted(frappe.get_all("Aparelho", {"pessoa": pessoa, "situacao": "Ativo"}, ["app", "chave_publica"], as_list=True))


class TestLoginDoApp(NoApp):
	def test_entra_pelo_navegador_e_o_token_e_da_mesma_pessoa(self):
		app = self.no_app(self.eu)
		self.assertEqual(self.logado(app), self.logado(self.eu))
		conta = self.api(app, "app_nativo.conta", get=True)
		self.assertEqual(conta.json["message"], {"situacao": "Não verificada", "usuario": self.logado(self.eu)})

	def test_o_codigo_sem_o_verificador_do_app_nao_vira_token(self):
		"""PKCE: outro app que capture a volta não consegue trocar o código."""
		navegador = self.no_celular_novo(self.eu)
		resposta = self.token(grant_type="authorization_code", code=self.codigo(navegador.cliente), code_verifier="x" * 50)
		self.assertEqual(resposta.status_code, 400, resposta.text)
		self.assertNotIn("access_token", resposta.json)

	def test_sem_pkce_nao_autoriza(self):
		navegador = self.no_celular_novo(self.eu)
		self.assertEqual(self.autorizar(navegador.cliente, code_challenge=None, code_challenge_method=None).status_code, 403)

	def test_so_autoriza_logo_depois_do_codigo_e_uma_vez(self):
		"""O navegador já logado não entrega a conta sozinho a um app que se passe por este."""
		self.codigo(self.eu.cliente)  # self.eu acabou de entrar com o código
		self.assertEqual(self.autorizar(self.eu.cliente).status_code, 403)

	def test_renova_sem_pedir_o_cpf_de_novo(self):
		app = self.no_app(self.eu)
		resposta = self.renovar(app)
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(self.logado(self.com_token(self.eu, resposta.json)), self.logado(self.eu))

	def test_antes_de_entrar_o_app_pergunta_a_marca_e_o_frete(self):
		resposta = make_request(get_test_client().get, (urljoin(get_url(), "/api/method/rota.nucleo.app_nativo.inicio"),))
		self.assertEqual(resposta.json["message"], {"marca": "SIMULADO, SEM VALOR FISCAL", "termos": None, "suporte": None, "frete": False})


class TestAparelhoDoApp(NoApp):
	def test_o_app_registra_a_chave_dele_e_emite(self):
		app = self.no_app(self.eu)
		self.assertEqual(self.enviar(app, app.navegador).status_code, 200)
		self.assertTrue(self.emitir(app, self.assinado(app)))
		self.assertTrue(self.logado(app))

	def test_o_app_da_nota_ocupa_o_lugar_do_navegador_que_so_le(self):
		self.enviar(self.eu, self.eu.navegador)
		app = self.no_app(self.eu, "nota")

		self.assertEqual(self.enviar(app, app.navegador).status_code, 200)

		self.assertTrue(self.logado(app))
		self.assertIsNone(self.logado(self.eu))
		de_volta = self.no_celular_novo(self.eu)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(de_volta, self.assinado(de_volta, self.eu.navegador))

	def test_o_navegador_que_assume_encerra_o_app_da_nota_e_a_renovacao_dele(self):
		app = self.no_app(self.eu, "nota")
		self.enviar(app, app.navegador)

		self.assertEqual(self.enviar(self.eu, self.eu.navegador).status_code, 200)

		self.assertIsNone(self.logado(app))
		self.assertNotIn("access_token", self.renovar(app).json)

	def test_excluir_a_conta_encerra_o_app_e_a_renovacao_dele(self):
		app = self.no_app(self.eu)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})

		self.assertEqual(self.api(self.eu, "conta.excluir").status_code, 200)

		frappe.db.rollback()
		self.cpf_de_volta(pessoa)
		self.assertIsNone(self.logado(app))
		self.assertNotIn("access_token", self.renovar(app).json)


class TestDoisApps(NoApp):
	"""Uma chave ativa por app e por pessoa (#126, decisão do usuário em 25/12/2026)."""

	def nos_dois(self):
		"""A pessoa com os dois apps, cada um com a própria chave."""
		frete, nota = self.no_app(self.eu, "frete"), self.no_app(self.eu, "nota")
		for app in (frete, nota):
			self.assertEqual(self.enviar(app, app.navegador).status_code, 200)
		return frete, nota

	def assertMudos(self, *apps):
		"""Nem emitem, nem abrem, nem renovam."""
		self.assertEqual(self.ativas(self.eu), [])
		for app in apps:
			self.assertIsNone(self.logado(app), app.app)
			self.assertNotIn("access_token", self.renovar(app).json, app.app)

	def test_a_mesma_pessoa_emite_pelos_dois_apps(self):
		frete, nota = self.nos_dois()
		for app in (frete, nota):
			self.assertTrue(self.emitir(app, self.assinado(app)), app.app)
			meu = self.api(app, "aparelho.meu_aparelho", get=True).json["message"]
			self.assertEqual(meu["chave_publica"], app.navegador.publica())  # "só lê" é de cada app
		self.assertEqual(self.ativas(self.eu), [("frete", frete.navegador.publica()), ("nota", nota.navegador.publica())])

	def test_celular_novo_num_app_troca_so_a_chave_daquele_app(self):
		antes = dict(zip(("frete", "nota"), self.nos_dois(), strict=True))
		for qual in ("frete", "nota"):
			with self.subTest(qual):
				novo = self.no_app(self.eu, qual)
				self.assertEqual(self.enviar(novo, novo.navegador).status_code, 200)

				outro = antes["nota" if qual == "frete" else "frete"]
				self.assertTrue(self.emitir(outro, self.assinado(outro)))
				self.assertTrue(self.emitir(novo, self.assinado(novo)))
				self.assertIn("access_token", self.renovar(outro).json)
				self.assertIsNone(self.logado(antes[qual]))
				self.assertNotIn("access_token", self.renovar(antes[qual]).json)
				self.assertEqual(len(self.ativas(self.eu)), 2)
				antes[qual] = novo

	def test_celular_novo_no_frete_com_o_codigo_e_o_pin_nao_tira_o_navegador(self):
		self.enviar(self.eu, self.eu.navegador)
		app = self.no_app(self.eu, "frete")
		self.assertEqual(self.api(app, "aparelho.pedir_codigo", chave_aparelho=app.navegador.publica()).status_code, 200)
		dados = {"codigo": self.codigo_recebido(app.email), "pin_secret": PIN, "chave_aparelho": app.navegador.publica()}
		self.assertEqual(self.api(app, "aparelho.emitir_por_este", **dados).status_code, 200)
		self.assertEqual(self.ultimo_email(app).assunto, "Um aparelho passou a emitir pela sua conta")  # nada "passou"
		self.assertTrue(self.emitir(app, self.assinado(app)))
		self.assertTrue(self.logado(self.eu))
		self.assertTrue(self.emitir(self.eu, self.assinado(self.eu)))

	def test_perda_ou_roubo_derruba_as_duas_chaves_e_as_duas_sessoes(self):
		frete, nota = self.nos_dois()
		novo = self.no_celular_novo(self.eu)

		resposta = self.api(novo, "aparelho.perdi")

		self.assertEqual(resposta.json["message"], {"chave_publica": None, "nome": None, "registrado_em": None, "pin": False, "pede_codigo": False, "pin_travado": False})
		self.assertMudos(frete, nota)
		self.assertTrue(self.logado(novo))  # quem avisou continua na conta
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {
			"acao": "Perda ou roubo do celular", "referencia_nome": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})}))  # fmt: skip

	def test_perda_avisada_por_um_app_deixa_aberto_so_ele(self):
		frete, nota = self.nos_dois()
		self.assertEqual(self.api(frete, "aparelho.perdi").status_code, 200)
		self.assertEqual(self.ativas(self.eu), [])
		self.assertTrue(self.logado(frete))
		self.assertIsNone(self.logado(nota))

	def test_excluir_a_conta_derruba_os_dois(self):
		frete, nota = self.nos_dois()
		self.api(self.eu, "certificado.remover", confirmar=0)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		resposta = self.api(frete, "conta.excluir")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		frappe.db.rollback()
		self.cpf_de_volta(pessoa)
		self.assertMudos(frete, nota)

	# --- um app não passa pelo outro ---

	def test_o_desafio_de_um_app_nao_vale_no_outro(self):
		frete, nota = self.nos_dois()
		for pediu, usa in ((frete, nota), (nota, frete)):
			with self.assertRaisesRegex(frappe.PermissionError, "Tente de novo"):
				self.emitir(usa, usa.navegador.assinar(self.desafio(pediu), "Emitir", "NOTA-1"))

	def test_a_chave_de_um_app_nao_emite_pelo_outro(self):
		frete, nota = self.nos_dois()
		for dono, usa in ((frete, nota), (nota, frete)):
			with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
				self.emitir(usa, self.assinado(usa, dono.navegador))

	def test_a_mesma_chave_nao_ocupa_os_dois_lugares(self):
		frete, nota = self.nos_dois()
		antes = self.ativas(self.eu)
		self.assertEqual(self.enviar(nota, frete.navegador).status_code, 417)
		# Nem escrita de outro jeito: a mesma chave com o ponto comprimido.
		chave = load_der_public_key(base64.b64decode(frete.navegador.publica()))
		curto = base64.b64encode(chave.public_bytes(Encoding.X962, PublicFormat.CompressedPoint))
		prefixo = bytes.fromhex("3039301306072a8648ce3d020106082a8648ce3d030107032200")
		comprimida = base64.b64encode(prefixo + base64.b64decode(curto)).decode()
		self.assertTrue(load_der_public_key(base64.b64decode(comprimida)))
		self.assertEqual(self.enviar(nota, SimpleNamespace(publica=lambda: comprimida)).status_code, 417)
		self.assertEqual(self.ativas(self.eu), antes)

	def test_o_app_vem_do_token_e_nao_do_que_o_aparelho_manda(self):
		self.enviar(self.eu, self.eu.navegador)
		frete = self.no_app(self.eu, "frete")
		pfx_e_senha = {"chave_aparelho": frete.navegador.publica(), "app": "nota", "client_id": app_nativo.CLIENTES["nota"]}
		self.api(frete, "aparelho.pedir_codigo", **pfx_e_senha)
		self.api(frete, "aparelho.emitir_por_este", codigo=self.codigo_recebido(frete.email), pin_secret=PIN, **pfx_e_senha)
		self.assertEqual(self.ativas(self.eu), [("frete", frete.navegador.publica()), ("nota", self.eu.navegador.publica())])

	def test_token_recusado_junto_com_o_cookie_nao_da_o_lugar_do_app(self):
		"""O Frappe segue com o cookie quando o token não vale: a sessão é do navegador, e não do app do token."""
		frete, nota = self.nos_dois()
		frappe.db.set_value("OAuth Bearer Token", frete.token["access_token"], "status", "Revoked")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		with self.assertRaisesRegex(frappe.PermissionError, "Tente de novo"):
			self.emitir(frete, frete.navegador.assinar(self.desafio(self.no_app(self.eu, "frete")), "Emitir", "NOTA-1"), cookie=self.eu)
		self.assertTrue(self.emitir(frete, self.assinado(nota), cookie=self.eu))  # vale o lugar do navegador, o da nota

	def test_a_renovacao_de_um_app_nao_vira_token_do_outro(self):
		frete, nota = self.nos_dois()
		for dono, outro in ((frete, "nota"), (nota, "frete")):
			resposta = self.token(outro, grant_type="refresh_token", refresh_token=dono.token["refresh_token"])
			self.assertNotIn("access_token", resposta.json, outro)
			# Nem com a renovação certa num lugar e a do outro no endereço.
			url = urljoin(get_url(), f"{OAUTH}.get_token?{urlencode({'refresh_token': dono.token['refresh_token']})}")
			dados = {"client_id": app_nativo.CLIENTES[outro], "grant_type": "refresh_token"}
			self.assertNotIn("access_token", make_request(get_test_client().post, (url,), {"data": dados}).json, outro)
			renovado = self.com_token(self.eu, self.renovar(dono).json, dono.app)
			renovado.navegador = dono.navegador
			self.assertTrue(self.emitir(renovado, self.assinado(renovado)), "renovar mantém o app")

	def test_o_codigo_de_autorizacao_de_um_app_nao_vira_token_do_outro_nem_sobrevive_ao_bloqueio(self):
		codigo = self.codigo(self.no_celular_novo(self.eu).cliente, "frete")
		troca = {"grant_type": "authorization_code", "code": codigo, "code_verifier": VERIFICADOR}
		self.assertNotIn("access_token", self.token("nota", **troca).json)
		self.api(self.eu, "aparelho.perdi")
		self.assertNotIn("access_token", self.token("frete", **troca).json)

	def test_token_de_outro_cliente_oauth_nao_tem_lugar(self):
		frete, _nota = self.nos_dois()
		antes = self.ativas(self.eu)
		outro = frappe.copy_doc(frappe.get_doc("OAuth Client", app_nativo.CLIENTES["frete"]))
		outro.insert(ignore_permissions=True)
		frappe.db.set_value("OAuth Bearer Token", frete.token["access_token"], "client", outro.name)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.addCleanup(lambda: (frappe.delete_doc("OAuth Client", outro.name, force=True), frappe.db.commit()))  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.api(frete, "aparelho.desafio").status_code, 403)
		self.assertEqual(self.enviar(frete, Navegador()).status_code, 403)
		self.assertEqual(self.ativas(self.eu), antes)

	# --- corrida e registros antigos ---

	def test_dois_registros_ao_mesmo_tempo_no_mesmo_app_deixam_uma_chave_so(self):
		"""Uma conexão à parte segura a Pessoa até os dois estarem esperando: a corrida acontece sempre."""
		self.enviar(self.eu, self.eu.navegador)
		celulares = [self.no_app(self.eu, "frete") for _ in range(2)]
		pedidos = []
		for c in celulares:
			pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, cpf=c.cpf)).decode()
			pedidos.append({"pfx_secret": pfx, "password": SENHA, "chave_aparelho": c.navegador.publica()})
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		conf = frappe.conf
		onde = {"unix_socket": conf.db_socket} if conf.db_socket else {"host": conf.db_host or "127.0.0.1", "port": int(conf.db_port or 3306)}
		trava = pymysql.connect(user=conf.db_user or conf.db_name, password=conf.db_password, database=conf.db_name, **onde)
		try:
			with trava.cursor() as c:
				c.execute("select name from tabPessoa where name = %s for update", (pessoa,))
				url = urljoin(get_url(), "/api/method/rota.nucleo.certificado.enviar")
				threads = [ThreadWithReturnValue(target=a.cliente.post, args=(url,), kwargs={"json": p}) for a, p in zip(celulares, pedidos, strict=True)]
				for t in threads:
					t.start()
				for _ in range(200):
					c.execute("select count(*) from information_schema.processlist where db = database() and info is not null and time_ms > 100 and id != connection_id()")
					if c.fetchone()[0] >= 2:
						break
					time.sleep(0.05)
				else:
					self.fail("os registros não chegaram juntos na trava do banco")
		finally:
			trava.close()
		respostas = [t.join() for t in threads]
		ativas = self.ativas(self.eu)
		self.assertIn(200, [r.status_code for r in respostas], [r.text[:300] for r in respostas])
		self.assertEqual([app for app, _chave in ativas], ["frete", "nota"])
		self.assertIn(ativas[0][1], [c.navegador.publica() for c in celulares])

	def test_a_migracao_da_um_app_a_cada_aparelho_antigo(self):
		frete, nota = self.nos_dois()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		nomes = {a.app: a.name for a in frappe.get_all("Aparelho", {"pessoa": pessoa}, ["name", "app"])}
		frappe.db.set_value("Aparelho", nomes["frete"], {"app": None, "descricao": "Bom Trecho 1.0.0 (android 34)"})
		frappe.db.set_value("Aparelho", nomes["nota"], {"app": None, "descricao": "Mozilla/5.0 (Linux; Android 14)"})

		app_do_aparelho.execute()

		self.assertEqual({q: frappe.db.get_value("Aparelho", n, "app") for q, n in nomes.items()}, {"frete": "frete", "nota": "nota"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for app in (frete, nota):  # quem já emitia continua emitindo, sem registrar de novo
			self.assertTrue(self.emitir(app, self.assinado(app)))
