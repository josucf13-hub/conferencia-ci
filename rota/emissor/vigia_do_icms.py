"""O ICMS do frete dentro do estado, vigiado na própria lei. O app lê só o trecho que fixa a alíquota e compara com a linha
interna da tabela; se a lei trouxer outro número, a equipe recebe o antes e o depois, e uma pessoa aprova num toque no Desk
(ordem de 31/12/2026). Nos outros estados o site barra programa, ou publica um arquivo novo em outro endereço a cada mudança,
e vigiar o antigo daria um falso "em dia": uma pessoa confere todo mês, com a ajuda da tabela nacional, que é antiga em
vários deles e por isso nunca serve de valor."""

import html
import re
from functools import partial

import frappe
import pypdfium2 as pdfium
from frappe import _
from frappe.utils import add_days, flt, format_date, getdate, today

from rota.emissor.liberacao import UFS
from rota.nucleo import alertas, formatos
from rota.nucleo.fontes import AVISO, PESSOA, Fonte, NaoServe

DOCTYPE = "Aliquota de ICMS"
DIFAL = "https://dfe-portal.svrs.rs.gov.br/Difal/Aliquotas"
VENCENDO = "Regras de ICMS que vencem"
N = r"(?P<n>\d{1,2}(?:,\d+)?) ?%(?: \([^)]*\))?"
EXTENSO = {"doze": 12, "dezessete": 17, "dezoito": 18, "dezenove": 19, "vinte": 20}  # o Paraná escreve só por extenso
# UF: (endereço, trecho que fixa a alíquota do frete interno). Vale a primeira ocorrência: as redações antigas vêm depois.
LEIS = {
	"BA": ("https://mbusca.sefaz.ba.gov.br/DITRI/leis/leis_estaduais/legest_1996_7014_icmscomnotas.pdf",
		rf"Art\. 15\. As alíquotas do ICMS são as seguintes: I – {N}"),
	"GO": ("https://appasp.economia.go.gov.br/legislacao/arquivos/Rcte/RCTE.htm",
		rf"I - {N}, na operação e na prestação internas, observado o disposto no § 1º deste artigo;"),
	"MG": ("https://www.almg.gov.br/legislacao-mineira/texto/LEI/6763/1975/",
		rf"d - {N}: \([^)]*\) d\.1 - nas operações e nas prestações não especificadas[^;]*;"),
	"PE": ("https://www.sefaz.pe.gov.br/Legislacao/Tributaria/Documents/legislacao/Leis_Tributarias/2016/Lei15730_2016.htm",
		rf"VII - {N}, nas demais hipóteses não relacionadas[^;]*;"),
	"PI": ("https://portaldalegislacao.sefaz.pi.gov.br/Arquivos/ARQUIVOS_CHRONUS/ARQUIVO_PRINCIPAL_LEGISLACAO/1400/"
		"Decreto_n_21.866_2023_-_REGULAMENTO_DO_ICMS_DO_ESTADO_DO_PIAUI.pdf",
		rf"c\) {N} nas operações e prestações internas com mercadorias e serviços não relacionados[^;]*;"),
	"PR": ("https://www.legislacao.pr.gov.br/legislacao/listarAtosAno.do?action=exibirImpressao&codAto=278020",
		r"II - alíquota de (?P<n>[a-zê ]+?) por cento nas prestações de serviço de transporte intermunicipal"),
	"RO": ("https://legislacao.sefin.ro.gov.br/documentos/3686", rf"e\) {N} nos demais casos;(?: \(NR[^)]*\))?"),
	"RS": ("https://legislacao.sefaz.rs.gov.br/Site/DocumentView.aspx?inpKey=109362&inpCodDispositive=0", rf"II - {N}, nos serviços de transporte;"),
	"SC": ("https://legislacao.sef.sc.gov.br/legtrib_internet/html/regulamentos/icms/ricms_01_00.htm",
		rf"I - {N}, salvo quanto às mercadorias e serviços relacionados[^;]*;"),
	"SP": ("https://legislacao.fazenda.sp.gov.br/Paginas/art052.aspx",
		rf"Artigo 54 - Aplica-se a alíquota de {N}.{{0,900}}?I - serviços de transporte;"),
}  # fmt: skip


def texto_da_lei(corpo):
	if corpo[:4] == b"%PDF":
		documento = pdfium.PdfDocument(corpo)
		try:
			texto = " ".join(pagina.get_textpage().get_text_range() for pagina in documento)
		finally:
			documento.close()
	else:
		try:
			texto = corpo.decode("utf-8")
		except UnicodeDecodeError:
			texto = corpo.decode("cp1252", "replace")
		texto = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>|<!--.*?-->", " ", texto)))
	return re.sub(r"\s+", " ", texto)


def ler_lei(padrao, corpo):
	achado = re.search(padrao, texto_da_lei(corpo))
	if not achado:
		raise NaoServe(_("não achei na lei o trecho da alíquota do frete"))
	numero = EXTENSO.get(achado["n"]) or flt(achado["n"].replace(",", "."))
	if not 7 <= numero <= 30:
		raise NaoServe(_("a lei trouxe uma alíquota fora do comum: {0}").format(achado["n"]))
	return {"aliquota": numero, "trecho": achado[0][-600:]}


def _linha_interna(uf):
	"""A linha do frete dentro do estado: a mais nova que o contador fechou (com CST), ou a que ainda espera por ele."""
	linhas = frappe.get_list(
		DOCTYPE, {"uf_inicio": uf, "tipo_servico": "Normal", "uf_fim": ["in", (None, "", uf)]}, ["name", "cst"], order_by="inicio_vigencia desc"
	)
	return frappe.get_doc(DOCTYPE, next((l.name for l in linhas if l.cst), linhas[0].name)) if linhas else None


