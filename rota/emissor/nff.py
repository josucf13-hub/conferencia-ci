"""MDF-e fora do app (#65): a SVRS recusou a série do MDF-e do autônomo e o caminhoneiro faz o MDF-e na Nota
Fiscal Fácil (NFF).

MOC do MDF-e 3.00b, Regras de Validação (MOC Online da SEFAZ/PR, conferido em 24/12/2026): com CPF do
emitente, a série vai de 920 a 969 (F70, rejeição 233) e o tpEmit é 2 (F71, rejeição 234), com exceção só
para o Regime Especial da NFF; com infPAA, a série é a do vínculo, de 970 a 979 para CPF (912). As duas regras
não cabem juntas no MDF-e do PAA, e a pergunta está com a SVRS (docs/paa-cnta.md). Até a resposta, a Nota
fica em "só CT-e autorizado" e não manda outro MDF-e: na mesma série a SVRS recusaria igual.

E a Nota inteira na NFF: quem só tem CPF, com a CNTA fechada, monta a Nota aqui, copia os dados na ordem do aplicativo do
governo (Manual da NFF, Módulo Caminhoneiro, v1.0 de 05/2021, p. 19 a 23, dfe-portal.svrs.rs.gov.br/NFF/Documentos) e traz as
chaves de volta. O app não transmite: só o aplicativo da administração tributária e a página do portal nacional emitem pela
NFF (Ajuste SINIEF 37/19, cl. 3ª, § 1º).
"""

import frappe
from frappe import _
from frappe.utils import now_datetime
from lxml import etree

from rota.emissor import dfe, envio, simplificado
from rota.emissor.doctype.nota.nota import EDITAVEL
from rota.emissor.situacao import NA_NFF, SO_CTE, Codigo, Motivo
from rota.nucleo.documentos import so_digitos
from rota.nucleo.isolamento import NINGUEM
from rota.nucleo import auditoria, formatos

