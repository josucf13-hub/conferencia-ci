"""XML do CT-e 4.00 (modal rodoviário) e do MDF-e 3.00 a partir de um dicionário com os dados da Nota (#55).

Funções puras: não leem o banco. Quem chama (emissao.py) junta Nota, Emitente, Caminhoneiro e Veículo
num dicionário (formato em `pesquisa/nota-emissao.md`), pede o XML sem assinatura, assina e valida
contra os XSD oficiais de rota/emissor/xsd/. O modal (`rodo`) é `any` no leiaute principal, por isso é
validado à parte com o XSD do modal.
"""

import random
import re
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from lxml import etree

from rota.emissor.montador import Montador
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo.documentos import cnpj_valido, cpf_valido, so_documento

BRASILIA = ZoneInfo("America/Sao_Paulo")
NS_CTE = "http://www.portalfiscal.inf.br/cte"
NS_MDFE = "http://www.portalfiscal.inf.br/mdfe"
SOMA_IBS_CBS = date(2027, 3, 1)  # NT CT-e 2027.001, seção 6: antes disso o vTotDFe não soma o IBS e a CBS
# O que muda por tipo de documento fica só aqui (e no nfse.DPS); emissao.TIPOS liga o tipo da Nota a cada um.
# "moc": os textos do MOC Online (CT-e 4.00 e MDF-e 3.00b, conferidos em 23/12/2026) que o simulador responde.
CTE = {
	"modelo": "57",
	"esquema": "cte-nt2026005-sn-1.01/cte_v4.00.xsd",
	"modal": "cte-nt2026005-sn-1.01/cteModalRodoviario_v4.00.xsd",
	"proc": "cte-nt2026005-sn-1.01/procCTe_v4.00.xsd",
	"simplificado": {
		"esquema": "cte-nt2026005-sn-1.01/cteSimp_v4.00.xsd",
		"proc": "cte-nt2026005-sn-1.01/procCTeSimp_v4.00.xsd",
	},
	"proc_evento": "cte-nt2026005-sn-1.01/procEventoCTe_v4.00.xsd",
	"ns": NS_CTE,
	"prefixo": "CTe",
	"versao": "4.00",
	"pacote": "cte-nt2026005-sn-1.01",
	"integracao": "autorizador_cte",
	"serie": "serie_cte",
	"ultimo_numero": "ultimo_numero_cte",
	"pdf": "DACTE",
	"moc": {
		"autorizado": "Autorizado o Uso do CTe",
		"nao_consta": "Rejeição: CTe não consta na base de dados da SEFAZ",
		"duplicidade": ("539", "Rejeição: Duplicidade de CTe, com diferença na Chave de Acesso"),
		"evento": "Evento registrado e vinculado ao CTe",
		# A recusa simulada de cada evento (#60), por tpEvento, sem os complementos entre colchetes do MOC.
		"rejeicao_evento": {
			"110111": ("220", "Rejeição: CTe autorizado há mais de 7 dias (168 horas)"),
			"110110": ("681", "Rejeição: Informação não pode ser alterada por carta de correção"),
			"110190": ("920", "Rejeição: Não é permitido mais de um Insucesso de entrega para CTe (exceto CTe Globalizado)"),
			"110191": ("866", "Rejeição: Protocolo do evento a ser cancelado não existe, não está associado ao CTe ou já está cancelado"),
		},
	},
}
MDFE = {
	"modelo": "58",
	"esquema": "mdfe-300b-nt2025001-1.04/mdfe_v3.00.xsd",
	"modal": "mdfe-300b-nt2025001-1.04/mdfeModalRodoviario_v3.00.xsd",
	"proc": "mdfe-300b-nt2025001-1.04/procMDFe_v3.00.xsd",
	"proc_evento": "mdfe-300b-nt2025001-1.04/procEventoMDFe_v3.00.xsd",
	"ns": NS_MDFE,
	"prefixo": "MDFe",
	"versao": "3.00",
	"pacote": "mdfe-300b-nt2025001-1.04",
	"integracao": "autorizador_mdfe",
	"serie": "serie_mdfe",
	"ultimo_numero": "ultimo_numero_mdfe",
	"pdf": "DAMDFE",
	"moc": {
		"autorizado": "Autorizado o Uso do MDF-e.",
		"nao_consta": "Rejeição: MDF-e não consta na base de dados da SEFAZ.",
		"duplicidade": (
			"611", "Rejeição: Existe MDFe não encerrado para esta placa, tipo de emitente e UF descarregamento"
		),
		"evento": "Evento armazenado e vinculado ao respectivo MDF-e.",
		"rejeicao_evento": {
			"110111": ("220", "Rejeição: MDF-e autorizado há mais de 24 horas."),
			"110112": ("609", "Rejeição: MDF-e já está encerrado na base de dados da SEFAZ"),
			"110114": ("609", "Rejeição: MDF-e já está encerrado na base de dados da SEFAZ"),
		},
	},
}
VERSAO_PROCESSO = "NF Caminhoneiro 1.0"  # a marca, no que cabe: até 20 letras no XSD
# Razão social de remetente, expedidor, recebedor e destinatário na homologação (MOC CT-e, regras 646 a 649).
NOME_HOMOLOGACAO = "CTE EMITIDO EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
UF_IBGE = {
	"RO": "11", "AC": "12", "AM": "13", "RR": "14", "PA": "15", "AP": "16", "TO": "17", "MA": "21",
	"PI": "22", "CE": "23", "RN": "24", "PB": "25", "PE": "26", "AL": "27", "SE": "28", "BA": "29",
	"MG": "31", "ES": "32", "RJ": "33", "SP": "35", "PR": "41", "SC": "42", "RS": "43", "MS": "50",
	"MT": "51", "GO": "52", "DF": "53",
}  # fmt: skip
# UFs que fazem divisa, pelo mapa político (o MOC não publica a tabela). O percurso do MDF-e vai na ordem
# origem e destino (regra F90, rejeição 663): cada UF seguida da rota faz divisa com a anterior (#57).
_DIVISAS = {
	"AC": "AM RO", "AL": "BA PE SE", "AM": "AC MT PA RO RR", "AP": "PA", "BA": "AL ES GO MG PE PI SE TO",
	"CE": "PB PE PI RN", "DF": "GO MG", "ES": "BA MG RJ", "GO": "BA DF MG MS MT TO", "MA": "PA PI TO",
	"MG": "BA DF ES GO MS RJ SP", "MS": "GO MG MT PR SP", "MT": "AM GO MS PA RO TO", "PA": "AM AP MA MT RR TO",
	"PB": "CE PE RN", "PE": "AL BA CE PB PI", "PI": "BA CE MA PE TO", "PR": "MS SC SP", "RJ": "ES MG SP",
	"RN": "CE PB", "RO": "AC AM MT", "RR": "AM PA", "RS": "SC", "SC": "PR RS", "SE": "AL BA",
	"SP": "MG MS PR RJ", "TO": "BA GO MA MT PA PI",
}  # fmt: skip
DIVISAS = {uf: set(vizinhas.split()) for uf, vizinhas in _DIVISAS.items()}


