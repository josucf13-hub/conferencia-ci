"""Servidor de rota de caminhão (#94): o adaptador do Valhalla por HTTP de verdade.

Quem responde é um servidor local de teste, no formato documentado do Valhalla (`POST /route` com `trip.legs[].summary`,
`GET /status`). Nada sai para a rede. O que este arquivo NÃO prova: rota longa no mapa real do Brasil. Os coeficientes
do piso são os FICTÍCIOS de test_publicar_carga.py (Carga Geral, 3 eixos, CCD 5,0000 e CC R$ 500,00).
"""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import frappe

from rota.frete import carga, trajeto, valhalla
from rota.frete.test_publicar_carga import ComCarga
from rota.nucleo import adaptadores

def parada(latitude, longitude, cep="74000000"):
	return {"cep": cep, "latitude": latitude, "longitude": longitude}


# Lugares reais, números só de teste. O CEP é o mesmo nos três: a rota sai do ponto confirmado, não dele.
GOIANIA, BRASILIA, SAO_PAULO = parada(-16.6869, -49.2648), parada(-15.7942, -47.8822), parada(-23.5505, -46.6333)
LEGS = [(209.4, 10800.0), (1008.3, 46800.0)]  # Goiânia a Brasília e Brasília a São Paulo: km e segundos fictícios


class ValhallaFalso(BaseHTTPRequestHandler):
	"""Cada teste troca o que `rota` e `espera` fazem; `pedidos` guarda o que chegou."""

	pedidos = []
	rota = None  # função(pedido) -> (status, corpo); None responde com os LEGS
	espera = None  # threading.Event: o servidor só responde a /route quando alguém o solta
	limite_km = None  # como o `service_limits.truck.max_distance`: acima disso, erro 154

	def do_GET(self):
		self.pedidos.append(("GET", self.path, None))
		if self.path == "/status":
			return self.responder(200, {"version": "3.9.3", "tileset_last_modified": 1766000000, "available_actions": ["route", "status"]})
		self.responder(404, {"error_code": 106, "error": "Try any of: '/route' '/locate'", "status_code": 404})

	def do_POST(self):
		pedido = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
		self.pedidos.append(("POST", self.path, pedido))
		cls = type(self)  # `rota` é uma função solta: pela instância viraria método
		if cls.espera:
			cls.espera.wait(10)
		if cls.rota:
			return self.responder(*cls.rota(pedido))
		legs = LEGS[: len(pedido["locations"]) - 1]
		if cls.limite_km and sum(km for km, _s in legs) > cls.limite_km:
			return self.responder(400, {"error_code": 154, "error": "Path distance exceeds the max distance limit: 400000 meters", "status_code": 400, "status": "Bad Request"})
		self.responder(200, trip(legs))

	def responder(self, status, corpo):
		dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
		self.send_response(status)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(dados)))
		self.end_headers()
		self.wfile.write(dados)

	def log_message(self, *args):
		pass


def trip(trechos, **mudancas):
	corpo = {
		"units": "kilometers", "status": 0, "status_message": "Found route between points",
		"legs": [{"summary": {"length": km, "time": segundos}} for km, segundos in trechos],
		**mudancas,
	}  # fmt: skip
	return {"trip": corpo}


def sem_caminho():
	return 400, {"error_code": 442, "error": "No path could be found for input", "status_code": 400, "status": "Bad Request"}


class ComServidor(ComCarga):
	"""O servidor falso no ar e as respostas de cada teste zeradas."""

	def setUp(self):
		super().setUp()
		ValhallaFalso.pedidos, ValhallaFalso.rota, ValhallaFalso.espera, ValhallaFalso.limite_km = [], None, None, None
		self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), ValhallaFalso)
		threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
		self.addCleanup(self.servidor.server_close)
		self.addCleanup(self.servidor.shutdown)
		self.addCleanup(self.soltar)
		self.url = f"http://127.0.0.1:{self.servidor.server_port}"
		self.rota = valhalla.Valhalla(rota_url=self.url)

	def soltar(self):
		if ValhallaFalso.espera:
			ValhallaFalso.espera.set()  # quem ficou esperando sai antes de o servidor fechar

	PARADAS = (GOIANIA, BRASILIA, SAO_PAULO)

	def trechos(self, paradas=None, eixos=5):
		return self.rota.trechos(paradas or self.PARADAS, eixos)


