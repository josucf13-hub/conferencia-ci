"""A mesma pessoa dos dois lados do Frete (#122): pode fechar, o Frete fica marcado e não conta na Reputação de ninguém.

Quem decide é o CPF, e não a conta: vale para o Caminhoneiro que está na equipe da Empresa que contrata, para as duas
Empresas com alguém em comum e para quem tem duas contas. Se a Empresa que contrata tem outro Gestor, a aprovação é dele.
Só com a chave "Vários papéis na mesma conta": sem ela, tudo segue como antes.
"""

import frappe
from frappe import _

from rota.nucleo import papel_ativo
from rota.nucleo.doctype.pessoa.pessoa import logada

OUTRO_GESTOR = "Quem leva esta Carga também está na equipe da sua Empresa. Outro Gestor precisa aprovar este Frete."
NAO_CONTA = "Neste Frete, a mesma pessoa está dos dois lados. Ele não conta na Reputação e não tem avaliação."


def em_comum(empresa, c):
	"""Os CPFs que estão na Empresa que contrata e no Contratado `c`. Vazio com a chave desligada."""
	if not empresa or not papel_ativo.ligado():
		return set()
	do_contratado = _da_empresa(c.transportadora) if c.transportadora else {frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "cpf")}
	return _da_empresa(empresa) & do_contratado


def falta_outro_gestor(empresa, c, *decidiram):
	"""A Empresa tem outro Gestor, e nenhum CPF de `decidiram` é o dele."""
	comuns = em_comum(empresa, c)
	outros = comuns and set(frappe.db.get_values("Membro da Empresa", {"empresa": empresa, "situacao": "Ativo", "papel": "Gestor"}, "cpf", pluck=True)) - comuns
	return bool(outros) and not outros & set(decidiram)


def exigir_outro_gestor(empresa, c, *decidiram):
	"""Recusa se a aprovação tem de ser de outro Gestor. `decidiram`: os CPFs de quem já aprovou, além de quem está logado."""
	eu = logada("cpf")
	if falta_outro_gestor(empresa, c, *decidiram, eu and eu.cpf):
		frappe.throw(_(OUTRO_GESTOR))


def aviso(empresa, c):
	"""O que o Contratado lê antes de aceitar, ou None."""
	if not em_comum(empresa, c):
		return None
	quem = _("Alguém da sua Empresa também está") if c.transportadora else _("Você também está")
	texto = _("{0} na equipe da Empresa desta Carga. O Frete fica marcado e não conta na Reputação.").format(quem)
	return f"{texto} {_('Outro Gestor dela precisa aprovar.')}" if falta_outro_gestor(empresa, c) else texto


def no_externo(quem_contratou, c):
	"""O Frete externo (#107): `quem_contratou` sai do documento que quem leva digitou (`contratado.por_documento`)."""
	if not papel_ativo.ligado() or not quem_contratou:
		return False
	if quem_contratou.transportadora:
		return bool(em_comum(quem_contratou.transportadora, c))
	return quem_contratou.caminhoneiro == c.caminhoneiro


def marcados(fretes):
	"""Destes Fretes, os que têm a mesma pessoa dos dois lados."""
	return set(frappe.db.get_values("Frete", {"name": ["in", list(fretes)], "mesma_pessoa": 1}, "name", pluck=True)) if fretes else set()


def _da_empresa(empresa):
	"""A equipe, quem responde pelo certificado e, no produtor rural, o CPF da própria Empresa."""
	cpfs = frappe.db.get_values("Membro da Empresa", {"empresa": empresa, "situacao": "Ativo"}, "cpf", pluck=True)
	emitente, cpf = frappe.db.get_value("Empresa", empresa, ["emitente", "cpf"])
	titular = frappe.db.get_value("Pessoa", frappe.db.get_value("Emitente", emitente, "pessoa") or "-", "cpf")
	return {*cpfs, cpf, titular} - {None, ""}
