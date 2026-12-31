import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, get_datetime, get_fullname, getdate, now_datetime

from rota.frete import contratado, filas, moderacao
from rota.nucleo import auditoria, avisos, formatos
from rota.nucleo.documentos import so_documento


class BloqueiodoFrete(Document):
	def validate(self):
		"""A equipe bloqueia e libera pelo formulário do Desk; a decisão do recurso chega pelo Recurso do Bloqueio."""
		if self.is_new():
			self._quem()
			agora = now_datetime()
			self.update({"situacao": "Bloqueado", "bloqueado_em": agora, "recurso_ate": add_days(getdate(), moderacao.DIAS_DO_RECURSO)})
			na_hora = self.motivo in moderacao.NA_HORA
			self.vale_em = agora if na_hora else get_datetime(add_days(self.recurso_ate, 1))
		elif self.has_value_changed("situacao"):
			if self.situacao == "Bloqueado":
				frappe.throw(_("Este bloqueio já acabou. Para bloquear de novo, faça um registro novo."))
			if not self.flags.pelo_recurso and frappe.db.exists(moderacao.RECURSO, {"bloqueio": self.name, "situacao": "Aberta"}):
				frappe.throw(_("Há recurso aberto. Decida pela fila Recursos de bloqueio."))
			if not (self.liberacao or "").strip():
				frappe.throw(_("Escreva por que liberou: a pessoa lê este texto."))
			self.liberado_em = now_datetime()

	def after_insert(self):
		auditoria.registrar("Frete novo bloqueado", {"motivo": self.motivo}, documento=self)
		quando = (
			_("O bloqueio já vale.") if self.motivo in moderacao.NA_HORA
			else _("O bloqueio passa a valer em {0}, se você não recorrer antes.").format(formatos.data(self.vale_em))
		)  # fmt: skip
		prazo = _("Você pode recorrer até {0} na tela Frete do app. A plataforma decide em até {1} dias úteis.").format(
			formatos.data(self.recurso_ate), moderacao.DIAS_UTEIS_DA_DECISAO
		)
		partes = (_("A plataforma bloqueou Frete novo no seu cadastro. Motivo: {0}.").format(_(self.motivo)), self.descricao, quando, _(moderacao.CONTINUAM), prazo)
		fora = (_("A plataforma bloqueou Frete novo no seu cadastro. O motivo está no app, em Avisos."), *partes[2:])
		self.avisar("bloqueado", _("Frete novo bloqueado"), "\n\n".join(partes), "\n\n".join(fora), tela="frete")

	def on_update(self):
		if self.flags.in_insert or not self.has_value_changed("situacao"):
			return
		auditoria.registrar("Frete novo liberado", documento=self)
		if not self.flags.pelo_recurso:  # o recurso avisa a decisão dele
			texto = _("O bloqueio acabou. Você já pode pegar e publicar Frete novo.")
			self.avisar("liberado", _("Frete novo liberado"), f"{texto}\n\n{self.liberacao}", f"{texto}\n\n{_(filas.LEIA_NO_APP)}")

	def avisar(self, ocasiao, assunto, texto, fora, tela="frete/avisos"):
		"""O motivo e o que a equipe escreveu ficam no app: falam da pessoa."""
		if len(self.documento) == 11:
			pessoas = [frappe.db.get_value("Pessoa", {"cpf": self.documento})]
		else:
			pessoas = contratado.pessoas_da_empresa(frappe.db.get_value("Empresa", {"cnpj": self.documento}))
		avisos.avisar(pessoas, "plataforma", f"{self.name}:{ocasiao}", assunto, texto, fora, tela=tela)

	def _quem(self):
		"""O CPF da pessoa ou o CNPJ da Empresa. O CNPJ de um TAC vira o CPF dele: é a pessoa que pega Frete."""
		numero = so_documento(self.documento)
		nome = len(numero) == 14 and frappe.db.get_value("Empresa", {"cnpj": numero}, "razao_social")
		if not nome:
			pessoa = frappe.db.get_value("Pessoa", {"cpf": numero}) if len(numero) == 11 else frappe.db.get_value("Emitente", {"cnpj": numero}, "pessoa")
			if not numero or not pessoa:
				frappe.throw(_("Não há cadastro com este CPF ou CNPJ."))
			numero = frappe.db.get_value("Pessoa", pessoa, "cpf")
			nome = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa}, "nome") or get_fullname(frappe.db.get_value("Pessoa", pessoa, "usuario"))
		self.update({"documento": numero, "nome": nome})
