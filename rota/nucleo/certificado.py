"""Certificado A1 do emitente (#82, issue #40, ADR 0007).

O arquivo e a senha chegam no corpo da requisição e são lidos em memória: senha, cadeia ICP-Brasil,
validade, tipo (A1), CNPJ do titular e revogação. A chave e o certificado vão cifrados em envelope
(adaptador `cifra`) e o original é descartado: não vira File, argumento de job nem log. O CNPJ sai do
otherName 2.16.76.1.3.3 do subjectAltName (DOC-ICP-04.01). Quem assina pede `carregar(emitente, uso)`.

O A1 só vale na conta do CPF do responsável gravado nele, no otherName 2.16.76.1.3.4 (decisão do Josué
em 23/12/2026; leiaute em pesquisa/certificado-a1.md). Sócio com outro CPF entra pela Empresa (#87).

A API é a do titular logado: nenhuma função recebe o nome de um Emitente ou Certificado de fora.
"""

import base64
import datetime
import re

from pathlib import Path
from zoneinfo import ZoneInfo

import frappe
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import (
	Encoding,
	NoEncryption,
	PrivateFormat,
	load_der_private_key,
	load_pem_private_key,
)
from cryptography.x509.oid import ExtendedKeyUsageOID
from frappe import _
from frappe.utils import cint, get_url, getdate, now_datetime, sbool
from frappe.utils.password import get_decrypted_password, remove_encrypted_password, set_encrypted_password

from rota.nucleo import adaptadores, aparelho, auditoria, avisos, cifra, correio, formatos, inscricao, isolado, jobs, modelos_de_email, papel_ativo, plano, produtor
from rota.nucleo.doctype.emitente.emitente import do_cpf
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada, logada
from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.documentos import cnpj_valido, cpf_valido, so_documento

OID_CNPJ = x509.ObjectIdentifier("2.16.76.1.3.3")
# Dados do responsável pelo e-CNPJ: nascimento (8), CPF (11), NIS (11), RG (15), órgão e UF (até 10).
# DOC-ICP-04 v8.1, 7.1.2.3 b; o perfil do A1 vale até 02/03/2029 (Resolução CG ICP-Brasil 211/2024, art. 13).
OID_RESPONSAVEL = x509.ObjectIdentifier("2.16.76.1.3.4")
OID_NOME_DO_RESPONSAVEL = x509.ObjectIdentifier("2.16.76.1.3.2")
OID_CPF = x509.ObjectIdentifier("2.16.76.1.3.1")  # o titular do e-CPF, no mesmo leiaute (DOC-ICP-04, 7.1.2.3)
AVISOS = (7, 15, 30)  # dias antes do vencimento
DE_TESTE = "Este é um certificado de teste e não vale em Produção. Envie o e-CNPJ A1 da sua empresa."
SAIU_DO_TESTE = "Este é um site de teste, e o seu CNPJ não está mais na lista do teste. Fale com quem cuida do site."
FORA_DO_TESTE = (
	"Este é um site de teste, e o CNPJ deste certificado não está na lista do teste. Nada foi guardado. "
	"Quem cuida do site precisa incluir o CNPJ antes do envio."
)
TEXTO_DO_TESTE = (
	"Este é um site de teste. A chave do seu certificado fica guardada cifrada no servidor do teste, e só abre com o "
	"cofre da Oracle (OCI Vault), em São Paulo. A senha não fica guardada. A chave serve só para emitir na homologação "
	"da SEFAZ, sem valor fiscal. Quando você emite, o que está na nota da carga (DANFE) e no frete vai para a homologação da "
	"SEFAZ: nome, CPF ou CNPJ e endereço de quem manda e de quem recebe, a carga e os valores. No fim do teste ela é apagada, e você pode apagar antes, em Remover certificado."
)
ARQUIVO_INVALIDO = "Senha errada ou arquivo que não é um certificado A1 (.pfx)."
OUTRO_CNPJ = (
	"O certificado do CNPJ {0} também está guardado. Se houver viagem aberta nele, encerre, e se houver nota esperando a "
	"SEFAZ, aguarde a resposta. Depois, envie o certificado novo "
	"outra vez, e o app apaga o antigo."
)
INSTRUCAO_CERTIFICADORA = (
	"Compre o certificado A1 (arquivo) para o CNPJ, faça a validação na certificadora e, quando receber o "
	"arquivo .pfx e a senha, volte aqui e toque em Enviar certificado."
)
ENDERECO = ("logradouro", "numero", "complemento", "bairro", "codigo_municipio", "municipio", "uf", "cep")
# Simples (CRT 1 e 2) a partir de 01/03/2027, NT CT-e 2026.005 v1.02 (rota/emissor/tributos.py).
CAMPOS_SIMPLES = ("aliquota_simples", "regime_regular_ibscbs", "aliquota_ibs_simples", "aliquota_cbs_simples")
SERIE_DO_APP = 700  # livre no CT-e (MOC, G006: 890 a 899 são da SEFAZ) e no MDF-e (F69: 920 a 969 são do CPF)
CAMPOS_EMITENTE = (
	"regime", "inscricao_estadual", "inscricao_municipal", *CAMPOS_SIMPLES,
	"serie_cte", "ultimo_numero_cte", "serie_mdfe", "ultimo_numero_mdfe",
	*ENDERECO,
)  # fmt: skip
BLOQUEIO = {
	"Vencido": "O seu certificado venceu em {0}. Renove na certificadora e envie o novo em Certificado para voltar a emitir.",
	"Revogado": "O seu certificado foi revogado pela certificadora. Envie um novo em Certificado para voltar a emitir.",
}
# O do produtor rural (#123) não emite: vale para entrar e para provar quem ele é.
BLOQUEIO_DO_ECPF = {
	"Vencido": "O seu e-CPF venceu em {0}. Renove na certificadora e envie o novo na tela Empresa.",
	"Revogado": "O seu e-CPF foi revogado pela certificadora. Envie um novo na tela Empresa.",
}
SEM_CERTIFICADO = "Envie o seu certificado A1 em Certificado para emitir."
E_CPF = (
	"Este é um certificado de CPF (e-CPF). A SEFAZ não aceita CT-e nem MDF-e de frete assinado com ele. Se você tem CNPJ, "
	"envie o e-CNPJ A1. Se só tem CPF, escolha Só tenho CPF no cadastro e emita pela Nota Fiscal Fácil, o aplicativo do governo."
)
E_CPF_DE_OUTRO = "Este e-CPF é de outra pessoa. Envie o certificado com o CPF da sua conta."
SEM_RESPONSAVEL = (
	"O certificado não traz o CPF do responsável pelo CNPJ. Peça à certificadora um e-CNPJ A1 com o seu CPF "
	"como responsável."
)
# O leiaute do CT-e e do MDF-e fixa a assinatura em RSA-SHA1 (SignatureMethod do xmldsig-core-schema_v1.01.xsd dos
# pacotes oficiais), mas a ICP-Brasil também emite A1 com chave brainpoolP256r1, Curve25519, Ed25519, Ed448 e E-521
# (DOC-ICP-01.01 v6.0, tamanho de chave do A1).
SO_RSA = (
	"Este certificado tem chave {0}, e a SEFAZ só aceita CT-e e MDF-e assinados com chave RSA (padrão RSA-SHA1 "
	"do leiaute). Peça à certificadora um A1 com chave RSA 2048."
)
# A v7 assina com E-521 (id-Ed521, 1.3.6.1.4.1.44588.2.1), que nenhuma biblioteca daqui confere.
ALGORITMO_DA_CADEIA = (
	"A cadeia deste certificado usa um algoritmo que o app ainda não consegue conferir (como o E-521 da Raiz v7 da "
	"ICP-Brasil). Peça à certificadora um A1 com chave RSA de uma cadeia RSA da ICP-Brasil."
)
# AlgorithmIdentifier da brainpoolP512r1 com os parâmetros por extenso (specifiedCurve, RFC 5639), como o ITI grava a
# Raiz v4 e a v13: a cryptography só aceita curva explícita que seja secp256r1, secp384r1 ou secp521r1.
# shortcut: só essa codificação exata (sem seed); outra AC com curva explícita diferente cai em ALGORITMO_DA_CADEIA.
BRAINPOOL_P512R1_EXPLICITA = bytes.fromhex(
	"308201af06072a8648ce3d0201308201a2020101304c06072a8648ce3d0101024100aadd9db8dbe9c48b3fd4e6ae33c9fc07cb308db3b3c9"
	"d20ed6639cca703308717d4d9b009bc66842aecda12ae6a380e62881ff2f2d82c68528aa6056583a48f330818404407830a3318b603b89e2"
	"327145ac234cc594cbdd8d3df91610a83441caea9863bc2ded5d5aa8253aa10a2ef1c98b9ac8b57f1117a72bf2c7b9e7c1ac4d77fc94ca04"
	"403df91610a83441caea9863bc2ded5d5aa8253aa10a2ef1c98b9ac8b57f1117a72bf2c7b9e7c1ac4d77fc94cadc083e67984050b75ebae5"
	"dd2809bd638016f7230481810481aee4bdd82ed9645a21322e9c4c6a9385ed9f70b5d916c1b43b62eef4d0098eff3b1f78e2d0d48d50d168"
	"7b93b97d5f7c6d5047406a5e688b352209bcb9f8227dde385d566332ecc0eabfa9cf7822fdf209f70024a57b1aa000c55b881f8111b2dcde"
	"494a5f485e5bca4bd88a2763aed1ca2b2fa8f0540678cd1e0f3ad80892024100aadd9db8dbe9c48b3fd4e6ae33c9fc07cb308db3b3c9d20e"
	"d6639cca70330870553e5c414ca92619418661197fac10471db1d381085ddaddb58796829ca90069020101"
)
OUTRO_RESPONSAVEL = (
	"Este certificado é de outro responsável pelo CNPJ e só vale na conta do CPF dele. Sócio com outro CPF "
	"entra pela Empresa, a convite do responsável."
)
MAX_PFX = 100 * 1024  # folga: um .pfx com a cadeia inteira tem poucos KB
PFX_GRANDE = "Este arquivo é grande demais para um certificado A1. Envie o arquivo .pfx ou .p12 da certificadora."


