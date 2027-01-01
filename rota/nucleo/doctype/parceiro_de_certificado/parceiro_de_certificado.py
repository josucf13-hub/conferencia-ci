import frappe
from frappe import _
from frappe.core.doctype.user.user import generate_keys
from frappe.model.document import Document

from rota.nucleo import auditoria


class ParceirodeCertificado(Document):
	def before_insert(self):
		# Usuário só da API, sem papel: a credencial é dele e não abre nada além da porta do parceiro.
		self.usuario = (
			frappe.get_doc(
				{
					"doctype": "User",
					"email": f"parceiro-{frappe.generate_hash(length=12)}@api.invalid",
					"first_name": self.nome,
					"user_type": "Website User",
					"send_welcome_email": 0,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def on_update(self):
		if self.has_value_changed("situacao"):
			auditoria.registrar(
				f"Parceiro {self.situacao.lower()}",
				mudanca={"parceiro": self.name, "limite_diario": self.limite_diario},
				documento=self,
			)


@frappe.whitelist(methods=["POST"])
def gerar_credencial(parceiro: str):
	"""Nova credencial do parceiro (a anterior deixa de valer). O segredo aparece só nesta resposta."""
	frappe.only_for("System Manager")
	doc = frappe.get_doc("Parceiro de Certificado", parceiro)
	credencial = generate_keys(doc.usuario)
	auditoria.registrar("Credencial do parceiro gerada", mudanca={"parceiro": doc.name}, documento=doc)
	return credencial
