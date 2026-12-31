"""Assinatura XMLDSig do CT-e e do MDF-e com o A1 do Emitente (#55).

O leiaute fixa os algoritmos no xmldsig-core-schema_v1.01.xsd dos pacotes oficiais: assinatura
envelopada da tag infCte (ou infMDFe) pelo atributo Id, C14N 1.0 inclusiva, RSA-SHA1 e digest SHA-1,
com o certificado em KeyInfo/X509Data. A chave chega de caminho.py e só vive aqui.
"""

import base64
import hashlib

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import Encoding
from lxml import etree

from rota.emissor.montador import Montador

NS_DS = "http://www.w3.org/2000/09/xmldsig#"
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ENVELOPADA = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
RSA_SHA1 = "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
SHA1 = "http://www.w3.org/2000/09/xmldsig#sha1"


_ds = Montador(NS_DS, do_leiaute=False)


def c14n(elemento):
	"""C14N 1.0 inclusiva de um elemento dentro do documento.

	O lxml, ao canonizar uma subárvore, solta `xmlns=""` nos filhos (conferido com lxml 6.2.1 e libxml2
	2.14.6, e o signxml contorna do mesmo jeito): reler a subárvore como documento próprio mantém os
	namespaces herdados e dá o resultado da norma.
	"""
	return etree.tostring(etree.fromstring(etree.tostring(elemento, with_tail=False)), method="c14n")


def assinar(raiz, chave, certificado):
	"""Acrescenta ds:Signature ao fim de `raiz` (CTe ou MDFe), assinando o primeiro filho (infCte/infMDFe)."""
	assinado = raiz[0]
	digest = hashlib.sha1(c14n(assinado)).digest()  # noqa: S324 (o leiaute exige SHA-1)

	assinatura = etree.SubElement(raiz, f"{{{NS_DS}}}Signature", nsmap={None: NS_DS})
	info = _ds(assinatura, "SignedInfo")
	_ds(info, "CanonicalizationMethod", Algorithm=C14N)
	_ds(info, "SignatureMethod", Algorithm=RSA_SHA1)
	ref = _ds(info, "Reference", URI=f"#{assinado.get('Id')}")
	transformacoes = _ds(ref, "Transforms")
	_ds(transformacoes, "Transform", Algorithm=ENVELOPADA)
	_ds(transformacoes, "Transform", Algorithm=C14N)
	_ds(ref, "DigestMethod", Algorithm=SHA1)
	_ds(ref, "DigestValue", base64.b64encode(digest).decode())

	valor = chave.sign(c14n(info), padding.PKCS1v15(), hashes.SHA1())  # noqa: S303
	_ds(assinatura, "SignatureValue", base64.b64encode(valor).decode())
	_ds(
		_ds(_ds(assinatura, "KeyInfo"), "X509Data"),
		"X509Certificate",
		base64.b64encode(certificado.public_bytes(Encoding.DER)).decode(),
	)
	return raiz
