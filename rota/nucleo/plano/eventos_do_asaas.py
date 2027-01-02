"""Webhook do Asaas e o simulador de pagamento do Desk."""

import hmac
import json
import secrets

import frappe
from frappe import _
from frappe.database.utils import commit_after_response
from frappe.utils import get_url, getdate

from rota.nucleo import adaptadores, auditoria
from rota.nucleo.plano import patrocinio
from rota.nucleo.plano.asaas import Asaas, Simulado, adaptador
from rota.nucleo.plano.atraso import retomar_assinatura
from rota.nucleo.plano.avisos import avisar_cobranca
from rota.nucleo.plano.ciclo import ABERTAS, fim_do_pago, gravar_cobranca

# Só o que `processar_evento` usa: muda a situação da cobrança ou tira a assinatura.
EVENTOS = (
	"PAYMENT_CREATED", "PAYMENT_UPDATED", "PAYMENT_CONFIRMED", "PAYMENT_RECEIVED", "PAYMENT_OVERDUE", "PAYMENT_DELETED",
	"PAYMENT_RESTORED", "PAYMENT_REFUND_IN_PROGRESS", "PAYMENT_REFUNDED", "SUBSCRIPTION_INACTIVATED", "SUBSCRIPTION_DELETED",
)  # fmt: skip


@frappe.whitelist(methods=["POST"])
def criar_webhook():
	"""Botão do Desk: cadastra no Asaas o endereço deste site com um token novo, que fica gravado na Configuração."""
	frappe.only_for("System Manager")
	api = adaptador()
	if isinstance(api, Simulado):
		frappe.throw(_("Preencha antes o campo Asaas: chave de API e salve."))
	url = get_url("/api/method/rota.nucleo.plano.webhook")
	if not url.startswith("https://"):
		frappe.throw(_("O Asaas só entrega em endereço https. O endereço deste site é {0}.").format(url))
	email = frappe.db.get_single_value("Operadora do App", "email")
	if not email:
		frappe.throw(_("Preencha antes o e-mail em Operadora do App: é para ele que o Asaas avisa quando o webhook para."))
	config = frappe.get_doc(adaptadores.CONFIG)
	config.asaas_token_webhook = token = secrets.token_urlsafe(48)  # ao salvar, o campo vira asteriscos
	config.save()  # antes do Asaas: se ele recusar, a requisição desfaz e vale o token de antes
	criou = api.webhook(url, email, EVENTOS, token)
	return (_("Webhook criado no Asaas: {0}") if criou else _("Webhook atualizado no Asaas, com token novo: {0}")).format(url)


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # webhook do Asaas, só com o authToken do Desk
def webhook():
	"""Endereço cadastrado no Asaas. Só aceita com o authToken do Desk no cabeçalho asaas-access-token."""
	recebido = frappe.get_request_header("asaas-access-token") or ""
	esperado = frappe.get_doc(adaptadores.CONFIG).get_password("asaas_token_webhook", raise_exception=False) or ""
	if not esperado or not hmac.compare_digest(recebido.encode(), esperado.encode()):
		raise frappe.AuthenticationError
	try:
		evento = json.loads(frappe.request.get_data() or b"{}")
	except ValueError:
		frappe.throw(_("Evento inválido."))
	processar_evento(evento)
	return {"ok": True}


def processar_evento(evento):
	"""Guarda o evento pela chave dele e aplica. Devolve False se o mesmo evento já tinha chegado."""
	if not isinstance(evento, dict) or not evento.get("id") or not evento.get("event"):
		frappe.throw(_("Evento sem id."))
	pagamento = evento.get("payment") or {}
	assinatura = pagamento.get("subscription") or (evento.get("subscription") or {}).get("id")
	if frappe.db.exists("Evento Asaas", evento["id"]):
		return False
	try:
		frappe.get_doc(
			{
				"doctype": "Evento Asaas", "evento_id": evento["id"], "tipo": evento["event"],
				"cobranca": pagamento.get("id"), "assinatura": assinatura,
			}
		).insert(ignore_permissions=True)  # fmt: skip
	except frappe.DuplicateEntryError:
		return False  # a mesma entrega ao mesmo tempo: a outra já processa
	if pagamento.get("id"):
		_evento_de_cobranca(evento["event"], pagamento)
	elif assinatura and evento["event"] in ("SUBSCRIPTION_DELETED", "SUBSCRIPTION_INACTIVATED"):
		nome = frappe.db.get_value("Assinatura", {"asaas_assinatura": assinatura})
		a = nome and frappe.get_doc("Assinatura", nome, for_update=True)
		eco_da_pausa = evento["event"] == "SUBSCRIPTION_INACTIVATED" and a and a.pausada_em
		# Sem asaas_assinatura, o cancelar daqui já tirou: o evento é o eco dele.
		if a and a.asaas_assinatura == assinatura and not eco_da_pausa:
			# Removida ou inativada no painel do Asaas: o período já pago segue até o fim.
			a.update({"situacao": "Cancelada", "asaas_assinatura": None, "emite_ate": fim_do_pago(a)})
			a.save(ignore_permissions=True)
			auditoria.registrar("Plano cancelado no Asaas", mudanca={"evento": evento["event"]}, documento=a)
			patrocinio.acabou_no_asaas(a)
	return True


