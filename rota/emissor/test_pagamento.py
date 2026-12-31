"""Pagamento do frete à vista ou a prazo no MDF-e (#55, revisão de 24/12/2026), no Simulado: MariaDB de verdade e o
XML validado no XSD oficial (mdfeModalRodoviario_v3.00).

O prazo de quitação não passa de 30 dias úteis (Lei 13.703/2018, art. 7º, § 12, na redação da Lei 15.485/2026).
Regras do grupo infPag no MOC do MDF-e 3.00b: F52 e F53 (infPrazo só a prazo), F59 a F62 (parcelas em ordem, não
antes da emissão, soma com o adiantamento igual ao vContrato) e F63 (à vista sem adiantamento).
"""

import frappe
from frappe.utils import add_days, getdate, today
from lxml import etree

from rota.emissor import dfe, emissao, suspensao
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_varias_coletas import goiania_para_uberlandia_e_campinas

NS = {"m": dfe.NS_MDFE}


class TestPagamentoAPrazo(Emissao):
	def a_prazo(self, parcelas, adiantamento=1800, **mudancas):
		return self.nova_nota(
			**{"valor_frete": 6000, **mudancas}, pagamento_a_prazo=1, pagamento_adiantamento=adiantamento,
			parcelas=[{"vencimento": str(v), "valor": valor} for v, valor in parcelas],
		)  # fmt: skip

	def test_6000_com_1800_de_adiantamento_e_saldo_em_10_dias_sai_no_mdfe(self):
		vencimento = add_days(today(), 10)
		nota = self.emitir_e_processar(self.a_prazo([(vencimento, 4200)]))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		raiz = etree.fromstring(self.documento(nota, "MDF-e").xml.encode())
		dfe.validar(raiz, dfe.MDFE)  # XSD oficial
		pag = raiz.find(".//m:infPag", NS)
		self.assertEqual(
			[(f.tag.split("}")[1], f.text) for f in pag if f.tag.split("}")[1] in ("vContrato", "indPag", "vAdiant")],
			[("vContrato", "6000.00"), ("indPag", "1"), ("vAdiant", "1800.00")],
		)
		prazo = pag.find("m:infPrazo", NS)
		self.assertEqual(
			[prazo.findtext(f"m:{c}", namespaces=NS) for c in ("nParcela", "dVenc", "vParcela")],
			["001", str(getdate(vencimento)), "4200.00"],
		)

	def test_a_vista_nao_leva_adiantamento_nem_parcelas(self):
		nota = self.emitir_e_processar(self.nova_nota(valor_frete=6000, pagamento_adiantamento=1800))

		raiz = etree.fromstring(self.documento(nota, "MDF-e").xml.encode())
		pag = raiz.find(".//m:infPag", NS)
		self.assertEqual(pag.findtext("m:indPag", namespaces=NS), "0")
		self.assertIsNone(pag.find("m:vAdiant", NS))  # regra F63, rejeição 739
		self.assertIsNone(pag.find("m:infPrazo", NS))  # regra F53, rejeição 729

	def test_prazo_acima_de_30_dias_uteis_nao_passa(self):
		nota = self.a_prazo([(suspensao.dias_uteis(getdate(), 31), 4200)])

		pendencias = " ".join(self.como(self.eu, emissao.ler, nota)["pendencias"])
		self.assertIn("30 dias úteis", pendencias)
		with self.assertRaisesRegex(frappe.ValidationError, "30 dias úteis"):
			self.emitir(nota)
		self.enfileirar.assert_not_called()

	def test_parcelas_que_nao_fecham_com_o_frete_o_app_pede_antes_de_enviar(self):
		nota = self.a_prazo([(add_days(today(), 10), 4000)])

		pendencias = " ".join(self.como(self.eu, emissao.ler, nota)["pendencias"])
		self.assertIn("fechar com o valor do frete", pendencias)  # regra F62, rejeição 738

	def test_duas_parcelas_no_mesmo_dia_o_app_pede_para_mudar(self):
		dia = add_days(today(), 10)
		nota = self.a_prazo([(dia, 2000), (dia, 2200)])
		self.assertIn("depois da anterior", " ".join(self.como(self.eu, emissao.ler, nota)["pendencias"]))  # F61, rejeição 737

	def test_com_um_mdfe_por_estado_cada_um_leva_a_sua_parte_do_prazo(self):
		# Frete de 1500 dividido por peso vezes distância: 420 para MG (350 km) e 1080 para SP (900 km), #57.
		cinco, dez = add_days(today(), 5), add_days(today(), 10)
		nota = self.a_prazo(
			[(cinco, 600), (dez, 450)], adiantamento=450, valor_frete=1500, **goiania_para_uberlandia_e_campinas()
		)
		nota = self.emitir_e_processar(nota)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		pagamentos = []
		for d in nota.documentos:
			if d.tipo == "MDF-e":
				raiz = etree.fromstring(d.xml.encode())
				dfe.validar(raiz, dfe.MDFE)
				pag = raiz.find(".//m:infPag", NS)
				pagamentos.append([pag.findtext(f"m:{c}", namespaces=NS) for c in ("vContrato", "vAdiant")]
					+ [p.findtext("m:vParcela", namespaces=NS) for p in pag.findall("m:infPrazo", NS)])  # fmt: skip
		self.assertEqual(pagamentos, [["420.00", "126.00", "168.00", "126.00"], ["1080.00", "324.00", "432.00", "324.00"]])
