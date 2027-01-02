"""O valor da Estadia (#105): (horas parado - desconto) x capacidade do veículo em toneladas x valor por tonelada e hora.

Lei 11.442/2007, art. 11, §§ 5º a 8º. O valor, a espera que dá direito e as horas que se descontam são dado cadastrado no
Desk, com vigência e fonte (Valor da Estadia): a ANTT atualiza o valor todo ano pelo INPC. O § 8º manda calcular "a partir da
hora de chegada"; se o jurídico confirmar essa leitura, uma linha nova com desconto zero muda a conta, sem mudar código.
"""

from decimal import ROUND_HALF_UP, Decimal

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, getdate

from rota.nucleo import adaptadores

TABELA = "Valor da Estadia"
CENTAVO = Decimal("0.01")
# Lida na fonte: gov.br/antt, Carga e Descarga. INPC de 3,76% sobre os R$ 2,41 de 2025. As 5 horas são do § 5º.
NOTA_TECNICA_4102 = {
	"vigencia_inicio": "2026-04-14", "valor_tonelada_hora": 2.5, "carencia_horas": 5, "desconto_horas": 5,
	"fonte": "ANTT, Nota Técnica SEI 4102/2026, de 14/04/2026 (processo 50500.024111/2026-96); Lei 11.442/2007, art. 11, §§ 5º e 6º",
}  # fmt: skip


def vigente(em=None, combinado=0):
	"""{name, valor_tonelada_hora, carencia_horas, desconto_horas} do dia `em` (hoje), ou None. O valor `combinado` no Frete
	só vale acima do da tabela."""
	t = frappe.db.get_value(
		TABELA, {"vigencia_inicio": ["<=", getdate(em)]}, ["name", "valor_tonelada_hora", "carencia_horas", "desconto_horas"],
		as_dict=True, order_by="vigencia_inicio desc, creation desc",
	)  # fmt: skip
	if t:
		t.valor_tonelada_hora = max(flt(t.valor_tonelada_hora), flt(combinado))
	return t


def combinada(valor):
	"""As regras que valem hoje para a Carga, para a tela."""
	t = vigente(combinado=valor)
	return t and {k: t[k] for k in ("valor_tonelada_hora", "carencia_horas", "desconto_horas")}


def parado(capacidade_kg, combinado=0):
	"""O que a Empresa lê antes de fechar: quanto custa cada hora depois das livres, com a capacidade do conjunto."""
	t = vigente(combinado=combinado)
	return t and {"capacidade_kg": flt(capacidade_kg), "por_hora": flt(flt(capacidade_kg) / 1000 * t.valor_tonelada_hora, 2), "carencia_horas": t.carencia_horas}


def toneladas(kg):
	return f"{flt(flt(kg) / 1000, 3):g}".replace(".", ",")


def calcular(chegada, saida, capacidade_kg, combinado=0):
	"""A conta da espera, com a fração de hora proporcional; None se ela não passou das horas livres ou se falta a tabela."""
	t = vigente(chegada, combinado)
	horas = Decimal(str((get_datetime(saida) - get_datetime(chegada)).total_seconds())) / 3600
	if not t or horas <= Decimal(str(t.carencia_horas)):
		return None
	cobradas = horas - Decimal(str(t.desconto_horas))
	valor = cobradas * Decimal(str(capacidade_kg or 0)) / 1000 * Decimal(str(t.valor_tonelada_hora))
	return {
		"tabela": t.pop("name"), **t, "horas": flt(horas, 4), "capacidade_kg": capacidade_kg or 0, "valor": float(valor.quantize(CENTAVO, ROUND_HALF_UP)),
	}  # fmt: skip


def pendencias():
	"""rota_pendencias_de_producao: sem a tabela, a espera de mais de 5 horas não vira Estadia."""
	if vigente():
		return []
	return [{"item": _("Valor da Estadia: cadastre o valor por tonelada e hora da ANTT que está valendo"), "trava": adaptadores.FRETE, "quem": "a operadora", "link": "/desk/valor-da-estadia"}]


def semear():
	"""Na instalação e na atualização: a última Nota Técnica da ANTT, se não houver nenhum valor."""
	if not frappe.db.count(TABELA):
		frappe.get_doc({"doctype": TABELA, **NOTA_TECNICA_4102}).insert()
