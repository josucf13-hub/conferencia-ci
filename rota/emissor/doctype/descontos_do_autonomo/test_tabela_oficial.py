"""A leitura diária das páginas do INSS e da Receita, com o texto das páginas de 30/12/2026.

Teto de 2025 para 2026: 8.157,41 para 8.475,55 (Portarias Interministeriais MPS/MF 6/2025 e 13/2026)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from rota.emissor.doctype.descontos_do_autonomo import descontos_do_autonomo as descontos
from rota.emissor.doctype.descontos_do_autonomo import tabela_oficial
from rota.nucleo import fontes

INSS = (
	"TABELAS VÁLIDAS A PARTIR DA COMPETÊNCIA JANEIRO DE 2026 1. Para Empregado, Empregado Doméstico e Trabalhador Avulso: "
	"Até R$ 1.621,00 7,5% De R$ 4.354,28 até R$ 8.475,55 14% 2. Para Contribuinte Individual, Facultativo e Microempreendedor "
	"Individual - MEI: Salário de Contribuição (R$) Alíquota Valor R$ 1.621,00 5% (*) R$ 81,05 R$ 1.621,00 11% (**) R$ 178,31 "
	"R$ 1.621,00 até R$ 8.475,55 20% Entre R$ 324,20 (salário mínimo) e R$ 1.695,11 (teto)"
)
IR = (
	"Incidência Mensal Tabela de Incidência Mensal A partir de janeiro de 2026. Base de cálculo Alíquota Dedução Até R$ 2.428,80 - - "
	"De R$ 2.428,81 até R$ 2.826,65 7,5% R$ 182,16 De R$ 2.826,66 até R$ 3.751,05 15,0% R$ 394,16 De R$ 3.751,06 até R$ 4.664,68 22,5% "
	"R$ 675,49 Acima de R$ 4.664,68 27,5% R$ 908,73 Limite mensal de desconto simplificado: R$ 607,20 Lei nº 15.191 Tabela de Redução "
	"Mensal A partir janeiro de 2026. Rendimentos Tributáveis Redução do Imposto até R$ 5.000,00 até R$ 312,89 de modo que o imposto "
	"devido seja zero de R$ 5.000,01 até R$ 7.350,00 R$ 978,62 - (0,133145 x rendimentos tributáveis sujeitos à incidência mensal) "
	"Incidência Anual Tabela de Incidência Anual"
)
INSS_NOVA = INSS.replace("2026", "2027").replace("8.475,55", "8.900,00")
# As mesmas contas da Receita, com a primeira faixa 10% maior: cada parcela a deduzir é a anterior mais o limite vezes a diferença.
IR_NOVA = IR.replace("2026", "2027")
for velho, novo in (
	("2.428,80", "2.671,68"), ("2.428,81", "2.671,69"), ("R$ 182,16", "R$ 200,38"), ("R$ 394,16", "R$ 412,38"),
	("R$ 675,49", "R$ 693,71"), ("R$ 908,73", "R$ 926,94"), ("607,20", "667,92"),
	("R$ 312,89", "R$ 281,01"), ("R$ 978,62", "R$ 878,90"), ("0,133145", "0,119578"),
):  # fmt: skip
	assert velho in IR_NOVA, velho
	IR_NOVA = IR_NOVA.replace(velho, novo)
DE_INSS, DE_IR = (f.nome for f in tabela_oficial.FONTES)


class TestTabelaOficial(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete(descontos.DOCTYPE)
		frappe.db.delete("Fonte Oficial", {"name": ["in", (DE_INSS, DE_IR)]})
		frappe.db.delete("Alerta", {"alvo": fontes.ALVO})
		descontos.semear()
		self.inss, self.ir = INSS, IR
		remendo = patch.object(fontes, "baixar", self.baixar)
		remendo.start()
		self.addCleanup(remendo.stop)

	def baixar(self, url, etag=None, modificada=None):
		texto = self.inss if url == tabela_oficial.INSS else self.ir
		if texto is None:
			resposta = fontes.requests.Response()
			resposta.status_code = 404
			raise fontes.requests.HTTPError("404", response=resposta)
		return f"<html><script>x</script><p>{texto}</p></html>".encode(), None, None

	def ler(self, vezes=2):
		"""As madrugadas seguintes. Devolve o início de cada tabela que vale."""
		for _dia in range(vezes):
			for nome in (DE_INSS, DE_IR):
				if quando := frappe.db.get_value("Fonte Oficial", nome, "candidata_em"):
					frappe.db.set_value("Fonte Oficial", nome, "candidata_em", add_to_date(quando, days=-1))
				fontes.conferir_uma(nome)
		return [str(d) for d in frappe.get_all(descontos.DOCTYPE, order_by="inicio_vigencia", pluck="inicio_vigencia")]

	def alerta(self):
		return frappe.db.get_value("Alerta", {"alvo": fontes.ALVO, "resolvido_em": ["is", "not set"]}, "motivo") or ""

	def test_a_carga_inicial_e_igual_as_paginas_oficiais(self):
		self.assertEqual(self.ler(), ["2026-01-01"])
		self.assertEqual(self.alerta(), "")

	def test_teto_novo_vale_sozinho_na_segunda_leitura_e_a_equipe_ve_de_quanto_para_quanto(self):
		self.inss, self.ir = INSS_NOVA, None  # a página do imposto de 2027 ainda não existe
		self.assertEqual(self.ler(1), ["2026-01-01"])
		self.assertEqual(self.ler(1), ["2026-01-01", "2027-01-01"])
		nova = frappe.get_last_doc(descontos.DOCTYPE, order_by="inicio_vigencia desc")
		self.assertEqual((nova.teto_inss, nova.conferido_em, nova.faixas[-1].deducao, nova.ir_zero_ate), (8900, None, 908.73, 5000))
		self.assertEqual(nova.atualizado_pelo_app_em.date(), now_datetime().date())
		self.assertIn(tabela_oficial.INSS, nova.fonte)
		self.assertIn("R$ 8.900,00 20%", nova.lido)
		self.assertIn("Teto do INSS: de 8.475,55 para 8.900,00", self.alerta())
		self.assertEqual(len(self.ler()), 2)  # nos dias seguintes, nada repete
		with patch.object(descontos, "today", lambda: "2027-01-14"):
			self.assertEqual(descontos.pendencias(), [])  # não espera ninguém conferir
			self.assertEqual(descontos._tabela("2027-01-14").teto_inss, 8900)
			self.assertEqual(descontos._tabela("2026-12-31").teto_inss, 8475.55)

		self.ir = IR_NOVA  # depois sai a do imposto, com a mesma vigência: completa a linha
		self.assertEqual(len(self.ler()), 2)
		nova.reload()
		self.assertEqual((nova.faixas[0].ate, nova.faixas[4].deducao, nova.teto_inss), (2671.68, 926.94, 8900))
		self.assertIn("Faixa 1, até: de 2.428,80 para 2.671,68", self.alerta())
		self.assertIn("Teto do INSS", self.alerta())

	def test_voltar_a_anterior_vale_e_o_app_nao_insiste(self):
		self.inss = INSS_NOVA
		self.ler()
		nova = frappe.get_last_doc(descontos.DOCTYPE, order_by="inicio_vigencia desc")
		nova.desativada = 1
		nova.save()
		self.assertEqual(descontos._tabela("2027-02-01").teto_inss, 8475.55)
		self.inss = INSS_NOVA.replace("8.900,00", "8.950,00")
		self.ler()
		self.assertEqual(descontos._tabela("2027-02-01").teto_inss, 8475.55)
		self.assertIn("voltou à anterior", self.alerta())

	def test_o_que_nao_fecha_nao_muda_nada_e_avisa(self):
		for inss, ir, motivo in (
			("Página em manutenção", IR, "não achei o teto do INSS"),
			(INSS, "outra página", "não achei a tabela mensal"),
			(INSS_NOVA.replace("8.900,00", "89.000,00"), IR, "Teto do INSS foi de 8.475,55 para 89.000,00"),
			(INSS_NOVA.replace("8.900,00", "8.000,00"), IR, "Teto do INSS foi de 8.475,55 para 8.000,00"),
			(INSS.replace("8.475,55", "8.500,00"), IR, "uma pessoa conferiu"),
			(INSS, IR_NOVA.replace("R$ 412,38", "R$ 412,88"), "a parcela a deduzir da faixa 3 não fecha"),
			(INSS, IR_NOVA.replace("R$ 878,90", "R$ 888,90"), "a redução do imposto não fecha"),
			(INSS, IR_NOVA.replace("27,5%", "35,0%"), "as alíquotas mudaram"),
			(INSS, IR_NOVA.replace("R$ 5.000,00", "R$ 9.000,00"), "Imposto zero até foi de 5.000,00 para 9.000,00"),
		):  # fmt: skip
			with self.subTest(motivo):
				self.setUp()
				self.inss, self.ir = inss, ir
				self.assertEqual(self.ler(), ["2026-01-01"])
				self.assertIn(motivo, self.alerta())
				self.assertEqual(frappe.get_last_doc(descontos.DOCTYPE).teto_inss, 8475.55)
				self.inss, self.ir = INSS, IR
				self.ler()
				self.assertEqual(self.alerta(), "")  # voltou a ler: o Alerta fecha
