"""Tributos do CT-e (#58): CFOP, ICMS da tabela do contador e IBS/CBS da Calculadora, pelo regime do Emitente.

A Nota sai de ponta a ponta no Simulado (MariaDB, XSD oficial, A1 fictício); a Calculadora responde com as
respostas gravadas em calculadora_gravada/, o mesmo falso do ambiente Simulado. O adaptador real conversa com
um servidor local que devolve essas mesmas respostas.
"""

import json
import threading
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import frappe
from lxml import etree

from rota.emissor import assinatura, dfe, test_dfe, tributos
from rota.emissor.test_emissao import Emissao
from rota.nucleo import adaptadores, certificado

NS = {"c": dfe.NS_CTE}
FONTE = "https://teste-58.invalid/ricms"  # marca as linhas que o teste cria


def nota(**campos):
	base = {
		"name": "NOTA-TESTE", "origem_uf": "GO", "destino_uf": "MG", "destino_cod_mun": "3170206", "valor_frete": 1500,
		"subcontratacao": 0, "nfes": [{"chave": "x"}], "ind_ie_toma": "1",
	}  # fmt: skip
	return frappe._dict({**base, **campos})


def emitente(**campos):
	base = {"cnpj": "11222333000181", "cpf": None, "regime": "1", "inscricao_estadual": "101234562", "uf": "GO"}
	return frappe._dict({**base, **campos})


TAC_PAA = {"cnpj": None, "cpf": "12345678909", "regime": None, "inscricao_estadual": None}


class Aliquotas:
	def aliquota(
		self, uf_inicio="GO", uf_fim=None, cst="00", aliquota=12, reducao_base=0, inicio="2026-01-01", fim=None,
		tipo="Normal", **campos,
	):  # fmt: skip
		frappe.get_doc({
			"doctype": "Aliquota de ICMS", "tipo_servico": tipo, "uf_inicio": uf_inicio, "uf_fim": uf_fim, "cst": cst, "aliquota": aliquota,
			"reducao_base": reducao_base, "inicio_vigencia": inicio, "fim_vigencia": fim, "fonte": FONTE, **campos,
		}).insert()  # fmt: skip
		frappe.db.commit()  # nosemgrep

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Aliquota de ICMS", {"fonte": FONTE})
		frappe.db.delete("Resposta do Simulador", {"integracao": "calculadora"})
		frappe.db.commit()  # nosemgrep
		super().tearDown()


class TestCfop(frappe.tests.UnitTestCase):
	def test_cfop_pelas_ufs_pelo_tipo_de_servico_e_pelo_tomador(self):
		casos = [
			(nota(), emitente(), "6353"),
			(nota(destino_uf="GO"), emitente(), "5353"),
			(nota(subcontratacao=1), emitente(), "6351"),
			(nota(nfes=[]), emitente(), "6359"),
			(nota(ind_ie_toma="9"), emitente(), "6357"),
			(nota(origem_uf="MG", destino_uf="SP"), emitente(), "6932"),  # começa fora da UF onde o prestador é inscrito
			(nota(origem_uf="MG"), emitente(), "5932"),
			(nota(origem_uf="MG", destino_uf="SP"), emitente(**TAC_PAA), "6932"),  # sem inscrição também (MOC do CT-e, G051)
		]
		for doc, emit, esperado in casos:
			with self.subTest(esperado=esperado):
				self.assertEqual(tributos.cfop(doc, emit), esperado)


