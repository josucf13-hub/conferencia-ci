"""Subcontratação e MDF-e da transportadora (#86). Regras na Nota (nota.py); aqui, o que entra de fora.

- `ler_cte(arquivo | chave)`: o CT-e da transportadora por XML, PDF (DACTE) ou código de barras. Do XML sai também
  a transportadora, que é quem paga (toma 4). O valor do frete não sai do CT-e dela: é o que o Emitente recebe.
- `buscar_mdfe(nota)`: o MDF-e dela no serviço de distribuição da SVRS, com o A1 do Emitente (chave
  `busca_mdfe_ativa` no Desk). Acha pelo CT-e dela que o MDF-e leva ou pela placa do veículo.
- `guardar_mdfe(nota, chave | arquivo)`: código de barras ou 44 números, ou o PDF anexado.
- `baixar_mdfe(nota)`: o PDF anexado ou, sem ele, uma folha com a chave e o QR Code de consulta.
"""

import base64
import binascii
import gzip
import io
import re
import zlib
from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from lxml import etree

from rota.emissor import caminho, dacte, dfe, fila
from rota.emissor.autorizadores import MDFE, PARSER_SEGURO, QRCODE_MDFE, UF_DO_CODIGO, AutorizadorMDFe, SemResposta
from rota.emissor.danfe import CHAVE, POR_HORA
from rota.emissor.doctype.nota.nota import TRANSPORTADORA_FEZ_O_MDFE
from rota.emissor.montador import Montador
from rota.nucleo import adaptadores, certificado, isolado

NS = {"c": dfe.NS_CTE, "m": dfe.NS_MDFE}
MAX_ARQUIVO = 10 * 1024 * 1024
DOCUMENTO = {"57": "CT-e", "58": "MDF-e"}
PAGINAS = 10  # pedidos seguidos à distribuição numa busca
DESLIGADA = (
	"A busca do MDF-e no governo está desligada. Leia o código de barras do MDF-e da transportadora, digite os 44 "
	"números ou anexe o PDF."
)
PDF_COMPLETO = "O PDF completo do MDF-e da transportadora é o melhor na fiscalização. Peça a ela, se puder."


# --- o que o app chama ---


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=POR_HORA, seconds=60 * 60, ip_based=False, user_based=True)
def ler_cte(arquivo: str | None = None, chave: str | None = None):
	"""O CT-e da transportadora: XML ou PDF em base64, ou a chave lida no código de barras. Nada é guardado: a tela
	confere e salva na Nota (`cte_transportadora` e o participante Tomador)."""
	if not arquivo:
		return conferir(chave, "57")
	conteudo = _arquivo(arquivo)
	if conteudo.startswith(b"%PDF"):
		achada = _chave_do_pdf(conteudo, "57")
		if not achada:
			frappe.throw(_("Não achamos a chave do CT-e neste PDF. Leia o código de barras ou digite a chave."))
		return conferir(achada, "57")
	raiz = _xml(conteudo)
	inf = raiz.find(".//c:infCte", NS)
	if inf is None:
		frappe.throw(_("Este XML não é de um CT-e. Envie o XML do CT-e da transportadora."))
	resultado = conferir(inf.get("Id", "")[3:], "57")
	emit, end = inf.find("c:emit", NS), inf.find("c:emit/c:enderEmit", NS)

	def texto(el, campo):
		return el.findtext(f"c:{campo}", namespaces=NS) if el is not None else None

	resultado["tomador"] = {
		"documento": texto(emit, "CNPJ") or texto(emit, "CPF"), "ie": texto(emit, "IE"), "nome": texto(emit, "xNome"),
		"logradouro": texto(end, "xLgr"), "numero": texto(end, "nro"), "bairro": texto(end, "xBairro"),
		"cod_mun": texto(end, "cMun"), "municipio": texto(end, "xMun"), "uf": texto(end, "UF"), "cep": texto(end, "CEP"),
	}  # fmt: skip
	resultado["aviso"] = _("No valor do frete, ponha o que você recebe da transportadora, não o valor do CT-e dela.")
	return resultado


