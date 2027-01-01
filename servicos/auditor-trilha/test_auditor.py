"""O auditor com um app e um Loki falsos locais: nada chega ao Loki sem o Evento de Auditoria gravado."""

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from auditor import METODO, Auditor


def servidor(handler):
	s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
	threading.Thread(target=s.serve_forever, daemon=True).start()
	return s


class AppFalso(BaseHTTPRequestHandler):
	pedidos, permitir = [], True

	def do_POST(self):
		corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
		AppFalso.pedidos.append((self.path, self.headers["Authorization"], corpo))
		# Como o Frappe responde a um método whitelisted: {"message": ...}, ou 403 no PermissionError.
		status, resposta = (200, {"message": {"permitido": True}}) if self.permitir else (403, {"exc_type": "PermissionError"})
		dados = json.dumps(resposta).encode()
		self.send_response(status)
		self.send_header("Content-Length", str(len(dados)))
		self.end_headers()
		self.wfile.write(dados)

	def log_message(self, *args):
		pass


class LokiFalso(BaseHTTPRequestHandler):
	pedidos = []

	def do_GET(self):
		LokiFalso.pedidos.append(self.path)
		dados = b'{"status":"success","data":{"resultType":"streams","result":[]}}'
		self.send_response(200)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(dados)))
		self.end_headers()
		self.wfile.write(dados)

	def log_message(self, *args):
		pass


class TestAuditor(unittest.TestCase):
	CONSULTA = "/loki/api/v1/query_range?query=%7Bapp%3D%22rota%22%7D&limit=10"

	@classmethod
	def setUpClass(cls):
		cls.app, cls.loki = servidor(AppFalso), servidor(LokiFalso)
		Auditor.rota, Auditor.token = f"http://127.0.0.1:{cls.app.server_port}", "chave:segredo"
		Auditor.loki = f"http://127.0.0.1:{cls.loki.server_port}"
		Auditor.segredo = "segredo-do-grafana"
		cls.auditor = servidor(Auditor)

	@classmethod
	def tearDownClass(cls):
		for s in (cls.auditor, cls.app, cls.loki):
			s.shutdown()

	def setUp(self):
		AppFalso.pedidos.clear()
		LokiFalso.pedidos.clear()
		AppFalso.permitir = True

	def pedir(self, cabecalhos=None, segredo="segredo-do-grafana"):
		url = f"http://127.0.0.1:{self.auditor.server_port}{self.CONSULTA}"
		cabecalhos = {**(cabecalhos or {}), **({"X-Auditor-Segredo": segredo} if segredo is not None else {})}
		try:
			with urllib.request.urlopen(urllib.request.Request(url, headers=cabecalhos)) as r:
				return r.status, json.load(r)
		except urllib.error.HTTPError as erro:
			return erro.code, json.load(erro)

	def test_consulta_registrada_no_app_chega_ao_loki(self):
		status, corpo = self.pedir({"X-Grafana-User": "juridico@exemplo.test"})

		self.assertEqual((status, corpo["status"]), (200, "success"))
		self.assertEqual(AppFalso.pedidos, [(METODO, "token chave:segredo", {"usuario": "juridico@exemplo.test", "consulta": self.CONSULTA})])
		self.assertEqual(LokiFalso.pedidos, [self.CONSULTA])

	def test_sem_usuario_do_grafana_nao_consulta(self):
		self.assertEqual(self.pedir()[0], 403)
		self.assertEqual((AppFalso.pedidos, LokiFalso.pedidos), ([], []))

	def test_quem_nao_e_o_grafana_nao_consulta(self):
		# Na rede interna, qualquer contêiner pode mandar X-Grafana-User; só o Grafana tem o segredo.
		for segredo in (None, "", "chute"):
			self.assertEqual(self.pedir({"X-Grafana-User": "juridico@exemplo.test"}, segredo=segredo)[0], 403)
		self.assertEqual((AppFalso.pedidos, LokiFalso.pedidos), ([], []))

	def test_sem_segredo_configurado_recusa_tudo(self):
		Auditor.segredo = ""
		try:
			self.assertEqual(self.pedir({"X-Grafana-User": "juridico@exemplo.test"}, segredo="")[0], 403)
		finally:
			Auditor.segredo = "segredo-do-grafana"
		self.assertEqual((AppFalso.pedidos, LokiFalso.pedidos), ([], []))

	def test_app_recusa_e_nada_chega_ao_loki(self):
		AppFalso.permitir = False
		self.assertEqual(self.pedir({"X-Grafana-User": "curioso@exemplo.test"})[0], 403)
		self.assertEqual(LokiFalso.pedidos, [])

	def test_app_fora_do_ar_recusa(self):
		rota = Auditor.rota
		Auditor.rota = "http://127.0.0.1:9"  # porta discard: ninguém escuta
		try:
			self.assertEqual(self.pedir({"X-Grafana-User": "juridico@exemplo.test"})[0], 403)
		finally:
			Auditor.rota = rota
		self.assertEqual(LokiFalso.pedidos, [])


if __name__ == "__main__":
	unittest.main()