def _evento_de_cobranca(tipo, pagamento):
	nome = frappe.db.get_value("Cobranca da Assinatura", {"cobranca": pagamento["id"]}, "parent") or (
		pagamento.get("subscription") and frappe.db.get_value("Assinatura", {"asaas_assinatura": pagamento["subscription"]})
	)
	if not nome:
		return  # cobrança que não é de um plano daqui
	a = frappe.get_doc("Assinatura", nome, for_update=True)
	cobranca = Asaas.cobranca(pagamento)
	if tipo == "PAYMENT_DELETED":
		cobranca["situacao"] = "Removida"
	esperado = next((c.valor for c in a.cobrancas if c.cobranca == cobranca["id"]), 0)
	if tipo == "PAYMENT_CREATED" and any(c.cobranca == cobranca["id"] and c.situacao == "Removida" for c in a.cobrancas):
		cobranca["situacao"] = "Removida"  # o de criação chegou depois do de remoção
	antes, depois = gravar_cobranca(a, cobranca)
	pagou = antes != "Paga" and depois == "Paga"
	linha = next(c for c in a.cobrancas if c.cobranca == cobranca["id"])
	if pagou:
		linha.paga_em = pagamento.get("clientPaymentDate") or pagamento.get("paymentDate") or getdate()
	if a.situacao == "Cancelada" and not a.cancelada_em and pagou:
		a.emite_ate = fim_do_pago(a)  # assinatura inativada no painel: a cobrança que ficou foi paga depois
	retomar = a.situacao == "Assinada" and a.pausada_em and pagou
	if retomar and cobranca.get("assinatura"):
		# Paga a vencida depois da pausa: o plano recomeça na data do pagamento, não na do vencimento.
		linha.inicio = linha.paga_em
	a.save(ignore_permissions=True)
	if retomar and not any(c.situacao in ABERTAS for c in a.cobrancas):
		try:
			retomar_assinatura(a)
		except Exception:
			frappe.log_error(f"Plano: {a.name} pago mas não retomou no Asaas")  # o job diário tenta de novo
	if antes != "Paga" and depois == "Paga":
		auditoria.registrar(
			"Pagamento do plano confirmado", mudanca={"vencimento": cobranca["vencimento"], "valor": cobranca["valor"]},
			documento=a,
		)  # fmt: skip
		if a.patrocinador:
			patrocinio.pagou(a, cobranca["id"], esperado)
	# Depois da resposta: o e-mail que falha não vira erro no webhook, que o Asaas suspende se falhar seguido.
	commit_after_response(lambda: avisar_cobranca(a.name, cobranca["id"]))


@frappe.whitelist(methods=["POST"])
def simular_pagamento(assinatura: str):
	"""Botão do Desk, só no Simulado: paga a cobrança em aberto como o webhook do Asaas faria."""
	frappe.only_for("System Manager")
	a = frappe.get_doc("Assinatura", assinatura)
	if not isinstance(adaptador(a), Simulado):
		frappe.throw(_("Aqui, quem confirma o pagamento é o Asaas."))
	aberta = next((c for c in a.cobrancas if c.situacao in ABERTAS), None)
	if not aberta:
		frappe.throw(_("Não há cobrança em aberto."))
	pagamento = {
		"id": aberta.cobranca, "subscription": aberta.assinatura, "status": "RECEIVED",  # vazio na avulsa
		"dueDate": str(aberta.vencimento), "value": aberta.valor, "invoiceUrl": aberta.link,
	}  # fmt: skip
	processar_evento({"id": f"evt_simulado_{frappe.generate_hash(length=12)}", "event": "PAYMENT_RECEIVED", "payment": pagamento})
