"""OCR da DANFE (#69): a foto sobe por URL pré-assinada, a fila lê e o app sugere os campos para a pessoa conferir.

- Leitura: as linhas que o Document Understanding da Oracle devolveu de 16 fotos fictícias difíceis (danfe_gravada),
  interpretadas por `danfe.ler_ocr`. A meta dos 90% com os 100 documentos reais da issue #39 fica em "O que falta para
  produção".
- Fluxo do app: ações públicas como o TAC logado, MariaDB de verdade e o OCR simulado (fila síncrona com
  campos fixos), que é o mesmo falso do ambiente Simulado.
"""

import json
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import add_to_date, get_test_client, now_datetime

from rota.emissor import danfe, emissao, ocr
from rota.emissor.test_danfe import REMETENTE, chave_nfe, escaneado, pdf_danfe
from rota.emissor.test_emissao import Emissao, nota_completa
from rota.nucleo import adaptadores
from rota.nucleo.documentos import cnpj_valido


class TestLeituraPorQuadros(IntegrationTestCase):
	"""As linhas que o OCR devolveu de fotos ruins (posições reais, em pontos), sem rodar o OCR: valor errado nunca vai para a
	Nota; o que não deu para ler fica vazio, e o app pergunta."""

	def ler(self, *linhas):
		borda = [("CANHOTO", 0, 575, 0, 8)]  # a largura da folha, para a escala dar 1
		paginas = [{"linhas": [
			{"texto": t, "confianca": (*confianca, 1)[0], "caixa": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}
			for t, x0, x1, y0, y1, *confianca in (*borda, *linhas)
		]}]  # fmt: skip
		return danfe.ler_ocr(paginas)

	DESTINATARIO = (
		("DESTINATÁRIO / REMETENTE", 3, 98, 259, 268), ("NOME / RAZÃO SOCIAL", 3, 63, 266, 276), ("CNPJ / CPF", 388, 418, 268, 278),
	)  # fmt: skip

	def test_o_cnpj_grudado_no_fim_do_nome_sai(self):
		for lido, nome in (
			("MERCADO BOM PRECO LTDA 44.555.666/0001-81", "MERCADO BOM PRECO LTDA"),
			("MERCADO BOM PRECO LTDA 44555666000181", "MERCADO BOM PRECO LTDA"),
			("MERCADO BOM PRECO LTDA 12.ABC.345/01DE-35", "MERCADO BOM PRECO LTDA"),
			("JOSE FICTICIO 111.444.777-35", "JOSE FICTICIO"),
			("ARMAZEM 2001 LTDA", "ARMAZEM 2001 LTDA"),
			("44.555.666/0001-81", None),
		):
			with self.subTest(lido=lido):
				dest = self.ler(*self.DESTINATARIO, (lido, 3, 180, 276, 286))["destinatario"]
				self.assertEqual(dest["nome"], nome)

	def test_so_entra_inscricao_com_formato_de_inscricao(self):
		cabecalho = (("INSCRIÇÃO ESTADUAL", 4, 60, 227, 234), ("CNPJ / CPF", 386, 411, 227, 234))
		for lido, ie in (
			("111.222.333.444", "111222333444"), ("P-01100424.3/002", "P011004243002"), ("ISENTO", "ISENTO"),
			("INSCRIÇÃO ESTADUAL DO SUBST. TRIB", None), ("INSC. EST. DO SUBST. TRIBUTARIO", None), ("1234", None), ("SP 2026", None),
		):  # fmt: skip
			with self.subTest(lido=lido):
				self.assertEqual(self.ler(*cabecalho, (lido, 4, 51, 235, 243), *self.DESTINATARIO)["remetente"]["ie"], ie)

	def test_a_inscricao_e_o_endereco_nao_vem_do_quadro_de_outro(self):
		lido = self.ler(
			*self.DESTINATARIO, ("INSCRIÇÃO ESTADUAL", 347, 404, 303, 312), ("0623079040081", 347, 395, 313, 321),
			("TRANSPORTADOR / VOLUMES TRANSPORTADOS", 3, 150, 400, 409), ("ENDEREÇO", 3, 35, 420, 429), ("RUA DO FRETE 10", 3, 77, 430, 439),
		)  # fmt: skip
		self.assertEqual((lido["remetente"]["ie"], lido["destinatario"]["ie"]), (None, "0623079040081"))
		self.assertFalse(lido["destinatario"].get("logradouro"))

	def test_rotulos_em_duas_linhas_nao_viram_valor(self):
		dest = self.ler(  # a folha amassada: "CEP" e "UF" descem, e o valor começa antes do rótulo dele
			*self.DESTINATARIO, ("ENDEREÇO", 3, 35, 285, 292), ("BAIRRO / DISTRITO", 274, 325, 284, 295), ("CEP", 417, 431, 288, 296),
			("DATA DA ENTRADA / SAÍDA", 489, 559, 288, 296), ("RUA DAS FLORES, 45", 3, 77, 292, 302), ("CENTRO", 274, 308, 293, 303),
			("30110-000", 416, 452, 293, 304), ("MUNICÍPIO", 4, 34, 306, 314), ("FONE /FAX", 203, 234, 310, 317),
			("UF", 316, 330, 310, 317), ("INSCRIÇÃO ESTADUAL", 347, 404, 306, 314), ("MG", 315, 334, 318, 327),
			("0623079040081", 345, 395, 318, 327), ("BELO HORIZONTE", 3, 69, 314, 324), ("TOTAL DOS PRODUTOS E TOTAL DA NOTA", 3, 135, 332, 340),
		)["destinatario"]  # fmt: skip
		self.assertEqual(
			{c: dest[c] for c in ("logradouro", "numero", "bairro", "cep", "municipio", "uf", "ie")},
			{"logradouro": "RUA DAS FLORES", "numero": "45", "bairro": "CENTRO", "cep": "30110000", "municipio": "BELO HORIZONTE", "uf": "MG", "ie": "0623079040081"},
		)

	def test_o_que_nao_e_uf_cep_nem_cidade_fica_vazio(self):
		dest = self.ler(
			*self.DESTINATARIO, ("BAIRRO / DISTRITO", 274, 325, 284, 292), ("CEP", 417, 431, 284, 292), ("30110", 274, 300, 293, 301),
			("3011", 417, 452, 293, 301), ("MUNICÍPIO", 4, 34, 306, 314), ("UF", 316, 330, 306, 314), ("TOTAL DOS PRODUTOS E T0TAL DA N0TA", 3, 135, 315, 323),
			("99.888.777/0001-00", 316, 380, 315, 323),
		)["destinatario"]  # fmt: skip
		self.assertEqual([dest[c] for c in ("bairro", "cep", "municipio", "uf")], [None] * 4)

	def test_a_cidade_corrige_a_uf_e_o_cep_grudado_sai_do_bairro(self):
		quadro = (
			*self.DESTINATARIO, ("BAIRRO / DISTRITO", 274, 325, 284, 292), ("CENTRO 30110-000", 274, 380, 293, 301),
			("MUNICÍPIO", 4, 34, 306, 314), ("UF", 316, 330, 306, 314),
		)  # fmt: skip
		for cidade, uf, esperado in (("BELO HORIZONTE", "SP", "MG"), ("BOM JESUS", "SP", None), ("BOM JESUS", "PB", "PB")):  # há mais de uma Bom Jesus
			with self.subTest(cidade=cidade, uf=uf):
				dest = self.ler(*quadro, (cidade, 3, 69, 315, 323), (uf, 316, 330, 315, 323))["destinatario"]
				self.assertEqual((dest["bairro"], dest["cep"], dest["municipio"], dest["uf"]), ("CENTRO", "30110000", cidade, esperado))

	def test_as_outras_colunas_nao_entram_no_nome_do_produto(self):
		produto = self.ler(
			("DADOS DOS PRODUTOS / SERVIÇOS", 2, 113, 477, 485), ("CSOSN / CFOP", 346, 384, 487, 495), ("VLR UNIT", 413, 441, 487, 495),
			("DESCRIÇÃO DO PRODUTO / SERVIÇO", 125, 221, 491, 500), ("P001:ARROZ TIPO 1 [NCM 10063021]", 1, 140, 504, 512),
			("CSOSN", 345, 368, 504, 512), ("10,0000", 387, 411, 504, 512), ("101,0000", 416, 443, 504, 512), ("1.010,00", 445, 471, 504, 512),
			("CFOP", 345, 365, 515, 523),
		)["produto"]  # fmt: skip
		self.assertEqual(produto, "ARROZ TIPO 1")

	def test_valor_da_carga_cortado_ou_duvidoso_fica_vazio(self):
		rotulo = ("VALOR TOTAL DA NOTA", 460, 530, 330, 338)
		for lido, confianca, outro, esperado in (
			("443,38", 0.99, None, 443.38),
			("443,3", 0.99, None, None),  # cortado na borda da folha
			("548,61", 0.53, None, None),
			("548,61", 0.53, ("548,64", 0.99), None),
			("548,64", 0.53, ("548,64", 0.99), 548.64),  # outro quadro da folha confirma
			("548,64", 0.53, ("548,64", 0.55), None),
		):
			with self.subTest(lido=lido, confianca=confianca, outro=outro):
				outras = [("VALOR TOTAL DOS PRODUTOS", 460, 545, 300, 308), (outro[0], 500, 530, 310, 318, outro[1])] if outro else []
				self.assertEqual(self.ler(*outras, rotulo, (lido, 500, 530, 340, 348, confianca))["valor_carga"], esperado)

	TABELA = (
		("VALOR TOTAL DA NOTA", 460, 530, 330, 338), ("1.000,00", 500, 530, 340, 348), ("DADOS DOS PRODUTOS / SERVIÇOS", 2, 113, 477, 485),
		("CÓDIGO", 5, 30, 487, 495), ("DESCRIÇÃO DO PRODUTO / SERVIÇO", 60, 180, 487, 495), ("NCM/SH", 200, 225, 487, 495),
	)  # fmt: skip

	def numeros(self, y, *textos):
		return [(t, 300 + 40 * i, 330 + 40 * i, y, y + 8) for i, t in enumerate(textos)]

	def test_o_produto_sai_dos_jeitos_que_as_folhas_de_papel_trazem_a_linha(self):
		ncm, um_so = ("27101159", 200, 230, 504, 512), self.numeros(504, "200,000", "5,0000", "1.000,00")
		casos = {
			"carimbo embaixo da tabela": [("OLEO", 50, 90, 504, 512), ncm, *um_so, ("RECEBI", 210, 240, 560, 568), ("PAGO", 60, 90, 580, 588)],
			"coluna de desconto entre o unitário e o total": [("OLEO", 50, 90, 504, 512), ncm, *self.numeros(504, "200,000", "5,5000", "100,00", "1.000,00")],
			"quantidade sem decimais": [("OLEO", 50, 90, 504, 512), ncm, *self.numeros(504, "200", "5,00", "1.000,00")],
			"código e nome na mesma caixa, com a borda do quadro": [("0000000001 | OLEO", 3, 88, 504, 512), ncm, *um_so],
			"nome acima da linha dos valores": [("OLEO", 50, 90, 500, 508), ("1", 5, 10, 508, 516), *self.numeros(508, "200,000", "5,0000", "1.000,00")],
			"unitário mal lido, mas a linha traz o total da nota": [("OLEO", 50, 90, 504, 512), ncm, *self.numeros(504, "200,000", "8,0000", "1.000,00")],
		}  # fmt: skip
		for caso, linhas in casos.items():
			with self.subTest(caso=caso):
				self.assertEqual(self.ler(*self.TABELA, *linhas)["produto"], "OLEO")

	def test_na_duvida_o_produto_fica_vazio(self):
		ncm = ("27101159", 200, 230, 504, 512)
		casos = {
			"dois nomes para um item que não é a nota inteira": [("GRAXA", 50, 90, 497, 505), ("OLEO", 50, 90, 504, 512), ("1", 5, 10, 512, 520), *self.numeros(512, "20,000", "5,0000", "100,00")],
			"sobra na nota mais do que o maior item lido": [("OLEO", 50, 90, 504, 512), ncm, *self.numeros(504, "20,000", "5,0000", "100,00")],
			"só números na coluna do nome": [("120190000/102 6102 KG", 50, 150, 504, 512), ncm, *self.numeros(504, "200,000", "5,0000", "1.000,00")],
			"dois itens, um ilegível": [
				("OLEO", 50, 90, 504, 512), ncm, *self.numeros(504, "20,000", "5,0000", "100,00"),
				("GRAXA", 50, 90, 520, 528), ("27101160", 200, 230, 520, 528), *self.numeros(520, "2x", "5,0000", "9x0,00"),
			],
		}  # fmt: skip
		for caso, linhas in casos.items():
			with self.subTest(caso=caso):
				self.assertIsNone(self.ler(*self.TABELA, *linhas)["produto"])

	def test_a_modalidade_nao_sai_do_cnpj(self):
		cabecalho = (("TRANSPORTADOR / VOLUMES TRANSPORTADOS", 3, 150, 400, 409), ("FRETE POR CONTA", 200, 250, 415, 423))
		for lido, modalidade in (("1-Destinatário", "1"), ("(0) Emitente", "0"), ("9 - SEM FRETE", "9"), ("99.888.777/0001-00", None)):
			with self.subTest(lido=lido):
				self.assertEqual(self.ler(*cabecalho, (lido, 200, 260, 424, 432))["modalidade"], modalidade)

	def test_o_endereco_do_emitente_nao_perde_a_linha_mais_alta_e_a_uf_vem_da_chave(self):
		nome, chave = ("ARMAZEM GRAOS DO SUL LTDA", 18, 214, 121, 135), (chave_nfe(), 360, 537, 156, 167)
		folha = (nome, ("DANFE", 255, 297, 121, 132), chave, ("AVENIDA DAS INDUSTRIAS, 500", 60, 183, 156, 167))
		remetente = self.ler(*folha, ("SAO PAULO - SP", 90, 155, 172, 186), ("01000-000", 102, 141, 187, 198))["remetente"]
		self.assertEqual((remetente["logradouro"], remetente["municipio"], remetente["uf"]), ("AVENIDA DAS INDUSTRIAS", "SAO PAULO", "SP"))
		self.assertEqual(self.ler(*folha)["remetente"]["uf"], "SP")  # a cidade não saiu na foto; a chave começa pelo código da UF


