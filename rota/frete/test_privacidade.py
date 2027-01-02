"""O texto público da privacidade no Frete diz os prazos e os motivos que o código usa. Mudou o código, muda o texto."""

import frappe
from frappe.tests import UnitTestCase

from rota.frete import atribuicao, fiscalizacao, guarda, localizacao, recebedor
from rota.nucleo import avisos
from rota.nucleo.doctype.texto_legal import texto_legal


class TestPrazosDoTexto(UnitTestCase):
	def test_os_prazos_e_os_motivos_do_texto_sao_os_do_codigo(self):
		texto = " ".join(frappe.utils.strip_html(texto_legal.rascunho(texto_legal.DO_FRETE)["texto"]).split())
		self.assertEqual(localizacao.MESES_DA_CONSULTA, fiscalizacao.MESES)
		self.assertEqual(int(frappe.get_meta("Parametros do Frete").get_field("dias_dos_pontos").default), localizacao.DIAS)
		for frase in (
			f"{localizacao.DIAS} dias depois da entrega",
			f"{localizacao.MESES_DA_CONSULTA} meses",
			f"apagado depois de {atribuicao.DIAS_DA_RECUSA} dias",
			f"em {atribuicao.HORAS_PARA_RESPONDER} horas",
			f"{guarda.ANOS} anos",
			f"{guarda.DIAS_DO_EMAIL} dias depois",
			f"{avisos.DIAS} dias",
			f"{recebedor.HORAS_DO_LINK} horas",
			"saúde, descanso, documento ou outro",
		):
			with self.subTest(frase=frase):
				self.assertIn(frase, texto)
		self.assertEqual(atribuicao.MOTIVOS, ("Saúde", "Descanso", "Documento", "Outro"))
