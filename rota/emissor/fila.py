"""Pedidos da tela que abrem o A1 do Emitente fora da emissão (ADR 0007: decifrado só no worker).

A consulta da cidade na NFS-e, a busca do MDF-e da transportadora e o encerramento do CIOT entram aqui: a
requisição só põe o pedido na fila e devolve `{"pedido": ...}`; o worker roda com o usuário de quem pediu, decifra
o A1 e guarda a resposta, que a tela relê em `resposta` a cada poucos segundos, como relê a Nota ao emitir.
"""

import frappe
from frappe import _

GUARDA = 600  # s que a resposta fica guardada para a tela ler
EXPIROU = "A resposta deste pedido não está mais aqui. Tente de novo."
FALHOU = "Não deu certo agora. Tente de novo em alguns minutos."


def pedir(metodo, **kwargs):
	"""Põe `metodo(**kwargs)` na fila. A resposta vem por `resposta(pedido)`."""
	pedido = frappe.generate_hash(length=20)
	frappe.cache.set_value(_chave(pedido), {"pendente": True}, expires_in_sec=GUARDA)
	frappe.enqueue(rodar, queue="short", pedido=pedido, metodo=metodo, kwargs=kwargs)
	return {"pedido": pedido}


def rodar(pedido, metodo, kwargs):
	"""O job: o que o método devolve vira `resultado`; a recusa dele (frappe.throw) vira `erro` para a tela."""
	try:
		resposta = {"resultado": frappe.get_attr(metodo)(**kwargs)}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o que o pedido gravou fica antes de a tela ler a resposta
	except frappe.ValidationError as erro:
		frappe.db.rollback()
		resposta = {"erro": str(erro)}
	except Exception:
		frappe.db.rollback()
		frappe.log_error(f"Pedido na fila: {metodo}")
		resposta = {"erro": _(FALHOU)}
	frappe.cache.set_value(_chave(pedido), resposta, expires_in_sec=GUARDA)


@frappe.whitelist(methods=["GET"])
def resposta(pedido: str):
	"""`{"pendente": True}` enquanto o worker não terminou; depois `{"resultado": ...}` ou `{"erro": "..."}`."""
	return frappe.cache.get_value(_chave(pedido)) or {"erro": _(EXPIROU)}


def _chave(pedido):
	# Com o usuário na chave, o pedido de um não é lido por outro (o job roda com o usuário de quem pediu).
	return f"rota:pedido:{frappe.session.user}:{pedido}"
