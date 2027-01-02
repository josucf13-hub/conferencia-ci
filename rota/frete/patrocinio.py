"""Patrocínio do plano (#119), a tela de quem paga: a Entidade, para os membros aprovados, ou a Empresa, por CNPJ.

Aqui só se confere quem pode; a Cobertura e a cobrança moram no Núcleo (`rota.nucleo.plano.patrocinio`), e o
TAC aceita, recusa e sai na tela Plano. Quem paga vê nome e até quando cada um está coberto, e mais nada. A resposta ao convite da Empresa é
a mesma para qualquer CNPJ: ela não descobre se há conta, se há outro pagador nem se a pessoa é de uma Entidade.
"""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from rota.frete import entidade as entidades, papel, prioridade
from rota.nucleo import adaptadores, papel_ativo
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.documentos import cnpj_valido, so_documento
from rota.nucleo.empresa import SO_GESTOR
from rota.nucleo.plano import cobertura, patrocinio, precos, valor_anual
from rota.nucleo.plano.ciclo import ligada


@frappe.whitelist(methods=["GET"])
def painel(entidade: str | None = None):
	p = patrocinio.patrocinador(_quem(entidade))
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	a = p and cobertura.assinatura(p)
	preco = precos(a, config) if a else config  # quem já paga segue com o preço do dia em que assinou
	return {
		"entidade": entidade,
		"ligada": ligada(config),
		"preco": preco.plano_preco_veiculo,
		"preco_anual": valor_anual(preco.plano_preco_veiculo or 0, preco),
		"membros": _membros(entidade) if entidade else None,
		**patrocinio.do_patrocinador(p),
	}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=3600, ip_based=False, user_based=True)
def convidar(entidade: str | None = None, membro: str | None = None, cnpj: str | None = None, ciclo: str = "Mensal"):
	quem = _quem(entidade)
	if ciclo not in ("Mensal", "Anual"):
		frappe.throw(_("Escolha mensal ou anual."))
	if not ligada():
		frappe.throw(_("A assinatura ainda não está aberta. Enquanto isso, a emissão segue liberada."))
	if entidade:
		if membro not in [m["name"] for m in _membros(entidade)]:
			frappe.throw(_("Só dá para patrocinar um membro aprovado que emite com o CNPJ dele."))
		if not frappe.db.get_value("Entidade", entidade, "cnpj"):
			frappe.throw(_("A Entidade está sem CNPJ, e a cobrança precisa dele. Peça à equipe do app para completar o cadastro."))
		alvo = {"caminhoneiro": membro}
	else:
		cnpj = so_documento(cnpj)
		if not cnpj_valido(cnpj):
			frappe.throw(_("CNPJ inválido."))
		alvo = {"cnpj": cnpj}
	patrocinio.convidar(patrocinio.patrocinador(quem, exigir_logada("email").email), ciclo, **alvo)
	return painel(entidade)


@frappe.whitelist(methods=["POST"])
def parar(patrocinado: str, entidade: str | None = None):
	patrocinio.parar(patrocinio.patrocinador(_quem(entidade)), patrocinado)
	return painel(entidade)


def _quem(entidade):
	"""{"entidade": ...} para o admin dela, com o termo aceito, ou {"empresa": ...} para o Gestor."""
	if entidade:
		return {"entidade": entidades._com_termo(entidade).name}
	eu = papel.ativo()
	if eu.papel != "Gestor":
		frappe.throw(_(SO_GESTOR), frappe.PermissionError)
	if not frappe.db.get_value("Empresa", eu.empresa, "cnpj"):  # produtor rural (#123): a cobrança é por CNPJ
		frappe.throw(_("O patrocínio é pago por CNPJ. Quem entrou como produtor rural, com o CPF, não paga o plano de outras pessoas."))
	return {"empresa": eu.empresa}


def _membros(entidade):
	"""Os que a Entidade pode convidar: só nome, e só o que a tela Entidade já mostra a ela. Quem virou Empresa não recebe convite."""
	na_equipe = papel_ativo.na_equipe()
	return [
		{"name": m.name, "nome": m.nome}
		for m in entidades._membros(entidade)
		if m.caminho == adaptadores.CERTIFICADO_PROPRIO and prioridade.beneficio(m.name) == entidade
		and frappe.db.get_value("Caminhoneiro", m.name, "pessoa") not in na_equipe
	]
