"""O que ainda dá para fazer com a Nota, no Simulado: a resposta que a tela mostra é a mesma que o servidor cobra."""

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from rota.emissor import acoes, emissao, eventos, test_eventos
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_eventos import JUSTIFICATIVA
from rota.nucleo import conta


class TestAcoes(Emissao):
	autorizada, pedir = test_eventos.TestEventos.autorizada, test_eventos.TestEventos.pedir

	def emitida_ha(self, horas):
		"""A Nota autorizada como se a SEFAZ tivesse respondido há tantas horas, e essa hora."""
		nota, quando = self.autorizada(), add_to_date(now_datetime(), hours=-horas)
		frappe.db.set_value("Documento da Nota", {"parent": nota}, "autorizado_em", quando)
		frappe.db.commit()  # nosemgrep
		return nota, get_datetime(quando)

	def acoes(self, nota):
		return self.como(self.eu, emissao.ler, nota)["acoes"]

	def recusa(self, nota):
		"""O que o servidor responde a quem toca em Cancelar assim mesmo."""
		with self.assertRaises(frappe.ValidationError) as recusa:
			self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA)
		return str(recusa.exception)

	def test_recem_autorizada_cancela_ate_24_horas_do_mdfe(self):
		nota, quando = self.emitida_ha(2)
		tela = self.acoes(nota)
		self.assertEqual(list(tela), ["Cancelar", "Encerrar", "Incluir condutor", "Carta de correção", "Insucesso na entrega"])
		self.assertTrue(all(a["pode"] for a in tela.values()))
		self.assertEqual(tela["Cancelar"]["ate"], add_to_date(quando, hours=24))

	def test_passadas_as_24_horas_diz_para_encerrar_na_coleta_antes_e_ate_quando_o_cte_cancela(self):
		nota, quando = self.emitida_ha(48)
		cancelar = self.acoes(nota)["Cancelar"]
		self.assertEqual((cancelar["pode"], cancelar["antes"]), (False, {"municipio": "Goiânia", "uf": "GO"}))
		self.assertEqual(cancelar["ate"], add_to_date(quando, hours=168))
		self.assertEqual(self.recusa(nota), cancelar["motivo"])

		self.pedir(nota, "Encerrar", local=cancelar["antes"])  # o que a tela manda fazer
		cancelar = self.acoes(nota)["Cancelar"]
		self.assertEqual((cancelar["pode"], cancelar["ate"]), (True, add_to_date(quando, hours=168)))
		self.assertEqual(self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA).situacao, "Cancelada")

	def test_passados_os_7_dias_do_cte_nao_promete_cancelar_nem_encerrando_antes(self):
		nota, _quando = self.emitida_ha(8 * 24)
		tela = self.acoes(nota)
		self.assertEqual((tela["Cancelar"]["pode"], tela["Cancelar"]["antes"]), (False, None))
		self.assertIn("168 horas (7 dias)", tela["Cancelar"]["motivo"])
		self.assertIn("MDF-e continua aberto", tela["Cancelar"]["motivo"])
		self.assertEqual(self.recusa(nota), tela["Cancelar"]["motivo"])
		self.assertTrue(tela["Encerrar"]["pode"])

	def test_com_carta_de_correcao_ou_viagem_encerrada_a_tela_diz_por_que_nao_cancela(self):
		nota = self.pedir(self.autorizada(), "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2").name
		cancelar = self.acoes(nota)["Cancelar"]
		self.assertEqual((cancelar["pode"], cancelar["motivo"]), (False, acoes.COM_CARTA_DE_CORRECAO))

		self.encerrada(nota)
		nota = self.pedir(self.autorizada(), "Encerrar").name
		tela = self.acoes(nota)
		self.assertEqual(list(tela), ["Cancelar", "Carta de correção", "Insucesso na entrega"])  # sem MDF-e aberto, nada dele
		self.assertEqual((tela["Cancelar"]["pode"], tela["Cancelar"]["motivo"]), (False, acoes.VIAGEM_ENCERRADA))

	def test_rascunho_emitindo_e_cancelada_nao_oferecem_nada(self):
		nota = self.nova_nota()
		self.assertEqual(self.acoes(nota), {})
		self.assertEqual(self.emitir(nota)["acoes"], {})
		self.como(self.eu, emissao.processar, nota)
		self.assertEqual(self.acoes(self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA).name), {})

	def test_a_exclusao_da_conta_espera_o_mesmo_prazo(self):
		def cancelaveis():
			return [p for p in self.como(self.eu, conta.antes_de_excluir)["pendencias"] if "ainda pode ser cancelado" in p]

		nota, _quando = self.emitida_ha(48)
		self.assertEqual(len(cancelaveis()), 1)  # dá para encerrar na coleta e cancelar o CT-e
		frappe.db.set_value("Documento da Nota", {"parent": nota}, "autorizado_em", add_to_date(now_datetime(), hours=-8 * 24))
		frappe.db.commit()  # nosemgrep
		self.assertEqual(cancelaveis(), [])

	def test_sem_a_nota_autorizada_o_servidor_diz_o_que_falta(self):
		doc = frappe.get_doc("Nota", self.nova_nota())
		for acao, texto in acoes.SEM_DOCUMENTO.items():
			with self.subTest(acao=acao), self.assertRaisesRegex(frappe.ValidationError, texto):
				acoes.exigir(doc, acao)
		self.assertEqual(set(acoes.DOCUMENTOS), set(eventos.ACOES))
