"""O que a SEFAZ recusaria num CT-e ou MDF-e, e a Sefin Nacional numa DPS, com o código delas: as regras do MOC
(https://moc.sped.fazenda.pr.gov.br) e do Anexo I da NFS-e v1.02 de 10/12/2026 (gov.br/nfse), lidas em 31/12/2026, que dá para conferir no próprio XML e nos documentos já autorizados. O autorizador simulado passa por aqui, e por isso
cada emissão dos testes prova as regras de novo. A lista inteira, com o que só a SEFAZ confere: docs/regras-de-recusa.md.

Ficam de fora, de propósito: a idade da NF-e (a carga do Simulado é inventada), o dígito da inscrição estadual (o app só avisa) e o
desacordo do substituto (739), que o Ajuste SINIEF 09/07 dispensa num caso e o MOC não.
"""

import csv
import functools
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import frappe
from frappe.utils import now_datetime
from lxml import etree

from rota.emissor import dfe, tributos
from rota.nucleo import municipios
from rota.nucleo.documentos import documento_valido

CENTAVO = Decimal("0.01")
FRETE_MAXIMO = Decimal("9999999.99")
SO_TESTE = {"pIBSUF": ("0.10", "0.05"), "pIBSMun": ("0.00", "0.05"), "pCBS": ("0.90", "10.40")}  # NT CT-e 2027.001, até 28/02/2027
# (elemento, código do CNPJ, do CPF, da cidade fora da UF, da cidade que não existe, do nome na homologação)
PAPEIS = {
	"rem": ("415", "416", "418", "532", "646"), "exped": ("428", "429", "431", "534", "647"),
	"receb": ("436", "437", "439", "535", "648"), "dest": ("208", "237", "424", "533", "649"),
	"ide/toma4": ("444", "445", "447", "536", None), "toma": ("444", "445", "447", "536", "938"),
}  # fmt: skip
TOMADOR = {"0": ("rem", "460"), "1": ("exped", "461"), "2": ("receb", "462"), "3": ("dest", "463"), "4": ("ide/toma4", None)}
# (campo, código no substituto, código no complementar); o tomador tem regra própria no substituto
DO_ORIGINAL = (
	("emit", "510", "269"), ("emit/IE", "553", "805"), ("rem", "511", "800"), ("dest", "512", "801"), ("exped", "550", "802"),
	("receb", "551", "803"), ("ide/UFIni", "559", "811"), ("ide/UFFim", "560", "812"), ("ide/tpServ", "834", "835"),
)


class _Doc:
	"""O infCte ou o infMDFe, lido por caminho sem namespace."""

	def __init__(self, raiz, so_o_xml=False):
		self.raiz, self.inf, self.so_o_xml = raiz, raiz[0], so_o_xml

	def el(self, caminho, base=None):
		return (self.inf if base is None else base).find("/".join(f"{{*}}{p}" for p in caminho.split("/")))

	def t(self, caminho, base=None):
		achado = self.el(caminho, base)
		return "" if achado is None else achado.text or ""

	def todos(self, tag):
		return self.inf.findall(f".//{{*}}{tag}")

	def textos(self, tag):
		return [x.text or "" for x in self.todos(tag)]

	def documento(self, caminho):
		"""O CNPJ ou o CPF do elemento; o próprio texto, se ele não tem um."""
		achado = self.el(caminho)
		if achado is None:
			return ""
		return self.t("CNPJ", achado) or self.t("CPF", achado) or (achado.text or "").strip()

	def tomador(self):
		if self.el("toma") is not None:
			return "toma"
		return TOMADOR[self.t("ide/toma3/toma") or "4"][0]


def recusa(xml):
	"""O código da primeira regra que o XML quebra, ou None."""
	return next(todas(xml), None)


