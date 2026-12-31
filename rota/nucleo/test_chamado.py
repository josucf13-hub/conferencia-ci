from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import add_days, get_test_client, get_url, getdate

from rota.nucleo.test_entrar import Login, gerar_cpf


class Caminhoneiro(Login):
	"""Caminhoneiro que entrou pelo app; o Helpdesk é o simulador do modo Simulado (o mesmo do #75)."""

	def setUp(self):
		super().setUp()
		self.entrar()

	def tearDown(self):
		frappe.db.rollback()
		pessoas = frappe.get_all("Pessoa", filters={"cpf": ["in", self.cpfs]}, pluck="name")
		tickets = frappe.get_all("Chamado", filters={"pessoa": ["in", pessoas]}, pluck="ticket")
		frappe.db.delete("Chamado", {"pessoa": ["in", pessoas]})
		frappe.db.delete("Chamado Simulado", {"name": ["in", tickets]})
		super().tearDown()

	def entrar(self, cpf=None, email=None):
		cpf, email = cpf or self.cpf, email or self.email
		self.chamar("pedir_codigo", cpf=cpf, email=email)
		self.chamar("entrar", cpf=cpf, codigo=self.codigo_recebido(email))

	def chamado(self, metodo, **dados):
		return make_request(
			target=self.cliente.post,
			args=(urljoin(get_url(), f"/api/method/rota.nucleo.chamado.{metodo}"),),
			kwargs={"json": dados},
		)

	def recebido_pelo_helpdesk(self, ticket):
		frappe.db.rollback()
		return frappe.get_doc("Chamado Simulado", ticket)


