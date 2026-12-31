"""A assinatura no Asaas, do começo ao fim: a de quem paga o próprio plano e a de quem paga o de outros (#119)."""

import frappe
from frappe import _
from frappe.utils import add_days, get_datetime, now_datetime

from rota.nucleo import auditoria
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import com_operadora
from rota.nucleo.plano import asaas
from rota.nucleo.plano.ciclo import ABERTAS, fim_do_pago, gravar_cobranca
from rota.nucleo.plano.nfse_da_assinatura import conferir_nfse
from rota.nucleo.plano.valor import cadeia_de_repasse, valor_anual, valor_mensal

DESISTENCIA = 7  # dias para cancelar com devolução total


def garantir_cliente(a, nome, cnpj, email):
	if a.asaas_cliente:
		return
	a.db_set("asaas_cliente", asaas.adaptador().cliente(nome, cnpj, email, a.name))
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o cliente já existe no Asaas; a próxima tentativa não cria outro


def abrir(a, ciclo, vencimento, config):
	mensal, _veiculos, _fixo = valor_mensal(a, config)
	valor = mensal if ciclo == "Mensal" else valor_anual(mensal, config)
	repasse = cadeia_de_repasse(a)
	criada = asaas.adaptador().assinar(a.asaas_cliente, valor, ciclo, vencimento, com_operadora(_("Plano Nota Fácil Caminhoneiro")), a.name, repasse)
	a.update(
		{
			"situacao": "Assinada", "ciclo": ciclo, "valor": valor, "assinada_em": now_datetime(),
			"asaas_assinatura": criada["id"], "repasse": frappe.as_json(repasse), "cancelada_em": None,
			"pausada_em": None, "nfse_configurada": 0,
			"reassinatura": int(bool(a.assinada_em)),  # já teve plano: sem devolução, emite depois de pagar
		}
	)  # fmt: skip
	for c in criada["cobrancas"]:
		gravar_cobranca(a, c)
	a.save(ignore_permissions=True)
	auditoria.registrar("Plano assinado", mudanca={"ciclo": ciclo, "valor": valor, "repasse": repasse}, documento=a)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a assinatura já existe no Asaas; a NFS-e que falhar depois não a desfaz
	conferir_nfse(a, config)


def encerrar(nome, devolucao=True):
	"""O botão Cancelar e a exclusão da conta (cada CNPJ dela). Cancela no Asaas. Em até 7 dias da primeira
	assinatura do CNPJ, pede a devolução de tudo o que foi pago; na reassinatura, o uso segue até o fim do
	período pago (rascunho, sujeito à revisão jurídica).

	Retomável: cada passo feito no Asaas fica gravado antes do próximo. Se uma devolução falhar, a nova
	tentativa não remove a assinatura de novo nem devolve outra vez o que já foi pedido. Sem `devolucao`: a de um
	patrocinador que ficou sem ninguém por outro motivo (#119)."""
	api = asaas.adaptador()
	a = frappe.get_doc("Assinatura", nome, for_update=True)
	if a.asaas_assinatura:
		api.cancelar(a.asaas_assinatura)
		for c in a.cobrancas:
			if c.situacao in ABERTAS:
				c.situacao = "Removida"  # o Asaas remove as cobranças em aberto da assinatura removida
		a.update({"asaas_assinatura": None, "cancelada_em": now_datetime()})
		a.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a assinatura já não existe no Asaas; a próxima tentativa não remove de novo
	# O direito à devolução vale pela hora do pedido, não pela hora da tentativa que deu certo.
	devolve = devolucao and not a.reassinatura and get_datetime(a.cancelada_em) <= add_days(get_datetime(a.assinada_em), DESISTENCIA)
	if devolve:
		for nome in [c.name for c in a.cobrancas if c.situacao == "Paga"]:
			c = frappe.db.get_value(
				"Cobranca da Assinatura", nome, ["cobranca", "situacao", "forma"], as_dict=True, for_update=True
			)
			if c.situacao != "Paga":
				continue  # outra tentativa ao mesmo tempo já pediu
			link = api.devolver(c.cobranca, c.forma)
			frappe.db.set_value("Cobranca da Assinatura", nome, {"situacao": "Devolução pedida", "devolucao_link": link})
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # devolução pedida no Asaas não pode ser pedida de novo
	a = frappe.get_doc("Assinatura", a.name, for_update=True)
	a.update({"situacao": "Cancelada", "emite_ate": None if devolve else (fim_do_pago(a) or a.emite_ate)})
	a.save(ignore_permissions=True)
	auditoria.registrar("Plano cancelado", mudanca={"devolucao": devolve, "emite_ate": a.emite_ate}, documento=a)
