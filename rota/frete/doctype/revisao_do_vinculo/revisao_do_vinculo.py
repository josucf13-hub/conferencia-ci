import frappe
from frappe import _
from frappe.model.document import Document

from rota.frete import contratado, filas
from rota.nucleo import auditoria, avisos


class RevisaodoVinculo(Document):
	def validate(self):
		"""A equipe decide pelo formulário do Desk; o pedido entra por rota.frete.empregado."""
		if not self.flags.do_app and self.has_value_changed("situacao"):
			filas.decidir(self)

	def on_update(self):
		if self.flags.do_app or not self.has_value_changed("situacao"):
			return
		auditoria.registrar("Revisão da marca de empregado decidida", {"situacao": self.situacao}, documento=self)
		ocasiao, razao = f"{self.name}:{self.decidido_em}", frappe.db.get_value("Empresa", self.empresa, "razao_social")
		if self.situacao == "Liberada":
			m = frappe.get_doc("Motorista", self.motorista)
			m.empregado = 0
			m.save()
			auditoria.registrar("Marca de empregado mudou", {"empregado": 0, "revisao": self.name}, documento=m)
			texto = _("Uma pessoa da nossa equipe conferiu e tirou a marca de empregado de {0} em {1}. O Frete entre os dois pode ser fechado no app.")
			avisos.avisar(contratado.pessoas_da_empresa(self.empresa), "plataforma", f"empresa:{ocasiao}", _("A marca de empregado saiu"), *self._textos(texto, razao), tela="frete/avisos")
		else:
			texto = _("Uma pessoa da nossa equipe conferiu e manteve a marca de empregado de {0} em {1}.")
		pessoa = frappe.db.get_value("Pessoa", {"cpf": frappe.db.get_value("Motorista", self.motorista, "cpf")})
		avisos.avisar([pessoa], "plataforma", ocasiao, _("Revisão da marca de empregado"), *self._textos(texto, razao), tela="frete/avisos")

	def _textos(self, texto, razao):
		"""O do app e o de fora: quem é empregado de quem, e o que a equipe escreveu, ficam no app."""
		return f"{texto.format(self.nome, razao)}\n\n{self.resposta}", f"{texto.format(_('um motorista'), _('uma Empresa'))}\n\n{_(filas.LEIA_NO_APP)}"
