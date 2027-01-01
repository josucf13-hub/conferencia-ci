import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Coalesce

from rota.nucleo import formatos, municipios
from rota.nucleo.documentos import so_digitos

PAA, A1 = "PAA", "A1"  # os dois caminhos de emissão (ADR 0005), como a Suspensão os grava


def no_paa(emitente):
	"""O caminho do Emitente (ADR 0005): o autônomo, que tem CPF e não tem CNPJ, emite pelo PAA da CNTA; os
	outros, com o próprio A1. `emitente`: o nome, o Emitente ou um dict com cpf e cnpj."""
	if isinstance(emitente, str):
		emitente = frappe.db.get_value("Emitente", emitente, ["cnpj", "cpf"], as_dict=True) or {}
	return bool(emitente.get("cpf") and not emitente.get("cnpj"))


def caminho(emitente):
	return PAA if no_paa(emitente) else A1


def do_cpf(pessoa, criar=False):
	"""O Emitente do autônomo (CPF, sem CNPJ), ou None. `criar`: faz um se ele ainda não tem."""
	nome = frappe.db.get_value("Emitente", {"cpf": pessoa.cpf})
	if nome:
		return frappe.get_doc("Emitente", nome)
	if not criar:
		return None
	return frappe.get_doc(
		{
			"doctype": "Emitente",
			"cpf": pessoa.cpf,
			"pessoa": pessoa.name,
			"razao_social": frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa.name}, "nome"),
			"serie_cte": 970,  # faixa do CPF no PAA; a do vínculo vale mais (#64)
			"serie_mdfe": 970,
		}
	).insert(ignore_permissions=True)


def onde_paa(emitente):
	"""O `no_paa` numa consulta do query builder; `emitente` é a tabela Emitente da consulta."""
	return (Coalesce(emitente.cpf, "") != "") & (Coalesce(emitente.cnpj, "") == "")


class Emitente(Document):
	@property
	def rntrc_na_antt(self):
		return formatos.resposta_da_antt(frappe.parse_json(self.rntrc_antt)) if self.get("rntrc_antt") else None

	def no_paa(self):
		return no_paa(self)

	def validate(self):
		# Formatos do XSD do CT-e 4.00 (tiposGeralCTe): TIe, TSerie e TNF (número de 1 a 999999999).
		self.inscricao_estadual = re.sub(r"[.\-/\s]", "", self.inscricao_estadual or "") or None
		if self.inscricao_estadual and (not re.fullmatch(r"\d{2,14}", self.inscricao_estadual) or not int(self.inscricao_estadual)):
			frappe.throw(_("A inscrição estadual tem de 2 a 14 números. Quem emite CT-e não usa ISENTO."))
		self.inscricao_municipal = (self.inscricao_municipal or "").strip() or None  # TSInscMun: até 15, como a prefeitura escreve
		# TEndereco do CT-e 4.00: CEP com 8 números e cMun com os 7 do código IBGE.
		self.uf = (self.uf or "").strip().upper() or None
		self.cep = so_digitos(self.cep) or None
		if self.cep and len(self.cep) != 8:
			frappe.throw(_("O CEP tem 8 números."))
		# A pessoa escolhe a cidade; o estado e o código vêm da lista do IBGE. Cadastro antigo que não mudou não trava o A1 novo.
		if not self.codigo_municipio or any(self.has_value_changed(c) for c in ("municipio", "uf", "codigo_municipio")):
			municipios.preencher(self, "municipio", "uf", "codigo_municipio")
		for campo, nome in (("serie_cte", "CT-e"), ("serie_mdfe", "MDF-e")):
			if not 0 <= (self.get(campo) or 0) <= 999:
				frappe.throw(_("A série do {0} vai de 0 a 999.").format(nome))
		if 890 <= (self.serie_cte or 0) <= 899:  # MOC do CT-e, regra G006
			frappe.throw(_("A SEFAZ reserva as séries de 890 a 899 do CT-e. Escolha outra."))
		if self.cnpj and 920 <= (self.serie_mdfe or 0) <= 969:  # MOC do MDF-e, regra F69
			frappe.throw(_("As séries de 920 a 969 do MDF-e são de quem emite com CPF. Escolha outra."))
		if not 1 <= (self.serie_dps or 1) <= 49999:  # Anexo I da NFS-e, E0010: a faixa do aplicativo próprio
			frappe.throw(_("A série da DPS vai de 1 a 49999."))
		for campo, nome in (("ultimo_numero_cte", "CT-e"), ("ultimo_numero_mdfe", "MDF-e")):
			if not 0 <= (self.get(campo) or 0) <= 999999998:
				frappe.throw(_("O último número do {0} vai de 0 a 999.999.998.").format(nome))
