"""Cada regra de recusas.py quebrada num XML bom, com o código que o MOC dá a ela."""

import copy
import csv
import datetime
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime
from lxml import etree

from rota.emissor import dfe, nfse, recusas
from rota.emissor.test_dfe import dados, endereco

NFE = "52261233444555000181550010000012371000012376"
CTE = f"52{datetime.datetime.now(dfe.BRASILIA):%y%m}11222333000181570010000000011123456780"  # do mês: a 518 recusa CT-e de mais de 6 meses
CTE = CTE[:43] + dfe.digito(CTE[:43])
DA_TRANSPORTADORA = "52261299888777000100570010000007771123456789"
ERRADO = "33444555000172"
GO, MG = "5208707", "3170206"
SO_DUAS_CASAS = {"vBC": "1500.00", "gIBSUF": {"pIBSUF": "0.10", "vIBSUF": "1.50"}, "gIBSMun": {"pIBSMun": "0.00", "vIBSMun": "0.00"},
	"vIBS": "1.50", "gCBS": {"pCBS": "0.90", "vCBS": "13.50"}}  # fmt: skip
IBSCBS = {"CST": "000", "cClassTrib": "000001", "gIBSCBS": SO_DUAS_CASAS}


def agora():
	"""A hora do teste, e não a de quando o arquivo carregou: a suíte leva mais tempo que a folga das regras."""
	return datetime.datetime.now(dfe.BRASILIA).replace(microsecond=0)


def el(raiz, caminho):
	return raiz[0].find("/".join(f"{{*}}{p}" for p in caminho.split("/")))


def mudado(raiz, mudancas):
	"""Uma cópia do XML com cada {caminho: valor}: None tira o elemento; "+" repete; "<x/>" entra depois."""
	nova = copy.deepcopy(raiz)
	for caminho, valor in mudancas.items():
		alvo = el(nova, caminho)
		assert alvo is not None, caminho
		if valor is None:
			alvo.getparent().remove(alvo)
		elif valor == "+":
			alvo.addnext(copy.deepcopy(alvo))
		elif valor.startswith("<"):
			alvo.addnext(etree.fromstring(valor))
		else:
			alvo.text = valor
	return nova


class Mutacoes:
	"""Também usada em test_simplificado.py, com o XML que o app emitiu."""

	def conferir(self, raiz, casos):
		self.assertIsNone(recusas.recusa(etree.tostring(raiz)))
		for codigo, mudancas in casos:
			with self.subTest(codigo=codigo, **{k.replace("/", "_"): v for k, v in mudancas.items()}):
				self.assertEqual(recusas.recusa(etree.tostring(mudado(raiz, mudancas))), codigo)


