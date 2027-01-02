"""WhatsApp como canal opcional (#76): desligado de início; ligado, é o canal preferido de quem aceitou, com
e-mail de reserva. No Simulado (o mesmo falso dos testes), a mensagem vira um WhatsApp Simulado.
"""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.password import set_encrypted_password

from rota.nucleo import adaptadores, entrar, whatsapp
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import pendencias
from rota.nucleo.test_entrar import Login

CONFIG = adaptadores.CONFIG
CELULAR = "61977770076"


class TestCodigoPorWhatsApp(Login):
	def setUp(self):
		super().setUp()
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		self.chamar(
			"entrar", cpf=self.cpf, codigo=self.codigo_recebido()
		)  # a Pessoa nasce no primeiro acesso
		frappe.db.rollback()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.cpf})
		frappe.get_doc(
			{
				"doctype": "Caminhoneiro",
				"pessoa": pessoa,
				"cpf": self.cpf,
				"celular": CELULAR,
				"whatsapp_aceito": 1,
			}
		).insert(ignore_permissions=True)
		frappe.db.delete("E-mail Simulado", {"destino": self.email})
		frappe.db.delete("Codigo de Acesso", {"cpf": self.cpf})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição HTTP lê em outra conexão

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Caminhoneiro", {"cpf": self.cpf})
		frappe.db.delete("WhatsApp Simulado", {"numero": CELULAR})
		frappe.db.set_single_value(CONFIG, "whatsapp_ativo", 0)
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	def ligar(self):
		frappe.db.set_single_value(CONFIG, "whatsapp_ativo", 1)
		frappe.db.commit()  # nosemgrep

	def whatsapps(self):
		frappe.db.rollback()
		return frappe.get_all("WhatsApp Simulado", {"numero": CELULAR}, pluck="texto")

	def emails_recebidos(self):
		frappe.db.rollback()
		return frappe.get_all("E-mail Simulado", {"destino": self.email}, pluck="texto")

	def test_desligado_o_codigo_vai_por_email(self):
		resposta = self.chamar("pedir_codigo", cpf=self.cpf)
		self.assertEqual(resposta.status_code, 200)
		self.assertEqual(len(self.emails_recebidos()), 1)
		self.assertEqual(self.whatsapps(), [])

	def test_ligado_o_codigo_vai_por_whatsapp_e_entra(self):
		self.ligar()
		resposta = self.chamar("pedir_codigo", cpf=self.cpf)
		self.assertEqual(resposta.json["message"], {"enviado": True})
		self.assertEqual(self.emails_recebidos(), [])
		(texto,) = self.whatsapps()
		codigo = re.search(r"\b(\d{6})\b", texto).group(1)
		self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo=codigo).status_code, 200)

	def test_falha_no_whatsapp_cai_no_email(self):
		self.ligar()
		adaptadores.escolher_resposta("whatsapp", "Falha no envio")
		frappe.db.commit()  # nosemgrep
		resposta = self.chamar("pedir_codigo", cpf=self.cpf)
		self.assertEqual(resposta.status_code, 200)
		self.assertNotIn(
			"_server_messages", resposta.json, "a falha do WhatsApp não aparece como erro na tela"
		)
		self.assertEqual(self.whatsapps(), [])
		self.assertEqual(len(self.emails_recebidos()), 1)
		self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido()).status_code, 200)

	def test_sem_aceite_do_caminhoneiro_vai_por_email(self):
		self.ligar()
		frappe.db.set_value("Caminhoneiro", {"cpf": self.cpf}, "whatsapp_aceito", 0)
		frappe.db.commit()  # nosemgrep
		self.chamar("pedir_codigo", cpf=self.cpf)
		self.assertEqual(len(self.emails_recebidos()), 1)
		self.assertEqual(self.whatsapps(), [])

	def test_codigo_do_aparelho_novo_e_da_retomada_fica_no_email(self):
		# Quem tomou a conta pode ter trocado o celular: a prova de dono segue pelo e-mail.
		self.ligar()
		entrar.enviar_codigo(self.cpf, self.email, entrar.APARELHO, "chave-ficticia")
		frappe.db.commit()  # nosemgrep
		self.assertEqual(len(self.emails_recebidos()), 1)
		self.assertEqual(self.whatsapps(), [])


