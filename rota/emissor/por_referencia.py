"""A Nota que outro módulo prepara (ADR 0009, #101): uma referência em texto, uma Nota.

Nada aqui é da API pública. Quem chama confere a permissão antes e abre a própria transação. O Emissor não sabe o que a
referência quer dizer: guarda, devolve e avisa cada mudança pelo hook `rota_nota_mudou`. Emitir, cancelar, encerrar e
corrigir continuam só no toque do Emitente, no aparelho dele.
"""

import base64
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.utils import flt, get_datetime, get_system_timezone, now_datetime
from lxml import etree

from rota.emissor import ciot_da_viagem, nfse
from rota.emissor.situacao import AUTORIZADO, SO_CTE, Codigo, Motivo
from rota.nucleo import auditoria

HOOK = "rota_nota_mudou"
# O que muda no MDF-e novo de uma Nota cujo CT-e já saiu (#110).
DO_MDFE_NOVO = (
	"veiculo", "reboques", "motorista", "condutor_nome", "condutor_cpf", "percurso", "ciot", "ciot_documento", "ciot_digitado", "ciot_referencia",
	"vale_pedagio_fornecedor", "vale_pedagio_comprovante", "vale_pedagio_valor", "vale_pedagio_pagador", "vale_pedagio_categoria",
	"ligada", "mdfe_de_quem_leva", "mdfe_liberado",
)  # fmt: skip

# O que a Nota só da Estadia repete da original (#106). O produto e as NF-e não vão no XML: ficam para a tela e para o CFOP.
DO_ORIGINAL = (
	*(f"{ponta}_{c}" for ponta in ("origem", "destino") for c in ("cod_mun", "municipio", "uf")), "toma", "ind_ie_toma", "subcontratacao",
	"pagamento_nome", "pagamento_documento", "produto", "declaracao",
)  # fmt: skip


def criar(referencia, emitente, dados, caminhoneiro=None, empresa=None, plano_liberado=1):
	"""O nome da Nota da `referencia`; a que já existe volta como está. `dados` são os campos da Nota, com
	`pagamento_forma` e `pagamento_prazo` (dias úteis) no lugar das parcelas, e `ciot_referencia` se o app gerou o CIOT
	(`rota.emissor.ciot_da_viagem`): todas as Notas da viagem levam o mesmo. O plano fica liberado: quem chama já
	exigiu o plano em dia ao fechar o que gerou a Nota. Com `plano_liberado` 0, ele se exige na emissão."""
	if nome := frappe.db.get_value("Nota", {"referencia": referencia}):
		return nome
	doc = frappe.new_doc("Nota")
	# Vazio, e não None: no None o Frappe poria o Caminhoneiro ou a Empresa de quem está logado, que pode ser o outro lado.
	dono = {"caminhoneiro": caminhoneiro or "", "empresa": empresa or ""}
	dados = {**dados}
	if ciot := dados.pop("ciot_referencia", None):
		dados.update(ciot_da_viagem.para_a_nota(ciot))
	doc.update({**dados, **dono, "referencia": referencia, "plano_liberado": plano_liberado, "reboques_informados": 1})
	try:
		# Exceção listada em ci/regras.py: quem prepara pode ser o outro lado do frete ou o job.
		doc.insert(ignore_permissions=True)
	except frappe.UniqueValidationError as erro:
		# Outra transação criou primeiro, e esta não enxerga a dela: quem chama repete, como no erro 1020.
		frappe.clear_last_message()
		raise frappe.QueryDeadlockError(erro) from erro
	if doc.emitente != emitente:
		frappe.throw(_("O CNPJ de quem fechou o frete não é mais o desta conta. A Nota não sai por outro."))
	return doc.name


