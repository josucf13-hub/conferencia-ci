import frappe
from frappe import _
from frappe.core.doctype.version.version import get_diff
from frappe.model.document import Document

from rota.frete import contratacao, guarda
from rota.frete.contratado import conferir_um_so
from rota.nucleo import auditoria

PROCESSO = "processo_em_andamento"


class Frete(Document):
	def validate(self):
		conferir_um_so(self)
		if not self.is_new() and not self.flags.ignore_permissions:  # quem grava pelo app é o servidor; no Desk, a equipe
			self._so_o_processo()

	def on_update(self):
		if self.flags.in_insert or not self.has_value_changed(PROCESSO):
			return
		contratacao.guardar_os_pontos(self.name)
		auditoria.registrar("Processo em andamento marcado" if self.get(PROCESSO) else "Processo em andamento encerrado", documento=self)
		guarda.suspender(self.name, self.get(PROCESSO))

	def _so_o_processo(self):
		mudou = get_diff(self.get_doc_before_save(), self) or {}
		if any(mudou.get(x) for x in ("added", "removed", "row_changed")) or any(campo != PROCESSO for campo, *_resto in mudou.get("changed", [])):
			frappe.throw(_("No Frete, a equipe só marca o processo em andamento."))
