"""Tabela de ICMS do contador (#58): uma linha por UF já criada para completar, papel Contador que só vê
as duas tabelas de ICMS (esta e a do autônomo) e trilha de cada mudança (track_changes no DocType)."""

import json
import re
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import today

from rota.nucleo import alertas, papel
from rota.nucleo.adaptadores import CERTIFICADO_PROPRIO

PAPEL = "Contador"
TIPOS = ("Normal", "Subcontratação")  # a linha do CT-e próprio e a do subcontratado (#86)


class AliquotadeICMS(Document):
	def validate(self):
		if not self.cst:
			return  # UF a completar: não emite (tributos.grupo_do_icms só lê linha com CST) e aparece no que falta
		if not (self.inicio_vigencia and self.fonte):
			frappe.throw(_("Com o CST, informe o início da vigência e a fonte."))
		if self.fim_vigencia and self.fim_vigencia < self.inicio_vigencia:
			frappe.throw(_("O fim da vigência vem depois do início."))
		if self.cst in ("00", "20", "60", "90") and not self.aliquota:
			frappe.throw(_("Com o CST {0}, informe a alíquota.").format(self.cst))
		if self.cst == "20" and not self.reducao_base:
			frappe.throw(_("Com o CST 20, informe a redução da base."))
		if self.cst not in ("20", "90") and self.reducao_base:
			frappe.throw(_("Redução da base só com o CST 20 ou 90."))
		if not 0 <= (self.aliquota or 0) <= 100 or not 0 <= (self.reducao_base or 0) < 100:
			frappe.throw(_("Alíquota e redução da base são percentuais de 0 a 100."))
		if not 0 <= (self.fcp or 0) <= 2:
			frappe.throw(_("O fundo de combate à pobreza vai de 0 a 2%."))
		if not 0 <= (self.credito_presumido or 0) <= 100 or (self.credito_presumido and self.cst not in ("60", "90")):
			frappe.throw(_("Crédito presumido de 0 a 100%, só com o CST 60 ou 90."))
		self.codigo_beneficio = (self.codigo_beneficio or "").strip().upper() or None
		if exige_beneficio(self.uf_inicio, self.cst) and not self.codigo_beneficio:
			frappe.throw(_("O estado {0} só autoriza o CT-e com isenção, não incidência ou redução de base se ele levar o código do "
				"benefício fiscal (cBenef). Informe o código da tabela do estado.").format(self.uf_inicio))  # fmt: skip
		if self.uf_inicio != "RJ" or self.cst not in ("20", "40") or self.codigo_beneficio:
			self.beneficio_fora_do_cte = 0
		elif not self.beneficio_fora_do_cte:
			frappe.throw(_("No RJ, isenção e redução de base levam o código do benefício (cBenef) no CT-e. Informe o código da "
				"Portaria SUCIEF 65/2019 ou marque que este benefício não vai no CT-e."))  # fmt: skip
		if self.codigo_beneficio:
			if self.cst == "00" or not re.fullmatch(r"[!-~]{8}|[!-~]{10}", self.codigo_beneficio):  # pattern do cBenef no XSD
				frappe.throw(_("O código do benefício tem 8 ou 10 caracteres e não vale com o CST 00."))
			if not 0 < (self.percentual_desonerado or 0) <= 100:
				sugerido = percentual_do_rj(self)
				frappe.throw(" ".join([
					_("Com o código do benefício, informe quanto do frete é ICMS desonerado, de 0 a 100%."),
					*([_("Pela fórmula do RJ, com a alíquota e o fundo desta linha: {0}%. Confira antes de usar.").format(sugerido)] if sugerido else []),
				]))  # fmt: skip


	def on_update(self):
		"""Fecha o aviso de emissao._avisar_beneficio_sem_linha: o par ganhou linha própria, ou a interna ficou sem benefício."""
		if not self.cst:
			return
		if self.uf_fim and self.uf_fim != self.uf_inicio:
			alertas.fechar(alvo_do_par(self.uf_inicio, self.uf_fim, self.tipo_servico))
		elif not self.codigo_beneficio:
			for uf in ufs():
				alertas.fechar(alvo_do_par(self.uf_inicio, uf, self.tipo_servico))


FALTA_LINHA = (
	"O frete de {0} para {1} usou a linha interna de {0}, que tem código de benefício. O código não vale entre estados, e o CT-e "
	"não o leva. Na tabela Aliquota de ICMS, crie a linha com início em {0} e fim em {1}. No ES, a emissão fica barrada até lá."
)


def alvo_do_par(inicio, fim, tipo):
	return f"ICMS de {inicio} para {fim}: falta a linha própria" + (" de subcontratação" if tipo == "Subcontratação" else "")


