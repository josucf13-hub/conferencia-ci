"""O que ainda dá para fazer com a Nota depois de emitida: cada ação, até quando e, se não dá, por quê.

Um lugar só responde. A requisição do evento recusa por `exigir`, a tela mostra o que `da_nota` devolve em `emissao.ler` e a
exclusão da conta espera por `prazo_final`. Assim a tela nunca promete um cancelamento que o servidor recusa.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime

from rota.emissor import ciot, quem_pode
from rota.emissor.situacao import AUTORIZADO, SO_CTE

# Os documentos de cada ação, na ordem em que ela os alcança. Cancelar vai primeiro ao MDF-e: o CT-e não cancela enquanto
# houver MDF-e autorizado com ele.
INSUCESSO, CANCELAR_INSUCESSO = "Insucesso na entrega", "Cancelar insucesso"
DOCUMENTOS = {
	"Cancelar": ("MDF-e", "CT-e", "NFS-e"),
	"Encerrar": ("MDF-e",),
	"Incluir condutor": ("MDF-e",),
	"Carta de correção": ("CT-e",),
	INSUCESSO: ("CT-e",),
	CANCELAR_INSUCESSO: ("CT-e",),
}
SEM_DOCUMENTO = {
	"Cancelar": "Esta Nota não tem documento autorizado para cancelar.",
	"Encerrar": "Esta Nota não tem MDF-e aberto para encerrar.",
	"Incluir condutor": "Esta Nota não tem MDF-e aberto para incluir condutor.",
	"Carta de correção": "Esta Nota não tem CT-e autorizado para corrigir.",
	INSUCESSO: "Esta Nota não tem entrega para registrar: o CT-e não está autorizado ou o registro já foi feito.",
	CANCELAR_INSUCESSO: "Esta Nota não tem registro de entrega que não deu certo para cancelar.",
}
ENCERRAMENTO, CARTA_DE_CORRECAO = "110112", "110110"  # tpEvento
INSUCESSO_DO_CTE, CANCELAMENTO_DO_INSUCESSO = "110190", "110191"
ESPERE = "Espere a resposta do autorizador antes de outra ação nesta Nota."
# Ajuste SINIEF 09/07, cláusula décima quarta: caput (até 168 horas da autorização) e § 7º (com CC-e não cancela).
PRAZO_CANCELAR_CTE = timedelta(hours=168)
# Ajuste SINIEF 21/10, cláusula décima terceira, e as perguntas frequentes do portal da SVRS: 24 horas da autorização.
PRAZO_CANCELAR_MDFE = timedelta(hours=24)
PRAZO_DO_MDFE_VENCIDO = (
	"Passou o prazo para cancelar o MDF-e: ele só cancela até 24 horas depois de autorizado. Se o "
	"caminhão não saiu, toque em Cancelar e encerre o MDF-e na cidade da coleta: depois disso o CT-e ainda cancela, até "
	"168 horas (7 dias) da autorização dele. Se já saiu, encerre onde o caminhão está."
)
COM_CARTA_DE_CORRECAO = "Esta Nota tem carta de correção e não pode mais ser cancelada: a lei não deixa cancelar o CT-e depois dela."
PRAZO_VENCIDO = "Passou o prazo para cancelar: o CT-e só cancela até 168 horas (7 dias) depois de autorizado."
# Ajuste SINIEF 09/07, cl. 14ª (CT-e), e Ajuste SINIEF 21/10, cl. 13ª (MDF-e): só cancela "desde que não tenha
# iniciado" a prestação ou o transporte. Depois disso, o MDF-e encerra onde o caminhão está (cl. 14ª do 21/10).
VIAGEM_INICIADA = (
	"Com a viagem começada, a lei não deixa cancelar o CT-e nem o MDF-e, mesmo dentro do prazo (Ajuste SINIEF 09/07, "
	"cláusula décima quarta; Ajuste SINIEF 21/10, cláusula décima terceira). Encerre o MDF-e no município onde o "
	"caminhão parou."
)
COM_SUBSTITUTO = "Este CT-e já foi substituído: a SEFAZ não deixa mais cancelar nem registrar nada nele. O que vale é o novo."
COM_COMPLEMENTAR = "O CT-e desta Nota tem um complementar autorizado. Cancele o complementar primeiro."
SUBSTITUTO_NAO_CANCELA = "A lei não deixa cancelar um CT-e substituto. Se ele saiu errado, dá para substituir de novo."
MDFE_CANCELADO = (
	"O MDF-e foi cancelado, mas o CT-e não. Para viajar, emita um MDF-e novo; para desfazer a nota, toque em Cancelar e "
	"tente cancelar o CT-e de novo."
)
COM_MDFE_ABERTO = "O MDF-e continua aberto: encerre onde o caminhão está."
VIAGEM_ENCERRADA = "Não cancela mais: a viagem já aconteceu, porque o MDF-e desta Nota foi encerrado. Depois que o caminhão sai, a lei não deixa cancelar o CT-e."


def da_nota(doc):
	"""{ação: {"pode", "motivo", "ate", "antes", "so_o_ciot"}} do que se aplica à Nota agora; a que não está aqui não
	aparece na tela. `motivo`: por que não pode. `ate`: o fim do prazo. `antes`: a cidade onde encerrar o MDF-e primeiro.
	`so_o_ciot`: sem documento autorizado, Cancelar cancela o CIOT gerado (#89 a). `sem_mdfe`: as UF de `sem_a_carga`. `chaves`: os CT-e da carta e do insucesso."""
	if doc.situacao == "Emitindo" or (doc.tac_documento and not doc.eh_o_tac()):  # na preparada, só o TAC age (#88)
		return {}
	if ciot.so_ele(doc) and not doc.viagem_iniciada:
		acoes = {"Cancelar": _resposta(so_o_ciot=True)}
	else:
		acoes = {acao: _resposta() for acao in DOCUMENTOS if alvos(doc, acao)}
		if "Cancelar" in acoes:
			acoes["Cancelar"] = cancelar(doc)
		if ufs := sem_a_carga(doc):
			acoes["Encerrar"] = _resposta(sem_mdfe=ufs)
		for acao in acoes.keys() & {"Carta de correção", INSUCESSO, CANCELAR_INSUCESSO}:
			acoes[acao]["chaves"] = [d.chave for d in alvos(doc, acao)]
	for acao in acoes:
		if recusa := quem_pode.de_outra_conta(acao, doc):
			acoes[acao] = _resposta(motivo=recusa)
	return acoes


def exigir(doc, acao, chave=None, desistiu=None):
	"""ValidationError com a mensagem para a pessoa se a Nota não aceita a ação agora: nada sai para o autorizador."""
	if doc.situacao == "Emitindo":
		frappe.throw(_(ESPERE))
	if acao == "Cancelar" and doc.viagem_iniciada:
		frappe.throw(_(VIAGEM_INICIADA))
	if (acao == "Cancelar" and ciot.so_ele(doc)) or (acao == "Encerrar" and desistiu and sem_a_carga(doc)):
		return
	if not alvos(doc, acao, chave):
		frappe.throw(_(SEM_DOCUMENTO[acao]))
	if acao == "Cancelar" and not (resposta := cancelar(doc))["pode"]:
		frappe.throw(resposta["motivo"])


def alvos(doc, acao, chave=None):
	"""Os documentos que a ação alcança, na ordem."""
	documentos = [d for tipo in DOCUMENTOS[acao] for d in doc.autorizados(tipo, chave)]
	if DOCUMENTOS[acao] == ("CT-e",):  # o substituído não recebe mais evento (rejeição 664), e a correção não tem entrega
		documentos = [d for d in documentos if not (doc.so_estadia and acao == INSUCESSO) and not corrigido(d.chave, "cte_substituido")]
	if acao in (INSUCESSO, CANCELAR_INSUCESSO):
		return [d for d in documentos if bool(insucesso_registrado(doc, d.chave)) == (acao == CANCELAR_INSUCESSO)]
	return documentos


def corrigido(chave, campo):
	"""Se saiu um CT-e que substitui (`cte_substituido`) ou complementa (`cte_complementado`) o da chave (correcao.py)."""
	notas = frappe.db.get_values("Nota", {campo: chave}, "name", pluck=True)
	if campo == "cte_complementado":  # a Nota de várias entregas diz o CT-e em cada uma (#106)
		notas += frappe.db.get_values("Entrega da Nota", {campo: chave}, "parent", pluck=True)
	return bool(notas and frappe.db.exists("Documento da Nota", {"parent": ["in", notas], "tipo": "CT-e", "situacao": AUTORIZADO}))


def insucesso_registrado(doc, chave):
	"""O evento de insucesso que vale para o CT-e, ou None. A SEFAZ aceita um por CT-e; cancelado, aceita outro (regra O08 do
	evento 110190 e O03 do 110191, MOC Online do CT-e, Recepção de Eventos Específicos, lido em 30/12/2026)."""
	do_cte = lambda tipo: [e for e in doc.eventos if e.chave == chave and e.tipo_evento == tipo]  # noqa: E731
	registrados = do_cte(INSUCESSO_DO_CTE)
	return registrados[-1] if len(registrados) > len(do_cte(CANCELAMENTO_DO_INSUCESSO)) else None


def cancelar(doc):
	"""O que a lei veda e o app sabe antes de enviar. A NFS-e fica sem prazo: é o do município, e não há consulta dele."""
	if any(e.tipo_evento == CARTA_DE_CORRECAO for e in doc.eventos):
		return _resposta(motivo=_(COM_CARTA_DE_CORRECAO))
	if _viagem_encerrada(doc):
		return _resposta(motivo=_(VIAGEM_ENCERRADA))
	if doc.viagem_iniciada:  # quem criou a Nota já registrou a saída (#101)
		return _resposta(motivo=_(VIAGEM_INICIADA))
	if doc.cte_substituido:  # Ajuste SINIEF 09/07, cl. 17ª, § 4º
		return _resposta(motivo=_(SUBSTITUTO_NAO_CANCELA))
	for cte in doc.autorizados("CT-e"):  # MOC do CT-e, evento de cancelamento, regra O12 (576), e o complementar que ficaria sem o original
		if corrigido(cte.chave, "cte_substituido"):
			return _resposta(motivo=_(COM_SUBSTITUTO))
		if corrigido(cte.chave, "cte_complementado"):
			return _resposta(motivo=_(COM_COMPLEMENTAR))
	do_cte, do_mdfe = _fim(doc, "CT-e", PRAZO_CANCELAR_CTE), _fim(doc, "MDF-e", PRAZO_CANCELAR_MDFE)
	agora = now_datetime()
	if do_cte and agora > do_cte:
		return _resposta(motivo=" ".join([_(PRAZO_VENCIDO), *([_(COM_MDFE_ABERTO)] if do_mdfe else [])]))
	if do_mdfe and agora > do_mdfe:
		return _resposta(motivo=_(PRAZO_DO_MDFE_VENCIDO), ate=do_cte, antes={"municipio": doc.origem_municipio, "uf": doc.origem_uf})
	return _resposta(ate=min((p for p in (do_cte, do_mdfe) if p), default=None))


def prazo_final(doc):
	"""Até quando algum CT-e da Nota ainda cancela, mesmo que antes seja preciso encerrar o MDF-e; None se não cancela mais."""
	resposta = cancelar(doc)
	return _fim(doc, "CT-e", PRAZO_CANCELAR_CTE) if resposta["pode"] or resposta["antes"] else None


def sem_a_carga(doc):
	"""As UF da carga que ficou sem MDF-e quando os outros já encerraram: a pessoa emite o que falta ou encerra a viagem
	sem ela. Com o MDF-e feito na NFF, quem encerra é `nff.encerrei`."""
	mdfes = situacoes(doc, "MDF-e")
	if doc.situacao in ("Encerrada", "Cancelada") or doc.mdfe_nff_chave or AUTORIZADO in mdfes or "Encerrado" not in mdfes:
		return []
	return doc.descargas_sem_mdfe()


def meio_cancelada(doc):
	"""Um MDF-e já cancelou e o CT-e não: a Nota não serve para viajar nem está desfeita."""
	return "Cancelado" in situacoes(doc, "MDF-e") and AUTORIZADO in situacoes(doc, "CT-e")


def aviso_do_mdfe_cancelado(doc):
	"""O que fazer com a Nota meio cancelada, para a tela; None se não é o caso."""
	return _(MDFE_CANCELADO) if doc.situacao == SO_CTE and falta_cancelar(doc) else None


def falta_cancelar(doc):
	"""Meio cancelada, e o CT-e ainda pode ir junto: com a viagem começada em outro MDF-e, não pode mais."""
	return meio_cancelada(doc) and not _viagem_encerrada(doc)


def situacoes(doc, tipo):
	"""A situação do documento mais novo de cada entrega ou UF (o MDF-e cancelado e reemitido conta o novo)."""
	return {d.grupo or None: d.situacao for d in doc.documentos if d.tipo == tipo}.values()


def _resposta(motivo=None, ate=None, antes=None, so_o_ciot=False, sem_mdfe=None):
	return {"pode": not motivo, "motivo": motivo, "ate": ate, "antes": antes, "so_o_ciot": so_o_ciot, "sem_mdfe": sem_mdfe}


def _fim(doc, tipo, prazo):
	"""Quando acaba o prazo do primeiro autorizado do `tipo`: a Nota cancela inteira ou não cancela."""
	autorizados = [get_datetime(d.autorizado_em) for d in doc.autorizados(tipo) if d.autorizado_em]
	return min(autorizados) + prazo if autorizados else None


def _viagem_encerrada(doc):
	"""Algum MDF-e já encerrou fora da cidade da coleta: a prestação começou, e nada mais cancela (as cláusulas de
	VIAGEM_INICIADA). Encerrado na coleta é o caminhão que não saiu, depois das 24 horas do MDF-e: o CT-e ainda
	cancela."""
	na_coleta = encerrados_na_coleta(doc)
	return any(d.tipo == "MDF-e" and d.situacao == "Encerrado" and d.chave not in na_coleta for d in doc.documentos)


def encerrados_na_coleta(doc):
	"""As chaves dos MDF-e encerrados onde o caminhão carregou: ele não saiu, e a carga ainda precisa de um."""
	return {
		e.chave for e in doc.eventos
		if e.tipo_evento == ENCERRAMENTO and e.cod_mun and e.cod_mun == doc.origem_cod_mun != doc.destino_cod_mun
	}  # fmt: skip
