"""O que segura o Frete em Produção (#127): as funções à espera de parecer e o aviso sem o app instalado.

O ambiente muda só dentro da transação, que é desfeita: nenhum adaptador de Produção é chamado.
"""

import frappe
from frappe import client

from rota.frete import cancelamento, carga, entidade, prioridade
from rota.frete.test_cancelamento import ComCancelamento
from rota.frete.test_entidade import ComEntidade
from rota.frete.test_motorista import ComMotorista
from rota.nucleo import avisos, parecer
from rota.nucleo.plano import valor
from rota.nucleo.test_parecer import FALTA, NaTransacao, no_ambiente, registrar, trava

PARAMETROS = "Parametros do Frete"


class TestCargaDividida(NaTransacao):
	def setUp(self):
		super().setUp()
		frappe.get_doc(PARAMETROS).save()  # como no site em uso: com os outros parâmetros gravados

	def tearDown(self):
		super().tearDown()
		frappe.clear_document_cache(PARAMETROS, PARAMETROS)

	def gravada(self, valor):
		frappe.db.set_single_value(PARAMETROS, "carga_dividida", valor)
		frappe.clear_document_cache(PARAMETROS, PARAMETROS)

	def test_em_producao_so_liga_com_o_parecer_por_todo_caminho(self):
		falta = FALTA.format("Carga dividida")
		self.gravada(0)
		no_ambiente("Produção")
		self.assertRecusa(falta, frappe.get_doc(PARAMETROS).update({"carga_dividida": 1}).save)
		self.assertRecusa(falta, client.set_value, PARAMETROS, PARAMETROS, "carga_dividida", 1)
		self.gravada(1)  # o set_value do banco e o SQL não passam pelo validate
		self.assertFalse(carga.dividida_ligada())
		registrar("Carga dividida")
		self.assertTrue(carga.dividida_ligada())
		frappe.get_doc(PARAMETROS).save()

	def test_ligada_no_simulado_segura_a_passagem_para_producao(self):
		frappe.get_doc(PARAMETROS).update({"carga_dividida": 1}).save()
		self.assertTrue(carga.dividida_ligada())
		config = frappe.get_doc("Configuracao do Emissor")
		self.assertIn(FALTA.format("Carga dividida"), trava(config, "Produção"))
		self.assertNotIn("Carga dividida", trava(config, "Homologação"))
		registrar("Carga dividida")
		self.assertNotIn("Carga dividida", trava(config, "Produção"))
		self.gravada(0)
		self.assertNotIn("Carga dividida", trava(config, "Produção"))

	def test_a_janela_de_prioridade_gravada_direto_no_banco_nao_abre(self):
		no_ambiente("Produção", prioridade_ligada=1)
		self.assertFalse(prioridade.ligada())
		no_ambiente("Homologação", prioridade_ligada=1)
		self.assertTrue(prioridade.ligada())
		no_ambiente("Produção")
		registrar("Janela de prioridade")
		self.assertTrue(prioridade.ligada())


class TestRedeDeEntidades(ComEntidade):
	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache("Configuracao do Emissor", "Configuracao do Emissor")
		super().tearDown()

	def test_o_termo_aceito_no_simulado_so_vale_em_producao_com_o_parecer(self):
		admin, nome = self.abaixo(self.admin, self.raiz)
		self.assertIn("cria_abaixo", self.como(admin, entidade.painel, nome))
		frappe.db.set_value("Entidade", nome, {"carteira_asaas": "carteira-ficticia", "repasse_revisado": 1})
		self.assertTrue(valor.recebe(frappe.get_doc("Entidade", nome)))
		no_ambiente("Produção")
		for funcao in parecer.DO_FRETE:  # sem eles, o Frete inteiro fica fechado
			registrar(funcao)
		self.assertEqual(set(self.como(admin, entidade.painel, nome)), {"entidade", "termo"})
		self.recusa("espera a aprovação do jurídico", admin, entidade.aceitar_termo, nome, entidade.TERMO_VERSAO)
		self.assertFalse(valor.recebe(frappe.get_doc("Entidade", nome)))
		registrar("Termo da rede")
		self.assertIn("cria_abaixo", self.como(admin, entidade.painel, nome))
		self.assertTrue(valor.recebe(frappe.get_doc("Entidade", nome)))

	def test_o_repasse_da_cadeia_da_cnta_so_sai_do_zero_com_o_parecer(self):
		frappe.db.set_value("Entidade", self.raiz, {"cnta": 1, "carteira_asaas": "carteira-ficticia", "repasse_revisado": 1})
		no_ambiente("Produção")
		raiz = frappe.get_doc("Entidade", self.raiz)
		self.assertRaisesRegex(frappe.ValidationError, "zero até o parecer", raiz.update({"percentual_repasse": 3}).save)
		frappe.db.set_value("Entidade", self.raiz, "percentual_repasse", 3)  # direto no banco: nada sai
		joao = frappe._dict(emitente=frappe.db.get_value("Emitente", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})}))
		self.assertEqual(valor.cadeia_de_repasse(joao), [])
		registrar("Repasse na cadeia da CNTA")
		self.assertEqual(valor.cadeia_de_repasse(joao), [{"walletId": "carteira-ficticia", "percentualValue": 3.0}])
		frappe.get_doc("Entidade", self.raiz).update({"percentual_repasse": 2}).save()


class TestSemOApp(ComMotorista, ComCancelamento):
	"""Quem entra pelo navegador, sem aparelho cadastrado e com todos os canais de "Viagem" desligados."""

	def setUp(self):
		super().setUp()
		frappe.db.delete("Aviso")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def calado(self, *atores):
		for ator in atores:
			for tipo in avisos.TIPOS:
				for canal in ("app", "celular", "email"):
					if tipo not in avisos.FIXOS:
						self.como(ator, avisos.escolher, tipo, canal, 0)
					else:
						self.assertRaises(frappe.ValidationError, self.como, ator, avisos.escolher, tipo, "email", 0)
		self.assertEqual(frappe.db.count("Celular do Aviso"), 0)
		frappe.db.delete("Aviso")
		self.limpar_emails()

	def assertChegou(self, ator, assunto):
		"""No e-mail e na tela Avisos."""
		self.assertIn(assunto, self.avisos_por_email(ator))
		self.assertIn(assunto, [a["assunto"] for a in self.como(ator, avisos.meus)["avisos"]])

	def test_a_troca_de_motorista_chega_a_quem_sai_e_a_quem_entra(self):
		ator, v = self.do_segundo()
		outra = self.motorista(self.eu)
		self.assumir(v, ator)
		self.calado(ator, outra, self.eu)
		self.atribuir(v, outra)
		self.assertChegou(ator, "A Viagem não é mais sua")
		self.assertChegou(outra, "Você tem uma Viagem para aceitar")

	def test_o_cancelamento_chega_ao_outro_lado(self):
		ator, v = self.do_segundo()
		self.assumir(v, ator)
		self.calado(ator, self.eu)
		self.como(self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada")
		for quem in (self.eu, ator):
			self.assertTrue([a for a in self.avisos_por_email(quem) if "cancel" in a.lower() or "não é mais sua" in a], self.avisos_por_email(quem))
			self.assertEqual(len(self.como(quem, avisos.meus)["avisos"]), len(set(self.avisos_por_email(quem))))
