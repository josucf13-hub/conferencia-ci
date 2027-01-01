"""A tabela do INSS e a do imposto de renda, lidas todo dia nas páginas oficiais: INSS e Receita não têm API delas
(procurado em 30/12/2026). Quem pergunta, relê e avisa é o rota.nucleo.fontes. Tabela nova passa a valer sozinha, na data que a
própria página diz, se as contas fecham e a mudança é do tamanho que costuma ser (decisão do Josué de 31/12/2026). A linha que
uma pessoa conferiu ou desativou nunca é trocada: abre um Alerta."""

import html
import re

import frappe
from frappe import _
from frappe.utils import flt, fmt_money, format_date, getdate, now_datetime

from rota.emissor.doctype.descontos_do_autonomo.descontos_do_autonomo import DOCTYPE
from rota.nucleo.fontes import SOZINHO, Fonte, NaoServe

INSS = "https://www.gov.br/inss/pt-br/direitos-e-deveres/inscricao-e-contribuicao/tabela-de-contribuicao-mensal"
IR = "https://www.gov.br/receitafederal/pt-br/assuntos/meu-imposto-de-renda/tabelas/{ano}"
MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
R = r"R\$ ?([\d.]+,\d\d)"
# Campo: (nome para a equipe, quanto pode cair, quanto pode subir). O teto do INSS subiu 4,8% em 2025 e 3,9% em 2026 (Portarias
# Interministeriais MPS/MF 6/2025 e 13/2026) e não cai. O resto só muda por lei: até 30% o app aceita, acima disso é com gente.
CAMPOS = {
	"teto_inss": ("Teto do INSS", 0, 0.15),
	"desconto_simplificado": ("Desconto simplificado", 0.3, 0.3),
	"ir_zero_ate": ("Imposto zero até", 0.3, 0.3),
	"reducao_ate": ("Redução do imposto até", 0.3, 0.3),
	"reducao_parcela": ("Parcela da redução", 0.3, 0.3),
	"reducao_fator": ("Fator da redução", 0.3, 0.3),
}
CENTAVOS = 0.02  # o arredondamento que as próprias tabelas trazem


def gravar(lido, url):
	"""Põe a tabela lida para valer a partir da vigência dela. Devolve o que mudou, de quanto para quanto."""
	inicio, valores = getdate(lido["inicio"]), {c: v for c, v in lido.items() if c not in ("inicio", "trecho")}
	ultima = frappe.get_last_doc(DOCTYPE, {"desativada": 0}, order_by="inicio_vigencia desc")
	mudancas = _mudancas(ultima, valores)
	if not mudancas or inicio < ultima.inicio_vigencia:
		return ""  # a página ainda mostra a tabela que já vale, ou uma mais antiga
	_plausivel(ultima, valores)
	if inicio == ultima.inicio_vigencia:
		if ultima.conferido_em:
			raise NaoServe(_("a página oficial está diferente da tabela de {0}, que uma pessoa conferiu").format(format_date(inicio)))
		linha = ultima
	elif frappe.db.exists(DOCTYPE, {"inicio_vigencia": inicio}):
		raise NaoServe(_("uma pessoa voltou à anterior e desativou a tabela de {0}; a página oficial tem outra").format(format_date(inicio)))
	else:
		linha = frappe.copy_doc(ultima)
		linha.update({"inicio_vigencia": inicio, "conferido_em": None, "fonte": "", "lido": ""})
	linha.update(valores)
	linha.atualizado_pelo_app_em = now_datetime()
	linha.fonte = f"{linha.fonte}\n{url}".strip()
	linha.lido = f"{linha.lido or ''}\n\n{lido['trecho']}".strip()
	linha.save()
	return _("vale desde {0}").format(format_date(inicio)) + "\n" + "\n".join(mudancas)


def _planos(faixas):
	"""As faixas como {nome: valor}, para comparar e contar a mudança."""
	planos = {}
	for n, faixa in enumerate(faixas, 1):
		for campo, nome in (("ate", _("até")), ("aliquota", _("alíquota")), ("deducao", _("parcela a deduzir"))):
			planos[_("Faixa {0}, {1}").format(n, nome)] = flt(faixa[campo])
	return planos


