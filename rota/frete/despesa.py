"""Despesa da Viagem (#107): o que o Caminhoneiro pagou para executar uma Viagem dele, com foto opcional.

Só ele lança, vê e apaga. O Motorista que dirige para ele, a Empresa que contratou e a Transportadora não. O app não lê o
cupom: vale o que ele digita.
"""

from decimal import ROUND_HALF_UP, Decimal

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import flt, getdate, today

from rota.frete import papel, viagem as viagens
from rota.frete.carga import Num
from rota.frete.contratacao import _gravar
from rota.nucleo import auditoria

DOCTYPE = "Despesa da Viagem"
POR_HORA = 60  # cada uma pode trazer uma foto de até 6 MB, que fica no disco e no backup


@frappe.whitelist()
def da_viagem(viagem: str):
	return _visao(_minha(viagem))


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=POR_HORA, seconds=3600, ip_based=False, user_based=True)
def lancar(viagem: str, tipo: str, valor: Num, data: str, descricao: str | None = None, foto: str | None = None, foto_hash: str | None = None):
	"""`foto`: o JPEG em base64, com o SHA-256 que o aparelho calculou, como nos registros da Parada."""
	v = _minha(viagem)
	valor = flt(valor, 2)
	if valor <= 0:
		frappe.throw(_("Informe o valor da despesa."))
	if tipo not in _tipos():
		frappe.throw(_("Escolha o tipo da despesa."))
	try:
		dia = getdate(data)
	except (ValueError, frappe.ValidationError):
		dia = None
	if not dia or dia > getdate():
		frappe.throw(_("Confira a data da despesa: ela não pode ser depois de hoje."))
	imagem = viagens._imagem(foto, foto_hash) if foto else None
	d = frappe.get_doc({
		"doctype": DOCTYPE, "viagem": v.name, "caminhoneiro": v.caminhoneiro, "tipo": tipo, "valor": valor, "data": dia,
		"descricao": (descricao or "").strip()[:140],
	})  # fmt: skip
	_gravar(d)
	if imagem:
		arquivo = frappe.get_doc({
			"doctype": "File", "file_name": f"despesa-{d.name}.jpg", "content": imagem, "is_private": 1,
			"attached_to_doctype": DOCTYPE, "attached_to_name": d.name, "attached_to_field": "foto",
		})  # fmt: skip
		_gravar(arquivo)
		d.db_set("foto", arquivo.file_url, update_modified=False)
	return _visao(v)


@frappe.whitelist(methods=["POST"])
def apagar(despesa: str):
	d = _minha_despesa(despesa)
	auditoria.registrar("Despesa da Viagem apagada", documento=d)
	apagar_de_vez(DOCTYPE, [d.name])
	return _visao(frappe.get_doc(viagens.DOCTYPE, d.viagem))


@frappe.whitelist(methods=["GET"])
def foto(despesa: str):
	d = _minha_despesa(despesa)
	arquivo = frappe.get_doc("File", {"attached_to_doctype": DOCTYPE, "attached_to_name": d.name, "attached_to_field": "foto"})
	frappe.local.response.update({"type": "download", "display_content_as": "inline", "filename": arquivo.file_name, "filecontent": arquivo.get_content()})


# --- para o resumo e a exclusão de conta ---


def centavos(valor):
	return int((Decimal(str(valor or 0)) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def caminhoneiro():
	eu = papel.ativo()
	if not eu.caminhoneiro:
		frappe.throw(_("Só o Caminhoneiro lança e vê as despesas e o resumo dele."), frappe.PermissionError)
	return eu.caminhoneiro


def apagar_de_vez(doctype, nomes):
	"""Sem cópia em Deleted Document. As fotos anexadas saem junto. Quem chama já conferiu de quem é."""
	for nome in nomes:
		frappe.delete_doc(doctype, nome, force=True, ignore_permissions=True, delete_permanently=True)


# --- por dentro ---


def _minha(viagem):
	"""A Viagem de quem tem o caminhão, e não a de quem dirige para ele."""
	dono, v = caminhoneiro(), papel.achar(viagens.DOCTYPE, viagem)
	if not v or v.caminhoneiro != dono:
		frappe.throw(_("Esta Viagem não é sua."), frappe.PermissionError)
	return v


def _minha_despesa(despesa):
	dono, d = caminhoneiro(), papel.achar(DOCTYPE, despesa)
	if not d or d.caminhoneiro != dono:
		frappe.throw(_("Esta despesa não é sua."), frappe.PermissionError)
	return d


def _tipos():
	return frappe.get_meta(DOCTYPE).get_field("tipo").options.split("\n")


def _visao(v):
	campos = ["name", "tipo", "valor", "data", "descricao", "foto"]
	linhas = frappe.db.get_values(DOCTYPE, {"viagem": v.name}, campos, as_dict=True, order_by="data desc, creation desc")
	for d in linhas:
		d.foto = bool(d.foto)
	return {"viagem": v.name, "tipos": _tipos(), "hoje": today(), "despesas": linhas, "total": sum(centavos(d.valor) for d in linhas) / 100}
