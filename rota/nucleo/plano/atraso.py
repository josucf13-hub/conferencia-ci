"""Teste grátis e atraso: quando a emissão para, os avisos e a pausa no Asaas."""

import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, getdate

from rota.nucleo import adaptadores, auditoria, avisos, formatos, modelos_de_email, papel_ativo
from rota.nucleo.plano import asaas, cobertura
from rota.nucleo.plano.ciclo import ABERTAS, PRAZO, da_assinatura, fim_do_pago, ligada

AVISO_TESTE = "O seu teste grátis está acabando"
AVISO_ATRASO = "O pagamento do plano está atrasado"


def conferir_configuracao(config):
	"""Chamada pela Configuração do Emissor ao salvar: sem preço, a cobrança não liga. Ao ligar, o teste de
	quem ainda não assinou acaba no que vier depois: a data contada desde a ativação ou os mesmos dias contados
	desde hoje (decisão de 24/12/2026: ninguém é bloqueado de surpresa ao ligar a cobrança)."""
	if config.cobranca_ativa and not (flt(config.plano_preco_veiculo) and flt(config.plano_preco_fixo)):
		frappe.throw(
			_("A cobrança não liga sem preço: preencha o preço por veículo e o preço fixo da Empresa sem caminhão.")
		)
	asaas.conferir_chave(config)
	if config.nfse_servico_codigo and not config.nfse_impostos:
		frappe.throw(_("Preencha os impostos da NFS-e da mensalidade junto com o código do serviço."))
	if config.nfse_impostos:
		try:
			json.loads(config.nfse_impostos)
		except ValueError:
			frappe.throw(_("Os impostos da NFS-e da mensalidade precisam estar em JSON."))
	antes = config.get_doc_before_save()
	if config.cobranca_ativa and not (antes and antes.cobranca_ativa):
		config.cobranca_ligada_em = getdate()
		fim = add_days(getdate(), cint(config.plano_dias_teste or 15) - 1)
		frappe.db.set_value("Assinatura", {"situacao": "Em teste", "teste_ate": ["<", fim]}, "teste_ate", fim)


def exigir_em_dia(emitente):
	"""Recusa criar, preparar ou emitir Nota com o teste acabado sem plano ou com mais de 7 dias de atraso."""
	nome = emitente and frappe.db.get_value("Assinatura", {"emitente": emitente})
	if nome and ligada() and (motivo := bloqueio(frappe.get_doc("Assinatura", nome))):
		frappe.throw(motivo, title=_("Plano"))


def bloqueio(a, onde=" na tela Plano"):
	"""Por que não emite, ou None: passa com a Assinatura em dia ou com a Cobertura de outro (#119). O motivo nunca fala da
	Cobertura: ao contratar, a Empresa também o lê. `onde` sai vazio para quem já está na tela Plano."""
	motivo = _bloqueio_da_assinatura(a, onde)
	return None if motivo and cobertura.libera(a) else motivo


def _bloqueio_da_assinatura(a, onde):
	hoje = getdate()
	coberto = hoje <= getdate(a.teste_ate) or (a.emite_ate and hoje <= getdate(a.emite_ate))
	if a.situacao == "Assinada":
		if a.reassinatura and not coberto and not any(da_assinatura(c, a) and c.situacao == "Paga" for c in a.cobrancas):
			return _(
				"O plano foi assinado de novo e volta a emitir quando a primeira cobrança for paga. Pague{onde}. "
				"Encerrar MDF-e, cancelar e baixar o que você já emitiu continuam liberados."
			).format(onde=onde)
		if desde := atrasada(a):
			return _(
				"O pagamento do plano está atrasado desde {0}. Pague{onde} para voltar a emitir. "
				"Encerrar MDF-e, cancelar e baixar o que você já emitiu continuam liberados."
			).format(formatos.data(desde), onde=onde)
		return None
	if coberto:
		return None
	if a.situacao == "Cancelada":
		return _("O plano foi cancelado. Assine de novo{onde} para voltar a emitir.").format(onde=onde)
	return _("O seu teste grátis acabou em {0}. Assine o plano{onde} para voltar a emitir.").format(
		formatos.data(a.teste_ate), onde=onde
	)


