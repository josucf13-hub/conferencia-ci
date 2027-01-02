"""Compara um CT-e, MDF-e ou NFS-e autorizado de verdade com o que o app montaria com os mesmos dados.

	cd <bench>/sites && ../env/bin/python -m rota.emissor.comparar_xml /caminho/do/arquivo.xml

Lê só o arquivo: não grava nada, não abre site e não fala com ninguém. O arquivo tem dado de terceiro e nunca entra no repositório.
A saída mostra os campos e não os valores; com --valores ela mostra os dois, e aí também não sai do computador.

Os impostos do documento real são copiados, e não calculados: a tabela de ICMS e a Calculadora vivem no site. A conta deles é conferida
pelas regras de recusas.py, que não podem recusar um documento que a SEFAZ autorizou.
"""

import argparse
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from lxml import etree

from rota.emissor import dfe, nfse, recusas

# Mudam em todo documento, sem ser diferença de leiaute: o programa, quem responde por ele, as assinaturas e o endereço do QR Code
SEMPRE = {"verProc", "verAplic", "infRespTec", "infPAA", "Signature", "qrCodCTe", "qrCodMDFe"}
PELA_IDADE = {"228", "518"}  # a emissão atrasada e o CT-e do manifesto com mais de 6 meses contam da data de hoje, e o arquivo pode ser antigo
ENDERECO = {
	"logradouro": "xLgr", "numero": "nro", "complemento": "xCpl", "bairro": "xBairro", "cod_mun": "cMun", "municipio": "xMun", "cep": "CEP", "uf": "UF",
}  # fmt: skip


class NaoCompara(Exception):
	"""O documento é de um tipo que o app não emite."""


def _nome(el):
	return etree.QName(el).localname


def documento(xml):
	"""O CTe, CTeSimp, MDFe ou DPS de dentro do arquivo, com ou sem o protocolo."""
	raiz = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=True))
	achado = next((el for el in raiz.iter(etree.Element) if _nome(el) in recusas.REGRAS), None)
	if achado is None:
		raise NaoCompara(f"O arquivo é um {_nome(raiz)}, e o app não emite esse documento.")
	return etree.fromstring(etree.tostring(achado, with_tail=False))


def _grupo(el):
	"""{tag: valor ou {subgrupo}}, o contrário de dfe._grupo."""
	return None if el is None else {_nome(f): _grupo(f) if len(f) else f.text for f in el}


class _Leitor(recusas._Doc):
	def um(self, caminho, base=None):
		return self.t(caminho, base) or None

	def doc(self, base):
		return self.t("CNPJ", base) or self.t("CPF", base)

	def endereco(self, base):
		return {campo: self.t(tag, base) for campo, tag in ENDERECO.items()}

	def parte(self, caminho):
		el = self.el(caminho)
		if el is None:
			return None
		local = next(f for f in el if _nome(f).startswith("ender"))
		return {"documento": self.doc(el), "ie": self.t("IE", el), "nome": self.t("xNome", el), **self.endereco(local)}

	def emitente(self):
		p = self.parte("emit")
		return {"cnpj": p["documento"], "ie": p["ie"], "nome": p["nome"], "crt": self.t("emit/CRT"), "endereco": p}

	def comum(self, numero, codigo, qrcode):
		return {
			"ambiente": int(self.t("ide/tpAmb")), "emissao": datetime.fromisoformat(self.t("ide/dhEmi")), "serie": self.t("ide/serie"),
			"numero": self.t(f"ide/{numero}"), "codigo": self.t(f"ide/{codigo}"), "emitente": self.emitente(),
			"paa": self.el("infPAA") is not None, "url_qrcode": (self.raiz.findtext(f".//{{*}}{qrcode}") or "").split("?")[0],
		}  # fmt: skip


