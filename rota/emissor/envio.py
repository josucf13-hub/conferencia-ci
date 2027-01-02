"""A ida da Nota ao autorizador, na emissão e nos eventos: a fila, os jeitos de não dar certo e a espera.

Quem emite ou registra um evento diz só o que fazer; o que vale para todos fica aqui:
- uma ida por vez para cada Nota (`enfileirar`): emitir e encerrar a mesma Nota não correm juntos;
- a falha conhecida vira um Motivo (`tentar`), nunca uma exceção que deixe a Nota presa em Emitindo;
- a situação, o motivo e a hora de tentar de novo se gravam juntos (`mudar_situacao`, `esperar`);
- o trabalho que morre sem gravar nada é achado e retomado (`vigiar`, `retomar`);
- a Nota com um documento enviado e sem consulta não volta a ser editável (`parar`): ele pode estar autorizado.
"""

import re

import frappe
from frappe import _
from frappe.utils import add_to_date, now_datetime
from frappe.utils.background_jobs import get_job, get_queue
from rq.job import JobStatus

from rota.emissor import por_referencia
from rota.emissor.autorizadores import SemResposta
from rota.emissor.situacao import Codigo, Motivo
from rota.emissor.validacao_xml import XMLInvalido
from rota.nucleo import alertas, papel_ativo

# Autorizador ou Emissor Nacional fora (spec #51): sem desvio para contingência, o worker tenta de novo com
# intervalo que dobra a cada rodada sem resposta, até uma hora (min).
INTERVALO_MAXIMO = 60
# Minutos até conferir se o trabalho ainda vive: morto no meio, ele não grava nada, e a Nota ficaria em Emitindo.
CONFERIR_O_JOB = 2
QUEDAS_ATE_AVISAR = 3
ALERTA_DE_QUEDA = "Emissão que para no meio"
PAROU = "A emissão parou no meio. O app tenta de novo sozinho, e consulta antes de reenviar o mesmo documento."
EQUIPE_AVISADA = "Nossa equipe já foi avisada."
FORA_DO_LEIAUTE = (
	"Um dado desta Nota saiu do formato oficial, e o app não enviou o documento. Confira os textos e os números e tente de "
	"novo. Se continuar, fale com o suporte."
)


def enfileirar(funcao, nota, **opcoes):
	"""Põe `funcao(nota=...)` na fila da Nota."""
	frappe.enqueue(funcao, queue="short", nota=nota, job_id=f"nota-{nota}", deduplicate=True, **opcoes)


def vigiar(antes=None, evento=None):
	"""O que a Nota grava ao ir para a fila, para `retomar` achar a que o trabalho deixou no meio. `antes`: no evento, a
	situação para onde ela volta; `evento`, o que foi pedido, que a tela diz enquanto espera."""
	return {"reenviar_em": add_to_date(now_datetime(), minutes=CONFERIR_O_JOB), "situacao_antes": antes, "evento_pedido": evento}


def retomar(emitir, devolver):
	"""A Nota em Emitindo cuja hora passou: a emissão volta para a fila com `emitir`. O evento não se repete sozinho:
	`devolver(doc)` leva a Nota à situação de antes, e a pessoa pede de novo."""
	# Worker morto de uma vez (troca de versão) deixa o job "started", e o RQ só confere isso a cada 10 minutos.
	get_queue("short").started_job_registry.cleanup()
	for nome in frappe.get_list(
		"Nota", filters={"situacao": "Emitindo", "reenviar_em": ["<=", now_datetime()]}, pluck="name"
	):
		try:
			_retomar(nome, emitir, devolver)
		except Exception:  # o erro em uma Nota não para as outras; ela tenta de novo no próximo minuto
			frappe.db.rollback()
			frappe.log_error("A retomada da Nota falhou", reference_doctype="Nota", reference_name=nome)
	paradas = {"situacao": "Emitindo", "motivo_codigo": str(Codigo.PAROU), "reenvios": [">=", QUEDAS_ATE_AVISAR]}
	if not frappe.db.exists("Nota", paradas):
		alertas.fechar(ALERTA_DE_QUEDA)


