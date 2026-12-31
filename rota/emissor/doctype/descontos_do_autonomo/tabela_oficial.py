"""A tabela do INSS e a do imposto de renda, lidas todo dia nas páginas oficiais: INSS e Receita não têm API delas
(procurado em 30/12/2026). Tabela nova vira uma linha de Descontos do autônomo, sem "Conferido em", e entra na lista do que
conferir. Página fora do ar, que mudou de forma ou com valor estranho não muda nada: abre um Alerta para a equipe.
Nenhum dado sai daqui: são duas leituras de página pública."""

import html
import re

import frappe
import requests
from frappe import _
from frappe.utils import flt, getdate, today

from rota.emissor.doctype.descontos_do_autonomo.descontos_do_autonomo import DOCTYPE
from rota.nucleo import alertas

INSS = "https://www.gov.br/inss/pt-br/direitos-e-deveres/inscricao-e-contribuicao/tabela-de-contribuicao-mensal"
IR = "https://www.gov.br/receitafederal/pt-br/assuntos/meu-imposto-de-renda/tabelas/{0}"
ALVO = "Tabela do INSS e do imposto de renda"
MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
R = r"R\$ ?([\d.]+,\d\d)"
NUMEROS = ("teto_inss", "desconto_simplificado", "ir_zero_ate", "reducao_ate", "reducao_parcela", "reducao_fator")


def conferir():
	"""Job diário."""
	try:
		_conferir()
	except Exception as erro:
		return alertas.abrir(ALVO, _("Não consegui ler a tabela oficial: {0}").format(str(erro)))
	alertas.fechar(ALVO)


def _conferir():
	ultima = frappe.get_last_doc(DOCTYPE, order_by="inicio_vigencia desc")
	inss, ir = ler_inss(_baixar(INSS)), None
	link = IR.format(getdate(today()).year)
	pagina = _baixar(link)
	if pagina:  # a do ano novo demora a sair; até lá vale a anterior
		ir = ler_ir(pagina)
	novas = [t for t in (inss, ir) if t and t["inicio"] >= ultima.inicio_vigencia]
	valores = {c: v for t in novas for c, v in t.items() if c != "inicio"}
	if not _mudou(ultima, valores):
		return
	inicio = max(t["inicio"] for t in novas)
	if not flt(ultima.teto_inss) <= valores.get("teto_inss", ultima.teto_inss) <= flt(ultima.teto_inss) * 1.25:
		raise ValueError(_("o teto do INSS veio {0}, longe do anterior").format(valores["teto_inss"]))
	if inicio == ultima.inicio_vigencia:
		if ultima.conferido_em:
			raise ValueError(_("a página oficial está diferente da tabela já conferida de {0}").format(inicio))
		linha = ultima
	else:
		linha = frappe.copy_doc(ultima)
		linha.inicio_vigencia, linha.conferido_em = inicio, None
		linha.fonte = f"{ultima.fonte}\n" + _("Lida pelo app em {0}: {1} e {2}").format(today(), INSS, link)
	linha.update(valores)
	linha.save()


def _mudou(linha, valores):
	if any(abs(flt(linha.get(c)) - flt(valores[c])) > 0.0000001 for c in NUMEROS if c in valores):
		return True
	faixas = [(flt(f.ate), flt(f.aliquota), flt(f.deducao)) for f in linha.faixas]
	return "faixas" in valores and faixas != [(f["ate"], f["aliquota"], f["deducao"]) for f in valores["faixas"]]


def _baixar(url):
	"""O texto da página, ou None se ela não existe (404)."""
	resposta = requests.get(url, timeout=30)
	if resposta.status_code == 404:
		return None
	resposta.raise_for_status()
	texto = re.sub(r"(?s)<(script|style).*?</\1>", " ", resposta.text)
	return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", texto)))


def ler_inss(texto):
	teto = _achar(rf"Contribuinte Individual.{{0,400}}?até {R} 20%", texto, "o teto do INSS")
	return {"inicio": _inicio(r"COMPETÊNCIA (\w+) DE (\d{4})", texto), "teto_inss": _valor(teto[1])}


def ler_ir(texto):
	mensal = _achar(r"Tabela de Incidência Mensal(.+?)Tabela de Redução Mensal(.+?)Incidência Anual", texto, "a tabela mensal")
	tabela, reducao = mensal[1], mensal[2]
	faixas = [{"ate": _valor(_achar(rf"Até {R} - -", tabela, "a faixa isenta")[1]), "aliquota": 0.0, "deducao": 0.0}]
	for ate, aliquota, deducao in re.findall(rf"De R\$ ?[\d.,]+ até {R} ([\d,]+)% {R}", tabela):
		faixas.append({"ate": _valor(ate), "aliquota": _valor(aliquota), "deducao": _valor(deducao)})
	ultima = _achar(rf"Acima de {R} ([\d,]+)% {R}", tabela, "a última faixa")
	if len(faixas) < 2 or _valor(ultima[1]) != faixas[-1]["ate"]:
		raise ValueError(_("as faixas do imposto de renda não fecham"))
	faixas.append({"ate": 0.0, "aliquota": _valor(ultima[2]), "deducao": _valor(ultima[3])})
	zero = _achar(rf"até {R} até R\$ ?[\d.,]+ de modo que o imposto devido seja zero", reducao, "a faixa de imposto zero")
	parcela = _achar(rf"até {R} {R} - \(([\d,]+) x", reducao, "a redução do imposto")
	return {
		"inicio": _inicio(r"A partir (?:de )?(\w+) de (\d{4})", tabela),
		"faixas": faixas,
		"desconto_simplificado": _valor(_achar(rf"desconto simplificado: {R}", tabela, "o desconto simplificado")[1]),
		"ir_zero_ate": _valor(zero[1]), "reducao_ate": _valor(parcela[1]), "reducao_parcela": _valor(parcela[2]),
		"reducao_fator": _valor(parcela[3]),
	}  # fmt: skip


def _achar(padrao, texto, o_que):
	achado = re.search(padrao, texto or "", re.S)
	if not achado:
		raise ValueError(_("não achei {0} na página").format(o_que))
	return achado


def _inicio(padrao, texto):
	mes, ano = _achar(padrao, texto, _("o início da vigência")).groups()
	if mes.lower() not in MESES:
		raise ValueError(_("não entendi o mês {0}").format(mes))
	return getdate(f"{ano}-{MESES.index(mes.lower()) + 1:02d}-01")


def _valor(texto):
	return float(texto.replace(".", "").replace(",", "."))