SERIE_RECUSADA = ("233", "234")  # F70 e F71
FORA_DO_APP = (
	"CT-e autorizado, MDF-e fora do app. A SEFAZ ainda não aceita a série do MDF-e pela CNTA: faça o MDF-e "
	"desta viagem na Nota Fiscal Fácil, com os dados desta Nota. Sem o MDF-e a carga não pode sair."
)
PASSOS = (
	"Abra a Nota Fiscal Fácil (NFF), o app gratuito do Fisco, e escolha emitir o MDF-e.",
	"Preencha com os dados abaixo. O CT-e desta viagem já está autorizado: use a chave dele.",
	"Emita e leve o DAMDFE na viagem. Sem o MDF-e a carga não pode sair.",
	"Leia aqui o código de barras do DAMDFE: com a chave, o app lembra de encerrar o MDF-e.",
	"Ao descarregar, encerre o MDF-e na NFF e toque em Já encerrei na NFF.",
)
# O que a NFF pede, lido do MDF-e que a SVRS recusou: é o que o app mandaria.
DADOS = (
	("Chave do CT-e", "infDoc/m:infMunDescarga/m:infCTe/m:chCTe"),
	("UF de início", "ide/m:UFIni"),
	("Município de carregamento", "ide/m:infMunCarrega/m:xMunCarrega"),
	("UFs do percurso", "ide/m:infPercurso/m:UFPer"),
	("UF de fim", "ide/m:UFFim"),
	("Município de descarregamento", "infDoc/m:infMunDescarga/m:xMunDescarga"),
	("CEP de carregamento", "prodPred/m:infLotacao/m:infLocalCarrega/m:CEP"),
	("CEP de descarregamento", "prodPred/m:infLotacao/m:infLocalDescarrega/m:CEP"),
	("Placa do caminhão", "infModal/m:rodo/m:veicTracao/m:placa"),
	("Placas dos reboques", "infModal/m:rodo/m:veicReboque/m:placa"),
	("RNTRC", "infModal/m:rodo/m:infANTT/m:RNTRC"),
	("CIOT", "infModal/m:rodo/m:infANTT/m:infCIOT/m:CIOT"),
	("Condutor", "infModal/m:rodo/m:veicTracao/m:condutor/m:xNome"),
	("CPF do condutor", "infModal/m:rodo/m:veicTracao/m:condutor/m:CPF"),
	("Produto predominante", "prodPred/m:xProd"),
	("NCM", "prodPred/m:NCM"),
	("Valor da carga", "tot/m:vCarga"),
	("Peso da carga (kg)", "tot/m:qCarga"),
	("Seguradora", "seg/m:infSeg/m:xSeg"),
	("CNPJ da seguradora", "seg/m:infSeg/m:CNPJ"),
	("Apólice", "seg/m:nApol"),
	("Averbação", "seg/m:nAver"),
)
# Só com CPF. Cancelar: Ajuste SINIEF 37/19, cl. 9ª. Aprovação do estado: cl. 1ª, § 1º.
PASSOS_DA_NOTA = (
	"Você precisa do RNTRC ativo, da conta gov.br e de internet. Se o aplicativo recusar o seu estado, pergunte na "
	"Secretaria da Fazenda como liberar.",
	"Abra a Nota Fiscal Fácil (NFF), o aplicativo do governo, e toque em +.",
	"Copie os dados abaixo, nesta ordem, e toque em Solicitar emissão. Saem o CT-e e o MDF-e.",
	"Volte aqui e guarde as chaves de 44 números do CT-e e do MDF-e. Com elas, o app lembra de encerrar o MDF-e.",
	"Para cancelar, use a NFF: só antes de sair com a carga e até 168 horas (7 dias) depois de emitir.",
)
# O aplicativo pede um lugar de carga e um de descarga por emissão (manual, p. 23).
POR_ENTREGA = (
	"Esta viagem tem {0} entregas, e o aplicativo faz uma de cada vez. Faça os passos 2 e 3 para cada entrega e guarde aqui "
	"todas as chaves."
)
POR_UF = "Esta viagem tem {0} MDF-e, um por estado de descarga. Faça todos, com os dados de cada um abaixo."
LINKS = (
	("Abrir no computador", "https://nff-emissor.svrs.rs.gov.br/"),
	("Baixar no Android", "https://play.google.com/store/apps/details?id=br.gov.rs.procergs.nff"),
	("Baixar no iPhone", "https://apps.apple.com/br/app/id1531717982"),
)
# Os mesmos nomes da tela (front/src/nota/campos.ts).
TIPO_CARGA = {"01": "Granel sólido", "02": "Granel líquido", "03": "Frigorificada", "05": "Carga geral", "06": "Neogranel"}
NS = {"m": "http://www.portalfiscal.inf.br/mdfe"}
LEMBRETE = (
	"O MDF-e {3} da viagem de {0} para {1} (placa {2}), feito na Nota Fiscal Fácil, pode estar aberto. Se já "
	"descarregou, encerre na NFF e toque em Já encerrei na NFF, na Nota do app. Enquanto ele estiver aberto, a "
	"SEFAZ pode recusar o próximo MDF-e desta placa.\nPara não receber este lembrete, desligue em Eu."
)
ABERTOS = (
	"Você tem {0} MDF-e feito na Nota Fiscal Fácil que o app não sabe se foi encerrado. Encerre na NFF e toque "
	"em Já encerrei na NFF, na Nota, antes de excluir a conta."
)


def fora_do_app(doc):
	"""A SVRS recusou a série do MDF-e desta Nota: o MDF-e sai na NFF, não no app."""
	return bool(_recusados(doc))


def recusado(doc, grupo):
	return any((d.grupo or None) == grupo for d in _recusados(doc))


