import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from rota.nucleo import parecer, plano
from rota.nucleo.documentos import cnpj_valido, so_documento

NIVEIS = 3  # a rede tem até 3 níveis, contando a primeira Entidade (docs/fluxos.md)


class Entidade(Document):
	def validate(self):
		self.cnpj = so_documento(self.cnpj) or None
		if self.cnpj and not cnpj_valido(self.cnpj):
			frappe.throw(_("CNPJ inválido."))
		self.convite = self.convite or frappe.generate_hash(length=12)
		acima = plano.cadeia(self.entidade_pai)
		self._conferir_a_rede(acima)
		self._conferir_o_repasse(acima)
		# Até o parecer jurídico sobre a gratuidade do PAA, a cadeia da CNTA não recebe repasse, em nenhum ambiente (#90).
		if flt(self.percentual_repasse) and plano.na_cadeia_da_cnta(self) and not parecer.registrado(parecer.CADEIA_DA_CNTA):
			frappe.throw(_("Na cadeia da CNTA o repasse fica em zero até o parecer jurídico."))

	def _conferir_a_rede(self, acima):
		if self.name in [e.name for e in acima]:
			frappe.throw(_("Uma Entidade não pode ficar abaixo dela mesma."))
		abaixo = 0 if self.is_new() else plano.niveis_abaixo(self.name)
		if len(acima) + 1 + abaixo > NIVEIS:
			frappe.throw(_("A rede de Entidades tem no máximo {0} níveis.").format(NIVEIS))

	def _conferir_o_repasse(self, acima):
		"""Repasse sem fachada (docs/fluxos.md): CNPJ e subconta próprios; o titular, a equipe confere."""
		if self.cnpj and self.cnpj in [e.cnpj for e in acima]:
			frappe.throw(_("O CNPJ precisa ser diferente do CNPJ das Entidades acima."))
		if self.carteira_asaas and frappe.db.exists("Entidade", {"carteira_asaas": self.carteira_asaas, "name": ["!=", self.name]}):
			frappe.throw(_("Esta subconta já é de outra Entidade."))
		mudou = any(self.has_value_changed(c) for c in ("cnpj", "carteira_asaas", "entidade_pai"))
		if not self.is_new() and mudou and not self.has_value_changed("repasse_revisado"):
			self.repasse_revisado = 0
		if self.repasse_revisado and not (self.cnpj and self.carteira_asaas):
			frappe.throw(_("Informe o CNPJ e a subconta antes de marcar o repasse como conferido."))
