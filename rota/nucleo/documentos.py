"""CPF e CNPJ: só os números (no CNPJ, também as letras) e os dígitos verificadores (módulo 11 da Receita), num lugar só."""

import re

import frappe
from frappe import _

PESOS_CNPJ = ((5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2), (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2))


def so_digitos(valor):
	return re.sub(r"\D", "", valor or "")


def so_documento(valor):
	"""CPF ou CNPJ sem pontos, com as letras que o CNPJ pode ter (NT Conjunta 2025.001)."""
	return re.sub(r"[^0-9A-Z]", "", str(valor or "").upper())


def completar_cpf(base):
	"""Os 9 primeiros números do CPF com os 2 dígitos verificadores."""
	for tamanho in (9, 10):
		soma = sum(int(d) * peso for d, peso in zip(base, range(tamanho + 1, 1, -1), strict=True))
		base += str(soma * 10 % 11 % 10)
	return base


def completar_cnpj(base):
	"""Os 12 primeiros lugares do CNPJ com os 2 dígitos verificadores; a letra vale o código dela menos 48 (IN RFB 2229/2024),
	o que deixa os números como eram."""
	for pesos in PESOS_CNPJ:
		resto = sum((ord(d) - 48) * p for d, p in zip(base, pesos, strict=True)) % 11
		base += str(0 if resto < 2 else 11 - resto)
	return base


def cpf_valido(cpf):
	cpf = cpf or ""
	return len(cpf) == 11 and cpf.isdigit() and len(set(cpf)) > 1 and completar_cpf(cpf[:9]) == cpf


def cnpj_valido(cnpj):
	cnpj = cnpj or ""
	return bool(re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", cnpj)) and len(set(cnpj)) > 1 and completar_cnpj(cnpj[:12]) == cnpj


def documento_valido(numero):
	"""CPF ou CNPJ (numérico ou alfanumérico) com os dígitos verificadores certos (regras F96 e F98 do MDF-e)."""
	return cnpj_valido(numero) if len(numero or "") == 14 else cpf_valido(numero)


def mascarado(documento):
	"""O documento para mostrar a outra pessoa: o CPF sai sem as pontas; o CNPJ, que é público, inteiro."""
	return f"***.{documento[3:6]}.{documento[6:9]}-**" if len(documento or "") == 11 else documento


def exigir_cpf(cpf):
	"""Os 11 números do CPF digitado, ou recusa: quem entra é a pessoa, o CNPJ vem do certificado."""
	digitos = "".join(c for c in str(cpf or "") if c.isdigit())
	if len(digitos) == 14:
		frappe.throw(_("Entre com o seu CPF. O CNPJ entra depois, pelo certificado."))
	if not cpf_valido(digitos):
		frappe.throw(_("CPF inválido."))
	return digitos
