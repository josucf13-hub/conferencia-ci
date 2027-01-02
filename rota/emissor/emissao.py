"""A Nota é a única porta para emitir (#55): o app salva a Nota, pede Emitir e o worker faz o resto.

Ordem no worker, para cada documento (primeiro o CT-e, depois o MDF-e que leva a chave dele):
1. reserva o número com trava na linha do Emitente (série do cadastro ou 1, depois do último usado);
2. monta o XML, assina com o A1 do emitente, valida nos XSD oficiais e grava como Enviado (commit);
3. envia. Sem resposta, consulta pela chave antes de reenviar: autorizado na consulta não é reenviado;
4. autorizado consome o número (último número do Emitente); rejeitado guarda o número para a correção.
"""

import json
import re
from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime
from lxml import etree

from rota.emissor import acoes, antt, autorizadores, caminho, ciot, correcao, dacte, danfse, dfe, envio, fila, liberacao, modelos_de_email, nff, nfse, ocr, por_referencia, quem_pode, rejeicoes, simplificado, tributos
from rota.emissor.autorizadores import SemResposta
from rota.emissor.doctype.aliquota_de_icms import aliquota_de_icms
from rota.emissor.doctype.descontos_do_autonomo import descontos_do_autonomo
from rota.emissor.doctype.icms_do_autonomo import icms_do_autonomo
from rota.emissor.doctype.nota.nota import CIOT_DEPOIS, CONTA_DO_TAC, EDITAVEL, EMITIVEL, LIGADOS, TRAVADOS
from rota.emissor.situacao import AUTORIZADA, AUTORIZADO, SAIU, SO_CTE, Codigo, Motivo
from rota.emissor.validacao_xml import XMLInvalido
from rota.nucleo import adaptadores, alertas, auditoria, cadastro, certificado, correio, empresa, formatos, municipios, papel_ativo, whatsapp
from rota.nucleo.doctype.apolice import apolice
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import responsavel_tecnico

BRASILIA = dfe.BRASILIA
TIPOS = {"CT-e": dfe.CTE, "MDF-e": dfe.MDFE, "NFS-e": nfse.DPS}
MONTAR = {"CT-e": (dfe.montar_cte, dfe.validar), "MDF-e": (dfe.montar_mdfe, dfe.validar), "NFS-e": (nfse.montar_dps, nfse.validar)}
NAO_RESPONDEU = (
	"O autorizador {0} não respondeu. A Nota fica pendente e o app tenta de novo sozinho, consultando antes de "
	"reenviar o mesmo documento; avisamos aqui quando responder."
)
ARTIGO = {"CT-e": "do CT-e", "MDF-e": "do MDF-e", "NFS-e": "da NFS-e"}
CIDADE_SEM_RESPOSTA = "O Emissor Nacional não respondeu à consulta da cidade. Toque em Emitir de novo em alguns minutos."
TABELAS = ("nfes", "participantes", "reboques", "entregas", "parcelas")
AVERBACAO_EM_DUVIDA = (
	"São {ctes} CT-e, e a quantidade de números de averbação é {numeros}. Digite o que falta ou diga que a seguradora averbou "
	"todos, e emita o MDF-e. Você ainda não pode sair com a carga."
)
ESPERANDO_AVERBACAO = (
	"CT-e autorizado, esperando a averbação. Baixe o XML do CT-e e mande para a seguradora averbar; com o número, "
	"emita o MDF-e nesta Nota. Sem o MDF-e você ainda não pode sair com a carga."
)
OUTRO_REBOQUE = (
	"O seu conjunto hoje é {0}, e o CIOT {1} é do conjunto {2}. Outro reboque ou outros eixos exigem nova operação "
	"de transporte na ANTT (Portaria SUROC 6/2026, art. 6º, § 2º): a Empresa gera outro CIOT e manda de novo."
)
OUTRO_CAMINHAO = (
	"O seu caminhão é o {0}, e o CIOT {1} é do caminhão {2}. Outro caminhão exige nova operação de transporte na "
	"ANTT (Portaria SUROC 6/2026, art. 6º, § 2º): a Empresa gera outro CIOT para o {0} e manda de novo."
)
PROXIMA_COLETA = (
	"Falta a coleta em {0}. Lá, com a carga no caminhão, toque em Coletei: sai o CT-e dela, o MDF-e aberto encerra e "
	"sai outro com todos os CT-e e o mesmo CIOT."
)  # Ajuste SINIEF 21/10, cl. 3ª, caput e § 1º, e cl. 14ª, IV (#57)
PROXIMA_COLETA_SIMPLIFICADO = (
	"Falta a coleta em {0}. Lá, com a carga no caminhão, toque em Coletei: o MDF-e aberto encerra e sai outro com a carga toda. "
	"O CT-e é o mesmo."
)
MDFE_PRESO = "O MDF-e ainda não pode sair. Falta {0}."
NAO_ENCERROU = "O MDF-e aberto da descarga em {0} não encerrou, e o novo só sai depois dele:"
DA_TRANSPORTADORA = (
	"CT-e autorizado. O MDF-e desta viagem é o da transportadora, e o app não emite outro. Guarde o dela nesta "
	"Nota: o PDF completo é o melhor na fiscalização."
)  # spec #51, MDF-e na subcontratação (#86)
MDFE_CHEGA_SOZINHO = "CT-e autorizado. O MDF-e desta viagem é o da transportadora, e o app não emite outro. Ele chega sozinho aqui quando ela emitir."
AVERBACAO_DE_QUEM_LEVA = (
	"CT-e autorizado, esperando a averbação. Baixe o XML do CT-e e mande para a seguradora averbar. Com o número, toque em "
	"Emitir: ele vai para o MDF-e de quem leva a carga."
)
ESPERANDO_QUEM_LEVA = "CT-e autorizado. Falta o CT-e de quem leva a carga. Quando ele sair, avisamos você para emitir o MDF-e."  # (#114)
PROXIMA_COLETA_SO_CTE = "Falta a coleta em {0}. Lá, com a carga no caminhão, toque em Coletei: sai o CT-e dela. O MDF-e é o da transportadora."
PRAZO = ("pagamento_a_prazo", "pagamento_adiantamento", "parcelas")  # o frete a prazo (#55)
# O que mais a declaração do CIOT leva (ciot.declaracao): com ele declarado, não muda na Nota (#89 c).
NA_DECLARACAO = (
	"valor_frete", "peso", "ncm", "tipo_carga", "distancia_km", "cep_carga", "cep_descarga",
	"pagamento_nome", "pagamento_documento", "pagamento_pix", "pagamento_banco", "pagamento_agencia",
	*(f"{lado}_{c}" for lado in ("origem", "destino") for c in ("cod_mun", "municipio", "uf")),
)  # fmt: skip
# Com mais de uma entrega, estes vêm delas; o que mudar nelas muda a declaração, e sai outro CIOT (ciot.obter).
DAS_ENTREGAS = tuple(c for c in NA_DECLARACAO if c not in ("valor_frete", "ncm", "tipo_carga") and not c.startswith("pagamento_"))
SO_DO_SISTEMA = ("name", "caminhoneiro", "empresa", "contratada", "emitente", "situacao", "motivo_situacao", "documentos", "eventos")
SO_DO_SISTEMA += ("criterio_frete",)  # o app divide o frete entre as entregas (#57)
SO_DO_SISTEMA += ("motivo_codigo", "motivo_cstat", "ambiente")
SO_DO_SISTEMA += ("valor_estadia",)  # vem de quem criou a Nota (#105)
SO_DO_SISTEMA += ("contratantes",)  # quem contratou junto a mesma viagem (por_referencia, #117)
SO_DO_SISTEMA += ("reenvios", "reenviar_em")  # o reenvio com o autorizador fora (#59)
SO_DO_SISTEMA += ("so_estadia", "cte_complementado", "cte_substituido", "valor_substituido", "correcao_motivo")  # rota.emissor.correcao
SO_DO_SISTEMA += ("situacao_antes", "evento_pedido")  # o evento que espera a resposta (#60)
SO_DO_SISTEMA += ("etapa",)  # a coleta que já saiu (#57)
SO_DO_SISTEMA += ("mdfes_da_transportadora",)  # entram por rota.emissor.subcontratacao
SO_DO_SISTEMA += ("mdfe_nff_chave", "mdfe_nff_em", "cte_nff_chaves")  # entram por rota.emissor.nff (#65)
SO_DO_SISTEMA += (
	"referencia", "plano_liberado", "reboques_informados", "pagamento_forma", "pagamento_prazo", "viagem_iniciada",
)  # vêm de quem criou a Nota (por_referencia, #101)
SO_DO_SISTEMA += ("mdfe_refeito",)  # entra por por_referencia.refazer_mdfe (#110)
DA_COLETA_NOVA = ("participantes", "percurso", "declaracao")  # o que a entrega acrescentada pede; as que saíram não mudam (#115)
SO_DO_SISTEMA += ("ligada", "mdfe_de_quem_leva", "mdfe_liberado")  # as duas Notas da subcontratação (por_referencia, #114)
SO_DO_SISTEMA += ("averbacao_ctes",)  # a resposta à pergunta da averbação: entra por `emitir` e `completar_averbacao`
SO_DO_SISTEMA += tuple(f"ciot_{c}" for c in (
	"gerado", "situacao", "pendente", "motivo", "verificador", "protocolo", "declarado_em", "justificativa", "da_viagem",
))  # o CIOT gerado pelo app (#89)