# Respostas montadas à mão a partir dos exemplos da documentação da Meta (Cloud API), sem chamar a Meta.
NUMERO_ID = "106540352242922"
ENVIADA = {
	"messaging_product": "whatsapp",
	"contacts": [{"input": "5561977770076", "wa_id": "5561977770076"}],
	"messages": [{"id": "wamid.FICTICIO"}],
}
NUMERO = {
	"display_phone_number": "556130000076",
	"verified_name": "Bom Trecho",
	"quality_rating": "GREEN",
	"id": NUMERO_ID,
}
ERRO = {
	"error": {
		"message": "(#132001) Template name does not exist in the translation",
		"type": "OAuthException",
		"code": 132001,
		"error_data": {
			"messaging_product": "whatsapp",
			"details": "template name (codigo_bt) does not exist in pt_BR for 5561977770076",
		},
		"fbtrace_id": "FICTICIO",
	}
}


class MetaDeTeste(BaseHTTPRequestHandler):
	recebidos = []
	recusar = False

	def do_GET(self):
		self._responder("GET")

	def do_POST(self):
		self._responder("POST")

	def _responder(self, metodo):
		corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
		tipo = self.headers.get("Content-Type") or ""
		self.recebidos.append(
			{
				"metodo": metodo,
				"caminho": self.path,
				"autorizacao": self.headers.get("Authorization"),
				"corpo": json.loads(corpo) if "json" in tipo else corpo,
			}
		)
		if self.recusar:
			status, resposta = 400, ERRO
		else:
			status, resposta = (
				200,
				{
					("GET", f"/{NUMERO_ID}"): NUMERO,
					("POST", f"/{NUMERO_ID}/messages"): ENVIADA,
					("POST", f"/{NUMERO_ID}/media"): {"id": f"midia-{len(self.recebidos)}"},
				}.get((metodo, self.path.split("?")[0])),
			)
		self.send_response(status if resposta else 404)
		self.send_header("Content-Type", "application/json")
		self.end_headers()
		self.wfile.write(json.dumps(resposta or {}).encode())

	def log_message(self, *args):
		pass


