"""A Reputação (#120): o que o app mostra de um Contratado ou de uma Empresa a quem pensa em contratar.

Só lê e só informa: nada aqui recusa, esconde ou ordena ninguém. É de quem é parte no Frete, o Caminhoneiro (com todos os
caminhões dele) ou a Empresa, nunca do Motorista. A Empresa que contrata e também leva Carga tem uma de cada lado, porque os
critérios são outros.
"""

from datetime import timedelta

import frappe
from frappe.utils import flt, get_datetime, now_datetime

from rota.frete import mesma_pessoa

CRITERIOS = {  # quem avalia: {campo: nome na tela}
	"Contratado": {"pagamento_em_dia": "Pagamento em dia", "espera": "Espera", "informacao_correta": "Informação correta"},
	"Contratante": {"pontualidade": "Pontualidade", "cuidado_com_a_carga": "Cuidado com a carga", "comunicacao": "Comunicação"},
}
OUTRO = {"Contratado": "Contratante", "Contratante": "Contratado"}
CULPA_DE = {"Contratado": "Contratado", "Contratante": "Publicador"}  # o lado e a culpa, como o Cancelamento grava
AVALIACAO, CANCELAMENTO, CONTESTACAO = "Avaliacao do Frete", "Cancelamento do Frete", "Contestacao da Reputacao"
MINIMO = 5
PRAZO_DA_CULPA = timedelta(hours=48)


def de(**dono):
	"""A Reputação de um dono: `contratante`, `caminhoneiro` ou `transportadora`.

	Fica de fora o que está contestado e o que a equipe retirou. A média entra de MINIMO em MINIMO avaliações, na ordem em que apareceram: com uma a uma, a diferença entre a média de ontem
	e a de hoje diria a nota que acabou de entrar.
	"""
	lado = "Contratante" if "contratante" in dono else "Contratado"
	criterios = CRITERIOS[OUTRO[lado]]
	filtros = {**dono, "lado": OUTRO[lado], "aparece_em": ["<=", now_datetime()]}
	notas = frappe.db.get_values(AVALIACAO, filtros, ["name", *criterios], as_dict=True, order_by="aparece_em asc, name asc")
	fora = _contestacoes(dono, ("Aberta", "Retirada"))
	notas = [n for n in notas if n.name not in fora]
	notas = notas[: len(notas) // MINIMO * MINIMO]
	por_criterio = {rotulo: sum(n[campo] for n in notas) / len(notas) for campo, rotulo in criterios.items()} if notas else None
	return {
		"lado": lado, "minimo": MINIMO, "avaliacoes": len(notas),
		"media": flt(sum(por_criterio.values()) / len(criterios), 1) if notas else None,
		"criterios": por_criterio and {rotulo: flt(media, 1) for rotulo, media in por_criterio.items()},
		"concluidos": frappe.db.count("Frete", {**dono, "situacao": "Concluído", "carga": ["is", "set"], "mesma_pessoa": 0}),  # sem Carga é Frete externo (#107)
		"cancelamentos": sum(c.conta for c in culpas(**dono)),
	}  # fmt: skip


def culpas(**dono):
	"""Os cancelamentos que puseram a culpa neste dono, do mais novo ao mais antigo, com `conta`: a que ele mesmo assumiu, na
	hora; a que o outro lado pôs, depois de 48 horas sem contestação ou quando a equipe confirma."""
	lado = "Contratante" if "contratante" in dono else "Contratado"
	filtros = {**dono, "culpa": CULPA_DE[lado], "situacao": ["in", ("Concluído", "Mantido")], "carga": ["is", "set"]}
	linhas = frappe.db.get_values(CANCELAMENTO, filtros, ["name", "frete", "carga", "motivo", "lado", "concluido_em"], as_dict=True, order_by="concluido_em desc")
	da_mesma_pessoa = mesma_pessoa.marcados([c.frete for c in linhas])
	linhas = [c for c in linhas if c.frete not in da_mesma_pessoa]
	contestadas, em_recurso = _contestacoes(dono), _em_recurso([c.name for c in linhas])
	for c in linhas:
		c.assumida, c.contestar_ate = c.lado == lado, get_datetime(c.concluido_em) + PRAZO_DA_CULPA
		c.conta = c.assumida or (contestadas[c.name] == "Mantida" if c.name in contestadas else now_datetime() > c.contestar_ate and c.name not in em_recurso)
	return linhas


def _em_recurso(cancelamentos):
	"""Destes cancelamentos, os que o Contratado discute com a equipe (#109): a culpa não conta até a decisão."""
	filtros = {"cancelamento": ["in", cancelamentos], "situacao": "Aberta"}
	return set(frappe.db.get_values("Recurso do Frete", filtros, "cancelamento", pluck=True)) if cancelamentos else set()


def _contestacoes(dono, situacoes=("Aberta", "Mantida", "Retirada")):
	"""{avaliação ou cancelamento contestado: situação}."""
	return dict(frappe.db.get_values(CONTESTACAO, {**dono, "situacao": ["in", situacoes]}, ["registro", "situacao"]))