# --- leitura e conferência ---


def ler_a1(pfx_secret: str, password: str, aceita_cpf: bool = False):
	"""Abre o .pfx (em base64) e confere tudo. Devolve um dict com chave, certificado, emissor (a AC), cnpj, titular e
	tipo. `aceita_cpf`: vale também o e-CPF, do autônomo (só assina NFS-e) ou do produtor rural (#123), e aí vem `cpf` no
	lugar do cnpj. Erro em linguagem simples, sem o conteúdo."""
	# Nomes com "secret", "password" e "key": o traceback com variáveis do Frappe (developer_mode) os mascara.
	if len(pfx_secret or "") > MAX_PFX * 4 // 3 + 4:
		frappe.throw(_(PFX_GRANDE))
	try:
		pfx_secret = base64.b64decode(pfx_secret or "", validate=True)
	except ValueError:
		pfx_secret = b""
	# Em processo à parte: um .pfx com milhões de iterações prendia o servidor por minutos.
	secret = isolado.abrir("a1", pfx_secret, password or "") if pfx_secret else None
	if not secret:
		frappe.throw(_(ARQUIVO_INVALIDO))
	private_key = load_der_private_key(base64.b64decode(secret["private_key"]), None)
	certificado, *cadeia = [x509.load_der_x509_certificate(base64.b64decode(c)) for c in secret["certificados"]]
	del secret
	if not isinstance(private_key, rsa.RSAPrivateKey):
		curva = getattr(private_key, "curve", None)
		frappe.throw(_(SO_RSA).format(curva.name if curva else type(private_key).__name__.removesuffix("PrivateKey")))
	agora = datetime.datetime.now(datetime.UTC)
	if certificado.not_valid_after_utc < agora:
		frappe.throw(
			_("Certificado vencido em {0}. Renove na certificadora e envie o novo.").format(
				formatos.data(dia_de_brasilia(certificado.not_valid_after_utc))
			)
		)
	if certificado.not_valid_before_utc > agora:
		frappe.throw(
			_("O certificado só vale a partir de {0}.").format(formatos.data(dia_de_brasilia(certificado.not_valid_before_utc)))
		)
	if _e_ac(certificado) or not _assina_como_cliente(certificado):
		frappe.throw(_("Este certificado não serve para falar com a SEFAZ. Envie o e-CNPJ A1 da sua empresa."))
	emissor, raiz = _emissor_icp_brasil(certificado, cadeia or [])
	tipo = _tipo(certificado)
	cnpj = cnpj_de(certificado)
	cpf = None if cnpj else _cpf_no(certificado, OID_CPF)
	if cpf and not aceita_cpf:
		frappe.throw(_(E_CPF))
	if not (cnpj or cpf):
		frappe.throw(_("O certificado não é um e-CNPJ: falta o CNPJ do titular."))
	de_verdade = not _ficticia(raiz)
	if de_verdade and adaptadores.ambiente() != "Produção" and cnpj not in _cnpjs_do_teste():
		frappe.throw(_(FORA_DO_TESTE))
	if not de_verdade and adaptadores.ambiente() == "Produção":
		frappe.throw(_(DE_TESTE))
	if adaptadores.adaptador("revogacao", ambiente_com(de_verdade)).revogado(certificado, emissor):
		frappe.throw(
			_("Este certificado foi revogado pela certificadora e não vale mais. Peça um novo a ela.")
		)
	nome = certificado.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
	titular = nome[0].value.rsplit(":", 1)[0] if nome else ""
	return frappe._dict(
		chave=private_key, certificado=certificado, emissor=emissor, cnpj=cnpj, cpf=cpf, titular=titular, tipo=tipo,
		de_verdade=de_verdade,
	)  # fmt: skip