def dados(doc, pendencias=()):
	"""Passo a passo e dados prontos para a NFF, ou None se nada desta Nota sai por lá. `inteira`: a Nota toda, não só o MDF-e."""
	if doc.situacao == NA_NFF or (doc.na_nff() and not pendencias):
		return {
			"inteira": True, "passos": [_(p) for p in PASSOS_DA_NOTA] + ([_(POR_ENTREGA).format(len(doc.entregas))] if len(doc.entregas) > 1 else []), "dados": _da_nota(doc),
			"links": [[_(texto), url] for texto, url in LINKS],
		}  # fmt: skip
	mdfes = _recusados(doc)
	if not mdfes:
		return None
	linhas = []
	for mdfe in mdfes:
		inf = etree.fromstring(mdfe.xml.encode()).find("m:infMDFe", NS)
		lidas = _linhas((rotulo, inf.xpath(f"m:{caminho}/text()", namespaces=NS)) for rotulo, caminho in DADOS)
		if len(mdfes) > 1:  # um MDF-e por UF de descarga
			lidas = [[_("MDF-e para {0}: {1}").format(mdfe.grupo.partition("/")[0], rotulo), lido, cru] for rotulo, lido, cru in lidas]
		linhas += lidas
	passos = [_(p) for p in PASSOS] + ([_(POR_UF).format(len(mdfes))] if len(mdfes) > 1 else [])
	return {"inteira": False, "links": [], "passos": passos, "dados": linhas, "mdfes": len(mdfes)}


def _linhas(lidos):
	"""[rótulo, o que se lê, o que se copia]: na NFF vai sem pontos, espaços nem R$, que ninguém provou que ela aceita."""
	return [
		[_(rotulo), ", ".join(_ler(rotulo, v) for v in valores), ", ".join(_cru(rotulo, v) for v in valores)]
		for rotulo, valores in ((r, [v for v in vs if v]) for r, vs in lidos) if valores
	]  # fmt: skip


def _ler(rotulo, valor):
	"""O valor no formato do Brasil, pelo rótulo."""
	formatar = {
		"Chave": formatos.chave, "CEP": formatos.cep, "Placa": formatos.placa, "Placas": formatos.placa, "CPF": formatos.documento,
		"CNPJ": formatos.documento, "Valor": formatos.reais, "Peso": formatos.numero, "Pix": formatos.pix,
	}.get(rotulo.split()[0], str)  # fmt: skip
	return formatar(valor)


def _cru(rotulo, valor):
	"""Como está guardado; o dinheiro e o peso com vírgula e sem milhar."""
	if rotulo.split()[0] not in ("Valor", "Peso"):
		return str(valor)
	return (f"{valor:.2f}" if isinstance(valor, int | float) else str(valor)).replace(".", ",")


# Com várias entregas, estas linhas vão uma vez por entrega: a NFF emite uma de cada vez.
SE_REPETEM = (  # os rótulos que saem uma vez por entrega
	"Chave da NF-e", "Peso da carga (kg)", "Contratante do serviço", "CPF ou CNPJ do contratante", "Local de carregamento",
	"Local de descarregamento", "Valor do frete",
)  # fmt: skip


