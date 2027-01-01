"""A volta vazia que a ANTT manda pagar (Resolução ANTT 5.867/2020, art. 3º, § 4º e art. 5º, § 6º), como as pessoas logadas.

Tabela fictícia de contêiner: CCD 6 e CC 600. A ida de Goiânia a São Paulo tem 780 km no Simulado, e a volta à coleta também.
Ida: 780 x 6 + 600 = 5.280,00. Volta: 92% de 6 x 780 = 4.305,60. Juntas: 9.585,60.
"""

from unittest.mock import patch

import frappe

from rota.frete import cancelamento, carga, ciot_gerado, periodo, piso, ponto, repasse
from rota.frete.test_cancelamento import ComCancelamento
from rota.frete.test_ciot_gerado import ComCiotDoApp
from rota.frete.test_contratar import ComContrato
from rota.frete.test_externo import ComExterno
from rota.frete.test_periodo import ComPeriodo
from rota.frete.test_ponto import GOIANIA, SAO_PAULO, VERSAO, ceps_gz
from rota.frete.test_publicar_carga import FICTICIA, PISO

IDA, VOLTA, TOTAL = 5280.0, 4305.6, 9585.6
CONTEINER = [*FICTICIA, ("Conteinerizada", 3, 6.0, 600.0), ("Conteinerizada", 5, 8.0, 800.0)]


class ComConteiner:
	"""A tabela fictícia com a linha do contêiner."""

	def setUp(self):
		with patch("rota.frete.test_publicar_carga.FICTICIA", CONTEINER):
			super().setUp()

	recusa = ComCancelamento.recusa

	def de_conteiner(self, **mudancas):
		return self.dados(**{"tipo_carga": "Conteinerizada", "volta_vazia": None, "volta_contratada": 0, "valor": TOTAL, **mudancas})


class TestPisoComAVolta(ComConteiner, ComContrato):
	def test_a_conta_bate_com_a_resolucao_6097(self):
		"""6 eixos, 500 km de ida e 500 de volta: 500 x 7,4059 + 670,15 = 4.373,10, e 92% de 500 x 7,4059 = 3.406,71."""
		linha = frappe._dict(eixos=6, ccd=7.4059, cc=670.15)
		with patch.object(frappe.db, "get_values", return_value=[linha]):
			conta = piso.calcular("Conteinerizada", 6, 500, "Resolução 6.097", 500)
		self.assertEqual((conta.piso, conta.volta), (7779.81, 3406.71))

	def test_o_conteiner_paga_a_volta_e_a_carga_nao_sai_por_menos(self):
		conta = self.como(self.empresa, carga.calcular_piso, self.paradas(), "Conteinerizada", 3)
		self.assertEqual((conta["piso"], conta["piso_da_volta"], conta["km_da_volta"], conta["destino_da_volta"]), (TOTAL, VOLTA, 780, "Goiânia/GO"))
		self.assertEqual(conta["conta"], "ida: 780 km x R$ 6,0000 por km + R$ 600,00; volta vazia: 780 km x 92% de R$ 6,0000 por km")
		self.recusa("já tem outra carga contratada para a volta", self.empresa, carga.publicar, **self.de_conteiner(volta_contratada=None))
		self.recusa(r"R\$ 9\.585,60.*volta vazia", self.empresa, carga.publicar, **self.de_conteiner(valor=TOTAL - 0.01))
		x = self.como(self.empresa, carga.publicar, **self.de_conteiner())
		self.assertEqual((x["piso"], x["piso_da_volta"], x["volta_vazia"], x["volta_contratada"]), (TOTAL, VOLTA, "Contêiner", 0))
		# Quem leva lê a mesma conta antes de aceitar.
		visto = self.como(self.eu, carga.ler, x["name"])
		self.assertEqual((visto["piso"], visto["piso_da_volta"], visto["km_da_volta"], visto["destino_da_volta"]), (TOTAL, VOLTA, 780, "Goiânia/GO"))

	def test_nos_outros_tipos_a_empresa_responde_e_a_resposta_nao_vem_pronta(self):
		self.recusa("só pode levar um tipo de produto", self.empresa, carga.publicar, **self.dados(volta_vazia=None))
		self.recusa("só pode levar um tipo de produto", self.empresa, carga.publicar, **self.dados(volta_vazia="Contêiner"))
		self.assertEqual(self.como(self.empresa, carga.calcular_piso, self.paradas(), "Carga Geral", 3)["piso"], PISO)  # para ver, ainda pode faltar
		x = self.como(self.empresa, carga.publicar, **self.dados())
		self.assertEqual((x["piso"], x["piso_da_volta"], x["volta_vazia"]), (PISO, 0, "Não"))
		# 780 x 5 + 500 = 4.400,00 da ida, e 92% de 780 x 5 = 3.588,00 da volta.
		for resposta in ("Regra sanitária", "Certificação"):
			self.recusa(r"R\$ 7\.988,00", self.empresa, carga.publicar, **self.dados(volta_vazia=resposta, volta_contratada=0))
			self.assertEqual(self.como(self.empresa, carga.publicar, **self.dados(volta_vazia=resposta, volta_contratada=0, valor=7988))["piso_da_volta"], 3588)

	def test_com_outra_carga_para_a_volta_ela_nao_entra_e_quem_leva_le(self):
		x = self.como(self.empresa, carga.publicar, **self.de_conteiner(volta_contratada=1, valor=IDA))
		visto = self.como(self.eu, carga.ler, x["name"])
		self.assertEqual((visto["piso"], visto["piso_da_volta"], visto["volta_contratada"]), (IDA, 0, 1))

	def test_a_volta_pode_ser_para_outro_lugar(self):
		ponto.carregar(ceps_gz(self, GOIANIA, SAO_PAULO), *VERSAO)
		pedir = lambda cep: self.como(self.empresa, carga.calcular_piso, self.paradas(), "Conteinerizada", 3, volta_cep=cep)  # noqa: E731
		conta = pedir("01000-000")  # fica na cidade da entrega: 50 km no Simulado
		self.assertEqual((conta["km_da_volta"], conta["destino_da_volta"], conta["piso_da_volta"]), (50, "São Paulo/SP", 276))
		with self.assertRaisesRegex(frappe.ValidationError, "Não achamos o CEP 99999-999"):
			pedir("99999-999")

	def test_a_tabela_nova_refaz_as_duas_partes_e_pausa(self):
		x = self.como(self.empresa, carga.publicar, **self.de_conteiner())
		with patch("rota.frete.test_publicar_carga.FICTICIA", CONTEINER):
			self.tabela_ficticia(aumento=1.0)  # CCD 7: 780 x 7 + 600 = 6.060,00 e 92% de 780 x 7 = 5.023,20
		doc = frappe.get_doc("Carga", x["name"])
		self.assertEqual((doc.piso, doc.piso_da_volta, doc.situacao), (11083.2, 5023.2, "Pausada"))
		self.recusa(r"R\$ 11\.083,20", self.empresa, carga.mudar_valor, x["name"], 11000)
		self.assertEqual(self.como(self.empresa, carga.mudar_valor, x["name"], 11083.2)["situacao"], "Publicada")