@frappe.whitelist(methods=["POST"])
def buscar_mdfe(nota: str):
	"""Procura o MDF-e da transportadora no serviço de distribuição e guarda na Nota."""
	doc = _nota(nota)
	if doc.tac_documento:  # a busca usaria o A1 do TAC; na Nota preparada o MDF-e vem da transportadora (#88)
		frappe.throw(_("Na Nota preparada, o MDF-e vem da transportadora: anexe o PDF ou digite a chave."))
	if not frappe.db.get_single_value(adaptadores.CONFIG, "busca_mdfe_ativa"):
		frappe.throw(_(DESLIGADA))
	# A busca abre o A1 do Emitente, que só se decifra no worker (ADR 0007); a tela lê a Nota em fila.resposta.
	return fila.pedir("rota.emissor.subcontratacao.buscar_no_governo", nota=doc.name)


def buscar_no_governo(nota):
	"""O job de `buscar_mdfe`, com o usuário de quem pediu."""
	doc = _nota(nota)
	cnpj = frappe.db.get_value("Emitente", doc.emitente, "cnpj")
	try:
		achados, resposta = adaptadores.adaptador("distribuicao_mdfe", certificado.ambiente_do(doc.emitente)).buscar(doc.emitente, cnpj)
	except SemResposta:
		frappe.throw(_("O serviço de distribuição não respondeu. Tente de novo mais tarde, ou leia o código de barras do MDF-e."))
	ctes = {g.cte_transportadora for g in doc.grupos()}
	xmls = escolher(achados, ctes, frappe.db.get_value("Veiculo", doc.veiculo, "placa"))
	if not xmls:
		frappe.throw(_(
			"O governo não tem MDF-e da transportadora com o seu CNPJ para esta viagem ({0}). Ela pode não ter informado "
			"você como proprietário do veículo. Leia o código de barras do MDF-e dela, digite os 44 números ou anexe o PDF."
		).format(resposta))  # fmt: skip
	for xml in xmls:
		lida = _guardar(doc, etree.fromstring(xml.encode(), PARSER_SEGURO).find(".//m:infMDFe", NS).get("Id")[4:], xml=xml)
	return lida


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=POR_HORA, seconds=60 * 60, ip_based=False, user_based=True)
def guardar_mdfe(nota: str, chave: str | None = None, arquivo: str | None = None):
	"""O MDF-e da transportadora pelo código de barras, pelos 44 números ou pelo PDF anexado."""
	doc = _nota(nota)
	if not arquivo:
		conferida = conferir(chave, "58")
		if conferida["erro"]:
			frappe.throw(conferida["erro"])
		return _guardar(doc, conferida["chave"])
	conteudo = _arquivo(arquivo)
	if not conteudo.startswith(b"%PDF"):
		frappe.throw(_("Envie o PDF do MDF-e da transportadora."))
	chave = _chave_do_pdf(conteudo, "58")
	arquivo_ = frappe.get_doc({
		"doctype": "File", "file_name": f"MDFe-{chave or doc.name}.pdf", "content": conteudo, "is_private": 1,
		"attached_to_doctype": "Nota", "attached_to_name": doc.name,
	}).insert()  # fmt: skip
	return _guardar(doc, chave, pdf=arquivo_.file_url)


@frappe.whitelist(methods=["GET"])
def baixar_mdfe(nota: str, mdfe: str | None = None):
	"""O MDF-e da transportadora para mostrar: o PDF que a pessoa anexou, o DAMDFE dela se as duas Notas estão ligadas (#114) ou
	a folha com a chave e o QR Code. O DAMDFE não traz o valor do frete; o XML traz, e não sai daqui. `mdfe` é a linha, como em
	`tirar_mdfe`: o PDF sem chave legível também se escolhe; sem ela, o primeiro."""
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("read")
	linha = next((m for m in doc.mdfes_da_transportadora if not mdfe or m.name == mdfe), None)
	if not linha:
		frappe.throw(_("Esta Nota ainda não tem o MDF-e da transportadora."))
	if linha.pdf:
		conteudo = frappe.get_doc("File", {"file_url": linha.pdf}).get_content()
	elif doc.ligada and (dela := frappe.db.get_value("Documento da Nota", {"chave": linha.chave or ""}, "parent")):
		dela = frappe.get_doc("Nota", dela)
		conteudo = dacte.pdf(dela, next(d for d in dela.documentos if d.chave == linha.chave))
	else:
		from weasyprint import HTML  # as bibliotecas nativas (Pango) só quando gera o PDF

		conteudo = HTML(string=folha(linha)).write_pdf()
	frappe.local.response.filename = f"MDFe-transportadora-{linha.chave or doc.name}.pdf"
	frappe.local.response.filecontent = conteudo
	frappe.local.response.type = "pdf"


