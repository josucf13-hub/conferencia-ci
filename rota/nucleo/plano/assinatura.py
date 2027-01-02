"""A assinatura no Asaas, do começo ao fim: a de quem paga o próprio plano e a de quem paga o de outros (#119)."""

import frappe
from frappe import _
from frappe.utils import add_days, get_datetime, now_datetime

from rota.nucleo import adaptadores, alertas, auditoria, chamado, correio, formatos, modelos_de_email
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import com_operadora
from rota.nucleo.plano import asaas
from rota.nucleo.plano.ciclo import ABERTAS, da_assinatura, fim_do_pago, gravar_cobranca
from rota.nucleo.plano.nfse_da_assinatura import conferir_nfse
from rota.nucleo.plano.valor import CONTRATADO, cadeia_de_repasse, valor_anual, valor_mensal

DESISTENCIA = 7  # dias para cancelar com devolução total


def garantir_cliente(a, nome, cnpj, email):
	api = asaas.adaptador()
	if a.asaas_cliente and not (asaas.SIMULADO in a.asaas_cliente and not isinstance(api, asaas.Simulado)):
		return
	a.db_set("asaas_cliente", api.cliente(nome, cnpj, email, a.name))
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
			"pausada_em": None, "nfse_configurada": 0, "cobrada_de_verdade": int(adaptadores.ambiente() == "Produção"),
			**{contratado: config.get(campo) for campo, contratado in CONTRATADO.items()},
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
	a = frappe.get_doc("Assinatura", nome, for_update=True)
	api = asaas.adaptador(a)
	for c in a.cobrancas:
		if c.situacao in ABERTAS and a.asaas_assinatura and not da_assinatura(c, a):  # a avulsa do anual não sai com a assinatura
			api.remover(c.cobranca)
			frappe.db.set_value("Cobranca da Assinatura", c.name, "situacao", "Removida")
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a próxima tentativa não remove de novo
	a.reload()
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
	devolvidas = [c.valor for c in a.cobrancas if c.situacao == "Devolução pedida"]
	if devolve and devolvidas:
		_pedir_correcao(a, sum(devolvidas))
		_mandar_os_links(a)


def _mandar_os_links(a):
	"""O boleto só é devolvido depois que a pessoa informa a conta dela na página do Asaas. O link vai por e-mail porque, ao
	excluir a conta, ela não abre mais a tela Plano."""
	email = frappe.db.get_value("Pessoa", frappe.db.get_value("Emitente", a.emitente, "pessoa"), "email")
	for c in a.cobrancas:
		if email and c.situacao == "Devolução pedida" and c.devolucao_link:
			try:
				correio.enviar(email, modelos_de_email.DEVOLUCAO_DO_BOLETO, {"valor": formatos.reais(c.valor), "link": c.devolucao_link})
			except Exception:
				frappe.clear_last_message()
				frappe.log_error(f"Plano: link da devolução de {a.name} não saiu por e-mail")
				alertas.abrir(f"Link da devolução: {a.name}", _("Mande à pessoa o link da devolução do boleto, em Cobranças da assinatura."))


def _pedir_correcao(a, total):
	"""O Asaas devolve só o valor pago, e o CDC (art. 49, parágrafo único) manda devolver "monetariamente atualizados": a
	equipe paga a diferença, num chamado que ela responde no e-mail da pessoa. E-mail fora do ar não desfaz o cancelamento."""
	texto = _("Desistência do plano em até 7 dias. Devolução pedida ao Asaas: {0}. Falta conferir e pagar a correção monetária.").format(
		formatos.reais(total)
	)
	try:
		chamado.abrir(texto)
	except Exception:
		frappe.clear_last_message()
		frappe.log_error(f"Plano: correção da devolução de {a.name} sem chamado")
		alertas.abrir(f"Correção da devolução: {a.name}", texto)
