import frappe
from frappe import _
from frappe.model.document import Document

from rota.nucleo import auditoria

CONTROLE = ("sal", "apagar_em", "sal_do_acesso", "resumo_do_acesso", "apagar_acesso_em")


class DadosdoEvento(Document):
	"""Quem, IP, CPF, aparelho e o que mudou de um Evento de Auditoria. Só a suspensão muda; só o job apaga."""

	def validate(self):
		if not self.is_new() and any(self.has_value_changed(c) for c in (*auditoria.PESSOAIS, *CONTROLE)):
			frappe.throw(_("No {0} só muda a suspensão por processo em andamento.").format(_(self.doctype)))

	def on_trash(self):
		frappe.throw(_("{0} só se apaga no fim do prazo, pelo job diário.").format(_(self.doctype)))