@frappe.whitelist(methods=["POST"])
def tirar_mdfe(nota: str, mdfe: str):
	"""Tira da Nota o MDF-e da transportadora guardado errado (`mdfe` é a linha dele)."""
	from rota.emissor import emissao

	doc = _nota(nota)
	doc.mdfes_da_transportadora = [m for m in doc.mdfes_da_transportadora if m.name != mdfe]
	doc.save()
	return emissao.ler(doc.name)


# --- regras ---


def conferir(chave, modelo):
	"""A chave de 44 posições do modelo (57 CT-e, 58 MDF-e). `erro` vazio: pode usar."""
	chave = re.sub(r"[^0-9A-Z]", "", (chave or "").upper())
	nome = DOCUMENTO[modelo]
	erro = None
	if len(chave) != 44 or not CHAVE.fullmatch(chave):
		erro = _("A chave do {0} tem 44 posições; esta tem {1}.").format(nome, len(chave))
	elif chave[20:22] != modelo:
		erro = _("Esta chave não é de um {0}. Leia o código de barras do {0} da transportadora.").format(nome)
	elif not dfe.chave_valida(chave, modelo):
		erro = _("O último número da chave não confere. Leia de novo ou digite a chave.")
	return {"chave": chave, "erro": erro}


def qrcode(chave):
	"""O texto do QR Code de consulta do MDF-e, só de emissão normal (tpEmis 1); em contingência ele leva a
	assinatura da transportadora, que o app não tem."""
	if chave[34] != "1":
		return None
	return f"{QRCODE_MDFE}?chMDFe={chave}&tpAmb={1 if adaptadores.ambiente() == 'Produção' else 2}"


def escolher(achados, ctes, placa):
	"""Os mdfeProc da viagem entre os achados na distribuição, um por UF de descarga: os que levam um CT-e da transportadora;
	senão, o mais recente com a placa do veículo."""
	pelo_cte, pela_placa = [], []
	for xml in achados:
		raiz = etree.fromstring(xml.encode(), PARSER_SEGURO)
		if raiz.find(".//m:infMDFe", NS) is None:
			continue  # resumo ou evento
		if ctes & set(raiz.xpath("//m:chCTe/text()", namespaces=NS)):
			pelo_cte.append(xml)
		if placa and placa in raiz.xpath("//m:veicTracao/m:placa/text()", namespaces=NS):
			pela_placa = [xml]
	return pelo_cte or pela_placa


def folha(mdfe):
	"""A folha do MDF-e da transportadora sem o PDF dela: chave, emitente e QR Code de consulta."""
	import pyqrcode

	chave = mdfe.chave
	texto = qrcode(chave)
	svg = io.BytesIO()
	if texto:
		pyqrcode.create(texto, error="M").svg(svg, scale=3, xmldecl=False, svgns=True)
	nome = None
	if mdfe.xml:
		nome = etree.fromstring(mdfe.xml.encode(), PARSER_SEGURO).findtext(".//m:emit/m:xNome", namespaces=NS)
	linhas = [
		(_("Chave de acesso"), " ".join(chave[i : i + 4] for i in range(0, 44, 4))),
		(_("Emitente"), f"{nome or ''} {chave[6:20]}".strip()),
		(_("Número e série"), f"{int(chave[25:34])} / {int(chave[22:25])}"),
	]
	corpo = "".join(f"<tr><th>{frappe.utils.escape_html(a)}</th><td>{frappe.utils.escape_html(b)}</td></tr>" for a, b in linhas)
	marca = adaptadores.marca(frappe.db.get_value("Nota", mdfe.parent, "ambiente"))
	consulta = (
		_("Consulte pelo QR Code ou pela chave no portal do MDF-e.") if texto
		else _("MDF-e em contingência: consulte pela chave no portal do MDF-e.")
	)  # fmt: skip
	return f"""<html><head><meta charset="utf-8"><style>
		body {{ font-family: sans-serif; font-size: 11pt; }}
		th {{ text-align: left; padding-right: 12px; }}
		.marca {{ color: #b00; font-size: 16pt; font-weight: bold; }}
	</style></head><body>
	<h1>{_("MDF-e da transportadora")}</h1>{f'<p class="marca">{marca}</p>' if marca else ""}<table>{corpo}</table>
	<p>{consulta}</p><p>{_(PDF_COMPLETO)}</p>{svg.getvalue().decode()}</body></html>"""