def todas(xml, so_o_xml=False):
	"""Os códigos das regras que o XML quebra. Com `so_o_xml`, sem as que olham os documentos do banco."""
	raiz = etree.fromstring(xml.encode() if isinstance(xml, str) else xml)
	if etree.QName(raiz).localname != "DPS":
		if any((e.text or "").strip() != (e.text or "") for e in raiz.iter() if len(e)) or any(e.tail for e in raiz.iter()):
			yield "599"
		if any(e.prefix for e in raiz.iter()):
			yield "404"
	yield from REGRAS[etree.QName(raiz).localname](_Doc(raiz, so_o_xml))


@functools.cache
def textos():
	"""{(tipo, código): (regra, texto do MOC)} do que este módulo confere."""
	with Path(__file__).with_name("recusas.csv").open(encoding="utf-8") as arquivo:
		return {(l["tipo"], l["codigo"]): (l["regra"], l["texto"]) for l in csv.DictReader(arquivo, delimiter=";")}


def _iguais(a, b):
	return abs(Decimal(a or 0) - Decimal(b or 0)) <= CENTAVO


def _raiz(documento):
	return documento[:8] if len(documento) == 14 else documento


def _cidade(codigo, uf, fora_da_uf, nao_existe):
	if codigo[:2] != dfe.UF_IBGE.get(uf):
		yield fora_da_uf
	if not municipios.nome(codigo):
		yield nao_existe


def _identificacao(x, modelo, numero, codigo, prefixo):
	"""O que o CT-e e o MDF-e têm igual: a chave, a UF, o emitente, a hora, o PAA e o responsável técnico."""
	chave, uf = x.inf.get("Id", "")[len(prefixo):], x.t("emit/enderEmit/UF")
	emissao, emit = datetime.fromisoformat(x.t("ide/dhEmi")), x.documento("emit")
	if emissao > datetime.now(dfe.BRASILIA) + timedelta(minutes=5):
		yield "212"
	if x.t("ide/mod") != modelo:
		yield "732"
	if x.t("ide/cUF") != dfe.UF_IBGE.get(uf):
		yield "247"
	partes = (emissao, emit, modelo, x.t("ide/serie"), x.t(f"ide/{numero}"), x.t(f"ide/{codigo}"), x.t("ide/tpEmis"))
	if x.inf.get("Id") != f"{prefixo}{chave}" or chave[:43] != dfe.chave(uf, *partes)[:43]:
		yield "227"
	if chave[-1:] != dfe.digito(chave[:43]) or x.t("ide/cDV") != chave[-1:]:
		yield "253"
	if not documento_valido(emit):
		yield "207" if len(emit) == 14 or modelo == "57" else "210"
	paa = x.el("infPAA") is not None
	if not paa and not x.t("emit/IE").strip("0"):
		yield "229"
	if paa != (x.t("ide/procEmi") == "4"):
		yield "910" if paa else "911"
	if paa and modelo == "57" and x.t("emit/CRT") not in ("1", "4"):
		yield "913"
	if paa and not documento_valido(x.t("infPAA/CNPJPAA")):
		yield "914"
	if x.el("infRespTec") is not None and not documento_valido(x.t("infRespTec/CNPJ")):
		yield "836" if modelo == "57" else "713"


def _qrcode(x, tag, parametro, sem, outra_chave, com_sign):
	url = x.raiz.findtext(f".//{{*}}{tag}") or ""
	if not url:
		yield sem
	if f"{parametro}={x.inf.get('Id')[-44:]}&" not in url:
		yield outra_chave
	if "sign=" in url:
		yield com_sign


# --- CT-e ---


def _cte(x):
	simplificado = etree.QName(x.raiz).localname == "CTeSimp"
	if 890 <= int(x.t("ide/serie")) <= 899:
		yield "670"
	yield from _identificacao(x, "57", "nCT", "cCT", "CTe")
	if datetime.fromisoformat(x.t("ide/dhEmi")) < datetime.now(dfe.BRASILIA) - timedelta(hours=168):
		yield "228"
	yield from _cidade(x.t("emit/enderEmit/cMun"), x.t("emit/enderEmit/UF"), "712", "713")
	yield from _cidade(x.t("ide/cMunEnv"), x.t("ide/UFEnv"), "493", "537")
	yield from _partes_do_cte(x)
	yield from _tomador(x)
	yield from _tipo_do_cte(x)
	yield from _documentos_do_cte(x, simplificado)
	yield from _valores(x, simplificado)
	yield from _qrcode(x, "qrCodCTe", "chCTe", "850", "852", "854")


