import re
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import FrappeAPITestCase
from frappe.utils import get_test_client


class TestTelaEmissor(FrappeAPITestCase):
	def setUp(self):
		super().setUp()
		self.TEST_CLIENT = get_test_client()  # o do Frappe é um só para todos os módulos e pode chegar aqui já logado

	"""A tela web do Emissor sai do próprio Frappe, em /emissor, na mesma origem.

	Precisa do front exportado: `npm run build:web` em front/ (o CI faz antes dos testes).
	"""

	def abrir(self, caminho: str):
		return self.get(urljoin(self.site_url, caminho))

	def test_emissor_abre_a_pagina_do_app(self):
		resposta = self.abrir("/emissor")
		self.assertEqual(resposta.status_code, 200, "rode `npm run build:web` em front/")
		self.assertIn("text/html", resposta.content_type)
		self.assertIn("<title>Nota Fácil Caminhoneiro</title>", resposta.text)

	def test_a_raiz_do_endereco_leva_ao_app_e_nao_ao_login_do_desk(self):
		resposta = self.abrir("/")
		self.assertEqual((resposta.status_code, resposta.location), (302, "/emissor"))
		self.assertEqual(self.abrir("/login").status_code, 200)  # o Desk continua no endereço dele

	def test_rota_interna_do_app_abre_a_mesma_pagina(self):
		sem_token = lambda html: re.sub(r'"csrf": "[0-9a-f]+"', "", html)  # nos testes o Frappe não guarda o token
		self.assertEqual(sem_token(self.abrir("/emissor/entrar").text), sem_token(self.abrir("/emissor").text))

	def test_script_do_app_sai_como_javascript(self):
		scripts = re.findall(r'<script src="(/emissor/[^"]+\.js)"', self.abrir("/emissor").text)
		self.assertTrue(scripts)
		resposta = self.abrir(scripts[-1])
		self.assertEqual(resposta.status_code, 200)
		self.assertIn("javascript", resposta.content_type)

	def test_caminho_fora_da_pasta_do_app_nao_vaza_arquivo(self):
		resposta = self.abrir("/emissor/..%2F..%2Fhooks.py")
		self.assertNotIn("app_name", resposta.text)

	def test_no_simulado_a_tela_leva_a_marca_sem_valor_fiscal(self):
		self.assertIn('"marca": "SIMULADO, SEM VALOR FISCAL"', self.abrir("/emissor").text)
		frappe.db.set_single_value("Configuracao do Emissor", "ambiente", "Homologação")
		frappe.db.commit()  # nosemgrep
		try:
			self.assertIn('"marca": null', self.abrir("/emissor/entrar").text)
		finally:
			frappe.db.set_single_value("Configuracao do Emissor", "ambiente", "Simulado")
			frappe.db.commit()  # nosemgrep

	def test_pagina_diz_se_o_frete_esta_ligado(self):
		self.assertIn('"frete": false', self.abrir("/emissor/entrar").text)
		frappe.db.set_single_value("Configuracao do Emissor", "frete_ligado", 1)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		try:
			self.assertIn('"frete": true', self.abrir("/emissor/entrar").text)
		finally:
			frappe.db.set_single_value("Configuracao do Emissor", "frete_ligado", 0)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_pagina_leva_o_token_csrf_e_quem_esta_no_desk(self):
		# Sem o token, o app recebe CSRFTokenError quando o Desk está logado no mesmo navegador.
		self.assertIn('"csrf": null', self.abrir("/emissor").text)
		pagina = self.get(urljoin(self.site_url, "/emissor/entrar"), {"sid": self.sid}).text
		token = re.search(r'"csrf": "([0-9a-f]+)"', pagina)
		self.assertTrue(token, pagina[:300])
		self.assertIn('"desk": "Administrator"', pagina)

	def test_resposta_a_quem_vem_sem_sessao_nao_troca_a_sessao_do_aparelho(self):
		"""O navegador pede manifest, fonte e service worker por conta própria, às vezes sem o cookie. O `sid=Guest` da
		resposta apagava a sessão de quem já tinha entrado (WebKit do Linux, 31/12/2026), e com `user_id=Guest` a tela
		tomava o aparelho por outra pessoa e apagava os rascunhos (front/src/rascunho-guardado.ts)."""
		quem = lambda r: [c for c in r.headers.getlist("Set-Cookie") if c.startswith(("sid=", "user_id=", "full_name=", "system_user="))]
		for caminho in ("/emissor/entrar", "/emissor/manifest.json", "/emissor/sw.js", "/emissor/icon.png", "/favicon.ico", "/api/method/ping"):
			with self.subTest(caminho=caminho):
				self.TEST_CLIENT = get_test_client()  # sem cookie nenhum
				self.assertEqual(quem(self.abrir(caminho)), [])
		entrou = self.get(urljoin(self.site_url, "/api/method/ping"), {"sid": self.sid})
		self.assertIn(f"sid={self.sid}", " ".join(quem(entrou)), "quem entrou continua com a sessão renovada")

	def test_o_manifest_e_pedido_com_o_cookie(self):
		"""Sem isto o navegador pede o manifest sem cookie nenhum, e o portão da homologação recusa."""
		self.assertRegex(self.abrir("/emissor").text, r'<link rel="manifest"[^>]*crossorigin="use-credentials"')


class TestPaginasPublicas(FrappeAPITestCase):
	"""As páginas que as lojas pedem (#126): abrem sem login, e a exclusão aponta para o caminho que já existe."""

	def abrir(self, caminho: str):
		return self.get(urljoin(self.site_url, caminho))

	def test_privacidade_abre_sem_login_e_diz_que_e_rascunho_sem_o_texto_do_juridico(self):
		resposta = self.abrir("/privacidade")
		self.assertEqual(resposta.status_code, 200)
		self.assertIn("text/html", resposta.content_type)
		self.assertIn("Rascunho", resposta.text)
		self.assertIn("não pede nem usa a localização", resposta.text)

	def test_privacidade_mostra_o_texto_do_juridico_quando_ele_existe(self):
		frappe.db.set_single_value("Configuracao do Emissor", "texto_privacidade", "<p>Texto do jurídico X</p>")
		frappe.db.commit()  # nosemgrep
		try:
			texto = self.abrir("/privacidade").text
			self.assertIn("Texto do jurídico X", texto)
			self.assertNotIn("Rascunho", texto)
		finally:
			frappe.db.set_single_value("Configuracao do Emissor", "texto_privacidade", None)
			frappe.db.commit()  # nosemgrep

	def test_exclusao_leva_ao_eu_do_app_e_lista_o_que_a_conta_apaga_e_guarda(self):
		from rota.nucleo import conta

		texto = self.abrir("/excluir-conta").text
		self.assertIn("/emissor/entrar", texto)
		self.assertIn("Quero excluir a conta", texto)
		self.assertIn(frappe.utils.escape_html(conta.APAGA[0]), texto)
		self.assertIn(frappe.utils.escape_html(conta.FICA[0]), texto)
