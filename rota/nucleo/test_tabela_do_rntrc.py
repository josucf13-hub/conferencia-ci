"""Tabela do RNTRC no Desk (#54, decisão de 24/12/2026): o CSV de dados abertos da ANTT entra em segundo plano, em
lote, e só substitui a tabela anterior depois de validado inteiro.

Os arquivos são fictícios e seguem o formato conferido em 17/12/2026 (pesquisa validacao-rntrc-cnh, seção 3.1):
separador ";", latin1, CPF do TAC mascarado. O arquivo real da ANTT não foi usado.
"""

import os
import time
from io import BytesIO
from unittest.mock import patch

import frappe
from frappe.core.api.file import get_max_file_size
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import FrappeAPITestCase, make_request

from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc

COLUNAS = (
	"nome_transportador", "numero_rntrc", "data_primeiro_cadastro", "situacao_rntrc", "cpfcnpjtransportador",
	"categoria_transportador", "cep", "municipio", "uf", "equiparado", "data_situacao_rntrc",
)  # fmt: skip


def linha(rntrc, documento, situacao="ATIVO", categoria="ETC", nome="JOSÉ DA ESTRADA TRANSPORTES LTDA"):
	return {
		"nome_transportador": nome, "numero_rntrc": rntrc, "data_primeiro_cadastro": "15/03/2011",
		"situacao_rntrc": situacao, "cpfcnpjtransportador": documento, "categoria_transportador": categoria,
		"cep": "70000-000", "municipio": "BRASÍLIA", "uf": "DF", "equiparado": "NÃO", "data_situacao_rntrc": "02/10/2026",
	}  # fmt: skip


def csv(linhas, colunas=COLUNAS):
	texto = ";".join(colunas) + "\r\n" + "".join(";".join(l[c] for c in colunas) + "\r\n" for l in linhas)
	return texto.encode("latin-1")


EXEMPLO = [
	linha("01234567", "11.222.333/0001-81"),
	linha("7654321", "515.***.***-72", situacao="PENDENTE", categoria="TAC", nome="ZÉ DA ESTRADA"),
]


