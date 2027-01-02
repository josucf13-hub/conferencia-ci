"""Distância da rota de caminhão (#93): a fronteira do servidor de rota.

O adaptador `rota_de_caminhao` tem o Simulado e, nos outros ambientes, o Valhalla (`rota.frete.valhalla`, #94), com a
mesma interface, sem mudar quem chama:

    distancia_km(paradas, eixos) -> km
        `paradas`: na ordem da rota, cada uma com `cep`, `latitude` e `longitude` (o ponto confirmado, #94b), em dict ou
        na linha da Parada da Carga; `eixos`: eixos do veículo (rota de caminhão).
        A rota passa por todos, na ordem, e o resultado é a soma dos trechos, em km, com uma casa decimal.
        Sem rota levanta LookupError; servidor fora do ar, demorando ou com resposta quebrada levanta
        ConnectionError; servidor que recusa o pedido (limite de distância, por exemplo) levanta Recusou.
    trechos(paradas, eixos) -> [Trecho(km, segundos)]
        O mesmo pedido, trecho a trecho, na ordem das Paradas: é o que a agenda (#96) e a previsão de chegada
        (#103) leem. O servidor real devolve o tempo de direção, sem descanso nem espera.
"""

from collections import namedtuple

import frappe
from frappe import _
from frappe.utils import flt

from rota.frete import ponto
from rota.nucleo import adaptadores

INTEGRACAO = "rota_de_caminhao"
SEM_ROTA = "Sem rota"
FORA = "Servidor de rota fora do ar"
KM_DE_RUA = 50  # fictício: sobe e desce de rua em cada trecho
CEP_POR_KM = 100  # fictício: 1 km a cada 100 de diferença entre os 5 primeiros dígitos dos CEPs
KM_POR_HORA = 60  # fictício: velocidade média do Simulado

Trecho = namedtuple("Trecho", "km segundos")


class ForaDoAr(frappe.ValidationError):
	"""O servidor não respondeu, já com o texto para a pessoa: quem pede em sequência pode parar de pedir."""


class Recusou(Exception):
	"""O servidor entendeu o pedido e não quis atender (limite de distância ou de paradas, pedido recusado)."""


class Simulado(adaptadores.Simulador):
	nome = "Rota de caminhão"
	campos = ("valhalla_url",)  # com o servidor de rota preenchido, o site de teste mede a distância de verdade
	respostas = ("Rota encontrada", SEM_ROTA, FORA)
	trava = adaptadores.FRETE
	respostas_fora = (FORA,)

	def trechos(self, paradas, eixos):
		"""FICTÍCIO: por trecho, 50 km mais 1 km a cada 100 de diferença nos 5 primeiros dígitos do CEP. Só o ponto do
		trajeto (#103), que não tem CEP, vai em linha reta."""
		resposta = self.proxima_resposta()
		if resposta == FORA:
			raise ConnectionError(FORA)
		if resposta == SEM_ROTA:
			raise LookupError(SEM_ROTA)
		km = (_km(a, b) for a, b in zip(paradas, paradas[1:]))
		return [Trecho(k, k / KM_POR_HORA * 3600) for k in km]

	def distancia_km(self, paradas, eixos):
		return round(sum(t.km for t in self.trechos(paradas, eixos)), 1)


def _km(a, b):
	if a.get("cep") and b.get("cep"):
		return KM_DE_RUA + abs(int(a.get("cep")[:5]) - int(b.get("cep")[:5])) / CEP_POR_KM
	if not all(ponto.no_brasil(flt(p.get("latitude")), flt(p.get("longitude"))) for p in (a, b)):  # como no Valhalla
		raise LookupError(SEM_ROTA)
	return ponto.metros(a, b) / 1000


def de_teste(fonte):
	"""A distância foi inventada pelo Simulado, e o piso que saiu dela também não vale: a tela diz."""
	return fonte == Simulado.nome


def _pedir(pedido, paradas, eixos):
	"""O resultado do adaptador; a recusa já vem explicada para a pessoa e nada é publicado."""
	adaptador = adaptadores.adaptador(INTEGRACAO)
	try:
		return pedido(adaptador)(paradas, eixos), getattr(adaptador, "nome", INTEGRACAO)
	except LookupError:
		frappe.throw(_("Não achamos uma rota de caminhão entre os locais informados. Confira o local de cada Parada no mapa."))
	except ConnectionError:
		frappe.throw(_("O cálculo da distância está fora do ar ou demorou demais agora. Tente de novo em alguns minutos."), ForaDoAr)
	except Recusou:
		frappe.throw(_("O servidor de rota recusou este pedido. A equipe foi avisada."))


def distancia(paradas, eixos):
	"""(km, quem calculou). A recusa já vem explicada para a pessoa."""
	return _pedir(lambda a: a.distancia_km, paradas, eixos)


def trechos(paradas, eixos):
	"""([Trecho(km, segundos)], quem calculou), na ordem das Paradas."""
	return _pedir(lambda a: a.trechos, paradas, eixos)