def atrasadas():
	"""Os nomes das assinaturas que pararam de emitir por atraso: a lista, o formulário e a Visão geral contam as mesmas."""
	vencidas = frappe.get_all("Cobranca da Assinatura", {"parenttype": "Assinatura", "situacao": ["in", ABERTAS]}, pluck="parent", distinct=True)
	assinadas = frappe.get_all("Assinatura", {"name": ["in", [*vencidas, ""]], "situacao": "Assinada"}, pluck="name")
	return [n for n in assinadas if atrasada(frappe.get_doc("Assinatura", n))]


def atrasada(a):
	"""Vencimento da cobrança em aberto mais antiga, se passou do prazo; senão None."""
	c = _aberta_mais_antiga(a)
	return getdate(c.vencimento) if c and date_diff(getdate(), c.vencimento) > PRAZO else None


def atrasado_desde(a):
	"""O vencimento que já passou sem pagamento, desde o primeiro dia, para a linha Plano; senão None."""
	c = a.situacao == "Assinada" and _aberta_mais_antiga(a)
	return getdate(c.vencimento) if c and date_diff(getdate(), c.vencimento) > 0 else None


def _aberta_mais_antiga(a):
	return min((c for c in a.cobrancas if c.situacao in ABERTAS), key=lambda c: getdate(c.vencimento), default=None)


def comecar_teste(emitente):
	"""Na ativação de um certificado A1 (`certificado.ativar`). O teste é um só por CNPJ: renovar o
	certificado ou trocar a conta do CNPJ não começa outro."""
	if not emitente.cnpj:
		return
	nome = frappe.db.get_value("Assinatura", {"cnpj": emitente.cnpj})
	if nome:
		frappe.db.set_value("Assinatura", nome, "emitente", emitente.name)
		return
	dias = cint(frappe.db.get_single_value(adaptadores.CONFIG, "plano_dias_teste") or 15)
	a = frappe.get_doc(
		{
			"doctype": "Assinatura", "cnpj": emitente.cnpj, "emitente": emitente.name,
			"teste_ate": add_days(getdate(), dias - 1),  # o dia da ativação conta como o primeiro
		}
	).insert(ignore_permissions=True)  # fmt: skip
	auditoria.registrar("Teste grátis começou", mudanca={"teste_ate": a.teste_ate}, documento=a)


def ao_entrar_em_producao():
	"""O plano feito no simulador ou no Asaas de testes não existe no Asaas de produção: volta para o teste grátis, com os
	dias contados de novo. O já cobrado de verdade, de uma ida anterior à Produção, fica. O patrocínio de teste some com os
	convites (#119): a Cobertura diria que está pago o que ninguém pagou."""
	pagam_de_verdade = frappe.get_all("Assinatura", {"cobrada_de_verdade": 1, "patrocinador": ["is", "set"]}, pluck="patrocinador")
	frappe.db.delete("Cobertura", {"patrocinador": ["not in", pagam_de_verdade or [""]]})
	dias = cint(frappe.db.get_single_value(adaptadores.CONFIG, "plano_dias_teste") or 15)
	for nome in frappe.get_all("Assinatura", {"cobrada_de_verdade": 0, "asaas_cliente": ["is", "set"]}, pluck="name"):
		a = frappe.get_doc("Assinatura", nome, for_update=True)
		vazios = ("ciclo", "valor", "emite_ate", "pausada_em", "assinada_em", "cancelada_em", "aviso", "asaas_cliente", "asaas_assinatura", "repasse")
		situacao = {"situacao": "Cancelada"} if a.patrocinador else {"situacao": "Em teste", "teste_ate": add_days(getdate(), dias - 1)}
		a.update({
			**dict.fromkeys(vazios), **situacao,
			"reassinatura": 0, "nfse_configurada": 0, "cobrancas": [],
		})  # fmt: skip
		a.save(ignore_permissions=True)
		auditoria.registrar("Plano de teste apagado ao entrar em Produção", documento=a)


