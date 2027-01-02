"""Tributos do CT-e (#58): CFOP, ICMS e IBS/CBS pelo regime do Emitente, sem o caminhoneiro saber de imposto.

Devolve os grupos prontos para dfe.montar_cte, que só os escreve na ordem do leiaute. Fontes:
- CFOP: Anexo II do Convênio s/nº de 15/12/1970, redação do Ajuste SINIEF 03/22 (cópia da SEF/SC).
- ICMS do regime normal (CRT 3) e do Simples com excesso de sublimite (CRT 2, LC 123/2006, art. 20, § 1º):
  tabela "Aliquota de ICMS", por UF de início da prestação (LC 87/1996, art. 11, II, a), mantida pelo contador
  da plataforma, com vigência e fonte. Entre UFs sem linha própria, a alíquota da Resolução do Senado 22/1989.
- IBS e CBS: até 28/02/2027 (na NFS-e, até 31/12/2026), as alíquotas de teste (ALIQUOTAS_DE_TESTE); depois, a Calculadora de Tributos da
  Receita (POST /calculadora/regime-geral). Município da operação
  é o do destino (LC 214/2025, art. 11, VII) e o ICMS sai da base de 2026 a 2032 (art. 12, § 2º, V).
  Respostas gravadas em calculadora_gravada/ (24/12/2026, versão 1.7.3), que o Simulado reaproveita.
"""

import json
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import frappe
import requests
from frappe import _
from frappe.utils import getdate

from rota.emissor.doctype.aliquota_de_icms.aliquota_de_icms import exige_beneficio
from rota.nucleo import adaptadores, certificado, formatos
from rota.nucleo.doctype.emitente.emitente import no_paa

GRAVADAS = Path(__file__).parent / "calculadora_gravada"
TRIBUTADO = ("000", "000001")  # tributação integral
TAC_NAO_CONTRIBUINTE = ("410", "410015")  # TAC pessoa física (LC 214/2025, art. 26, VII; issue #46)
# NT CT-e 2026.005 v1.02 (Simples Nacional, SVRS, 23/12/2026), RVs 1101, 1103 e 1104 do gTribSN: "aplicável no
# ambiente de produção a partir de 01/03/2027". O app decide pela data de emissão.
INICIO_GTRIBSN = date(2027, 3, 1)
ANO_2027 = date(2027, 1, 1)  # o Simples entra no grupo da NFS-e, e a CBS deixa a alíquota de teste (ADCT, arts. 125 e 126)
# Responde CBS de 11,20% até para 2026: a conta de 2026 nunca sai dela. A de produção abre em 04/01/2027 (consumo.tributos.gov.br).
CALCULADORA_PILOTO = "https://piloto-cbs.tributos.gov.br/servico/calculadora-consumo/api"
# Até 28/02/2027 a SEFAZ só aceita as alíquotas de teste (rejeição 326): CBS 0,90 ou 10,40, IBS da UF 0,10 ou 0,05 e do
# Município 0,00 ou 0,05 (NT CT-e 2027.001 v1.00, cronograma). A Calculadora respondia CBS 11,20 em 24/12/2026.
ALIQUOTAS_DE_TESTE = {"IBSUF": Decimal("0.10"), "IBSMun": Decimal("0.00"), "CBS": Decimal("0.90")}
GRUPO_ICMS = {"00": "ICMS00", "20": "ICMS20", "40": "ICMS45", "41": "ICMS45", "51": "ICMS45", "60": "ICMS60", "90": "ICMS90"}
SO_O_SIMPLES_NO_TESTE = (
	"O teste com a homologação da SEFAZ é só para quem é do Simples Nacional ou MEI. No seu regime, o IBS e a CBS vêm da "
	"Calculadora de Tributos da Receita, que este site de teste ainda não usa."
)
CALCULADORA_FORA = (
	"{1} não saiu: no seu regime o IBS e a CBS vêm da Calculadora de Tributos da Receita, e ela não "
	"respondeu ({0}). Tente de novo em alguns minutos."
)
SEM_ALIQUOTA = (
	"O CT-e não saiu: falta a alíquota de ICMS de {0} para {1} na tabela do contador. Avise o suporte; a Nota "
	"fica guardada."
)
SEM_ALIQUOTA_SIMPLES = (
	"O CT-e não saiu: a partir de 01/03/2027 o CT-e do Simples Nacional informa a alíquota efetiva {0} no "
	"Simples, e ela não está no seu cadastro. Peça ao seu contador a alíquota do mês e preencha em Eu, Dados do emitente; a "
	"Nota fica guardada."
)
SEM_ALIQUOTA_DO_DESTINO = (
	"O CT-e não saiu: quem paga o frete não é contribuinte do ICMS, e falta a alíquota interna de {0} na tabela do "
	"contador para calcular a parte desse estado. Avise o suporte; a Nota fica guardada."
)
AVISO_PARTILHA = (
	"Quem paga este frete não é contribuinte do ICMS. Além do ICMS da saída, você deve {0} a {1}, onde a viagem termina. "
	"Pague a guia (GNRE) antes de sair, com o número do CT-e, e leve o comprovante. Com inscrição nesse estado, o prazo "
	"é o dia 15 do mês seguinte (Convênio ICMS 236/21). Confirme com o seu contador."
)
SEM_BENEFICIO = (
	"O CT-e não saiu: {0} exige o código do benefício fiscal no frete com isenção ou redução do ICMS, e falta a linha de {0} "
	"para {1} com esse código na tabela do contador. Avise o suporte; a Nota fica guardada."
)
SEM_SUBCONTRATACAO = (
	"O CT-e não saiu: falta a alíquota de ICMS de subcontratação de {0} para {1} na tabela do contador. Avise o "
	"suporte; a Nota fica guardada."
)
TRIBUTO_SIMPLES = {"IBS": "do IBS", "CBS": "da CBS"}


