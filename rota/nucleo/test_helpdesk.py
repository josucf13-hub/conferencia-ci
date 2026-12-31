import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import helpdesk

# Respostas no formato do Frappe Helpdesk (github.com/frappe/helpdesk, develop de 23/12/2026):
# hd_ticket/api.py `new` devolve o ticket, `get_one` o ticket com `communications`; o primeiro texto
# entra como "Received" e a resposta do agente como "Sent". /api/resource devolve {"data": [...]}.
TICKET = "/api/method/helpdesk.helpdesk.doctype.hd_ticket.api"
RESPOSTAS = {
	("POST", f"{TICKET}.new"): {"message": {"name": "0042", "status": "Open", "status_category": "Open"}},
	("GET", f"{TICKET}.get_one"): {
		"message": {
			"name": "0042",
			"status": "Replied",
			"status_category": "Paused",
			"communications": [
				{"content": "<p>Aberto pelo app.</p>", "sent_or_received": "Received"},
				{"content": "<p>J&aacute; corrigimos, abra o app de novo.</p>", "sent_or_received": "Sent"},
			],
		}
	},
	("GET", "/api/resource/HD Ticket"): {
		"data": [{"name": "0042", "status_category": "Resolved"}, {"name": "0043", "status_category": "Open"}]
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

	def test_abre_o_ticket_com_assunto_e_descricao_pela_chave_de_api(self):
		self.assertEqual(self.adaptador.abrir("Nota travada", "<p>Texto</p>"), "0042")
		(pedido,) = HelpdeskDeTeste.recebidos
		self.assertEqual(pedido["caminho"], f"{TICKET}.new")
		self.assertEqual(pedido["autorizacao"], "token chave-ficticia:segredo-ficticio")
		self.assertEqual(pedido["corpo"], {"doc": {"subject": "Nota travada", "description": "<p>Texto</p>"}})

	def test_acompanha_situacao_e_so_as_respostas_da_equipe(self):
		self.assertEqual(
			self.adaptador.consultar("0042"),
			{"situacao": "Respondido", "respostas": ["Já corrigimos, abra o app de novo."]},
		)
		self.assertEqual(HelpdeskDeTeste.recebidos[0]["query"], {"name": ["0042"]})

	def test_situacao_de_varios_tickets_numa_chamada(self):
		self.assertEqual(self.adaptador.situacoes(["0042", "0043"]), {"0042": "Resolvido", "0043": "Aberto"})
		(pedido,) = HelpdeskDeTeste.recebidos
		self.assertEqual(json.loads(pedido["query"]["filters"][0]), [["name", "in", ["0042", "0043"]]])

	def test_helpdesk_fora_do_ar_explica_em_linguagem_simples(self):
		fora = helpdesk.HelpdeskFrappe("helpdesk", "http://127.0.0.1:9/", "chave-ficticia", "segredo-ficticio")
		with self.assertRaisesRegex(frappe.ValidationError, "Helpdesk não respondeu"):
			fora.abrir("Assunto", "<p>Texto</p>")

	def test_fora_do_simulado_sem_configuracao_recusa_e_diz_o_que_falta(self):
		frappe.db.set_single_value("Configuracao do Emissor", "ambiente", "Homologação")
		try:
			with self.assertRaisesRegex(frappe.ValidationError, "sem endereço ou chave de API"):
				helpdesk.adaptador()
		finally:
			frappe.db.rollback()
		self.assertIsInstance(helpdesk.adaptador(), helpdesk.Simulado)
