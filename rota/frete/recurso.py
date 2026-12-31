"""O recurso do Contratado (#109): 48 horas para discutir, com a equipe, o valor e a culpa depois que a Empresa encerrou no
caminho a Viagem interrompida ou cancelou o Frete com o caminhão já na coleta.

Só o valor e a culpa: a carga pode seguir, e a escolha da Empresa não se desfaz aqui. Um por Frete, porque só uma das duas
decisões é a última. A equipe decide no Desk em 4 horas corridas, prazo que ela ajusta em Parâmetros do Frete.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, now_datetime

from rota.frete import cancelamento, carga as cargas, contratacao, contratado, filas, interrupcao, papel
from rota.frete.contratacao import _avisar, _gravar, _rota, _travado, _travar
from rota.nucleo import auditoria, avisos, formatos

DOCTYPE = "Recurso do Frete"
ABERTA, MANTIDA, REVISTA = "Aberta", "Mantida", "Revista"
PRAZO = timedelta(hours=48)
HORAS_DA_DECISAO = 4
TEXTO_MAXIMO = 2000


@frappe.whitelist(methods=["POST"])
def recorrer(frete: str, motivo: str):
	"""O Contratado diz por que discorda do valor ou da culpa. De novo, não muda nada."""
	eu, f = papel.ativo(), papel.achar(contratacao.DOCTYPE, frete)
	if not f or not contratacao._e_dele(f, contratado.de(eu)) or eu.papel == "Operador":
		frappe.throw(_("Só quem leva a carga recorre: o Caminhoneiro ou o Gestor da Transportadora."), frappe.PermissionError)
	motivo = (motivo or "").strip()
	if not motivo or len(motivo) > TEXTO_MAXIMO:
		frappe.throw(_("Escreva por que o valor ou a culpa não está certo."))
	r = _travado(_recorrer, f.name, cargas.chave(f), motivo)
	if r:
		_avisar(_da_empresa(f), "ocorrencia", f"recurso:{r.name}", _("Recurso do Contratado"), _(
			"Quem levou a carga do Frete de {0} recorreu do valor ou da culpa. A plataforma decide até {1}. O recurso não segura a carga: ela pode seguir."
		).format(_da_rota(f), formatos.data_hora(r.decidir_ate)), tela=f"frete/ocorrencia?f={f.name}")  # fmt: skip
	f.reload()
	return do_frete(f, "Contratado")


def _recorrer(frete, carga, motivo):
	_travar(carga)
	if frappe.db.exists(DOCTYPE, {"frete": frete}):
		return None
	f = frappe.get_doc(contratacao.DOCTYPE, frete)
	d = _decisao(f)
	if not d:
		frappe.throw(_("Só dá para recorrer depois que a Empresa encerra a Viagem parada ou cancela o Frete com o caminhão na coleta ou na estrada."))
	if not _no_prazo(d):
		frappe.throw(_("O prazo para recorrer foi até {0}.").format(formatos.data_hora(d.ate)))
	agora, horas = now_datetime(), flt(frappe.get_cached_doc("Parametros do Frete").prazo_do_recurso) or HORAS_DA_DECISAO
	r = frappe.get_doc({
		"doctype": DOCTYPE, "frete": f.name, "carga": f.carga, "contratante": f.contratante, **contratado.campos(f), d.campo: d.name,
		"motivo": motivo, "pedido_em": agora, "decidir_ate": agora + timedelta(hours=horas), "situacao": ABERTA,
		"valor_antes": d.valor, "valor_devido": d.valor, "volta_antes": d.volta, "valor_da_volta": d.volta, "culpa_antes": d.culpa, "culpa": d.culpa,
	})  # fmt: skip
	_gravar(r)
	auditoria.registrar("Recurso do Contratado", {"valor": d.valor, "culpa": d.culpa}, documento=r)
	return r


def do_frete(f, lado):
	"""O recurso na tela dos dois lados: até quando dá para pedir, ou o que foi pedido e decidido. None sem decisão a recorrer."""
	d = _decisao(f)
	if not d:
		return None
	campos = ["situacao", "motivo", "pedido_em", "decidir_ate", "valor_antes", "valor_devido", "volta_antes", "valor_da_volta", "culpa_antes", "culpa", "resposta", "decidido_em"]
	pedido = frappe.db.get_value(DOCTYPE, {"frete": f.name}, campos, as_dict=True)
	eu = papel.ativo()
	return {"pode": not pedido and lado == "Contratado" and eu.papel != "Operador" and _no_prazo(d), "ate": d.ate, "pedido": pedido}


def conferir_a_decisao(r):
	"""No validate, com a Carga travada: a equipe só muda valor e culpa, e o valor respeita o piso dos km rodados."""
	if r.situacao not in (MANTIDA, REVISTA):
		frappe.throw(_("Escolha Mantida ou Revista."))
	antes = {"valor_devido": r.valor_antes, "valor_da_volta": r.volta_antes, "culpa": r.culpa_antes}
	if r.situacao == MANTIDA:
		return r.update(antes)
	f = frappe.get_doc(contratacao.DOCTYPE, r.frete)
	d, mudou = _decisao(f), _mudancas(r)
	if not mudou:
		frappe.throw(_("Mude o valor ou a culpa, ou escolha Mantida."))
	if "valor_devido" in mudou and not flt(d.piso) <= flt(r.valor_devido, 2) <= flt(f.valor, 2):
		frappe.throw(_("O valor devido vai do piso da ANTT dos km rodados, {0}, até o valor do Frete, {1}.").format(formatos.reais(d.piso or 0), formatos.reais(f.valor)))
	if "valor_da_volta" in mudou and (r.ocorrencia or flt(r.valor_da_volta) < 0):
		frappe.throw(_("A volta só existe no Frete que a Empresa cancelou."))
	if "culpa" in mudou and not (r.cancelamento and r.culpa):
		frappe.throw(_("A culpa só existe no Frete cancelado."))


def aplicar_a_decisao(r):
	"""No on_update, com a decisão já conferida: o valor e a culpa novos passam a valer nas contas do Frete e na Reputação."""
	f, mudou = frappe.get_doc(contratacao.DOCTYPE, r.frete), _mudancas(r)
	if mudou:
		doc = frappe.get_doc(interrupcao.DOCTYPE, r.ocorrencia) if r.ocorrencia else frappe.get_doc(cancelamento.DOCTYPE, r.cancelamento)
		doc.update(mudou)
		if "valor_devido" in mudou:
			doc.conta = cancelamento.FEITA
		doc.flags.do_app = True
		_gravar(doc)
		if "culpa" in mudou:
			f.culpa = r.culpa
			_gravar(f)
	auditoria.registrar("Recurso do Contratado decidido", {"situacao": r.situacao, **mudou}, documento=r)
	texto = _("A plataforma decidiu o recurso do Frete de {0}: o valor e a culpa ficam como estavam.") if r.situacao == MANTIDA else _(
		"A plataforma decidiu o recurso do Frete de {0}: o valor ou a culpa mudou. Veja no app."
	)  # fmt: skip
	texto = texto.format(_da_rota(f)) + " "
	avisos.avisar(  # o Desk grava o aviso junto com a decisão
		[*contratado.pessoas(f), *_da_empresa(f)], "plataforma", f"recurso-decidido:{r.name}", _("Decisão do recurso"),
		texto + _("O que a plataforma conferiu: {0}").format(r.resposta), texto + _(filas.LEIA_NO_APP), tela="frete/avisos",
	)  # fmt: skip


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: sai o recurso, que é o texto da pessoa. O valor e a culpa decididos ficam no registro do Frete."""
	if donos := frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True):
		if nomes := frappe.db.get_values(DOCTYPE, {"caminhoneiro": ["in", donos]}, ["name", "frete"], as_dict=True):
			frappe.db.delete("Version", {"ref_doctype": DOCTYPE, "docname": ["in", [r.name for r in nomes]]})
			frappe.db.delete(DOCTYPE, {"name": ["in", [r.name for r in nomes]]})
			for r in nomes:
				contratacao.guardar_os_pontos(r.frete)


