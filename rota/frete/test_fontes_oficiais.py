"""As fontes oficiais do Frete, com páginas no formato do ANTTlegis de 01/01/2027. As tabelas são as de verdade, dos CSV do app."""

import csv
import re
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, getdate

from rota.frete import carga, fontes_oficiais, piso
from rota.frete.test_contratar import ComContrato
from rota.nucleo import fontes, formatos

RESOLUCOES, PORTARIAS, ESTADIA, PONTOS = fontes_oficiais.FONTES
NOME = "Altera o Anexo II da Resolução ANTT nº 5.867, de 14 de janeiro de 2020."
NA_DATA, NO_SEGUINTE = "na data de sua publicação", "no dia seguinte ao de sua publicação"
TRES_UTEIS = "após decorridos 3 (três) dias úteis de sua publicação"


def coeficientes(ato, ccd=1.0, cc=1.0):
	with open(Path(piso.__file__).parent / ato["csv"], encoding="utf-8") as arquivo:
		return [(r["tipo_carga"], int(r["eixos"]), round(float(r["ccd"]) * ccd, 4), round(float(r["cc"]) * cc, 2)) for r in csv.DictReader(arquivo)]


def ato(numero, publicado, linhas, vigencia=NA_DATA, tipo="POR", situacao="Alteradora", ementa=NOME):
	return frappe._dict(numero=numero, publicado=publicado, linhas=linhas, vigencia=vigencia, tipo=tipo, situacao=situacao, ementa=ementa)


def br(valor, casas):
	return f"{valor:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def lista(atos):
	cartoes = "".join(
		f'<article class="ato"><div class="ementa"> <a href="/action/ActionDatalegis.php?acao=abrirTextoAto&link=S&tipo={a.tipo}&numeroAto={a.numero:08d}&seqAto=000'
		f'&valorAno={a.publicado[:4]}&orgao={"DG" if a.tipo == "RES" else "SUROC"}/ANTT/MT&cod_modulo=623&cod_menu=7796" target="_blank"> <span><strong><i class="x"></i>'
		f'<span class="ico-situacao" title="{a.situacao}">{a.situacao}</span>ATO Nº {a.numero}</strong></span> <p>{a.ementa} </p> <p class="data-hora">x</p> </a></div></article>'
		for a in atos
	)
	return f"<html><p>RESOLUÇÕES</p>{cartoes}</html>".encode("latin-1")


def pagina(a):
	corpo = ""
	if a.linhas:
		valores = {(t, e): (ccd, cc) for t, e, ccd, cc in a.linhas}
		for n, tipo in enumerate(dict.fromkeys(t for t, *_resto in a.linhas), 1):
			for i, (rotulo, unidade) in enumerate((("Deslocamento (CCD)", "R$/km"), ("Carga e descarga (CC)", "R$"))):
				celulas = [br(valores[tipo, e][i], 4 - 2 * i) if (tipo, e) in valores else "&nbsp;" for e in fontes_oficiais.EIXOS]
				inicio = ["&nbsp;", "&nbsp;"] if i else [str(n), tipo.replace("ó", "&oacute;")]
				corpo += "<tr>" + "".join(f"<td><p>{c}</p></td>" for c in (*inicio, rotulo, unidade, *celulas)) + "</tr>"
		corpo = f"<p>TABELA A - TRANSPORTE</p><table>{corpo}</table><p>TABELA B - OUTRA</p><table><tr><td>1</td><td>x</td><td>Deslocamento (CCD)</td></tr></table>"
	dia = "/".join(reversed(a.publicado.split("-")))
	fim = f"<p>D.O.U., {dia} - Seção 1</p>" if a.publicado else ""
	return f"<html><p>Art. 2º Esta Resolução entra em vigor {a.vigencia}.</p>{corpo}{fim}</html>".encode("latin-1")


