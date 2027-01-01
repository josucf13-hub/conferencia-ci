"""Guarda legal (#67). O adaptador real fala com um Object Storage falso local pelo SDK da OCI de verdade
(assinatura das requisições, cabeçalhos, JSON das respostas); o Simulado é o falso do modo Simulado.

O falso segue a API da OCI (docs.oracle.com, Object Storage API 20160918 e "Using Retention Rules", conferido em
23/12/2026): PutObject com If-None-Match: * falha se o objeto existe; opc-content-sha256 errado dá 400;
opc-meta-* volta no HeadObject; GetBucket traz kmsKeyId; ListRetentionRules traz duration e timeRuleLocked.
O código 412 do objeto existente é suposição: o adaptador não depende dele.
"""

import base64
import gzip
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import frappe
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date

from rota.nucleo import adaptadores, armazenamento, auditoria
from rota.nucleo.armazenamento import ObjectStorage

NS, BUCKET = "nsfalso", "guarda-legal"


class ObjectStorageFalso(BaseHTTPRequestHandler):
	objetos = {}  # nome -> (corpo, metadados)
	bucket = {"name": BUCKET, "namespace": NS, "kmsKeyId": "ocid1.key.oc1..falsa"}
	regras = [{"id": "r1", "displayName": "guarda", "duration": {"timeAmount": 7, "timeUnit": "YEARS"},
			   "timeRuleLocked": "2026-12-01T00:00:00Z", "etag": "e1"}]  # fmt: skip
	assinaturas = []

	def do_PUT(self):
		nome = self._objeto()
		corpo = self.rfile.read(int(self.headers["Content-Length"]))
		self.assinaturas.append(self.headers.get("Authorization", ""))
		if (
			self.headers.get("opc-content-sha256")
			!= base64.b64encode(hashlib.sha256(corpo).digest()).decode()
		):
			return self._json(400, {"code": "InvalidParameter", "message": "Unmatched Content SHA256"})
		if self.headers.get("If-None-Match") == "*" and nome in self.objetos:
			return self._json(412, {"code": "IfNoneMatchFailed", "message": "The object already exists"})
		meta = {k.lower(): v for k, v in self.headers.items() if k.lower().startswith("opc-meta-")}
		self.objetos[nome] = (corpo, meta)
		self._json(200, None)

	def do_HEAD(self):
		nome = self._objeto()
		if nome not in self.objetos:
			self.send_response(404)
			self.end_headers()
			return
		self.send_response(200)
		for k, v in self.objetos[nome][1].items():
			self.send_header(k, v)
		self.send_header("Content-Length", str(len(self.objetos[nome][0])))
		self.end_headers()

	def do_GET(self):
		caminho = urlsplit(self.path).path
		if caminho == f"/n/{NS}/b/{BUCKET}":
			return self._json(200, self.bucket)
		if caminho == f"/n/{NS}/b/{BUCKET}/retentionRules":
			return self._json(200, {"items": self.regras})
		self._json(404, {"code": "NotFound", "message": caminho})

	def _objeto(self):
		prefixo = f"/n/{NS}/b/{BUCKET}/o/"
		return unquote(urlsplit(self.path).path.removeprefix(prefixo))

	def _json(self, status, corpo):
		dados = json.dumps(corpo).encode() if corpo is not None else b""
		self.send_response(status)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(dados)))
		self.send_header("opc-request-id", "falso")
		self.end_headers()
		self.wfile.write(dados)

	def log_message(self, *args):
		pass


def config_falsa():
	"""Configuração do SDK da OCI com uma chave RSA fictícia gerada aqui."""
	chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	pem = chave.private_bytes(
		serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
	)
	return {
		"tenancy": "ocid1.tenancy.oc1..falsa",
		"user": "ocid1.user.oc1..falso",
		"fingerprint": ":".join(["aa"] * 16),
		"key_content": pem.decode(),
		"region": "sa-saopaulo-1",
	}


def cliente_do_sdk(porta, classe=None):
	"""O cliente de verdade do SDK (ObjectStorageClient, se não disser outro), assinando com a chave fictícia."""
	import oci

	return (classe or oci.object_storage.ObjectStorageClient)(
		config_falsa(), service_endpoint=f"http://127.0.0.1:{porta}", retry_strategy=oci.retry.NoneRetryStrategy(),
	)  # fmt: skip