def sem_divisa(rota):
	"""O primeiro par seguido da rota (lista de UFs) que não faz divisa, ou None."""
	return next(((a, b) for a, b in zip(rota, rota[1:]) if a != b and b not in DIVISAS.get(a, ())), None)


def menor_percurso(origem, destino):
	"""As UFs entre a origem e o destino pelo caminho com menos estados (busca em largura nas divisas).
	shortcut: é a menor rota no mapa, não a estrada; a pessoa corrige na tela quando o caminhão passa por outra."""
	anterior, fila = {origem: None}, [origem]
	for uf in fila:  # a fila cresce durante o laço
		for vizinha in sorted(DIVISAS.get(uf, ())):
			if vizinha not in anterior:
				anterior[vizinha] = uf
				fila.append(vizinha)
	caminho, uf = [], anterior.get(destino)
	while uf and uf != origem:
		caminho.append(uf)
		uf = anterior[uf]
	return caminho[::-1] if destino in anterior else []


def digito(base):
	"""Dígito verificador da chave (módulo 11, pesos 2 a 9 da direita; resto 0 ou 1 dá 0).
	`ord(c) - 48` vale também para o CNPJ alfanumérico."""
	soma = sum((ord(c) - 48) * (2 + i % 8) for i, c in enumerate(reversed(base)))
	resto = soma % 11
	return "0" if resto < 2 else str(11 - resto)


def chave(uf, emissao, cnpj, modelo, serie, numero, codigo, tp_emis=1):
	base = f"{UF_IBGE[uf]}{emissao:%y%m}{cnpj:0>14}{modelo}{int(serie):03d}{int(numero):09d}{tp_emis}{int(codigo):08d}"
	return base + digito(base)


def chave_valida(chave, modelo):
	"""44 posições, do modelo (55 NF-e, 57 CT-e, 58 MDF-e) e com cada parte possível: a SEFAZ confere todas (MOC do CT-e, regras
	G040 e G065; do MDF-e, F30, F37 e F45)."""
	if not re.fullmatch(r"\d{6}[0-9A-Z]{14}\d{24}", chave or "") or chave[20:22] != modelo or digito(chave[:43]) != chave[43]:
		return False
	de_quem, ano = chave[6:20], 2000 + int(chave[2:4])
	return (
		chave[:2] in UF_IBGE.values() and 2005 <= ano <= datetime.now(BRASILIA).year and 1 <= int(chave[4:6]) <= 12
		and (cnpj_valido(de_quem) or (de_quem.startswith("000") and cpf_valido(de_quem[3:])))
		and int(chave[25:34]) > 0 and chave[34] != "0"
	)  # fmt: skip