def _partes_do_cte(x):
	for papel, (cnpj, cpf, fora_da_uf, nao_existe, nome) in PAPEIS.items():
		el = x.el(papel)
		if el is None:
			continue
		documento = x.documento(papel)
		if not documento_valido(documento):
			yield cnpj if len(documento) == 14 else cpf
		endereco = next(f for f in el if etree.QName(f).localname.startswith("ender"))
		yield from _cidade(x.t("cMun", endereco), x.t("UF", endereco), fora_da_uf, nao_existe)
		if nome and x.t("ide/tpAmb") == "2" and x.t("xNome", el) != dfe.NOME_HOMOLOGACAO:
			yield nome
	for ponta, fora_da_uf, nao_existe in (("Ini", "456", "541"), ("Fim", "414", "542")):
		uf = x.t(f"ide/UF{ponta}")
		for cidade in x.textos(f"cMun{ponta}"):
			yield from _cidade(cidade, uf, fora_da_uf, nao_existe)


def _tomador(x):
	from rota.emissor.doctype.nota.nota import SEM_ISENTO  # a Nota importa o que importa este módulo

	papel = x.tomador()
	if x.el(papel) is None:
		yield next(codigo for p, codigo in TOMADOR.values() if p == papel)
		return
	indicador, ie = x.t("ide/indIEToma") or x.t("toma/indIEToma"), x.t(f"{papel}/IE")
	uf = next(x.t("UF", f) for f in x.el(papel) if etree.QName(f).localname.startswith("ender"))
	if indicador == "1" and not ie:
		yield "481"
	if indicador == "2" and ie != "ISENTO":
		yield "482"
	if ie == "ISENTO" and uf in SEM_ISENTO:
		yield "617"


def _documentos_do_cte(x, simplificado):
	servico, anteriores = x.t("ide/tpServ"), x.textos("chCTe") if x.t("ide/tpCTe") != "1" else []
	nfes = [c.text or "" for c in x.inf.iterfind(".//{*}infNFe/{*}chave")] + [c.text or "" for c in x.inf.iterfind(".//{*}det/{*}infNFe/{*}chNFe")]
	if len(nfes) != len(set(nfes)):
		yield "527"
	if len(nfes) > 2000:
		yield "601"
	if not all(dfe.chave_valida(c, "55") for c in nfes):
		yield "843"
	if len(anteriores) != len(set(anteriores)):
		yield "543"
	if not all(dfe.chave_valida(c, "57") for c in anteriores):
		yield "844"
	if simplificado:
		if servico == "0" and not nfes:
			yield "941"
		if servico != "0" and not anteriores:
			yield "942"
		pagador = _raiz(x.documento("toma"))
		if any(_raiz(_de_quem(c)) != pagador for c in anteriores):
			yield "944"
		return
	if x.t("ide/tpCTe") == "1":
		return
	if servico != "3" and x.el("infCTeNorm/infDoc") is None:
		yield "693"
	if servico == "3" and x.el("infCTeNorm/infDoc") is not None:
		yield "694"
	if servico != "3":
		if x.el("rem") is None:
			yield "469"
		if x.el("dest") is None:
			yield "470"
	else:
		if x.el("exped") is None:
			yield "474"
		if x.el("receb") is None:
			yield "475"
	if servico != "0" and not anteriores:
		yield "521"
	if servico == "0" and x.el("infCTeNorm/docAnt") is not None:
		yield "747"
	for emissor in x.todos("emiDocAnt"):
		documento = x.t("CNPJ", emissor) or x.t("CPF", emissor)
		if any(_de_quem(c.text) != documento for c in emissor.iterfind(".//{*}chCTe")):
			yield "733"
		if _raiz(documento) != _raiz(x.documento(x.tomador())):
			yield "745"
	if not x.t("infCTeNorm/infCarga/vCarga"):
		yield "581"


