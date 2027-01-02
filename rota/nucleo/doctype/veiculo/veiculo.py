import re

import frappe
from frappe import _
from frappe.model.document import Document

from rota.nucleo import auditoria, formatos, parecer
from rota.nucleo.documentos import documento_valido, so_digitos, so_documento

CAMPOS_VEICULO = (  # o que a tela do TAC e a da frota da Empresa mandam
	"tipo", "placa", "tara", "cap_kg", "eixos", "tp_rod", "tp_car", "uf",
	"proprietario_sou_eu", "proprietario_nome", "proprietario_documento", "proprietario_rntrc",
)  # fmt: skip
MAXIMO = 3  # do Caminhoneiro, de cada tipo; de tração, só com o Frete ligado, em que ele escolhe quem dirige (#112). Sem ele, 1
CONTA = ("pix", "banco", "agencia")  # onde a pessoa recebe o frete


def gravar_veiculo(veiculo, campos):
	"""Grava o Veículo, do TAC ou da frota da Empresa, com os `campos` da tela, e registra na auditoria."""
	veiculo.update({c: campos[c] for c in CAMPOS_VEICULO if c in campos})
	veiculo.save(ignore_permissions=True)
	auditoria.registrar("Veículo salvo", mudanca={"placa": veiculo.placa, "tipo": veiculo.tipo}, documento=veiculo)


def conferir_conta(doc):
	"""Onde a pessoa recebe o frete, com os tamanhos do infBanc (mdfeModalRodoviario_v3.00.xsd): PIX ou banco e agência."""
	doc.update({c: (doc.get(c) or "").strip() or None for c in CONTA})
	if doc.pix and not 2 <= len(doc.pix) <= 60:
		frappe.throw(_("Chave PIX inválida."))
	if bool(doc.banco) != bool(doc.agencia) or (doc.banco and not re.fullmatch(r"\d{3,5}", doc.banco)):
		frappe.throw(_("Informe o código do banco (3 a 5 números) e a agência."))
	# Só o que a pessoa acabou de mudar: banco que saiu da lista do Banco Central não trava o cadastro antigo.
	if doc.banco and doc.has_value_changed("banco") and not frappe.db.exists("Banco", {"name": doc.banco, "ativo": 1}):
		frappe.throw(_("O banco {0} não está na lista do Banco Central. Escolha o seu na lista.").format(doc.banco))


class Veiculo(Document):
	def validate(self):
		self._fix_numeric_types()  # a leitura do documento manda os eixos como texto
		self.placa = re.sub(r"[^A-Za-z0-9]", "", self.placa or "").upper()
		# Os três formatos da placa no XSD do MDF-e (antigo, intermediário e Mercosul).
		if not re.fullmatch(r"[A-Z]{3}\d{4}|[A-Z]{3}\d[A-Z0-9]\d{2}", self.placa):
			frappe.throw(_("Placa inválida."))
		if not 1 <= (self.tara or 0) <= 999999:
			frappe.throw(_("Informe a tara em kg, de 1 a 999.999."))
		if self.tipo == "Tração" and not self.tp_rod:
			frappe.throw(_("Toque no tipo do caminhão."))
		if not self.tp_car:
			frappe.throw(_("Toque no tipo da carroceria."))
		if not self.uf:
			frappe.throw(_("Informe a UF da placa."))
		if self.tipo == "Reboque":
			self.tp_rod = None
			if not 1 <= (self.cap_kg or 0) <= 999999:  # capKG é obrigatório no veicReboque do MDF-e
				frappe.throw(_("Informe a capacidade do reboque em kg, de 1 a 999.999."))
		minimo = 2 if self.tipo == "Tração" else 1
		if self.eixos and not minimo <= self.eixos <= 4:  # regra B101 do DCS PEF do CIOT
			frappe.throw(_("Informe de {0} a 4 eixos.").format(minimo))
		self._conferir_proprietario()
		self._conferir_quantidade()

	def _conferir_proprietario(self):
		if self.proprietario_sou_eu:
			self.proprietario_nome = self.proprietario_documento = self.proprietario_rntrc = None
			return
		self.proprietario_documento = so_documento(self.proprietario_documento)
		if not self.proprietario_nome or not documento_valido(self.proprietario_documento):  # MOC do MDF-e, F103 e F104 (718, 719)
			frappe.throw(_("Informe o nome e o CPF ou CNPJ do proprietário."))
		self.proprietario_rntrc = so_digitos(self.proprietario_rntrc) or None
		if self.proprietario_rntrc and len(self.proprietario_rntrc) != 8:
			frappe.throw(_("RNTRC do proprietário inválido. São 8 números."))

	def _conferir_quantidade(self):
		# Do Caminhoneiro ou da frota da Empresa (#87), nunca dos dois nem de nenhum.
		if bool(self.caminhoneiro) == bool(self.empresa):
			frappe.throw(_("O veículo é do Caminhoneiro ou da Empresa."))
		dono = {"empresa": self.empresa} if self.empresa else {"caminhoneiro": self.caminhoneiro}
		outros = frappe.db.get_all(
			"Veiculo", filters={**dono, "name": ["!=", self.name or ""]}, fields=["tipo", "placa"]
		)
		if any(v.placa == self.placa for v in outros):
			frappe.throw(_("A placa {0} já está no seu cadastro.").format(formatos.placa(self.placa)))
		if not self.caminhoneiro or not (self.is_new() or self.has_value_changed("tipo")):  # quem já tem 2 ou 3 fica com eles
			return
		um_so = self.tipo == "Tração" and not parecer.frete_ligado()
		if sum(v.tipo == self.tipo for v in outros) >= (1 if um_so else MAXIMO):
			if um_so:
				frappe.throw(_("Só cabe 1 veículo de tração."))
			frappe.throw(_("Só cabem 3 veículos de tração.") if self.tipo == "Tração" else _("Só cabem 3 reboques."))