def meses_da_chave(chave):
	"""Quantos meses faz que o documento da chave saiu. A SEFAZ recusa mais de 6 (MOC do CT-e, G040a, G065a, G021 e G028)."""
	hoje = datetime.now(BRASILIA)
	return (hoje.year - 2000 - int(chave[2:4])) * 12 + hoje.month - int(chave[4:6])


def novo_codigo(numero):
	"""Código numérico da chave (cCT, cMDF): aleatório e diferente do número do documento."""
	while (codigo := random.randint(1, 99_999_999)) == int(numero):
		pass
	return codigo


def _valor(v):
	return format(Decimal(str(v or 0)), ".2f")


def _quantidade(v):
	return format(Decimal(str(v or 0)), ".4f")


def _data_hora(momento):
	texto = momento.isoformat(timespec="seconds")
	return texto if momento.tzinfo else texto + "-03:00"


def _limpo(numero):
	return "".join(c for c in str(numero or "") if c.isalnum()).upper()


def _documento(e, pai, numero, tag_cnpj="CNPJ"):
	numero = _limpo(numero)
	e(pai, "CPF" if len(numero) == 11 else tag_cnpj, numero)


def _endereco(e, pai, tag, end):
	el = e(pai, tag)
	e(el, "xLgr", end["logradouro"])
	e(el, "nro", end.get("numero") or "S/N")
	e(el, "xCpl", end.get("complemento") or "")
	e(el, "xBairro", end["bairro"])
	e(el, "cMun", end["cod_mun"])
	e(el, "xMun", end["municipio"])
	e(el, "CEP", end.get("cep") or "")
	e(el, "UF", end["uf"])
	return el


def _parte(e, pai, tag, tag_endereco, parte):
	el = e(pai, tag)
	_documento(e, el, parte["documento"])
	e(el, "IE", parte.get("ie") or "")
	e(el, "xNome", parte["nome"])
	_endereco(e, el, tag_endereco, parte)
	return el


def _emitente(e, pai, emit, com_crt):
	el = e(pai, "emit")
	_documento(e, el, emit["cnpj"])  # CPF no TAC do PAA
	e(el, "IE", emit.get("ie") or "")
	e(el, "xNome", emit["nome"])
	_endereco(e, el, "enderEmit", emit["endereco"])
	if com_crt:
		e(el, "CRT", emit["crt"])
	return el


def montar_cte(d):
	"""(chave, elemento CTe sem assinatura). `d` no formato de pesquisa/nota-emissao.md. Com `itens`, sai o CTeSimp."""
	if d.get("itens"):
		return _montar_simplificado(d)
	substituido, complementado = d.get("cte_substituido"), d.get("cte_complementado")
	# 1: complemento de valores; 3: substituição
	e, chave_, raiz, inf, ide = _abrir_cte(d, "CTe", "1" if complementado else "3" if substituido else "0")
	for ponta, local in (("Ini", d["origem"]), ("Fim", d["destino"])):
		e(ide, f"cMun{ponta}", local["cod_mun"])
		e(ide, f"xMun{ponta}", local["municipio"])
		e(ide, f"UF{ponta}", local["uf"])
	e(ide, "retira", "1")
	e(ide, "indIEToma", d["ind_ie_toma"])
	if str(d["toma"]) == "4":
		toma = e(ide, "toma4")
		e(toma, "toma", "4")
		_documento(e, toma, d["tomador"]["documento"])
		e(toma, "IE", d["tomador"].get("ie") or "")
		e(toma, "xNome", d["tomador"]["nome"])
		_endereco(e, toma, "enderToma", d["tomador"])
	else:
		e(e(ide, "toma3"), "toma", d["toma"])

	_obs_e_emitente(e, inf, d)
	for tag, tag_endereco, parte in (
		("rem", "enderReme", d["remetente"]), ("exped", "enderExped", d.get("expedidor")), ("receb", "enderReceb", d.get("recebedor")),
		("dest", "enderDest", d["destinatario"]),
	):  # fmt: skip
		if not parte:
			continue
		_parte(e, inf, tag, tag_endereco, {**parte, "nome": NOME_HOMOLOGACAO} if d["ambiente"] == 2 else parte)

	_prestacao(e, e(inf, "vPrest"), "vTPrest", d)
	imp = e(inf, "imp")
	_icms(e, imp, d)
	if d.get("ibscbs"):
		_grupo(e, e(imp, "IBSCBS"), d["ibscbs"])
		e(imp, "vTotDFe", _total_do_dfe(d))  # obrigatório com o IBSCBS (rejeição 360)

	if complementado:
		e(e(inf, "infCteComp"), "chCTe", complementado)
	else:
		_normal(e, inf, d)
	return _fechar_cte(e, raiz, inf, d, chave_)