def comparar(uf, lido):
	"""O antes e o depois, ou vazio. Linha sem alíquota é isenta ou diferida por escolha do contador: não se compara."""
	linha = _linha_interna(uf)
	if not linha or not linha.aliquota or flt(linha.aliquota, 2) == flt(lido["aliquota"], 2):
		return ""
	return _("alíquota do frete dentro do estado: de {0} para {1}. A lei diz: {2}").format(
		formatos.percentual(linha.aliquota), formatos.percentual(lido["aliquota"]), lido["trecho"]
	)


def aprovar(uf, lido, inicio):
	"""A linha de hoje termina na véspera e a nova começa em `inicio`: a Nota da véspera continua com a regra dela."""
	linha = _linha_interna(uf)
	fonte = LEIS[uf][0]
	if not linha.cst:
		linha.update({"aliquota": lido["aliquota"], "fonte": fonte}).save()
		return
	if linha.codigo_beneficio:
		frappe.throw(_("A linha de {0} tem código de benefício, com percentual calculado pela alíquota antiga. Peça ao contador a linha nova.").format(uf))
	if inicio <= getdate(linha.inicio_vigencia):
		frappe.throw(_("A linha de hoje começou em {0}. A nova precisa começar depois.").format(format_date(linha.inicio_vigencia)))
	nova = frappe.copy_doc(linha).update({"aliquota": lido["aliquota"], "inicio_vigencia": inicio, "fim_vigencia": None, "fonte": fonte})
	linha.update({"fim_vigencia": add_days(inicio, -1)}).save()
	nova.insert()


def ler_tabela_nacional(corpo):
	"""A alíquota geral e a do transporte de cada estado, com a data que a tabela diz. Só para notar quando uma muda."""
	texto = re.sub(r"(?s)<(script|style).*?</\1>", " ", corpo.decode("utf-8", "replace"))
	texto = re.sub(r"(\| ?)+", "|", re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "|", texto))))
	partes = re.split(r"\|([^|]+)\|Mercadoria\|", texto)
	if len(partes) != 2 * 27 + 1:
		raise NaoServe(_("a tabela nacional não trouxe os 27 estados"))
	linhas = []
	for estado, trecho in zip(partes[1::2], partes[2::2]):
		itens = re.findall(r"(?:^|\|)([^|]+)\|NCM/SH.*?\|Alíquota interna\|([^|]+)\|.*?Data da atualização\|([\d/]+)", trecho)
		for n, (nome, aliquota, data) in enumerate(itens):
			if not n or re.search(r"(?i)(serviço|prestaç)[^|]{0,60}transporte", nome):
				linhas.append(f"{estado}, {nome.strip()[:120]}: {aliquota} ({data})")
	return linhas


def avisar_vencimentos():
	"""Todo dia: a regra que vence em 30 dias, ou já venceu, e ainda não tem outra no lugar."""
	limite = getdate(add_days(today(), 30))
	linhas = []
	for l in frappe.get_list(DOCTYPE, {"cst": ["is", "set"]}, ["uf_inicio", "uf_fim", "tipo_servico", "inicio_vigencia", "fim_vigencia"]):
		linhas.append((_("Alíquota de ICMS de {0} ({1})").format(" para ".join(uf for uf in (l.uf_inicio, l.uf_fim) if uf), l.tipo_servico), l.inicio_vigencia, l.fim_vigencia))
	for l in frappe.get_list("ICMS do Autonomo", fields=["uf", "inicio_vigencia", "fim_vigencia", "isencao_interna", "isencao_fim"]):
		linhas.append((_("ICMS do autônomo em {0}").format(l.uf), l.inicio_vigencia, l.fim_vigencia))
		linhas.append((_("Isenção do autônomo em {0}").format(l.uf), l.inicio_vigencia, l.isencao_fim if l.isencao_interna else None))
	ultimas = {}
	for nome, inicio, fim in sorted(linhas, key=lambda x: x[1]):
		ultimas[nome] = fim
	vencendo = [
		(_("{0}: venceu em {1}") if fim < getdate(today()) else _("{0}: vence em {1}")).format(nome, format_date(fim))
		for nome, fim in sorted(ultimas.items())
		if fim and fim <= limite
	]
	if not vencendo:
		return alertas.fechar(VENCENDO)
	texto = "\n".join(vencendo)
	antes = frappe.db.get_value("Alerta", {"alvo": VENCENDO, "resolvido_em": ["is", "not set"]}, "motivo")
	alertas.abrir(VENCENDO, texto, de_novo=texto != antes)


def _na_virada(dia):
	"""Lei de alíquota sai no fim do ano para valer no seguinte."""
	return dia.month in (12, 1)


FONTES = [
	*(
		Fonte(
			f"ICMS do frete: {uf}", url, PESSOA, 7, "Diária em dezembro e janeiro, quando os estados mudam a alíquota.",
			ler=partial(ler_lei, trecho), gravar=partial(comparar, uf), aprovar=partial(aprovar, uf), perto=_na_virada,
		)
		for uf, (url, trecho) in LEIS.items()
	),
	Fonte(
		"ICMS do frete: outros estados", DIFAL, AVISO, 30, "A lei destes estados não se lê por programa.",
		pedido="confira na Fazenda a alíquota do frete dentro de " + ", ".join(uf for uf in UFS if uf not in LEIS) + " e toque em Já vi",
	),
	Fonte(
		"ICMS: tabela nacional", DIFAL, AVISO, 7, "Avisa dos estados cuja lei o app não consegue ler. É antiga em vários deles.",
		ler=ler_tabela_nacional, perto=_na_virada,
	),
]  # fmt: skip