class TestObjectStorage(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), ObjectStorageFalso)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
		cls.addClassCleanup(cls.servidor.shutdown)

	def setUp(self):
		ObjectStorageFalso.objetos.clear()
		frappe.db.set_single_value(adaptadores.CONFIG, {"storage_namespace": NS, "storage_bucket": BUCKET})
		self.adaptador = ObjectStorage(cliente=cliente_do_sdk(self.servidor.server_port))

	def test_guarda_uma_vez_com_sha256_conferido_pelo_storage(self):
		conteudo = gzip.compress(b"<cteProc/>", mtime=0)
		sha = self.adaptador.guardar("dfe/2026/12/chave.xml.gz", conteudo, {"guardar-ate": "2032-12-31"})

		self.assertEqual(sha, hashlib.sha256(conteudo).hexdigest())
		corpo, meta = ObjectStorageFalso.objetos["dfe/2026/12/chave.xml.gz"]
		self.assertEqual(corpo, conteudo)
		self.assertEqual(meta, {"opc-meta-sha256": sha, "opc-meta-guardar-ate": "2032-12-31"})
		self.assertTrue(ObjectStorageFalso.assinaturas[-1].startswith("Signature "))

	def test_mesmo_conteudo_de_novo_vale_e_outro_conteudo_e_recusado(self):
		self.adaptador.guardar("dfe/a.xml.gz", b"um", {})
		self.adaptador.guardar("dfe/a.xml.gz", b"um", {})  # o job repetiu depois de uma falha no banco

		with self.assertRaisesRegex(frappe.ValidationError, "não troca arquivo guardado"):
			self.adaptador.guardar("dfe/a.xml.gz", b"outro", {})
		self.assertEqual(ObjectStorageFalso.objetos["dfe/a.xml.gz"][0], b"um")

	def test_testar_confere_cifra_do_vault_e_bloqueio_de_apagar(self):
		self.assertIn("bloqueio de apagar", self.adaptador.testar())

		regras, bucket = ObjectStorageFalso.regras, ObjectStorageFalso.bucket
		try:
			ObjectStorageFalso.regras = [{**regras[0], "timeRuleLocked": None}]
			ObjectStorageFalso.bucket = {**bucket, "kmsKeyId": None}
			with self.assertRaisesRegex(
				frappe.ValidationError, "OCI Vault.*regra de retenção travada de 7 anos"
			):
				self.adaptador.testar()
			ObjectStorageFalso.regras = [{**regras[0], "timeRuleLocked": "2099-01-01T00:00:00Z"}]
			with self.assertRaisesRegex(frappe.ValidationError, "retenção travada"):
				self.adaptador.testar()  # trava agendada ainda não vale
			ObjectStorageFalso.regras = [{**regras[0], "duration": {"timeAmount": 5, "timeUnit": "YEARS"}}]
			ObjectStorageFalso.bucket = bucket
			with self.assertRaisesRegex(frappe.ValidationError, "retenção travada"):
				self.adaptador.testar()
		finally:
			ObjectStorageFalso.regras, ObjectStorageFalso.bucket = regras, bucket


class TestHashDoDiaCopiado(IntegrationTestCase):
	"""No Simulado o bucket é o Arquivo Guardado Simulado, que só aceita inclusão."""

	def tearDown(self):
		frappe.db.rollback()

	def ontem(self):
		with self.freeze_time(add_to_date(frappe.utils.getdate(), hours=-1)):
			return auditoria.registrar("Teste da guarda")

	def test_dia_fechado_vai_para_o_bucket_e_falha_sai_na_proxima_rodada(self):
		frappe.db.sql(
			"update `tabHash do Dia` set copiado_em = now() where copiado_em is null"
		)  # dias de outros testes
		ultimo = self.ontem()
		dia = str(ultimo.momento.date())
		nome = f"auditoria/hash-do-dia/{dia}.json"
		if frappe.db.exists("Hash do Dia", dia):  # outro teste já fechou ontem
			frappe.db.set_value("Hash do Dia", dia, "copiado_em", None)

		adaptadores.escolher_resposta("armazenamento", "Sem resposta")
		auditoria.fechar_dias()
		self.assertTrue(frappe.db.exists("Hash do Dia", dia))  # o dia fecha no banco mesmo sem a cópia
		self.assertIsNone(frappe.db.get_value("Hash do Dia", dia, "copiado_em"))

		auditoria.fechar_dias()
		hash_do_dia = frappe.db.get_value("Hash do Dia", dia, "hash")
		guardado = json.loads(
			base64.b64decode(frappe.db.get_value("Arquivo Guardado Simulado", nome, "conteudo"))
		)
		self.assertEqual(guardado["hash"], hash_do_dia)
		self.assertTrue(frappe.db.get_value("Hash do Dia", dia, "copiado_em"))
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Arquivo Guardado Simulado", nome, ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "não troca"):
			armazenamento.guardar(nome, b"outro conteudo")
