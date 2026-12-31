import json
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import plano

# Respostas no formato da API v3 do Asaas (docs.asaas.com/reference, conferido em 23/12/2026):
# criar cliente e assinatura devolvem o objeto com `id` (cus_..., sub_...); a lista de cobranças de uma
# assinatura vem em {"object": "list", "data": [...]} com id, status, dueDate, value, invoiceUrl e billingType.
# A devolução do boleto (reference/refund-bank-slip) devolve só {"requestUrl": ...}.
COBRANCA = {
	"object": "payment", "id": "pay_ficticio_1", "subscription": "sub_ficticio_1", "status": "PENDING",
	"dueDate": "2027-01-07", "value": 11.11, "invoiceUrl": "https://www.asaas.com/i/ficticio", "deleted": False,
	"billingType": "UNDEFINED",
}  # fmt: skip
RESPOSTAS = {
	("GET", "/v3/customers"): {"object": "list", "hasMore": False, "totalCount": 0, "data": []},
	("POST", "/v3/customers"): {"object": "customer", "id": "cus_ficticio_1"},
	# Listar assinaturas (reference/listar-assinaturas): nenhuma ativa com a referência.
	("GET", "/v3/subscriptions"): {"object": "list", "hasMore": False, "totalCount": 0, "data": []},
	("POST", "/v3/subscriptions"): {"object": "subscription", "id": "sub_ficticio_1", "status": "ACTIVE"},
	("GET", "/v3/subscriptions/sub_ficticio_1/payments"): {
		"object": "list", "hasMore": False, "totalCount": 1, "limit": 10, "offset": 0, "data": [COBRANCA]
	},
	("PUT", "/v3/subscriptions/sub_ficticio_1"): {"object": "subscription", "id": "sub_ficticio_1"},
	("DELETE", "/v3/subscriptions/sub_ficticio_1"): {"deleted": True, "id": "sub_ficticio_1"},
	("POST", "/v3/payments/pay_ficticio_1/refund"): {**COBRANCA, "status": "REFUND_REQUESTED"},
	("POST", "/v3/payments/pay_ficticio_1/bankSlip/refund"): {
		"requestUrl": "https://sandbox.asaas.com/solicitar-estorno/ficticio1"
	},
	("POST", "/v3/subscriptions/sub_ficticio_1/invoiceSettings"): {"municipalServiceCode": "01.07"},
	# Cobrança avulsa (reference/criar-nova-cobranca): o mesmo objeto payment, com subscription null.
	("POST", "/v3/payments"): {
		**COBRANCA, "id": "pay_ficticio_avulsa", "subscription": None, "value": 2.22, "dueDate": "2027-01-07",
		"invoiceUrl": "https://www.asaas.com/i/ficticio-avulsa",
	},
}


class AsaasDeTeste(BaseHTTPRequestHandler):
	recebidos = []
	falhas = []  # (método, caminho) que respondem 500 uma vez

	def do_GET(self):
		self._responder("GET")

	def do_POST(self):
		self._responder("POST")

	def do_PUT(self):
		self._responder("PUT")

	def do_DELETE(self):
		self._responder("DELETE")

	def _responder(self, metodo):
		url = urlsplit(self.path)
		corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
		self.recebidos.append(
			{
				"metodo": metodo, "caminho": url.path, "query": parse_qs(url.query),
				"chave": self.headers.get("access_token"), "agente": self.headers.get("User-Agent"),
				"corpo": json.loads(corpo) if corpo else None,
			}
		)  # fmt: skip
		resposta = RESPOSTAS.get((metodo, url.path))
		if (metodo, url.path) in self.falhas:
			self.falhas.remove((metodo, url.path))
			resposta = None
		self.send_response(200 if resposta else 400)
		self.send_header("Content-Type", "application/json")
		self.end_headers()
		self.wfile.write(json.dumps(resposta or {"errors": [{"code": "invalid", "description": "Erro"}]}).encode())

	def log_message(self, *args):
		pass


_servidor = None