class FalhaCalculadora(Exception):
	pass


def crt(emitente):
	return "4" if no_paa(emitente) else emitente.regime  # no PAA, CRT 4 e sem IE (regra G105)


def do_cte(doc, emitente, emissao):
	"""cfop, icms e ibscbs do dicionário de dfe.montar_cte."""
	# A Estadia integra a base (#105). O pedágio destacado, também; shortcut: o contador confirma antes do piloto (#117).
	frete = sum(Decimal(str(doc.get(c) or 0)) for c in ("valor_frete", "valor_estadia", "valor_pedagio"))
	icms, valor_icms = grupo_do_icms(doc, emitente, emissao.date(), frete)
	partilha = grupo_da_partilha(doc, emitente, emissao.date(), frete)
	valor_icms += _do_destino(partilha)  # a parte do destino também é ICMS e sai da base do IBS e da CBS
	return {
		"cfop": cfop(doc, emitente),
		"icms": icms,
		"partilha": partilha,
		"ibscbs": _ibscbs_do_cte(doc, emitente, emissao, frete, frete - valor_icms),
		"tp_regime_ibscbs": "1" if _regime_regular(emitente, emissao) else None,  # seção 2.1; RVs 1090 e 1092
	}


def do_simplificado(total, itens, emitente, emissao):
	"""O do_cte do CT-e Simplificado: o ICMS é um só, do documento inteiro, e o IBS e a CBS vão em cada item, com o total somado
	(NT CT-e 2024.002 e NT 2027.001, regras 348 a 359 e 1110 a 1112)."""
	frete, data = Decimal(str(total.valor_frete or 0)), emissao.date()
	por_item = [do_cte(item, emitente, emissao)["ibscbs"] for item in itens]
	soma, tot = _total_ibscbs(por_item)
	return {
		"cfop": cfop(total, emitente),
		"icms": grupo_do_icms(total, emitente, data, frete)[0],
		"partilha": grupo_da_partilha(total, emitente, data, frete),
		"ibscbs": soma,
		"ibscbs_dos_itens": por_item,
		"ibscbs_total": tot,
		"tp_regime_ibscbs": "1" if _regime_regular(emitente, emissao) else None,
	}


