"""OCR da DANFE (#69), adaptador real. Fala pelo SDK da OCI de verdade (assinatura, caminhos, JSON) com um Object
Storage e uma OCI Queue falsos locais; nenhuma chamada sai para a OCI.

O falso segue os modelos do SDK 2.195.1 (attribute_map de PreauthenticatedRequest, PutMessages e QueueStats) e a
documentação da OCI (Object Storage API 20160918, "Using Pre-Authenticated Requests"; Queue API 20210201): a URL
pré-assinada é o endpoint do Object Storage mais o accessUri, vale sem assinatura e só para o acesso pedido.
"""

import json
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import frappe
from frappe.tests import IntegrationTestCase

from rota.emissor.ocr import OcrOci
from rota.nucleo import adaptadores
from rota.nucleo.test_armazenamento import cliente_do_sdk

NS, BUCKET, FILA = "nsfalso", "ocr-fotos", "ocid1.queue.oc1..falsa"


class OciFalsa(BaseHTTPRequestHandler):
	objetos, pars, mensagens, assinaturas = {}, {}, [], []

	def do_POST(self):
		caminho = urlsplit(self.path).path
		corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
		self.assinaturas.append(self.headers.get("Authorization", ""))
		if caminho == f"/n/{NS}/b/{BUCKET}/p":
			token = f"par{len(self.pars)}"
			self.pars[token] = corpo
			return self._json(200, {
				"id": token, "name": corpo["name"], "objectName": corpo["objectName"], "accessType": corpo["accessType"],
				"timeExpires": corpo["timeExpires"], "timeCreated": datetime.now(UTC).isoformat(),
				"accessUri": f"/p/{token}/n/{NS}/b/{BUCKET}/o/{corpo['objectName']}",
			})  # fmt: skip
		if caminho == f"/20210201/queues/{FILA}/messages":
			self.mensagens.extend(m["content"] for m in corpo["messages"])
			return self._json(200, {"messages": [{"id": len(self.mensagens)} for _ in corpo["messages"]]})
		self._json(404, {"code": "NotFound", "message": caminho})

	def do_PUT(self):
		corpo = self.rfile.read(int(self.headers["Content-Length"]))
		if (objeto := self._pela_par("ObjectWrite")) is False:
			return self._json(403, {"code": "NotAuthorized"})
		self.objetos[objeto or self._objeto()] = corpo
		self._json(200, None)

	def do_GET(self):
		caminho = urlsplit(self.path).path
		if caminho.startswith("/p/"):
			if not (objeto := self._pela_par("ObjectRead")):
				return self._json(403, {"code": "NotAuthorized"})
			return self._bytes(200, self.objetos[objeto])
		if caminho == f"/n/{NS}/b/{BUCKET}":
			return self._json(200, {"name": BUCKET, "namespace": NS})
		if caminho == f"/20210201/queues/{FILA}/stats":
			stats = {"visibleMessages": len(self.mensagens), "inFlightMessages": 0}
			return self._json(200, {"queue": stats, "dlq": {"visibleMessages": 0, "inFlightMessages": 0}})
		self._json(404, {"code": "NotFound", "message": caminho})

	def do_DELETE(self):
		if self.objetos.pop(self._objeto(), None) is None:
			return self._json(404, {"code": "ObjectNotFound", "message": "not found"})
		self.send_response(204)
		self.end_headers()

	def _pela_par(self, acesso):
		"""None fora de /p/; False se a URL pré-assinada não vale para este acesso; o objeto se vale."""
		partes = urlsplit(self.path).path.split("/")
		if partes[1] != "p":
			return None
		par = self.pars.get(partes[2])
		if not par or par["accessType"] != acesso or datetime.fromisoformat(par["timeExpires"]) < datetime.now(UTC):
			return False
		return par["objectName"]

	def _objeto(self):
		caminho = urlsplit(self.path).path
		return unquote(caminho.split(f"/b/{BUCKET}/o/", 1)[1])

	def _json(self, status, corpo):
		self._bytes(status, json.dumps(corpo).encode() if corpo is not None else b"", "application/json")

	def _bytes(self, status, dados, tipo="application/octet-stream"):
		self.send_response(status)
		self.send_header("Content-Type", tipo)
		self.send_header("Content-Length", str(len(dados)))
		self.send_header("opc-request-id", "falso")
		self.end_headers()
		self.wfile.write(dados)

	def log_message(self, *args):
		pass


