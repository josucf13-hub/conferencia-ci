from email import message_from_string, policy
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import add_days, get_test_client, get_url, getdate

from rota.nucleo import adaptadores, alertas, correio
from rota.nucleo.test_entrar import Login, gerar_cpf

SUPORTE = "suporte@nfcaminhoneiro.com.br"


class Caminhoneiro(Login):
	"""Caminhoneiro que entrou pelo app; o e-mail do chamado cai na caixa do modo Simulado (#75)."""

	def setUp(self):
		super().setUp()
		self.entrar()

	def tearDown(self):
		frappe.db.rollback()
		pessoas = frappe.get_all("Pessoa", filters={"cpf": ["in", self.cpfs]}, pluck="name")
		frappe.db.delete("Chamado", {"pessoa": ["in", pessoas]})
		frappe.db.delete("E-mail Simulado", {"responder_para": ["in", self.emails]})
		frappe.db.commit()  # nosemgrep  # o tearDown do Login começa com rollback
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

	def recebidos(self):
		frappe.db.rollback()
		return frappe.get_all("E-mail Simulado", {"destino": SUPORTE, "responder_para": self.email}, ["*"], order_by="creation")

	def recebido(self):
		(um,) = self.recebidos()
		return um


class TestChamado(Caminhoneiro):
	"""O caminhoneiro abre o chamado pelo app; a equipe responde do Helpdesk, por e-mail, direto a ele."""

	def test_o_chamado_vai_por_email_em_nome_da_pessoa_e_a_resposta_volta_para_ela(self):
		resposta = self.chamado("abrir", texto="O app não mostra a minha nota de ontem.")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(resposta.json["message"], {"prazo": None, "email": self.email})

		recebido = self.recebido()  # o Reply-To é o e-mail da Pessoa, nunca o @pessoa.localhost do login
		self.assertEqual((recebido.de, recebido.assunto), ("Caminhoneiro", "O app não mostra a minha nota de ontem."))
		self.assertIn("O app não mostra a minha nota de ontem.", recebido.html)

		lido = self.chamado("meus").json["message"]
		self.assertEqual(lido["email"], self.email)
		(c,) = lido["chamados"]
		self.assertEqual((c["assunto"], c["tipo"], c["ticket"]), ("O app não mostra a minha nota de ontem.", "Suporte", None))
		self.assertTrue(c["enviado_em"])
		self.assertNotIn("situacao", c)

	def test_dois_toques_fazem_um_chamado_so(self):
		for _toque in range(2):
			resposta = self.chamado("abrir", texto="Nota travada.", pedido="toque-1")
			self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(len(self.recebidos()), 1)
		self.assertEqual(len(self.chamado("meus").json["message"]["chamados"]), 1)

	def test_o_que_nao_entra_na_fila_avisa_e_deixa_tentar_de_novo(self):
		adaptadores.escolher_resposta("email", "Falha no envio")
		frappe.db.commit()  # nosemgrep
		resposta = self.chamado("abrir", texto="Nota travada.", pedido="toque-2")
		self.assertEqual(resposta.status_code, 417)
		self.assertIn("Não conseguimos receber", resposta.text)
		self.assertEqual(self.chamado("meus").json["message"]["chamados"], [])
		self.assertEqual(self.chamado("abrir", texto="Nota travada.", pedido="toque-2").status_code, 200)
		self.assertEqual(len(self.recebidos()), 1)

	def test_sem_email_pede_antes_de_enviar(self):
		frappe.db.set_value("Pessoa", {"cpf": self.cpf}, "email", None)
		frappe.db.commit()  # nosemgrep
		resposta = self.chamado("abrir", texto="Nota travada.")
		self.assertEqual(resposta.status_code, 417)
		self.assertIn("e-mail", resposta.text)
		self.assertEqual(self.chamado("meus").json["message"], {"email": None, "chamados": []})

	def test_no_simulado_o_chamado_de_quem_testa_de_fora_chega_a_equipe_com_a_marca(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "emails_de_verdade", self.email)
		frappe.db.commit()  # nosemgrep
		self.addCleanup(lambda: (frappe.db.set_single_value(adaptadores.CONFIG, "emails_de_verdade", None), frappe.db.commit()))  # nosemgrep
		with patch.object(correio, "_conta", return_value="Envio"), patch.object(correio.EmailFrappe, "chamado") as sai:
			self.assertEqual(self.chamado("abrir", texto="Nota travada.").status_code, 200)
			self.assertEqual(self.chamado("abrir", texto="Quais dados?", tipo="Titular de dados").status_code, 200)
		travada, titular = (c.args for c in sai.call_args_list)  # destino, assunto, html, nome, responder_para, referencia
		self.assertEqual((travada[0], travada[1], travada[4]), (SUPORTE, "[Homologação] Nota travada.", self.email))
		self.assertTrue(titular[1].startswith("[Homologação] LGPD, titular de dados: responder até "), titular[1])
		self.assertEqual(self.recebidos(), [])

		with patch.object(correio, "_conta", return_value=None), patch("frappe.sendmail") as sendmail:  # sem conta de envio
			self.assertEqual(self.chamado("abrir", texto="Outra coisa.").status_code, 200)
		sendmail.assert_not_called()
		self.assertEqual(len(self.recebidos()), 1)

	def test_no_simulado_o_chamado_dos_outros_nao_sai(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "emails_de_verdade", SUPORTE)
		frappe.db.commit()  # nosemgrep
		self.addCleanup(lambda: (frappe.db.set_single_value(adaptadores.CONFIG, "emails_de_verdade", None), frappe.db.commit()))  # nosemgrep
		with patch.object(correio, "_conta", return_value="Envio"), patch("frappe.sendmail") as sendmail:
			self.assertEqual(self.chamado("abrir", texto="Nota travada.").status_code, 200)
		sendmail.assert_not_called()
		self.assertEqual(len(self.recebidos()), 1)

	def test_o_chamado_antigo_com_numero_continua_abrindo(self):
		frappe.db.rollback()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.cpf})
		antigo = frappe.get_doc({"doctype": "Chamado Simulado", "assunto": "Antigo", "situacao": "Respondido", "resposta": "Já corrigimos."}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "Chamado", "pessoa": pessoa, "ticket": antigo.name, "assunto": "Antigo"}).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep
		self.addCleanup(lambda: frappe.db.delete("Chamado Simulado", {"name": antigo.name}))
		(c,) = self.chamado("meus").json["message"]["chamados"]
		self.assertEqual(c["ticket"], antigo.name)
		visto = self.chamado("ver", ticket=antigo.name).json["message"]
		self.assertEqual((visto["situacao"], visto["respostas"]), ("Respondido", ["Já corrigimos."]))

		outro_cpf, outro_email = gerar_cpf(), f"outro-{frappe.generate_hash(length=8)}@exemplo.com"
		self.cpfs.append(outro_cpf)
		self.emails.append(outro_email)
		self.entrar(outro_cpf, outro_email)
		self.assertEqual(self.chamado("meus").json["message"]["chamados"], [])
		self.assertEqual(self.chamado("ver", ticket=antigo.name).status_code, 403)

	def test_cpf_chave_de_acesso_e_certificado_nao_vao_para_o_helpdesk(self):
		chave = "3526 1212 3456 7800 0190 5700 1000 0000 0110 0000 0011"
		texto = f"Meu CPF é 529.982.247-25 e o do meu irmão {gerar_cpf()}. A chave {chave} sumiu."
		self.assertEqual(self.chamado("abrir", texto=texto).status_code, 200)

		descricao = self.recebido().html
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
		self.assertFalse(self.chamado("meus").json["message"]["chamados"])

	def test_pedido_do_titular_da_lgpd_tem_prazo_de_15_dias(self):
		resposta = self.chamado("abrir", texto="Quero saber quais dados meus vocês guardam.", tipo="Titular de dados")
		message = resposta.json["message"]
		prazo = add_days(getdate(), 15)
		self.assertEqual(getdate(message["prazo"]), prazo)

		# A regra de prazo do Helpdesk procura este começo do assunto.
		self.assertTrue(self.recebido().assunto.startswith(f"LGPD, titular de dados: responder até {prazo.strftime('%d/%m/%Y')}. "))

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
		recebido = self.recebido()
		self.assertEqual(recebido.de, "ZE DA ESTRADA")
		self.assertIn("ZE DA ESTRADA", recebido.html)
		self.assertIn(f"/emitente/{emitente.name}", recebido.html)
		# O Emitente de outra pessoa é recusado como o que não existe.
		self.assertEqual(self.chamado("abrir", texto="Nota travada.", emitente=outro.name).status_code, 403)

	def test_sem_entrar_nao_abre_chamado(self):
		self.cliente = get_test_client()  # sem cookie de sessão
		self.assertEqual(self.chamado("abrir", texto="Oi").status_code, 403)


