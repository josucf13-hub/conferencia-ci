import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import helpdesk

# Respostas no formato do Frappe Helpdesk (github.com/frappe/helpdesk, develop de 23/12/2026):
# hd_ticket/api.py `get_one` devolve o ticket com `communications`; o primeiro texto entra como "Received" e a
# resposta do agente como "Sent".
TICKET = "/api/method/helpdesk.helpdesk.doctype.hd_ticket.api"
RESPOSTAS = {
	("GET", f"{TICKET}.get_one"): {
		"message": {
			"name": "0042",
			"status": "Replied",
			"status_category": "Paused",
			"communications": [
				{"content": "<p>Aberto pelo app.</p>", "sent_or_received": "Received"},
				{"content": "<p>J&aacute; corrigimos, abra o app de novo.</p>", "sent_or_received": "Sent"},
				{
					"content": '<div>Oi, Jo&atilde;o.</div><p>Siga o <a href="https://ajuda.test/a1">passo a passo</a>.<br>Depois, emita.</p>',
					"sent_or_received": "Sent",
				},
			],
		}
	},
}


class HelpdeskDeTeste(BaseHTTPRequestHandler):
	recebidos = []

	def do_GET(self):
		self._responder("GET")

	def do_POST(self):
		self._responder("POST")

	def _responder(self, metodo):
		url = urlsplit(self.path)
		corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
		self.recebidos.append(
			{
				"metodo": metodo,
				"caminho": url.path.replace("%20", " "),
				"query": parse_qs(url.query),
				"autorizacao": self.headers.get("Authorization"),
				"corpo": json.loads(corpo) if corpo else None,
			}
		)
		resposta = RESPOSTAS.get((metodo, url.path.replace("%20", " ")))
		self.send_response(200 if resposta else 404)
		self.send_header("Content-Type", "application/json")
		self.end_headers()
		self.wfile.write(json.dumps(resposta or {"exc_type": "DoesNotExistError"}).encode())

	def log_message(self, *args):
		pass


class TestHelpdeskFrappe(IntegrationTestCase):
	"""O adaptador real fala com o Helpdesk pela API documentada; aqui, um servidor local no lugar do ERP."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), HelpdeskDeTeste)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
		cls.url = f"http://127.0.0.1:{cls.servidor.server_port}/"

	@classmethod
	def tearDownClass(cls):
		cls.servidor.shutdown()
		super().tearDownClass()

	def setUp(self):
		HelpdeskDeTeste.recebidos.clear()
		self.adaptador = helpdesk.HelpdeskFrappe("helpdesk", self.url, "chave-ficticia", "segredo-ficticio")

	def test_acompanha_situacao_e_so_as_respostas_da_equipe(self):
		self.assertEqual(
			self.adaptador.consultar("0042"),
			{"situacao": "Respondido", "respostas": [
				"Já corrigimos, abra o app de novo.",
				"Oi, João.\nSiga o passo a passo (https://ajuda.test/a1).\nDepois, emita.",
			]},
		)
		self.assertEqual(HelpdeskDeTeste.recebidos[0]["query"], {"name": ["0042"]})

	def test_helpdesk_fora_do_ar_explica_em_linguagem_simples(self):
		fora = helpdesk.HelpdeskFrappe("helpdesk", "http://127.0.0.1:9/", "chave-ficticia", "segredo-ficticio")
		with self.assertRaisesRegex(frappe.ValidationError, "Helpdesk não respondeu"):
			fora.consultar("0042")

	def test_sem_a_api_so_o_chamado_antigo_deixa_de_abrir(self):
		"""O chamado novo vai por e-mail: o endereço e a chave de API não travam mais a saída do Simulado."""
		config = frappe.get_doc("Configuracao do Emissor")
		config.update({"helpdesk_url": None, "helpdesk_chave_api": None, "helpdesk_email": "suporte@exemplo.test"})
		self.assertEqual(helpdesk.HelpdeskFrappe.pendencias(config), [])
		config.helpdesk_email = None
		self.assertEqual(helpdesk.HelpdeskFrappe.pendencias(config), ["E-mail que recebe os chamados"])
		sem_api = helpdesk.HelpdeskFrappe("helpdesk", "", "", "")
		self.assertIn("por e-mail", sem_api.testar())
		with self.assertRaisesRegex(frappe.ValidationError, "antigo e não abre mais"):
			sem_api.consultar("0042")
