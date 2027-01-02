"""O que o contador convidado (#125) lê do Emitente: a lista do mês, o XML, o PDF, o ZIP e a planilha.

Só leitura (GET), e só documentos fiscais: nada da Nota além deles, nada do Frete. Quem confere o acesso, a cada
pedido, é rota.nucleo.contador.exigir_acesso; toda consulta daqui filtra pelo Emitente que ele devolve.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate
from frappe.utils.xlsxutils import make_xlsx
from lxml import etree

from rota.emissor import emissao, notas
from rota.nucleo import contador

NENHUM = "Nenhum documento autorizado em {0}."
COLUNAS = [
	"Tipo", "Número", "Série", "Chave", "Autorizado em", "Situação", "Origem", "Destino", "Valor do serviço",
	"Base do ICMS", "Valor do ICMS", "Valor do IBS", "Valor da CBS",
]  # fmt: skip


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method  # exigir_acesso: chave de API ou sessão
def documentos(mes: str, emitente: str | None = None):
	"""Os documentos autorizados no mês AAAA-MM, também os cancelados e encerrados depois."""
	acesso = contador.exigir_acesso(emitente)
	lista = _do_mes(acesso.emitente, mes)
	contador.registrar_leitura(acesso, "Contador viu os documentos", mes=mes)
	return [{k: v for k, v in d.items() if k not in ("name", "nota")} for d in lista]


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method  # exigir_acesso: chave de API ou sessão
def baixar(chave: str, formato: str = "xml", emitente: str | None = None):
	"""O XML com protocolo ou o PDF (DACTE, DAMDFE) do documento da `chave`."""
	from rota.emissor import dacte

	acesso = contador.exigir_acesso(emitente)
	nota = chave and frappe.db.get_value(
		"Documento da Nota", {"emitente": acesso.emitente, "chave": chave, "protocolo": ["is", "set"]}, "parent"
	)
	if not nota:
		frappe.throw(_("Documento não encontrado neste Emitente."), frappe.DoesNotExistError)
	nota = frappe.get_doc("Nota", nota)
	documento = next(d for d in nota.documentos if d.chave == chave)
	if formato == "xml":
		nome, conteudo = f"{documento.tipo.replace('-', '')}-{chave}.xml", emissao.proc(documento)
	else:
		impresso = emissao.TIPOS[documento.tipo].get("pdf")
		if not impresso or documento.situacao == "Cancelado":
			frappe.throw(_("Este documento não tem PDF. Baixe o XML."))
		nome, conteudo = f"{impresso}-{chave}.pdf", dacte.pdf(nota, documento)
	_entregar(acesso, nome, conteudo)


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method  # exigir_acesso: chave de API ou sessão
def zip_do_mes(mes: str, emitente: str | None = None):
	"""Os XML com protocolo do mês: documentos autorizados e eventos registrados (cancelamento, carta de correção...)."""
	acesso = contador.exigir_acesso(emitente)
	inicio, fim = notas.periodo(mes)
	com_evento = frappe.db.sql(
		"""select e.parent from `tabEvento da Nota` e join `tabDocumento da Nota` d on d.parent = e.parent and d.chave = e.chave
		where d.emitente = %s and ifnull(e.protocolo, '') != '' and e.registrado_em >= %s and e.registrado_em < %s""",
		(acesso.emitente, inicio, fim),
		pluck=True,
	)
	nomes = dict.fromkeys([d.nota for d in _do_mes(acesso.emitente, mes)] + com_evento)
	conteudo, quantos = notas.compactar(nomes, lambda momento: momento and inicio <= getdate(momento) < fim, emitente=acesso.emitente)
	if not quantos:
		frappe.throw(_(NENHUM).format(mes))
	_entregar(acesso, f"documentos-{mes}.zip", conteudo)


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method  # exigir_acesso: chave de API ou sessão
def relacao_do_mes(mes: str, emitente: str | None = None):
	"""A planilha dos documentos autorizados no mês, com os valores que estão no XML de cada um."""
	acesso = contador.exigir_acesso(emitente)
	linhas = [_linha(d) for d in _do_mes(acesso.emitente, mes)]
	if not linhas:
		frappe.throw(_(NENHUM).format(mes))
	_entregar(acesso, f"documentos-{mes}.xlsx", make_xlsx([[_(c) for c in COLUNAS], *linhas], mes).getvalue())


def _linha(d):
	raiz = etree.fromstring(frappe.db.get_value("Documento da Nota", d.name, "xml").encode())
	icms = raiz.find(".//{*}imp/{*}ICMS")
	valor = lambda el, *tags: next((flt(v) for t in tags if el is not None and (v := el.findtext(f".//{{*}}{t}"))), None)  # noqa: E731
	return [
		d.tipo, d.numero, d.serie, d.chave, d.autorizado_em, d.situacao,
		f"{d.origem_municipio}/{d.origem_uf}", f"{d.destino_municipio}/{d.destino_uf}",
		valor(raiz, "vTPrest", "vServ"), valor(icms, "vBC", "vBCSTRet", "vBCOutraUF"),
		valor(icms, "vICMS", "vICMSSTRet", "vICMSOutraUF"), valor(raiz, "vIBS"), valor(raiz, "vCBS"),
	]  # fmt: skip


def _entregar(acesso, nome, conteudo):
	contador.registrar_leitura(acesso, "Contador baixou documento", arquivo=nome)
	notas.entregar(nome, conteudo)


def _do_mes(emitente, mes):
	inicio, fim = notas.periodo(mes)
	return frappe.db.sql(
		"""select d.name, d.tipo, d.numero, d.serie, d.chave, d.situacao, d.autorizado_em, n.origem_municipio, n.origem_uf,
			n.destino_municipio, n.destino_uf, n.name as nota
		from `tabDocumento da Nota` d join `tabNota` n on n.name = d.parent and d.parenttype = 'Nota'
		where d.emitente = %s and ifnull(d.protocolo, '') != '' and d.autorizado_em >= %s and d.autorizado_em < %s
		order by d.autorizado_em, d.name""",
		(emitente, inicio, fim),
		as_dict=True,
	)
