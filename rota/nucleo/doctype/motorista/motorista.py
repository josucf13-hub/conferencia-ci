import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import validate_email_address

from rota.nucleo.documentos import exigir_cpf


class Motorista(Document):
	def validate(self):
		self.cpf = exigir_cpf(self.cpf)
		self.celular = "".join(c for c in self.celular or "" if c.isdigit()) or None
		if self.celular and len(self.celular) not in (10, 11):
			frappe.throw(_("Celular inválido. Use o DDD e o número."))
		if self.email:
			self.email = validate_email_address(self.email.strip().lower(), throw=True)
		if (antes := self.get_doc_before_save()) and antes.cpf != self.cpf:
			self.acesso = self.pessoa = None  # o acesso é da pessoa, e o cadastro passou a outra
		if frappe.db.exists("Motorista", {"empresa": self.empresa, "cpf": self.cpf, "name": ["!=", self.name or ""]}):
			frappe.throw(_("Este CPF já está entre os motoristas da Empresa."))