def _total_ibscbs(por_item):
	"""(a soma, no formato que _total_do_dfe e a prévia leem; o grupo IBSCBSTot), ou (None, None) sem IBS e CBS nos itens."""
	grupos = [g for g in por_item if g]
	if not grupos:
		return None, None

	def soma(*caminho):
		total = Decimal(0)
		for valor in grupos:
			for tag in caminho:
				valor = (valor or {}).get(tag)
			total += Decimal(valor or 0)
		return _duas_casas(total)

	zeros = {"vDif": "0.00", "vDevTrib": "0.00"}  # o app não usa diferimento nem devolução (000001)
	ibs, cbs = soma("gIBSCBS", "vIBS"), soma("gIBSCBS", "gCBS", "vCBS")
	tot = {
		"vBCIBSCBS": soma("gIBSCBS", "vBC"),
		"gIBS": {
			"gIBSUF": {**zeros, "vIBSUF": soma("gIBSCBS", "gIBSUF", "vIBSUF")},
			"gIBSMun": {**zeros, "vIBSMun": soma("gIBSCBS", "gIBSMun", "vIBSMun")},
			"vIBS": ibs,
		},
		"gCBS": {**zeros, "vCBS": cbs},
	}
	if any("gTribSN" in g for g in grupos):
		tot["gTribSN"] = {"vIBSSN": soma("gTribSN", "gIBSSN", "vIBSSN"), "vCBSSN": soma("gTribSN", "gCBSSN", "vCBSSN")}
	return {"gIBSCBS": {"vIBS": ibs, "gCBS": {"vCBS": cbs}}}, tot


def _do_simples_em_2027(emitente, emissao):
	return crt(emitente) in ("1", "2") and emissao.date() >= INICIO_GTRIBSN


def _no_simples(emitente, emissao):
	"""CRT 1 ou 2 sem opção pelo regime regular do IBS e da CBS, emitido a partir de 01/03/2027."""
	return _do_simples_em_2027(emitente, emissao) and not emitente.regime_regular_ibscbs


def _regime_regular(emitente, emissao):
	"""CRT 1 ou 2 com opção pelo regime regular do IBS e da CBS, emitido a partir de 01/03/2027."""
	return _do_simples_em_2027(emitente, emissao) and bool(emitente.regime_regular_ibscbs)


def _ibscbs_do_cte(doc, emitente, emissao, frete, base):
	"""NT CT-e 2026.005 v1.02, seção 2.2. CRT 1: sem gIBSCBS (RV 1100), gTribSN com gIBSSN e gCBSSN (RV 1101).
	CRT 2: gIBSCBS com o IBS regular e a CBS zerada (RV 326, exceção 3) e gTribSN só com gCBSSN (RVs 1103 e 1104).
	O gTribSN incide sobre a receita bruta do Simples, o valor da prestação inteiro."""
	if _regime_regular(emitente, emissao):
		return _ibscbs(doc, emitente, emissao, base, regular=True)  # gIBSCBS como no regime normal, sem gTribSN (1102)
	if not _no_simples(emitente, emissao):
		return _ibscbs(doc, emitente, emissao, base)
	cbs = _simples("CBS", emitente.aliquota_cbs_simples, frete)
	if crt(emitente) == "1":
		gtribsn = {"gIBSSN": _simples("IBS", emitente.aliquota_ibs_simples, frete), "gCBSSN": cbs}
		return {"CST": TRIBUTADO[0], "cClassTrib": TRIBUTADO[1], "gTribSN": gtribsn}
	grupo = _ibscbs(doc, emitente, emissao, base, regular=True)
	if "gIBSCBS" in grupo:
		grupo["gIBSCBS"]["gCBS"] = {"pCBS": "0.00", "vCBS": "0.00"}
	grupo["gTribSN"] = {"gCBSSN": cbs}
	return grupo


def _simples(tributo, aliquota, base):
	# shortcut: alíquota zero conta como não informada (o Float do Frappe não separa vazio de zero); trocar por
	# campo próprio se aparecer Simples com alíquota efetiva zero.
	if not aliquota:
		frappe.throw(_(SEM_ALIQUOTA_SIMPLES).format(TRIBUTO_SIMPLES[tributo]))
	p = Decimal(str(aliquota))
	return {f"p{tributo}SN": format(p.quantize(Decimal("0.0001")), "f"), f"v{tributo}SN": _duas_casas(base * p / 100)}


