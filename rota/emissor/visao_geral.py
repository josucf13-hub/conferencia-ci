"""Visão geral do Desk (#77): a página inicial da equipe, com as contagens e a lista "O que falta para produção".

A lista junta o que a Configuração do Emissor já sabe (campos vazios, certificados, adaptadores e as pendências dos
módulos, Operadora do app incluída) com o que ainda está simulado: o ambiente, as chaves desligadas e os preços.
"""

import frappe
from frappe import _

from rota.nucleo import adaptadores
from rota.nucleo.plano import atraso
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import (
	ADVOGADO,
	CONTADOR,
	OPERADORA,
	QUEM_PREENCHE,
	TECNICA,
	pendencias,
)
from rota.nucleo.adaptadores import CNTA

WORKSPACE = "Visao Geral"
BLOCO = "O que falta para producao"
PRECOS = ("plano_preco_veiculo", "plano_preco_fixo")
HTML = '<div class="o-que-falta text-muted">Carregando...</div>'
CONFIGURACAO = "/desk/configuracao-do-emissor"
# Começo do item, quem resolve e onde. O que não está aqui é da Configuração do Emissor, com o dono em QUEM_PREENCHE.
DONOS = (
	("Alíquota de ICMS", CONTADOR, "/desk/aliquota-de-icms"),
	("ICMS do autônomo", CONTADOR, "/desk/icms-do-autonomo"),
	("Descontos do autônomo", CONTADOR, "/desk/descontos-do-autonomo"),
	("Texto legal", ADVOGADO, "/desk/texto-legal"),
	("Operadora do app", OPERADORA, "/desk/operadora-do-app"),
	("Passo a passo", OPERADORA, "/desk/passo-a-passo-da-uf"),
	("Autorizador", TECNICA, "/desk/autorizador"),
	("Cobrança (Asaas)", OPERADORA, f"{CONFIGURACAO}#aba_cobranca"),
	("Preencher", OPERADORA, CONFIGURACAO),
)
AGORA, PARA_ABRIR = "Agora", "Antes de abrir para clientes"
# Roda no shadow DOM do bloco (frappe.create_shadow_element): `root_element` é a raiz dele.
SCRIPT = """
frappe.call({ method: "rota.emissor.visao_geral.o_que_falta", type: "GET" }).then((r) => {
	const esc = frappe.utils.escape_html;
	const itens = r.message || [];
	const caixa = root_element.querySelector(".o-que-falta");
	caixa.classList.remove("text-muted");
	const linha = (p) => `<li style="margin-bottom:8px"><a href="${esc(p.link)}">${esc(p.item)}</a></li>`;
	const de = (lista, chave) => [...new Set(lista.map((p) => p[chave]))].map((v) => [v, lista.filter((p) => p[chave] === v)]);
	const grupo = ([quando, deste]) => `<h5>${esc(quando)}</h5>` + de(deste, "quem").map(([quem, dele]) =>
		`<p class="text-muted" style="margin:8px 0 4px">${__("Quem faz: {0}", [esc(quem)])}</p><ul>${dele.map(linha).join("")}</ul>`).join("");
	caixa.innerHTML = itens.length
		? de(itens, "quando").map(grupo).join("")
		: "<p>" + __("Nada pendente: o app pode abrir para clientes.") + "</p>";
});
"""


@frappe.whitelist(methods=["GET"])
def o_que_falta():
	"""[{"item", "trava", "quem", "link", "quando"}], o que é para agora primeiro. O que é da CNTA só conta com o PAA ligado, e
	integração opcional desligada não é pendência. O módulo que pôs a pendência pode dizer nela quem resolve e onde."""
	frappe.only_for("System Manager")
	config = frappe.get_doc(adaptadores.CONFIG)
	producao = config.ambiente == "Produção"
	agora = {p["item"] for p in pendencias(config, "Produção" if producao else "Homologação")}
	itens = pendencias(config, "Produção")
	itens += [{"item": _(config.meta.get_label(c)), "trava": "", "campo": c} for c in PRECOS if not config.get(c)]
	if not config.cobranca_ativa:
		itens.append({"item": _("Cobrança (Asaas): ligar, depois dos preços e da chave"), "trava": ""})
	if not producao:
		itens.append({"item": _("Preencher o ambiente: hoje é {0}, e para abrir ele passa a Produção").format(_(config.ambiente)), "trava": ""})
	saida = []
	for p in itens:
		if not config.paa_ativo and (p["trava"] == CNTA or p["item"].startswith("ICMS do autônomo")):
			continue
		quando = AGORA if p["item"] in agora else PARA_ABRIR
		if campo := p.get("campo"):
			item, quem, link = _("Preencher {0}").format(p["item"]), QUEM_PREENCHE.get(campo, OPERADORA), f"{CONFIGURACAO}#{campo}"
		else:
			item = p["item"]
			achado = next(((q, l) for comeco, q, l in DONOS if item.startswith(comeco)), (TECNICA, CONFIGURACAO))
			quem, link = p.get("quem", achado[0]), p.get("link", achado[1])
		saida.append({"item": item, "trava": p["trava"], "quem": _(quem), "link": link, "quando": _(quando)})
	return sorted(saida, key=lambda p: p["quando"] != _(AGORA))


@frappe.whitelist()
def assinaturas_atrasadas(filters: str | None = None) -> dict:
	"""Cartão da Visão geral: assinaturas que pararam de emitir por atraso, com a mesma regra do bloqueio."""
	frappe.only_for("System Manager")
	return {"value": len(atraso.atrasadas()), "fieldtype": "Int"}


def bloco():
	"""Install e migrate (como Administrator): o bloco da lista na Visão geral. Custom HTML Block não vai em arquivo
	do app, então nasce aqui e volta ao texto do código a cada migrate."""
	novo = not frappe.db.exists("Custom HTML Block", BLOCO)
	doc = frappe.new_doc("Custom HTML Block") if novo else frappe.get_doc("Custom HTML Block", BLOCO)
	doc.update({"html": HTML, "script": SCRIPT, "private": 0, "roles": [{"role": "System Manager"}]})
	doc.insert(set_name=BLOCO) if novo else doc.save()