def dia_de_brasilia(quando):
	"""A data de um instante em UTC, que é como o certificado traz a validade."""
	return quando.astimezone(ZoneInfo("America/Sao_Paulo")).date()


def ambiente_com(de_verdade):
	"""No site em Simulado, o certificado de verdade fala com a Homologação, e o fictício com o simulador."""
	return "Homologação" if adaptadores.simulado() and de_verdade else adaptadores.ambiente()


def ambiente_do(emitente):
	"""O ambiente em que nasce o documento deste Emitente agora. O que já nasceu usa o gravado nele."""
	nome = emitente and frappe.db.get_value("Emitente", emitente, "certificado")
	return ambiente_com(nome and frappe.db.get_value("Certificado", nome, "de_verdade"))


def marca_da_conta():
	"""A marca que toda tela mostra: a do Emitente de quem entrou (o próprio ou o da Empresa); sem ele, a do site."""
	pessoa = adaptadores.simulado() and logada()
	nome = pessoa and frappe.db.get_value("Emitente", {"pessoa": pessoa, "cnpj": ["is", "set"]}, order_by="modified desc")
	if pessoa and not nome:
		empresa = frappe.db.get_value("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo"}, "empresa")
		nome = empresa and frappe.db.get_value("Empresa", empresa, "emitente")
	return adaptadores.marca(ambiente_do(nome))


def so_no_teste(ambiente):
	"""A Homologação do certificado de verdade num site em Simulado: só CT-e e MDF-e saem de verdade."""
	return ambiente == "Homologação" and adaptadores.simulado()


def envelope(a1):
	"""Chave e certificado em PEM, cifrados em envelope pelo adaptador do ambiente."""
	return cifra.cifrar(
		a1.chave.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
		+ a1.certificado.public_bytes(Encoding.PEM)
	)


def abrir(envelope_):
	"""(chave, certificado) de um envelope, em memória."""
	secret = cifra.decifrar(envelope_)
	return load_pem_private_key(secret, None), x509.load_pem_x509_certificate(secret)


def _emissor_icp_brasil(certificado, cadeia):
	"""(a AC que emitiu o certificado, a raiz), se a cadeia chega a uma raiz ICP-Brasil da Configuração."""
	texto = frappe.db.get_single_value(adaptadores.CONFIG, "raizes_icp_brasil") or ""
	raizes = x509.load_pem_x509_certificates(texto.encode()) if "BEGIN CERTIFICATE" in texto else []
	acs = [c for c in cadeia if _e_ac(c)]
	atual, emissor = certificado, None
	for _nivel in range(6):
		if raiz := _quem_assinou(atual, raizes):
			_exigir_cofre(raiz)
			return emissor or raiz, raiz
		atual = _quem_assinou(atual, acs)
		if not atual:
			break
		emissor = emissor or atual
	frappe.throw(_("Este certificado não é da ICP-Brasil e não vale para documento fiscal. Confira se escolheu o arquivo certo ou fale com a certificadora."))


def _exigir_cofre(raiz):
	"""Sem o OCI Vault, a chave ficaria só com a chave do site: aí só entra certificado de raiz que se diz fictícia."""
	if not cifra.no_cofre() and not _ficticia(raiz):
		frappe.throw(
			_(
				"Este é um certificado de verdade, e este site ainda não tem o cofre que protege a chave dele. Nada foi "
				"guardado. Quem cuida do site precisa preencher o OCI Vault na Configuração do Emissor antes do envio."
			)
		)


def _ficticia(raiz):
	return "FICTICIA" in raiz.subject.rfc4514_string()


def _cnpjs_do_teste():
	"""Fora de Produção, os CNPJs cujo certificado de verdade pode entrar (Configuração do Emissor)."""
	linhas = (frappe.db.get_single_value(adaptadores.CONFIG, "cnpjs_de_verdade") or "").splitlines()
	return {cnpj for linha in linhas if (cnpj := re.sub(r"[^0-9A-Z]", "", linha.upper()))}


def texto_do_teste():
	"""O que quem envia certificado de verdade para um site de teste aceita antes; None quando não é o caso."""
	return _(TEXTO_DO_TESTE) if adaptadores.ambiente() != "Produção" and _cnpjs_do_teste() else None


def _quem_assinou(certificado, candidatos):
	sem_conferir = False
	for candidato in candidatos:
		if candidato.subject != certificado.issuer:
			continue
		try:
			_conferir_assinatura(certificado, candidato)
			return candidato
		except ValueError, TypeError, InvalidSignature:
			continue
		except UnsupportedAlgorithm:
			sem_conferir = True
	if sem_conferir:  # o emissor está na cadeia, mas a assinatura dele não dá para conferir: não vale como ICP-Brasil
		frappe.throw(_(ALGORITMO_DA_CADEIA))
	return None


def _conferir_assinatura(certificado, emissor):
	"""InvalidSignature se `emissor` não assinou `certificado`; UnsupportedAlgorithm se não dá para conferir."""
	try:
		certificado.verify_directly_issued_by(emissor)
	except UnsupportedAlgorithm:
		chave_publica(emissor).verify(
			certificado.signature, certificado.tbs_certificate_bytes, ec.ECDSA(certificado.signature_hash_algorithm)
		)


def chave_publica(certificado):
	"""A chave pública do certificado, também quando ela vem na brainpoolP512r1 por extenso (Raiz v4 e v13)."""
	try:
		return certificado.public_key()
	except UnsupportedAlgorithm:
		tbs = certificado.tbs_certificate_bytes
		i = tbs.find(BRAINPOOL_P512R1_EXPLICITA)
		ponto = tbs[i + len(BRAINPOOL_P512R1_EXPLICITA) :][:133]
		# SubjectPublicKeyInfo inteiro: SEQUENCE de 568 bytes, o AlgorithmIdentifier e o BIT STRING com 04||X||Y.
		if i < 4 or tbs[i - 4 : i] != b"\x30\x82\x02\x38" or ponto[:5] != b"\x03\x81\x82\x00\x04":
			raise
		return ec.EllipticCurvePublicKey.from_encoded_point(ec.BrainpoolP512R1(), ponto[4:])  # confere se está na curva


def _e_ac(certificado):
	try:
		return certificado.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
	except x509.ExtensionNotFound:
		return False


def _assina_como_cliente(certificado):
	"""A SEFAZ recusa o certificado sem "Autenticação Cliente" (MOC do CT-e, regras A01 e D01)."""
	try:
		usos = certificado.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
	except x509.ExtensionNotFound:
		return True  # sem a lista de usos, o certificado serve para qualquer um
	return ExtendedKeyUsageOID.CLIENT_AUTH in usos


