"""Operadora do app (spec #51, #77): a empresa que opera o app. Termos, cobrança e e-mails leem daqui, sem nome nem
CNPJ no código; pode ser preenchida ou trocada no Desk sem versão nova."""

import frappe
from frappe import _
from frappe.model.document import Document

from rota.nucleo import formatos
from rota.nucleo.adaptadores import CERTIFICADO_PROPRIO
from rota.nucleo.documentos import cnpj_valido, so_digitos, so_documento

DOCTYPE = "Operadora do App"
OBRIGATORIOS = (
	"razao_social", "cnpj", "logradouro", "numero", "bairro", "municipio", "uf", "cep", "email", "telefone",
	"empresa_erp", "contato_tecnico",
)  # fmt: skip


class OperadoradoApp(Document):
	def validate(self):
		self.cnpj = so_documento(self.cnpj) or None
		if self.cnpj and not cnpj_valido(self.cnpj):
			frappe.throw(_("CNPJ da operadora inválido."))
		self.cep = so_digitos(self.cep) or None
		if self.telefone and len(_ddd_e_numero(self.telefone)) not in (10, 11):
			frappe.throw(_("Telefone da operadora: informe o DDD e o número."))


def _ddd_e_numero(telefone):
	digitos = so_digitos(telefone)
	return digitos.removeprefix("55") if len(digitos) > 11 else digitos


def responsavel_tecnico():
	"""infRespTec do CT-e e do MDF-e: a empresa responsável pelo sistema. None enquanto faltar algum dado."""
	o = frappe.get_cached_doc(DOCTYPE)
	if not (o.cnpj and o.contato_tecnico and o.email and o.telefone):
		return None
	return {"cnpj": o.cnpj, "contato": o.contato_tecnico, "email": o.email, "fone": _ddd_e_numero(o.telefone)}


def identificacao():
	""""RAZÃO SOCIAL, CNPJ 00.000.000/0000-00, endereço. Atendimento: e-mail, telefone", ou "" sem cadastro."""
	o = frappe.get_cached_doc(DOCTYPE)
	if not (o.razao_social and o.cnpj):
		return ""
	partes = [o.razao_social, _("CNPJ {0}").format(formatos.documento(o.cnpj))]
	endereco = ", ".join(p for p in (o.logradouro, o.numero, o.complemento, o.bairro) if p)
	if endereco:
		partes.append(f"{endereco}, {o.municipio or ''}/{o.uf or ''}".strip(", /"))
	contatos = " ".join(p for p in (o.email, formatos.telefone(o.telefone)) if p)
	texto = ", ".join(partes)
	return f"{texto}. {_('Atendimento')}: {contatos}" if contatos else texto


def com_operadora(texto):
	"""O texto da cobrança com quem cobra, quando a operadora está cadastrada."""
	quem = identificacao()
	return f"{texto} ({quem})" if quem else texto


def pendencias():
	"""Hook rota_pendencias_de_producao: cada campo vazio da Operadora do app."""
	o = frappe.get_cached_doc(DOCTYPE)
	return [
		{"item": _("Operadora do app: {0}").format(_(o.meta.get_label(c))), "trava": CERTIFICADO_PROPRIO}
		for c in OBRIGATORIOS
		if not o.get(c)
	]


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method  # termos e privacidade são públicos
def termos():
	"""Termos de uso e aviso de privacidade, com quem opera o app."""
	config = frappe.get_cached_doc("Configuracao do Emissor")
	return {"operadora": identificacao(), "termos": config.texto_termos, "privacidade": config.texto_privacidade}
