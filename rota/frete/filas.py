"""Filas da equipe no Desk: o prazo de cada pedido e o Alerta quando ele vence (#96, #98).

Uma fila é um DocType com `situacao` (Aberta enquanto espera uma pessoa, ou a de PENDENTE), `decidir_ate`, `resposta`, `decidido_em` e
`decidido_por`. Fila nova: uma linha em FILAS, `decidir` no validate dela e a lista igual às outras (*_list.js).
"""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import get_time, now_datetime

from rota.emissor.suspensao import dias_uteis
from rota.frete import papel
from rota.nucleo import alertas, jobs

# DocType: o alvo do Alerta
FILAS = {
	"Validacao do Caminhoneiro": "CNH e RNTRC em conferência",
	"Revisao da Agenda": "Revisão de agenda",
	"Revisao do Vinculo": "Revisões de empregado",
	"Denuncia": "Denúncias",
	"Recurso do Bloqueio": "Recursos de bloqueio",
	"Suspensao da Entidade": "Recursos contra Entidade",
	"Contestacao do Pagamento": "Pagamentos contestados",
	"Cancelamento do Frete": "Cancelamentos pendentes",
	"Estadia": "Estadias contestadas",
	"Recurso do Frete": "Recursos do Frete",
	"Ocorrencia sem Movimento": "Ocorrências sem movimento",
	"Contestacao da Reputacao": "Reputação contestada",
	"Carga Recusada": "Cargas recusadas",
}
PENDENTE = {"Validacao do Caminhoneiro": "Em conferência", "Estadia": "Contestada", "Carga Recusada": "Com a plataforma"}
# Fora do app, no lugar do que a equipe escreveu: é texto livre sobre a pessoa (#121).
LEIA_NO_APP = "Leia a resposta inteira no app, em Avisos."


def prazo(horas, agora=None):
	"""Quando vencem `horas` de expediente a partir de `agora`."""
	p = frappe.get_cached_doc("Parametros do Frete")
	abre, fecha = get_time(p.expediente_inicio), get_time(p.expediente_fim)
	quando, falta = agora or now_datetime(), timedelta(hours=horas)
	while True:
		inicio = max(quando, datetime.combine(quando, abre))
		livre = datetime.combine(quando, fecha) - inicio
		util = dias_uteis(quando - timedelta(days=1), 1) == quando.date()  # sem fim de semana nem feriado nacional
		if util and livre > timedelta():
			if falta <= livre:
				return inicio + falta
			falta -= livre
		quando = datetime.combine(quando.date() + timedelta(days=1), abre)


def decidir(pedido):
	"""No validate do pedido, com a situação mudada pela equipe no Desk: exige o texto e anota quem decidiu e quando."""
	if pedido.situacao == "Aberta":
		frappe.throw(_("Este pedido já foi decidido. Escolha uma das decisões."))
	if not (pedido.resposta or "").strip():
		frappe.throw(_("Escreva em {0} o que você conferiu: a pessoa lê este texto.").format(pedido.meta.get_label("resposta")))
	pedido.update({"decidido_em": now_datetime(), "decidido_por": frappe.session.user})


def conferir():
	"""Job a cada 5 minutos: um Alerta por fila com pedido vencido, que fecha quando ela fica em dia."""
	jobs.um_a_um("Fila não conferida", FILAS.items(), _conferir)


def _conferir(fila):
	doctype, alvo = fila
	vencidos = papel.ligado() and frappe.db.count(doctype, {"situacao": PENDENTE.get(doctype, "Aberta"), "decidir_ate": ["<", now_datetime()]})
	if vencidos:
		alertas.abrir(alvo, _("{0} pedido(s) passaram do prazo. Abra a fila {1} no menu Frete do Desk.").format(vencidos, alvo))
	else:
		alertas.fechar(alvo)


@frappe.whitelist()
def cartao(filters: str | dict | None = None) -> dict:
	"""Cartão da Visão geral (#127): quantos pedidos da fila esperam uma pessoa da equipe ou, com `vencidos`, quantos
	passaram do prazo. Toca no cartão e abre a lista já filtrada."""
	frappe.only_for("System Manager")
	pedido = frappe.parse_json(filters) or {}
	doctype = pedido.get("fila")
	if doctype not in FILAS:
		frappe.throw(_("Esta fila não existe."))
	filtros = {"situacao": PENDENTE.get(doctype, "Aberta")}
	if pedido.get("vencidos"):
		filtros["decidir_ate"] = ["<", str(now_datetime().replace(microsecond=0))]
	return {"value": frappe.db.count(doctype, filtros), "fieldtype": "Int", "route": ["List", doctype], "route_options": filtros}