def _tipo(certificado):
	"""O Tipo de Certificado aceito cuja política (arco do OID) o certificado traz."""
	try:
		politicas = certificado.extensions.get_extension_for_class(x509.CertificatePolicies).value
		oids = [p.policy_identifier.dotted_string for p in politicas]
	except x509.ExtensionNotFound:
		oids = []
	aceitos = frappe.get_all("Tipo de Certificado", {"aceito": 1}, ["name", "politica_oid", "usar_ate"])
	for tipo in aceitos:
		if any(oid.startswith(tipo.politica_oid.rstrip(".") + ".") for oid in oids):
			if tipo.usar_ate and getdate(tipo.usar_ate) < getdate():
				frappe.throw(
					_(
						"O certificado {0} só foi aceito até {1}. Envie um certificado do tipo que o substituiu."
					).format(tipo.name, formatos.data(tipo.usar_ate))
				)
			return tipo.name
	frappe.throw(
		_(
			"Este certificado não é A1. O app aceita: {0}. Quem tem A3, em cartão ou token, precisa de um A1."
		).format(", ".join(t.name for t in aceitos))
	)


def cnpj_de(certificado):
	"""O CNPJ do titular (otherName 2.16.76.1.3.3), ou None no e-CPF e em certificado de fora da ICP-Brasil."""
	try:
		nomes = certificado.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
	except x509.ExtensionNotFound:
		return None
	for outro in nomes.get_values_for_type(x509.OtherName):
		if outro.type_id == OID_CNPJ:
			# DER curto: tag, tamanho e o CNPJ (OCTET STRING ou texto, conforme a AC).
			cnpj = so_documento(outro.value[2:].decode("ascii", "replace"))
			if cnpj_valido(cnpj):
				return cnpj
	return None


def cpf_responsavel(certificado):
	"""O CPF do responsável (otherName 2.16.76.1.3.4), ou None se faltar, vier zerado ou for inválido."""
	return _cpf_no(certificado, OID_RESPONSAVEL)


def nome_do_responsavel(certificado):
	"""O nome do responsável pelo certificado do CNPJ (otherName 2.16.76.1.3.2, DOC-ICP-04), ou None."""
	try:
		nomes = certificado.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
	except x509.ExtensionNotFound:
		return None
	for outro in nomes.get_values_for_type(x509.OtherName):
		if outro.type_id == OID_NOME_DO_RESPONSAVEL and outro.value[1:2] < b"\x80":  # DER curto, como no CPF
			nome = " ".join("".join(c for c in outro.value[2:].decode("utf-8", "ignore") if c.isprintable()).split())
			return nome[:140] or None
	return None


def _cpf_no(certificado, oid):
	try:
		nomes = certificado.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
	except x509.ExtensionNotFound:
		return None
	for outro in nomes.get_values_for_type(x509.OtherName):
		if outro.type_id == oid:
			# DER curto (até 55 caracteres): tag (OCTET STRING ou PrintableString), tamanho e o texto.
			cpf = outro.value[2:].decode("ascii", "replace")[8:19]
			if cpf_valido(cpf):
				return cpf
	return None


def conferir_responsavel(certificado, cpf):
	"""Recusa o A1 cujo responsável (no e-CPF, o titular) não é o `cpf`: ele não ativa, não verifica nem retoma essa
	conta."""
	if not cnpj_de(certificado):
		if _cpf_no(certificado, OID_CPF) != cpf:
			frappe.throw(_(E_CPF_DE_OUTRO))
		return
	responsavel = cpf_responsavel(certificado)
	if not responsavel:
		frappe.throw(_(SEM_RESPONSAVEL))
	if responsavel != cpf:
		frappe.throw(_(OUTRO_RESPONSAVEL))


# --- API do titular ---


@frappe.whitelist(methods=["POST"])
def enviar(
	pfx_secret: str, password: str, chave_aparelho: str | None = None, pin_secret: str | None = None, arquivo: str | None = None,
	aceite_do_teste: bool = False, aceite_do_termo: bool = False, empresa_nova: bool = False,
):  # fmt: skip
	"""Envio ou renovação do A1 pelo titular logado. O CNPJ e a razão social vêm do certificado; no e-CPF do produtor
	rural (#123), o CPF e o nome, e a Empresa dele nasce aqui. Quem já é produtor renova com a chave desligada.

	`chave_aparelho`: chave pública do aparelho que envia, que passa a ser o que emite (#63); `pin_secret`,
	o PIN de 6 números que cria ou troca (opcional); `arquivo`, o nome do arquivo escolhido, só para a tela.
	`empresa_nova`: quem já tem outro papel cadastra a Empresa deste CNPJ e entra nela (#122).
	"""
	for campo in ("pfx_secret", "password", "pin_secret", "arquivo"):
		frappe.local.form_dict.pop(campo, None)
	arquivo = nome_do_arquivo(arquivo)
	pessoa = exigir_logada("cpf")
	termo = texto_legal.aceite_do_a1(aceite_do_termo)
	do_autonomo = _aceita_ecpf(pessoa)
	a1 = ler_a1(pfx_secret, password, aceita_cpf=do_autonomo or produtor.ligado() or bool(produtor.empresa_do_cpf(pessoa.cpf)))
	del pfx_secret, password
	no_teste = a1.de_verdade and texto_do_teste()
	if no_teste and not sbool(aceite_do_teste):
		frappe.throw(_("Antes de enviar um certificado de verdade, leia e aceite o texto do teste."))
	conferir_responsavel(a1.certificado, pessoa.cpf)
	from rota.nucleo import empresa  # ela importa este módulo

	if chave_aparelho:
		aparelho.conferir_chave(chave_aparelho)  # antes de mexer no Emitente e avisar alguém
		aparelho.conferir_pin(pin_secret, pessoa.cpf)
	if a1.cnpj or do_autonomo:
		emitente = emitente_para(a1.cnpj, pessoa, sbool(empresa_nova)) if a1.cnpj else do_cpf(pessoa, criar=True)
		emitente.save(ignore_permissions=True)
	else:
		emitente = empresa.do_produtor(pessoa, a1.titular)
	novo = frappe.get_doc(
		{
			"doctype": "Certificado",
			"emitente": emitente.name,
			"cnpj": a1.cnpj,
			"cpf_titular": None if a1.cnpj else pessoa.cpf,
			"titular": a1.titular,
			"tipo": a1.tipo,
			"de_verdade": a1.de_verdade,
			"validade": dia_de_brasilia(a1.certificado.not_valid_after_utc),
			"emissor": a1.emissor.subject.rfc4514_string(),
			"numero_serie": format(a1.certificado.serial_number, "x"),
			"revogacao_conferida_em": now_datetime(),
			"arquivo": arquivo,
			"certificado_pem": a1.certificado.public_bytes(Encoding.PEM).decode(),
			"emissor_pem": a1.emissor.public_bytes(Encoding.PEM).decode(),
		}
	).insert(ignore_permissions=True)
	# O envelope fica no __Auth do Frappe: nenhuma API de documento devolve esse valor.
	set_encrypted_password("Certificado", novo.name, envelope(a1), "envelope")
	del a1
	anterior = ativar(novo, emitente, pessoa, chave_aparelho, pin_secret, outro_papel=sbool(empresa_nova))
	auditoria.registrar(
		"Certificado renovado" if anterior else "Certificado enviado",
		mudanca={"cnpj": novo.cnpj, "tipo": novo.tipo, "validade": novo.validade, "anterior": anterior,
			**({"aceite_do_teste": no_teste} if no_teste else {}), **termo},
		documento=novo,
		cpf=novo.cpf_titular,
	)  # fmt: skip
	if novo.cnpj and papel_ativo.ligado() and sbool(empresa_nova):
		empresa.cadastrar(emitente.reload(), pessoa, cnpj=emitente.cnpj)
	return meu_certificado()


