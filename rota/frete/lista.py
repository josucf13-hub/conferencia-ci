"""O corte das listas Meus Fretes e Pagamentos: o terminado antigo, todo recebido e sem pendência, só vem quando a pessoa pede.

Cada Frete custa uns 10 ms em cada lista, e o Início abre as duas: com 500 Fretes, a Empresa esperava 4 segundos por uma e 6 pela
outra (medido em 01/01/2027)."""

import frappe
from frappe.utils import add_days, cint, now_datetime

from rota.frete import complementar, contratacao, pagamento

DIAS = 90
TERMINADOS = ("Concluído", "Cancelado")


def dos_fretes(campos, todos=0):
	"""(Fretes que a pessoa logada lê, do mais novo ao mais antigo, quantos ficaram de fora)."""
	fora = set() if cint(todos) else _sem_nada_a_fazer()
	if not fora:
		return frappe.get_list("Frete", fields=campos, order_by="creation desc"), 0
	return frappe.get_list("Frete", {"name": ["not in", [*fora]]}, campos, order_by="creation desc"), len(fora)


def _sem_nada_a_fazer():
	"""Terminados há mais de 90 dias sem mudança, com tudo recebido, sem CIOT nem Nota da Estadia a resolver."""
	filtros = {"situacao": ["in", TERMINADOS], "modified": ["<", add_days(now_datetime(), -DIAS)]}
	antigos = {f.name: f for f in frappe.get_list("Frete", filtros, ["name", "situacao", "adiantamento"])}
	if not antigos:
		return set()
	dos = ["in", [*antigos]]
	marcadas = {(p.frete, p.parcela): p.situacao for p in frappe.db.get_values(pagamento.DOCTYPE, {"frete": dos}, ["frete", "parcela", "situacao"], as_dict=True)}
	com_ciot = {*frappe.db.get_values(contratacao.CIOT, {"parent": dos, "parenttype": "Frete", "situacao": ["in", ("A encerrar", "A cancelar")]}, "parent", pluck=True)}
	a_conferir = {  # a Estadia e o aumento do frete têm parcela e documento próprios: estes se olham um a um
		*frappe.db.get_values("Estadia", {"frete": dos}, "frete", pluck=True),
		*frappe.db.get_values("Frete", {"name": dos, "complementos": ["is", "set"]}, "name", pluck=True),
		*frappe.db.get_values("Ocorrencia", {"frete": dos}, "frete", pluck=True),
	}  # fmt: skip
	nao_recebidos = {frete for (frete, _parcela), situacao in marcadas.items() if situacao != pagamento.RECEBIDO}

	def recebido(f):
		if f.name in a_conferir:
			inteiro = frappe.get_doc("Frete", f.name)
			return not complementar.pendentes(f.name) and all(p.situacao == pagamento.RECEBIDO for p in pagamento._parcelas(inteiro))
		devidas = [pagamento.FINAL, *([pagamento.ADIANTAMENTO] if f.adiantamento else [])] if f.situacao == "Concluído" else []
		return all((f.name, parcela) in marcadas for parcela in devidas)

	return {nome for nome, f in antigos.items() if nome not in com_ciot | nao_recebidos and recebido(f)}
