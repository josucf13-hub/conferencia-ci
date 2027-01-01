import frappe
from frappe import _
from frappe.utils import getdate

from rota.nucleo import auditoria


class Parecer(auditoria.SoInclusao):
	"""Não muda nem se apaga: o novo da mesma função vale no lugar do anterior."""

	def validate(self):
		super().validate()
		if getdate(self.data) > getdate():
			frappe.throw(_("A data do parecer não pode ser futura."))
		if not frappe.db.exists("File", {"file_url": self.arquivo, "is_private": 1}):
			frappe.throw(_("Anexe o parecer como arquivo privado."))

	def after_insert(self):
		auditoria.registrar("Parecer registrado", {"funcao": self.funcao, "quem_deu": self.quem_deu, "data": str(self.data)}, documento=self)
