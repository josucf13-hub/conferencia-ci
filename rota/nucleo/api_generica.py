"""A API genérica do Frappe para quem não é da equipe (ADR 0004)."""

import functools
from typing import Any

import frappe
from frappe import _, client
from frappe.desk.form import activity, document_follow, load, save
from frappe.model import default_fields


@frappe.whitelist()
def get(doctype: str, name: str | int | None = None, filters: str | list | dict[str, Any] | None = None, parent: str | None = None):
	"""No lugar de `frappe.client.get` (hooks.py): sem `filters` para quem não é System Manager.

	O do Frappe procura pelo filtro antes de conferir a permissão. "Achei" ou "não achei", uma faixa por vez, conta o
	valor de campo que a pessoa não pode ver: o ponto da Parada (#94b), um CPF. O app só pede documento pelo nome.
	"""
	if not name and filters is not None and "System Manager" not in frappe.get_roles():
		frappe.throw(_("Peça o documento pelo nome."), frappe.PermissionError)
	return client.get(doctype, name, filters, parent)


# --- o formulário do Desk ---
# O `docinfo` leva o histórico (`Version`) cru, sem olhar o nível de cada campo, com comentário, comunicação, anexo,
# quem viu, com quem se dividiu, nome e e-mail de cada um. O app não usa nenhuma destas portas. O histórico não se
# desliga: é prova.


def _do_desk(original):
	"""`original`, só para quem usa o Desk; e o histórico que ela devolver, só com os campos que a pessoa pode ver."""

	@frappe.whitelist(methods=frappe.allowed_http_methods_for_whitelisted_func[original])
	@functools.wraps(original)
	def porta(*args, **kwargs):
		if frappe.get_cached_value("User", frappe.session.user, "user_type") != "System User":
			frappe.throw(_("Isto é só do Desk, da equipe."), frappe.PermissionError)
		resposta = original(*args, **kwargs)
		if docinfo := frappe.response.get("docinfo"):
			meta = frappe.get_meta(docinfo.doctype)
			for versao in docinfo.versions:
				versao.data = frappe.as_json(_nos_meus_niveis(meta, frappe.parse_json(versao.data or "{}")))
		return resposta

	return porta


def _nos_meus_niveis(meta, dados):
	"""`Version.data` sem os campos de nível que a pessoa não lê, também nas linhas das tabelas."""
	ve = _quem_ve(meta)
	filhos = {t.fieldname: _quem_ve(frappe.get_meta(t.options), meta.name) for t in meta.get_table_fields() if ve(t.fieldname)}
	return {
		**dados,
		"changed": [m for m in dados.get("changed") or [] if ve(m[0])],
		**{
			acao: [[t, {c: v for c, v in linha.items() if filhos[t](c)}] for t, linha in dados.get(acao) or [] if t in filhos]
			for acao in ("added", "removed")
		},
		"row_changed": [
			[t, i, nome, [m for m in mudou if filhos[t](m[0])]] for t, i, nome, mudou in dados.get("row_changed") or [] if t in filhos
		],
	}


def _quem_ve(meta, pai=None):
	niveis = activity.readable_permlevels(meta, pai)
	return lambda campo: niveis is None or (df.permlevel in niveis if (df := meta.get_field(campo)) else campo in default_fields)


getdoc, get_docinfo = _do_desk(load.getdoc), _do_desk(load.get_docinfo)
get_communications, get_filtered_attachments = _do_desk(load.get_communications), _do_desk(load.get_filtered_attachments)
get_user_info_for_viewers = _do_desk(load.get_user_info_for_viewers)
get_activity_timeline = _do_desk(activity.get_activity_timeline)
get_more_email_activities = _do_desk(activity.get_more_email_activities)
get_more_milestone_activities = _do_desk(activity.get_more_milestone_activities)
savedocs, cancel, discard = _do_desk(save.savedocs), _do_desk(save.cancel), _do_desk(save.discard)
# Seguir um registro manda o histórico dele por e-mail.
update_follow, follow_document = _do_desk(document_follow.update_follow), _do_desk(document_follow.follow_document)
