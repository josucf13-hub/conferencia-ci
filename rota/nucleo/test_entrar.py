import itertools
import random
import re
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import FrappeAPITestCase, make_request
from frappe.utils import add_to_date, get_test_client, get_url, now_datetime

from rota.nucleo import correio, entrar, modelos_de_email
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.documentos import completar_cpf
from rota.nucleo.test_auditoria import eventos_com

PINS = ("481729", "730418", "418273", "305814", "135790")  # o app recusa o PIN que é trecho do CPF


def gerar_cpf():
	"""CPF válido e aleatório, para cada teste ter o seu. Nunca com um PIN dos testes dentro: o app recusa esse PIN."""
	while True:
		cpf = completar_cpf("".join(str(random.randint(0, 9)) for _ in range(9)))
		if not any(pin in cpf for pin in PINS):
			return cpf


_IPS = itertools.count()


def novo_ip():
	"""Um IP que não se repete na execução: o limite por IP filtra só pelo IP e pela hora, e um IP sorteado
	podia cair no do teste anterior, menos de 1 s antes. 198.18.0.0/15 é a faixa de testes (RFC 2544)."""
	n = next(_IPS)
	return f"198.{18 + n // 64516}.{n // 254 % 254}.{n % 254 + 1}"


def _erros_no_futuro():
	return frappe.get_all("Error Log", {"creation": [">", now_datetime()]}, pluck="name")