class TestFotosDificeis(IntegrationTestCase):
	"""O que o leitor da Oracle devolveu de 16 fotos fabricadas, só com dados fictícios: folha curva, inclinada, longe, com
	sombra. Cada campo sai certo ou vazio, nunca errado."""

	PASTA = Path(__file__).parent / "danfe_gravada"
	CAMPOS = {"valor": "valor_carga", "frete": "valor_frete"}

	def test_nenhum_valor_errado_e_quase_nada_vazio(self):
		verdade = json.loads((self.PASTA / "verdade.json").read_text())
		total, certos = 0, 0
		for foto, paginas in json.loads((self.PASTA / "leituras.json").read_text()).items():
			lido, certo = danfe.ler_ocr(paginas), verdade[foto.split("-")[0]]
			self.assertFalse(lido["entrada"], foto)  # todas são de saída
			partes = [(f"{p}.{k}", v) for p in ("remetente", "destinatario") for k, v in certo[p].items()]
			for campo, esperado in [*partes, *((k, v) for k, v in certo.items() if not isinstance(v, dict))]:
				valor = _valor(lido, self.CAMPOS.get(campo, campo))
				total += 1
				if valor or esperado:
					with self.subTest(foto=foto, campo=campo):
						self.assertIn(self.igual(valor), (self.igual(esperado), ""))
				certos += self.igual(valor) == self.igual(esperado)
		self.assertGreaterEqual(certos / total, 0.94)

	@staticmethod
	def igual(valor):
		return danfe._norm(f"{valor:.2f}" if isinstance(valor, float) else str(valor or ""))

	def test_o_numero_da_casa_sai_da_rua_mas_nao_o_da_rodovia(self):
		for texto, esperado in (
			("AVENIDA FARRAPOS 3301", ("AVENIDA FARRAPOS", "3301")), ("QUADRA 12 CONJUNTO B S/N", ("QUADRA 12 CONJUNTO B", "S/N")),
			("ROD BR 153", ("ROD BR 153", None)), ("RUA 7", ("RUA 7", None)), ("QUADRA 12", ("QUADRA 12", None)),
			("RUA DAS FLORES", ("RUA DAS FLORES", None)),
		):  # fmt: skip
			with self.subTest(texto=texto):
				self.assertEqual(tuple(danfe._endereco(texto).values()), esperado)


