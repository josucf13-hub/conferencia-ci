"""O telefone de uma parte para a outra, só depois de o Frete fechar e só naquele Frete.

Antes de fechar ninguém vê. Depois do fim ele some em 7 dias, ou quando acabar a última pendência, se ela passar disso. O do Motorista
some no fim da Viagem ou quando ele sai dela. Fora do prazo o servidor não devolve o número, e ele não fica na cópia sem sinal.
Cada consulta vai para a trilha.
"""

import frappe
from frappe import _
from frappe.utils import add_days, get_datetime, now_datetime

from rota.frete import atribuicao, cancelamento, contratacao, pagamento, papel, recurso, viagem
from rota.nucleo import auditoria

DIAS = 7
# Com a Viagem nestas situações ninguém está dirigindo: falta quem aceite, outro leva, ou ela acabou.
SEM_MOTORISTA = (atribuicao.A_ATRIBUIR, atribuicao.AGUARDANDO, "Subcontratada", "Entregue", "Cancelada")


@frappe.whitelist(methods=["POST"])
def ver(frete: str):
	"""{"contatos": [{quem, nome, telefone}], "falta_o_meu"}: os da outra parte. O `telefone` vazio é de quem não informou."""
	eu = papel.ativo_ou_motorista()
	v = viagem.do_frete(frete)
	f = frappe.get_doc(contratacao.DOCTYPE, frete)
	contratante = bool(eu.empresa) and f.contratante == eu.empresa
	contratei = contratante
	if frappe.has_permission(f.doctype, "read", f):  # o do documento escreve outra recusa, e ela diz que o Frete existe
		contratei = True
	dirijo = bool(v.motorista) and v.situacao not in SEM_MOTORISTA and atribuicao.dirige_agora(v)
	if not (contratei or dirijo):
		papel.recusar()
	if not f.contratado_em or not f.contratante or (contratei and not _no_prazo(f)):
		frappe.throw(_("O telefone aparece com o Frete fechado e some 7 dias depois do fim, ou quando acabar a última pendência."))
	contatos = _de_quem_leva(f, v) if contratante else [_da_empresa(_("Empresa"), f.contratante)]
	auditoria.registrar("Telefone visto", {"de": [c["quem"] for c in contatos]}, documento=f)
	return {"contatos": contatos, "falta_o_meu": bool(eu.empresa) and not _telefone(eu.empresa)}


@frappe.whitelist(methods=["POST"])
def informar(telefone: str):
	"""O telefone da Empresa de quem está logado, para os Fretes fechados."""
	eu = papel.ativo()
	if not eu.empresa:
		papel.recusar()
	doc = frappe.get_doc("Empresa", eu.empresa)
	if doc.telefone and eu.papel == "Operador":
		frappe.throw(_("A Empresa já tem telefone, e só o Gestor troca."), frappe.PermissionError)
	doc.telefone = telefone
	doc.validate()
	if not doc.telefone:
		frappe.throw(_("Telefone inválido. Informe com o DDD."))
	doc.db_set("telefone", doc.telefone)  # só este campo, da Empresa de quem está logado
	auditoria.registrar("Telefone da Empresa informado", documento=doc)
	return {"telefone": doc.telefone}  # o app lê resposta vazia como recusa


# --- por dentro ---


def _de_quem_leva(f, v):
	if f.transportadora:
		contatos = [_da_empresa(_("Transportadora"), f.transportadora)]
	else:
		c = frappe.db.get_value("Caminhoneiro", f.caminhoneiro, ["nome", "celular"], as_dict=True)
		contatos = [{"quem": _("Caminhoneiro"), "nome": c.nome, "telefone": c.celular}]
	if v.motorista and v.situacao not in SEM_MOTORISTA:
		m = frappe.db.get_value("Motorista", v.motorista, ["nome", "celular"], as_dict=True)
		contatos.insert(0, {"quem": _("Quem dirige"), "nome": m.nome, "telefone": m.celular})
	return contatos


def _da_empresa(quem, empresa):
	return {"quem": quem, "nome": frappe.db.get_value("Empresa", empresa, "razao_social"), "telefone": _telefone(empresa)}


def _telefone(empresa):
	return frappe.db.get_value("Empresa", empresa, "telefone")


def _no_prazo(f):
	"""O Frete anda, acabou há menos de 7 dias ou tem pendência: pagamento, Ocorrência, contestação ou recurso."""
	if f.situacao not in ("Concluído", "Cancelado"):
		return True
	fim = f.concluido_em or frappe.db.get_value(cancelamento.DOCTYPE, {"frete": f.name, "situacao": ["!=", cancelamento.DESFEITO]}, "pedido_em", order_by="creation desc") or f.modified
	ha_pouco = add_days(now_datetime(), -DIAS)
	return get_datetime(fim) > ha_pouco or _ha_pendencia(f, ha_pouco)


def _ha_pendencia(f, ha_pouco):
	if (
		frappe.db.exists("Ocorrencia", {"frete": f.name, "situacao": "Aberta"})
		or frappe.db.exists(cancelamento.DOCTYPE, {"frete": f.name, "situacao": ["in", cancelamento.ANDANDO]})
		or frappe.db.exists(recurso.DOCTYPE, {"frete": f.name, "situacao": "Aberta"})
		or frappe.db.exists("Estadia", {"frete": f.name, "situacao": "Contestada"})  # "A acertar" não muda mais: seguraria o número para sempre
	):
		return True
	# A parcela que ninguém marcou não segura o número para sempre: conta até 7 dias depois do vencimento. A não recebida conta até receber.
	return any(
		p.situacao == pagamento.NAO_RECEBIDO or (p.situacao == pagamento.A_PAGAR and p.vence_em and get_datetime(p.vence_em) > ha_pouco)
		for p in pagamento._parcelas(f)
	)