class Login(FrappeAPITestCase):
	"""As chamadas passam pelo HTTP de verdade (outra conexão, que faz commit), com o e-mail no
	adaptador do modo Simulado: o mesmo falso que o #75 lista no Desk.
	"""

	def setUp(self):
		super().setUp()
		self.addCleanup(self._sem_erro_no_futuro, _erros_no_futuro())
		self.cliente = get_test_client()
		self.sem_termos()
		self.cpf = gerar_cpf()
		self.email = f"teste-{frappe.generate_hash(length=8)}@exemplo.com"
		self.ip = novo_ip()
		self.cpfs, self.emails = [self.cpf], [self.email]

	def tearDown(self):
		frappe.db.rollback()
		usuarios = frappe.get_all("Pessoa", filters={"cpf": ["in", self.cpfs]}, pluck="usuario")
		pessoas = frappe.get_all("Pessoa", filters={"cpf": ["in", self.cpfs]}, pluck="name")
		frappe.db.delete("__Auth", {"doctype": "Pessoa", "name": ["in", pessoas]})  # o PIN (#63)
		frappe.db.delete("Pessoa", {"cpf": ["in", self.cpfs]})
		frappe.db.delete("Codigo de Acesso", {"cpf": ["in", self.cpfs]})
		frappe.db.delete("E-mail Simulado", {"destino": ["in", self.emails]})
		for usuario in usuarios:
			frappe.delete_doc("User", usuario, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	def _sem_erro_no_futuro(self, de_antes):
		"""O Error Log que o teste gravou com o relógio adiantado sai com ele, pelo nome: no mesmo site, seria "o último" até a data chegar."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o que os outros addCleanup desfizeram (a resposta do simulador) fica; e lê o que o HTTP gravou
		if novos := set(_erros_no_futuro()) - set(de_antes):
			frappe.db.delete("Error Log", {"name": ["in", list(novos)]})
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o teste grava pelo HTTP, com commit

	def sem_termos(self):
		"""Quem testa outra coisa não passa pelo aceite dos Termos de uso (test_texto_legal.py)."""
		termos = patch.object(texto_legal, "_texto", return_value=None)
		termos.start()
		self.addCleanup(termos.stop)

	def chamar(self, metodo, ip=None, **dados):
		return make_request(
			target=self.cliente.post,
			args=(urljoin(get_url(), f"/api/method/rota.nucleo.entrar.{metodo}"),),
			kwargs={"json": dados, "headers": {"X-Forwarded-For": ip or self.ip, "User-Agent": "Teste/1.0"}},
		)

	def codigo_recebido(self, email=None):
		frappe.db.rollback()  # ver o que a requisição gravou
		texto = frappe.db.get_value(
			"E-mail Simulado", {"destino": email or self.email}, "texto", order_by="creation desc"
		)
		return re.search(r"\b(\d{6})\b", texto).group(1)

	def cpf_de_volta(self, pessoa):
		"""A conta excluída (#72) deixa a Pessoa sem CPF: um CPF novo deixa o tearDown achar o que o teste criou."""
		cpf = gerar_cpf()
		self.cpfs.append(cpf)
		frappe.db.set_value("Pessoa", pessoa, "cpf", cpf)
		frappe.db.commit()  # nosemgrep

	def usuario_logado(self):
		resposta = make_request(
			target=self.cliente.get, args=(urljoin(get_url(), "/api/method/frappe.auth.get_logged_user"),)
		)
		return resposta.json.get("message") if resposta.status_code == 200 else None


class TestEntrar(Login):
	"""O caminhoneiro entra com CPF e um código de uso único que chega por e-mail."""

	def test_no_simulado_so_quem_esta_na_lista_recebe_email_de_verdade_e_so_com_conta_de_envio(self):
		self.por_na_lista(f"Outro@exemplo.com\n{self.email.upper()}")
		dados = {"codigo": "123456", "minutos": 10}
		with patch("rota.nucleo.correio.frappe.sendmail") as sair:
			with patch("rota.nucleo.correio._conta", return_value=None):
				correio.enviar(self.email, modelos_de_email.CODIGO, dados)
			sair.assert_not_called()
			with patch("rota.nucleo.correio._conta", return_value="Conta"):
				correio.enviar("de-fora@exemplo.com", modelos_de_email.CODIGO, dados)
				sair.assert_not_called()
				correio.enviar(self.email, modelos_de_email.CODIGO, dados)
			self.assertEqual(sair.call_args.kwargs["recipients"], [self.email])
		frappe.db.delete("E-mail Simulado", {"destino": "de-fora@exemplo.com"})

	def por_na_lista(self, emails):
		antes = frappe.db.get_single_value("Configuracao do Emissor", "emails_de_verdade")

		def gravar(valor):
			frappe.db.rollback()
			frappe.db.set_single_value("Configuracao do Emissor", "emails_de_verdade", valor)
			frappe.db.commit()  # nosemgrep

		gravar(emails)
		self.addCleanup(gravar, antes)

	def test_primeiro_acesso_pede_email_manda_codigo_e_abre_a_conta_nao_verificada(self):
		sem_email = self.chamar("pedir_codigo", cpf=self.cpf)
		self.assertEqual(sem_email.json["message"], {"enviado": True})
		self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo="000000").json["message"]["erro"], "Código errado.")

		resposta = self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		self.assertEqual(resposta.status_code, 200)
		self.assertTrue(resposta.json["message"]["enviado"])

		resposta = self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido())
		self.assertEqual(resposta.status_code, 200)
		self.assertEqual(resposta.json["message"]["situacao"], "Não verificada")

		frappe.db.rollback()
		pessoa = frappe.get_doc("Pessoa", {"cpf": self.cpf})
		self.assertEqual(pessoa.situacao, "Não verificada")
		self.assertEqual(pessoa.email, self.email)
		self.assertEqual(self.usuario_logado(), pessoa.usuario)
		self.assertNotIn(self.cpf, pessoa.usuario, "o CPF não vai para o id do usuário, cookies e logs")

	def test_conta_sem_email_nao_manda_o_codigo_a_quem_so_sabe_o_cpf(self):
		"""A Empresa de teste do Frete nasce sem e-mail: o digitado não vira o dela, e a resposta é a de sempre."""
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido())
		frappe.db.rollback()
		frappe.db.set_value("Pessoa", {"cpf": self.cpf}, "email", None)
		frappe.db.delete("E-mail Simulado", {"destino": self.email})
		frappe.db.commit()  # nosemgrep

		resposta = self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		self.assertEqual((resposta.status_code, resposta.json["message"]), (200, {"enviado": True}))
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": self.email}))
		self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo="000000").json["message"]["erro"], "Código errado.")

	def test_codigo_vale_uma_vez_so(self):
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		codigo = self.codigo_recebido()
		self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo=codigo).status_code, 200)

		self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo=codigo).status_code, 401)

	def test_pedir_outro_codigo_invalida_o_anterior(self):
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		primeiro = self.codigo_recebido()
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		segundo = self.codigo_recebido()

		if primeiro != segundo:
			self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo=primeiro).status_code, 401)
		self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo=segundo).status_code, 200)

	def test_codigo_vence_em_dez_minutos(self):
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		codigo = self.codigo_recebido()

		with self.freeze_time(add_to_date(now_datetime(), minutes=11)):
			resposta = self.chamar("entrar", cpf=self.cpf, codigo=codigo)
		self.assertEqual(resposta.status_code, 401)

	def test_quem_ja_tem_conta_recebe_no_email_cadastrado_mesmo_informando_outro(self):
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido())
		outro = f"outro-{frappe.generate_hash(length=8)}@exemplo.com"
		self.emails.append(outro)

		resposta = self.chamar("pedir_codigo", cpf=self.cpf, email=outro)

		self.assertEqual(resposta.json["message"], {"enviado": True})
		self.codigo_recebido(self.email)
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": outro}))

	def test_so_a_recusa_por_falta_de_sessao_leva_a_marca_que_o_app_le(self):
		marca = "X-Rota-Sem-Sessao"
		meus = "/api/method/rota.nucleo.chamado.meus"
		visita = get_test_client()
		recusa = make_request(target=visita.get, args=(meus,))
		self.assertEqual((recusa.status_code, recusa.headers.get(marca)), (403, "1"))
		visita.set_cookie("sid", "sessao-que-acabou")
		velha = make_request(target=visita.get, args=(meus,))
		self.assertEqual((velha.status_code, velha.headers.get(marca)), (401, "1"))

		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		entrou = self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido())
		self.assertEqual(entrou.status_code, 200)
		self.assertNotIn(marca, entrou.headers)
		proibido = make_request(target=self.cliente.get, args=("/api/method/frappe.client.get_list?doctype=Error Log",))
		self.assertEqual((proibido.status_code, proibido.headers.get(marca)), (403, None))

	def test_a_resposta_nao_diz_se_o_cpf_tem_conta(self):
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido())
		frappe.db.rollback()  # leitura nova: enxerga o que o HTTP gravou
		frappe.db.delete("Codigo de Acesso", {"cpf": self.cpf})
		frappe.db.commit()  # nosemgrep
		sem_conta = gerar_cpf()
		self.cpfs.append(sem_conta)

		def respostas(cpf):
			ip = novo_ip()
			pedidos = [self.chamar("pedir_codigo", ip=ip, cpf=cpf) for _ in range(6)]
			errados = [self.chamar("entrar", ip=ip, cpf=cpf, codigo="000000") for _ in range(6)]
			invalido = self.chamar("pedir_codigo", ip=ip, cpf=cpf, email="isto não é e-mail")
			return [(r.status_code, r.json.get("message")) for r in (*pedidos, *errados)] + [invalido.status_code]

		self.assertEqual(respostas(self.cpf), respostas(sem_conta))

	def test_o_codigo_do_login_sai_depois_da_resposta(self):
		"""O tempo do envio também diria que o CPF tem conta."""
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido())
		frappe.db.rollback()  # leitura nova: enxerga a conta que o HTTP criou
		depois = []
		with patch.object(entrar, "commit_after_response", depois.append):
			frappe.local.request_ip = novo_ip()
			entrar.pedir_codigo(self.cpf)
		antes = frappe.db.count("E-mail Simulado", {"destino": self.email})
		depois[0]()
		self.assertEqual(frappe.db.count("E-mail Simulado", {"destino": self.email}), antes + 1)

	def test_cnpj_nao_entra_no_lugar_do_cpf(self):
		resposta = self.chamar("pedir_codigo", cpf="11.222.333/0001-81", email=self.email)
		self.assertEqual(resposta.status_code, 417)
		self.assertIn("pelo certificado", resposta.text)

	def test_cpf_com_digito_errado_e_recusado(self):
		self.assertEqual(self.chamar("pedir_codigo", cpf="529.982.247-24", email=self.email).status_code, 417)
		self.assertEqual(self.chamar("pedir_codigo", cpf="111.111.111-11", email=self.email).status_code, 417)
		self.cpfs.append("52998224725")
		self.assertEqual(self.chamar("pedir_codigo", cpf="529.982.247-25").status_code, 200)

	def test_modo_simulado_nao_poe_email_na_fila_de_saida(self):
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		frappe.db.rollback()
		self.assertTrue(frappe.db.exists("E-mail Simulado", {"destino": self.email}))
		self.assertFalse(frappe.db.exists("Email Queue Recipient", {"recipient": self.email}))


