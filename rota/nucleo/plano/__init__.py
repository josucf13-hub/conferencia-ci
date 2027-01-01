"""Plano pago pelo Asaas (#90, ADR 0008): a Assinatura de quem emite com A1 (caminhoneiro com CNPJ e Empresa).

- Teste grátis a partir da ativação do primeiro certificado, um por CNPJ, sem cartão (`comecar_teste`).
- Preço por veículo de tração, ou fixo para a Empresa sem caminhão; mensal ou anual, com desconto no anual.
  Veículo novo muda o valor na cobrança seguinte no mensal; no anual, o caminhão de tração novo gera uma
  cobrança avulsa proporcional ao tempo que falta até a renovação. Sem os dois preços no Desk, a cobrança não liga.
- Pix, boleto ou cartão na página do Asaas (billingType UNDEFINED: o pagador escolhe em cada fatura). `mudar_forma`
  só garante essa escolha na assinatura e na cobrança em aberto; a forma em si se escolhe no link da cobrança.
- Mais de 7 dias de atraso bloqueia só criar, preparar e emitir Nota (`exigir_em_dia`). Encerrar MDF-e,
  cancelar e baixar o que já emitiu seguem liberados: essas ações não chamam `exigir_em_dia`.
  Bloqueada, a assinatura para no Asaas (`diario`): nenhuma mensalidade nova, e só a vencida mais
  antiga fica para pagar. Paga ela, o plano recomeça na data do pagamento. Não há cancelamento automático
  por atraso.
- O webhook do Asaas, autenticado pelo token, libera na hora; o mesmo evento entregue de novo não conta.
- Cancelar pelo app; em até 7 dias da primeira assinatura do CNPJ, pede a devolução de tudo o que foi pago.
  Nas seguintes (reassinatura), cancelar mantém o uso até o fim do período pago, sem devolução automática;
  caso especial a equipe devolve pelo Asaas. Rascunho: limite e textos sujeitos à revisão jurídica. O boleto
  só é devolvido depois que o pagador informa os dados bancários no link do Asaas, mostrado na tela Plano.
- A reassinatura só emite depois de paga a primeira cobrança dela (ou dentro do período já pago antes).
- Repasse pelo split à cadeia da Entidade de origem, travado em zero na cadeia da CNTA até o parecer
  jurídico sobre a gratuidade do PAA (Ajuste SINIEF 9/22, cl. 2ª).
- O autônomo não tem Assinatura: nada aqui aparece para ele, e nada bloqueia a emissão pelo PAA.

A API é a da pessoa logada: nenhuma função do app recebe o nome de uma Assinatura de fora.
"""

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, get_datetime, getdate, now_datetime

from rota.nucleo import adaptadores, alertas, auditoria, chamado, correio, empresa, formatos, modelos_de_email
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import com_operadora
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.plano import asaas
from rota.nucleo.plano.atraso import (
	ao_entrar_em_producao,
	atrasada,
	atrasado_desde,
	avisar,
	bloqueio,
	comecar_teste,
	conferir_configuracao,
	exigir_em_dia,
	pausar_ou_retomar,
)
from rota.nucleo.plano.avisos import avisar_pendentes
from rota.nucleo.plano.ciclo import ABERTAS, da_assinatura, fim_do_pago, gravar_cobranca, ligada
from rota.nucleo.plano.eventos_do_asaas import criar_webhook, processar_evento, simular_pagamento, webhook
from rota.nucleo.plano.nfse_da_assinatura import conferir_nfse
from rota.nucleo.plano.valor import (
	CONTRATADO,
	ao_mudar_veiculo,
	atualizar_valor,
	cadeia_de_repasse,
	conferir_uso,
	na_cadeia_da_cnta,
	precos,
	valor_anual,
	valor_mensal,
)

# O hooks.py, o front e os outros módulos chamam estes por rota.nucleo.plano.
__all__ = [
	"ao_entrar_em_producao",
	"ao_mudar_veiculo",
	"assinar",
	"bloqueio",
	"cancelar",
	"comecar_teste",
	"conferir_configuracao",
	"criar_webhook",
	"exigir_em_dia",
	"meu_plano",
	"mudar_forma",
	"na_cadeia_da_cnta",
	"processar_evento",
	"simular_pagamento",
	"webhook",
]

DESISTENCIA = 7  # dias para cancelar com devolução total
FORMAS = {"PIX": "Pix", "BOLETO": "Boleto", "CREDIT_CARD": "Cartão", "DEBIT_CARD": "Cartão"}  # billingType do Asaas


