"""Auditor da trilha do Marco Civil (#73): fica entre o Grafana e o Loki.

Decreto 8.771/2016, art. 13, III: "inventário detalhado dos acessos aos registros", com o momento e a identidade
de quem acessou. Cada pedido do Grafana só chega ao Loki depois que o app grava o Evento de Auditoria em nome de
quem consultou (cabeçalho X-Grafana-User, ligado por send_user_header no Grafana). Qualquer falha recusa.

O X-Grafana-User só vale com o cabeçalho X-Auditor-Segredo igual a AUDITOR_SEGREDO, que só o datasource do
Grafana tem (deploy/trilha/datasource.yaml): na rede interna qualquer contêiner chega a esta porta. Sem
AUDITOR_SEGREDO configurado, recusa tudo.

Só biblioteca padrão. Variáveis: LOKI_URL, ROTA_URL, ROTA_TOKEN ("chave:segredo" do usuário Auditor da Trilha),
AUDITOR_SEGREDO, PORTA (padrão 3101).
"""

import hmac
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

METODO = "/api/method/rota.nucleo.trilha.registrar_consulta"


class Auditor(BaseHTTPRequestHandler):
	loki = os.environ.get("LOKI_URL", "http://loki:3100")
	rota = os.environ.get("ROTA_URL", "")
	token = os.environ.get("ROTA_TOKEN", "")
	segredo = os.environ.get("AUDITOR_SEGREDO", "")

	def do_GET(self):
		recebido = self.headers.get("X-Auditor-Segredo", "")
		if not self.segredo or not hmac.compare_digest(recebido.encode(), self.segredo.encode()):
			return self._recusar(403, "não veio do Grafana")
		usuario = self.headers.get("X-Grafana-User")
		if not usuario:
			return self._recusar(403, "sem X-Grafana-User")
		if not self._registrado(usuario):
			return self._recusar(403, "consulta não registrada")
		try:
			with urllib.request.urlopen(self.loki + self.path, timeout=60) as resposta:  # noqa: S310
				status, tipo, corpo = resposta.status, resposta.headers.get("Content-Type"), resposta.read()
		except urllib.error.HTTPError as erro:
			status, tipo, corpo = erro.code, erro.headers.get("Content-Type"), erro.read()
		except OSError:
			return self._recusar(502, "Loki não respondeu")
		self.send_response(status)
		self.send_header("Content-Type", tipo or "application/json")
		self.send_header("Content-Length", str(len(corpo)))
		self.end_headers()
		self.wfile.write(corpo)

	def _registrado(self, usuario):
		pedido = urllib.request.Request(
			self.rota + METODO,
			data=json.dumps({"usuario": usuario, "consulta": self.path}).encode(),
			headers={"Authorization": f"token {self.token}", "Content-Type": "application/json"},
			method="POST",
		)
		try:
			with urllib.request.urlopen(pedido, timeout=10) as resposta:  # noqa: S310
				return resposta.status == 200 and json.load(resposta).get("message", {}).get("permitido") is True
		except (OSError, ValueError):
			return False

	def _recusar(self, status, motivo):
		corpo = json.dumps({"erro": motivo}).encode()
		self.send_response(status)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(corpo)))
		self.end_headers()
		self.wfile.write(corpo)

	def log_message(self, *args):
		pass  # a consulta já fica no Evento de Auditoria; o log do contêiner não guarda outra cópia


if __name__ == "__main__":
	ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORTA", "3101"))), Auditor).serve_forever()  # noqa: S104
