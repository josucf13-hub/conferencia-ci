import base64
import io
import zipfile
from email import message_from_string, policy
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import add_days, get_test_client, get_url, getdate
from PIL import Image
from pypdf import PdfReader, PdfWriter

from rota.nucleo import adaptadores, alertas, anexos_do_chamado, chamado, correio
from rota.nucleo.test_entrar import Login, gerar_cpf

SUPORTE = "suporte@nfcaminhoneiro.com.br"
GPS, FABRICANTE = 0x8825, 0x010F


def foto(formato="JPEG"):
	"""Foto fictícia, com o aparelho e o lugar nos metadados."""
	exif, saida = Image.Exif(), io.BytesIO()
	exif[FABRICANTE] = "Aparelho ficticio"
	exif.get_ifd(GPS).update({1: "S", 2: (15.0, 47.0, 0.0), 3: "W", 4: (47.0, 52.0, 0.0)})
	Image.new("RGB", (40, 30), "red").save(saida, formato, exif=exif)
	return saida.getvalue()


def pdf(com_arquivo_dentro=False, senha=None):
	documento, saida = PdfWriter(), io.BytesIO()
	documento.add_blank_page(100, 100)
	if com_arquivo_dentro:
		documento.add_attachment("nota.xml", b"<cteProc/>")
	if senha:
		documento.encrypt(senha)
	documento.write(saida)
	return saida.getvalue()


def em_base64(*arquivos):
	return [base64.b64encode(a).decode() for a in arquivos]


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


class TestAnexos(Caminhoneiro):
	def test_foto_e_pdf_vao_no_mesmo_email_e_nao_ficam_no_app(self):
		antes = frappe.db.count("File")
		dados = {"texto": "Veja a tela", "pedido": "toque-anexo", "anexos_secret": em_base64(foto(), pdf())}
		for _vez in range(2):
			self.assertEqual(self.chamado("abrir", **dados).status_code, 200)
		self.assertEqual(self.recebido().anexos, "foto-1.jpg\narquivo-2.pdf")
		self.assertEqual(frappe.db.count("File"), antes)

	def test_arquivo_recusado_nao_abre_o_chamado(self):
		resposta = self.chamado("abrir", texto="Segue o certificado", anexos_secret=em_base64(b"-----BEGIN PRIVATE KEY-----"))
		self.assertEqual(resposta.status_code, 417)
		self.assertIn("Mande só foto, print ou PDF", resposta.get_data(as_text=True))
		self.assertEqual(self.recebidos(), [])

	def test_limite_de_envios_por_pessoa(self):
		for _vez in range(chamado.POR_HORA):
			self.chamado("abrir", texto="De novo", pedido="o-mesmo")
		self.assertEqual(self.chamado("abrir", texto="De novo", pedido="o-mesmo").status_code, 429)
		self.assertEqual(len(self.recebidos()), 1)


class TestConferirAnexos(IntegrationTestCase):
	def test_a_foto_perde_o_lugar_e_o_aparelho(self):
		for formato in ("JPEG", "PNG", "WEBP"):
			with self.subTest(formato):
				original = foto(formato)
				self.assertTrue(Image.open(io.BytesIO(original)).getexif())
				((nome, limpa),) = anexos_do_chamado.conferir(em_base64(original))
				aberta = Image.open(io.BytesIO(limpa))
				self.assertEqual((nome, aberta.format, aberta.size), ("foto-1.jpg", "JPEG", (40, 30)))
				self.assertFalse(aberta.getexif())
				self.assertNotIn(b"ficticio", limpa)

	def test_o_pdf_segue_igual(self):
		original = pdf()
		self.assertEqual(anexos_do_chamado.conferir(em_base64(original)), [("arquivo-1.pdf", original)])

	def test_o_tipo_sai_do_conteudo(self):
		compactado = io.BytesIO()
		with zipfile.ZipFile(compactado, "w") as z:
			z.writestr("foto.jpg", foto())
		recusados = {
			"XML": b"<?xml version='1.0'?><cteProc/>",
			"certificado .pem": b"-----BEGIN CERTIFICATE-----",
			"certificado .pfx": bytes.fromhex("308209d20201033082098e"),
			"compactado": compactado.getvalue(),
			"HTML": b"<!doctype html><script>alert(1)</script>",
			"SVG": b"<svg xmlns='http://www.w3.org/2000/svg'/>",
			"programa": b"MZ" + bytes(60),
			"programa no Linux": b"\x7fELF" + bytes(60),
			"PDF só no começo": b"%PDF-1.4 <script>",
			"PDF com XML dentro": pdf(com_arquivo_dentro=True),
			"PDF com senha": pdf(senha="ficticia"),
			"foto cortada": foto()[:200],
			"vazio": b"",
		}
		for nome, conteudo in recusados.items():
			with self.subTest(nome), self.assertRaises(frappe.ValidationError):
				anexos_do_chamado.conferir(em_base64(conteudo))
		with self.assertRaises(frappe.ValidationError):
			anexos_do_chamado.conferir(["isto não é base64"])

	def test_ate_3_arquivos_e_10_mb_juntos(self):
		with self.assertRaisesRegex(frappe.ValidationError, "3 arquivos"):
			anexos_do_chamado.conferir(em_base64(*[foto()] * 4))
		metade = pdf() + bytes(anexos_do_chamado.MAX_BYTES // 2)
		with self.assertRaisesRegex(frappe.ValidationError, "10 MB"):
			anexos_do_chamado.conferir(em_base64(metade, metade))

	def test_foto_pequena_no_arquivo_e_enorme_aberta_e_recusada(self):
		with patch.object(anexos_do_chamado, "MAX_PIXELS", 100), self.assertRaises(frappe.ValidationError):
			anexos_do_chamado.conferir(em_base64(foto()))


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

	def enviar(self, anexos=()):
		correio.EmailFrappe("email").chamado(SUPORTE, "Assunto", "<p>Texto</p>", 'Zé "da" Estrada, TAC', "ze@exemplo.test", "CHAMADO-FICTICIO", anexos)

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

	def test_os_anexos_saem_no_email_com_o_conteudo_identico_e_so_nele(self):
		"""No limite de 10 MB: a mensagem inteira cabe na Email Queue."""
		cheio = pdf() + b"\n" * (anexos_do_chamado.MAX_BYTES - 100_000)
		anexos = anexos_do_chamado.conferir(em_base64(foto(), cheio))
		antes = frappe.db.count("File")
		self.enviar(anexos)
		fila = self.na_fila()
		mensagem = message_from_string(fila.message, policy=policy.default)
		recebidos = [(a.get_filename(), a.get_content_type(), a.get_content()) for a in mensagem.iter_attachments()]
		self.assertEqual([(n, t) for n, t, _c in recebidos], [("foto-1.jpg", "image/jpeg"), ("arquivo-2.pdf", "application/pdf")])
		self.assertTrue([c for _n, _t, c in recebidos] == [c for _n, c in anexos])  # sem imprimir 10 MB se falhar
		self.assertEqual(len(PdfReader(io.BytesIO(recebidos[1][2])).pages), 1)
		self.assertEqual((fila.attachments_list, frappe.db.count("File")), ([], antes))
		with patch("frappe.db.commit"):
			fila.redact_message()  # o que a fila faz depois de mandar
		self.assertEqual(list(message_from_string(self.na_fila().message, policy=policy.default).iter_attachments()), [])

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