def _montar_simplificado(d):
	"""O CTeSimp (Ajuste SINIEF 09/07, cl. 3ª-B): um tomador, e um `det` por entrega, sem remetente nem destinatário (§ 2º)."""
	# 5: normal; 6: substituição. Não existe complementar (§ 3º)
	e, chave_, raiz, inf, ide = _abrir_cte(d, "CTeSimp", "6" if d.get("cte_substituido") else "5")
	e(ide, "UFIni", d["origem"]["uf"])
	e(ide, "UFFim", d["destino"]["uf"])
	e(ide, "retira", "1")

	_obs_e_emitente(e, inf, d)
	pagador = {**d["pagador"], "nome": NOME_HOMOLOGACAO} if d["ambiente"] == 2 else d["pagador"]  # regra G002, 938
	toma = e(inf, "toma")
	e(toma, "toma", d["toma"])
	e(toma, "indIEToma", d["ind_ie_toma"])
	_documento(e, toma, pagador["documento"])
	e(toma, "IE", pagador.get("ie") or "")
	e(toma, "xNome", pagador["nome"])
	_endereco(e, toma, "enderToma", pagador)

	_carga(e, inf, d, "02")  # 02: peso bruto da NF-e, na tabela do CTeSimp
	impostos = d.get("ibscbs_dos_itens") or [None] * len(d["itens"])
	for n, (item, ibscbs) in enumerate(zip(d["itens"], impostos, strict=True), 1):
		det = e(inf, "det", nItem=str(n))
		for ponta, local in (("Ini", item["origem"]), ("Fim", item["destino"])):
			e(det, f"cMun{ponta}", local["cod_mun"])
			e(det, f"xMun{ponta}", local["municipio"])
		_prestacao(e, det, "vPrest", item)
		if ibscbs:
			_grupo(e, e(det, "IBSCBS"), ibscbs)
		if item.get("cte_transportadora"):  # subcontratação e redespacho levam o CT-e de quem contratou (G016, 942)
			anterior = e(det, "infDocAnt")
			e(anterior, "chCTe", item["cte_transportadora"])
			e(anterior, "tpPrest", "1")  # 1: a prestação toda, e não parte das NF-e dele
		else:
			for nfe in item["nfes"]:
				e(e(det, "infNFe"), "chNFe", nfe)
	_modal(e, inf, d)
	_substituicao(e, inf, d)
	_icms(e, e(inf, "imp"), d)

	total = e(inf, "total")
	prestacao = _valor(sum(valor for _nome, valor in _partes(d)))
	e(total, "vTPrest", prestacao)
	e(total, "vTRec", prestacao)
	if d.get("ibscbs_total"):
		_grupo(e, e(total, "IBSCBSTot"), d["ibscbs_total"])
		e(total, "vTotDFe", _total_do_dfe(d))
	return _fechar_cte(e, raiz, inf, d, chave_)


def _abrir_cte(d, tag, finalidade):
	"""A raiz e o ide, até o tpServ: igual no CT-e e no CT-e Simplificado."""
	e = Montador(NS_CTE)
	emit = d["emitente"]
	chave_ = chave(emit["endereco"]["uf"], d["emissao"], emit["cnpj"], "57", d["serie"], d["numero"], d["codigo"])
	raiz = e.raiz(tag)
	inf = e(raiz, "infCte", versao="4.00", Id=f"CTe{chave_}")

	ide = e(inf, "ide")
	e(ide, "cUF", UF_IBGE[emit["endereco"]["uf"]])
	e(ide, "cCT", f"{int(d['codigo']):08d}")
	e(ide, "CFOP", d["cfop"])
	e(ide, "natOp", d.get("natureza") or "PRESTACAO DE SERVICO DE TRANSPORTE")
	e(ide, "mod", "57")
	e(ide, "serie", int(d["serie"]))
	e(ide, "nCT", int(d["numero"]))
	e(ide, "dhEmi", _data_hora(d["emissao"]))
	e(ide, "tpImp", "1")
	e(ide, "tpEmis", "1")
	e(ide, "cDV", chave_[-1])
	e(ide, "tpAmb", d["ambiente"])
	e(ide, "tpCTe", finalidade)
	e(ide, "procEmi", "4" if d.get("paa") else "0")  # 4: pelo PAA, com infPAA (regras 910 e 911)
	e(ide, "verProc", VERSAO_PROCESSO)
	e(ide, "cMunEnv", emit["endereco"]["cod_mun"])
	e(ide, "xMunEnv", emit["endereco"]["municipio"])
	e(ide, "UFEnv", emit["endereco"]["uf"])
	e(ide, "modal", "01")
	e(ide, "tpServ", _servico(d))
	return e, chave_, raiz, inf, ide