def cfop(doc, emitente):
	"""5 quando começa e termina na mesma UF, 6 entre UFs; o final pelo tipo de serviço e pelo tomador."""
	if doc.origem_uf != emitente.uf:
		final = "932"  # iniciada em UF diversa da do prestador; vale também para quem não tem inscrição (MOC do CT-e, G051, 524)
	elif doc.subcontratacao:
		final = "351"  # para execução de serviço da mesma natureza
	elif not doc.nfes:
		final = "359"  # mercadoria dispensada de nota fiscal (carga com declaração)
	elif doc.ind_ie_toma == "9":
		final = "357"  # a não contribuinte
	else:
		# shortcut: a contribuinte sai sempre como estabelecimento comercial (353); industrial (352) e produtor
		# rural (356) pedem saber a atividade do tomador, que a Nota não guarda.
		final = "353"
	return ("5" if doc.origem_uf == doc.destino_uf else "6") + final


def grupo_do_icms(doc, emitente, data, frete):
	"""(grupo do ICMS, valor do ICMS da prestação)."""
	# CRT 2: excesso de sublimite impede o ICMS no Simples (LC 123/2006, art. 20, § 1º) e o MOC não liga o CRT 2
	# ao ICMSSN, então o ICMS sai da tabela como no regime normal.
	if crt(emitente) not in ("2", "3"):
		return {"ICMSSN": {"CST": "90", "indSN": "1"}}, Decimal(0)
	tipo = _tipo_da_linha(doc)
	linha = _linha(doc.origem_uf, doc.destino_uf, data, tipo)
	if not linha:
		frappe.throw(_(SEM_SUBCONTRATACAO if tipo == "Subcontratação" else SEM_ALIQUOTA).format(doc.origem_uf, doc.destino_uf))
	cst, aliquota, reducao = linha.cst, Decimal(str(linha.aliquota or 0)), Decimal(str(linha.reducao_base or 0))
	if doc.origem_uf != doc.destino_uf and linha.uf_fim != doc.destino_uf:
		aliquota = aliquota_interestadual(doc.origem_uf, doc.destino_uf)  # CST e redução da linha interna
	desoneracao = _desoneracao(linha, doc, frete)
	if exige_beneficio(doc.origem_uf, cst) and not desoneracao:
		frappe.throw(_(SEM_BENEFICIO).format(doc.origem_uf, doc.destino_uf))
	if GRUPO_ICMS[cst] == "ICMS45":
		return {"ICMS45": {"CST": cst, **desoneracao}}, Decimal(0)
	base = _centavos(frete * (1 - reducao / 100))
	valor = _centavos(base * aliquota / 100)
	fim = desoneracao
	if emitente.credito_presumido_icms and linha.credito_presumido:  # Convênio ICMS 106/96, por opção; só nos CST 60 e 90
		fim = {"vCred": _duas_casas(valor * Decimal(str(linha.credito_presumido)) / 100), **fim}
	p = _duas_casas(aliquota)
	if cst == "60":  # retido pelo tomador, substituto
		return {"ICMS60": {"CST": cst, "vBCSTRet": _duas_casas(base), "vICMSSTRet": _duas_casas(valor), "pICMSSTRet": p, **fim}}, valor
	# XSD do CT-e 4.00: o "ICMS devido à UF de origem da prestação, quando diferente da UF do emitente" tem grupo próprio, com CST 90.
	if cst in ("00", "20", "90") and doc.origem_uf != emitente.uf:
		red = {"pRedBCOutraUF": _duas_casas(reducao)} if reducao else {}
		fim.pop("vCred", None)  # o leiaute do ICMSOutraUF não tem o crédito
		grupo = {"CST": "90", **red, "vBCOutraUF": _duas_casas(base), "pICMSOutraUF": p, "vICMSOutraUF": _duas_casas(valor), **fim}
		return {"ICMSOutraUF": grupo}, valor
	red = {"pRedBC": _duas_casas(reducao)} if reducao else {}  # só 20 e 90 têm redução (a tabela recusa nas outras)
	return {GRUPO_ICMS[cst]: {"CST": cst, **red, "vBC": _duas_casas(base), "pICMS": p, "vICMS": _duas_casas(valor), **fim}}, valor