@frappe.whitelist(methods=["GET"])
def meu_plano():
	a = _minha()
	if not a:
		return {"mostrar": False}
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	mensal, veiculos, fixo = valor_mensal(a, config)
	aberta = next((c for c in a.cobrancas if c.situacao in ABERTAS), None)
	return {
		"mostrar": True,
		"ligada": ligada(config),
		"gestor": _pode_mudar(),
		"situacao": a.situacao,
		"teste_ate": a.teste_ate,
		"teste_dias": max(date_diff(a.teste_ate, a.creation) + 1, 1),  # o dia da ativação conta como o primeiro
		"emite_ate": _emite_ate(a),
		"ciclo": a.ciclo,
		"valor": a.valor,
		"mensal": mensal,
		"anual": valor_anual(mensal, precos(a, config)),
		"veiculos": veiculos,
		"fixo": fixo,
		"bloqueio": bloqueio(a, onde="") if ligada(config) else None,  # a tela já é a do Plano, ou tem o botão dela
		"atrasado_desde": atrasado_desde(a) if ligada(config) else None,
		"link": aberta and aberta.link,
		"devolucao_ate": _devolucao_ate(a),
		"reassinatura": bool(a.reassinatura if a.situacao == "Assinada" else a.assinada_em),  # a atual ou a próxima
		"cobrancas": [
			{"vencimento": c.vencimento, "valor": c.valor, "situacao": c.situacao, "link": c.link,
			 "devolucao_link": c.devolucao_link, "forma": FORMAS.get(c.forma, "")}
			for c in a.cobrancas
		],  # fmt: skip
	}


@frappe.whitelist(methods=["POST"])
def assinar(ciclo: str = "Mensal"):
	"""Cria a assinatura no Asaas e devolve o plano com o link da página de pagamento."""
	if ciclo not in ("Mensal", "Anual"):
		frappe.throw(_("Escolha mensal ou anual."))
	a = _minha(mudar=True)
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	if not ligada(config):
		frappe.throw(_("A assinatura ainda não está aberta. Enquanto isso, a emissão segue liberada."))
	if a.situacao == "Assinada":
		frappe.throw(_("O plano já está assinado."))
	api = asaas.adaptador()
	if not a.asaas_cliente or (asaas.SIMULADO in a.asaas_cliente and not isinstance(api, asaas.Simulado)):
		emitente = frappe.db.get_value("Emitente", a.emitente, ["razao_social", "pessoa"], as_dict=True)
		email = frappe.db.get_value("Pessoa", emitente.pessoa, "email")
		a.db_set("asaas_cliente", api.cliente(emitente.razao_social, a.cnpj, email, a.name))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o cliente já existe no Asaas; a próxima tentativa não cria outro
		a = _minha(mudar=True)  # o commit soltou a Assinatura: outro toque pode ter assinado neste meio tempo
		if a.situacao == "Assinada":
			frappe.throw(_("O plano já está assinado."))
	mensal, _veiculos, _fixo = valor_mensal(a, config)
	valor = mensal if ciclo == "Mensal" else valor_anual(mensal, config)
	repasse = cadeia_de_repasse(a)
	# Quem assina no teste, ou dentro do período já pago antes, paga só depois dele.
	vencimento = max(getdate(), *(add_days(d, 1) for d in (a.teste_ate, a.emite_ate) if d))
	criada = api.assinar(a.asaas_cliente, valor, ciclo, vencimento, com_operadora(_("Plano Nota Fácil Caminhoneiro")), a.name, repasse)
	a.update(
		{
			"situacao": "Assinada", "ciclo": ciclo, "valor": valor, "assinada_em": now_datetime(),
			"asaas_assinatura": criada["id"], "repasse": frappe.as_json(repasse), "cancelada_em": None,
			"pausada_em": None, "nfse_configurada": 0, "cobrada_de_verdade": int(adaptadores.ambiente() == "Produção"),
			**{contratado: config.get(campo) for campo, contratado in CONTRATADO.items()},
			"reassinatura": int(bool(a.assinada_em)),  # o CNPJ já teve plano: sem devolução, emite depois de pagar
		}
	)  # fmt: skip
	for c in criada["cobrancas"]:
		gravar_cobranca(a, c)
	a.save(ignore_permissions=True)
	auditoria.registrar("Plano assinado", mudanca={"ciclo": ciclo, "valor": valor, "repasse": repasse}, documento=a)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a assinatura já existe no Asaas; a NFS-e que falhar depois não a desfaz
	conferir_nfse(a, config)
	return meu_plano()


