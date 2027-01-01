import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from rota.nucleo import papel, papel_ativo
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
		# Onde recebe o frete, com os tamanhos do infBanc (mdfeModalRodoviario_v3.00.xsd): PIX ou banco e agência.
		self.pix, self.banco, self.agencia = ((self.get(c) or "").strip() or None for c in ("pix", "banco", "agencia"))
		if self.pix and not 2 <= len(self.pix) <= 60:
			frappe.throw(_("Chave PIX inválida."))
		if bool(self.banco) != bool(self.agencia) or (self.banco and not re.fullmatch(r"\d{3,5}", self.banco)):
			frappe.throw(_("Informe o código do banco (3 a 5 números) e a agência."))
		# Só o que a pessoa acabou de mudar: banco que saiu da lista do Banco Central não trava o cadastro antigo.
		if self.banco and self.has_value_changed("banco") and not frappe.db.exists("Banco", {"name": self.banco, "ativo": 1}):
			frappe.throw(_("O banco {0} não está na lista do Banco Central. Escolha o seu na lista.").format(self.banco))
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
