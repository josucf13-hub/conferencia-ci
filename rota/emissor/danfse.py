"""DANFSe em PDF, o documento auxiliar da NFS-e nacional, lido só do XML que a Sefin Nacional devolveu.

Regra: Nota Técnica SE/CGNFS-e nº 008, versão 1.03.01, de 15/12/2026 (gov.br/nfse, Documentação Técnica, RTC:
nt-008-se-cgnfse-danfse-20261215-v-1-03-01.pdf). Quem gera é o sistema emissor: a API do ambiente nacional está
suspensa desde 03/08/2026 (item 1). Aqui está o DANFSe Padrão v2.1 (Anexo I), com as medidas do item 2.4.5, em uma
página A4 só (2.2). Campo sem dado no XML sai com um traço (nota 14). Nada que não esteja no XML pode ser impresso
(2.1), fora a marca do Simulado, que não vale como nota. A logomarca é a da própria Nota Técnica (2.4.3).
"""

import base64
import functools
import io
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pyqrcode
from frappe.utils import escape_html
from lxml import etree

from rota.emissor.dacte import _documento, _numero
from rota.nucleo import adaptadores, municipios

CONSULTA = "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave="  # 2.4.3
AUTENTICIDADE = (
	"A autenticidade desta NFS-e pode ser verificada pela leitura deste código QR ou pela consulta da chave de acesso "
	"no portal nacional da NFS-e"
)
SEM_VALIDADE = "NFS-e SEM VALIDADE JURÍDICA"  # item 2: a NFS-e de teste, da produção restrita
# As descrições das opções do leiaute (tiposSimples_v1.02.xsd), que a Nota Técnica manda imprimir no lugar do código.
OPCOES = {
	"ambGer": {"1": "Prefeitura", "2": "Sistema Nacional da NFS-e"},
	"tpAmb": {"1": "Produção", "2": "Homologação"},
	"tpEmit": {"1": "Prestador", "2": "Tomador", "3": "Intermediário"},
	"cStat": {"100": "NFS-e Gerada", "102": "NFS-e de Decisão Judicial", "103": "NFS-e Avulsa", "107": "NFS-e MEI"},
	"finNFSe": {"0": "NFS-e regular"},
	"opSimpNac": {
		"1": "Não Optante", "2": "Optante - Microempreendedor Individual (MEI)",
		"3": "Optante - Microempresa ou Empresa de Pequeno Porte (ME/EPP)",
	},
	"regApTribSN": {
		"1": "Regime de apuração dos tributos federais e municipal pelo SN",
		"2": "Regime de apuração dos tributos federais pelo SN e ISSQN por fora do SN conforme respectiva legislação municipal do tributo",
		"3": "Regime de apuração dos tributos federais e municipal por fora do SN conforme respectivas legislações federal e municipal de cada tributo",
	},
	"tribISSQN": {"1": "Operação tributável", "2": "Imunidade", "3": "Exportação de serviço", "4": "Não Incidência"},
	"regEspTrib": {
		"0": "Nenhum", "1": "Ato Cooperado (Cooperativa)", "2": "Estimativa", "3": "Microempresa Municipal",
		"4": "Notário ou Registrador", "5": "Profissional Autônomo", "6": "Sociedade de Profissionais", "9": "Outros",
	},
	"tpBM": {"1": "Isenção", "2": "Redução da BC em %", "3": "Redução da BC em R$", "4": "Alíquota Diferenciada"},
	"tpRetISSQN": {"1": "Não Retido", "2": "Retido pelo Tomador", "3": "Retido pelo Intermediário"},
	"tpRetPisCofins": {
		"0": "PIS/COFINS/CSLL Não Retidos", "1": "PIS/COFINS Retidos", "2": "PIS/COFINS Não Retidos",
		"3": "PIS/COFINS/CSLL Retidos", "4": "PIS/COFINS Retidos, CSLL Não Retido",
		"5": "PIS Retido, COFINS/CSLL Não Retido", "6": "COFINS Retido, PIS/CSLL Não Retido",
		"7": "PIS Não Retido, COFINS/CSLL Retidos", "8": "PIS/COFINS Não Retidos, CSLL Retido",
		"9": "COFINS Não Retido, PIS/CSLL Retidos",
	},
}  # fmt: skip