def sem_tabela(emitente):
	"""O CT-e dos regimes 2 e 3 depende da tabela do contador: sem a linha do estado do Emitente, ele ainda não sai."""
	return crt(emitente) in ("2", "3") and bool(emitente.uf) and not _linha(emitente.uf, emitente.uf, getdate())


def _tipo_da_linha(doc):
	"""Convênio ICMS 25/90, cl. 1ª: na subcontratação o imposto é da contratante, então o subcontratado tem linha própria. No
	redespacho, cada um lança o imposto do serviço que lhe couber (Convênio SINIEF 06/89, art. 59, I, "a"): é a linha Normal."""
	return "Subcontratação" if doc.subcontratacao and not doc.trecho else "Normal"


def beneficio_sem_linha(doc, emitente, data):
	"""O tipo da linha interna com código de benefício que este frete entre estados toma emprestada, e que por isso sai sem o
	código; None quando não é o caso."""
	if crt(emitente) not in ("2", "3") or doc.origem_uf == doc.destino_uf:
		return None
	tipo = _tipo_da_linha(doc)
	linha = _linha(doc.origem_uf, doc.destino_uf, data, tipo)
	return tipo if linha and linha.codigo_beneficio and linha.uf_fim != doc.destino_uf else None


def _linha(inicio, fim, data, tipo="Normal"):
	"""A linha vigente da tabela. A da UF de fim vence; senão a interna (UF de fim vazia ou igual à de início)."""
	linhas = frappe.db.sql(
		"""select uf_fim, cst, aliquota, reducao_base, fcp, credito_presumido, codigo_beneficio, percentual_desonerado from `tabAliquota de ICMS`
		where uf_inicio = %(inicio)s and ifnull(uf_fim, '') in ('', %(inicio)s, %(fim)s) and ifnull(cst, '') != ''
			and ifnull(tipo_servico, 'Normal') = %(tipo)s
			and inicio_vigencia <= %(data)s and (fim_vigencia is null or fim_vigencia >= %(data)s)
		order by ifnull(uf_fim, '') = %(fim)s desc, ifnull(uf_fim, '') = '', inicio_vigencia desc limit 1""",
		{"inicio": inicio, "fim": fim, "data": data, "tipo": tipo},
		as_dict=True,
	)
	return linhas[0] if linhas else None


def _desoneracao(linha, doc, frete):
	"""vICMSDeson e cBenef andam juntos no leiaute. O código e o percentual são do contador: o app não deduz a fórmula do
	estado. A linha interna emprestada ao frete entre estados não leva o benefício dela."""
	if not linha.codigo_beneficio or (linha.uf_fim or doc.origem_uf) != doc.destino_uf:
		return {}
	return {"vICMSDeson": _duas_casas(frete * Decimal(str(linha.percentual_desonerado)) / 100), "cBenef": linha.codigo_beneficio}


