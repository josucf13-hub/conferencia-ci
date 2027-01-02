"""DACTE e DAMDFE em PDF A4 retrato, lidos só do XML autorizado (o QR Code também vem dele).

Leiautes: MOC CT-e 4.00, Anexo II (DACTE), modelo 5.1 rodoviário; MOC MDF-e 3.00b, Anexo II (DAMDFE), modelo
2.7.1 rodoviário. Os dois proíbem imprimir o que não está no XML, exceto o protocolo de autorização; por isso a
Nota (que pode ser editada depois) não entra aqui. No DAMDFE, o que o modelo não tem (chaves dos CT-e, percurso,
CIOT, seguro e carga) vai abaixo do leiaute padrão, como o MOC permite (2.1).
"""

import io
from datetime import datetime
from decimal import Decimal

import pyqrcode
from barcode import Code128
from frappe import _
from frappe.utils import escape_html, get_datetime
from lxml import etree

from rota.nucleo import adaptadores, formatos

HOMOLOGACAO = "EMITIDO EM AMBIENTE DE HOMOLOGAÇÃO - SEM VALOR FISCAL"  # MOC: 2.20 do DACTE, 2.5 do DAMDFE
TIPO_CTE = {"0": "Normal", "1": "Complementar", "3": "Substituto", "5": "Simplificado", "6": "Substituto do Simplificado"}
TIPO_SERVICO = {"0": "Normal", "1": "Subcontratação", "2": "Redespacho", "3": "Redespacho intermediário", "4": "Vinculado a multimodal"}  # fmt: skip
TOMA3 = {"0": "rem", "1": "exped", "2": "receb", "3": "dest"}
MEDIDA = {"02": "Peso bruto da NF-e"}  # o código do CTeSimp; no CT-e comum o texto já vem no XML
UNIDADE = {"00": "m³", "01": "kg", "02": "t", "03": "un", "04": "l", "05": "MMBTU"}
RESP_SEG = {"1": "Emitente do MDF-e", "2": "Contratante do serviço de transporte"}


def qrcode(documento):
	"""O texto do QR Code que está no XML assinado."""
	raiz = etree.fromstring(documento.xml.encode())
	return raiz.findtext(".//{*}qrCodCTe") or raiz.findtext(".//{*}qrCodMDFe")


def code128c(chave):
	"""Módulos (1 barra, 0 espaço) do CODE-128C da chave, de START a STOP, sem as margens claras."""
	return Code128(chave).build()[0]


def _barras(chave):
	modulos = "0" * 10 + code128c(chave) + "0" * 10  # margem clara de 10 módulos de cada lado (2.17)
	rects, x = [], 0
	while x < len(modulos):
		fim = x
		while fim < len(modulos) and modulos[fim] == modulos[x]:
			fim += 1
		if modulos[x] == "1":
			rects.append(f'<rect x="{x}" y="0" width="{fim - x}" height="1"/>')
		x = fim
	# 0,03 cm por módulo no máximo e altura entre 1,5 e 2,5 cm (2.17)
	return (
		f'<svg id="barras" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {len(modulos)} 1" preserveAspectRatio="none" '
		f'style="width: {len(modulos) * 0.03:.2f}cm; height: 1.8cm">{"".join(rects)}</svg>'
	)


def _numero(valor, casas=None):
	if valor in (None, ""):
		return ""
	casas = len(valor.partition(".")[2]) if casas is None else casas
	return f"{Decimal(valor):,.{casas}f}".translate(str.maketrans(",.", ".,"))


def _dinheiro(valor):
	return f"R$ {_numero(valor, 2)}" if valor else ""


def _documento(el):
	"""CNPJ ou CPF com máscara."""
	if el is None:
		return ""
	if n := el.findtext("{*}CNPJ"):
		return f"{n[:2]}.{n[2:5]}.{n[5:8]}/{n[8:12]}-{n[12:]}"
	if n := el.findtext("{*}CPF"):
		return f"{n[:3]}.{n[3:6]}.{n[6:9]}-{n[9:]}"
	return ""


