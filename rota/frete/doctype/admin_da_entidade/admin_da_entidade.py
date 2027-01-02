import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_url, validate_email_address

from rota.nucleo import auditoria, avisos, papel_ativo
from rota.nucleo.documentos import exigir_cpf


class AdmindaEntidade(Document):
	def validate(self):
		"""O convite nasce no Desk (a primeira Entidade da rede) ou no app (as de baixo); quem aceita é a pessoa."""
		if self.is_new():
			self.cpf = exigir_cpf(self.cpf)
			self.email = validate_email_address((self.email or "").strip().lower(), throw=True)
			self.update({"situacao": "Convidado", "pessoa": None, "aceito_em": None})
			if frappe.db.exists(self.doctype, {"entidade": self.entidade, "cpf": self.cpf, "situacao": ["!=", "Retirado"]}):
				frappe.throw(_("Este CPF já foi convidado."))
		elif self.has_value_changed("situacao") and self.situacao != "Retirado" and not self.flags.aceite:
			frappe.throw(_("Só a própria pessoa aceita o convite, no app. Para devolver o acesso, convide de novo."))

	def after_insert(self):
		auditoria.registrar("Admin de Entidade convidado", documento=self)
		# Sem o nome da Entidade: filiação é dado sensível, e o e-mail passa por fora do app. A tela Entidade mostra qual é.
		avisos.avisar_por_email(
			self.email, f"admin:{self.name}", _("Convite para administrar uma Entidade no Fechou Frete"),
			_("Você foi convidado para administrar uma Entidade no Fechou Frete. Entre em {0} com o seu CPF e este e-mail, toque em Administro uma Entidade e aceite o convite.").format(
				get_url("/emissor/entrar")
			), tela="entrar",
		)  # fmt: skip

	def on_update(self):
		if not self.flags.in_insert and self.has_value_changed("situacao") and self.situacao == "Retirado":
			auditoria.registrar("Admin de Entidade retirado", documento=self)
			papel_ativo.aplicar(self.pessoa)