def _retomar(nome, emitir, devolver):
	job = get_job(f"nota-{nome}")
	situacao_do_job = job and job.get_status(refresh=False)
	if situacao_do_job in (JobStatus.QUEUED, JobStatus.STARTED):
		return
	morreu = situacao_do_job == JobStatus.FAILED
	if morreu:  # a execução do worker morto some antes do índice dela, e o RQ falharia ao apagar o job
		job.execution_registry.cleanup(float("inf"))
	doc = frappe.get_doc("Nota", nome, for_update=True)
	if doc.situacao != "Emitindo":  # o trabalho terminou depois da consulta
		return frappe.db.rollback()
	if morreu or doc.situacao_antes:
		frappe.log_error("O trabalho da Nota parou no meio", reference_doctype="Nota", reference_name=nome)
	if doc.situacao_antes:
		return devolver(doc)
	quedas = (doc.reenvios or 0) + 1 if morreu else 0
	avisar = quedas >= QUEDAS_ATE_AVISAR
	if morreu:
		esperar(doc, Motivo(f"{_(PAROU)} {_(EQUIPE_AVISADA)}" if avisar else _(PAROU), Codigo.PAROU))
	else:
		doc.db_set(vigiar())
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # solta a Nota antes de o worker pegar
	enfileirar(emitir, nome)
	if avisar:  # por último: o e-mail do alerta que falha não segura a Nota
		alertas.abrir(ALERTA_DE_QUEDA, _("A Nota {0} parou {1} vezes sem resposta. Veja o Error Log e o log do worker.").format(nome, quedas))


def tentar(doc, sem_resposta, funcao, *args):
	"""(o que `funcao(*args)` devolveu, None), ou (None, o Motivo de não ter dado certo). `sem_resposta` é o texto para o
	silêncio do autorizador de `doc`, a Nota. Só ele não desfaz o que a função gravou: o documento já saiu e a consulta decide depois."""
	try:
		return funcao(*args), None
	except SemResposta:
		return None, Motivo(sem_resposta, Codigo.SEM_RESPOSTA)
	except frappe.ValidationError as erro:  # certificado bloqueado, imposto sem alíquota, gerador do CIOT fora
		frappe.db.rollback()
		return None, Motivo(erro, Codigo.NAO_SAIU)
	except XMLInvalido as erro:
		frappe.db.rollback()
		frappe.log_error(f"XML fora do leiaute na Nota {doc.name}", _sem_valores(erro))
		return None, Motivo(_(FORA_DO_LEIAUTE), Codigo.NAO_SAIU)


def mudar_situacao(doc, situacao, motivo=None, reenviar_em=None):
	doc.db_set({"situacao": situacao, "reenviar_em": reenviar_em, "situacao_antes": None, **campos_do_motivo(motivo)})
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o app lê a situação em outra requisição
	for usuario in por_referencia.quem_emite(doc) if doc.referencia else [doc.owner]:  # quem criou pode ser o outro lado (#101)
		if papel_ativo.pode_ler(doc, usuario):
			frappe.publish_realtime("nota", {"nota": doc.name, "situacao": situacao}, user=usuario)


def esperar(doc, motivo):
	"""O autorizador não respondeu, ou o trabalho parou: a Nota segue Emitindo, com a hora de `retomar` tentar de novo."""
	reenvios = (doc.reenvios or 0) + 1
	doc.db_set("reenvios", reenvios)
	espera = min(INTERVALO_MAXIMO, 2**reenvios)
	mudar_situacao(doc, "Emitindo", motivo, add_to_date(now_datetime(), minutes=espera))


def parar(doc, volta, motivo):
	"""Sem poder seguir, a Nota vai para `volta`, editável; mas não com um documento enviado e não consultado, que pode
	estar autorizado: aí ela espera, e o app consulta de novo sozinho."""
	if frappe.db.exists("Documento da Nota", {"parent": doc.name, "situacao": "Enviado"}):
		return esperar(doc, Motivo(f"{_(PAROU)} {motivo}", Codigo.PAROU))
	mudar_situacao(doc, volta, motivo)


def campos_do_motivo(motivo):
	"""Os campos da Nota que guardam o Motivo. None limpa os três."""
	return {
		"motivo_situacao": motivo and str(motivo),
		"motivo_codigo": motivo and str(motivo.codigo),
		"motivo_cstat": motivo and motivo.cstat,
	}


def _sem_valores(erro):
	"""Que campo quebrou qual regra. O valor pode ser dado pessoal, e o Error Log é da equipe."""
	campos = [
		f"{campo[1]} ({regra[1] if (regra := re.search(r"facet '(\w+)'", linha)) else 'leiaute'})"
		for linha in erro.erros
		if (campo := re.search(r"Element '(?:\{[^}]*\})?(\w+)'", linha))
	]
	return "\n".join(dict.fromkeys(campos)) or "leiaute"
