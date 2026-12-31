import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from rota.nucleo import plano


class Entidade(Document):
	def validate(self):
		# Até o parecer jurídico sobre a gratuidade do PAA, a cadeia da CNTA não recebe repasse (#90).
		if flt(self.percentual_repasse) and plano.na_cadeia_da_cnta(self):
			frappe.throw(_("Na cadeia da CNTA o repasse fica em zero até o parecer jurídico."))