# O que `copiar` leva. Por lista, para campo novo não ir junto sem ninguém decidir: fica de fora tudo o que é daquela
# viagem (NF-e, CT-e da transportadora, CIOT, averbação, vale-pedágio, datas e parcelas) e tudo o que o autorizador deu.
COPIAR = (
	"tac_documento", "tac_email", "tac_celular", "percurso", "toma", "ind_ie_toma", "subcontratacao", "trecho", "declaracao",
	*(f"{lado}_{c}" for lado in ("origem", "destino") for c in ("cod_mun", "municipio", "uf")), "cep_carga", "cep_descarga",
	"produto", "ncm", "tipo_carga", "valor_carga", "peso", "valor_frete", "distancia_km",
	"pagamento_nome", "pagamento_documento", "pagamento_pix", "pagamento_banco", "pagamento_agencia",
	"veiculo", "motorista", "condutor_nome", "condutor_cpf",
	"seguro_responsavel", "seguro_documento", "seguradora", "seguradora_cnpj", "apolice",
)  # fmt: skip
COPIAR_TABELAS = {
	"participantes": (
		"papel", "documento", "nome", "ie", "logradouro", "numero", "complemento", "bairro", "cod_mun", "municipio", "uf", "cep",
	),
	"entregas": (
		"remetente", "remetente_ie", "destinatario", "destinatario_ie",
		"coleta_cod_mun", "coleta_municipio", "coleta_uf", "cep_coleta", "descarga_cod_mun",
		"descarga_municipio", "descarga_uf", "cep_descarga", "peso", "valor_carga", "distancia_km", "valor_frete", "ajuste_motivo",
	),
	"reboques": ("reboque",),
}  # fmt: skip


# --- o que o app chama ---


@frappe.whitelist(methods=["POST"])
def salvar(nota: str | None = None, id_local: str | None = None, **campos):
	"""Cria ou atualiza a Nota de quem está logado. Tabelas (nfes, participantes) vêm como listas.

	Rascunho feito sem sinal (#68): `id_local` é o id gerado no aparelho. Subir de novo o mesmo id não duplica: atualiza
	a Nota enquanto ela é editável e, depois que saiu para o autorizador, devolve como está. A resposta traz os
	`tributos` previstos; emitir só pelo toque em `emitir`.

	Quem está na equipe de uma Empresa cria a Nota da Empresa (`empresa`, se está em mais de uma), com
	`veiculo` e `motorista` da frota dela (#87).
	"""
	campos.pop("cmd", None)
	escolhida = campos.pop("empresa", None)
	foto = campos.pop("foto", None)  # a foto da DANFE que sugeriu os campos (#69)
	if id_local and not nota:
		# Só as do próprio usuário: o id de outro aparelho não entrega a Nota dele (a unicidade barra o resto).
		nota = frappe.db.get_value("Nota", {"id_local": id_local, "owner": frappe.session.user})
		if nota and frappe.db.get_value("Nota", nota, "situacao") not in EDITAVEL:
			return {**ler(nota), "tributos": None}
	doc = frappe.get_doc("Nota", nota) if nota else frappe.new_doc("Nota")
	if doc.situacao == SO_CTE:  # o CT-e não muda mais: só o que vai apenas no MDF-e (#85)
		campos = {c: v for c, v in campos.items() if c in doc.so_do_mdfe()}
	elif doc.situacao == AUTORIZADA and nfse.na_cidade(doc):  # a NFS-e saiu sem o CIOT: o número vem depois (#66)
		campos = {c: v for c, v in campos.items() if c in CIOT_DEPOIS}
	elif any(d.situacao in SAIU for d in doc.documentos):
		# Rejeitada com CT-e ou MDF-e já autorizado (#57 c): o que foi neles não muda; só a entrega que não saiu.
		sairam = doc._entregas_que_sairam()
		if sairam and campos.get("toma") not in (None, doc.toma):  # um só para a Nota: calar aqui levaria à mesma recusa
			frappe.throw(_("Quem paga o frete já foi no CT-e da entrega que saiu e vale para a Nota toda. Para mudar, cancele esta Nota e faça outra."))
		livres = () if any(g.grupo in sairam and not g.nfes for g in doc.grupos()) else ("declaracao",)  # a que já foi num CT-e, não
		livres += ("valor_frete",) if doc.entregas else ()  # vai para as que faltam: a que saiu fica com o dela
		livres += DA_COLETA_NOVA if doc.referencia else ()
		livres += CONTA_DO_TAC if doc.contratantes else ()  # outro contratante, outra forma (#117)
		campos = {c: v for c, v in campos.items() if c in ("entregas", *livres, *doc.so_do_mdfe())}
	criada = doc.is_new()
	if criada:
		doc.id_local = id_local
		doc.empresa = empresa.minha_empresa(escolhida)
		if not doc.empresa:
			doc.caminhoneiro = _meu_caminhoneiro()
	# O que a ANTT recebeu (#89); a forma e o prazo do pagamento não se retificam (DCS PEF v1.2, Retificação, p. 33 a 35).
	fixos = ("ciot", "ciot_documento", "ciot_placa", "viagem_inicio", "viagem_fim", *PRAZO, *NA_DECLARACAO) if doc.ciot_gerado else ()
	if doc.entregas:
		fixos = tuple(c for c in fixos if c not in DAS_ENTREGAS)
	if doc.ciot_da_viagem:  # o peso da balança só se sabe depois do CIOT: vai no MDF-e e no encerramento (#113)
		fixos = tuple(c for c in fixos if c != "peso")
	_recusar_o_declarado(doc, {c: v for c, v in campos.items() if c in fixos})
	if doc.ligada:  # chegam sozinhos (#114): a tela aberta antes disso mandaria o valor antigo
		fixos += LIGADOS
	doc.flags.reboques_informados = "reboques" in campos
	pagadores = [p for p in doc.participantes if p.papel == "Tomador"] if doc.contratantes else []
	for tabela in TABELAS:
		if tabela in campos:
			linhas = campos.pop(tabela)
			if tabela not in fixos:
				doc.set(tabela, json.loads(linhas) if isinstance(linhas, str) else linhas)
	if pagadores:  # a tela só manda quem envia e quem recebe: os que contrataram ficam como vieram (#117)
		doc.set("participantes", [p for p in doc.participantes if p.papel != "Tomador"] + pagadores)
	doc.update({c: v for c, v in campos.items() if c not in SO_DO_SISTEMA + fixos})
	doc.save()  # com as permissões do usuário: só a própria Nota (User Permission estrita no Caminhoneiro)
	if criada:
		emitente = doc.emitente or frappe.db.get_value("Empresa", doc.empresa, "emitente")  # só se conhece depois do validate; o erro desfaz
		quem_pode.exigir_para_criar(emitente)
		if doc.da_frota():  # antes de pedir o CIOT, a ANTT diz se ele é da Empresa ou de quem a contratou
			antt.perguntar_depois(doc.empresa, timedelta(days=1))
	if foto:
		ocr.apagar(foto)  # confirmou a Nota: a foto sai do bucket (spec #51, história 106)
	return {**ler(doc.name), "tributos": _tributos_previstos(doc.name)} if id_local else ler(doc.name)


@frappe.whitelist(methods=["POST"])
def copiar(nota: str):
	"""Criar outra igual: um rascunho com os dados que se repetem (`COPIAR`). Devolve o nome dele. Nasce por `salvar`,
	com as regras de sempre (dono, plano, suspensão). Da Nota preparada, só a Empresa faz outra, sem o que é do TAC."""
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("read")
	if doc.tac_documento and doc.eh_o_tac():
		frappe.throw(_("Quem cria a Nota preparada é a Empresa. Peça outra a ela."), frappe.PermissionError)
	fora = doc.do_tac() if doc.tac_documento else ()
	campos = {c: doc.get(c) for c in COPIAR if c not in fora}
	for tabela, colunas in COPIAR_TABELAS.items():
		if tabela not in fora:
			campos[tabela] = [{c: linha.get(c) for c in colunas} for linha in doc.get(tabela)]
	for e in campos.get("entregas", ()):
		if not e["ajuste_motivo"]:
			e["valor_frete"] = None  # o app divide de novo: a parte que um CT-e fixou é só daquela viagem
	# O que saiu do cadastro depois daquela viagem fica em branco, para escolher outro.
	for campo, doctype in (("veiculo", "Veiculo"), ("motorista", "Motorista")):
		if campos.get(campo) and not frappe.db.exists(doctype, campos[campo]):
			campos[campo] = None
	if doc.caminhoneiro and not doc.reboques_informados:
		campos.pop("reboques", None)  # os do cadastro de hoje, como em toda Nota dele
	dono = doc.dono()
	conta = dono[1] and not doc.tac_documento and frappe.db.get_value(*dono, cadastro.CONTA)
	if conta and any(conta):  # a de hoje: a daquela viagem pode ser a antiga
		campos.update(zip(CONTA_DO_TAC, conta, strict=True))
	if "reboques" in campos:
		campos["reboques"] = [r for r in campos["reboques"] if frappe.db.exists("Veiculo", r["reboque"])]
	return salvar(empresa=doc.empresa, **campos)["name"]


def _no_cte(doc, gs):
	"""O que tributos precisa saber de um CT-e da Nota, ou de um item do Simplificado: as entregas `gs` somadas."""
	g = gs[0]
	return frappe._dict(
		name=doc.name, ambiente=doc.ambiente, subcontratacao=doc.subcontratacao, trecho=doc.trecho, ind_ie_toma=g.ind_ie_toma,
		**{c: simplificado.soma(gs, c) for c in ("valor_frete", "valor_estadia", "valor_pedagio")},
		origem_uf=g.origem["uf"], destino_uf=g.destino["uf"], destino_cod_mun=g.destino["cod_mun"], nfes=g.nfes, toma=_toma(doc, g),
	)  # fmt: skip


def _tributos(doc, gs, emitente, agora):
	if doc.simplificado:
		return tributos.do_simplificado(_no_cte(doc, gs), [_no_cte(doc, item) for item in simplificado.itens(doc)], emitente, agora)
	return tributos.do_cte(_no_cte(doc, gs), emitente, agora)


def _avisos_da_partilha(doc):
	"""O ICMS que o emitente deve ao estado do destino, com a guia a pagar antes de sair (Convênio ICMS 236/21, cl. 5ª)."""
	if doc.situacao != "Pronta para emitir" or nfse.na_cidade(doc):
		return []
	emitente, hoje = frappe.get_doc("Emitente", doc.emitente), datetime.now(BRASILIA).date()
	try:
		return [a for _grupo, gs in doc.ctes() if (a := tributos.aviso_da_partilha(_no_cte(doc, gs), emitente, hoje))]
	except frappe.ValidationError:
		return []  # falta a alíquota do destino na tabela: a emissão explica


