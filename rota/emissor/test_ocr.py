"""OCR da DANFE (#69): a foto sobe por URL pré-assinada, a fila lê e o app sugere os campos para a pessoa conferir.

- Leitura de verdade: DANFE fictícia (brazilfiscalreport) fotografada torta, escura e amassada, lida pelo
  PP-OCRv6 small do worker (servicos/ocr-danfe) e interpretada por `danfe.ler_ocr`. A meta dos 90% com os 100
  documentos reais da issue #39 fica em "O que falta para produção".
- Fluxo do app: ações públicas como o TAC logado, MariaDB de verdade e o OCR simulado (fila síncrona com
  campos fixos), que é o mesmo falso do ambiente Simulado.
"""

import base64
import io
import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import frappe
import pypdfium2
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import add_to_date, get_test_client, now_datetime
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from rota.emissor import danfe, emissao, ocr
from rota.emissor.test_danfe import REMETENTE, chave_nfe, escaneado, pdf_danfe
from rota.emissor.test_emissao import Emissao, nota_completa
from rota.nucleo import adaptadores

WORKER = Path(frappe.get_app_path("rota")).parent / "servicos" / "ocr-danfe"


def foto(arquivo_pdf, estrago):
	"""A DANFE impressa e fotografada com celular: a 200 dpi (uma foto de 8 MP pega a folha a uns 250), com o
	estrago pedido, em JPEG."""
	pagina = pypdfium2.PdfDocument(base64.b64decode(arquivo_pdf))[0].render(scale=200 / 72).to_pil().convert("RGB")
	if estrago == "torta":
		pagina = pagina.rotate(5, expand=True, fillcolor=(70, 60, 50), resample=Image.BICUBIC)
	elif estrago == "escura":
		pagina = ImageEnhance.Contrast(ImageEnhance.Brightness(pagina).enhance(0.45)).enhance(0.7)
		pagina = pagina.filter(ImageFilter.GaussianBlur(0.7))
	elif estrago == "amassada":
		pagina = _amassar(pagina)
	saida = io.BytesIO()
	pagina.save(saida, "JPEG", quality=80)
	return saida.getvalue()


def _amassar(imagem):
	"""Papel amassado: a folha ondula (malha deslocada em seno) e os vincos fazem sombra."""
	largura, altura = imagem.size
	passo, malha = 60, []
	for x in range(0, largura, passo):
		for y in range(0, altura, passo):
			def desloca(px, py):
				return (px + 6 * math.sin(py / 120), py + 6 * math.sin(px / 150))

			cantos = [(x, y), (x, y + passo), (x + passo, y + passo), (x + passo, y)]
			origem = [c for p in cantos for c in desloca(*p)]
			malha.append(((x, y, x + passo, y + passo), origem))
	imagem = imagem.transform(imagem.size, Image.MESH, malha, Image.BICUBIC, fillcolor=(255, 255, 255))
	sombra = Image.new("L", imagem.size, 255)
	desenho = ImageDraw.Draw(sombra)
	for i, (a, b) in enumerate(((0.1, 0.9), (0.7, 0.2), (0.35, 0.6))):
		desenho.line([(0, altura * a), (largura, altura * b)], fill=110 + 20 * i, width=18)
	sombra = sombra.filter(ImageFilter.GaussianBlur(9))
	return Image.composite(imagem, Image.new("RGB", imagem.size, (40, 35, 30)), sombra)


def ler_no_worker(conteudo):
	"""O mesmo leitor do worker da fila, pela linha de comando: bytes da foto na entrada, páginas em JSON na saída."""
	resultado = subprocess.run(
		[shutil.which("node") or "node", str(WORKER / "ler.mjs")],
		input=conteudo, capture_output=True, timeout=600, check=True, env={**os.environ, "OCR_PROVEDOR": "cpu"},
	)  # fmt: skip
	return json.loads(resultado.stdout)