def qrcode(chave):
	return CONSULTA + chave


def _cortar(texto, limite):
	return texto if len(texto) <= limite else texto[: limite - 3] + "..."


def _celula(rotulo, valor, largura=1, classe=""):
	return (
		f"<div class='c l{largura} {classe}'><span>{escape_html(rotulo)}</span>"
		f"<p>{escape_html(str(valor or '-'))}</p></div>"
	)


def _titulo(texto):
	return f"<div class='c l1 titulo'>{texto}</div>"


def _linha(*celulas):
	return f"<div class='linha'>{''.join(celulas)}</div>"


def _bloco(id_, *linhas):
	return f"<section id='{id_}'>{''.join(linhas)}</section>"


def _aviso(id_, texto):
	return f"<section id='{id_}' class='so-aviso'>{texto}</section>"


def _opcional(*pares):
	"""Uma linha que sai quando nenhum campo dela está no XML (nota 6)."""
	return _linha(*(_celula(r, v) for r, v in pares)) if any(v for _r, v in pares) else ""


def _quando(texto):
	return datetime.fromisoformat(texto).strftime("%d/%m/%Y %H:%M:%S") if texto else ""


def _dinheiro(valor):
	return f"R$ {_numero(str(valor), 2)}" if valor not in (None, "") else ""


def _porcento(valor):
	return f"{_numero(valor, 2)} %" if valor else ""


def _soma(*valores):
	"""A soma dos que vieram; None quando nenhum veio, para o campo sair com o traço."""
	valores = [Decimal(v) for v in valores if v]
	return sum(valores) if valores else None


def _cidade(codigo):
	achada = municipios.nome(codigo)
	return " / ".join(achada) if achada else ""


def _parte(titulo, el, com_im=True, emitente=None):
	"""Prestador, tomador, destinatário ou intermediário. `emitente`: o que a Sefin pôs em infNFSe/emit, porque a DPS
	pode vir sem o nome e o endereço do prestador."""
	fontes = [f for f in (el, emitente) if f is not None]

	def t(*tags):
		return next((v for f in fontes for tag in tags if (v := f.findtext(tag))), "")

	endereco = next((e for f in fontes for tag in ("{*}end", "{*}enderNac") if (e := f.find(tag)) is not None), None)

	def ender(tag):
		return endereco.findtext(f".//{{*}}{tag}") or "" if endereco is not None else ""

	cep = ender("CEP")
	cep = f"{cep[:2]}.{cep[2:5]}-{cep[5:]}" if len(cep) == 8 else ender("cEndPost")
	return [
		_linha(
			_titulo(titulo),
			_celula("CNPJ / CPF / NIF", _documento(el) or t("{*}NIF")),
			_celula("Indicador Municipal (Inscrição)", t("{*}IM")) if com_im else "<div class='c l1'></div>",
			_celula("Telefone", t("{*}fone")),
		),
		_linha(
			_celula("Nome / Nome Empresarial", _cortar(t("{*}xNome"), 80), 2),
			_celula("Município / Sigla UF", _cortar(_cidade(ender("cMun")) or ender("xCidade"), 37)),
			_celula("Código IBGE / CEP", " / ".join(v for v in (ender("cMun"), cep) if v)),
		),
		_linha(
			_celula("Endereço", _cortar(", ".join(v for c in ("xLgr", "nro", "xCpl", "xBairro") if (v := ender(c))), 80), 2),
			_celula("E-mail", _cortar(t("{*}email"), 80), 2),
		),
	]


