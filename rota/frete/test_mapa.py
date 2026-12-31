"""Mapa da Parada (#94b): o navegador só fala com o nosso servidor, e ele só fala com a origem configurada no Desk.

Quem responde é um servidor local, no formato que o OpenFreeMap serve (estilo, TileJSON, quadrados, letras e
ícones, conferido em 25/12/2026). Nada sai para a rede. O que este arquivo NÃO prova: o desenho na tela.
"""

import gzip
import json
import os
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import frappe

from rota.frete import mapa
from rota.frete.test_publicar_carga import ComCarga
from rota.nucleo import adaptadores

QUADRADO, LETRAS = "application/vnd.mapbox-vector-tile", "application/x-protobuf"


def respostas(url):
	"""O que o provedor serve, por caminho: (status, tipo, corpo)."""
	estilo = {
		"version": 8,
		"sources": {
			"ne2_shaded": {"type": "raster", "tiles": [f"{url}/natural_earth/ne2sr/{{z}}/{{x}}/{{y}}.png"]},
			"openmaptiles": {"type": "vector", "url": f"{url}/planet"},
		},
		"sprite": f"{url}/sprites/ofm_f384/ofm",
		"glyphs": f"{url}/fonts/{{fontstack}}/{{range}}.pbf",
		"layers": [
			{"id": "fundo", "type": "background"},
			{"id": "relevo", "type": "raster", "source": "ne2_shaded"},
			{"id": "ruas", "type": "line", "source": "openmaptiles", "source-layer": "transportation"},
		],
	}
	planeta = {"tiles": [f"{url}/planet/20261220_080001_pt/{{z}}/{{x}}/{{y}}.pbf"], "attribution": "<img src=x onerror=alert(1)>"}
	return {
		"/styles/bright": (200, "application/json", json.dumps(estilo).encode()),
		"/planet": (200, "application/json", json.dumps(planeta).encode()),
		"/planet/20261220_080001_pt/14/5949/8959.pbf": (200, QUADRADO, b"quadrado de Goiania"),
		"/fonts/Noto%20Sans%20Bold/0-255.pbf": (200, LETRAS, b"letras"),
		"/sprites/ofm_f384/ofm@2x.png": (200, "image/png", b"icones"),
		"/sprites/ofm_f384/ofm.json": (200, "application/json", b"{}"),
	}


class ProvedorFalso(BaseHTTPRequestHandler):
	respostas, pedidos, juntos, maximo, demora = {}, [], 0, 0, 0
	pinga = False  # manda o corpo byte a byte, devagar
	trava = threading.Lock()

	def do_GET(self):
		cls = type(self)
		with cls.trava:
			cls.pedidos.append((self.path, dict(self.headers)))
			cls.juntos += 1
			cls.maximo = max(cls.maximo, cls.juntos)
		time.sleep(cls.demora)
		with cls.trava:
			cls.juntos -= 1
		status, tipo, corpo = cls.respostas.get(self.path, (404, "text/html", b"nada"))
		self.send_response(status)
		self.send_header("Content-Type", tipo)
		if status == 302:
			self.send_header("Location", "/planet")
		self.send_header("Content-Length", str(len(corpo)))
		self.end_headers()
		try:
			for i in range(len(corpo)) if cls.pinga else ():
				self.wfile.write(corpo[i : i + 1])
				time.sleep(0.1)
			if not cls.pinga:
				self.wfile.write(corpo)
		except OSError:
			pass  # o nosso lado parou de ler, como deve no arquivo grande demais

	def log_message(self, *args):
		pass


class ComMapa(ComCarga):
	def pedir(self, caminho, ator=None):
		return self.como(ator or self.empresa, mapa.pedaco, caminho)

	def corpo(self, caminho):
		return gzip.decompress(self.pedir(caminho).get_data())


class ComProvedor(ComMapa):
	def setUp(self):
		super().setUp()
		self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), ProvedorFalso)
		threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
		self.addCleanup(self.servidor.server_close)
		self.addCleanup(self.servidor.shutdown)
		self.url = f"http://127.0.0.1:{self.servidor.server_port}"
		ProvedorFalso.respostas, ProvedorFalso.pedidos = respostas(self.url), []
		ProvedorFalso.maximo = ProvedorFalso.demora = 0
		ProvedorFalso.pinga = False
		self.pasta = Path(frappe.get_site_path("private", "mapa"))
		self.limpar()
		self.ambiente = adaptadores.ambiente()
		self.ligar("Homologação", self.url)

	def tearDown(self):
		self.ligar(self.ambiente, "")  # antes do tearDown da Carga, que salva a Configuração
		self.limpar()
		super().tearDown()

	def limpar(self):
		shutil.rmtree(self.pasta, ignore_errors=True)
		frappe.cache.delete_keys("mapa:")

	def ligar(self, ambiente, url):
		frappe.db.set_single_value(adaptadores.CONFIG, {"ambiente": ambiente, "mapa_url": url})
		frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def caminhos(self):
		return [caminho for caminho, _cabecalhos in ProvedorFalso.pedidos]