def _valor(lido, campo):
	for parte in campo.split("."):
		lido = (lido or {}).get(parte)
	return lido


# --- o fluxo do app, no Simulado ---


def caixa(x, y, largura, altura=20):
	return [[x, y], [x + largura, y], [x + largura, y + altura], [x, y + altura]]


# As linhas de uma DANFE, no formato de `OcrOci._paginas` (recorte à mão).
PAGINAS = [
	{
		"largura": 1654,
		"altura": 2339,
		"linhas": [
			{"texto": "ARMAZEM GRAOS DO SUL LTDA", "confianca": 0.99, "caixa": caixa(80, 195, 540, 32)},
			{"texto": "DANFE", "confianca": 1, "caixa": caixa(731, 190, 117, 27)},
			{"texto": " ".join(chave_nfe()[i : i + 4] for i in range(0, 44, 4)), "confianca": 0.95, "caixa": caixa(1027, 285, 481, 24)},
			{"texto": "NATUREZA DA OPERAÇÃO", "confianca": 0.97, "caixa": caixa(47, 434, 176, 17)},
			{"texto": "VALOR TOTAL DA NOTA", "confianca": 0.99, "caixa": caixa(47, 811, 162, 17)},
			{"texto": "3.060,00", "confianca": 1, "caixa": caixa(1534, 828, 80, 27)},
			{"texto": "PESO BRUTO", "confianca": 1, "caixa": caixa(1064, 1070, 97, 24)},
			{"texto": "512,500", "confianca": 1, "caixa": caixa(1062, 1094, 77, 24)},
			{"texto": "", "confianca": 0, "caixa": caixa(0, 0, 1654, 1)},  # as bordas da folha
		],
	}
]