class NoAnttlegis:
	def no_anttlegis(self):
		frappe.db.delete("Fonte Oficial", {"name": ["in", [f.nome for f in fontes_oficiais.FONTES]]})
		frappe.db.delete("Alerta", {"alvo": fontes.ALVO})
		for doctype in ("Coeficiente do Piso", "Tabela do Piso"):
			frappe.db.delete(doctype)
		piso.carregar_oficiais()
		self.atos = [
			ato(6097, "2026-12-31", coeficientes(piso.RESOLUCAO_6097), TRES_UTEIS, "RES", fontes_oficiais.A_ENTRAR),
			ato(22, "2026-09-29", coeficientes(piso.PORTARIA_22), NO_SEGUINTE),
		]
		self.release = '{"tag_name": "v0.5.0", "published_at": "2026-09-15T18:29:17Z"}'
		for alvo in (fontes, fontes_oficiais):
			remendo = patch.object(alvo, "baixar", self.baixar)
			remendo.start()
			self.addCleanup(remendo.stop)

	def baixar(self, url, etag=None, modificada=None):
		if url == PONTOS.url:
			return self.release.encode(), None, None
		for fonte, tipo in ((RESOLUCOES, "RES"), (PORTARIAS, "POR")):
			if url == fonte.url:
				return lista([a for a in self.atos if a.tipo == tipo]), None, None
		numero, tipo = re.search(r"numeroAto=(\d+)", url)[1], re.search(r"tipo=(\w+)", url)[1]
		return pagina(next(a for a in self.atos if (a.numero, a.tipo) == (int(numero), tipo))), None, None

	def ler(self, vezes=2, *quais):
		"""As madrugadas seguintes. Devolve o início de cada Tabela do Piso."""
		for _dia in range(vezes):
			for fonte in quais or (RESOLUCOES, PORTARIAS):
				if quando := frappe.db.get_value("Fonte Oficial", fonte.nome, "candidata_em"):
					frappe.db.set_value("Fonte Oficial", fonte.nome, "candidata_em", add_to_date(quando, days=-1))
				fontes.conferir_uma(fonte.nome)
		return [str(d) for d in frappe.get_all("Tabela do Piso", order_by="vigencia_inicio", pluck="vigencia_inicio")]

	def alerta(self):
		return frappe.db.get_value("Alerta", {"alvo": fontes.ALVO, "resolvido_em": ["is", "not set"]}, "motivo") or ""


class TestPisoOficial(NoAnttlegis, IntegrationTestCase):
	DE_ANTES = ["2026-09-30", "2027-01-07"]

	def setUp(self):
		self.no_anttlegis()

	def publicar(self, *args, **dados):
		self.atos.insert(0, ato(*args, **dados))

	def test_as_tabelas_do_app_sao_iguais_as_do_anttlegis(self):
		self.assertEqual((self.ler(), self.alerta()), (self.DE_ANTES, ""))

	def test_portaria_nova_vale_sozinha_na_segunda_leitura(self):
		self.publicar(1, "2027-02-10", coeficientes(piso.RESOLUCAO_6097, ccd=1.03))
		self.assertEqual(self.ler(1), self.DE_ANTES)
		self.assertEqual(self.ler(1), [*self.DE_ANTES, "2027-02-10"])
		self.assertEqual(piso.calcular("Carga Geral", 6, 900, piso.vigente("2027-02-09")).piso, 7378.35)
		self.assertEqual(piso.calcular("Carga Geral", 6, 900, piso.vigente("2027-02-10")).piso, 7579.32)  # 900 x 7,6657 + 680,19
		self.assertIn("Portaria SUROC 1/2027: piso novo a partir de 10/02/2027. Carga Geral, 6 eixos, 900 km: de R$ 7.378,35 para R$ 7.579,32.", self.alerta())
		self.assertEqual(len(self.ler()), 3)  # nos dias seguintes, nada repete

	def test_em_dias_uteis_fica_o_dia_mais_tarde_e_a_equipe_confere(self):
		frappe.delete_doc("Tabela do Piso", piso.vigente("2027-01-07"))
		self.assertEqual(self.ler(), self.DE_ANTES)
		self.assertIn(f'O ato vale "{TRES_UTEIS}" e não diz o dia', self.alerta())

	def test_ja_em_vigor_na_antt_e_ainda_nao_no_app_avisa_sem_mexer(self):
		with patch.object(fontes_oficiais, "today", lambda: "2027-01-06"):
			self.ler()
			self.assertEqual(self.alerta(), "")
			self.atos[0].situacao = "Alteradora"
			self.assertEqual(self.ler(), self.DE_ANTES)
		self.assertIn("já está em vigor no ANTTlegis, e a Tabela do Piso só começa em 07/01/2027", self.alerta())

	def test_ato_que_comeca_antes_de_outra_tabela_pede_conferencia(self):
		self.publicar(1, "2027-01-04", coeficientes(piso.PORTARIA_22, ccd=1.02))
		self.assertEqual(self.ler(), ["2026-09-30", "2027-01-04", "2027-01-07"])
		self.assertIn("Há outra tabela cadastrada que começa depois desta", self.alerta())

	def test_ato_sem_a_tabela_so_avisa_e_o_anterior_continua_lido(self):
		self.publicar(6110, "2027-03-24", [], tipo="RES")
		self.assertEqual(self.ler(), self.DE_ANTES)
		self.assertIn("Resolução ANTT 6.110/2027 mexe na Resolução 5.867 sem trazer a tabela do piso", self.alerta())

	def test_revogado_e_ato_de_outro_assunto_nao_contam(self):
		self.publicar(2, "2027-02-10", coeficientes(piso.RESOLUCAO_6097, ccd=1.05), situacao="REVOGADO")
		self.publicar(3, "2027-02-11", [], ementa="Designa servidores.")
		self.assertEqual((self.ler(), self.alerta()), (self.DE_ANTES, ""))

	def test_falhou_uma_trava_segue_a_tabela_anterior_e_avisa(self):
		certa = coeficientes(piso.RESOLUCAO_6097, ccd=1.03)
		um_errado = [(t, e, ccd * (1.2 if (t, e) == ("Neogranel", 5) else 1), cc) for t, e, ccd, cc in certa]
		for motivo, dados in (
			("neogranel, 5 eixos, mudou mais do que o app aceita", {"linhas": um_errado}),
			("não tem os mesmos tipos de carga e eixos", {"linhas": certa[:-1]}),
			("não entendeu quando o ato entra em vigor", {"linhas": certa, "vigencia": "quando a Diretoria decidir"}),
			("ainda está sem o texto no ANTTlegis", {"linhas": certa, "publicado": ""}),
		):
			with self.subTest(motivo):
				self.no_anttlegis()
				self.publicar(1, "2027-02-10", **{k: v for k, v in dados.items() if k != "publicado"})
				if "publicado" in dados:
					with patch(f"{__name__}.pagina", lambda a: b"<p>sendo processado</p>"):
						self.ler()
				else:
					self.ler()
				self.assertEqual(self.ler(0), self.DE_ANTES)
				self.assertIn(motivo, self.alerta())

	def test_a_tabela_cadastrada_diferente_da_antt_avisa(self):
		frappe.db.set_value("Coeficiente do Piso", {"parent": piso.vigente("2026-10-01"), "tipo_carga": "Neogranel", "eixos": 5}, "ccd", 9.9)
		self.assertEqual(self.ler(), self.DE_ANTES)
		self.assertIn("Portaria SUROC 22/2026: o ANTTlegis não bate com a Tabela do Piso cadastrada", self.alerta())

	def test_a_conta_que_nao_bate_desfaz_a_tabela(self):
		self.publicar(1, "2027-02-10", coeficientes(piso.RESOLUCAO_6097, ccd=1.03))
		with patch.object(piso, "calcular", lambda *a: frappe._dict(piso=1.0)):
			self.assertEqual(self.ler(), self.DE_ANTES)
		self.assertIn("a conta do piso não bate", self.alerta())

	def test_lista_vazia_ou_quebrada_avisa(self):
		with patch(f"{__name__}.lista", lambda atos: b"<html>Em manuten\xe7\xe3o</html>"):
			self.ler()
		self.assertIn("a lista de atos veio vazia", self.alerta())


