"""O mapa em que a Empresa, ou o Caminhoneiro no Frete externo (#107), arrasta o marcador até o portão (#94b), servido por nós.

O navegador nunca fala com o provedor: pede `pedaco` com um nome de uma lista fechada, e o servidor busca só na
origem da Configuração do Emissor. Assim o IP da pessoa não sai e ela nunca escolhe endereço.

Provedor: OpenFreeMap. O autor aceita uso comercial (github.com/hyperknot/openfreemap/issues/149) e servidor
intermediário com cache (discussions/150), nestas condições, que este arquivo cumpre: só o que a tela pede, no máximo
4 buscas ao mesmo tempo, pausa depois de erro, User-Agent próprio, até 30 dias e 500 MB guardados e atribuição na tela.
"""

import gzip
import hashlib
import json
import re
import time
import zlib
from contextlib import contextmanager
from pathlib import Path

import frappe
import requests
import urllib3
from frappe import _
from frappe.rate_limiter import rate_limit
from redis.exceptions import LockError
from werkzeug.wrappers import Response

from rota.frete import papel
from rota.nucleo import adaptadores

INTEGRACAO = "mapa"
CAMPO = "mapa_url"
ORIGEM = "https://tiles.openfreemap.org"
AGENTE = "bom-trecho-mapa/1.0"
DIA = 24 * 60 * 60
JUNTOS = 4  # buscas no provedor ao mesmo tempo
PARADO = "mapa:parado"
PRAZO = 10  # segundos para um arquivo inteiro
PAUSA = 60  # segundos sem procurar o provedor depois de um erro dele
MAIOR = 3 * 1024 * 1024  # bytes de um arquivo
TETO = 500 * 1024 * 1024  # bytes guardados no disco
JSON, PNG = "application/json", "image/png"
QUADRADO, LETRAS = "application/vnd.mapbox-vector-tile", "application/x-protobuf"
ATRIBUICAO = (
	'<a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> '
	'<a href="https://www.openmaptiles.org/" target="_blank" rel="noopener">© OpenMapTiles</a> '
	'Dados do <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>'
)
RE_QUADRADO = re.compile(r"(\d{1,2})/(\d{1,7})/(\d{1,7})", re.ASCII)
RE_LETRAS = re.compile(r"letras/Noto Sans (Regular|Bold|Italic)/(\d{1,5})-(\d{1,5})", re.ASCII)
RE_ICONES = re.compile(r"icones/mapa(@2x)?\.(json|png)")


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=2000, seconds=600, ip_based=False, user_based=True)
def pedaco(caminho: str):
	"""`estilo`, `{z}/{x}/{y}`, `letras/{fonte}/{faixa}` ou `icones/mapa[@2x].json|png`. Sai compactado."""
	papel.ativo()
	try:
		tipo, corpo = adaptadores.adaptador(INTEGRACAO).buscar(caminho)
	except LookupError:
		frappe.throw(_("Esse pedaço do mapa não existe."))
	except ConnectionError:
		frappe.throw(_("O mapa não respondeu. Marque o local sem ele ou tente de novo daqui a pouco."))
	return Response(
		corpo,
		content_type=tipo,
		headers={"Content-Encoding": "gzip", "Cache-Control": f"private, max-age={DIA}", "X-Content-Type-Options": "nosniff"},
	)


def _estilo(**partes):
	return JSON, gzip.compress(json.dumps({"version": 8, **partes}).encode())


def _quadrado(caminho, zoom_maximo):
	"""(z, x, y) dentro da faixa do zoom, ou None."""
	if not (m := RE_QUADRADO.fullmatch(caminho)):
		return None
	z, x, y = (int(n) for n in m.groups())
	return (z, x, y) if z <= zoom_maximo and x < 2**z and y < 2**z else None


class Simulado(adaptadores.Simulador):
	"""Um mapa fictício, igual em todo lugar e sem rede: o mesmo desenho de quadra em cada quadrado."""

	nome = "Mapa da Parada"
	respostas = ("Mapa fictício", "Fora do ar")
	campos = ("mapa_url",)  # com o servidor de mapa preenchido, o site de teste mostra o mapa de verdade
	trava = adaptadores.FRETE

	def buscar(self, caminho):
		if caminho == "estilo":
			if self.proxima_resposta() == "Fora do ar":
				raise ConnectionError
			fonte = {"type": "raster", "tiles": ["rota://{z}/{x}/{y}"], "tileSize": 256, "maxzoom": 19, "attribution": "Mapa fictício"}
			return _estilo(sources={"mapa": fonte}, layers=[{"id": "mapa", "type": "raster", "source": "mapa"}])
		if _quadrado(caminho, 19):
			return PNG, gzip.compress(Path(frappe.get_app_path("rota", "frete", "dados", "mapa_ficticio.png")).read_bytes())
		raise LookupError(caminho)


