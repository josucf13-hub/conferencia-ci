"""O DACTE com o Motorista, para mostrar na fiscalização da estrada (decisão de 25/12/2026).

O Ajuste SINIEF 09/07, cl. 11ª-A, aceita o DACTE em meio eletrônico com o MDF-e emitido, exceto quando o tomador pede o
impresso. O arquivo mostra o valor do frete: é a única exceção à regra de que o Motorista não vê valor (#112). Por isso
ele só sai daqui, só para quem dirige a Viagem agora, e cada abertura fica registrada para o dono do caminhão.

Vai como imagem de cada página, e não em PDF: o app mostra na própria tela, sem abrir a de compartilhar do sistema.
"""

import base64

import frappe
from frappe import _
from frappe.utils import add_months, get_datetime, now_datetime

from rota.emissor import por_referencia
from rota.frete import atribuicao, carga as cargas, divisao, hora as horas, papel
from rota.frete.contratacao import _gravar, _travado, _travar
from rota.nucleo.doctype.pessoa.pessoa import logada

ABERTURA, VIAGEM = "Abertura do DACTE", "Viagem"
MESES = 6  # como a consulta da posição: é registro de acesso


@frappe.whitelist(methods=["POST"])
def dacte(viagem: str):
	"""{"dacte", "paginas"}: as páginas do DACTE em PNG, só para quem dirige esta Viagem agora."""
	papel.ativo_ou_motorista()
	v = papel.achar(VIAGEM, viagem)
	if v and v.situacao in atribuicao.ENCERRADAS and atribuicao.pessoa_que_dirige(v) == logada():
		frappe.throw(_("Esta Viagem já terminou, e o DACTE não fica mais no app."))
	if not v or not atribuicao.dirige_agora(v) or not v.motorista:  # o dono que dirige abre o DACTE pela Nota dele
		frappe.throw(_("Só o motorista desta Viagem abre o DACTE por aqui."), frappe.PermissionError)
	if not (qual := disponivel(v)):
		frappe.throw(_("O CT-e e o MDF-e ainda não foram autorizados."))
	return {"dacte": qual, "paginas": [base64.b64encode(p).decode() for r in divisao.referencias(v) if r for p in por_referencia.paginas_do_dacte(r)]}


@frappe.whitelist(methods=["POST"])
def abriu(viagem: str, id_local: str, relogios: dict | str):
	"""O Motorista abriu o DACTE. Pode chegar horas depois e repetido, também com a Viagem terminada: a hora sai dos `relogios`."""
	recebido = now_datetime()
	v = papel.achar(VIAGEM, viagem)
	pessoa = logada()  # sem pedir papel: quem saiu da frota depois da entrega ainda manda o que ficou no aparelho
	if not v or not pessoa or not v.motorista or pessoa != atribuicao.pessoa_que_dirige(v):
		frappe.throw(_("Só o motorista desta Viagem registra a abertura do DACTE."), frappe.PermissionError)
	_travado(_registrar, v.name, cargas.chave(v), pessoa, id_local, recebido, frappe.parse_json(relogios))
	return {"agora": str(now_datetime())}


def _registrar(viagem, carga, pessoa, id_local, recebido, relogios):
	_travar(carga)
	if frappe.db.exists(ABERTURA, {"viagem": viagem, "id_local": id_local}):
		return
	v = frappe.get_doc(VIAGEM, viagem)
	try:
		h = horas.reconstruir(recebido, max(get_datetime(p.saiu_em or v.creation) for p in v.paradas[:1]), relogios)  # o DACTE existe desde a primeira coleta (#115)
	except ValueError:
		frappe.throw(_("O registro chegou incompleto. Tente de novo."))
	_gravar(frappe.get_doc({
		"doctype": ABERTURA, "viagem": viagem, "pessoa": pessoa, "hora": h.hora, "recebido_em": recebido, "offline": h.offline,
		"relogio_alterado": h.alterado, "id_local": id_local,
	}))  # fmt: skip


def disponivel(v):
	"""Qual DACTE o Motorista pode abrir agora, por um código que muda quando o CT-e muda; None fora do prazo dele."""
	if v.situacao in atribuicao.ENCERRADAS:
		return None
	return "-".join(codigo for r in divisao.referencias(v) if r and (codigo := por_referencia.dacte(r))) or None


def aberturas(v):
	"""Para o dono do caminhão, na Viagem dele: quem abriu e quando, da mais nova para a mais antiga."""
	if not v.motorista:
		return []
	lidas = frappe.db.get_values(ABERTURA, {"viagem": v.name}, ["name", "hora", "offline", "relogio_alterado"], as_dict=True, order_by="hora desc")
	return [{**a, "nome": v.condutor_nome or _("Motorista que excluiu a conta")} for a in lidas]


def apagar():
	"""Job diário: as aberturas de mais de 6 meses. Ocorrência ou processo em andamento segura, como nos pontos do trajeto."""
	frappe.db.sql(
		"""delete a from `tabAbertura do DACTE` a left join `tabViagem` v on v.name = a.viagem
		where a.hora < %s and ifnull(v.guardar_pontos, 0) = 0""",
		add_months(now_datetime(), -MESES),
	)