def _obs_e_emitente(e, inf, d):
	if d.get("observacao"):
		e(e(inf, "compl"), "xObs", d["observacao"])
	el = _emitente(e, inf, d["emitente"], com_crt=True)
	if d.get("tp_regime_ibscbs"):
		e(el, "tpRegimeIBSCBS", d["tp_regime_ibscbs"])  # Simples com regime regular do IBS e da CBS (#58)


def _icms(e, imp, d):
	_grupo(e, e(imp, "ICMS"), d["icms"])  # tributos.do_cte (#58)
	if d.get("partilha"):
		_grupo(e, e(imp, "ICMSUFFim"), d["partilha"])


def _fechar_cte(e, raiz, inf, d, chave_):
	_resp_tecnico(e, inf, d)
	supl = e(raiz, "infCTeSupl")
	e(supl, "qrCodCTe", f"{d['url_qrcode']}?chCTe={chave_}&tpAmb={d['ambiente']}")
	return chave_, raiz


def _partes(d):
	"""As parcelas do vTPrest."""
	partes = (("FRETE", d["valor_frete"]), ("ESTADIA", d.get("valor_estadia")), ("PEDAGIO", d.get("valor_pedagio")))
	return [(nome, Decimal(str(valor or 0))) for nome, valor in partes]


def _prestacao(e, prest, tag, d):
	"""O valor inteiro e, com mais que o frete, cada parcela: na Nota ou no item do Simplificado."""
	partes = _partes(d)
	total = _valor(sum(valor for _nome, valor in partes))
	e(prest, tag, total)
	e(prest, "vRec", total)
	for nome, valor in partes if any(valor for _nome, valor in partes[1:]) else ():
		if not valor:
			continue
		comp = e(prest, "Comp")
		e(comp, "xNome", nome)
		e(comp, "vComp", _valor(valor))


def _total_do_dfe(d):
	"""vTPrest + vIBS + vCBS (MOC do CT-e, rejeição 365)."""
	total = sum(valor for _nome, valor in _partes(d))
	valores = d["ibscbs"].get("gIBSCBS")
	if valores and d["emissao"].date() >= SOMA_IBS_CBS:
		total += Decimal(valores["vIBS"]) + Decimal(valores["gCBS"]["vCBS"])
	return _valor(total)


def _servico(d):
	"""tpServ: 0 normal; ligado ao CT-e de quem contratou, 1 subcontratação (o trajeto todo), 2 redespacho (um trecho) e 3 redespacho
	intermediário, com Expedidor e Recebedor (Convênio SINIEF 06/89, art. 58-A, §§ 2º e 3º; Ajuste SINIEF 09/07, cl. 3ª)."""
	if not d.get("doc_anterior"):
		return "0"
	return str(1 + bool(d.get("expedidor") or d.get("recebedor")) + bool(d.get("expedidor") and d.get("recebedor")))


def _normal(e, inf, d):
	"""infCTeNorm: a carga, os documentos dela e o modal."""
	norm = e(inf, "infCTeNorm")
	_carga(e, norm, d, "PESO BRUTO")
	if _servico(d) != "3":  # o intermediário não leva os documentos da carga (MOC do CT-e, regra G037, 694)
		doc = e(norm, "infDoc")
		for nfe in d["nfes"]:
			e(e(doc, "infNFe"), "chave", nfe)
		if not d["nfes"]:  # carga sem NF-e, como uma mudança: declaração (#56)
			outros = e(doc, "infOutros")
			e(outros, "tpDoc", "00")
			e(outros, "descOutros", d["declaracao"])
			e(outros, "vDocFisc", _valor(d["valor_carga"]))
	if d.get("doc_anterior"):
		_doc_anterior(e, norm, d["doc_anterior"])
	_modal(e, norm, d)
	_substituicao(e, norm, d)


def _carga(e, pai, d, medida):
	carga = e(pai, "infCarga")
	e(carga, "vCarga", _valor(d["valor_carga"]))
	e(carga, "proPred", d["produto"])
	q = e(carga, "infQ")
	e(q, "cUnid", "01")  # 01 = KG
	e(q, "tpMed", medida)
	e(q, "qCarga", _quantidade(d["peso"]))


def _modal(e, pai, d):
	modal = e(pai, "infModal", versaoModal="4.00")
	rodo = etree.SubElement(modal, f"{{{NS_CTE}}}rodo")
	e(rodo, "RNTRC", d["rntrc"])