# --- por dentro ---


def _decisao(f):
	"""A última decisão da Empresa sobre este Frete que o Contratado pode discutir, com o que vale agora, ou None."""
	if not f.carga:  # no externo (#107) quem decide é ele mesmo
		return None
	if f.situacao == "Concluído" and (o := interrupcao.parcial(f.name)):
		return frappe._dict(campo="ocorrencia", name=o.name, conta=o.conta, valor=o.valor_devido, piso=o.piso_do_trecho, volta=0, culpa=None, ate=get_datetime(o.decidida_em) + PRAZO)
	if f.situacao != "Cancelado":
		return None
	# `espera_desde`: o caminhão já tinha chegado à coleta. Antes disso qualquer lado cancela, e só a culpa se contesta (#120).
	filtros = {"frete": f.name, "situacao": ["in", (cancelamento.CONCLUIDO, cancelamento.MANTIDO)], "lado": "Contratante", "espera_desde": ["is", "set"]}
	campos = ["name", "conta", "valor_devido as valor", "piso_do_trecho as piso", "valor_da_volta as volta", "culpa", "concluido_em"]
	c = frappe.db.get_value(cancelamento.DOCTYPE, filtros, campos, as_dict=True, order_by="creation desc")
	return c and c.update(campo="cancelamento", ate=get_datetime(c.concluido_em) + PRAZO) or c


def _no_prazo(d):
	"""Sem saber onde o caminhão parou não há valor: só a equipe põe um, e o prazo não corre."""
	return now_datetime() <= d.ate or d.conta == "Sem local"


def _mudancas(r):
	pares = (("valor_devido", "valor_antes"), ("valor_da_volta", "volta_antes"))
	mudou = {campo: flt(r.get(campo), 2) for campo, antes in pares if flt(r.get(campo), 2) != flt(r.get(antes), 2)}
	return {**mudou, "culpa": r.culpa} if (r.culpa or None) != (r.culpa_antes or None) else mudou


def _da_empresa(f):
	return contratado.pessoas_da_empresa(f.contratante, frappe.db.get_value(cargas.DOCTYPE, f.carga, "publicado_por"))


def _da_rota(f):
	return _rota(cargas.do_frete(cargas.chave(f)))