def acrescentar(referencia, entregas, contratantes=(), participantes=(), **campos):
	"""O caminhão carregou em outra cidade (#115): as `entregas` de lá entram na mesma Nota, com o frete e a Estadia de cada uma, e
	ela volta a esperar o Emitir do Emitente. Sai o CT-e delas e o MDF-e novo com todos os CT-e, no lugar do aberto. `campos`
	atualiza o adiantamento. `contratantes` e `participantes` trazem quem contratou as entregas novas, se há mais de um na mesma
	viagem (#117): o que já está na Nota só atualiza. Devolve a Nota, ou None sem ela. Quem chama confere a permissão e está numa transação dela."""
	from rota.emissor import envio
	from rota.emissor.doctype.nota.nota import EDITAVEL

	frappe.db.sql("select name from `tabNota` where referencia = %s for update", referencia)
	doc = _da(referencia)
	if not doc:
		return None
	if doc.situacao not in (*EDITAVEL, "Só CT-e autorizado", "Autorizada", "Encerrada") or not doc.entregas:
		frappe.throw(_("Esta Nota está {0} e não recebe outra coleta agora.").format(doc.situacao.lower()))
	if doc.simplificado and _ctes(doc):  # o CT-e único já saiu e não cresce: a entrega nova ficaria sem documento
		frappe.throw(_("O CT-e Simplificado desta viagem já saiu e não recebe outra coleta."))
	saiu, na_nff = doc.situacao not in EDITAVEL, bool(doc.mdfe_nff_chave)
	# O MDF-e que não é desta Nota levava só os CT-e de antes.
	campos.update(dict.fromkeys(("mdfe_nff_chave", "mdfe_nff_em")))
	doc.mdfes_da_transportadora = []
	for e in entregas:
		doc.append("entregas", e)
	for c in contratantes:
		(next((x for x in doc.contratantes if x.documento == c["documento"]), None) or doc.append("contratantes", {})).update(c)
	for p in participantes:
		if not doc.participante(p["papel"], p["documento"]):
			doc.append("participantes", p)
	doc.situacao = "Rascunho"
	doc.update({
		**campos, "valor_frete": sum(flt(e.valor_frete) for e in doc.entregas), "valor_estadia": sum(flt(e.valor_estadia) for e in doc.entregas),
	})  # fmt: skip
	doc._entregas(None)
	aviso = saiu and Motivo(_("O caminhão carregou em {0}. Informe o que falta desta entrega e emita: ele só segue com os documentos dela. Confira com a seguradora se a averbação cobre também a carga nova.").format(entregas[0]["coleta_municipio"]) + (" " + _("Encerre na NFF o MDF-e que você fez lá: ele não leva esta entrega.") if na_nff else ""), Codigo.NAO_SAIU)
	doc.update({"etapa": len(doc.coletas()), **envio.campos_do_motivo(aviso or None)})
	doc.contar_o_prazo()
	doc.update_child_table("entregas")
	for tabela in ("parcelas", "contratantes", "participantes", "mdfes_da_transportadora"):
		doc.update_child_table(tabela)
	doc.db_set({c: doc.get(c) for c in (
		*campos, "pagamento_adiantamento", "valor_frete", "valor_estadia", "etapa", "situacao", "motivo_situacao", "motivo_codigo", "motivo_cstat", "peso", "valor_carga", "distancia_km", "criterio_frete", "pagamento_a_prazo",
		"destino_cod_mun", "destino_municipio", "destino_uf", "cep_descarga",
	)})  # fmt: skip
	auditoria.registrar("Nota recebe outra coleta", mudanca={"entregas": len(entregas)}, documento=doc)
	return doc.name


def retirar(referencia, tomador):
	"""Um dos contratantes saiu da viagem antes de as entregas dele serem emitidas (#117): elas deixam a Nota, e as dos outros ficam.
	True se saíram. Falso na Nota que já foi, na que é toda dele e se outra linha com CT-e mudaria de lugar: o grupo é a posição."""
	from rota.emissor.doctype.nota.nota import EDITAVEL

	frappe.db.sql("select name from `tabNota` where referencia = %s for update", referencia)
	doc = _da(referencia)
	if not doc or doc.situacao not in EDITAVEL:
		return False
	com_cte = {d.grupo for d in doc.documentos if d.tipo == "CT-e" and d.situacao in ("Autorizado", "Encerrado")}
	saem = [e for e in doc.entregas if e.tomador == tomador and str(e.idx) not in com_cte]
	ficam = [e for e in doc.entregas if e not in saem]
	if not saem or not ficam or any(e.idx > saem[0].idx and str(e.idx) in com_cte for e in ficam):
		return False
	vivos = {e.tomador for e in ficam}
	for tabela, linhas in (
		("entregas", ficam), ("contratantes", [c for c in doc.contratantes if c.documento in vivos]),
		("participantes", [p for p in doc.participantes if p.papel != "Tomador" or p.documento in vivos]),
	):  # fmt: skip
		doc.set(tabela, linhas)
		for i, linha in enumerate(linhas, 1):
			linha.idx = i
	doc.update({
		"valor_frete": sum(flt(e.valor_frete) for e in ficam), "valor_estadia": sum(flt(e.valor_estadia) for e in ficam),
		"pagamento_documento": doc.contratantes[0].documento, "pagamento_nome": doc.contratantes[0].nome,
	})  # fmt: skip
	doc._entregas(None)
	doc.contar_o_prazo()
	if autorizada(doc):  # só faltavam as que saíram: o MDF-e que está aberto já leva o resto
		doc.update({"situacao": "Autorizada", "motivo_situacao": None, "motivo_codigo": None, "motivo_cstat": None})
	doc.etapa = len(doc.coletas())
	for tabela in ("entregas", "contratantes", "participantes", "parcelas", "nfes"):
		doc.update_child_table(tabela)
	doc.db_set({c: doc.get(c) for c in (
		"pagamento_documento", "pagamento_nome", "pagamento_adiantamento", "pagamento_a_prazo", "valor_frete", "valor_estadia", "etapa", "situacao", "motivo_situacao", "motivo_codigo", "motivo_cstat", "peso", "valor_carga",
		"distancia_km", "criterio_frete", "origem_cod_mun", "origem_municipio", "origem_uf", "cep_carga", "destino_cod_mun", "destino_municipio", "destino_uf", "cep_descarga",
	)})  # fmt: skip
	auditoria.registrar("Entregas saem da Nota", mudanca={"entregas": len(saem)}, documento=doc)
	return True