def _substituicao(e, pai, d):
	if d.get("cte_substituido"):
		sub = e(pai, "infCteSub")
		e(sub, "chCte", d["cte_substituido"])
		if d.get("altera_tomador"):
			e(sub, "indAlteraToma", "1")


def _doc_anterior(e, norm, anterior):
	"""docAnt da subcontratação: o CT-e da transportadora que contratou, emitido por ela."""
	emi = e(e(norm, "docAnt"), "emiDocAnt")
	parte = anterior["emitente"]
	_documento(e, emi, parte["documento"])
	if parte.get("ie"):
		e(emi, "IE", parte["ie"])
		e(emi, "UF", parte["uf"])
	e(emi, "xNome", parte["nome"])
	e(e(e(emi, "idDocAnt"), "idDocAntEle"), "chCTe", anterior["chave"])


def _grupo(e, pai, campos):
	"""{tag: valor ou {subgrupo}} na ordem do dicionário, que já é a do leiaute; None fica de fora."""
	for tag, valor in campos.items():
		if isinstance(valor, dict):
			_grupo(e, e(pai, tag), valor)
		elif valor is not None:
			e(pai, tag, valor)


def _resp_tecnico(e, inf, d):
	resp = d.get("responsavel_tecnico")
	if not resp:
		return
	el = e(inf, "infRespTec")
	e(el, "CNPJ", resp["cnpj"])
	e(el, "xContato", resp["contato"])
	e(el, "email", resp["email"])
	e(el, "fone", resp["fone"])


def montar_mdfe(d):
	"""(chave, elemento MDFe sem assinatura). `d["ctes"]` traz as chaves dos CT-e autorizados."""
	e = Montador(NS_MDFE)
	emit = d["emitente"]
	chave_ = chave(emit["endereco"]["uf"], d["emissao"], emit["cnpj"], "58", d["serie"], d["numero"], d["codigo"])
	raiz = e.raiz("MDFe")
	inf = e(raiz, "infMDFe", versao="3.00", Id=f"MDFe{chave_}")

	ide = e(inf, "ide")
	e(ide, "cUF", UF_IBGE[emit["endereco"]["uf"]])
	e(ide, "tpAmb", d["ambiente"])
	e(ide, "tpEmit", "1")  # prestador de serviço de transporte (emite CT-e)
	terceiro = _terceiro(d["veiculo"], emit)
	if terceiro:  # só com veículo de terceiro (F20): CPF é TAC (F18), CNPJ é ETC ou CTC (F19)
		# shortcut: CNPJ sai sempre como ETC; a cooperativa (3, CTC) pede um campo no Veículo. A F19 aceita os dois.
		e(ide, "tpTransp", "2" if len(_limpo(terceiro["documento"])) == 11 else "1")
	e(ide, "mod", "58")
	e(ide, "serie", int(d["serie"]))
	e(ide, "nMDF", int(d["numero"]))
	e(ide, "cMDF", f"{int(d['codigo']):08d}")
	e(ide, "cDV", chave_[-1])
	e(ide, "modal", "1")
	e(ide, "dhEmi", _data_hora(d["emissao"]))
	e(ide, "tpEmis", "1")
	e(ide, "procEmi", "4" if d.get("paa") else "0")  # 4: pelo PAA, com infPAA (regras 910 e 911)
	e(ide, "verProc", VERSAO_PROCESSO)
	e(ide, "UFIni", d["origem"]["uf"])
	e(ide, "UFFim", d["destino"]["uf"])
	for local in d.get("carregamentos") or [d["origem"]]:  # todos da UFIni (regra F08, rejeição 456)
		carrega = e(ide, "infMunCarrega")
		e(carrega, "cMunCarrega", local["cod_mun"])
		e(carrega, "xMunCarrega", local["municipio"])
	for uf in d.get("percurso") or []:
		e(e(ide, "infPercurso"), "UFPer", uf)

	_emitente(e, inf, emit, com_crt=False)

	modal = e(inf, "infModal", versaoModal="3.00")
	modal.append(_rodo_mdfe(d))

	doc = e(inf, "infDoc")
	descargas = d.get("descargas") or [{**d["destino"], "ctes": d["ctes"]}]
	for local in descargas:  # todos da UFFim: um MDF-e por UF de descarregamento (Ajuste SINIEF 21/10, cl. 3ª, § 2º)
		descarga = e(doc, "infMunDescarga")
		e(descarga, "cMunDescarga", local["cod_mun"])
		e(descarga, "xMunDescarga", local["municipio"])
		for cte in local["ctes"]:
			inf_cte = e(descarga, "infCTe")
			e(inf_cte, "chCTe", cte)
			if local.get("parcial"):  # só no CT-e Simplificado (F36a, 524): as NF-e dele que descem aqui, ou que já estão no caminhão
				e(inf_cte, "indPrestacaoParcial", "1")
				for nfe in local["parcial"]:
					e(e(inf_cte, "infNFePrestParcial"), "chNFe", nfe)
	ctes = [c for local in descargas for c in local["ctes"]]

	s = d["seguro"]
	seg = e(inf, "seg")
	resp = e(seg, "infResp")
	e(resp, "respSeg", s["responsavel"])
	_documento(e, resp, s["documento_responsavel"])
	info = e(seg, "infSeg")
	e(info, "xSeg", s["seguradora"])
	e(info, "CNPJ", s["cnpj_seguradora"])
	e(seg, "nApol", s["apolice"])
	for averbacao in s["averbacoes"]:
		e(seg, "nAver", averbacao)

	prod = e(inf, "prodPred")
	e(prod, "tpCarga", d["tipo_carga"])
	e(prod, "xProd", d["produto"])
	e(prod, "NCM", d.get("ncm") or "")
	if len(ctes) == 1:  # "somente quando MDF-e for de carga lotação" (XSD); a F55 pede com um DF-e só
		lotacao = e(prod, "infLotacao")
		e(e(lotacao, "infLocalCarrega"), "CEP", d["cep_carga"])
		e(e(lotacao, "infLocalDescarrega"), "CEP", d["cep_descarga"])

	tot = e(inf, "tot")
	e(tot, "qCTe", len(ctes))
	e(tot, "vCarga", _valor(d["valor_carga"]))
	e(tot, "cUnid", "01")  # 01 = KG
	e(tot, "qCarga", _quantidade(d["peso"]))
	if d.get("observacoes"):  # infAdic vem depois de tot (e de lacres e autXML, que o app não usa)
		e(e(inf, "infAdic"), "infCpl", d["observacoes"][:5000])

	_resp_tecnico(e, inf, d)
	supl = e(raiz, "infMDFeSupl")
	e(supl, "qrCodMDFe", f"{d['url_qrcode']}?chMDFe={chave_}&tpAmb={d['ambiente']}")
	return chave_, raiz


