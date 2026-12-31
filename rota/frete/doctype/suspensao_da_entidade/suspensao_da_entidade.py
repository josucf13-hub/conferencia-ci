import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, getdate, now_datetime

from rota.frete import entidade, filas, moderacao
from rota.nucleo import auditoria, avisos, papel_ativo


class SuspensaodaEntidade(Document):
	def validate(self):
		"""A Entidade suspende e o membro recorre pelo app (rota.frete.entidade); a equipe decide o recurso no Desk."""
		if self.is_new():
			self.update({"situacao": "Sem recurso", "suspenso_em": now_datetime(), "recurso_ate": add_days(getdate(), moderacao.DIAS_DO_RECURSO)})
		elif self.has_value_changed("situacao") and not self.flags.do_app:
			if self.get_doc_before_save().situacao != "Aberta" or self.situacao not in ("Mantida", "Anulada"):
				frappe.throw(_("A equipe só decide recurso aberto: escolha Mantida ou Anulada."))
			filas.decidir(self)

	def after_insert(self):
		auditoria.registrar("Benefícios da Entidade suspensos", {"motivo": self.motivo}, documento=self)
		self._no_cadastro("Aprovado", "Suspenso")
		self.avisar(
			"suspensa", _("A sua Entidade suspendeu os benefícios"),
			_("A sua Entidade suspendeu os benefícios dela para você. {0} O motivo está na tela Frete do app. Se discordar, recorra por lá em até {1} dias: quem decide é a plataforma.").format(
				_(entidade.CONTINUA), moderacao.DIAS_DO_RECURSO
			),
		)

	def on_update(self):
		if self.flags.in_insert or not self.has_value_changed("situacao"):
			return
		if self.situacao in ("Anulada", "Retirada"):
			self._no_cadastro("Suspenso", "Aprovado")
		if self.situacao == "Aberta":
			auditoria.registrar("Recurso contra a Entidade recebido", documento=self)
			return
		auditoria.registrar("Suspensão da Entidade decidida", {"situacao": self.situacao}, documento=self)
		if self.situacao == "Retirada":
			self.avisar(self.situacao, _("A suspensão acabou"), _("A sua Entidade retirou a suspensão. Os benefícios dela voltaram."))
			return
		texto = _("A plataforma aceitou o seu recurso. Os benefícios da sua Entidade voltaram.") if self.situacao == "Anulada" else _("A plataforma manteve a suspensão dos benefícios da sua Entidade. {0}").format(_(entidade.CONTINUA))
		self.avisar(self.situacao, _("Decisão do seu recurso"), f"{texto}\n\n{self.resposta}", f"{texto}\n\n{_(filas.LEIA_NO_APP)}")

	def _no_cadastro(self, de, para):
		"""Os benefícios seguem o cadastro. Quem já trocou de Entidade não muda."""
		frappe.db.set_value("Caminhoneiro", {"name": self.caminhoneiro, "entidade_origem": self.entidade, "entidade_situacao": de}, "entidade_situacao", para)
		entidade.conferir_patrocinio(self.caminhoneiro)

	def avisar(self, ocasiao, assunto, texto, fora=None):
		"""Sem o nome da Entidade: filiação é dado sensível, e o aviso passa por fora do app."""
		avisos.avisar([papel_ativo.do_caminhoneiro(self.caminhoneiro)], "plataforma", f"{self.name}:{ocasiao}", assunto, texto, fora, tela="frete/avisos" if fora else "frete")
