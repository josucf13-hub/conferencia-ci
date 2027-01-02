"""NFS-e da mensalidade, pedida ao Asaas quando a cobrança está paga."""

import json

import frappe

from rota.nucleo.plano import asaas


def conferir_nfse(a, config):
	"""A NFS-e da mensalidade fica configurada na assinatura do Asaas; a da cobrança avulsa (caminhão novo no
	anual) é pedida quando ela está paga. Falha não desfaz nada: o job diário tenta de novo, e a assinatura
	criada antes da NFS-e ser configurada no Desk passa a ter."""
	if not (config.nfse_servico_codigo and a.asaas_assinatura):
		return
	api, impostos = asaas.adaptador(a), json.loads(config.nfse_impostos or "{}")
	try:
		if not a.nfse_configurada:
			api.nfse(a.asaas_assinatura, config.nfse_servico_codigo, config.nfse_servico_nome, impostos)
			a.db_set("nfse_configurada", 1)
		for c in a.cobrancas:
			if c.situacao == "Paga" and not c.nfse and not c.assinatura:  # a mensalidade, desta ou da assinatura anterior, já tem a dela
				c.db_set("nfse", api.nfse_avulsa(c.cobranca, c.valor, config.nfse_servico_codigo, config.nfse_servico_nome, impostos))
	except frappe.ValidationError:
		frappe.clear_last_message()
		frappe.log_error(f"Plano: NFS-e de {a.name} não configurada no Asaas")  # o job diário tenta de novo
