"""CIOT da frota própria (#89), no Simulado: MariaDB de verdade, A1 fictício, o falso da ANTT e do gerador
(o mesmo do Simulado), cada mensagem conferida no leiaute do DCS PEF v1.2.

O teste do serviço interno com a DLL da ANTT roda só aqui na máquina e pula sem ela: a DLL nunca entra no
repositório, no CI nem na imagem.
"""

import os
import shutil
import socket
import subprocess
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, getdate, now_datetime, today
from lxml import etree

from rota.emissor import antt, ciot, dfe, emissao, eventos
from rota.emissor.test_emissao import nota_completa
from rota.emissor.test_empresa import ComEmpresa
from rota.emissor.test_nfse import na_cidade
from rota.nucleo import adaptadores, aparelho, empresa, formatos
from rota.nucleo.test_aparelho import Navegador
from rota.tests.certificados import CONFIG

DLL = Path(
	os.environ.get(
		"CIOT_DLL", "/opt/rota-externos/antt-ciot/producao/lib/GeradorCIOTShared.dll"
	)
)
SERVICO = Path(__file__).resolve().parents[2] / "servicos" / "gerador-ciot"


class TestCiot(ComEmpresa):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(CONFIG, "ciot_ativo", 1)
		frappe.db.commit()  # nosemgrep

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.set_single_value(CONFIG, "ciot_ativo", 0)
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	def nota(self, gestor, **mudancas):
		return self.nota_da_empresa(gestor, **{"ciot": "", "ciot_documento": "", "distancia_km": 880, **mudancas})

	def encerrar_ciot(self, gestor, nota, navegador=None):
		desafio = aparelho.desafio()["desafio"]
		return ciot.encerrar_assinado(nota, (navegador or gestor.navegador).assinar(desafio, "Encerrar CIOT", nota))

	def evento(self, gestor, nota, acao, **dados):
		"""A ação como o app faz: assinada pelo aparelho do gestor, e depois o que o worker roda."""

		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return eventos.pedir_assinado(nota, acao, dados, gestor.navegador.assinar(desafio, acao, nota))

		self.assertEqual(self.como(gestor, assinado)["situacao"], "Emitindo")
		job = {
			k: v
			for k, v in self.enfileirar.call_args.kwargs.items()
			if k in ("nota", "acao", "antes", "dados")
		}
		self.como(gestor, eventos.processar_evento, **job)
		return frappe.get_doc("Nota", nota)

	# --- quando o app gera ---

	def test_com_3_caminhoes_nao_gera_com_4_gera(self):
		gestor = self.gestor(caminhoes=3)
		nota = self.como(
			gestor,
			emissao.salvar,
			**nota_completa(veiculo=gestor.veiculo, motorista=gestor.motorista, ciot=""),
		)
		self.assertIn("o CIOT (12 números) e o CPF ou CNPJ de quem o gerou", nota["pendencias"])

		self.como(
			gestor, empresa.salvar_veiculo,
			tipo="Tração", placa="QUA4R44", tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		nota = self.como(gestor, emissao.salvar, nota=nota["name"], ciot="", distancia_km=880)
		self.assertEqual(nota["pendencias"], [])
		self.assertEqual(nota["situacao"], "Pronta para emitir")

		doc = self.processar(nota["name"], gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertEqual((doc.ciot_gerado, doc.ciot_situacao), (1, "Declarado"))
		self.assertRegex(doc.ciot, r"^\d{12}$")
		self.assertEqual(doc.ciot_documento, frappe.db.get_value("Empresa", gestor.empresa, "cnpj"))
		self.assertRegex(doc.ciot_protocolo, r"^\d{16}$")
		self.assertIn(f"<CIOT>{doc.ciot}</CIOT>", self.xml_do_mdfe(doc))

	def test_o_ciot_gerado_pede_a_chave_pix_e_nunca_vai_como_outros(self):
		"""A conta bancária no DCS (TipoPagamento 2, 3 ou 4) pede o número da conta, que a Nota não guarda; o 5
		("Outros") deixaria o CIOT diferente do infBanc do MDF-e. Com o CIOT gerado, o recebimento é pelo PIX (#89)."""
		gestor = self.gestor(caminhoes=4)
		nota = self.como(
			gestor, emissao.salvar,
			**nota_completa(veiculo=gestor.veiculo, motorista=gestor.motorista, ciot="", distancia_km=10,
				pagamento_pix="", pagamento_banco="001", pagamento_agencia="1234-5"),
		)  # fmt: skip
		self.assertEqual(nota["pendencias"], ["a chave PIX onde a Empresa recebe o frete (para o CIOT)"])

	def test_sem_a_distancia_o_app_pede_antes_de_enviar(self):
		gestor = self.gestor(caminhoes=4)
		nota = self.como(
			gestor,
			emissao.salvar,
			**nota_completa(veiculo=gestor.veiculo, motorista=gestor.motorista, ciot=""),
		)
		self.assertEqual(nota["pendencias"], ["a distância da viagem em km (para o CIOT)"])

	def test_desligado_no_desk_o_ciot_e_digitado(self):
		frappe.db.set_single_value(CONFIG, "ciot_ativo", 0)
		frappe.db.commit()  # nosemgrep
		gestor = self.gestor(caminhoes=4)
		nota = self.como(
			gestor,
			emissao.salvar,
			**nota_completa(veiculo=gestor.veiculo, motorista=gestor.motorista, ciot=""),
		)
		self.assertIn("o CIOT (12 números) e o CPF ou CNPJ de quem o gerou", nota["pendencias"])

	def test_equiparada_a_tac_cai_no_ciot_digitado(self):
		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor)
		adaptadores.escolher_resposta("ciot", "Rejeição 314")
		frappe.db.commit()  # nosemgrep

		doc = self.processar(nota, gestor)
		self.assertEqual(doc.situacao, "Rascunho")
		self.assertIn("quem contratou a sua empresa", doc.motivo_situacao)
		self.assertFalse(doc.documentos)  # nem o CT-e saiu
		self.assertEqual(frappe.db.get_value("Empresa", gestor.empresa, "ciot_equiparada"), 1)
		self.assertIn("o CIOT (12 números) e o CPF ou CNPJ de quem o gerou", doc.pendencias())

		self.como(gestor, emissao.salvar, nota=nota, ciot="123456789012", ciot_documento="33444555000181")
		frappe.db.commit()  # nosemgrep
		doc = self.processar(nota, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertEqual((doc.ciot, doc.ciot_gerado), ("123456789012", 0))

	# --- quem diz de quem é o CIOT é a ANTT (Lei 11.442/2007, art. 5º-A, § 3º) ---

	def antt_diz(self, gestor, resposta=None):
		if resposta:
			adaptadores.escolher_resposta("conferencia_antt", resposta)
		emitente, rntrc = frappe.db.get_value("Empresa", gestor.empresa, ["emitente", "rntrc"])
		self.como(gestor, antt.perguntar_rntrc, emitente, rntrc)
		frappe.db.commit()  # nosemgrep

	def rascunho(self, gestor, **mudancas):
		dados = nota_completa(veiculo=gestor.veiculo, motorista=gestor.motorista, **{"ciot": "", "ciot_documento": "", "distancia_km": 880, **mudancas})
		return self.como(gestor, emissao.salvar, **dados)

	def test_2_caminhoes_no_app_e_5_na_antt_o_app_gera(self):
		gestor = self.gestor(caminhoes=2)
		self.assertFalse(self.rascunho(gestor)["ciot_gera"])  # a ANTT ainda não disse: vale a contagem do app
		self.antt_diz(gestor, "Não equiparada a TAC")
		nota = self.rascunho(gestor)
		self.assertEqual((nota["ciot_gera"], nota["pendencias"]), (True, []))

	def test_4_caminhoes_no_app_e_equiparada_na_antt_o_ciot_e_de_quem_contratou(self):
		gestor = self.gestor(caminhoes=4)
		self.antt_diz(gestor, "Equiparada a TAC")
		self.assertIn("o CIOT (12 números) e o CPF ou CNPJ de quem o gerou", self.rascunho(gestor)["pendencias"])

	def test_quem_passa_de_3_para_4_caminhoes_deixa_o_ciot_digitado(self):
		gestor = self.gestor(caminhoes=3)
		self.antt_diz(gestor)
		digitada = self.rascunho(gestor, ciot="123456789012", ciot_documento="33444555000181")
		self.assertFalse(digitada["ciot_gera"])
		self.enfileirar.reset_mock()
		self.como(
			gestor, empresa.salvar_veiculo,
			tipo="Tração", placa="QUA4R44", tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		pedido = next(c for c in self.enfileirar.call_args_list if c.args[0] is antt.perguntar_rntrc)
		self.como(gestor, antt.perguntar_rntrc, pedido.kwargs["emitente"], pedido.kwargs["rntrc"])
		self.assertTrue(self.rascunho(gestor)["ciot_gera"])
		self.assertFalse(self.como(gestor, emissao.ler, digitada["name"])["ciot_gera"])  # o CIOT que já veio de fora fica

	def test_a_antt_sem_resposta_nao_apaga_o_que_ela_ja_disse(self):
		gestor = self.gestor(caminhoes=2)
		self.antt_diz(gestor, "Sem resposta")
		self.assertIsNone(frappe.db.get_value("Empresa", gestor.empresa, "ciot_equiparada_em"))
		self.assertFalse(self.rascunho(gestor)["ciot_gera"])
		self.antt_diz(gestor, "Não equiparada a TAC")
		self.antt_diz(gestor, "Sem resposta")
		self.assertTrue(self.rascunho(gestor)["ciot_gera"])

	def test_gerador_fora_a_nota_para_e_aceita_o_ciot_obtido_por_fora(self):
		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor)
		adaptadores.escolher_resposta("ciot", "Gerador fora")
		frappe.db.commit()  # nosemgrep

		doc = self.processar(nota, gestor)
		self.assertEqual(doc.situacao, "Pronta para emitir")
		self.assertIn("O gerador do CIOT não respondeu.", doc.motivo_situacao)
		self.assertIn("A Nota não sai sem CIOT", doc.motivo_situacao)
		self.assertIn("CIOT obtido por fora", doc.motivo_situacao)
		self.assertFalse(doc.documentos)  # nem o CT-e saiu
		self.assertFalse(doc.ciot)

		lida = self.como(gestor, emissao.salvar, nota=nota, ciot_digitado=1)
		self.assertIn("o CIOT (12 números) e o CPF ou CNPJ de quem o gerou", lida["pendencias"])
		self.como(gestor, emissao.salvar, nota=nota, ciot="123456789012", ciot_documento="33444555000181")
		frappe.db.commit()  # nosemgrep
		doc = self.processar(nota, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertEqual((doc.ciot, doc.ciot_gerado), ("123456789012", 0))
		self.assertIn("<CIOT>123456789012</CIOT>", self.xml_do_mdfe(doc))
		self.assertEqual(frappe.db.get_value("Empresa", gestor.empresa, "ciot_equiparada"), 0)  # só esta Nota

	def test_o_numero_so_entra_no_mdfe_depois_que_a_antt_aceita(self):
		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor, distancia_km=123456789)  # DistanciaPercorrida tem até 8 números no DCS

		doc = self.processar(nota, gestor)
		self.assertNotEqual(doc.situacao, "Autorizada")
		self.assertIn("DistanciaPercorrida", doc.motivo_situacao)
		self.assertFalse(doc.documentos)
		self.assertEqual((doc.ciot, doc.ciot_documento, doc.ciot_gerado), (None, None, 0))  # o número não declarado some
		lida = self.como(gestor, emissao.salvar, nota=nota, ciot_digitado=1)
		self.assertIn("o CIOT (12 números) e o CPF ou CNPJ de quem o gerou", lida["pendencias"])

		self.como(gestor, emissao.salvar, nota=nota, ciot_digitado=0, distancia_km=880)
		frappe.db.commit()  # nosemgrep
		doc = self.processar(nota, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertEqual((doc.ciot_gerado, doc.ciot_situacao), (1, "Declarado"))
		self.assertRegex(doc.ciot_protocolo, r"^\d{16}$")
		self.assertIn(f"<CIOT>{doc.ciot}</CIOT>", self.xml_do_mdfe(doc))

	# --- ligado à placa (Portaria SUROC 6/2026, art. 6º, § 2º) ---

	def rejeitada_com_ciot(self, gestor, **mudancas):
		"""O CIOT saiu e o CT-e voltou: a Nota fica para corrigir, com o CIOT declarado."""
		nota = self.nota(gestor, **mudancas)
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
		frappe.db.commit()  # nosemgrep
		doc = self.processar(nota, gestor)
		self.assertEqual((doc.situacao, doc.ciot_situacao), ("Rejeitada", "Declarado"), doc.motivo_situacao)
		self.assertEqual(doc.ciot_placa, frappe.db.get_value("Veiculo", gestor.veiculo, "placa"))  # a Nota guarda a placa
		return doc

	def outro_caminhao(self, gestor):
		return frappe.db.get_value("Veiculo", {"empresa": gestor.empresa, "tipo": "Tração", "name": ["!=", gestor.veiculo]})

	def test_troca_de_caminhao_antes_de_emitir_gera_outro_ciot_e_nao_reaproveita_o_numero(self):
		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor)
		outro = self.outro_caminhao(gestor)
		self.como(gestor, emissao.salvar, nota=antes.name, veiculo=outro)
		frappe.db.commit()  # nosemgrep

		with patch.object(ciot.Simulado, "cancelar", autospec=True, side_effect=ciot.Simulado.cancelar) as cancelar:
			doc = self.processar(antes.name, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertNotEqual(doc.ciot, antes.ciot)
		self.assertEqual(doc.ciot_placa, frappe.db.get_value("Veiculo", outro, "placa"))
		self.assertEqual(doc.ciot_situacao, "Declarado")
		self.assertEqual(
			cancelar.call_args.args[1]["CodigoIdentificacaoOperacao"], f"{antes.ciot}{antes.ciot_verificador}"
		)  # o antigo foi cancelado na ANTT
		self.assertIn(f"<CIOT>{doc.ciot}</CIOT>", self.xml_do_mdfe(doc))

	def test_trocar_so_o_reboque_antes_de_emitir_gera_outro_ciot(self):
		gestor = self.gestor(caminhoes=4)
		um, outro = self.com_reboques(gestor)
		antes = self.rejeitada_com_ciot(gestor, reboques=[um])
		self.como(gestor, emissao.salvar, nota=antes.name, reboques=[outro])  # o mesmo caminhão
		frappe.db.commit()  # nosemgrep

		with patch.object(ciot.Simulado, "cancelar", autospec=True, side_effect=ciot.Simulado.cancelar) as cancelar:
			doc = self.processar(antes.name, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertNotEqual(doc.ciot, antes.ciot)
		self.assertEqual(doc.ciot_placa, antes.ciot_placa)
		self.assertEqual(
			cancelar.call_args.args[1]["CodigoIdentificacaoOperacao"], f"{antes.ciot}{antes.ciot_verificador}"
		)
		self.assertEqual([v["Placa"] for v in ciot.declaracao(doc)["Veiculos"]][1:], ["RBQ2B22"])
		self.assertIn(f"<CIOT>{doc.ciot}</CIOT>", self.xml_do_mdfe(doc))

	def test_cancelar_a_nota_sem_documento_autorizado_cancela_o_ciot(self):
		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor)  # o CIOT saiu, o CT-e não
		self.assertTrue(self.como(gestor, emissao.ler, antes.name)["acoes"]["Cancelar"]["so_o_ciot"])  # a tela oferece Cancelar

		doc = self.evento(gestor, antes.name, "Cancelar", justificativa="Frete desfeito antes de o caminhão sair")
		self.assertEqual(doc.situacao, "Cancelada", doc.motivo_situacao)
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente), ("Cancelado", None))  # a ANTT não fica com ele aberto (#89 a)
		self.assertEqual(self.como(gestor, emissao.ler, doc.name)["acoes"], {})

	def test_com_o_ciot_declarado_o_frete_a_carga_e_o_pagamento_nao_mudam_na_nota(self):
		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor, pagamento_pix="fulano@pix.com")
		novos = {"valor_frete": 999, "peso": 1, "ncm": "10019900", "pagamento_pix": "outra@pix.com", "distancia_km": 10, "cep_descarga": "38400999"}
		with self.assertRaisesRegex(frappe.ValidationError, "já foi no CIOT"):
			self.como(gestor, emissao.salvar, nota=antes.name, pagamento_pix="ful.ano@pix.com")  # outra chave, e não máscara
		for campo, valor in novos.items():  # calar levaria à mesma recusa da SEFAZ
			with self.assertRaisesRegex(frappe.ValidationError, f"já foi no CIOT {antes.ciot}"):
				self.como(gestor, emissao.salvar, nota=antes.name, **{campo: valor})
		# A tela manda tudo de volta, e com a máscara dela: o que não mudou não é recusado, e o resto se corrige.
		iguais = {c: antes.get(c) for c in (*emissao.PRAZO[:2], *emissao.NA_DECLARACAO, "ciot", "ciot_documento")}
		self.como(gestor, emissao.salvar, nota=antes.name, **{
			**iguais, "peso": str(antes.peso), "cep_carga": f"{antes.cep_carga[:5]}-{antes.cep_carga[5:]}", "averbacao": "AVERB999",
			"parcelas": [],
		})  # fmt: skip
		doc = frappe.get_doc("Nota", antes.name)
		for campo in novos:
			self.assertEqual(doc.get(campo), antes.get(campo), campo)  # o que a ANTT recebeu (#89 c)
		self.assertEqual(doc.averbacao, "AVERB999")

	def test_tirar_a_segunda_entrega_com_o_ciot_declarado_leva_a_nota_toda_para_a_primeira(self):
		from rota.emissor.test_varias_coletas import goiania_para_uberlandia_e_campinas

		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor, **goiania_para_uberlandia_e_campinas())
		with self.assertRaisesRegex(frappe.ValidationError, "já foi no CIOT"):  # o total não vem das entregas
			self.como(gestor, emissao.salvar, nota=antes.name, valor_frete=antes.valor_frete + 300)
		so_uma = {  # o que a tela manda: sem a tabela, e com os campos da primeira
			"entregas": [], "peso": 16000, "valor_carga": 50000, "distancia_km": 350, "destino_cod_mun": "3170206",
			"destino_municipio": "Uberlândia", "destino_uf": "MG", "cep_descarga": "38400000",
		}  # fmt: skip
		self.como(gestor, emissao.salvar, nota=antes.name, **so_uma)
		doc = self.processar(antes.name, gestor)
		self.assertEqual({c: doc.get(c) for c in so_uma}, so_uma)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertNotEqual(doc.ciot, antes.ciot)  # a declaração é outra

	def test_o_que_a_antt_recebeu_mudou_por_fora_gera_outro_ciot(self):
		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor)
		frappe.db.set_value("Nota", antes.name, "valor_frete", antes.valor_frete + 100)  # como se viesse das entregas
		frappe.db.commit()  # nosemgrep

		doc = self.processar(antes.name, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertNotEqual(doc.ciot, antes.ciot)  # o MDF-e não sai com um CIOT de outro valor
		self.assertEqual(ciot.declaracao(doc)["ValorFrete"], float(antes.valor_frete + 100))

	def test_mudar_os_eixos_do_caminhao_antes_de_emitir_gera_outro_ciot(self):
		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor)
		self.como(gestor, empresa.salvar_veiculo, nome=gestor.veiculo, eixos=2)  # na frota, não na Nota
		frappe.db.commit()  # nosemgrep

		doc = self.processar(antes.name, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertNotEqual(doc.ciot, antes.ciot)
		self.assertEqual(ciot.declaracao(doc)["Veiculos"], [{"Placa": doc.ciot_placa, "NumeroEixos": "2"}])

	def test_troca_de_caminhao_depois_do_prazo_de_cancelar_encerra_o_antigo(self):
		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor)
		self.como(gestor, emissao.salvar, nota=antes.name, veiculo=self.outro_caminhao(gestor))
		adaptadores.escolher_resposta("ciot", "Rejeição 221")  # regra B35: o prazo de cancelar passou
		frappe.db.commit()  # nosemgrep

		with patch.object(ciot.Simulado, "encerrar", autospec=True, side_effect=ciot.Simulado.encerrar) as encerrar:
			doc = self.processar(antes.name, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertNotEqual(doc.ciot, antes.ciot)
		self.assertEqual(
			encerrar.call_args.args[1]["CodigoIdentificacaoOperacao"], f"{antes.ciot}{antes.ciot_verificador}"
		)

	def test_com_a_antt_fora_a_troca_de_caminhao_para_a_nota_e_nao_gera_outro_ciot(self):
		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor)
		self.como(gestor, emissao.salvar, nota=antes.name, veiculo=self.outro_caminhao(gestor))
		adaptadores.escolher_resposta("ciot", "Sem resposta")  # no pedido de cancelar
		frappe.db.commit()  # nosemgrep

		doc = self.processar(antes.name, gestor)
		self.assertEqual(doc.situacao, "Pronta para emitir")  # o toque seguinte tenta de novo
		self.assertIn(f"o CIOT {antes.ciot}, do caminhão {formatos.placa(antes.ciot_placa)}, continua aberto", doc.motivo_situacao)
		self.assertEqual((doc.ciot, doc.ciot_situacao, doc.ciot_pendente), (antes.ciot, "Declarado", "Cancelar"))
		self.assertFalse([d for d in doc.documentos if d.situacao == "Autorizado"])

	def test_troca_de_caminhao_com_o_ciot_antigo_em_contingencia_transmite_cancela_e_gera_outro(self):
		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor)
		adaptadores.escolher_resposta("ciot", "Sem resposta")  # a declaração fica em contingência
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
		frappe.db.commit()  # nosemgrep
		antes = self.processar(nota, gestor)
		self.assertEqual((antes.situacao, antes.ciot_situacao), ("Rejeitada", "Contingência"), antes.motivo_situacao)
		self.como(gestor, emissao.salvar, nota=nota, veiculo=self.outro_caminhao(gestor))
		frappe.db.commit()  # nosemgrep

		with self.ANTT_fora():  # o antigo não chegou à ANTT nem cancela: nada de outro CIOT
			doc = self.processar(nota, gestor)
		self.assertIn(f"o CIOT {antes.ciot}, do caminhão {formatos.placa(antes.ciot_placa)}, continua aberto", doc.motivo_situacao)
		self.assertEqual((doc.ciot, doc.ciot_situacao, doc.ciot_pendente), (antes.ciot, "Contingência", "Cancelar"))
		self.assertFalse([d for d in doc.documentos if d.situacao == "Autorizado"])

		with (
			patch.object(ciot.Simulado, "declarar", autospec=True, side_effect=ciot.Simulado.declarar) as declarar,
			patch.object(ciot.Simulado, "cancelar", autospec=True, side_effect=ciot.Simulado.cancelar) as cancelar,
		):
			doc = self.processar(nota, gestor)  # a ANTT voltou
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		antigo, novo = (chamada.args[1] for chamada in declarar.call_args_list)
		self.assertEqual((antigo["IdOperacaoTransporte"], antigo["IndContingencia"]), (antes.ciot, True))
		self.assertTrue(cancelar.call_args.args[1]["CodigoIdentificacaoOperacao"].startswith(antes.ciot))
		self.assertEqual((novo["IdOperacaoTransporte"], novo["IndContingencia"]), (doc.ciot, False))
		self.assertNotEqual(doc.ciot, antes.ciot)
		self.assertEqual((doc.ciot_situacao, doc.ciot_placa), ("Declarado", frappe.db.get_value("Veiculo", self.outro_caminhao(gestor), "placa")))
		self.assertIn(f"<CIOT>{doc.ciot}</CIOT>", self.xml_do_mdfe(doc))

	def test_trocar_o_motorista_nao_muda_o_ciot(self):
		gestor = self.gestor(caminhoes=4)
		antes = self.rejeitada_com_ciot(gestor)
		outro = self.como(
			gestor, empresa.salvar_motorista, nome="MARIA MOTORISTA", cpf="52998224725", celular="(61) 97777-6666",
			email=f"motorista-{frappe.generate_hash(length=8)}@exemplo.com",
		)["motoristas"]  # fmt: skip
		self.como(gestor, emissao.salvar, nota=antes.name, motorista=next(m["name"] for m in outro if m["name"] != gestor.motorista))
		frappe.db.commit()  # nosemgrep

		doc = self.processar(antes.name, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertEqual((doc.ciot, doc.ciot_protocolo), (antes.ciot, antes.ciot_protocolo))

	# --- junto com o MDF-e e a Nota ---

	def test_encerrar_o_mdfe_encerra_o_ciot(self):
		gestor = self.gestor(caminhoes=4)
		doc = self.processar(self.nota(gestor), gestor)
		self.assertEqual(doc.ciot_situacao, "Declarado")

		doc = self.evento(gestor, doc.name, "Encerrar")
		self.assertEqual(doc.situacao, "Encerrada", doc.motivo_situacao)
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente), ("Encerrado", None))

	def test_o_trabalho_que_morre_depois_do_evento_registrado_termina_sozinho(self):
		"""O MDF-e já encerrou na SEFAZ e no app: a Nota não volta para Autorizada, sem botão e com o CIOT aberto."""
		gestor = self.gestor(caminhoes=4)
		for acao, dados, fim, do_ciot in (
			("Encerrar", {}, "Encerrada", "Encerrado"),
			("Cancelar", {"justificativa": "Cliente desistiu do frete & da carga"}, "Cancelada", "Cancelado"),
		):
			doc = self.processar(self.nota(gestor), gestor)
			with patch.object(eventos, "_depois", side_effect=SystemExit), self.assertRaises(SystemExit):
				self.evento(gestor, doc.name, acao, **dados)
			frappe.db.rollback()
			frappe.db.set_value("Nota", doc.name, "reenviar_em", add_to_date(now_datetime(), minutes=-1))
			frappe.db.commit()  # nosemgrep
			emissao.reenviar_pendentes()
			doc = frappe.get_doc("Nota", doc.name)
			self.assertEqual((doc.situacao, doc.ciot_situacao), (fim, do_ciot), doc.motivo_situacao)
			if acao == "Cancelar":
				self.assertEqual(doc.ciot_justificativa, dados["justificativa"])

	def test_descarregar_em_um_estado_mantem_o_outro_mdfe_e_o_ciot_abertos(self):
		from rota.emissor.test_varias_coletas import goiania_para_uberlandia_e_campinas

		gestor = self.gestor(caminhoes=4)
		doc = self.processar(self.nota(gestor, **goiania_para_uberlandia_e_campinas()), gestor)
		self.assertEqual((doc.situacao, doc.ciot_situacao), ("Autorizada", "Declarado"), doc.motivo_situacao)
		mg, sp = (d.chave for d in doc.documentos if d.tipo == "MDF-e")

		doc = self.evento(gestor, doc.name, "Encerrar", chave=mg)  # descarregou em Uberlândia
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertEqual(
			{d.grupo: d.situacao for d in doc.documentos if d.tipo == "MDF-e"}, {"MG": "Encerrado", "SP": "Autorizado"}
		)
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente or None), ("Declarado", None))  # segue para SP

		doc = self.evento(gestor, doc.name, "Encerrar", chave=sp)
		self.assertEqual(doc.situacao, "Encerrada", doc.motivo_situacao)
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente), ("Encerrado", None))

	def test_coletei_na_segunda_cidade_encerra_o_mdfe_e_o_ciot_segue_o_mesmo_e_aberto(self):
		# Emissão em etapas (#57, decisão de 25/12/2026): o CIOT é da viagem toda, não da etapa.
		from rota.emissor.test_varias_coletas import goiania_e_depois_anapolis_para_campinas

		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor, **goiania_e_depois_anapolis_para_campinas(), toma="3")  # um contratante: lotação
		doc = self.processar(nota, gestor)  # Goiânia
		self.assertEqual((doc.situacao, doc.ciot_situacao), ("Autorizada", "Declarado"), doc.motivo_situacao)
		declarado = (doc.ciot, doc.ciot_protocolo, doc.ciot_declarado_em)

		with (
			patch.object(ciot.Simulado, "gerar", autospec=True, side_effect=ciot.Simulado.gerar) as gerar,
			patch.object(ciot.Simulado, "declarar", autospec=True, side_effect=ciot.Simulado.declarar) as declarar,
			patch.object(ciot.Simulado, "encerrar", autospec=True, side_effect=ciot.Simulado.encerrar) as encerrar,
		):
			doc = self.processar(doc.name, gestor)  # Coletei em Anápolis
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertEqual(
			[(d.tipo, d.situacao) for d in doc.documentos if d.tipo == "MDF-e"], [("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")]
		)  # fmt: skip
		self.assertEqual((gerar.call_count, declarar.call_count, encerrar.call_count), (0, 0, 0))
		self.assertEqual((doc.ciot, doc.ciot_protocolo, doc.ciot_declarado_em), declarado)
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente or None), ("Declarado", None))
		mdfes = [etree.fromstring(d.xml.encode()) for d in doc.documentos if d.tipo == "MDF-e"]
		for raiz in mdfes:
			dfe.validar(raiz, dfe.MDFE)  # XSD oficial
		self.assertEqual([r.findtext(".//{*}infCIOT/{*}CIOT") for r in mdfes], [doc.ciot] * 2)

		doc = self.evento(gestor, doc.name, "Encerrar")  # Descarreguei em Campinas
		self.assertEqual(doc.situacao, "Encerrada", doc.motivo_situacao)
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente), ("Encerrado", None))

	def test_cancelar_a_nota_cancela_o_ciot(self):
		gestor = self.gestor(caminhoes=4)
		doc = self.processar(self.nota(gestor), gestor)

		doc = self.evento(
			gestor, doc.name, "Cancelar", justificativa="Frete desfeito pelo contratante antes da viagem"
		)
		self.assertEqual(doc.situacao, "Cancelada", doc.motivo_situacao)
		self.assertEqual(doc.ciot_situacao, "Cancelado")
		self.assertEqual(doc.ciot_justificativa, "Frete desfeito pelo contratante antes da viagem")

	def test_cancelar_a_nfse_cancela_o_ciot_junto(self):
		gestor = self.gestor(caminhoes=4)
		doc = self.processar(self.nota(gestor, **na_cidade(ciot="", ciot_documento="")), gestor)
		self.assertEqual([d.tipo for d in doc.documentos], ["NFS-e"], doc.motivo_situacao)
		self.assertFalse(doc.ciot_gerado)  # na cidade o app não gera; com um CIOT gerado na Nota, os dois se cancelam
		self.assertIsNone(self.como(gestor, ciot.obter, doc))
		self.assertEqual(doc.ciot_situacao, "Declarado", doc.ciot_motivo)
		frappe.db.commit()  # nosemgrep

		motivo = "Frete desfeito pelo contratante antes da viagem"
		doc = self.evento(gestor, doc.name, "Cancelar", codigo="2", justificativa=motivo)
		self.assertEqual((doc.situacao, doc.ciot_situacao), ("Cancelada", "Cancelado"), doc.motivo_situacao)
		self.assertEqual(doc.ciot_justificativa, motivo)

	def test_o_aviso_da_antt_ao_transportador_sai_na_tela_e_no_damdfe(self):
		"""AvisoTransportador: "sua apresentação ao transportador e impressão no documento correspondente é
		obrigatória" (DCS PEF v1.2). Vai na tela da Nota e nas observações do MDF-e, que o DAMDFE imprime."""
		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor)
		adaptadores.escolher_resposta("ciot", "Aceitar com aviso")
		frappe.db.commit()  # nosemgrep

		doc = self.processar(nota, gestor)
		self.assertEqual((doc.situacao, doc.ciot_situacao), ("Autorizada", "Declarado"), doc.motivo_situacao)
		self.assertEqual(self.como(gestor, emissao.ler, nota)["antt_aviso"], ciot.AVISO_DE_TESTE)
		self.assertEqual(self.observacoes_do_mdfe(doc), ciot.AVISO_DE_TESTE)

	def test_antt_fora_usa_a_contingencia_e_transmite_depois(self):
		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor)
		adaptadores.escolher_resposta("ciot", "Sem resposta")
		frappe.db.commit()  # nosemgrep

		doc = self.processar(nota, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)  # a Nota não espera a ANTT
		self.assertEqual((doc.ciot_gerado, doc.ciot_situacao), (1, "Contingência"))
		self.assertIn(f"<CIOT>{doc.ciot}</CIOT>", self.xml_do_mdfe(doc))
		# o aviso de contingência na tela e no DAMDFE (observações do MDF-e, infCpl)
		self.assertEqual(self.como(gestor, emissao.ler, nota)["antt_aviso"], ciot.CONTINGENCIA)
		self.assertEqual(self.observacoes_do_mdfe(doc), ciot.CONTINGENCIA)
		mensagem = ciot.declaracao(doc, contingencia=True)
		self.assertTrue(mensagem["IndContingencia"])
		self.assertEqual(mensagem["DataDeclaracao"], doc.ciot_declarado_em.strftime("%Y-%m-%dT%H:%M:%S"))

		# Encerrado antes de a ANTT voltar: o encerramento espera a transmissão.
		with self.ANTT_fora():
			doc = self.evento(gestor, nota, "Encerrar")
		self.assertEqual(doc.situacao, "Encerrada")
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente), ("Contingência", "Encerrar"))

		ciot.transmitir()  # o job de hora em hora, com a ANTT de volta
		doc.reload()
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente), ("Encerrado", None))
		self.assertRegex(doc.ciot_verificador, r"^\d{4}$")

	def test_antt_recusa_cancelar_a_tela_mostra_o_ciot_aberto_e_oferece_encerrar(self):
		gestor = self.gestor(caminhoes=4)
		doc = self.processar(self.nota(gestor), gestor)
		self.assertIsNone(self.como(gestor, emissao.ler, doc.name)["ciot_aberto"])
		adaptadores.escolher_resposta("ciot", "Rejeição 221")
		frappe.db.commit()  # nosemgrep

		doc = self.evento(gestor, doc.name, "Cancelar", justificativa="Frete desfeito pelo contratante na estrada")
		self.assertEqual(doc.situacao, "Cancelada", doc.motivo_situacao)
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente), ("Declarado", None))  # o job não insiste
		aviso = self.como(gestor, emissao.ler, doc.name)["ciot_aberto"]
		self.assertIn(f"O CIOT {doc.ciot} continua aberto na ANTT", aviso)
		self.assertIn("221", aviso)
		for dias, continua in ((-5, True), (-6, False)):  # passado o prazo, o app não afirma que continua aberto
			doc.db_set("viagem_fim", add_days(today(), dias))
			aviso = self.como(gestor, emissao.ler, doc.name)["ciot_aberto"]
			self.assertEqual("continua aberto" in aviso, continua, aviso)
			self.assertEqual("já pode ter encerrado" in aviso, not continua, aviso)

		with self.assertRaises(frappe.PermissionError):  # sem a assinatura do aparelho registrado, só lê
			self.como(gestor, ciot.encerrar, doc.name)
		with self.assertRaises(frappe.PermissionError):
			self.como(gestor, self.encerrar_ciot, gestor, doc.name, Navegador())
		self.assertEqual(self.pela_fila(gestor, self.encerrar_ciot, gestor, doc.name), {"ciot_aberto": None})  # mTLS no worker
		doc.reload()
		self.assertEqual((doc.ciot_situacao, doc.ciot_pendente), ("Encerrado", None))
		self.assertIsNone(self.como(gestor, emissao.ler, doc.name)["ciot_aberto"])
		with self.assertRaisesRegex(frappe.ValidationError, "não tem CIOT aberto"):
			self.como(gestor, self.encerrar_ciot, gestor, doc.name)

	# --- a combinação veicular e as datas previstas (Portaria SUROC 6/2026, arts. 11, 14 e 18) ---

	def com_reboques(self, gestor):
		for placa, eixos in (("RBQ1A11", 3), ("RBQ2B22", 2)):
			minha = self.como(
				gestor, empresa.salvar_veiculo,
				tipo="Reboque", placa=placa, tara=7000, cap_kg=30000, eixos=eixos, tp_car="02", uf="GO", proprietario_sou_eu=1,
			)  # fmt: skip
		return [{"reboque": v["name"]} for v in minha["veiculos"] if v["tipo"] == "Reboque"]

	def test_a_declaracao_leva_a_combinacao_inteira_e_as_datas_previstas(self):
		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor, reboques=self.com_reboques(gestor))
		lida = self.como(gestor, emissao.ler, nota)
		self.assertTrue(lida["ciot_gera"])
		hoje = getdate(today())
		# O padrão: começa hoje e termina pela distância (880 km, 2 dias).
		self.assertEqual((getdate(lida["viagem_inicio"]), getdate(lida["viagem_fim"])), (hoje, add_days(hoje, 2)))
		self.como(gestor, emissao.salvar, nota=nota, viagem_fim=add_days(hoje, 8))  # a viagem de 8 dias
		frappe.db.commit()  # nosemgrep

		doc = self.processar(nota, gestor)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		mensagem = ciot.declaracao(doc)
		ciot.validar(ciot.DECLARAR, mensagem)
		self.assertEqual((mensagem["DataInicioViagem"], mensagem["DataFimViagem"]), (str(hoje), str(add_days(hoje, 8))))
		tracao = frappe.db.get_value("Veiculo", gestor.veiculo, "placa")
		self.assertEqual(
			mensagem["Veiculos"],
			[{"Placa": tracao, "NumeroEixos": "3"}, {"Placa": "RBQ1A11", "NumeroEixos": "3"}, {"Placa": "RBQ2B22", "NumeroEixos": "2"}],
		)
		self.assertTrue(mensagem["InfIndicadoresOperacionais"]["ComposicaoVeicular"])
		self.assertEqual(self.xml_do_mdfe(doc).count("<veicReboque>"), 2)
		with self.assertRaisesRegex(frappe.ValidationError, "não muda mais"):
			self.como(gestor, emissao.salvar, nota=nota, viagem_fim=add_days(hoje, 20))

	def test_datas_fora_das_regras_da_antt_o_app_pede_antes_de_enviar(self):
		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor)
		hoje = getdate(today())
		for inicio, fim, texto in (
			(add_days(hoje, -1), hoje, "o início previsto da viagem entre hoje e daqui a 30 dias"),  # B6
			(add_days(hoje, 31), add_days(hoje, 32), "o início previsto da viagem entre hoje e daqui a 30 dias"),  # B22
			(add_days(hoje, 2), hoje, "o término previsto da viagem depois do início"),  # B13
			(hoje, add_days(hoje, 91), "o término previsto da viagem depois do início"),  # B21, art. 14
		):
			with self.subTest(texto=texto, inicio=inicio):
				lida = self.como(gestor, emissao.salvar, nota=nota, viagem_inicio=inicio, viagem_fim=fim)
				self.assertTrue(any(p.startswith(texto) for p in lida["pendencias"]), lida["pendencias"])
		frappe.db.rollback()
		sem_eixos = frappe.get_doc("Veiculo", gestor.veiculo)
		sem_eixos.db_set("eixos", 0)
		lida = self.como(gestor, emissao.ler, nota)
		self.assertIn(f"o número de eixos do veículo {formatos.placa(sem_eixos.placa)}, na frota (para o CIOT)", lida["pendencias"])

	def ANTT_fora(self):
		"""A ANTT sem resposta em todas as chamadas, não só na próxima (a consulta também cai)."""

		def fora(*args, **kwargs):
			raise ciot.SemResposta("ANTT")

		return patch.multiple(ciot.Simulado, consultar=fora, declarar=fora, encerrar=fora)

	# --- o leiaute do DCS ---

	def test_as_mensagens_seguem_o_leiaute_da_antt(self):
		gestor = self.gestor(caminhoes=4)
		doc = frappe.get_doc("Nota", self.nota(gestor))
		doc.db_set({"ciot": "123456789012", "ciot_declarado_em": now_datetime()})
		mensagem = ciot.declaracao(doc)
		ciot.validar(ciot.DECLARAR, mensagem)  # não levanta
		self.assertEqual(
			mensagem["CpfCnpjContratado"], frappe.db.get_value("Empresa", gestor.empresa, "cnpj")
		)
		self.assertEqual(mensagem["RNTRCContratado"], "087654321")
		self.assertEqual(mensagem["OrigemDestino"][0]["DistanciaPercorrida"], 880)
		self.assertEqual(
			mensagem["DadosCarga"], {"CodigoNaturezaCarga": 1201, "PesoCarga": 32000.0, "CodigoTipoCarga": 1}
		)
		self.assertEqual([(p["TipoPagamento"], p["IndPagamento"]) for p in mensagem["InfPagamento"]], [(6, 0)])  # à vista
		self.assertNotIn("JustificativaContingencia", mensagem)

		for servico, ruim, erro in (
			(ciot.DECLARAR, {**mensagem, "IdOperacaoTransporte": "12345"}, "IdOperacaoTransporte fora do formato"),
			(ciot.DECLARAR, {**mensagem, "DataDeclaracao": "23/12/2026 10:00"}, "DataDeclaracao fora do formato"),
			(ciot.DECLARAR, {k: v for k, v in mensagem.items() if k != "Veiculos"}, "Veiculos é obrigatório"),
			(ciot.DECLARAR, {**mensagem, "Inventado": 1}, "Inventado não existe no leiaute"),
			(ciot.ENCERRAR, {"CodigoIdentificacaoOperacao": "1234567890121234", "DadosCarga": {"PesoCarga": "32 t"}},
			 "DadosCarga.PesoCarga fora do formato"),
			(ciot.CANCELAR, {"CodigoIdentificacaoOperacao": "1234567890121234"}, "MotivoCancelamento é obrigatório"),
		):  # fmt: skip
			with self.subTest(erro=erro), self.assertRaisesRegex(frappe.ValidationError, erro):
				ciot.validar(servico, ruim)

	def test_a_prazo_o_ciot_leva_a_mesma_forma_e_as_mesmas_parcelas_do_mdfe(self):
		# Lei 13.703/2018, art. 7º, § 12 (Lei 15.485/2026): "devendo constar no CIOT a forma e o prazo pactuados".
		gestor = self.gestor(caminhoes=4)
		cinco, dez = add_days(today(), 5), add_days(today(), 10)
		prazo = {
			"valor_frete": 6000, "pagamento_a_prazo": 1, "pagamento_adiantamento": 1800,
			"parcelas": [{"vencimento": cinco, "valor": 2000}, {"vencimento": dez, "valor": 2200}],
		}  # fmt: skip
		doc = frappe.get_doc("Nota", self.nota(gestor, **prazo))
		doc.db_set({"ciot": "123456789012", "ciot_declarado_em": now_datetime()})
		mensagem = ciot.declaracao(doc)
		ciot.validar(ciot.DECLARAR, mensagem)  # não levanta
		self.assertEqual(
			[(p["TipoPagamento"], p["IndPagamento"], p["NumeroParcela"], p["DataVencimento"], p["ValorParcela"])
			 for p in mensagem["InfPagamento"]],
			[(6, 1, 1, str(getdate(cinco)), 2000.0), (6, 1, 2, str(getdate(dez)), 2200.0)],
		)  # fmt: skip

		# B105 (252) e B106 (215): parcelas só a prazo, e a prazo sempre com elas.
		simulado = ciot.Simulado("ciot")
		sem_parcela = {**mensagem, "InfPagamento": [{**mensagem["InfPagamento"][0], "NumeroParcela": None}]}
		self.assertEqual(simulado.declarar(sem_parcela, None).codigo, "252")
		a_vista = {**mensagem, "InfPagamento": [{**p, "IndPagamento": 0} for p in mensagem["InfPagamento"]]}
		self.assertEqual(simulado.declarar(a_vista, None).codigo, "215")

		doc = self.processar(self.nota(gestor, **prazo), gestor)  # o Simulado da ANTT aceita, e a Nota sai
		self.assertEqual((doc.situacao, doc.ciot_situacao), ("Autorizada", "Declarado"), doc.motivo_situacao)

	def test_com_varias_entregas_a_declaracao_leva_um_par_de_origem_e_destino_por_entrega(self):
		# Um contratante com vários pontos segue lotação (SUROC 6/2026, art. 7º, § 1º; #57).
		from rota.emissor.test_varias_coletas import COMPRADOR_SP, goiania_para_uberlandia_e_campinas

		gestor = self.gestor(caminhoes=4)
		doc = frappe.get_doc("Nota", self.nota(gestor, **goiania_para_uberlandia_e_campinas()))
		doc.db_set({"ciot": "123456789012", "ciot_declarado_em": now_datetime()})
		mensagem = ciot.declaracao(doc)
		ciot.validar(ciot.DECLARAR, mensagem)  # não levanta
		self.assertEqual(
			[(p["Destino"]["CodigoMunicipioDestino"], p["DistanciaPercorrida"]) for p in mensagem["OrigemDestino"]],
			[(3170206, 350), (3509502, 900)],
		)
		self.assertEqual(mensagem["CpfCnpjDestinatario"], COMPRADOR_SP)  # o campo 7 é um só: o da última
		self.assertEqual(mensagem["TipoOperacao"], 1)
		self.assertNotIn("ContratantesCargFrac", mensagem["DadosCarga"])  # proibido na lotação (B64)

	def test_com_um_contratante_em_cada_cte_a_declaracao_e_fracionada(self):
		# Mais de um contratante na mesma operação (SUROC 6/2026, art. 7º, § 2º; #117).
		from rota.emissor.test_varias_coletas import VENDEDOR_A, VENDEDOR_B, duas_danfe_para_mg

		gestor = self.gestor(caminhoes=4)
		nota = self.nota(gestor, **duas_danfe_para_mg(), toma="0", pagamento_documento=VENDEDOR_A)
		self.assertNotIn("fracionada", " ".join(frappe.get_doc("Nota", nota).pendencias()))
		doc = frappe.get_doc("Nota", nota)
		doc.db_set({"ciot": "123456789012", "ciot_declarado_em": now_datetime()})
		mensagem = ciot.declaracao(doc)
		ciot.validar(ciot.DECLARAR, mensagem)  # não levanta
		self.assertEqual((mensagem["TipoOperacao"], mensagem["CpfCnpjContratante"]), (2, VENDEDOR_A))
		self.assertEqual(mensagem["DadosCarga"]["ContratantesCargFrac"], [VENDEDOR_B])
		mensagem["DadosCarga"]["ContratantesCargFrac"] = ["123"]
		with self.assertRaisesRegex(frappe.ValidationError, "ContratantesCargFrac fora do formato"):
			ciot.validar(ciot.DECLARAR, mensagem)

	def test_contingencia_vencida_fica_para_a_antt(self):
		"""Regra B96: a declaração em contingência vale até 168 horas; depois o app não tenta de novo."""
		gestor = self.gestor(caminhoes=4)
		adaptadores.escolher_resposta("ciot", "Sem resposta")
		frappe.db.commit()  # nosemgrep
		doc = self.processar(self.nota(gestor), gestor)
		doc.db_set("ciot_declarado_em", now_datetime() - timedelta(hours=169))
		frappe.db.commit()  # nosemgrep
		with patch.object(
			ciot.Simulado, "declarar", side_effect=AssertionError("não declara depois de 168 horas")
		):
			ciot.transmitir()
		doc.reload()
		self.assertEqual(doc.ciot_situacao, "Fora do prazo")
		self.assertIn("168 horas", doc.ciot_motivo)

	def xml_do_mdfe(self, doc):
		return self.documento(doc, "MDF-e").xml

	def observacoes_do_mdfe(self, doc):
		return etree.fromstring(self.xml_do_mdfe(doc).encode()).findtext(".//{*}infAdic/{*}infCpl")


