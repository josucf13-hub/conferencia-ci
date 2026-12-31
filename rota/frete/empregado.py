"""A marca "empregado" do Motorista (#112): a Transportadora não contrata como Caminhoneiro quem é empregado dela.

Vale o CPF, mesmo que a pessoa entre pelo CNPJ próprio. Quem está cadastrado só como condutor não é barrado. A marca é
dado pessoal: aparece para a Transportadora que a fez, para a própria pessoa e para a equipe da plataforma, que revê o
caso quando a pessoa discorda (LGPD, art. 20).
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from rota.frete import carga as cargas, contratado, filas, papel
from rota.nucleo import auditoria
from rota.nucleo.doctype.pessoa.pessoa import logada

DOCTYPE = "Revisao do Vinculo"
PARA_ELE = (
	"{0} marcou você como motorista empregado dela. Empregado não fecha Frete com a própria Transportadora como Caminhoneiro. "
	"Se isso está errado, peça a revisão de uma pessoa da nossa equipe."
)
PARA_ELA = (
	"Esta pessoa está marcada como motorista empregado da sua Empresa e não pode ser contratada como Caminhoneiro. "
	"Se a marca está errada, corrija em Motoristas."
)
PARA_OUTROS = "A sua Empresa não pode fechar este Frete. Quem responde pelo certificado dela vê o motivo ao entrar."


# --- o que o app faz ---


@frappe.whitelist(methods=["POST"])
def pedir_revisao(carga: str, pedido: str | None = None):
	"""A pessoa marcada pede que a equipe confira. A Carga não fica reservada."""
	c = contratado.de(papel.ativo())
	doc = papel.abrir(cargas.DOCTYPE, carga)
	m = _marcado(doc.empresa, c)
	if not m or m.cpf != logada("cpf").cpf:
		frappe.throw(_("Não há marca de empregado para rever nesta Carga."))
	if _revisao(m):
		frappe.throw(_("Você já pediu esta revisão."))
	agora = now_datetime()
	r = frappe.get_doc({
		"doctype": DOCTYPE, "motorista": m.name, "nome": m.nome, "empresa": doc.empresa, "situacao": "Aberta", "pedido": (pedido or "").strip()[:500],
		"pedido_em": agora, "decidir_ate": filas.prazo(frappe.get_cached_doc("Parametros do Frete").prazo_da_revisao, agora),
	})  # fmt: skip
	r.flags.do_app = True
	_gravar(r)
	auditoria.registrar("Revisão da marca de empregado pedida", documento=r)
	return situacao(doc.empresa, c)


# --- para o resto do Frete ---


def exigir_que_nao_seja(empresa, c, pela_empresa=False):
	"""Recusa o Frete da `empresa` com o Contratado `c` que ela marcou como empregado."""
	if m := _marcado(empresa, c):
		frappe.throw(_(PARA_ELA) if pela_empresa else _motivo(empresa, m))


def situacao(empresa, c):
	"""{"motivo", "revisao"} para a tela de quem ia fechar; None se não é empregado."""
	m = _marcado(empresa, c)
	if not m:
		return None
	dele = m.cpf == logada("cpf").cpf
	return {"motivo": _motivo(empresa, m), "pode_pedir": dele, "revisao": _revisao(m) if dele else None}


def ao_sair(motorista):
	"""Fora da frota, a marca acaba e não há mais o que rever."""
	frappe.db.delete(DOCTYPE, {"motorista": motorista, "situacao": "Aberta"})


# --- por dentro ---


def _motivo(empresa, m):
	if m.cpf != logada("cpf").cpf:
		return _(PARA_OUTROS)
	return _(PARA_ELE).format(frappe.db.get_value("Empresa", empresa, "razao_social"))


def _marcado(empresa, c):
	"""O Motorista da `empresa` marcado como empregado com o CPF de quem contrata: o Caminhoneiro, ou quem responde pelo A1 da Transportadora."""
	if c.caminhoneiro:
		cpf = frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "cpf")
	else:
		cpf = frappe.db.get_value("Pessoa", frappe.db.get_value("Emitente", contratado.emitente(c), "pessoa"), "cpf")
	return cpf and frappe.db.get_value("Motorista", {"empresa": empresa, "cpf": cpf, "empregado": 1}, ["name", "nome", "cpf", "empregado_desde"], as_dict=True)


def _revisao(m):
	"""O último pedido sobre a marca de agora; a marca feita de novo aceita outro."""
	filtros = {"motorista": m.name, "situacao": ["!=", "Liberada"], "pedido_em": [">=", m.empregado_desde or "2000-01-01"]}
	return frappe.db.get_value(DOCTYPE, filtros, ["situacao", "resposta", "decidir_ate"], as_dict=True, order_by="pedido_em desc")


def _gravar(doc):
	# Exceção listada em ci/regras.py: ninguém no app lê a fila; quem grava o pedido é o servidor.
	doc.save(ignore_permissions=True)
