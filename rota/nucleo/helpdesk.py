"""Helpdesk do ERP: a fronteira com o mundo de fora, trocada pelo ambiente.

No ambiente Simulado (o padrão) o chamado não sai para a rede: vira um Chamado Simulado, que a
equipe responde pelo Desk e que os testes leem. Fora dele, vai para o Frappe Helpdesk do ERP pela
API documentada do app (helpdesk.helpdesk.doctype.hd_ticket.api), com a chave de um usuário de
integração. Todo ticket sai em nome desse usuário: o e-mail e o CPF do caminhoneiro não vão.
"""

import html

import frappe
import requests
from frappe import _
from frappe.utils import strip_html

from rota.nucleo import adaptadores

# status_category do HD Ticket Status (Open, Paused, Resolved) na língua do app.
SITUACAO = {"Open": "Aberto", "Paused": "Respondido", "Resolved": "Resolvido"}


def adaptador():
	return adaptadores.adaptador("helpdesk")


class Simulado(adaptadores.Simulador):
	nome = "Helpdesk"
	campos = ("helpdesk_url", "helpdesk_chave_api", "helpdesk_segredo_api")

	def abrir(self, assunto, descricao):
		doc = frappe.get_doc({"doctype": "Chamado Simulado", "assunto": assunto, "descricao": descricao})
		return doc.insert(ignore_permissions=True).name

	def situacoes(self, tickets):
		return dict(
			frappe.get_all(
				"Chamado Simulado", filters={"name": ["in", tickets]}, fields=["name", "situacao"], as_list=True
			)
		)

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
		if not (url and chave and segredo):
			frappe.throw(_("O Helpdesk está sem endereço ou chave de API. Configure antes de sair do modo Simulado."))
		self.url = url.rstrip("/")
		self.sessao = requests.Session()
		self.sessao.headers.update({"Authorization": f"token {chave}:{segredo}", "Accept": "application/json"})

	@classmethod
	def pendencias(cls, config):
		campos = ("helpdesk_url", "helpdesk_chave_api", "helpdesk_segredo_api")
		return [_(config.meta.get_label(c)) for c in campos if not config.get(c)]

	def testar(self):
		usuario = self._chamar("GET", "/api/method/frappe.auth.get_logged_user")["message"]
		return _("Conectou no Helpdesk como {0}.").format(usuario)

	def abrir(self, assunto, descricao):
		doc = {"subject": assunto, "description": descricao}
		return self._chamar("POST", f"{self.TICKET}.new", json={"doc": doc})["message"]["name"]

	def situacoes(self, tickets):
		dados = self._chamar(
			"GET",
			"/api/resource/HD Ticket",
			params={
				"filters": frappe.as_json([["name", "in", tickets]]),
				"fields": frappe.as_json(["name", "status_category"]),
				"limit_page_length": len(tickets),
			},
		)["data"]
		return {t["name"]: SITUACAO.get(t["status_category"], "Aberto") for t in dados}

	def consultar(self, ticket):
		dados = self._chamar("GET", f"{self.TICKET}.get_one", params={"name": ticket})["message"]
		return {
			"situacao": SITUACAO.get(dados.get("status_category"), "Aberto"),
			# "Sent" é a resposta da equipe; o primeiro texto, o do caminhoneiro, entra como "Received".
			"respostas": [
				html.unescape(strip_html(c["content"])).strip()
				for c in dados.get("communications", [])
				if c.get("sent_or_received") == "Sent"
			],
		}

	def _chamar(self, metodo, caminho, **kwargs):
		try:
			resposta = self.sessao.request(metodo, self.url + caminho, timeout=15, **kwargs)
			resposta.raise_for_status()
			return resposta.json()
		except (requests.RequestException, ValueError):
			frappe.log_error(f"Helpdesk: {metodo} {caminho} falhou")
			frappe.throw(_("O Helpdesk não respondeu. Tente de novo em alguns minutos."))
