"""Agenda e descanso (#96), pelas ações do app e pela fila no Desk.

A conta de horas está em test_jornada. Aqui o banco, a trava, o simulador da rota e o e-mail são os de verdade dos testes:
Goiânia a São Paulo, 780 km, 13 h de direção (FICTÍCIO, 60 km/h). O Frete `ida` termina em São Paulo, no pior caso, às
08:00 do quarto dia, e a `volta` começa em São Paulo.
"""

from unittest.mock import patch

import frappe
from frappe.utils import get_datetime

from rota.frete import agenda, cadastro, ciot, contratacao, filas, trajeto
from rota.frete.test_contratar import ComContrato
from rota.frete.test_publicar_carga import PISO, em
from rota.nucleo import adaptadores, cadastro as cadastro_do_nucleo

GOIANIA = {"cep": "74000-000", "latitude": -16.68, "longitude": -49.26, "municipio": "Goiânia", "uf": "GO"}
SAO_PAULO = {"cep": "01000-000", "latitude": -23.55, "longitude": -46.63, "municipio": "São Paulo", "uf": "SP"}


class ComAgenda(ComContrato):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Singles", {"doctype": "Parametros do Frete"})
		frappe.clear_document_cache("Parametros do Frete", "Parametros do Frete")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a limpeza de cima começa desfazendo o que não foi gravado
		super().tearDown()

	def ida(self, ator=None):
		return self.aceitar(self.imediato(), ator)

	def volta(self, coleta_ate, modalidade="Aceite imediato", entrega=(5, 7), **mudancas):
		"""Coleta em São Paulo com a janela até `coleta_ate` do quarto dia. A `ida` termina lá às 08:00."""
		return self.publicar(modalidade=modalidade, paradas=[
			{"tipo": "Coleta", **SAO_PAULO, "endereco": "Rua Fictícia, 10", "janela_inicio": em(4, "07:00"), "janela_fim": em(4, coleta_ate), "tem_internet": 1},
			{"tipo": "Entrega", **GOIANIA, "endereco": "Rua Fictícia, 20", "janela_inicio": em(entrega[0]), "janela_fim": em(entrega[1]), "tem_internet": 1},
		], **mudancas)["name"]  # fmt: skip

	def condicoes(self, nome, ator=None, **escolha):
		return self.como(ator or self.eu, contratacao.condicoes, nome, **escolha)

	def pedir(self, nome, ator=None, pedido="Entrego de manhã cedo"):
		return self.como(ator or self.eu, agenda.pedir_revisao, nome, pedido)

	def decidir(self, nome, situacao, resposta="Conferido com a entrega.", ator=None):
		"""A equipe no formulário do Desk."""
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Revisao da Agenda", {"carga": nome, "caminhoneiro": frappe.db.get_value("Caminhoneiro", {"cpf": (ator or self.eu).cpf})})
		doc.update({"situacao": situacao, "resposta": resposta}).save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return doc

	def parametros(self, **mudancas):
		frappe.set_user("Administrator")
		frappe.get_doc("Parametros do Frete").update(mudancas).save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit


class TestBloqueio(ComAgenda):
	def test_com_8_horas_de_folga_entre_duas_viagens_a_agenda_bloqueia_e_com_11_passa(self):
		self.ida()
		curta, certa = self.volta("16:00"), self.volta("19:00")
		with self.assertRaisesRegex(agenda.AgendaBloqueada, r"não cabe na sua agenda.*Goiânia/GO para São Paulo/SP pode terminar só em .* 08:00.*seria em .* 19:00.*11 horas seguidas"):
			self.aceitar(curta)
		self.assertEqual((self.situacao("Carga", curta), frappe.db.count("Frete")), ("Publicada", 1))
		self.assertEqual(self.aceitar(certa)["situacao"], "Contratado")

	def test_no_mesmo_horario_o_motivo_conta_a_estrada_vazia_ate_a_coleta(self):
		self.ida()
		# 08:00 do quarto dia mais 11 h, mais 13 h de volta a Goiânia com o descanso no meio: 22:00 do quinto.
		self.assertRegex(self.condicoes(self.imediato())["agenda"]["motivo"], f"seria em {get_datetime(em(5)):%d/%m/%Y} 22:00")

	def test_dois_locais_do_mesmo_cep_nao_contam_como_o_mesmo_lugar(self):
		self.ida()
		self.assertIsNone(self.condicoes(self.volta("19:00"))["agenda"])  # coleta no portão em que a ida termina
		# Outro portão do mesmo CEP, FICTÍCIO: o simulador dá 50 km de rua, 50 minutos, por trecho no mesmo CEP.
		with patch.dict(SAO_PAULO, latitude=-23.65):
			longe = self.volta("19:00")
		self.assertIn(" 19:50", self.condicoes(longe)["agenda"]["motivo"])

	def test_a_tela_mostra_o_motivo_antes_de_a_pessoa_tocar_e_nunca_da_ordem_de_jornada(self):
		self.ida()
		motivo = self.condicoes(self.volta("16:00"))["agenda"]["motivo"]
		self.assertIn("não cabe na sua agenda", motivo)
		self.assertNotRegex(motivo.lower(), r"\b(descanse|pare|durma|saia|dirija|você deve|você precisa)\b")
		self.assertIsNone(self.condicoes(self.volta("19:00"))["agenda"])

	def test_o_prazo_da_propria_carga_sem_lugar_para_o_descanso_bloqueia(self):
		# 13 h de direção pedem um descanso no meio: sai 07:00 do quarto dia e chega 10:00 do quinto; o prazo é 08:00.
		with self.assertRaisesRegex(agenda.AgendaBloqueada, r"primeira hora da coleta.* 10:00.* 08:00"):
			self.aceitar(self.volta("19:00", entrega=(4, 5)))

	def test_a_candidatura_e_o_convite_bloqueiam_igual(self):
		self.ida()
		com_candidatura, convite = self.volta("16:00", "Candidatura"), self.volta("16:00", "Convite")
		with self.assertRaises(agenda.AgendaBloqueada):
			self.como(self.eu, contratacao.candidatar, com_candidatura, valor=PISO)
		self.assertEqual(frappe.db.count("Candidatura"), 0)
		frete = self.como(self.empresa, contratacao.convidar, convite, self.eu.cpf)["name"]
		with self.assertRaises(agenda.AgendaBloqueada):
			self.como(self.eu, contratacao.responder, frete, 1, valor=PISO)
		self.assertEqual(self.como(self.eu, contratacao.responder, frete, 0)["situacao"], "Cancelado")  # recusar segue livre

	def test_o_candidato_que_fechou_outro_frete_nao_e_escolhido_a_empresa_nao_ve_o_motivo_e_ele_e_avisado(self):
		nome = self.volta("16:00", "Candidatura")
		minha = self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["name"]
		self.ida()
		with self.assertRaisesRegex(frappe.ValidationError, "Escolha outro") as recusa:
			self.como(self.empresa, contratacao.escolher, minha)
		self.assertNotIn("agenda", str(recusa.exception))
		self.assertEqual((self.situacao("Candidatura", minha), self.situacao("Carga", nome)), ("Enviada", "Publicada"))
		assunto = "A sua agenda não deixou fechar"
		[aviso] = frappe.get_all("Aviso", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}), "assunto": assunto}, pluck="texto")
		self.assertIn("não cabe na sua agenda", aviso)
		[fora] = frappe.get_all("E-mail Simulado", {"destino": self.eu.email, "assunto": assunto}, pluck="texto")
		self.assertNotIn("não cabe na sua agenda", fora)  # o motivo conta os outros Fretes dele (#121)

	def test_a_soma_e_pelo_cpf_e_nao_alcanca_outra_pessoa(self):
		outro = self.outro_tac()
		self.ida()
		self.assertEqual(self.aceitar(self.volta("16:00"), outro)["situacao"], "Contratado")

	def test_sem_o_servidor_de_rota_a_tela_abre_e_o_frete_nao_fecha_sem_a_conta(self):
		nome = self.imediato()
		adaptadores.escolher_resposta("rota_de_caminhao", "Servidor de rota fora do ar")
		self.assertIsNone(self.condicoes(nome)["agenda"])
		adaptadores.escolher_resposta("rota_de_caminhao", "Servidor de rota fora do ar")
		with self.assertRaisesRegex(frappe.ValidationError, "fora do ar"):
			self.aceitar(nome)
		self.assertEqual(self.situacao("Carga", nome), "Publicada")


