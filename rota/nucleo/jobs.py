"""Os jobs que percorrem uma lista: um item com erro não prende os outros."""

import frappe
from frappe.utils import add_days, now_datetime
from rq.timeouts import JobTimeoutException


def um_a_um(titulo, itens, acao):
	"""Roda `acao` em cada item (o nome do registro, ou uma tupla que começa por ele) e grava um por vez. O que falha vai ao
	Error Log, uma vez por dia, e espera a próxima volta do job."""
	for item in itens:
		try:
			acao(item)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o rollback do próximo que falhar não leva este
		except JobTimeoutException:  # o tempo do job acabou: o item não tem culpa, e os que faltam ficam para a próxima volta
			frappe.db.rollback()
			raise
		except Exception:
			frappe.db.rollback()
			frappe.clear_last_message()
			erro = f"{titulo}: {item if isinstance(item, str) else item[0]}"
			if not frappe.db.exists("Error Log", {"method": erro, "creation": [">", add_days(now_datetime(), -1)]}):
				frappe.log_error(erro)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit  # nem o registro do erro
