"""O que falta para a Produção fora do código (#127): as linhas do Frete na lista da Visão geral e o menu do Desk.

MariaDB de verdade. O RIPD, o contador e os textos do advogado travam o Frete em Produção; o resto só avisa.
"""

import frappe
from frappe.tests import IntegrationTestCase

from rota.emissor import visao_geral
from rota.frete import filas, papel
from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import bloqueios
from rota.nucleo.test_parecer import no_ambiente, registrar

TRAVAM = {"RIPD do Frete:": "RIPD do Frete", "Contador:": "Contador no Frete", "Textos do Frete:": "Textos do advogado no Frete"}
SO_AVISAM = ("Lojas:", "Carga dividida:")
LINHAS = (*TRAVAM, *SO_AVISAM)


def da_lista():
	return {p["item"]: p["trava"] for p in visao_geral.o_que_falta()}


def achadas():
	return {fragmento: [i for i in da_lista() if i.startswith(fragmento)] for fragmento in LINHAS}


class TestOQueFalta(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
		frappe.set_user("Administrator")

	def test_as_linhas_do_frete_aparecem_na_lista_da_visao_geral(self):
		for fragmento, itens in achadas().items():
			self.assertEqual(len(itens), 1, fragmento)
			self.assertEqual(da_lista()[itens[0]], "Frete" if fragmento in TRAVAM else "")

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

	def travando(self, ambiente, **chaves):
		config = frappe.get_doc(adaptadores.CONFIG).update({"frete_ligado": 1, "produtor_rural_ligado": 1, **chaves})
		return [p["item"] for p in bloqueios(config, ambiente)]

	def test_o_frete_so_liga_em_producao_com_os_tres_pareceres(self):
		for fragmento, funcao in TRAVAM.items():
			with self.subTest(funcao):
				self.assertTrue([i for i in self.travando("Produção") if i.startswith(fragmento)])
				registrar(funcao)
				self.assertEqual([i for i in self.travando("Produção") if i.startswith(fragmento)], [])
		self.assertEqual([i for i in self.travando("Produção") if i.startswith(SO_AVISAM)], [])

	def test_nao_segura_o_simulado_a_homologacao_nem_o_emissor_sozinho(self):
		for ambiente, chaves in (("Simulado", {}), ("Homologação", {}), ("Produção", {"frete_ligado": 0})):
			self.assertEqual([i for i in self.travando(ambiente, **chaves) if i.startswith(tuple(TRAVAM))], [], ambiente)

	def test_a_chave_gravada_no_banco_nao_abre_o_frete_em_producao(self):
		for ambiente, aberto in (("Simulado", True), ("Homologação", True), ("Produção", False)):
			no_ambiente(ambiente, frete_ligado=1)
			self.assertEqual(papel.ligado(), aberto, ambiente)
		for funcao in TRAVAM.values():
			self.assertFalse(papel.ligado())
			registrar(funcao)
		self.assertTrue(papel.ligado())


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
