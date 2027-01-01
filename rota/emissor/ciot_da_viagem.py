"""O CIOT que a Transportadora com mais de 3 caminhões gera antes de existir Nota (ADR 0009, #113).

Quem prepara a viagem é outro módulo: manda uma referência em texto e os dados, na transação dele, e lê a resposta depois.
O Emissor não sabe o que a referência quer dizer. A conversa com a ANTT, as mensagens e o Simulado são os de
`rota.emissor.ciot`, os mesmos da Nota: aqui só muda quem guarda o número, e quando ele encerra.

Tudo com a ANTT roda no worker, que é onde o A1 abre (ADR 0007), fora da transação de quem pediu. O número da DLL fica gravado
("Declarando") antes de a declaração sair. Se o processo cair no meio, o app consulta esse número na ANTT e, se ela não o
conhece, declara o mesmo de novo: nunca há um segundo CIOT para a mesma referência, nem um aceito sem registro.
"""

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import add_to_date, now_datetime

from rota.emissor import ciot, por_referencia
from rota.emissor.autorizadores import SemResposta
from rota.emissor.suspensao import parcela_unica
from rota.nucleo import adaptadores, auditoria, empresa
from rota.nucleo.documentos import documento_valido, so_digitos

DOCTYPE = "CIOT da Viagem"
HOOK = "rota_ciot_mudou"
VALE = ("Contingência", "Declarado")  # o número já serve: em contingência a ANTT aceita por 168 horas (regra B96)
ACABOU = ("Recusado", "Encerrado", "Cancelado", "Fora do prazo")
PIX = "a chave PIX em que a Empresa recebe o frete"
DESTINATARIO = "o CPF ou CNPJ de quem recebe a carga"
DEMORA = 5  # minutos sem resposta gravada: o worker caiu ou o pedido se perdeu na fila
SEM_VALOR = "O CIOT {0} desta viagem não vale mais na ANTT ({1}). A Nota não sai com ele. Fale com quem fechou o frete."


# --- o que quem prepara a viagem chama, na transação dele ---


def ligado():
	return bool(frappe.db.get_single_value(adaptadores.CONFIG, "ciot_ativo"))


def faltam(empresa_, dados):
	"""O que ainda não dá para declarar à ANTT, em palavras; vazio se pode gerar."""
	return _faltam(_novo(None, empresa_, dados))


def pedir(referencia, empresa_, dados):
	"""Pede o CIOT da `referencia` no toque de quem pode emitir pela Empresa. O repetido não pede outro."""
	empresa.exigir_emissao(empresa_)
	if nome := frappe.db.get_value(DOCTYPE, {"referencia": referencia}):
		return _na_fila(nome)
	doc = _novo(referencia, empresa_, dados)
	if falta := _faltam(doc):
		frappe.throw(_("Para gerar o CIOT, falta {0}.").format("; ".join(falta)))
	try:
		# Exceção listada em ci/regras.py: a equipe não lê nem grava este DocType; a permissão de emitir é a de cima.
		doc.insert(ignore_permissions=True)
	except frappe.UniqueValidationError as erro:  # outra transação pediu primeiro: quem chama repete, como no erro 1020
		frappe.clear_last_message()
		raise frappe.QueryDeadlockError(erro) from erro
	auditoria.registrar("CIOT da viagem pedido", mudanca={"referencia": referencia}, documento=doc)
	_na_fila(doc.name)


def cancelar(referencia, justificativa):
	"""A viagem não sai com este CIOT: o app cancela o que ele mesmo gerou, e o que ainda não foi à ANTT não vai mais. Quem
	chama confere se a pessoa pode desfazer a viagem; não é ato novo, então não pede a permissão de emitir."""
	doc = _da(referencia)
	if doc.ciot_situacao not in ACABOU:
		doc.db_set({"ciot_pendente": "Cancelar", "ciot_justificativa": justificativa, "ciot_motivo": None})
		auditoria.registrar("CIOT da viagem: cancelar pedido", mudanca={"ciot": doc.ciot}, documento=doc)
		_na_fila(doc.name)


