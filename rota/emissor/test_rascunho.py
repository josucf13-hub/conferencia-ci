"""Rascunho sem sinal (#68): o aparelho monta a Nota sem rede e, ao reconectar, ela sobe sem duplicar e espera o
toque em Emitir. MariaDB de verdade; o único falso é o enqueue do worker, como nos outros testes da Nota."""

from datetime import date
from unittest.mock import patch

import frappe

from rota.emissor import emissao, tributos
from rota.emissor.test_emissao import Emissao, nota_completa
from rota.emissor.test_tributos import Aliquotas
from rota.nucleo import adaptadores, certificado


class TestRascunho(Emissao):
	def subir(self, id_local, ator=None, **mudancas):
		nota = self.como(ator or self.eu, emissao.salvar, id_local=id_local, **nota_completa(**mudancas))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return nota

	def test_subir_duas_vezes_o_mesmo_rascunho_nao_duplica(self):
		primeira = self.subir("aparelho-0001")
		segunda = self.subir("aparelho-0001")  # a resposta se perdeu e o aparelho tenta de novo

		self.assertEqual(primeira["name"], segunda["name"])
		self.assertEqual(frappe.db.count("Nota", {"id_local": "aparelho-0001"}), 1)

	def test_subir_de_novo_antes_de_emitir_atualiza_a_mesma_nota(self):
		primeira = self.subir("aparelho-0009")
		segunda = self.subir("aparelho-0009", produto="Milho")  # a pessoa seguiu digitando depois de a nota subir

		self.assertEqual(segunda["name"], primeira["name"])
		self.assertEqual(segunda["produto"], "Milho")

	def test_rascunho_sincronizado_nao_e_emitido_sem_o_toque(self):
		nota = self.subir("aparelho-0002")

		self.assertEqual(nota["situacao"], "Pronta para emitir")
		self.assertEqual(self.como(self.eu, emissao.ler, nota["name"])["documentos"], [])
		self.enfileirar.assert_not_called()
		# O toque em Emitir, assinado pelo aparelho, é o que põe na fila.
		self.assertEqual(self.emitir(nota["name"])["situacao"], "Emitindo")
		self.enfileirar.assert_called_once()

	def test_os_tributos_vem_calculados_ao_subir(self):
		nota = self.subir("aparelho-0003")

		(cte,) = nota["tributos"]
		self.assertEqual(cte["cfop"], "6353")  # GO para MG, a contribuinte
		self.assertTrue(cte["icms"])

	def test_rascunho_incompleto_sobe_com_as_pendencias_e_sem_tributos(self):
		nota = self.subir("aparelho-0004", ciot=None)

		self.assertEqual(nota["situacao"], "Rascunho")
		self.assertIn("CIOT", " ".join(nota["pendencias"]))
		self.assertIsNone(nota["tributos"])

	def test_subir_de_novo_depois_de_emitida_devolve_a_nota_sem_mexer(self):
		nota = self.subir("aparelho-0005")
		self.emitir(nota["name"])
		frappe.db.commit()  # nosemgrep

		de_novo = self.subir("aparelho-0005", produto="Milho")

		self.assertEqual(de_novo["name"], nota["name"])
		self.assertEqual(de_novo["produto"], "Soja em grãos")
		self.assertEqual(de_novo["situacao"], "Emitindo")

	def test_a_tela_antiga_nao_muda_nem_duplica_a_nota_autorizada(self):
		nota = self.subir("aparelho-0010")["name"]
		self.assertEqual(self.emitir_e_processar(nota).situacao, "Autorizada")
		frappe.db.commit()  # nosemgrep
		antes, quantas = frappe.get_doc("Nota", nota).as_json(), frappe.db.count("Nota")

		# Pelo id do aparelho, devolve a que saiu; pelo nome da Nota, recusa.
		velha = {"origem_municipio": "Anápolis", "origem_cod_mun": "5201108", "produto": "Milho", "valor_frete": 1}
		de_novo = self.subir("aparelho-0010", **velha)
		self.assertEqual((de_novo["name"], de_novo["situacao"]), (nota, "Autorizada"))
		with self.assertRaisesRegex(frappe.ValidationError, "já foi para o autorizador e não muda mais"):
			self.como(self.eu, emissao.salvar, nota=nota, **nota_completa(**velha))

		self.assertEqual(frappe.get_doc("Nota", nota).as_json(), antes)
		self.assertEqual(frappe.db.count("Nota"), quantas)

	def test_o_id_de_outro_caminhoneiro_nao_entrega_a_nota_dele(self):
		minha = self.subir("aparelho-0006")
		outro = self.tac_cnpj()

		with self.assertRaises(frappe.ValidationError):
			self.subir("aparelho-0006", ator=outro)
		self.assertEqual(frappe.db.count("Nota", {"id_local": "aparelho-0006"}), 1)
		self.assertEqual(frappe.db.get_value("Nota", minha["name"], "owner"), self.eu.usuario)


class TestRascunhoDoRegimeNormal(Aliquotas, TestRascunho):
	def setUp(self):
		super().setUp()
		self.como(self.eu, certificado.salvar_emitente, regime="3")
		self.aliquota(uf_fim="MG", cst="00", aliquota=12)

	def test_ao_subir_vem_o_icms_o_ibs_e_a_cbs_para_conferir(self):
		(cte,) = self.subir("aparelho-0007")["tributos"]

		self.assertEqual((cte["cfop"], cte["icms"]), ("6353", "180.00"))
		self.assertTrue(cte["ibs"] and cte["cbs"])

	def test_calculadora_fora_o_rascunho_sobe_sem_a_previa_e_nada_e_emitido(self):
		# a Calculadora só entra a partir de 01/03/2027
		inicio = patch.object(tributos, "INICIO_GTRIBSN", date(2026, 1, 1))
		inicio.start()
		self.addCleanup(inicio.stop)
		adaptadores.escolher_resposta("calculadora", "Fora do ar")
		frappe.db.commit()  # nosemgrep

		nota = self.subir("aparelho-0008")

		self.assertEqual(nota["situacao"], "Pronta para emitir")
		self.assertIsNone(nota["tributos"])
		self.enfileirar.assert_not_called()
