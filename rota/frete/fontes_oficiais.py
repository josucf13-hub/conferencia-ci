"""As fontes oficiais do Frete (`rota_fontes_oficiais`): piso da ANTT, valor da Estadia e pontos de CEP. Quem baixa, lê de
novo, avisa e guarda é `rota.nucleo.fontes`.

O piso muda por ato de número novo: Resolução (janeiro e julho) ou Portaria SUROC (diesel). O ANTTlegis tem uma lista de cada
um, em endereço fixo. O app abre o ato mais novo que cita a Resolução 5.867 e traz a Tabela A. Não lê a 5.867 "compilada":
em 31/12/2026 ela ainda mostrava a tabela de julho. A tabela nova vale sozinha (decisão do Josué de 31/12/2026) só com
todas as travas: as mesmas linhas de antes, mudança do tamanho usual, início dito pelo ato, a conta do piso batendo e duas
leituras iguais. Falhou uma, segue a tabela anterior e a equipe é avisada.
"""

import html
import json
import re
from functools import partial
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate, today

from rota.emissor.suspensao import dias_uteis
from rota.frete import piso
from rota.nucleo import formatos
from rota.nucleo.fontes import AVISO, SOZINHO, Fonte, NaoServe, baixar

ANTT = "https://anttlegis.antt.gov.br/action/ActionDatalegis.php"
LISTA = ANTT + "?acao=abrirResenhaAnoData&cod_modulo=161&cod_menu={}"
ATO = re.compile(
	r'acao=abrirTextoAto[^"]*?&tipo=(?P<tipo>\w+)&numeroAto=(?P<numero>\d+)&seqAto=(?P<seq>\w+)&valorAno=(?P<ano>\d{4})&orgao=(?P<orgao>[\w/]+)'
	r'[^>]*>.{0,200}?title="(?P<situacao>[^"]*)".{0,400}?</strong>.{0,60}?<p>(?P<ementa>.*?)</p>',
	re.S,
)
NOMES = {"RES": "Resolução ANTT", "POR": "Portaria SUROC"}
A_ENTRAR = "A Entrar em Vigor"
EIXOS = (2, 3, 4, 5, 6, 7, 9)
# De janeiro a dezembro de 2026, um ato só mudou o CCD em até 6,4% e o CC em até 3,5% (5 atos, lidos no ANTTlegis).
MUDANCA_MAXIMA = 0.15
EXEMPLO = ("Carga Geral", 6, 900)
IPEA = "https://api.github.com/repos/ipea/padronizacao_cnefe/releases/latest"


def ler_piso(corpo):
	"""O ato mais novo da lista que traz a Tabela A, e os mais novos que ele que mexem na 5.867 sem trazer a tabela."""
	atos = [m.groupdict() for m in ATO.finditer(corpo.decode("latin-1"))]
	if not atos:
		raise ValueError(_("a lista de atos veio vazia"))
	lido = {"ato": None, "sem_tabela": []}
	for ato in atos:
		if "5.867" not in ato["ementa"] or ato["situacao"].upper().startswith("REVOGAD"):
			continue
		nome = f"{NOMES[ato['tipo']]} {int(ato['numero']):,}/{ato['ano']}".replace(",", ".")
		# O link da própria lista abre a Portaria sem o texto; com este menu, os dois tipos vêm inteiros.
		endereco = f"{ANTT}?acao=abrirTextoAto&cod_modulo=623&cod_menu=9230&" + urlencode(
			{"tipo": ato["tipo"], "numeroAto": ato["numero"], "seqAto": ato["seq"], "valorAno": ato["ano"], "orgao": ato["orgao"]}
		)
		pagina = baixar(endereco)[0].decode("latin-1")
		texto = _limpo(pagina)
		publicado = re.search(r"D\.O\.U\., (\d\d)/(\d\d)/(\d{4})", texto)
		if not publicado:  # o ANTTlegis responde 200 também enquanto o ato "está sendo processado"
			raise NaoServe(_("{0} ainda está sem o texto no ANTTlegis").format(nome))
		if not (tabela := _tabela_a(pagina)):
			lido["sem_tabela"].append(nome)
			continue
		vigencia = re.search(r"entra(?:rá)? em vigor ([^.]{5,120})\.", texto)
		return {
			**lido, "ato": nome, "tabela": tabela, "publicado": "-".join(reversed(publicado.groups())),
			"vigencia": vigencia[1] if vigencia else "", "em_vigor": ato["situacao"] != A_ENTRAR,
		}  # fmt: skip
	return lido


