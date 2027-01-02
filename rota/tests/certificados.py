"""Certificados A1 fictícios para os testes, numa cadeia ICP-Brasil de mentira.

A raiz e a AC são geradas uma vez por processo e não valem fora daqui. O A1 segue o formato do e-CNPJ:
CNPJ no otherName 2.16.76.1.3.3 do subjectAltName, dados do responsável (com o CPF) no 2.16.76.1.3.4 e
política no arco do A1, 2.16.76.1.2.1 (DOC-ICP-04 v8.1, 7.1.2.3 b, e DOC-ICP-04.01). O e-CPF leva os mesmos dados,
os do titular, no 2.16.76.1.3.1 (7.1.2.3 a) e não tem CNPJ.
"""

import datetime
import functools

import frappe
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.serialization import (
	BestAvailableEncryption,
	Encoding,
	PublicFormat,
	pkcs12,
)
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from rota.nucleo.certificado import BRAINPOOL_P512R1_EXPLICITA

OID_CNPJ = x509.ObjectIdentifier("2.16.76.1.3.3")
OID_NOME = x509.ObjectIdentifier("2.16.76.1.3.2")  # o nome do responsável
OID_RESPONSAVEL = x509.ObjectIdentifier("2.16.76.1.3.4")
OID_TITULAR = x509.ObjectIdentifier("2.16.76.1.3.1")  # o titular do e-CPF, no mesmo leiaute do responsável
POLITICA_A1 = "2.16.76.1.2.1.999"  # arco do A1; o 999 é fictício
POLITICA_A3 = "2.16.76.1.2.3.999"
CONFIG = "Configuracao do Emissor"


def _nome(texto):
	return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, texto)])


def _ac(nome, chave, emissor, chave_emissor):
	agora = datetime.datetime.now(datetime.UTC)
	hash_ = hashes.SHA512() if isinstance(chave_emissor, ec.EllipticCurvePrivateKey) else hashes.SHA256()
	return (
		x509.CertificateBuilder()
		.subject_name(_nome(nome))
		.issuer_name(emissor)
		.public_key(chave.public_key())
		.serial_number(x509.random_serial_number())
		.not_valid_before(agora - datetime.timedelta(days=30))
		.not_valid_after(agora + datetime.timedelta(days=3650))
		.add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
		.sign(chave_emissor, hash_)
	)