class TestTrocaDoCaminhao(ComAgenda):
	"""O Valhalla dá outra rota conforme os eixos (`axle_count`). Aqui, FICTÍCIO: com 5 eixos, o dobro do tempo."""

	def setUp(self):
		super().setUp()
		de_sempre = trajeto.Simulado.trechos

		def mais_lento_com_5(s, ceps, eixos):
			return [t._replace(segundos=t.segundos * (2 if eixos == 5 else 1)) for t in de_sempre(s, ceps, eixos)]

		troca = patch.object(trajeto.Simulado, "trechos", mais_lento_com_5)
		troca.start()
		self.addCleanup(troca.stop)
		dados = {"tipo": "Reboque", "placa": "TST3C33", "tara": 7000, "cap_kg": 30000, "eixos": 2, "tp_car": "02", "uf": "GO", "proprietario_sou_eu": 1}
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, **dados)
		self.reboque = frappe.db.get_value("Veiculo", {"placa": "TST3C33"})

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Veiculo", {"placa": "TST3C33"})
		super().tearDown()

	def test_a_contratacao_conta_com_o_caminhao_escolhido_e_nao_com_os_eixos_que_a_carga_pede(self):
		# Com 5 eixos, as 26 h de direção chegam no sexto dia às 13:30, e a entrega é até as 08:00. Com 3, cabe.
		escolha = {"veiculo": self.eu.veiculo, "reboques": [self.reboque]}
		nome = self.volta("19:00", entrega=(5, 6), valor=9000)
		self.assertIsNone(self.condicoes(nome)["agenda"])
		self.assertIn("depois do fim da janela", self.condicoes(nome, **escolha)["agenda"]["motivo"])
		with self.assertRaises(agenda.AgendaBloqueada):
			self.aceitar(nome, valor=9000, **escolha)

		self.como(self.eu, agenda.pedir_revisao, nome, "Entrego antes", **escolha)
		self.assertEqual(self.decidir(nome, "Liberada").eixos, 5)
		self.assertEqual(self.aceitar(nome, valor=9000, **escolha)["eixos"], 5)
		self.assertEqual(frappe.db.get_value("Carga", nome, "eixos"), 3)  # a Carga guarda os eixos que a Empresa pediu

	def test_a_candidatura_com_o_caminhao_mais_lento_bloqueia(self):
		nome = self.volta("19:00", "Candidatura", entrega=(5, 6))
		with self.assertRaises(agenda.AgendaBloqueada):
			self.como(self.eu, contratacao.candidatar, nome, valor=PISO, veiculo=self.eu.veiculo, reboques=[self.reboque])
		self.assertEqual(self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["situacao"], "Enviada")

	def test_a_selecao_e_o_convite_tambem_contam_com_o_caminhao_de_quem_leva(self):
		# As Cargas pedem 5 eixos, e o caminhão tem 3: com os eixos pedidos não caberia, com os dele cabe.
		for modalidade in ("Candidatura", "Convite"):
			with self.subTest(modalidade):
				nome = self.volta("19:00", modalidade, entrega=(5, 6), eixos=5, valor=9000)
				if modalidade == "Candidatura":
					minha = self.como(self.eu, contratacao.candidatar, nome, valor=9000)["name"]
					frete = self.como(self.empresa, contratacao.escolher, minha)
					frappe.db.set_value("Frete", frete["name"], "situacao", "Cancelado")
					frappe.db.commit()  # nosemgrep: frappe-manual-commit
				else:
					convite = self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)["name"]
					frete = self.como(self.eu, contratacao.responder, convite, 1, valor=9000)
				self.assertEqual((frete["situacao"], frete["eixos"]), ("Contratado", 3))

	def trocar(self, frete, reboques=()):
		return self.como(self.eu, ciot.trocar_caminhao, frete, veiculo=self.eu.veiculo, reboques=list(reboques))

	def test_a_troca_que_nao_cabe_e_recusada_com_o_motivo_e_aceita_revisao(self):
		# Saindo às 07:00 do quarto dia: 13 h de direção chegam no quinto; 26 h, no sexto às 13:30, com a entrega até as 08:00.
		nome = self.volta("19:00", entrega=(5, 6))
		volta = self.aceitar(nome)["name"]
		tela = self.trocar(volta, [self.reboque])
		self.assertRegex(tela["agenda"]["motivo"], "não cabe na sua agenda.*depois do fim da janela")
		self.assertEqual((tela["eixos"], frappe.db.get_value("Frete", volta, "eixos")), (3, 3))  # nada mudou

		self.como(self.eu, agenda.pedir_revisao, nome, "Entrego antes", veiculo=self.eu.veiculo, reboques=[self.reboque])
		self.assertEqual(self.trocar(volta, [self.reboque])["agenda"]["revisao"]["situacao"], "Aberta")
		self.assertEqual(self.decidir(nome, "Liberada").eixos, 5)
		self.assertIn("Confirme a troca", frappe.get_last_doc("E-mail Simulado", {"destino": self.eu.email}).texto)
		tela = self.trocar(volta, [self.reboque])
		self.assertEqual((tela["eixos"], tela.get("agenda")), (5, None))

	def test_a_liberacao_de_um_caminhao_nao_vale_para_o_mais_lento(self):
		self.ida()
		nome = self.volta("16:00", entrega=(5, 6))
		self.pedir(nome)
		self.decidir(nome, "Liberada")
		volta = self.aceitar(nome)["name"]
		tela = self.trocar(volta, [self.reboque])
		self.assertEqual((bool(tela["agenda"]["motivo"]), tela["agenda"]["revisao"]), (True, None))

	def test_depois_da_troca_a_agenda_conta_com_o_caminhao_novo(self):
		frete = self.ida()["name"]
		nome = self.volta("19:00")
		self.assertIsNone(self.condicoes(nome)["agenda"])
		self.trocar(frete, [self.reboque])  # 26 h de direção desde as 08:00 do segundo dia: acaba depois da janela da entrega
		self.assertIn("pode terminar só em", self.condicoes(nome)["agenda"]["motivo"])

	def test_com_os_mesmos_eixos_a_troca_nao_depende_do_servidor_de_rota(self):
		volta = self.ida()["name"]
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, nome=self.eu.veiculo, placa="TST2B22")
		with patch.object(trajeto.Simulado, "trechos", side_effect=ConnectionError):
			self.assertEqual(self.trocar(volta)["placas"], "TST2B22")


