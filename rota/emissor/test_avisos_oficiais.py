"""Os leitores das páginas que só avisam, com o HTML das páginas de 31/12/2026."""

import json

from frappe.tests import UnitTestCase

from rota.emissor import autorizadores, avisos_oficiais as avisos
from rota.nucleo import fontes


class TestAvisosOficiais(UnitTestCase):
	def test_nota_tecnica_do_cte_entra_e_a_do_bpe_fica_fora(self):
		pagina = (
			'<p><a href="x"><span class="tituloConteudo">Nota Técnica BP-e 2027.001 v1.00 - Publicada em 24/12/2026</span></a></p>'
			'<p><a href="y"><span class="tituloConteudo">Nota Técnica CT-e 2027.001 v1.00 - Publicada em\r\n 24/12/2026</span></a></p>'
			'<p><span class="tituloConteudo">Nota Técnica Conjunta BP-e e MDF-e 2026.001</span></p>'
		)
		self.assertEqual(
			avisos.NOTAS(pagina.encode()),
			["Nota Técnica CT-e 2027.001 v1.00 - Publicada em 24/12/2026", "Nota Técnica Conjunta BP-e e MDF-e 2026.001"],
		)

	def test_aviso_e_xsd_da_svrs_vem_com_a_data(self):
		pagina = (
			'<time class="conteudo-lista__item__datahora" datetime=" 23/12/2026"> 23/12/2026 </time> <h2 class="conteudo-lista__item__titulo">'
			' <a href="#" onclick="download(\'CTE\')">Schemas NT 2027.001</a> </h2>'
		)
		self.assertEqual(avisos.DA_SVRS(pagina.encode()), ["23/12/2026 Schemas NT 2027.001"])

	def test_informe_do_portal(self):
		pagina = '<a name="193"></a><p>30/12/2026 -\r\n     Publicado Ato Conjunto RFB/CGIBS nº 29</p>Foi publicado'
		self.assertEqual(avisos.INFORMES(pagina.encode()), ["30/12/2026 - Publicado Ato Conjunto RFB/CGIBS nº 29"])

	def test_pagina_sem_a_lista_e_recusada(self):
		for ler in (avisos.NOTAS, avisos.INFORMES, avisos.DA_SVRS, avisos.RAIZES):
			self.assertRaises(fontes.NaoServe, ler, "<p>Em manutenção</p>".encode())

	def test_arquivo_trocado_da_nfse_muda_a_leitura(self):
		itens = [
			{"@type": "File", "title": "anexo-i.xlsx", "modified": "2026-12-16T20:07:00+00:00"},
			{"@type": "Document", "title": "RTC", "modified": "2026-12-19T01:33:00+00:00"},
		]
		self.assertEqual(avisos.ler_nfse(json.dumps({"items": itens, "items_total": 2}).encode()), ["anexo-i.xlsx (2026-12-16)"])
		self.assertRaises(fontes.NaoServe, avisos.ler_nfse, json.dumps({"items": itens, "items_total": 3}).encode())

	def test_endereco_que_sumiu_da_pagina_oficial(self):
		usados = "https://mdfe-homologacao.svrs.rs.gov.br/ws/MDFeRecepcaoSinc/MDFeRecepcaoSinc.asmx https://mdfe.svrs.rs.gov.br/ws/{0}/{0}.asmx"
		pagina = f"<td>{usados.format('MDFeRecepcaoSinc').replace(' ', '</td><td>')}</td>"
		self.assertEqual(avisos.comparar_enderecos([autorizadores.MDFE], avisos.ler_enderecos(pagina.encode())), "")
		self.assertIn(
			"SVRS MDF-e: https://mdfe.svrs.rs.gov.br",
			avisos.comparar_enderecos([autorizadores.MDFE], avisos.ler_enderecos(pagina.replace("//mdfe.", "//mdfe2.").encode())),
		)

	def test_passo_a_passo_do_estado_muda_so_com_o_texto(self):
		um = avisos.ler_passo("<script>a=1</script><p>Credenciamento do CT-e</p>".encode())
		self.assertEqual(um, avisos.ler_passo("<script>a=2</script><div>Credenciamento  do CT-e</div>".encode()))
		self.assertNotEqual(um, avisos.ler_passo("<p>Credenciamento do CT-e pelo portal novo</p>".encode()))
		self.assertRaises(fontes.NaoServe, avisos.ler_passo, b"<p>Acesso negado</p>")

	def test_toda_fonte_tem_nome_unico_https_e_quem_olhe(self):
		todas = list(fontes.registro().values())
		self.assertEqual(len({f.nome for f in todas}), len(todas))
		for fonte in avisos.FONTES:
			self.assertIn(fonte.nome, fontes.registro())
			self.assertTrue(fonte.url.startswith("https://") and (fonte.ler or fonte.pedido), fonte.nome)
