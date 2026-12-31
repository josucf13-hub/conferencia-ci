import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import filas, moderacao
from rota.nucleo import auditoria


class RecursodoBloqueio(Document):
	def validate(self):
		"""A equipe decide pelo formulário do Desk; o recurso entra por rota.frete.moderacao."""
		if not self.is_new() and self.has_value_changed("situacao"):
			filas.decidir(self)
			if frappe.db.get_value(moderacao.BLOQUEIO, self.bloqueio, "situacao") == "Liberado":
				frappe.throw(_("O bloqueio já acabou. Para bloquear de novo, faça um bloqueio novo."))

	def on_update(self):
		if self.flags.in_insert or not self.has_value_changed("situacao"):
			return
		auditoria.registrar("Recurso do bloqueio decidido", {"situacao": self.situacao}, documento=self)
		bloqueio = frappe.get_doc(moderacao.BLOQUEIO, self.bloqueio)
		liberado = self.situacao == "Liberado"
		if liberado:
			bloqueio.update({"situacao": "Liberado", "liberacao": self.resposta})
		else:
			bloqueio.vale_em = bloqueio.vale_em or self.decidido_em
		bloqueio.flags.pelo_recurso = True
		bloqueio.save()
		texto = _("A plataforma aceitou o seu recurso. Você já pode pegar e publicar Frete novo.") if liberado else _("A plataforma manteve o bloqueio de Frete novo. {0}").format(_(moderacao.CONTINUAM))
		bloqueio.avisar(f"{self.name}:{self.decidido_em}", _("Decisão do seu recurso"), f"{texto}\n\n{self.resposta}", f"{texto}\n\n{_(filas.LEIA_NO_APP)}")