def mudar_o_valor(referencia, valores):
	"""O frete combinado mudou depois de a Nota montada: `valores` diz o de agora em cada entrega ({grupo ou "": valor}). O que
	ainda vai sair, também o MDF-e novo, leva o valor novo. O CT-e ou a NFS-e que já saiu não muda, e volta a diferença de cada
	um ({grupo: valor}), para um complementar. Quem chama está numa transação dela."""
	frappe.db.sql("select name from `tabNota` where referencia = %s for update", referencia)
	doc = _da(referencia)
	if not doc:
		return {}
	if doc.situacao == "Emitindo":
		frappe.throw(_("Os documentos deste frete estão sendo emitidos agora. Tente de novo em um minuto."))
	linhas = {str(e.idx): e for e in doc.entregas} or {"": doc}
	sairam = {d.grupo or "" for d in doc.autorizados("NFS-e")} if nfse.na_cidade(doc) else set(_ctes(doc))
	faltam = {g: flt(valor - flt(linhas[g].valor_frete), 2) for g, valor in valores.items() if g in sairam}
	antes = flt(doc.valor_frete)
	for g, valor in valores.items():
		linhas[g].valor_frete = valor
	if doc.entregas:
		doc.valor_frete = flt(sum(flt(e.valor_frete) for e in doc.entregas), 2)
		doc.update_child_table("entregas")
	if doc.parcelas:  # o vencimento é o que o primeiro MDF-e já levou
		doc.parcelas[-1].valor = flt(flt(doc.parcelas[-1].valor) + doc.valor_frete - antes, 2)
		doc.update_child_table("parcelas")
	for c in doc.contratantes:  # na Carga dividida (#117), cada um paga o das entregas dele
		c.valor = flt(sum(flt(e.valor_frete) + flt(e.valor_pedagio) for e in doc.entregas if e.tomador == c.documento), 2)
	doc.update_child_table("contratantes")
	doc.db_set("valor_frete", doc.valor_frete)
	auditoria.registrar("Valor do frete da Nota mudou", mudanca={"de": antes, "para": doc.valor_frete}, documento=doc)
	return {g: valor for g, valor in faltam.items() if valor}


