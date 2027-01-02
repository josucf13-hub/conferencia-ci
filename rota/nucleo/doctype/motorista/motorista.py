import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime, validate_email_address

from rota.nucleo import papel_ativo
from rota.nucleo.documentos import exigir_cpf

CONVIDADO, ATIVO = "Convidado", "Ativo"
SEM_ACESSO = {"acesso": None, "pessoa": None, "aceito_em": None, "convite": None, "convite_vence_em": None}


class Motorista(Document):
	def validate(self):
		if bool(self.empresa) == bool(self.caminhoneiro):
			frappe.throw(_("O motorista é da Empresa ou do Caminhoneiro."))
		self.cpf = exigir_cpf(self.cpf)
		self.celular = "".join(c for c in self.celular or "" if c.isdigit()) or None
		if self.celular and len(self.celular) not in (10, 11):
			frappe.throw(_("Celular inválido. Use o DDD e o número."))
		if self.email:
			self.email = validate_email_address(self.email.strip().lower(), throw=True)
		dono = {"empresa": self.empresa} if self.empresa else {"caminhoneiro": self.caminhoneiro}
		if frappe.db.exists("Motorista", {**dono, "cpf": self.cpf, "name": ["!=", self.name or ""]}):
			frappe.throw(_("Este CPF já está entre os seus motoristas.") if self.caminhoneiro else _("Este CPF já está entre os motoristas da Empresa."))
		if not self.is_new():
			self._conferir_o_acesso()

	def _conferir_o_acesso(self):
		"""O login é da pessoa daquele CPF: com outro CPF, o cadastro é de outra pessoa, e o acesso não passa para ela."""
		if (antes := self.get_doc_before_save()) and antes.cpf != self.cpf:
			self.sair()  # recusa com uma Viagem do Frete em andamento
			self.update(SEM_ACESSO)
		if self.has_value_changed("email"):
			self.convites_enviados = 0
		if self.has_value_changed("empregado"):
			self.empregado_desde = now_datetime() if self.empregado else None

	def editar(self, campos):
		"""O que a tela mudou. O convite foi ao e-mail antigo, que pode ser de outra pessoa: com outro e-mail, convida de novo."""
		if self.acesso == CONVIDADO and (campos.get("email", self.email) or "").strip().lower() != (self.email or ""):
			self.update(SEM_ACESSO)
		self.update(campos)

	def on_update(self):
		if (antes := self.get_doc_before_save()) and antes.pessoa and antes.cpf != self.cpf:
			papel_ativo.aplicar(antes.pessoa)

	def on_trash(self):
		self.sair()

	def sair(self):
		"""Quem usa o Motorista recusa a saída ou solta o que era dele (gancho `rota_motorista_sai`)."""
		for funcao in frappe.get_hooks("rota_motorista_sai"):
			frappe.get_attr(funcao)(self.name)