def http(metodo, url, corpo=None):
	"""Como o navegador ou o worker usam a URL pré-assinada: sem credencial nenhuma."""
	try:
		with urllib.request.urlopen(urllib.request.Request(url, data=corpo, method=metodo)) as resposta:
			return resposta.status, resposta.read()
	except urllib.error.HTTPError as e:
		return e.code, b""


class TestOcrOci(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), OciFalsa)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
		cls.addClassCleanup(cls.servidor.shutdown)

	def setUp(self):
		import oci

		for estado in (OciFalsa.objetos, OciFalsa.pars, OciFalsa.mensagens, OciFalsa.assinaturas):
			estado.clear()
		frappe.db.set_single_value(
			adaptadores.CONFIG,
			{"storage_namespace": NS, "ocr_bucket": BUCKET, "ocr_fila_ocid": FILA, "ocr_fila_endpoint": "falso"},
		)
		porta = self.servidor.server_port
		self.ocr = OcrOci(storage=cliente_do_sdk(porta), fila=cliente_do_sdk(porta, oci.queue.QueueClient))

	def test_url_de_envio_sobe_sem_credencial_e_so_serve_para_escrever(self):
		url = self.ocr.url_de_envio("ocr/a.jpg", "image/jpeg")

		self.assertEqual(http("PUT", url, b"\xff\xd8foto"), (200, b""))
		self.assertEqual(OciFalsa.objetos["ocr/a.jpg"], b"\xff\xd8foto")
		self.assertEqual(http("GET", url)[0], 403)  # quem tem a URL de envio não lê a foto
		par = next(iter(OciFalsa.pars.values()))
		self.assertEqual((par["objectName"], par["accessType"]), ("ocr/a.jpg", "ObjectWrite"))
		validade = datetime.fromisoformat(par["timeExpires"]) - datetime.now(UTC)
		self.assertTrue(timedelta(minutes=14) < validade <= timedelta(minutes=15))
		self.assertTrue(OciFalsa.assinaturas[-1].startswith("Signature "))

	def test_enfileirar_manda_a_mensagem_com_a_url_de_leitura_para_o_worker(self):
		self.ocr.guardar("ocr/b.pdf", b"%PDF escaneado", "application/pdf")
		mensagem = {"foto": "f1", "objeto": "ocr/b.pdf", "tipo": "application/pdf", "retorno": {"url": "u", "token": "t"}}

		self.assertIsNone(self.ocr.enfileirar(mensagem))  # o resultado volta depois, pelo worker

		recebida = json.loads(OciFalsa.mensagens[-1])
		self.assertEqual({k: recebida[k] for k in mensagem}, mensagem)
		self.assertEqual(http("GET", recebida["leitura"]), (200, b"%PDF escaneado"))
		self.assertEqual(http("PUT", recebida["leitura"], b"outra")[0], 403)

	def test_apagar_tira_do_bucket_e_tolera_o_que_ja_foi_apagado(self):
		self.ocr.guardar("ocr/c.jpg", b"foto", "image/jpeg")
		self.ocr.apagar("ocr/c.jpg")
		self.assertNotIn("ocr/c.jpg", OciFalsa.objetos)
		self.ocr.apagar("ocr/c.jpg")  # o ciclo de vida de 1 dia ou uma tentativa anterior já apagou

	def test_testar_confere_o_bucket_e_a_fila(self):
		self.ocr.enfileirar({"objeto": "ocr/d.jpg"})
		self.assertIn("(1 mensagens esperando)", self.ocr.testar())

	def test_pendencias_pedem_o_bucket_e_o_endpoint_da_fila(self):
		config = frappe._dict(ocr_bucket=None, ocr_fila_endpoint=None)
		self.assertEqual(len(OcrOci.pendencias(config)), 2)
		self.assertEqual(OcrOci.pendencias(frappe._dict(ocr_bucket="b", ocr_fila_endpoint="e")), [])