def _aceita_ecpf(pessoa):
	"""O e-CPF só entra para quem escolheu Só tenho CPF e com a chave da NFS-e ligada no Desk: ele nunca assina CT-e nem MDF-e."""
	return bool(cint(frappe.db.get_single_value(adaptadores.CONFIG, "nfse_ecpf_ativa"))) and (
		frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa.name}, "caminho") == adaptadores.CNTA
	)


def nome_do_arquivo(arquivo):
	"""Só o nome, sem caminho nem caractere de controle, até 80 letras. Há quem escreva a senha no nome do .pfx: o
	texto a partir de "senha" não fica guardado."""
	nome = "".join(c for c in re.split(r"[\\/]", arquivo or "")[-1] if c.isprintable() and c not in "<>").strip()
	raiz, ponto, extensao = nome.rpartition(".")
	if not ponto or len(extensao) > 5:
		raiz, extensao = nome, ""
	raiz = re.split(r"senha|password|passwd|pwd", raiz, flags=re.IGNORECASE)[0].rstrip(" -_([.")[:80]
	return (f"{raiz}.{extensao}" if raiz and extensao else raiz) or None


def ativar(novo, emitente, pessoa, chave_aparelho=None, pin_secret=None, outro_papel=False):
	"""Fim comum do envio pelo app e da confirmação do que o parceiro enviou: `novo` passa a valer para o
	Emitente, o anterior perde a chave e o aparelho que enviou ou confirmou passa a ser o que emite (#63).
	`outro_papel`: o da Empresa que a pessoa está cadastrando; com vários papéis (#122), o do caminhoneiro continua.
	Devolve o certificado anterior substituído, ou None.
	"""
	anterior = emitente.certificado
	if anterior and frappe.db.get_value("Certificado", anterior, "situacao") == "Removido":
		anterior = None  # a chave já foi apagada: é um envio novo
	if anterior:
		apagar_chave(anterior, "Substituído")
	if novo.cnpj and not (outro_papel and papel_ativo.ligado()):
		_apagar_de_outros_cnpjs(pessoa.name, emitente.name)
		_passar_ao_cnpj(pessoa)
	emitente.db_set({"razao_social": novo.titular, "certificado": novo.name})
	frappe.db.set_value("Pessoa", pessoa.name, "situacao", "Verificada")
	if chave_aparelho:
		aparelho.registrar(pessoa.name, chave_aparelho, pin_secret=pin_secret)
	plano.comecar_teste(emitente)
	_emitente_mudou(emitente.name)
	return anterior


def _passar_ao_cnpj(pessoa):
	"""Quem só tinha CPF e mandou o A1 do CNPJ escolheu emitir com ele: sem isto, a tela seguia no Emitente do CPF, que não guarda
	regime nem inscrição. Com a CNTA aberta, quem troca é o cadastro: o vínculo dele pode estar em uso."""
	nome = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa.name, "caminho": adaptadores.CNTA})
	if nome and not frappe.db.get_single_value(adaptadores.CONFIG, "paa_ativo"):
		frappe.get_doc("Caminhoneiro", nome).db_set("caminho", adaptadores.CERTIFICADO_PROPRIO)


def _com_chave(pessoa, **filtros):
	"""Os Emitentes da pessoa com a chave de um certificado ainda guardada, e o nome dele."""
	emitentes = frappe.get_all("Emitente", {"pessoa": pessoa, "certificado": ["is", "set"], **filtros}, ["name", "cnpj", "cpf", "certificado"])
	sem_chave = ("Removido", "Substituído")
	return [e for e in emitentes if frappe.db.get_value("Certificado", e.certificado, "situacao") not in sem_chave]


def _outros_cnpjs(pessoa, emitente):
	"""Os outros CNPJs da conta com chave guardada. O da Empresa fica de fora: é dela, e a equipe emite com ele.
	Com vários papéis (#122), o do caminhoneiro também não é um CNPJ antigo da Empresa."""
	if papel_ativo.ligado() and frappe.db.exists("Empresa", {"emitente": emitente}):
		return []
	return [e for e in _com_chave(pessoa, cnpj=["is", "set"], name=["!=", emitente]) if not frappe.db.exists("Empresa", {"emitente": e.name})]


def _apagar_de_outros_cnpjs(pessoa, emitente):
	"""Quem troca de CNPJ não deixa a chave antiga guardada. Com MDF-e aberto ou Nota à espera da SEFAZ ela fica: encerrar
	e consultar também usam o certificado."""
	for outro in _outros_cnpjs(pessoa, emitente):
		if mdfe_abertos(outro.name) or espera_resposta(outro.name):
			continue
		apagar_chave(outro.certificado, "Substituído")
		auditoria.registrar("Certificado removido", mudanca={"outro_cnpj": 1}, documento=frappe.get_doc("Certificado", outro.certificado))


def _emitente_mudou(emitente):
	for funcao in frappe.get_hooks("rota_emitente_mudou"):  # o Emissor testa a liberação do CNPJ (#83)
		frappe.get_attr(funcao)(emitente)