def _cte(x):
	if x.t("ide/mod") != "57" or x.t("ide/modal") != "01":
		raise NaoCompara("O app só emite CT-e modelo 57 no modal rodoviário.")
	simples = _nome(x.raiz) == "CTeSimp"
	norm = x.inf if simples else x.el("infCTeNorm")
	d = x.comum("nCT", "cCT", "qrCodCTe") | {
		"cfop": x.t("ide/CFOP"), "natureza": x.t("ide/natOp"), "observacao": x.um("compl/xObs"),
		"toma": x.t("toma/toma" if simples else "ide/toma3/toma") or "4", "ind_ie_toma": x.t("toma/indIEToma" if simples else "ide/indIEToma"),
		"valor_frete": x.t("total/vTPrest" if simples else "vPrest/vTPrest"), "tp_regime_ibscbs": x.um("emit/tpRegimeIBSCBS"),
		"icms": _grupo(x.el("imp/ICMS")) or {}, "partilha": _grupo(x.el("imp/ICMSUFFim")),
		"cte_complementado": x.um("infCteComp/chCTe"),
	}  # fmt: skip
	if norm is not None:
		d |= {
			"valor_carga": x.t("infCarga/vCarga", norm), "produto": x.t("infCarga/proPred", norm), "peso": x.t("infCarga/infQ/qCarga", norm) or "0",
			"rntrc": x.t("infModal/rodo/RNTRC", norm), "cte_substituido": x.um("infCteSub/chCte", norm),
			"altera_tomador": x.um("infCteSub/indAlteraToma", norm),
		}  # fmt: skip
	if simples:
		dets = x.todos("det")
		return d | {
			"origem": {"uf": x.t("ide/UFIni")}, "destino": {"uf": x.t("ide/UFFim")}, "pagador": x.parte("toma"),
			"itens": [{
				"origem": {"cod_mun": x.t("cMunIni", i), "municipio": x.t("xMunIni", i)}, "destino": {"cod_mun": x.t("cMunFim", i), "municipio": x.t("xMunFim", i)},
				"valor_frete": x.t("vPrest", i), "cte_transportadora": x.um("infDocAnt/chCTe", i), "nfes": [n.text for n in i.findall("{*}infNFe/{*}chNFe")],
			} for i in dets],
			"ibscbs_dos_itens": [_grupo(x.el("IBSCBS", i)) for i in dets], "ibscbs": _grupo(x.el("det/IBSCBS")), "ibscbs_total": _grupo(x.el("total/IBSCBSTot")),
		}  # fmt: skip
	anterior = x.el("infCTeNorm/docAnt/emiDocAnt")
	return d | {
		**{ponta: {"cod_mun": x.t(f"ide/cMun{p}"), "municipio": x.t(f"ide/xMun{p}"), "uf": x.t(f"ide/UF{p}")} for ponta, p in (("origem", "Ini"), ("destino", "Fim"))},
		"tomador": x.parte("ide/toma4"), "ibscbs": _grupo(x.el("imp/IBSCBS")),
		**{papel: x.parte(tag) for papel, tag in (("remetente", "rem"), ("expedidor", "exped"), ("recebedor", "receb"), ("destinatario", "dest"))},
		"nfes": [n.text for n in x.raiz.findall(".//{*}infNFe/{*}chave")], "declaracao": x.t("infCTeNorm/infDoc/infOutros/descOutros"),
		"doc_anterior": None if anterior is None else {
			"chave": x.t("idDocAnt/idDocAntEle/chCTe", anterior),
			"emitente": {"documento": x.doc(anterior), "ie": x.t("IE", anterior), "uf": x.t("UF", anterior), "nome": x.t("xNome", anterior)},
		},
	}  # fmt: skip