def _de_quem(chave):
	"""O CNPJ ou o CPF (com três zeros na frente) de quem emitiu o documento da chave."""
	return chave[9:20] if chave[6:9] == "000" and documento_valido(chave[9:20]) else chave[6:20]


def _valores(x, simplificado):
	cfop, inicio, fim, emitente = x.t("ide/CFOP"), x.t("ide/UFIni"), x.t("ide/UFFim"), x.t("emit/enderEmit/UF")
	if cfop[:1] != ("5" if inicio == fim else "6"):
		yield "519"
	if inicio != emitente and cfop[1:] != "932":
		yield "524"
	if inicio == emitente and cfop[1:] == "932":
		yield "954" if simplificado else "908"
	total, receber = ("total/vTPrest", "total/vTRec") if simplificado else ("vPrest/vTPrest", "vPrest/vRec")
	if Decimal(x.t(total)) > FRETE_MAXIMO:
		yield "650"
	if Decimal(x.t(receber)) > Decimal(x.t("total/vTotDFe" if simplificado else "imp/vTotDFe") or x.t(total)):
		yield "531"
	icms = x.el("imp/ICMS")
	for grupo in icms if icms is not None else ():
		base, aliquota, valor = (x.t(c, grupo) for c in ("vBC", "pICMS", "vICMS"))
		if base and not _iguais(Decimal(base) * Decimal(aliquota) / 100, valor):
			yield "675"
	yield from _ibs_e_cbs(x, simplificado)


def _ibs_e_cbs(x, simplificado):
	grupos, teste = x.todos("gIBSCBS"), x.t("ide/dhEmi")[:10] < str(tributos.INICIO_GTRIBSN)
	soma = dict.fromkeys(("vIBSUF", "vIBSMun", "vIBS", "vCBS"), Decimal(0))
	for g in grupos:
		base = Decimal(x.t("vBC", g))
		lidos = {}
		for caminho, aliquota, valor, errada, conta in (
			("gIBSUF", "pIBSUF", "vIBSUF", "316", "318"), ("gIBSMun", "pIBSMun", "vIBSMun", "321", "323"), ("gCBS", "pCBS", "vCBS", "326", "327"),
		):  # fmt: skip
			p, lidos[valor] = Decimal(x.t(f"{caminho}/{aliquota}", g)), Decimal(x.t(f"{caminho}/{valor}", g))
			if teste and p not in [Decimal(v) for v in SO_TESTE[aliquota]]:
				yield errada
			if not _iguais((base * p / 100).quantize(CENTAVO, ROUND_HALF_UP), lidos[valor]):
				yield conta
		lidos["vIBS"] = Decimal(x.t("vIBS", g))
		if lidos["vIBS"] != lidos["vIBSUF"] + lidos["vIBSMun"]:
			yield "317"
		soma = {c: v + lidos[c] for c, v in soma.items()}
	if any(x.t("CST", g) == "000" and x.el("gIBSCBS", g) is None for g in x.todos("IBSCBS")):
		yield "315"
	if x.todos("IBSCBS") and not x.t("total/vTotDFe" if simplificado else "imp/vTotDFe"):
		yield "360"
	if not simplificado:
		return
	tot = x.el("total/IBSCBSTot")
	if (tot is None) != (not x.todos("IBSCBS")):
		yield "349" if tot is None else "348"
	if tot is None:
		return
	for caminho, esperado, codigo in (
		("gIBS/gIBSUF/vDif", 0, "350"), ("gIBS/gIBSUF/vDevTrib", 0, "351"), ("gIBS/gIBSUF/vIBSUF", soma["vIBSUF"], "352"),
		("gIBS/gIBSMun/vDif", 0, "353"), ("gIBS/gIBSMun/vDevTrib", 0, "354"), ("gIBS/gIBSMun/vIBSMun", soma["vIBSMun"], "355"),
		("gIBS/vIBS", soma["vIBS"], "356"), ("gCBS/vDif", 0, "357"), ("gCBS/vDevTrib", 0, "358"), ("gCBS/vCBS", soma["vCBS"], "359"),
	):  # fmt: skip
		if x.t(caminho, tot) and Decimal(x.t(caminho, tot)) != esperado:
			yield codigo
	itens = x.inf.findall(".//{*}det//{*}gTribSN")
	do_total = x.el("gTribSN", tot)
	if itens and do_total is None:
		yield "1110"
	for tag, codigo in (("vIBSSN", "1111"), ("vCBSSN", "1112")):
		if itens and do_total is not None:
			partes = [Decimal(v.text) for g in itens for v in g.iterfind(f".//{{*}}{tag}")]
			lido = do_total.findtext(f".//{{*}}{tag}")
			if sum(partes) != Decimal(lido or 0):
				yield codigo


