"""Municípios do IBGE: o caminhoneiro digita a cidade e a UF, e o app acha o código (cMun do CT-e e do MDF-e).

A lista em municipios.csv veio da API de localidades do IBGE (servicodados.ibge.gov.br, view nivelado), baixada em
25/12/2026: 5.571 municípios. O app não consulta o IBGE em tempo real.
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


def codigo(municipio, uf):
	"""O código IBGE de `municipio` em `uf`; sem a cidade na lista, avisa e sugere o nome mais parecido."""
	uf = (uf or "").strip().upper()
	por_nome, por_uf = _tabela()
	if uf not in por_uf:
		frappe.throw(_("Escolha a UF de {0}.").format(municipio))
	achado = por_nome.get((uf, _chave(municipio)))
	if achado:
		return achado
	parecido = difflib.get_close_matches(_chave(municipio), [_chave(n) for n in por_uf[uf]], n=1, cutoff=0.75)
	if parecido:
		nome = next(n for n in por_uf[uf] if _chave(n) == parecido[0])
		frappe.throw(_("Não achamos {0} em {1}. Você quis dizer {2}?").format(municipio, uf, nome))
	frappe.throw(_("Não achamos {0} em {1}. Confira o nome da cidade e a UF.").format(municipio, uf))


def achar(municipio, uf):
	"""O código IBGE, ou None, sem recusar."""
	return _tabela()[0].get(((uf or "").strip().upper(), _chave(municipio)))


@functools.cache
def _nomes():
	return {codigo: (nome, uf) for uf, nomes in _tabela()[1].items() for nome in nomes if (codigo := _tabela()[0][(uf, _chave(nome))])}


@frappe.whitelist(methods=["GET"])
def buscar(texto: str, uf: str | None = None):
	"""Até 6 cidades que começam com `texto` ou o têm no nome, só da `uf` se ela tiver alguma. Vazio se já é a cidade certa."""
	texto, uf = _chave(texto), (uf or "").strip().upper()
	por_nome, _por_uf = _tabela()
	if len(texto) < 3 or (uf, texto) in por_nome:
		return []
	achadas = [(not nome.startswith(texto), len(nome), nome, estado) for estado, nome in por_nome if texto in nome]
	da_uf = [a for a in achadas if a[3] == uf]
	nomes = _nomes()
	return [
		dict(zip(("municipio", "uf"), nomes[por_nome[estado, nome]], strict=True))
		for _meio, _tamanho, nome, estado in sorted(da_uf or achadas)[:6]
	]


def nome(codigo):
	"""(cidade, UF) do código IBGE, ou None."""
	return _nomes().get(codigo)


def preencher(doc, municipio, uf, campo_codigo):
	"""Põe em `campo_codigo` o código da cidade e da UF digitadas; sem cidade, não mexe."""
	if doc.get(municipio) and doc.get(uf):
		doc.set(campo_codigo, codigo(doc.get(municipio), doc.get(uf)))


def preencher_se_achar(doc, municipio, uf, campo_codigo):
	"""Sem recusar nem trocar o código que já veio: a cidade fora da lista fica sem código."""
	if not doc.get(campo_codigo):
		doc.set(campo_codigo, achar(doc.get(municipio), doc.get(uf)))
