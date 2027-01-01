"""O XML da NF-e que alguém mandou para o caminhoneiro (nfeProc ou só a NFe), lido para os mesmos campos da DANFE.

É arquivo de terceiro: nada de DTD, entidade ou rede, 1 MB no máximo, uma NF-e por arquivo, e a assinatura tem de fechar
com o conteúdo. O que o arquivo não prova vira aviso: sem o protocolo, a autorização; com outro CNPJ, quem assinou. A
situação de hoje (cancelada, por exemplo) só a SEFAZ sabe. Quem mudar de onde vêm os campos (consulta pela chave) usa `campos`.
"""

import re

import frappe
from frappe import _
from lxml import etree

from rota.emissor.assinatura import NS_DS, quem_assinou
from rota.emissor.autorizadores import PARSER_SEGURO
from rota.nucleo import certificado, municipios

NFE = "{http://www.portalfiscal.inf.br/nfe}"
MAX_XML = 1024 * 1024  # o MOC limita o lote inteiro da NF-e a 500 KB
AUTORIZADA = ("100", "150")  # 150: autorizada fora de prazo
OUTRO = "Este XML não é de uma NF-e. Envie o XML ou o PDF da nota da mercadoria."


def e_xml(conteudo):
	return conteudo.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"<")


def ler(conteudo):
	"""Os campos da NF-e e, em `avisos`, o que a pessoa precisa conferir."""
	if len(conteudo) > MAX_XML:
		frappe.throw(_("Este XML passa de 1 MB. Envie só o da NF-e."))
	try:
		raiz = etree.fromstring(conteudo.removeprefix(b"\xef\xbb\xbf").lstrip(), PARSER_SEGURO)
	except etree.XMLSyntaxError:
		frappe.throw(_("Não conseguimos abrir este XML. Peça o arquivo de novo a quem mandou."))
	nfe = raiz if raiz.tag == f"{NFE}NFe" else raiz.find(f"{NFE}NFe") if raiz.tag == f"{NFE}nfeProc" else None
	if raiz.getroottree().docinfo.internalDTD is not None or nfe is None or not len(nfe) or nfe[0].tag != f"{NFE}infNFe":
		frappe.throw(_(OUTRO))
	titular = quem_assinou(nfe)
	if titular is None:
		frappe.throw(_("Este XML está sem assinatura ou mudou depois de assinado. Peça o arquivo original a quem vendeu a mercadoria."))
	lido = campos(nfe[0])
	return {**lido, "avisos": _avisos(raiz, nfe, lido, certificado.cnpj_de(titular))}


def _avisos(raiz, nfe, lido, assinou):
	avisos = []
	prot = raiz.find(f"{NFE}protNFe/{NFE}infProt")
	confere = prot is not None and (
		prot.findtext(f"{NFE}chNFe") == lido["chave"]
		and prot.findtext(f"{NFE}digVal") == nfe.findtext(f".//{{{NS_DS}}}DigestValue")
	)
	if not confere:
		avisos.append(_("Este arquivo não traz a autorização da SEFAZ. Confira com quem vendeu se a NF-e foi autorizada."))
	elif prot.findtext(f"{NFE}cStat") not in AUTORIZADA:
		avisos.append(_("Pelo arquivo, a SEFAZ não autorizou esta NF-e. Peça outra a quem vendeu a mercadoria."))
	if assinou and assinou[:8] != lido["impresso"]["documentos"][0][:8]:
		avisos.append(_("Quem assinou este arquivo não é a empresa que emitiu a NF-e. Confira com quem vendeu a mercadoria."))
	for grupo, texto in (("retirada", _("A NF-e manda retirar a carga em outro lugar: {0}.")), ("entrega", _("A NF-e manda entregar em outro lugar: {0}."))):
		local = nfe[0].find(f"{NFE}{grupo}")
		if local is not None:
			partes = [_texto(local, c) for c in ("xLgr", "nro", "xBairro", "xMun", "UF")]
			avisos.append(texto.format(", ".join(p for p in partes if p)))
	return avisos


def _texto(el, campo):
	achado = el.findtext(NFE + campo.replace("/", f"/{NFE}")) if el is not None else None
	return (achado or "").strip() or None


def _numero(el, campo):
	texto = _texto(el, campo) or ""
	return (float(texto) or None) if re.fullmatch(r"\d{1,15}(\.\d{1,10})?", texto) else None


def campos(inf):
	"""Os mesmos campos que `danfe.ler_texto` tira do PDF, a partir da infNFe."""

	def parte(grupo, endereco):
		el = inf.find(f"{NFE}{grupo}")
		cidade = municipios.nome(_texto(el, f"{endereco}/cMun")) or (None, None)
		return {
			"nome": _texto(el, "xNome"), "documento": _texto(el, "CNPJ") or _texto(el, "CPF"), "ie": _texto(el, "IE"),
			"logradouro": _texto(el, f"{endereco}/xLgr"), "numero": _texto(el, f"{endereco}/nro"),
			"complemento": _texto(el, f"{endereco}/xCpl"), "bairro": _texto(el, f"{endereco}/xBairro"),
			"cep": _texto(el, f"{endereco}/CEP"), "municipio": cidade[0], "uf": cidade[1],
		}  # fmt: skip

	itens = [
		{"descricao": _texto(p, "xProd"), "ncm": _texto(p, "NCM"), "quantidade": _numero(p, "qCom"), "valor": _numero(p, "vProd")}
		for p in inf.iterfind(f"{NFE}det/{NFE}prod")
	]
	principal = max(itens, key=lambda i: i["valor"] or 0, default={})
	emitente, outro = parte("emit", "enderEmit"), parte("dest", "enderDest")
	# Na NF-e de entrada (tpNF 0), quem emite é quem recebe a mercadoria.
	remetente, destinatario = (outro, emitente) if _texto(inf, "ide/tpNF") == "0" else (emitente, outro)
	transporta = inf.find(f"{NFE}transp/{NFE}transporta")
	return {
		"chave": (inf.get("Id") or "").removeprefix("NFe"),
		"impresso": {
			"numeros": [int(_numero(inf, "ide/nNF") or 0)], "series": [int(_numero(inf, "ide/serie") or 0)],
			"documentos": [(emitente["documento"] or "").zfill(14)],
		},  # fmt: skip
		"remetente": remetente,
		"destinatario": destinatario,
		"transportador": {"nome": _texto(transporta, "xNome"), "documento": _texto(transporta, "CNPJ") or _texto(transporta, "CPF")}
		if transporta is not None
		else {},
		"modalidade": _texto(inf, "transp/modFrete"),
		"valor_carga": _numero(inf, "total/ICMSTot/vNF"),
		"valor_frete": _numero(inf, "total/ICMSTot/vFrete"),
		"peso": sum(_numero(vol, "pesoB") or 0 for vol in inf.iterfind(f"{NFE}transp/{NFE}vol")) or None,
		"produto": principal.get("descricao"),
		"ncm": principal.get("ncm"),
		"itens": itens,
	}