@frappe.whitelist(methods=["GET"])
def meu_certificado():
	from rota.nucleo import empresa  # a Empresa importa este módulo

	emitente = _emitente_da_conta()
	config = frappe.get_doc(adaptadores.CONFIG)
	certificadora = None
	if config.link_certificadora_ativo and config.link_certificadora_url:
		certificadora = {
			"url": config.link_certificadora_url,
			"instrucao": config.link_certificadora_instrucao or _(INSTRUCAO_CERTIFICADORA),
		}
	resposta = {"emitente": None, "certificado": None, "aviso": None, "certificadora": certificadora, "teste": texto_do_teste(), "marca": marca_da_conta()}
	if not emitente:
		return resposta
	resposta["emitente"] = {c: emitente.get(c) for c in ("cnpj", "razao_social", *CAMPOS_EMITENTE)}
	resposta["inscricoes"] = (emitente.inscricoes_achadas or "").split(",") if emitente.inscricoes_achadas else []
	resposta["decidindo"] = empresa.decidindo(emitente)
	resposta["buscando"] = bool(emitente.cnpj and emitente.certificado and not emitente.liberacao_testada_em)
	resposta["rntrc"] = tabela_do_rntrc.do_cnpj(emitente.cnpj) if emitente.cnpj else None  # da tabela da ANTT, para não digitar
	if emitente.cnpj and (outros := _outros_cnpjs(emitente.pessoa, emitente.name)):
		resposta["aviso"] = _(OUTRO_CNPJ).format(", ".join(formatos.documento(o.cnpj) for o in outros))
	if emitente.certificado:
		c = frappe.db.get_value(
			"Certificado", emitente.certificado, ["situacao", "tipo", "validade", "emissor", "arquivo", "creation as enviado_em", "certificado_pem"], as_dict=True
		)
		if pem := c.pop("certificado_pem", None):
			resposta["responsavel"] = nome_do_responsavel(x509.load_pem_x509_certificate(pem.encode()))
		faltam = (getdate(c.validade) - getdate()).days
		resposta["certificado"] = {
			**c,
			"dias_para_vencer": faltam,
			"renovar": c.situacao != "Ativo" or faltam <= 30,
		}
	return resposta


def responsavel(nome):
	"""O nome da pessoa no Certificado `nome`."""
	pem = frappe.db.get_value("Certificado", nome, "certificado_pem")
	return pem and nome_do_responsavel(x509.load_pem_x509_certificate(pem.encode()))


@frappe.whitelist(methods=["GET"])
def conferir_inscricao(uf: str | None = None, ie: str | None = None):
	"""A mesma regra do Conferir da Nota, já no cadastro. Só avisa: há inscrição antiga com regra própria."""
	exigir_logada()
	aviso = None
	if inscricao.confere(uf, ie) is False:
		aviso = _("Confira o número: {0} não fecha com a regra do estado ({1}). Com o número errado, a SEFAZ recusa o CT-e.").format(ie, uf)
	return {"aviso": aviso}


@frappe.whitelist(methods=["POST"])
def salvar_emitente(da_empresa: bool = False, **campos):
	"""Regime, inscrição estadual, numeração usada em outro sistema e endereço, informados pelo titular ou, com `da_empresa`,
	por qualquer Gestor dela (tela Empresa), e não só por quem enviou o A1.

	O autônomo (PAA) só informa o endereço e se optou pelo IBS e pela CBS: CRT 4 sem IE e a série vêm do vínculo.
	"""
	pessoa = exigir_logada("cpf")
	if sbool(da_empresa):
		nome = emitente_da_empresa(pessoa.name, papel="Gestor")
		if not nome:
			frappe.throw(_("Só o Gestor da Empresa faz isso."), frappe.PermissionError)
		emitente = frappe.get_doc("Emitente", nome)
	else:
		emitente = _emitente_da_conta(criar=True)
	permitidos = CAMPOS_EMITENTE if emitente and emitente.cnpj else ("regime_regular_ibscbs", "inscricao_municipal", *ENDERECO)
	if not emitente:
		frappe.throw(_("Envie primeiro o seu certificado A1."))
	mudou = {c: campos[c] for c in permitidos if c in campos and campos[c] != emitente.get(c)}
	emitente.update(mudou)
	emitente.save(ignore_permissions=True)
	auditoria.registrar("Dados do emitente salvos", mudanca=mudou, documento=emitente)
	if "uf" in mudou:
		_emitente_mudou(emitente.name)
	return meu_certificado()


@frappe.whitelist(methods=["POST"])
def remover(confirmar: bool = False):
	"""Apaga na hora todas as chaves da conta. Com MDF-e aberto, ou mais de um certificado, pede confirmação antes."""
	guardados = _com_chave(exigir_logada("cpf").name)
	if not guardados:
		frappe.throw(_("Não há certificado para remover."))
	abertos = {e.name: mdfe_abertos(e.name) for e in guardados}
	perguntas = []
	if len(guardados) > 1:
		perguntas.append(_("Saem os certificados de {0}.").format(", ".join(formatos.documento(e.cnpj or e.cpf) for e in guardados)))
	if total := sum(abertos.values()):
		perguntas.append(_("Você tem {0} MDF-e aberto. Para encerrar um MDF-e o app precisa do certificado.").format(total))
	if any(espera_resposta(e.name) for e in guardados):
		perguntas.append(_("Uma nota sua ainda espera a resposta da SEFAZ. Sem o certificado, o app não consegue consultar."))
	if perguntas and not sbool(confirmar):
		return {"confirmar": " ".join([*perguntas, _("Remover mesmo assim?")])}
	for e in guardados:
		apagar_chave(e.certificado, "Removido")
		auditoria.registrar(
			"Certificado removido", mudanca={"mdfe_abertos": abertos[e.name]}, documento=frappe.get_doc("Certificado", e.certificado),
		)  # fmt: skip
	return meu_certificado()


def mdfe_abertos(emitente):
	"""Quantos MDF-e abertos dependem do certificado. O Emissor responde pelo hook `rota_mdfe_abertos`."""
	return sum(cint(frappe.get_attr(f)(emitente)) for f in frappe.get_hooks("rota_mdfe_abertos"))


def espera_resposta(emitente):
	"""Há Nota do emitente à espera do autorizador? A consulta usa o certificado. O Emissor responde pelo hook `rota_espera_resposta`."""
	return any(frappe.get_attr(f)(emitente) for f in frappe.get_hooks("rota_espera_resposta"))


# --- quem assina ---


def carregar(emitente, uso):
	"""(chave privada, certificado) do Emitente, em memória, para assinar `uso` (ex.: "CT-e 3526...").

	Só no worker de emissão. Não devolva, não logue e não passe adiante o que sai daqui. Vencido,
	revogado, removido ou ausente: ValidationError com a mensagem para o titular.
	"""
	nome = frappe.db.get_value("Emitente", emitente, "certificado")
	certificado = nome and frappe.get_doc("Certificado", nome)
	if certificado and certificado.situacao == "Ativo" and _venceu(certificado):
		_mudar(certificado, "Vencido")
	conferir(emitente)
	chave_e_certificado = abrir(get_decrypted_password("Certificado", nome, "envelope"))
	auditoria.registrar("Certificado usado", mudanca={"uso": uso}, documento=certificado)
	return chave_e_certificado