def _endereco(ender):
	if ender is None:
		return "", ""
	t = lambda tag: ender.findtext(f"{{*}}{tag}") or ""  # noqa: E731
	rua = ", ".join(p for p in (t("xLgr"), t("nro"), t("xCpl"), t("xBairro")) if p)
	cidade = " ".join(p for p in (f"{t('xMun')} ({t('UF')})", f"CEP {formatos.cep(t('CEP'))}" if t("CEP") else "", t("xPais")) if p)
	return rua, cidade


def _ender(el):
	return next((filho for filho in el if etree.QName(filho).localname.startswith("ender")), None)


def _caixa(id_, titulo, campos, classe=""):
	"""Um quadro do leiaute: título e pares (rótulo, valor); valores vazios saem fora."""
	celulas = "".join(
		f"<div class='campo'><span>{escape_html(rotulo)}</span><b>{escape_html(str(valor))}</b></div>"
		for rotulo, valor in campos
		if valor not in (None, "")
	)
	cabeca = f"<h3>{escape_html(titulo)}</h3>" if titulo else ""
	atributo = f" id='{id_}'" if id_ else ""
	return f"<section{atributo} class='{classe}'>{cabeca}{celulas}</section>"


def _tabela(id_, titulo, cabecalho, linhas):
	if not linhas:
		return ""
	th = "".join(f"<th>{escape_html(c)}</th>" for c in cabecalho)
	tr = "".join("<tr>" + "".join(f"<td>{escape_html(str(c))}</td>" for c in linha) + "</tr>" for linha in linhas)
	return f"<section id='{id_}'><h3>{escape_html(titulo)}</h3><table><tr>{th}</tr>{tr}</table></section>"


def _emissao(dh):
	return datetime.fromisoformat(dh).strftime("%d/%m/%Y %H:%M:%S") if dh else ""


def _protocolo(documento, raiz):
	quando = get_datetime(documento.autorizado_em).strftime("%d/%m/%Y %H:%M:%S") if documento.autorizado_em else ""
	texto = f"{documento.protocolo or ''} {quando}"
	homologacao = f"<b class='homologacao'>{HOMOLOGACAO}</b>" if raiz.findtext(".//{*}ide/{*}tpAmb") == "2" else ""
	return (
		f"<section id='protocolo'><h3>{_('Protocolo de autorização de uso')}</h3>"
		f"<b>{escape_html(texto.strip())}</b>{homologacao}</section>"
	)


def _parte(raiz, id_, titulo, tag):
	el = raiz.find(f".//{{*}}infCte/{{*}}{tag}")
	if el is None:
		return ""  # expedidor e recebedor sem dados saem do DACTE (2.7)
	rua, cidade = _endereco(_ender(el))
	return _caixa(id_, titulo, [
		(_("Nome"), el.findtext("{*}xNome")), (_("Endereço"), rua), (_("Município"), cidade),
		(_("CNPJ/CPF"), _documento(el)), (_("IE"), el.findtext("{*}IE")), (_("Fone"), el.findtext("{*}fone")),
	], "parte")  # fmt: skip


def _tomador(raiz):
	toma4 = raiz.find(".//{*}ide/{*}toma4")
	if toma4 is not None:
		el = toma4
	else:
		tag = "toma" if raiz.find("{*}infCte/{*}toma") is not None else TOMA3.get(raiz.findtext(".//{*}toma3/{*}toma"), "rem")
		el = raiz.find(f".//{{*}}infCte/{{*}}{tag}")
	if el is None:
		return ""
	rua, cidade = _endereco(_ender(el))
	return _caixa("tomador", _("Tomador do serviço"), [
		(_("Nome"), el.findtext("{*}xNome")), (_("Endereço"), rua), (_("Município"), cidade),
		(_("CNPJ/CPF"), _documento(el)), (_("IE"), el.findtext("{*}IE")), (_("Fone"), el.findtext("{*}fone")),
	])  # fmt: skip


def _emitente(raiz, rntrc=None):
	emit = raiz.find(".//{*}emit")
	rua, cidade = _endereco(emit.find("{*}enderEmit"))
	return _caixa("emitente", "", [
		("", emit.findtext("{*}xNome")), (_("Endereço"), rua), (_("Município"), cidade),
		(_("Fone"), emit.findtext("{*}enderEmit/{*}fone")), (_("CNPJ/CPF"), _documento(emit)),
		(_("IE"), emit.findtext("{*}IE")), (_("RNTRC"), rntrc),
	])  # fmt: skip