def _da_nota(doc):
	"""Os dados da Nota na ordem em que o aplicativo pergunta. O CIOT vai no fim: o manual não mostra onde ele entra."""
	veiculo = frappe.db.get_value("Veiculo", doc.veiculo, "placa") if doc.veiculo else None
	contratante, documento = doc.pagador()
	varias = len(doc.entregas) > 1
	por_entrega = []
	for g in doc.grupos() if varias else ():
		paga = simplificado.quem_paga(doc, g) or {}
		linhas = _linhas((
			*(("Chave da NF-e", [chave]) for chave in g.nfes),
			("Peso da carga (kg)", [g.peso]),
			("Contratante do serviço", [paga.get("nome")]),
			("CPF ou CNPJ do contratante", [paga.get("documento")]),
			("Local de carregamento", [f"{g.origem['municipio']}, {g.origem['uf']}"]),
			("Local de descarregamento", [f"{g.destino['municipio']}, {g.destino['uf']}"]),
			("Valor do frete", [g.valor_frete]),
		))  # fmt: skip
		por_entrega += [[_("Entrega {0}: {1}").format(g.grupo, rotulo), lido, cru] for rotulo, lido, cru in linhas]
	lidos = (
		*(("Chave da NF-e", [n.chave]) for n in doc.nfes),
		("Peso da carga (kg)", [doc.peso]),
		("Tipo de carga", [TIPO_CARGA.get(doc.tipo_carga)]),
		("Produto", [doc.produto]),
		("Contratante do serviço", [contratante]),
		("CPF ou CNPJ do contratante", [documento]),
		("Motorista", [doc.condutor_nome]),
		("CPF do motorista", [doc.condutor_cpf]),
		("Placa do caminhão", [veiculo]),
		("Placas dos reboques", [frappe.db.get_value("Veiculo", r.reboque, "placa") for r in doc.reboques]),
		("Local de carregamento", [f"{doc.origem_municipio}, {doc.origem_uf}"]),
		("Local de descarregamento", [f"{doc.destino_municipio}, {doc.destino_uf}"]),
		("Valor do frete", [doc.valor_frete]),
		("Averbação", doc.averbacoes()),
		("Banco", [doc.pagamento_banco]),
		("Agência", [doc.pagamento_agencia]),
		("Pix", [doc.pagamento_pix]),
		("CIOT", [doc.ciot]),
	)
	return por_entrega + _linhas((rotulo, valores) for rotulo, valores in lidos if not (varias and rotulo in SE_REPETEM))


@frappe.whitelist(methods=["POST"])
def guardar_chaves(nota: str, cte: str, mdfe: str):
	"""Quem só tem CPF emitiu na NFF: as chaves dos CT-e e dos MDF-e ficam na Nota, que não muda mais."""
	from rota.emissor import emissao

	doc = frappe.get_doc("Nota", nota, for_update=True)
	doc.check_permission("write")
	if doc.tac_documento:
		doc.exigir_tac()
	if doc.situacao not in EDITAVEL or not doc.na_nff():
		frappe.throw(_("Esta Nota não é para fazer na Nota Fiscal Fácil."))
	if faltam := doc.pendencias():
		frappe.throw(_("Antes, informe: {0}.").format("; ".join(faltam)))
	ctes, mdfes = (list(dict.fromkeys(_so_as_chaves(texto))) for texto in (cte, mdfe))
	if not ctes or not all(dfe.chave_valida(c, "57") for c in ctes):
		frappe.throw(_("Confira a chave do CT-e: são 44 números, como aparecem na Nota Fiscal Fácil."))
	if len(ctes) < len(doc.entregas):  # uma emissão na NFF por entrega: com menos, uma delas viajaria sem CT-e
		frappe.throw(_("Esta Nota tem {0} entregas, e cada uma tem o CT-e dela. Você informou {1} chave(s) de CT-e.").format(len(doc.entregas), len(ctes)))
	if not mdfes or not all(dfe.chave_valida(c, "58") for c in mdfes):
		frappe.throw(_("Confira a chave do MDF-e: são 44 números, como aparecem na Nota Fiscal Fácil."))
	doc.db_set({"cte_nff_chaves": "\n".join(ctes), "mdfe_nff_chave": "\n".join(mdfes), "mdfe_nff_em": now_datetime()})
	auditoria.registrar("Nota feita na NFF", mudanca={"cte": ctes, "mdfe": mdfes}, documento=doc)
	envio.mudar_situacao(doc, NA_NFF)
	return emissao.ler(doc.name)


def _so_as_chaves(texto):
	"""As chaves coladas: uma por linha, ou uma só com espaços a cada 4 números, como o DACTE mostra."""
	digitos = so_digitos(texto) or ""
	return [digitos[i : i + 44] for i in range(0, len(digitos), 44)]