def pedido_distribuicao(tp_amb, cnpj, ult_nsu):
	"""distDFeInt 1.00 (PL_MDFeDistDFe_100): os DF-e de interesse do CNPJ depois do último NSU."""
	e = Montador(dfe.NS_MDFE)
	raiz = e.raiz("distDFeInt", versao="1.00")
	e(raiz, "tpAmb", tp_amb)
	e(raiz, "CNPJ", cnpj)
	e(e(raiz, "distNSU"), "ultNSU", f"{int(ult_nsu):015d}")
	return etree.tostring(raiz).decode()


def documentos_do_lote(ret):
	"""(ultNSU, maxNSU, [XML de cada docZip]) do retDistDFeInt."""
	xmls = [gzip.decompress(base64.b64decode(z.text)).decode() for z in ret.iterfind(".//m:docZip", NS)]
	return ret.findtext(".//m:ultNSU", namespaces=NS), ret.findtext(".//m:maxNSU", namespaces=NS), xmls


# --- apoio ---


def _nota(nota):
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("write")
	if doc.ligada:  # o arquivo do MDF-e dela traz o valor que ela cobra (#114)
		frappe.throw(_("O MDF-e da transportadora chega sozinho a esta Nota."))
	if not doc.subcontratacao:
		frappe.throw(_("O MDF-e da transportadora só entra na Nota de quem foi contratado por uma transportadora."))
	return doc


def _guardar(doc, chave, xml=None, pdf=None):
	"""Guarda o que chegou do MDF-e dela. Com ele guardado, a Nota não emite outro MDF-e (nota.py)."""
	from rota.emissor import emissao

	doc.mdfe_transportadora = TRANSPORTADORA_FEZ_O_MDFE
	guardados = doc.mdfes_da_transportadora
	mdfe = next((m for m in guardados if chave and m.chave == chave), None)
	# O PDF sem chave legível e a chave digitada, um depois do outro, são o mesmo MDF-e; com descarga em mais de uma UF
	# há um MDF-e por UF, e juntar os dois mostraria o errado na fiscalização.
	uma_uf = len({g.destino["uf"] for g in doc.grupos()}) == 1
	metades = [m for m in guardados if (not m.chave if chave else not m.pdf)] if uma_uf else []
	mdfe = mdfe or (metades[0] if len(metades) == 1 else doc.append("mdfes_da_transportadora", {}))
	mdfe.chave = chave or mdfe.chave
	doc.save()  # com as permissões de quem pede; depois do CT-e, o validate só deixa mudar o que vai no MDF-e
	if xml or pdf:  # campos do sistema (permlevel 1), fora do salvar
		mdfe.db_set({k: v for k, v in (("xml", xml), ("pdf", pdf)) if v})
	return emissao.ler(doc.name)


def _arquivo(arquivo):
	try:
		conteudo = base64.b64decode((arquivo or "").split(",")[-1], validate=True)
	except binascii.Error, ValueError:
		conteudo = b""
	if not conteudo:
		frappe.throw(_("Não conseguimos ler o arquivo. Envie de novo."))
	if len(conteudo) > MAX_ARQUIVO:
		frappe.throw(_("O arquivo passa de 10 MB."))
	return conteudo


def _xml(conteudo):
	try:
		return etree.fromstring(conteudo, PARSER_SEGURO)
	except etree.XMLSyntaxError:
		frappe.throw(_("Este arquivo não é um XML nem um PDF. Envie o XML ou o PDF do CT-e da transportadora."))


def _chave_do_pdf(conteudo, modelo):
	pdf = isolado.abrir("textos", conteudo)
	if not pdf:
		frappe.throw(_("Não conseguimos abrir este PDF. Envie o arquivo de novo."))
	for texto in [re.sub(r"\s", "", pagina) for pagina in pdf["paginas"]]:
		for achado in re.finditer(f"(?=({CHAVE.pattern}))", texto):  # com sobreposição: a linha tem outros números
			if dfe.chave_valida(achado.group(1), modelo):
				return achado.group(1)
	return None


# --- adaptadores da distribuição do MDF-e (#75) ---


