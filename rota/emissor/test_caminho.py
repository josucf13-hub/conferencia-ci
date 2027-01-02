"""O caminho de emissão (ADR 0005) pela interface dele: o A1 do CNPJ e o PAA do autônomo respondem às mesmas perguntas, e a
credencial só se abre no worker, com o uso na auditoria e sem deixar a cadeia travada (ADR 0007, #82)."""

from unittest.mock import Mock

import frappe
from lxml import etree

from rota.emissor import caminho, dfe, paa
from rota.emissor.test_dfe import dados, verificar
from rota.emissor.test_paa import ComPAA
from rota.nucleo.test_auditoria import eventos_com


class TestCaminho(ComPAA):
	def setUp(self):
		super().setUp()
		self.a1 = caminho.do(self.emitente().name)
		self.paa = caminho.do(frappe.db.get_value("Emitente", {"cpf": self.tac.cpf}))
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		frappe.local.request = None  # o worker não tem requisição

	def test_cada_caminho_responde_as_mesmas_perguntas(self):
		self.assertEqual((self.a1.paa, self.a1.sempre_svrs, self.a1.pela_procuracao, self.a1.serie()), (False, False, False, None))
		self.assertEqual((self.paa.paa, self.paa.sempre_svrs, self.paa.pela_procuracao, self.paa.serie()), (True, True, True, 971))
		# A chave de acesso leva o CNPJ em 14 posições, e o CPF completado com zeros à esquerda.
		self.assertEqual(self.a1.autor("52" + "2612" + "11222333000181" + "0" * 24), ("CNPJ", "11222333000181"))
		self.assertEqual(self.paa.autor("52" + "2612" + "000" + "12345678909" + "0" * 24), ("CPF", "12345678909"))

	def test_vinculo_desfeito_segura_a_emissao_e_so_avisa_no_evento(self):
		self.assertIsNone(self.paa.aviso_do_evento())
		self.desfazer_vinculo()
		with self.assertRaisesRegex(frappe.ValidationError, "desfeito"):
			self.paa.conferir()
		self.paa.conferir(evento=True)
		self.assertEqual(self.paa.aviso_do_evento(), paa.EVENTO_SEM_VINCULO)
		self.assertIsNone(self.a1.aviso_do_evento())

	def test_assina_com_a_credencial_do_caminho_registra_o_uso_e_solta_a_auditoria(self):
		for via, acao in ((self.a1, "Certificado usado"), (self.paa, "Chaves do vínculo usadas")):
			with self.subTest(via=type(via).__name__):
				raiz, uso = dfe.montar_cte(dados())[1], f"CT-e de teste {frappe.generate_hash(length=8)}"
				via.assinar(raiz, uso)
				frappe.db.rollback()  # o uso já está gravado: a trava da cadeia saiu com ele
				self.assertEqual([e.acao for e in eventos_com(mudanca=f"%{uso}%")], [acao])
				if via is self.paa:
					self.conferir_paa(etree.tostring(raiz).decode())
				else:
					verificar(etree.tostring(raiz), via.abrir("conferência")[1])

	def test_na_requisicao_nenhum_caminho_abre_a_credencial(self):
		frappe.local.request = Mock()
		antes = frappe.db.count("Evento de Auditoria")
		for via in (self.a1, self.paa):
			for abrir in (
				lambda via=via: via.abrir("teste"),
				lambda via=via: via.assinar(dfe.montar_cte(dados())[1], "teste"),
				lambda via=via: via.assinar_nfse(dfe.montar_cte(dados())[1], "teste", None),
			):
				with self.assertRaisesRegex(frappe.ValidationError, "fila de emissão"):
					abrir()
		self.assertEqual(frappe.db.count("Evento de Auditoria"), antes)
