import frappe

from rota.nucleo import auditoria


class EventodeAuditoria(auditoria.SoInclusao):
	usuario = auditoria.pessoal("usuario")
	ip = auditoria.pessoal("ip")
	cpf = auditoria.pessoal("cpf")
	aparelho = auditoria.pessoal("aparelho")
	mudanca = auditoria.pessoal("mudanca")

	def before_insert(self):
		auditoria.preencher(self)


def on_doctype_update():
	# A conta diária dos prazos (auditoria.contar_da_conclusao) procura por aqui. Sem o índice, ela compara cada Dados do
	# Evento com todos os eventos, e o tempo cresce com o quadrado.
	frappe.db.add_index("Evento de Auditoria", ["referencia_tipo", "referencia_nome"], "referencia")
	# "Baixar meus dados" lê os eventos de uma pessoa: sem o índice, varre a auditoria inteira, que só cresce.
	frappe.db.add_index("Evento de Auditoria", ["pessoa"], "pessoa")