def encerrar(referencia):
	"""A viagem terminou, ou a ANTT não aceitou cancelar. Espera o último MDF-e se houver algum aberto."""
	doc = _que_pode_emitir(referencia)
	if doc.ciot_situacao not in ACABOU:
		doc.db_set({"entregue": 1, "ciot_pendente": "Encerrar", "ciot_motivo": None})
		auditoria.registrar("CIOT da viagem: encerrar pedido", mudanca={"ciot": doc.ciot}, documento=doc)
		_na_fila(doc.name)


def entregas_terminadas(referencia):
	"""Não há mais entrega pendente. Sozinho não encerra: quem encerra é o toque do Emitente, no MDF-e ou em `encerrar`."""
	if nome := frappe.db.get_value(DOCTYPE, {"referencia": referencia}):
		frappe.get_doc(DOCTYPE, nome).db_set("entregue", 1)
		_na_fila(nome)


def ler(referencia):
	"""{"numero", "documento", "situacao", "motivo", "pendente", "nao_cancelou" (a ANTT recusou), "mdfe_aberto", "fim"}, lido
	agora; None se não há."""
	doc = _da(referencia)
	return doc and {
		"numero": doc.ciot, "documento": doc.ciot_documento, "situacao": doc.ciot_situacao or "", "motivo": doc.ciot_motivo,
		"pendente": doc.ciot_pendente, "nao_cancelou": bool(doc.ciot_justificativa and not doc.ciot_pendente and doc.ciot_situacao in VALE), "mdfe_aberto": _mdfe_aberto(doc), "fim": doc.viagem_fim,
	}


def para_a_nota(referencia):
	"""Os campos da Nota que saem do CIOT: ela o recebe como gerado pelo app, com o que a ANTT já conhece."""
	doc = _da(referencia)
	if not doc or doc.ciot_situacao not in VALE:
		frappe.throw(_("O CIOT desta viagem ainda não saiu na ANTT."))
	return {
		"ciot_da_viagem": doc.name, "ciot": doc.ciot, "ciot_documento": doc.ciot_documento, "ciot_gerado": 1, "ciot_digitado": 0,
		"antt_aviso": doc.antt_aviso, "viagem_inicio": doc.viagem_inicio, "viagem_fim": doc.viagem_fim,
		"pagamento_pix": doc.pagamento_pix, "pagamento_a_prazo": doc.pagamento_a_prazo,
		"parcelas": [{"vencimento": p.vencimento, "valor": p.valor} for p in doc.parcelas],
	}


# --- o que a Nota chama, no worker dela ---


def recusa(nota):
	"""O motivo de a Nota não sair com o CIOT da viagem; None se ele vale."""
	doc = frappe.get_doc(DOCTYPE, nota.ciot_da_viagem)
	return None if doc.ciot_situacao in VALE else _(SEM_VALOR).format(doc.ciot, doc.ciot_situacao)


def mdfe_encerrou(nota):
	"""O Emitente encerrou o último MDF-e da Nota: o CIOT vai junto, se as entregas terminaram e não há outro MDF-e aberto."""
	doc = frappe.get_doc(DOCTYPE, nota.ciot_da_viagem)
	if doc.ciot_situacao not in ACABOU and not doc.ciot_pendente:
		ciot._gravar(doc, ciot_pendente="Encerrar", ciot_motivo=None)
	trabalhar(doc.name)


# --- o worker ---


def trabalhar(nome):
	"""Faz o que falta deste CIOT na ANTT. Pode rodar de novo, e dois juntos não falam com ela ao mesmo tempo."""
	with _so_eu(nome) as livre:
		if not livre:
			return  # o outro está falando com a ANTT; `retomar` pega o que ele não viu
		doc = frappe.get_doc(DOCTYPE, nome)
		if doc.ciot_situacao in ACABOU:
			return
		if not doc.ciot_situacao and doc.ciot_pendente:  # desistiram antes de o número existir: nada vai à ANTT
			return ciot._gravar(doc, ciot_situacao="Cancelado", ciot_pendente=None)
		if doc.ciot_situacao not in VALE:
			_declarar(doc)
			doc.reload()  # um cancelamento pode ter chegado enquanto a ANTT respondia
			if doc.ciot_situacao == "Contingência":
				return  # a ANTT acabou de não responder: `transmitir` tenta de hora em hora
		if doc.ciot_situacao == "Contingência" or (doc.ciot_situacao == "Declarado" and _pode(doc)):
			_acertar(doc)


