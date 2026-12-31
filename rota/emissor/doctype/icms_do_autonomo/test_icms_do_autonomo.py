"""ICMS do autônomo por UF: a carga inicial, o aviso antes de emitir conforme quem contrata, e as pendências."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from rota.emissor.doctype.icms_do_autonomo import icms_do_autonomo as icms

SO_REGRA_NACIONAL = ["AC", "AM", "CE", "DF", "PA", "RO", "RR", "TO"]


def nota(origem="GO", destino="SP", ie="1", sub=0, tomador_uf=None, emitente="CPF"):
	grupo = frappe._dict(origem={"uf": origem}, destino={"uf": destino}, ind_ie_toma=ie)
	return frappe._dict(
		emitente=emitente, subcontratacao=sub, ind_ie_toma=ie, toma="0", grupos=lambda: [grupo],
		participante=lambda papel: frappe._dict(uf=tomador_uf or origem),
	)  # fmt: skip


class TestICMSdoAutonomo(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete(icms.DOCTYPE)
		icms.semear()
		for alvo, valor in (("no_paa", lambda e: e == "CPF"), ("nfse.na_cidade", lambda d: False)):
			p = patch.object(icms.nfse if "." in alvo else icms, alvo.split(".")[-1], valor)
			p.start()
			self.addCleanup(p.stop)

	def tearDown(self):
		frappe.db.rollback()

	def texto(self, **k):
		[aviso] = icms.avisos(nota(**k))
		return aviso["texto"]

	def linha(self, uf):
		return frappe.get_doc(icms.DOCTYPE, {"uf": uf})

	def itens(self):
		return {p["item"].split(":")[0]: p for p in icms.pendencias()}

	def test_a_carga_tem_as_27_ufs_marca_as_sem_texto_estadual_e_nao_repete_nem_desfaz_o_desk(self):
		linha = self.linha("SP")
		linha.update({"com_inscricao": "Mudado no Desk"}).save()
		icms.semear()
		linhas = frappe.get_all(icms.DOCTYPE, fields=["uf", "texto_estadual", "fonte"])
		self.assertEqual(len(linhas), 27)
		self.assertEqual(len({l.uf for l in linhas}), 27)
		self.assertTrue(all("http" in l.fonte for l in linhas))
		self.assertEqual(sorted(l.uf for l in linhas if not l.texto_estadual), SO_REGRA_NACIONAL)
		self.assertEqual(self.linha("SP").com_inscricao, "Mudado no Desk")
		fim = {uf: str(self.linha(uf).isencao_fim) for uf in ("MG", "PB", "PR", "RO", "MS", "PE")}
		self.assertEqual(fim, {**dict.fromkeys(("MG", "PB", "PR", "RO"), "2026-12-31"), **dict.fromkeys(("MS", "PE"), "2028-12-31")})

	def test_o_aviso_muda_com_a_inscricao_de_quem_contrata(self):
		linha = self.linha("GO")
		com, sem = self.texto(ie="1"), self.texto(ie="9")
		self.assertIn(linha.com_inscricao, com)
		self.assertNotIn("não tem inscrição", com)
		self.assertIn(linha.sem_inscricao, sem)
		self.assertNotIn(linha.com_inscricao, sem)
		self.assertIn(linha.com_inscricao, self.texto(ie=None))
		self.assertIn(linha.sem_inscricao, self.texto(ie=None))  # sem a resposta, os dois casos
		self.assertIn(icms.OUTRO_ESTADO, self.texto(ie="1", tomador_uf="SP"))
		self.assertNotIn(icms.OUTRO_ESTADO, com)
		self.assertIn(icms.REGRA_NACIONAL, self.texto(origem="AC", ie="9"))
		for texto in (com, sem):
			self.assertIn(icms.SEM_VALOR, texto)

	def test_uf_sem_linha_valida_nunca_parece_nada_a_pagar_e_trava_o_caminho_da_cnta(self):
		self.assertNotIn("ICMS do autônomo sem regra válida", self.itens())
		self.linha("GO").update({"inicio_vigencia": "2026-01-01", "fim_vigencia": add_days(today(), -1)}).save()
		self.assertIn("não quer dizer que não há imposto", self.texto())
		falta = self.itens()["ICMS do autônomo sem regra válida"]
		self.assertEqual((falta["item"][-2:], falta["trava"]), ("GO", "CNTA"))
		# A linha nova da UF, com o novo início, volta a valer.
		nova = frappe.copy_doc(self.linha("GO"))
		nova.update({"inicio_vigencia": today(), "fim_vigencia": None, "com_inscricao": "Regra nova."}).insert()
		self.assertIn("Regra nova.", self.texto())

	def test_a_isencao_so_aparece_no_frete_interno_e_some_quando_vence(self):
		linha = self.linha("GO")
		self.assertNotIn(linha.isencao_interna, self.texto(destino="SP"))
		self.assertIn(linha.isencao_interna, self.texto(destino="GO"))
		linha.update({"isencao_fim": add_days(today(), -1)}).save()
		vencida = self.texto(destino="GO")
		self.assertNotIn(linha.isencao_interna, vencida)
		self.assertIn("a renovação não foi conferida", vencida)
		self.assertIn("GO", self.itens()["ICMS do autônomo com isenção vencida, a renovar ou retirar"]["item"])

	def test_na_subcontratacao_quem_paga_e_a_transportadora_e_quem_tem_cnpj_nao_ve_o_aviso(self):
		self.assertIn("transportadora que contratou você", self.texto(sub=1))
		self.assertEqual(icms.avisos(nota(emitente="CNPJ")), [])
		self.assertEqual(icms.avisos(nota(emitente=None)), [])

	def test_o_que_e_so_para_conferir_nao_trava(self):
		conferir = self.itens()["ICMS do autônomo a conferir na Fazenda do estado"]
		self.assertEqual(conferir["trava"], "")
		for uf in SO_REGRA_NACIONAL:
			self.assertIn(uf, conferir["item"])