def _limpo(pagina):
	texto = re.sub(r"(?s)<(script|style).*?</\1>", " ", pagina)
	return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", texto))).strip()


def _tabela_a(pagina):
	"""[[tipo de carga, eixos, CCD, CC]]. A célula vazia conta: três tipos de carga não têm todas as colunas de eixos."""
	inicio = pagina.rfind("TABELA A -")
	if inicio < 0:
		return []
	lidos, tipo = {}, None
	for linha in re.findall(r"(?is)<tr.*?</tr>", pagina[inicio : pagina.find("TABELA B -", inicio)]):
		celulas = [_limpo(c) for c in re.findall(r"(?s)<t[dh][^>]*>(.*?)</t[dh]>", linha)]
		n = next((n for n, c in enumerate(celulas) if c.startswith(("Deslocamento", "Carga e descarga"))), None)
		if n is None:
			continue
		tipo = (n and celulas[n - 1]) or tipo
		valores = celulas[n + 2 :]
		if len(valores) != len(EIXOS):
			raise ValueError(_("a linha de {0} veio com {1} colunas de eixos").format(tipo, len(valores)))
		for eixos, valor in zip(EIXOS, valores, strict=True):
			if re.fullmatch(r"[\d.]+,\d+", valor):
				lidos.setdefault((tipo, eixos), {})[celulas[n][0]] = flt(valor.replace(".", "").replace(",", "."))
	return [[t, eixos, v["D"], v["C"]] for (t, eixos), v in lidos.items()]


def gravar_piso(lido):
	avisos = [_("{0} mexe na Resolução 5.867 sem trazer a tabela do piso: leia o ato.").format(nome) for nome in lido["sem_tabela"]]
	if lido["ato"]:
		avisos += _gravar_tabela(lido)
	return "\n".join(avisos)


def _gravar_tabela(lido):
	nova = {_chave(t, eixos): (ccd, cc) for t, eixos, ccd, cc in lido["tabela"]}
	cadastrada = frappe.db.get_value(piso.TABELA, {"fonte": ["like", f"{lido['ato']} %"]}, ["name", "vigencia_inicio"], as_dict=True)
	if cadastrada:
		if _coeficientes(cadastrada.name) != nova:
			raise NaoServe(_("{0}: o ANTTlegis não bate com a Tabela do Piso cadastrada").format(lido["ato"]))
		if lido["em_vigor"] and getdate(cadastrada.vigencia_inicio) > getdate(today()):
			dia = formatos.data(cadastrada.vigencia_inicio)
			return [_("{0} já está em vigor no ANTTlegis, e a Tabela do Piso só começa em {1}: corrija o início.").format(lido["ato"], dia)]
		return []
	inicio, certo = _inicio(lido)
	anterior = piso.vigente(inicio)
	if not anterior or frappe.db.get_value(piso.TABELA, anterior, "ficticia"):
		raise NaoServe(_("{0}: falta a tabela oficial anterior para comparar").format(lido["ato"]))
	velha = _coeficientes(anterior)
	if velha.keys() != nova.keys():
		raise NaoServe(_("{0}: a tabela não tem os mesmos tipos de carga e eixos da anterior").format(lido["ato"]))
	for (t, eixos), valores in nova.items():
		if any(abs(depois / antes - 1) > MUDANCA_MAXIMA for antes, depois in zip(velha[t, eixos], valores, strict=True)):
			raise NaoServe(_("{0}: {1}, {2} eixos, mudou mais do que o app aceita sozinho").format(lido["ato"], t, eixos))
	tipos = {_chave(t, 0)[0]: t for t in frappe.get_meta("Coeficiente do Piso").get_options("tipo_carga").split("\n")}
	doc = frappe.get_doc({
		"doctype": piso.TABELA, "vigencia_inicio": inicio,
		"fonte": f"{lido['ato']} (DOU {formatos.data(lido['publicado'])}), Tabela A",
		"coeficientes": [{"tipo_carga": tipos[t], "eixos": eixos, "ccd": ccd, "cc": cc} for (t, eixos), (ccd, cc) in nova.items()],
	}).insert()  # fmt: skip
	tipo, eixos, km = EXEMPLO
	for (t, e), (ccd, cc) in nova.items():  # a conta de exemplo, com a tabela já gravada
		if abs(piso.calcular(tipos[t], e, km, doc.name).piso - (km * ccd + cc)) > 0.011:
			raise NaoServe(_("{0}: a conta do piso não bate com a tabela").format(lido["ato"]))
	antes, depois = (formatos.reais(piso.calcular(tipo, eixos, km, tabela).piso) for tabela in (anterior, doc.name))
	linhas = [
		_("{0}: piso novo a partir de {1}. {2}, {3} eixos, {4} km: de {5} para {6}.").format(lido["ato"], formatos.data(inicio), tipo, eixos, km, antes, depois)
	]
	if not certo:
		linhas.append(_("O ato vale \"{0}\" e não diz o dia: confira no ANTTlegis e, se for outro, corrija o início na Tabela do Piso.").format(lido["vigencia"]))
	if frappe.db.exists(piso.TABELA, {"vigencia_inicio": [">", inicio]}):
		linhas.append(_("Há outra tabela cadastrada que começa depois desta: confira qual das duas vale."))
	return linhas