def _tipo_do_cte(x):
	"""O grupo que cada tipo pede e, no substituto e no complementar, o que tem de ser igual ao CT-e corrigido."""
	tipo = x.t("ide/tpCTe")
	substituido, complementado = next(iter(x.textos("chCte")), ""), x.t("infCteComp/chCTe")
	if tipo in ("0", "3") and x.el("infCTeNorm") is None:
		yield "458"
	if tipo == "1" and not complementado:
		yield "459"
	if tipo in ("3", "6") and not substituido:
		yield "505"
	if tipo in ("3", "6") and x.t("ide/tpEmis") != "1":
		yield "503"
	chave = substituido or complementado
	if not chave:
		return
	if not dfe.chave_valida(chave, "57"):
		yield "847" if substituido else "849"
		return
	if x.so_o_xml:
		return
	antes = frappe.db.get_value("Documento da Nota", {"tipo": "CT-e", "chave": chave}, ["xml", "situacao", "autorizado_em"], as_dict=True)
	if not antes or not antes.xml:
		yield "568" if substituido else "267"
		return
	if antes.situacao == "Cancelado":
		yield "569" if substituido else "655"
	original = _Doc(etree.fromstring(antes.xml.encode()))
	aceitos = {"3": ("0", "3"), "6": ("5", "6"), "1": ("0", "3")}[tipo]
	if original.t("ide/tpCTe") not in aceitos:
		yield {"3": "571", "6": "955", "1": "491"}[tipo]
	nota, mdfe = frappe.qb.DocType("Nota"), frappe.qb.DocType("Documento da Nota")

	def ja_corrigido(campo):
		return len((
			frappe.qb.from_(mdfe).join(nota).on(nota.name == mdfe.parent).select(mdfe.name)
			.where((mdfe.tipo == "CT-e") & (mdfe.situacao == "Autorizado") & (nota[campo] == chave) & (mdfe.chave != x.inf.get("Id")[-44:]))
		).run())  # fmt: skip

	if ja_corrigido("cte_substituido"):
		yield "570" if substituido else "657"
	complementares = ja_corrigido("cte_complementado")
	if substituido and complementares:
		yield "659"
	if complementado and complementares >= 10:
		yield "520"
	if substituido and antes.autorizado_em and antes.autorizado_em + timedelta(days=60) < now_datetime():
		yield "563"
	for campo, no_substituto, no_complementar in DO_ORIGINAL:
		if x.documento(campo) != original.documento(campo):
			yield no_substituto if substituido else no_complementar
	quem_paga, quem_pagava = (d.documento(d.tomador()) for d in (x, original))
	if complementado:
		if quem_paga != quem_pagava:
			yield "804"
		return
	if sorted(x.textos("chNFe") + x.textos("chave")) != sorted(original.textos("chNFe") + original.textos("chave")):
		yield "734"
	if tipo == "6" and sorted(x.textos("chCTe")) != sorted(original.textos("chCTe")):
		yield "956"
	altera = "1" in x.textos("indAlteraToma")
	if altera and quem_paga == quem_pagava:
		yield "742"
	if not altera and x.tomador() != original.tomador():
		yield "738"
	if not altera and quem_paga != quem_pagava:
		yield "552"