def _mudancas(linha, valores):
	pares = [(_(CAMPOS[c][0]), flt(linha.get(c)), flt(valores[c])) for c in CAMPOS if c in valores]
	if "faixas" in valores:
		antes, agora = _planos([f.as_dict() for f in linha.faixas]), _planos(valores["faixas"])
		pares += [(nome, antes.get(nome, 0), agora.get(nome, 0)) for nome in sorted({*antes, *agora})]
	return [_("{0}: de {1} para {2}").format(nome, _br(a), _br(b)) for nome, a, b in pares if abs(a - b) > 0.0000001]


def _br(valor):
	return fmt_money(valor, 6 if abs(valor) < 1 else 2)


def _plausivel(anterior, valores):
	for campo, (nome, queda, alta) in CAMPOS.items():
		if campo not in valores:
			continue
		antes, agora = flt(anterior.get(campo)), flt(valores[campo])
		if not antes * (1 - queda) <= agora <= antes * (1 + alta):
			raise NaoServe(_("{0} foi de {1} para {2}, mais do que o app aceita sozinho").format(_(nome), _br(antes), _br(agora)))
	if "faixas" not in valores:
		return
	faixas = valores["faixas"]
	if [f["aliquota"] for f in faixas] != [flt(f.aliquota) for f in anterior.faixas]:
		raise NaoServe(_("as alíquotas mudaram, e isso o app não aceita sozinho"))
	for n in range(1, len(faixas)):
		de_baixo, desta = faixas[n - 1], faixas[n]
		# No limite entre duas faixas o imposto é o mesmo dos dois lados: é assim que a Receita faz a parcela a deduzir.
		certa = de_baixo["deducao"] + de_baixo["ate"] * (desta["aliquota"] - de_baixo["aliquota"]) / 100
		if abs(certa - desta["deducao"]) > CENTAVOS:
			raise NaoServe(_("a parcela a deduzir da faixa {0} não fecha: {1}, e a conta dá {2}").format(n + 1, _br(desta["deducao"]), _br(certa)))
	# A redução zera o imposto de quem ganha até o limite de isenção e acaba sozinha no segundo limite.
	zero = valores["ir_zero_ate"]
	base = zero - valores["desconto_simplificado"]
	faixa = next(f for f in faixas if not f["ate"] or base <= f["ate"])
	devido = base * faixa["aliquota"] / 100 - faixa["deducao"]
	no_zero = valores["reducao_parcela"] - valores["reducao_fator"] * zero
	no_fim = valores["reducao_parcela"] - valores["reducao_fator"] * valores["reducao_ate"]
	if abs(devido - no_zero) > CENTAVOS or abs(no_fim) > CENTAVOS:
		raise NaoServe(_("a redução do imposto não fecha com a tabela"))


def _pagina(corpo):
	texto = re.sub(r"(?s)<(script|style).*?</\1>", " ", corpo.decode("utf-8"))
	return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", texto)))


def ler_inss(corpo):
	texto = _pagina(corpo)
	teto = _achar(rf"Contribuinte Individual.{{0,400}}?até {R} 20%", texto, "o teto do INSS")
	return {"inicio": _inicio(r"COMPETÊNCIA (\w+) DE (\d{4})", texto), "teto_inss": _valor(teto[1]), "trecho": teto[0]}


def ler_ir(corpo):
	texto = _pagina(corpo)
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
		"reducao_fator": _valor(parcela[3]), "trecho": mensal[0],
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


FONTES = [
	Fonte(
		"INSS do autônomo", INSS, SOZINHO, 1, "Muda em janeiro, com data incerta: em 2026 a portaria saiu no dia 12.",
		ler=ler_inss, gravar=lambda lido: gravar(lido, INSS), dinheiro=True,
	),
	Fonte(
		"Imposto de renda do autônomo", IR, SOZINHO, 1, "Muda por lei ou medida provisória, sem data marcada, e a página do ano novo demora.",
		ler=ler_ir, gravar=lambda lido: gravar(lido, IR.format(ano=getdate().year)), dinheiro=True, pode_faltar=True,
	),
]  # fmt: skip
