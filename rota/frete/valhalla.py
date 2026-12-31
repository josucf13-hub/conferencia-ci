"""Servidor de rota de caminhão (#94): o adaptador real do Valhalla, atrás da interface do Simulado.

O serviço é próprio, com endereço na Configuração do Emissor (só a equipe muda): `POST /route`, custo `truck`,
`axle_count` do veículo. A rota sai do ponto que a Empresa confirmou em cada Parada (#94b), nunca do CEP.

Cada falha vira um destes, e nenhuma deixa o piso ser calculado: LookupError (sem rota), ConnectionError (fora do
ar, demorou, resposta quebrada) ou `trajeto.Recusou` (limite do servidor). Só o texto fixo chega à pessoa; o corpo
que o servidor mandou vai para o Error Log.
"""

import frappe
import requests
from frappe import _
from frappe.utils import flt

from rota.frete import ponto, trajeto
from rota.nucleo import adaptadores

INTEGRACAO = trajeto.INTEGRACAO
CAMPO_ROTA = "valhalla_url"
# error_code do Valhalla (documentação da API de rota): 441 e 442 sem caminho; 170 regiões sem ligação; 171 sem
# via por perto. 150 e 154: passou do limite de paradas ou de distância (service_limits), que é do servidor.
SEM_CAMINHO = {170, 171, 441, 442}
LIMITE = {150, 154}


class Valhalla(adaptadores.Real):
	nome = "Rota de caminhão (Valhalla)"
	tempo = (3, 20)  # segundos para conectar e para ler a resposta

	def __init__(self, integracao=INTEGRACAO, rota_url=None):
		super().__init__(integracao)
		self.rota_url = rota_url or frappe.get_cached_doc(adaptadores.CONFIG).get(CAMPO_ROTA)

	@classmethod
	def pendencias(cls, config):
		if config.get(CAMPO_ROTA):
			return []
		return [_("falta {0}").format(_(frappe.get_meta(config.doctype).get_label(CAMPO_ROTA)))]

	def testar(self):
		dados = self._chamar("GET", self.rota_url, "/status")
		if not dados.get("tileset_last_modified"):  # `has_tiles` só vem com allow_verbose, desligado por padrão
			frappe.throw(_("O servidor de rota respondeu, mas sem mapa carregado."))
		return _("O servidor de rota respondeu (Valhalla {0}).").format(frappe.utils.escape_html(str(dados.get("version"))))

	def distancia_km(self, paradas, eixos):
		return round(sum(t.km for t in self.trechos(paradas, eixos)), 1)

	def trechos(self, paradas, eixos):
		"""Um trecho por par de Paradas seguidas, na ordem: o que o servidor devolve em `legs`."""
		pontos = [(flt(p.get("latitude")), flt(p.get("longitude"))) for p in paradas]
		if not all(ponto.no_brasil(*p) for p in pontos):  # Parada sem ponto confirmado
			raise LookupError(trajeto.SEM_ROTA)
		# O mesmo ponto em seguida é o mesmo lugar: trecho de zero, sem perguntar ao servidor.
		unicos = [p for i, p in enumerate(pontos) if i == 0 or p != pontos[i - 1]]
		if len(unicos) < 2:
			return [trajeto.Trecho(0, 0) for _par in pontos[1:]]
		pedido = {
			"locations": [{"lat": lat, "lon": lon, "type": "break"} for lat, lon in unicos],
			"costing": "truck",
			"costing_options": {"truck": {"axle_count": int(eixos)}},
			"units": "kilometers",
		}
		legs = self._legs(self._chamar("POST", self.rota_url, "/route", pedido), len(unicos) - 1)
		legs = iter(legs)
		return [trajeto.Trecho(0, 0) if a == b else next(legs) for a, b in zip(pontos, pontos[1:])]

	def _legs(self, dados, esperados):
		try:
			trip = dados["trip"]
			legs = [trajeto.Trecho(float(x["summary"]["length"]), float(x["summary"]["time"])) for x in trip["legs"]]
			if trip["units"] != "kilometers" or len(legs) != esperados or not all(
				0 <= t.km < float("inf") and 0 <= t.segundos < float("inf") for t in legs
			):  # a comparação também recusa NaN
				raise ValueError
		except (KeyError, TypeError, ValueError):
			self._quebrou("Resposta da rota fora do formato", dados)
		return legs

	def _chamar(self, metodo, base, caminho, corpo=None):
		"""O JSON da resposta 200. O endereço vem só da configuração; sem seguir redirecionamento."""
		if not base:
			self._quebrou("Falta o endereço do servidor na Configuração do Emissor", None)
		url = adaptadores.endereco_de_servico(base, self.nome) + caminho
		try:
			resposta = requests.request(metodo, url, json=corpo, timeout=self.tempo, allow_redirects=False)
		except requests.RequestException as erro:
			frappe.log_error(f"{self.nome}: sem resposta", repr(erro))
			raise ConnectionError(trajeto.FORA) from erro
		try:
			dados = resposta.json()
		except ValueError:
			dados = None
		if resposta.status_code == 200 and dados is not None:
			return dados
		codigo = dados.get("error_code") if isinstance(dados, dict) else None
		if resposta.status_code == 400 and codigo in SEM_CAMINHO:
			raise LookupError(trajeto.SEM_ROTA)
		if resposta.status_code == 400 and codigo in LIMITE:
			frappe.log_error(f"{self.nome}: limite do servidor", resposta.text[:500])
			raise trajeto.Recusou(codigo)
		self._quebrou(f"HTTP {resposta.status_code}", resposta.text[:500])

	def _quebrou(self, motivo, detalhe):
		frappe.log_error(f"{self.nome}: {motivo}", repr(detalhe)[:1000])
		raise ConnectionError(trajeto.FORA)