# --- MDF-e ---


def _mdfe(x):
	serie, com_cpf, paa = int(x.t("ide/serie")), len(x.documento("emit")) == 11, x.el("infPAA") is not None
	if not com_cpf and 920 <= serie <= 969:
		yield "232"
	if paa and not (970 <= serie <= 979 if com_cpf else 980 <= serie <= 989):
		yield "912"
	yield from _identificacao(x, "58", "nMDF", "cMDF", "MDFe")
	if datetime.fromisoformat(x.t("ide/dhEmi")) < datetime.now(dfe.BRASILIA) - timedelta(hours=24):
		yield "228"
	yield from _cidade(x.t("emit/enderEmit/cMun"), x.t("emit/enderEmit/UF"), "407", "407")
	carga, descarga = x.textos("cMunCarrega"), x.textos("cMunDescarga")
	for cidades, uf, fora_da_uf, repetida in ((carga, x.t("ide/UFIni"), "456", "685"), (descarga, x.t("ide/UFFim"), "612", "680")):
		if len(cidades) != len(set(cidades)):
			yield repetida
		for cidade in cidades:
			yield from _cidade(cidade, uf, fora_da_uf, fora_da_uf)
	yield from _documentos_do_mdfe(x)
	yield from _rodoviario(x, len(x.textos("chCTe")))
	yield from _outro_aberto(x)
	yield from _qrcode(x, "qrCodMDFe", "chMDFe", "480", "481", "488")


def _documentos_do_mdfe(x):
	todos = x.textos("chCTe")
	por_cidade = [[c.text for c in d.iterfind(".//{*}chCTe")] for d in x.todos("infMunDescarga")]
	if not all(por_cidade):
		yield "616"
	conferidos = [todos] if x.t("ide/UFIni") != x.t("ide/UFFim") else por_cidade
	if any(len(c) != len(set(c)) for c in conferidos):
		yield "668"
	if x.t("tot/qCTe") != str(len(todos)):
		yield "667"
	for chave in dict.fromkeys(todos):
		if not dfe.chave_valida(chave, "57"):
			yield "601"
			continue
		if dfe.meses_da_chave(chave) > 6:
			yield "518"
		if x.so_o_xml:
			continue
		cte = frappe.db.get_value("Documento da Nota", {"tipo": "CT-e", "chave": chave}, ["situacao", "xml"], as_dict=True)
		if not cte:
			yield "671"
		elif cte.situacao == "Cancelado":
			yield "673"
	for cte in x.todos("infCTe"):
		parciais = [c.text for c in cte.iterfind(".//{*}chNFe")]
		if not x.so_o_xml and x.t("indPrestacaoParcial", cte) and "CTeSimp" not in (
			frappe.db.get_value("Documento da Nota", {"tipo": "CT-e", "chave": x.t("chCTe", cte)}, "xml") or ""
		):
			yield "524"
		if len(parciais) != len(set(parciais)):
			yield "526"
		if not all(dfe.chave_valida(c, "55") for c in parciais):
			yield "527"