class OpenFreeMap(adaptadores.Real):
	nome = "Mapa da Parada (OpenFreeMap)"
	tempo = (3, 5)  # segundos para conectar e para cada leitura

	def __init__(self, integracao=INTEGRACAO):
		super().__init__(integracao)
		self.origem = frappe.get_cached_doc(adaptadores.CONFIG).get(CAMPO) or ORIGEM

	def testar(self):
		self._baixar("/planet", JSON)
		return _("O servidor de mapa respondeu.")

	def buscar(self, caminho):
		if caminho == "estilo":
			return _estilo(**self._base()["estilo"])
		if q := _quadrado(caminho, 14):
			return QUADRADO, self._arquivo("/planet/{}/{}/{}/{}.pbf".format(self._base()["versao"], *q), QUADRADO)
		if (m := RE_LETRAS.fullmatch(caminho)) and int(m[2]) % 256 == 0 and int(m[3]) == int(m[2]) + 255 <= 65535:
			return LETRAS, self._arquivo(f"/fonts/Noto%20Sans%20{m[1]}/{m[2]}-{m[3]}.pbf", LETRAS)
		if m := RE_ICONES.fullmatch(caminho):
			tipo = JSON if m[2] == "json" else PNG
			return tipo, self._arquivo(f"/sprites/{self._base()['icones']}{m[1] or ''}.{m[2]}", tipo)
		raise LookupError(caminho)

	def _base(self):
		"""O estilo já apontado para nós e a versão dos mapas, que o provedor troca toda semana. Vale um dia."""
		chave = f"mapa:base:{self.origem}"
		if base := frappe.cache.get_value(chave):
			return base
		with _vaga("base"):
			return frappe.cache.get_value(chave, use_local_cache=False) or self._buscar_base(chave)

	def _buscar_base(self, chave):
		try:
			estilo, planeta = json.loads(self._baixar("/styles/bright", JSON)), json.loads(self._baixar("/planet", JSON))
			fonte = {"type": "vector", "tiles": ["rota://{z}/{x}/{y}"], "maxzoom": 14, "attribution": ATRIBUICAO}
			base = {
				"versao": re.search(r"/planet/([\w-]+)/\{z\}/\{x\}/\{y\}\.pbf$", planeta["tiles"][0])[1],
				"icones": re.search(r"/sprites/([\w-]+/[\w-]+)$", estilo["sprite"])[1],
				"estilo": {
					"sources": {"openmaptiles": fonte},
					"sprite": "rota://icones/mapa",
					"glyphs": "rota://letras/{fontstack}/{range}",
					"layers": [c for c in estilo["layers"] if c.get("source", "openmaptiles") == "openmaptiles"],
				},
			}
		except (ValueError, KeyError, IndexError, TypeError, AttributeError):
			self._falhou("formato que não conhecemos")
		frappe.cache.set_value(chave, base, expires_in_sec=DIA)
		return base

	def _arquivo(self, rota, tipo):
		"""O arquivo guardado, compactado, ou o do provedor."""
		guardado = Path(frappe.get_site_path("private", "mapa"), hashlib.sha256((self.origem + rota).encode()).hexdigest())
		if (corpo := _ler(guardado)) is not None:
			return corpo
		with _vaga(rota):
			if (corpo := _ler(guardado)) is None:  # outro pedido pode ter trazido o mesmo arquivo
				corpo = gzip.compress(self._baixar(rota, tipo))
				_guardar(guardado, corpo)
			return corpo

	def _baixar(self, rota, tipo):
		if frappe.cache.get_value(PARADO):
			raise ConnectionError("em pausa")
		corpo, fim = b"", time.monotonic() + PRAZO
		try:
			with requests.get(
				self.origem + rota, headers={"User-Agent": AGENTE}, timeout=self.tempo, allow_redirects=False, stream=True
			) as r:
				if r.status_code != 200 or r.headers.get("Content-Type", "").split(";")[0].strip() != tipo:
					self._falhou(f"HTTP {r.status_code}, {r.headers.get('Content-Type')}")
				# read1 devolve o que já chegou: quem pinga byte a byte não segura o prazo, como seguraria iter_content.
				while parte := r.raw.read1(65536, decode_content=True):
					corpo += parte
					if len(corpo) > MAIOR or time.monotonic() > fim:
						self._falhou("grande ou lento demais")
		except (requests.RequestException, urllib3.exceptions.HTTPError) as erro:
			self._falhou(type(erro).__name__)
		return corpo

	def _falhou(self, motivo):
		"""Para de procurar o provedor por PAUSA segundos: a tela segue sem o mapa, e ele não recebe insistência."""
		frappe.cache.set_value(PARADO, 1, expires_in_sec=PAUSA)
		frappe.log_error("Mapa: o provedor falhou", f"{self.origem}: {motivo}")
		raise ConnectionError(motivo)


@contextmanager
def _vaga(rota):
	"""Uma das JUNTOS vagas de busca no provedor, somando todos os processos. O mesmo arquivo cai sempre na mesma."""
	vaga = frappe.cache.lock(f"mapa:vaga:{zlib.crc32(rota.encode()) % JUNTOS}", timeout=30, blocking_timeout=PRAZO)
	try:
		with vaga:
			yield
	except LockError:
		raise ConnectionError("sem vaga") from None


def _ler(arquivo):
	try:
		return arquivo.read_bytes() if time.time() - arquivo.stat().st_mtime < 30 * DIA else None
	except FileNotFoundError:
		return None


def _guardar(arquivo, corpo):
	"""Guarda e apaga os mais velhos até caber no TETO. Sem conseguir guardar, o mapa sai do mesmo jeito.

	shortcut: soma a pasta a cada arquivo novo (uns 10 mil no TETO); guarde o total se isso aparecer na medição.
	"""
	try:
		arquivo.parent.mkdir(exist_ok=True)
		novo = arquivo.with_suffix(f".{frappe.generate_hash(length=8)}")
		novo.write_bytes(corpo)
		novo.replace(arquivo)
		velhos = sorted((a.stat().st_mtime, a.stat().st_size, a) for a in arquivo.parent.iterdir())
		sobra = sum(tamanho for _quando, tamanho, _a in velhos) - TETO
		for _quando, tamanho, velho in velhos:
			if sobra <= 0:
				break
			velho.unlink(missing_ok=True)
			sobra -= tamanho
	except OSError:
		frappe.log_error("Mapa: não deu para guardar no disco")
