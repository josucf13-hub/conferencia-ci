"""Cobertura (#119): até quando o plano de um caminhoneiro com CNPJ está pago por uma Entidade ou Empresa, no lugar dele.

- `libera` é a outra metade da trava do plano (`atraso.bloqueio`). Sem pagamento, sem cobertura: a Cobertura aceita só vale
  depois de paga (`pago_desde`).
- Enquanto está Ativa, ela segue a cobrança de quem paga: renovação atrasada, cobre até o 7º dia. Encerrada, vale até `fim`.
- Os 7 dias para assumir, depois disso, são só de quem já teve um mês inteiro pago por este patrocínio.
- Quem paga pode ser uma Entidade, e aí o nome dela diz a filiação da pessoa. Ele só aparece para o próprio TAC, na tela
  Plano: nunca em e-mail, na recusa da trava (que a Empresa lê ao contratar) nem na resposta a quem convida.

O que muda uma Cobertura (convite, aceite, cobrança e fim) está em `patrocinio`.
"""

import frappe
from frappe.utils import add_days, add_months, getdate

from rota.nucleo import avisos, papel_ativo
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.plano.ciclo import ABERTAS, PRAZO, da_assinatura, inicio_do_periodo

COBERTURA, PATROCINADOR = "Cobertura", "Patrocinador"


def libera(a):
	"""O CNPJ da Assinatura `a` está coberto, ou nos 7 dias que tem para assumir o plano?"""
	return any(_vale(c) for c in do_cnpj(a.cnpj))


def _vale(c):
	return bool(c.pago_desde) and (not (ate := ultimo_dia(c)) or getdate() <= assumir_ate(c, ate))


def ultimo_dia(c):
	"""O último dia coberto, ou None enquanto não há fim à vista. Não espera o job diário."""
	if c.situacao != "Ativa":
		return c.fim and getdate(c.fim)
	venceu = venceu_em(c)
	return max(add_days(venceu, PRAZO), getdate(c.pago_ate or venceu)) if venceu else None


def assumir_ate(c, ate):
	return add_days(ate, PRAZO) if mes_inteiro(c) else ate


def mes_inteiro(c):
	return bool(c.pago_desde) and getdate(add_months(c.pago_desde, 1)) <= add_days(getdate(c.pago_ate), 1)


def venceu_em(c):
	"""O vencimento da cobrança em atraso de que esta Cobertura depende, ou None: a da entrada dela, enquanto não foi paga;
	depois, qualquer uma do patrocinador, menos a entrada dos outros."""
	a = assinatura(c.patrocinador)
	entradas = frappe.get_all(COBERTURA, {"patrocinador": c.patrocinador, "cobranca": ["is", "set"]}, pluck="cobranca")
	so_a_entrada = c.cobranca and not c.pago_desde
	return min(
		(
			getdate(x.vencimento) for x in vencidas(a)
			if (x.cobranca == c.cobranca if so_a_entrada else x.cobranca not in entradas)
			and not (da_assinatura(x, a) and c.entra_em and inicio_do_periodo(x) < getdate(c.entra_em))
		),
		default=None,
	)  # fmt: skip


def vencidas(a):
	"""As cobranças em aberto da Assinatura do patrocinador que já passaram do vencimento."""
	return [c for c in a.cobrancas if c.situacao in ABERTAS and getdate(c.vencimento) < getdate()] if a else []


def assinatura(patrocinador, **mais):
	nome = frappe.db.get_value("Assinatura", {"patrocinador": patrocinador})
	return frappe.get_doc("Assinatura", nome, **mais) if nome else None


def ativa(cnpj):
	return next((c for c in do_cnpj(cnpj) if c.situacao == "Ativa"), None)


def fim(cnpj):
	"""O último dia já pago por outro: quem assina o próprio plano paga a partir do seguinte."""
	return max((getdate(c.pago_ate) for c in do_cnpj(cnpj) if c.pago_ate), default=None)


def do_cnpj(cnpj, **mais):
	return frappe.db.get_values(
		COBERTURA, {"cnpj": cnpj, "situacao": ["in", ("Ativa", "Encerrada")]}, "*", as_dict=True, order_by="situacao asc, creation desc", **mais
	)


def do_plano(a):
	"""O que o caminhoneiro com CNPJ vê na tela Plano: quem paga por ele, até quando, e os convites. A Empresa não recebe convite,
	mas quem virou Empresa coberto segue coberto, e só ele vê quem paga: o nome da Entidade diz a filiação dele."""
	tac = tac_da(a)
	c = next((c for c in do_cnpj(a.cnpj) if c.situacao == "Ativa" or _vale(c)), None)
	if not tac and not (c and frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "pessoa") == logada()):
		return {}
	patrocinio = None
	if c and not (a.situacao == "Assinada" and c.situacao == "Encerrada"):
		acaba = ultimo_dia(c) if c.pago_desde else None
		patrocinio = {
			"quem": nome(c.patrocinador),
			"ativa": c.situacao == "Ativa",
			"pago": bool(c.pago_desde),
			"inicio": c.pago_desde or c.inicio,
			"fim": acaba,
			"assumir_ate": assumir_ate(c, acaba) if acaba and mes_inteiro(c) else None,
			"venceu_em": venceu_em(c) if c.situacao == "Ativa" and c.pago_desde else None,
		}
	return {"patrocinio": patrocinio, "convites": [{"name": c.name, "quem": nome(c.patrocinador)} for c in (convites(a, tac) if tac else ())]}


def tac_da(a):
	"""O Caminhoneiro dono da Assinatura, ou None se ela é de uma Empresa."""
	if frappe.db.exists("Empresa", {"emitente": a.emitente}):
		return None
	return frappe.db.get_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Emitente", a.emitente, "pessoa") or ""})


def convites(a, tac):
	return frappe.get_all(
		COBERTURA, {"situacao": "Convidada"}, ["name", "patrocinador"],
		or_filters={"cnpj": a.cnpj, "caminhoneiro": tac}, order_by="creation asc",
	)  # fmt: skip


def nome(patrocinador):
	p = frappe.db.get_value(PATROCINADOR, patrocinador, ["entidade", "empresa"], as_dict=True)
	return p.entidade or frappe.db.get_value("Empresa", p.empresa, "razao_social")


def avisar_quem_paga(patrocinador, ocasiao, assunto, texto):
	"""Quem responde hoje pela Entidade ou pela Empresa, e não o e-mail de quem fez o primeiro convite."""
	p = frappe.db.get_value(PATROCINADOR, patrocinador, ["entidade", "empresa"], as_dict=True)
	if p.entidade:
		pessoas = [x for funcao in frappe.get_hooks("rota_admins_da_entidade") for x in frappe.get_attr(funcao)(p.entidade)]
	else:
		gestores = frappe.get_all("Membro da Empresa", {"empresa": p.empresa, "situacao": "Ativo", "papel": "Gestor"}, pluck="pessoa")
		pessoas = [papel_ativo.destino(x, f"empresa:{p.empresa}") for x in gestores]
	tela = "entidade" if p.entidade else "frete/patrocinio"  # o link da tela Patrocínio leva o nome da Entidade
	avisos.avisar(pessoas, "plano", ocasiao, assunto, texto, tela=tela)