class TestOutrasFontes(NoAnttlegis, IntegrationTestCase):
	def setUp(self):
		self.no_anttlegis()

	def test_a_estadia_lembra_a_equipe_todo_mes(self):
		fontes.carga_inicial()  # o migrate
		self.ler(1, ESTADIA)
		self.assertEqual(self.alerta(), "")
		frappe.db.set_value("Fonte Oficial", ESTADIA.nome, "creation", add_to_date(None, days=-31))
		self.ler(1, ESTADIA)
		self.assertIn("veja se o valor por tonelada e hora mudou", self.alerta())
		fontes.ja_vi(ESTADIA.nome)
		self.assertEqual(self.alerta(), "")

	def test_versao_nova_dos_pontos_de_cep_avisa(self):
		frappe.db.set_single_value("Fonte dos Pontos", "versao", "v0.5.0")
		self.ler(1, PONTOS)
		self.assertEqual(self.alerta(), "")
		self.release = self.release.replace("v0.5.0", "v0.6.0").replace("2026-09", "2027-03")
		self.ler(1, PONTOS)
		self.assertIn("o Ipea publicou a versão v0.6.0 dos pontos de CEP em 15/03/2027", self.alerta())


class TestFreteFechado(NoAnttlegis, ComContrato):
	def test_o_piso_que_vale_sozinho_pausa_a_carga_aberta_e_nao_mexe_no_frete_fechado(self):
		self.no_anttlegis()
		hoje = str(getdate())
		de_hoje = piso.calcular("Carga Geral", 3, 780).piso
		fechado = self.aceitar(self.imediato(valor=de_hoje), valor=de_hoje)["name"]
		aberta = self.publicar(valor=de_hoje)["name"]
		antes = frappe.db.get_value("Frete", fechado, ["piso", "tabela_do_piso", "valor", "situacao"])

		self.atos.insert(0, ato(1, hoje, coeficientes(piso.PORTARIA_22, ccd=1.05)))
		self.ler()
		self.assertIn(f"piso novo a partir de {formatos.data(hoje)}", self.alerta())
		carga.recalcular_pisos()  # o worker, que aqui não roda

		self.assertEqual(frappe.db.get_value("Frete", fechado, ["piso", "tabela_do_piso", "valor", "situacao"]), antes)
		self.assertEqual(self.situacao("Carga", aberta), "Pausada")
