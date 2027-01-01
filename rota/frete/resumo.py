"""O resumo do mês do Caminhoneiro (#107): recebido, a receber, Estadias e despesas, cada valor com a origem.

Junta os Fretes do app e os externos. O app não calcula imposto nem lucro: só soma, em centavos, o que já está gravado. O
mês é o do fuso do site, em que o Frappe grava toda data.
"""

import csv
import io

import frappe
from frappe import _
from frappe.utils import add_days, escape_html, formatdate, getdate, now_datetime

from rota.emissor import notas as do_emissor
from rota.frete import carga as cargas, contratacao, despesa, estadia, pagamento
from rota.nucleo import certificado, formatos

RECEBIDO, A_RECEBER, ESTADIAS, DESPESAS = "Recebido", "A receber", "Estadias", "Despesas"
GRUPOS = (RECEBIDO, A_RECEBER, ESTADIAS, DESPESAS)
AVISO = "Este resumo soma o que está registrado no app. Ele não calcula imposto e não substitui a contabilidade."
SOBRE_ESTADIAS = "A Estadia que já está em Recebido ou em A receber aparece de novo em Estadias, só para conferir. Não some as duas."
COLUNAS = ("Grupo", "Data", "O que é", "Frete", "Quem contratou", "Valor", "Origem", "Observação")
FORMULA = ("=", "+", "-", "@", "\t", "\r")  # como o Excel reconhece uma fórmula


@frappe.whitelist()
def do_mes(mes: str | None = None):
	"""{"mes", "totais", "linhas"} do mês AAAA-MM; sem dizer, o de agora."""
	return _do_mes(despesa.caminhoneiro(), mes or str(getdate())[:7])


@frappe.whitelist(methods=["GET"])
def baixar(mes: str, formato: str):
	r = _do_mes(despesa.caminhoneiro(), mes)
	if formato not in ("csv", "pdf"):
		frappe.throw(_("Escolha PDF ou CSV."))
	do_emissor.entregar(f"resumo-{r['mes']}.{formato}", _csv(r) if formato == "csv" else _pdf(r))


# --- por dentro ---


def _do_mes(dono, mes):
	inicio, fim = do_emissor.periodo(mes)
	linhas = []
	# shortcut: lê todos os Fretes da pessoa a cada consulta, como Pagamentos; filtrar por data quando alguém passar de uns 200.
	for f in frappe.get_list("Frete", {"caminhoneiro": dono, "situacao": ["!=", "Convidado"]}, ["*"], order_by="creation asc"):
		linhas += _do_frete(f, inicio, fim)
	campos = ["tipo", "valor", "data", "descricao", "viagem"]
	for d in frappe.db.get_values(despesa.DOCTYPE, {"caminhoneiro": dono, "data": ["between", (inicio, add_days(fim, -1))]}, campos, as_dict=True, order_by="data asc, creation asc"):
		frete = frappe.db.get_value(contratacao.VIAGEM, d.viagem, "frete")
		linhas.append(_linha(DESPESAS, d.data, d.tipo, frete, d.valor, _("Lançada por você"), d.descricao))
	linhas.sort(key=lambda x: (GRUPOS.index(x["grupo"]), x["data"] or fim))
	totais = {g: sum(x["centavos"] for x in linhas if x["grupo"] == g) / 100 for g in GRUPOS}
	return {"mes": f"{inicio:%Y-%m}", "totais": totais, "linhas": linhas, "aviso": _(AVISO), "sobre_estadias": _(SOBRE_ESTADIAS)}


def _do_frete(f, inicio, fim):
	linhas, hoje = [], getdate()
	for p in pagamento._parcelas(f):
		if p.situacao == pagamento.RECEBIDO:
			if inicio <= getdate(p.marcado_em) < fim:
				origem = _("Você marcou Recebi") if p.informado_por == "Contratado" else _("Marcado pela equipe da plataforma")
				linhas.append(_linha(RECEBIDO, getdate(p.marcado_em), p.parcela, f.name, p.valor, origem))
			continue
		if f.situacao == "Cancelado" or not p.valor:
			continue  # o que falta acertar do Frete cancelado (#108) as partes combinam, na tela Pagamentos; sem valor, nada a receber (#109)
		# Cada parcela aberta num mês só: o do vencimento, ou o de agora se já venceu ou ainda não tem data.
		vence = p.vence_em and getdate(p.vence_em)
		if inicio <= max(vence or hoje, hoje.replace(day=1)) < fim:
			situacao = _("Você marcou Não recebi") if p.situacao == pagamento.NAO_RECEBIDO else None if vence else _("Vence depois da entrega")
			linhas.append(_linha(A_RECEBER, vence, p.parcela, f.name, p.valor, _origem(f, p), situacao))
	campos = ["tipo", "valor", "saiu_em", "situacao", "horas"]
	for e in frappe.db.get_values(estadia.DOCTYPE, {"frete": f.name, "saiu_em": ["between", (inicio, fim)], "situacao": ["!=", estadia.NEGADA]}, campos, as_dict=True):
		if getdate(e.saiu_em) >= fim:
			continue
		na_parcela = e.situacao in (estadia.NO_DOCUMENTO, estadia.PAGA)
		nota = _("Já está em Recebido ou em A receber") if na_parcela else _("Falta a capacidade do caminhão: acerte o valor") if e.situacao == estadia.A_ACERTAR and not e.valor else _("Sem documento: acerte com quem contratou") if e.situacao == estadia.A_ACERTAR else _(
			"Contestada: espera a decisão da equipe") if e.situacao == estadia.CONTESTADA else _("Fora do A receber: ainda não está em documento")
		linhas.append(_linha(ESTADIAS, getdate(e.saiu_em), _("Estadia da {0}").format(e.tipo.lower()), f.name, e.valor, _("Calculada pelo app, da chegada até a saída"), nota))
	return linhas