def _imposto(raiz):
	icms = raiz.find(".//{*}imp/{*}ICMS")
	grupo = icms[0] if icms is not None and len(icms) else None
	t = lambda *tags: next((grupo.findtext(f"{{*}}{tag}") for tag in tags if grupo.findtext(f"{{*}}{tag}")), "")  # noqa: E731
	campos = [
		(_("Classificação tributária (CST)"), t("CST")),
		(_("Base de cálculo"), _dinheiro(t("vBC", "vBCSTRet", "vBCOutraUF"))),
		(_("Alíquota do ICMS (%)"), _numero(t("pICMS", "pICMSSTRet", "pICMSOutraUF") or None)),
		(_("Valor do ICMS"), _dinheiro(t("vICMS", "vICMSSTRet", "vICMSOutraUF"))),
		(_("% red. BC"), _numero(t("pRedBC", "pRedBCOutraUF") or None)),
		*([(_("Crédito presumido"), _dinheiro(t("vCred")))] if t("vCred") else []),
		*([(_("ICMS desonerado"), _dinheiro(t("vICMSDeson"))), (_("Código do benefício"), t("cBenef"))] if t("cBenef") else []),
	] if grupo is not None else []  # fmt: skip
	partilha = raiz.find(".//{*}imp/{*}ICMSUFFim")
	if partilha is not None:
		campos += [
			(_("ICMS para a UF de término"), _dinheiro(partilha.findtext("{*}vICMSUFFim"))),
			(_("Fundo de combate à pobreza"), _dinheiro(partilha.findtext("{*}vFCPUFFim"))),
		]
	soma = raiz.find(".//{*}total/{*}IBSCBSTot")
	if soma is not None:  # no CTeSimp a alíquota fica em cada entrega, e o quadro mostra o total
		campos += [
			(_("Base do IBS e da CBS"), _dinheiro(soma.findtext("{*}vBCIBSCBS"))),
			(_("Valor do IBS"), _dinheiro(soma.findtext("{*}gIBS/{*}vIBS"))), (_("Valor da CBS"), _dinheiro(soma.findtext("{*}gCBS/{*}vCBS"))),
		]  # fmt: skip
	ibscbs = raiz.find(".//{*}imp/{*}IBSCBS")
	if ibscbs is not None:
		x = lambda caminho: ibscbs.findtext(caminho.replace("/", "/{*}").join(["{*}", ""]))  # noqa: E731
		campos += [
			(_("CST do IBS e da CBS"), x("CST")), (_("Classificação tributária do IBS e da CBS"), x("cClassTrib")),
			(_("Base do IBS e da CBS"), _dinheiro(x("gIBSCBS/vBC"))),
			(_("IBS da UF (%)"), _numero(x("gIBSCBS/gIBSUF/pIBSUF"))), (_("IBS da UF"), _dinheiro(x("gIBSCBS/gIBSUF/vIBSUF"))),
			(_("IBS do município (%)"), _numero(x("gIBSCBS/gIBSMun/pIBSMun"))),
			(_("IBS do município"), _dinheiro(x("gIBSCBS/gIBSMun/vIBSMun"))), (_("Valor do IBS"), _dinheiro(x("gIBSCBS/vIBS"))),
			(_("CBS (%)"), _numero(x("gIBSCBS/gCBS/pCBS"))), (_("Valor da CBS"), _dinheiro(x("gIBSCBS/gCBS/vCBS"))),
		]  # fmt: skip
	return _caixa("imposto", _("Informações relativas ao imposto"), campos)


def _quantidade(el):
	return f"{_numero(el.findtext('{*}qCarga'))} {UNIDADE.get(el.findtext('{*}cUnid'), '')}".strip()