class TestFotoDaDanfe(Emissao):
	"""Como o TAC logado; o OCR é o simulado (fila síncrona com campos fixos)."""

	def setUp(self):
		super().setUp()
		self.navegador = get_test_client()  # o PUT na URL pré-assinada vai sem a sessão do app

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Foto da DANFE", {"owner": ["in", [self.eu.usuario, *getattr(self, "outros", [])]]})
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	def enviar_foto(self, conteudo=b"\xff\xd8foto da danfe", tipo="image/jpeg", ator=None):
		envio = self.como(ator or self.eu, ocr.pedir_envio, tipo)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(envio["metodo"], "PUT")
		self.subir(envio["url"], conteudo, tipo)
		return envio["foto"]

	def subir(self, url, conteudo, tipo, status=200):
		partes = urlsplit(url)
		resposta = make_request(
			self.navegador.put, (f"{partes.path}?{partes.query}",), {"data": conteudo, "headers": {"Content-Type": tipo}}
		)
		self.assertEqual(resposta.status_code, status, resposta.text)

	def ler(self, foto, ator=None):
		lido = self.como(ator or self.eu, ocr.ler, foto)
		frappe.db.commit()  # nosemgrep
		return lido

	def test_foto_sobe_pela_url_pre_assinada_e_o_leitor_sugere_os_campos(self):
		foto = self.enviar_foto()
		lido = self.ler(foto)
		self.assertEqual((lido["situacao"], lido["origem"], lido["foto"]), ("Lida", "ocr", foto))
		self.assertIn("dados de exemplo", lido["conferencia"]["aviso"])
		self.assertTrue(cnpj_valido(lido["remetente"]["documento"]))
		self.assertEqual(lido["chave"], ocr.OcrSimulado.CHAVE)
		self.assertIsNone(lido["conferencia"]["erro"])
		self.assertEqual((lido["valor_carga"], lido["peso"]), (1000.0, 500.0))
		self.assertEqual(lido["sugestao"]["toma"], "0")
		self.assertEqual(lido["marca"], adaptadores.MARCA)

	def test_foto_apagada_ao_confirmar(self):
		foto = self.enviar_foto()
		objeto = frappe.db.get_value("Foto da DANFE", foto, "objeto")
		self.assertTrue(ocr.OcrSimulado.guardada(objeto))
		self.ler(foto)
		self.como(self.eu, emissao.salvar, foto=foto, **nota_completa())
		self.assertFalse(ocr.OcrSimulado.guardada(objeto))
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": "Foto da DANFE", "deleted_name": foto}))
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(self.eu, ocr.resultado, foto)

	def test_foto_apagada_em_24_horas(self):
		velha, nova = self.enviar_foto(), self.enviar_foto()
		objeto = frappe.db.get_value("Foto da DANFE", velha, "objeto")
		frappe.db.set_value("Foto da DANFE", velha, "creation", add_to_date(now_datetime(), hours=-25), update_modified=False)
		ocr.apagar_vencidas()  # o job de hora em hora
		self.assertFalse(frappe.db.exists("Foto da DANFE", velha))
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": "Foto da DANFE", "deleted_name": velha}))
		self.assertFalse(ocr.OcrSimulado.guardada(objeto))
		self.assertTrue(frappe.db.exists("Foto da DANFE", nova))

	def test_pdf_escaneado_vai_pela_mesma_fila_e_e_apagado_ao_confirmar(self):
		lido = self.como(self.eu, danfe.ler_arquivo, escaneado(pdf_danfe()))
		self.assertEqual((lido["origem"], lido["situacao"], lido["chave"]), ("ocr", "Lida", ocr.OcrSimulado.CHAVE))
		self.como(self.eu, emissao.salvar, foto=lido["foto"], **nota_completa())
		self.assertFalse(frappe.db.exists("Foto da DANFE", lido["foto"]))

	def test_foto_sem_a_chave_pede_outra(self):
		adaptadores.escolher_resposta("ocr", "Não leu")
		lido = self.ler(self.enviar_foto())
		self.assertEqual(lido["situacao"], "Não leu")
		self.assertEqual(lido["erro"], ocr.NAO_LEU)

	def test_leitor_fora_do_ar_nao_prende_a_pessoa(self):
		adaptadores.escolher_resposta("ocr", "Fora do ar")
		lido = self.ler(self.enviar_foto())
		self.assertEqual((lido["situacao"], lido["erro"]), ("Não leu", ocr.FORA))

	def test_a_foto_do_leitor_de_verdade_fica_na_fila_ate_o_trabalho_ler(self):
		foto = self.enviar_foto()
		with patch.object(adaptadores, "adaptador", return_value=ocr.OcrOci()), patch.object(frappe, "enqueue") as fila:
			self.assertEqual(self.ler(foto)["situacao"], "Na fila")
		pedido = fila.call_args
		self.assertEqual((pedido.args[0], pedido.kwargs["queue"], pedido.kwargs["foto"]), (ocr.ler_agora, "default", foto))
		ocr.ler_agora(foto)
		self.assertEqual(self.como(self.eu, ocr.resultado, foto)["situacao"], "Lida")
		ocr.ler_agora("foto que já foi apagada")  # não quebra

	def test_avisa_a_operadora_antes_de_acabarem_as_leituras_gratuitas(self):
		aberto = {"alvo": ocr.ALERTA_DO_MES, "resolvido_em": ["is", "not set"]}
		mes = f"ocr_paginas_{now_datetime():%Y_%m}"
		frappe.db.set_global(mes, ocr.AVISAR_EM - 2)
		ocr._contar(1)
		self.assertFalse(frappe.db.exists("Alerta", aberto))
		ocr._contar(1)
		self.assertTrue(frappe.db.exists("Alerta", aberto))
		frappe.db.set_global(mes, 0)  # o mês virou
		ocr._contar(1)
		self.assertFalse(frappe.db.exists("Alerta", aberto))

	def lida_da_folha(self, paginas, chave=None):
		"""A foto lida com estas linhas, como a tela recebe quando manda a `chave` do código de barras."""
		foto = self.enviar_foto()
		ocr._gravar(foto, danfe.ler_ocr(paginas))
		return self.como(self.eu, ocr.resultado, foto, None, chave)

	def test_com_o_codigo_de_barras_a_foto_so_completa_o_resto(self):
		sem_chave = [{**PAGINAS[0], "linhas": [x for x in PAGINAS[0]["linhas"] if x["texto"][:4] != chave_nfe()[:4]]}]
		self.assertEqual(self.lida_da_folha(sem_chave)["erro"], ocr.NAO_LEU)  # sem o código, a foto não basta
		lido = self.lida_da_folha(sem_chave, chave_nfe())
		self.assertEqual((lido["situacao"], lido["chave"], lido["valor_carga"]), ("Lida", chave_nfe(), 3060.0))
		self.assertEqual(lido["remetente"]["documento"], chave_nfe()[6:20])
		self.assertIsNone(lido["conferencia"]["erro"])
		self.assertEqual(self.lida_da_folha([{**PAGINAS[0], "linhas": []}], chave_nfe())["erro"], ocr.NAO_COMPLETOU)

	def test_chave_das_barras_diferente_da_impressa_a_pessoa_diz_qual_vale(self):
		self.assertEqual(self.lida_da_folha(PAGINAS, chave_nfe())["chave"], chave_nfe())
		barras = chave_nfe(numero=1235)
		duas = self.lida_da_folha(PAGINAS, barras)
		self.assertEqual([c["chave"] for c in duas["duvida"]], [barras, chave_nfe()])
		self.assertNotIn("valor_carga", duas)  # nada entra na Nota antes da resposta
		self.assertEqual(self.como(self.eu, ocr.resultado, duas["foto"], None, chave_nfe())["chave"], chave_nfe())
		escolhida = self.como(self.eu, ocr.resultado, duas["foto"], None, barras, True)
		self.assertEqual((escolhida["chave"], escolhida["valor_carga"]), (barras, 3060.0))
		self.assertEqual([c["chave"] for c in self.como(self.eu, danfe.ler_arquivo, pdf_danfe(), None, barras)["duvida"]], [barras, chave_nfe()])
		self.assertEqual(self.como(self.eu, danfe.ler_arquivo, pdf_danfe(), None, barras, True)["chave"], barras)
		lido = self.como(self.eu, ocr.ler, self.enviar_foto(), None, chave_nfe())  # o exemplo do Simulado
		self.assertEqual((lido["chave"], lido["remetente"]["documento"]), (chave_nfe(), chave_nfe()[6:20]))

	def test_numero_serie_ou_cnpj_da_folha_diferente_do_da_chave_marca_a_chave(self):
		certo = {"documentos": [chave_nfe()[6:20]], "series": [1], "numeros": [1234]}
		for troca, texto in (
			({"numeros": [1235]}, "o número da NF-e é 1235"), ({"series": [2]}, "a série é 2"),
			({"documentos": ["44555666000181"]}, "o CNPJ de quem emitiu é 44.555.666/0001-81"),
		):  # fmt: skip
			self.assertIn(texto, danfe.divergencia(chave_nfe(), {**certo, **troca}))
		for igual in (certo, {}, {**certo, "numeros": [1235, 1234]}):  # o canhoto e o quadro: basta um dos dois bater
			self.assertIsNone(danfe.divergencia(chave_nfe(), igual))
		self.assertIsNone(self.como(self.eu, danfe.ler_arquivo, pdf_danfe())["conferencia"]["divergencia"])
		outra = self.como(self.eu, danfe.ler_arquivo, pdf_danfe(), None, chave_nfe(numero=1235), True)
		self.assertIn("1234", outra["conferencia"]["divergencia"])

	def test_outra_pessoa_nao_ve_nem_sobe_a_foto(self):
		outro = self.tac_cnpj()
		self.outros = [outro.usuario]
		foto = self.enviar_foto()
		with self.assertRaises(frappe.DoesNotExistError):  # como a que não existe (test_vazamento)
			self.como(outro, ocr.resultado, foto)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(outro, ocr.ler, foto)
		self.como(outro, emissao.salvar, foto=foto, **nota_completa())  # a Nota dele salva, e a foto alheia fica
		self.assertTrue(frappe.db.exists("Foto da DANFE", foto))

	def test_pedir_envio_tem_o_mesmo_limite_por_pessoa_da_leitura(self):
		antes = getattr(frappe.local, "request", None)
		self.addCleanup(setattr, frappe.local, "request", antes)
		frappe.local.request = frappe._dict(method="POST", headers={})
		for _vez in range(ocr.POR_DIA):
			with self.assertRaisesRegex(frappe.ValidationError, "foto"):
				self.como(self.eu, ocr.pedir_envio, "text/html")
		with self.assertRaises(frappe.RateLimitExceededError):
			self.como(self.eu, ocr.pedir_envio, "image/jpeg")

	def test_arquivo_que_nao_e_foto_nem_pdf_e_recusado(self):
		with self.assertRaisesRegex(frappe.ValidationError, "foto"):
			self.como(self.eu, ocr.pedir_envio, "text/html")