def _tributos_previstos(nome):
	"""CFOP, ICMS, IBS e CBS de cada CT-e que vai sair, para conferir antes de tocar em Emitir (#68). Só a prévia: a
	emissão calcula de novo, com a data dela. Nota incompleta ou sem cálculo possível agora vai sem prévia (None)."""
	doc = frappe.get_doc("Nota", nome)
	if doc.situacao != "Pronta para emitir" or nfse.na_cidade(doc):
		return None
	agora = datetime.now(BRASILIA)
	emitente = frappe.get_doc("Emitente", doc.emitente)
	previa = []
	try:
		for grupo, gs in doc.ctes():
			t = _tributos(doc, gs, emitente, agora)
			icms = next(iter(t["icms"].values()))
			ibs = (t["ibscbs"] or {}).get("gIBSCBS") or {}
			previa.append({
				"grupo": grupo, "cfop": t["cfop"],
				# O do autônomo não é zero, só não vai no CT-e: quem paga está em icms_avisos.
				"icms": None if emitente.no_paa() else next((icms[c] for c in ("vICMS", "vICMSOutraUF", "vICMSSTRet") if c in icms), "0.00"),
				"ibs": ibs.get("vIBS"), "cbs": (ibs.get("gCBS") or {}).get("vCBS"),
			})  # fmt: skip
	except (tributos.FalhaCalculadora, frappe.ValidationError):
		return None  # a Calculadora fora ou sem alíquota na tabela: a prévia some, e o erro aparece ao emitir
	return previa


@frappe.whitelist(methods=["GET"])
def ler(nota: str):
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("read")
	dados = doc.as_dict()
	dados["documentos"] = vigentes(doc, dados["documentos"])
	for linha in dados["documentos"]:  # o QR do CT-e e do MDF-e, para mostrar na fiscalização
		xml = (linha.xml or "").lstrip()  # só o XML assinado do CT-e e do MDF-e tem o QR; a NFS-e guarda outro formato
		qr = linha.tipo in ("CT-e", "MDF-e") and xml.startswith("<") and linha.situacao in (AUTORIZADO, "Encerrado")
		linha["qrcode"] = qr and dacte.qrcode(linha) or None
		if linha.tipo == "NFS-e" and linha.situacao == AUTORIZADO and linha.protocolo:
			linha["qrcode"] = danfse.qrcode(linha.protocolo)  # a consulta pública, como no DANFSe
		linha["pdf_pronto"] = linha.tipo != "NFS-e" or bool(linha.protocolo_xml)  # sem o XML da Sefin, `pdf` só avisa
	for linha in dados["eventos"]:
		if linha.descricao == "Incluir condutor" and linha.xml:  # quem entrou só está no XML
			linha["condutor"] = etree.fromstring(linha.xml.encode()).findtext(".//{*}xNome")
	for linha in dados["documentos"] + dados["eventos"]:
		for campo in ("xml", "protocolo_xml", "retorno"):
			linha.pop(campo, None)
	dados.pop("antt_conferencia", None)  # a tela recebe o quadro dela, em `antt`
	dados.pop("link_codigo", None)  # o código do link da Nota preparada vai só para o TAC (#88)
	for linha in dados["mdfes_da_transportadora"]:
		linha.pop("xml", None)  # o MDF-e da transportadora sai por subcontratacao.baixar_mdfe
	# Com o CT-e já autorizado, o que falta encerrar também: a tela não oferece um MDF-e que não sairia.
	pendencias = doc.pendencias() if doc.situacao in EDITAVEL else doc.presa_ao_mdfe_aberto() if doc.situacao == SO_CTE else []
	if doc.situacao == SO_CTE and not doc.mdfe_da_transportadora():  # a retomada da conta tira o PIX do MDF-e por sair
		pendencias = [*pendencias, *(p for p in doc.pendencias() if {*getattr(p, "campos", ())} & {*CONTA_DO_TAC})]
	dados["pendencias"] = [str(p) for p in pendencias]
	dados["so_na_nff"] = doc.na_nff()  # só com CPF: a tela troca o Emitir pelos dados para a Nota Fiscal Fácil
	dados["campos_com_erro"] = _campos_com_erro(doc, pendencias)
	dados["motivo_do_cancelamento"] = _motivo_do_cancelamento(doc)
	dados["placa"] = placa(doc)
	dados["previstos"] = doc.previstos()  # "Vão sair 2 CT-e e 2 MDF-e" (#57)
	dados["cte_simplificado"] = simplificado.para_a_tela(doc) if doc.situacao in EDITAVEL else None
	dados["proxima_coleta"] = falta_coletar(doc)
	dados["averbacao_em_duvida"] = doc.averbacao_em_duvida()
	dados["acoes"] = acoes.da_nota(doc)  # o que ainda dá para fazer, até quando e por que não
	dados["mdfe_cancelado"] = acoes.aviso_do_mdfe_cancelado(doc)
	dados["ciot_aviso"] = nfse.aviso_ciot(doc)
	dados["ciot_gera"], dados["ciot_aberto"] = ciot.gera(doc) and not doc.ciot_da_viagem, ciot.aviso_aberto(doc)  # datas e CIOT aberto (#89)
	dados["antt_aviso"] = doc.antt_aviso if doc.ciot_da_viagem or doc.ciot_situacao in ("Declarado", "Contingência") else None  # (#89)
	dados["passo_a_passo_procuracao"] = nfse.passo_a_passo(doc)
	dados["passo_a_passo_uf"] = liberacao.da_nota(doc)  # o CNPJ ainda não emite CT-e na UF (#83)
	dados["ctes_que_faltam"] = doc.ctes_que_faltam() if doc.situacao == "Rejeitada" else []
	dados["o_que_resolve"] = _o_que_resolve(doc, dados)
	dados["mdfe_dela"] = mdfe_dela(doc)
	dados["correcao"] = correcao.quadro(doc)  # complementar ou substituir o CT-e: até quando e por que não
	dados["nff"] = None if doc.so_estadia else nff.dados(doc, pendencias)  # a SVRS recusou a série do MDF-e: ele sai na NFF (#65)
	dados["icms_avisos"] = icms_do_autonomo.avisos(doc) + _avisos_da_partilha(doc) if doc.situacao in EDITAVEL else []  # quem paga o ICMS
	dados["ie_avisos"] = doc.inscricoes_a_conferir() + [{"texto": a, "de": None} for a in doc.ncm_a_conferir()] if doc.situacao in EDITAVEL else []
	dados["descontos"] = descontos_do_autonomo.quadro(doc) if doc.situacao in EDITAVEL else None  # quanto cai na conta dele
	dados["antt"] = antt.quadro(doc)  # o RNTRC e o CIOT na ANTT, para o Conferir
	dados["rntrc_aviso"] = _aviso_rntrc(doc)  # Caminhoneiro com CNPJ com o RNTRC do CPF: avisa antes de emitir (#54)
	dados["travados"] = [*TRAVADOS, *(("pagamento_pix", "ncm", "tipo_carga") if doc.ciot_da_viagem else ())] if doc.referencia else []  # o combinado no frete fechado: a tela só mostra (#101)
	dados["marca"] = adaptadores.marca(doc.ambiente or certificado.ambiente_do(doc.emitente))
	return dados


def vigentes(doc, documentos=None):
	"""Os `documentos` que as telas mostram: sem o recusado que já tem outro no lugar."""
	return [d for d in (doc.documentos if documentos is None else documentos) if not _superado(doc, d) and not _trocado(doc, d)]


def _superado(doc, documento):
	"""O CT-e recusado de uma divisão que a Nota não tem mais: trocou entre um por entrega e um só, ou tirou a entrega."""
	return documento.tipo == "CT-e" and documento.situacao == "Rejeitado" and (documento.grupo or None) not in dict(doc.ctes())


def _trocado(doc, documento):
	"""O que não saiu e já tem outro no lugar, com número novo: a tela diria Recusado numa Nota autorizada."""
	return documento.situacao in ("Reservado", "Rejeitado") and any(
		d.idx > documento.idx and d.tipo == documento.tipo and (d.grupo or None) == (documento.grupo or None) for d in doc.documentos
	)


def _recusar_o_declarado(doc, campos):
	"""A tela manda a Nota toda de volta. O que mudou e já foi no CIOT não se guarda, e a pessoa precisa saber: calar
	levaria à mesma recusa da SEFAZ."""
	def igual(tipo, novo, atual):
		if tipo in ("Currency", "Float", "Int", "Check"):
			return abs(flt(novo) - flt(atual)) < 0.005
		if tipo == "Data" and "@" in f"{novo}{atual}":  # no e-mail do PIX, o ponto conta
			return str(novo).strip().lower() == str(atual or "").strip().lower()
		so_o_texto = lambda v: re.sub(r"\W", "", str(v or "")).upper()  # noqa: E731  # sem a máscara da tela
		return so_o_texto(novo) == so_o_texto(atual)

	for campo, novo in campos.items():
		if campo == "parcelas":
			linhas = json.loads(novo) if isinstance(novo, str) else novo or []
			mudou = linhas and [(str(p["vencimento"]), flt(p["valor"])) for p in linhas] != [(str(p.vencimento), flt(p.valor)) for p in doc.parcelas]
		else:
			mudou = novo not in (None, "") and not igual(doc.meta.get_field(campo).fieldtype, novo, doc.get(campo))
		if mudou:
			frappe.throw(_("{0}: já foi no CIOT {1}, declarado na ANTT, e não muda. Se está errado, cancele esta Nota e faça outra.").format(
				_(doc.meta.get_label(campo)), doc.ciot
			))  # fmt: skip


def falta_coletar(doc):
	"""A cidade da próxima coleta da viagem em etapas (#57), ou None. Com o MDF-e da transportadora, a etapa termina no CT-e."""
	# No Simplificado com o MDF-e da transportadora, o CT-e já saiu inteiro na primeira.
	saiu = doc.situacao == AUTORIZADA or (doc.situacao == SO_CTE and doc.mdfe_da_transportadora() and not doc.simplificado)
	return saiu and (doc.proxima_coleta() or {}).get("municipio") or None