class TestBloqueiosDoLogin(Login):
	"""Cada bloqueio responde 429 e vira Evento de Auditoria com quem, papel, hora, IP e aparelho."""

	def bloqueio_registrado(self, motivo):
		frappe.db.rollback()
		eventos = eventos_com(["Login bloqueado"], self.inicio, ip=self.ip)
		self.assertEqual(len(eventos), 1, f"esperava um bloqueio por {motivo}")
		evento = eventos[0]
		self.assertEqual(evento.usuario, "Guest")
		self.assertEqual(evento.papel, "Convidado")
		self.assertEqual(evento.aparelho, "Teste/1.0")
		self.assertEqual(frappe.parse_json(evento.mudanca)["motivo"], motivo)
		return frappe.parse_json(evento.mudanca)

	def setUp(self):
		super().setUp()
		self.inicio = add_to_date(now_datetime(), seconds=-1)

	def test_codigo_errado_cinco_vezes_bloqueia_o_codigo(self):
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		certo = self.codigo_recebido()
		errado = f"{(int(certo) + 1) % 10**6:06d}"
		respostas = [self.chamar("entrar", cpf=self.cpf, codigo=errado).status_code for _ in range(5)]

		self.assertEqual(respostas, [401, 401, 401, 401, 429])
		self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo=certo).status_code, 401)
		self.bloqueio_registrado("tentativas esgotadas")
		self.assertTrue(eventos_com(["Login bloqueado"], self.inicio, cpf=self.cpf))

	def test_limite_de_codigos_por_cpf(self):
		respostas = [
			self.chamar("pedir_codigo", cpf=self.cpf, email=self.email).status_code for _ in range(6)
		]

		self.assertEqual(respostas, [200] * 5 + [429])
		self.bloqueio_registrado("limite por cpf")

	def test_limite_de_codigos_por_destino(self):
		self.cpfs += [gerar_cpf() for _ in range(5)]
		respostas = [self.chamar("pedir_codigo", cpf=cpf, email=self.email).status_code for cpf in self.cpfs]

		self.assertEqual(respostas, [200] * 5 + [429])
		self.assertEqual(self.bloqueio_registrado("limite por destino")["destino"], self.email)

	def test_limite_de_codigos_por_ip(self):
		self.cpfs += [gerar_cpf() for _ in range(20)]
		self.emails += [f"ip-{frappe.generate_hash(length=8)}@exemplo.com" for _ in range(20)]
		respostas = [
			self.chamar("pedir_codigo", cpf=cpf, email=email).status_code
			for cpf, email in zip(self.cpfs, self.emails, strict=True)
		]

		self.assertEqual(respostas, [200] * 20 + [429])
		self.bloqueio_registrado("limite por ip")

	def test_o_limite_por_ip_conta_a_rede_do_ipv6(self):
		self.cpfs += [gerar_cpf() for _ in range(20)]
		self.emails += [f"ip-{frappe.generate_hash(length=8)}@exemplo.com" for _ in range(20)]
		rede = f"2001:db8:{random.randrange(65536):x}:{random.randrange(65536):x}"
		respostas = [
			self.chamar("pedir_codigo", ip=f"{rede}::{i + 1:x}", cpf=cpf, email=email).status_code
			for i, (cpf, email) in enumerate(zip(self.cpfs, self.emails, strict=True))
		]
		self.assertEqual(respostas, [200] * 20 + [429])
		for ip, conta in (("203.0.113.9", "203.0.113.9"), ("::ffff:203.0.113.9", "203.0.113.9"), ("2001:db8:1:2:3::4", "2001:db8:1:2::/64"), (None, None)):
			antes = frappe.local.request_ip
			frappe.local.request_ip = ip  # o `patch.object` com `create` apagaria o atributo ao sair
			try:
				self.assertEqual(entrar.ip_da_conta(), conta)
			finally:
				frappe.local.request_ip = antes