class TestIcmsEIbsCbs(Aliquotas, frappe.tests.IntegrationTestCase):
	def tributos(self, doc=None, emit=None):
		return tributos.do_cte(doc or nota(), emit or emitente(regime="3"), datetime(2026, 12, 24, 10, 0))

	def test_simples_sai_com_icmssn_e_sem_grupo_ibscbs(self):
		for regime in ("1", "4"):
			with self.subTest(regime=regime):
				t = self.tributos(emit=emitente(regime=regime))
				self.assertEqual(t["icms"], {"ICMSSN": {"CST": "90", "indSN": "1"}})
				self.assertIsNone(t["ibscbs"])

	def test_regime_normal_calcula_icms_pela_tabela_e_ibscbs_sem_o_icms_na_base(self):
		self.aliquota(cst="00", aliquota=12)
		t = self.tributos()
		self.assertEqual(t["icms"], {"ICMS00": {"CST": "00", "vBC": "1500.00", "pICMS": "12.00", "vICMS": "180.00"}})
		self.assertEqual((t["ibscbs"]["CST"], t["ibscbs"]["cClassTrib"]), ("000", "000001"))
		valores = t["ibscbs"]["gIBSCBS"]
		self.assertEqual(valores["vBC"], "1320.00")  # LC 214/2025, art. 12, § 2º, V: sem o ICMS
		self.assertEqual(valores["gCBS"], {"pCBS": "0.90", "vCBS": "11.88"})  # alíquotas de teste, sem a Calculadora
		self.assertEqual(valores["gIBSUF"], {"pIBSUF": "0.10", "vIBSUF": "1.32"})
		self.assertEqual(valores["gIBSMun"], {"pIBSMun": "0.00", "vIBSMun": "0.00"})
		self.assertEqual(valores["vIBS"], "1.32")

	def test_regime_normal_usa_as_aliquotas_de_teste_ate_28_02_2027_e_a_calculadora_depois(self):
		self.aliquota(cst="00", aliquota=12)
		for dia, pcbs in ((datetime(2027, 2, 28, 23, 59), "0.90"), (datetime(2027, 3, 1), "11.20")):  # 11.20: gravada
			with self.subTest(dia=dia):
				t = tributos.do_cte(nota(), emitente(regime="3"), dia)
				self.assertEqual(t["ibscbs"]["gIBSCBS"]["gCBS"]["pCBS"], pcbs)

	def test_simples_com_excesso_de_sublimite_tira_o_icms_da_tabela_e_fica_sem_grupo_ibscbs(self):
		# LC 123/2006, art. 20, § 1º: impedido de recolher o ICMS no Simples. IBSCBS opcional (regra 001 só no CRT 3)
		# e sem as alíquotas de 2026 (LC 214/2025, art. 348, III, c), então a Calculadora nem é chamada.
		self.aliquota(cst="00", aliquota=12)
		adaptadores.escolher_resposta("calculadora", "Fora do ar")
		t = self.tributos(emit=emitente(regime="2"))
		self.assertEqual(t["icms"], {"ICMS00": {"CST": "00", "vBC": "1500.00", "pICMS": "12.00", "vICMS": "180.00"}})
		self.assertIsNone(t["ibscbs"])

	def test_linha_da_uf_de_fim_e_a_vigencia_mais_nova_vencem(self):
		self.aliquota(cst="00", aliquota=12)
		self.aliquota(uf_fim="MG", cst="20", aliquota=12, reducao_base=20)
		self.aliquota(uf_fim="MG", cst="00", aliquota=7, inicio="2025-01-01")
		self.aliquota(uf_fim="MG", cst="40", aliquota=0, inicio="2026-12-25")  # ainda não vigente
		t = self.tributos()
		self.assertEqual(
			t["icms"], {"ICMS20": {"CST": "20", "pRedBC": "20.00", "vBC": "1200.00", "pICMS": "12.00", "vICMS": "144.00"}}
		)
		self.aliquota(uf_fim="MG", cst="90", aliquota=12, inicio="2026-06-01")
		self.assertIn("ICMS90", self.tributos()["icms"])
		self.aliquota("MG", cst="90", aliquota=12)  # CST 90 iniciada fora da UF do emitente: ICMS devido a outra UF
		self.assertEqual(self.tributos(doc=nota(origem_uf="MG"))["icms"]["ICMSOutraUF"]["vICMSOutraUF"], "180.00")

	def test_linha_interna_vale_dentro_da_uf_e_entre_ufs_vale_a_resolucao_do_senado(self):
		# Resolução do Senado 22/1989, art. 1º: 12%; do Sul e Sudeste para N, NE, CO e ES, 7%. Saindo do ES, 12% (Lei ES 7.000/2001). O CST vem da linha interna.
		self.aliquota("GO", cst="00", aliquota=19)
		self.aliquota("SP", cst="00", aliquota=18)
		self.aliquota("ES", cst="00", aliquota=12)
		for origem, destino, p in (("GO", "GO", "19.00"), ("GO", "SP", "12.00"), ("SP", "GO", "7.00"), ("SP", "ES", "7.00"), ("ES", "BA", "12.00"), ("ES", "GO", "12.00"),
			("SP", "SP", "18.00"), ("SP", "RJ", "12.00")):  # fmt: skip
			with self.subTest(origem=origem, destino=destino):
				icms = self.tributos(doc=nota(origem_uf=origem, destino_uf=destino), emit=emitente(regime="3", uf=origem))
				self.assertEqual(icms["icms"]["ICMS00"]["pICMS"], p)
		self.aliquota("SP", uf_fim="GO", cst="00", aliquota=4)  # linha específica vence
		self.assertEqual(
			self.tributos(doc=nota(origem_uf="SP", destino_uf="GO"), emit=emitente(regime="3", uf="SP"))["icms"]["ICMS00"]["pICMS"],
			"4.00",
		)

	def test_tributado_que_comeca_fora_da_uf_do_emitente_sai_como_icms_de_outra_uf(self):
		"""cteTiposBasico_v4.00.xsd: ICMSOutraUF é o "ICMS devido à UF de origem da prestação, quando diferente da UF do emitente"."""
		self.aliquota("MG", cst="00", aliquota=12)
		self.assertEqual(self.tributos(doc=nota(origem_uf="MG"))["icms"], {"ICMSOutraUF": {
			"CST": "90", "vBCOutraUF": "1500.00", "pICMSOutraUF": "12.00", "vICMSOutraUF": "180.00"}})
		self.aliquota("MG", cst="20", aliquota=12, reducao_base=20, inicio="2026-06-01")
		self.assertEqual(self.tributos(doc=nota(origem_uf="MG"))["icms"]["ICMSOutraUF"]["pRedBCOutraUF"], "20.00")

	def test_linha_de_outra_uf_de_fim_nao_vale_dentro_da_uf_nem_para_terceira_uf(self):
		self.aliquota(uf_fim="MG", cst="00", aliquota=12)
		for destino in ("GO", "SP"):
			with self.subTest(destino=destino), self.assertRaises(frappe.ValidationError):
				self.tributos(doc=nota(destino_uf=destino))

	def test_isenta_nao_tira_nada_da_base_do_ibscbs(self):
		self.aliquota(cst="40", aliquota=0)
		t = self.tributos()
		self.assertEqual(t["icms"], {"ICMS45": {"CST": "40"}})
		self.assertEqual(t["ibscbs"]["gIBSCBS"]["vBC"], "1500.00")

	def test_sem_linha_na_tabela_o_cte_do_regime_normal_nao_sai_e_explica(self):
		with self.assertRaises(frappe.ValidationError) as erro:
			self.tributos()
		self.assertIn("alíquota de ICMS de GO para MG", str(erro.exception))

	def test_calculadora_fora_no_regime_normal_segura_o_cte(self):
		self.aliquota()
		# a Calculadora só entra a partir de 01/03/2027
		inicio = patch.object(tributos, "INICIO_GTRIBSN", date(2026, 1, 1))
		inicio.start()
		self.addCleanup(inicio.stop)
		adaptadores.escolher_resposta("calculadora", "Fora do ar")
		with self.assertRaises(frappe.ValidationError) as erro:
			self.tributos()
		self.assertIn("Calculadora de Tributos", str(erro.exception))

	def test_tac_do_paa_leva_so_cst_410_e_410015_e_sai_sem_o_grupo_se_a_calculadora_falhar(self):
		t = self.tributos(emit=emitente(**TAC_PAA))
		self.assertEqual(t["icms"], {"ICMSSN": {"CST": "90", "indSN": "1"}})
		self.assertEqual(t["ibscbs"], {"CST": "410", "cClassTrib": "410015"})
		adaptadores.escolher_resposta("calculadora", "Fora do ar")
		self.assertIsNone(self.tributos(emit=emitente(**TAC_PAA))["ibscbs"])

	def test_subcontratado_no_regime_normal_usa_a_linha_de_subcontratacao_nao_a_normal(self):
		# Convênio ICMS 25/90, cl. 1ª: na subcontratação o imposto fica com a contratante inscrita na UF de início.
		self.aliquota(cst="00", aliquota=12)
		subcontratado = nota(subcontratacao=1)
		with self.assertRaises(frappe.ValidationError) as erro:
			self.tributos(doc=subcontratado)
		self.assertIn("subcontratação", str(erro.exception))
		self.aliquota(cst="41", aliquota=0, tipo="Subcontratação")
		self.assertEqual(self.tributos(doc=subcontratado)["icms"], {"ICMS45": {"CST": "41"}})
		# No redespacho, o imposto do trecho é de quem o faz (Convênio SINIEF 06/89, art. 59, I, "a"), com o mesmo CFOP.
		trecho = self.tributos(doc=nota(subcontratacao=1, trecho=1))
		self.assertEqual(("ICMS00" in trecho["icms"], trecho["cfop"][1:]), (True, "351"))
		self.assertIn("ICMS00", self.tributos()["icms"])  # o frete próprio continua na linha normal
		self.assertEqual(self.tributos(doc=subcontratado, emit=emitente(regime="1"))["icms"]["ICMSSN"]["CST"], "90")

	def test_tabela_recusa_linha_sem_aliquota_ou_com_vigencia_invertida(self):
		for campos in ({"cst": "00", "aliquota": 0}, {"cst": "20", "reducao_base": 0}, {"cst": "00", "reducao_base": 10},
			{"fim": "2025-01-01"}):
			with self.subTest(campos=campos), self.assertRaises(frappe.ValidationError):
				self.aliquota(**campos)