def _corpo_cte(raiz, x):
	carga = raiz.find(".//{*}infCarga")
	quantidades = [(MEDIDA.get(i.findtext("{*}tpMed"), i.findtext("{*}tpMed")), _quantidade(i)) for i in raiz.iterfind(".//{*}infCarga/{*}infQ")]
	componentes = [(c.findtext("{*}xNome"), _dinheiro(c.findtext("{*}vComp"))) for c in raiz.iterfind(".//{*}vPrest/{*}Comp")]
	rem = raiz.find(".//{*}infCte/{*}rem")
	originarios = [("NF-e", _documento(rem), n) for n in raiz.xpath(".//*[local-name()='infNFe']/*[local-name()='chave']/text()")]
	originarios += [(_("CT-e complementado"), _documento(raiz.find(".//{*}infCte/{*}emit")), c) for c in raiz.xpath(".//*[local-name()='infCteComp']/*[local-name()='chCTe']/text()")]
	originarios += [(_("CT-e substituído"), _documento(raiz.find(".//{*}infCte/{*}emit")), c) for c in raiz.xpath(".//*[local-name()='infCteSub']/*[local-name()='chCte']/text()")]
	itens = raiz.findall(".//{*}det")  # só no CTeSimp: uma linha por documento, com a entrega dele
	entregas = [
		(d.get("nItem"), d.findtext("{*}xMunIni"), d.findtext("{*}xMunFim"), _dinheiro(d.findtext("{*}vPrest")), chave)
		for d in itens for chave in d.xpath("*[local-name()='infNFe']/*[local-name()='chNFe']/text() | *[local-name()='infDocAnt']/*[local-name()='chCTe']/text()")
	]  # fmt: skip
	return "".join([
		_caixa("servico", "", [
			(_("Tipo do CT-e"), TIPO_CTE.get(x("tpCTe"), x("tpCTe"))),
			(_("Tipo do serviço"), TIPO_SERVICO.get(x("tpServ"), x("tpServ"))),
			(_("CFOP e natureza da operação"), f"{x('CFOP')} {x('natOp')}"),
			(_("Início da prestação"), f"{itens[0].findtext('{*}xMunIni') if itens else x('xMunIni')} ({x('UFIni')})"),
			(_("Término da prestação"), f"{itens[-1].findtext('{*}xMunFim') if itens else x('xMunFim')} ({x('UFFim')})"),
		]),
		_parte(raiz, "remetente", _("Remetente"), "rem"),
		_parte(raiz, "destinatario", _("Destinatário"), "dest"),
		_parte(raiz, "expedidor", _("Expedidor"), "exped"),
		_parte(raiz, "recebedor", _("Recebedor"), "receb"),
		_tomador(raiz),
		_caixa("carga", _("Carga"), [
			(_("Produto predominante"), carga.findtext("{*}proPred") if carga is not None else ""),
			(_("Outras características da carga"), carga.findtext("{*}xOutCat") if carga is not None else ""),
			(_("Valor total da carga"), _dinheiro(x("vCarga"))), *quantidades,
		]),
		_caixa("prestacao", _("Componentes do valor da prestação do serviço"), [
			*componentes, (_("Valor total da prestação do serviço"), _dinheiro(x("vTPrest"))),
			(_("Valor a receber"), _dinheiro(x("vTRec") or x("vRec"))),
		]),
		_imposto(raiz),
		_tabela("entregas", _("Entregas"), [_("Item"), _("Início"), _("Término"), _("Frete"), _("Chave da NF-e ou do CT-e anterior")], entregas),
		_tabela("originarios", _("Documentos originários"), [_("Tipo"), _("CNPJ/CPF do emitente"), _("Chave")], originarios),
		_caixa("observacoes", _("Observações gerais"), [("", x("xObs"))]),
		_caixa("rodoviario", _("Informações específicas do modal rodoviário"), [(_("RNTRC da empresa"), x("RNTRC"))]),
	])  # fmt: skip


