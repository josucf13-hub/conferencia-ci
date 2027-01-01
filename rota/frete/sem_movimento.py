"""Ocorrência sem movimento (#127): a que ninguém resolve nem encerra não fica aberta para sempre.

Depois de `dias_sem_movimento` parada, ela entra numa fila da equipe, e as duas partes são avisadas. Se ninguém responder em mais
`dias_para_responder`, uma pessoa da equipe pode encerrar como "sem solução registrada", no Desk. Nenhum job encerra. Qualquer
mudança na Ocorrência, até o toque em "Ainda não foi resolvida", tira da fila e recomeça a contagem.

Encerrar assim não diz quem tem razão: não toca em acordo, conta, pagamento, culpa nem Reputação, e a Viagem parada continua
parada. Qualquer parte reabre (`ocorrencia.reabrir`) enquanto o Frete estiver guardado (rota.frete.guarda).
"""

from datetime import datetime, time

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate, now_datetime

from rota.frete import carga as cargas, contratado, papel
from rota.frete.contratacao import _gravar, _rota, _travado, _travar
from rota.frete.interrupcao import ABERTA, DOCTYPE as OCORRENCIA, ENCERRADA, FILA_SEM_MOVIMENTO as DOCTYPE
from rota.nucleo import auditoria, avisos, formatos, jobs

RESPONDIDA, SEM_SOLUCAO = "Respondida", "Sem solução registrada"
DIAS, RESPOSTA = 90, 30  # o padrão de Parametros do Frete, no site que ainda não o gravou
NAO_DECIDE = "Isto não diz quem tem razão, não muda nenhum valor e não conta na Reputação."


def procurar():
	"""Job diário: põe na fila as Ocorrências paradas e avisa as partes. Não encerra nenhuma."""
	if not papel.ligado():
		return
	paradas = frappe.db.sql(
		"""select o.name from `tabOcorrencia` o where o.situacao = %(aberta)s and o.modified < %(limite)s
		and not exists (select 1 from `tabOcorrencia sem Movimento` c where c.ocorrencia = o.name and c.situacao = %(aberta)s) order by o.modified""",
		{"aberta": ABERTA, "limite": _limite()}, pluck=True,
	)  # fmt: skip
	jobs.um_a_um("Ocorrência sem movimento fora da fila", paradas, _por_na_fila)


def ocorrencia_do(caso):
	return frappe.get_doc(OCORRENCIA, caso.ocorrencia)


def ao_mudar(o):
	"""on_update da Ocorrência: alguém agiu, e o caso sai da fila. A contagem recomeça do `modified` dela."""
	if nome := frappe.db.get_value(DOCTYPE, {"ocorrencia": o.name, "situacao": ABERTA}):
		caso = frappe.get_doc(DOCTYPE, nome)
		caso.flags.do_app = True
		caso.update({"situacao": RESPONDIDA, "decidido_em": now_datetime()})
		_gravar(caso)


def conferir_o_encerramento(caso):
	"""No Desk, antes de gravar o que a equipe escolheu."""
	antes = caso.get_doc_before_save()
	if antes.situacao != ABERTA:
		frappe.throw(_("Este caso já saiu da fila."))
	if caso.situacao != SEM_SOLUCAO:
		frappe.throw(_("Aqui a equipe só encerra como \"{0}\". Quem responde são as partes, no app.").format(_(SEM_SOLUCAO)))
	if get_datetime(antes.decidir_ate) >= now_datetime():
		frappe.throw(_("As partes podem responder até {0}. Encerre só depois dessa data.").format(formatos.data(antes.decidir_ate)))


def encerrar(caso):
	"""A pessoa da equipe encerrou: só a situação da Ocorrência muda, e as partes sabem que podem reabrir."""
	o = ocorrencia_do(caso)
	o.update({"situacao": ENCERRADA, "sem_solucao": 1, "resolucao": f"{_(SEM_SOLUCAO)}. {_(NAO_DECIDE)} {caso.resposta}", "encerrada_em": now_datetime()})
	_gravar(o)
	auditoria.registrar("Ocorrência encerrada sem solução registrada", {"tipo": o.tipo, "sem_movimento_desde": str(caso.desde)}, documento=o)
	texto = _("Ninguém respondeu, e a nossa equipe encerrou a Ocorrência do Frete de {0} como sem solução registrada. {1} Se ainda houver o que resolver, abra o Frete no app, entre em Ocorrências e toque em Reabrir a Ocorrência.")
	_avisar(o, f"ocorrencia-sem-solucao:{caso.name}", _("Ocorrência encerrada sem solução registrada"), texto, _(NAO_DECIDE))


# --- por dentro ---


def _por_na_fila(nome):
	_travado(_abrir, nome, cargas.chave(frappe.get_doc(OCORRENCIA, nome)))


def _abrir(nome, carga):
	_travar(carga)
	o = frappe.get_doc(OCORRENCIA, nome)
	if o.situacao != ABERTA or get_datetime(o.modified) >= _limite() or frappe.db.exists(DOCTYPE, {"ocorrencia": nome, "situacao": ABERTA}):
		return
	# O dia inteiro da data que o aviso diz é das partes.
	ate = datetime.combine(getdate(add_days(now_datetime(), _dias("dias_para_responder", RESPOSTA))), time(23, 59, 59))
	caso = frappe.get_doc({"doctype": DOCTYPE, "ocorrencia": nome, "frete": o.frete, "desde": o.modified, "decidir_ate": ate})
	_gravar(caso)
	texto = _("A Ocorrência do Frete de {0} está há {1} dias sem movimento. Se ninguém responder até {2}, a nossa equipe pode encerrá-la como sem solução registrada. {3} Para responder, abra o Frete no app, entre em Ocorrências e toque em Ainda não foi resolvida.")
	_avisar(o, f"ocorrencia-sem-movimento:{caso.name}", _("Ocorrência sem movimento"), texto, (now_datetime() - get_datetime(o.modified)).days, formatos.data(ate), _(NAO_DECIDE))


def _avisar(o, ocasiao, assunto, texto, *partes):
	"""As duas partes, na mesma transação. No Frete externo (#107), só quem o registrou."""
	publicou = o.carga and frappe.db.get_value(cargas.DOCTYPE, o.carga, "publicado_por")
	pessoas = [*contratado.pessoas_da_empresa(o.contratante, publicou), *contratado.pessoas(o)]
	avisos.avisar(pessoas, "ocorrencia", ocasiao, assunto, texto.format(_rota(cargas.do_frete(cargas.chave(o))), *partes), tela=f"frete/ocorrencia?f={o.frete}")


def _limite():
	return add_days(now_datetime(), -_dias("dias_sem_movimento", DIAS))


def _dias(campo, padrao):
	return cint(frappe.get_cached_doc("Parametros do Frete").get(campo)) or padrao
