"""Emissão diária de teste na homologação (#55; spec #51, Fase 1): emite um CT-e e um MDF-e com o Emitente
de teste da plataforma, cancela os dois e alerta se algo falhar. Não bloqueia merge nem deploy.

Roda todo dia (hooks.py) e só no ambiente Homologação. Pré-requisitos, e sem eles vem o alerta: o Emitente de teste
cadastrado pelo caminho A1 do app (CNPJ igual ao do A1 da plataforma na Configuração) e uma Nota
Autorizada dele, que serve de modelo.
"""

import frappe
from frappe import _

from rota.emissor import autorizadores, emissao, eventos
from rota.emissor.situacao import AUTORIZADA
from rota.nucleo import adaptadores, alertas

JUSTIFICATIVA = "Emissao diaria de teste da plataforma na homologacao"
ALERTA = "Emissão diária de teste na homologação"


def emissao_diaria():
	if adaptadores.ambiente() != "Homologação":
		return
	try:
		nota = _nota_de_teste()
		emissao.processar(nota.name)
		nota.reload()
		if nota.situacao != AUTORIZADA:
			raise frappe.ValidationError(f"{nota.name}: {nota.situacao}. {nota.motivo_situacao or ''}")
		# O MDF-e primeiro: o CT-e não cancela enquanto houver MDF-e autorizado com ele.
		for tipo in ("MDF-e", "CT-e"):
			documento = next(d for d in nota.documentos if d.tipo == tipo)
			resposta = cancelar(documento)
			if resposta.cstat != autorizadores.EVENTO_VINCULADO:
				raise frappe.ValidationError(f"Cancelamento do {tipo}: {resposta.cstat} {resposta.motivo}")
	except Exception as erro:
		frappe.db.rollback()
		frappe.log_error(ALERTA)
		alertas.abrir(ALERTA, _("{0}. O detalhe ficou no Error Log, em {1}.").format(erro, ALERTA))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o alerta e o log ficam mesmo com a falha
	else:
		alertas.fechar(ALERTA)
		frappe.db.commit()  # nosemgrep


def _nota_de_teste():
	"""Uma Nota nova, cópia da última Nota Autorizada do Emitente de teste, pronta para o worker."""
	cnpj = frappe.db.get_single_value(adaptadores.CONFIG, "plataforma_a1_cnpj")
	emitente = cnpj and frappe.db.get_value("Emitente", {"cnpj": cnpj})
	modelo = emitente and frappe.get_list(
		"Nota", {"emitente": emitente, "situacao": ["in", (AUTORIZADA, "Cancelada")]},
		pluck="name", order_by="creation desc", limit=1,
	)  # fmt: skip
	if not modelo:
		frappe.throw(_("Falta o Emitente de teste da plataforma com uma Nota autorizada para servir de modelo."))
	nota = frappe.copy_doc(frappe.get_doc("Nota", modelo[0]))
	nota.documentos = []
	nota.situacao, nota.motivo_situacao = "Emitindo", None
	nota.insert()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o worker relê a Nota
	return nota


def cancelar(documento):
	xml = eventos.evento(documento, "Cancelar", {"justificativa": JUSTIFICATIVA})
	return adaptadores.adaptador(emissao.TIPOS[documento.tipo]["integracao"], documento.ambiente).registrar_evento(documento.chave, "Cancelamento", xml)