@frappe.whitelist(methods=["POST"])
def guardar_mdfe(nota: str, chave: str):
	"""A chave do MDF-e que o caminhoneiro fez na NFF, lida no DAMDFE ou digitada; com vários, todas juntas."""
	from rota.emissor import emissao

	doc = _nota(nota)
	chaves = list(dict.fromkeys(_so_as_chaves(chave)))
	if not chaves or not all(dfe.chave_valida(c, "58") for c in chaves):
		frappe.throw(_("Esta não é a chave de um MDF-e. Leia o código de barras do DAMDFE feito na NFF."))
	if len(chaves) != (feitos := len(_recusados(doc))):
		frappe.throw(_("Esta viagem tem {0} MDF-e, e a quantidade de chaves é {1}. Guarde todas juntas.").format(feitos, len(chaves)))
	chave = "\n".join(chaves)
	# shortcut: não confere o CPF do emitente dentro da chave; conferir quando o leiaute da chave for lido na fonte.
	doc.db_set({"mdfe_nff_chave": chave, "mdfe_nff_em": now_datetime()})
	auditoria.registrar("MDF-e da NFF guardado", mudanca={"chave": chave}, documento=doc)
	return emissao.ler(doc.name)


@frappe.whitelist(methods=["POST"])
def encerrei(nota: str):
	"""O caminhoneiro encerrou o MDF-e na NFF: o app para de lembrar e a Nota termina."""
	from rota.emissor import emissao

	doc = _nota(nota, tambem=NA_NFF)
	if not doc.mdfe_nff_chave:
		frappe.throw(_("Leia antes o código de barras do DAMDFE feito na NFF."))
	if abertos_no_app := doc.autorizados("MDF-e"):
		ufs = ", ".join((d.grupo or doc.destino_uf).partition("/")[0] for d in abertos_no_app)
		frappe.throw(_("Falta encerrar aqui no app o MDF-e da descarga em {0}. Toque em Descarreguei.").format(ufs))
	auditoria.registrar("MDF-e da NFF encerrado", mudanca={"chave": doc.mdfe_nff_chave}, documento=doc)
	envio.mudar_situacao(doc, "Encerrada", Motivo(_("MDF-e encerrado na Nota Fiscal Fácil."), Codigo.REGISTRADO))
	return emissao.ler(doc.name)


@frappe.whitelist(methods=["POST"])
def refazer(nota: str):
	"""A chave guardada está errada, ou a pessoa cancelou na NFF: as chaves saem da Nota, e ela volta a esperar as certas. A
	feita inteira na NFF volta a abrir para mudar; a que só tinha o MDF-e por lá segue com o CT-e do app."""
	from rota.emissor import emissao

	doc = _nota(nota, tambem=NA_NFF)
	if not doc.mdfe_nff_chave:
		frappe.throw(_("Esta Nota não tem chave da Nota Fiscal Fácil guardada."))
	auditoria.registrar("Chaves da NFF tiradas da Nota", mudanca={"cte": doc.cte_nff_chaves, "mdfe": doc.mdfe_nff_chave}, documento=doc)
	doc.db_set({"cte_nff_chaves": None, "mdfe_nff_chave": None, "mdfe_nff_em": None})
	if doc.situacao == NA_NFF:
		envio.mudar_situacao(doc, "Rascunho")
		frappe.get_doc("Nota", doc.name).frota_do_cadastro()  # completa, volta a Pronta para emitir; sem o caminhão, pede outro
	return emissao.ler(doc.name)


def abertos(emitentes):
	"""MDF-e feitos na NFF, com a chave guardada, que o caminhoneiro ainda não disse que encerrou."""
	return frappe.db.count(
		"Nota", {"emitente": ["in", [*emitentes, NINGUEM]], "mdfe_nff_chave": ["is", "set"], "situacao": ["in", [SO_CTE, NA_NFF]]}
	)


def _recusados(doc):
	return [d for d in doc.documentos if d.tipo == "MDF-e" and d.situacao == "Rejeitado" and d.cstat in SERIE_RECUSADA]


def _nota(nota, tambem=None):
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("write")
	if doc.tac_documento:
		doc.exigir_tac(emitir=False)
	if tambem and doc.situacao == tambem:
		return doc
	if doc.situacao != SO_CTE or not fora_do_app(doc):
		frappe.throw(_("Esta Nota não tem MDF-e para fazer na Nota Fiscal Fácil."))
	return doc