class TestMapaDoProvedor(ComProvedor):
	def test_o_estilo_so_aponta_para_o_nosso_servidor_e_traz_a_atribuicao(self):
		estilo = json.loads(self.corpo("estilo"))
		self.assertNotIn(self.url, json.dumps(estilo))
		self.assertNotIn("onerror", json.dumps(estilo))  # a atribuição é a nossa, não o HTML que o provedor mandar
		[fonte] = estilo["sources"].values()
		self.assertEqual((fonte["tiles"], fonte["maxzoom"]), (["rota://{z}/{x}/{y}"], 14))
		for parte in ("https://openfreemap.org", "https://www.openmaptiles.org/", "https://www.openstreetmap.org/copyright"):
			self.assertIn(parte, fonte["attribution"])
		# O MapLibre lê `rota://x` como endereço e poria uma barra antes do @2x: o nome tem de vir depois de uma pasta.
		self.assertEqual(estilo["sprite"], "rota://icones/mapa")
		self.assertEqual([c["id"] for c in estilo["layers"]], ["fundo", "ruas"])

	def test_cada_pedaco_vem_da_versao_do_provedor_sem_nada_da_pessoa(self):
		for caminho, tipo, corpo in (
			("14/5949/8959", QUADRADO, b"quadrado de Goiania"), ("letras/Noto Sans Bold/0-255", LETRAS, b"letras"),
			("icones/mapa@2x.png", "image/png", b"icones"), ("icones/mapa.json", "application/json", b"{}"),
		):  # fmt: skip
			with self.subTest(caminho):
				r = self.pedir(caminho)
				self.assertEqual((r.content_type, gzip.decompress(r.get_data())), (tipo, corpo))
				self.assertEqual((r.headers["Cache-Control"], r.headers["X-Content-Type-Options"]), ("private, max-age=86400", "nosniff"))
		for _caminho, cabecalhos in ProvedorFalso.pedidos:
			self.assertEqual(set(cabecalhos) - {"Host", "User-Agent", "Accept", "Accept-Encoding", "Connection"}, set())
			self.assertEqual(cabecalhos["User-Agent"], "bom-trecho-mapa/1.0")

	def test_o_segundo_pedido_sai_do_nosso_disco(self):
		self.corpo("14/5949/8959")
		antes = self.caminhos()
		self.assertEqual(self.corpo("14/5949/8959"), b"quadrado de Goiania")
		self.assertEqual(self.caminhos(), antes)
		[guardado] = self.pasta.iterdir()
		os.utime(guardado, (0, time.time() - 31 * mapa.DIA))
		self.corpo("14/5949/8959")
		self.assertEqual(len(self.caminhos()), len(antes) + 1)  # venceu em 30 dias

	def test_o_disco_nao_passa_do_teto_e_o_mais_velho_sai(self):
		grande = os.urandom(40_000)  # não compacta
		teto, mapa.TETO = mapa.TETO, 100_000
		self.addCleanup(setattr, mapa, "TETO", teto)
		for x in range(4):
			ProvedorFalso.respostas[f"/planet/20261220_080001_pt/14/{x}/0.pbf"] = (200, QUADRADO, grande)
			self.corpo(f"14/{x}/0")
			time.sleep(0.02)
		self.assertLessEqual(sum(a.stat().st_size for a in self.pasta.iterdir()), 100_000)
		antes = len(self.caminhos())
		self.corpo("14/3/0")
		self.assertEqual(len(self.caminhos()), antes)
		self.corpo("14/0/0")
		self.assertEqual(len(self.caminhos()), antes + 1)

	def test_o_que_nao_esta_na_lista_e_recusado_sem_sair_daqui(self):
		for caminho in (
			"", "planet", "../site_config.json", "http://169.254.169.254/", "//exemplo.com", "15/0/0", "14/16384/0", "2/0/4", "-1/0/0", "1.5/0/0",
			"١/0/0", "14/5949/8959\n", "14/5949/8959?x=1", "letras/Arial/0-255", "letras/Noto Sans Bold/0-256", "letras/Noto Sans Bold/65536-65791",
			"letras/Noto Sans Bold/../0-255", "icones/mapa.svg", "icones/mapa@3x.png", "icones/@2x.png", "natural_earth/ne2sr/0/0/0.png",
		):  # fmt: skip
			with self.subTest(caminho), self.assertRaisesRegex(frappe.ValidationError, "não existe"):
				self.pedir(caminho)
		self.assertEqual(ProvedorFalso.pedidos, [])

	def test_resposta_estranha_do_provedor_nao_chega_na_tela_nem_fica_guardada(self):
		self.corpo("estilo")
		quadrado = "/planet/20261220_080001_pt/14/5949/8959.pbf"
		for nome, resposta in {
			"página no lugar do mapa": (200, "text/html", b"<script>alert(1)</script>"),
			"grande demais": (200, QUADRADO, b"0" * (mapa.MAIOR + 1)),
			"desvio para outro endereço": (302, QUADRADO, b""),
			"erro": (500, QUADRADO, b"SEGREDO"),
			"pediu calma": (429, QUADRADO, b""),
		}.items():
			ProvedorFalso.respostas[quadrado] = resposta
			with self.subTest(nome):
				frappe.cache.delete_value(mapa.PARADO)
				antes = len(self.caminhos())
				with self.assertRaisesRegex(frappe.ValidationError, "O mapa não respondeu"):
					self.pedir("14/5949/8959")
				self.assertEqual(self.caminhos()[antes:], [quadrado])
				with self.assertRaisesRegex(frappe.ValidationError, "O mapa não respondeu"):
					self.pedir("14/5949/8959")  # dentro da pausa não insiste
				self.assertEqual(len(self.caminhos()), antes + 1)
				self.assertFalse(self.pasta.exists() and list(self.pasta.iterdir()))

	def test_estilo_ou_versao_que_nao_conhecemos_e_recusado(self):
		for rota, corpo in (
			("/planet", {"tiles": ["https://outro.exemplo/../{z}"]}), ("/planet", []), ("/planet", {}),
			("/styles/bright", {"sprite": "http://169.254.169.254/x", "layers": []}), ("/styles/bright", {"layers": None}),
		):  # fmt: skip
			self.limpar()
			ProvedorFalso.respostas = respostas(self.url) | {rota: (200, "application/json", json.dumps(corpo).encode())}
			with self.subTest(corpo), self.assertRaisesRegex(frappe.ValidationError, "O mapa não respondeu"):
				self.pedir("estilo")

	def test_provedor_que_pinga_nao_segura_o_nosso_servidor(self):
		self.corpo("estilo")
		ProvedorFalso.pinga = True
		ProvedorFalso.respostas["/planet/20261220_080001_pt/14/5949/8959.pbf"] = (200, QUADRADO, b"q" * 300)  # 30 s
		prazo, mapa.PRAZO = mapa.PRAZO, 1
		self.addCleanup(setattr, mapa, "PRAZO", prazo)
		antes = time.monotonic()
		with self.assertRaisesRegex(frappe.ValidationError, "O mapa não respondeu"):
			self.pedir("14/5949/8959")
		self.assertLess(time.monotonic() - antes, 5)

	def test_no_maximo_quatro_buscas_no_provedor_ao_mesmo_tempo(self):
		for x in range(12):
			ProvedorFalso.respostas[f"/planet/20261220_080001_pt/14/{x}/0.pbf"] = (200, QUADRADO, b"q")
		ProvedorFalso.demora, ProvedorFalso.maximo = 0.1, 0
		site, erros = frappe.local.site, []

		def buscar(x):
			frappe.init(site)
			frappe.connect()
			try:
				mapa.OpenFreeMap().buscar(f"14/{x}/0")
			except Exception as erro:
				erros.append(erro)
			finally:
				frappe.destroy()

		fios = [threading.Thread(target=buscar, args=(x,)) for x in range(12)]
		[f.start() for f in fios]
		[f.join() for f in fios]
		self.assertEqual(erros, [])
		self.assertLessEqual(ProvedorFalso.maximo, 4)
		self.assertEqual(len(self.caminhos()), 2 + 12)  # o estilo e a versão, uma vez só para todos

	def test_sem_cadastro_ninguem_pede_o_mapa(self):
		with self.assertRaisesRegex(frappe.PermissionError, "Faça primeiro o seu cadastro"):
			self.pedir("estilo", frappe._dict(usuario="Administrator"))
		self.assertEqual(ProvedorFalso.pedidos, [])
		self.assertNotIn(mapa.pedaco, frappe.guest_methods)

	def test_so_a_equipe_escreve_o_endereco_e_a_configuracao_o_confere(self):
		config = frappe.get_doc(adaptadores.CONFIG)
		config.mapa_url = "http://169.254.169.254"
		with self.assertRaisesRegex(frappe.ValidationError, "Servidor de mapa"):
			config.save()
		frappe.db.rollback()
		self.ligar("Homologação", "")
		self.assertEqual(mapa.OpenFreeMap().origem, "https://tiles.openfreemap.org")


class TestMapaFicticio(ComMapa):
	def test_no_simulado_o_mapa_e_ficticio_e_igual_em_todo_lugar(self):
		estilo = json.loads(self.corpo("estilo"))
		self.assertEqual([f["attribution"] for f in estilo["sources"].values()], ["Mapa fictício"])
		aqui = self.corpo("17/47590/71670")
		self.assertEqual(aqui[:8], b"\x89PNG\r\n\x1a\n")
		self.assertEqual(self.corpo("3/2/4"), aqui)

	def test_no_simulado_a_equipe_escolhe_o_mapa_fora_do_ar(self):
		adaptadores.escolher_resposta(mapa.INTEGRACAO, "Fora do ar")
		with self.assertRaisesRegex(frappe.ValidationError, "O mapa não respondeu"):
			self.pedir("estilo")
