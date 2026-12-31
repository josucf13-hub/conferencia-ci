"""O Parecer que libera uma função em Produção (#127), pelo Desk e pela API de verdade do Frappe.

O ambiente muda só dentro da transação, que é desfeita: nenhum adaptador de Produção é chamado e nada sai para a rede.
"""

import frappe
from frappe import client
from frappe.api import v1
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from rota.nucleo import app_nativo, papel_ativo, parecer
from rota.nucleo.adaptadores import CONFIG
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import bloqueios

CHAVES = {"prioridade_ligada": "Janela de prioridade", "varios_papeis_ligado": "Vários papéis"}
FALTA = "{}: em Produção, só com o parecer registrado"


def registrar(funcao, privado=1, **mudancas):
	"""A equipe, no formulário do Desk: o arquivo sobe antes, e o registro o leva."""
	arquivo = frappe.get_doc({"doctype": "File", "file_name": f"parecer-{frappe.generate_hash(length=6)}.txt", "content": "Parecer fictício.", "is_private": privado}).insert()
	dados = {"funcao": funcao, "quem_deu": "Advogada Fictícia, OAB 00000", "data": today(), "arquivo": arquivo.file_url, **mudancas}
	return frappe.get_doc({"doctype": "Parecer", **dados}).insert()


def no_ambiente(ambiente, **campos):
	"""Como já estava no banco, sem passar pelo formulário."""
	frappe.db.set_single_value(CONFIG, {"ambiente": ambiente, **campos})
	frappe.clear_document_cache(CONFIG, CONFIG)


def trava(config, ambiente):
	"""O que seguraria a passagem para o `ambiente`, em texto."""
	return " ".join(falta["item"] for falta in bloqueios(config, ambiente))


class NaTransacao(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_document_cache(CONFIG, CONFIG)

	def assertRecusa(self, texto, funcao, *args, erro=frappe.ValidationError, **dados):
		with self.assertRaises(erro) as recusa:
			funcao(*args, **dados)
		self.assertIn(texto, str(recusa.exception))


class TestRegistro(NaTransacao):
	def test_so_entra_com_arquivo_privado_e_data_que_ja_passou(self):
		self.assertRecusa("arquivo privado", registrar, "Termo da rede", privado=0)
		self.assertRecusa("arquivo privado", registrar, "Termo da rede", arquivo="/private/files/nao-existe.pdf")
		self.assertRecusa("não pode ser futura", registrar, "Termo da rede", data=add_days(today(), 1))
		self.assertFalse(parecer.registrado("Termo da rede"))

	def test_fica_na_trilha_nao_muda_nao_se_apaga_e_o_novo_vale_no_lugar(self):
		velho = registrar("Termo da rede")
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "Parecer registrado", "referencia_nome": velho.name}))
		velho.quem_deu = "Outra pessoa"
		self.assertRecusa("só aceita inclusão", velho.save)
		self.assertRecusa("não se apaga", frappe.delete_doc, "Parecer", velho.name)
		registrar("Termo da rede", quem_deu="Outro Advogado Fictício")
		self.assertTrue(parecer.registrado("Termo da rede"))
		self.assertFalse(parecer.registrado("Vários papéis"))

	def test_so_a_equipe_registra_e_le(self):
		self.assertEqual({(p.role, p.create, p.delete) for p in frappe.get_meta("Parecer").permissions}, {("System Manager", 1, 0)})
		nome = registrar("Termo da rede").name
		frappe.set_user("Guest")
		self.assertFalse(frappe.has_permission("Parecer", "create"))
		self.assertRaises(frappe.PermissionError, client.get, "Parecer", nome)


class TestChaves(NaTransacao):
	def test_em_producao_a_chave_nao_liga_por_formulario_nem_pela_api(self):
		"""O PUT do REST e o `frappe.client.set_value` salvam o documento, como o formulário."""
		for chave, funcao in CHAVES.items():
			with self.subTest(chave):
				no_ambiente("Produção", prioridade_ligada=0, varios_papeis_ligado=0)
				self.assertRecusa(FALTA.format(funcao), frappe.get_doc(CONFIG).update({chave: 1}).save)
				self.assertRecusa(FALTA.format(funcao), client.set_value, CONFIG, CONFIG, chave, 1)
				frappe.local.form_dict = frappe._dict(data=frappe.as_json({chave: 1}))
				self.assertRecusa(FALTA.format(funcao), v1.update_doc, CONFIG, CONFIG)
				self.assertFalse(frappe.db.get_single_value(CONFIG, chave))
				registrar(funcao)
				self.assertNotIn(funcao, trava(frappe.get_doc(CONFIG).update({chave: 1}), "Produção"))

	def test_passar_para_producao_com_a_chave_ligada_e_sem_registro_e_recusado(self):
		for chave, funcao in CHAVES.items():
			with self.subTest(chave):
				no_ambiente("Simulado", **{c: int(c == chave) for c in CHAVES})
				self.assertRecusa(FALTA.format(funcao), frappe.get_doc(CONFIG).update({"ambiente": "Produção"}).save)
				self.assertRecusa(FALTA.format(funcao), client.set_value, CONFIG, CONFIG, "ambiente", "Produção")

	def test_o_set_value_do_banco_grava_mas_a_funcao_continua_fechada(self):
		"""`frappe.db.set_value` e SQL não passam pelo `validate`: quem lê a chave confere o Parecer."""
		no_ambiente("Produção", frete_ligado=1, varios_papeis_ligado=1)
		self.assertFalse(papel_ativo.ligado())
		registrar("Vários papéis")
		self.assertTrue(papel_ativo.ligado())

	def test_no_simulado_e_na_homologacao_liga_livre_e_desligada_nao_trava(self):
		config = frappe.get_doc(CONFIG).update({"frete_ligado": 1, "prioridade_ligada": 1, "varios_papeis_ligado": 1})
		config.save()  # no Simulado
		self.assertTrue(papel_ativo.ligado())
		self.assertNotIn("parecer registrado", trava(config, "Homologação"))
		no_ambiente("Homologação")
		self.assertTrue(papel_ativo.ligado())
		config.update({"prioridade_ligada": 0, "varios_papeis_ligado": 0})
		self.assertNotIn("parecer registrado", trava(config, "Produção"))


class TestAppInstalado(NaTransacao):
	def test_sem_adaptador_do_celular_o_frete_liga_e_so_o_app_do_frete_fica_fechado(self):
		config = frappe.get_doc(CONFIG).update({"frete_ligado": 1})
		for ambiente in ("Homologação", "Produção"):
			with self.subTest(ambiente):
				self.assertNotIn("Notificação do celular", trava(config, ambiente))
				no_ambiente(ambiente)
				login = frappe._dict(client=app_nativo.CLIENTES["frete"], code_challenge="x", code_challenge_method="s256")
				self.assertRecusa("ainda não está aberto", app_nativo.conferir_login, login, erro=frappe.PermissionError)
				self.assertRecusa("ainda não está aberto", app_nativo.conferir_renovacao, login, erro=frappe.PermissionError)
				with self.assertRaises(frappe.PermissionError) as recusa:  # o app do Emissor só para na exigência de sempre
					app_nativo.conferir_login(frappe._dict(login, client=app_nativo.CLIENTES["nota"]))
				self.assertNotIn("ainda não está aberto", str(recusa.exception))