def complementar(referencia, nova, valor, entregas=None, campo="valor_estadia"):
	"""Prepara, na referência `nova`, a Nota só da Estadia do frete da `referencia` (#106), ou só da diferença do frete que subiu
	(`campo` "valor_frete"): o CT-e complementar de valor ligado ao original ou, dentro da cidade, a NFS-e só dela. O que o
	autorizador confere com o original (emitente, partes, tomador, UFs e tipo de serviço: MOC do CT-e, regras G160 a G176) vem
	copiado, e a original não muda. Na Nota com várias entregas, `entregas` diz a parte de cada CT-e ({grupo: valor}), e sai um complementar para cada um."""
	doc = _da(referencia)
	na_cidade = nfse.na_cidade(doc)
	dono = {"caminhoneiro": doc.caminhoneiro, "empresa": doc.empresa, "plano_liberado": doc.plano_liberado}
	if doc.entregas:
		return criar(nova, doc.emitente, _complementares(doc, valor, entregas, campo), **dono)
	autorizado = next(iter(doc.autorizados("NFS-e" if na_cidade else "CT-e")), None)
	if not autorizado:
		frappe.throw(_("O documento do frete ainda não foi autorizado, ou não vale mais. O complementar sai depois dele."))
	dados = {c: doc.get(c) for c in DO_ORIGINAL}
	for tabela in ("participantes", "nfes"):
		dados[tabela] = [_linha(linha) for linha in doc.get(tabela)]
	dados.update({"so_estadia": 1, campo: valor, "cte_complementado": None if na_cidade else autorizado.chave})
	return criar(nova, doc.emitente, dados, **dono)


def _complementares(doc, valor, entregas, campo):
	"""Os dados da Nota complementar com um CT-e complementar para cada um dos grupos em `entregas`."""
	chaves = {d.grupo: d.chave for d in doc.autorizados("CT-e")}
	if not entregas or set(entregas) - set(chaves):
		frappe.throw(_("O documento do frete ainda não foi autorizado, ou não vale mais. O complementar sai depois dele."))
	linhas = [
		{**_linha(e), "valor_frete": 0, "valor_pedagio": 0, "ajuste_motivo": None, "valor_estadia": 0, campo: entregas[str(e.idx)], "cte_complementado": chaves[str(e.idx)]}
		for e in doc.entregas if str(e.idx) in entregas
	]  # fmt: skip
	pessoas = {("Remetente", e["remetente"]) for e in linhas} | {("Destinatário", e["destinatario"]) for e in linhas}
	pessoas |= {("Tomador", e["tomador"]) for e in linhas}
	paga = next((c for c in doc.contratantes if c.documento == linhas[0]["tomador"]), None)  # a Estadia é de um contratante só (#117)
	return {
		**{c: doc.get(c) for c in DO_ORIGINAL}, "entregas": linhas, "so_estadia": 1, campo: valor, "etapa": len({e["coleta_cod_mun"] for e in linhas}),
		"participantes": [_linha(p) for p in doc.participantes if (p.papel == "Tomador" and not paga) or (p.papel, p.documento) in pessoas],
		**({"pagamento_nome": paga.nome, "pagamento_documento": paga.documento, "ind_ie_toma": paga.ind_ie_toma} if paga else {}),
	}  # fmt: skip


def _linha(linha):
	return {f.fieldname: linha.get(f.fieldname) for f in linha.meta.fields if f.fieldtype not in no_value_fields}


def ler(referencia):
	"""O mesmo que o aviso do hook leva, lido agora; None se não há Nota."""
	doc = _da(referencia)
	return doc and _resumo(doc)


def total(referencia, tomador=None):
	"""{"total", "emitida_em"}: o que a Nota cobra, com IBS e CBS por cima do valor, somado dos CT-e ou da NFS-e
	autorizados; None enquanto falta algum. Vale também depois do MDF-e encerrado. Com `tomador`, só o que ele paga (#117)."""
	doc = _da(referencia)
	if not doc:
		return None
	na_cidade = nfse.na_cidade(doc)
	grupos = {grupo or None for grupo, gs in doc.ctes() if not (tomador and doc.contratantes) or gs[0].tomador.documento == tomador}
	docs = [d for d in doc.autorizados("NFS-e" if na_cidade else "CT-e") if na_cidade or (d.grupo or None) in grupos]
	if not docs or (not na_cidade and grupos - {d.grupo or None for d in docs}):
		return None
	soma = 0
	# Na NFS-e o imposto só existe no XML que a Sefin devolve, e o IBS é a soma da UF com o município (XSD 1.02, vIBSTot).
	# De 2027 em diante IBS e CBS somam ao total da NFS-e (XSD 1.02, vTotNF; gov.br/nfse, Perguntas Frequentes, 15.5). Aqui entra
	# o serviço antes das retenções, como no CT-e, e não o vLiq.
	campos = ("vServ", "vIBSTot", "vCBS") if na_cidade else ("vTPrest", "vIBS", "vCBS")
	for d in docs:
		raiz = etree.fromstring(((na_cidade and d.protocolo_xml) or d.xml).encode())
		soma += sum(flt(raiz.findtext(f".//{{*}}{campo}")) for campo in campos)
	return {"total": flt(soma, 2), "emitida_em": min(d.emissao for d in docs)}