class TestGeradorCiot(ComEmpresa):
	"""O serviço interno com a DLL da ANTT, aqui na máquina. Só a saúde: gerar chama a ANTT de verdade."""

	def setUp(self):
		if not DLL.exists() or not shutil.which("dotnet"):
			self.skipTest("sem a DLL da ANTT ou sem o .NET nesta máquina (o CI nunca tem a DLL)")
		super().setUp()
		with socket.socket() as livre:
			livre.bind(("127.0.0.1", 0))
			self.url = f"http://127.0.0.1:{livre.getsockname()[1]}"
		subprocess.run(
			["dotnet", "build", "-c", "Release", "--nologo", "-v", "q"],
			cwd=SERVICO,
			check=True,
			capture_output=True,
		)
		self.servico = subprocess.Popen(
			["dotnet", "run", "-c", "Release", "--no-build"], cwd=SERVICO,
			env={**os.environ, "CIOT_DLL": str(DLL), "ASPNETCORE_URLS": self.url},
			stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
		)  # fmt: skip
		self.addCleanup(self.servico.wait, 10)
		self.addCleanup(self.servico.terminate)
		for _ in range(60):
			try:
				socket.create_connection(("127.0.0.1", int(self.url.rsplit(":", 1)[1])), 0.5).close()
				break
			except OSError:
				time.sleep(0.5)

	def test_o_servico_interno_carrega_a_dll_da_antt(self):
		real = ciot.ANTT("ciot", gerador_url=self.url)
		self.assertEqual(
			real.testar(),
			"O serviço interno do CIOT carregou GeradorCIOTShared.dll (System.String GerarCIOT(System.String)).",
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Informe o CPF ou CNPJ de quem gera o CIOT"):
			real.gerar("123")
