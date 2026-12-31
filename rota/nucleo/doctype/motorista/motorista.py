import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime, validate_email_address

from rota.nucleo.documentos import exigir_cpf

SEM_CONVITE, CONVIDADO, ATIVO = "Sem convite", "Convidado", "Ativo"
SEM_ACESSO = {"situacao": SEM_CONVITE, "pessoa": None, "aceito_em": None, "convite": None, "convite_vence_em": None}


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
		self._conferir_o_acesso()

	def _conferir_o_acesso(self):
		"""O login é da pessoa daquele CPF: trocar o CPF ou o e-mail do convite não passa o acesso para outra."""
		if not self.is_new() and self.situacao == ATIVO and self.has_value_changed("cpf"):
			frappe.throw(_("Este motorista já entrou no app com o CPF dele. Para outra pessoa, remova este e cadastre outro."))
		if not self.is_new() and self.situacao == CONVIDADO and (self.has_value_changed("cpf") or self.has_value_changed("email")):
			self.update(SEM_ACESSO)
		if not self.is_new() and self.has_value_changed("email"):
			self.convites_enviados = 0
		if self.has_value_changed("empregado"):
			self.empregado_desde = now_datetime() if self.empregado else None

	def on_trash(self):
		self.sair()

	def sair(self):
		"""Quem usa o Motorista recusa a saída ou solta o que era dele (gancho `rota_motorista_sai`)."""
		for funcao in frappe.get_hooks("rota_motorista_sai"):
			frappe.get_attr(funcao)(self.name)