def _rodoviario(x, documentos):
	rodo = "infModal/rodo"
	emitente, dono = x.documento("emit"), x.documento(f"{rodo}/veicTracao/prop")
	tipo = x.t("ide/tpTransp")
	if dono:
		if len(dono) == 11 and tipo != "2":
			yield "743"
		if len(dono) == 14 and tipo not in ("1", "3"):
			yield "744"
		if dono == emitente:
			yield "740"
		if x.documento(f"{rodo}/infANTT/infContratante") != emitente or len(x.todos("infContratante")) != 1:
			yield "741"
		if not documento_valido(dono):
			yield "718"
	elif tipo:
		yield "745"
	for reboque in x.todos("veicReboque"):
		do_reboque = x.t("prop/CNPJ", reboque) or x.t("prop/CPF", reboque)
		if do_reboque and not documento_valido(do_reboque):
			yield "719"
	if x.t(f"{rodo}/veicTracao/tpRod") == "03" and not x.todos("veicReboque"):
		yield "523"
	if not all(documento_valido(x.t("CPF", c)) for c in x.todos("condutor")):
		yield "645"
	if not x.t(f"{rodo}/infANTT/RNTRC"):
		yield "688"
	if x.el(f"{rodo}/infANTT/infCIOT") is None:
		yield "304"
	elif not documento_valido(x.documento(f"{rodo}/infANTT/infCIOT")):
		yield "716"
	contratante = x.documento(f"{rodo}/infANTT/infContratante")
	if contratante and not documento_valido(contratante):
		yield "717"
	for vale in x.todos("valePed"):
		if not x.t("categCombVeic", vale):
			yield "731"
		if not documento_valido(x.t("disp/CNPJForn", vale)):
			yield "732"
		if not documento_valido(x.t("disp/CNPJPg", vale) or x.t("disp/CPFPg", vale)):
			yield "734"
	if x.el("seg") is None:
		yield "698"
	elif not (x.t("seg/nApol") and x.t("seg/nAver") and x.t("seg/infSeg/CNPJ")):
		yield "699"
	elif x.t("seg/infResp/respSeg") == "2" and not x.documento("seg/infResp"):
		yield "542"
	if x.el("prodPred") is None:
		yield "725"
	elif documentos == 1:
		if x.el("prodPred/infLotacao") is None:
			yield "726"
		if not x.t("prodPred/NCM"):
			yield "301"
	yield from _pagamento(x)


def _pagamento(x):
	pagamento = x.el("infModal/rodo/infANTT/infPag")
	if pagamento is None:
		yield "303"
		return
	contrato = Decimal(x.t("vContrato", pagamento))
	if not documento_valido(x.t("CNPJ", pagamento) or x.t("CPF", pagamento)):
		yield "727"
	if sum(Decimal(c.text) for c in pagamento.iterfind("{*}Comp/{*}vComp")) != contrato:
		yield "746"
	parcelas, adiantamento = pagamento.findall("{*}infPrazo"), Decimal(x.t("vAdiant", pagamento) or 0)
	if x.t("indPag", pagamento) == "0":
		if parcelas:
			yield "729"
		if adiantamento:
			yield "739"
		return
	if not parcelas:
		yield "724"
		return
	vencimentos = [x.t("dVenc", p) for p in parcelas]
	if [int(x.t("nParcela", p)) for p in parcelas] != list(range(1, len(parcelas) + 1)):
		yield "735"
	if min(vencimentos) < x.t("ide/dhEmi")[:10]:
		yield "736"
	if vencimentos != sorted(set(vencimentos)):
		yield "737"
	if sum(Decimal(x.t("vParcela", p)) for p in parcelas) + adiantamento != contrato:
		yield "738"


