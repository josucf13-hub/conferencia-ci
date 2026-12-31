"""A leitura diária das páginas do INSS e da Receita, com o texto das páginas de 30/12/2026."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from rota.emissor.doctype.descontos_do_autonomo import descontos_do_autonomo as descontos
from rota.emissor.doctype.descontos_do_autonomo import tabela_oficial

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


class TestTabelaOficial(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete(descontos.DOCTYPE)
		descontos.semear()
		frappe.db.delete("Alerta", {"alvo": tabela_oficial.ALVO})

	def ler(self, inss=INSS, ir=IR):
		with (
			patch.object(tabela_oficial, "_baixar", lambda url: inss if url == tabela_oficial.INSS else ir),
			patch.object(tabela_oficial, "today", lambda: "2027-01-13"),
		):
			tabela_oficial.conferir()
		return frappe.get_all(descontos.DOCTYPE, order_by="inicio_vigencia", pluck="name")

	def alertas(self):
		return frappe.get_all("Alerta", {"alvo": tabela_oficial.ALVO, "resolvido_em": ["is", "not set"]}, pluck="motivo")

	def test_a_carga_inicial_e_igual_as_paginas_oficiais(self):
		self.assertEqual(len(self.ler()), 1)
		self.assertEqual(self.alertas(), [])

	def test_teto_novo_cria_a_linha_com_o_imposto_anterior_e_pede_conferencia(self):
		_antiga, nova = self.ler(INSS_NOVA, None)  # a página do imposto de 2027 ainda não existe
		nova = frappe.get_doc(descontos.DOCTYPE, nova)
		self.assertEqual((str(nova.inicio_vigencia), nova.teto_inss, nova.conferido_em), ("2027-01-01", 8900, None))
		self.assertEqual((nova.faixas[-1].deducao, nova.ir_zero_ate), (908.73, 5000))
		self.assertEqual(len(self.ler(INSS_NOVA, None)), 2)  # no dia seguinte, nada repete
		with patch.object(descontos, "today", lambda: "2027-01-14"):
			self.assertIn("preencha Conferido em", descontos.pendencias()[0]["item"])

		# depois sai a do imposto, com a mesma vigência: completa a linha ainda não conferida
		ir = IR.replace("2026", "2027").replace("607,20", "650,00")
		self.assertEqual(len(self.ler(INSS_NOVA, ir)), 2)
		self.assertEqual(frappe.db.get_value(descontos.DOCTYPE, nova.name, "desconto_simplificado"), 650)

	def test_pagina_estranha_ou_fora_do_ar_nao_muda_nada_e_avisa_a_equipe(self):
		for inss, ir in (
			("Página em manutenção", IR), (None, IR), (INSS, "outra página"), (INSS_NOVA.replace("8.900,00", "89.000,00"), IR),
			(INSS.replace("8.475,55", "8.500,00"), IR),  # diferente da linha já conferida
		):  # fmt: skip
			frappe.db.delete("Alerta", {"alvo": tabela_oficial.ALVO})
			self.assertEqual(len(self.ler(inss, ir)), 1)
			self.assertEqual(len(self.alertas()), 1)
			self.assertEqual(frappe.get_last_doc(descontos.DOCTYPE).teto_inss, 8475.55)
		self.ler()
		self.assertEqual(self.alertas(), [])  # voltou a ler: o Alerta fecha