class TestLeituraDaFoto(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not (WORKER / "node_modules" / "@arcships" / "light-ocr").exists():
			if os.environ.get("CI"):
				raise RuntimeError("Falta `npm ci` em servicos/ocr-danfe")
			raise cls.skipTest(cls, "Rode `npm ci` em servicos/ocr-danfe para o teste do OCR de verdade")

	def test_danfe_ficticia_torta_escura_e_amassada_sugere_os_campos(self):
		transportadora = "99888777000100"  # CNPJ de dígito certo: a conferência da foto esvazia o que não fecha
		arquivo = pdf_danfe(mod_frete="1", transportadora=transportadora)
		esperado = {
			"chave": chave_nfe(),
			"remetente.documento": REMETENTE,
			"remetente.nome": "ARMAZEM GRAOS DO SUL LTDA",
			"destinatario.nome": "MERCADO BOM PRECO LTDA",
			"destinatario.documento": "44555666000181",
			"transportador.documento": transportadora,
			"modalidade": "1",
			"valor_carga": 3060.0,
			"peso": 512.5,
			"produto": "ARROZ TIPO 3 SACO 50KG",
			"ncm": "10063021",
		}
		for estrago in ("torta", "escura", "amassada"):
			with self.subTest(estrago=estrago):
				lido = danfe.ler_ocr(ler_no_worker(foto(arquivo, estrago)))
				obtido = {campo: _valor(lido, campo) for campo in esperado}
				certos = [c for c in esperado if obtido[c] == esperado[c]]
				self.assertEqual(obtido["chave"], esperado["chave"])  # a chave tem dígito: certa ou nenhuma
				self.assertGreaterEqual(len(certos) / len(esperado), 0.9, {c: obtido[c] for c in esperado if c not in certos})


def _valor(lido, campo):
	for parte in campo.split("."):
		lido = (lido or {}).get(parte)
	return lido


# --- o fluxo do app, no Simulado ---


def caixa(x, y, largura, altura=20):
	return [[x, y], [x + largura, y], [x + largura, y + altura], [x, y + altura]]


# O que o worker devolve de uma DANFE (recorte à mão do formato de servicos/ocr-danfe/ler.mjs).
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

	def test_foto_sobe_pela_url_pre_assinada_e_a_fila_sugere_os_campos(self):
		foto = self.enviar_foto()
		lido = self.ler(foto)
		self.assertEqual((lido["situacao"], lido["origem"], lido["foto"]), ("Lida", "ocr", foto))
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
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(self.eu, ocr.resultado, foto)

	def test_foto_apagada_em_24_horas(self):
		velha, nova = self.enviar_foto(), self.enviar_foto()
		objeto = frappe.db.get_value("Foto da DANFE", velha, "objeto")
		frappe.db.set_value("Foto da DANFE", velha, "creation", add_to_date(now_datetime(), hours=-25), update_modified=False)
		ocr.apagar_vencidas()  # o job de hora em hora
		self.assertFalse(frappe.db.exists("Foto da DANFE", velha))
		self.assertFalse(ocr.OcrSimulado.guardada(objeto))
		self.assertTrue(frappe.db.exists("Foto da DANFE", nova))

	def test_pdf_escaneado_vai_pela_mesma_fila_e_e_apagado_ao_confirmar(self):
		lido = self.como(self.eu, danfe.ler_pdf, escaneado(pdf_danfe()))
		self.assertEqual((lido["origem"], lido["situacao"], lido["chave"]), ("ocr", "Lida", ocr.OcrSimulado.CHAVE))
		self.como(self.eu, emissao.salvar, foto=lido["foto"], **nota_completa())
		self.assertFalse(frappe.db.exists("Foto da DANFE", lido["foto"]))

	def test_fila_que_nao_leu_pede_outra_foto(self):
		adaptadores.escolher_resposta("ocr", "Não leu")
		lido = self.ler(self.enviar_foto())
		self.assertEqual(lido["situacao"], "Não leu")
		self.assertEqual(lido["erro"], ocr.NAO_LEU)

	def test_worker_devolve_as_linhas_e_o_app_sugere_os_campos(self):
		adaptadores.escolher_resposta("ocr", "Fica na fila")
		foto = self.enviar_foto()
		self.assertEqual(self.ler(foto)["situacao"], "Na fila")
		mensagem = ocr.OcrSimulado.mensagem(foto)  # o que o worker tiraria da OCI Queue
		worker = get_test_client()

		def devolver(token, status):
			resposta = make_request(
				worker.post, (urlsplit(mensagem["retorno"]["url"]).path,),
				{"json": {"foto": foto, "token": token, "paginas": PAGINAS}},
			)  # fmt: skip
			self.assertEqual(resposta.status_code, status, resposta.text)

		devolver("outro token", 403)
		self.assertEqual(self.como(self.eu, ocr.resultado, foto)["situacao"], "Na fila")
		devolver(mensagem["retorno"]["token"], 200)
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição do worker gravou
		lido = self.como(self.eu, ocr.resultado, foto)
		self.assertEqual(lido["situacao"], "Lida")
		self.assertEqual((lido["chave"], lido["valor_carga"], lido["peso"]), (chave_nfe(), 3060.0, 512.5))
		self.assertEqual(lido["remetente"]["nome"], "ARMAZEM GRAOS DO SUL LTDA")
		devolver(mensagem["retorno"]["token"], 403)  # o token vale uma vez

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