def mdfe_dela(doc):
	"""A emissão do subcontratado terminou no CT-e: "guardado" com o MDF-e da transportadora de cada estado de descarga na
	Nota, "falta" sem algum deles. None, quando ainda há o que emitir ou o MDF-e é dele."""
	if doc.situacao != SO_CTE or not doc.mdfe_da_transportadora() or falta_coletar(doc):
		return None
	estados = {g.destino["uf"] for g in doc.grupos()}
	return "guardado" if len(doc.mdfes_da_transportadora) >= len(estados) else "falta"


def _o_que_resolve(doc, dados):
	"""O que resolve a recusa que não é de dado da Nota; None, quando é. A viagem aberta só vai para quem pode ler a Nota dela."""
	if dados["ctes_que_faltam"] and doc.motivo_codigo != Codigo.RECUSADO and not dados["pendencias"] and (not doc.tac_documento or doc.eh_o_tac()):
		return {"tipo": "emitir"}  # um CT-e nem chegou a sair (certificado, imposto), e nada falta na Nota
	if doc.situacao not in ("Rejeitada", SO_CTE) or doc.motivo_codigo != Codigo.RECUSADO or (doc.tac_documento and not doc.eh_o_tac()):
		return None  # na preparada, só o TAC age (#88)
	for d in doc.documentos:
		if d.situacao != "Rejeitado" or d.cstat != doc.motivo_cstat or _superado(doc, d) or _trocado(doc, d):
			continue
		tipo = rejeicoes.O_QUE_RESOLVE.get(d.tipo, {}).get(d.cstat)
		if tipo == "viagem":
			for aberta in doc.viagens_abertas():
				if frappe.has_permission("Nota", "read", aberta.nota):
					return {"tipo": tipo, "nota": aberta.nota}
		passo = {"liberacao": "passo_a_passo_uf", "procuracao": "passo_a_passo_procuracao"}.get(tipo)
		if tipo == "viagem" or (passo and not dados[passo]):  # já resolvido, ou fora do app: falta emitir
			tipo = "emitir"
		return tipo and {"tipo": tipo}
	return None


def _campos_com_erro(doc, pendencias):
	"""Onde a tela marca o erro: `campo` é o fieldname da Nota, `remetente.nome` nas partes e `entregas.2.peso` na
	2ª entrega. A pendência ou a recusa sem campo conhecido fica fora, e segue no texto de sempre."""
	erros = [{"campo": campo, "texto": str(p)} for p in pendencias for campo in getattr(p, "campos", ())]
	for d in doc.documentos if doc.motivo_situacao else ():
		if d.situacao == "Rejeitado" and not _superado(doc, d) and not _trocado(doc, d) and (campo := rejeicoes.CAMPOS.get(d.tipo, {}).get(d.cstat)):
			if campo in ("cte_transportadora", "nfes", "remetente.ie", "destinatario.ie") and d.grupo:  # com entregas, cada uma tem o seu
				campo = f"entregas.{d.grupo}.{campo}"
			erros.append({"campo": campo, "texto": rejeicoes.explicacao(d.tipo, d.cstat)})
	return erros


def _motivo_do_cancelamento(doc):
	"""O que a pessoa escreveu ao cancelar: está no evento registrado ou, sem documento autorizado, no CIOT (#89 a)."""
	if doc.situacao != "Cancelada":
		return None
	evento = next((e for e in reversed(doc.eventos) if e.descricao == "Cancelar" and e.xml), None)
	if not evento:
		return doc.ciot_justificativa
	if evento.tipo_evento == nfse.CANCELAMENTO:  # o retorno traz o pedido que valeu, que pode ser o de um envio anterior
		return etree.fromstring(evento.retorno).findtext(".//{*}xMotivo")
	return etree.fromstring(evento.xml).findtext(".//{*}xJust")


def placa(nota):
	"""A placa do caminhão no MDF-e autorizado mais novo, que é a do momento da emissão; sem ele, a do cadastro."""
	for d in reversed(nota.documentos):
		if d.tipo == "MDF-e" and d.protocolo and (no_xml := re.search("<veicTracao>.*?<placa>([^<]+)", d.xml or "", re.S)):
			return no_xml[1]
	return nota.veiculo and frappe.db.get_value("Veiculo", nota.veiculo, "placa", cache=True)


@frappe.whitelist(methods=["GET"])
def conferir_cidade(municipio: str, uf: str, empresa_da_nota: str | None = None):
	"""Frete dentro da cidade (#66): antes de a pessoa preencher a Nota, diz se a NFS-e sai pelo Emissor Nacional."""
	da_empresa = empresa.minha_empresa(empresa_da_nota)
	if da_empresa:
		emitente = frappe.db.get_value("Empresa", da_empresa, "emitente")
	else:
		emitente = certificado.emitente_do(frappe.get_doc("Caminhoneiro", _meu_caminhoneiro()))
	# O convênio se consulta com o A1, que só abre no worker (ADR 0007): a tela lê `aviso` em fila.resposta.
	return fila.pedir("rota.emissor.emissao.aviso_da_cidade", emitente=emitente, cod_mun=municipios.codigo(municipio, uf))


def aviso_da_cidade(emitente, cod_mun):
	"""O job de `conferir_cidade`."""
	return {"aviso": nfse.fora_do_emissor(emitente, cod_mun)}


@frappe.whitelist(methods=["POST"])
def emitir(nota: str, averbacao_vale_para_todos: int = 0):
	"""Confere tudo o que dá para conferir aqui e põe a emissão na fila. A resposta vem por `ler`. `averbacao_vale_para_todos`:
	a pessoa disse que a seguradora averbou todos os CT-e com os números que estão na Nota."""
	return emitir_assinado(nota, None, averbacao_vale_para_todos)


