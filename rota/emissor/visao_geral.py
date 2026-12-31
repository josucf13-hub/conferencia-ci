"""Visão geral do Desk (#77): a página inicial da equipe, com as contagens e a lista "O que falta para produção".

A lista junta o que a Configuração do Emissor já sabe (campos vazios, certificados, adaptadores e as pendências dos
módulos, Operadora do app incluída) com o que ainda está simulado: o ambiente, as chaves desligadas e os preços.
"""

import frappe
from frappe import _

from rota.nucleo import adaptadores
from rota.nucleo.plano import atraso
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import pendencias

WORKSPACE = "Visao Geral"
BLOCO = "O que falta para producao"
PRECOS = ("plano_preco_veiculo", "plano_preco_fixo")
HTML = '<div class="o-que-falta text-muted">Carregando...</div>'
# Roda no shadow DOM do bloco (frappe.create_shadow_element): `root_element` é a raiz dele.
SCRIPT = """
frappe.call({ method: "rota.emissor.visao_geral.o_que_falta", type: "GET" }).then((r) => {
	const itens = r.message || [];
	const caixa = root_element.querySelector(".o-que-falta");
	caixa.classList.remove("text-muted");
	caixa.innerHTML = itens.length
		? "<ul>" + itens.map((p) => "<li>" + frappe.utils.escape_html(p.item)
			+ (p.trava ? " <span class='text-muted'>(" + __("trava {0}", [p.trava]) + ")</span>" : "") + "</li>").join("") + "</ul>"
		: "<p>" + __("Nada pendente: o ambiente pode ir para Produção.") + "</p>";
});
"""


@frappe.whitelist(methods=["GET"])
def o_que_falta():
	"""[{"item", "trava"}]: trava "Certificado próprio", "CNTA" ou "Frete" impede a Produção; vazia, ainda simulado ou à espera de uma decisão."""
	frappe.only_for("System Manager")
	config = frappe.get_doc(adaptadores.CONFIG)
	itens = []
	if config.ambiente != "Produção":
		itens.append({"item": _("Ambiente: {0}").format(_(config.ambiente)), "trava": ""})
	itens += pendencias(config, "Produção")
	itens += [{"item": _(config.meta.get_label(c)), "trava": ""} for c in PRECOS if not config.get(c)]
	for integracao in adaptadores.integracoes():
		simulador = adaptadores.simulador(integracao)
		if simulador.chave and not config.get(simulador.chave):
			itens.append({"item": _("{0}: desligado no Desk").format(simulador.nome), "trava": ""})
	return itens


@frappe.whitelist()
def assinaturas_atrasadas(filters: str | None = None) -> dict:
	"""Cartão da Visão geral: assinaturas que pararam de emitir por atraso, com a mesma regra do bloqueio."""
	frappe.only_for("System Manager")
	nomes = frappe.get_list("Assinatura", {"situacao": "Assinada"}, pluck="name")
	return {"value": sum(1 for n in nomes if atraso.atrasada(frappe.get_doc("Assinatura", n))), "fieldtype": "Int"}


def bloco():
	"""Install e migrate (como Administrator): o bloco da lista na Visão geral. Custom HTML Block não vai em arquivo
	do app, então nasce aqui e volta ao texto do código a cada migrate."""
	novo = not frappe.db.exists("Custom HTML Block", BLOCO)
	doc = frappe.new_doc("Custom HTML Block") if novo else frappe.get_doc("Custom HTML Block", BLOCO)
	doc.update({"html": HTML, "script": SCRIPT, "private": 0, "roles": [{"role": "System Manager"}]})
	doc.insert(set_name=BLOCO) if novo else doc.save()
