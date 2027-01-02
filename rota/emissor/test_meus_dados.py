"""Baixar meus dados: o arquivo de quem pediu, por HTTP como o app baixa, sem nada de outra pessoa nem de terceiros."""

import frappe
from frappe.app import application
from frappe.tests.test_api import make_request
from werkzeug.test import Client

from rota.emissor import notas, test_eventos
from rota.emissor.test_empresa import ComEmpresa
from rota.nucleo import conta, formatos, meus_dados
from rota.tests.escritas import aparece


class TestMeusDados(ComEmpresa):
	autorizada = test_eventos.TestEventos.autorizada

	def pelo_http(self, ator, metodo):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o cliente HTTP lê em outra conexão
		resposta = make_request(ator.cliente.get, (f"/api/method/{metodo}",), {"headers": {"X-Forwarded-For": ator.ip}})
		frappe.db.rollback()
		return resposta

	def eventos(self, acao, ator):
		pessoa = frappe.db.get_value("Pessoa", {"usuario": ator.usuario})
		return frappe.db.count("Evento de Auditoria", {"acao": acao, "pessoa": pessoa})

	def test_traz_so_os_dados_de_quem_pediu_e_registra_o_pedido(self):
		self.autorizada()
		cadastro_ = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		frappe.db.set_value("Caminhoneiro", cadastro_, {"aviso_email": "outro.aviso@example.com", "caminho": "CNTA"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login do gestor faz rollback
		outro = self.gestor()
		eu = frappe.db.get_value("Pessoa", {"usuario": self.eu.usuario})
		frappe.db.set_value("Pessoa", eu, {"termos_versao": "versão-aceita", "termos_aceitos_em": "2026-12-31 15:08:00"})
		minha = frappe.db.get_value("Emitente", {"pessoa": eu})
		frappe.db.set_value("Assinatura", {"emitente": minha}, {"preco_veiculo": 37.41, "preco_fixo": 58.63, "desconto_anual": 13.5})

		resposta = self.pelo_http(self.eu, "rota.nucleo.meus_dados.baixar")

		self.assertEqual(resposta.status_code, 200, resposta.text[:400])
		self.assertIn("attachment", resposta.headers["Content-Disposition"])
		texto = resposta.get_data(as_text=True)
		pessoa = frappe.db.get_value("Pessoa", {"usuario": self.eu.usuario}, ["name", "email"], as_dict=True)
		for meu in (formatos.documento(self.eu.cpf), pessoa.email, "outro.aviso@example.com", "Notas", "Histórico de segurança", "versão-aceita", "31/12/2026 15:08", "R$ 37,41", "R$ 58,63", "13,5"):
			self.assertIn(meu, texto)
		self.assertNotRegex(texto, r"\b(CNTA|PAA|PES)\b")  # o caminho está fechado, e a pessoa nunca teve vínculo
		do_outro = frappe.db.get_value("Pessoa", {"usuario": outro.usuario}, ["cpf", "email"])
		placa = frappe.db.get_value("Veiculo", outro.veiculo, "placa")  # o veículo da Empresa não tem caminhoneiro
		for valor in (*do_outro, placa, outro.empresa, frappe.db.get_value("Empresa", outro.empresa, "razao_social")):
			self.assertFalse(aparece(valor, texto), valor)
		# Terceiros das Notas e segredos do app ficam fora.
		nota = frappe.get_last_doc("Nota", {"caminhoneiro": ["is", "set"]})
		for parte in nota.participantes:
			self.assertNotIn(parte.nome, texto)
		aparelho = frappe.db.get_value("Aparelho", {"pessoa": pessoa.name}, "chave_publica")
		self.assertNotIn(aparelho, texto)
		self.assertNotIn("BEGIN CERTIFICATE", texto)
		self.assertEqual(self.eventos("Dados pessoais baixados", self.eu), 1)

	def test_sem_login_nao_baixa(self):
		resposta = make_request(Client(application).get, ("/api/method/rota.nucleo.meus_dados.baixar",))
		self.assertIn(resposta.status_code, (401, 403))

	def test_o_zip_baixado_pelo_http_libera_a_exclusao(self):
		self.autorizada()
		pede_zip = lambda: [p for p in self.como(self.eu, conta.antes_de_excluir)["pendencias"] if "ZIP" in p]  # noqa: E731
		self.assertTrue(pede_zip())

		self.assertEqual(self.pelo_http(self.eu, f"{notas.__name__}.zip_da_conta").status_code, 200)

		self.assertEqual(self.eventos("ZIP da conta entregue", self.eu), 1)
		self.assertFalse(pede_zip())

	def test_segredo_e_terceiro_nao_entram_em_secao_nenhuma(self):
		for campo in ("chave_publica", "certificado_pem", "pin_erros", "proprietario_nome", "codigo_hmac"):
			with self.assertRaises(ValueError):
				meus_dados.secao("x", "Aparelho", {}, (campo,))