def emitir_assinado(nota, assinatura_do_aparelho, averbacao_vale_para_todos=0):
	doc = frappe.get_doc("Nota", nota)
	aparelho_ = quem_pode.exigir("Emitir", doc, assinatura_do_aparelho)
	proxima = falta_coletar(doc)  # a coleta seguinte sai no toque (#57)
	if doc.tac_documento:
		_conferir_placa_do_ciot(doc)
	if doc.situacao not in EMITIVEL and not proxima:
		frappe.throw(_("Esta Nota já está {0}.").format(doc.situacao.lower()))
	if doc.na_nff():
		frappe.throw(_(caminho.NA_NFF), title=_("Nota Fiscal Fácil"))
	faltam = doc.pendencias()
	if faltam:
		frappe.throw(_("Antes de emitir, informe: {0}.").format("; ".join(faltam)))
	doc.travar()  # antes de qualquer gravação: todo db_set do Frappe trava a Nota e depois as tabelas dela, e a ordem inversa dá deadlock
	if doc.referencia:
		doc.update_child_table("parcelas")  # pendencias() contou o vencimento de hoje: é o que vai no MDF-e (#101)
	caminho.do(doc.emitente).conferir()
	if nfse.aviso_ciot(doc):  # a NFS-e sai sem o CIOT; o aviso fica registrado (#66)
		auditoria.registrar("NFS-e sem CIOT", documento=doc, aparelho=aparelho_)
	antt.seguiu(doc, aparelho_)
	_guardar_apolice(doc)
	etapa = (doc.etapa or 0) + 1 if proxima or not doc.etapa else doc.etapa  # reenviar repete a etapa
	if cint(averbacao_vale_para_todos) and (duvida := doc.averbacao_em_duvida(etapa)):
		doc.db_set("averbacao_ctes", duvida["ctes"])
	doc.db_set({"situacao": "Emitindo", "reenvios": 0, "etapa": etapa, **envio.vigiar(), **envio.campos_do_motivo(None)})
	auditoria.registrar("Nota enviada para emissão", documento=doc, aparelho=aparelho_)
	envio.enfileirar(processar, doc.name, enqueue_after_commit=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # põe o job na fila e solta a trava da auditoria antes de montar a tela
	return ler(doc.name)


def _guardar_apolice(doc):
	"""O seguro próprio se digita uma vez: o da primeira Nota emitida entra sozinho nas próximas. A da Empresa é do Gestor."""
	dela = {c: doc.get(c) for c in apolice.CAMPOS}
	if doc.caminhoneiro and not doc.tac_documento and doc.seguro_responsavel == "1" and all(dela.values()) and not apolice.da("caminhoneiro", doc.caminhoneiro):
		guardada = apolice.salvar("caminhoneiro", doc.caminhoneiro, dela)
		auditoria.registrar("Apólice salva", mudanca={"seguradora": guardada.seguradora, "apolice": guardada.apolice}, documento=guardada)


@frappe.whitelist(methods=["POST"])
def completar_averbacao(nota: str, averbacao: str, vale_para_todos: int = 0):
	"""Com o CT-e autorizado e a averbação que a seguradora deu, emite o MDF-e na mesma Nota (#85)."""
	return _completar_averbacao(nota, averbacao, None, vale_para_todos)


def _completar_averbacao(nota, averbacao, assinatura_do_aparelho, vale_para_todos=0):
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("write")
	if doc.situacao != SO_CTE:
		frappe.throw(_("A averbação se completa depois do CT-e autorizado. Esta Nota está {0}.").format(doc.situacao.lower()))
	doc.averbacao = averbacao
	if not doc.averbacoes():
		frappe.throw(_("Informe o número da averbação que a seguradora deu."))
	doc.save()  # com as permissões de quem pede; o validate só deixa mudar o que vai no MDF-e
	if not cint(vale_para_todos) and (duvida := doc.averbacao_em_duvida()):
		frappe.throw(_(AVERBACAO_EM_DUVIDA).format(**duvida))
	return emitir_assinado(nota, assinatura_do_aparelho, vale_para_todos)


@frappe.whitelist(methods=["GET"])
def baixar(nota: str, tipo: str, formato: str = "pdf", chave: str | None = None):
	"""DACTE, DAMDFE ou DANFSe em PDF do autorizado, ou o XML com o protocolo (cteProc, mdfeProc) de qualquer documento
	que a SEFAZ autorizou, também o encerrado e o cancelado (#67). O XML vai ao tomador (Ajuste SINIEF 09/07,
	cl. 8ª § 9º) e à seguradora, para averbar. `chave` escolhe entre o MDF-e cancelado e o novo; sem ela, o mais novo."""
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("read")
	if formato == "xml":
		documento = next(
			(d for d in reversed(doc.documentos) if d.tipo == tipo and d.protocolo and (not chave or d.chave == chave)), None
		)
		if not documento:
			frappe.throw(_("O {0} desta Nota ainda não foi autorizado.").format(tipo))
		frappe.local.response.filename = f"{tipo.replace('-', '')}-{documento.chave}.xml"
		frappe.local.response.filecontent = proc(documento)
		frappe.local.response.type = "download"
		return
	# A NFS-e cancelada também sai, com a marca CANCELADA que a Nota Técnica 008 manda pôr.
	cancelada = tipo == "NFS-e" and not doc.autorizados(tipo) and next(
		(d for d in reversed(doc.documentos) if d.tipo == tipo and d.situacao == "Cancelado"), None
	)  # fmt: skip
	documento = cancelada or documento_autorizado(doc, tipo, chave)
	frappe.local.response.filename, frappe.local.response.filecontent = pdf(doc, documento)
	frappe.local.response.type = "pdf"


def pdf(doc, documento):
	"""(nome do arquivo, bytes) do documento auxiliar."""
	if documento.tipo == "NFS-e":
		proc(documento)  # sem o XML da Sefin ainda, avisa em vez de quebrar
		conteudo = danfse.pdf(documento)
	else:
		conteudo = dacte.pdf(doc, documento)
	return f"{TIPOS[documento.tipo]['pdf']}-{documento.chave}.pdf", conteudo


@frappe.whitelist(methods=["POST"])
def enviar_ao_motorista(nota: str, canal: str = "E-mail"):
	"""DACTE e DAMDFE, ou a DANFSe, da Nota da Empresa para o motorista dela, com app ou sem (#87).

	Na Nota que veio do Frete, só o DAMDFE: o DACTE e a DANFSe mostram o valor, que o motorista não vê (#112)."""
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("read")
	motorista = doc.motorista and frappe.db.get_value("Motorista", doc.motorista, ["nome", "celular", "email"], as_dict=True)
	if not motorista:
		frappe.throw(_("Esta Nota não tem motorista da frota."))
	pdfs = [pdf(doc, d) for d in (doc.autorizados("MDF-e") if doc.referencia else doc.autorizados())]
	if not pdfs:
		frappe.throw(_("A Nota ainda não tem MDF-e autorizado. Do Frete, só o DAMDFE vai para o motorista: os outros mostram o valor.") if doc.referencia else _("A Nota ainda não tem documento autorizado."))
	texto = _("Olá, {0}. Seguem os documentos da viagem de {1} a {2}. Leve no celular durante a viagem.").format(
		motorista.nome, doc.origem_municipio, doc.destino_municipio
	)
	if canal == "WhatsApp":
		if not motorista.celular:
			frappe.throw(_("Cadastre o celular do motorista na frota."))
		whatsapp.enviar(motorista.celular, texto, pdfs)
	elif canal == "E-mail":
		if not motorista.email:
			frappe.throw(_("Cadastre o e-mail do motorista na frota."))
		explica = {"DACTE": _("PDF em anexo. É o papel do CT-e."), "DAMDFE": _("PDF em anexo. É o papel do MDF-e."), "DANFSe": _("PDF em anexo. É o papel da NFS-e.")}
		documentos = [[nome.split("-")[0], explica[nome.split("-")[0]]] for nome, _conteudo in pdfs]
		correio.enviar(
			motorista.email,
			modelos_de_email.DOCUMENTOS,
			{"motorista": motorista.nome, "documentos": documentos, **modelos_de_email.trajeto(doc)},
			pdfs,
		)
	else:
		frappe.throw(_("Escolha WhatsApp ou e-mail."))
	auditoria.registrar("Documentos enviados ao motorista", mudanca={"canal": canal}, documento=doc)
	return {"enviado": True}


def mdfe_abertos(emitente):
	"""Hook `rota_mdfe_abertos` do #82: MDF-e autorizados e ainda não encerrados do emitente."""
	return frappe.db.count("Documento da Nota", {"emitente": emitente, "tipo": "MDF-e", "situacao": AUTORIZADO})


def espera_resposta(emitente):
	"""Hook `rota_espera_resposta`: Nota em Emitindo, ou documento enviado e ainda não consultado, do emitente."""
	return bool(
		frappe.db.exists("Nota", {"emitente": emitente, "situacao": "Emitindo"})
		or frappe.db.exists("Documento da Nota", {"emitente": emitente, "situacao": "Enviado"})
	)


# --- worker ---


def reenviar_pendentes():
	"""Job a cada minuto: a Nota cuja espera passou, ou cujo trabalho morreu, volta para a fila ou para a situação de antes."""
	from rota.emissor import eventos  # eventos importa emissao

	envio.retomar(emitir=processar, devolver=eventos.devolver)


def processar(nota):
	"""Emite o que falta da Nota. Pode rodar de novo: o que já foi enviado é consultado antes."""
	doc = frappe.get_doc("Nota", nota)
	_gravar_ambiente(doc)
	na_cidade = nfse.na_cidade(doc)
	if not na_cidade and (motivo := _prova_dos_ctes(doc)):
		return envio.parar(doc, _voltar(doc), motivo)
	# A cidade fora do convênio barra a NFS-e; o CIOT da frota própria sai antes do CT-e (#89).
	if na_cidade:
		barrou, motivo = envio.tentar(doc, _(CIDADE_SEM_RESPOSTA), nfse.fora_do_emissor, doc.emitente, doc.origem_cod_mun)
	else:
		barrou, motivo = envio.tentar(doc, _(ciot.SEM_ANTT), ciot.obter, doc)
	if barrou or motivo:
		return envio.parar(doc, "Rascunho" if doc.pendencias() else _voltar(doc), motivo or Motivo(barrou, Codigo.NAO_SAIU))
	if na_cidade:
		envios = [("NFS-e", None)]
	else:  # um CT-e por entrega e um MDF-e por UF de descarga, até a coleta deste toque (#57); sem entregas, um de cada
		etapa = doc.etapa or 1
		envios = [("CT-e", grupo) for grupo, _gs in doc.ctes_ate(etapa)]
		envios += [("MDF-e", grupo) for grupo in doc.mdfes_ate(etapa)]
	serie_recusada = None
	for tipo, grupo in envios:
		if tipo == "MDF-e" and doc.ja_leva(grupo):
			continue
		if tipo == "MDF-e" and (motivo := _segura_o_mdfe(doc, grupo, etapa)):
			return envio.mudar_situacao(doc, SO_CTE, motivo)
		documento = _documento(doc, tipo, grupo)
		if documento.situacao in (AUTORIZADO, "Encerrado"):  # reenviar não duplica o que já saiu
			continue
		resposta, motivo = envio.tentar(doc, _(NAO_RESPONDEU).format(ARTIGO[tipo]), _enviar, doc, documento)
		if motivo:
			return envio.esperar(doc, motivo) if motivo.codigo == Codigo.SEM_RESPOSTA else envio.parar(doc, _voltar(doc), motivo)
		if not resposta.autorizado:
			if tipo == "MDF-e" and resposta.cstat in nff.SERIE_RECUSADA:
				serie_recusada = serie_recusada or (documento, resposta)
				continue  # os MDF-e das outras UFs também vão: recusado, cada um tem os dados dele para a NFF (#65)
			return _recusada(doc, documento, resposta)
		if tipo == "CT-e":
			liberacao.cte_autorizado(doc.emitente)
	if serie_recusada:
		return _recusada(doc, *serie_recusada)
	proxima = doc.proxima_coleta()
	envio.mudar_situacao(doc, AUTORIZADA, proxima and Motivo(
		_(PROXIMA_COLETA_SIMPLIFICADO if doc.simplificado else PROXIMA_COLETA).format(proxima["municipio"]), Codigo.FALTA_COLETA,
	))  # fmt: skip


def _gravar_ambiente(doc):
	"""O ambiente em que a Nota nasce é o do certificado de agora. Com documento já enviado, ou corrigindo outro CT-e, fica
	o gravado: o MDF-e, os eventos e as consultas vão para onde o CT-e está."""
	pendentes = [d for d in doc.documentos if d.situacao in ("Reservado", "Rejeitado")]
	if doc.ambiente and (len(pendentes) < len(doc.documentos) or doc.cte_complementado or doc.cte_substituido):
		return
	doc.db_set("ambiente", certificado.ambiente_do(doc.emitente))
	for documento in pendentes:
		gravar_documento(documento, ambiente=doc.ambiente)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # uma recusa a seguir desfaz a transação


def o_que_falta(doc):
	"""O Motivo de a Nota estar em Só CT-e autorizado ou Rejeitada, refeito pelos documentos: o evento que deu certo não o
	apaga. None na meio cancelada, que tem o aviso dela."""
	if acoes.falta_cancelar(doc):
		return None
	etapa = doc.etapa or 1
	for tipo, grupos in (("CT-e", [g for g, _gs in doc.ctes_ate(etapa)]), ("MDF-e", doc.mdfes_ate(etapa))):
		for grupo in grupos:
			if tipo == "MDF-e" and doc.ja_leva(grupo):
				continue
			documento = next((d for d in reversed(doc.documentos) if d.tipo == tipo and (d.grupo or None) == grupo), None)
			if documento and (documento.situacao == AUTORIZADO or (
				documento.situacao == "Encerrado" and not _encerrado_fora(documento) and documento.name not in doc.refeito()["no_lugar_de"]
			)):
				continue
			if documento and documento.situacao == "Rejeitado":
				return _motivo_da_recusa(documento, documento.cstat, documento.motivo)
			if tipo == "MDF-e" and (motivo := _espera_o_mdfe(doc, grupo)):
				return motivo
			return Motivo(_("Falta emitir o {0}. Emita de novo.").format(
				(_qual(frappe._dict(tipo=tipo, grupo=grupo)) or tipo).strip(" :")), Codigo.NAO_SAIU)  # fmt: skip
	return None


def _segura_o_mdfe(doc, grupo, etapa):
	"""O Motivo de o MDF-e não sair agora, com o CT-e já autorizado, ou None."""
	if motivo := _espera_o_mdfe(doc, grupo):
		return motivo
	motivo = _encerrar_o_anterior(doc, grupo, etapa)
	return motivo and Motivo(_(NAO_ENCERROU).format(grupo.partition("/")[0]) + " " + motivo, Codigo.MDFE_ANTERIOR, motivo.cstat)


def _espera_o_mdfe(doc, grupo):
	"""O que o MDF-e espera de fora do app: a transportadora, a NFF ou a averbação."""
	if doc.mdfe_da_transportadora():
		if (proxima := doc.proxima_coleta()) and not doc.simplificado:
			return Motivo(_(PROXIMA_COLETA_SO_CTE).format(proxima["municipio"]), Codigo.FALTA_COLETA)
		return Motivo(_(MDFE_CHEGA_SOZINHO if doc.ligada else DA_TRANSPORTADORA), Codigo.MDFE_DA_TRANSPORTADORA)
	if doc.repassada() and (doc.mdfe_de_quem_leva or not doc.mdfe_liberado):
		return Motivo(_(AVERBACAO_DE_QUEM_LEVA if doc.mdfe_de_quem_leva else ESPERANDO_QUEM_LEVA), Codigo.ESPERA_QUEM_LEVA)
	if nff.recusado(doc, grupo):  # na mesma série a SVRS recusaria igual (#65)
		return Motivo(_(nff.FORA_DO_APP), Codigo.MDFE_NA_NFF)
	if not doc.averbacoes():  # o número da seguradora vem depois do CT-e
		return Motivo(_(ESPERANDO_AVERBACAO), Codigo.FALTA_AVERBACAO)
	if duvida := doc.averbacao_em_duvida():
		return Motivo(_(AVERBACAO_EM_DUVIDA).format(**duvida), Codigo.FALTA_AVERBACAO)
	if presa := doc.presa_ao_mdfe_aberto():  # abriu depois do CT-e: a SEFAZ recusaria (F85, 611)
		return Motivo(_(MDFE_PRESO).format("; ".join(presa)), Codigo.MDFE_ANTERIOR)
	return None


def _recusada(doc, documento, resposta):
	tipo = documento.tipo
	auditoria.registrar("Documento rejeitado", mudanca={
		"tipo": tipo, "numero": documento.numero, "cstat": resposta.cstat, "tabela": rejeicoes.VERSAO,
	}, documento=doc)  # fmt: skip
	if tipo == "CT-e" and resposta.cstat == "203":
		liberacao.recusado(doc.emitente)  # volta ao passo a passo da UF, com a Nota guardada (#83)
	envio.mudar_situacao(
		doc, SO_CTE if tipo == "MDF-e" else "Rejeitada", _motivo_da_recusa(documento, resposta.cstat, resposta.motivo)
	)


def _motivo_da_recusa(documento, cstat, motivo):
	return Motivo(_qual(documento) + rejeicoes.explicar(documento.tipo, cstat, motivo), Codigo.RECUSADO, cstat)


def _encerrar_o_anterior(doc, grupo, etapa):
	"""Carga nova para a mesma UF de descarga: o MDF-e aberto dela encerra antes do novo (Ajuste SINIEF 21/10,
	cl. 14ª, IV; a SVRS recusaria o novo com ele aberto, regra F85, rejeição 611), onde o caminhão está, na
	coleta desta etapa (o MOC só pede o município da UF informada, regra K03). O CIOT fica aberto: segue no MDF-e
	novo. Devolve o Motivo se não encerrou."""
	from rota.emissor import eventos  # eventos importa emissao

	uf = (grupo or "").partition("/")[0]
	for anterior in [
		d for d in doc.autorizados("MDF-e") if d.grupo != grupo and (d.grupo or "").partition("/")[0] == uf
	]:
		motivo = eventos.registrar(doc, anterior, "Encerrar", {"local": doc.coleta(etapa)})[1]
		if motivo:
			return motivo
	return None


def _qual(documento):
	"""Na Nota com várias entregas, a mensagem diz qual documento voltou."""
	if not documento.grupo:
		return ""
	if documento.tipo == "CT-e":
		return _("CT-e da entrega {0}:").format(documento.grupo) + " "
	return _("MDF-e da descarga em {0}:").format(documento.grupo.partition("/")[0]) + " "


def _enviar(doc, documento):
	"""A Resposta final do autorizador. SemResposta se ele não respondeu nem à consulta."""
	autorizador = adaptadores.adaptador(TIPOS[documento.tipo]["integracao"], documento.ambiente)
	if documento.situacao == "Enviado":
		resposta = autorizador.consultar(documento.chave)
		if not resposta.nao_consta:
			return _resultado(doc, documento, resposta)
		# A SEFAZ recusa emissão de mais de 24 horas no MDF-e e de 168 no CT-e (228); o número é o mesmo. A NFS-e fica como saiu.
		horas = {"MDF-e": 20, "CT-e": 160}.get(documento.tipo)
		if horas and documento.emissao < now_datetime() - timedelta(hours=horas):
			_gerar(doc, documento)
	else:
		_gerar(doc, documento)
	for _tentativa in range(2):
		gravar_documento(documento, envios=(documento.envios or 0) + 1)
		try:
			return _resultado(doc, documento, autorizador.autorizar(documento.chave, documento.xml))
		except SemResposta:
			resposta = autorizador.consultar(documento.chave)
		if not resposta.nao_consta:
			return _resultado(doc, documento, resposta)
	raise SemResposta(documento.chave)  # a próxima rodada vem por reenviar_pendentes, com intervalo crescente


def _resultado(doc, documento, resposta):
	alertas.contar_resposta(not resposta.autorizado)
	if resposta.autorizado:
		gravar_documento(
			documento, situacao=AUTORIZADO, cstat=resposta.cstat, motivo=resposta.motivo,
			protocolo=resposta.protocolo, protocolo_xml=resposta.xml, autorizado_em=autorizadores.recebido_em(resposta.xml),
		)  # fmt: skip
		campo = TIPOS[documento.tipo]["ultimo_numero"]
		frappe.db.sql(  # nosemgrep: frappe-sql-format-injection  # campo vem de TIPOS, fixo no código
			f"update `tabEmitente` set `{campo}` = greatest(`{campo}`, %s) where name = %s",
			(documento.numero, documento.emitente),
		)
	else:
		situacao = autorizadores.DEPOIS_DE_AUTORIZADO.get(resposta.cstat, "Rejeitado")
		gravar_documento(documento, situacao=situacao, cstat=resposta.cstat, motivo=resposta.motivo)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a resposta do autorizador não pode se perder
	return resposta


def _encerrado_fora(documento):
	return documento.cstat in autorizadores.DEPOIS_DE_AUTORIZADO


def _documento(doc, tipo, grupo=None):
	"""O documento do tipo na Nota, com o número reservado. Rejeitado volta a Reservado com o mesmo número.
	Cancelado, encerrado na SEFAZ sem o app saber, ou encerrado na coleta porque o caminhão não saiu: sai um novo, com número
	e chave novos; o antigo fica na Nota.
	O MDF-e que o app encerrou fica como está: a carga daquela UF foi entregue, ou a coleta seguinte já tem outro grupo (#57).
	Menos o que deu lugar a outro (`por_referencia.refazer_mdfe`, #110).
	Rejeitado porque o número já foi usado em outro documento autorizado: sai outro, com o próximo número.
	Não saiu, e a pessoa passou a emitir por outro CNPJ: o número, a série e o certificado são os do CNPJ novo."""
	documento = next((d for d in reversed(doc.documentos) if d.tipo == tipo and (d.grupo or None) == grupo), None)
	if not documento and (documento := next((d for d in doc.documentos if d.tipo == tipo and d.emitente == doc.emitente and _superado(doc, d)), None)):
		gravar_documento(documento, grupo=grupo)  # o número do CT-e recusado serve para o que ficou no lugar dele
	novo = documento and (
		documento.situacao == "Cancelado"
		or (documento.situacao == "Encerrado" and (
			_encerrado_fora(documento) or documento.chave in acoes.encerrados_na_coleta(doc) or documento.name in doc.refeito()["no_lugar_de"]
		))
		or (documento.situacao == "Rejeitado" and documento.cstat == rejeicoes.NUMERO_USADO)
		or (documento.situacao in ("Reservado", "Rejeitado") and documento.emitente != doc.emitente)
	)
	if documento and not novo:
		if documento.situacao == "Rejeitado":
			gravar_documento(documento, situacao="Reservado")
		return documento
	campo_serie, campo_ultimo = TIPOS[tipo]["serie"], TIPOS[tipo]["ultimo_numero"]
	emitente = frappe.db.sql(
		f"select `{campo_serie}` as serie, `{campo_ultimo}` as ultimo from `tabEmitente` "
		"where name = %s for update",
		doc.emitente,
		as_dict=True,
	)[0]
	serie = 1 if emitente.serie is None else emitente.serie
	if tipo != "NFS-e":
		serie = caminho.do(doc.emitente).serie() or serie
	reservado = frappe.db.sql(
		# Leitura atual: sem o "for update", quem esperou a trava do Emitente veria a foto de antes e repetiria o número.
		"select max(numero) from `tabDocumento da Nota` where emitente = %s and tipo = %s and serie = %s for update",
		(doc.emitente, tipo, serie),
	)[0][0]
	numero = max(emitente.ultimo or 0, reservado or 0) + 1
	documento = doc.append(
		"documentos",
		{
			"tipo": tipo, "emitente": doc.emitente, "serie": serie, "numero": numero,
			"codigo": dfe.novo_codigo(numero), "situacao": "Reservado", "envios": 0, "grupo": grupo, "ambiente": doc.ambiente,
		},
	)  # fmt: skip
	documento.name = frappe.generate_hash(length=12)
	documento.db_insert()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # solta a trava do Emitente; o número fica com esta Nota
	return documento


def _avisar_beneficio_sem_linha(doc, documento):
	"""Alerta à equipe, um por par de estados: o CT-e sai (ou, no ES, é barrado) sem o código do benefício da linha interna."""
	cte = _no_cte(doc, dict(doc.ctes())[documento.grupo or None])
	tipo = tributos.beneficio_sem_linha(cte, frappe.get_doc("Emitente", doc.emitente), datetime.now(BRASILIA).date())
	if tipo:
		alertas.abrir(aliquota_de_icms.alvo_do_par(cte.origem_uf, cte.destino_uf, tipo), _(aliquota_de_icms.FALTA_LINHA).format(cte.origem_uf, cte.destino_uf))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # se a emissão for barrada, o rollback não leva o aviso


def _prova_dos_ctes(doc):
	"""O Motivo de um CT-e da Nota não montar, ou None. Todos passam pelo leiaute antes de o primeiro sair: sem isto, uma
	entrega ia e a outra ficava. É um ensaio: não reserva número, não abre o certificado e não grava nada; a chave e a
	hora de emissão são as de `_gerar`, no envio."""
	ja_foram = {d.grupo or None for d in doc.documentos if d.tipo == "CT-e" and d.situacao in SAIU}
	for grupo, _gs in doc.ctes():
		if grupo in ja_foram:
			continue
		ensaio = frappe._dict(tipo="CT-e", grupo=grupo, ambiente=doc.ambiente, serie=1, numero=1, codigo=dfe.novo_codigo(1))
		_ok, motivo = envio.tentar(doc, _(NAO_RESPONDEU).format(ARTIGO["CT-e"]), _ensaiar, doc, ensaio)
		if motivo:
			return Motivo(_qual(ensaio) + motivo, motivo.codigo)


def _ensaiar(doc, ensaio):
	_avisar_beneficio_sem_linha(doc, ensaio)
	montar, validar = MONTAR["CT-e"]
	_chave, raiz = montar(dados_da_nota(doc, ensaio))
	try:
		validar(raiz, TIPOS["CT-e"])
	except XMLInvalido as erro:
		if outros := [e for e in erro.erros if "Signature" not in e]:  # a assinatura só entra no envio
			raise XMLInvalido(TIPOS["CT-e"]["esquema"], outros) from None


def _gerar(doc, documento):
	"""Monta, assina e valida. Grava o XML como Enviado e faz commit antes de sair para a rede."""
	montar, validar = MONTAR[documento.tipo]
	dados = dados_da_nota(doc, documento)
	chave, raiz = montar(dados)
	via = caminho.do(doc.emitente)
	if documento.tipo == "NFS-e":
		via.assinar_nfse(raiz, f"NFS-e {chave}", doc)
	else:
		via.assinar(raiz, f"{documento.tipo} {chave}")
	validar(raiz, TIPOS[documento.tipo])
	gravar_documento(
		documento, chave=chave, emissao=dados["emissao"].replace(tzinfo=None), situacao="Enviado",
		xml=frappe.safe_decode(etree.tostring(raiz, xml_declaration=False)),
	)  # fmt: skip
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # Enviado antes de sair: se o worker cair, consulta antes de reenviar


def _veiculo(veiculo, de_quem_leva=False):
	dono = None if veiculo.proprietario_sou_eu else {
		"documento": veiculo.proprietario_documento, "nome": veiculo.proprietario_nome, "rntrc": veiculo.proprietario_rntrc,
	}  # fmt: skip
	if de_quem_leva:  # no MDF-e da transportadora o caminhão não é do emitente: vai o dono dele, TAC independente (#114)
		dono = {**(dono or _quem_leva(veiculo.caminhoneiro)), "tipo": "1"}
	return {
		"placa": veiculo.placa, "tara": veiculo.tara, "cap_kg": veiculo.cap_kg, "tp_rod": veiculo.tp_rod,
		"tp_car": veiculo.tp_car, "uf": veiculo.uf,
		"proprietario": dono,
	}  # fmt: skip


def _quem_leva(caminhoneiro):
	"""O TAC dono do caminhão, com o CNPJ se é por ele que emite."""
	c = frappe.db.get_value("Caminhoneiro", caminhoneiro, ["pessoa", "cpf", "nome", "rntrc", "caminho"], as_dict=True)
	e = frappe.db.get_value("Emitente", certificado.emitente_do(c) or "-", ["cnpj", "razao_social", "inscricao_estadual"], as_dict=True)
	return {"documento": e.cnpj, "nome": e.razao_social, "ie": e.inscricao_estadual, "rntrc": c.rntrc} if e and e.cnpj else {
		"documento": c.cpf, "nome": c.nome, "rntrc": c.rntrc,
	}  # fmt: skip


def _toma(doc, g):
	"""Quem paga, no CT-e. A SEFAZ recusa o "outro" (4) que já aparece noutro papel (MOC do CT-e, rejeição 799): vai o papel dele."""
	papeis = {"0": g.remetente, "1": doc.participante("Expedidor"), "2": doc.participante("Recebedor"), "3": g.destinatario}
	if g.toma != "4" or not g.tomador:
		return g.toma
	return next((codigo for codigo, p in papeis.items() if p and p.documento and p.documento == g.tomador.documento), "4")


def dados_da_nota(doc, documento):
	"""O dicionário de dfe.montar_cte e dfe.montar_mdfe (formato em pesquisa/nota-emissao.md)."""
	emitente, via = frappe.get_doc("Emitente", doc.emitente), caminho.do(doc.emitente)
	dono = doc.dono()
	veiculo = frappe.get_doc("Veiculo", doc.veiculo) if doc.veiculo else frappe._dict()  # a NFS-e não pede veículo
	ambiente = adaptadores.tp_amb(documento.ambiente)
	agora = datetime.now(BRASILIA).replace(microsecond=0)
	grupo = documento.get("grupo") or None
	if documento.tipo == "MDF-e":  # os CT-e das descargas desta UF (sem entregas, o único)
		grupos = next(gs for uf, gs in doc.ufs_de_descarga() if uf == grupo)
	else:
		grupos = dict(doc.ctes())[grupo]
	g = grupos[0]
	# O MDF-e sai na coleta da etapa dele (UFIni) e carrega só nos municípios dessa UF (regra F08, rejeição 456).
	origem = doc.coleta(max(c.etapa for c in grupos)) if documento.tipo == "MDF-e" and doc.entregas else g.origem
	autorizado = {d.grupo or None: d.chave for d in doc.autorizados("CT-e")}
	descargas = {}
	for c in grupos:  # um infMunDescarga por município, com as chaves dos CT-e de lá
		local = descargas.setdefault(c.destino["cod_mun"], {**c.destino, "ctes": [], "parcial": []})
		local["ctes"] += [autorizado[c.grupo]] if c.grupo in autorizado else []
	if doc.simplificado and None in autorizado:
		descargas = simplificado.descargas(doc, grupos, autorizado[None])

	tomador = g.tomador

	def parte(p):
		return p and {
			"documento": p.documento, "ie": p.ie or (tomador and tomador.documento == p.documento and tomador.ie) or None, "nome": p.nome, "logradouro": p.logradouro, "numero": p.numero,
			"complemento": p.complemento, "bairro": p.bairro, "cod_mun": p.cod_mun, "municipio": p.municipio,
			"uf": p.uf, "cep": p.cep,
		}  # fmt: skip

	return {
		"ambiente": ambiente,
		"emissao": agora,
		"serie": documento.serie,
		"numero": documento.numero,
		"codigo": documento.codigo,
		**(_tributos(doc, grupos, emitente, agora) if documento.tipo == "CT-e" else {}),  # cfop, icms, ibscbs
		**(nfse.tributos_da_dps(doc, emitente, agora) if documento.tipo == "NFS-e" else {}),  # ibscbs
		"url_qrcode": autorizadores.url_qrcode(documento.tipo, emitente.uf, ambiente),
		"paa": documento.tipo != "NFS-e" and via.paa,  # procEmi 4 e infPAA (#64)
		"emitente": {
			"cnpj": emitente.cnpj or emitente.cpf, "ie": None if "inscricao_estadual" in via.fora_do_cadastro else emitente.inscricao_estadual,
			"im": emitente.inscricao_municipal, "nome": emitente.razao_social, "crt": tributos.crt(emitente),
			"endereco": {
				"logradouro": emitente.logradouro, "numero": emitente.numero, "complemento": emitente.complemento,
				"bairro": emitente.bairro, "cod_mun": emitente.codigo_municipio, "municipio": emitente.municipio,
				"uf": emitente.uf, "cep": emitente.cep,
			},
		},  # fmt: skip
		"origem": origem,
		"destino": grupos[-1].destino,
		"carregamentos": list({c.origem["cod_mun"]: c.origem for c in grupos if c.origem["uf"] == origem["uf"]}.values()),
		"descargas": list(descargas.values()),
		"toma": _toma(doc, g),
		"ind_ie_toma": g.ind_ie_toma,
		"remetente": parte(g.remetente),
		"destinatario": parte(g.destinatario),
		"tomador": parte(g.tomador),
		"expedidor": parte(doc.participante("Expedidor")),
		"recebedor": parte(doc.participante("Recebedor")),
		# Na subcontratação, o que o Emitente recebe da transportadora. No MDF-e, vContrato é o "Valor Total do
		# Contrato" (XSD) e a soma dos vComp fecha com ele (MOC, F58, 746): a soma dos fretes dos CT-e dele (#57).
		"valor_frete": simplificado.soma(grupos, "valor_frete"),
		"valor_pedagio": simplificado.soma(grupos, "valor_pedagio"),  # no MDF-e vai por contratante, em `pagamento`
		"valor_estadia": g.valor_estadia,  # só o CT-e comum usa; no MDF-e, o contador confirma antes do piloto (spec #91)
		"doc_anterior": {"chave": g.cte_transportadora, "emitente": parte(doc.participante("Tomador"))}
		if doc.subcontratacao else None,  # fmt: skip
		"itens": [{
			"origem": i[0].origem, "destino": i[0].destino, "nfes": [n for c in i for n in c.nfes],
			"valor_frete": simplificado.soma(i, "valor_frete"), "valor_pedagio": simplificado.soma(i, "valor_pedagio"),
			"cte_transportadora": i[0].cte_transportadora if doc.subcontratacao else None,
		} for i in simplificado.itens(doc)] if doc.simplificado else None,  # fmt: skip
		"pagador": parte(simplificado.quem_paga(doc, g)),
		"so_estadia": doc.so_estadia, "cte_complementado": g.cte_complementado,
		**correcao.no_cte(doc),  # o CT-e que este substitui, se troca quem paga, e a observação (Ajuste SINIEF 09/07, cl. 17ª)
		"valor_carga": sum(c.valor_carga or 0 for c in grupos),
		"produto": doc.produto,
		"peso": sum(c.peso or 0 for c in grupos),
		"nfes": g.nfes,
		"declaracao": None if g.nfes else doc.declaracao,
		"rntrc": frappe.db.get_value(*dono, "rntrc"),
		"ctes": [c for local in descargas.values() for c in local["ctes"]],
		"percurso": doc.percurso_ate(grupo),
		"ciot": doc.ciot,
		"observacoes": doc.antt_aviso,  # o AvisoTransportador ou a contingência: impressão obrigatória (DCS PEF v1.2)
		"ciot_documento": doc.ciot_documento,
		"pagamento": {
			"nome": doc.pagamento_nome, "documento": doc.pagamento_documento, "pix": doc.pagamento_pix,
			"banco": doc.pagamento_banco, "agencia": doc.pagamento_agencia,
			"prazo": _prazo(doc, round(sum(c.valor_frete or 0 for c in grupos), 2)) if documento.tipo == "MDF-e" else None,
			"contratantes": _contratantes(doc, grupos) if documento.tipo == "MDF-e" else [],
		},  # fmt: skip
		"veiculo": _veiculo(veiculo, doc.repassada()),
		"reboques": [_veiculo(r, doc.repassada()) for r in doc.reboques_da_viagem()],  # veicReboque (spec #51, história 5)
		"condutor": {"nome": doc.condutor_nome, "cpf": doc.condutor_cpf},
		"responsavel_tecnico": responsavel_tecnico(),
		"seguro": {
			"responsavel": doc.seguro_responsavel,
			"documento_responsavel": emitente.cnpj if doc.seguro_responsavel == "1" else doc.seguro_documento,
			"seguradora": doc.seguradora, "cnpj_seguradora": doc.seguradora_cnpj, "apolice": doc.apolice,
			"averbacoes": doc.averbacoes(),
		},  # fmt: skip
		# shortcut: um dispositivo de vale-pedágio por Nota; o leiaute aceita vários, se alguém pedir.
		"vale_pedagio": {
			"fornecedor": doc.vale_pedagio_fornecedor, "pagador": doc.vale_pedagio_pagador,
			"comprovante": doc.vale_pedagio_comprovante, "valor": doc.vale_pedagio_valor,
			"categoria": doc.vale_pedagio_categoria,
		} if doc.vale_pedagio_fornecedor else None,  # fmt: skip
		"tipo_carga": doc.tipo_carga,
		"ncm": doc.ncm,
		"cep_carga": g.cep_carga,
		"cep_descarga": grupos[-1].cep_descarga,
	}


# --- apoio ---


def _contratantes(doc, grupos):
	"""O infContratante e o infPag de cada empresa que contratou entregas deste MDF-e (#117); vazio com um contratante só."""
	saida = []
	for c in doc.contratantes:
		dele = [g for g in grupos if g.tomador.documento == c.documento]
		if not dele:
			continue
		frete, pedagio = (round(sum(g.get(campo) or 0 for g in dele), 2) for campo in ("valor_frete", "valor_pedagio"))
		parcela = frappe._dict(vencimento=c.vencimento, valor=round((c.valor or 0) - (c.adiantamento or 0), 2))
		combinado = frappe._dict(pagamento_a_prazo=c.vencimento, valor_frete=c.valor, pagamento_adiantamento=c.adiantamento, parcelas=[parcela])
		pix = c.forma == "PIX"
		saida.append({
			"nome": c.nome, "documento": c.documento, "valor_frete": frete, "valor_pedagio": pedagio,
			"pix": doc.pagamento_pix if pix else None, "banco": None if pix else doc.pagamento_banco, "agencia": None if pix else doc.pagamento_agencia,
			"prazo": _prazo(combinado, round(frete + pedagio, 2)),
		})  # fmt: skip
	return saida


def _prazo(doc, contrato):
	"""Adiantamento e parcelas do frete a prazo no vContrato deste MDF-e (#55). Com um MDF-e por UF de descarga (#57),
	cada um leva a parte dele, na proporção do frete, e a última parcela fecha os centavos (MOC, F62, rejeição 738)."""
	if not doc.pagamento_a_prazo:
		return None
	fator = contrato / doc.valor_frete
	adiantamento = round((doc.pagamento_adiantamento or 0) * fator, 2)
	parcelas = [{"vencimento": p.vencimento, "valor": round(p.valor * fator, 2)} for p in doc.parcelas]
	parcelas[-1]["valor"] = round(contrato - adiantamento - sum(p["valor"] for p in parcelas[:-1]), 2)
	return {"adiantamento": adiantamento, "parcelas": parcelas}


def gravar_documento(documento, **valores):
	documento.update(valores)
	frappe.db.set_value("Documento da Nota", documento.name, valores, update_modified=False)
	if "situacao" in valores:
		por_referencia.documento_mudou(documento.parent)


def _voltar(doc):
	if not doc.autorizados("CT-e"):
		return "Pronta para emitir"
	return "Rejeitada" if doc.ctes_que_faltam() else SO_CTE  # faltando CT-e, a entrega dele ainda se corrige (#57 c)


def _conferir_placa_do_ciot(doc):
	"""O CIOT que a Empresa informou é de um caminhão; com outro, a Nota volta para ela (#88)."""
	from rota.emissor import preparada  # preparada importa emissao

	placa = doc.veiculo and frappe.db.get_value("Veiculo", doc.veiculo, "placa")
	if not (placa and doc.ciot_placa) or preparada.foi_ao_autorizador(doc):
		return
	if placa != doc.ciot_placa:
		motivo = _(OUTRO_CAMINHAO).format(formatos.placa(placa), doc.ciot, formatos.placa(doc.ciot_placa))
	elif doc.ciot_veiculos and ciot.combinacao(doc) != doc.ciot_veiculos:  # o reboque ou os eixos (#89 e)
		motivo = _(OUTRO_REBOQUE).format(_placas(ciot.combinacao(doc)), doc.ciot, _placas(doc.ciot_veiculos))
	else:
		return

	doc.db_set({"preparo": "Devolvida", "preparo_motivo": motivo})
	preparada.avisar_devolvida(doc)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a devolução fica, e a emissão não sai
	frappe.throw(_("Esta Nota voltou para a Empresa. {0}").format(doc.preparo_motivo))


def _placas(combinacao):
	pares = ((formatos.placa(p), eixos) for p, eixos in (v.split(":") for v in combinacao.split()))
	return ", ".join(f"{placa} ({eixos} eixos)" if eixos not in ("", "0") else placa for placa, eixos in pares)


def buscar_protocolo(documento):
	"""O protocolo do documento autorizado antes de ele ser guardado, pela consulta da chave, se o nProt for o mesmo.
	Só no worker (guarda.guardar): a consulta abre o A1."""
	try:
		resposta = adaptadores.adaptador(TIPOS[documento.tipo]["integracao"], documento.ambiente).consultar(documento.chave)
	except SemResposta:
		resposta = None
	if not resposta or resposta.protocolo != documento.protocolo or not resposta.xml:
		frappe.throw(_("O autorizador não devolveu o protocolo deste documento."))
	gravar_documento(documento, protocolo_xml=resposta.xml)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # fica mesmo se o armazenamento falhar, e a pessoa já baixa


def proc(documento):
	"""cteProc ou mdfeProc do documento autorizado, no XSD oficial. A NFS-e sai como a Sefin Nacional a devolveu:
	assinada por ela e já com a DPS dentro. Sem o protocolo, só avisa: a consulta abre o A1, que não se abre na
	requisição (ADR 0007), e quem busca é o job da guarda legal."""
	if not documento.protocolo_xml:
		frappe.throw(_("O app ainda está buscando o arquivo de {0} {1}. Tente de novo em alguns minutos.").format(documento.tipo, documento.numero))
	if documento.tipo == "NFS-e":
		return documento.protocolo_xml
	return dfe.proc(TIPOS[documento.tipo], documento.xml, documento.protocolo_xml)


def documento_autorizado(doc, tipo, chave=None):
	documento = next(iter(doc.autorizados(tipo, chave)), None)
	if not documento:
		frappe.throw(_("O {0} desta Nota ainda não foi autorizado.").format(tipo))
	return documento


def _aviso_rntrc(doc):
	"""O aviso do RNTRC só para o próprio TAC, na Nota dele; a Nota da frota usa o RNTRC da Empresa."""
	if doc.situacao not in EDITAVEL or doc.da_frota() or not doc.caminhoneiro:
		return None
	caminhoneiro = frappe.get_doc("Caminhoneiro", doc.caminhoneiro)
	if frappe.db.get_value("Pessoa", caminhoneiro.pessoa, "usuario") != frappe.session.user:
		return None
	return cadastro.aviso_rntrc(caminhoneiro)


def _meu_caminhoneiro():
	nome = papel_ativo.caminhoneiro()
	if not nome:
		frappe.throw(_("Faça o seu cadastro antes de criar uma Nota."), frappe.PermissionError)
	return nome
