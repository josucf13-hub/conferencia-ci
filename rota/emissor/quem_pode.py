"""Quem pode agir na Nota: a pergunta que a emissão, os eventos e o CIOT fazem antes de qualquer outra.

`exigir(acao, doc)` recusa com a mensagem para a pessoa ou devolve o Aparelho que assinou a ação, para a auditoria. Em toda
ação: a permissão na Nota, a pessoa certa (na preparada, o TAC; na da frota, quem a Empresa deixou emitir) e o aparelho
registrado. O que muda de uma ação para outra está em `ACOES`.
"""

from typing import NamedTuple

import frappe
from frappe import _

from rota.emissor import suspensao
from rota.nucleo import aparelho, empresa, papel_ativo, plano
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.doctype.texto_legal import texto_legal

PLANO_DA_EMPRESA = (
	"O plano da Empresa {0}, que preparou e paga esta Nota, não está em dia. Ela não sai até a Empresa acertar o "
	"plano: fale com ela."
)
OUTRA_CONTA = "O CNPJ desta Nota passou para outra conta. Ela não sai mais por ele: faça uma Nota nova."
OUTRA_CONTA_NO_EVENTO = "O CNPJ desta Nota passou para outra conta. Por aqui você só encerra o MDF-e aberto."


class Regra(NamedTuple):
	outra_conta: str | None = None  # a recusa, se o CNPJ da Nota já é de outra conta (#82 c); None: a ação segue liberada
	em_dia: bool = False  # o plano em dia e o Emitente não suspenso: para criar e emitir (docs/fluxos.md, Assinatura e Suspensão)


ACOES = {
	"Emitir": Regra(outra_conta=OUTRA_CONTA, em_dia=True),
	"Cancelar": Regra(outra_conta=OUTRA_CONTA_NO_EVENTO),
	"Incluir condutor": Regra(outra_conta=OUTRA_CONTA_NO_EVENTO),
	"Carta de correção": Regra(outra_conta=OUTRA_CONTA_NO_EVENTO),
	"Corrigir": Regra(outra_conta=OUTRA_CONTA_NO_EVENTO),  # preparar o complementar ou o substituto (correcao.py)
	"Insucesso na entrega": Regra(outra_conta=OUTRA_CONTA_NO_EVENTO),
	"Cancelar insucesso": Regra(outra_conta=OUTRA_CONTA_NO_EVENTO),
	# Aberto, o MDF-e trava o próximo da mesma placa, e o CIOT segue contando na ANTT: encerrar nunca se bloqueia.
	"Encerrar": Regra(),
	"Encerrar CIOT": Regra(),
}


def exigir(acao, doc, assinatura=None):
	"""PermissionError ou ValidationError com a mensagem para a pessoa, ou o nome do Aparelho. `assinatura`: a de
	aparelho.exigir; por padrão, a do cabeçalho da requisição."""
	conferir(acao, doc)
	return aparelho.exigir(acao, doc.name, assinatura)


def dirige(doc):
	"""Se a pessoa logada é o motorista da frota desta Nota, com o acesso que o Gestor deu. O CPF é conferido com o da Nota: o
	cadastro da frota pode ter passado a outra pessoa. A Nota com `referencia` é de outro produto (o Frete), que mostra a viagem com
	as regras dele: lá o DACTE, com o valor, só abre com o registro de quem abriu."""
	if doc.referencia or papel_ativo.fora_de(papel_ativo.MOTORISTA):
		return False
	quem = {"name": doc.motorista or "", "pessoa": logada() or "", "acesso": "Ativo", "cpf": doc.condutor_cpf or ""}
	return bool(doc.motorista and logada() and frappe.db.exists("Motorista", quem))


def exigir_de_quem_dirige(doc, assinatura=None):
	"""O Aparelho do motorista da frota. Encerrar é a única ação dele, e só na Nota que ele dirige: `exigir` segue fechado."""
	if not dirige(doc):
		frappe.throw(_("Só quem dirige esta viagem encerra por aqui."), frappe.PermissionError)
	return aparelho.exigir("Encerrar", doc.name, assinatura)


def conferir(acao, doc):
	"""A recusa de `exigir`, sem o aparelho: para o que só prepara uma Nota e ainda será assinado ao emitir."""
	regra = ACOES[acao]
	doc.check_permission("write")
	if doc.tac_documento:
		doc.exigir_tac(emitir=acao == "Emitir")  # Nota preparada (#88): tudo é do TAC, o emitente
	elif doc.empresa:
		empresa.exigir_emissao(doc.empresa)
	if recusa := de_outra_conta(acao, doc):
		frappe.throw(recusa)
	if regra.em_dia:
		texto_legal.exigir()
		if not doc.so_estadia:  # corrigir o que já saiu tem prazo da lei e não é frete novo
			_exigir_o_plano(doc)
		suspensao.exigir_ativo(doc.emitente)


def exigir_para_criar(emitente):
	"""Criar e preparar Nota: o plano em dia e o Emitente não suspenso, como para emitir."""
	texto_legal.exigir()
	plano.exigir_em_dia(emitente)
	suspensao.exigir_ativo(emitente)


def de_outra_conta(acao, doc):
	"""A recusa, se o CNPJ da Nota já é de outra conta e a ação não segue liberada; None se pode (#82 c)."""
	recusa = ACOES[acao].outra_conta
	if not (recusa and doc.caminhoneiro and doc.emitente):
		return None
	dono = frappe.db.get_value("Emitente", doc.emitente, "pessoa")
	return _(recusa) if dono != frappe.db.get_value("Caminhoneiro", doc.caminhoneiro, "pessoa") else None


def _exigir_o_plano(doc):
	"""Na Nota preparada (#88) paga a Empresa que prepara: vale o plano dela, não o do TAC. A Empresa em atraso
	trava as Notas que preparou; o caminhoneiro com CNPJ sem plano próprio emite o frete dela (decisão do Josué, revisão do #90)."""
	if doc.plano_liberado:  # o frete fechou com o plano em dia e vai até o fim (spec #91, item 6)
		return None
	if not doc.tac_documento:
		return plano.exigir_em_dia(doc.emitente)
	try:
		plano.exigir_em_dia(frappe.db.get_value("Empresa", doc.empresa, "emitente"))
	except frappe.ValidationError:
		frappe.clear_last_message()
		razao = frappe.db.get_value("Empresa", doc.empresa, "razao_social")
		frappe.throw(_(PLANO_DA_EMPRESA).format(razao), title=_("Plano"))


def notas_que_le(filtros=None, **consulta):
	"""As Notas que a pessoa lê, pelas permissões do Frappe (User Permission estrita no Caminhoneiro, ADR 0004). Quem ainda
	não terminou o cadastro não tem papel nenhum: não tem Nota, e o get_list recusaria a tela inteira em vez de vir vazio."""
	return frappe.get_list("Nota", filters=filtros, **consulta) if frappe.has_permission("Nota") else []
