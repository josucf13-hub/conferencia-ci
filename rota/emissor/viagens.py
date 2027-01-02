"""As viagens do motorista da frota: o que quem dirige vê da Nota da Empresa, e o Descarreguei.

O motorista não tem papel nem User Permission: as portas do escritório seguem fechadas para ele, e só estas abrem. Cada uma
confere de novo se ele dirige a Nota (`quem_pode.dirige`), e a resposta é a lista fechada daqui: campo novo na Nota não aparece
sozinho. Frete, PIX, seguro, certificado e as Notas dos outros ficam de fora. Emitir, cancelar e corrigir são do escritório.
"""

import frappe
from frappe import _

from rota.emissor import emissao, eventos, quem_pode
from rota.emissor.situacao import AUTORIZADO, Codigo
from rota.nucleo import empresa, formatos
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada

NAO_ACHEI = "Viagem não encontrada."
FALTA_COLETAR = "Ainda falta a coleta em {0}. Para encerrar antes dela, fale com o escritório."
QUANTAS = 30
CAMPOS = ("name", "situacao", "origem_municipio", "origem_uf", "destino_municipio", "destino_uf")
ONDE = ("nome", "logradouro", "numero", "complemento", "bairro", "municipio", "uf", "cep")
SAIU = (AUTORIZADO, "Encerrado", "Cancelado")
NAO_DEU = (Codigo.RECUSADO, Codigo.SEM_RESPOSTA, Codigo.NAO_SAIU)


@frappe.whitelist(methods=["GET"])
def listar():
	"""As últimas viagens que a pessoa dirige, da mais nova para a mais velha. Só as que já saíram: rascunho é do escritório.
	A Nota com `referencia` é de outro produto (quem_pode.dirige)."""
	minhas = [m.name for m in empresa.onde_dirige(exigir_logada("cpf").name)]
	if not minhas:
		return []
	notas = frappe.db.get_values(
		"Nota", {"motorista": ["in", minhas], "condutor_cpf": exigir_logada("cpf").cpf, "so_estadia": 0, "referencia": ["is", "not set"]}, (*CAMPOS, "empresa", "contratada"),
		as_dict=True, order_by="creation desc",
	)  # fmt: skip
	documentos = {}
	for d in frappe.db.get_values(
		"Documento da Nota", {"parent": ["in", [n.name for n in notas] or [""]], "situacao": ["in", SAIU]}, ("parent", "tipo", "situacao"), as_dict=True
	):
		documentos.setdefault(d.parent, []).append(d)
	return [
		{**{c: n[c] for c in CAMPOS}, "empresa": _razao(n.contratada or n.empresa), "mdfe_aberto": _aberto(documentos[n.name])}
		for n in notas if n.name in documentos
	][:QUANTAS]  # fmt: skip


@frappe.whitelist(methods=["GET"])
def ler(nota: str):
	"""Uma viagem da pessoa: por onde vai, onde entrega, os documentos e o que falta para encerrar."""
	doc = _minha(nota)
	documentos = [d for d in doc.documentos if d.situacao in SAIU]
	encerrar_pedido = doc.evento_pedido == "Encerrar"
	return {
		**{c: doc.get(c) for c in CAMPOS},
		"empresa": _razao(doc.dono()[1]),
		"produto": doc.produto,
		"peso": doc.peso,
		"placas": [formatos.placa(frappe.db.get_value("Veiculo", v, "placa")) for v in (doc.veiculo, *(r.reboque for r in doc.reboques)) if v],
		"entregas": [
			{"coleta": _onde(g.remetente, g.origem), "entrega": _onde(g.destinatario, g.destino), "peso": g.peso} for g in doc.grupos()
		],
		"documentos": [
			{"tipo": d.tipo, "situacao": d.situacao, "numero": d.numero, "chave": d.chave, "para": (d.grupo or "").split("/")[0] or None}
			for d in documentos
		],
		"mdfe_aberto": _aberto(documentos),
		"mdfe_da_transportadora": doc.mdfe_da_transportadora(),
		"falta_coletar": emissao.falta_coletar(doc),
		"encerrando": doc.situacao == "Emitindo" and encerrar_pedido,  # Emitindo também é a Nota que o escritório mexe
		# Só o que deu errado ao encerrar. O resto do motivo é conversa do escritório com a SEFAZ.
		"aviso": doc.motivo_situacao if encerrar_pedido and _aberto(documentos) and doc.motivo_codigo in NAO_DEU else None,
	}


@frappe.whitelist(methods=["GET"])
def baixar(nota: str, tipo: str, chave: str | None = None):
	"""O PDF que vai com a carga. Os mesmos que o escritório já manda ao motorista: o DACTE leva o valor da prestação."""
	doc = _minha(nota)
	frappe.local.response.filename, frappe.local.response.filecontent = emissao.pdf(doc, emissao.documento_autorizado(doc, tipo, chave))
	frappe.local.response.type = "pdf"


@frappe.whitelist(methods=["POST"])
def encerrar(nota: str, chave: str | None = None):
	"""O Descarreguei de quem dirige: encerra o MDF-e com o A1 da Empresa. `chave` escolhe qual, com um MDF-e por UF."""
	return encerrar_assinado(nota, chave)


def encerrar_assinado(nota, chave=None, assinatura=None):
	doc = _minha(nota)
	aparelho = quem_pode.exigir_de_quem_dirige(doc, assinatura)
	if falta := emissao.falta_coletar(doc):  # a viagem que acaba no meio é decisão do escritório
		frappe.throw(_(FALTA_COLETAR).format(falta))
	eventos.pedir(doc, "Encerrar", {"chave": chave} if chave else {}, aparelho)
	return ler(nota)


def _minha(nota):
	doc = frappe.get_doc("Nota", nota) if exigir_logada("cpf") and frappe.db.exists("Nota", nota) else None
	# De outro, ou que ainda não saiu, responde como se não existisse.
	if not (doc and quem_pode.dirige(doc) and not doc.so_estadia and any(d.situacao in SAIU for d in doc.documentos)):
		frappe.throw(_(NAO_ACHEI), frappe.DoesNotExistError)
	return doc


def _aberto(documentos):
	return any(d.tipo == "MDF-e" and d.situacao == AUTORIZADO for d in documentos)


def _razao(nome):
	return frappe.db.get_value("Empresa", nome, "razao_social")


def _onde(parte, cidade):
	"""Quem e onde, sem o CNPJ nem a inscrição. A cidade é a da coleta ou da entrega, que pode não ser a do cadastro."""
	dados = {c: (parte or {}).get(c) for c in ONDE}
	if dados["municipio"] != cidade["municipio"]:
		dados = {"nome": dados["nome"]}
	return {**dados, "municipio": cidade["municipio"], "uf": cidade["uf"]}