def asaas_local():
	"""O adaptador real apontado para o Asaas falso local, ligado uma vez por processo de teste."""
	global _servidor
	if not _servidor:
		_servidor = ThreadingHTTPServer(("127.0.0.1", 0), AsaasDeTeste)
		threading.Thread(target=_servidor.serve_forever, daemon=True).start()
	AsaasDeTeste.recebidos.clear()
	AsaasDeTeste.falhas.clear()
	return plano.asaas.Asaas(url=f"http://127.0.0.1:{_servidor.server_port}/v3", chave="$aact_hmlg_ficticia")


class TestAsaas(IntegrationTestCase):
	"""O adaptador real fala com o Asaas pela API documentada; aqui, um servidor local no lugar dele."""

	def setUp(self):
		self.asaas = asaas_local()

	def test_assina_pela_pagina_do_asaas_com_split_e_le_a_primeira_cobranca(self):
		cliente = self.asaas.cliente("ZE DA ESTRADA", "11222333000181", "ze@exemplo.com", "ass-1")
		criada = self.asaas.assinar(
			cliente, 11.11, "Mensal", date(2027, 1, 7), "Plano", "ass-1", [{"walletId": "w-1", "percentualValue": 5.0}]
		)
		self.assertEqual(cliente, "cus_ficticio_1")
		self.assertEqual(
			criada,
			{
				"id": "sub_ficticio_1",
				"cobrancas": [
					{"id": "pay_ficticio_1", "vencimento": "2027-01-07", "valor": 11.11, "situacao": "Pendente",
					 "link": "https://www.asaas.com/i/ficticio", "forma": "UNDEFINED", "assinatura": "sub_ficticio_1"}
				],
			},
		)  # fmt: skip
		self.assertIs(AsaasDeTeste.recebidos[0]["corpo"]["notificationDisabled"], True)  # quem avisa é o app
		consulta, pedido = AsaasDeTeste.recebidos[1:3]
		self.assertEqual((consulta["caminho"], consulta["query"]), ("/v3/subscriptions", {"externalReference": ["ass-1"], "status": ["ACTIVE"]}))
		self.assertEqual((pedido["metodo"], pedido["caminho"]), ("POST", "/v3/subscriptions"))
		self.assertEqual(
			pedido["corpo"],
			{
				"customer": "cus_ficticio_1", "billingType": "UNDEFINED", "value": 11.11, "nextDueDate": "2027-01-07",
				"cycle": "MONTHLY", "description": "Plano", "externalReference": "ass-1",
				"split": [{"walletId": "w-1", "percentualValue": 5.0}],
			},
		)  # fmt: skip
		self.assertTrue(all(r["chave"] == "$aact_hmlg_ficticia" and r["agente"] for r in AsaasDeTeste.recebidos))

	def test_muda_valor_cancela_devolve_e_configura_a_nfse(self):
		self.asaas.mudar("sub_ficticio_1", 22.22, [])
		self.asaas.cancelar("sub_ficticio_1")
		self.assertIsNone(self.asaas.devolver("pay_ficticio_1", "PIX"))
		self.asaas.nfse("sub_ficticio_1", "01.07", "Serviço fictício", {"retainIss": False, "iss": 2})
		feitos = [(r["metodo"], r["caminho"]) for r in AsaasDeTeste.recebidos]
		self.assertEqual(
			feitos,
			[
				("PUT", "/v3/subscriptions/sub_ficticio_1"),
				("DELETE", "/v3/subscriptions/sub_ficticio_1"),
				("POST", "/v3/payments/pay_ficticio_1/refund"),
				("POST", "/v3/subscriptions/sub_ficticio_1/invoiceSettings"),
			],
		)
		self.assertEqual(AsaasDeTeste.recebidos[0]["corpo"], {"value": 22.22, "updatePendingPayments": True, "split": []})
		self.assertNotIn("value", AsaasDeTeste.recebidos[2]["corpo"])  # sem valor: devolve o total
		self.assertEqual(AsaasDeTeste.recebidos[3]["corpo"]["taxes"], {"retainIss": False, "iss": 2})

	def test_mudar_a_forma_deixa_o_pagador_escolher_ate_na_cobranca_em_aberto(self):
		self.asaas.mudar_forma("sub_ficticio_1")
		feito = AsaasDeTeste.recebidos[-1]
		self.assertEqual((feito["metodo"], feito["caminho"]), ("PUT", "/v3/subscriptions/sub_ficticio_1"))
		self.assertEqual(feito["corpo"], {"billingType": "UNDEFINED", "updatePendingPayments": True})

	def test_cobranca_avulsa_fora_da_assinatura_com_split(self):
		criada = self.asaas.avulsa(
			"cus_ficticio_1", 2.22, date(2027, 1, 7), "Caminhão novo", "ass-1", [{"walletId": "w-1", "percentualValue": 5.0}]
		)
		self.assertEqual(
			criada,
			{"id": "pay_ficticio_avulsa", "vencimento": "2027-01-07", "valor": 2.22, "situacao": "Pendente",
			 "link": "https://www.asaas.com/i/ficticio-avulsa", "forma": "UNDEFINED", "assinatura": None},
		)  # fmt: skip
		pedido = AsaasDeTeste.recebidos[0]
		self.assertEqual((pedido["metodo"], pedido["caminho"]), ("POST", "/v3/payments"))
		self.assertEqual(
			pedido["corpo"],
			{
				"customer": "cus_ficticio_1", "billingType": "UNDEFINED", "value": 2.22, "dueDate": "2027-01-07",
				"description": "Caminhão novo", "externalReference": "ass-1",
				"split": [{"walletId": "w-1", "percentualValue": 5.0}],
			},
		)  # fmt: skip

	def test_boleto_devolve_pelo_link_que_o_pagador_preenche(self):
		link = self.asaas.devolver("pay_ficticio_1", "BOLETO")
		self.assertEqual(link, "https://sandbox.asaas.com/solicitar-estorno/ficticio1")
		pedido = AsaasDeTeste.recebidos[0]
		self.assertEqual((pedido["metodo"], pedido["caminho"]), ("POST", "/v3/payments/pay_ficticio_1/bankSlip/refund"))
		self.assertEqual(pedido["corpo"], {})  # o corpo da documentação não tem campos

	def test_assinatura_sem_cobranca_gerada_ainda(self):
		# Na conta que gera a cobrança 14 ou 7 dias antes, a lista da assinatura nova pode vir vazia.
		caminho = ("GET", "/v3/subscriptions/sub_ficticio_1/payments")
		antes = RESPOSTAS[caminho]
		RESPOSTAS[caminho] = {**antes, "totalCount": 0, "data": []}
		self.addCleanup(RESPOSTAS.__setitem__, caminho, antes)
		criada = self.asaas.assinar("cus_ficticio_1", 11.11, "Mensal", date(2027, 2, 7), "Plano", "ass-1", [])
		self.assertEqual(criada, {"id": "sub_ficticio_1", "cobrancas": []})
		self.assertNotIn("split", AsaasDeTeste.recebidos[1]["corpo"])

	def test_erro_do_asaas_vira_mensagem_simples_e_fica_no_log(self):
		with self.assertRaisesRegex(frappe.ValidationError, "O Asaas não respondeu"):
			self.asaas.cancelar("sub_que_nao_existe")
		self.assertEqual(
			frappe.get_last_doc("Error Log", {"method": ["like", "%sub_que_nao_existe%"]}).method, "Asaas: DELETE /subscriptions/sub_que_nao_existe falhou"
		)

	def test_situacoes_da_cobranca(self):
		for status, situacao in (("RECEIVED", "Paga"), ("CONFIRMED", "Paga"), ("OVERDUE", "Vencida"), ("REFUNDED", "Devolvida")):
			self.assertEqual(plano.asaas.Asaas.cobranca({**COBRANCA, "status": status})["situacao"], situacao)
		self.assertEqual(plano.asaas.Asaas.cobranca({**COBRANCA, "deleted": True})["situacao"], "Removida")

	def test_testar_conexao(self):
		self.assertIn("Conectou no Asaas", self.asaas.testar())
		self.assertEqual(AsaasDeTeste.recebidos[0]["query"], {"limit": ["1"]})