def grupo_da_partilha(doc, emitente, data, frete):
	"""ICMSUFFim: a parte do estado onde a viagem termina, no frete entre estados pago por não contribuinte (LC 87/1996,
	art. 11, § 7º, art. 12, XIV, e art. 13, X e § 3º; Convênio ICMS 236/21, cláusula segunda). Não há quando quem paga é o
	remetente (§ 3º, CIF). Simples (CRT 1) e MEI ficam fora: o Convênio 236/21 não os inclui, e a cláusula que incluía (93/15,
	nona) foi revogada com ele. O CRT 2 recolhe o ICMS fora do Simples e entra."""
	if crt(emitente) not in ("2", "3") or doc.origem_uf == doc.destino_uf or doc.ind_ie_toma != "9" or doc.toma == "0":
		return None
	linha = _linha(doc.destino_uf, doc.destino_uf, data)
	if not linha:
		frappe.throw(_(SEM_ALIQUOTA_DO_DESTINO).format(doc.destino_uf))
	interna, fcp = Decimal(str(linha.aliquota or 0)), Decimal(str(linha.fcp or 0))
	inter = aliquota_interestadual(doc.origem_uf, doc.destino_uf)
	# Isenção e redução internas do destino entram na conta (Convênio ICMS 153/15, cláusula primeira, § 1º).
	tributado = Decimal(0) if linha.cst in ("40", "41") else 1 - Decimal(str(linha.reducao_base or 0)) / 100
	base = _centavos(frete)  # o preço do serviço, que já traz o imposto por dentro (art. 13, § 1º, I, e § 7º)
	return {
		"vBCUFFim": _duas_casas(base), "pFCPUFFim": _duas_casas(fcp), "pICMSUFFim": _duas_casas(interna),
		"pICMSInter": _duas_casas(inter), "vFCPUFFim": _duas_casas(base * fcp * tributado / 100),
		"vICMSUFFim": _duas_casas(max(base * (interna * tributado - inter) / 100, Decimal(0))),
		"vICMSUFIni": "0.00",  # desde 2019 a diferença é toda do destino (ADCT, art. 99)
	}  # fmt: skip


def aviso_da_partilha(doc, emitente, data):
	"""{"uf", "texto"} para a tela de conferir, no formato de icms_do_autonomo.avisos; None quando não há o que pagar."""
	valor = _do_destino(grupo_da_partilha(doc, emitente, data, Decimal(str(doc.valor_frete or 0))))
	if not valor:
		return None
	return {"uf": doc.origem_uf, "texto": _(AVISO_PARTILHA).format(formatos.reais(valor), doc.destino_uf)}


def _do_destino(partilha):
	return Decimal(partilha["vICMSUFFim"]) + Decimal(partilha["vFCPUFFim"]) if partilha else Decimal(0)


SUL_E_SUDESTE_SEM_ES = {"MG", "PR", "RJ", "RS", "SC", "SP"}


def aliquota_interestadual(origem, destino):
	"""Resolução do Senado 22/1989, art. 1º (cópia da SEFAZ GO: appasp.economia.go.gov.br/legislacao/arquivos/
	Normas_Federais/R_022_1989.htm; acervo leis-br, original, capturado 2026-10-15): interestadual "será de doze por
	cento"; parágrafo único, II: do Sul e Sudeste para Norte, Nordeste, Centro-Oeste e ES, "a partir de 1990, sete
	por cento". Câmara (ficha da norma): "Não consta revogação expressa". As Resoluções do Senado 95/1996 (4% no
	transporte aéreo) e 13/2012 (4% em importados) não tocam o frete rodoviário."""
	# Saindo do ES, 12% para todos: a Lei ES 7.000/2001, art. 20, II, "b", fixa 12% "nas prestações de serviços de transporte
	# interestadual e intermunicipal", fora o aéreo (www3.al.es.gov.br/legislacao/norma.aspx?id=13357, compilação da Assembleia
	# capturada em 13/10/2026; contador confirma).
	return Decimal(7 if origem in SUL_E_SUDESTE_SEM_ES and destino not in SUL_E_SUDESTE_SEM_ES else 12)


