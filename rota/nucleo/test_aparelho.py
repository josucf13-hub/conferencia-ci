"""Aparelho registrado (#63): só o aparelho que enviou o certificado emite; um aparelho novo só lê.

O navegador é imitado com uma chave ECDSA P-256 gerada aqui e assinaturas no formato do WebCrypto
(r e s de 32 bytes, lado a lado). As chamadas passam pelo HTTP de verdade, com o e-mail e a cifra
nos adaptadores do Simulado, os mesmos do app.
"""

import base64
import json
import re
from types import SimpleNamespace
from urllib.parse import urljoin, urlparse

import frappe
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from frappe.sessions import hash_sid
from frappe.tests.test_api import make_request
from frappe.utils import add_to_date, get_test_client, get_url, now, now_datetime

from rota.nucleo import aparelho, entrar, formatos, test_cadastro
from rota.nucleo.patches import nome_curto_do_aparelho
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.nucleo.test_entrar import Login
from rota.tests.certificados import CONFIG, gerar_a1

PIN = "481729"  # dado fictício

class Navegador:
	"""O par de chaves que o navegador guarda no IndexedDB."""

	def __init__(self):
		self.chave = ec.generate_private_key(ec.SECP256R1())

	def publica(self):
		spki = self.chave.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
		return base64.b64encode(spki).decode()

	def assinar(self, desafio, acao, referencia):
		der = self.chave.sign(
			aparelho.mensagem(desafio, acao, referencia).encode(), ec.ECDSA(hashes.SHA256())
		)
		r, s = decode_dss_signature(der)
		return f"{desafio}.{base64.b64encode(r.to_bytes(32) + s.to_bytes(32)).decode()}"


class NoAparelho(Login):
	entrar = test_cadastro.TestCadastro.entrar

	def setUp(self):
		super().setUp()
		self.eu = self.entrar()
		self.eu.navegador = Navegador()
		self.cnpj = gerar_cnpj()

	def tearDown(self):
		frappe.db.rollback()
		pessoas = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")
		emitentes = frappe.get_all("Emitente", {"pessoa": ["in", pessoas]}, pluck="name")
		certificados = frappe.get_all("Certificado", {"emitente": ["in", emitentes]}, pluck="name")
		frappe.db.delete("__Auth", {"doctype": "Certificado", "name": ["in", certificados]})
		frappe.db.delete("Certificado", {"name": ["in", certificados]})
		frappe.db.delete("Emitente", {"name": ["in", emitentes]})
		frappe.db.delete("Aparelho", {"pessoa": ["in", pessoas]})
		frappe.db.set_single_value(CONFIG, "raizes_icp_brasil", None)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown do Login começa com rollback
		frappe.set_user("Administrator")
		super().tearDown()

	# --- o que o navegador faz ---

	def api(self, ator, metodo, get=False, **dados):
		url = urljoin(get_url(), f"/api/method/rota.nucleo.{metodo}")
		cabecalhos = {"X-Forwarded-For": ator.ip, "User-Agent": "Teste/1.0"}
		if get:
			return make_request(ator.cliente.get, (url,), {"headers": cabecalhos})
		return make_request(ator.cliente.post, (url,), {"json": dados, "headers": cabecalhos})

	def enviar(self, ator, navegador=None, cnpj=None, pin=None):
		pfx = base64.b64encode(gerar_a1(cnpj or self.cnpj, SENHA, cpf=ator.cpf)).decode()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão e precisa ver a raiz fictícia
		dados = {"pfx_secret": pfx, "password": SENHA}
		if navegador:
			dados["chave_aparelho"] = navegador.publica()
		if pin:
			dados["pin_secret"] = pin
		resposta = self.api(ator, "certificado.enviar", **dados)
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição gravou
		return resposta

	def no_celular_novo(self, ator):
		"""A mesma pessoa entra com o mesmo CPF em outro aparelho: outro navegador, outra sessão."""
		novo = SimpleNamespace(cliente=get_test_client(), cpf=ator.cpf, email=ator.email, ip=ator.ip)
		self.cliente = novo.cliente
		self.chamar("pedir_codigo", cpf=novo.cpf)
		self.assertEqual(
			self.chamar("entrar", cpf=novo.cpf, codigo=self.codigo_recebido(novo.email)).status_code, 200
		)
		novo.navegador = Navegador()
		return novo

	def desafio(self, ator):
		resposta = self.api(ator, "aparelho.desafio")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		return resposta.json["message"]["desafio"]

	def emitir(self, ator, assinatura, acao="Emitir", referencia="NOTA-1"):
		"""O que a ação da Nota faz na requisição: a checagem única do aparelho."""
		frappe.db.rollback()
		frappe.set_user(frappe.db.get_value("Pessoa", {"cpf": ator.cpf}, "usuario"))
		try:
			return aparelho.exigir(acao, referencia, assinatura)
		finally:
			frappe.set_user("Administrator")

	def assinado(self, ator, navegador=None, acao="Emitir", referencia="NOTA-1"):
		return (navegador or ator.navegador).assinar(self.desafio(ator), acao, referencia)

	def ultimo_email(self, ator):
		frappe.db.rollback()
		return frappe.db.get_value(
			"E-mail Simulado",
			{"destino": ator.email},
			["assunto", "texto"],
			as_dict=True,
			order_by="creation desc",
		)

	def logado(self, ator):
		url = urljoin(get_url(), "/api/method/frappe.auth.get_logged_user")
		resposta = make_request(ator.cliente.get, (url,))
		return resposta.json.get("message") if resposta.status_code == 200 else None


