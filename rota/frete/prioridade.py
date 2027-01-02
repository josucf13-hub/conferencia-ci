"""Janela de prioridade de Entidade no Mural (#118): por um tempo, só os membros aprovados de uma Entidade veem a Carga.

Nasce desligada (Configuração do Emissor, `prioridade_ligada`) e só liga com o parecer do jurídico: filiação é dado
sensível (LGPD, art. 5º, II), e a janela não pode dizer à Empresa quem é membro. Por isso:

- só vale na Candidatura. No Aceite imediato, quem fechasse dentro da janela seria membro com certeza;
- a Empresa só vê candidatos em `candidatos_em`: outro tanto de tempo depois que a Carga abre para todos. Até lá não há
  lista, contagem nem e-mail, e a API genérica nunca mostra a hora de cada Candidatura (`contratacao.consulta`);
- quem não é membro não vê a Carga nem lê que ela existe: a resposta é a de sempre, "não está mais disponível".
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, now_datetime

from rota.frete import papel
from rota.nucleo import formatos, parecer
from rota.nucleo.adaptadores import CONFIG
from rota.nucleo.cadastro import listar_entidades

HORAS = 24  # o máximo da janela
SO_NA_CANDIDATURA = "A prioridade de Entidade só vale na modalidade Candidatura."


def ligada():
	return bool(frappe.db.get_single_value(CONFIG, "prioridade_ligada")) and not parecer.falta(parecer.PRIORIDADE)


@frappe.whitelist(methods=["GET"])
def entidades():
	"""As que a Empresa pode escolher ao publicar. Vazia com a chave desligada: a tela não mostra o campo."""
	return listar_entidades() if papel.ativo().empresa and ligada() else []


def beneficio(caminhoneiro):
	"""A Entidade cujos benefícios valem para ele agora: aprovado, sem suspensão e com a filiação autorizada. Ou None."""
	filtros = {"name": caminhoneiro, "entidade_situacao": "Aprovado", "entidade_aceite_em": ["is", "set"]}
	return frappe.db.get_value("Caminhoneiro", filtros, "entidade_origem") if caminhoneiro else None


def janela(entidade, horas, modalidade, coleta_inicio):
	"""Os campos da Carga ao publicar. Sem Entidade, nada."""
	if not entidade:
		return {}
	if not ligada():
		frappe.throw(_("A prioridade de Entidade ainda não está aberta."))
	if modalidade != "Candidatura":
		frappe.throw(_(SO_NA_CANDIDATURA))
	if not frappe.db.exists("Entidade", entidade):
		frappe.throw(_("Escolha a Entidade."))
	horas = cint(horas)
	if not 1 <= horas <= HORAS:
		frappe.throw(_("Escolha de 1 a {0} horas de prioridade.").format(HORAS))
	agora = now_datetime()
	candidatos_em = add_to_date(agora, hours=2 * horas)
	if candidatos_em >= get_datetime(coleta_inicio):
		frappe.throw(_("Com {0} horas de prioridade, você só veria os candidatos em {1}, depois do começo da coleta. Escolha menos horas.").format(horas, formatos.data_hora(candidatos_em)))
	return {"prioridade_entidade": entidade, "prioridade_ate": add_to_date(agora, hours=horas), "candidatos_em": candidatos_em}


def aberta_para(carga, eu):
	"""Esta pessoa já pode ver a Carga no Mural? `eu` é o papel ativo."""
	if not carga.prioridade_ate or get_datetime(carga.prioridade_ate) <= now_datetime() or not ligada():
		return True
	return bool(eu and eu.caminhoneiro) and beneficio(eu.caminhoneiro) == carga.prioridade_entidade


def condicao(eu):
	"""O mesmo que `aberta_para`, para a consulta do Mural."""
	if not ligada():
		return "1 = 1"
	aberta = f"`tabCarga`.`prioridade_ate` is null or `tabCarga`.`prioridade_ate` <= {frappe.db.escape(str(now_datetime()))}"
	entidade = beneficio(eu.caminhoneiro)
	return f"({aberta} or `tabCarga`.`prioridade_entidade` = {frappe.db.escape(entidade)})" if entidade else f"({aberta})"


def esconde_candidatos(carga):
	return bool(carga.candidatos_em) and get_datetime(carga.candidatos_em) > now_datetime()