@frappe.whitelist(methods=["POST"])
def mudar_forma():
	"""Volta a assinatura para "o pagador escolhe", inclusive na cobrança em aberto, e devolve o plano: a pessoa
	escolhe Pix, boleto ou cartão no `link`. Sem cobrança em aberto, escolhe na próxima fatura."""
	a = _minha(mudar=True)
	if not a.asaas_assinatura:
		frappe.throw(_("Não há plano assinado para mudar a forma de pagar."))
	asaas.adaptador(a).mudar_forma(a.asaas_assinatura)
	auditoria.registrar("Forma de pagar o plano reaberta", documento=a)
	return meu_plano()


@frappe.whitelist(methods=["POST"])
def cancelar():
	a = _minha(mudar=True)
	if a.situacao != "Assinada":
		frappe.throw(_("Não há plano assinado para cancelar."))
	encerrar(a.name)
	return meu_plano()


def encerrar(nome):
	"""O botão Cancelar e a exclusão da conta (cada CNPJ dela). Cancela no Asaas. Em até 7 dias da primeira
	assinatura do CNPJ, pede a devolução de tudo o que foi pago; na reassinatura, o uso segue até o fim do
	período pago (rascunho, sujeito à revisão jurídica).

	Retomável: cada passo feito no Asaas fica gravado antes do próximo. Se uma devolução falhar, a nova
	tentativa não remove a assinatura de novo nem devolve outra vez o que já foi pedido."""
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
	devolve = not a.reassinatura and get_datetime(a.cancelada_em) <= add_days(get_datetime(a.assinada_em), DESISTENCIA)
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


def diario():
	"""Job diário: avisos de teste acabando e de atraso, alerta de uso acima do normal e o que ficou para trás
	no Asaas (valor, NFS-e) por ele estar fora na hora."""
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	for nome in frappe.get_all("Assinatura", {"situacao": ["!=", "Cancelada"]}, pluck="name"):
		a = frappe.get_doc("Assinatura", nome)
		try:
			if ligada(config):
				avisar(a)
				avisar_pendentes(a)
			if a.situacao == "Assinada" and ligada(config):
				if a.pausada_em or atrasada(a):
					pausar_ou_retomar(nome)
				else:
					atualizar_valor(a)
				conferir_nfse(a, config)
			conferir_uso(a, config)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # uma assinatura com problema não desfaz as outras
		except Exception:
			frappe.db.rollback()
			frappe.log_error(f"Plano: conferência diária de {nome}")


def _minha(mudar=False):
	"""A Assinatura da Empresa da pessoa logada, ou a do caminhoneiro com CNPJ dela. O autônomo não tem.
	`mudar`: só o Gestor, e com a linha presa até o commit, para dois toques não assinarem nem cancelarem juntos."""
	if mudar and not _pode_mudar():
		frappe.throw(_(empresa.SO_GESTOR), frappe.PermissionError)
	nome_empresa = empresa.minha_empresa()
	if nome_empresa:
		emitente = frappe.db.get_value("Empresa", nome_empresa, "emitente")
	else:
		pessoa = logada()
		emitente = pessoa and frappe.db.get_value("Emitente", {"pessoa": pessoa, "cnpj": ["is", "set"]}, order_by="modified desc")
	nome = emitente and frappe.db.get_value("Assinatura", {"emitente": emitente})
	if mudar and not nome:
		frappe.throw(_("Envie primeiro o certificado A1, em Certificado."))
	return frappe.get_doc("Assinatura", nome, for_update=mudar) if nome else None


def _pode_mudar():
	"""Na Empresa, só o Gestor assina e cancela; o caminhoneiro com CNPJ decide o próprio plano."""
	nome_empresa = empresa.minha_empresa()
	if not nome_empresa:
		return True
	pessoa = logada()
	papel = frappe.db.get_value(
		"Membro da Empresa", {"empresa": nome_empresa, "pessoa": pessoa, "situacao": "Ativo"}, "papel"
	)
	return papel == "Gestor"


def _emite_ate(a):
	"""Plano cancelado: o último dia em que ainda emite, o do teste ou o do período pago (atraso.bloqueio). None: já não emite."""
	ate = max(getdate(d) for d in (a.teste_ate, a.emite_ate) if d)
	return ate if a.situacao == "Cancelada" and ate >= getdate() else None


def _devolucao_ate(a):
	if a.situacao != "Assinada" or not a.assinada_em or a.reassinatura:
		return None
	limite = add_days(a.assinada_em, DESISTENCIA)
	return limite if now_datetime() <= limite else None