def informar(referencia, **campos):
	"""O que o outro lado da subcontratação já tem entra nesta Nota (#114): a chave do CT-e e as dos MDF-e da transportadora, o
	seguro da carga, a vez do MDF-e e, se quem leva mudou, o caminhão, quem dirige e o CIOT. True se algo mudou. Só a chave
	passa de um lado ao outro, nunca o arquivo. Quem chama está numa transação dela e confere antes que o CT-e desta Nota
	ainda não depende do que muda. `ctes` é a chave do CT-e da transportadora em cada entrega ({grupo: chave}, #115), e
	`mdfes`, as chaves de todos os MDF-e dela que valem agora, um por UF de descarga."""
	from rota.emissor.doctype.nota.nota import EDITAVEL

	frappe.db.sql("select name from `tabNota` where referencia = %s for update", referencia)
	doc = _da(referencia)
	if not doc:
		return False
	if ciot := campos.pop("ciot_referencia", None):
		campos.update(ciot_da_viagem.para_a_nota(ciot))
	reboques, mdfes = campos.pop("reboques", None), campos.pop("mdfes", None)
	ctes = campos.pop("ctes", None) or {}
	novas = [e for e in doc.entregas if ctes.get(str(e.idx)) and ctes[str(e.idx)] != e.cte_transportadora]
	for e in novas:
		e.db_set("cte_transportadora", ctes[str(e.idx)], update_modified=False)
	if novas:
		campos["cte_transportadora"] = doc.entregas[0].cte_transportadora
	mudou = {c: v for c, v in campos.items() if (doc.get(c) or None) != (v or None)}
	if outros_mdfes := mdfes is not None and mdfes != [m.chave for m in doc.mdfes_da_transportadora]:
		doc.load_doc_before_save()  # a tabela grava antes do db_set, e o on_change precisa ver que ela mudou
		guardados = {m.chave: m for m in doc.mdfes_da_transportadora}
		doc.set("mdfes_da_transportadora", [guardados.get(c) or {"chave": c} for c in mdfes])
		doc.update_child_table("mdfes_da_transportadora")
	if reboques is not None and [r["reboque"] for r in reboques] != [r.reboque for r in doc.reboques]:
		doc.set("reboques", reboques)
		doc.update_child_table("reboques")
	elif not mudou and not novas and not outros_mdfes:
		return False
	doc.update(mudou)
	if doc.situacao in EDITAVEL and doc.situacao != "Rejeitada":
		mudou["situacao"] = "Rascunho" if doc.pendencias() else "Pronta para emitir"
	doc.db_set(mudou)
	return True