def retomar():
	"""Job a cada 5 minutos: o que o worker deixou no meio, ou o pedido que a fila perdeu."""
	antes = add_to_date(now_datetime(), minutes=-DEMORA)
	for nome in frappe.get_list(DOCTYPE, {"ciot_situacao": ["in", ["", "Declarando"]], "modified": ["<", antes]}, pluck="name"):
		_sem_parar(nome)
	for nome in frappe.get_list(DOCTYPE, {"ciot_situacao": ["in", VALE], "ciot_pendente": ["is", "set"], "ciot_motivo": ["is", "not set"]}, pluck="name"):
		_sem_parar(nome)


def transmitir():
	"""Job de hora em hora, com o das Notas: contingência, e o encerrar ou cancelar que a ANTT não respondeu."""
	for nome in frappe.get_list(DOCTYPE, {"ciot_situacao": ["in", VALE]}, or_filters={"ciot_situacao": "Contingência", "ciot_pendente": ["is", "set"]}, pluck="name"):
		_sem_parar(nome)


def _sem_parar(nome):
	try:
		trabalhar(nome)
	except Exception:  # um que falhe não segura os outros
		frappe.db.rollback()
		frappe.log_error(f"CIOT da viagem: {nome}")


def _declarar(doc):
	antt = adaptadores.adaptador("ciot")
	try:
		if doc.ciot_situacao == "Declarando":  # caiu entre o pedido e a gravação: a ANTT pode ter recebido
			resposta = antt.consultar({"CodigoIdentificacaoOperacao": doc.ciot, "AnoDeclaracao": doc.ciot_declarado_em.year}, doc.emitente)
			_nova_leitura()
			if resposta.ok:
				return ciot._declarado(doc, resposta)
		else:
			numero = antt.gerar(doc.ciot_documento)
			doc.ciot_declarado_em = now_datetime()
			ciot._gravar(
				doc, ciot=numero, ciot_situacao="Declarando", ciot_declarado_em=doc.ciot_declarado_em, ciot_placa=ciot._placa(doc),
				ciot_veiculos=ciot.combinacao(doc), ciot_conteudo=ciot._conteudo(doc),
			)  # fmt: skip
		resposta = antt.declarar(ciot.declaracao(doc), doc.emitente)
		_nova_leitura()
	except SemResposta:
		_nova_leitura()
		aviso = _(ciot.CONTINGENCIA)
		ciot._gravar(doc, ciot_gerado=1, ciot_situacao="Contingência", ciot_motivo=aviso, antt_aviso=aviso)
		auditoria.registrar("CIOT em contingência", mudanca={"ciot": doc.ciot}, documento=doc)
		return
	except frappe.ValidationError as erro:  # gerador fora, certificado bloqueado ou mensagem fora do leiaute: nada saiu
		frappe.db.rollback()
		frappe.clear_last_message()
		return _recusado(doc, str(erro))
	if resposta.ok:
		return ciot._declarado(doc, resposta)
	if resposta.codigo == ciot.EQUIPARADA:
		_recusado(doc, _(ciot.EQUIPARADA_TEXTO))
		return ciot.marcar_equiparada(doc.empresa)
	_recusado(doc, _("A ANTT recusou o CIOT. {0}: {1}").format(resposta.codigo, resposta.mensagem))


def _acertar(doc):
	if not _pode(doc):
		doc.ciot_pendente = None  # só nesta leitura: transmite a contingência, e o pedido continua gravado para depois
	if doc.ciot_pendente == "Encerrar" and (pesos := _pesos(doc)):
		doc.peso = sum(pesos)  # o que rodou de verdade, que a Nota sabe e a atribuição não sabia
	ciot.acertar(doc)
	if doc.ciot_situacao == "Contingência" and frappe.db.get_value("Empresa", doc.empresa, "ciot_equiparada"):
		_recusado(doc, _(ciot.EQUIPARADA_TEXTO))


def _recusado(doc, motivo):
	ciot._gravar(doc, ciot_situacao="Recusado", ciot_pendente=None, ciot_gerado=0, ciot_motivo=motivo)
	auditoria.registrar("CIOT da viagem recusado", mudanca={"ciot": doc.ciot, "motivo": motivo}, documento=doc)


