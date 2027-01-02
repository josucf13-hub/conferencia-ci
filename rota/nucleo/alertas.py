"""Alertas da equipe da plataforma (#73): a equipe sabe antes de o caminhoneiro reclamar.

A cada 5 minutos o `conferir` pergunta a cada fronteira monitorada se está no ar (o `fora` do adaptador) e
olha a taxa de rejeição da última hora. Cada problema abre um Alerta e manda um e-mail aos destinos da
Configuração uma vez só; quando passa, o Alerta fecha e manda outro e-mail. Quem acha o problema por
conta própria (a emissão diária da homologação, a cópia da trilha) chama `abrir` e `fechar`.
"""

import time

import frappe
from frappe import _
from frappe.utils import cint, get_url_to_form, now_datetime

from rota.nucleo import adaptadores, correio, modelos_de_email

# Autorizadores do CT-e e do MDF-e, Emissor Nacional, ANTT e Asaas (spec #51, história 120).
MONITORADAS = ("autorizador_cte", "autorizador_mdfe", "emissor_nacional", "ciot", "asaas")
REJEICAO = "Taxa de rejeição"
CHAMADO = "Chamado que não saiu: "
# shortcut: limites fixos no código, como em entrar.py; levar para a Configuração se a operação pedir.
JANELA_MINUTOS = 60
MINIMO_DE_RESPOSTAS = 20  # abaixo disso, poucas rejeições já pareceriam taxa alta
TAXA_MAXIMA = 0.3
_CHAVE = "rota:respostas_autorizador"


def conferir():
	"""Job a cada 5 minutos."""
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	for integracao in MONITORADAS:
		classe, simulador = adaptadores.classe(integracao), adaptadores.simulador(integracao)
		if not classe or (simulador.chave and not cint(config.get(simulador.chave))):
			continue
		alvo = simulador.nome
		try:
			fora = classe(integracao).fora()
		except Exception as erro:  # a própria conferência quebrou: conta como fora
			fora = [f"{alvo}: {erro}"]
		if fora:
			abrir(alvo, "\n".join(fora))
		else:
			fechar(alvo)
	_conferir_rejeicao()
	_conferir_chamados()


def abrir(alvo, motivo, de_novo=False):
	"""Abre o Alerta de `alvo` e avisa. Já aberto, não repete o aviso, a não ser que haja motivo `de_novo`."""
	if aberto := frappe.db.get_value("Alerta", {"alvo": alvo, "resolvido_em": ["is", "not set"]}):
		if not de_novo:
			return
		frappe.db.set_value("Alerta", aberto, "motivo", motivo)
	else:
		frappe.get_doc({"doctype": "Alerta", "alvo": alvo, "motivo": motivo, "aberto_em": now_datetime()}).insert(
			ignore_permissions=True
		)
	_avisar(modelos_de_email.ALERTA, {"alvo": alvo, "motivo": motivo})


def fechar(alvo):
	nome = frappe.db.get_value("Alerta", {"alvo": alvo, "resolvido_em": ["is", "not set"]})
	if not nome:
		return
	frappe.db.set_value("Alerta", nome, "resolvido_em", now_datetime())
	_avisar(modelos_de_email.ALERTA_RESOLVIDO, {"alvo": alvo})


def contar_resposta(rejeitada):
	"""Cada resposta final do autorizador a um CT-e ou MDF-e, para a taxa de rejeição."""
	minuto = int(time.time() // 60)
	for campo in ("total", "rejeitadas") if rejeitada else ("total",):
		chave = frappe.cache.make_key(f"{_CHAVE}:{campo}:{minuto}")
		frappe.cache.incrby(chave, 1)
		frappe.cache.expire(chave, (JANELA_MINUTOS + 5) * 60)


def contagem():
	"""(respostas, rejeitadas) na última hora."""
	agora = int(time.time() // 60)
	minutos = range(agora - JANELA_MINUTOS + 1, agora + 1)
	total, rejeitadas = (
		sum(cint(v) for v in frappe.cache.mget([frappe.cache.make_key(f"{_CHAVE}:{campo}:{m}") for m in minutos]))
		for campo in ("total", "rejeitadas")
	)
	return total, rejeitadas


def _conferir_rejeicao():
	total, rejeitadas = contagem()
	if total >= MINIMO_DE_RESPOSTAS and rejeitadas / total >= TAXA_MAXIMA:
		abrir(REJEICAO, _("{0} de {1} respostas dos autorizadores na última hora foram rejeição.").format(rejeitadas, total))
	elif rejeitadas / max(total, 1) < TAXA_MAXIMA:
		fechar(REJEICAO)


def _conferir_chamados():
	"""A fila do Frappe desiste sem avisar ninguém: o pedido da pessoa ficaria parado ali (#74)."""
	for fila in frappe.get_all("Email Queue", {"reference_doctype": "Chamado", "status": "Error"}, ["name", "reference_name"]):
		alvo = f"{CHAMADO}{fila.reference_name}"
		if not frappe.db.exists("Alerta", {"alvo": alvo}):  # fechado à mão, não abre outra vez
			abrir(alvo, _("O e-mail deste chamado não chegou ao Helpdesk, e a pessoa já foi avisada de que ele foi recebido. Chamado: {0} . Na fila, toque em Retry Sending: {1}").format(
				get_url_to_form("Chamado", fila.reference_name), get_url_to_form("Email Queue", fila.name)
			))  # fmt: skip
	for alvo in frappe.get_all("Alerta", {"alvo": ["like", f"{CHAMADO}%"], "resolvido_em": ["is", "not set"]}, pluck="alvo"):
		if frappe.db.exists("Email Queue", {"reference_doctype": "Chamado", "reference_name": alvo.removeprefix(CHAMADO), "status": "Sent"}):
			fechar(alvo)


def _avisar(modelo, dados):
	# shortcut: só e-mail; Telegram ou ntfy (arquitetura, Monitoramento) ficam com os alertas do Grafana.
	for destino in (frappe.db.get_single_value(adaptadores.CONFIG, "alertas_destino") or "").split():
		correio.enviar(destino, modelo, {**dados, "quando": correio.agora()})