def da_nfse(doc, emitente, emissao, aliquota_iss, valor):
	"""CST e cClassTrib do grupo IBSCBS da DPS (#66) e as `aliquotas` do IBS e da CBS; os valores a Sefin Nacional calcula.
	A base vai sem o ISS (LC 214/2025, art. 12, § 2º, V), com a alíquota dos parâmetros municipais.

	O grupo é obrigatório (E0855), e "para optantes dos Simples Nacional, os grupos IBSCBS só serão obrigatórios a partir de
	2027" (Anexo I do leiaute v1.02 de 10/12/2026)."""
	aliquotas = dict.fromkeys(ALIQUOTAS_DE_TESTE, Decimal(0))
	if no_paa(emitente):
		cst, classe = TAC_NAO_CONTRIBUINTE
	elif crt(emitente) != "3":
		if emissao.date() < ANO_2027:
			return {"ibscbs": None, "aliquotas": aliquotas}
		cst, classe = TRIBUTADO
	else:
		frete = Decimal(str(valor or 0))
		grupo = _ibscbs(doc, emitente, emissao, frete - _centavos(frete * Decimal(str(aliquota_iss or 0)) / 100), None)
		cst, classe = grupo["CST"], grupo["cClassTrib"]
		if v := grupo.get("gIBSCBS"):
			lidas = {"IBSUF": v["gIBSUF"]["pIBSUF"], "IBSMun": v["gIBSMun"]["pIBSMun"], "CBS": v["gCBS"]["pCBS"]}
			aliquotas = {c: Decimal(str(p)) for c, p in lidas.items()}
	return {"ibscbs": {"CST": cst, "cClassTrib": classe}, "aliquotas": aliquotas}


def _ibscbs(doc, emitente, emissao, base, tp_doc=57, regular=False):
	"""Grupo IBSCBS. Obrigatório com CRT 3 (regra 001) e, com `regular`, no Simples que leva gIBSCBS a partir de
	01/03/2027: aí a falha da Calculadora segura o documento. Sem `tp_doc` (NFS-e): o campo é opcional na Calculadora."""
	if no_paa(emitente):
		cst, classe = TAC_NAO_CONTRIBUINTE
	elif crt(emitente) == "3" or regular:
		cst, classe = TRIBUTADO
	else:
		# CRT 1, 2 e 4 no A1: o grupo é opcional (regra 001 do MOC só obriga o CRT 3) e fica de fora; MEI sem o
		# grupo (#46). Em 2026 as alíquotas de teste não valem para o Simples (LC 214/2025, art. 348, III, c).
		return None
	if not no_paa(emitente) and emissao.date() < (INICIO_GTRIBSN if tp_doc else ANO_2027):
		return {"CST": cst, "cClassTrib": classe, "gIBSCBS": _valores_de_teste(base)}
	ambiente = doc.get("ambiente") or certificado.ambiente_do(emitente.name)
	if certificado.so_no_teste(ambiente) and not _endereco_da_calculadora():
		frappe.throw(_(SO_O_SIMPLES_NO_TESTE))
	operacao = {
		"id": doc.name,
		"versao": "1.0.0",
		"dhFatoGerador": emissao.isoformat(timespec="seconds"),
		"municipio": int(doc.destino_cod_mun),
		"uf": doc.destino_uf,
		**({"tpDoc": tp_doc} if tp_doc else {}),
		"itens": [{"numero": 1, "cst": cst, "cClassTrib": classe, "baseCalculo": float(_centavos(base))}],
	}
	try:
		calculado = adaptadores.adaptador("calculadora", ambiente).calcular(operacao)
	except FalhaCalculadora as erro:
		if no_paa(emitente):
			return None  # com CRT 4 o grupo é opcional: o CT-e sai sem ele
		frappe.throw(_(CALCULADORA_FORA).format(str(erro), _("O CT-e") if tp_doc else _("A NFS-e")))
	grupo = {"CST": calculado["CST"], "cClassTrib": calculado["cClassTrib"]}
	valores = calculado.get("gIBSCBS")
	if valores and not no_paa(emitente):  # no PAA, sem gIBSCBS e gTribSN (regra 1107)
		grupo["gIBSCBS"] = {
			"vBC": valores["vBC"],
			"gIBSUF": {"pIBSUF": valores["gIBSUF"]["pIBSUF"], "vIBSUF": valores["gIBSUF"]["vIBSUF"]},
			"gIBSMun": {"pIBSMun": valores["gIBSMun"]["pIBSMun"], "vIBSMun": valores["gIBSMun"]["vIBSMun"]},
			"vIBS": valores["vIBS"],
			"gCBS": {"pCBS": valores["gCBS"]["pCBS"], "vCBS": valores["gCBS"]["vCBS"]},
		}  # shortcut: diferimento, redução e devolução (gDif, gRed, gDevTrib) não passam; 000001 não os tem.
	return grupo


