"""O que o app não muda sozinho, mas a equipe precisa saber no dia: nota técnica, XSD, endereço da SEFAZ, página do passo a passo
de cada estado e raiz nova da ICP-Brasil. Aqui só se lê e se avisa; quem lê, espera e junta tudo num Alerta é o rota.nucleo.fontes.
Páginas lidas em 31/12/2026."""

import hashlib
import html
import json
import re
from functools import partial

from frappe import _

from rota.emissor import autorizadores, liberacao
from rota.nucleo.fontes import AVISO, Fonte, NaoServe

SVRS = "https://dfe-portal.svrs.rs.gov.br"
CTE = "https://www.cte.fazenda.gov.br/portal"
NFSE = "https://www.gov.br/nfse/++api++/pt-br/biblioteca/documentacao-tecnica/@search"
ITI = "https://www.gov.br/iti/pt-br/assuntos/repositorio/repositorio-ac-raiz"
RAIZ = r'href="(https?://acraiz\.icpbrasil\.gov\.br/credenciadas/RAIZ/[^"]+\.crt)"'
# Sites que o app não lê (31/12/2026): AP e PR recusam programa, o certificado do CE não fecha a cadeia, e MA e RJ não entregam o
# texto sem navegador.
SO_COM_GENTE = ("AP", "CE", "MA", "PR", "RJ")
DE_OUTROS = re.compile(r"\b(BP-?e|NF3-?e|NFCom|DC-?e|NFC-?e|NFAg|NFGas)\b", re.I)


def _limpo(trecho):
	return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", trecho))).strip()


def _lista(padrao, corpo):
	"""Os títulos da página, com a data quando ela traz. Título só de documento que o app não emite fica fora."""
	achados = re.finditer(padrao, corpo.decode("utf-8"))
	itens = [" ".join(_limpo(x) for x in achado.groups()) for achado in achados]
	itens = list(dict.fromkeys(i for i in itens if not DE_OUTROS.search(i) or re.search(r"\b(CT-?e|MDF-?e)\b", i, re.I)))
	if not itens:
		raise NaoServe(_("a página abriu, mas a lista não veio"))
	return itens


NOTAS = partial(_lista, r'(?s)class="tituloConteudo">(.*?)</span>')
INFORMES = partial(_lista, r'(?s)<a name="\d+"></a>\s*<p>(.*?)</p>')
DA_SVRS = partial(_lista, r'(?s)datetime="\s*([\d/]+)\s*">.*?__titulo">(.*?)</h2>')
RAIZES = partial(_lista, RAIZ)


def ler_nfse(corpo):
	"""Os arquivos da documentação da NFS-e nacional: a troca de um arquivo muda a data dele."""
	achados = json.loads(corpo)
	itens = [f"{i['title']} ({i['modified'][:10]})" for i in achados["items"] if i["@type"] == "File"]
	if not itens or len(achados["items"]) < achados["items_total"]:
		raise NaoServe(_("a lista de arquivos da NFS-e não veio inteira"))
	return sorted(itens)


def ler_enderecos(corpo):
	return sorted(set(re.findall(r"https?://[^\s\"'<>]+", html.unescape(corpo.decode("utf-8")))))


def comparar_enderecos(siglas, da_pagina):
	"""Os endereços que o app usa e a página oficial não mostra mais."""
	faltam = []
	for sigla in siglas:
		servico = "MDFeRecepcaoSinc" if sigla == autorizadores.MDFE else "CTeRecepcaoSincV4"
		for modelo in autorizadores.TABELA[sigla][4:6]:
			endereco = modelo.format(servico=servico)
			if endereco.lower() not in {e.lower() for e in da_pagina}:
				faltam.append(f"{sigla}: {endereco}")
	return "\n".join([_("a página oficial não traz mais o endereço que o app usa"), *faltam]) if faltam else ""


def ler_passo(corpo):
	"""Só a assinatura do texto: o que mudou, quem lê é a pessoa."""
	if corpo[:4] == b"%PDF":
		return [hashlib.sha256(corpo).hexdigest()]
	texto = _limpo(re.sub(r"(?s)<(script|style|noscript).*?</\1>|<!--.*?-->", " ", corpo.decode("utf-8", "replace")))
	if not re.search(r"CT-?e\b|conhecimento de transporte", texto, re.I):
		raise NaoServe(_("a página abriu sem o texto do CT-e"))
	return [hashlib.sha256(texto.encode()).hexdigest()]


def _passo(uf):
	url, _passos = liberacao.CONFERIDAS[uf]
	olhar = _("abra a página e confira o passo a passo que o app mostra")
	return Fonte(
		f"Passo a passo do CT-e: {uf}", url, AVISO, 30, "A SEFAZ muda o caminho do credenciamento sem data marcada.",
		ler=None if uf in SO_COM_GENTE else ler_passo, mudanca=olhar, pedido=olhar,
	)  # fmt: skip


FONTES = [
	Fonte("Notas técnicas do CT-e", f"{CTE}/listaConteudo.aspx?tipoConteudo=Y0nErnoZpsg=", AVISO, 1, "Em dezembro de 2026 saíram três levas.", ler=NOTAS),
	Fonte("Avisos do portal do CT-e", f"{CTE}/informe.aspx?ehCTG=false", AVISO, 1, "Traz atos com data para valer.", ler=INFORMES),
	Fonte("Avisos da SVRS", f"{SVRS}/Dfe/Avisos", AVISO, 1, "Traz as datas em que cada regra entra na homologação e na produção.", ler=DA_SVRS),
	Fonte("XSD e manuais do CT-e", f"{SVRS}/CTE/Documentos", AVISO, 1, "O XSD sai perto da nota técnica.", ler=DA_SVRS),
	Fonte("XSD e manuais do MDF-e", f"{SVRS}/MDFE/Documentos", AVISO, 1, "O XSD sai perto da nota técnica.", ler=DA_SVRS),
	Fonte(
		"Documentação da NFS-e nacional", f"{NFSE}?sort_on=modified&sort_order=descending&metadata_fields=modified&b_size=500", AVISO, 1,
		"Em dezembro de 2026 o leiaute e os manuais foram trocados várias vezes.", ler=ler_nfse,
	),
	Fonte(
		"Endereços do CT-e", f"{SVRS}/CTE/Servicos", AVISO, 7, "Endereço muda com aviso de semanas.", ler=ler_enderecos,
		gravar=partial(comparar_enderecos, [s for s in autorizadores.TABELA if s != autorizadores.MDFE]),
	),
	Fonte(
		"Endereços do MDF-e", f"{SVRS}/MDFE/Servicos", AVISO, 7, "Endereço muda com aviso de semanas.", ler=ler_enderecos,
		gravar=partial(comparar_enderecos, [autorizadores.MDFE]),
	),
	Fonte("Raízes da ICP-Brasil", ITI, AVISO, 7, "Raiz nova é rara, e o app nunca confia nela sozinho.", ler=RAIZES),
	Fonte(
		"Regras do CIOT na ANTT", "https://www.gov.br/antt/pt-br/assuntos/cargas/ciot-para-todos-1", AVISO, 30, "O leiaute do CIOT muda poucas vezes por ano.",
		pedido="abra a página e veja se há versão nova do leiaute do CIOT: o site não deixa o app ler",
	),
	*(_passo(uf) for uf in liberacao.CONFERIDAS),
]  # fmt: skip
