from pathlib import Path

import frappe
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.utils import send_file
from werkzeug.wrappers import Response

from rota.nucleo import certificado
from rota.nucleo.doctype.operadora_do_app import operadora_do_app
from rota.nucleo.doctype.texto_legal import texto_legal


class TelaEmissor(BaseRenderer):
	"""Serve o front exportado (front/ -> rota/public/emissor) em /emissor.

	Arquivo que existe sai como está; qualquer outra rota de /emissor recebe o
	index.html, e o Expo Router resolve a tela no navegador.
	"""

	def can_render(self):
		return self.path == "emissor" or self.path.startswith("emissor/")

	def render(self):
		pasta = Path(frappe.get_app_path("rota", "public", "emissor")).resolve()
		arquivo = (pasta / self.path.removeprefix("emissor").lstrip("/")).resolve()
		if not (arquivo.is_relative_to(pasta) and arquivo.is_file()):
			arquivo = pasta / "index.html"
		if not arquivo.is_file():
			raise frappe.PageDoesNotExistError
		if arquivo.name == "index.html":
			# A marca do Simulado vai na página, para toda tela mostrar sem pedir nada ao servidor.
			# O token CSRF da sessão vai junto: a sessão aberta pelo Desk exige ele em todo POST, e o app
			# manda no cabeçalho (front/src/api.ts). "desk" avisa a tela Entrar que entrar troca essa sessão.
			logado = frappe.session.user != "Guest"
			dados = frappe.as_json(
				{
					"marca": certificado.marca_da_conta(),
					"termos": texto_legal.falta_aceitar(),
					"suporte": operadora_do_app.contato(),
					"csrf": frappe.sessions.get_csrf_token() if logado else None,
					"desk": frappe.session.user if logado and frappe.session.data.user_type == "System User" else None,
				},
				indent=None,
			).replace("<", "\\u003c")
			html = arquivo.read_text().replace("</head>", f"<script>globalThis.rota = {dados};</script></head>", 1)
			return Response(html, content_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
		# Os bundles têm hash no nome e podem ficar em cache; o index.html não.
		imutavel = "/_expo/static/" in arquivo.as_posix()
		return send_file(
			arquivo,
			frappe.local.request.environ,
			max_age=31536000 if imutavel else 0,
		)


class PaginaLegal(BaseRenderer):
	"""Os textos legais (Texto Legal), abertos sem login em /termos, /privacidade e nos outros endereços."""

	def can_render(self):
		return self.path in texto_legal.TITULOS and bool(frappe.db.exists("Texto Legal", self.path))

	def render(self):
		doc = frappe.get_cached_doc("Texto Legal", self.path)
		html = frappe.render_template(  # nosemgrep: frappe-ssti  # modelo fixo do app; o texto legal entra como dado, não como modelo
			"rota/templates/texto_legal.html",
			{"doc": doc, "html": doc.html(), "em_revisao": doc.em_revisao(), "outros": texto_legal.TITULOS},
		)
		return Response(html, content_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