def _outro_aberto(x):
	"""O MDF-e ainda aberto do mesmo emitente (F85 a F88)."""
	if x.so_o_xml:
		return
	nota, mdfe = frappe.qb.DocType("Nota"), frappe.qb.DocType("Documento da Nota")
	de_quem = frappe.db.get_value("Emitente", {"cnpj" if len(x.documento("emit")) == 14 else "cpf": x.documento("emit")})
	abertos = (
		frappe.qb.from_(mdfe).join(nota).on(nota.name == mdfe.parent).select(mdfe.xml, mdfe.autorizado_em)
		.where((mdfe.tipo == "MDF-e") & (mdfe.situacao == "Autorizado") & (nota.emitente == de_quem) & (mdfe.ambiente == "Simulado") & (mdfe.chave != x.inf.get("Id")[-44:]))
	).run(as_dict=True)  # fmt: skip
	for linha in abertos:
		aberto, dias = _Doc(etree.fromstring(linha.xml.encode())), (now_datetime() - linha.autorizado_em).days
		if dias >= 30:
			yield "686"
		if aberto.t("infModal/rodo/veicTracao/placa") != x.t("infModal/rodo/veicTracao/placa"):
			continue
		de, para = aberto.t("ide/UFIni"), aberto.t("ide/UFFim")
		if para == x.t("ide/UFFim"):
			yield "611"
		if (para, de) == (x.t("ide/UFIni"), x.t("ide/UFFim")):
			yield "662"
		if dias >= 5 and len(aberto.todos("infPercurso")) <= 2:
			yield "462"


# --- NFS-e ---


def _nfse(x):
	prest, toma = x.documento("prest"), x.documento("toma")
	federal = ("2" if x.t("prest/CNPJ") else "1") + prest.rjust(14, "0")
	if x.inf.get("Id") != f"DPS{x.t('cLocEmi')}{federal}{x.t('serie'):0>5}{x.t('nDPS'):0>15}":
		yield "E0004"
	if datetime.fromisoformat(x.t("dhEmi")) > datetime.now(dfe.BRASILIA) + timedelta(minutes=1):
		yield "E0008"
	if x.t("dCompet") > x.t("dhEmi")[:10]:
		yield "E0015"
	if not 1 <= int(x.t("serie")) <= 49999:  # a faixa do aplicativo próprio
		yield "E0010"
	if not documento_valido(prest):
		yield "E0080" if x.t("prest/CNPJ") else "E0096"
	if x.t("prest/xNome"):
		yield "E0121"
	regime = x.t("prest/regTrib/opSimpNac")
	if (regime == "3") != bool(x.t("prest/regTrib/regApTribSN")):
		yield "E0166" if regime == "3" else "E0162"
	if regime == "2" and x.t("prest/regTrib/regEspTrib") != "0":
		yield "E0174"
	if not documento_valido(toma):
		yield "E0188" if x.t("toma/CNPJ") else "E0206"
	if toma == prest:
		yield "E0202"
	if not x.t("toma/xNome"):
		yield "E0233"
	if x.t("valores/trib/tribMun/pAliq"):  # sem retenção na fonte, ninguém informa a alíquota
		yield {"1": "E0617", "2": "E0600", "3": "E0625"}[regime]
	if regime == "2" and x.el("valores/trib/tribFed") is not None:
		yield "E0676"
	total = "valores/trib/totTrib"
	if x.el(f"{total}/indTotTrib") is not None and regime != "2":
		yield "E0712" if regime == "3" else "E0713"
	if x.el(f"{total}/pTotTribSN") is not None and regime != "3":
		yield "E0713" if regime == "1" else "E0710"
	yield from _ibs_e_cbs_do_servico(x, regime)


def _ibs_e_cbs_do_servico(x, regime):
	if x.el("IBSCBS") is None:
		desde = date(2026, 10, 1) if regime == "1" else tributos.ANO_2027
		if x.t("dCompet") >= str(desde):
			yield "E0855"
		return
	if not x.t("serv/cServ/cNBS"):
		yield "E0322"
	cst, operacao = x.t("IBSCBS/valores/trib/CST"), x.t("IBSCBS/cIndOp")
	if not x.t("IBSCBS/valores/trib/cClassTrib").startswith(cst):
		yield "E0959"
	tributada = cst == tributos.TRIBUTADO[0]
	if tributada != bool(operacao):
		yield "E0860" if tributada else "E0859"
	if operacao and not operacao.startswith("07"):  # transporte de carga: 070101 e 070102
		yield "E0901"


REGRAS = {"CTe": _cte, "CTeSimp": _cte, "MDFe": _mdfe, "DPS": _nfse}