def _origem(f, p):
	if p.get("da_nota"):
		return _("Nota autorizada")
	if pagamento.e_estadia(p.parcela):
		return _("Calculada pelo app, da chegada até a saída")
	return _("Combinado no Frete") if f.carga else _("Combinado, como você registrou")


def _linha(grupo, data, o_que, frete, valor, origem, nota=None):
	return {
		"grupo": grupo, "data": data, "o_que": o_que, **_quem(frete), "valor": despesa.centavos(valor) / 100, "centavos": despesa.centavos(valor),
		"origem": origem, "nota": nota,
	}  # fmt: skip


@frappe.request_cache
def _quem(frete):
	f = frappe.db.get_value("Frete", frete, ["name", "carga", "contratante"], as_dict=True)
	return {
		"frete": f.name, "rota": contratacao._da_carga(cargas.chave(f))["rota"], "externo": not f.carga, "contratante": contratacao.contratante_nome(f),
	}  # fmt: skip


def _csv(r):
	"""Como o Excel em português abre com dois toques: BOM, ponto e vírgula, vírgula nos centavos e dia primeiro."""
	saida = io.StringIO()
	escreve = csv.writer(saida, delimiter=";", lineterminator="\r\n")
	escreve.writerow([_(c) for c in COLUNAS])
	for x in r["linhas"]:
		valor = f"{x['centavos'] // 100},{x['centavos'] % 100:02d}"
		frete = _("{0} (externo)").format(x["rota"]) if x["externo"] else x["rota"]
		data = formatos.data(x["data"]) if x["data"] else ""
		escreve.writerow([_sem_formula(t) for t in (x["grupo"], data, x["o_que"], frete, x["contratante"], valor, x["origem"], x["nota"])])
	return saida.getvalue().encode("utf-8-sig")


def _sem_formula(texto):
	"""O que alguém escreveu não pode virar fórmula na planilha do contador."""
	texto = texto or ""
	return f"'{texto}" if texto.lstrip(" ").startswith(FORMULA) else texto


def _pdf(r):
	from weasyprint import HTML  # as bibliotecas nativas (Pango) só quando gera o PDF

	return HTML(string=_html(r)).write_pdf()


def _html(r):
	mes = formatdate(f"{r['mes']}-01", "MM/yyyy")
	nome = frappe.db.get_value("Caminhoneiro", despesa.caminhoneiro(), "nome")
	marca = certificado.marca_da_conta()
	partes = [f"<h1>{_('Resumo de {0}').format(mes)}</h1><p>{escape_html(nome or '')}</p>", f'<p class="marca">{marca}</p>' if marca else ""]
	for grupo in GRUPOS:
		linhas = "".join(
			"<tr>{}<td class=v>{}</td><td>{}</td></tr>".format(
				"".join(f"<td>{escape_html(t or '')}</td>" for t in (formatos.data(x["data"]) if x["data"] else "", x["o_que"], _frete_do_pdf(x))),
				formatos.reais(x["valor"]), escape_html(". ".join(t for t in (x["origem"], x["nota"]) if t)),
			)
			for x in r["linhas"] if x["grupo"] == grupo
		) or f"<tr><td colspan=5>{_('Nada neste mês.')}</td></tr>"  # fmt: skip
		cabeca = "".join(f"<th>{t}</th>" for t in (_("Data"), _("O que é"), _("Frete"), _("Valor"), _("Origem")))
		partes.append(f"<h2>{grupo}: {formatos.reais(r['totais'][grupo])}</h2><table><tr>{cabeca}</tr>{linhas}</table>")
	partes.append(f"<p>{r['sobre_estadias']}</p><p>{r['aviso']}</p><p>{_('Gerado em {0}.').format(formatos.data_hora(now_datetime()))}</p>")
	return f"""<html><head><meta charset="utf-8"><style>
		@page {{ size: A4; margin: 15mm; }} body {{ font-family: sans-serif; font-size: 9pt; }} table {{ width: 100%; border-collapse: collapse; }}
		th, td {{ text-align: left; vertical-align: top; padding: 3px 6px 3px 0; border-bottom: 1px solid #ccc; }} .v {{ white-space: nowrap; }}
		.marca {{ color: #b00; font-size: 14pt; font-weight: bold; }} h2 {{ font-size: 12pt; margin-top: 18px; }}
	</style></head><body>{"".join(partes)}</body></html>"""


def _frete_do_pdf(x):
	return ", ".join(t for t in (x["rota"], x["contratante"], _("externo") if x["externo"] else None) if t)