class SimuladoDistribuicao(adaptadores.Simulador):
	"""O mesmo falso dos testes e do Simulado. Acha, para cada Nota subcontratada do Emitente, um MDF-e da
	transportadora com o CT-e dela e a placa do veículo. shortcut: o MDF-e do simulador é resumido (emitente,
	placa e CT-e), sem assinatura nem protocolo; o de verdade vem como mdfeProc."""

	nome = "SEFAZ, busca do MDF-e"
	respostas = ("Achar o MDF-e da transportadora", "Nada achado", "Sem resposta")
	chave = "busca_mdfe_ativa"

	def buscar(self, emitente, cnpj):
		resposta = self.proxima_resposta()
		if resposta == "Sem resposta":
			raise SemResposta(cnpj)
		if resposta == "Nada achado":
			return [], "137 Nenhum documento localizado (simulado)"
		notas = frappe.get_list(
			"Nota", {"emitente": emitente, "subcontratacao": 1}, ["name", "cte_transportadora", "veiculo"],
		)  # fmt: skip
		entregas = frappe.get_list(
			"Entrega da Nota", {"parent": ["in", [n.name for n in notas]]}, ["parent", "descarga_uf", "cte_transportadora"], order_by="idx",
			parent_doctype="Nota",
		)  # fmt: skip
		viagens = []
		for n in notas:  # um MDF-e por UF de descarga, com um CT-e dela
			das_ufs = {e.descarga_uf: e.cte_transportadora for e in entregas if e.parent == n.name} or {None: n.cte_transportadora}
			viagens += [frappe._dict(n, name=f"{n.name}{uf or ''}", cte_transportadora=cte) for uf, cte in das_ufs.items() if cte]
		return [self._mdfe(v) for v in viagens], "138 Documento localizado (simulado)"

	def _mdfe(self, nota):
		cte = nota.cte_transportadora
		numero = zlib.crc32(nota.name.encode()) % 999_999_999 + 1
		agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
		chave = dfe.chave(UF_DO_CODIGO[cte[:2]], agora, cte[6:20], "58", 1, numero, zlib.crc32(cte.encode()) % 99_999_999)
		placa = frappe.db.get_value("Veiculo", nota.veiculo, "placa")
		return (
			f'<mdfeProc xmlns="{dfe.NS_MDFE}" versao="3.00"><MDFe><infMDFe versao="3.00" Id="MDFe{chave}">'
			f"<emit><CNPJ>{cte[6:20]}</CNPJ><xNome>TRANSPORTADORA SIMULADA</xNome></emit>"
			f"<infModal><rodo><veicTracao><placa>{placa}</placa></veicTracao></rodo></infModal>"
			f"<infDoc><infMunDescarga><infCTe><chCTe>{cte}</chCTe></infCTe></infMunDescarga></infDoc>"
			f"</infMDFe></MDFe></mdfeProc>"
		)


class DistribuicaoMDFe(AutorizadorMDFe):
	"""MDFeDistribuicaoDFe da SVRS (portal Mdfe/Servicos, conferido em 23/12/2026), com o A1 do Emitente."""

	nome = "SEFAZ, busca do MDF-e"
	# shortcut: método SOAP pela convenção (mdfeDistDFeInteresse), sem prova; o Testar confere o namespace no WSDL.
	servicos = {"distribuir": ("MDFeDistribuicaoDFe", "mdfeDistDFeInteresse"), "status": AutorizadorMDFe.servicos["status"]}
	retorno = {"distribuir": "retDistDFeInt", "status": AutorizadorMDFe.retorno["status"]}

	def buscar(self, emitente, cnpj):
		# shortcut: sem guardar o último NSU, a busca recomeça do zero (o governo devolve os últimos meses);
		# com muitas buscas, guardar o ultNSU por Emitente para não cair em consumo indevido.
		par = caminho.do(emitente).abrir("Distribuição do MDF-e")
		ultimo, achados, resposta = "0", [], ""
		for _pagina in range(PAGINAS):
			ret = self._enviar(MDFE, "distribuir", pedido_distribuicao(self.tp_amb, cnpj, ultimo), par)
			resposta = f"{self._texto(ret, 'cStat')} {self._texto(ret, 'xMotivo')}"
			ultimo, maximo, xmls = documentos_do_lote(ret)
			achados += xmls
			if not xmls or not ultimo or ultimo == maximo:
				break
		return achados, resposta