class TestAparelho(NoAparelho):
	def test_envio_do_certificado_registra_a_chave_publica_do_aparelho(self):
		# A proteção por PIN é desligada por padrão: o envio não pede nada além do certificado e da senha.
		self.assertEqual(self.enviar(self.eu, self.eu.navegador).status_code, 200)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		registrado = frappe.get_all("Aparelho", {"pessoa": pessoa}, ["name", "situacao", "chave_publica"])
		self.assertEqual(
			[(a.situacao, a.chave_publica) for a in registrado], [("Ativo", self.eu.navegador.publica())]
		)
		self.assertTrue(
			frappe.db.exists(
				"Evento de Auditoria", {"acao": "Aparelho registrado", "referencia_nome": registrado[0].name}
			)
		)
		resposta = self.api(self.eu, "aparelho.meu_aparelho", get=True)
		meu = resposta.json["message"]
		self.assertTrue(meu.pop("registrado_em"))
		self.assertEqual(
			meu, {"chave_publica": self.eu.navegador.publica(), "nome": None, "pin": False, "pede_codigo": False, "pin_travado": False}
		)
		# O primeiro aparelho também avisa por e-mail (#63).
		aviso = frappe.get_last_doc("E-mail Simulado", {"destino": self.eu.email})
		self.assertEqual(aviso.assunto, "Um aparelho passou a emitir pela sua conta")
		self.assertEqual(self.enviar(self.eu, Navegador()).status_code, 200)

	def test_do_navegador_fica_so_o_nome_curto(self):
		fim = "AppleWebKit/537.36 (KHTML, like Gecko)"
		for navegador, nome in (
			(f"Mozilla/5.0 (Linux; Android 10; K) {fim} Chrome/143.0.0.0 Mobile Safari/537.36", "Android, Chrome"),
			(f"Mozilla/5.0 (Linux; Android 10; K) {fim} SamsungBrowser/28.0 Chrome/130.0.0.0 Mobile Safari/537.36", "Android, Samsung Internet"),
			(f"Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) {fim} Version/26.0 Mobile/15E148 Safari/604.1", "iPhone, Safari"),
			(f"Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) {fim} CriOS/143.0 Mobile/15E148 Safari/604.1", "iPhone, Chrome"),
			(f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) {fim} Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0", "Computador, Edge"),
			("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", "Computador"),
			("python-requests/2.32", None), (None, None),
		):  # fmt: skip
			self.assertEqual(aparelho.nome_curto(navegador), nome)

		# O que já estava guardado passa a ser o nome curto no migrate.
		self.enviar(self.eu, self.eu.navegador)
		nome = frappe.db.get_value("Aparelho", {"chave_publica": self.eu.navegador.publica()})
		frappe.db.set_value("Aparelho", nome, "descricao", f"Mozilla/5.0 (Linux; Android 10; K) {fim} Chrome/143.0.0.0 Mobile")
		nome_curto_do_aparelho.execute()
		nome_curto_do_aparelho.execute()  # a segunda vez não muda nada
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.api(self.eu, "aparelho.meu_aparelho", get=True).json["message"]["nome"], "Android, Chrome")

	def test_aparelho_registrado_emite_e_cada_assinatura_vale_uma_vez(self):
		self.enviar(self.eu, self.eu.navegador)
		assinatura = self.assinado(self.eu)
		nome = frappe.db.get_value("Aparelho", {"chave_publica": self.eu.navegador.publica()})
		self.assertEqual(self.emitir(self.eu, assinatura), nome)
		with self.assertRaisesRegex(frappe.PermissionError, "Tente de novo"):
			self.emitir(self.eu, assinatura)

	def test_aparelho_nao_registrado_nao_emite(self):
		self.enviar(self.eu)  # certificado sem chave do aparelho (ex.: cliente antigo)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(self.eu, self.assinado(self.eu))

		self.enviar(self.eu, self.eu.navegador)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(self.eu, self.assinado(self.eu, navegador=Navegador()))
		# A assinatura vale só para a ação e a Nota que o aparelho assinou.
		desafio = self.desafio(self.eu)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(self.eu, self.eu.navegador.assinar(desafio, "Emitir", "NOTA-1"), acao="Cancelar")
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(self.eu, None)
		# O desafio é de quem o pediu.
		outro = self.entrar()
		with self.assertRaisesRegex(frappe.PermissionError, "Tente de novo"):
			self.emitir(self.eu, self.eu.navegador.assinar(self.desafio(outro), "Emitir", "NOTA-1"))

	def test_aparelho_sem_chave_ouve_que_so_le_e_nao_que_expirou(self):
		"""O aparelho nunca registrado não tem chave e manda a requisição sem o cabeçalho: tentar de novo não resolve."""
		self.enviar(self.eu, self.eu.navegador)
		novo = self.no_celular_novo(self.eu)
		for acao in ("Emitir", "Encerrar"):
			for assinatura in (None, ""):
				with self.assertRaisesRegex(frappe.PermissionError, "Este aparelho só lê"):
					self.emitir(novo, assinatura, acao=acao)
		# Assinado de verdade, mas com o desafio vencido, continua sendo "tente de novo".
		with self.assertRaisesRegex(frappe.PermissionError, "expirou. Tente de novo"):
			self.emitir(self.eu, self.eu.navegador.assinar("desafio-vencido", "Emitir", "NOTA-1"))

	def test_celular_novo_so_le_ate_reenviar_e_entao_assume_e_o_anterior_e_avisado_e_desconectado(self):
		self.enviar(self.eu, self.eu.navegador)
		novo = self.no_celular_novo(self.eu)
		self.assertEqual(self.api(novo, "certificado.meu_certificado", get=True).status_code, 200)  # lê
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(novo, self.assinado(novo))
		self.assertTrue(self.logado(self.eu))

		self.assertEqual(self.enviar(novo, novo.navegador).status_code, 200)
		self.assertTrue(self.emitir(novo, self.assinado(novo)))
		self.assertIsNone(self.logado(self.eu))  # o anterior foi desconectado
		self.assertTrue(self.logado(novo))
		anterior = frappe.db.get_value("Aparelho", {"chave_publica": self.eu.navegador.publica()}, "situacao")
		self.assertEqual(anterior, "Desconectado")
		self.assertIn("outro aparelho", self.ultimo_email(self.eu).texto)
		self.assertIn("Para ver as Notas nele, entre de novo.", self.ultimo_email(self.eu).texto)
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "Aparelho desconectado"}))
		# Mesmo entrando de novo, o aparelho antigo só lê.
		de_volta = self.no_celular_novo(self.eu)
		de_volta.navegador = self.eu.navegador
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(de_volta, self.assinado(de_volta))

	def test_renovar_no_mesmo_aparelho_nao_desconecta_ninguem(self):
		self.enviar(self.eu, self.eu.navegador)
		self.assertEqual(self.enviar(self.eu, self.eu.navegador).status_code, 200)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		self.assertEqual(frappe.db.count("Aparelho", {"pessoa": pessoa}), 1)
		self.assertTrue(self.emitir(self.eu, self.assinado(self.eu)))

	def test_cnpj_que_passa_para_outra_conta_avisa_a_conta_anterior(self):
		"""#82: com o certificado da outra conta inativo, quem envia um válido fica com o CNPJ."""
		self.enviar(self.eu, self.eu.navegador)
		self.assertEqual(self.api(self.eu, "certificado.remover", confirmar=0).status_code, 200)
		outro = self.entrar()
		outro.navegador = Navegador()
		self.assertEqual(self.enviar(outro, outro.navegador).status_code, 200)
		self.assertTrue(self.emitir(outro, self.assinado(outro)))
		aviso = self.ultimo_email(self.eu)
		self.assertIn(formatos.documento(self.cnpj), aviso.texto)
		self.assertIn("outra conta", aviso.texto)

	def test_chave_do_aparelho_invalida_nao_guarda_o_certificado(self):
		pfx = base64.b64encode(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)).decode()
		frappe.db.commit()  # nosemgrep
		resposta = self.api(
			self.eu, "certificado.enviar", pfx_secret=pfx, password=SENHA, chave_aparelho="nao-e-chave"
		)
		self.assertEqual(resposta.status_code, 417, resposta.text)
		mensagem = frappe.parse_json(json.loads(resposta.json["_server_messages"])[0])["message"]
		self.assertTrue(re.search("aparelho", mensagem), mensagem)
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("Emitente", {"cnpj": self.cnpj}))

	# --- aparelho novo sem o arquivo: a entrada recente, o código do e-mail e o PIN de quem ligou ---

	def pedir_codigo(self, ator):
		return self.api(ator, "aparelho.pedir_codigo", chave_aparelho=ator.navegador.publica())

	def com_pin(self, ator, codigo=None, pin=PIN):
		dados = {"codigo": codigo, "pin_secret": pin, "chave_aparelho": ator.navegador.publica()}
		resposta = self.api(ator, "aparelho.emitir_por_este", **dados)
		frappe.db.rollback()
		return resposta

	def envelhecer(self, ator, minutos=11):
		"""A sessão do `ator` passa a ter sido criada há `minutos`."""
		cookie = ator.cliente.get_cookie("sid", domain=urlparse(get_url()).hostname) or ator.cliente.get_cookie("sid")
		sid = hash_sid(cookie.value)
		frappe.db.rollback()  # nova leitura: a sessão nasceu em outra conexão
		dados = frappe.parse_json(frappe.db.sql("select sessiondata from `tabSessions` where sid=%s", sid)[0][0])
		dados["creation"] = str(add_to_date(now_datetime(), minutes=-minutos))
		frappe.db.sql("update `tabSessions` set sessiondata=%s where sid=%s", (frappe.as_json(dados), sid))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão
		frappe.cache.hdel("session", sid)

	def proteger(self, ator, ligado, pin=None):
		assinatura = self.assinado(ator, acao="Pedir PIN", referencia="conta")
		url = urljoin(get_url(), "/api/method/rota.nucleo.aparelho.pedir_pin")
		cabecalhos = {"X-Forwarded-For": ator.ip, aparelho.CABECALHO: assinatura}
		resposta = make_request(ator.cliente.post, (url,), {"json": {"ligado": ligado, "pin_secret": pin}, "headers": cabecalhos})
		frappe.db.rollback()
		return resposta

	def test_sem_pin_quem_acabou_de_entrar_emite_com_um_toque_e_o_anterior_e_avisado_e_desconectado(self):
		self.enviar(self.eu, self.eu.navegador)
		novo = self.no_celular_novo(self.eu)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(novo, self.assinado(novo))
		resposta = self.com_pin(novo, pin=None)
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertTrue(self.emitir(novo, self.assinado(novo)))
		self.assertIsNone(self.logado(self.eu))
		email = self.ultimo_email(self.eu)
		self.assertEqual(email.assunto, "Sua conta passou para outro aparelho")
		self.assertNotIn("PIN", email.texto)

	def test_sem_pin_a_sessao_antiga_pede_o_codigo_do_email(self):
		"""Uma sessão roubada não vira aparelho que emite: depois de 10 minutos, só com o código que chega no e-mail."""
		self.enviar(self.eu, self.eu.navegador)
		novo = self.no_celular_novo(self.eu)
		self.envelhecer(novo)
		self.assertTrue(self.api(novo, "aparelho.meu_aparelho", get=True).json["message"]["pede_codigo"])
		recusa = self.com_pin(novo, pin=None)
		self.assertEqual(recusa.status_code, 401, recusa.text)
		self.assertIn("Peça o código", recusa.json["message"]["erro"])
		self.assertEqual(self.com_pin(novo, "000000", None).status_code, 401)
		self.assertTrue(self.emitir(self.eu, self.assinado(self.eu)))  # o anterior segue emitindo
		codigo = self.codigo_do_aparelho(novo)
		self.assertTrue(self.ultimo_email(self.eu).assunto.startswith(f"{codigo} é o seu código"))
		self.assertEqual(self.com_pin(novo, codigo, None).status_code, 200)
		self.assertTrue(self.emitir(novo, self.assinado(novo)))

	def test_ligar_cria_o_pin_e_desligar_confere_o_atual_so_pelo_aparelho_que_emite(self):
		self.enviar(self.eu, self.eu.navegador)
		novo = self.no_celular_novo(self.eu)
		self.assertEqual(self.proteger(novo, 1, PIN).status_code, 403)  # não é o que emite
		self.assertEqual(self.proteger(self.eu, 1).status_code, 417)
		self.assertEqual(self.proteger(self.eu, 1, "123456").status_code, 417)
		self.assertTrue(self.proteger(self.eu, 1, PIN).json["message"]["pin"])
		self.assertEqual(self.com_pin(novo, pin=None).status_code, 401)  # ligada, acabar de entrar não basta
		self.assertTrue(self.proteger(self.eu, 1, "730418").json["message"]["pin"])  # ligar de novo não troca o PIN

		errado = self.proteger(self.eu, 0, "730418")
		self.assertEqual(errado.status_code, 401, errado.text)
		self.assertTrue(self.api(self.eu, "aparelho.meu_aparelho", get=True).json["message"]["pin"])
		self.assertEqual(self.eventos("PIN errado"), 1)
		self.assertFalse(self.proteger(self.eu, 0, PIN).json["message"]["pin"])
		self.assertEqual((self.eventos("PIN criado"), self.eventos("PIN desligado")), (1, 1))
		self.assertEqual(self.com_pin(novo, pin=None).status_code, 200)

	def test_a_equipe_que_entrou_como_a_pessoa_nao_registra_aparelho(self):
		frappe.set_user(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "usuario"))
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.session.data.creation = now()
		self.assertTrue(aparelho._acabou_de_entrar())
		frappe.session.data.impersonated_by = "Administrator"
		self.assertFalse(aparelho._acabou_de_entrar())

	def codigo_do_aparelho(self, ator):
		self.assertEqual(self.pedir_codigo(ator).status_code, 200)
		return self.codigo_recebido(ator.email)

	def eventos(self, acao):
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		return frappe.db.count("Evento de Auditoria", {"acao": acao, "referencia_nome": pessoa})

	def test_pin_criado_no_primeiro_registro_fica_so_como_hash(self):
		self.assertEqual(self.enviar(self.eu, self.eu.navegador, pin=PIN).status_code, 200)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		guardado = frappe.db.sql(
			"select password from `__Auth` where doctype='Pessoa' and name=%s and fieldname='pin'", pessoa
		)[0][0]
		self.assertNotIn(PIN, guardado)
		self.assertTrue(guardado.startswith("$pbkdf2-sha256$"), guardado)
		self.assertEqual(self.eventos("PIN criado"), 1)
		self.assertTrue(self.api(self.eu, "aparelho.meu_aparelho", get=True).json["message"]["pin"])

	def test_pin_obvio_e_recusado_antes_de_guardar_o_certificado(self):
		obvios = ("111111", "123456", "654321", "012345", "121212", "123123", self.eu.cpf[2:8], "12345", "48172a")
		for obvio in obvios:
			with self.assertRaisesRegex(frappe.ValidationError, "PIN", msg=obvio):
				aparelho.conferir_pin(obvio, self.eu.cpf)
		aparelho.conferir_pin(PIN, self.eu.cpf)
		self.assertEqual(self.enviar(self.eu, self.eu.navegador, pin="123456").status_code, 417)
		self.assertFalse(frappe.db.exists("Emitente", {"cnpj": self.cnpj}))

	def test_celular_novo_com_o_codigo_e_o_pin_assume_e_o_anterior_e_avisado_e_desconectado(self):
		self.enviar(self.eu, self.eu.navegador, pin=PIN)
		novo = self.no_celular_novo(self.eu)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(novo, self.assinado(novo))

		resposta = self.com_pin(novo, self.codigo_do_aparelho(novo))
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertTrue(self.emitir(novo, self.assinado(novo)))
		self.assertIsNone(self.logado(self.eu))
		anterior = frappe.db.get_value("Aparelho", {"chave_publica": self.eu.navegador.publica()}, "situacao")
		self.assertEqual(anterior, "Desconectado")
		self.assertIn("código", self.ultimo_email(self.eu).texto)
		self.assertIn("PIN", self.ultimo_email(self.eu).texto)
		self.assertEqual(self.eventos("PIN errado"), 0)

	def test_com_o_pin_ligado_so_o_codigo_do_email_nao_registra_aparelho(self):
		self.enviar(self.eu, self.eu.navegador, pin=PIN)
		novo = self.no_celular_novo(self.eu)
		for pin in (None, "", "730418"):
			resposta = self.com_pin(novo, self.codigo_do_aparelho(novo), pin)
			self.assertEqual(resposta.status_code, 401, resposta.text)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(novo, self.assinado(novo))
		self.assertTrue(self.emitir(self.eu, self.assinado(self.eu)))  # o anterior segue emitindo
		self.assertEqual(self.eventos("PIN errado"), 3)

	def test_o_codigo_do_login_nao_serve_para_registrar(self):
		self.enviar(self.eu, self.eu.navegador, pin=PIN)
		novo = self.no_celular_novo(self.eu)
		self.chamar("pedir_codigo", cpf=novo.cpf)  # um código de login, ainda não usado
		self.assertEqual(self.com_pin(novo, self.codigo_recebido(novo.email)).status_code, 401)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(novo, self.assinado(novo))
		# E o do aparelho não serve para entrar nem para retomar a conta.
		codigo = self.codigo_do_aparelho(novo)
		self.assertEqual(self.chamar("entrar", cpf=novo.cpf, codigo=codigo).status_code, 401)
		retomada = self.api(
			novo, "retomada.confirmar", cpf=novo.cpf, codigo=codigo, chave_aparelho=novo.navegador.publica()
		)
		self.assertEqual(retomada.status_code, 401, retomada.text)
		# O código vale só no aparelho que o pediu.
		terceiro = SimpleNamespace(**{**vars(novo), "navegador": Navegador()})
		self.assertEqual(self.com_pin(terceiro, codigo).status_code, 401)

	def test_depois_de_5_erros_o_pin_certo_tambem_nao_passa(self):
		self.enviar(self.eu, self.eu.navegador, pin=PIN)
		novo = self.no_celular_novo(self.eu)
		for _ in range(aparelho.ERROS_DO_PIN):
			resposta = self.com_pin(novo, self.codigo_do_aparelho(novo), "730418")
		self.assertEqual(resposta.status_code, 403, resposta.text)
		self.assertIn("travou", resposta.json["message"]["erro"])
		self.assertEqual(self.eventos("PIN errado"), 5)
		self.assertEqual(self.eventos("PIN travado"), 1)
		self.assertTrue(self.api(novo, "aparelho.meu_aparelho", get=True).json["message"]["pin_travado"])
		# Travado: nem o código sai, nem o PIN certo passa.
		self.assertEqual(self.pedir_codigo(novo).status_code, 417)
		self.assertEqual(self.com_pin(novo, "000000").status_code, 417)
		with self.assertRaisesRegex(frappe.PermissionError, "só lê"):
			self.emitir(novo, self.assinado(novo))

	def test_reenviar_o_certificado_destrava_e_troca_o_pin(self):
		self.enviar(self.eu, self.eu.navegador, pin=PIN)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		frappe.db.set_value("Pessoa", pessoa, "pin_erros", aparelho.ERROS_DO_PIN)  # travado, como acima
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão
		self.assertEqual(self.enviar(self.eu, self.eu.navegador, pin="730418").status_code, 200)
		self.assertEqual(frappe.db.get_value("Pessoa", pessoa, "pin_erros"), 0)
		self.assertEqual(self.eventos("PIN destravado"), 1)
		self.assertEqual(self.eventos("PIN trocado"), 1)

		novo = self.no_celular_novo(self.eu)
		antigo = self.com_pin(novo, self.codigo_do_aparelho(novo), PIN)
		self.assertEqual(antigo.status_code, 401, "o PIN antigo não vale mais")
		self.assertEqual(self.com_pin(novo, self.codigo_do_aparelho(novo), "730418").status_code, 200)
		self.assertTrue(self.emitir(novo, self.assinado(novo)))

	def test_o_codigo_do_aparelho_tem_o_proprio_limite(self):
		self.enviar(self.eu, self.eu.navegador, pin=PIN)
		novo = self.no_celular_novo(self.eu)
		for _ in range(entrar.LIMITES["cpf"]):
			self.assertEqual(self.pedir_codigo(novo).status_code, 200)
		self.assertEqual(self.pedir_codigo(novo).status_code, 429)
		# Pedir códigos de aparelho não esgota o login.
		self.assertEqual(self.chamar("pedir_codigo", cpf=novo.cpf).status_code, 200)
