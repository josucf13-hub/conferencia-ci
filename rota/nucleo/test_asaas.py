import json
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import adaptadores, plano
from rota.nucleo.doctype.configuracao_do_emissor import configuracao_do_emissor
from rota.nucleo.plano import ciclo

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
	falhas = []  # (método, caminho) que respondem 400 uma vez
	recusas = {}  # (método, caminho): o erro do 401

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
		if (metodo, url.path) in self.recusas:
			return self._devolver(401, {"errors": [self.recusas[(metodo, url.path)]]})
		if (metodo, url.path) in self.falhas:
			self.falhas.remove((metodo, url.path))
			resposta = None
		self._devolver(200 if resposta else 400, resposta or {"errors": [{"code": "invalid", "description": "Erro"}]})

	def _devolver(self, status, corpo):
		self.send_response(status)
		self.send_header("Content-Type", "application/json")
		self.end_headers()
		self.wfile.write(json.dumps(corpo).encode())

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
	AsaasDeTeste.recusas.clear()
	return plano.asaas.Asaas(url=f"http://127.0.0.1:{_servidor.server_port}/v3", chave_secret="$aact_hmlg_ficticia")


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


CHAVE_DE_TESTES = "$aact_hmlg_ficticia"
CHAVE_DE_PRODUCAO = "$aact_prod_ficticia"
ENDERECO = "https://emissor.exemplo.com/api/method/rota.nucleo.plano.webhook"
# Webhook como reference/listar-webhooks devolve (conferido em 31/12/2026): o authToken nunca volta.
WEBHOOK = {
	"id": "wh_ficticio_1", "name": "Nota Fácil Caminhoneiro", "url": ENDERECO, "email": "operadora@exemplo.com",
	"enabled": True, "interrupted": True, "apiVersion": 3, "hasAuthToken": True, "sendType": "SEQUENTIALLY",
	"penalizedRequestsCount": 15, "events": ["PAYMENT_RECEIVED"],
}  # fmt: skip


