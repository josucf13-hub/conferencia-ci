from rota.nucleo import auditoria


class EventodeAuditoria(auditoria.SoInclusao):
	usuario = auditoria.pessoal("usuario")
	ip = auditoria.pessoal("ip")
	cpf = auditoria.pessoal("cpf")
	aparelho = auditoria.pessoal("aparelho")
	mudanca = auditoria.pessoal("mudanca")

	def before_insert(self):
		auditoria.preencher(self)