def refazer_mdfe(referencia, entregues=(), descargas=None, **campos):
	"""MDF-e novo na mesma Nota, com o anterior já encerrado (mudança 13 da spec #91; Ajuste SINIEF 21/10, cl. 3ª, § 1º: na
	troca do veículo sai outro). Leva os CT-e que não estão em `entregues` (os grupos deles), para as `descargas` novas, se
	houver ({grupo ou "": {"cod_mun", "municipio", "uf", "cep"}}), com o que veio em `campos`. Os CT-e não mudam, e a UF de
	início continua a deles. Nada sai sozinho: a Nota volta a esperar o Emitir. Devolve a Nota, ou None sem ela. Quem chama
	confere a permissão e está numa transação dela."""
	from rota.emissor import envio

	if fora := set(campos) - set(DO_MDFE_NOVO):
		raise TypeError(f"refazer_mdfe não muda {fora}")
	frappe.db.sql("select name from `tabNota` where referencia = %s for update", referencia)
	doc = _da(referencia)
	if not doc:
		return None
	# "Autorizada" sem MDF-e aberto: era o de quem levava, na Nota da transportadora que repassou (#114).
	if doc.situacao not in ("Encerrada", "Só CT-e autorizado", "Autorizada") or mdfe_aberto(doc) or not doc.autorizados("CT-e"):
		frappe.throw(_("Encerre antes o MDF-e desta Nota, no município onde o caminhão parou. O novo só sai depois dele."))
	if ciot := campos.pop("ciot_referencia", None):
		campos.update(ciot_da_viagem.para_a_nota(ciot))
	elif "ciot" in campos:  # o número novo é de outra operação, e não desta que a Nota levava
		campos = {"ciot_da_viagem": None, "ciot_gerado": 0, "antt_aviso": None, **campos}
	tabelas = [t for t in ("reboques", "parcelas") if t in campos]
	doc.update({
		**campos, "mdfe_nff_chave": None, "mdfe_nff_em": None,  # o feito na NFF é do caminhão antigo
		"mdfes_da_transportadora": [],
		"mdfe_refeito": frappe.as_json({
			"no_lugar_de": [d.name for d in doc.documentos if d.tipo == "MDF-e" and d.situacao == "Encerrado"],
			"entregues": list(entregues), "descargas": descargas or {},
		}),
		"situacao": SO_CTE,
		**envio.campos_do_motivo(Motivo(_("O caminhão ou o destino mudou. Emita o MDF-e novo: a carga só segue com ele."), Codigo.NAO_SAIU)),
	})  # fmt: skip
	doc.vale_pedagio_valor = flt(doc.vale_pedagio_valor)  # sem Vale-Pedágio vem None, e a coluna não aceita
	if not doc.ufs_de_descarga():
		frappe.throw(_("Todas as entregas desta Nota já foram feitas: não há CT-e para outro MDF-e."))
	if not campos.get("percurso"):  # o que veio escrito fica: se estiver errado, o Emitir recusa
		doc.percurso_do_refeito()
	doc.conferir_quem_leva()
	doc.update({c: campos[c] for c in ("condutor_nome", "condutor_cpf") if c in campos})
	for tabela in (*tabelas, "mdfes_da_transportadora"):
		doc.update_child_table(tabela)
	for d in doc.documentos:  # o número reservado segue, com os dados novos, também na NFF
		if d.tipo == "MDF-e" and d.situacao == "Rejeitado":
			d.db_set("situacao", "Reservado", update_modified=False)
	doc.db_set({c: doc.get(c) for c in (
		*(c for c in campos if c not in tabelas), "condutor_nome", "condutor_cpf", "percurso", "mdfe_refeito", "mdfe_nff_chave", "mdfe_nff_em",
		"situacao", "motivo_situacao", "motivo_codigo", "motivo_cstat",
	)})  # fmt: skip
	auditoria.registrar("Nota espera MDF-e novo", mudanca={"entregues": list(entregues), "veiculo": doc.veiculo}, documento=doc)
	return doc.name


def informar_tentativa(referencia, quando, foto=None, grupos=None):
	"""A entrega não deu certo (#111): a hora e o código da `foto` (bytes) esperam o Emitente registrar o insucesso. Sem a foto,
	ele a manda. `grupos` são os CT-e daquela entrega, se a Nota tem várias (#115). Quem chama confere a permissão."""
	from rota.emissor import eventos
	from rota.emissor.emissao import BRASILIA

	em_brasilia = lambda q: get_datetime(q).replace(tzinfo=ZoneInfo(get_system_timezone())).astimezone(BRASILIA).replace(tzinfo=None)  # noqa: E731
	doc = _da(referencia)
	for cte in [d for d in doc.autorizados("CT-e") if not grupos or not d.grupo or d.grupo in grupos] if doc else ():
		hash_ = {"tentativa_hash": eventos.hash_da_tentativa(cte.chave, base64.b64encode(foto).decode()), "tentativa_hash_em": em_brasilia(now_datetime())} if foto else {}
		cte.db_set({"tentativa_em": em_brasilia(quando), **hash_}, update_modified=False)


def iniciar_viagem(referencia):
	"""True se tudo está autorizado; daí em diante a Nota não se cancela. Quem chama está numa transação dela."""
	frappe.db.sql("select name from `tabNota` where referencia = %s for update", referencia)
	doc = _da(referencia)
	if not doc or doc.situacao == "Emitindo" or not autorizada(doc):  # Emitindo: pode ser um cancelamento a caminho
		return False
	doc.db_set("viagem_iniciada", 1)
	return True


