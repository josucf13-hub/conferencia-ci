import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import atribuicao, contratado, filas
from rota.nucleo import auditoria, avisos


class RevisaodaAgenda(Document):
	def autoname(self):
		self.name = f"{self.carga}-{self.caminhoneiro or self.motorista}"  # uma linha por pessoa

	def validate(self):
		"""A equipe decide pelo formulário do Desk; o pedido entra por rota.frete.agenda."""
		if self.flags.do_app or not self.has_value_changed("situacao"):
			return
		filas.decidir(self)

	def on_update(self):
		if self.flags.do_app or not self.has_value_changed("situacao"):
			return
		auditoria.registrar("Revisão de agenda decidida", {"situacao": self.situacao}, documento=self)
		if self.motorista:
			return atribuicao.avisar_da_revisao(self)
		if self.situacao != "Liberada":
			texto = _("Uma pessoa da nossa equipe conferiu a sua agenda e manteve o bloqueio para a Carga {0}.")
		elif frappe.db.exists("Frete", {"carga": self.carga, "caminhoneiro": self.caminhoneiro, "situacao": "Contratado"}):
			texto = _("Uma pessoa da nossa equipe conferiu a sua agenda e liberou a troca do caminhão na Carga {0}. Confirme a troca no app.")
		else:
			texto = _("Uma pessoa da nossa equipe conferiu a sua agenda e liberou a Carga {0}. Ela não ficou reservada: veja no app se ainda está aberta.")
		texto = texto.format(self.carga)
		avisos.avisar(
			contratado.pessoas(frappe._dict(caminhoneiro=self.caminhoneiro)), "plataforma", f"{self.name}:{self.decidido_em}", _("Revisão da sua agenda"),
			f"{texto}\n\n{self.resposta}", f"{texto}\n\n{_(filas.LEIA_NO_APP)}", tela="frete/avisos",
		)  # fmt: skip
