import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from rota.nucleo import auditoria

EQUIPE = "Equipe da plataforma"


class ValidacaodoCaminhoneiro(Document):
	def autoname(self):
		self.name = f"{self.caminhoneiro or self.pessoa}-{self.tipo}"  # uma linha por pessoa

	def validate(self):
		"""A equipe decide pelo formulário do Desk; o app grava pelo rota.frete.cadastro."""
		if self.flags.do_app or not self.has_value_changed("situacao"):
			return
		if self.situacao == "Recusada" and not (self.resposta or "").strip():
			frappe.throw(_("Escreva na Resposta ao caminhoneiro o que falta."))
		self.update({"fonte": EQUIPE, "conferido_em": now_datetime(), "conferido_por": frappe.session.user})

	def on_update(self):
		if self.has_value_changed("situacao") or self.has_value_changed("numero"):
			auditoria.registrar(
				"Validação do Caminhoneiro mudou",
				mudanca={"tipo": self.tipo, "situacao": self.situacao, "por": self.fonte},
				documento=self,
			)
