"""O recurso do Contratado (#109): 48 horas para discutir, com a equipe, o valor e a culpa depois que a Empresa encerrou no
caminho a Viagem interrompida ou cancelou o Frete com o caminhão já na coleta ou a caminho dela. Quando é o Contratado que sai
porque esperou 24 horas sem carregar, quem paga é a Empresa, e o recurso é dela, no mesmo prazo.

Só o valor e a culpa: a carga pode seguir, e a escolha da Empresa não se desfaz aqui. Um por lado: quando os km saem da cidade
que quem leva informou, os dois podem recorrer, e a segunda decisão parte do que a primeira deixou. Se a primeira muda o valor ou
a culpa, quem ainda não recorreu ganha 48 horas a partir dela: pode ter concordado só com o valor antigo. A equipe decide no
Desk em 4 horas corridas, prazo que ela ajusta em Parâmetros do Frete.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, now_datetime

from rota.frete import cancelamento, carga as cargas, contratacao, contratado, filas, interrupcao, papel
from rota.frete.contratacao import _avisar, _gravar, _rota, _travado, _travar
from rota.nucleo import auditoria, avisos, formatos
from rota.nucleo.empresa import FaltaTerminar

DOCTYPE = "Recurso do Frete"
ABERTA, MANTIDA, REVISTA = "Aberta", "Mantida", "Revista"
PRAZO = timedelta(hours=48)
HORAS_DA_DECISAO = 4
TEXTO_MAXIMO = 2000
ANTES = {"valor_devido": "valor_antes", "valor_da_volta": "volta_antes", "culpa": "culpa_antes"}


@frappe.whitelist(methods=["POST"])
def recorrer(frete: str, motivo: str):
	"""Quem não decidiu diz por que discorda do valor ou da culpa. De novo, não muda nada."""
	eu, f = papel.ativo(), papel.achar(contratacao.DOCTYPE, frete)
	da_empresa = bool(f and (d := _decisao(f)) and "Contratante" in d.quem and (f.contratante == eu.empresa or len(d.quem) == 1))
	if da_empresa and (eu.papel == "Operador" or cancelamento._parte(f.name)[1] != "Contratante"):
		frappe.throw(_("Aqui quem recorre é a Empresa que contratou, pelo Gestor dela."), frappe.PermissionError)
	if not da_empresa and (not f or not contratacao._e_dele(f, contratado.de(eu)) or eu.papel == "Operador"):
		frappe.throw(_("Só quem leva a carga recorre: o Caminhoneiro ou o Gestor da Transportadora."), frappe.PermissionError)
	motivo = (motivo or "").strip()
	if not motivo or len(motivo) > TEXTO_MAXIMO:
		frappe.throw(_("Escreva por que o valor ou a culpa não está certo."))
	r = _travado(_recorrer, f.name, cargas.chave(f), motivo, "Contratante" if da_empresa else "Contratado")
	if r and da_empresa:
		_avisar(contratado.pessoas(f), "ocorrencia", f"recurso:{r.name}", _("Recurso da Empresa"), _(
			"A Empresa do Frete de {0} recorreu do valor da ida e da volta até a coleta. A plataforma decide até {1}."
		).format(_da_rota(f), formatos.data_hora(r.decidir_ate)), tela=f"frete/cancelar?f={f.name}")  # fmt: skip
	elif r:
		_avisar(_da_empresa(f), "ocorrencia", f"recurso:{r.name}", _("Recurso do Contratado"), _(
			"Quem levou a carga do Frete de {0} recorreu do valor ou da culpa. A plataforma decide até {1}. O recurso não segura a carga: ela pode seguir."
		).format(_da_rota(f), formatos.data_hora(r.decidir_ate)), tela=f"frete/ocorrencia?f={f.name}")  # fmt: skip
	f.reload()
	return do_frete(f, "Contratante" if da_empresa else "Contratado")


def _recorrer(frete, carga, motivo, quem):
	_travar(carga)
	if frappe.db.exists(DOCTYPE, {"frete": frete, "pedido_por": quem}):
		return None
	f = frappe.get_doc(contratacao.DOCTYPE, frete)
	d = _decisao(f)
	if not d or quem not in d.quem:
		frappe.throw(_("Só dá para recorrer depois que a Empresa encerra a Viagem parada ou cancela o Frete com o caminhão a caminho da coleta, nela ou na estrada."))
	if not _no_prazo(d):
		frappe.throw(_("O prazo para recorrer foi até {0}.").format(formatos.data_hora(d.ate)))
	agora, horas = now_datetime(), flt(frappe.get_cached_doc("Parametros do Frete").prazo_do_recurso) or HORAS_DA_DECISAO
	r = frappe.get_doc({
		"doctype": DOCTYPE, "frete": f.name, "carga": f.carga, "contratante": f.contratante, **contratado.campos(f), d.campo: d.name,
		"pedido_por": quem, "motivo": motivo, "pedido_em": agora, "decidir_ate": agora + timedelta(hours=horas), "situacao": ABERTA,
		"valor_antes": d.valor, "valor_devido": d.valor, "volta_antes": d.volta, "valor_da_volta": d.volta, "culpa_antes": d.culpa, "culpa": d.culpa,
	})  # fmt: skip
	_gravar(r)
	auditoria.registrar(f"Recurso do {quem}", {"valor": d.valor, "culpa": d.culpa}, documento=r)
	return r


def do_frete(f, lado):
	"""O recurso na tela dos dois lados: até quando dá para pedir, e o que cada lado pediu e a equipe decidiu. None sem decisão a recorrer."""
	d = _decisao(f)
	if not d:
		return None
	campos = ["situacao", "pedido_por", "motivo", "pedido_em", "decidir_ate", "valor_antes", "valor_devido", "volta_antes", "valor_da_volta", "culpa_antes", "culpa", "resposta", "decidido_em"]
	pedidos = {p.pedido_por: p for p in frappe.db.get_values(DOCTYPE, {"frete": f.name}, campos, as_dict=True)}
	pedido, do_outro = pedidos.pop(lado, None), next(iter(pedidos.values()), None)
	eu = papel.ativo()
	return {"pode": not pedido and lado in d.quem and eu.papel != "Operador" and _no_prazo(d), "ate": d.ate, "pedido": pedido, "do_outro": do_outro, "da_empresa": lado == "Contratante", "pela_cidade": d.lado == "Contratante"}


def conferir_a_decisao(r):
	"""No validate, com a Carga travada: a equipe só muda valor e culpa, e o valor respeita o piso dos km rodados. No recurso da
	Empresa o valor pode descer até zero, porque o que ela discute é se o caminhão esperou mesmo."""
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
		for nome in frappe.db.get_values(DOCTYPE, {"frete": r.frete, "situacao": ABERTA, "name": ["!=", r.name]}, pluck=True):
			outro = frappe.get_doc(DOCTYPE, nome)  # o do outro lado, ainda aberto: "Mantida" nele é manter o que vale agora
			outro.update({**mudou, **{ANTES[campo]: valor for campo, valor in mudou.items()}})
			outro.flags.do_app = True
			_gravar(outro)
	auditoria.registrar("Recurso do Contratado decidido", {"situacao": r.situacao, **mudou}, documento=r)
	texto = _("A plataforma decidiu o recurso do Frete de {0}: o valor e a culpa ficam como estavam.") if r.situacao == MANTIDA else _(
		"A plataforma decidiu o recurso do Frete de {0}: o valor ou a culpa mudou. Veja no app."
	)  # fmt: skip
	texto = texto.format(_da_rota(f)) + " "
	if mudou and (d := _decisao(f)) and frappe.db.count(DOCTYPE, {"frete": f.name}) < len(d.quem):
		texto += _("Quem ainda não recorreu pode recorrer até {0}.").format(formatos.data_hora(d.ate)) + " "
	avisos.avisar(  # o Desk grava o aviso junto com a decisão
		[*contratado.pessoas(f), *_da_empresa(f)], "plataforma", f"recurso-decidido:{r.name}", _("Decisão do recurso"),
		texto + _("O que a plataforma conferiu: {0}").format(r.resposta), texto + _(filas.LEIA_NO_APP), tela="frete/avisos",
	)  # fmt: skip


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: sai o recurso que a pessoa escreveu, do Contratado ou do produtor rural que contrata. O do outro lado
	fica, e a equipe decide. O valor e a culpa decididos ficam no registro do Frete."""
	donos = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	for lado, campo, seus in (("Contratado", "caminhoneiro", donos), ("Contratante", "contratante", contratacao._da_pessoa(emitentes))):
		if seus and (nomes := frappe.db.get_values(DOCTYPE, {campo: ["in", seus], "pedido_por": lado}, ["name", "frete"], as_dict=True)):
			frappe.db.delete("Version", {"ref_doctype": DOCTYPE, "docname": ["in", [r.name for r in nomes]]})
			frappe.db.delete(DOCTYPE, {"name": ["in", [r.name for r in nomes]]})
			for r in nomes:
				contratacao.guardar_os_pontos(r.frete)


