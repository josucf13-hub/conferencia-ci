import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from rota.frete import contratado, filas
from rota.frete.cadastro import EQUIPE
from rota.nucleo import auditoria, avisos, papel_ativo


class ValidacaodoCaminhoneiro(Document):
	def autoname(self):
		self.name = f"{self.caminhoneiro or self.pessoa}-{self.tipo}"  # uma linha por pessoa

	def validate(self):
		"""A equipe decide pelo formulário do Desk; o app grava pelo rota.frete.cadastro."""
		if self.flags.do_app or not self.has_value_changed("situacao"):
			return
		if self.situacao == "Recusada" and not (self.resposta or "").strip():
			frappe.throw(_("Escreva na Resposta ao caminhoneiro o que falta."))
		self.update({"fonte": EQUIPE, "decidir_ate": None, "conferido_em": now_datetime(), "conferido_por": frappe.session.user})

	def on_update(self):
		if self.has_value_changed("situacao") or self.has_value_changed("numero"):
			auditoria.registrar(
				"Validação do Caminhoneiro mudou",
				mudanca={"tipo": self.tipo, "situacao": self.situacao, "por": self.fonte},
				documento=self,
			)
		if self.fonte == EQUIPE and self.has_value_changed("situacao"):
			self._avisar()

	def _avisar(self):
		"""Quem esperava sabe da decisão da equipe sem precisar abrir o app toda hora."""
		quem = contratado.pessoas(frappe._dict(caminhoneiro=self.caminhoneiro)) if self.caminhoneiro else [papel_ativo.destino(self.pessoa, "motorista")]
		if self.situacao == "Em ordem":
			texto = _("Uma pessoa da nossa equipe conferiu: {0} em ordem.").format(self.tipo)
			fora = texto
		else:
			texto = _("Uma pessoa da nossa equipe conferiu e falta acertar: {0}.").format(self.tipo)
			fora = f"{texto}\n\n{_(filas.LEIA_NO_APP)}"
			texto = f"{texto}\n\n{self.resposta}"
		avisos.avisar(quem, "plataforma", f"{self.name}:{self.conferido_em}", _("Conferência do seu cadastro"), texto, fora, tela="frete")