class TestPartilhaCreditoEDesoneracao(Aliquotas, frappe.tests.IntegrationTestCase):
	"""As situações do ICMS que dependem do contador: ICMSUFFim, vCred e vICMSDeson com cBenef, todas no XSD oficial."""

	def cte(self, doc=None, **emit):
		t = tributos.do_cte(doc or nota(), emitente(**{"regime": "3", **emit}), datetime(2026, 12, 24, 10, 0))
		return t, TestGrupoDoSimples.no_xsd(self, t, crt="3")

	def test_partilha_no_frete_entre_estados_pago_por_nao_contribuinte(self):
		self.aliquota("GO")
		self.aliquota("MG", aliquota=18, fcp=2)
		t, xml = self.cte(nota(ind_ie_toma="9", toma="3"))
		self.assertEqual(t["partilha"], {
			"vBCUFFim": "1500.00", "pFCPUFFim": "2.00", "pICMSUFFim": "18.00", "pICMSInter": "12.00",
			"vFCPUFFim": "30.00", "vICMSUFFim": "90.00", "vICMSUFIni": "0.00",
		})  # fmt: skip
		self.assertEqual(xml.xpath("//c:imp/c:ICMSUFFim/c:vICMSUFFim/text()", namespaces=NS), ["90.00"])
		# 1500 menos 180 da saída, 90 do destino e 30 do fundo
		self.assertEqual(t["ibscbs"]["gIBSCBS"]["vBC"], "1200.00")

	def test_partilha_considera_a_isencao_e_a_reducao_internas_do_destino(self):
		self.aliquota("GO")
		self.aliquota("MG", cst="20", aliquota=18, reducao_base=20)
		self.aliquota("SP", cst="40", aliquota=12)
		de = lambda uf: self.cte(nota(ind_ie_toma="9", toma="3", destino_uf=uf))[0]["partilha"]["vICMSUFFim"]  # noqa: E731
		self.assertEqual(de("MG"), "36.00")  # 14,4% menos 12%
		self.assertEqual(de("SP"), "0.00")

	def test_sem_partilha_quando_a_norma_nao_manda(self):
		self.aliquota("GO")
		nao_contribuinte = {"ind_ie_toma": "9", "toma": "3"}
		for doc, emit in (
			(nota(toma="3"), {}),  # quem paga é contribuinte
			(nota(ind_ie_toma="9", toma="0"), {}),  # paga o remetente: Convênio ICMS 236/21, cl. 2ª, § 3º
			(nota(**nao_contribuinte, destino_uf="GO"), {}),
			(nota(**nao_contribuinte), {"regime": "1"}),
			(nota(**nao_contribuinte), {"regime": "4"}),
			(nota(**nao_contribuinte), TAC_PAA),
		):  # fmt: skip
			with self.subTest(doc=doc, emit=emit):
				data = datetime(2026, 12, 24).date()
				self.assertIsNone(tributos.grupo_da_partilha(doc, emitente(**{"regime": "3", **emit}), data, 1500))

	def test_partilha_sem_a_aliquota_do_destino_segura_so_quem_precisa(self):
		self.aliquota("GO")
		self.cte(nota(toma="3"))  # contribuinte: sai
		with self.assertRaises(frappe.ValidationError) as erro:
			self.cte(nota(ind_ie_toma="9", toma="3"))
		self.assertIn("alíquota interna de MG", str(erro.exception))

	def test_aviso_da_partilha_diz_quanto_e_para_quem(self):
		self.aliquota("MG", aliquota=18, fcp=2)
		data = datetime(2026, 12, 24).date()
		aviso = tributos.aviso_da_partilha(nota(ind_ie_toma="9", toma="3"), emitente(regime="3"), data)
		self.assertEqual(aviso["uf"], "GO")
		self.assertRegex(aviso["texto"], r"120[,.]00 a MG")
		self.assertIsNone(tributos.aviso_da_partilha(nota(), emitente(regime="3"), data))

	def test_credito_presumido_so_de_quem_optou_e_so_onde_o_leiaute_tem_o_campo(self):
		for cst, grupo in (("60", "ICMS60"), ("90", "ICMS90")):
			with self.subTest(cst=cst):
				self.aliquota("GO", cst=cst, credito_presumido=20)
				self.assertNotIn("vCred", self.cte()[0]["icms"][grupo])
				t, xml = self.cte(credito_presumido_icms=1)
				self.assertEqual(t["icms"][grupo]["vCred"], "36.00")
				self.assertEqual(xml.xpath(f"//c:{grupo}/c:vCred/text()", namespaces=NS), ["36.00"])
				frappe.db.delete("Aliquota de ICMS", {"fonte": FONTE})
		self.aliquota("MG", cst="90", credito_presumido=20)  # ICMSOutraUF não tem vCred
		t, _xml = self.cte(nota(origem_uf="MG", destino_uf="GO"), credito_presumido_icms=1)
		self.assertNotIn("vCred", t["icms"]["ICMSOutraUF"])

	def test_desoneracao_vai_com_o_codigo_e_o_percentual_do_contador_em_todos_os_grupos(self):
		beneficio = {"codigo_beneficio": "GO123456", "percentual_desonerado": 2.4}
		for cst, grupo, campos in (
			("20", "ICMS20", {"reducao_base": 20}), ("40", "ICMS45", {}), ("41", "ICMS45", {}), ("51", "ICMS45", {}),
			("60", "ICMS60", {}), ("90", "ICMS90", {"reducao_base": 20}),
		):  # fmt: skip
			with self.subTest(cst=cst):
				self.aliquota("GO", uf_fim="MG", cst=cst, **beneficio, **campos)
				t, xml = self.cte()
				self.assertEqual(t["icms"][grupo]["vICMSDeson"], "36.00")
				self.assertEqual(xml.xpath(f"//c:{grupo}/c:cBenef/text()", namespaces=NS), ["GO123456"])
				frappe.db.delete("Aliquota de ICMS", {"fonte": FONTE})
		self.aliquota("MG", uf_fim="GO", cst="90", **beneficio)
		t, _xml = self.cte(nota(origem_uf="MG", destino_uf="GO"))
		self.assertEqual(t["icms"]["ICMSOutraUF"]["vICMSDeson"], "36.00")

	def test_beneficio_da_linha_interna_nao_vai_no_frete_entre_estados(self):
		self.aliquota("GO", cst="40", codigo_beneficio="GO123456", percentual_desonerado=12)
		self.assertNotIn("cBenef", self.cte()[0]["icms"]["ICMS45"])
		dentro = self.cte(nota(destino_uf="GO"))[0]["icms"]["ICMS45"]
		self.assertEqual((dentro["vICMSDeson"], dentro["cBenef"]), ("180.00", "GO123456"))

	def test_o_es_so_aceita_isencao_e_reducao_com_o_codigo_do_beneficio(self):
		for cst, campos in (("20", {"reducao_base": 20}), ("40", {}), ("41", {})):
			with self.subTest(cst=cst), self.assertRaises(frappe.ValidationError):
				self.aliquota("ES", cst=cst, **campos)
		self.aliquota("ES", cst="40", codigo_beneficio="ES123456", percentual_desonerado=12)
		self.assertEqual(self.cte(nota(origem_uf="ES", destino_uf="ES"))[0]["icms"]["ICMS45"]["cBenef"], "ES123456")
		with self.assertRaises(frappe.ValidationError) as erro:  # a linha interna não serve entre estados
			self.cte(nota(origem_uf="ES", destino_uf="MG"))
		self.assertIn("a linha de ES para MG", str(erro.exception))
		self.aliquota("ES", uf_fim="MG", cst="00")  # tributado: sai sem o código
		icms = self.cte(nota(origem_uf="ES", destino_uf="MG"))[0]["icms"]
		self.assertNotIn("cBenef", icms["ICMSOutraUF"])  # começa fora do estado do emitente

	def test_no_rj_o_contador_poe_o_codigo_ou_diz_que_o_beneficio_nao_vai_no_cte(self):
		for cst, campos in (("20", {"reducao_base": 20}), ("40", {})):
			with self.subTest(cst=cst), self.assertRaises(frappe.ValidationError) as erro:
				self.aliquota("RJ", cst=cst, **campos)
			self.assertIn("SUCIEF 65/2019", str(erro.exception))
		self.aliquota("RJ", cst="41")  # o Anexo XVIII põe a não incidência declarada no CST 40
		frappe.db.delete("Aliquota de ICMS", {"fonte": FONTE})
		self.aliquota("RJ", cst="40", beneficio_fora_do_cte=1)
		for destino in ("RJ", "MG"):  # a emissão não trava
			self.assertEqual(self.cte(nota(origem_uf="RJ", destino_uf=destino))[0]["icms"]["ICMS45"], {"CST": "40"})

	def test_no_rj_a_formula_do_estado_e_so_sugestao(self):
		preco = 1000
		for cst, campos, esperado in (
			("40", {}, preco / (1 - 0.22) * 0.22),
			("20", {"reducao_base": 40}, preco * (1 - (0.22 * (1 - 0.4))) / (1 - 0.22) - preco),
		):  # as fórmulas como estão no Anexo XVIII
			with self.subTest(cst=cst), self.assertRaises(frappe.ValidationError) as erro:
				self.aliquota("RJ", cst=cst, aliquota=20, fcp=2, codigo_beneficio="RJ801001", **campos)
			self.assertIn(f"{round(esperado / preco * 100, 4)}%", str(erro.exception))
		self.aliquota("RJ", cst="40", aliquota=20, codigo_beneficio="RJ801001", percentual_desonerado=10)
		dentro = self.cte(nota(origem_uf="RJ", destino_uf="RJ"))[0]["icms"]["ICMS45"]
		self.assertEqual(dentro["vICMSDeson"], "150.00")  # vale o que o contador pôs

	def test_tabela_recusa_credito_fundo_e_codigo_que_o_leiaute_nao_aceita(self):
		for campos in (
			{"cst": "00", "credito_presumido": 20}, {"fcp": 3}, {"cst": "00", "codigo_beneficio": "GO123456", "percentual_desonerado": 12},
			{"cst": "40", "codigo_beneficio": "GO12", "percentual_desonerado": 12}, {"cst": "40", "codigo_beneficio": "GO123456"},
		):  # fmt: skip
			with self.subTest(campos=campos), self.assertRaises(frappe.ValidationError):
				self.aliquota(**campos)