def virou_empresa(caminhoneiro, empresa, motorista):
	"""rota_virou_empresa: na Empresa ele não lê mais os Fretes do cadastro antigo. Por isso a mudança espera a conta que falta
	fazer, às vezes com a cidade que só ele sabe, o prazo de qualquer lado para recorrer e o recurso sem resposta."""
	dele = {"caminhoneiro": caminhoneiro}
	com_conta = {
		nome for doctype in (cancelamento.DOCTYPE, interrupcao.DOCTYPE)
		for nome in frappe.db.get_values(doctype, {**dele, "frete": ["is", "set"]}, "frete", pluck=True)
	}  # fmt: skip
	if (
		frappe.db.exists(DOCTYPE, {**dele, "situacao": ABERTA})
		or frappe.db.exists(cancelamento.DOCTYPE, {**dele, "conta": cancelamento.A_FAZER, "situacao": ["!=", cancelamento.DESFEITO]})
		or frappe.db.exists(interrupcao.DOCTYPE, {**dele, "conta": cancelamento.A_FAZER})
		or any((d := _decisao(frappe.get_doc(contratacao.DOCTYPE, f))) and now_datetime() <= d.ate for f in com_conta)
	):
		frappe.throw(_(
			"Um Frete seu foi cancelado ou parou no caminho, e a conta dele ainda pode mudar. Veja em Meus Fretes e espere o prazo de "
			"recurso, de 48 horas, antes de passar a conta para a Empresa."
		), FaltaTerminar)  # fmt: skip