class TestRecusas(Mutacoes, unittest.TestCase):
	def cte(self, **mudancas):
		return dfe.montar_cte(dados(emissao=agora(), **mudancas))[1]

	@patch.object(recusas.tributos, "INICIO_GTRIBSN", datetime.date(2099, 1, 1))  # 316, 321 e 326 só valem com a alíquota de teste
	def test_cte(self):
		icms = {"ICMS00": {"CST": "00", "vBC": "1500.00", "pICMS": "12.00", "vICMS": "180.00"}}
		futuro = (agora() + datetime.timedelta(minutes=30)).isoformat()
		self.conferir(self.cte(icms=icms, ibscbs=IBSCBS), [
			("670", {"ide/serie": "895"}), ("212", {"ide/dhEmi": futuro}), ("732", {"ide/mod": "58"}), ("247", {"ide/cUF": "31"}),
			("227", {"ide/nCT": "999"}), ("253", {"ide/cDV": "x"}), ("229", {"emit/IE": "0000"}), ("911", {"ide/procEmi": "4"}),
			("712", {"emit/enderEmit/cMun": MG}), ("713", {"emit/enderEmit/cMun": "5299999"}), ("493", {"ide/cMunEnv": MG}),
			("415", {"rem/CNPJ": ERRADO}), ("208", {"dest/CNPJ": ERRADO}), ("418", {"rem/enderReme/cMun": MG}),
			("532", {"rem/enderReme/cMun": "5299999"}), ("424", {"dest/enderDest/cMun": GO}), ("533", {"dest/enderDest/cMun": "3199999"}),
			("646", {"rem/xNome": "REMETENTE"}), ("649", {"dest/xNome": "DESTINATARIO"}), ("456", {"ide/cMunIni": MG}),
			("541", {"ide/cMunIni": "5299999"}), ("414", {"ide/cMunFim": GO}), ("542", {"ide/cMunFim": "3199999"}),
			("460", {"rem": None}), ("461", {"ide/toma3/toma": "1"}), ("462", {"ide/toma3/toma": "2"}),
			("463", {"ide/toma3/toma": "3", "dest": None}), ("481", {"rem/IE": None}), ("482", {"ide/indIEToma": "2"}),
			("617", {"ide/indIEToma": "2", "rem/IE": "ISENTO"}), ("527", {"infCTeNorm/infDoc/infNFe": "+"}),
			("843", {"infCTeNorm/infDoc/infNFe/chave": NFE[:-1] + "0"}), ("693", {"infCTeNorm/infDoc": None}),
			("694", {"ide/tpServ": "3"}), ("521", {"ide/tpServ": "1"}), ("470", {"dest": None}), ("581", {"infCTeNorm/infCarga/vCarga": None}),
			("519", {"ide/CFOP": "5353"}), ("908", {"ide/CFOP": "6932"}), ("650", {"vPrest/vTPrest": "10000000.00"}),
			("675", {"imp/ICMS/ICMS00/vICMS": "181.00"}), ("316", {"imp/IBSCBS/gIBSCBS/gIBSUF/pIBSUF": "0.20"}),
			("318", {"imp/IBSCBS/gIBSCBS/gIBSUF/vIBSUF": "9.00"}), ("321", {"imp/IBSCBS/gIBSCBS/gIBSMun/pIBSMun": "0.10"}),
			("323", {"imp/IBSCBS/gIBSCBS/gIBSMun/vIBSMun": "9.00"}), ("317", {"imp/IBSCBS/gIBSCBS/vIBS": "9.00"}),
			("326", {"imp/IBSCBS/gIBSCBS/gCBS/pCBS": "11.20"}), ("327", {"imp/IBSCBS/gIBSCBS/gCBS/vCBS": "9.00"}),
			("531", {"vPrest/vRec": "9000.00"}), ("315", {"imp/IBSCBS/gIBSCBS": None}), ("360", {"imp/vTotDFe": None}), ("458", {"ide/tpCTe": "3", "infCTeNorm": None}), ("505", {"ide/tpCTe": "3"}),
		])  # fmt: skip
		velho = dfe.montar_cte(dados(emissao=agora() - datetime.timedelta(hours=169)))[1]
		self.assertEqual(recusas.recusa(etree.tostring(velho)), "228")
		sem_qr = self.cte()
		sem_qr[1][0].text = sem_qr[1][0].text.replace("chCTe=5", "chCTe=3")
		self.assertEqual(recusas.recusa(etree.tostring(sem_qr)), "852")
		sem_qr[1][0].text = self.cte()[1][0].text + "&sign=abc"
		self.assertEqual(recusas.recusa(etree.tostring(sem_qr)), "854")
		sem_qr[1][0].text = ""
		self.assertEqual(recusas.recusa(etree.tostring(sem_qr)), "850")

	def test_quem_paga_quem_pega_e_quem_recebe(self):
		outro = {"documento": "99888777000100", "ie": "102233446", "nome": "OUTRO", **endereco()}
		anterior = {"chave": DA_TRANSPORTADORA, "emitente": {"documento": "99888777000100", "nome": "TRANSPORTADORA"}}
		self.conferir(self.cte(toma="4", tomador=outro, doc_anterior=anterior, expedidor=outro, recebedor=outro, cfop="6351"), [
			("444", {"ide/toma4/CNPJ": ERRADO}), ("447", {"ide/toma4/enderToma/cMun": MG}), ("536", {"ide/toma4/enderToma/cMun": "5299999"}),
			("428", {"exped/CNPJ": ERRADO}), ("431", {"exped/enderExped/cMun": MG}), ("534", {"exped/enderExped/cMun": "5299999"}),
			("647", {"exped/xNome": "X"}), ("436", {"receb/CNPJ": ERRADO}), ("439", {"receb/enderReceb/cMun": MG}),
			("535", {"receb/enderReceb/cMun": "5299999"}), ("648", {"receb/xNome": "X"}), ("474", {"exped": None}), ("475", {"receb": None}),
			("844", {"infCTeNorm/docAnt/emiDocAnt/idDocAnt/idDocAntEle/chCTe": NFE}),
			("543", {"infCTeNorm/docAnt/emiDocAnt/idDocAnt/idDocAntEle/chCTe": "+"}),
			("733", {"infCTeNorm/docAnt/emiDocAnt/CNPJ": "44555666000181"}), ("745", {"ide/toma4/CNPJ": "44555666000181"}),
		])  # fmt: skip
		self.assertEqual(recusas.recusa(etree.tostring(mudado(self.cte(doc_anterior=anterior, cfop="6351"), {"ide/tpServ": "0"}))), "747")
		pessoa = {"documento": "52998224725", "nome": "PESSOA", **endereco()}
		self.assertEqual(recusas.recusa(etree.tostring(mudado(self.cte(remetente=pessoa, ind_ie_toma="9"), {"rem/CPF": "52998224726"}))), "416")

	def test_substituto_e_complementar_repetem_o_cte_corrigido(self):
		original = etree.tostring(dfe.montar_cte(dados(emissao=agora()))[1]).decode()

		def recusado(raiz, mudancas, situacao="Autorizado", xml=original, dias=0):
			antes = frappe._dict(xml=xml, situacao=situacao, autorizado_em=now_datetime() - datetime.timedelta(days=dias))
			with patch.object(recusas, "frappe") as falso:
				falso.db.get_value.return_value = antes if xml else None
				return recusas.recusa(etree.tostring(mudado(raiz, mudancas)))

		novo = {"numero": 2, "codigo": 87654321}
		outra_ie = original.replace("101234562", "102233446")
		mg = {"origem": {"cod_mun": MG, "municipio": "Uberlândia", "uf": "MG"}, "cfop": "5932"}
		for raiz, codigos in (
			(self.cte(cte_substituido=CTE, **novo), {
				"chave": "847", "sem": "568", "cancelado": "569", "tipo": "571", "emit": "510", "ie": "553", "rem": "511", "dest": "512",
				"inicio": "559", "servico": "834",
			}),
			(self.cte(cte_complementado=CTE, **novo), {
				"chave": "849", "sem": "267", "cancelado": "655", "tipo": "491", "emit": "269", "ie": "805", "rem": "800", "dest": "801",
				"inicio": "811", "servico": "835",
			}),
		):  # fmt: skip
			campo = "infCTeNorm/infCteSub/chCte" if codigos["sem"] == "568" else "infCteComp/chCTe"
			with self.subTest(codigos["sem"]):
				self.assertIsNone(recusado(raiz, {}))
				self.assertEqual(recusado(raiz, {campo: CTE[:-1] + "x"}), codigos["chave"])
				self.assertEqual(recusado(raiz, {}, xml=None), codigos["sem"])
				self.assertEqual(recusado(raiz, {}, situacao="Cancelado"), codigos["cancelado"])
				self.assertEqual(recusado(raiz, {}, xml=original.replace("<tpCTe>0", "<tpCTe>1")), codigos["tipo"])
				self.assertEqual(recusado(raiz, {}, xml=original.replace("11222333000181", "99888777000100")), codigos["emit"])
				self.assertEqual(recusado(raiz, {}, xml=outra_ie), codigos["ie"])
				self.assertEqual(recusado(raiz, {"rem/CNPJ": "99888777000100"}), codigos["rem"])
				self.assertEqual(recusado(raiz, {"emit": f"<infRespTec><CNPJ>{ERRADO}</CNPJ></infRespTec>"}), "836")
				self.assertEqual(recusado(raiz, {"dest/CNPJ": "99888777000100"}), codigos["dest"])
				self.assertEqual(recusado(raiz, {}, xml=original.replace("<UFIni>GO", "<UFIni>MG")), codigos["inicio"])
				self.assertEqual(recusado(raiz, {}, xml=original.replace("<tpServ>0", "<tpServ>1")), codigos["servico"])
		substituto = self.cte(cte_substituido=CTE, **novo)
		self.assertEqual(recusado(substituto, {}, dias=61), "563")
		self.assertIsNone(recusado(substituto, {}, dias=59.95))  # a hora é a do site: no servidor em UTC, o prazo não encolhe 3 h
		self.assertEqual(recusado(substituto, {}, xml=original.replace(NFE, CTE)), "734")
		self.assertEqual(recusado(self.cte(cte_substituido=CTE, toma="3", **novo), {}), "738")
		self.assertEqual(recusado(self.cte(cte_substituido=CTE, altera_tomador=True, **novo), {}), "742")
		self.assertIsNone(recusado(self.cte(cte_substituido=CTE, altera_tomador=True, toma="3", **novo), {}))
		self.assertEqual(recusado(self.cte(**mg), {"ide/CFOP": "5353"}), "524")

	def mdfe(self, **mudancas):
		base = {"codigo": 87654321, "ctes": [CTE], "veiculo": {"placa": "ABC1D23", "tara": 9000, "tp_rod": "01", "tp_car": "02", "uf": "GO"}}
		return dfe.montar_mdfe(dados(**{"emissao": agora(), **base, **mudancas}))[1]

	def sem_banco(self):
		"""O CT-e da carga está autorizado, e nenhum outro MDF-e está aberto."""
		falso = self.enterContext(patch.object(recusas, "frappe"))
		self.enterContext(patch.object(recusas, "_outro_aberto", return_value=()))
		falso.db.get_value.return_value = frappe._dict(situacao="Autorizado", xml="<CTe/>")
		return falso

	def dps(self, regime, total, ibscbs=None):
		d = dados(emissao=agora(), serie=1, numero=1, tipo_carga="05", total_tributos=total, ibscbs=ibscbs)
		d["emitente"] = {**d["emitente"], "crt": regime}
		with patch.object(nfse, "_", str):  # sem site, sem tradução
			return nfse.montar_dps(d)[1]

	def test_nfse(self):
		iva, percentual = {"CST": "000", "cClassTrib": "000001"}, {"pTotTrib": {"pTotTribFed": 1, "pTotTribEst": 0, "pTotTribMun": 2}}
		trib, regime, ibs = "valores/trib", "prest/regTrib", "IBSCBS/valores/trib"
		futuro = (agora() + datetime.timedelta(minutes=30)).isoformat()
		cnpj = el(self.dps("3", percentual, iva), "prest/CNPJ").text
		self.conferir(self.dps("3", percentual, iva), [
			("E0004", {"nDPS": "2"}), ("E0008", {"dhEmi": futuro}), ("E0015", {"dCompet": "2099-01-01"}), ("E0121", {"prest/CNPJ": "<xNome>Eu</xNome>"}),
			("E0162", {f"{regime}/opSimpNac": "<regApTribSN>1</regApTribSN>"}), ("E0188", {"toma/CNPJ": ERRADO}), ("E0202", {"toma/CNPJ": cnpj}),
			("E0233", {"toma/xNome": None}), ("E0617", {f"{trib}/tribMun/tpRetISSQN": "<pAliq>2.00</pAliq>"}),
			("E0713", {f"{trib}/totTrib/pTotTrib": "<indTotTrib>0</indTotTrib>"}), ("E0713", {f"{trib}/totTrib/pTotTrib": "<pTotTribSN>6.00</pTotTribSN>"}),
			("E0322", {"serv/cServ/cNBS": None}), ("E0860", {"IBSCBS/cIndOp": None}), ("E0859", {f"{ibs}/CST": "410", f"{ibs}/cClassTrib": "410015"}),
			("E0901", {"IBSCBS/cIndOp": "060101"}), ("E0959", {f"{ibs}/cClassTrib": "200028"}), ("E0855", {"IBSCBS": None}),
		])  # fmt: skip
		with patch.object(recusas.tributos, "ANO_2027", datetime.date(2099, 1, 1)):
			self.conferir(self.dps("1", {"pTotTribSN": 6}), [
				("E0166", {f"{regime}/regApTribSN": None}), ("E0625", {f"{trib}/tribMun/tpRetISSQN": "<pAliq>2.00</pAliq>"}),
				("E0712", {f"{trib}/totTrib/pTotTribSN": "<indTotTrib>0</indTotTrib>"}),
			])  # fmt: skip
			self.conferir(self.dps("4", {"indTotTrib": None}), [
				("E0174", {f"{regime}/regEspTrib": "1"}), ("E0600", {f"{trib}/tribMun/tpRetISSQN": "<pAliq>2.00</pAliq>"}),
				("E0676", {f"{trib}/tribMun": "<tribFed/>"}), ("E0710", {f"{trib}/totTrib/indTotTrib": "<pTotTribSN>6.00</pTotTribSN>"}),
			])  # fmt: skip
		with patch.object(recusas.tributos, "ANO_2027", datetime.date(2026, 1, 1)):
			self.assertEqual(recusas.recusa(etree.tostring(self.dps("4", {"indTotTrib": None}))), "E0855")

	def test_mdfe(self):
		falso = self.sem_banco()
		rodo, antt = "infModal/rodo", "infModal/rodo/infANTT"
		self.conferir(self.mdfe(), [
			("232", {"ide/serie": "925"}), ("227", {"ide/nMDF": "999"}), ("229", {"emit/IE": "0"}), ("911", {"ide/procEmi": "4"}),
			("407", {"emit/enderEmit/cMun": MG}), ("456", {"ide/infMunCarrega/cMunCarrega": MG}), ("685", {"ide/infMunCarrega": "+"}),
			("612", {"infDoc/infMunDescarga/cMunDescarga": GO}), ("680", {"infDoc/infMunDescarga": "+"}),
			("616", {"infDoc/infMunDescarga/infCTe": None}), ("668", {"infDoc/infMunDescarga/infCTe": "+"}), ("667", {"tot/qCTe": "2"}),
			("601", {"infDoc/infMunDescarga/infCTe/chCTe": NFE}), ("523", {f"{rodo}/veicTracao/tpRod": "03"}),
			("645", {f"{rodo}/veicTracao/condutor/CPF": "12345678900"}), ("688", {f"{antt}/RNTRC": None}), ("304", {f"{antt}/infCIOT": None}),
			("716", {f"{antt}/infCIOT/CNPJ": ERRADO}), ("698", {"seg": None}), ("699", {"seg/nApol": None}),
			("542", {"seg/infResp/CNPJ": None}), ("725", {"prodPred": None}), ("726", {"prodPred/infLotacao": None}),
			("301", {"prodPred/NCM": None}), ("303", {f"{antt}/infPag": None}), ("727", {f"{antt}/infPag/CNPJ": ERRADO}),
			("746", {f"{antt}/infPag/vContrato": "1.00"}), ("724", {f"{antt}/infPag/indPag": "1"}),
		])  # fmt: skip
		bom = etree.tostring(self.mdfe())
		falso.db.get_value.return_value = None
		self.assertEqual(recusas.recusa(bom), "671")
		falso.db.get_value.return_value = frappe._dict(situacao="Cancelado", xml="<CTe/>")
		self.assertEqual(recusas.recusa(bom), "673")

	def test_o_resto_do_mdfe(self):
		falso = self.sem_banco()
		doc = "infDoc/infMunDescarga/infCTe/chCTe"
		parcial = f"<infNFePrestParcial><chNFe>{NFE}</chNFe></infNFePrestParcial>"
		reboque = f"<veicReboque><prop><CNPJ>{ERRADO}</CNPJ></prop></veicReboque>"
		amanha, ontem = agora() + datetime.timedelta(minutes=30), agora() - datetime.timedelta(hours=25)
		self.conferir(self.mdfe(), [
			("212", {"ide/dhEmi": amanha.isoformat()}), ("524", {doc: "<indPrestacaoParcial>1</indPrestacaoParcial>"}),
			("527", {doc: parcial.replace(NFE, NFE[:-1] + "x")}), ("717", {"infModal/rodo/infANTT/infCIOT": f"<infContratante><CNPJ>{ERRADO}</CNPJ></infContratante>"}),
			("719", {"infModal/rodo/veicTracao": reboque}), ("713", {"tot": f"<infRespTec><CNPJ>{ERRADO}</CNPJ></infRespTec>"}),
		])  # fmt: skip
		self.assertEqual(recusas.recusa(etree.tostring(self.mdfe(emissao=ontem))), "228")
		self.assertEqual(recusas.recusa(etree.tostring(self.mdfe(emitente={**dados()["emitente"], "cnpj": ERRADO}))), "207")
		repetida = mudado(self.mdfe(), {doc: parcial})
		alvo = el(repetida, "infDoc/infMunDescarga/infCTe/infNFePrestParcial")
		alvo.addnext(copy.deepcopy(alvo))
		self.assertEqual(recusas.recusa(etree.tostring(repetida)), "526")
		antigo = agora() - datetime.timedelta(days=250)
		velha = f"52{antigo:%y%m}" + CTE[6:43]
		self.assertEqual(recusas.recusa(etree.tostring(mudado(self.mdfe(), {doc: velha + dfe.digito(velha)}))), "518")
		self.assertTrue(falso.db.get_value.called)

	def test_xml_com_espaco_entre_os_elementos_ou_com_prefixo(self):
		self.sem_banco()
		for raiz in (self.cte(), self.mdfe()):
			bom = etree.tostring(raiz).decode()
			self.assertIsNone(recusas.recusa(bom))
			self.assertEqual(recusas.recusa(bom.replace("><ide>", ">\n<ide>")), "599")
			ns = etree.QName(raiz).namespace
			com_prefixo = bom.replace("<ide>", f'<x:ide xmlns:x="{ns}">').replace("</ide>", "</x:ide>")
			self.assertEqual(recusas.recusa(com_prefixo), "404")

	def test_total_do_ibs_e_da_cbs_no_simplificado(self):
		sn = "<gTribSN><gIBSSN><vIBSSN>{0}</vIBSSN></gIBSSN><gCBSSN><vCBSSN>{1}</vCBSSN></gCBSSN></gTribSN>"
		itens = "".join(f"<det><IBSCBS>{sn.format(*v)}</IBSCBS></det>" for v in ((1, 2), (3, 4)))

		def codigos(total, itens=itens):
			raiz = etree.fromstring(f"<CTeSimp><infCte><ide><dhEmi>2027-04-01T00:00:00-03:00</dhEmi></ide>{itens}<total><vTotDFe>1</vTotDFe>{total}</total></infCte></CTeSimp>")
			return list(recusas._ibs_e_cbs(recusas._Doc(raiz), True))

		self.assertEqual(codigos(f"<IBSCBSTot>{sn.format(4, 6)}</IBSCBSTot>"), [])
		self.assertEqual(codigos(f"<IBSCBSTot>{sn.format(5, 6)}</IBSCBSTot>"), ["1111"])
		self.assertEqual(codigos(f"<IBSCBSTot>{sn.format(4, 5)}</IBSCBSTot>"), ["1112"])
		self.assertEqual(codigos("<IBSCBSTot/>"), ["1110"])
		self.assertEqual(codigos("<IBSCBSTot/>", ""), ["348"])

	def test_mdfe_a_prazo_com_pedagio_e_caminhao_de_terceiro(self):
		self.sem_banco()
		antt = "infModal/rodo/infANTT"
		prazo = {"adiantamento": 500, "parcelas": [
			{"vencimento": agora().date() + datetime.timedelta(days=5), "valor": 600}, {"vencimento": agora().date() + datetime.timedelta(days=9), "valor": 400},
		]}  # fmt: skip
		a_prazo = self.mdfe(pagamento={"nome": "REMETENTE", "documento": "33444555000181", "pix": "33444555000181", "prazo": prazo})
		self.conferir(a_prazo, [
			("729", {f"{antt}/infPag/indPag": "0"}), ("735", {f"{antt}/infPag/infPrazo/nParcela": "002"}),
			("736", {f"{antt}/infPag/infPrazo/dVenc": "2020-01-01"}), ("737", {f"{antt}/infPag/infPrazo/dVenc": "2099-01-01"}),
			("738", {f"{antt}/infPag/vAdiant": "1.00"}),
		])  # fmt: skip
		a_vista = mudado(a_prazo, {f"{antt}/infPag/indPag": "0", f"{antt}/infPag/infPrazo": None})
		self.assertEqual(recusas.recusa(etree.tostring(mudado(a_vista, {f"{antt}/infPag/infPrazo": None}))), "739")

		vale = {"fornecedor": "44555666000181", "pagador": "33444555000181", "valor": 80, "categoria": "02", "comprovante": "1"}
		self.conferir(self.mdfe(vale_pedagio=vale), [
			("731", {f"{antt}/valePed/categCombVeic": None}), ("732", {f"{antt}/valePed/disp/CNPJForn": ERRADO}),
			("734", {f"{antt}/valePed/disp/CNPJPg": ERRADO}),
		])  # fmt: skip
		dono = {"documento": "52998224725", "nome": "DONO", "rntrc": "12345678", "ie": "", "uf": "GO", "tipo": "0"}
		veiculo = {"placa": "ABC1D23", "tara": 9000, "tp_rod": "01", "tp_car": "02", "uf": "GO", "proprietario": dono}
		tracao = "infModal/rodo/veicTracao/prop"
		self.conferir(self.mdfe(veiculo=veiculo), [
			("743", {"ide/tpTransp": "1"}), ("718", {f"{tracao}/CPF": "52998224726"}), ("741", {f"{antt}/infContratante/CNPJ": ERRADO}),
			("745", {tracao: None}),
		])  # fmt: skip
		de_empresa = self.mdfe(veiculo={**veiculo, "proprietario": {**dono, "documento": "44555666000181"}})
		self.conferir(de_empresa, [("744", {"ide/tpTransp": "2"}), ("740", {f"{tracao}/CNPJ": "11222333000181"})])


class TestMatriz(unittest.TestCase):
	def test_a_lista_de_regras_cita_testes_que_existem_e_o_que_o_simulado_recusa(self):
		raiz = Path(recusas.__file__).parents[2]
		with (raiz / "docs/regras-de-recusa.csv").open(encoding="utf-8") as arquivo:
			linhas = list(csv.DictReader(arquivo, delimiter=";"))
		arquivos = list((raiz / "rota").rglob("test_*.py"))
		existem = {a.stem for a in arquivos} | {t for a in arquivos for t in re.findall(r"def (test_\w+)", a.read_text(encoding="utf-8"))}
		for linha in linhas:
			self.assertIn(linha["classe"], ("a", "b", "c", "aviso", "aberto"), linha)
			self.assertTrue(linha["prova_ou_motivo"], linha)
			self.assertLessEqual(set(re.findall(r"\btest_\w+", linha["prova_ou_motivo"])), existem, linha)
		self.assertEqual({(l["documento"], l["codigo"]) for l in linhas if l["simulado_recusa"]}, set(recusas.textos()))
