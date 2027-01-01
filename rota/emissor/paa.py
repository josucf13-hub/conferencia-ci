"""Emissão do autônomo pelo PAA da CNTA (#64).

NT CT-e 2024.003 v1.01 e NT MDF-e 2022.002 v1.02 (portal da SVRS, lidas em 24/12/2026), item 4: o
PAA assina "o conteúdo do atributo Id do CTe / Evento (convertido para array de bytes) com padrão de
assinatura assimétrica RSA SHA1", em base64 no SignatureValue, e põe a chave pública do emitente em
RSAKeyValue (Modulus e Exponent). A chave é a do vínculo do PES; o XML leva também a assinatura
XMLDSig com o e-CNPJ da CNTA, que precisa ter a mesma raiz de CNPJ do PAA (regra PAA04, 917).
"""

import base64

import frappe
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from frappe import _
from frappe.utils import getdate
from lxml import etree

from rota.emissor.montador import Montador
from rota.nucleo import adaptadores, cadastro, vinculo_paa
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import carregar_a1

SEM_A1 = "O caminho pela CNTA está sem o e-CNPJ da CNTA válido. Avise o suporte; a Nota não saiu."
# LC 214/2025, art. 26, VII e § 1º, V: o TAC não é contribuinte do IBS e da CBS, mas pode optar. No PAA o app só manda a
# classificação de não contribuinte; a dispensa de CNPJ até 31/12/2028 também é só de quem não optou (Ato Conjunto
# RFB/CGIBS 8/2026, art. 2º, II).
OPTANTE = (
	"Você marcou que optou por recolher o IBS e a CBS. Quem opta vira contribuinte e precisa de CNPJ, e o app só emite "
	"pela CNTA para quem não optou. Se marcou por engano, mude em Documentos, Dados do emitente."
)
# Regra PAA03 (916), "Rejeição: Emitente não associado ao PAA", nas duas NT; no evento a SVRS não exige
# o vínculo ativo, então o app envia e, se vier 916, explica.
SEM_VINCULO_916 = (
	"A SVRS recusou porque o seu CPF não está mais vinculado à CNTA (rejeição 916). Refaça o vínculo no PES e "
	"envie o arquivo de chaves novo em Vínculo com a CNTA; depois peça de novo."
)
EVENTO_SEM_VINCULO = (
	"O seu vínculo com a CNTA não está ativo. O app enviou mesmo assim, porque a SVRS aceita evento sem vínculo "
	"ativo; se ela recusar, explicamos aqui."
)


def exigir_cnta():
	"""O caminho aberto no Desk e o e-CNPJ da CNTA válido, sem abrir a chave."""
	if not cadastro.cnta_ativa():
		frappe.throw(_(vinculo_paa.FECHADO))
	config = frappe.db.get_singles_dict(adaptadores.CONFIG, cast=True)
	if not (config.cnta_cnpj and config.cnta_a1_cnpj and getdate(config.cnta_a1_validade) >= getdate()):
		frappe.throw(_(SEM_A1))


def exigir_vinculo(emitente):
	"""Vínculo vigente e ativo, sem abrir a chave: as mensagens do vinculo_paa.carregar."""
	nome = frappe.db.get_value("Emitente", emitente, "vinculo_paa")
	situacao = nome and frappe.db.get_value("Vinculo PAA", nome, "situacao")
	if not situacao:
		frappe.throw(_(vinculo_paa.SEM_VINCULO))
	if situacao != "Ativo":
		frappe.throw(_(vinculo_paa.BLOQUEIO.get(situacao, vinculo_paa.SEM_VINCULO)))


def serie(emitente):
	"""A série que a SVRS deu no vínculo (970 a 979 para CPF, item 6 das NT)."""
	nome = frappe.db.get_value("Emitente", emitente, "vinculo_paa")
	return nome and frappe.db.get_value("Vinculo PAA", nome, "serie")


def assinar(raiz, emitente, uso, evento=False):
	"""Acrescenta infPAA ao fim do primeiro filho de `raiz` (infCte, infMDFe ou infEvento) e devolve a chave
	e o certificado da CNTA para a XMLDSig. Só no worker de emissão; `evento` aceita vínculo desfeito."""
	chave = vinculo_paa.carregar(emitente, uso, evento=evento)
	inf = raiz[0]
	ns = etree.QName(inf).namespace
	valor = chave.sign(inf.get("Id").encode(), padding.PKCS1v15(), hashes.SHA1())  # noqa: S303 (a NT exige SHA-1)
	publica = chave.public_key().public_numbers()
	del chave

	el = Montador(ns, do_leiaute=False)

	paa = el(inf, "infPAA")
	el(paa, "CNPJPAA", frappe.db.get_single_value(adaptadores.CONFIG, "cnta_cnpj"))
	assinatura = el(paa, "PAASignature")
	el(assinatura, "SignatureValue", base64.b64encode(valor).decode())
	rsa = el(assinatura, "RSAKeyValue")
	el(rsa, "Modulus", _b64(publica.n))
	el(rsa, "Exponent", _b64(publica.e))  # 65537 dá "AQAB", como o item 3 das NT
	return carregar_a1("cnta")


def _b64(inteiro):
	return base64.b64encode(inteiro.to_bytes((inteiro.bit_length() + 7) // 8)).decode()
