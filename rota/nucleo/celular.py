"""Notificação do celular: a fronteira com o Google (FCM) e a Apple (APNs), trocada pelo ambiente (#121).

Só o Simulado envia. O adaptador de verdade entra no lugar do `SemConta` quando houver a conta do Firebase e a chave da
Apple; até lá, fora do Simulado o app do Frete não abre (`app_nativo`). O endereço que o app registra é o nativo de cada sistema, então o envio sai daqui direto
para o Google ou para a Apple, sem o serviço de push da Expo no meio.
"""

import frappe
from frappe import _

from rota.nucleo import adaptadores


def enviar(token, sistema, titulo, texto):
	"""`sistema`: android ou ios. False se o app saiu do celular: o endereço não serve mais. Outro erro lança."""
	return adaptadores.adaptador("celular").enviar(token, sistema, titulo, texto)


class Simulado(adaptadores.Simulador):
	nome = "Notificação do celular"
	respostas = ("Entregar", "Falha no envio", "App removido do celular")
	trava = adaptadores.APP  # no navegador, o aviso chega por e-mail e na tela Avisos (#127)

	def enviar(self, token, sistema, titulo, texto):
		resposta = self.proxima_resposta()
		if resposta == "Falha no envio":
			frappe.throw(_("Não conseguimos enviar a notificação agora."))
		if resposta == "App removido do celular":
			return False
		frappe.get_doc({"doctype": "Notificacao Simulada", "token": token, "titulo": titulo, "texto": texto}).insert(ignore_permissions=True)
		return True


class SemConta(adaptadores.SemContrato):
	falta = "falta a conta do Firebase e a chave da Apple"

	def enviar(self, token, sistema, titulo, texto):
		self._recusar()
