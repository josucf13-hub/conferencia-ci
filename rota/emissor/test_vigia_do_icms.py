"""A alíquota do frete lida na lei do estado: só vale depois do toque de uma pessoa. Trechos copiados das leis em 31/12/2026."""

import re
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, today

from rota.emissor import liberacao, tributos, vigia_do_icms as vigia
from rota.nucleo import alertas, fontes

BA = "Art. 15. As alíquotas do ICMS são as seguintes: I – 20,5% (vinte e meio por cento): Nota: Redação anterior: I – 19%"
PR = "II - alíquota de doze por cento nas prestações de serviço de transporte intermunicipal e nas operações com os seguintes bens:"
PE = (
	"VII - 20,5% (vinte vírgula cinco por cento), nas demais hipóteses não relacionadas nos incisos III a VI e IX ou no art. 18-A; "
	"Redação anterior, efeitos até 31.12.2023: VII - nas demais hipóteses não relacionadas nos incisos III a VI: a) 18%;"
)
NOME = "ICMS do frete: BA"


class TestVigiaDoICMS(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete(vigia.DOCTYPE, {"uf_inicio": "BA"})
		frappe.db.delete("Fonte Oficial", {"name": NOME})
		frappe.db.delete("Alerta", {"alvo": ["in", (fontes.ALVO, vigia.VENCENDO)]})
		self.lei = BA
		remendo = patch.object(fontes, "baixar", lambda *a: (f"<p>{self.lei}</p>".encode(), None, None))
		remendo.start()
		self.addCleanup(remendo.stop)

	def linha(self, **campos):
		return frappe.get_doc({
			"doctype": vigia.DOCTYPE, "tipo_servico": "Normal", "uf_inicio": "BA", "aliquota": 20.5, "fonte": "Lei BA 7.014/1996", **campos,
		}).insert()  # fmt: skip

	def ler(self):
		fontes.conferir_uma(NOME)
		return frappe.get_doc("Fonte Oficial", NOME)

	def test_le_so_o_trecho_da_redacao_de_hoje(self):
		for uf, texto, numero in (("BA", BA, 20.5), ("PR", PR, 12), ("PE", PE, 20.5)):
			with self.subTest(uf):
				self.assertEqual(vigia.ler_lei(vigia.LEIS[uf][1], texto.encode())["aliquota"], numero)
		for ruim in ("Em manutenção", BA.replace("20,5%", "80%")):
			self.assertRaises(fontes.NaoServe, vigia.ler_lei, vigia.LEIS["BA"][1], ruim.encode())

	def test_todo_estado_tem_quem_olhe(self):
		pedido = next(f.pedido for f in vigia.FONTES if f.nome == "ICMS do frete: outros estados")
		self.assertEqual(len(liberacao.UFS), 27)
		for uf in liberacao.UFS:
			self.assertNotEqual(uf in vigia.LEIS, bool(re.search(rf"\b{uf}\b", pedido)), uf)

	def test_lei_igual_a_tabela_nao_avisa(self):
		self.linha(cst="00", inicio_vigencia="2026-01-01")
		self.assertEqual((self.ler().situacao, frappe.db.exists("Alerta", {"alvo": fontes.ALVO})), (fontes.EM_DIA, None))

	def test_lei_nova_espera_o_toque_e_a_viagem_antiga_continua_com_a_antiga(self):
		antiga = self.linha(cst="00", inicio_vigencia="2026-01-01")
		self.ler()
		self.lei = BA.replace("20,5% (vinte e meio por cento)", "21% (vinte e um por cento)")
		doc = self.ler()
		self.assertEqual(doc.situacao, fontes.MUDOU)
		self.assertIn("de 20,5% para 21%", doc.resumo)
		self.assertEqual(tributos._linha("BA", "BA", "2027-06-01", "Normal").aliquota, 20.5)  # ninguém aprovou

		self.assertRaises(frappe.ValidationError, fontes.aprovar, NOME, "2026-01-01")  # antes da linha que já vale
		fontes.aprovar(NOME, "2027-04-01")
		self.assertEqual(tributos._linha("BA", "BA", "2027-03-31", "Normal").aliquota, 20.5)
		nova = tributos._linha("BA", "BA", "2027-04-01", "Normal")
		self.assertEqual((nova.aliquota, nova.cst), (21, "00"))
		self.assertEqual(str(frappe.db.get_value(vigia.DOCTYPE, antiga.name, "fim_vigencia")), "2027-03-31")
		self.assertEqual(self.ler().situacao, fontes.EM_DIA)

	def test_linha_que_o_contador_ainda_nao_fechou_so_troca_o_numero(self):
		linha = self.linha()
		self.lei = BA.replace("20,5% (vinte e meio por cento)", "21%")
		self.ler()
		fontes.aprovar(NOME, "2027-04-01")
		linha.reload()
		self.assertEqual((linha.aliquota, linha.cst or "", frappe.db.count(vigia.DOCTYPE, {"uf_inicio": "BA"})), (21, "", 1))

	def test_linha_com_beneficio_fica_com_o_contador(self):
		self.linha(cst="20", reducao_base=50, inicio_vigencia="2026-01-01", codigo_beneficio="BA123456", percentual_desonerado=10)
		self.lei = BA.replace("20,5% (vinte e meio por cento)", "21%")
		self.ler()
		self.assertRaisesRegex(frappe.ValidationError, "benefício", fontes.aprovar, NOME, "2027-04-01")

	def test_avisa_30_dias_antes_de_a_regra_vencer_ate_alguem_renovar(self):
		linha = self.linha(cst="00", inicio_vigencia="2026-01-01", fim_vigencia=add_days(today(), 31))
		vigia.avisar_vencimentos()
		self.assertNotIn("BA", self.vencendo())
		linha.db_set("fim_vigencia", add_days(today(), 30))
		vigia.avisar_vencimentos()
		self.assertIn("Alíquota de ICMS de BA (Normal)", self.vencendo())
		linha.db_set("fim_vigencia", add_days(today(), -40))  # venceu e ninguém renovou
		vigia.avisar_vencimentos()
		self.assertIn("venceu", self.vencendo())
		self.linha(cst="00", inicio_vigencia=add_days(today(), -39))
		vigia.avisar_vencimentos()
		self.assertNotIn("Alíquota de ICMS de BA", self.vencendo())

	def vencendo(self):
		return frappe.db.get_value("Alerta", {"alvo": vigia.VENCENDO, "resolvido_em": ["is", "not set"]}, "motivo") or ""

	def test_tabela_nacional_le_a_geral_e_a_de_transporte_de_cada_estado(self):
		item = "<td>{}</td><td>NCM/SH (se aplicável)</td><td>x</td><td>Alíquota interna</td><td>{}</td><td>Data da atualização</td><td>{}</td>"
		pagina = "".join(
			f"<td>{estado}</td><p>Mercadoria</p>" + item.format("Regra Geral", "18%", "30/12/2021") + item.format("Arroz", "7%", "30/12/2021")
			+ item.format("Prestação de serviço de transporte de carga", "12%", "01/01/2022")
			for estado in ("Bahia", *(f"Estado {n}" for n in range(26)))
		)  # fmt: skip
		lidos = vigia.ler_tabela_nacional(pagina.encode())
		self.assertEqual(len(lidos), 54)
		self.assertIn("Bahia, Regra Geral: 18% (30/12/2021)", lidos)
		self.assertIn("Bahia, Prestação de serviço de transporte de carga: 12% (01/01/2022)", lidos)
		self.assertRaises(fontes.NaoServe, vigia.ler_tabela_nacional, b"<p>Bahia</p>")
