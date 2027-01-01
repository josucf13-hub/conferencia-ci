"""O que o resto do Frete precisa saber da Ocorrência (#109) sem depender dela: quem parou a Viagem, onde, se ela conta por que
falta o comprovante, a conclusão parcial e o acordo por avaria. As ações ficam em `rota.frete.ocorrencia`."""

import frappe
from frappe.utils import now_datetime

from rota.frete import repassado
from rota.frete.contratacao import _gravar

DOCTYPE, FILA_SEM_MOVIMENTO = "Ocorrencia", "Ocorrencia sem Movimento"
ABERTA, ENCERRADA = "Aberta", "Encerrada"
CONTRATADO, CONTRATANTE = "Contratado", "Contratante"
ROUBO = "Roubo ou furto"
PARCIAL, CANCELADO = "Conclusão parcial", "Cancelamento"
PROPOSTO, ACORDADO, RECUSADO = "Proposto", "Acordado", "Recusado"
IMPRECISA, SIMULADA = "Localização imprecisa", "Localização simulada no aparelho"


def que_parou(v):
	"""A Ocorrência que parou a Viagem e não acabou com o caminhão seguindo, ou None."""
	return parada_na(v, retomada_em=["is", "not set"])


def parada_na(v, **filtros):
	nome = v and frappe.db.get_value(DOCTYPE, {"viagem": v.name, "interrompeu": 1, **filtros}, "name", order_by="creation desc")
	return frappe.get_doc(DOCTYPE, nome) if nome else None


def lugar(o):
	"""Onde o caminhão parou, se o aparelho de quem dirige provou: serve à conta do trecho."""
	if o and o.latitude and IMPRECISA not in (o.motivos or "") and SIMULADA not in (o.motivos or ""):
		return frappe._dict(latitude=o.latitude, longitude=o.longitude)
	return None


def levaram_a_carga(v):
	o = que_parou(v)
	return bool(o and o.tipo == ROUBO)


def no_lugar_do_comprovante(v, linha):
	"""Ninguém assinou: a Ocorrência de quem leva, aberta nesta entrega, conta por quê. A recusa da carga não serve: ali a
	mercadoria ainda precisa de destino (#111)."""
	filtros = {"viagem": v.name, "parada": linha.parada, "lado": CONTRATADO, "tipo": ["!=", "Recusa"]}
	return bool(linha.chegou_em and frappe.db.exists(DOCTYPE, filtros))


def abertas(v, filho=None):
	"""Para a tela da Viagem, também a de quem só dirige: sem valor nem descrição. `filho`: a Viagem de quem leva, no repasse (#114)."""
	if filho:
		return [*({**o, "parada": o.parada and repassado._par(filho, v, o.parada)} for o in abertas(filho)), *abertas(v)]
	return frappe.db.get_values(DOCTYPE, {"viagem": v.name, "situacao": ABERTA}, ["name", "tipo", "parada", "hora"], as_dict=True, order_by="hora asc")


def ao_cancelar(v):
	"""A Empresa escolheu cancelar o Frete da Viagem parada. Quem chama já travou a Carga."""
	if v and v.situacao == "Interrompida" and (o := que_parou(v)):
		encerrar_por(o, CANCELADO, None, now_datetime())


def ao_desfazer(v):
	"""A plataforma desfez o cancelamento: a Viagem segue parada, e a Empresa escolhe de novo."""
	if v.situacao == "Interrompida" and (o := que_parou(v)):
		o.update({"caminho": None, "decidida_em": None, "situacao": ABERTA, "resolucao": None, "encerrada_em": None})
		_gravar(o)


def parcial(frete):
	"""A conclusão parcial deste Frete, com a conta do trecho, ou None."""
	campos = ["name", "conta", "valor_devido", "piso_do_trecho", "decidida_em", "conta_em", "resolucao"]
	return frappe.db.get_value(DOCTYPE, {"frete": frete, "caminho": PARCIAL}, campos, as_dict=True)


def acordos(frete):
	"""O que ficou acertado por avaria ou falta: o Contratado paga por fora, sem descontar do frete."""
	return frappe.db.get_values(DOCTYPE, {"frete": frete, "acordo": ACORDADO}, ["tipo", "valor_do_acordo as valor", "acordado_em"], as_dict=True, order_by="acordado_em asc")


def responder_ate(ocorrencia):
	"""Até quando as partes respondem ao aviso de Ocorrência sem movimento (#127). None fora da fila."""
	return frappe.db.get_value(FILA_SEM_MOVIMENTO, {"ocorrencia": ocorrencia, "situacao": ABERTA}, "decidir_ate")


def encerrar_por(o, caminho, resolucao, agora, **mais):
	o.update({"caminho": caminho, "decidida_em": agora, "situacao": ENCERRADA, "resolucao": resolucao, "encerrada_em": agora, "sem_solucao": 0, **mais})
	_gravar(o)