def conferir(emitente):
	"""O bloqueio do `carregar` sem abrir a chave nem gravar nada: a emissão explica antes de ir para a fila.
	Vencido, revogado, removido ou ausente: ValidationError com a mensagem para o titular."""
	nome = frappe.db.get_value("Emitente", emitente, "certificado")
	c = nome and frappe.db.get_value("Certificado", nome, ["situacao", "validade", "de_verdade", "cnpj"], as_dict=True)
	if not c:
		frappe.throw(_(SEM_CERTIFICADO))
	situacao = "Vencido" if c.situacao == "Ativo" and _venceu(c) else c.situacao
	if situacao in BLOQUEIO:
		frappe.throw(_(BLOQUEIO[situacao]).format(formatos.data(c.validade)))
	if situacao != "Ativo":
		frappe.throw(_(SEM_CERTIFICADO))
	producao = adaptadores.ambiente() == "Produção"
	if producao and not c.de_verdade:
		frappe.throw(_(DE_TESTE))
	if c.de_verdade and not producao and c.cnpj not in _cnpjs_do_teste():
		frappe.throw(_(SAIU_DO_TESTE))


def _venceu(certificado):
	return getdate(certificado.validade) < getdate()


# --- conferência diária ---


def conferir_certificados():
	"""Diário: avisos 30, 15 e 7 dias antes do vencimento, vencimento e revogação de cada certificado ativo."""
	ativos = frappe.get_all("Certificado", {"situacao": "Ativo"}, pluck="name")
	jobs.um_a_um("Conferência diária do certificado", ativos, lambda nome: _conferir(frappe.get_doc("Certificado", nome)))


def _conferir(certificado):
	faltam = (getdate(certificado.validade) - getdate()).days
	if faltam < 0:
		return _mudar(certificado, "Vencido")
	limite = next((d for d in AVISOS if faltam <= d), None)
	if limite and not (certificado.aviso_vencimento and certificado.aviso_vencimento <= limite):
		dados = formatos.documento(certificado.cnpj), formatos.data(certificado.validade), get_url(_tela(certificado))
		if certificado.cnpj:
			texto = _("O certificado do CNPJ {0} vence em {1}. Sem ele a emissão para. Renove na certificadora e envie o novo no app: {2}")
			fora = _("O seu certificado vence em {1}. Sem ele a emissão para. Renove na certificadora e envie o novo no app: {2}")
		else:
			texto = fora = _("O seu e-CPF vence em {1}. Renove na certificadora e envie o novo no app: {2}")
		_avisar(
			certificado, limite, _("Seu certificado A1 vence em {0} dias").format(faltam), texto.format(*dados), fora.format(*dados),
			modelos_de_email.A1_VENCENDO, {"dias": faltam, "validade": formatos.data(certificado.validade)},
		)  # fmt: skip
		certificado.db_set("aviso_vencimento", limite)
		auditoria.registrar(
			"Aviso de vencimento do certificado", mudanca={"dias": faltam}, documento=certificado
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # solta a trava da auditoria antes de ir à rede
	emissor = x509.load_pem_x509_certificate(certificado.emissor_pem.encode())
	if adaptadores.adaptador("revogacao", ambiente_com(certificado.de_verdade)).revogado(
		x509.load_pem_x509_certificate(certificado.certificado_pem.encode()), emissor
	):
		return _mudar(certificado, "Revogado")
	certificado.db_set("revogacao_conferida_em", now_datetime())


def _mudar(certificado, situacao):
	"""Vencido ou revogado: bloqueia a emissão e avisa o titular."""
	certificado.db_set("situacao", situacao)
	_avisar(
		certificado, situacao,
		_("Seu certificado A1 venceu") if situacao == "Vencido" else _("Seu certificado A1 foi revogado"),
		_((BLOQUEIO if certificado.cnpj else BLOQUEIO_DO_ECPF)[situacao]).format(formatos.data(certificado.validade)) + " " + get_url(_tela(certificado)),
		None,
		modelos_de_email.A1_VENCIDO if situacao == "Vencido" else modelos_de_email.A1_REVOGADO,
		{"validade": formatos.data(certificado.validade)},
	)
	auditoria.registrar(f"Certificado {situacao.lower()}", documento=certificado)


def _tela(certificado):
	return "/emissor/documentos" if certificado.cnpj else "/emissor/empresa"


def _avisar(certificado, ocasiao, assunto, texto, fora, modelo, dados):
	"""O CNPJ do TAC é dado dele: o aviso que passa por fora do app não leva (#121). O e-CPF não emite: o modelo do e-mail,
	que fala de emitir, é só do A1 de CNPJ."""
	avisos.avisar(
		[papel_ativo.do_emitente(certificado.emitente)], "vencimento", f"certificado:{certificado.name}:{ocasiao}", assunto, texto, fora,
		modelo=modelo if certificado.cnpj else None, dados=dados,
	)


def apagar_chave(nome, situacao):
	remove_encrypted_password("Certificado", nome, "envelope")
	frappe.db.set_value("Certificado", nome, {"situacao": situacao, "removido_em": now_datetime()})


def _com_envelope():
	auth = frappe.qb.Table("__Auth")
	busca = frappe.qb.from_(auth).select(auth.name).where((auth.doctype == "Certificado") & (auth.fieldname == "envelope"))
	return [linha[0] for linha in busca.run()]


def apagar_todos_do_teste():
	"""O fim do teste: apaga a chave de todo certificado deste site e a lista de CNPJs. Só fora de Produção.

	bench --site SITE execute rota.nucleo.certificado.apagar_todos_do_teste
	Os backups do site ainda trazem os envelopes, que só a chave mestra do OCI Vault abre: apague os backups e agende a
	exclusão dela na OCI.
	"""
	frappe.only_for("System Manager")
	if adaptadores.ambiente() == "Produção":
		frappe.throw(_("Isto apaga os certificados de todos e não roda em Produção."))
	apagados = _com_envelope()
	for nome in apagados:
		apagar_chave(nome, "Removido")
		auditoria.registrar("Certificado removido", mudanca={"fim_do_teste": 1}, documento=frappe.get_doc("Certificado", nome))
	config = frappe.get_doc(adaptadores.CONFIG)
	for qual in ("plataforma", "cnta", "operadora"):
		remove_encrypted_password(config.doctype, config.name, f"{qual}_a1_envelope")
		config.update({f"{qual}_a1_{campo}": None for campo in ("titular", "cnpj", "validade")})
	config.update({"ambiente": "Simulado", "cnpjs_de_verdade": None})
	config.save(ignore_permissions=True)
	return {"apagados": len(apagados), "restantes": len(_com_envelope())}


# --- quem é o titular ---


def meu_emitente():
	# O Emitente do autônomo (sem CNPJ, pelo vínculo PAA) não é o do certificado (#62).
	pessoa = exigir_logada("cpf")
	do_produtor = frappe.db.get_value("Empresa", {"cpf": pessoa.cpf}, "emitente")
	nome = do_produtor or next(iter(papel_ativo.emitentes(pessoa.name, cnpj=["is", "set"])), None)
	return frappe.get_doc("Emitente", nome) if nome else None


def emitentes_da_pessoa(pessoa):
	return papel_ativo.emitentes_do_caminhoneiro(pessoa)


def emitente_do(caminhoneiro, criar=False):
	"""O nome do Emitente com que ele emite: quem já foi autônomo e enviou o A1 tem os dois, e vale o caminho do cadastro.
	`criar`: quem só tem CPF ganha o Emitente na primeira Nota, sem esperar a CNTA. O CNPJ da Empresa que ele abriu é dela."""
	if caminhoneiro.caminho == adaptadores.CNTA:
		emitente = do_cpf(frappe.get_doc("Pessoa", caminhoneiro.pessoa), criar=criar)
		return emitente and emitente.name
	return papel_ativo.emitente_do_caminhoneiro(caminhoneiro.pessoa, cnpj=["is", "set"])


def _emitente_da_conta(criar=False):
	"""O Emitente que a tela mostra: o do caminho escolhido no cadastro e, sem ele, o outro. `criar`: o de quem só tem CPF."""
	pessoa = exigir_logada("cpf")
	if papel_ativo.fora_de(papel_ativo.CAMINHONEIRO):
		return meu_emitente()
	if frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa.name}, "caminho") == adaptadores.CNTA:
		return do_cpf(pessoa, criar=criar) or meu_emitente()
	return meu_emitente() or do_cpf(pessoa)