VESPERA, DIA = datetime(2027, 2, 28, 23, 59), datetime(2027, 3, 1, 0, 0)  # NT CT-e 2026.005 v1.02: RV de 01/03/2027
SIMPLES = {"aliquota_ibs_simples": 1.5, "aliquota_cbs_simples": 2.25}  # alíquotas efetivas fictícias


class TestGrupoDoSimples(Aliquotas, frappe.tests.IntegrationTestCase):
	"""gTribSN a partir de 01/03/2027 pela data de emissão (NT CT-e 2026.005 v1.02, seção 2.2 e RVs 1101 a 1104)."""

	def no_xsd(self, tributos_do_cte, crt="1"):
		"""O CT-e montado com estes tributos, assinado com A1 fictício e validado no XSD oficial."""
		d = test_dfe.dados(**tributos_do_cte)
		d["emitente"]["crt"] = crt
		_chave, raiz = dfe.montar_cte(d)
		assinatura.assinar(raiz, *test_dfe.a1_ficticio())
		dfe.validar(raiz, dfe.CTE)
		return etree.fromstring(etree.tostring(raiz))

	def test_crt_1_em_01_03_2027_leva_gtribsn_e_em_28_02_2027_nao(self):
		emit = emitente(regime="1", **SIMPLES)
		self.assertIsNone(tributos.do_cte(nota(), emit, VESPERA)["ibscbs"])
		t = tributos.do_cte(nota(), emit, DIA)
		gtribsn = {"gIBSSN": {"pIBSSN": "1.5000", "vIBSSN": "22.50"}, "gCBSSN": {"pCBSSN": "2.2500", "vCBSSN": "33.75"}}
		self.assertEqual(t["ibscbs"], {"CST": "000", "cClassTrib": "000001", "gTribSN": gtribsn})  # sem gIBSCBS (1100)
		self.assertEqual(t["icms"], {"ICMSSN": {"CST": "90", "indSN": "1"}})
		xml = self.no_xsd(t)
		self.assertEqual(xml.xpath("//c:IBSCBS/c:gTribSN/c:gIBSSN/c:vIBSSN/text()", namespaces=NS), ["22.50"])
		self.assertEqual(xml.xpath("//c:emit/c:tpRegimeIBSCBS", namespaces=NS), [])

	def test_crt_2_a_partir_de_01_03_2027_leva_ibs_regular_cbs_zerada_e_so_o_gcbssn(self):
		self.aliquota(cst="00", aliquota=12)
		emit = emitente(regime="2", **SIMPLES)
		self.assertIsNone(tributos.do_cte(nota(), emit, VESPERA)["ibscbs"])
		t = tributos.do_cte(nota(), emit, DIA)
		valores = t["ibscbs"]["gIBSCBS"]
		self.assertEqual(valores["vBC"], "1320.00")  # IBS fora do Simples, base sem o ICMS como no regime normal
		self.assertEqual(valores["vIBS"], "1.32")  # alíquotas da resposta gravada
		self.assertEqual(valores["gCBS"], {"pCBS": "0.00", "vCBS": "0.00"})  # RV 326, exceção 3
		self.assertEqual(t["ibscbs"]["gTribSN"], {"gCBSSN": {"pCBSSN": "2.2500", "vCBSSN": "33.75"}})  # RVs 1103 e 1104
		xml = self.no_xsd(t, crt="2")
		self.assertEqual(xml.xpath("//c:gTribSN/c:gIBSSN", namespaces=NS), [])

	def test_simples_com_regime_regular_do_ibs_e_da_cbs_informa_o_tipo_e_nao_leva_gtribsn(self):
		self.aliquota(cst="00", aliquota=12)
		for regime, vcbs in (("1", "168.00"), ("2", "147.84")):  # no CRT 2 o ICMS da tabela sai da base
			with self.subTest(regime=regime):
				emit = emitente(regime=regime, regime_regular_ibscbs=1)
				antes = tributos.do_cte(nota(), emit, VESPERA)
				self.assertIsNone(antes["ibscbs"])
				self.assertIsNone(antes["tp_regime_ibscbs"])
				t = tributos.do_cte(nota(), emit, DIA)
				self.assertEqual(t["tp_regime_ibscbs"], "1")  # seção 2.1; RV 1090 recusa outro valor no Simples
				self.assertNotIn("gTribSN", t["ibscbs"])  # RV 1102
				self.assertEqual(t["ibscbs"]["gIBSCBS"]["gCBS"], {"pCBS": "11.20", "vCBS": vcbs})
				xml = self.no_xsd(t, crt=regime)
				self.assertEqual(xml.xpath("//c:emit/c:tpRegimeIBSCBS/text()", namespaces=NS), ["1"])

	def test_sem_a_aliquota_efetiva_do_simples_o_cte_de_01_03_2027_nao_sai_e_explica(self):
		self.aliquota(cst="00", aliquota=12)
		for regime, campos in (("1", {"aliquota_cbs_simples": 2.25}), ("1", {"aliquota_ibs_simples": 1.5}), ("2", {})):
			with self.subTest(regime=regime, campos=campos):
				self.assertIsNone(tributos.do_cte(nota(), emitente(regime=regime, **campos), VESPERA)["ibscbs"])
				with self.assertRaises(frappe.ValidationError) as erro:
					tributos.do_cte(nota(), emitente(regime=regime, **campos), DIA)
				self.assertIn("alíquota efetiva", str(erro.exception))
		gcbssn = tributos.do_cte(nota(), emitente(regime="2", aliquota_cbs_simples=2.25), DIA)["ibscbs"]["gTribSN"]
		self.assertEqual(list(gcbssn), ["gCBSSN"])  # no CRT 2 o IBS do Simples não é pedido

	def test_mei_continua_sem_o_grupo_depois_de_01_03_2027(self):
		t = tributos.do_cte(nota(), emitente(regime="4", **SIMPLES), DIA)  # RV 1107
		self.assertIsNone(t["ibscbs"])
		self.assertIsNone(t["tp_regime_ibscbs"])  # RV 1092

	def test_crt_2_a_partir_de_01_03_2027_nao_sai_com_a_calculadora_fora(self):
		self.aliquota(cst="00", aliquota=12)
		adaptadores.escolher_resposta("calculadora", "Fora do ar")
		self.assertIsNone(tributos.do_cte(nota(), emitente(regime="2", **SIMPLES), VESPERA)["ibscbs"])
		with self.assertRaises(frappe.ValidationError) as erro:
			tributos.do_cte(nota(), emitente(regime="2", **SIMPLES), DIA)
		self.assertIn("Calculadora de Tributos", str(erro.exception))


