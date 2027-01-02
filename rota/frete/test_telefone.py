"""O telefone entre as partes: só com o Frete fechado, só naquele Frete e com prazo para sumir."""

import frappe
from frappe.utils import add_days, now_datetime

from rota.frete import atribuicao, contratacao, telefone
from rota.frete.test_cancelamento import ComCancelamento
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_repasse import ComRepasse

FRETE = "Frete"


class ComTelefone:
	recusa = ComCancelamento.recusa

	def numeros(self, frete, ator):
		return {c["quem"]: c["telefone"] for c in self.como(ator, telefone.ver, frete)["contatos"]}

	def acabar(self, frete, dias, **campos):
		frappe.db.set_value(FRETE, frete, {"situacao": "Concluído", "concluido_em": add_days(now_datetime(), -dias), **campos})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit


class TestTelefone(ComTelefone, ComMotorista):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})}, "celular", "61999990001")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_antes_de_fechar_ninguem_ve(self):
		nome = self.publicar(modalidade="Candidatura")["name"]
		self.como(self.eu, contratacao.candidatar, nome, valor=PISO)
		self.assertNotIn("61999990001", frappe.as_json(self.como(self.empresa, contratacao.candidatos, nome)))
		convite = self.como(self.empresa, contratacao.convidar, self.publicar(modalidade="Convite", paradas=self.noutra_semana())["name"], self.eu.cpf)["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for ator in (self.empresa, self.eu):
			self.recusa("", ator, telefone.ver, nome, erro=frappe.PermissionError)  # a Carga não é um Frete
			self.recusa("Este Frete ainda não tem Viagem", ator, telefone.ver, convite)

	def test_fechado_cada_lado_ve_o_do_outro_e_mais_ninguem(self):
		frete = self.fechado()["frete"]
		self.assertEqual(self.numeros(frete, self.empresa), {"Caminhoneiro": "61999990001"})
		self.assertEqual(self.numeros(frete, self.eu), {"Empresa": None})
		self.assertTrue(self.como(self.empresa, telefone.ver, frete)["falta_o_meu"])
		self.recusa("com o DDD", self.empresa, telefone.informar, "3333-0000")
		self.recusa("", self.eu, telefone.informar, "(62) 3333-0000", erro=frappe.PermissionError)
		self.assertEqual(self.como(self.empresa, telefone.informar, "(62) 3333-0000"), {"telefone": "6233330000"})
		self.assertEqual(self.numeros(frete, self.eu), {"Empresa": "6233330000"})
		self.assertFalse(self.como(self.empresa, telefone.ver, frete)["falta_o_meu"])
		papel = {"empresa": self.empresa.empresa}
		frappe.db.set_value("Membro da Empresa", papel, "papel", "Operador")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusa("só o Gestor troca", self.empresa, telefone.informar, "62988887777", erro=frappe.PermissionError)
		self.assertEqual(self.numeros(frete, self.eu), {"Empresa": "6233330000"})
		frappe.db.set_value("Empresa", self.empresa.empresa, "telefone", None)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.como(self.empresa, telefone.informar, "62988887777"), {"telefone": "62988887777"})  # vazio, ele preenche
		self.recusa("", self.gestor(), telefone.ver, frete, erro=frappe.PermissionError)
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "Telefone visto", "referencia_nome": frete}))

	def test_o_do_motorista_so_enquanto_ele_dirige(self):
		ator, v = self.do_segundo()
		self.atribuir(v, ator)  # ainda não respondeu
		self.assertNotIn("Quem dirige", self.numeros(v["frete"], self.empresa))
		self.recusa("", ator, telefone.ver, v["frete"], erro=frappe.PermissionError)
		self.responder(v, ator)
		self.assertEqual(self.numeros(v["frete"], self.empresa), {"Quem dirige": "61988887777", "Caminhoneiro": "61999990001"})
		self.assertEqual(self.numeros(v["frete"], ator), {"Empresa": None})
		for situacao in ("Entregue", "Cancelada", atribuicao.A_ATRIBUIR):
			frappe.db.set_value("Viagem", v["name"], "situacao", situacao)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			self.assertEqual(self.numeros(v["frete"], self.empresa), {"Caminhoneiro": "61999990001"})
			self.recusa("", ator, telefone.ver, v["frete"], erro=frappe.PermissionError)

	def test_some_sete_dias_depois_ou_quando_acaba_a_pendencia(self):
		frete = self.fechado()["frete"]
		self.acabar(frete, 6)
		self.assertTrue(self.numeros(frete, self.empresa))
		self.acabar(frete, 8)
		self.assertTrue(self.numeros(frete, self.empresa))  # o pagamento final ainda vai vencer
		self.acabar(frete, 40)  # e este já venceu há mais de 7 dias
		for ator in (self.empresa, self.eu):
			self.recusa("some 7 dias depois do fim", ator, telefone.ver, frete)
		# Com a parcela que ele disse não ter recebido, continua até receber.
		linha = frappe.get_doc({"doctype": "Pagamento do Frete", "frete": frete, "parcela": "Adiantamento", "situacao": "Não recebido", "valor": 1800}).insert()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertTrue(self.numeros(frete, self.eu))
		linha.db_set("situacao", "Recebido")
		# A Estadia "A acertar" não muda mais: ela não pode segurar o número para sempre. A contestada espera a equipe.
		v = frappe.db.get_value("Viagem", {"frete": frete}, "name")
		estadia = frappe.get_doc({
			"doctype": "Estadia", "frete": frete, "viagem": v, "parada": frappe.db.get_value("Parada da Carga", {"parent": frappe.db.get_value(FRETE, frete, "carga")}),
			"situacao": "Contestada",
		})  # fmt: skip
		estadia.insert(ignore_mandatory=True, ignore_links=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertTrue(self.numeros(frete, self.eu))
		estadia.db_set("situacao", "A acertar")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusa("some 7 dias depois do fim", self.eu, telefone.ver, frete)
		frappe.db.set_value(FRETE, frete, {"situacao": "Cancelado", "concluido_em": None, "modified": add_days(now_datetime(), -8)}, update_modified=False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusa("some 7 dias depois do fim", self.empresa, telefone.ver, frete)


class TestTelefoneNoRepasse(ComTelefone, ComRepasse):
	def test_cada_um_so_ve_com_quem_contratou(self):
		pai, v = self.fechado_com_o_tac()
		self.como(self.dona, telefone.informar, "62988880002")
		self.assertEqual(self.numeros(pai, self.empresa), {"Transportadora": "62988880002"})
		self.assertEqual(self.numeros(v["frete"], self.eu), {"Empresa": "62988880002"})
		self.recusa("", self.empresa, telefone.ver, v["frete"], erro=frappe.PermissionError)
		self.recusa("", self.eu, telefone.ver, pai, erro=frappe.PermissionError)
