import re

import frappe
from frappe import _
from frappe.model.document import Document

from rota.nucleo.doctype.veiculo.veiculo import conferir_conta


class Empresa(Document):
	def validate(self):
		self.cnpj, self.cpf = self.cnpj or None, self.cpf or None  # vazio repetido não cabe no índice único
		if self.cnpj and self.cpf:
			frappe.throw(_("A Empresa tem CNPJ ou, no produtor rural, CPF: um dos dois."))
		self.rntrc = re.sub(r"[.\-\s]", "", self.rntrc or "") or None
		if self.rntrc and not re.fullmatch(r"\d{8}", self.rntrc):
			frappe.throw(_("RNTRC inválido. São 8 números."))
		self.telefone = re.sub(r"\D", "", self.telefone or "") or None
		if self.telefone and len(self.telefone) not in (10, 11):
			frappe.throw(_("Telefone inválido. Informe com o DDD."))
		conferir_conta(self)
