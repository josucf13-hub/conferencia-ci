"""E-mails de cobrança nova e de pagamento recebido. O Asaas não manda nenhum (cliente com notificationDisabled):
este é o único aviso que a pessoa recebe. Cada cobrança gera no máximo um de cada."""

import frappe
from frappe import _
from frappe.utils import date_diff, getdate, now_datetime

from rota.nucleo import correio, formatos, modelos_de_email
from rota.nucleo.plano import cobertura
from rota.nucleo.plano.ciclo import da_assinatura, fim_do_pago, inicio_do_periodo, ligada

# O Asaas cria a cobrança 40, 14 ou 7 dias antes do vencimento, conforme a conta (docs.asaas.com/docs/subscriptions-faq,
# conferida em 26/12/2026). Avisada com 40 dias, a pessoa esquece: o aviso sai quando faltam 10 ou, se ela nascer
# depois disso, na hora.
ANTES = 10
COBROU = "Cobrança do patrocínio do plano"
TENTAR = 7  # dias, desde o pagamento, em que o aviso de recebido que falhou é tentado de novo


def avisar_cobranca(nome, cobranca):
	"""Manda o aviso que a cobrança pede agora. O webhook chama a cada evento, e o job diário, nas que faltam."""
	a = frappe.get_doc("Assinatura", nome, for_update=True)  # a trava deixa um só de cada, com eventos juntos
	linha = next((c for c in a.cobrancas if c.cobranca == cobranca), None)
	if not linha:
		return
	if a.patrocinador:  # a cobrança única de quem patrocina (#119); o recebido, ele vê na tela Patrocínio
		if linha.situacao == "Pendente" and not linha.avisada_em and _vale_avisar(a, linha):
			_avisar_o_patrocinador(a, linha)
			linha.db_set("avisada_em", now_datetime())
		return
	dados = {"valor": formatos.reais(linha.valor), "vencimento": formatos.data(linha.vencimento)}
	if linha.situacao == "Paga" and not linha.pagamento_avisado_em:
		campo, modelo = "pagamento_avisado_em", modelos_de_email.PAGAMENTO_RECEBIDO
		cobre = fim_do_pago(a) if a.situacao == "Assinada" else a.emite_ate
		dados |= {"pago_em": formatos.data(linha.paga_em or getdate()), "cobre_ate": formatos.data(cobre) if cobre else None}
	elif linha.situacao == "Pendente" and not linha.avisada_em and _vale_avisar(a, linha):
		campo, modelo = "avisada_em", modelos_de_email.COBRANCA_NOVA
	else:
		return
	email = frappe.db.get_value("Pessoa", frappe.db.get_value("Emitente", a.emitente, "pessoa"), "email")
	if not email:
		return
	try:
		correio.enviar(email, modelo, dados)
	except Exception:
		frappe.clear_last_message()
		frappe.log_error(_("Plano: aviso da cobrança {0} não saiu").format(cobranca))
		return  # sem a marca, o próximo evento ou o job diário tenta de novo
	linha.db_set(campo, now_datetime())


def _avisar_o_patrocinador(a, linha):
	pessoas = 1  # a entrada de quem chegou no meio do período é só dele
	if da_assinatura(linha, a):
		pessoas = frappe.db.count(cobertura.COBERTURA, {"patrocinador": a.patrocinador, "situacao": "Ativa", "entra_em": ["<=", inicio_do_periodo(linha)]})
	texto = _("Há uma cobrança de {0} do patrocínio do plano, com vencimento em {1}. Ela cobre {2}, e a cobertura vale quando for paga. Se alguém entrar ou sair antes do vencimento, o total muda: confira na tela Patrocínio do app.").format(
		formatos.reais(linha.valor), formatos.data(linha.vencimento), _("1 pessoa") if pessoas == 1 else _("{0} pessoas").format(pessoas)
	)  # fmt: skip
	cobertura.avisar_quem_paga(a.patrocinador, f"patrocinio-cobranca:{linha.cobranca}", _(COBROU), f"{texto}\n\n{linha.link}" if linha.link else texto)


def avisar_pendentes(a):
	"""Job diário: as cobranças que o Asaas criou cedo demais para avisar na hora, e os avisos que falharam."""
	for c in a.cobrancas:
		recem_paga = c.situacao == "Paga" and c.paga_em and date_diff(getdate(), c.paga_em) <= TENTAR
		if (c.situacao == "Pendente" and not c.avisada_em) or (recem_paga and not c.pagamento_avisado_em):
			avisar_cobranca(a.name, c.cobranca)
	a.reload()  # quem salvar este `a` depois não pode apagar a marca de avisada


def _vale_avisar(a, linha):
	# Vencida já tem o aviso de atraso, com o último dia para pagar.
	return (
		ligada() and a.situacao == "Assinada" and not a.pausada_em
		and 0 <= date_diff(linha.vencimento, getdate()) <= ANTES
	)  # fmt: skip
