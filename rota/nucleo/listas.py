"""Bancos e NCM: as listas oficiais que a pessoa escolhe em vez de digitar. Quem confere e atualiza é o rota.nucleo.fontes.

Item que sai da lista fica inativo: não aparece mais para escolher e não mexe em Nota nem em cadastro antigo.
"""

import csv
import json
import re
import unicodedata

import frappe
from frappe import _
from frappe.utils import cint, getdate, now, today
from pypika.functions import Length

from rota.nucleo import municipios
from rota.nucleo.documentos import so_digitos
from rota.nucleo.fontes import AVISO, SOZINHO, Fonte, NaoServe

COLUNAS_DOS_BANCOS = ["ISPB", "Nome_Reduzido", "Número_Código", "Participa_da_Compe", "Acesso_Principal", "Nome_Extenso", "Início_da_Operação"]
# Abaixo disso o arquivo veio pela metade: em 31/12/2026 eram 463 bancos e 10.516 códigos NCM.
MINIMO_DE_BANCOS, MINIMO_DE_NCM = 300, 9000
QUEDA_MAXIMA = 0.1
# O que a DANFE escreve junto do nome da carga e não diz o que ela é: ligação, embalagem e unidade.
FORA_DA_BUSCA = set(
	"para com sem por dos das nos nas tipo produto produtos saco sacos saca sacas caixa caixas cxs fardo fardos pacote pacotes pct"
	" pallet pallets palete paletes unidade unidades und unid quilo quilos kgs tonelada toneladas ton litro litros lts granel".split()
)


def ler_bancos(corpo):
	"""O CSV dos participantes do STR, do Banco Central. Quem não tem código de banco (Selic, câmaras da B3) fica de fora."""
	linhas = list(csv.reader(corpo.decode("utf-8-sig").splitlines()))
	if not linhas or linhas[0] != COLUNAS_DOS_BANCOS or any(len(linha) != len(linhas[0]) for linha in linhas):
		raise NaoServe(_("as colunas do arquivo mudaram"))
	bancos = {
		codigo: {"nome": nome.strip(), "ispb": ispb}
		for ispb, _reduzido, codigo, _compe, _acesso, nome, _inicio in linhas[1:]
		if re.fullmatch(r"\d{3}", codigo)
	}
	return _completa(bancos, MINIMO_DE_BANCOS)


def ler_ncm(corpo):
	"""O JSON do Siscomex. Só os códigos de 8 números, com a descrição dos níveis de cima, porque sozinha ela diz "Outros"."""
	itens = {so_digitos(i["Codigo"]): i for i in json.loads(corpo)["Nomenclaturas"]}
	lista = {}
	for codigo, item in itens.items():
		if len(codigo) != 8:
			continue
		niveis = [itens[codigo[:n]] for n in (4, 5, 6, 7) if codigo[:n] in itens] + [item]
		fim = _data(item["Data_Fim"])
		lista[codigo] = {
			"descricao": " > ".join(_limpa(n["Descricao"]) for n in niveis), "inicio": _data(item["Data_Inicio"]),
			"fim": None if fim.startswith("9999") else fim,
		}  # fmt: skip
	return _completa(lista, MINIMO_DE_NCM)


def ler_cidades(corpo):
	"""A lista do IBGE como {código: "Nome (UF)"}. O app leva a dele (municipios.csv), para funcionar sem internet."""
	return _completa({str(c["municipio-id"]): f"{c['municipio-nome']} ({c['UF-sigla']})" for c in json.loads(corpo)}, len(municipios.todos()) - 50)


def comparar_cidades(lidas):
	"""O que mudou contra a lista do app. Só avisa: cidade nova vai numa versão nova."""
	do_app = municipios.todos()
	linhas = [f"{c} {nome}" for c, nome in lidas.items() if do_app.get(c) != nome] + [f"{c} saiu" for c in do_app if c not in lidas]
	return "\n".join([_("a lista do IBGE está diferente da do app"), *linhas[:10]]) if linhas else ""


def _completa(lista, minimo):
	if len(lista) < minimo:
		raise NaoServe(_("vieram só {0} itens").format(len(lista)))
	return lista


def _limpa(descricao):
	return re.sub(r"<[^>]+>", "", descricao).strip(" -:.")


def _data(texto):
	dia, mes, ano = texto.split("/")
	return f"{ano}-{mes}-{dia}"