class TestAsaasNoSimulado(IntegrationTestCase):
	"""Ambiente Simulado com a chave de testes gravada: só a cobrança fala com o Asaas de testes, aqui o falso local."""

	def setUp(self):
		self.addCleanup(self.limpar)
		local = asaas_local()
		troca = patch.object(plano.asaas.AsaasDeTestes, "URL", local.url)
		troca.start()
		self.addCleanup(troca.stop)

	def limpar(self):
		frappe.db.rollback()
		frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)

	def gravar(self, **campos):
		config = frappe.get_doc(adaptadores.CONFIG)
		config.update(campos)
		config.save()
		return config

	def recebidos(self, metodo, caminho):
		return [r["corpo"] for r in AsaasDeTeste.recebidos if (r["metodo"], r["caminho"]) == (metodo, caminho)]

	def test_sem_chave_tudo_segue_simulado(self):
		self.assertIsInstance(plano.asaas.adaptador(), plano.asaas.Simulado)
		self.assertEqual(plano.asaas.adaptador().cliente("ZE", "11222333000181", None, "ass-1")[:13], "cus_simulado_")
		self.assertEqual(AsaasDeTeste.recebidos, [])

	def test_com_a_chave_de_testes_so_a_cobranca_sai_do_simulado(self):
		self.gravar(asaas_chave=f" {CHAVE_DE_TESTES}\n")
		self.assertTrue(adaptadores.simulado())
		self.assertIsInstance(plano.asaas.adaptador(), plano.asaas.AsaasDeTestes)
		self.assertIsInstance(adaptadores.adaptador("autorizador_cte", "Simulado"), adaptadores.Simulador)
		self.assertIs(adaptadores.simulador("asaas"), plano.asaas.Simulado)  # o Desk segue com as respostas do simulador
		plano.asaas.adaptador().cliente("ZE DA ESTRADA", "11222333000181", None, "ass-1")
		self.assertEqual({r["chave"] for r in AsaasDeTeste.recebidos}, {CHAVE_DE_TESTES})
		self.assertNotIn("Trecho", AsaasDeTeste.recebidos[0]["agente"])

	def test_o_plano_feito_pelo_simulador_continua_com_ele(self):
		self.gravar(asaas_chave=CHAVE_DE_TESTES)
		a = frappe.new_doc("Assinatura")
		a.asaas_assinatura = "sub_simulado_1"
		self.assertIsInstance(plano.asaas.adaptador(a), plano.asaas.Simulado)
		a.asaas_assinatura = None  # cancelado pela metade: falta devolver a cobrança do simulador
		a.append("cobrancas", {"cobranca": "pay_sub_simulado_1"})
		self.assertIsInstance(plano.asaas.adaptador(a), plano.asaas.Simulado)
		a.asaas_assinatura = "sub_ficticio_1"
		self.assertIsInstance(plano.asaas.adaptador(a), plano.asaas.AsaasDeTestes)

	def test_a_chave_de_producao_so_entra_em_producao_e_a_de_testes_nunca(self):
		with self.assertRaisesRegex(frappe.ValidationError, "só entra com o Ambiente em Produção"):
			self.gravar(asaas_chave=CHAVE_DE_PRODUCAO)
		self.gravar(asaas_chave=CHAVE_DE_TESTES)
		for chave in ({}, {"asaas_chave": CHAVE_DE_TESTES}):  # a já gravada e a digitada junto
			with self.assertRaisesRegex(frappe.ValidationError, "chave de testes do Asaas não entra em Produção"):
				self.gravar(ambiente="Produção", **chave)
		with self.assertRaisesRegex(frappe.ValidationError, "não parece uma chave de API do Asaas"):
			self.gravar(asaas_chave="chave-qualquer")
		with self.assertRaises(frappe.ValidationError) as recusa:  # faltam outros dados, mas a chave serve
			self.gravar(ambiente="Produção", asaas_chave=CHAVE_DE_PRODUCAO)
		self.assertNotIn("chave de testes", str(recusa.exception))
		self.assertIn("não liga enquanto faltar", str(recusa.exception))
		self.gravar(asaas_chave="")
		self.assertIsInstance(plano.asaas.adaptador(), plano.asaas.Simulado)

	def test_falta_de_nfse_avisa_no_teste_e_trava_so_a_producao(self):
		config = self.gravar(asaas_chave=CHAVE_DE_TESTES, nfse_servico_codigo=None, nfse_impostos=None)
		self.assertIn("NFS-e", plano.asaas.adaptador().testar())
		self.assertEqual([p for p in plano.asaas.AsaasDeTestes.pendencias(config) if "NFS-e" in p], [])
		self.assertEqual(len([p for p in plano.asaas.Asaas.pendencias(config) if "NFS-e" in p]), 2)
		for ambiente, classe in (("Homologação", "AsaasDeTestes"), ("Produção", "Asaas")):
			self.assertIs(adaptadores.classe("asaas", ambiente), getattr(plano.asaas, classe))

	def test_outra_chave_pede_outro_webhook(self):
		"""O token gravado é o do webhook da conta antiga: com outra chave, ou sem nenhuma, ele não serve."""
		self.gravar(asaas_chave=CHAVE_DE_TESTES, asaas_token_webhook="t" * 40)
		self.gravar(asaas_chave=CHAVE_DE_TESTES)  # a mesma, digitada de novo
		self.assertEqual(self.token(), "t" * 40)
		self.gravar(asaas_chave=CHAVE_DE_TESTES + "_2")
		self.assertIsNone(self.token())
		self.gravar(asaas_token_webhook="t" * 40)
		self.gravar(asaas_chave="")
		self.assertIsNone(self.token())

	def test_producao_so_cobra_depois_do_webhook_criado(self):
		"""O botão precisa da chave de produção já salva: o webhook não trava a Produção, trava a cobrança."""
		config = frappe.get_doc(adaptadores.CONFIG)
		config.update({"cobranca_ativa": 1, "plano_preco_veiculo": 1, "plano_preco_fixo": 1, "ambiente": "Produção", "asaas_token_webhook": None})
		self.assertFalse(ciclo.ligada(config))
		config.asaas_token_webhook = "t" * 40
		self.assertTrue(ciclo.ligada(config))
		config.update({"ambiente": "Simulado", "asaas_token_webhook": None})
		self.assertTrue(ciclo.ligada(config))

	def test_so_a_entrada_em_producao_recomeca_os_planos_de_teste(self):
		modulo = "rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor"
		with patch(f"{modulo}.bloqueios", return_value=[]), patch(f"{modulo}.plano.ao_entrar_em_producao") as recomecar:
			self.gravar(ambiente="Homologação", asaas_chave=CHAVE_DE_TESTES)
			recomecar.assert_not_called()
			self.gravar(ambiente="Produção", asaas_chave=CHAVE_DE_PRODUCAO)
			self.gravar(plano_alerta_notas=9)
			recomecar.assert_called_once_with()

	def test_a_chave_e_o_token_de_testes_nao_somem_da_lista_do_que_falta(self):
		config = self.gravar(
			asaas_chave=CHAVE_DE_TESTES, asaas_token_webhook="t" * 40, cobranca_ativa=1, plano_preco_veiculo=1, plano_preco_fixo=1
		)
		itens = {p["item"]: p["trava"] for p in configuracao_do_emissor.pendencias(config, "Produção") if "Asaas" in p["item"]}
		chave = next(i for i in itens if "chave de API de produção" in i)
		webhook = next(i for i in itens if "Criar webhook do Asaas" in i)
		self.assertEqual((itens[chave], itens[webhook]), (adaptadores.CERTIFICADO_PROPRIO, ""))

	def test_chave_recusada_aparece_com_o_motivo_no_desk(self):
		self.gravar(asaas_chave=CHAVE_DE_TESTES)
		AsaasDeTeste.recusas[("GET", "/v3/customers")] = {
			"code": "invalid_environment", "description": "A chave de API informada não pertence a este ambiente",
		}  # fmt: skip
		with self.assertRaisesRegex(frappe.ValidationError, "não pertence a este ambiente"):
			plano.asaas.adaptador().testar()

	# --- o botão que cria o webhook ---

	def criar(self, existentes=()):
		frappe.get_doc("Operadora do App").db_set("email", "operadora@exemplo.com")
		frappe.clear_document_cache("Operadora do App", "Operadora do App")
		self.addCleanup(frappe.clear_document_cache, "Operadora do App", "Operadora do App")
		novas = {
			("GET", "/v3/webhooks"): {"object": "list", "hasMore": False, "totalCount": len(existentes), "data": list(existentes)},
			("POST", "/v3/webhooks"): {**WEBHOOK, "interrupted": False},
			("PUT", "/v3/webhooks/wh_ficticio_1"): {**WEBHOOK, "interrupted": False},
		}
		with patch.dict(RESPOSTAS, novas), patch("rota.nucleo.plano.eventos_do_asaas.get_url", return_value=ENDERECO):
			return plano.criar_webhook()

	def token(self):
		return frappe.get_doc(adaptadores.CONFIG).get_password("asaas_token_webhook", raise_exception=False)

	def test_o_botao_cria_o_webhook_e_grava_o_token(self):
		self.gravar(asaas_chave=CHAVE_DE_TESTES)
		self.assertIn("criado", self.criar())
		(corpo,) = self.recebidos("POST", "/v3/webhooks")
		self.assertEqual(corpo["authToken"], self.token())
		self.assertRegex(corpo["authToken"], r"^\S{32,255}$")
		self.assertFalse(corpo["authToken"].startswith("$aact_"))
		eventos = corpo.pop("events")
		corpo.pop("authToken")
		self.assertEqual(
			corpo,
			{
				"name": "Nota Fácil Caminhoneiro", "url": ENDERECO, "email": "operadora@exemplo.com", "enabled": True,
				"interrupted": False, "apiVersion": 3, "sendType": "SEQUENTIALLY",
			},
		)  # fmt: skip
		self.assertEqual(
			set(eventos),
			{
				"PAYMENT_CREATED", "PAYMENT_UPDATED", "PAYMENT_CONFIRMED", "PAYMENT_RECEIVED", "PAYMENT_OVERDUE",
				"PAYMENT_DELETED", "PAYMENT_RESTORED", "PAYMENT_REFUND_IN_PROGRESS", "PAYMENT_REFUNDED",
				"SUBSCRIPTION_INACTIVATED", "SUBSCRIPTION_DELETED",
			},
		)  # fmt: skip

	def test_o_botao_de_novo_troca_o_token_e_reativa_sem_duplicar(self):
		self.gravar(asaas_chave=CHAVE_DE_TESTES)
		self.criar()
		antes = self.token()
		outro = {**WEBHOOK, "id": "wh_de_outro", "url": "https://outro.exemplo.com/webhook"}
		self.assertIn("atualizado", self.criar([outro, WEBHOOK]))
		self.assertEqual(len(self.recebidos("POST", "/v3/webhooks")), 1)
		(corpo,) = self.recebidos("PUT", "/v3/webhooks/wh_ficticio_1")
		self.assertEqual((corpo["authToken"], corpo["enabled"], corpo["interrupted"]), (self.token(), True, False))
		self.assertNotEqual(self.token(), antes)

	def test_o_botao_nao_vale_sem_chave_nem_para_quem_nao_e_da_equipe(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Asaas: chave de API"):
			self.criar()
		self.gravar(asaas_chave=CHAVE_DE_TESTES)
		with self.set_user("Guest"), self.assertRaises(frappe.PermissionError):
			plano.criar_webhook()
		self.assertEqual(AsaasDeTeste.recebidos, [])

	def test_o_botao_pede_endereco_https(self):
		self.gravar(asaas_chave=CHAVE_DE_TESTES)
		with patch("rota.nucleo.plano.eventos_do_asaas.get_url", return_value="http://site.localhost/x"):
			with self.assertRaisesRegex(frappe.ValidationError, "https"):
				plano.criar_webhook()
		self.assertEqual(AsaasDeTeste.recebidos, [])