def ufs():
	return [uf for uf in frappe.get_meta("Aliquota de ICMS").get_field("uf_inicio").options.split("\n") if uf]


def papel_e_ufs():
	"""Papel Contador (Desk, só esta tabela) e uma linha vazia por UF e tipo de serviço que ainda não tem. Install e
	migrate.

	A permissão só existe nas três tabelas de tributos; o Module Profile esconde do menu o que o Frappe abre a todo usuário do Desk
	(ToDo, File, Contact...), deixando só o módulo Emissor, onde o Contador não lê outro DocType."""
	papel.garantir(PAPEL, desk_access=1)
	papel.so_o_modulo(PAPEL, "Emissor")
	for tipo in TIPOS:
		tem = set(_internas({"tipo_servico": tipo}))
		for uf in ufs():
			if uf not in tem:
				frappe.get_doc({"doctype": "Aliquota de ICMS", "tipo_servico": tipo, "uf_inicio": uf}).insert()
	_sugerir()


LIDA_EM = "2026-12-30"  # o dia da leitura das normas de carga.json


def _sugerir():
	"""A alíquota interna do frete de carga lida em 30/12/2026 na norma de cada estado (carga.json), só na linha em que o contador
	ainda não pôs nada. O CST fica com ele: a norma não o fixa, e há isenção que depende de quem paga. Sem CST não emite."""
	for uf, dados in json.loads(Path(__file__).with_name("carga.json").read_text(encoding="utf-8")).items():
		vazia = {"tipo_servico": "Normal", "uf_inicio": uf, **{c: ("is", "not set") for c in ("uf_fim", "cst", "fonte")}, "aliquota": 0}
		for linha in frappe.get_list("Aliquota de ICMS", vazia, pluck="name"):
			frappe.get_doc("Aliquota de ICMS", linha).update({**dados, "conferida_em": LIDA_EM}).save()


def exige_beneficio(uf, cst):
	"""ES: RICMS, art. 543-Z-Z-Z-Z-B (Decreto 5.630-R/2024), para o CT-e desde 01/07/2024. Nas outras UFs não achamos norma do CT-e."""
	return uf == "ES" and cst in ("20", "40", "41")


def percentual_do_rj(linha):
	"""O vICMSDeson do RJ em % do frete, só para sugerir ao contador (Resolução SEFAZ 720/2014, Parte II, Anexo XVIII, art. 3º,
	parágrafo único, e art. 4º, § 3º). A alíquota inclui o fundo de combate à pobreza (art. 2º, II, b). None: sem fórmula."""
	aliquota = ((linha.aliquota or 0) + (linha.fcp or 0)) / 100
	reducao = {"40": 1, "20": (linha.reducao_base or 0) / 100}.get(linha.cst)
	if linha.uf_inicio != "RJ" or reducao is None or not 0 < aliquota < 1:
		return None
	return round(100 * aliquota * reducao / (1 - aliquota), 4)  # as duas fórmulas do Anexo, com o preço isolado


def perfil_do_contador(doc, method=None):
	"""User.before_validate: quem é só Contador entra no Module Profile Contador (o validate copia os bloqueios)."""
	papeis = {r.role for r in doc.roles}
	if PAPEL in papeis and "System Manager" not in papeis and not doc.module_profile:
		doc.module_profile = PAPEL


def _internas(filters=None):
	"""UFs de início com linha interna (UF de fim vazia ou igual à de início)."""
	linhas = frappe.get_list("Aliquota de ICMS", filters=filters, fields=["uf_inicio", "uf_fim"])
	return [l.uf_inicio for l in linhas if l.uf_fim in (None, "", l.uf_inicio)]


def ufs_sem_aliquota():
	"""Pendência de produção: UF sem linha interna preenchida (com CST) que valha hoje ou depois, por tipo de serviço.
	Entre UFs o CST vem da linha interna (tributos.grupo_do_icms), então só ela conta."""
	itens = []
	for tipo, item in zip(TIPOS, ("Alíquota de ICMS a preencher pelo contador: {0}",
		"Alíquota de ICMS de subcontratação a preencher pelo contador: {0}")):  # fmt: skip
		completas = set(
			_internas({"tipo_servico": tipo, "cst": ("is", "set"), "fim_vigencia": ("is", "not set")})
			+ _internas({"tipo_servico": tipo, "cst": ("is", "set"), "fim_vigencia": (">=", today())})
		)
		faltam = [uf for uf in ufs() if uf not in completas]
		if faltam:
			quais = _("todos os estados") if len(faltam) == len(ufs()) else ", ".join(faltam)
			itens.append({"item": _(item).format(quais), "trava": CERTIFICADO_PROPRIO})
	return itens