def _complementares(inf, dps):
	"""As informações na ordem da tabela, com "|" entre elas, e a linha obrigatória dos tributos (nota 12)."""

	def t(caminho):
		return dps.findtext("/".join(f"{{*}}{p}" for p in caminho.split("/"))) or ""

	contribuinte = t("serv/infoCompl/xInfComp")
	resto = [
		f"{rotulo} {valor}"
		for rotulo, valor in (
			("NFS-e Subst.:", t("subst/chSubstda")), ("Doc. Ref.:", t("serv/infoCompl/docRef")),
			("Doc. Tec.:", t("serv/infoCompl/idDocTec")), ("Núm. Ped.:", t("serv/infoCompl/xPed")),
			("Item Ped.:", ", ".join(dps.xpath(".//*[local-name()='gItemPed']/*[local-name()='xItemPed']/text()"))),
			("Inf. A. T. Mun.:", inf.findtext("{*}xOutInf")),
		)
		if valor
	]  # fmt: skip
	# Só o texto do contribuinte encolhe; os outros campos saem inteiros.
	if contribuinte:
		resto.insert(0, "Inf. Cont.: " + _cortar(contribuinte, max(1997 - sum(len(r) + 3 for r in resto) - 12, 3)))
	total = dps.find("{*}valores/{*}trib/{*}totTrib")
	simples = total is not None and total.findtext("{*}pTotTribSN")
	if simples:
		tributos = f"Alíquota no Simples Nacional: {_porcento(simples)}"
	else:
		partes = []
		for nome, sufixo in (("Federais", "Fed"), ("Estaduais", "Est"), ("Municipais", "Mun")):
			valor = total is not None and total.findtext(f".//{{*}}vTotTrib{sufixo}")
			taxa = total is not None and total.findtext(f".//{{*}}pTotTrib{sufixo}")
			partes.append(f"{nome}: {_dinheiro(valor or None) or _porcento(taxa) or '-'}")
		tributos = "Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012: " + "; ".join(partes)
	return " | ".join(resto), tributos


@functools.cache
def _logo():
	return base64.b64encode(Path(__file__).with_name("logo-nfse.png").read_bytes()).decode()


