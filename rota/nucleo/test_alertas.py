"""Alertas da equipe (#73), no Simulado: o operador escolhe "fora do ar" no Desk, como faria numa demonstração,
e o job dos 5 minutos avisa uma vez, por e-mail, e avisa de novo quando volta."""

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import adaptadores, alertas

DESTINO = "alertas-73@exemplo.test"


class TestAlertas(IntegrationTestCase):
	def setUp(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "alertas_destino", DESTINO)
		frappe.cache.delete_keys(alertas._CHAVE)
		self.addCleanup(self.limpar)

	def limpar(self):
		frappe.db.rollback()
		for campo in ("alertas_destino", "ciot_ativo", "cobranca_ativa"):
			frappe.db.set_single_value(adaptadores.CONFIG, campo, None)
		for integracao in alertas.MONITORADAS:
			adaptadores.escolher_resposta(integracao, adaptadores.simulador(integracao).respostas[0])
		frappe.db.delete("Alerta")
		frappe.db.delete("E-mail Simulado", {"destino": DESTINO})
		frappe.cache.delete_keys(alertas._CHAVE)
		frappe.db.commit()  # nosemgrep

	def avisos(self):
		return frappe.get_all("E-mail Simulado", {"destino": DESTINO}, pluck="assunto", order_by="creation")

	def test_autorizador_fora_abre_um_alerta_e_avisa_uma_vez_so(self):
		adaptadores.escolher_resposta("autorizador_mdfe", "Fora do ar")

		alertas.conferir()
		alertas.conferir()

		self.assertEqual(self.avisos(), ["Alerta: Autorizador do MDF-e (SVRS)"])
		alerta = frappe.get_doc("Alerta", {"alvo": "Autorizador do MDF-e (SVRS)"})
		self.assertIn("Fora do ar", alerta.motivo)
		self.assertFalse(alerta.resolvido_em)

	def test_quando_volta_o_alerta_fecha_e_avisa(self):
		adaptadores.escolher_resposta("emissor_nacional", "Fora do ar")
		alertas.conferir()
		adaptadores.escolher_resposta("emissor_nacional", "Gerar a NFS-e")
		alertas.conferir()

		self.assertEqual(
			self.avisos(),
			["Alerta: Emissor Nacional da NFS-e (Sefin Nacional)", "Resolvido: Emissor Nacional da NFS-e (Sefin Nacional)"],
		)
		self.assertTrue(frappe.db.get_value("Alerta", {"alvo": "Emissor Nacional da NFS-e (Sefin Nacional)"}, "resolvido_em"))

	def test_antt_e_asaas_so_sao_conferidos_quando_ligados(self):
		adaptadores.escolher_resposta("ciot", "Gerador fora")
		adaptadores.escolher_resposta("asaas", "Asaas fora do ar")
		alertas.conferir()
		self.assertEqual(self.avisos(), [])

		frappe.db.set_single_value(adaptadores.CONFIG, {"ciot_ativo": 1, "cobranca_ativa": 1})
		alertas.conferir()
		self.assertEqual(sorted(self.avisos()), ["Alerta: CIOT na ANTT", "Alerta: Cobrança (Asaas)"])

	def test_conferir_nao_gasta_a_resposta_escolhida_no_desk(self):
		adaptadores.escolher_resposta("asaas", "Asaas fora do ar")
		frappe.db.set_single_value(adaptadores.CONFIG, "cobranca_ativa", 1)
		alertas.conferir()
		self.assertEqual(adaptadores.proxima_resposta("asaas"), "Asaas fora do ar")

	def test_taxa_de_rejeicao_alta_na_ultima_hora_abre_alerta(self):
		for _ in range(14):
			alertas.contar_resposta(rejeitada=False)
		for _ in range(6):
			alertas.contar_resposta(rejeitada=True)

		alertas.conferir()

		self.assertEqual(self.avisos(), ["Alerta: Taxa de rejeição"])
		self.assertIn("6 de 20", frappe.db.get_value("Alerta", {"alvo": alertas.REJEICAO}, "motivo"))

	def test_poucas_respostas_nao_viram_alerta_mesmo_rejeitadas(self):
		for _ in range(5):
			alertas.contar_resposta(rejeitada=True)
		alertas.conferir()
		self.assertEqual(self.avisos(), [])

	def test_taxa_que_baixa_fecha_o_alerta(self):
		for _ in range(20):
			alertas.contar_resposta(rejeitada=True)
		alertas.conferir()
		for _ in range(60):
			alertas.contar_resposta(rejeitada=False)
		alertas.conferir()
		self.assertEqual(self.avisos(), ["Alerta: Taxa de rejeição", "Resolvido: Taxa de rejeição"])