class TestNotaDoRegimeNormal(Aliquotas, Emissao):
	def setUp(self):
		super().setUp()
		self.como(self.eu, certificado.salvar_emitente, regime="3")
		frappe.db.commit()  # nosemgrep

	def test_cte_do_regime_normal_sai_autorizado_com_icms_e_ibscbs_no_xsd(self):
		self.aliquota(uf_fim="MG", cst="00", aliquota=12)
		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		xml = etree.fromstring(self.documento(nota, "CT-e").xml.encode())
		dfe.validar(xml, dfe.CTE)
		self.assertEqual(xml.xpath("//c:emit/c:CRT/text()", namespaces=NS), ["3"])
		self.assertEqual(xml.xpath("//c:ide/c:CFOP/text()", namespaces=NS), ["6353"])
		self.assertEqual(xml.xpath("//c:ICMS00/c:vICMS/text()", namespaces=NS), ["180.00"])
		self.assertEqual(xml.xpath("//c:IBSCBS/c:CST/text()", namespaces=NS), ["000"])
		self.assertEqual(xml.xpath("//c:IBSCBS/c:gIBSCBS/c:vBC/text()", namespaces=NS), ["1320.00"])

	def test_calculadora_fora_a_nota_volta_explicando_e_o_numero_nao_e_consumido(self):
		self.aliquota()
		# a Calculadora só entra a partir de 01/03/2027
		inicio = patch.object(tributos, "INICIO_GTRIBSN", date(2026, 1, 1))
		inicio.start()
		self.addCleanup(inicio.stop)
		adaptadores.escolher_resposta("calculadora", "Fora do ar")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Pronta para emitir")
		self.assertIn("Calculadora de Tributos", nota.motivo_situacao)
		self.assertEqual(nota.documentos, [])
		self.assertEqual(self.emitente().ultimo_numero_cte, 0)

		nota = self.emitir_e_processar(nota.name)  # a Calculadora voltou
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)

	def test_cadastro_pergunta_o_regime_regular_e_as_aliquotas_efetivas_do_simples(self):
		resposta = self.como(self.eu, certificado.salvar_emitente, regime="1", **SIMPLES)
		self.assertEqual(resposta["emitente"]["aliquota_cbs_simples"], 2.25)
		t = tributos.do_cte(nota(), self.emitente(), DIA)
		self.assertEqual(t["ibscbs"]["gTribSN"]["gIBSSN"], {"pIBSSN": "1.5000", "vIBSSN": "22.50"})
		self.como(self.eu, certificado.salvar_emitente, regime_regular_ibscbs=1)
		t = tributos.do_cte(nota(), self.emitente(), DIA)
		self.assertEqual((t["tp_regime_ibscbs"], "gTribSN" in t["ibscbs"]), ("1", False))

	def test_sem_aliquota_na_tabela_a_nota_volta_explicando(self):
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(nota.situacao, "Pronta para emitir")
		self.assertIn("alíquota de ICMS de GO para MG", nota.motivo_situacao)

	def test_simples_sai_mesmo_com_a_calculadora_fora(self):
		self.como(self.eu, certificado.salvar_emitente, regime="1")
		adaptadores.escolher_resposta("calculadora", "Fora do ar")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		xml = etree.fromstring(self.documento(nota, "CT-e").xml.encode())
		self.assertEqual(xml.xpath("//c:IBSCBS", namespaces=NS), [])
		self.assertEqual(xml.xpath("//c:ICMSSN/c:indSN/text()", namespaces=NS), ["1"])


	def test_cte_do_simples_com_excesso_de_sublimite_sai_com_icms_da_tabela_no_xsd(self):
		self.como(self.eu, certificado.salvar_emitente, regime="2")
		self.aliquota(cst="00", aliquota=12)
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		xml = etree.fromstring(self.documento(nota, "CT-e").xml.encode())
		dfe.validar(xml, dfe.CTE)
		self.assertEqual(xml.xpath("//c:emit/c:CRT/text()", namespaces=NS), ["2"])
		self.assertEqual(xml.xpath("//c:ICMS00/c:vICMS/text()", namespaces=NS), ["180.00"])
		self.assertEqual(xml.xpath("//c:ICMSSN", namespaces=NS), [])
		self.assertEqual(xml.xpath("//c:IBSCBS", namespaces=NS), [])


