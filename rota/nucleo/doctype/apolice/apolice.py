import frappe
from frappe import _
from frappe.model.document import Document

from rota.nucleo.documentos import so_documento

CAMPOS = ("seguradora", "seguradora_cnpj", "apolice")


class Apolice(Document):
	def validate(self):
		# Do Caminhoneiro ou da Empresa, nunca dos dois nem de nenhum; uma por dono (unique nos dois Links).
		if bool(self.caminhoneiro) == bool(self.empresa):
			frappe.throw(_("A apólice é do Caminhoneiro ou da Empresa."))
		self.seguradora = (self.seguradora or "").strip()
		self.apolice = (self.apolice or "").strip()
		self.seguradora_cnpj = so_documento(self.seguradora_cnpj)
		# Tamanhos do grupo seg do MDF-e 3.00 (xSeg até 30, nApol até 20).
		if not 1 <= len(self.seguradora) <= 30:
			frappe.throw(_("Informe o nome da seguradora, com até 30 letras."))
		if len(self.seguradora_cnpj) != 14:
			frappe.throw(_("CNPJ da seguradora inválido. São 14 números."))
		if not 1 <= len(self.apolice) <= 20:
			frappe.throw(_("Informe o número da apólice, com até 20 caracteres."))


def da(dono, nome):
	"""A apólice do `dono` ("caminhoneiro" ou "empresa"), como dict com CAMPOS, ou None."""
	return frappe.db.get_value("Apolice", {dono: nome}, ["name", *CAMPOS], as_dict=True) if nome else None


def salvar(dono, nome, campos):
	"""Cria ou muda a apólice do dono com os CAMPOS informados. Quem chama confere que o dono é da sessão."""
	existente = frappe.db.get_value("Apolice", {dono: nome})
	doc = frappe.get_doc("Apolice", existente) if existente else frappe.new_doc("Apolice").update({dono: nome})
	doc.update({c: campos[c] for c in CAMPOS if c in campos})
	doc.save(ignore_permissions=True)  # o DocType é só da equipe; a API confere o dono
	return doc