class TestRotaDoValhalla(ComServidor):
	def test_a_rota_passa_pelas_paradas_na_ordem_com_o_perfil_de_caminhao_do_veiculo(self):
		trechos = self.trechos(eixos=5)
		[pedido] = [c for m, _p, c in ValhallaFalso.pedidos if m == "POST"]
		self.assertEqual(
			[(p["lat"], p["lon"], p["type"]) for p in pedido["locations"]],
			[(-16.6869, -49.2648, "break"), (-15.7942, -47.8822, "break"), (-23.5505, -46.6333, "break")],
		)
		self.assertEqual((pedido["costing"], pedido["costing_options"]["truck"]["axle_count"], pedido["units"]), ("truck", 5, "kilometers"))
		self.assertEqual(self.trechos(eixos=3) and ValhallaFalso.pedidos[-1][2]["costing_options"]["truck"]["axle_count"], 3)
		self.assertEqual([(t.km, t.segundos) for t in trechos], LEGS)

	def test_a_distancia_e_a_soma_dos_trechos_e_cada_trecho_traz_o_tempo_para_a_agenda(self):
		self.assertEqual(self.rota.distancia_km(self.PARADAS, 5), 1217.7)
		self.assertEqual([t.segundos for t in self.trechos()], [10800.0, 46800.0])

	def test_ponto_repetido_em_seguida_e_trecho_de_zero_sem_perguntar_ao_servidor(self):
		trechos = self.trechos([GOIANIA, GOIANIA, SAO_PAULO])
		self.assertEqual([(t.km, t.segundos) for t in trechos], [(0, 0), (209.4, 10800.0)])
		[pedido] = [c for m, _p, c in ValhallaFalso.pedidos if m == "POST"]
		self.assertEqual(len(pedido["locations"]), 2)

	def test_dois_locais_do_mesmo_cep_vao_para_o_servidor(self):
		self.trechos([GOIANIA, {**GOIANIA, "latitude": -16.75}, SAO_PAULO])
		[pedido] = [c for m, _p, c in ValhallaFalso.pedidos if m == "POST"]
		self.assertEqual([p["lat"] for p in pedido["locations"]], [-16.6869, -16.75, -23.5505])

	def test_o_teste_de_conexao_confere_o_mapa_carregado(self):
		self.assertIn("Valhalla 3.9.3", self.rota.testar())

	def test_rota_longa_acima_do_limite_do_servidor_e_recusa_e_depois_de_subir_o_limite_passa(self):
		# Só o contrato: o servidor falso imita o `service_limits`. A rota longa no mapa real não foi provada (docs/rota-de-caminhao.md).
		ValhallaFalso.limite_km = 400
		with self.assertRaises(trajeto.Recusou):
			self.trechos()
		ValhallaFalso.limite_km = 5000
		self.assertEqual(self.rota.distancia_km(self.PARADAS, 5), 1217.7)


class TestFalhasDoServidor(ComServidor):
	def test_rota_nao_encontrada_e_sem_rota(self):
		ValhallaFalso.rota = lambda _pedido: sem_caminho()
		with self.assertRaises(LookupError):
			self.trechos()

	def test_parada_sem_ponto_ou_fora_do_brasil_e_sem_rota_e_nem_sai_para_a_rede(self):
		for ruim in (parada(None, None), parada(0, 0), parada(48.8566, 2.3522), parada(float("nan"), -49), {"cep": "74000000"}):
			with self.subTest(ruim), self.assertRaises(LookupError):
				self.trechos([GOIANIA, ruim])
		self.assertEqual(ValhallaFalso.pedidos, [])

	def test_servidor_fora_do_ar(self):
		with socket.socket() as livre:
			livre.bind(("127.0.0.1", 0))
			porta = livre.getsockname()[1]
		fora = valhalla.Valhalla(rota_url=f"http://127.0.0.1:{porta}")
		with self.assertRaises(ConnectionError):
			fora.trechos(self.PARADAS, 5)

	def test_servidor_que_demora_demais(self):
		ValhallaFalso.espera = threading.Event()
		self.rota.tempo = (1, 0.3)
		with self.assertRaises(ConnectionError):
			self.trechos()

	def test_resposta_quebrada_nunca_vira_distancia(self):
		quebradas = {
			"texto que não é JSON": (200, b"<html>502</html>"),
			"JSON cortado": (200, b'{"trip": {"legs": [{"summ'),
			"sem trip": (200, {"id": "x"}),
			"sem trechos": (200, trip([])),
			"trecho a menos": (200, trip(LEGS[:1])),
			"trecho sem tempo": (200, trip([(1.0, 1.0), (2.0, 2.0)], legs=[{"summary": {"length": 1}}, {"summary": {"length": 2}}])),
			"quilômetro em texto": (200, trip([("muito", 1.0), (2.0, 2.0)])),
			"milhas no lugar de quilômetros": (200, trip(LEGS, units="miles")),
			"distância negativa": (200, trip([(-5.0, 1.0), (2.0, 2.0)])),
			"erro do servidor": (500, {"error_code": 499, "error": "Unknown"}),
			"endereço errado": (404, {"error": "Try any of: '/route' '/locate'"}),
			"redirecionamento": (302, b""),
			"pedido que o servidor não entendeu": (400, {"error_code": 130, "error": "Failed to parse location"}),
		}
		for nome, resposta in quebradas.items():
			with self.subTest(nome):
				ValhallaFalso.rota = lambda _pedido, r=resposta: r
				with self.assertRaises(ConnectionError):
					self.rota.distancia_km(self.PARADAS, 5)

	def test_sem_endereco_na_configuracao_nao_calcula(self):
		with self.assertRaises(ConnectionError):
			valhalla.Valhalla(rota_url="").trechos(self.PARADAS, 5)

	def test_endereco_que_leva_a_outro_lugar_e_recusado_na_configuracao(self):
		for url in (
			"http://169.254.169.254/latest", "file:///etc/passwd", "ftp://servidor", "http://usuario:senha@127.0.0.1:8160",
			"http://127.0.0.1:8160/?x=1", "http://0.0.0.0:8160", "",
		):  # fmt: skip
			with self.subTest(url), self.assertRaises(frappe.ValidationError):
				adaptadores.endereco_de_servico(url, "Servidor de rota")
		self.assertEqual(adaptadores.endereco_de_servico(" http://127.0.0.1:8160/ ", "x"), "http://127.0.0.1:8160")

	def test_so_a_equipe_escreve_o_endereco_e_a_configuracao_o_confere(self):
		config = frappe.get_doc(adaptadores.CONFIG)
		config.valhalla_url = "http://169.254.169.254"
		with self.assertRaisesRegex(frappe.ValidationError, "Servidor de rota de caminhão"):
			config.save()
		frappe.db.rollback()
		self.assertEqual(frappe.get_meta(adaptadores.CONFIG).get_field("valhalla_url").fieldtype, "Data")
		self.assertEqual(frappe.get_meta(adaptadores.CONFIG).permissions[0].role, "System Manager")
		self.assertEqual(len(frappe.get_meta(adaptadores.CONFIG).permissions), 1)