def sincronizar(doctype, novos):
	"""Deixa o DocType igual à lista {código: campos}, gravando só a diferença. Devolve o que mudou, em texto."""
	campos = list(next(iter(novos.values())))
	atuais = {d.name: d for d in frappe.get_all(doctype, fields=["name", "ativo", *campos])}
	ativos = {c for c, d in atuais.items() if d.ativo}
	if len(novos) < len(ativos) * (1 - QUEDA_MAXIMA):
		raise NaoServe(_("a lista caiu de {0} para {1} itens").format(len(ativos), len(novos)))
	entraram = [c for c in novos if c not in atuais]
	mudaram = [
		c for c, d in atuais.items()
		if c in novos and (not cint(d.ativo) or any(str(d[k] or "") != str(novos[c][k] or "") for k in campos))
	]  # fmt: skip
	sairam = sorted(ativos - set(novos))
	agora, quem = now(), frappe.session.user
	frappe.db.bulk_insert(
		doctype, ["name", "codigo", "ativo", "creation", "modified", "owner", "modified_by", *campos],
		[(c, c, 1, agora, agora, quem, quem, *novos[c].values()) for c in entraram],
	)  # fmt: skip
	for c in mudaram:
		frappe.db.set_value(doctype, c, {**novos[c], "ativo": 1})
	tem_fim = "fim" in campos
	for c in sairam:
		frappe.db.set_value(doctype, c, {"ativo": 0, **({"fim": atuais[c].fim or getdate(today())} if tem_fim else {})})
	return "\n".join(
		f"{len(quais)} {um if len(quais) == 1 else varios}" + (": " + ", ".join(sorted(quais)[:10]) if quem_foi else "")
		for quais, um, varios, quem_foi in (
			(entraram, _("entrou"), _("entraram"), bool(atuais)), (mudaram, _("mudou"), _("mudaram"), True), (sairam, _("saiu"), _("saíram"), True),
		)
		if quais
	)  # fmt: skip


# A lista é de todos e não tem dado de ninguém: leitura direta, sem abrir o DocType no Desk para o caminhoneiro (ADR 0004).
@frappe.whitelist(methods=["GET"])
def bancos():
	"""[[código, nome]] dos bancos ativos."""
	return frappe.get_all("Banco", {"ativo": 1}, ["name", "nome"], order_by="name", as_list=True)


@frappe.whitelist(methods=["GET"])
def seguradoras():
	"""As que o app oferece pelo nome, mantidas no Desk. A lista não é completa: a tela também aceita o CNPJ digitado."""
	return frappe.get_all("Seguradora", {"ativo": 1}, ["cnpj", "nome", "razao_social", "nomes_antigos"], order_by="nome")


@frappe.whitelist(methods=["GET"])
def buscar_ncm(texto: str):
	"""Até 8 códigos para a pessoa escolher: os que começam com o número digitado, ou os do nome da carga.

	A primeira palavra é o nome da carga: sem ela, nenhum código serve. As outras só põem na frente quem também as tem.
	"""
	ncm = frappe.qb.DocType("NCM")
	busca = frappe.qb.from_(ncm).select(ncm.name.as_("codigo"), ncm.descricao).where(ncm.ativo == 1)
	if not re.search(r"[^\W\d_]", texto):
		numero = so_digitos(texto)
		return busca.where(ncm.name.like(f"{numero}%")).orderby(ncm.name).limit(8).run(as_dict=True) if len(numero) >= 4 else []
	palavras = []
	for p in re.findall(r"[^\W_]+", _sem_acento(texto)):
		if len(p) > 2 and p.isalpha() and p not in FORA_DA_BUSCA:
			palavras.append(p[:-1] if len(p) > 3 and p.endswith("s") else p)  # "graos" também acha "grão"
	if not palavras:
		return []
	achados = []
	for x in busca.where(ncm.descricao.like(f"%{palavras[0]}%")).run(as_dict=True):
		descricao = _sem_acento(x.descricao)
		if re.search(rf"\b{palavras[0]}", descricao):
			grupo = (not re.search(rf"\b{palavras[0]}(s|es)?\b", descricao), not descricao.startswith(palavras[0]))
			outras = sum(bool(re.search(rf"\b{p}", descricao)) for p in palavras[1:6])
			achados.append((grupo, -outras, len(descricao), x.codigo, x))
	achados.sort(key=lambda a: a[:4])
	# Só o melhor grupo: com "sal" inteiro no começo da descrição, "salmão" e "sal sódico" de remédio não são a carga.
	return [a[4] for a in achados if a[0] == achados[0][0]][:8]


def _sem_acento(texto):
	return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


FONTES = [
	Fonte(
		"Bancos", "https://www.bcb.gov.br/content/estabilidadefinanceira/str1/ParticipantesSTR.csv", SOZINHO, 7,
		"Entra e sai participante aos poucos, sem data marcada.",
		ler=ler_bancos, gravar=lambda lista: sincronizar("Banco", lista), inicial="bancos.csv",
	),
	Fonte(
		"NCM", "https://portalunico.siscomex.gov.br/classif/api/publico/nomenclatura/download/json?perfil=PUBLICO", SOZINHO, 7,
		"A tabela muda por resolução da Gecex, quase sempre em 1º de janeiro e 1º de abril: perto disso, todo dia.",
		ler=ler_ncm, gravar=lambda lista: sincronizar("NCM", lista), inicial="ncm.json.gz",
		perto=lambda dia: (dia.month, dia.day) >= (12, 15) or (dia.month, dia.day) <= (1, 15) or (3, 20) <= (dia.month, dia.day) <= (4, 15),
	),
	Fonte(
		"Cidades do IBGE", "https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado", AVISO, 30,
		"Cidade nova é rara: em 31/12/2026 eram 5.571, as mesmas do app.", ler=ler_cidades, gravar=comparar_cidades,
	),
]  # fmt: skip