def _chave(tipo, eixos):
	return re.sub(r"\W", "", tipo.lower()), eixos


def _coeficientes(tabela):
	linhas = frappe.db.get_values("Coeficiente do Piso", {"parent": tabela, "parenttype": piso.TABELA}, ["tipo_carga", "eixos", "ccd", "cc"])
	return {_chave(t, eixos): (flt(ccd), flt(cc)) for t, eixos, ccd, cc in linhas}


def _inicio(lido):
	"""(dia, se o ato deixa o dia certo). Em dias úteis, fica o dia mais tarde das contagens: até lá vale a tabela de antes."""
	frase, publicado = lido["vigencia"].lower(), getdate(lido["publicado"])
	if frase == "na data de sua publicação":
		return publicado, True
	if frase == "no dia seguinte ao de sua publicação":
		return add_days(publicado, 1), True
	if uteis := re.fullmatch(r"após decorridos (\d+)(?: \(\w+\))? dias úteis de sua publicação", frase):
		return add_days(dias_uteis(publicado, int(uteis[1])), 1), False
	raise NaoServe(_("{0}: o app não entendeu quando o ato entra em vigor: {1}").format(lido["ato"], lido["vigencia"] or "?"))


def ler_pontos(corpo):
	release = json.loads(corpo)
	return {"versao": release["tag_name"], "publicada_em": release["published_at"][:10]}


def comparar_pontos(lido):
	if frappe.db.get_single_value("Fonte dos Pontos", "versao") == lido["versao"]:
		return ""
	dia = formatos.data(lido["publicada_em"])
	return _("o Ipea publicou a versão {0} dos pontos de CEP em {1}: carregue pela receita de docs/rota-de-caminhao.md").format(lido["versao"], dia)


_piso = partial(Fonte, modo=SOZINHO, dias=1, ler=ler_piso, gravar=gravar_piso, dinheiro=True)
FONTES = [
	_piso("Piso do frete: Resoluções da ANTT", LISTA.format(7796), por_que="A revisão sai até 20 de janeiro e 20 de julho, e às vezes antes."),
	_piso("Piso do frete: Portarias SUROC", LISTA.format(7817), por_que="Sai quando o diesel varia, sem data marcada: três vezes em 2026."),
	Fonte(
		"Valor da Estadia", "https://www.gov.br/antt/pt-br/assuntos/cargas/carga-descarga", AVISO, 30, "A ANTT corrige pelo INPC uma vez por ano. Em 2026 foi em 14 de abril.",
		pedido="abra a página e veja se o valor por tonelada e hora mudou; se mudou, cadastre em Valor da Estadia: o site não deixa o app ler",
	),
	Fonte("Pontos de CEP do IBGE", IPEA, AVISO, 7, "O Ipea resume os endereços do Censo do IBGE e publica poucas versões por ano.", ler=ler_pontos, gravar=comparar_pontos),
]  # fmt: skip