class TestParametros(ComAgenda):
	def test_a_equipe_aperta_no_desk_e_a_conta_segue(self):
		self.ida()
		nome = self.volta("19:00")
		self.assertIsNone(self.condicoes(nome)["agenda"])
		self.parametros(descanso=12)
		self.assertIn("12 horas seguidas", self.condicoes(nome)["agenda"]["motivo"])

	def test_o_padrao_e_o_da_spec_e_ninguem_afrouxa_alem_da_lei(self):
		p = frappe.get_doc("Parametros do Frete")
		self.assertEqual(
			(p.direcao_em_24h, p.direcao_continua, p.pausa_minutos, p.pausa_a_cada, p.descanso, p.prazo_da_revisao), (10, 5.5, 30, 6, 11, 2)
		)
		self.parametros(direcao_em_24h=12)  # o teto do TAC
		for campo, valor in (("direcao_em_24h", 13), ("direcao_continua", 6), ("pausa_minutos", 20), ("pausa_a_cada", 7), ("descanso", 8), ("jornada_do_empregado", 13)):
			with self.subTest(campo), self.assertRaisesRegex(frappe.ValidationError, "escolha de"):
				self.parametros(**{campo: valor})

	def test_o_empregado_segue_a_clt_e_a_empresa_so_baixa_o_teto(self):
		empresa = self.empresa.empresa
		self.assertEqual((agenda.regras(empresa).diaria, agenda.regras(empresa).espera_conta), (600, True))
		self.assertFalse(agenda.regras().espera_conta)
		self.assertEqual(self.como(self.empresa, agenda.salvar_jornada, 8), {"jornada": 8})
		self.assertEqual(agenda.regras(empresa).diaria, 480)
		with self.assertRaisesRegex(frappe.ValidationError, "só pode baixar"):
			self.como(self.empresa, agenda.salvar_jornada, 11)
		self.parametros(jornada_do_empregado=7)  # a equipe baixou depois: vale o menor
		self.assertEqual(agenda.regras(empresa).diaria, 420)
		self.como(self.empresa, agenda.salvar_jornada)
		self.assertEqual(agenda.regras(empresa).diaria, 420)
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, agenda.salvar_jornada, 6)


