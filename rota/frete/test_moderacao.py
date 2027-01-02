"""Moderação da plataforma (#98): denúncia, bloqueio de Frete novo e recurso, pelas ações do app e pelas filas do Desk.

MariaDB de verdade e os simuladores de sempre. O relógio é o freeze_time; nada espera de verdade.
"""

import frappe
from frappe import _
from frappe.boot import get_module_sidebars
from frappe.utils import add_to_date, now_datetime

from rota.emissor import test_eventos
from rota.frete import carga, ciot, contratacao, filas, moderacao
from rota.frete.test_ciot import ComFrete
from rota.frete.test_entrar_no_frete import DO_FRETE
from rota.frete.test_publicar_carga import PISO

BLOQUEIO, RECURSO, DENUNCIA = moderacao.BLOQUEIO, moderacao.RECURSO, moderacao.DENUNCIA
CONTINUAM = "Viagem em curso, emissão e Frete externo continuam"


class ComModeracao(ComFrete):
	pedir = test_eventos.TestEventos.pedir

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for doctype in (RECURSO, BLOQUEIO, DENUNCIA):
			frappe.db.delete(doctype)
		frappe.db.delete("Alerta", {"alvo": ["in", ("Denúncias", "Recursos de bloqueio")]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		super().tearDown()

	def bloquear(self, documento, motivo="Fraude", descricao="Fato fictício do teste.", ator=None):
		"""A pessoa da equipe, no formulário do Desk."""
		def incluir():
			return frappe.get_doc({"doctype": BLOQUEIO, "documento": documento, "motivo": motivo, "descricao": descricao}).insert()

		doc = self.como(ator, incluir) if ator else incluir()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return doc

	def decidir(self, doctype, nome, situacao, resposta="Conferido com os documentos."):
		doc = frappe.get_doc(doctype, nome)
		doc.update({"situacao": situacao, "resposta": resposta})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return doc

	def acoes(self, doc):
		return frappe.get_all("Evento de Auditoria", {"referencia_tipo": doc.doctype, "referencia_nome": doc.name}, pluck="acao", order_by="name")

	def textos(self, ator):
		"""O que a pessoa lê na tela Avisos: o motivo e a resposta da equipe só aparecem ali (#121)."""
		return frappe.get_all("Aviso", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": ator.cpf})}, pluck="texto", order_by="creation, name")

	def por_email(self, ator):
		return frappe.get_all("E-mail Simulado", {"destino": ator.email, **DO_FRETE}, pluck="texto", order_by="creation, name")

	def cnpj_da_empresa(self, ator):
		return frappe.db.get_value("Empresa", ator.empresa, "cnpj")

	def recusa(self, texto, ator, funcao, *args, **dados):
		with self.assertRaisesRegex(frappe.ValidationError, texto) as erro:
			self.como(ator, funcao, *args, **dados)
		frappe.db.rollback()
		return str(erro.exception)


class TestBloqueio(ComModeracao):
	def test_as_filas_do_desk_tem_o_nome_com_acento(self):
		for nome, na_tela in ((DENUNCIA, "Denúncia"), ("Ocorrencia", "Ocorrência"), ("Contestacao do Pagamento", "Contestação do Pagamento"), ("Parametros do Frete", "Parâmetros do Frete")):
			self.assertTrue(frappe.db.exists("DocType", nome))
			self.assertEqual(_(nome, "pt-BR"), na_tela)

	def test_so_a_equipe_da_plataforma_bloqueia(self):
		for ator in (self.eu, self.empresa):
			with self.assertRaises(frappe.PermissionError):
				self.bloquear(self.eu.cpf, ator=ator)
			self.assertIn(self.pela_api(ator, f"/api/resource/{BLOQUEIO}").status_code, (403,))
		self.assertEqual(frappe.db.count(BLOQUEIO), 0)

	def test_o_caminhoneiro_bloqueado_nao_pega_frete_novo_por_porta_nenhuma(self):
		imediato, com_candidatura, outra = self.imediato(), self.publicar()["name"], self.publicar()["name"]
		candidatura = self.como(self.eu, contratacao.candidatar, com_candidatura, valor=PISO)["name"]
		de_convite, sem_convite = self.publicar(modalidade="Convite")["name"], self.publicar(modalidade="Convite")["name"]
		convite = self.como(self.empresa, contratacao.convidar, de_convite, self.eu.cpf)["name"]

		doc = self.bloquear(self.eu.cpf)

		for funcao, args in (
			(contratacao.aceitar, (imediato, PISO)), (contratacao.candidatar, (outra, PISO)), (contratacao.responder, (convite, 1, PISO)),
		):  # fmt: skip
			with self.subTest(funcao.__name__):
				texto = self.recusa("bloqueou Frete novo", self.eu, funcao, *args)
				self.assertIn("Fraude", texto)
				self.assertIn(CONTINUAM, texto)
		for funcao, args in ((contratacao.escolher, (candidatura,)), (contratacao.convidar, (sem_convite, self.eu.cpf))):
			with self.subTest(funcao.__name__):  # a Empresa não fica sabendo do bloqueio
				self.assertNotIn("bloque", self.recusa("Este Contratado não pode fechar", self.empresa, funcao, *args).lower())
		self.assertIn("bloqueou Frete novo", self.como(self.eu, contratacao.condicoes, imediato)["impedimento"])
		self.assertEqual(frappe.db.count("Frete", {"situacao": "Contratado"}), 0)
		self.como(self.eu, contratacao.responder, convite, 0)  # recusar e retirar continuam
		self.como(self.eu, contratacao.retirar, candidatura)

		doc.update({"situacao": "Liberado", "liberacao": "Documento conferido."})
		doc.save()
		self.assertEqual(self.aceitar(imediato)["situacao"], "Contratado")
		self.assertEqual(self.acoes(doc), ["Frete novo bloqueado", "Frete novo liberado"])
		self.assertIn("Documento conferido.", self.textos(self.eu)[-1])
		fora = " ".join(self.por_email(self.eu))  # o que a equipe escreveu e o motivo falam da pessoa: não saem do app (#121)
		self.assertIn("Leia a resposta inteira no app, em Avisos.", fora)
		for so_no_app in ("Documento conferido.", "Fato fictício do teste.", "Fraude"):
			self.assertNotIn(so_no_app, fora)

	def test_a_empresa_bloqueada_nao_publica_nem_contrata_e_sai_do_mural(self):
		imediato, com_candidatura = self.imediato(), self.publicar()["name"]
		candidatura = self.como(self.eu, contratacao.candidatar, com_candidatura, valor=PISO)["name"]
		de_convite = self.publicar(modalidade="Convite")["name"]

		self.bloquear(self.cnpj_da_empresa(self.empresa), "Documento falso")

		for funcao, args, dados in (
			(carga.publicar, (), self.dados()), (carga.mudar_valor, (imediato, PISO + 100), {}),
			(contratacao.escolher, (candidatura,), {}), (contratacao.convidar, (de_convite, self.eu.cpf), {}),
		):  # fmt: skip
			with self.subTest(funcao.__name__):
				self.assertIn("Documento falso", self.recusa("bloqueou Frete novo para a sua Empresa", self.empresa, funcao, *args, **dados))
		self.assertEqual(self.no_mural(), [])
		for funcao in (contratacao.aceitar, contratacao.candidatar):  # quem pega não fica sabendo o motivo
			nome = imediato if funcao is contratacao.aceitar else com_candidatura
			self.assertNotIn("bloque", self.recusa("Esta Empresa não pode fechar", self.eu, funcao, nome, PISO).lower())
		self.assertEqual(frappe.db.count("Frete"), 0)

	def test_a_transportadora_bloqueada_nao_pega_frete(self):
		nome = self.imediato()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login que vem é uma requisição de verdade
		outra = self.gestor()
		self.bloquear(self.cnpj_da_empresa(outra))
		self.recusa("para a sua Empresa", outra, contratacao.aceitar, nome, PISO)

	def test_a_pessoa_bloqueada_nao_age_por_uma_empresa(self):
		imediato, com_candidatura = self.imediato(), self.publicar()["name"]
		candidatura = self.como(self.eu, contratacao.candidatar, com_candidatura, valor=PISO)["name"]
		de_convite = self.publicar(modalidade="Convite")["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login que vem é uma requisição de verdade
		outra = self.gestor()
		for ator in (self.empresa, outra):
			self.bloquear(ator.cpf)

		for ator, funcao, args, dados in (
			(self.empresa, carga.publicar, (), self.dados()), (self.empresa, carga.mudar_valor, (imediato, PISO + 100), {}),
			(self.empresa, contratacao.escolher, (candidatura,), {}), (self.empresa, contratacao.convidar, (de_convite, self.eu.cpf), {}),
			(outra, contratacao.aceitar, (imediato, PISO), {}), (outra, contratacao.candidatar, (com_candidatura, PISO), {}),
		):  # fmt: skip
			with self.subTest(funcao.__name__):
				self.recusa("bloqueou Frete novo para você", ator, funcao, *args, **dados)
		# A Empresa não está bloqueada: o anúncio dela segue valendo para quem pega.
		self.assertEqual(self.aceitar(imediato)["situacao"], "Contratado")

	def test_cnpj_do_tac_bloqueia_a_pessoa(self):
		self.assertEqual(self.bloquear(self.cnpj()).documento, self.eu.cpf)
		self.recusa("bloqueou Frete novo", self.eu, contratacao.aceitar, self.imediato(), PISO)
		with self.assertRaisesRegex(frappe.ValidationError, "Não há cadastro"):
			self.bloquear("52998224725")

	def test_bloqueio_que_entra_enquanto_o_aceite_espera_a_trava_barra_o_aceite(self):
		"""O aceite confere tudo e para na trava da Carga; o bloqueio é gravado nessa hora, e a releitura dentro da trava o pega."""
		nome = self.imediato()
		(resposta,) = self.ao_mesmo_tempo(
			[(self.eu, "aceitar", {"carga": nome, "valor": PISO})], segurar=[("Carga", nome)], no_meio=lambda: self.bloquear(self.eu.cpf)
		)
		self.assertIn("bloqueou Frete novo", str(resposta.json))
		self.assertEqual((frappe.db.count("Frete"), self.situacao("Carga", nome)), (0, "Publicada"))

	def test_o_que_estava_em_curso_continua(self):
		"""O Frete fechado antes, a Nota dele e a de fora do app: criar, emitir e encerrar, com as ações do Emissor."""
		frete = self.aceitar(self.imediato())["name"]
		antes = self.emitir_e_processar(self.nova_nota())
		self.enfileirar.reset_mock()
		self.bloquear(self.eu.cpf)
		self.bloquear(self.cnpj_da_empresa(self.empresa))

		for ator in (self.eu, self.empresa):
			(meu,) = self.como(ator, contratacao.meus)["fretes"]
			self.assertEqual((meu["name"], meu["situacao"]), (frete, "Contratado"))
			self.assertEqual(self.como(ator, carga.ler, meu["carga"])["situacao"], "Contratada")
		self.assertEqual(self.pedir(antes.name, "Encerrar").situacao, "Encerrada")
		self.enfileirar.reset_mock()
		self.assertEqual(self.emitir_e_processar(self.nova_nota()).situacao, "Autorizada")  # frete de fora do app: só a Nota


class TestRecurso(ComModeracao):
	def meus(self, ator=None):
		return self.como(ator or self.eu, moderacao.meus_bloqueios)

	def recorrer(self, bloqueio, ator=None, texto="Fui eu mesmo, tenho os contratos."):
		(lido,) = self.como(ator or self.eu, moderacao.recorrer, bloqueio, texto)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return lido

	def test_fraude_documento_falso_e_ordem_judicial_valem_na_hora_e_o_resto_so_depois_do_prazo_do_recurso(self):
		nome = self.imediato(paradas=self.longe())
		for motivo in ("Fraude", "Documento falso", "Ordem judicial"):
			with self.subTest(motivo), self.freeze_time("2027-03-01 10:00:00"):
				doc = self.bloquear(self.eu.cpf, motivo)
				self.recusa("bloqueou Frete novo", self.eu, contratacao.aceitar, nome, PISO)
				doc.update({"situacao": "Liberado", "liberacao": "Outro caso do teste."})
				doc.save()
		with self.freeze_time("2027-03-01 11:00:00"):  # depois dos avisos de cima
			self.bloquear(self.eu.cpf, "Uso em desacordo com os termos")
			self.assertIn("08/03/2027", self.textos(self.eu)[-1])  # até quando recorrer
			(lido,) = self.meus()
			self.assertEqual((lido["em_vigor"], str(lido["vale_em"]), lido["pode_recorrer"]), (False, "2027-03-09 00:00:00", True))
			self.assertIsNone(self.como(self.eu, contratacao.condicoes, nome)["impedimento"])
		with self.freeze_time("2027-03-08 23:59:00"):
			self.assertIsNone(self.como(self.eu, contratacao.condicoes, nome)["impedimento"])
		with self.freeze_time("2027-03-09 00:00:01"):
			self.recusa("bloqueou Frete novo", self.eu, contratacao.aceitar, nome, PISO)
			(lido,) = self.meus()
			self.assertEqual((lido["em_vigor"], lido["pode_recorrer"]), (True, False))

	def longe(self):
		"""Paradas em 2027-04, para a Carga continuar aberta nas datas dos testes."""
		coleta, entrega = self.paradas()
		coleta.update({"janela_inicio": "2027-04-05 08:00", "janela_fim": "2027-04-06 18:00"})
		entrega.update({"janela_inicio": "2027-04-08 08:00", "janela_fim": "2027-04-09 18:00"})
		return [coleta, entrega]

	def test_recurso_em_ate_7_dias_e_decisao_em_5_dias_corridos(self):
		with self.freeze_time("2027-03-01 10:00:00"):  # segunda-feira
			bloqueio = self.bloquear(self.eu.cpf).name
		with self.freeze_time("2027-03-05 10:00:00"):  # sexta-feira
			with self.assertRaisesRegex(frappe.ValidationError, "Escreva o seu recurso"):
				self.recorrer(bloqueio, texto="  ")
			lido = self.recorrer(bloqueio)
			self.assertEqual((lido["recurso"]["situacao"], str(lido["recurso"]["decidir_ate"])), ("Aberta", "2027-03-10 23:59:59"))
			self.assertFalse(lido["pode_recorrer"])
			with self.assertRaisesRegex(frappe.ValidationError, "já recorreu"):
				self.recorrer(bloqueio)
		with self.freeze_time("2027-03-01 10:00:00"):
			outro = self.bloquear(self.empresa.cpf).name
		with self.freeze_time("2027-03-08 23:00:00"):  # o sétimo dia ainda vale
			self.assertTrue(self.meus(self.empresa)[0]["pode_recorrer"])
		with self.freeze_time("2027-03-09 08:00:00"), self.assertRaisesRegex(frappe.ValidationError, "prazo do recurso acabou"):
			self.recorrer(outro, self.empresa)

	def test_a_equipe_decide_o_recurso_na_fila_com_o_fundamento(self):
		bloqueio = self.bloquear(self.eu.cpf)
		self.recorrer(bloqueio.name)
		bloqueio.reload()
		bloqueio.update({"situacao": "Liberado", "liberacao": "Por fora da fila."})
		with self.assertRaisesRegex(frappe.ValidationError, "recurso aberto"):
			bloqueio.save()
		frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "Escreva"):
			self.decidir(RECURSO, bloqueio.name, "Mantido", resposta="")
		frappe.db.rollback()

		doc = self.decidir(RECURSO, bloqueio.name, "Mantido", resposta="Os contratos não batem.")
		self.assertEqual(doc.decidido_por, "Administrator")
		self.assertIn("Os contratos não batem.", self.textos(self.eu)[-1])
		self.assertEqual(self.meus()[0]["recurso"]["resposta"], "Os contratos não batem.")
		self.assertTrue(self.meus()[0]["em_vigor"])

		self.decidir(RECURSO, bloqueio.name, "Liberado", resposta="A equipe reviu e errou.")
		self.assertEqual(self.meus(), [])
		self.assertEqual(self.acoes(doc), ["Recurso do bloqueio recebido", "Recurso do bloqueio decidido", "Recurso do bloqueio decidido"])
		self.assertEqual(self.acoes(bloqueio), ["Frete novo bloqueado", "Frete novo liberado"])
		self.assertEqual(self.aceitar(self.imediato())["situacao"], "Contratado")

	def test_fora_dos_tres_motivos_o_recurso_segura_o_bloqueio_ate_a_decisao(self):
		with self.freeze_time("2027-03-01 10:00:00"):
			bloqueio = self.bloquear(self.eu.cpf, "Uso em desacordo com os termos").name
			self.recorrer(bloqueio)
		with self.freeze_time("2027-03-20 10:00:00"):
			self.assertFalse(self.meus()[0]["em_vigor"])
			self.decidir(RECURSO, bloqueio, "Mantido")
			self.assertTrue(self.meus()[0]["em_vigor"])

	def test_o_gestor_recorre_pela_empresa_e_ninguem_le_nem_recorre_do_que_e_de_outro(self):
		bloqueio = self.bloquear(self.cnpj_da_empresa(self.empresa)).name
		self.assertEqual(self.meus(), [])
		with self.assertRaises(frappe.PermissionError):
			self.recorrer(bloqueio)
		(lido,) = self.meus(self.empresa)
		self.assertEqual((lido["name"], lido["da_empresa"]), (bloqueio, True))
		self.assertEqual(self.recorrer(bloqueio, self.empresa)["recurso"]["situacao"], "Aberta")
		for ator in (self.eu, self.empresa):
			self.assertEqual(self.pela_api(ator, f"/api/resource/{RECURSO}").status_code, 403)


class TestDenuncia(ComModeracao):
	def denunciar(self, nome, ator=None, motivo="Golpe ou Empresa falsa", relato="Pediram PIX antes da coleta, falei com o João."):
		self.como(ator or self.eu, moderacao.denunciar, nome, motivo, relato)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return frappe.get_last_doc(DENUNCIA, {"carga": nome})

	def minhas(self, ator=None):
		return self.como(ator or self.eu, moderacao.minhas_denuncias)

	def test_a_pessoa_denuncia_e_a_denuncia_entra_na_fila_com_24_horas_corridas(self):
		nome = self.publicar()["name"]
		with self.freeze_time("2026-12-26 22:00:00"):  # sábado à noite: as horas correm do mesmo jeito
			with self.assertRaisesRegex(frappe.ValidationError, "Conte o que está errado"):
				self.denunciar(nome, relato=" ")
			doc = self.denunciar(nome)
			self.assertEqual((doc.origem, doc.situacao, str(doc.decidir_ate)), ("App", "Aberta", "2026-12-27 22:00:00"))
			with self.assertRaisesRegex(frappe.ValidationError, "já denunciou"):
				self.denunciar(nome)
		(minha,) = self.minhas()
		self.assertEqual((minha["carga"], minha["rota"], minha["situacao"]), (nome, "Goiânia/GO para São Paulo/SP", "Aberta"))
		self.assertIn("recebemos a sua denúncia", self.textos(self.eu)[-1].lower())  # Decreto 8.771, art. 16-E, I
		self.assertEqual(self.acoes(doc), ["Denúncia recebida"])
		self.assertEqual(self.nomes_no_mural(), [nome])  # só a decisão da equipe tira

	def test_anuncio_retirado_nao_volta_ao_mural_quando_o_frete_cai(self):
		nome = self.imediato(valor=6160)
		denuncia = self.denunciar(nome)
		frete = self.aceitar(nome, valor=6160, reboques=[self.reboque()])["name"]
		self.decidir(DENUNCIA, denuncia.name, "Procedente")
		self.assertEqual(frappe.db.get_value("Frete", frete, "situacao"), "Contratado")  # o Frete fechado continua
		self.tabela_ficticia(aumento=1)  # a Carga ainda chega ao piso, como em test_ciot: sem a denúncia, voltaria
		self.como(self.eu, ciot.desistir, frete)
		self.assertEqual(self.nomes_no_mural(), [])
		detalhe = self.como(self.empresa, carga.ler, nome)
		self.assertEqual((detalhe["situacao"], detalhe["retirada"]), ("Pausada", True))
		self.assertIn("Retirada do Mural pela plataforma", detalhe["motivo_da_pausa"])
		self.decidir(DENUNCIA, denuncia.name, "Improcedente", resposta="Revimos: a Empresa existe.")
		self.assertEqual(self.nomes_no_mural(), [nome])

	def test_procedente_tira_do_mural_e_avisa_os_dois_sem_dizer_quem_denunciou(self):
		nome, aberto = self.imediato(), self.publicar()["name"]
		doc = self.denunciar(nome)
		with self.assertRaisesRegex(frappe.ValidationError, "Escreva"):
			self.decidir(DENUNCIA, doc.name, "Procedente", resposta=" ")
		frappe.db.rollback()

		doc = self.decidir(DENUNCIA, doc.name, "Procedente", resposta="A Empresa não existe neste endereço.")

		self.assertEqual(self.nomes_no_mural(), [aberto])
		self.recusa("não está mais disponível", self.eu, contratacao.aceitar, nome, PISO)
		(minha,) = self.minhas()
		self.assertEqual((minha["situacao"], minha["resposta"]), ("Procedente", "A Empresa não existe neste endereço."))
		quem_denunciou, a_empresa = self.textos(self.eu)[-1], self.textos(self.empresa)[-1]
		for texto in (quem_denunciou, a_empresa):  # o fundamento e como contestar: Decreto 8.771, art. 16-E, II, a
			self.assertIn("A Empresa não existe neste endereço.", texto)
			self.assertIn("Se discordar", texto)
		for ator in (self.eu, self.empresa):  # no e-mail, onde ler o fundamento e como contestar
			fora = self.por_email(ator)[-1]
			self.assertNotIn("A Empresa não existe neste endereço.", fora)
			self.assertRegex(fora, r"(?s)no app, em Avisos.*Se discordar")
		detalhe = self.como(self.empresa, carga.ler, nome)
		self.assertEqual((detalhe["situacao"], detalhe["retirada"]), ("Pausada", True))
		tudo_da_empresa = a_empresa + frappe.as_json(detalhe) + frappe.as_json(self.minhas(self.empresa))
		for pista in ("João", "PIX antes", self.eu.cpf, self.eu.email, doc.denunciante, self.eu.usuario, "ZE DA ESTRADA"):
			self.assertNotIn(pista, tudo_da_empresa)
		for ator in (self.eu, self.empresa):
			self.assertEqual(self.pela_api(ator, f"/api/resource/{DENUNCIA}/{doc.name}").status_code, 403)
		self.recusa("retirado do Mural pela plataforma", self.empresa, carga.mudar_valor, nome, PISO + 100)
		self.assertEqual(self.acoes(doc), ["Denúncia recebida", "Denúncia decidida"])

	def test_improcedente_mantem_o_anuncio_e_a_equipe_pode_rever(self):
		nome = self.publicar()["name"]
		doc = self.denunciar(nome)
		avisos_da_empresa = len(self.textos(self.empresa))
		self.decidir(DENUNCIA, doc.name, "Improcedente", resposta="O valor está acima do piso.")
		self.assertEqual(self.nomes_no_mural(), [nome])
		self.assertIn("O valor está acima do piso.", self.textos(self.eu)[-1])
		self.assertEqual(len(self.textos(self.empresa)), avisos_da_empresa)  # nada mudou para ela

		self.decidir(DENUNCIA, doc.name, "Procedente")
		self.assertEqual(self.nomes_no_mural(), [])
		self.decidir(DENUNCIA, doc.name, "Improcedente", resposta="A Empresa mostrou o contrato.")
		self.assertEqual(self.nomes_no_mural(), [nome])
		for ator in (self.eu, self.empresa):  # a revisão vai aos dois: Decreto 8.771, art. 16-E, II, c
			self.assertIn("A Empresa mostrou o contrato.", self.textos(ator)[-1])
		with self.assertRaisesRegex(frappe.ValidationError, "já foi decidido"):
			self.decidir(DENUNCIA, doc.name, "Aberta")

	def test_frete_ja_fechado_continua_depois_da_denuncia_procedente(self):
		nome = self.imediato()
		frete = self.aceitar(nome)["name"]
		doc = self.denunciar(nome)
		self.decidir(DENUNCIA, doc.name, "Procedente")
		self.assertEqual((self.situacao("Carga", nome), self.situacao("Frete", frete)), ("Contratada", "Contratado"))

	def test_notificacao_da_antt_entra_na_mesma_fila_e_conta_da_hora_em_que_chegou(self):
		nome, chegou = self.publicar()["name"], add_to_date(now_datetime(), hours=-3).replace(microsecond=0)
		dados = {"doctype": DENUNCIA, "carga": nome, "motivo": "Valor abaixo do piso ou sem valor", "relato": "Ofício fictício 1/2026"}
		doc = frappe.get_doc({**dados, "recebida_em": chegou}).insert()
		self.assertEqual((doc.origem, doc.decidir_ate), ("Notificação da ANTT", add_to_date(chegou, hours=24)))
		with self.assertRaisesRegex(frappe.ValidationError, "ainda não chegou"):
			frappe.get_doc({**dados, "recebida_em": add_to_date(now_datetime(), hours=1)}).insert()
		self.decidir(DENUNCIA, doc.name, "Procedente", resposta="Valor abaixo do piso da ANTT.")
		self.assertEqual(self.nomes_no_mural(), [])
		self.assertIn("Valor abaixo do piso da ANTT.", self.textos(self.empresa)[-1])
		self.assertEqual(self.acoes(doc), ["Notificação da ANTT recebida", "Denúncia decidida"])

	def test_so_denuncia_o_que_pode_ver_e_com_o_frete_ligado(self):
		de_convite = self.publicar(modalidade="Convite")["name"]
		with self.assertRaises(frappe.PermissionError):
			self.denunciar(de_convite)
		self.configurar(frete_ligado=0)
		for funcao, args in ((moderacao.denunciar, (de_convite, "Outro", "x")), (moderacao.minhas_denuncias, ()), (moderacao.meus_bloqueios, ()), (moderacao.recorrer, ("x", "x"))):
			with self.assertRaisesRegex(frappe.PermissionError, "ainda não está aberto"):
				self.como(self.eu, funcao, *args)

	def test_quem_exclui_a_conta_sai_da_denuncia(self):
		doc = self.denunciar(self.publicar()["name"])
		moderacao.ao_excluir_conta(doc.denunciante, [])
		self.assertIsNone(frappe.db.get_value(DENUNCIA, doc.name, "denunciante"))


class TestFilas(ComModeracao):
	def test_prazo_vencido_de_cada_fila_gera_alerta_no_desk_e_a_decisao_fecha(self):
		nome = self.publicar()["name"]
		self.como(self.eu, moderacao.denunciar, nome, "Outro", "Relato fictício")
		bloqueio = self.bloquear(self.empresa.cpf).name
		self.como(self.empresa, moderacao.recorrer, bloqueio, "Texto fictício")
		denuncia = frappe.get_last_doc(DENUNCIA, {"carga": nome})
		for doctype, pedido, decisao in ((DENUNCIA, denuncia.name, "Improcedente"), (RECURSO, bloqueio, "Mantido")):
			alerta = {"alvo": filas.FILAS[doctype], "resolvido_em": ["is", "not set"]}
			vence = frappe.db.get_value(doctype, pedido, "decidir_ate")
			with self.subTest(doctype):
				for quando, abertos in ((-1, 0), (1, 1), (60, 1)):  # um Alerta só
					with self.freeze_time(add_to_date(vence, seconds=quando)):
						filas.conferir()
					self.assertEqual(frappe.db.count("Alerta", alerta), abertos, quando)
				self.decidir(doctype, pedido, decisao)
				with self.freeze_time(add_to_date(vence, seconds=120)):
					filas.conferir()
				self.assertEqual(frappe.db.count("Alerta", alerta), 0)

	def test_as_filas_ficam_juntas_no_menu_frete_no_mesmo_formato(self):
		self.assertNotIn("Frete", get_module_sidebars())  # sem um segundo menu, montado pelo Frappe, com as filas soltas
		itens = [i.link_to for i in frappe.get_doc("Sidebar", "Emissor").items if i.link_to]
		lugares = [itens.index(d) for d in filas.FILAS]
		self.assertEqual(sorted(lugares), list(range(min(lugares), min(lugares) + len(lugares))))
		for doctype in filas.FILAS:
			meta = frappe.get_meta(doctype)
			decidido = "conferido" if doctype == "Validacao do Caminhoneiro" else "decidido"  # o app também confere sozinho
			for campo in ("situacao", "resposta", "decidir_ate", f"{decidido}_em", f"{decidido}_por"):
				self.assertTrue(meta.has_field(campo), f"{doctype}.{campo}")
			self.assertIn(filas.PENDENTE.get(doctype, "Aberta"), meta.get_field("situacao").options.split("\n"))
			self.assertEqual((meta.sort_field, meta.sort_order), ("decidir_ate", "ASC"))
