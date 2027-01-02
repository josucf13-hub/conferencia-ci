import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from rota.nucleo import papel, papel_ativo
from rota.nucleo.doctype.veiculo.veiculo import conferir_conta
from rota.nucleo.documentos import so_digitos


class Caminhoneiro(Document):
	def validate(self):
		self.celular = so_digitos(self.celular) or None
		if self.celular and len(self.celular) not in (10, 11):
			frappe.throw(_("Celular inválido. Use o DDD e o número."))
		# Só o formato: a consulta do RNTRC na ANTT fica fora da primeira entrega (spec #51).
		self.rntrc = re.sub(r"[.\-\s]", "", self.rntrc or "") or None
		if self.rntrc and not re.fullmatch(r"\d{8}", self.rntrc):
			frappe.throw(_("RNTRC inválido. São 8 números."))
		conferir_conta(self)
		if self.has_value_changed("entidade_origem"):
			# A resposta era da outra Entidade, e a autorização de uso do dado também.
			self.update({"entidade_situacao": None, "entidade_desde": self.entidade_origem and now_datetime()})
			if not self.entidade_origem:
				self.entidade_aceite_em = None

	def after_insert(self):
		"""O usuário passa a ver as próprias Notas: papel Caminhoneiro e User Permission estrita (ADR 0004)."""
		papel_ativo.entrar(self.pessoa, f"caminhoneiro:{self.name}")


PAPEL = "Caminhoneiro"


def papel_e_isolamento():
	"""Papel sem acesso ao Desk e User Permission estrita. Roda no install e no migrate."""
	papel.garantir(PAPEL, desk_access=0)
	frappe.db.set_single_value("System Settings", "apply_strict_user_permissions", 1)