# --- por dentro ---


def _decisao(f):
	"""A última decisão da Empresa sobre este Frete que o Contratado pode discutir, com o que vale agora, ou None."""
	if not f.carga:  # no externo (#107) quem decide é ele mesmo
		return None
	if f.situacao == "Concluído" and (o := interrupcao.parcial(f.name)):
		return frappe._dict(campo="ocorrencia", quem=("Contratado",), name=o.name, conta=o.conta, valor=o.valor_devido, piso=o.piso_do_trecho, volta=0, culpa=None, ate=_ate(o.decidida_em, o.conta_em))
	if f.situacao != "Cancelado":
		return None
	filtros = {"frete": f.name, "situacao": ["in", (cancelamento.CONCLUIDO, cancelamento.MANTIDO)]}
	campos = ["name", "lado", "motivo", "vazio", "espera_desde", "saiu_de", "estava_em", "conta", "valor_devido as valor", "piso_do_trecho as piso", "valor_da_volta as volta", "culpa", "concluido_em", "conta_em"]
	c = frappe.db.get_value(cancelamento.DOCTYPE, filtros, campos, as_dict=True, order_by="creation desc")
	da_empresa = c and c.lado == "Contratado" and c.motivo == cancelamento.SEM_CARREGAR and c.vazio
	# Antes de o caminhão sair para a coleta qualquer lado cancela sem conta, e só a culpa se contesta (#120).
	if not c or not (da_empresa or (c.lado == "Contratante" and (c.espera_desde or c.vazio))):
		return None
	# Na conta do vazio o piso é o que foi calculado, e pode passar do valor do Frete, que é o teto.
	informada = c.vazio and (c.saiu_de or c.estava_em)  # os km saem do que quem recebe disse: a Empresa também pode discutir
	menor = 0 if da_empresa or informada else min(flt(c.piso), flt(f.valor, 2))
	quem = ("Contratante",) if da_empresa else ("Contratado", "Contratante") if informada else ("Contratado",)
	revista_em = frappe.db.get_value(DOCTYPE, {"frete": f.name, "situacao": REVISTA}, "decidido_em", order_by="decidido_em desc")
	return c.update(campo="cancelamento", quem=quem, piso=menor, ate=_ate(c.concluido_em, c.conta_em, revista_em))


def _ate(*desde):
	"""O prazo só corre com o valor à vista: a conta pode esperar o servidor de rota ou o encerramento do MDF-e."""
	return max(get_datetime(x) for x in desde if x) + PRAZO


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