def html(documento):
	"""`documento` é a NFS-e da Nota, com `protocolo_xml` (o XML devolvido) e a situação de agora."""
	inf = etree.fromstring(documento.protocolo_xml.encode()).find("{*}infNFSe")
	dps = inf.find("{*}DPS/{*}infDPS")
	chave = inf.get("Id").removeprefix("NFS")

	def acha(raiz, caminho):
		return (raiz.findtext("/".join(f"{{*}}{p}" for p in caminho.split("/"))) or "") if raiz is not None else ""

	def n(caminho):
		return acha(inf, caminho)

	def d(caminho):
		return acha(dps, caminho)

	def opcao(valor, tag, limite=40):
		return _cortar(OPCOES[tag].get(valor, valor), limite)

	competencia = date.fromisoformat(d("dCompet"))
	servico = d("serv/cServ/cTribNac")
	cidade_do_emitente = " / ".join(v for v in (n("xLocEmi"), n("emit/enderNac/UF")) if v)
	cabeca = _bloco(
		"identificacao",
		f"<div class='linha'>{_celula('CHAVE DE ACESSO DA NFS-e', chave, 3)}</div>",
		_linha(
			_celula("NÚMERO DA NFS-e", n("nNFSe")), _celula("COMPETÊNCIA DA NFS-e", competencia.strftime("%d/%m/%Y")),
			_celula("DATA E HORA DA EMISSÃO DA NFS-e", _quando(n("dhProc"))),
		),
		_linha(
			_celula("NÚMERO DA DPS", d("nDPS")), _celula("SÉRIE DA DPS", d("serie")),
			_celula("DATA E HORA DA EMISSÃO DA DPS", _quando(d("dhEmi"))),
		),
		_linha(
			_celula("EMITENTE DA NFS-e", opcao(d("tpEmit"), "tpEmit"), classe="cinza"),
			_celula("SITUAÇÃO DA NFS-e", opcao(n("cStat"), "cStat")), _celula("FINALIDADE", opcao(d("finNFSe"), "finNFSe")),
		),
	)  # fmt: skip

	linhas = _parte("PRESTADOR / FORNECEDOR", dps.find("{*}prest"), emitente=inf.find("{*}emit"))
	simples = d("prest/regTrib/opSimpNac")
	linhas.append(_linha(
		_celula("Simples Nacional na Data de Competência", opcao(simples, "opSimpNac")),
		_celula("Regime de Apuração Tributária pelo SN", opcao(d("prest/regTrib/regApTribSN"), "regApTribSN", 80), 2),
		_celula("Reg. Apur. Tributária pelo SN para IBS/CBS", d("prest/regTrib/regApIBSCBSSN")),
	))  # fmt: skip
	partes = [_bloco("prestador", *linhas)]
	tomador = dps.find("{*}toma")
	destinatario = dps.find("{*}dest") if dps.find("{*}dest") is not None else dps.find("{*}IBSCBS/{*}dest")
	for id_, titulo, el, aviso, com_im in (
		("tomador", "TOMADOR / ADQUIRENTE", tomador, "TOMADOR/ADQUIRENTE DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e", True),
		("destinatario", "DESTINATÁRIO DA OPERAÇÃO", destinatario,
			"O DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE DA OPERAÇÃO" if d("indDest") == "0" and tomador is not None
			else "DESTINATÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e", False),
		("intermediario", "INTERMEDIÁRIO DA OPERAÇÃO", dps.find("{*}interm"),
			"INTERMEDIÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e", True),
	):  # fmt: skip
		partes.append(_aviso(id_, aviso) if el is None else _bloco(id_, *_parte(titulo, el, com_im)))

	nbs = d("serv/cServ/cNBS")
	do_municipio = d("serv/cServ/cTribMun")
	pais = d("serv/locPrest/cPaisPrestacao") or "BR"
	local = _cidade(d("serv/locPrest/cLocPrestacao")) or n("xLocPrestacao")
	atividade = d("serv/cServ/cAtvSN")
	partes.append(_bloco(
		"servico",
		_linha(
			_titulo("SERVIÇO PRESTADO"),
			_celula("Código de Tributação Nacional / Municipal",
				" / ".join(v for v in (re.sub(r"^(\d\d)(\d\d)(\d\d)$", r"\1.\2.\3", servico), do_municipio) if v)),
			_celula("Código da NBS", re.sub(r"^(\d)(\d{4})(\d\d)(\d\d)$", r"\1.\2.\3.\4", nbs)),
			_celula("Local da Prestação / Sigla UF / País", _cortar(f"{local} / {pais}", 42)),
		),
		f"<p class='solto'>{escape_html(_cortar(n('xTribMun') or n('xTribNac') or '-', 170))}</p>",
		_linha(_celula("Código da Atividade do Simples Nacional", atividade, 4)) if atividade else "",
		_linha(_celula("Descrição do Serviço", _cortar(d("serv/cServ/xDescServ"), 1300), 4)),
	))  # fmt: skip

	mun = "valores/trib/tribMun/"
	# shortcut: imunidade, suspensão e atividade do Simples saem com o código; descrever se o app passar a usá-las na DPS
	if d(mun + "tribISSQN") == "4":
		partes.append(_aviso("issqn", "TRIBUTAÇÃO MUNICIPAL (ISSQN) - OPERAÇÃO NÃO SUJEITA AO ISSQN"))
	else:
		incidencia = _cidade(n("cLocIncid")) or n("xLocIncid")
		especial = d("prest/regTrib/regEspTrib")
		partes.append(_bloco(
			"issqn",
			_linha(
				_titulo("TRIBUTAÇÃO MUNICIPAL (ISSQN)"),
				_celula("Tipo de Tributação do ISSQN", opcao(d(mun + "tribISSQN"), "tribISSQN")),
				_celula("Município / Sigla UF / País de Incidência do ISSQN",
					f"{incidencia} / {d(mun + 'cPaisResult') or 'BR'}" if incidencia else "", 2),
			),
			_opcional(
				("Regime Especial de Tributação do ISSQN", opcao(especial, "regEspTrib")),
				("Tipo de Imunidade do ISSQN", d(mun + "tpImunidade")),
				("Suspensão da Exigibilidade do ISSQN", d(mun + "exigSusp/tpSusp")),
				("Número Processo Suspensão", d(mun + "exigSusp/nProcesso")),
			),
			_opcional(
				("Benefício Municipal", opcao(n("valores/tpBM"), "tpBM")),
				("Cálculo do BM", _dinheiro(n("valores/vCalcBM") or d(mun + "BM/vRedBCBM"))),
				("Total de Ajustes (Deduções/Reduções)",
					_dinheiro(_soma(d("valores/vAjusteBC/vAjusteBCISSQN"), n("valores/vCalcAjusteBCISSQN")))),
				("Desconto Incondicionado", _dinheiro(d("valores/vDescCondIncond/vDescIncond"))),
			),
			_linha(
				_celula("BC ISSQN", _dinheiro(n("valores/vBC"))),
				_celula("Alíquota Aplicada", _porcento(n("valores/pAliqAplic"))),
				_celula("Retenção do ISSQN", opcao(d(mun + "tpRetISSQN"), "tpRetISSQN")),
				_celula("ISSQN Apurado", _dinheiro(n("valores/vISSQN"))),
			),
		))  # fmt: skip

	fed = "valores/trib/tribFed/"
	retido = d(fed + "piscofins/tpRetPisCofins")
	pis, cofins, csll = d(fed + "piscofins/vPis"), d(fed + "piscofins/vCofins"), d(fed + "vRetCSLL")
	partes.append(_bloco(
		"federal",
		_linha(
			_titulo("TRIBUTAÇÃO FEDERAL (EXCETO CBS)"),
			_celula("IRRF", _dinheiro(d(fed + "vRetIRRF"))),
			_celula("Contribuição Previdenciária - Retida", _dinheiro(d(fed + "vRetCP"))),
			_celula("Contribuições Sociais - Retidas", _dinheiro(_soma(csll, pis, cofins) if retido == "1" else csll)),
		),
		_linha(  # nota 7: só até a competência de 2026, porque o PIS e a Cofins acabam
			_celula("PIS - Débito Apuração Própria", _dinheiro("0" if retido == "1" else pis)),
			_celula("COFINS - Débito Apuração Própria", _dinheiro("0" if retido == "1" else cofins)),
			_celula("Descrição Contrib. Sociais - Retidas", opcao(retido, "tpRetPisCofins"), 2),
		) if competencia.year <= 2026 else "",
	))  # fmt: skip

	ibscbs = inf.find("{*}IBSCBS")

	def i(caminho):
		return acha(ibscbs, caminho)

	def barra(*valores_):
		return " / ".join(v or "-" for v in valores_) if any(valores_) else ""

	incide = i("cLocalidadeIncid")
	ajustes = ibscbs is not None and _soma(
		d("valores/vDescCondIncond/vDescIncond"), i("valores/vCalcAjusteBCIBSCBS"), n("valores/vISSQN"), pis, cofins,
		d("valores/vAjusteBC/vAjusteBCIBSCBSComExt"),
	)  # fmt: skip
	total_ibs, total_cbs = i("totCIBS/gIBS/vIBSTot"), i("totCIBS/gCBS/vCBS")
	partes.append(_bloco(
		"ibscbs",
		_linha(
			_titulo("TRIBUTAÇÃO IBS / CBS"),
			_celula("CST / cClassTrib", barra(d("IBSCBS/valores/trib/CST"), d("IBSCBS/valores/trib/cClassTrib"))),
			_celula("Indicador de Operação / Código IBGE Incidência / Município Incidência / Sigla UF",
				barra(d("IBSCBS/cIndOp"), incide, _cidade(incide) or i("xLocalidadeIncid")), 2),
		),
		_linha(
			_celula("Ajustes da Base de Cálculo", _dinheiro(abs(ajustes)) if ajustes else ""),
			_celula("Base de Cálculo Após Ajustes", _dinheiro(i("valores/vBC"))),
			_celula("Red. Alíquota IBS / Red. Alíquota CBS", barra(*(
				_porcento(i(f"valores/{c}")) for c in ("uf/pRedAliqUF", "mun/pRedAliqMun", "fed/pRedAliqCBS")))),
			_celula("Alíquota - IBS UF / IBS Mun",
				barra(_porcento(i("valores/uf/pIBSUF")), _porcento(i("valores/mun/pIBSMun")))),
		),
		_linha(
			_celula("Alíq. Efetiva Municipal - IBS", _porcento(i("valores/mun/pAliqEfetMun"))),
			_celula("Valor Apurado Municipal - IBS", _dinheiro(i("totCIBS/gIBS/gIBSMunTot/vIBSMun"))),
			_celula("Alíq. Efetiva Estadual - IBS", _porcento(i("valores/uf/pAliqEfetUF"))),
			_celula("Valor Apurado Estadual - IBS", _dinheiro(i("totCIBS/gIBS/gIBSUFTot/vIBSUF"))),
		),
		_linha(
			_celula("Valor Total Apurado - IBS", _dinheiro(total_ibs)),
			_celula("Alíquota - CBS", _porcento(i("valores/fed/pCBS"))),
			_celula("Alíquota Efetiva - CBS", _porcento(i("valores/fed/pAliqEfetCBS"))),
			_celula("Valor Total Apurado - CBS", _dinheiro(total_cbs)),
		),
	))  # fmt: skip
	if simples != "1":  # nota 5: sai para quem não é optante
		partes.append(_bloco(
			"simples",
			_linha(
				_titulo("SIMPLES NACIONAL"),
				_celula("Receita Bruta no Simples Nacional", _dinheiro(i("valores/vReceitaBrutaSN")), 3),
			),
			_opcional(
				("Alíq. Total do IBS no Simples Nacional", _porcento(i("totCIBS/gTribSN/pIBSSN"))),
				("Valor Apurado do IBS no Simples Nacional", _dinheiro(i("totCIBS/gTribSN/vIBSSN"))),
				("Alíq. da CBS no Simples Nacional", _porcento(i("totCIBS/gTribSN/pCBSSN"))),
				("Valor Apurado da CBS no Simples Nacional", _dinheiro(i("totCIBS/gTribSN/vCBSSN"))),
			),
		))  # fmt: skip
	partes.append(_bloco(
		"total",
		_linha(
			_titulo("VALOR TOTAL DA NFS-e"),
			_celula("VALOR DA OPERAÇÃO / SERVIÇO", _dinheiro(d("valores/vServPrest/vServ")), classe="forte"),
			_celula("Desconto Incondicionado", _dinheiro(d("valores/vDescCondIncond/vDescIncond"))),
			_celula("Desconto Condicionado", _dinheiro(d("valores/vDescCondIncond/vDescCond"))),
		),
		_linha(
			_celula("Total das Retenções (ISSQN / Federais)", _dinheiro(n("valores/vTotalRet"))),
			_celula("VALOR LÍQUIDO DA NFS-e", _dinheiro(n("valores/vLiq")), classe="forte"),
			_celula("Total do IBS/CBS", _dinheiro(_soma(total_ibs, total_cbs))),
			_celula("VALOR LÍQUIDO DA NFS-e + IBS/CBS", _dinheiro(i("totCIBS/vTotNF") or n("valores/vLiq")), classe="forte cinza"),
		),
	))  # fmt: skip
	complementares, tributos = _complementares(inf, dps)

	qr = io.BytesIO()
	pyqrcode.create(qrcode(chave), error="M").svg(qr, scale=3, quiet_zone=0, xmldecl=False, svgns=True)
	marca = "CANCELADA" if documento.situacao == "Cancelado" else ""
	simulado = adaptadores.marca(documento.ambiente)
	return f"""<html><head><meta charset="utf-8"><title>DANFSe {chave}</title><style>
		@page {{ size: A4 portrait; margin: 1.8mm; }}
		* {{ box-sizing: border-box; }}
		body {{ margin: 0; font: 7pt "Microsoft Sans Serif", "Liberation Sans", Arial, sans-serif; color: #000; }}
		p {{ margin: 0; }}
		main {{ position: relative; border: 1pt solid #000; height: 293.3mm; padding: 1mm; overflow: hidden; }}
		header, .cinza, .titulo {{ background: #f2f2f2; }}
		header {{ display: flex; height: 11.6mm; }}
		header img {{ width: 40mm; margin: 1.4mm 1.9mm; height: 8.5mm; object-fit: contain; object-position: left; }}
		header .nome {{ width: 102mm; margin-left: 7mm; text-align: center; font: bold 9pt Arial, "Liberation Sans", sans-serif; }}
		header .nome b {{ color: #f00; display: block; }}
		header .de {{ width: 51mm; font-size: 6pt; }} header .de p:first-child {{ font-size: 8pt; }}
		section {{ border-top: 0.5pt solid #000; }}
		.linha {{ display: flex; }}
		.c {{ min-height: 6.3mm; padding: 0 1.5mm 0.4mm; overflow-wrap: anywhere; }}
		.l1 {{ width: 25%; }} .l2 {{ width: 50%; }} .l3 {{ width: 75%; }} .l4 {{ width: 100%; }}
		.c span {{ display: block; font: bold 6pt Arial, "Liberation Sans", sans-serif; }}
		.titulo, #identificacao span, .forte span {{ font: bold 7pt Arial, "Liberation Sans", sans-serif; }}
		#identificacao {{ position: relative; height: 28.4mm; }}
		#identificacao .l3 {{ width: 75%; }} #identificacao .c {{ min-height: 6.8mm; }}
		.qr {{ position: absolute; left: 155mm; width: 47mm; top: 13.7mm; text-align: center; font-size: 6pt; }}
		.qr svg {{ width: 15.4mm; height: 15.4mm; display: block; margin: 0 auto 1mm; }}
		.so-aviso {{ text-align: center; min-height: 3.2mm; }}
		.solto {{ padding: 0 1.5mm 0.6mm; }}
		#complementares {{ padding: 0 1.5mm; }} #complementares b {{ font: bold 7pt Arial, "Liberation Sans", sans-serif; }}
		.marca {{ position: absolute; top: 120mm; left: 0; width: 100%; text-align: center; transform: rotate(-45deg);
			font: 80pt Arial, "Liberation Sans", sans-serif; color: rgba(0, 0, 0, 0.35); }}
		.simulado {{ position: absolute; bottom: 3mm; left: 0; width: 100%; text-align: center; color: #b00;
			font: bold 14pt Arial, "Liberation Sans", sans-serif; }}
	</style></head><body><main>
	<header>
		<img src="data:image/png;base64,{_logo()}" alt="NFS-e">
		<div class="nome">DANFSe v2.1<br>Documento Auxiliar da NFS-e{f"<b>{SEM_VALIDADE}</b>" if d("tpAmb") == "2" else ""}</div>
		<div class="de"><p>{"" if servico.startswith("99") else escape_html(_cortar(f"Município: {cidade_do_emitente}", 48))}</p>
			<p>Ambiente Gerador: {opcao(n("ambGer"), "ambGer")}</p><p>Tipo de Ambiente: {opcao(d("tpAmb"), "tpAmb")}</p></div>
	</header>
	{cabeca}
	<div class="qr">{qr.getvalue().decode()}{AUTENTICIDADE}</div>
	{"".join(partes)}
	<section id="complementares"><b>INFORMAÇÕES COMPLEMENTARES</b>
		{f"<p>{escape_html(complementares)}</p>" if complementares else ""}<p>{escape_html(tributos)}</p></section>
	{f'<p class="simulado">{simulado}</p>' if simulado else ""}
	{f'<div class="marca">{marca}</div>' if marca else ""}
	</main></body></html>"""


def pdf(documento):
	from weasyprint import HTML  # importa as bibliotecas nativas (Pango) só quando gera o PDF

	return HTML(string=html(documento)).write_pdf()
