"""Valor da Assinatura e repasse pelo split: por veículo de tração, mensal ou anual."""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, date_diff, flt, getdate, now_datetime

from rota.nucleo import adaptadores, auditoria, correio, modelos_de_email
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import com_operadora
from rota.nucleo.plano import asaas
from rota.nucleo.plano.ciclo import da_assinatura, gravar_cobranca, inicio_do_periodo, ligada


def ao_mudar_veiculo(doc, method=None):
	"""doc_events do Veiculo: o valor novo vale para a cobrança seguinte."""
	if doc.tipo != "Tração" and not doc.has_value_changed("tipo"):
		return
	if doc.empresa:
		emitente = frappe.db.get_value("Empresa", doc.empresa, "emitente")
	else:
		pessoa = frappe.db.get_value("Caminhoneiro", doc.caminhoneiro, "pessoa")
		emitente = pessoa and frappe.db.get_value("Emitente", {"pessoa": pessoa, "cnpj": ["is", "set"]}, order_by="modified desc")
	nome = emitente and frappe.db.get_value("Assinatura", {"emitente": emitente, "situacao": "Assinada"})
	if nome and ligada():
		try:
			atualizar_valor(frappe.get_doc("Assinatura", nome))
		except Exception:
			frappe.log_error(f"Plano: valor de {nome} não mudou no Asaas")  # o job diário tenta de novo


CONTRATADO = {"plano_preco_veiculo": "preco_veiculo", "plano_preco_fixo": "preco_fixo", "plano_desconto_anual": "desconto_anual"}


def precos(a, config):
	"""Os de quem já assinou são os do dia em que assinou: mudar a tabela no Desk não muda o plano de ninguém (cobranca.md, 4)."""
	if a.situacao == "Assinada" and a.preco_veiculo:
		return frappe._dict({campo: a.get(contratado) for campo, contratado in CONTRATADO.items()})
	return config


def valor_mensal(a, config):
	"""(valor por mês, veículos de tração, se é o valor fixo)."""
	config = precos(a, config)
	empresa_ = frappe.db.get_value("Empresa", {"emitente": a.emitente})
	if empresa_:
		veiculos = frappe.db.count("Veiculo", {"empresa": empresa_, "tipo": "Tração"})
		if not veiculos:
			return flt(config.plano_preco_fixo), 0, True
	else:
		pessoa = frappe.db.get_value("Emitente", a.emitente, "pessoa")
		caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa}) or ""
		veiculos = frappe.db.count("Veiculo", {"caminhoneiro": caminhoneiro, "tipo": "Tração"})
	return flt(config.plano_preco_veiculo) * max(veiculos, 1), veiculos, False


def valor_anual(mensal, config):
	return flt(mensal * 12 * (1 - flt(config.plano_desconto_anual) / 100), 2)


def cadeia_de_repasse(a):
	"""Split do Asaas pela cadeia da Entidade de origem do caminhoneiro com CNPJ. Vazio na cadeia da CNTA."""
	if frappe.db.exists("Empresa", {"emitente": a.emitente}):
		return []  # shortcut: a Empresa ainda não tem Entidade de origem; entra com o Frete
	pessoa = frappe.db.get_value("Emitente", a.emitente, "pessoa")
	origem = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa}, "entidade_origem")
	cadeia = _cadeia(origem)
	if any(e.cnta for e in cadeia):
		return []
	return [
		{"walletId": e.carteira_asaas, "percentualValue": flt(e.percentual_repasse)}
		for e in cadeia
		if e.carteira_asaas and flt(e.percentual_repasse) > 0
	]


def na_cadeia_da_cnta(entidade):
	return bool(entidade.cnta) or any(e.cnta for e in _cadeia(entidade.entidade_pai))


def _cadeia(nome):
	cadeia, vistas = [], set()
	while nome and nome not in vistas:
		vistas.add(nome)
		e = frappe.db.get_value(
			"Entidade", nome, ["name", "entidade_pai", "percentual_repasse", "carteira_asaas", "cnta"], as_dict=True
		)
		if not e:
			break
		cadeia.append(e)
		nome = e.entidade_pai
	return cadeia


def atualizar_valor(a):
	if a.pausada_em:
		return  # a vencida que falta pagar fica com o valor dela; o job diário muda depois de retomar
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	mensal, _veiculos, _fixo = valor_mensal(a, config)
	novo = mensal if a.ciclo == "Mensal" else valor_anual(mensal, precos(a, config))
	if flt(novo, 2) == flt(a.valor, 2):
		return
	repasse = cadeia_de_repasse(a)
	api = asaas.adaptador(a)
	api.mudar(a.asaas_assinatura, novo, repasse)
	antes = a.valor
	avulsa = _proporcional(a, flt(novo) - flt(a.valor)) if a.ciclo == "Anual" else 0
	if avulsa:
		# shortcut: se a gravação abaixo falhar depois da cobrança criada, ela fica só no Asaas (externalReference
		# aponta a Assinatura); trocar por fila com reconciliação se acontecer.
		descricao = com_operadora(_("Plano Nota Fácil Caminhoneiro: veículo de tração novo até a renovação"))
		gravar_cobranca(a, api.avulsa(a.asaas_cliente, avulsa, getdate(), descricao, a.name, repasse))
	a.update({"valor": novo, "repasse": frappe.as_json(repasse)})
	a.save(ignore_permissions=True)
	auditoria.registrar("Valor do plano mudou", mudanca={"de": antes, "para": novo, "avulsa": avulsa}, documento=a)


def _proporcional(a, diferenca):
	"""No anual, a parte da diferença por ano que cabe ao tempo que falta de cada ano já pago."""
	hoje, total = getdate(), 0
	for c in a.cobrancas:
		if c.situacao == "Paga" and da_assinatura(c, a):
			inicio = inicio_do_periodo(c)
			fim = add_months(inicio, 12)
			if fim > hoje:
				total += diferenca * date_diff(fim, max(hoje, inicio)) / date_diff(fim, inicio)
	return flt(total, 2) if diferenca > 0 else 0


def conferir_uso(a, config):
	limite = cint(config.plano_alerta_notas)
	if not limite or (a.alerta_uso_em and date_diff(getdate(), a.alerta_uso_em) < 30):
		return
	_mensal, veiculos, _fixo = valor_mensal(a, config)
	notas = frappe.db.count(
		"Documento da Nota",
		{"emitente": a.emitente, "tipo": "CT-e", "situacao": "Autorizado", "creation": [">=", add_days(now_datetime(), -30)]},
	)
	if notas <= limite * max(veiculos, 1):
		return
	for destino in (config.alertas_destino or "").split():
		correio.enviar(
			destino,
			modelos_de_email.USO_ACIMA,
			{"notas": notas, "veiculos": veiculos, "assinatura": a.name},
		)
	a.db_set("alerta_uso_em", getdate())
	auditoria.registrar("Alerta de uso acima do normal", mudanca={"notas": notas, "veiculos": veiculos}, documento=a)