class TestLeituraNoAparelho(Emissao):
	"""A foto lida no celular (#99): o app manda as linhas e a leitura de campos é a do servidor. Sem fila, sem foto."""

	def fotos(self):
		return frappe.db.count("Foto da DANFE")

	def test_linhas_de_uma_danfe_sugerem_os_campos_sem_guardar_nada(self):
		antes = self.fotos()
		lido = self.como(self.eu, ocr.ler_linhas, PAGINAS)
		self.assertEqual((lido["situacao"], lido["origem"]), ("Lida", "aparelho"))
		self.assertEqual((lido["chave"], lido["valor_carga"], lido["peso"]), (chave_nfe(), 3060.0, 512.5))
		self.assertEqual(lido["remetente"]["nome"], "ARMAZEM GRAOS DO SUL LTDA")
		self.assertIn("conferencia", lido)
		self.assertIn("sugestao", lido)
		self.assertNotIn("foto", lido)  # não há foto no servidor para apagar depois
		self.assertEqual(lido["nao_lidos"], [])
		self.assertEqual(self.fotos(), antes)

	def test_no_android_o_que_o_ml_kit_erra_mais_fica_vazio_e_a_tela_diz_o_que_falta(self):
		lido = self.como(self.eu, ocr.ler_linhas, PAGINAS, android=True)
		self.assertEqual((lido["chave"], lido["valor_carga"], lido["peso"]), (chave_nfe(), 3060.0, None))
		self.assertIsNone(lido["remetente"]["nome"])
		self.assertTrue(lido["remetente"]["documento"])
		self.assertEqual(set(lido["nao_lidos"]), {"remetente.nome", "peso"})  # esta DANFE não tem destinatário lido

	def test_a_ordem_dos_blocos_nao_importa(self):
		"""O ML Kit e o Vision devolvem blocos, não a página de cima para baixo."""
		de_ponta_cabeca = [{"linhas": PAGINAS[0]["linhas"][::-1]}]
		lido = self.como(self.eu, ocr.ler_linhas, de_ponta_cabeca)
		self.assertEqual((lido["chave"], lido["valor_carga"], lido["peso"]), (chave_nfe(), 3060.0, 512.5))

	def test_o_risco_da_tabela_lido_como_barra_nao_entra_no_campo(self):
		"""O ML Kit leu a borda do quadro junto do valor: "|BELO HORIZONTE" (app inteiro no Android, 30/12/2026)."""
		com_barra = [{"linhas": [{**x, "texto": f"|{x['texto']} |"} for x in PAGINAS[0]["linhas"]]}]
		lido = self.como(self.eu, ocr.ler_linhas, com_barra)
		self.assertEqual((lido["chave"], lido["valor_carga"], lido["peso"]), (chave_nfe(), 3060.0, 512.5))
		self.assertEqual(lido["remetente"]["nome"], "ARMAZEM GRAOS DO SUL LTDA")

	def test_as_paginas_podem_chegar_como_texto(self):
		lido = self.como(self.eu, ocr.ler_linhas, json.dumps(PAGINAS))
		self.assertEqual(lido["chave"], chave_nfe())

	def test_sem_chave_diz_que_nao_leu_para_o_app_usar_a_foto(self):
		linhas = [x for x in PAGINAS[0]["linhas"] if x["texto"].replace(" ", "") != chave_nfe()]
		sem_chave = [{"linhas": linhas}]
		lido = self.como(self.eu, ocr.ler_linhas, sem_chave)
		self.assertEqual((lido["situacao"], lido["erro"]), ("Não leu", ocr.NAO_LEU))
		self.assertNotIn("chave", lido)

	def test_linhas_demais_paginas_demais_e_formato_errado_sao_recusados(self):
		linha = PAGINAS[0]["linhas"][0]
		for ruim in (
			[{"linhas": [linha] * (ocr.MAX_LINHAS + 1)}],
			[{"linhas": [linha]}] * (ocr.MAX_PAGINAS + 1),
			[],
			[{"linhas": [{**linha, "texto": "A" * (ocr.MAX_TEXTO + 1)}]}],
			[{"linhas": [{**linha, "caixa": [[0, 0]]}]}],
			[{"linhas": [{"texto": "x"}]}],
			[{"sem": "linhas"}],
			"x" * (ocr.MAX_CORPO + 1),
		):
			with self.subTest(ruim=str(ruim)[:40]), self.assertRaises(frappe.ValidationError):
				self.como(self.eu, ocr.ler_linhas, ruim)

	def test_sem_login_nao_le(self):
		url = ("/api/method/rota.emissor.ocr.ler_linhas",)
		resposta = make_request(get_test_client().post, url, {"json": {"paginas": PAGINAS}})
		self.assertEqual(resposta.status_code, 403, resposta.text)

	def test_nota_de_outra_pessoa_responde_como_a_que_nao_existe(self):
		nota = self.como(self.eu, emissao.salvar, **nota_completa())["name"]
		self.assertEqual(self.como(self.eu, ocr.ler_linhas, PAGINAS, nota)["situacao"], "Lida")
		outro = self.tac_cnpj()
		self.assertEqual(self.como(outro, ocr.ler_linhas, PAGINAS, nota), self.como(outro, ocr.ler_linhas, PAGINAS, "NAO-EXISTE"))