class TestChamado(Caminhoneiro):
	"""O caminhoneiro abre e acompanha um chamado pelo app; a equipe atende no Helpdesk do ERP."""

	def test_abre_chamado_e_acompanha_a_resposta_da_equipe(self):
		resposta = self.chamado("abrir", texto="O app não mostra a minha nota de ontem.")
		self.assertEqual(resposta.status_code, 200)
		ticket = resposta.json["message"]["ticket"]

		recebido = self.recebido_pelo_helpdesk(ticket)
		self.assertIn("O app não mostra a minha nota de ontem.", recebido.descricao)
		self.assertIn("Caminhoneiro", recebido.descricao)  # o nome de quem abriu

		lista = self.chamado("meus").json["message"]
		self.assertEqual([(c["ticket"], c["situacao"]) for c in lista], [(ticket, "Aberto")])

		# A equipe responde no Helpdesk (aqui, no Chamado Simulado pelo Desk).
		recebido.db_set({"situacao": "Respondido", "resposta": "Já corrigimos, abra o app de novo."})
		frappe.db.commit()  # nosemgrep

		visto = self.chamado("ver", ticket=ticket).json["message"]
		self.assertEqual(visto["situacao"], "Respondido")
		self.assertEqual(visto["respostas"], ["Já corrigimos, abra o app de novo."])

	def test_cpf_chave_de_acesso_e_certificado_nao_vao_para_o_helpdesk(self):
		chave = "3526 1212 3456 7800 0190 5700 1000 0000 0110 0000 0011"
		texto = f"Meu CPF é 529.982.247-25 e o do meu irmão {gerar_cpf()}. A chave {chave} sumiu."
		ticket = self.chamado("abrir", texto=texto).json["message"]["ticket"]

		descricao = self.recebido_pelo_helpdesk(ticket).descricao
		self.assertNotIn("529.982.247-25", descricao)
		self.assertNotIn(self.cpf, descricao)
		self.assertNotIn(chave, descricao)
		self.assertNotIn(chave.replace(" ", ""), descricao)
		self.assertIn("[CPF removido]", descricao)
		self.assertIn("[chave removida]", descricao)
		self.assertIn("sumiu", descricao)

	def test_xml_e_chave_privada_sao_recusados(self):
		for texto in (
			'<?xml version="1.0"?><cteProc><CT-e/></cteProc>',
			"-----BEGIN PRIVATE KEY-----\nMIIE\n-----END PRIVATE KEY-----",
		):
			resposta = self.chamado("abrir", texto=texto)
			self.assertEqual(resposta.status_code, 417, texto)
		frappe.db.rollback()
		self.assertFalse(self.chamado("meus").json["message"])

	def test_pedido_do_titular_da_lgpd_tem_prazo_de_15_dias(self):
		resposta = self.chamado("abrir", texto="Quero saber quais dados meus vocês guardam.", tipo="Titular de dados")
		message = resposta.json["message"]
		prazo = add_days(getdate(), 15)
		self.assertEqual(getdate(message["prazo"]), prazo)

		recebido = self.recebido_pelo_helpdesk(message["ticket"])
		self.assertIn("LGPD", recebido.assunto)
		self.assertIn(prazo.strftime("%d/%m/%Y"), recebido.assunto)

	def test_link_interno_so_para_documento_que_a_pessoa_le(self):
		# Emitente e Nota chegam com o cadastro e a Nota; nome que não existe ou não é dela é recusado
		# do mesmo jeito, para não revelar o que existe.
		resposta = self.chamado("abrir", texto="Nota travada.", nota="NOTA-DE-OUTRO")
		self.assertEqual(resposta.status_code, 403)

	def test_o_chamado_leva_o_nome_do_cadastro_e_o_link_do_emitente_da_pessoa(self):
		frappe.db.rollback()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.cpf})
		frappe.get_doc(
			{"doctype": "Caminhoneiro", "pessoa": pessoa, "cpf": self.cpf, "nome": "ZE DA ESTRADA", "caminho": "CNTA"}
		).insert(ignore_permissions=True)
		emitente = frappe.get_doc(
			{"doctype": "Emitente", "pessoa": pessoa, "cpf": self.cpf, "razao_social": "ZE DA ESTRADA"}
		).insert(ignore_permissions=True)
		outro = frappe.get_doc(
			{"doctype": "Emitente", "pessoa": pessoa, "cpf": gerar_cpf(), "razao_social": "OUTRO"}
		).insert(ignore_permissions=True)
		outro.db_set("pessoa", "PESSOA-DE-OUTRO")
		frappe.db.commit()  # nosemgrep

		def limpar():
			frappe.db.delete("Caminhoneiro", {"pessoa": pessoa})
			frappe.db.delete("Emitente", {"name": ["in", (emitente.name, outro.name)]})
			frappe.db.commit()  # nosemgrep

		self.addCleanup(limpar)

		resposta = self.chamado("abrir", texto="Nota travada.")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		recebido = self.recebido_pelo_helpdesk(resposta.json["message"]["ticket"])
		self.assertIn("ZE DA ESTRADA", recebido.descricao)
		self.assertIn(f"/emitente/{emitente.name}", recebido.descricao)
		# O Emitente de outra pessoa é recusado como o que não existe.
		self.assertEqual(self.chamado("abrir", texto="Nota travada.", emitente=outro.name).status_code, 403)

	def test_um_caminhoneiro_nao_ve_o_chamado_do_outro(self):
		ticket = self.chamado("abrir", texto="Chamado do primeiro.").json["message"]["ticket"]

		outro_cpf, outro_email = gerar_cpf(), f"outro-{frappe.generate_hash(length=8)}@exemplo.com"
		self.cpfs.append(outro_cpf)
		self.emails.append(outro_email)
		self.entrar(outro_cpf, outro_email)

		self.assertEqual(self.chamado("meus").json["message"], [])
		self.assertEqual(self.chamado("ver", ticket=ticket).status_code, 403)

	def test_sem_entrar_nao_abre_chamado(self):
		self.cliente = get_test_client()  # sem cookie de sessão
		self.assertEqual(self.chamado("abrir", texto="Oi").status_code, 403)
