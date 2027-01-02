"""Período e cobranças da Assinatura: o que está aberto, pago, e até quando o plano vale."""

import frappe
from frappe.utils import add_days, add_months, flt, getdate

from rota.nucleo import adaptadores

ABERTAS = ("Pendente", "Vencida")
PRAZO = 7  # dias de atraso tolerados; no 8º a emissão para
PAGAS = ("Paga", "Devolução pedida", "Devolvida")


def ligada(config=None):
	config = config or frappe.get_cached_doc(adaptadores.CONFIG)
	# Em Produção sem o webhook, o app não saberia do pagamento e bloquearia quem pagou.
	avisado = config.ambiente != "Produção" or config.asaas_token_webhook
	return bool(config.cobranca_ativa and flt(config.plano_preco_veiculo) and flt(config.plano_preco_fixo) and avisado)


def fim_do_pago(a):
	"""Último dia coberto pelas cobranças pagas (sem devolução) da assinatura, ou None."""
	# O ciclo é o de quando a cobrança nasceu: quem troca de mensal para anual não estica o mês que já pagou.
	return max((
		add_days(add_months(inicio_do_periodo(c), 12 if (c.ciclo or a.ciclo) == "Anual" else 1), -1)
		for c in a.cobrancas if c.situacao == "Paga" and c.assinatura
	), default=None)  # fmt: skip


def meses(a):
	return 12 if a.ciclo == "Anual" else 1


def renovacao(a):
	"""Começo do próximo período a pagar na assinatura de agora: o da cobrança em aberto mais antiga, ou o seguinte ao
	último pago. None antes da primeira cobrança."""
	da_vez = [c for c in a.cobrancas if da_assinatura(c, a)]
	aberta = min((inicio_do_periodo(c) for c in da_vez if c.situacao in ABERTAS), default=None)
	pago = max((inicio_do_periodo(c) for c in da_vez if c.situacao == "Paga"), default=None)
	return aberta or (pago and add_months(pago, meses(a)))


def inicio_do_periodo(c):
	"""Primeiro dia coberto pela cobrança: o vencimento, ou o dia do pagamento se ela recomeçou o plano."""
	return getdate(c.inicio or c.vencimento)


def da_assinatura(c, a):
	return c.assinatura and c.assinatura == a.asaas_assinatura


def gravar_cobranca(a, cobranca):
	"""Inclui ou atualiza a linha da cobrança. Evento fora de ordem não desfaz pagamento nem devolução."""
	linha = next((c for c in a.cobrancas if c.cobranca == cobranca["id"]), None) or a.append(
		"cobrancas", {"cobranca": cobranca["id"]}
	)
	antes, nova = linha.situacao, cobranca["situacao"]
	if (antes in PAGAS and nova in ABERTAS) or (antes == "Devolvida" and nova != "Devolvida"):
		nova = antes
	linha.update({"vencimento": cobranca["vencimento"], "valor": cobranca["valor"], "situacao": nova})
	linha.link = cobranca.get("link") or linha.link
	linha.forma = cobranca.get("forma") or linha.forma
	linha.assinatura = cobranca.get("assinatura") or linha.assinatura
	linha.ciclo = linha.ciclo or a.ciclo
	return antes, nova