def avisar(a):
	"""História 85: e-mail 3 dias antes do teste acabar e, no atraso, no primeiro dia e no último do prazo.
	O mesmo aviso não sai duas vezes."""
	hoje = getdate()
	aberta = a.situacao == "Assinada" and _aberta_mais_antiga(a)
	dias = aberta and date_diff(hoje, aberta.vencimento)
	if a.situacao == "Em teste" and 0 <= date_diff(a.teste_ate, hoje) <= 3 and not cobertura.libera(a):
		chave, assunto = f"teste {a.teste_ate}", AVISO_TESTE
		texto = _("O seu teste grátis acaba em {0}. Assine o plano na tela Plano para continuar emitindo.").format(
			formatos.data(a.teste_ate)
		)
		modelo, dados = modelos_de_email.TESTE_ACABANDO, {"ate": formatos.data(a.teste_ate)}
	elif aberta and 1 <= dias <= PRAZO:
		chave, assunto = f"atraso {aberta.cobranca}{' fim' if dias == PRAZO else ''}", AVISO_ATRASO
		texto = _(
			"A cobrança do plano que venceu em {0} ainda não foi paga. Pague na tela Plano até {1} para não parar "
			"de emitir. Encerrar MDF-e, cancelar e baixar o que você já emitiu continuam liberados."
		)
		if a.patrocinador:
			texto = _(
				"A cobrança do patrocínio do plano que venceu em {0} ainda não foi paga. Pague na tela Patrocínio até {1} "
				"para as pessoas que você patrocina não ficarem sem cobertura."
			)
		vencimento, ate = formatos.data(aberta.vencimento), formatos.data(add_days(aberta.vencimento, PRAZO))
		texto = texto.format(vencimento, ate)
		modelo, dados = modelos_de_email.PLANO_ATRASADO, {"vencimento": vencimento, "ate": ate}
	else:
		return
	if a.aviso == chave:
		return
	ocasiao = f"plano:{a.name}:{chave}"
	if a.patrocinador:
		cobertura.avisar_quem_paga(a.patrocinador, ocasiao, _(assunto), texto)
	else:
		avisos.avisar([papel_ativo.do_emitente(a.emitente)], "plano", ocasiao, _(assunto), texto, modelo=modelo, dados=dados)
	a.db_set("aviso", chave)


def pausar_ou_retomar(nome):
	"""Bloqueada pelo atraso, a assinatura para no Asaas: nenhuma mensalidade nova, e as que ele já tinha
	gerado saem, menos a vencida mais antiga, a única que a pessoa paga para voltar. Retomável: cada passo
	feito no Asaas fica gravado antes do próximo. Já paga e ainda pausada (Asaas fora na hora), retoma."""
	# A trava segura o eco SUBSCRIPTION_INACTIVATED do webhook até a pausa estar gravada.
	a = frappe.get_doc("Assinatura", nome, for_update=True)
	if a.pausada_em and not atrasada(a):
		if not any(c.situacao in ABERTAS for c in a.cobrancas):
			retomar_assinatura(a)
		return
	api = asaas.adaptador(a)
	if not a.pausada_em:
		api.pausar(a.asaas_assinatura)
		a.pausada_em = getdate()
		a.save(ignore_permissions=True)
		auditoria.registrar("Plano pausado por atraso", mudanca={"desde": str(atrasada(a))}, documento=a)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # pausada no Asaas; a próxima tentativa não pausa de novo
	abertas = sorted((c for c in a.cobrancas if c.situacao in ABERTAS), key=lambda c: getdate(c.vencimento))
	for c in abertas[1:]:
		api.remover(c.cobranca)
		c.situacao = "Removida"
		a.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # removida no Asaas; a próxima tentativa não remove de novo


def retomar_assinatura(a):
	"""Volta a gerar cobranças no Asaas: a próxima vence no dia seguinte ao fim do período pago, que conta
	da data do pagamento da vencida (ou, se a vencida era a avulsa do anual, segue a renovação de antes)."""
	fim = fim_do_pago(a)
	if not fim:
		# shortcut: nada da assinatura foi pago (vencida tirada no painel); fica pausada até a equipe olhar.
		return
	proxima = max(add_days(fim, 1), getdate())
	asaas.adaptador(a).retomar(a.asaas_assinatura, proxima)
	a.pausada_em = None
	a.save(ignore_permissions=True)
	auditoria.registrar("Plano retomado", mudanca={"proxima": str(proxima)}, documento=a)