def _der(tag, conteudo):
	n = len(conteudo)
	tamanho = bytes([n]) if n < 128 else bytes([0x80 | (n.bit_length() + 7) // 8]) + n.to_bytes((n.bit_length() + 7) // 8)
	return bytes([tag]) + tamanho + conteudo


def _conteudo(der):
	"""O conteúdo de um TLV DER (sem tag e tamanho)."""
	n = der[1]
	return der[2 + (n & 0x7F) :] if n & 0x80 else der[2:]


def _trocar_chave(certificado, nova_spki, chave_emissor):
	"""O mesmo certificado com outro SubjectPublicKeyInfo, reassinado por `chave_emissor` (a cryptography só grava
	curva pelo nome e não conhece o E-521)."""
	spki = certificado.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
	tbs = _der(0x30, _conteudo(certificado.tbs_certificate_bytes).replace(spki, nova_spki))
	original = _conteudo(certificado.public_bytes(Encoding.DER))
	algoritmo = original[len(certificado.tbs_certificate_bytes) : -len(_der(0x03, b"\0" + certificado.signature))]
	if isinstance(chave_emissor, ec.EllipticCurvePrivateKey):
		assinatura = chave_emissor.sign(tbs, ec.ECDSA(hashes.SHA512()))
	else:
		assinatura = chave_emissor.sign(tbs, padding.PKCS1v15(), hashes.SHA256())
	return x509.load_der_x509_certificate(_der(0x30, tbs + algoritmo + _der(0x03, b"\0" + assinatura)))


def _explicita(certificado, chave_emissor):
	"""Com a brainpoolP512r1 por extenso, como o ITI grava a Raiz v4 e a v13."""
	ponto = certificado.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
	return _trocar_chave(certificado, _der(0x30, BRAINPOOL_P512R1_EXPLICITA + _der(0x03, b"\0" + ponto)), chave_emissor)


@functools.cache
def cadeia_brainpool():
	"""(raiz, AC, chave da AC) na brainpoolP512r1 por extenso, como a Raiz v4 e a v13 da ICP-Brasil."""
	chave_raiz = ec.generate_private_key(ec.BrainpoolP512R1())
	nome = _nome("AC RAIZ FICTICIA BRAINPOOL")
	raiz = _explicita(_ac("AC RAIZ FICTICIA BRAINPOOL", chave_raiz, nome, chave_raiz), chave_raiz)
	chave_ac = ec.generate_private_key(ec.BrainpoolP512R1())
	ac = _explicita(_ac("AC FICTICIA BRAINPOOL", chave_ac, raiz.subject, chave_raiz), chave_raiz)
	return raiz, ac, chave_ac


@functools.cache
def cadeia_ed521():
	"""(raiz, AC, chave que assina os A1): a AC tem chave E-521 (id-Ed521, como a Raiz v7), de bytes fictícios."""
	chave_raiz = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	raiz = _ac("AC RAIZ FICTICIA E521", chave_raiz, _nome("AC RAIZ FICTICIA E521"), chave_raiz)
	chave_ac = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	id_ed521 = _der(0x06, bytes.fromhex("2b0601040182dc2c0201"))  # 1.3.6.1.4.1.44588.2.1
	spki = _der(0x30, _der(0x30, id_ed521) + _der(0x03, b"\0" + bytes(66)))
	ac = _trocar_chave(_ac("AC FICTICIA E521", chave_ac, raiz.subject, chave_raiz), spki, chave_raiz)
	return raiz, ac, chave_ac


@functools.cache
def cadeia():
	"""(raiz, AC, chave da AC): a AC Raiz fictícia e a AC que emite os A1 dos testes."""
	chave_raiz = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	raiz = _ac("AC RAIZ FICTICIA ICP-BRASIL", chave_raiz, _nome("AC RAIZ FICTICIA ICP-BRASIL"), chave_raiz)
	chave_ac = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	ac = _ac("AC FICTICIA DE TESTE", chave_ac, raiz.subject, chave_raiz)
	return raiz, ac, chave_ac


@functools.cache
def cadeia_com_nome_do_iti():
	"""(raiz, AC, chave da AC) com o nome de uma raiz do ITI: para o app, é a cadeia de um certificado de verdade."""
	chave_raiz = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	nome = "Autoridade Certificadora Raiz Brasileira v99"
	raiz = _ac(nome, chave_raiz, _nome(nome), chave_raiz)
	chave_ac = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	return raiz, _ac("AC de teste", chave_ac, raiz.subject, chave_raiz), chave_ac


def confiar_na_raiz(raiz=None):
	"""Põe a raiz fictícia como raiz ICP-Brasil confiável na Configuração (só nesta transação)."""
	raiz = raiz or cadeia()[0]
	frappe.db.set_single_value(CONFIG, "raizes_icp_brasil", raiz.public_bytes(Encoding.PEM).decode())


def gerar_a1(
	cnpj,
	senha,
	razao_social="PESSOA FICTICIA TRANSPORTES",
	dias=365,
	politica=POLITICA_A1,
	lcr=None,
	icp=True,
	cpf=None,
	emissao=None,
	chave=None,
	ecpf=False,
	usos=(ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.EMAIL_PROTECTION),
	nome_do_responsavel="PESSOA FICTICIA DA SILVA",
):
	"""Um .pfx (bytes) emitido pela AC fictícia. `dias` negativo dá um certificado já vencido; `icp=False`
	dá um autoassinado, fora da ICP-Brasil; `lcr` é o endereço da LCR no certificado; `cpf` é o do
	responsável (sem ele, zeros, como a norma manda quando o número não está disponível). Sem `cnpj`, ou com `ecpf`, é um
	e-CPF: `razao_social` é o nome e `cpf`, o do titular. `emissao` é outra (raiz, AC, chave da AC), que passa a ser a raiz confiável;
	`chave` é a do titular (RSA 2048 se faltar); `usos` são os do certificado (os dois do DOC-ICP-04).
	"""
	cnpj = None if ecpf else cnpj
	raiz, ac, chave_ac = emissao or cadeia()
	confiar_na_raiz(raiz)
	chave = chave or rsa.generate_private_key(public_exponent=65537, key_size=2048)
	agora = datetime.datetime.now(datetime.UTC)
	inicio, fim = sorted((agora - datetime.timedelta(days=1), agora + datetime.timedelta(days=dias)))
	nome = _nome(f"{razao_social}:{cnpj or cpf}")
	# Nascimento, CPF, NIS e RG fictícios, órgão e UF; PrintableString, como algumas AC gravam.
	dados = f"01011980{cpf or '0' * 11}{'0' * 11}{'1234567'.zfill(15)}SSPDF".encode()
	da_pessoa = b"\x13" + bytes([len(dados)]) + dados
	if cnpj:  # OCTET STRING com os 14 dígitos, como no e-CNPJ.
		quem = b"\x13" + bytes([len(nome_do_responsavel)]) + nome_do_responsavel.encode()
		nomes = [x509.OtherName(OID_NOME, quem), x509.OtherName(OID_RESPONSAVEL, da_pessoa), x509.OtherName(OID_CNPJ, b"\x04" + bytes([len(cnpj)]) + cnpj.encode())]
	else:
		nomes = [x509.OtherName(OID_TITULAR, da_pessoa)]
	construtor = (
		x509.CertificateBuilder()
		.subject_name(nome)
		.issuer_name(ac.subject if icp else nome)
		.public_key(chave.public_key())
		.serial_number(x509.random_serial_number())
		.not_valid_before(inicio)
		.not_valid_after(fim)
		.add_extension(x509.SubjectAlternativeName(nomes), critical=False)
		.add_extension(
			x509.CertificatePolicies([x509.PolicyInformation(x509.ObjectIdentifier(politica), None)]),
			critical=False,
		)
	)
	if usos:
		construtor = construtor.add_extension(x509.ExtendedKeyUsage(usos), critical=False)
	if lcr:
		ponto = x509.DistributionPoint([x509.UniformResourceIdentifier(lcr)], None, None, None)
		construtor = construtor.add_extension(x509.CRLDistributionPoints([ponto]), critical=False)
	assina = chave_ac if icp else chave
	certificado = construtor.sign(assina, hashes.SHA512() if isinstance(assina, ec.EllipticCurvePrivateKey) else hashes.SHA256())
	return pkcs12.serialize_key_and_certificates(
		b"a1", chave, certificado, [ac] if icp else None, BestAvailableEncryption(senha.encode())
	)


def gerar_lcr(revogados=(), emissao=None):
	"""Uma LCR (DER) da AC fictícia (ou da AC de `emissao`) com os números de série `revogados`."""
	_raiz, ac, chave_ac = emissao or cadeia()
	agora = datetime.datetime.now(datetime.UTC)
	lcr = (
		x509.CertificateRevocationListBuilder()
		.issuer_name(ac.subject)
		.last_update(agora - datetime.timedelta(hours=1))
		.next_update(agora + datetime.timedelta(days=1))
	)
	for serie in revogados:
		lcr = lcr.add_revoked_certificate(
			x509.RevokedCertificateBuilder().serial_number(serie).revocation_date(agora).build()
		)
	hash_ = hashes.SHA512() if isinstance(chave_ac, ec.EllipticCurvePrivateKey) else hashes.SHA256()
	return lcr.sign(chave_ac, hash_).public_bytes(Encoding.DER)
