"""Bancos e NCM vindos do Banco Central e do Siscomex: a carga sem internet, o que muda e o que sai."""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from rota.nucleo import fontes, listas

CABECALHO = "ISPB,Nome_Reduzido,Número_Código,Participa_da_Compe,Acesso_Principal,Nome_Extenso,Início_da_Operação"


def csv_de(*linhas):
	return "\ufeff" + "\r\n".join([CABECALHO, *linhas])


class TestListas(IntegrationTestCase):
	def setUp(self):
		for doctype in ("Fonte Oficial", "Banco", "NCM"):
			frappe.db.delete(doctype)

	def test_instala_sem_internet_com_a_copia_do_app(self):
		with patch.object(fontes.requests, "get", side_effect=AssertionError("foi à internet")):
			fontes.carga_inicial()
		# Conferido no arquivo do Banco Central e no do Siscomex de 31/12/2026.
		self.assertEqual(frappe.db.count("Banco"), 463)
		self.assertEqual(frappe.db.get_value("Banco", "001", ["nome", "ativo"]), ("Banco do Brasil S.A.", 1))
		self.assertEqual(frappe.db.count("NCM"), 10516)
		soja = frappe.get_doc("NCM", "12019000")
		self.assertEqual((soja.descricao, str(soja.inicio), soja.fim), ("Soja, mesmo triturada > Outras", "2022-04-01", None))
		quando = frappe.db.get_value("Fonte Oficial", "NCM", "mudou_em")
		fontes.carga_inicial()
		self.assertEqual(frappe.db.get_value("Fonte Oficial", "NCM", "mudou_em"), quando)

	def test_quem_sai_da_lista_fica_inativo_e_quem_volta_tambem(self):
		linhas = {f"{n:03}": {"nome": f"Banco {n}", "ispb": f"{n:08}"} for n in range(1, 21)}
		self.assertEqual(listas.sincronizar("Banco", linhas), "20 entraram")
		self.assertEqual(listas.sincronizar("Banco", linhas), "")
		sem_o_sete = {c: v for c, v in linhas.items() if c != "007"} | {"008": {"nome": "Outro nome", "ispb": "00000008"}}
		self.assertEqual(listas.sincronizar("Banco", sem_o_sete), "1 mudou: 008\n1 saiu: 007")
		self.assertEqual(frappe.db.get_value("Banco", "007", ["nome", "ativo"]), ("Banco 7", 0))
		self.assertEqual(frappe.db.get_value("Banco", "008", "nome"), "Outro nome")
		self.assertNotIn(["007", "Banco 7"], listas.bancos())
		self.assertEqual(listas.sincronizar("Banco", linhas), "2 mudaram: 007, 008")
		self.assertEqual(frappe.db.get_value("Banco", "007", "ativo"), 1)

	def test_queda_grande_nao_troca_a_lista(self):
		linhas = {f"{n:03}": {"nome": f"Banco {n}", "ispb": f"{n:08}"} for n in range(1, 21)}
		listas.sincronizar("Banco", linhas)
		with self.assertRaisesRegex(fontes.NaoServe, "de 20 para 17"):
			listas.sincronizar("Banco", dict(list(linhas.items())[:17]))
		self.assertEqual(frappe.db.count("Banco", {"ativo": 1}), 20)

	def test_arquivo_de_bancos_com_outra_cara_e_recusado(self):
		bom = '00000000,BCO DO BRASIL S.A.,001,Sim,RSFN,Banco do Brasil S.A.,22/04/2002'
		with patch.object(listas, "MINIMO_DE_BANCOS", 1):
			self.assertEqual(listas.ler_bancos(csv_de(bom, "00038121,Selic,n/a,Não,RSFN,Selic,22/04/2002").encode()), {
				"001": {"nome": "Banco do Brasil S.A.", "ispb": "00000000"}
			})  # fmt: skip
			for texto in ("<html>em manutenção</html>", csv_de(bom).replace("Nome_Extenso", "Nome"), csv_de(bom + ",a mais")):
				self.assertRaises(fontes.NaoServe, listas.ler_bancos, texto.encode())
		self.assertRaises(fontes.NaoServe, listas.ler_bancos, csv_de(bom).encode())  # um banco só

	def test_ncm_junta_a_descricao_de_cima_e_recusa_o_que_nao_entende(self):
		def arquivo(*itens):
			return json.dumps({"Nomenclaturas": [
				{"Codigo": c, "Descricao": d, "Data_Inicio": "01/04/2022", "Data_Fim": fim} for c, d, fim in itens
			]}).encode()  # fmt: skip

		itens = [
			("01.05", "Galos e galinhas, da espécie <i>Gallus domesticus</i>, vivos.", "31/12/9999"), ("0105.1", "- De peso baixo:", "31/12/9999"),
			("0105.11", "-- Aves", "31/12/9999"), ("0105.11.10", "De linhas puras", "30/06/2027"),
		]  # fmt: skip
		with patch.object(listas, "MINIMO_DE_NCM", 1):
			lido = listas.ler_ncm(arquivo(*itens))
			self.assertEqual(lido, {"01051110": {
				"descricao": "Galos e galinhas, da espécie Gallus domesticus, vivos > De peso baixo > Aves > De linhas puras",
				"inicio": "2022-04-01", "fim": "2027-06-30",
			}})  # fmt: skip
			self.assertRaises(ValueError, listas.ler_ncm, b"<html>")
			self.assertRaises(KeyError, listas.ler_ncm, b'{"Itens": []}')
		self.assertRaises(fontes.NaoServe, listas.ler_ncm, arquivo(*itens))

	def test_busca_o_ncm_por_palavra_sem_acento_e_por_numero(self):
		fontes.carga_inicial()
		self.assertIn("12019000", [x["codigo"] for x in listas.buscar_ncm("soja")])
		self.assertIn("10063021", [x["codigo"] for x in listas.buscar_ncm("arroz polido")])
		self.assertEqual([x["codigo"] for x in listas.buscar_ncm("1201.90.00")], ["12019000"])
		self.assertEqual(listas.buscar_ncm("a%"), [])
		self.assertLessEqual(len(listas.buscar_ncm("outros")), 8)
		frappe.db.set_value("NCM", "12019000", "ativo", 0)
		self.assertNotIn("12019000", [x["codigo"] for x in listas.buscar_ncm("soja")])

	def test_cidade_nova_no_ibge_so_avisa(self):
		do_ibge = [
			{"municipio-id": int(c), "municipio-nome": nome[:-5], "UF-sigla": nome[-3:-1]} for c, nome in listas.municipios.todos().items()
		]
		self.assertEqual(len(do_ibge), 5571)
		self.assertEqual(listas.comparar_cidades(listas.ler_cidades(json.dumps(do_ibge).encode())), "")
		do_ibge.append({"municipio-id": 5300999, "municipio-nome": "Cidade Nova Fictícia", "UF-sigla": "DF"})
		self.assertIn("5300999 Cidade Nova Fictícia (DF)", listas.comparar_cidades(listas.ler_cidades(json.dumps(do_ibge).encode())))
		self.assertRaises(fontes.NaoServe, listas.ler_cidades, json.dumps(do_ibge[:100]).encode())

	def test_o_nome_da_carga_acha_o_capitulo_certo_e_nunca_um_codigo_sem_relacao(self):
		fontes.carga_inicial()
		capitulos = {
			"sal": "25", "arroz tipo 1 saco 50kg": "10", "cimento cp ii 50kg": "25", "leite uht integral": "04", "Milho em Grãos": "10",
			"soja": "12", "oleo de soja": "15", "cafe torrado": "09", "saco 5000 kg de farinha de trigo": "11",
		}  # fmt: skip
		for carga, capitulo in capitulos.items():
			with self.subTest(carga):
				self.assertEqual({x["codigo"][:2] for x in listas.buscar_ncm(carga)[:3]}, {capitulo})
		self.assertEqual({x["codigo"][:4] for x in listas.buscar_ncm("sal")}, {"2501"})
		# A tabela oficial não tem a palavra ração: diz "Preparações do tipo utilizado na alimentação de animais" (2309).
		for nada in ("racao para gado", "PRODUTO DO OCR SIMULADO", "saco 50kg", "50 kg"):
			self.assertEqual(listas.buscar_ncm(nada), [], nada)
