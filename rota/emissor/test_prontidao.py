"""Posso emitir? A resposta do Início, de Eu e do menu contra o que a emissão cobra de verdade, no Simulado."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, today

from rota.emissor import emissao, liberacao, prontidao, tributos
from rota.emissor.test_empresa import ComEmpresa
from rota.emissor.test_paa import ComPAA
from rota.nucleo import cadastro, vinculo_paa
from rota.tests.certificados import CONFIG


class TestProntidao(ComPAA):
	def setUp(self):
		super().setUp()
		self.liberar(liberacao.LIBERADO)

	def liberar(self, situacao):
		self.gravar("Emitente", self.emitente().name, {"liberacao_cte": situacao, "liberacao_uf": "GO"})

	def gravar(self, doctype, nome, valores):
		frappe.db.set_value(doctype, nome, valores)
		frappe.db.commit()  # nosemgrep

	def posso(self, ator=None):
		return self.como(ator or self.eu, prontidao.posso_emitir)

	def test_quem_emite_de_verdade_pode_e_este_e_o_aparelho(self):
		lida = self.posso()
		self.assertEqual((lida["pode"], lida["falta"]), (True, []))
		self.assertEqual(lida["aparelho"], self.eu.navegador.publica())
		self.assertEqual(lida["emitente"]["cnpj"], self.emitente().cnpj)
		self.assertTrue(lida["certificado"]["em_dia"])
		self.assertEqual(self.emitir_e_processar(self.nova_nota()).situacao, "Autorizada")

	def test_o_certificado_vencido_hoje_falta_mesmo_antes_da_conferencia_diaria(self):
		self.gravar("Certificado", self.emitente().certificado, {"validade": add_days(today(), -1)})
		frappe.clear_messages()  # o que sobrou de outro teste na mesma conexão
		lida = self.posso()
		self.assertEqual((lida["pode"], lida["falta"]), (False, ["certificado"]))
		self.assertEqual((lida["certificado"]["situacao"], lida["certificado"]["em_dia"]), ("Vencido", False))
		self.assertIsNone(lida["liberacao"])
		self.assertEqual(frappe.local.message_log, [])  # a pergunta não vira aviso na tela

	def test_diz_tudo_o_que_falta_na_ordem_em_que_se_resolve(self):
		emitente = self.emitente().name
		self.liberar(liberacao.NAO_LIBERADO)
		self.gravar("Emitente", emitente, {"suspenso": 1, "motivo_suspensao": "Suspeita de fraude", "inscricao_estadual": None})
		eu = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		self.gravar("Caminhoneiro", eu, {"rntrc": None})
		frappe.db.set_value("Veiculo", {"caminhoneiro": eu}, "tipo", "Reboque")
		frappe.db.commit()  # nosemgrep

		self.assertEqual(self.posso()["falta"], ["suspensao", "emitente", "estado", "rntrc", "caminhao"])

	def test_quem_tem_cpf_e_cnpj_emite_pelo_caminho_do_cadastro(self):
		# Quem foi autônomo e passou para o A1 fica com dois Emitentes. Corrigir o nome mexe no do CPF.
		cnpj = self.emitente().name
		pessoa = frappe.get_doc("Pessoa", {"cpf": self.eu.cpf})
		cpf = vinculo_paa.do_cpf(pessoa, criar=True).name
		frappe.db.commit()  # nosemgrep
		self.como(self.eu, cadastro.salvar_caminhoneiro, nome="ZE CORRIGIDO")
		nota = self.nova_nota(averbacao="")
		self.assertEqual(frappe.db.get_value("Nota", nota, "emitente"), cnpj)

		# Com o CT-e autorizado, o MDF-e é do mesmo Emitente, mesmo que a pessoa troque de caminho.
		self.assertEqual(self.emitir_e_processar(nota).situacao, "Só CT-e autorizado")
		self.gravar("Caminhoneiro", frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}), {"caminho": "CNTA"})
		self.como(self.eu, emissao.salvar, nota=nota, averbacao="1234567890")
		self.assertEqual(frappe.db.get_value("Nota", nota, "emitente"), cnpj)
		self.assertEqual(frappe.db.get_value("Nota", self.nova_nota(), "emitente"), cpf)

	def test_o_tac_cpf_pede_o_vinculo_e_nao_o_certificado(self):
		lida = self.posso(self.tac)
		self.assertEqual((lida["pode"], lida["caminho"], lida["certificado"]), (True, "CNTA", None))
		self.desfazer_vinculo()
		self.assertEqual(self.posso(self.tac)["falta"], ["vinculo"])

		frappe.db.set_value("Veiculo", {"placa": "PAA1D23"}, "tipo", "Reboque")
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.posso(self.tac)["falta"], ["vinculo", "caminhao"])
		self.gravar(CONFIG, CONFIG, {"paa_ativo": 0})
		lida = self.posso(self.tac)
		self.assertEqual((bool(lida["cnta_ativa"]), lida["falta"]), (False, ["caminhao"]))  # emite na Nota Fiscal Fácil: não falta vínculo

	def test_quem_acabou_de_entrar_ve_o_que_falta(self):
		novo = self.entrar()
		frappe.db.rollback()
		novo.usuario = frappe.db.get_value("Pessoa", {"cpf": novo.cpf}, "usuario")
		lida = self.posso(novo)
		self.assertEqual((lida["pode"], lida["falta"]), (False, ["certificado", "rntrc", "caminhao"]))
		self.assertTrue(lida["emite"])

	def test_quem_so_dirige_ou_so_le_como_contador_nao_emite(self):
		for papel in ("motorista", "contador"):
			with self.subTest(papel):
				novo = self.entrar()
				frappe.db.rollback()
				pessoa = frappe.db.get_value("Pessoa", {"cpf": novo.cpf}, ["name", "usuario"], as_dict=True)
				novo.usuario = pessoa.usuario
				if papel == "motorista":
					frappe.get_doc({"doctype": "Motorista", "nome": "Motorista Fictício", "cpf": novo.cpf, "pessoa": pessoa.name, "acesso": "Ativo", "caminhoneiro": frappe.db.get_value("Caminhoneiro", {}, "name")}).insert(ignore_mandatory=True)
				else:
					frappe.get_doc({"doctype": "Acesso do Contador", "cpf": novo.cpf, "pessoa": pessoa.name, "situacao": "Ativo"}).insert(ignore_mandatory=True)
				self.assertFalse(self.posso(novo)["emite"])

	def test_o_tac_cpf_sem_endereco_ainda_nao_pode_e_o_nome_do_cadastro_chega_ao_emitente(self):
		emitente = frappe.db.get_value("Emitente", {"cpf": self.tac.cpf})
		self.gravar("Emitente", emitente, {"logradouro": None})
		self.assertEqual(self.posso(self.tac)["falta"], ["emitente"])
		self.como(self.tac, cadastro.salvar_caminhoneiro, nome="ZE DO NOME NOVO")
		self.assertEqual(frappe.db.get_value("Emitente", emitente, "razao_social"), "ZE DO NOME NOVO")


class TestProntidaoDaEmpresa(ComEmpresa):
	def test_o_gestor_pode_com_o_rntrc_e_a_frota_da_empresa(self):
		gestor = self.gestor()
		emitente = frappe.db.get_value("Emitente", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": gestor.cpf})})
		frappe.db.set_value("Emitente", emitente, {"liberacao_cte": liberacao.LIBERADO, "liberacao_uf": "GO"})
		frappe.db.commit()  # nosemgrep

		lida = self.como(gestor, prontidao.posso_emitir)
		self.assertEqual((lida["pode"], lida["falta"], lida["da_empresa"]), (True, [], True))
		self.assertEqual(lida["nome"], "TRANSPORTADORA FICTICIA LTDA")

		self.assertFalse(lida["sem_icms"])  # do Simples
		frappe.db.set_value("Emitente", emitente, {"regime": "3", "uf": "GO"})
		frappe.db.commit()  # nosemgrep
		with patch.object(tributos, "_linha", return_value=None):  # a tabela que o contador ainda não preencheu
			lida = self.como(gestor, prontidao.posso_emitir)
		self.assertEqual((lida["pode"], lida["sem_icms"]), (True, True))
		with patch.object(tributos, "_linha", return_value={"cst": "00"}):
			self.assertFalse(self.como(gestor, prontidao.posso_emitir)["sem_icms"])

		frappe.db.set_value("Membro da Empresa", {"cpf": gestor.cpf}, "pode_emitir", 0)
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.como(gestor, prontidao.posso_emitir)["falta"], ["permissao"])
