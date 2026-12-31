"""O que falta para a Produção fora do código (#127): as linhas do Frete na lista da Visão geral e o menu do Desk.

MariaDB de verdade. Nenhuma linha nova trava a Produção: quem decide travar é o responsável pelo produto.
"""

import frappe
from frappe.tests import IntegrationTestCase

from rota.emissor import visao_geral
from rota.frete import filas
from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import bloqueios
from rota.nucleo.test_parecer import registrar

LINHAS = ("RIPD do Frete", "Contador:", "Lojas:", "Carga dividida:")


def da_lista():
	return {p["item"]: p["trava"] for p in visao_geral.o_que_falta()}


def achadas():
	return {fragmento: [i for i in da_lista() if i.startswith(fragmento)] for fragmento in LINHAS}


class TestOQueFalta(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")

	def test_as_linhas_do_frete_aparecem_na_lista_da_visao_geral_sem_travar(self):
		for fragmento, itens in achadas().items():
			self.assertEqual(len(itens), 1, fragmento)
			self.assertEqual(da_lista()[itens[0]], "")

	def test_a_carga_dividida_sai_da_lista_quando_ligada_e_as_outras_ficam(self):
		frappe.db.set_single_value("Parametros do Frete", "carga_dividida", 1)
		achou = achadas()
		# Ligada, o que cobra é o parecer (rota.frete.carga.pendencias, que trava); o aviso de "desligada" sai.
		self.assertEqual([i for i in achou["Carga dividida:"] if i.startswith("Carga dividida: desligada")], [])
		self.assertTrue(all(achou[f] for f in LINHAS if f != "Carga dividida:"))

	def test_com_o_parecer_da_carga_dividida_registrado_a_lista_nao_cobra_mais(self):
		self.assertEqual(len(achadas()["Carga dividida:"]), 1)
		registrar("Carga dividida")
		self.assertEqual(achadas()["Carga dividida:"], [])

	def test_nenhuma_das_linhas_novas_trava_a_producao(self):
		frappe.db.set_single_value(adaptadores.CONFIG, {"frete_ligado": 1, "produtor_rural_ligado": 1})
		config = frappe.get_doc(adaptadores.CONFIG)
		travando = [p["item"] for p in bloqueios(config, "Produção")]
		self.assertEqual([i for i in travando if i.startswith(LINHAS)], [])


class TestMenuELista(IntegrationTestCase):
	def test_so_as_filas_da_equipe_estao_no_grupo_das_filas_e_todas_estao(self):
		itens = frappe.get_doc("Sidebar", "Emissor").items
		grupo, atual = [], None
		for i in itens:
			if i.type == "Section Break":
				atual = i.label
			elif atual == "Frete: Filas da equipe":
				grupo.append(i.link_to)
		self.assertCountEqual(grupo, filas.FILAS)

	def test_o_cartao_recusa_fila_que_nao_existe_e_quem_nao_e_da_equipe(self):
		with self.assertRaises(frappe.ValidationError):
			filas.cartao({"fila": "Frete"})
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			filas.cartao({"fila": "Denuncia"})
		frappe.set_user("Administrator")

	def test_cada_fila_tem_o_par_de_cartoes_na_visao_geral(self):
		pagina = frappe.get_doc("Workspace", visao_geral.WORKSPACE)
		nos_cartoes = {c.number_card_name for c in pagina.number_cards}
		for doctype in filas.FILAS:
			for vencidos in (0, 1):
				achados = frappe.get_all("Number Card", {"method": "rota.frete.filas.cartao", "filters_json": ["like", f'%"{doctype}", "vencidos": {vencidos}}}']}, pluck="name")
				self.assertEqual(len(achados), 1, (doctype, vencidos))
				self.assertIn(achados[0], nos_cartoes)
