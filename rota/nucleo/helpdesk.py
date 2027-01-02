"""Helpdesk do ERP: a fronteira com o mundo de fora, trocada pelo ambiente.

O chamado novo vai por e-mail (correio.chamado), em nome da pessoa: resposta, conclusão e avaliação são do
Helpdesk, direto no e-mail dela. A API (helpdesk.helpdesk.doctype.hd_ticket.api, com a chave de um usuário de
integração) ficou só para abrir os chamados antigos, que têm número; no Simulado, eles são o Chamado Simulado.
"""

import html
import re

import frappe
import requests
from frappe import _
from frappe.utils import strip_html

from rota.nucleo import adaptadores, correio

# status_category do HD Ticket Status (Open, Paused, Resolved) na língua do app.
SITUACAO = {"Open": "Aberto", "Paused": "Respondido", "Resolved": "Resolvido"}


def adaptador():
	return adaptadores.adaptador("helpdesk")


class Simulado(adaptadores.Simulador):
	nome = "Helpdesk"
	campos = ("helpdesk_url", "helpdesk_chave_api", "helpdesk_segredo_api")

	def consultar(self, ticket):
		situacao, resposta = frappe.db.get_value("Chamado Simulado", ticket, ["situacao", "resposta"])
		return {"situacao": situacao, "respostas": [resposta] if resposta else []}


class HelpdeskFrappe(adaptadores.Real):
	TICKET = "/api/method/helpdesk.helpdesk.doctype.hd_ticket.api"

	def __init__(self, integracao="helpdesk", url=None, chave=None, segredo=None):
		super().__init__(integracao)
		if url is None:
			config = frappe.get_doc(adaptadores.CONFIG)
			url, chave = config.helpdesk_url, config.helpdesk_chave_api
			segredo = config.get_password("helpdesk_segredo_api", raise_exception=False)
		self.ligado = bool(url and chave and segredo)
		self.url = (url or "").rstrip("/")
		self.sessao = requests.Session()
		self.sessao.headers.update({"Authorization": f"token {chave}:{segredo}", "Accept": "application/json"})

	@classmethod
	def pendencias(cls, config):
		faltam = [] if config.helpdesk_email else [_(config.meta.get_label("helpdesk_email"))]
		return faltam + [p for p in (correio._falta_o_reply_to(),) if p]

	def testar(self):
		if not self.ligado:
			return _("Os chamados vão por e-mail para {0}.").format(frappe.db.get_single_value(adaptadores.CONFIG, "helpdesk_email"))
		usuario = self._chamar("GET", "/api/method/frappe.auth.get_logged_user")["message"]
		return _("Conectou no Helpdesk como {0}.").format(usuario)

	def consultar(self, ticket):
		dados = self._chamar("GET", f"{self.TICKET}.get_one", params={"name": ticket})["message"]
		return {
			"situacao": SITUACAO.get(dados.get("status_category"), "Aberto"),
			# "Sent" é a resposta da equipe; o primeiro texto, o do caminhoneiro, entra como "Received".
			"respostas": [
				_em_texto(c["content"])
				for c in dados.get("communications", [])
				if c.get("sent_or_received") == "Sent"
			],
		}

	def _chamar(self, metodo, caminho, **kwargs):
		if not self.ligado:
			frappe.throw(_("Este chamado é antigo e não abre mais aqui. Se ainda precisar, abra outro."))
		try:
			resposta = self.sessao.request(metodo, self.url + caminho, timeout=15, **kwargs)
			resposta.raise_for_status()
			return resposta.json()
		except (requests.RequestException, ValueError):
			frappe.log_error(f"Helpdesk: {metodo} {caminho} falhou")
			frappe.throw(_("O Helpdesk não respondeu. Tente de novo em alguns minutos."))


def _em_texto(conteudo):
	"""O HTML da resposta em texto: cada parágrafo na sua linha, e o endereço do link entre parênteses."""
	conteudo = re.sub(r"""(?is)<a\b[^>]*?href=["']([^"']+)["'][^>]*>(.*?)</a>""", r"\2 (\1)", conteudo)
	conteudo = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|h\d)>", "\n", conteudo)
	linhas = (linha.strip() for linha in html.unescape(strip_html(conteudo)).splitlines())
	return "\n".join(linha for linha in linhas if linha)
