"""Produtor rural com CPF (#123): contrata Frete com o e-CPF A1 no lugar do e-CNPJ. É uma Empresa com `cpf` e sem
`cnpj`, para o Frete cobrar dele o mesmo que de toda Empresa, pelo mesmo código. Nasce desligado na Configuração."""

import frappe
from frappe import _

from rota.nucleo import adaptadores

DESLIGADO = "O cadastro de produtor rural com CPF está desligado. O que você já contratou segue até o fim."
SO_CONTRATA = "O produtor rural contrata com o CPF: não tem equipe, frota nem emissão de documentos no app."
JA_E = "Você entrou como produtor rural, com o CPF. Nesta primeira versão do app, cada conta tem um papel só."


def ligado():
	return all(frappe.db.get_single_value(adaptadores.CONFIG, chave) for chave in ("frete_ligado", "produtor_rural_ligado"))


def empresa_do_cpf(cpf):
	"""A Empresa deste CPF, se ele é produtor rural."""
	return cpf and frappe.db.get_value("Empresa", {"cpf": cpf})


def documento(empresa):
	"""O CNPJ da Empresa ou, no produtor rural, o CPF."""
	cnpj, cpf = frappe.db.get_value("Empresa", empresa, ["cnpj", "cpf"]) or (None, None)
	return cnpj or cpf


def impedimento(empresa):
	"""Por que esta Empresa não publica nem contrata agora: produtor rural com a chave desligada. None se pode."""
	return _(DESLIGADO) if not ligado() and frappe.db.get_value("Empresa", empresa, "cpf") else None


def recusar(cpf):
	"""Os outros papéis (Caminhoneiro, equipe, e-CNPJ) perguntam aqui antes de aceitar a pessoa."""
	if empresa_do_cpf(cpf):
		frappe.throw(_(JA_E))


def so_contrata(empresa):
	"""Recusa no produtor rural o que só a Empresa com CNPJ faz."""
	if frappe.db.get_value("Empresa", empresa, "cpf"):
		frappe.throw(_(SO_CONTRATA))