def _mdfe(x):
	if x.t("ide/modal") != "1":
		raise NaoCompara("O app só emite MDF-e no modal rodoviário.")
	rodo = x.el("infModal/rodo")
	antt, pag, seg, vale = x.el("infANTT", rodo), x.el("infANTT/infPag", rodo), x.el("seg"), x.el("infANTT/valePed", rodo)

	def veiculo(el):
		dono = x.el("prop", el)
		return {
			"placa": x.t("placa", el), "tara": x.t("tara", el) or 0, "cap_kg": x.t("capKG", el) or 0, "cap_m3": x.um("capM3", el), "tp_rod": x.t("tpRod", el),
			"tp_car": x.t("tpCar", el), "uf": x.t("UF", el), "renavam": x.um("RENAVAM", el),
			"proprietario": None if dono is None else {"documento": x.doc(dono), "rntrc": x.t("RNTRC", dono), "nome": x.t("xNome", dono), "ie": x.t("IE", dono)},
		}  # fmt: skip

	parcelas = [] if pag is None else [{"vencimento": x.t("dVenc", p), "valor": x.t("vParcela", p)} for p in pag.findall("{*}infPrazo")]
	return x.comum("nMDF", "cMDF", "qrCodMDFe") | {
		"origem": {"uf": x.t("ide/UFIni")}, "destino": {"uf": x.t("ide/UFFim")}, "percurso": x.textos("UFPer"),
		"carregamentos": [{"cod_mun": x.t("cMunCarrega", m), "municipio": x.t("xMunCarrega", m)} for m in x.todos("infMunCarrega")],
		"descargas": [{
			"cod_mun": x.t("cMunDescarga", m), "municipio": x.t("xMunDescarga", m), "ctes": [c.text for c in m.findall("{*}infCTe/{*}chCTe")],
			"parcial": [n.text for n in m.findall("{*}infCTe/{*}infNFePrestParcial/{*}chNFe")],
		} for m in x.todos("infMunDescarga")],
		"rntrc": x.t("RNTRC", antt), "ciot": x.t("infCIOT/CIOT", antt), "ciot_documento": x.doc(x.el("infCIOT", antt)) if x.el("infCIOT", antt) is not None else "",
		"vale_pedagio": None if vale is None else {
			"fornecedor": x.t("disp/CNPJForn", vale), "pagador": x.t("disp/CPFPg", vale) or x.t("disp/CNPJPg", vale), "comprovante": x.t("disp/nCompra", vale),
			"valor": x.t("disp/vValePed", vale) or "0", "categoria": x.t("categCombVeic", vale),
		},
		"valor_frete": (x.t("vContrato", pag) if pag is not None else "") or "0",
		"pagamento": {"nome": "", "documento": ""} if pag is None else {
			"nome": x.t("xNome", pag), "documento": x.doc(pag), "pix": x.um("infBanc/PIX", pag), "banco": x.t("infBanc/codBanco", pag),
			"agencia": x.t("infBanc/codAgencia", pag), "prazo": {"adiantamento": x.um("vAdiant", pag), "parcelas": parcelas} if parcelas else None,
		},
		"veiculo": veiculo(x.el("veicTracao", rodo)), "reboques": [veiculo(r) for r in rodo.findall("{*}veicReboque")],
		"condutor": {"nome": x.t("veicTracao/condutor/xNome", rodo), "cpf": x.t("veicTracao/condutor/CPF", rodo)},
		"seguro": {"responsavel": "", "documento_responsavel": "", "seguradora": "", "cnpj_seguradora": "", "apolice": "", "averbacoes": []} if seg is None else {
			"responsavel": x.t("infResp/respSeg", seg), "documento_responsavel": x.doc(x.el("infResp", seg)), "seguradora": x.t("infSeg/xSeg", seg),
			"cnpj_seguradora": x.t("infSeg/CNPJ", seg), "apolice": x.t("nApol", seg), "averbacoes": [a.text for a in seg.findall("{*}nAver")],
		},
		"tipo_carga": x.t("prodPred/tpCarga"), "produto": x.t("prodPred/xProd"), "ncm": x.t("prodPred/NCM"),
		"cep_carga": x.t("prodPred/infLotacao/infLocalCarrega/CEP"), "cep_descarga": x.t("prodPred/infLotacao/infLocalDescarrega/CEP"),
		"valor_carga": x.t("tot/vCarga"), "peso": x.t("tot/qCarga"), "observacoes": x.um("infAdic/infCpl"),
	}  # fmt: skip