def soltar(referencia):
	"""Quem preparou a Nota desistiu dela (#108). A que ainda não saiu vira Cancelada aqui e não se emite mais. Da que saiu,
	diz o que falta ao Emitente, sem fazer por ele: {"acao": "Esperar", "Cancelar", "Cancelar a NFS-e", "Encerrar" ou None,
	"ate": o prazo da lei para cancelar, "ficam": os documentos que continuam valendo, "parou_em": o município em que o
	MDF-e foi encerrado fora do destino}. Quem chama está numa transação dela."""
	from rota.emissor import acoes, envio
	from rota.emissor.doctype.nota.nota import EDITAVEL

	frappe.db.sql("select name from `tabNota` where referencia = %s for update", referencia)
	doc = _da(referencia)
	falta = {"acao": None, "ate": None, "ficam": [], "parou_em": None}
	if not doc:
		return falta
	if doc.situacao == "Emitindo":
		return {**falta, "acao": "Esperar"}
	ficam = doc.autorizados()
	if doc.situacao in EDITAVEL and not ficam:
		aviso = Motivo(_("O frete desta Nota foi cancelado antes de ela ser emitida."), Codigo.NAO_SAIU)
		doc.db_set({"situacao": "Cancelada", **envio.campos_do_motivo(aviso)})
		return falta
	falta.update(ficam=[f"{d.tipo} {d.chave}" for d in ficam], parou_em=_onde_encerrou(doc))
	# Encerrado o MDF-e, ou com ele feito na NFF, o CT-e fica: a Nota não volta atrás pela metade.
	prazos = [] if doc.viagem_iniciada or doc.mdfe_nff_chave or any(d.situacao == "Encerrado" for d in doc.documentos) else [
		get_datetime(d.autorizado_em) + prazo for tipo, prazo in (("MDF-e", acoes.PRAZO_CANCELAR_MDFE), ("CT-e", acoes.PRAZO_CANCELAR_CTE))
		for d in doc.autorizados(tipo)
	]  # fmt: skip
	com_carta = any(e.tipo_evento == acoes.CARTA_DE_CORRECAO for e in doc.eventos)
	if prazos and not com_carta and now_datetime() <= min(prazos):
		return {**falta, "acao": "Cancelar", "ate": min(prazos)}
	if mdfe_aberto(doc):
		return {**falta, "acao": "Encerrar"}
	return {**falta, "acao": "Cancelar a NFS-e"} if doc.autorizados("NFS-e") and not doc.viagem_iniciada else falta


def _onde_encerrou(doc):
	"""O código do município do encerramento, se não é o de destino: é onde o Emitente disse que o caminhão parou."""
	destinos = {str(doc.destino_cod_mun), *(str(gs[-1].destino["cod_mun"]) for _uf, gs in doc.ufs_de_descarga())}
	onde = _ultimo_encerramento(doc)
	return onde if onde not in destinos else None


def _ultimo_encerramento(doc):
	encerramentos = [e.xml for e in doc.eventos if e.tipo_evento == "110112" and e.xml]
	return etree.fromstring(encerramentos[-1].encode()).findtext(".//{*}cMun") if encerramentos else None


def avisar(doc):
	"""Chama o hook `rota_nota_mudou`. O erro de quem ouve não atrapalha a emissão."""
	if not doc.referencia:
		return
	aviso = _resumo(doc)
	for metodo in frappe.get_hooks(HOOK):
		try:
			frappe.call(metodo, aviso=aviso)  # nosemgrep: frappe-codeinjection-eval  # o método vem do hooks.py, não de quem usa
		except Exception:
			frappe.log_error(f"Aviso da Nota não entregue: {metodo}")


def documento_mudou(nota):
	if frappe.db.get_value("Nota", nota, "referencia"):
		avisar(frappe.get_doc("Nota", nota))


def quem_emite(doc):
	"""Os usuários que podem emitir esta Nota."""
	if doc.empresa:
		pessoas = frappe.db.get_values("Membro da Empresa", {"empresa": doc.empresa, "situacao": "Ativo", "pode_emitir": 1}, "pessoa", pluck=True)
	else:
		pessoas = [frappe.db.get_value("Caminhoneiro", doc.caminhoneiro, "pessoa")]
	return [u for u in (frappe.db.get_value("Pessoa", p, "usuario") for p in pessoas if p) if u]


def autorizada(doc):
	"""CT-e de todas as entregas e o MDF-e que vale em cada UF, por qualquer caminho; dentro da cidade, a NFS-e."""
	if nfse.na_cidade(doc):
		return bool(doc.autorizados("NFS-e"))
	saiu = {(d.tipo, d.grupo or None) for d in doc.autorizados()}
	grupos = doc.grupos()
	if any(("CT-e", grupo or None) not in saiu for grupo, _gs in doc.ctes()):
		return False
	if doc.so_estadia or (doc.repassada() and doc.mdfe_de_quem_leva):
		return True
	if doc.mdfe_da_transportadora():
		ufs = {g.destino["uf"] for g in doc.a_descarregar()}  # ela faz um por UF de descarga (Ajuste SINIEF 21/10, cl. 3ª, § 2º)
		return sum(bool(m.chave) for m in doc.mdfes_da_transportadora) >= len(ufs)
	return bool(doc.mdfe_nff_chave) or all(("MDF-e", g or None) in saiu for g in doc.mdfes_ate(max(g.etapa for g in grupos)))