def _valores_de_teste(base):
	base = _centavos(base)
	uf, mun, cbs = (
		{f"p{x}": _duas_casas(p), f"v{x}": _duas_casas(base * p / 100)} for x, p in ALIQUOTAS_DE_TESTE.items()
	)
	soma = _duas_casas(Decimal(uf["vIBSUF"]) + Decimal(mun["vIBSMun"]))
	return {"vBC": _duas_casas(base), "gIBSUF": uf, "gIBSMun": mun, "vIBS": soma, "gCBS": cbs}


def _centavos(v):
	return Decimal(v).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _duas_casas(v):
	return format(_centavos(v), ".2f")


def _endereco_da_calculadora():
	"""O da Configuração. O site de testes automáticos nunca sai para o piloto da Receita, que já vem preenchido."""
	url = (frappe.db.get_single_value(adaptadores.CONFIG, "calculadora_url") or "").rstrip("/")
	return "" if frappe.conf.allow_tests and url == CALCULADORA_PILOTO else url


class Simulado(adaptadores.Simulador):
	"""Responde com as respostas gravadas da Calculadora, refeitas para a base pedida."""

	nome = "Calculadora de Tributos (Receita)"
	campos = ("calculadora_url",)
	respostas = ("Calcular", "Fora do ar")

	@classmethod
	def em_uso(cls, integracao):
		return super().em_uso(integracao) if _endereco_da_calculadora() else cls

	def calcular(self, operacao):
		if self.proxima_resposta() == "Fora do ar":
			raise FalhaCalculadora(_("sem resposta"))
		item = operacao["itens"][0]
		arquivo = GRAVADAS / f"regime_geral_{item['cClassTrib']}.json"
		if not arquivo.exists():
			raise FalhaCalculadora(json.loads((GRAVADAS / "erro_classificacao_nao_encontrada.json").read_text())["title"])
		ibscbs = json.loads(arquivo.read_text())["objetos"][0]["tribCalc"]["IBSCBS"]
		valores = ibscbs.get("gIBSCBS")
		if valores:
			base = Decimal(str(item["baseCalculo"]))
			valores["vBC"] = _duas_casas(base)
			for grupo, p, v in (("gIBSUF", "pIBSUF", "vIBSUF"), ("gIBSMun", "pIBSMun", "vIBSMun"), ("gCBS", "pCBS", "vCBS")):
				valores[grupo][v] = _duas_casas(base * Decimal(valores[grupo][p]) / 100)
			valores["vIBS"] = _duas_casas(Decimal(valores["gIBSUF"]["vIBSUF"]) + Decimal(valores["gIBSMun"]["vIBSMun"]))
		return ibscbs


class Calculadora(adaptadores.Real):
	"""API pública da Receita; o endereço base (até /api) fica na Configuração do Emissor."""

	def __init__(self, integracao="calculadora", url=None):
		super().__init__(integracao)
		self.url = (url or _endereco_da_calculadora()).rstrip("/")

	def calcular(self, operacao):
		try:
			resposta = requests.post(f"{self.url}/calculadora/regime-geral", json=operacao, timeout=20)
			corpo = resposta.json()
			if resposta.status_code != 200:
				raise FalhaCalculadora(corpo.get("detail") or corpo.get("title") or resposta.status_code)
			return corpo["objetos"][0]["tribCalc"]["IBSCBS"]
		except (requests.RequestException, ValueError, KeyError, IndexError, AttributeError) as erro:
			raise FalhaCalculadora(_("sem resposta")) from erro

	@classmethod
	def pendencias(cls, config):
		if config.get("ambiente") == "Produção" and (config.get("calculadora_url") or CALCULADORA_PILOTO).rstrip("/") == CALCULADORA_PILOTO:
			return [_("falta o endereço de Produção. A Receita abre o dela em 04/01/2027; o piloto não vale em Produção")]
		return []

	def testar(self):
		versao = requests.get(f"{self.url}/calculadora/dados-abertos/versao", timeout=20).json()
		return _("Conectou na Calculadora de Tributos (versão {0}).").format(versao.get("versaoApp"))
