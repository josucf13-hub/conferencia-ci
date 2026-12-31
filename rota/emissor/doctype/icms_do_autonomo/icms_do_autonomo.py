"""ICMS do autônomo (TAC pessoa física) por UF de início: quem recolhe, conforme quem contrata tem inscrição ou não.

O autônomo é contribuinte do ICMS (LC 87/1996, art. 4º). O estado pode passar o pagamento a quem contrata (Convênio
ICMS 25/90, cláusula segunda); se não passar, ele paga antes de sair (cláusula terceira). O CT-e dele sai sem o valor
desse ICMS (tributos.grupo_do_icms), então o app avisa antes de emitir. A tabela é mantida no Desk; a carga inicial
(carga.json) foi lida em 30/12/2026 nas normas que cada linha cita. Só avisa: não calcula, não recolhe e não trava.
"""

import json
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, today

from rota.nucleo import formatos
from rota.emissor import nfse
from rota.nucleo.adaptadores import CNTA
from rota.nucleo.doctype.emitente.emitente import no_paa

DOCTYPE = "ICMS do Autonomo"
CONFERIDO_EM = "2026-12-30"
SEM_VALOR = "O CT-e sai sem o valor desse ICMS: o app não calcula nem paga por você."
SEM_REGRA = (
	"Ainda não temos a regra deste estado conferida. Isso não quer dizer que não há imposto: confirme na Fazenda do "
	"estado antes de sair. Pela regra nacional, se quem contrata não for o responsável, quem paga é você, antes de "
	"começar a viagem (Convênio ICMS 25/90, cláusula terceira)."
)
SUBCONTRATACAO = (
	"Você foi subcontratado: quem paga o ICMS é a transportadora que contratou você, se ela tiver inscrição no estado de "
	"saída. Se não tiver, quem paga é você, antes de sair (Convênio ICMS 25/90, cláusulas primeira e terceira). Confirme com ela."
)
OUTRO_ESTADO = "Se a inscrição de quem contrata é só de outro estado, confirme na Fazenda antes de sair."
REGRA_NACIONAL = "É a regra nacional (Convênio ICMS 25/90, cláusula terceira): confirme na Fazenda do estado."


class ICMSdoAutonomo(Document):
	def validate(self):
		if self.fim_vigencia and getdate(self.fim_vigencia) < getdate(self.inicio_vigencia):
			frappe.throw(_("O fim da vigência vem depois do início."))
		if self.isencao_fim and not self.isencao_interna:
			frappe.throw(_("Com o fim da isenção, escreva a isenção."))


def semear():
	"""A linha de cada UF que ainda não tem nenhuma; não mexe no que o Desk já mudou. Install e migrate."""
	tabela = frappe.qb.DocType(DOCTYPE)
	tem = set(frappe.qb.from_(tabela).select(tabela.uf).run(pluck=True))
	for uf, dados in json.loads(Path(__file__).with_name("carga.json").read_text(encoding="utf-8")).items():
		if uf not in tem:
			frappe.get_doc({"doctype": DOCTYPE, "uf": uf, "inicio_vigencia": CONFERIDO_EM, "conferido_em": CONFERIDO_EM, **dados}).insert()


def _validas(data):
	"""{uf: linha} com a vigência que cobre `data`; a que começou por último vence. O caminhoneiro não lê a tabela no
	Desk, mas o aviso é público: por isso a leitura direta (ADR 0004)."""
	tabela = frappe.qb.DocType(DOCTYPE)
	linhas = (
		frappe.qb.from_(tabela).select("*").where(tabela.inicio_vigencia <= getdate(data)).orderby(tabela.inicio_vigencia)
	).run(as_dict=True)
	return {l.uf: l for l in linhas if not l.fim_vigencia or l.fim_vigencia >= getdate(data)}


def avisos(doc):
	"""[{"uf", "texto"}] por UF onde a viagem começa, para mostrar antes de emitir; vazio fora do caminho da CNTA."""
	if not doc.emitente or not no_paa(doc.emitente) or nfse.na_cidade(doc):
		return []
	destinos = {}
	for g in doc.grupos():
		if g.origem["uf"]:
			destinos.setdefault(g.origem["uf"], set()).add(g.destino["uf"])
	if doc.subcontratacao and not doc.trecho:  # no redespacho, o imposto é o do trecho dele
		return [{"uf": uf, "texto": f"{_(SUBCONTRATACAO)} {_(SEM_VALOR)}"} for uf in destinos]
	validas = _validas(today())
	return [{"uf": uf, "texto": " ".join([*_regra(doc, uf, validas.get(uf), uf in ufs), _(SEM_VALOR)])} for uf, ufs in destinos.items()]


def _regra(doc, uf, linha, interna):
	if not linha:
		return [_(SEM_REGRA)]
	com = [_("Quem contrata tem inscrição estadual:"), linha.com_inscricao]
	papel = {"0": "Remetente", "3": "Destinatário", "4": "Tomador"}.get(doc.toma)
	tomador = papel and doc.participante(papel)
	if tomador and tomador.uf and tomador.uf != uf:
		com.append(_(OUTRO_ESTADO))
	sem = [_("Quem contrata não tem inscrição estadual:"), linha.sem_inscricao]
	if not linha.texto_estadual:
		sem.append(_(REGRA_NACIONAL))
	# indIEToma: 1 contribuinte, 2 isento de inscrição, 9 não contribuinte. Sem a resposta, mostra os dois casos.
	situacoes = {g.ind_ie_toma or doc.ind_ie_toma for g in doc.grupos() if g.origem["uf"] == uf}
	partes = {"1": com, "2": sem, "9": sem}.get(situacoes.pop() if len(situacoes) == 1 else None, com + sem)
	if interna and linha.isencao_interna:
		partes = partes + _isencao(linha)
	return partes


def _isencao(linha):
	if linha.isencao_fim and linha.isencao_fim < getdate():
		return [_("A isenção do frete dentro do estado valia até {0} e a renovação não foi conferida: confirme na Fazenda antes de sair.").format(formatos.data(linha.isencao_fim))]
	prazo = [_("Vale até {0}.").format(formatos.data(linha.isencao_fim))] if linha.isencao_fim else []
	return [_("Neste frete dentro do estado:"), linha.isencao_interna, *prazo]


def pendencias():
	"""O que falta para produção. UF sem linha válida trava o caminho da CNTA; o que é só para conferir, não trava."""
	validas = _validas(today())
	ufs = [uf for uf in frappe.get_meta(DOCTYPE).get_field("uf").options.split("\n") if uf]
	listas = (
		(_("ICMS do autônomo sem regra válida: {0}"), [uf for uf in ufs if uf not in validas], CNTA),
		(_("ICMS do autônomo a conferir na Fazenda do estado: {0}"),
			[uf for uf in ufs if (l := validas.get(uf)) and (l.a_conferir or not l.texto_estadual)], ""),
		(_("ICMS do autônomo com isenção vencida, a renovar ou retirar: {0}"),
			[uf for uf in ufs if (l := validas.get(uf)) and l.isencao_fim and l.isencao_fim < getdate()], ""),
	)  # fmt: skip
	return [{"item": texto.format(", ".join(quais)), "trava": trava} for texto, quais, trava in listas if quais]