def _mdfes(doc):
	"""As chaves dos MDF-e da Nota que valem agora, também os já encerrados: o último de cada UF de descarga, fora o que outro
	substituiu depois de trocar o caminhão (#110)."""
	trocados = doc.refeito()["no_lugar_de"]
	return list({
		(d.grupo or "").split("/")[0]: d.chave for d in doc.documentos
		if d.tipo == "MDF-e" and d.situacao in (AUTORIZADO, "Encerrado") and d.name not in trocados
	}.values())  # fmt: skip


def mdfe_aberto(doc):
	"""Há MDF-e desta Nota para o Emitente encerrar, também o feito na NFF (#65)."""
	return bool(doc.autorizados("MDF-e") or (doc.mdfe_nff_chave and doc.situacao != "Encerrada"))


def dacte(referencia):
	"""Um código dos CT-e que valem agora, com o MDF-e também de pé; None sem eles. Não é a chave: quem recebe não a vê."""
	return "-".join(d.name for d in _ctes_com_mdfe(_da(referencia))) or None


def paginas_do_dacte(referencia):
	"""As páginas dos mesmos DACTE, em PNG."""
	from rota.emissor import dacte

	doc = _da(referencia)
	return [pagina for d in _ctes_com_mdfe(doc) for pagina in dacte.paginas(doc, d)]


def _ctes_com_mdfe(doc):
	return doc.autorizados("CT-e") if doc and not nfse.na_cidade(doc) and autorizada(doc) else []


def _da(referencia):
	nome = referencia and frappe.db.get_value("Nota", {"referencia": referencia})
	return frappe.get_doc("Nota", nome) if nome else None


def _ctes(doc):
	"""{entrega: chave do CT-e que a leva}: o mesmo em todas no Simplificado, e "" na Nota de uma entrega só."""
	chaves = {d.grupo or None: d.chave for d in doc.documentos if d.tipo == "CT-e" and d.situacao in (AUTORIZADO, "Encerrado")}
	return {g.grupo or "": chaves[grupo or None] for grupo, gs in doc.ctes() if (grupo or None) in chaves for g in gs}


def _resumo(doc):
	from rota.emissor import acoes
	from rota.emissor.doctype.nota.nota import chaves

	return {
		"referencia": doc.referencia, "nota": doc.name, "situacao": doc.situacao, "motivo": doc.motivo_situacao,
		"documentos": [{"tipo": d.tipo, "grupo": d.grupo, "chave": d.chave, "situacao": d.situacao} for d in doc.documentos],
		"na_cidade": nfse.na_cidade(doc), "autorizada": autorizada(doc), "mdfe_aberto": mdfe_aberto(doc),
		"encerrado_em": _ultimo_encerramento(doc),  # o código do município do último encerramento
		"ctes": _ctes(doc), "mdfes": _mdfes(doc), "simplificado": bool(doc.simplificado),
		"falta_o_insucesso": any(d.tentativa_em and not acoes.insucesso_registrado(doc, d.chave) for d in doc.autorizados("CT-e")),
		"entregas": len(doc.entregas), "nfes": [n.chave for n in doc.nfes],
		"tomador_da_entrega": {str(e.idx): e.tomador for e in doc.entregas if e.tomador},  # com mais de um contratante (#117)
		"nfes_da_entrega": {str(e.idx): chaves(e.nfes) for e in doc.entregas}, "ligada": bool(doc.ligada), "veiculo": doc.veiculo,
		"seguro": {c: doc.get(c) for c in ("seguradora", "seguradora_cnpj", "apolice", "averbacao")},
		# Quantas vezes o autorizador já recusou: diz a quem ouve se a recusa é nova (#121).
		"rejeicoes": frappe.db.count("Evento de Auditoria", {"referencia_tipo": "Nota", "referencia_nome": doc.name, "acao": "Documento rejeitado"}),
	}  # fmt: skip