class TestCloudApi(IntegrationTestCase):
	"""O adaptador real contra um servidor local que responde como a Cloud API: nada sai para a Meta."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), MetaDeTeste)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
		cls.url = f"http://127.0.0.1:{cls.servidor.server_port}"

	@classmethod
	def tearDownClass(cls):
		cls.servidor.shutdown()
		super().tearDownClass()

	def setUp(self):
		MetaDeTeste.recebidos, MetaDeTeste.recusar = [], False
		for campo, valor in {
			"whatsapp_numero_id": NUMERO_ID,
			"whatsapp_modelo_codigo": "codigo_bt",
			"whatsapp_modelo_lembrete": "lembrete_mdfe_bt",
			"whatsapp_modelo_aviso": "aviso_bt",
			"whatsapp_modelo_documento": "documento_bt",
		}.items():
			frappe.db.set_single_value(CONFIG, campo, valor)
		set_encrypted_password(CONFIG, CONFIG, "token-ficticio", "whatsapp_token")
		self.meta = whatsapp.CloudApi("whatsapp", self.url)

	def tearDown(self):
		frappe.db.rollback()

	def test_codigo_vai_no_modelo_de_autenticacao_com_o_botao_de_copiar(self):
		self.meta.enviar("61977770076", "Seu código é 123456.", (), whatsapp.CODIGO, ["123456"])
		(pedido,) = MetaDeTeste.recebidos
		self.assertEqual(pedido["caminho"], f"/{NUMERO_ID}/messages")
		self.assertEqual(pedido["autorizacao"], "Bearer token-ficticio")
		self.assertEqual(
			pedido["corpo"],
			{
				"messaging_product": "whatsapp",
				"recipient_type": "individual",
				"to": "5561977770076",
				"type": "template",
				"template": {
					"name": "codigo_bt",
					"language": {"code": "pt_BR"},
					"components": [
						{"type": "body", "parameters": [{"type": "text", "text": "123456"}]},
						{
							"type": "button",
							"sub_type": "url",
							"index": "0",
							"parameters": [{"type": "text", "text": "123456"}],
						},
					],
				},
			},
		)

	def test_lembrete_vai_no_modelo_com_origem_destino_e_placa(self):
		self.meta.enviar("61977770076", "texto", (), whatsapp.LEMBRETE, ["GOIANIA", "BRASILIA", "ABC1D23"])
		template = MetaDeTeste.recebidos[0]["corpo"]["template"]
		self.assertEqual(template["name"], "lembrete_mdfe_bt")
		self.assertEqual(
			[p["text"] for p in template["components"][0]["parameters"]], ["GOIANIA", "BRASILIA", "ABC1D23"]
		)

	def test_aviso_leva_o_texto_numa_linha_so(self):
		self.meta.enviar("61977770076", "Linha um.\nLinha     dois.")
		template = MetaDeTeste.recebidos[0]["corpo"]["template"]
		self.assertEqual(template["name"], "aviso_bt")
		self.assertEqual(
			template["components"],
			[{"type": "body", "parameters": [{"type": "text", "text": "Linha um. Linha dois."}]}],
		)

	def test_pdfs_sobem_como_midia_e_cada_um_vai_no_modelo_de_documento(self):
		self.meta.enviar(
			"61977770076", "Documentos da viagem.", [("cte.pdf", b"%PDF-1.4 a"), ("mdfe.pdf", b"%PDF-1.4 b")]
		)
		subida, envio, subida2, envio2 = MetaDeTeste.recebidos
		self.assertEqual(subida["caminho"], f"/{NUMERO_ID}/media")
		self.assertIn(b'name="messaging_product"', subida["corpo"])
		self.assertIn(b'filename="cte.pdf"', subida["corpo"])
		self.assertIn(b"application/pdf", subida["corpo"])
		self.assertEqual(subida2["caminho"], f"/{NUMERO_ID}/media")
		template = envio["corpo"]["template"]
		self.assertEqual(template["name"], "documento_bt")
		self.assertEqual(
			template["components"],
			[
				{
					"type": "header",
					"parameters": [
						{"type": "document", "document": {"id": "midia-1", "filename": "cte.pdf"}}
					],
				},
				{"type": "body", "parameters": [{"type": "text", "text": "Documentos da viagem."}]},
			],
		)
		self.assertEqual(
			envio2["corpo"]["template"]["components"][0]["parameters"][0]["document"]["filename"], "mdfe.pdf"
		)

	def test_recusa_da_meta_vira_mensagem_simples_e_o_detalhe_vai_ao_error_log(self):
		MetaDeTeste.recusar = True
		with self.assertRaisesRegex(frappe.ValidationError, "Não conseguimos enviar pelo WhatsApp"):
			self.meta.enviar("61977770076", "texto", (), whatsapp.CODIGO, ["123456"])
		ultimo = frappe.get_last_doc("Error Log", {"error": ["like", "%132001%"]})  # outro teste, com o relógio adiantado, grava um 403 mais novo
		self.assertIn("132001", ultimo.error)
		self.assertIn("FICTICIO", ultimo.error)  # o fbtrace_id, para o suporte da Meta
		self.assertNotIn("61977770076", ultimo.error)  # o corpo da Meta pode trazer o celular (revisão de padrões C)

	def test_meta_fora_do_ar_vira_mensagem_simples(self):
		fora = whatsapp.CloudApi("whatsapp", "http://127.0.0.1:9")
		with self.assertRaisesRegex(frappe.ValidationError, "Não conseguimos enviar pelo WhatsApp"):
			fora.enviar("61977770076", "texto")

	def test_modelo_sem_nome_no_desk_recusa_antes_de_chamar(self):
		frappe.db.set_single_value(CONFIG, "whatsapp_modelo_lembrete", None)
		with self.assertRaisesRegex(frappe.ValidationError, "modelo"):
			self.meta.enviar("61977770076", "texto", (), whatsapp.LEMBRETE, ["A", "B", "C"])
		self.assertEqual(MetaDeTeste.recebidos, [])

	def test_testar_conexao_le_o_numero_da_conta(self):
		self.assertIn("Bom Trecho", self.meta.testar())
		self.assertEqual(MetaDeTeste.recebidos[0]["metodo"], "GET")

	def test_fora_do_simulado_o_que_falta_aparece_so_com_o_canal_ligado(self):
		config = frappe.get_doc(CONFIG)
		config.whatsapp_modelo_codigo = None
		config.whatsapp_ativo = 0
		self.assertFalse([p for p in pendencias(config, "Produção") if p["item"].startswith("WhatsApp")])
		config.whatsapp_ativo = 1
		faltas = [p["item"] for p in pendencias(config, "Produção") if p["item"].startswith("WhatsApp")]
		self.assertEqual(faltas, ["WhatsApp: Modelo do código de acesso"])