def _corpo_mdfe(raiz, x):
	tot = raiz.find(".//{*}tot")
	fator = Decimal(1000) if tot.findtext("{*}cUnid") == "02" else Decimal(1)
	peso = Decimal(tot.findtext("{*}qCarga")) * fator
	veiculos = [
		(v.findtext("{*}placa"), v.findtext("{*}prop/{*}RNTRC") or x("RNTRC"))
		for v in [raiz.find(".//{*}veicTracao"), *raiz.iterfind(".//{*}veicReboque")]
		if v is not None
	]  # fmt: skip
	condutores = [(_documento(c), c.findtext("{*}xNome")) for c in raiz.iterfind(".//{*}veicTracao/{*}condutor")]
	pedagio = [
		(d.findtext("{*}CNPJPg") or "", d.findtext("{*}CNPJForn") or "", d.findtext("{*}nCompra") or "")
		for d in raiz.iterfind(".//{*}valePed/{*}disp")
	]
	carrega = [f"{m.findtext('{*}xMunCarrega')} ({x('UFIni')})" for m in raiz.iterfind(".//{*}infMunCarrega")]
	descargas = raiz.findall(".//{*}infDoc/{*}infMunDescarga")
	chaves = [
		(f"{d.findtext('{*}xMunDescarga')} ({x('UFFim')})", c)
		for d in descargas
		for c in d.xpath("*[local-name()='infCTe' or local-name()='infNFe']/*[local-name()='chCTe' or local-name()='chNFe']/text()")
	]  # fmt: skip
	percurso = [x("UFIni"), *raiz.xpath(".//*[local-name()='infPercurso']/*[local-name()='UFPer']/text()"), x("UFFim")]
	ciot = [(c.findtext("{*}CIOT"), _documento(c)) for c in raiz.iterfind(".//{*}infCIOT")]
	seguros = [
		(RESP_SEG.get(s.findtext("{*}infResp/{*}respSeg"), ""), s.findtext("{*}infSeg/{*}xSeg") or "",
		 _documento(s.find("{*}infSeg")), s.findtext("{*}nApol") or "", ", ".join(s.xpath("*[local-name()='nAver']/text()")))
		for s in raiz.iterfind(".//{*}seg")
	]  # fmt: skip
	return "".join([
		"<h2>" + _("Modelo rodoviário de carga") + "</h2>",
		_caixa("qtd_cte", "", [(_("Qtd. CT-e"), x("qCTe") or "0")], "curta"),
		_caixa("qtd_nfe", "", [(_("Qtd. NF-e"), x("qNFe") or "0")], "curta"),
		_caixa("peso", "", [(_("Peso total (kg)"), _numero(str(peso), len(tot.findtext("{*}qCarga").partition(".")[2])))], "curta"),
		_tabela("veiculo", _("Veículo"), [_("Placa"), _("RNTRC")], veiculos),
		_tabela("condutor", _("Condutor"), [_("CPF"), _("Nome")], condutores),
		_tabela("pedagio", _("Vale-pedágio"), [_("Responsável CNPJ"), _("Fornecedor CNPJ"), _("Nº comprovante")], pedagio),
		_caixa("observacoes", _("Observações"), [("", x("infCpl"))]),
		_caixa("percurso", _("Percurso"), [
			(_("Carregamento"), ", ".join(carrega)), (_("UFs do percurso"), " > ".join(percurso)),
			(_("Descarregamento"), ", ".join(sorted({m for m, _c in chaves}))),
		]),
		_tabela("documentos", _("Documentos da viagem"), [_("Município de descarregamento"), _("Chave de acesso")], chaves),
		_tabela("ciot", _("CIOT"), [_("CIOT"), _("CNPJ/CPF do responsável")], ciot),
		_tabela("seguro", _("Seguro da carga"), [_("Responsável"), _("Seguradora"), _("CNPJ"), _("Apólice"), _("Averbação")], seguros),
		_caixa("carga", _("Carga"), [
			(_("Produto predominante"), x("xProd")), (_("NCM"), x("NCM")), (_("Valor total da carga"), _dinheiro(x("vCarga"))),
		]),
	])  # fmt: skip