class CalculadoraDeTeste(BaseHTTPRequestHandler):
	pedidos = []

	def do_POST(self):
		pedido = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
		self.pedidos.append((self.path, pedido))
		classe = pedido["itens"][0]["cClassTrib"]
		arquivo = tributos.GRAVADAS / f"regime_geral_{classe}.json"
		if not arquivo.exists():
			arquivo, status = tributos.GRAVADAS / "erro_classificacao_nao_encontrada.json", 404
		else:
			status = 200
		self.send_response(status)
		self.send_header("Content-Type", "application/json" if status == 200 else "application/problem+json")
		self.end_headers()
		self.wfile.write(arquivo.read_bytes())

	def log_message(self, *args):
		pass


class TestCalculadoraReal(frappe.tests.UnitTestCase):
	def setUp(self):
		self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), CalculadoraDeTeste)
		threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
		self.addCleanup(self.servidor.server_close)
		self.addCleanup(self.servidor.shutdown)
		self.calculadora = tributos.Calculadora(url=f"http://127.0.0.1:{self.servidor.server_port}/api")
		pedido = json.loads((tributos.GRAVADAS / "pedido_regime_geral_000001.json").read_text())
		self.pedido = pedido

	def test_le_o_grupo_ibscbs_da_resposta_gravada(self):
		ibscbs = self.calculadora.calcular(self.pedido)
		self.assertEqual(CalculadoraDeTeste.pedidos[-1][0], "/api/calculadora/regime-geral")
		self.assertEqual((ibscbs["CST"], ibscbs["cClassTrib"]), ("000", "000001"))
		self.assertEqual(ibscbs["gIBSCBS"]["gCBS"]["vCBS"], "112.00")

	def test_erro_da_calculadora_vira_falha_com_o_detalhe(self):
		self.pedido["itens"][0]["cClassTrib"] = "999999"
		with self.assertRaises(tributos.FalhaCalculadora) as erro:
			self.calculadora.calcular(self.pedido)
		self.assertIn("Classificação tributária não encontrada", str(erro.exception))

	def test_sem_conexao_vira_falha(self):
		fora = tributos.Calculadora(url="http://127.0.0.1:9/api")
		with self.assertRaises(tributos.FalhaCalculadora):
			fora.calcular(self.pedido)
