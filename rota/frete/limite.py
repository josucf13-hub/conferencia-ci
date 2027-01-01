"""Quantos CPF e CNPJ uma Empresa pesquisa ao convidar (#127).

"Não achamos este CPF ou CNPJ no app" fica: sem ela, quem erra um número não sabe por que o convite não saiu. O que se
limita é usar a mensagem para descobrir quem tem conta: por hora, por pessoa e por Empresa (vários logins da mesma Empresa
somam), e por dia, por Empresa. Os números se ajustam em Parametros do Frete.
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, getdate, now_datetime

from rota.nucleo import alertas, formatos, jobs
from rota.nucleo.doctype.pessoa.pessoa import logada

POR_HORA, POR_DIA = 60, 200  # o padrão, para o site que ainda não salvou os Parametros
HORA, DIA = 3600, 24 * 3600
ALERTA = "Convites demais por CPF ou CNPJ"


def contar(empresa):
	"""Conta mais uma pesquisa, tenha achado ou não. No teto, recusa e diz quando tentar de novo."""
	p = frappe.get_cached_doc("Parametros do Frete")
	hora, dia = cint(p.get("convites_por_hora")) or POR_HORA, cint(p.get("convites_por_dia")) or POR_DIA
	for quem, teto, segundos in ((f"pessoa:{logada()}", hora, HORA), (f"empresa:{empresa}", hora, HORA), (f"empresa:{empresa}", dia, DIA)):
		falta = _somar(f"rota:convites:{segundos}:{quem}", teto, segundos)
		if falta:
			_avisar_a_equipe(empresa)
			quando = formatos.data_hora(add_to_date(now_datetime(), seconds=falta))
			frappe.throw(_("Você pesquisou CPF ou CNPJ demais em pouco tempo. Tente de novo depois de {0}.").format(quando), frappe.TooManyRequestsError)


def _somar(chave, teto, segundos):
	"""None ou, passado o teto, quantos segundos faltam. No Redis, que não volta atrás com a recusa do convite."""
	chave = frappe.cache.make_key(chave)
	vezes = frappe.cache.incrby(chave, 1)
	falta = frappe.cache.ttl(chave)
	if falta < 0:  # a primeira, ou a que ficou sem prazo por uma queda no meio
		frappe.cache.expire(chave, segundos)
		falta = segundos
	return falta if vezes > teto else None


def _avisar_a_equipe(empresa):
	"""Uma vez por Empresa e por dia: aberto, o Alerta não se repete, e `fechar` só o tira no dia seguinte. Leva o código da
	Empresa, e não o nome: a razão social de quem é MEI pode trazer o CPF."""
	frappe.db.rollback()  # nada foi gravado até aqui, e o Alerta precisa sobreviver à recusa que vem depois
	alertas.abrir(f"{ALERTA}: {empresa}", _("A Empresa {0} chegou ao teto de pesquisas por CPF ou CNPJ ao convidar. Veja em Empresa, no Desk, quem é.").format(empresa))
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a recusa desfaz a transação


def fechar():
	"""Job diário: o Alerta de ontem sai, e o próximo teto abre outro."""
	filtros = {"alvo": ["like", f"{ALERTA}: %"], "resolvido_em": ["is", "not set"], "aberto_em": ["<", getdate()]}
	jobs.um_a_um("Alerta de convites não fechou", frappe.db.get_values("Alerta", filtros, "alvo", pluck=True), alertas.fechar)
