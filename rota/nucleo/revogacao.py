"""Consulta de revogação do certificado: a LCR publicada pela certificadora (#82, issue #40).

No Simulado a resposta vem da tabela do Desk. Fora dele, baixa a LCR do endereço que o próprio
certificado traz (CRL Distribution Points), confere a assinatura da AC e procura o número de série.
"""

import datetime

import frappe
import requests
from cryptography import x509
from frappe import _

from rota.nucleo import adaptadores
from rota.nucleo import certificado as certificado_

SEM_RESPOSTA = (
	"Não conseguimos conferir agora se o certificado foi revogado. Tente de novo em alguns minutos."
)


class Simulado(adaptadores.Simulador):
	nome = "Revogação do certificado (LCR)"
	respostas = ("Não revogado", "Revogado", "Sem resposta")

	def revogado(self, certificado, emissor):
		match self.proxima_resposta():
			case "Revogado":
				return True
			case "Sem resposta":
				frappe.throw(_(SEM_RESPOSTA))
		return False


class LCR(adaptadores.Real):
	def __init__(self, integracao="revogacao"):
		super().__init__(integracao)

	def revogado(self, certificado, emissor):
		"""True se a LCR da AC lista o certificado. Sem LCR válida em nenhum endereço, não decide: erro."""
		for url in _enderecos(certificado):
			try:
				resposta = requests.get(url, timeout=20)
				resposta.raise_for_status()
				lcr = x509.load_der_x509_crl(resposta.content)
			except requests.RequestException, ValueError:
				continue  # o próximo endereço pode responder; sem nenhum, SEM_RESPOSTA
			agora = datetime.datetime.now(datetime.UTC)
			if (
				lcr.issuer != emissor.subject
				or not lcr.is_signature_valid(certificado_.chave_publica(emissor))
				or (lcr.next_update_utc and lcr.next_update_utc < agora)
			):
				continue
			return lcr.get_revoked_certificate_by_serial_number(certificado.serial_number) is not None
		frappe.throw(_(SEM_RESPOSTA))

	def testar(self):
		return _("A revogação é conferida na LCR que cada certificado indica, no envio e uma vez por dia.")


def _enderecos(certificado):
	try:
		pontos = certificado.extensions.get_extension_for_class(x509.CRLDistributionPoints).value
	except x509.ExtensionNotFound:
		return []
	return [
		nome.value
		for ponto in pontos
		for nome in ponto.full_name or []
		if isinstance(nome, x509.UniformResourceIdentifier) and nome.value.startswith("http")
	]
