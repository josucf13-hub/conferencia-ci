"""Municípios do IBGE: o caminhoneiro escolhe a cidade, e o app acha o estado e o código (cMun do CT-e e do MDF-e).

A lista em municipios.csv veio da API de localidades do IBGE (servicodados.ibge.gov.br, view nivelado), baixada em
25/12/2026: 5.571 municípios. O app não consulta o IBGE em tempo real. A tela leva a mesma lista em
front/src/municipios.json, para escolher sem internet; o teste dela (cidade.test.tsx) compara as duas.
"""

import csv
import difflib
import functools
import unicodedata
from pathlib import Path

import frappe
from frappe import _


def _chave(nome):
	"""Sem acento, sem maiúscula e sem apóstrofo: "GOIANIA" e "Goiânia" são a mesma cidade."""
	sem_acento = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode()
	return " ".join(sem_acento.lower().replace("'", " ").replace("-", " ").split())


@functools.cache
def _tabela():
	por_nome, por_uf = {}, {}
	with open(Path(__file__).with_name("municipios.csv"), encoding="utf-8") as arquivo:  # nosemgrep: frappe-security-file-traversal  # caminho fixo do app
		for linha in csv.DictReader(arquivo, delimiter=";"):
			por_nome[(linha["uf"], _chave(linha["nome"]))] = linha["codigo"]
			por_uf.setdefault(linha["uf"], []).append(linha["nome"])
	return por_nome, por_uf


def todos():
	"""{código: "Nome (UF)"}, para comparar com o IBGE."""
	_por_nome, por_uf = _tabela()
	return {codigo(nome, uf): f"{nome} ({uf})" for uf, nomes in por_uf.items() for nome in nomes}


def codigo(municipio, uf):
	"""O código IBGE de `municipio` em `uf`; sem a cidade na lista, avisa e sugere o nome mais parecido."""
	uf = (uf or "").strip().upper()
	por_nome, por_uf = _tabela()
	if uf and uf not in por_uf:
		frappe.throw(_("Escolha o estado de {0}.").format(municipio))
	ufs = [uf] if uf else estados(municipio)
	if len(ufs) > 1:
		frappe.throw(_("{0} existe em {1} estados: {2}. Escolha o estado.").format(municipio, len(ufs), ", ".join(ufs)))
	achado = por_nome.get((ufs[0], _chave(municipio))) if ufs else None
	if achado:
		return achado
	onde = _("em {0}").format(uf) if uf else _("na lista do IBGE")
	nomes = {_chave(n): n for estado in ([uf] if uf else por_uf) for n in por_uf[estado]}
	parecido = difflib.get_close_matches(_chave(municipio), nomes, n=1, cutoff=0.75)
	if parecido:
		frappe.throw(_("Não achamos {0} {1}. Você quis dizer {2}?").format(municipio, onde, nomes[parecido[0]]))
	frappe.throw(_("Não achamos {0} {1}. Escolha a cidade da lista.").format(municipio, onde))


def existe(municipio, uf):
	return (uf, _chave(municipio)) in _tabela()[0]


def estados(municipio):
	"""As UFs que têm uma cidade com este nome."""
	por_nome, por_uf = _tabela()
	return sorted(uf for uf in por_uf if (uf, _chave(municipio)) in por_nome)


def achar(municipio, uf):
	"""O código IBGE, ou None, sem recusar."""
	return _tabela()[0].get(((uf or "").strip().upper(), _chave(municipio)))


@functools.cache
def _nomes():
	return {codigo: (nome, uf) for uf, nomes in _tabela()[1].items() for nome in nomes if (codigo := _tabela()[0][(uf, _chave(nome))])}


def nome(codigo):
	"""(cidade, UF) do código IBGE, ou None."""
	return _nomes().get(codigo)


def preencher(doc, municipio, uf, campo_codigo):
	"""Põe o código, o nome oficial (a DANFE traz a cidade em maiúsculas e sem acento) e, quando o nome só existe num
	estado, o estado. Sem cidade, ou com o nome repetido e sem o estado, não mexe: a pendência da Nota pede o que falta."""
	cidade, estado = doc.get(municipio), doc.get(uf)
	if not cidade or (not estado and len(estados(cidade)) > 1):
		return
	achado = codigo(cidade, estado)
	nome_certo, uf_certa = nome(achado)
	doc.update({municipio: nome_certo, uf: uf_certa, campo_codigo: achado})


def preencher_se_achar(doc, municipio, uf, campo_codigo):
	"""Sem recusar nem trocar o código que já veio: a cidade fora da lista fica sem código."""
	if not doc.get(campo_codigo):
		doc.set(campo_codigo, achar(doc.get(municipio), doc.get(uf)))
