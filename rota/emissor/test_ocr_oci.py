"""Leitor da DANFE (#69), adaptador real. Fala pelo SDK da OCI de verdade (assinatura, caminhos, JSON) com um Object
Storage e um Document Understanding falsos locais; nenhuma chamada sai para a OCI.

O falso segue os modelos do SDK 2.195.1 (attribute_map de PreauthenticatedRequest, AnalyzeDocumentDetails e
AnalyzeDocumentResult) e a documentação da OCI (Object Storage API 20160918, "Using Pre-Authenticated Requests"; Document
Understanding API 20221109): a URL pré-assinada é o endpoint do Object Storage mais o accessUri, vale sem assinatura e só
para o acesso pedido.
"""

import json
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

import frappe
from frappe.tests import IntegrationTestCase

from rota.emissor.ocr import OcrOci
from rota.nucleo import adaptadores
from rota.nucleo.test_armazenamento import cliente_do_sdk, config_falsa

NS, BUCKET, COMPARTIMENTO = "nsfalso", "ocr-fotos", "ocid1.compartment.oc1..falso"


class OciFalsa(BaseHTTPRequestHandler):
	objetos, pars, pedidos, assinaturas = {}, {}, [], []
	unidade, quedas = "PIXEL", 0  # quantas vezes o leitor responde 429 antes de ler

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
		if caminho == "/20221109/actions/analyzeDocument":
			self.pedidos.append(corpo)
			if type(self).quedas:
				type(self).quedas -= 1
				return self._json(429, {"code": "TooManyRequests", "message": "devagar"})
			if corpo["document"]["objectName"] not in self.objetos:
				return self._json(404, {"code": "NotAuthorizedOrNotFound", "message": "objeto"})
			cantos = [{"x": x, "y": y} for x, y in ((0.1, 0.2), (0.5, 0.2), (0.5, 0.25), (0.1, 0.25))]
			linha = {"text": "DANFE", "confidence": 0.99, "boundingPolygon": {"normalizedVertices": cantos}, "wordIndexes": [0]}
			largura, altura = (8.5, 11) if self.unidade == "INCH" else (1000, 2000)
			pagina = {"pageNumber": 1, "dimensions": {"width": largura, "height": altura, "unit": self.unidade}, "lines": [linha]}
			return self._json(200, {"documentMetadata": {"pageCount": 1, "mimeType": "image/jpeg"}, "pages": [pagina]})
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
			return self._json(200, {"name": BUCKET, "namespace": NS, "compartmentId": COMPARTIMENTO})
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
	"""Como o navegador usa a URL pré-assinada: sem credencial nenhuma."""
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

		for estado in (OciFalsa.objetos, OciFalsa.pars, OciFalsa.pedidos, OciFalsa.assinaturas):
			estado.clear()
		OciFalsa.unidade, OciFalsa.quedas = "PIXEL", 0
		frappe.db.set_single_value(
			adaptadores.CONFIG,
			{"storage_namespace": NS, "ocr_bucket": BUCKET},
		)
		porta = self.servidor.server_port
		self.ocr = OcrOci(storage=cliente_do_sdk(porta), leitor=cliente_do_sdk(porta, oci.ai_document.AIServiceDocumentClient))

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

	def test_a_url_de_envio_e_um_endereco_https_que_o_navegador_aceita(self):
		"""O falso local tem endereço pronto; o da Oracle sai da região, por um modelo que o SDK precisa resolver."""
		import oci

		storage = oci.object_storage.ObjectStorageClient(config_falsa())
		par = frappe._dict(data=frappe._dict(access_uri=f"/p/abc-DEF_1/n/{NS}/b/{BUCKET}/o/ocr/a.jpg"))
		with patch.object(storage, "create_preauthenticated_request", return_value=par):
			url = OcrOci(storage=storage).url_de_envio("ocr/a.jpg", "image/jpeg")
		self.assertRegex(url, r"^https://[a-z0-9.-]+/[A-Za-z0-9/._~%-]+$")
		self.assertEqual(url, f"https://objectstorage.sa-saopaulo-1.oraclecloud.com/p/abc-DEF_1/n/{NS}/b/{BUCKET}/o/ocr/a.jpg")

	def test_o_leitor_le_o_arquivo_no_bucket_e_devolve_as_linhas_em_pixels(self):
		self.ocr.guardar("ocr/b.jpg", b"foto", "image/jpeg")
		[pagina] = self.ocr._paginas("ocr/b.jpg")
		self.assertEqual((pagina["largura"], pagina["altura"]), (1000, 2000))
		self.assertEqual(pagina["linhas"], [{"texto": "DANFE", "confianca": 0.99, "caixa": [[100, 400], [500, 400], [500, 500], [100, 500]]}])
		pedido = OciFalsa.pedidos[-1]
		self.assertEqual(pedido["document"], {"source": "OBJECT_STORAGE", "namespaceName": NS, "bucketName": BUCKET, "objectName": "ocr/b.jpg"})
		self.assertEqual((pedido["compartmentId"], pedido["language"]), (COMPARTIMENTO, "POR"))
		self.assertEqual([f["featureType"] for f in pedido["features"]], ["TEXT_EXTRACTION"])

	def test_o_pdf_volta_em_polegadas_e_vira_pixels(self):
		self.ocr.guardar("ocr/c.pdf", b"%PDF escaneado", "application/pdf")
		OciFalsa.unidade = "INCH"
		[pagina] = self.ocr._paginas("ocr/c.pdf")
		self.assertEqual((pagina["largura"], pagina["altura"]), (1700, 2200))
		self.assertAlmostEqual(pagina["linhas"][0]["caixa"][1][0], 850)

	def test_muitos_pedidos_espera_e_tenta_de_novo(self):
		import oci

		self.ocr.guardar("ocr/d.jpg", b"foto", "image/jpeg")
		OciFalsa.quedas = 2
		self.ocr.leitor.retry_strategy = oci.retry.RetryStrategyBuilder(retry_base_sleep_time_seconds=0.01).get_retry_strategy()
		self.assertEqual(len(self.ocr._paginas("ocr/d.jpg")), 1)
		self.assertEqual(len(OciFalsa.pedidos), 3)

	def test_apagar_tira_do_bucket_e_tolera_o_que_ja_foi_apagado(self):
		self.ocr.guardar("ocr/c.jpg", b"foto", "image/jpeg")
		self.ocr.apagar("ocr/c.jpg")
		self.assertNotIn("ocr/c.jpg", OciFalsa.objetos)
		self.ocr.apagar("ocr/c.jpg")  # o ciclo de vida de 1 dia ou uma tentativa anterior já apagou

	def test_testar_le_uma_imagem_de_verdade_e_apaga(self):
		self.assertIn("leu a imagem de teste: DANFE", self.ocr.testar())
		self.assertEqual(OciFalsa.objetos, {})

	def test_pendencias_pedem_o_bucket(self):
		self.assertEqual(len(OcrOci.pendencias(frappe._dict(ocr_bucket=None))), 1)
		self.assertEqual(OcrOci.pendencias(frappe._dict(ocr_bucket="b")), [])