def _pode(doc):
	"""O pedido pode ir agora? Cancelar, sempre. Encerrar, só sem entrega pendente e sem MDF-e aberto em nenhuma Nota."""
	return doc.ciot_pendente == "Cancelar" or (doc.ciot_pendente == "Encerrar" and bool(doc.entregue) and not _mdfe_aberto(doc))


def _notas(doc):
	return [frappe.get_doc("Nota", n) for n in frappe.db.get_values("Nota", {"ciot_da_viagem": doc.name}, "name", pluck=True)]


def _mdfe_aberto(doc):
	"""Em "Emitindo" o MDF-e pode estar saindo; se o da Nota já encerrou, é o próprio encerramento que está no worker."""
	return any(
		por_referencia.mdfe_aberto(n) or (n.situacao == "Emitindo" and not any(d.tipo == "MDF-e" and d.situacao == "Encerrado" for d in n.documentos))
		for n in _notas(doc)
	)  # fmt: skip


def _pesos(doc):
	return [n.peso for n in _notas(doc) if n.peso and n.situacao != "Cancelada"]


# --- por dentro ---


def avisar(doc):
	"""Chama o hook `rota_ciot_mudou` com a referência. O erro de quem ouve não atrapalha a ANTT."""
	for metodo in frappe.get_hooks(HOOK):
		try:
			frappe.call(metodo, aviso={"referencia": doc.referencia})  # nosemgrep: frappe-codeinjection-eval  # o método vem do hooks.py, não de quem usa
		except Exception:
			frappe.log_error(f"Aviso do CIOT não entregue: {metodo}")


def _novo(referencia, empresa_, dados):
	doc = frappe.new_doc(DOCTYPE)
	e = frappe.db.get_value("Empresa", empresa_, ["emitente", "cnpj"], as_dict=True)
	a_prazo = parcela_unica(dados.get("valor_frete"), dados.get("pagamento_adiantamento"), dados.get("pagamento_prazo"), dados.get("viagem_inicio"))
	doc.update({**dados, "parcelas": a_prazo, "pagamento_a_prazo": int(bool(a_prazo)), "referencia": referencia, "empresa": empresa_, "emitente": e.emitente, "ciot_documento": e.cnpj})
	for campo in ("origem_cod_mun", "destino_cod_mun", "ncm", "cep_carga", "cep_descarga", "pagamento_documento", "destinatario_documento"):
		doc.set(campo, so_digitos(doc.get(campo)) or None)
	return doc


def _faltam(doc):
	lista = ciot.pendencias(doc)
	if not documento_valido(doc.destinatario_documento or ""):
		lista.append(_(DESTINATARIO))
	if not (doc.origem_cod_mun and doc.destino_cod_mun):
		lista.append(_("o município da coleta e o da entrega, com o CEP certo"))
	if not doc.pagamento_pix:
		lista.append(_(PIX))
	return lista


def _que_pode_emitir(referencia):
	doc = _da(referencia)
	if not doc:
		frappe.throw(_("Não há CIOT gerado pelo app nesta viagem."))
	empresa.exigir_emissao(doc.empresa)
	return doc


def _da(referencia):
	nome = referencia and frappe.db.get_value(DOCTYPE, {"referencia": referencia})
	return frappe.get_doc(DOCTYPE, nome) if nome else None


def _na_fila(nome):
	frappe.enqueue(trabalhar, queue="short", nome=nome, enqueue_after_commit=True)


@contextmanager
def _so_eu(nome):
	"""A trava é do banco e da conexão: não é de linha, atravessa os commits de `ciot._gravar` e cai sozinha se o processo morrer."""
	trava = f"{frappe.conf.db_name}:ciot:{nome}"
	livre = bool(frappe.db.sql("select get_lock(%s, 10)", trava)[0][0])
	_nova_leitura()
	try:
		yield livre
	finally:
		if livre:
			frappe.db.sql("select release_lock(%s)", trava)


def _nova_leitura():
	"""Nada pendente de gravar aqui: só solta a leitura antiga, para enxergar e não brigar com quem pediu no meio (erro 1020)."""
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # começa outra leitura, sem nada a gravar
