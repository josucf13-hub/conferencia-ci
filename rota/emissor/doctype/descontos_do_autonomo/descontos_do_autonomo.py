"""Quanto cai na conta do autônomo (TAC pessoa física): INSS, SEST/SENAT e imposto de renda do frete. Só informa.

Quem paga é empresa: ela desconta 11% de INSS (Lei 10.666/2003, art. 4º; Decreto 3.048/1999, art. 216, § 26) e 2,5% de
SEST/SENAT (Lei 8.706/1993, art. 7º, II; Decreto 1.007/1993, art. 2º, § 3º, a) sobre 20% do frete (Lei 8.212/1991, art. 28,
§ 11), até o teto do mês, e o imposto de renda sobre 10% do que ela pagou no mês (Lei 7.713/1988, arts. 7º, § 1º, e 9º, I).
Quem paga é pessoa física: ninguém desconta, e ele recolhe 20% de INSS (Lei 8.212/1991, art. 21) e o SEST/SENAT.
O recolhimento direto da Lei 15.485/2026, art. 4º, ainda depende de regulamento.
"""

import json
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_first_day, getdate, today

from rota.nucleo.doctype.emitente.emitente import no_paa
from rota.nucleo.doctype.pessoa.pessoa import logada

DOCTYPE = "Descontos do Autonomo"
SAIU = ("Só CT-e autorizado", "Autorizada", "Encerrada")
DA_EMPRESA = "Quem paga desconta estes valores e recolhe por você. Peça o recibo com os descontos."
POR_CONTA = "Quem paga é pessoa física e não desconta nada. O INSS e o SEST/SENAT quem recolhe é você, depois."
IR_POR_CONTA = "O imposto de renda deste frete também é por sua conta, no Carnê-Leão. O app não faz essa conta."
SO_INFORMA = "É uma estimativa: conta só as notas feitas aqui neste mês e não inclui ICMS nem ISS."
OUTRO_ANO = "A tabela é a de {0}. A de {1} ainda não foi cadastrada, e o valor pode mudar."


class DescontosdoAutonomo(Document):
	def validate(self):
		tetos = [f.ate for f in self.faixas]
		if any(not t for t in tetos[:-1]) or tetos[-1] or tetos[:-1] != sorted(tetos[:-1]):
			frappe.throw(_("As faixas vão da menor para a maior, e só a última fica sem limite."))


def semear():
	"""A primeira tabela, se não há nenhuma; não mexe no que o Desk já mudou. Install e migrate."""
	if not frappe.db.count(DOCTYPE):
		frappe.get_doc({"doctype": DOCTYPE, **json.loads(Path(__file__).with_name("carga.json").read_text(encoding="utf-8"))}).insert()


def _tabela(data):
	"""A vigência que cobre `data`, ou None. O caminhoneiro não lê a tabela no Desk, mas a conta é dele: leitura direta (ADR 0004)."""
	nome = frappe.db.get_value(DOCTYPE, {"inicio_vigencia": ["<=", getdate(data)]}, order_by="inicio_vigencia desc")
	return frappe.get_doc(DOCTYPE, nome) if nome else None