def _rodo_mdfe(d):
	e = Montador(NS_MDFE)
	rodo = etree.Element(f"{{{NS_MDFE}}}rodo")
	antt = e(rodo, "infANTT")
	e(antt, "RNTRC", d["rntrc"])
	ciot = e(antt, "infCIOT")
	e(ciot, "CIOT", d["ciot"])
	_documento(e, ciot, d["ciot_documento"])
	vale = d.get("vale_pedagio")  # opcional; com ele, categCombVeic é obrigatória (regra F95)
	if vale:
		grupo = e(antt, "valePed")
		disp = e(grupo, "disp")
		e(disp, "CNPJForn", vale["fornecedor"])
		pagador = so_documento(vale["pagador"])
		e(disp, "CPFPg" if len(pagador) == 11 else "CNPJPg", pagador)
		e(disp, "nCompra", vale.get("comprovante") or "")
		e(disp, "vValePed", _valor(vale["valor"]))
		e(grupo, "categCombVeic", vale["categoria"])
	terceiro = _terceiro(d["veiculo"], d["emitente"])
	if terceiro:  # F65: um contratante só, o próprio emitente
		_documento(e, e(antt, "infContratante"), d["emitente"]["cnpj"])
	p = d["pagamento"]
	contratantes = p.get("contratantes") or ()  # mais de uma empresa contratou a viagem (#117)
	for c in () if terceiro else contratantes:
		grupo = e(antt, "infContratante")
		e(grupo, "xNome", c["nome"])
		_documento(e, grupo, c["documento"])
	for c in contratantes or [{**p, "valor_frete": d["valor_frete"]}]:
		_pagamento_mdfe(e, antt, c)

	v = d["veiculo"]
	tracao = e(rodo, "veicTracao")
	e(tracao, "placa", v["placa"])
	e(tracao, "tara", int(v["tara"]))
	_proprietario(e, tracao, v, d["emitente"])
	condutor = e(tracao, "condutor")
	e(condutor, "xNome", d["condutor"]["nome"])
	e(condutor, "CPF", d["condutor"]["cpf"])
	e(tracao, "tpRod", v["tp_rod"])
	e(tracao, "tpCar", v["tp_car"])
	e(tracao, "UF", v.get("uf") or "")
	for r in d.get("reboques") or ():  # até 3 no XSD; a ordem é a do veicReboque do mdfeModalRodoviario_v3.00
		reboque = e(rodo, "veicReboque")
		e(reboque, "placa", r["placa"])
		e(reboque, "tara", int(r["tara"]))
		e(reboque, "capKG", int(r["cap_kg"]))
		_proprietario(e, reboque, r, d["emitente"])
		e(reboque, "tpCar", r["tp_car"])
		e(reboque, "UF", r.get("uf") or "")
	return rodo