def emitente_para(cnpj, pessoa, empresa_nova=False):
	"""O Emitente do CNPJ para esta conta. Um CNPJ não fica ativo em duas contas."""
	produtor.recusar(pessoa.cpf)
	_conferir_o_papel(cnpj, pessoa, empresa_nova)
	nome = frappe.db.get_value("Emitente", {"cnpj": cnpj})
	if not nome:
		# A série só do app: quem já emitiu em outro programa usou, em geral, a 1, e número repetido na mesma série a SEFAZ recusa
		# (539). Assim ninguém precisa dizer o último número.
		return frappe.new_doc("Emitente").update({"cnpj": cnpj, "pessoa": pessoa.name, "serie_cte": SERIE_DO_APP, "serie_mdfe": SERIE_DO_APP})
	emitente = frappe.get_doc("Emitente", nome)
	if emitente.pessoa != pessoa.name:
		ativo = (
			emitente.certificado
			and frappe.db.get_value("Certificado", emitente.certificado, "situacao") == "Ativo"
		)
		da_empresa = _gestor_da_empresa(emitente, pessoa)  # Ativo, ou Removido: prova de novo que responde pelo CNPJ
		if ativo and not da_empresa:
			frappe.throw(
				_(
					"Este CNPJ já tem certificado ativo em outra conta. Se o CNPJ é seu, abra um chamado no app."
				)
			)
		# Quem prova com um certificado válido que responde pelo CNPJ fica com ele, e a conta anterior sabe. Dentro da mesma
		# Empresa ninguém deixa de emitir, então o aviso não vale.
		email = frappe.db.get_value("Pessoa", emitente.pessoa, "email")  # a conta excluída não tem mais
		if email and da_empresa != "Ativo":
			correio.enviar(
				email,
				modelos_de_email.CNPJ_EM_OUTRA_CONTA,
				{"cnpj": formatos.documento(cnpj), "quando": correio.agora()},
			)
		auditoria.registrar(
			"Emitente mudou de conta",
			mudanca={"de": emitente.pessoa, "para": pessoa.name},
			documento=emitente,
		)
		emitente.pessoa = pessoa.name
	return emitente


def _conferir_o_papel(cnpj, pessoa, empresa_nova):
	"""O certificado é do papel ativo (#122): na Empresa, o do CNPJ dela; no Caminhoneiro, o de um CNPJ que não é de Empresa."""
	if not papel_ativo.ligado():
		return
	da_empresa, eu = frappe.db.get_value("Empresa", {"cnpj": cnpj}), papel_ativo.atual(pessoa.name) or frappe._dict()
	if empresa_nova:
		do_caminhoneiro = papel_ativo.emitente_do_caminhoneiro(pessoa.name, cnpj=cnpj)
		if do_caminhoneiro and frappe.db.exists("Caminhoneiro", {"pessoa": pessoa.name}):
			frappe.throw(_("Este CNPJ é o do seu cadastro de caminhoneiro. Para a Empresa, envie o certificado do CNPJ dela."))
	elif eu.empresa and da_empresa != eu.empresa:
		frappe.throw(_("Este certificado não é do CNPJ da Empresa em que você está. Para outra Empresa, use Cadastrar outra Empresa."))
	elif not eu.empresa and da_empresa:
		frappe.throw(_("Este certificado é de uma Empresa. Troque de papel ou use Cadastrar outra Empresa."))


def emitente_da_empresa(pessoa, **papel):
	"""O Emitente da Empresa em que a pessoa está na equipe, ou None; com `papel`, só se for o dela."""
	empresa = pessoa and frappe.db.get_value("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo", **papel}, "empresa")
	return empresa and frappe.db.get_value("Empresa", empresa, "emitente")


def _gestor_da_empresa(emitente, pessoa):
	"""Quem enviou o A1 pode ter saído: outro Gestor da mesma Empresa, com o CPF dele no certificado, põe o novo no lugar."""
	empresa = frappe.db.get_value("Empresa", {"emitente": emitente.name})
	return empresa and frappe.db.get_value("Membro da Empresa", {"empresa": empresa, "pessoa": pessoa.name, "papel": "Gestor"}, "situacao")


def raizes_padrao():
	"""As raízes válidas da ICP-Brasil publicadas pelo ITI, se a Configuração ainda não tiver nenhuma. Roda no install
	e no migrate. Ficam de fora a v2 (vencida), a v8 e a v9 (revogadas) e a v11 (só assinatura de código).
	A v4 e a v13 (brainpoolP512r1 por extenso) são conferidas em chave_publica; a v7 (E-521) não, e um A1 cuja cadeia
	sobe a ela é recusado com ALGORITMO_DA_CADEIA."""
	if not frappe.db.get_single_value(adaptadores.CONFIG, "raizes_icp_brasil"):
		texto = (Path(__file__).parent / "raizes_icp_brasil.pem").read_text()
		frappe.db.set_single_value(adaptadores.CONFIG, "raizes_icp_brasil", texto)


def tipos_padrao():
	"""O A1 como tipo aceito, se ainda não houver nenhum. Roda no install e no migrate."""
	if not frappe.db.count("Tipo de Certificado"):  # exists(doctype) sem nome devolve None sempre
		frappe.get_doc(
			{
				"doctype": "Tipo de Certificado",
				"nome": "A1",
				"politica_oid": "2.16.76.1.2.1",
				"usar_ate": "2029-03-02",
			}
		).insert(ignore_permissions=True)