class TestEnvioDeVerdade(IntegrationTestCase):
	"""O e-mail do chamado pela conta de envio do Desk. O servidor de e-mail é a fronteira: nenhum responde aqui."""

	def setUp(self):
		self.conta = frappe.get_doc({
			"doctype": "Email Account", "email_account_name": f"Envio {frappe.generate_hash(length=6)}", "email_id": "nao-responda@exemplo.test",
			"enable_outgoing": 1, "smtp_server": "127.0.0.1", "password": "ficticia",
		})  # fmt: skip
		self.conta.flags.ignore_validate = True
		self.conta.insert(ignore_permissions=True)
		conta = patch.object(correio, "_conta", return_value=self.conta.name)
		conta.start()
		self.addCleanup(conta.stop)
		self.addCleanup(self.limpar)

	def limpar(self):
		frappe.db.rollback()
		frappe.db.delete("Email Queue", {"reference_doctype": "Chamado", "reference_name": "CHAMADO-FICTICIO"})
		frappe.db.delete("Email Account", {"name": self.conta.name})
		frappe.db.commit()  # nosemgrep

	def enviar(self):
		correio.EmailFrappe("email").chamado(SUPORTE, "Assunto", "<p>Texto</p>", 'Zé "da" Estrada, TAC', "ze@exemplo.test", "CHAMADO-FICTICIO")

	def na_fila(self):
		return frappe.get_doc("Email Queue", {"reference_name": "CHAMADO-FICTICIO"})

	def test_entra_na_fila_em_nome_da_pessoa_e_a_resposta_volta_para_ela(self):
		"""O e-mail como o Frappe o monta, que é o que o Helpdesk lê. Quem manda e tenta de novo é a fila dele."""
		with patch("frappe.email.doctype.email_queue.email_queue.EmailQueue.send") as send, patch("frappe.db.commit") as commit:
			self.enviar()
		send.assert_not_called()
		commit.assert_not_called()  # vale junto com o Chamado, ou nenhum dos dois
		fila = self.na_fila()
		self.assertEqual((fila.status, [r.recipient for r in fila.recipients]), ("Not Sent", [SUPORTE]))
		self.assertTrue(fila.redact_message_after_send)  # o texto do chamado não fica na fila
		mensagem = message_from_string(fila.message, policy=policy.default)
		(de,), (volta,) = mensagem["From"].addresses, mensagem["Reply-To"].addresses
		self.assertEqual((de.display_name, de.addr_spec), ('Zé "da" Estrada, TAC', "nao-responda@exemplo.test"))
		self.assertEqual(volta.addr_spec, "ze@exemplo.test")
		self.assertIn("<p>Texto</p>", mensagem.get_body(("html",)).get_content())
		self.assertNotIn("<table", mensagem.get_body(("html",)).get_content())  # sem moldura: vira o texto do ticket

	def test_fila_que_desiste_abre_um_alerta_com_o_link_do_chamado(self):
		self.enviar()
		alvo = {"alvo": "Chamado que não saiu: CHAMADO-FICTICIO"}
		self.addCleanup(lambda: frappe.db.delete("Alerta", alvo))
		alertas.conferir()
		self.assertFalse(frappe.db.exists("Alerta", alvo))  # ainda tentando
		self.na_fila().db_set("status", "Error")
		for _vez in range(2):
			alertas.conferir()
		(alerta,) = frappe.get_all("Alerta", alvo, ["motivo", "resolvido_em"])
		self.assertIn("/chamado/CHAMADO-FICTICIO", alerta.motivo)
		self.assertIn(f"/email-queue/{self.na_fila().name}", alerta.motivo)
		self.assertIsNone(alerta.resolvido_em)
		self.na_fila().db_set("status", "Sent")  # a equipe mandou de novo pelo Desk
		alertas.conferir()
		self.assertTrue(frappe.db.get_value("Alerta", alvo, "resolvido_em"))

	def test_excluir_a_conta_tira_da_fila_o_email_do_chamado(self):
		"""O destino é o suporte, mas o nome e o e-mail da pessoa vão no cabeçalho."""
		email = f"sai-{frappe.generate_hash(length=8)}@exemplo.test"
		pessoa = frappe.get_doc({"doctype": "Pessoa", "cpf": gerar_cpf(), "email": email}).insert(ignore_permissions=True)
		chamado = frappe.get_doc({"doctype": "Chamado", "pessoa": pessoa.name, "assunto": "Assunto"}).insert(ignore_permissions=True)
		fila = frappe.get_doc({"doctype": "Email Queue", "sender": "nao-responda@exemplo.test", "message": "x", "status": "Sent",
			"reference_doctype": "Chamado", "reference_name": chamado.name, "recipients": [{"recipient": SUPORTE}]}).insert(ignore_permissions=True)  # fmt: skip
		correio.EmailFrappe("email").apagar(email)
		self.assertFalse(frappe.db.exists("Email Queue", fila.name))

	def test_excluir_a_conta_nao_perde_o_chamado_que_ainda_nao_saiu(self):
		email = f"sai-{frappe.generate_hash(length=8)}@exemplo.test"
		pessoa = frappe.get_doc({"doctype": "Pessoa", "cpf": gerar_cpf(), "email": email}).insert(ignore_permissions=True)
		chamado = frappe.get_doc({"doctype": "Chamado", "pessoa": pessoa.name, "assunto": "Assunto"}).insert(ignore_permissions=True)
		fila = frappe.get_doc({"doctype": "Email Queue", "sender": "nao-responda@exemplo.test", "message": "x", "status": "Not Sent",
			"reference_doctype": "Chamado", "reference_name": chamado.name, "recipients": [{"recipient": SUPORTE}]}).insert(ignore_permissions=True)  # fmt: skip
		correio.EmailFrappe("email").apagar(email)
		self.assertTrue(frappe.db.exists("Email Queue", fila.name))

	def test_conta_que_nao_manda_o_reply_to_e_recusada(self):
		self.conta.db_set("add_reply_to_header", 0)
		with patch("frappe.sendmail") as sendmail, self.assertRaisesRegex(frappe.ValidationError, "Reply-To"):
			self.enviar()
		sendmail.assert_not_called()