def _pagamento_mdfe(e, antt, p):
	"""Um infPag: a soma dos vComp fecha com o vContrato (MOC, F58, 746)."""
	pedagio = p.get("valor_pedagio") or 0
	pag = e(antt, "infPag")
	e(pag, "xNome", p["nome"])
	_documento(e, pag, p["documento"])
	comp = e(pag, "Comp")
	e(comp, "tpComp", "04")  # frete
	e(comp, "vComp", _valor(p["valor_frete"]))
	if pedagio:  # não é Vale-Pedágio (01): é o valor destacado no CT-e. shortcut: o contador confirma o código antes do piloto (#117)
		comp = e(pag, "Comp")
		e(comp, "tpComp", "99")
		e(comp, "vComp", _valor(pedagio))
		e(comp, "xComp", "PEDAGIO")
	e(pag, "vContrato", _valor(Decimal(str(p["valor_frete"] or 0)) + Decimal(str(pedagio))))
	prazo = p.get("prazo")  # à vista, sem vAdiant nem infPrazo (MOC, F53 e F63); a prazo, com infPrazo (F52)
	e(pag, "indPag", "1" if prazo else "0")
	if prazo and prazo["adiantamento"]:
		e(pag, "vAdiant", _valor(prazo["adiantamento"]))
	for n, parcela in enumerate(prazo["parcelas"] if prazo else (), 1):  # F59: 001, 002... em sequência
		grupo = e(pag, "infPrazo")
		e(grupo, "nParcela", f"{n:03d}")
		e(grupo, "dVenc", str(parcela["vencimento"]))
		e(grupo, "vParcela", _valor(parcela["valor"]))
	banco = e(pag, "infBanc")
	if p.get("pix"):
		e(banco, "PIX", p["pix"])
	else:
		e(banco, "codBanco", p["banco"])
		e(banco, "codAgencia", p["agencia"])


def _terceiro(veiculo, emit):
	"""O dono do veículo, se não for o emitente (F64: informar o próprio emitente é rejeitado)."""
	dono = veiculo.get("proprietario")
	if dono and _limpo(dono["documento"]) != _limpo(emit["cnpj"]):
		return dono


def _proprietario(e, veiculo, v, emit):
	if _terceiro(v, emit):
		prop = e(veiculo, "prop")
		_documento(e, prop, v["proprietario"]["documento"])
		e(prop, "RNTRC", v["proprietario"]["rntrc"])
		e(prop, "xNome", v["proprietario"]["nome"])
		e(prop, "IE", v["proprietario"].get("ie") or "ISENTO")
		e(prop, "UF", v["uf"])
		e(prop, "tpProp", v["proprietario"].get("tipo") or "0")  # 0 TAC agregado, 1 TAC independente


def validar(raiz, tipo):
	"""Valida o documento (já assinado) no XSD principal e o modal no XSD do modal."""
	validar_xml(etree.tostring(raiz), tipo["simplificado"]["esquema"] if eh_simplificado(raiz) else tipo["esquema"])
	if raiz.find(f".//{{{tipo['ns']}}}infCteComp") is not None:
		return  # o CT-e complementar não tem modal
	rodo = raiz.find(f".//{{{tipo['ns']}}}infModal/{{{tipo['ns']}}}rodo")
	validar_xml(etree.tostring(rodo), tipo["modal"])


def eh_simplificado(xml):
	"""O XML do CT-e é um CTeSimp? A raiz decide o XSD, o serviço de envio e o proc."""
	raiz = etree.fromstring(xml.encode() if isinstance(xml, str) else xml) if isinstance(xml, str | bytes) else xml
	return etree.QName(raiz).localname == "CTeSimp"


def proc(tipo, assinado, protocolo):
	"""cteProc ou mdfeProc: o documento assinado e o protCTe/protMDFe do autorizador (Ajuste SINIEF 09/07,
	cl. 8ª § 9º). Os dois entram como texto, sem reserializar, e as assinaturas continuam valendo."""
	if eh_simplificado(assinado):
		return _proc(tipo, "cteSimpProc", assinado, protocolo, tipo["simplificado"]["proc"])
	raiz = f"{tipo['prefixo'].lower()}Proc"
	return _proc(tipo, raiz, assinado, protocolo, tipo["proc"])


def proc_evento(tipo, evento, retorno):
	"""procEventoCTe ou procEventoMDFe: o evento assinado e o retEvento do autorizador."""
	return _proc(tipo, f"procEvento{tipo['prefixo']}", evento, retorno, tipo["proc_evento"])


def _proc(tipo, raiz, primeiro, segundo, esquema):
	xml = f'<{raiz} xmlns="{tipo["ns"]}" versao="{tipo["versao"]}">{primeiro}{segundo}</{raiz}>'
	validar_xml(xml, esquema)
	return xml