def html(doc, documento):
	"""`doc` (a Nota) fica na assinatura dos chamadores, mas nada sai dela: só do XML autorizado."""
	raiz = etree.fromstring(documento.xml.encode())

	def x(tag):
		return raiz.findtext(f".//{{*}}{tag}") or ""

	cte = documento.tipo == "CT-e"
	qr = io.BytesIO()
	pyqrcode.create(qrcode(documento), error="M").svg(qr, scale=3, xmldecl=False, svgns=True)
	marca = adaptadores.marca(documento.ambiente)
	if cte:
		titulo = _("Documento Auxiliar do Conhecimento de Transporte Eletrônico")
		identificacao = [(_("Modal"), _("Rodoviário")), (_("Modelo"), x("mod")), (_("Série"), x("serie")),
			(_("Número"), x("nCT")), (_("FL"), "1/1"), (_("Data e hora de emissão"), _emissao(x("dhEmi")))]  # fmt: skip
		corpo, rntrc = _corpo_cte(raiz, x), None
	else:
		titulo = _("Documento Auxiliar de Manifesto Eletrônico de Documentos Fiscais")
		identificacao = [(_("Modelo"), x("mod")), (_("Série"), x("serie")), (_("Número"), x("nMDF")), (_("FL"), "1/1"),
			(_("Data e hora de emissão"), _emissao(x("dhEmi"))), (_("UF carreg."), x("UFIni")),
			(_("UF descarreg."), x("UFFim"))]  # fmt: skip
		corpo, rntrc = _corpo_mdfe(raiz, x), x("RNTRC")
	ids = {_("UF carreg."): "uf_carregamento", _("UF descarreg."): "uf_descarregamento"}
	cabeca = "".join(_caixa(ids.get(r, ""), "", [(r, v)], "curta") for r, v in identificacao)
	chave = " ".join(documento.chave[i : i + 4] for i in range(0, 44, 4))
	aviso = f'<p class="marca">{marca}</p>' if marca else ""
	return f"""<html><head><meta charset="utf-8"><style>
		@page {{ size: A4 portrait; margin: 8mm; }}
		body {{ font-family: sans-serif; font-size: 8pt; margin: 0; }}
		header {{ display: flex; gap: 4mm; align-items: flex-start; }}
		header .qr svg {{ width: 30mm; height: 30mm; }}
		h1 {{ font-size: 14pt; margin: 0; }} h2 {{ font-size: 11pt; margin: 3mm 0 1mm; }}
		h3 {{ font-size: 7pt; margin: 0 0 1mm; text-transform: uppercase; background: #eee; padding: 0.5mm 1mm; }}
		section {{ border: 0.3mm solid #999; padding: 1mm; margin: 0 0 1mm; }}
		section.curta {{ display: inline-block; margin-right: 1mm; }}
		.campo {{ display: inline-block; margin: 0 4mm 0.5mm 0; vertical-align: top; }}
		.campo span {{ display: block; font-size: 6pt; color: #555; text-transform: uppercase; }}
		table {{ border-collapse: collapse; width: 100%; }}
		th {{ text-align: left; font-size: 6pt; color: #555; border-bottom: 0.2mm solid #999; }}
		td {{ border-bottom: 0.2mm dashed #bbb; padding: 0.5mm 1mm 0.5mm 0; }}
		.marca {{ color: #b00; font-size: 14pt; font-weight: bold; margin: 1mm 0; }}
		.homologacao {{ display: block; text-align: center; color: #b00; }}
	</style></head><body>
	<header>
		<div style="flex: 1">{_emitente(raiz, rntrc)}</div>
		<div style="flex: 1.4"><h1>{"DACTE" if cte else "DAMDFE"}</h1><p>{titulo}</p>{cabeca}</div>
		<div class="qr">{qr.getvalue().decode()}</div>
	</header>{aviso}
	<section id="chave">{_barras(documento.chave)}<h3>{_("Chave de acesso")}</h3><b>{chave}</b>
		<div>{_("Consulte pelo QR Code ou pela chave de acesso no portal do autorizador.")}</div></section>
	{_protocolo(documento, raiz)}
	{corpo}
	</body></html>"""


def pdf(doc, documento):
	from weasyprint import HTML  # importa as bibliotecas nativas (Pango) só quando gera o PDF

	return HTML(string=html(doc, documento)).write_pdf()


def paginas(doc, documento):
	"""O mesmo PDF, uma imagem PNG por página, para mostrar na tela sem abrir outro app."""
	import pdfplumber

	imagens = []
	with pdfplumber.open(io.BytesIO(pdf(doc, documento))) as aberto:
		for pagina in aberto.pages:
			saida = io.BytesIO()
			pagina.to_image(resolution=200).original.convert("L").save(saida, "PNG", optimize=True)
			imagens.append(saida.getvalue())
	return imagens
