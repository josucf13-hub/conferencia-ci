"""A foto do CRLV-e preenche o caminhão (rota.emissor.crlv). As posições são as do modelo da Resolução Contran 999/2023, com dados
fictícios; nenhum CRLV-e de verdade foi lido."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from rota.emissor import crlv, ocr
from rota.emissor.test_emissao import Emissao
from rota.nucleo import adaptadores, cadastro

ROTULOS = [
	("DETRAN- GO", 20, 10), ("PLACA", 20, 60), ("EXERCÍCIO", 150, 60), ("CÓDIGO RENAVAM", 20, 40), ("MARCA / MODELO / VERSÃO", 20, 110),
	("ESPÉCIE / TIPO", 20, 140), ("PLACA ANTERIOR / UF", 20, 165), ("CHASSI", 200, 165), ("CATEGORIA", 320, 10), ("CAPACIDADE", 450, 10),
	("PESO BRUTO TOTAL", 450, 60), ("CMT", 400, 110), ("EIXOS", 470, 110), ("LOTAÇÃO", 530, 110), ("CARROCERIA", 320, 140),
	("NOME", 320, 165), ("LOCAL", 320, 220), ("DATA", 500, 220), ("BORDA", 570, 300),
]  # fmt: skip


def folha(**valores):
	onde = {
		"placa": (22, 74), "especie": (22, 153), "anterior": (22, 178), "eixos": (474, 123), "carroceria": (322, 153), "nome": (322, 178),
		"local": (322, 233), "lotacao": (532, 123), "cmt": (402, 123),
	}  # fmt: skip
	textos = [*ROTULOS, *((v, *onde[c]) for c, v in valores.items())]
	return [{"linhas": [
		{"texto": t, "confianca": 1, "caixa": [[x, y], [x + 5 * len(t), y], [x + 5 * len(t), y + 9], [x, y + 9]]} for t, x, y in textos
	]}]  # fmt: skip


class TestLeituraDoCRLV(UnitTestCase):
	def test_le_o_caminhao_sem_trazer_dado_da_pessoa(self):
		lido = crlv.ler_paginas(folha(
			placa="ABC1D23", anterior="XYZ9876/GO", especie="CARGA / CAMINHÃO", eixos="03", carroceria="CARROCERIA FECHADA", nome="JOSE FICTICIO",
			local="GOIANIA GO", lotacao="14.0T", cmt="23.0T",
		))  # fmt: skip
		self.assertEqual(lido, {"placa": "ABC1D23", "uf": "GO", "tipo": "Tração", "tp_rod": "01", "eixos": 3, "tp_car": "02"})

	def test_cada_especie_vira_o_tipo_do_mdfe(self):
		casos = (
			("CARGA / CAMINHÃO", "02", "ABERTA", ("Tração", "02", "01")), ("CARGA / CAMINHÃO", "", "ABERTA", ("Tração", None, "01")),
			("TRAÇÃO / CAMINHÃO TRATOR", "03", "NAO APLICAVEL", ("Tração", "03", "00")),
			("CARGA / SEMI-REBOQUE", "03", "GRANELEIRA", ("Reboque", None, "03")), ("CARGA / CAMINHONETE", "02", "ABERTA", ("Tração", "05", "01")),
			("CARGA / CAMINHÃO", "03", "TANQUE", ("Tração", "01", None)),
		)  # fmt: skip
		for especie, eixos, carroceria, esperado in casos:
			with self.subTest(especie + eixos):
				lido = crlv.ler_paginas(folha(placa="ABC1234", especie=especie, eixos=eixos or " ", carroceria=carroceria))
				self.assertEqual((lido["tipo"], lido["tp_rod"], lido["tp_car"]), esperado)

	def test_foto_ruim_deixa_vazio_em_vez_de_chutar(self):
		lido = crlv.ler_paginas(folha(anterior="XYZ9876/GO", especie="CARGA / CAMINHÃO"))
		self.assertIsNone(lido["placa"])  # a placa anterior nunca entra no lugar
		self.assertEqual((lido["eixos"], lido["tp_rod"]), (None, None))
		self.assertIsNone(crlv.ler_paginas([])["placa"])


class TestFotoDoCRLV(Emissao):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.delete, "Foto da DANFE", {"owner": self.eu.usuario})

	def fotografar(self, resposta="Campos fixos"):
		adaptadores.escolher_resposta("ocr", resposta)
		foto = self.como(self.eu, ocr.pedir_envio, "image/jpeg")["foto"]
		self.objeto = frappe.db.get_value("Foto da DANFE", foto, "objeto")
		ocr.OcrSimulado("ocr").guardar(self.objeto, b"foto", "image/jpeg")
		return self.como(self.eu, crlv.ler, foto)

	def test_a_foto_preenche_o_veiculo_e_e_apagada_na_hora(self):
		lido = self.fotografar()
		self.assertIn("dados de exemplo", lido["aviso"])
		self.assertFalse(ocr.OcrSimulado.guardada(self.objeto))
		for v in self.como(self.eu, cadastro.meu_cadastro)["veiculos"]:
			self.como(self.eu, cadastro.remover_veiculo, v["name"])
		novo = self.como(self.eu, cadastro.salvar_veiculo, **lido["veiculo"], tara=9000, proprietario_sou_eu=1)["veiculos"][0]
		self.assertEqual((novo["placa"], novo["tipo"]), (lido["veiculo"]["placa"], "Tração"))

	def test_nao_leu_ou_fora_do_ar_a_pessoa_preenche_a_mao(self):
		self.assertIn("Não achamos a placa", self.fotografar("Não leu")["erro"])
		self.assertIn("à mão", self.fotografar("Fora do ar")["erro"])
		with patch.object(ocr.OcrSimulado, "apagar", side_effect=ConnectionError):  # não apagou agora: a limpeza apaga depois
			self.assertTrue(self.fotografar()["veiculo"]["placa"])