def _dps(x):
	regime = (x.t("prest/regTrib/opSimpNac"), x.um("prest/regTrib/regApTribSN"))
	crt = next((c for c, r in nfse.SIMPLES.items() if tuple(r) == regime), "3")
	total = _grupo(x.el("valores/trib/totTrib"))
	classe = _grupo(x.el("IBSCBS/valores/trib/gIBSCBS")) or _grupo(x.el("IBSCBS/valores/trib"))
	return {
		"ambiente": x.t("tpAmb"), "emissao": datetime.fromisoformat(x.t("dhEmi")), "serie": int(x.t("serie")), "numero": int(x.t("nDPS")),
		"emitente": {"cnpj": x.doc(x.el("prest")), "im": x.um("prest/IM"), "crt": crt, "endereco": {"cod_mun": x.t("cLocEmi")}},
		"toma": "0", "remetente": {"documento": x.doc(x.el("toma")), "nome": x.t("toma/xNome")}, "tipo_carga": "",
		"origem": {"cod_mun": x.t("serv/locPrest/cLocPrestacao"), "municipio": "", "uf": ""}, "produto": "", "ciot": "", "ciot_documento": "",
		"valor_frete": x.t("valores/vServPrest/vServ"), "total_tributos": total, "ibscbs": classe if classe and "CST" in classe else None,
	}  # fmt: skip


MONTAR = {"CTe": (_cte, dfe.montar_cte), "CTeSimp": (_cte, dfe.montar_cte), "MDFe": (_mdfe, dfe.montar_mdfe), "DPS": (_dps, nfse.montar_dps)}


def _campos(raiz):
	"""{caminho: [valores]}, sem o que muda em todo documento."""
	campos = {}

	def descer(el, caminho):
		if not isinstance(el.tag, str) or _nome(el) in SEMPRE:
			return
		caminho = f"{caminho}/{_nome(el)}".lstrip("/")
		for nome, valor in el.attrib.items():
			campos.setdefault(f"{caminho}@{nome}", []).append(valor)
		if len(el):
			for filho in el:
				descer(filho, caminho)
		else:
			campos.setdefault(caminho, []).append(" ".join((el.text or "").split()))

	descer(raiz, "")
	return campos


def _igual(a, b):
	"""Número com mais ou menos zeros no fim é o mesmo número."""
	numero = re.compile(r"\d+\.\d+")
	return a == b or bool(numero.fullmatch(a) and numero.fullmatch(b) and float(a) == float(b))


def comparar(xml):
	"""([códigos com que o app recusaria], [(o que aconteceu, campo, no real, no app)])."""
	real = documento(xml)
	ler, montar = MONTAR[_nome(real)]
	_chave, nosso = montar(ler(_Leitor(real)))
	do_real, do_app = _campos(real), _campos(etree.fromstring(etree.tostring(nosso)))
	diferencas = []
	for campo in [*do_real, *(c for c in do_app if c not in do_real)]:
		a, b = do_real.get(campo, []), do_app.get(campo, [])
		if len(a) == len(b) and all(_igual(x, y) for x, y in zip(a, b, strict=True)):
			continue
		o_que = "só no real" if not b else "só no app" if not a else "diferente"
		diferencas.append((o_que, campo, a, b))
	return [c for c in recusas.todas(etree.tostring(real), so_o_xml=True) if c not in PELA_IDADE], diferencas


def main(linha_de_comando=None):
	leitor = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	leitor.add_argument("arquivo", type=Path)
	leitor.add_argument("--valores", action="store_true", help="mostra os valores, que têm dado de terceiro")
	opcoes = leitor.parse_args(linha_de_comando)
	try:
		codigos, diferencas = comparar(opcoes.arquivo.read_bytes())
	except NaoCompara as erro:
		print(erro)
		return
	print(f"O app recusaria este documento com {', '.join(codigos)}, e ele foi autorizado: confira a regra." if codigos else "O app não recusaria este documento.")
	for o_que, n in Counter(d[0] for d in diferencas).items():
		print(f"{o_que}: {n}")
	for o_que, campo, a, b in diferencas:
		print(f"  {o_que}: {campo}" + (f" | real {a} | app {b}" if opcoes.valores else ""))
	if not diferencas:
		print("Os campos são iguais.")


if __name__ == "__main__":
	main()
