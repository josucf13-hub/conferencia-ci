"""O contrato da costura entre o simulador e o mundo de fora (rota/nucleo/adaptadores.py).

O app inteiro se testa no Simulado. Se o adaptador de verdade pedir outros dados, os testes seguem verdes e quem quebra é a
Homologação. Aqui as duas pontas de cada integração são comparadas: os métodos que as duas têm pedem o mesmo, e o que só
o simulador tem está na lista, com quem usa.
"""

import inspect

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import adaptadores

# O que só o simulador tem, e quem usa: nada do caminho da pessoa pode depender disto, porque a Homologação não tem.
SO_DO_SIMULADOR = {
	("ocr", "mensagem"): "o próprio simulador e os testes montam a mensagem que o worker do OCR mandaria",
	("ocr", "guardada"): "os testes conferem que a foto saiu do bucket",
	("dfedistpaa", "vincular"): "os testes e a demonstração fazem de conta que a pessoa se vinculou no PES",
}


def publicos(classe):
	"""{nome: parâmetros} dos métodos que quem usa a integração pode chamar."""
	return {
		nome: [(p.name, p.kind, p.default) for p in list(inspect.signature(funcao).parameters.values())[1:]]
		for nome, funcao in inspect.getmembers(classe, inspect.isfunction)
		if not nome.startswith("_")
	}


class TestContratoDosAdaptadores(IntegrationTestCase):
	def test_toda_integracao_tem_uma_classe_que_abre_em_cada_ambiente(self):
		for integracao, por_ambiente in adaptadores.integracoes().items():
			with self.subTest(integracao=integracao):
				self.assertEqual(set(por_ambiente), set(adaptadores.AMBIENTES))
				for caminho in por_ambiente.values():
					self.assertTrue(inspect.isclass(frappe.get_attr(caminho)))

	def test_o_simulador_e_o_adaptador_de_verdade_pedem_os_mesmos_dados(self):
		for integracao, por_ambiente in adaptadores.integracoes().items():
			simulado = publicos(frappe.get_attr(por_ambiente["Simulado"]))
			for ambiente in ("Homologação", "Produção"):
				real = publicos(frappe.get_attr(por_ambiente[ambiente]))
				for metodo in simulado.keys() & real.keys():
					with self.subTest(integracao=integracao, ambiente=ambiente, metodo=metodo):
						self.assertEqual(simulado[metodo], real[metodo])

	def test_o_que_so_o_simulador_tem_esta_na_lista_com_quem_usa(self):
		achados = set()
		for integracao, por_ambiente in adaptadores.integracoes().items():
			simulado = publicos(frappe.get_attr(por_ambiente["Simulado"])).keys() - publicos(adaptadores.Simulador).keys()
			for ambiente in ("Homologação", "Produção"):
				real = publicos(frappe.get_attr(por_ambiente[ambiente]))
				achados |= {(integracao, metodo) for metodo in simulado - real.keys()}
		self.assertEqual(achados, set(SO_DO_SIMULADOR))