class TestRevisao(ComAgenda):
	def test_quem_nao_chega_a_coleta_cumprindo_o_descanso_e_bloqueado_e_pode_pedir_revisao(self):
		self.ida()
		nome = self.volta("16:00")
		with self.assertRaises(agenda.AgendaBloqueada):
			self.aceitar(nome)
		pedida = self.pedir(nome)
		self.assertEqual(pedida["revisao"]["situacao"], "Aberta")
		self.assertIn("não cabe na sua agenda", pedida["motivo"])  # segue bloqueado enquanto ninguém decide
		with self.assertRaises(agenda.AgendaBloqueada):
			self.aceitar(nome)
		with self.assertRaisesRegex(frappe.ValidationError, "já pediu"):
			self.pedir(nome)

		with self.assertRaisesRegex(frappe.ValidationError, "Resposta ao caminhoneiro"):
			self.decidir(nome, "Liberada", resposta="")
		doc = self.decidir(nome, "Liberada", resposta="A entrega terminou às 05:00.")
		self.assertEqual((doc.decidido_por, doc.pedido), ("Administrator", "Entrego de manhã cedo"))
		self.assertIn("Revisão da sua agenda", self.avisos_por_email(self.eu))
		vista = self.condicoes(nome)["agenda"]
		self.assertEqual((vista["motivo"], vista["revisao"]["resposta"]), (None, "A entrega terminou às 05:00."))
		self.assertEqual(self.aceitar(nome)["situacao"], "Contratado")

	def test_mantida_segue_bloqueada_com_a_resposta_e_nao_se_pede_de_novo(self):
		self.ida()
		nome = self.volta("16:00")
		self.pedir(nome)
		self.decidir(nome, "Mantida", resposta="A entrega só abre às 08:00.")
		vista = self.condicoes(nome)["agenda"]
		self.assertEqual((vista["revisao"]["situacao"], vista["revisao"]["resposta"]), ("Mantida", "A entrega só abre às 08:00."))
		with self.assertRaises(agenda.AgendaBloqueada):
			self.aceitar(nome)
		with self.assertRaisesRegex(frappe.ValidationError, "já pediu"):
			self.pedir(nome)

	def test_a_liberacao_vale_so_para_a_agenda_conferida(self):
		self.ida()
		nome = self.volta("16:00")
		self.pedir(nome)
		self.decidir(nome, "Liberada")
		self.aceitar(self.volta("19:00"))  # outro Frete no mesmo dia, depois da liberação
		vista = self.condicoes(nome)["agenda"]
		self.assertIsNone(vista["revisao"])
		with self.assertRaises(agenda.AgendaBloqueada):
			self.aceitar(nome)
		self.assertEqual(self.pedir(nome)["revisao"]["situacao"], "Aberta")

	def test_a_carga_nao_fica_reservada_durante_a_revisao(self):
		outro = self.outro_tac()
		self.ida()
		nome = self.volta("16:00")
		self.pedir(nome)
		self.assertIn(nome, self.nomes_no_mural(outro))
		self.assertEqual(self.aceitar(nome, outro)["situacao"], "Contratado")

	def test_carga_que_cabe_nao_tem_o_que_revisar_e_a_empresa_nao_pede(self):
		nome = self.imediato()
		with self.assertRaisesRegex(frappe.ValidationError, "cabe na sua agenda"):
			self.pedir(nome)
		with self.assertRaises(frappe.PermissionError):
			self.pedir(nome, self.empresa)

	def test_so_quem_pediu_e_a_equipe_leem_a_revisao(self):
		outro = self.outro_tac()
		self.ida()
		nome = self.volta("16:00")
		self.pedir(nome)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		lista = '/api/resource/Revisao da Agenda?fields=["*"]'
		[minha] = self.pela_api(self.eu, lista).json["data"]
		self.assertNotIn("decidido_por", minha)
		uma = f"/api/resource/Revisao da Agenda/{minha['name']}"
		self.assertEqual(self.pela_api(outro, lista).json["data"], [])
		self.assertEqual(self.pela_api(outro, uma).status_code, 403)
		self.assertNotIn(self.pela_api(self.empresa, uma).status_code, (200, 500))
		cadastro.apagar(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}), [])  # excluir a conta leva o pedido
		self.assertEqual(frappe.db.count("Revisao da Agenda"), 0)


