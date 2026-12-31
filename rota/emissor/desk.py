"""O Desk da equipe: o menu conforme o que está ligado, o resumo da Nota e os botões que ficam no lugar do conteúdo de
máquina (XML, hash, JSON), que não aparece nos formulários."""

import frappe
from frappe import _

from rota.emissor import emissao, guarda
from rota.nucleo import adaptadores, armazenamento, auditoria, formatos, trilha

SIMULADOR = "Simulador"
PAA = "PAA da CNTA"
PRIVACIDADE = "Auditoria e privacidade"
# O que fazer em cada situação, para quem atende.
FAZER = {
	"Rascunho": "Nada. O cliente ainda está preenchendo.",
	"Pronta para emitir": "Nada. Falta o cliente tocar em Emitir.",
	"Emitindo": "Espere: o app pergunta de novo à SEFAZ sozinho. Se ela demorar, sai um Alerta.",
	"Autorizada": "Nada. O cliente toca em Descarreguei quando terminar a viagem.",
	"Só CT-e autorizado": "Ajude o cliente a corrigir o que a SEFAZ recusou no MDF-e. Sem ele o caminhão não pode sair.",
	"Rejeitada": "Ajude o cliente a corrigir o motivo e emitir de novo.",
	"Cancelada": "Nada. A Nota foi cancelada.",
	"Encerrada": "Nada. A viagem terminou.",
	"Feita na Nota Fiscal Fácil": "Nada. O documento saiu pelo app Nota Fiscal Fácil.",
}


def menu(bootinfo):
	"""boot_session: grupo do menu lateral que não serve agora não aparece. Quem tem permissão ainda chega pela busca."""
	barra = (bootinfo.get("module_sidebars") or {}).get("Emissor")
	if not barra:
		return
	fora = set()
	if not frappe.db.get_single_value(adaptadores.CONFIG, "paa_ativo"):
		fora.add(PAA)
	if adaptadores.ambiente() != "Simulado":
		fora.add(SIMULADOR)
	if not {*trilha.PAPEIS, trilha.AUDITOR} & set(frappe.get_roles()):
		fora.add(PRIVACIDADE)
	itens, grupo = [], None
	for item in barra["items"]:
		grupo = item if item["type"] == "Section Break" else grupo
		if not grupo or grupo["label"] not in fora:
			itens.append(item)
	barra["items"] = itens


@frappe.whitelist(methods=["GET"])
def resumo(nota: str):
	"""O topo da Nota no Desk: situação, cliente, trajeto, valor, documentos e o que fazer."""
	doc = _nota(nota)
	return {
		"situacao": _(doc.situacao),
		"motivo": doc.motivo_situacao,
		"fazer": _(FAZER[doc.situacao]),
		"cliente": _cliente(doc),
		"trajeto": _trajeto(doc),
		"frete": formatos.reais(doc.valor_frete) if doc.valor_frete else None,
		"carga": doc.produto,
		"documentos": [
			{
				"linha": d.name, "titulo": f"{d.tipo} {d.numero}, {_trajeto(doc, d)}", "situacao": _(d.situacao), "motivo": d.motivo,
				"tipo": d.tipo, "chave": d.chave, "tem_xml": bool(d.xml), "tem_pdf": d.situacao in ("Autorizado", "Encerrado"),
				"guardado": bool(d.guardado_em),
			}
			for d in doc.documentos
		],
		"eventos": [
			{"linha": e.name, "titulo": _("{0}, em {1}").format(e.descricao, formatos.data_hora(e.registrado_em)), "guardado": bool(e.guardado_em), "tem_xml": bool(e.xml)}
			for e in doc.eventos
		],
	}  # fmt: skip


@frappe.whitelist(methods=["GET"])
def baixar_xml(nota: str, linha: str):
	"""O XML de um documento ou evento: com o protocolo, se saiu; senão, o que foi assinado."""
	doc = _nota(nota)
	documento = _linha(doc, linha)
	if documento.doctype == "Evento da Nota":
		conteudo = guarda.proc_evento(doc, documento) if documento.protocolo else documento.xml
	else:
		conteudo = emissao.proc(documento) if documento.protocolo else documento.xml
	if not conteudo:
		frappe.throw(_("Este documento ainda não tem XML."))
	frappe.local.response.filename = f"{documento.chave}.xml"
	frappe.local.response.filecontent = conteudo
	frappe.local.response.type = "download"


@frappe.whitelist(methods=["GET"])
def conferir_xml(nota: str, linha: str):
	"""Compara o XML de hoje com o hash gravado quando ele foi para a guarda legal."""
	doc = _nota(nota)
	documento = _linha(doc, linha)
	if not documento.sha256:
		frappe.throw(_("Este documento ainda não foi para a guarda legal."))
	xml = guarda.proc_evento(doc, documento) if documento.doctype == "Evento da Nota" else emissao.proc(documento)
	return {"integro": armazenamento.sha256(xml.encode()) == documento.sha256}


@frappe.whitelist(methods=["GET"])
def conferir_auditoria():
	"""Refaz a cadeia de hash dos Eventos de Auditoria. `problemas` diz onde ela não fecha."""
	frappe.only_for(("System Manager", *trilha.PAPEIS, trilha.AUDITOR))
	problemas = auditoria.verificar_cadeia()
	return {"integro": not problemas, "problemas": problemas[:20]}


def _nota(nome):
	frappe.only_for("System Manager")
	doc = frappe.get_doc("Nota", nome)
	doc.check_permission("read")
	return doc


def _linha(doc, nome):
	for linha in (*doc.documentos, *doc.eventos):
		if linha.name == nome:
			return linha
	frappe.throw(_("Este documento não é desta Nota."), frappe.DoesNotExistError)


def _cliente(doc):
	if doc.empresa:
		return frappe.db.get_value("Empresa", doc.empresa, "razao_social")
	return doc.caminhoneiro and frappe.db.get_value("Caminhoneiro", doc.caminhoneiro, "nome")


def _trajeto(doc, documento=None):
	"""O do documento, quando a Nota tem várias entregas; o MDF-e e o CT-e Simplificado cobrem a viagem inteira."""
	grupo = documento and documento.tipo == "CT-e" and documento.grupo
	entrega = grupo and next((g for g in doc.grupos() if g.grupo == grupo), None)
	return _("{0} a {1}").format(entrega.origem["municipio"], entrega.destino["municipio"]) if entrega else doc.titulo
