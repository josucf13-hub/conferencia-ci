"""Painel da CNTA (#70, spec #51): o Admin da CNTA no Desk.

Papel `Admin da CNTA`: entra no Desk com segundo fator obrigatório e sessão curta, não é Caminhoneiro nem
equipe de Empresa e não tem permissão em nenhum DocType do app além da Certidão do PES. O que ele vê vem
de relatórios que escrevem a consulta e devolvem só as colunas do painel: nunca valor, NF-e nem tomador
(spec #51, seção do Admin da CNTA). Só entra o caminho PAA (Emitente com Vínculo PAA).
"""

from datetime import UTC, datetime, timedelta

import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime, today

from rota.emissor import modelos_de_email
from rota.nucleo import correio, formatos
from rota.nucleo import papel as papel_

PAPEL = "Admin da CNTA"
WORKSPACE = "Painel da CNTA"
SESSAO_PARADA = "00:30:00"  # sem uso por 30 minutos, a sessão acaba
SESSAO_TETO = timedelta(hours=4)  # e acaba de qualquer jeito 4 horas depois de entrar
INCOMPATIVEIS = ("Caminhoneiro", "Equipe da Empresa")


def papel():
	"""Papel do Desk com segundo fator e o Module Profile que esconde o que o Frappe abre a todo usuário do Desk.
	Install e migrate. O segundo fator vale só para quem tem um papel marcado: ligar o recurso no site não
	muda o login do Contador nem do Caminhoneiro."""
	papel_.garantir(PAPEL, desk_access=1, two_factor_auth=1)
	frappe.db.set_single_value("System Settings", "enable_two_factor_auth", 1)
	papel_.so_o_modulo(PAPEL, "Emissor")


def sessao_curta(login_manager=None):
	"""Hook on_session_creation: o prazo da sessão do admin é este, não o dos dias do site."""
	if PAPEL not in frappe.get_roles(frappe.session.user):
		return
	dados = frappe.local.session.data
	dados.session_expiry = SESSAO_PARADA
	dados.session_end = (datetime.now(UTC) + SESSAO_TETO).isoformat()
	frappe.local.session_obj.update(force=True)


def so_papel_proprio(doc, method=None):
	"""User.before_validate: o admin da CNTA não é Caminhoneiro nem equipe de Empresa (spec: sem permissão de
	Caminhoneiro). O app já recusa o inverso: quem tem conta no app não ganha Desk. Quem é só admin da CNTA
	entra no Painel e no Module Profile que esconde o resto do Desk."""
	papeis = {r.role for r in doc.roles}
	if PAPEL not in papeis:
		return
	if papeis & set(INCOMPATIVEIS):
		frappe.throw(_("O admin da CNTA não pode ser Caminhoneiro nem da equipe de uma Empresa."))
	if "System Manager" not in papeis:
		doc.module_profile = doc.module_profile or PAPEL
		doc.default_workspace = doc.default_workspace or WORKSPACE


# --- certidões do PES ---

AVISO_DIAS = 30


def admins():
	"""E-mail de cada admin da CNTA ativo."""
	papel, usuario = frappe.qb.DocType("Has Role"), frappe.qb.DocType("User")
	return (
		frappe.qb.from_(papel).join(usuario).on(papel.parent == usuario.name)
		.where((papel.role == PAPEL) & (papel.parenttype == "User") & (usuario.enabled == 1))
		.select(usuario.email).run(pluck=True)
	)  # fmt: skip


def avisar_certidoes():
	"""Diário: avisa os admins da CNTA, uma vez por certidão, quando faltam 30 dias ou menos para vencer."""
	certidoes = frappe.get_list(
		"Certidao do PES",
		{"validade": ["<=", add_days(today(), AVISO_DIAS)], "avisada_em": ["is", "not set"]},
		["name", "tipo", "validade"],
		order_by="validade",
	)
	destinos = admins()
	if not (certidoes and destinos):
		return
	linhas = [
		[c.tipo, _("{0} ({1})").format(formatos.data(c.validade), _prazo((getdate(c.validade) - getdate()).days))]
		for c in certidoes
	]
	for destino in destinos:
		correio.enviar(destino, modelos_de_email.CERTIDOES, {"certidoes": linhas})
	for c in certidoes:
		frappe.db.set_value("Certidao do PES", c.name, "avisada_em", now_datetime())


def _prazo(dias):
	if not dias:
		return _("vence hoje")
	quanto = _("1 dia") if abs(dias) == 1 else _("{0} dias").format(abs(dias))
	return _("vence em {0}").format(quanto) if dias > 0 else _("venceu há {0}").format(quanto)


def exigir():
	"""Relatórios do painel: só o admin da CNTA e a equipe da plataforma (PermissionError para os outros)."""
	frappe.only_for([PAPEL, "System Manager"])