class TestFila(ComAgenda):
	def test_o_prazo_conta_so_o_expediente(self):
		for agora, vence in (
			("2027-03-01 09:10:00", "2027-03-01 11:10:00"),  # segunda
			("2027-03-01 05:00:00", "2027-03-01 10:00:00"),  # antes de abrir
			("2027-03-01 16:00:00", "2027-03-01 18:00:00"),  # encosta no fim do dia
			("2027-03-01 17:30:00", "2027-03-02 09:30:00"),  # vira o dia
			("2027-03-05 17:00:00", "2027-03-08 09:00:00"),  # sexta para segunda
			("2027-03-06 12:00:00", "2027-03-08 10:00:00"),  # sábado
			("2027-04-20 17:00:00", "2027-04-22 09:00:00"),  # 21 de abril é feriado
		):
			with self.subTest(agora):
				self.assertEqual(filas.prazo(2, get_datetime(agora)), get_datetime(vence))

	def test_o_prazo_e_o_expediente_mudam_no_desk(self):
		self.parametros(prazo_da_revisao=4, expediente_inicio="09:00:00", expediente_fim="12:00:00")
		self.ida()
		nome = self.volta("16:00")
		vence = get_datetime(self.pedir(nome)["revisao"]["decidir_ate"])
		self.assertEqual(vence, filas.prazo(4, get_datetime(frappe.db.get_value("Revisao da Agenda", {"carga": nome}, "pedido_em"))))
		self.assertEqual(filas.prazo(4, get_datetime("2027-03-01 09:00:00")), get_datetime("2027-03-02 10:00:00"))
		with self.assertRaisesRegex(frappe.ValidationError, "expediente"):
			self.parametros(expediente_fim="08:00:00")

	def test_prazo_vencido_de_uma_fila_gera_alerta_no_desk(self):
		alerta = {"alvo": "Revisão de agenda", "resolvido_em": ["is", "not set"]}
		self.ida()
		nome = self.volta("16:00")
		vence = get_datetime(self.pedir(nome)["revisao"]["decidir_ate"])
		filas.conferir()
		self.assertFalse(frappe.db.exists("Alerta", alerta))
		with self.freeze_time(frappe.utils.add_to_date(vence, minutes=1)):
			filas.conferir()
			filas.conferir()  # um Alerta só
			self.assertEqual(frappe.db.count("Alerta", alerta), 1)
			self.assertIn("1 pedido", frappe.db.get_value("Alerta", alerta, "motivo"))
		self.decidir(nome, "Mantida")
		filas.conferir()
		self.assertFalse(frappe.db.exists("Alerta", alerta))