class TestPisoComOServidor(ComServidor):
	"""A Empresa pede o piso pelas ações públicas, com o Valhalla no lugar do simulador."""

	def setUp(self):
		super().setUp()
		self.ambiente = adaptadores.ambiente()
		frappe.db.set_single_value(
			adaptadores.CONFIG, {"ambiente": "Homologação", "valhalla_url": self.url}
		)
		frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def tearDown(self):
		self.voltar()  # antes do tearDown da Carga, que salva a Configuração e a valida no ambiente atual
		super().tearDown()

	def voltar(self):
		frappe.db.set_single_value(
			adaptadores.CONFIG, {"ambiente": self.ambiente, "valhalla_url": ""}
		)
		frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def ate_brasilia(self):
		ida = self.paradas()
		ida[1].update(BRASILIA)
		return ida

	def test_o_piso_sai_da_distancia_do_servidor_de_rota(self):
		calculo = self.como(self.empresa, carga.calcular_piso, self.ate_brasilia(), "Carga Geral", 3)
		# 209,4 km do primeiro trecho: 209,4 x 5 + 500
		self.assertEqual((calculo["distancia_km"], calculo["piso"]), (209.4, 1547.0))
		self.assertEqual(calculo["distancia_fonte"], valhalla.Valhalla.nome)
		# do ponto que a Empresa confirmou em cada Parada
		self.assertEqual([(p["lat"], p["lon"]) for p in ValhallaFalso.pedidos[-1][2]["locations"]], [(-16.68, -49.26), (-15.7942, -47.8822)])

	def test_no_simulado_o_endereco_preenchido_basta_e_sem_ele_a_tela_diz_que_a_distancia_e_de_teste(self):
		def calcular(url):
			frappe.db.set_single_value(adaptadores.CONFIG, {"ambiente": "Simulado", "valhalla_url": url})
			frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			return self.como(self.empresa, carga.calcular_piso, self.ate_brasilia(), "Carga Geral", 3)

		real, ficticia = calcular(self.url), calcular("")
		self.assertEqual((real["distancia_km"], real["distancia_de_teste"]), (209.4, False))
		self.assertTrue(ficticia["distancia_de_teste"])
		self.assertTrue(self.como(self.empresa, carga.ler, self.publicar(paradas=self.ate_brasilia())["name"])["distancia_de_teste"])

	def test_servidor_fora_ou_lento_nao_publica_e_diz_o_que_aconteceu(self):
		ValhallaFalso.rota = lambda _pedido: (500, {"error": "Unknown"})
		with self.assertRaisesRegex(frappe.ValidationError, "fora do ar ou demorou demais"):
			self.publicar(paradas=self.ate_brasilia())
		ValhallaFalso.rota = lambda _pedido: sem_caminho()
		with self.assertRaisesRegex(frappe.ValidationError, "Não achamos uma rota de caminhão"):
			self.publicar(paradas=self.ate_brasilia())
		ValhallaFalso.rota, ValhallaFalso.limite_km = None, 100
		with self.assertRaisesRegex(frappe.ValidationError, "recusou este pedido"):
			self.publicar(paradas=self.ate_brasilia())
		self.assertEqual(frappe.db.count("Carga"), 0)

	def test_a_tela_nao_ve_o_corpo_que_o_servidor_mandou(self):
		ValhallaFalso.rota = lambda _pedido: (500, {"error": "SEGREDO-DO-SERVIDOR traceback em /srv/valhalla"})
		with self.assertRaises(frappe.ValidationError) as erro:
			self.publicar(paradas=self.ate_brasilia())
		self.assertNotIn("SEGREDO-DO-SERVIDOR", str(erro.exception))
		self.assertTrue(frappe.db.exists("Error Log", {"error": ["like", "%SEGREDO-DO-SERVIDOR%"]}))
		frappe.db.delete("Error Log", {"error": ["like", "%SEGREDO-DO-SERVIDOR%"]})
