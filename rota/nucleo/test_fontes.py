"""As fontes oficiais que o app confere sozinho: igual, mudou, vazia, quebrada, fora do ar e lida duas vezes."""

from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, getdate, now_datetime, today

from rota.nucleo import fontes

URL = "https://exemplo.gov.br/lista"


class TestFontes(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete("Fonte Oficial")
		frappe.db.delete("Alerta", {"alvo": fontes.ALVO})
		self.gravadas, self.corpo, self.pedidos, self.emails = [], b"a\nb", [], []
		for alvo, nome, novo in (
			(fontes, "registro", lambda: {self.fonte.nome: self.fonte}),
			(fontes, "baixar", self.baixar),
			(fontes.alertas, "_avisar", lambda modelo, dados: self.emails.append(dados)),
		):  # fmt: skip
			remendo = patch.object(alvo, nome, novo)
			remendo.start()
			self.addCleanup(remendo.stop)
		self.usar()

	def usar(self, **campos):
		self.fonte = fontes.Fonte(**{
			"nome": "Lista de teste", "url": URL, "modo": fontes.SOZINHO, "dias": 7, "por_que": "teste",
			"ler": self.ler, "gravar": self.gravar, **campos,
		})  # fmt: skip

	def baixar(self, url, etag=None, modificada=None):
		self.pedidos.append((url, etag, modificada))
		if isinstance(self.corpo, Exception):
			raise self.corpo
		if etag and etag == f"e-{self.corpo}":
			return None, etag, modificada
		return self.corpo, f"e-{self.corpo}", None

	def ler(self, corpo):
		linhas = corpo.decode().split()
		if not linhas:
			raise fontes.NaoServe("veio vazia")
		return linhas

	def gravar(self, linhas):
		self.gravadas.append(linhas)
		return f"{len(linhas)} linhas"

	def conferir(self, depois_de_dias=0):
		"""Uma madrugada, com a conferência já vencida."""
		if frappe.db.exists("Fonte Oficial", self.fonte.nome):
			frappe.db.set_value("Fonte Oficial", self.fonte.nome, "proxima_conferencia", today())
			if depois_de_dias:
				for campo in ("lida_em", "candidata_em"):
					if quando := frappe.db.get_value("Fonte Oficial", self.fonte.nome, campo):
						frappe.db.set_value("Fonte Oficial", self.fonte.nome, campo, add_to_date(quando, days=-depois_de_dias))
		fontes.conferir_vencidas()
		return frappe.get_doc("Fonte Oficial", self.fonte.nome)

	def alerta(self):
		return frappe.db.get_value("Alerta", {"alvo": fontes.ALVO, "resolvido_em": ["is", "not set"]}, "motivo")

	def test_igual_so_anota_a_data_e_mudou_grava_uma_vez(self):
		doc = self.conferir()
		self.assertEqual((self.gravadas, doc.situacao, doc.resumo), ([["a", "b"]], fontes.EM_DIA, "2 linhas"))
		self.assertEqual(getdate(doc.proxima_conferencia), getdate(add_days(today(), 7)))
		mudou_em = doc.mudou_em

		doc = self.conferir()  # o servidor responde 304
		self.assertEqual(self.pedidos[-1][1], "e-b'a\\nb'")
		self.corpo = b"a  b"  # outro arquivo com o mesmo conteúdo útil: não é mudança
		doc = self.conferir()
		self.assertEqual((len(self.gravadas), doc.mudou_em), (1, mudou_em))

		self.corpo = b"a b c"
		doc = self.conferir()
		self.assertEqual((self.gravadas[-1], doc.resumo), (["a", "b", "c"], "3 linhas"))
		self.assertIsNone(self.alerta())

	def test_antes_do_prazo_nao_pergunta_ao_site(self):
		self.conferir()
		fontes.conferir_vencidas()
		self.assertEqual(len(self.pedidos), 1)

	def test_vazia_ou_quebrada_nao_troca_nada_e_avisa_na_hora(self):
		self.conferir()
		self.corpo = b""
		doc = self.conferir()
		self.assertEqual((len(self.gravadas), doc.situacao, doc.erro), (1, fontes.RECUSADA, "veio vazia"))
		self.assertIn("Lista de teste: veio vazia", self.alerta())
		self.conferir()
		self.assertEqual(len(self.emails), 1)  # o mesmo problema não manda outro e-mail
		self.corpo = b"a b"
		self.assertEqual(self.conferir().situacao, fontes.EM_DIA)
		self.assertIsNone(self.alerta())

	def test_erro_no_meio_da_gravacao_desfaz_tudo(self):
		def gravar(linhas):
			frappe.get_doc({"doctype": "Alerta", "alvo": "Meio do caminho", "motivo": "x", "aberto_em": now_datetime()}).insert()
			raise KeyError("coluna")

		self.usar(gravar=gravar)
		self.assertEqual(self.conferir().situacao, fontes.RECUSADA)
		self.assertFalse(frappe.db.exists("Alerta", {"alvo": "Meio do caminho"}))

	def test_site_fora_espera_cada_vez_mais_e_so_a_terceira_falha_avisa(self):
		self.conferir()
		self.corpo = requests.ConnectionError("fora")
		esperas = []
		for falha in range(1, 5):
			doc = self.conferir()
			esperas.append((getdate(doc.proxima_conferencia) - getdate(today())).days)
			self.assertEqual(bool(self.alerta()), falha >= 3)
		self.assertEqual((esperas, doc.situacao, len(self.gravadas)), ([1, 2, 4, 7], fontes.FORA, 1))
		self.assertEqual(self.conferir(depois_de_dias=16).situacao, fontes.NAO_SEI)

	def test_o_que_mexe_em_dinheiro_so_vale_na_segunda_leitura_igual_com_intervalo(self):
		self.usar(dinheiro=True)
		doc = self.conferir()
		self.assertEqual((self.gravadas, doc.situacao), ([], fontes.RELENDO))
		self.assertEqual(getdate(doc.proxima_conferencia), getdate(add_days(today(), 1)))
		self.assertEqual(self.conferir().situacao, fontes.RELENDO)  # duas vezes seguidas não vale
		self.corpo = b"a z"
		self.conferir(depois_de_dias=1)  # veio diferente: começa de novo
		self.assertEqual(self.gravadas, [])
		doc = self.conferir(depois_de_dias=1)
		self.assertEqual((self.gravadas, doc.situacao), ([["a", "z"]], fontes.MUDOU))
		self.assertIn("Lista de teste: 2 linhas", self.alerta())
		self.assertEqual(self.conferir().situacao, fontes.MUDOU)  # continua até alguém ver
		fontes.ja_vi(self.fonte.nome)
		self.assertEqual(frappe.db.get_value("Fonte Oficial", self.fonte.nome, "situacao"), fontes.EM_DIA)
		self.assertIsNone(self.alerta())

	def test_a_que_so_avisa_guarda_a_primeira_leitura_e_diz_o_que_entrou(self):
		self.usar(modo=fontes.AVISO, gravar=None)
		self.assertEqual(self.conferir().situacao, fontes.EM_DIA)
		self.assertIsNone(self.alerta())
		self.corpo = b"b NT-2027"
		doc = self.conferir()
		self.assertEqual((doc.situacao, doc.resumo), (fontes.MUDOU, "Entrou: NT-2027\nSaiu: a"))
		self.assertIn("Entrou: NT-2027", self.alerta())

	def test_o_que_nao_e_para_gente_ler_vira_o_pedido_da_fonte(self):
		self.usar(modo=fontes.AVISO, gravar=None, mudanca="abra a página e confira")
		self.assertEqual(self.conferir().resumo, "")
		self.corpo = b"outra"
		self.assertEqual(self.conferir().resumo, "abra a página e confira")

	def test_o_que_espera_uma_pessoa_so_vale_depois_do_toque_e_uma_vez(self):
		aprovadas = []
		self.usar(modo=fontes.PESSOA, gravar=lambda linhas: "de a para b" if "b2" in linhas else "", aprovar=lambda *x: aprovadas.append(x))
		self.assertEqual(self.conferir().situacao, fontes.EM_DIA)
		self.assertRaises(frappe.ValidationError, fontes.aprovar, self.fonte.nome, "2027-01-01")
		self.corpo = b"b2"
		self.assertEqual(self.conferir().situacao, fontes.MUDOU)
		self.assertEqual((aprovadas, self.alerta()), ([], "Lista de teste: de a para b"))
		with self.set_user("Guest"):
			self.assertRaises(frappe.PermissionError, fontes.aprovar, self.fonte.nome, "2027-01-01")
		fontes.aprovar(self.fonte.nome, "2027-01-01")
		self.assertEqual(aprovadas, [(["b2"], getdate("2027-01-01"))])
		self.assertIsNone(self.alerta())
		self.assertRaises(frappe.ValidationError, fontes.aprovar, self.fonte.nome, "2027-01-01")

	def test_o_site_que_barra_programa_pede_o_arquivo_a_equipe(self):
		enviado = [None, 0]
		self.usar(ler=None, gravar=None, dias=30, pedido="envie o CSV", recebida=lambda: enviado)
		doc = self.conferir()
		self.assertEqual((doc.situacao, self.pedidos), (fontes.ARQUIVO, []))
		self.assertEqual(self.alerta(), "Lista de teste: envie o CSV")
		enviado[:] = [now_datetime(), 1200]
		fontes.conferir_uma(self.fonte.nome)  # o fim da importação chama
		doc.reload()
		self.assertEqual((doc.situacao, doc.quantidade), (fontes.EM_DIA, 1200))
		self.assertEqual(getdate(doc.proxima_conferencia), getdate(add_days(today(), 30)))
		self.assertIsNone(self.alerta())

	def test_a_pagina_que_so_gente_abre_fica_em_dia_com_o_ja_vi(self):
		self.usar(ler=None, gravar=None, dias=30, pedido="abra a página")
		self.assertEqual(self.conferir().situacao, fontes.ARQUIVO)
		fontes.ja_vi(self.fonte.nome)
		self.assertEqual(self.conferir().situacao, fontes.EM_DIA)
		self.assertEqual(self.conferir(depois_de_dias=31).situacao, fontes.ARQUIVO)

	def test_so_a_equipe_manda_conferir_agora(self):
		self.conferir()
		self.corpo = b"a b c"
		fontes.conferir_agora(self.fonte.nome)
		self.assertEqual(len(self.gravadas), 2)
		with self.set_user("Guest"):
			for metodo in (fontes.conferir_agora, fontes.ja_vi):
				self.assertRaises(frappe.PermissionError, metodo, self.fonte.nome)


class TestBaixar(IntegrationTestCase):
	"""O pedido ao site: endereço fixo, com limite, sem seguir para outro lugar."""

	def pedir(self, status=200, corpo=(b"x",), url=URL):
		class Resposta:
			status_code, headers = status, {"ETag": "1", "Last-Modified": "ontem"}

			def __init__(self):
				self.url = url

			def __enter__(self):
				return self

			def __exit__(self, *_erro):
				pass

			def raise_for_status(self):
				if status >= 400:
					raise requests.HTTPError(str(status), response=self)

			def iter_content(self, _tamanho):
				return iter(corpo)

		with patch.object(fontes.requests, "get", return_value=Resposta()) as pedido:
			lido = fontes.baixar(URL, "0", None)
		self.cabecalhos = pedido.call_args.kwargs["headers"]
		return lido

	def test_pergunta_se_mudou_antes_de_baixar(self):
		self.assertEqual(self.pedir(), (b"x", "1", "ontem"))
		self.assertEqual(self.cabecalhos, {"If-None-Match": "0"})
		self.assertEqual(self.pedir(304)[0], None)

	def test_recusa_arquivo_grande_demais_e_outro_endereco(self):
		with patch.object(fontes, "LIMITE_MB", 1):
			self.assertRaises(fontes.NaoServe, self.pedir, corpo=[b"x" * 700_000] * 2)
		self.assertRaises(fontes.NaoServe, self.pedir, url="https://outro.com/lista")
		self.assertRaises(fontes.NaoServe, self.pedir, url="http://exemplo.gov.br/lista")
		self.assertRaises(requests.HTTPError, self.pedir, 403)