class TestTabelaDoRNTRC(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.limpar()

	def tearDown(self):
		frappe.db.rollback()
		self.limpar()

	def limpar(self):
		frappe.db.sql("truncate table `tabRNTRC da ANTT`")
		frappe.db.delete("File", {"attached_to_doctype": "Tabela do RNTRC"})
		frappe.db.delete("Singles", {"doctype": "Tabela do RNTRC"})
		frappe.db.commit()  # nosemgrep

	def enviar(self, conteudo, nome="transportadores_rntrc_10_2026.csv"):
		"""Como o Desk: o CSV anexado no campo da Tabela do RNTRC, depois o botão Atualizar."""
		arquivo = frappe.get_doc({
			"doctype": "File", "file_name": nome, "content": conteudo, "is_private": 1,
			"attached_to_doctype": "Tabela do RNTRC", "attached_to_name": "Tabela do RNTRC", "attached_to_field": "arquivo",
		}).insert()  # fmt: skip
		tabela = frappe.get_single("Tabela do RNTRC")
		tabela.arquivo = arquivo.file_url
		tabela.save()
		frappe.db.commit()  # nosemgrep
		tabela_do_rntrc.atualizar()
		return arquivo, frappe.get_single("Tabela do RNTRC")

	def test_csv_da_antt_entra_e_mostra_mes_quem_enviou_e_linhas(self):
		arquivo, tabela = self.enviar(csv(EXEMPLO))

		self.assertEqual(tabela.situacao, "Carregada", tabela.motivo)
		self.assertEqual((tabela.mes, tabela.linhas, tabela.enviado_por), ("10/2026", 2, "Administrator"))
		self.assertTrue(tabela.carregada_em)
		self.assertEqual(
			tabela_do_rntrc.consultar("01234567"),
			{"documento": "11.222.333/0001-81", "situacao": "ATIVO", "categoria": "ETC", "equiparado": "NÃO"},
		)
		self.assertEqual(tabela_do_rntrc.consultar("07654321").documento, "515.***.***-72")
		self.assertIsNone(tabela_do_rntrc.consultar("99999999"))
		self.assertEqual(tabela_do_rntrc.do_cnpj("11222333000181"), "01234567")  # a pessoa não digita o RNTRC
		self.assertIsNone(tabela_do_rntrc.do_cnpj("99888777000166"))

	def test_dois_rntrc_do_mesmo_cnpj_ou_um_parado_a_pessoa_diz_qual(self):
		cnpj = "11.222.333/0001-81"
		for linhas in ([linha("01234567", cnpj), linha("01234568", cnpj)], [linha("01234567", cnpj, situacao="VENCIDO")]):
			with self.subTest(len(linhas)):
				frappe.db.commit()  # nosemgrep  # o truncate não aceita gravação pendente
				self.limpar()
				self.enviar(csv(linhas))
				self.assertIsNone(tabela_do_rntrc.do_cnpj("11222333000181"))

	def test_guarda_so_o_que_o_app_usa_e_apaga_o_arquivo_enviado(self):
		arquivo, tabela = self.enviar(csv(EXEMPLO))

		colunas = set(frappe.db.get_table_columns("RNTRC da ANTT"))
		self.assertFalse(colunas & {"nome_transportador", "cep", "municipio", "uf", "nome", "endereco"})
		self.assertFalse(frappe.db.exists("File", arquivo.name))
		self.assertFalse(os.path.exists(arquivo.get_full_path()))
		self.assertFalse(tabela.arquivo)

	# --- a tabela anterior só sai depois de validar a nova inteira ---

	def assert_anterior_vale(self, tabela, motivo):
		self.assertEqual(tabela.situacao, "Falhou")
		self.assertIn(motivo, tabela.motivo)
		self.assertEqual((tabela.mes, tabela.linhas), ("10/2026", 2))  # a tabela em uso não mudou
		self.assertEqual(tabela_do_rntrc.consultar("01234567").documento, "11.222.333/0001-81")
		self.assertEqual(frappe.db.count("RNTRC da ANTT"), 2)
		self.assertFalse(frappe.db.get_all("File", {"attached_to_doctype": "Tabela do RNTRC"}))

	def test_arquivo_com_coluna_faltando_nao_apaga_a_tabela_anterior(self):
		self.enviar(csv(EXEMPLO))

		sem_situacao = tuple(c for c in COLUNAS if c != "situacao_rntrc")
		_, tabela = self.enviar(csv([linha("11111111", "99.888.777/0001-61")], sem_situacao), "transportadores_rntrc_11_2026.csv")

		self.assert_anterior_vale(tabela, "Faltam colunas no arquivo: situacao_rntrc")
		self.assertIsNone(tabela_do_rntrc.consultar("11111111"))

	def test_arquivo_vazio_ou_so_com_cabecalho_e_recusado(self):
		self.enviar(csv(EXEMPLO))

		# O Frappe não guarda anexo de 0 byte: o "vazio" que chega é uma linha em branco.
		self.assert_anterior_vale(self.enviar(b"\r\n", "transportadores_rntrc_11_2026.csv")[1], "O arquivo está vazio")
		self.assert_anterior_vale(self.enviar(csv([]), "transportadores_rntrc_11_2026.csv")[1], "nenhuma linha")

	def test_linha_quebrada_no_fim_recusa_o_arquivo_inteiro(self):
		self.enviar(csv(EXEMPLO))
		boas = [linha(f"{n:08d}", "99.888.777/0001-61") for n in range(1, 12001)]  # passa de dois lotes
		quebrado = csv(boas) + b"SEM COLUNAS;123\r\n"

		_, tabela = self.enviar(quebrado, "transportadores_rntrc_11_2026.csv")

		self.assert_anterior_vale(tabela, "A linha 12002 tem 2 colunas")
		self.assertIsNone(tabela_do_rntrc.consultar("00000001"))
		self.assertFalse(frappe.db.sql("show tables like 'tabRNTRC da ANTT nova'"))

	def test_so_a_equipe_da_plataforma_atualiza(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			tabela_do_rntrc.atualizar()

	def test_atualizar_poe_a_importacao_na_fila_long(self):
		self.enviar(csv(EXEMPLO))
		arquivo = frappe.get_doc({
			"doctype": "File", "file_name": "transportadores_rntrc_11_2026.csv", "content": csv(EXEMPLO), "is_private": 1,
			"attached_to_doctype": "Tabela do RNTRC", "attached_to_name": "Tabela do RNTRC",
		}).insert()  # fmt: skip
		self.addCleanup(lambda: os.path.exists(arquivo.get_full_path()) and os.remove(arquivo.get_full_path()))
		frappe.db.set_single_value("Tabela do RNTRC", "arquivo", arquivo.file_url)

		with patch("frappe.enqueue") as enqueue:
			tabela_do_rntrc.atualizar()

		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertEqual(enqueue.call_args.kwargs["arquivo"], arquivo.file_url)
		self.assertEqual(frappe.get_single("Tabela do RNTRC").situacao, "Na fila")

	def test_volume_de_200_mil_linhas(self):
		"""O arquivo de outubro de 2026 tem cerca de 1,2 milhão de linhas; aqui 200 mil, com o tempo no log do teste."""
		self.enviar(csv(EXEMPLO))
		nomes = ("TRANSPORTES RODOVIARIOS SANTA LUZIA LTDA", "JOÃO PEREIRA DOS SANTOS", "LOG CARGAS E MUDANÇAS EIRELI")
		linhas = [
			linha(f"{n:08d}", f"{n % 1000:03d}.***.***-{n % 100:02d}" if n % 3 else f"{n:08d}0001{n % 100:02d}",
				situacao=("ATIVO", "PENDENTE")[n % 4 == 0], categoria=("TAC", "ETC", "CTC")[n % 3], nome=nomes[n % 3])
			for n in range(1, 200_001)
		]  # fmt: skip
		conteudo = csv(linhas)

		inicio = time.monotonic()
		_, tabela = self.enviar(conteudo, "transportadores_rntrc_11_2026.csv")
		segundos = time.monotonic() - inicio

		print(f"\n200.000 linhas, {len(conteudo) / 200_000:.0f} bytes por linha: {segundos:.1f} s")
		self.assertEqual((tabela.situacao, tabela.linhas, tabela.mes), ("Carregada", 200_000, "11/2026"), tabela.motivo)
		self.assertEqual(frappe.db.count("RNTRC da ANTT"), 200_000)
		self.assertEqual(tabela_do_rntrc.consultar("00000003").categoria, "TAC")
		self.assertLess(segundos, 120)


class TestEnvioPeloDesk(FrappeAPITestCase):
	"""O Desk manda o CSV da Tabela do RNTRC em partes de 20 MB (tabela_do_rntrc.js) para o `anexar`, que junta até
	300 MB só para a equipe e grava privado. Os outros envios continuam com os 25 MB do Frappe (pendência 54c)."""

	PARTE = 20 * 1024 * 1024
	GRANDE = csv(EXEMPLO) + b"x" * (26 * 1024 * 1024)  # passa dos 25 MB do Frappe

	def enviar(self, conteudo, metodo="rota.nucleo.doctype.tabela_do_rntrc.tabela_do_rntrc.anexar"):
		partes = range(0, len(conteudo), self.PARTE)
		for indice, inicio in enumerate(partes):
			dados = {
				"file": (BytesIO(conteudo[inicio:inicio + self.PARTE]), "transportadores_rntrc_10_2026.csv"),
				"is_private": "0", "folder": "Home", "total_file_size": str(len(conteudo)),
				"chunk_index": str(indice), "total_chunk_count": str(len(partes)), "chunk_byte_offset": str(inicio),
				"doctype": "Tabela do RNTRC", "docname": "Tabela do RNTRC", "fieldname": "arquivo", "sid": self.sid,
			}  # fmt: skip
			if metodo:
				dados["method"] = metodo
			resposta = make_request(self.TEST_CLIENT.post, (self.method("upload_file"),), {"data": dados})
			if resposta.status_code != 200:
				break
		return resposta

	def test_csv_maior_que_25_mb_entra_em_partes_pelo_desk_e_fica_privado(self):
		resposta = self.enviar(self.GRANDE)
		self.assertEqual(resposta.status_code, 200, resposta.text[:300])

		frappe.db.rollback()  # o envio gravou noutra conexão
		arquivo = frappe.get_doc("File", resposta.json["message"]["name"])
		self.addCleanup(lambda: (arquivo.delete(ignore_permissions=True), frappe.db.commit()))  # nosemgrep
		self.assertEqual(
			(arquivo.file_size, arquivo.is_private, arquivo.attached_to_doctype, arquivo.attached_to_field),
			(len(self.GRANDE), 1, "Tabela do RNTRC", "arquivo"),
		)  # fmt: skip

	def test_os_300_mb_nao_valem_para_outro_envio_nem_para_quem_nao_e_da_equipe(self):
		self.assertEqual(get_max_file_size(), 25 * 1024 * 1024)  # System Settings sem ajuste

		resposta = self.enviar(self.GRANDE, metodo=None)  # o upload_file comum do Frappe
		self.assertEqual(resposta.status_code, 417)
		self.assertIn("File size exceeded", resposta.text)

		usuario = frappe.get_doc({"doctype": "User", "email": f"rntrc-{frappe.generate_hash(length=6)}@exemplo.com", "first_name": "Fora"})
		usuario.insert(ignore_permissions=True)
		self.addCleanup(lambda: (frappe.delete_doc("User", usuario.name, force=True), frappe.db.commit()))  # nosemgrep
		frappe.set_user(usuario.name)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.local.uploaded_file, frappe.local.uploaded_filename = csv(EXEMPLO), "transportadores_rntrc_10_2026.csv"
		with self.assertRaises(frappe.PermissionError):
			tabela_do_rntrc.anexar()

	def test_anexo_publico_e_recusado(self):
		arquivo = frappe.get_doc({
			"doctype": "File", "file_name": "transportadores_rntrc_10_2026.csv", "content": csv(EXEMPLO), "is_private": 0,
			"attached_to_doctype": "Tabela do RNTRC", "attached_to_name": "Tabela do RNTRC", "attached_to_field": "arquivo",
		}).insert()  # fmt: skip
		self.addCleanup(frappe.db.rollback)
		tabela = frappe.get_single("Tabela do RNTRC")
		tabela.arquivo = arquivo.file_url
		with self.assertRaisesRegex(frappe.ValidationError, "privado"):
			tabela.save()