class TestFreteComAVolta(ComConteiner, ComCiotDoApp):
	def test_o_frete_guarda_as_duas_partes_e_o_ciot_diz_que_ha_volta(self):
		dono = self.grande()
		f = frappe.get_doc("Frete", self.aceitar(self.imediato(**self.so_do_conteiner()), dono, valor=TOTAL, veiculo=dono.veiculo)["name"])
		self.assertEqual((f.valor, f.piso, f.piso_da_volta, f.km_da_volta), (TOTAL, TOTAL, VOLTA, 780))
		self.assertEqual(ciot_gerado._dados(f, frappe.utils.today())["retorno_vazio"], 1)
		# Parado na metade, leva a metade da ida e a metade da volta vazia. Com a mercadoria a bordo, a volta é outra conta.
		self.assertEqual(cancelamento.valor_do_trecho(f, 390)["valor_do_trecho"], 4792.8)
		self.assertEqual(cancelamento.valor_do_trecho(f, 390, com_a_volta_vazia=False)["valor_do_trecho"], 2640)
		self.assertEqual(cancelamento.valor_da_volta(f, 390), 2640)

	def so_do_conteiner(self):
		return {"tipo_carga": "Conteinerizada", "volta_vazia": None, "volta_contratada": 0, "valor": TOTAL}


class TestContratoERepasseComAVolta(ComConteiner, ComPeriodo):
	def test_o_contrato_sobe_ate_o_piso_com_a_volta(self):
		x = self.ativo()  # R$ 6,00 por km: R$ 4.680,00
		conta = self.como(self.empresa, periodo.calcular_valor, x["name"], self.paradas(), "Conteinerizada")
		self.assertEqual((conta["valor"], conta["piso_da_volta"]), (TOTAL, VOLTA))
		self.assertIn("R$ 4.305,60 da volta vazia até Goiânia/GO, com 780 km", conta["explicacao"])
		with self.assertRaisesRegex(frappe.ValidationError, "só pode levar um tipo de produto"):
			self.no_contrato(x, volta_vazia=None)
		f = frappe.get_doc("Frete", self.no_contrato(x, tipo_carga="Conteinerizada", volta_vazia=None, volta_contratada=0)["frete"])
		self.assertEqual((f.valor, f.piso, f.piso_da_volta), (TOTAL, TOTAL, VOLTA))

	def test_o_tac_do_repasse_tem_a_mesma_volta(self):
		pai = self.aceitar(self.imediato(tipo_carga="Conteinerizada", volta_vazia=None, volta_contratada=0, valor=TOTAL), self.dona, valor=TOTAL, veiculo=self.dona.veiculo)["name"]
		dados = {"forma_de_pagamento": "PIX", "prazo_dias_uteis": 5}
		self.recusa(r"R\$ 9\.585,60", self.dona, repasse.publicar, pai, valor=IDA, **dados)
		x = self.como(self.dona, repasse.publicar, pai, valor=TOTAL, **dados)
		self.assertEqual((x["piso"], x["piso_da_volta"], x["km_da_volta"], x["destino_da_volta"]), (TOTAL, VOLTA, 780, "Goiânia/GO"))


class TestExternoComAVolta(ComConteiner, ComExterno):
	def test_o_externo_de_conteiner_avisa_com_a_volta(self):
		x = self.externo(tipo_carga="Conteinerizada")
		self.assertEqual((x["frete"]["piso"], frappe.db.get_value("Frete", x["frete"]["name"], "piso_da_volta")), (TOTAL, VOLTA))