def quadro(doc):
	"""{"valor", "recebe", "linhas": [[rótulo, valor]], "por_conta", "textos"}, ou None fora do caminho da CNTA, sem o valor ou
	sem quem paga. Só para o próprio autônomo: a conta usa as outras notas dele, que a Empresa que preparou não pode ver."""
	_nome, documento = doc.pagador()
	if not (documento and flt(doc.valor_frete) > 0 and doc.emitente and no_paa(doc.emitente)):
		return None
	if not logada() or logada() != frappe.db.get_value("Emitente", doc.emitente, "pessoa"):
		return None
	tabela = _tabela(today())
	if not tabela:
		return None
	valor, por_conta = flt(doc.valor_frete, 2), len(documento) == 11
	do_mes = _do_mes(doc)
	dele = sum(v for d, v in do_mes if d == documento)
	base = _base_inss(tabela, sum(v for _d, v in do_mes) + valor) - _base_inss(tabela, sum(v for _d, v in do_mes))
	inss = flt(base * (tabela.inss_por_conta if por_conta else tabela.inss_empresa) / 100, 2)
	linhas = [[_("INSS"), inss], [_("SEST/SENAT"), flt(base * tabela.sest_senat / 100, 2)]]
	if not por_conta:
		linhas.append([_("Imposto de renda"), max(0, flt(_ir(tabela, dele + valor) - _ir(tabela, dele), 2))])
	textos = [_(POR_CONTA), _(IR_POR_CONTA)] if por_conta else [_(DA_EMPRESA)]
	ano, hoje = getdate(tabela.inicio_vigencia).year, getdate(today()).year
	textos += [_(SO_INFORMA), *([_(OUTRO_ANO).format(ano, hoje)] if ano < hoje else [])]
	recebe = valor if por_conta else flt(valor - sum(v for _r, v in linhas), 2)
	return {"valor": valor, "recebe": recebe, "linhas": linhas, "por_conta": por_conta, "textos": textos}


def _do_mes(doc):
	"""[(documento de quem paga, valor)] das outras notas do Emitente autorizadas neste mês."""
	nota, saiu, parte = frappe.qb.DocType("Nota"), frappe.qb.DocType("Documento da Nota"), frappe.qb.DocType("Participante da Nota")
	notas = (
		frappe.qb.from_(nota).join(saiu).on(saiu.parent == nota.name).select(nota.name, nota.toma, nota.valor_frete, nota.valor_substituido).distinct()
		.where((nota.emitente == doc.emitente) & (nota.name != (doc.name or "")) & nota.situacao.isin(SAIU))
		.where(saiu.autorizado_em >= get_first_day(today()))
	).run(as_dict=True)  # fmt: skip
	if not notas:
		return []
	partes = frappe.qb.from_(parte).select(parte.parent, parte.papel, parte.documento).where(parte.parent.isin([n.name for n in notas])).run()
	papel = {"0": "Remetente", "3": "Destinatário", "4": "Tomador"}
	quem = {(p, qual): "".join(c for c in documento or "" if c.isalnum()) for p, qual, documento in partes}
	return [(quem.get((n.name, papel.get(n.toma))), flt(n.valor_frete) - flt(n.valor_substituido)) for n in notas]


def _base_inss(tabela, bruto):
	return min(flt(tabela.teto_inss), bruto * tabela.base_inss / 100)


def _ir(tabela, bruto):
	"""O imposto do mês sobre o que a mesma empresa pagou: a tabela progressiva menos a redução da Lei 15.270/2025."""
	rendimento = bruto * tabela.base_ir / 100
	if rendimento <= flt(tabela.ir_zero_ate):
		return 0
	# Lei 9.250/1995, art. 4º, IV: o INSS sai da base; vale o desconto simplificado, se for maior.
	base = rendimento - max(_base_inss(tabela, bruto) * tabela.inss_empresa / 100, flt(tabela.desconto_simplificado))
	faixa = next(f for f in tabela.faixas if not f.ate or base <= f.ate)
	imposto = base * flt(faixa.aliquota) / 100 - flt(faixa.deducao)
	if rendimento <= flt(tabela.reducao_ate):
		imposto -= max(0, flt(tabela.reducao_parcela) - flt(tabela.reducao_fator) * rendimento)
	return max(0, imposto)


def pendencias():
	"""A tabela do ano que ainda não saiu e a que o app leu sozinho: só para conferir, porque o quadro só informa."""
	tabela, ano = _tabela(today()), getdate(today()).year
	if not tabela or getdate(tabela.inicio_vigencia).year != ano:
		item = _("Descontos do autônomo: a tabela do INSS de {0} ainda não entrou. O app procura todo dia na página oficial.").format(ano)
	elif not tabela.conferido_em:
		item = _("Descontos do autônomo: confira a tabela que o app leu na página oficial e preencha Conferido em")
	else:
		return []
	return [{"item": item, "trava": ""}]
