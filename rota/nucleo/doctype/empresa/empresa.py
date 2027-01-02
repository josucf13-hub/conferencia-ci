import re

import frappe
from frappe import _
from frappe.model.document import Document

from rota.nucleo.doctype.veiculo.veiculo import conferir_conta


class Empresa(Document):
	def validate(self):
		self.rntrc = re.sub(r"[.\-\s]", "", self.rntrc or "") or None
		if self.rntrc and not re.fullmatch(r"\d{8}", self.rntrc):
			frappe.throw(_("RNTRC inválido. São 8 números."))
		conferir_conta(self)
