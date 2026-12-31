"""A Estadia da coleta (#105), como as pessoas logadas dos dois lados e a equipe no Desk.

MariaDB de verdade e os simuladores de sempre. O João é o TAC (`self.eu`), com um caminhão de 30 t, e a Lima é a Empresa
(`self.empresa`). A espera é feita recuando a hora gravada da chegada, com o relógio parado na hora da saída.
Conta de mão: 9 horas de espera menos 5, vezes 30 t, vezes R$ 2,50 = R$ 300,00.
"""

import base64
import hashlib
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, get_datetime, getdate, now_datetime

from rota.emissor.suspensao import dias_uteis
from rota.frete import carga, contratacao, estadia, filas, nota as notas, pagamento, tabela_da_estadia
from rota.frete.test_contratar import PISO
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_pagamento import ADIANTAMENTO, FINAL, ComPagamento
from rota.frete.test_viagem import A_1_KM, ENTREGA, jpeg
from rota.nucleo import avisos, cadastro

ESTADIA = "Estadia da coleta"
MOTIVO = "O caminhão chegou às 14h, e não às 5h."


class ComEstadia(ComPagamento):
	"""O caminhão de 30 t, a tabela da ANTT e a espera; os próximos tickets usam também."""

	def setUp(self):
		super().setUp()
		tabela_da_estadia.semear()
		self.capacidade(30000)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for foto in frappe.get_all("File", {"attached_to_doctype": "Estadia"}, pluck="name"):
			frappe.delete_doc("File", foto, force=True)
		for doctype in ("Estadia", "Valor da Estadia"):
			frappe.db.delete(doctype)
		tabela_da_estadia.semear()
		frappe.db.delete("Alerta", {"alvo": "Estadias contestadas"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		super().tearDown()

	def capacidade(self, kg, ator=None):
		frappe.db.set_value("Veiculo", (ator or self.eu).veiculo, "cap_kg", kg)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def valor_da_antt(self, **mudancas):
		"""Vale desde ontem: antes das 9 da manhã, a chegada de 9 horas atrás é de ontem."""
		doc = frappe.get_doc({
			"doctype": "Valor da Estadia", "vigencia_inicio": add_to_date(getdate(), days=-1), "valor_tonelada_hora": 2.5, "carencia_horas": 5, "desconto_horas": 5,
			"fonte": "Tabela de teste FICTÍCIA", **mudancas,
		}).insert()  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return doc

	def chegou_ha(self, v, horas, i=0):
		"""A chegada já registrada aconteceu há `horas`."""
		quando = add_to_date(now_datetime(), seconds=-round(horas * 3600))
		frappe.db.set_value("Parada da Viagem", {"parent": v["name"], "parada": v["paradas"][i]["parada"]}, "chegou_em", quando)
		frappe.db.set_value("Registro da Parada", {"viagem": v["name"], "parada": v["paradas"][i]["parada"], "tipo": "Chegada"}, "hora", quando)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def esperar(self, horas=9, v=None, chegada=None, saida=None):
		"""Cheguei na coleta, `horas` parado e Liberado."""
		v = self.enviar(v or self.contratado(), **(chegada or {}))
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, horas)
			return self.enviar(v, tipo="Saída", **(saida or {}))

	def da_coleta(self, v, ator=None):
		return self.ver(v["frete"], ator)["paradas"][0]["estadia"]

	def da_nota(self, v, campo="valor_estadia"):
		return frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")}, campo)

	def contestar(self, v, motivo=MOTIVO, ator=None):
		return self.como(ator or self.empresa, estadia.contestar, self.da_coleta(v, self.empresa)["name"], motivo)

	def decidir_estadia(self, v, situacao, resposta="As fotos e o GPS confirmam o registro."):
		"""A pessoa da equipe, no formulário do Desk."""
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Estadia", {"frete": v["frete"]})
		doc.update({"situacao": situacao, "resposta": resposta})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return doc


class TestCalculo(ComEstadia):
	def test_9_horas_de_espera_dentro_do_raio_viram_estadia_e_nao_aceitam_contestacao(self):
		self.limpar_emails()
		v = self.esperar(9)
		for ator in (self.eu, self.empresa):  # os dois lados veem a conta
			e = self.da_coleta(v, ator)
			self.assertEqual((e["valor"], e["horas"], e["capacidade_kg"], e["valor_tonelada_hora"], e["desconto_horas"]), (300, 9, 30000, 2.5, 5))
			self.assertEqual((e["contestavel"], e["pode_contestar"], e["contestar_ate"]), (0, False, None))
			(texto,) = frappe.get_all("E-mail Simulado", {"destino": ator.email, "assunto": "Estadia na coleta"}, pluck="texto")
			self.assertIn("ficou parado 9 h na coleta. A Estadia é de R$ 300,00.", texto)
		with self.assertRaisesRegex(frappe.ValidationError, "não aceita contestação"):
			self.contestar(v)

	def test_a_estadia_da_coleta_ja_sai_na_primeira_nota_sem_mudar_o_frete_do_ciot(self):
		v = self.esperar(9)
		self.assertEqual((self.da_nota(v), self.da_nota(v, "valor_frete"), self.da_coleta(v)["situacao"]), (300, 6000, "No documento"))

	def test_ate_5_horas_nao_ha_estadia_e_a_fracao_conta_proporcional(self):
		self.assertIsNone(self.da_coleta(self.esperar(5)))
		self.assertEqual(frappe.db.count("Estadia"), 0)
		horas, quando = 5.6, now_datetime()
		conta = tabela_da_estadia.calcular(add_to_date(quando, seconds=-round(horas * 3600)), quando, 30000)
		self.assertEqual(conta["valor"], 45)  # 36 minutos: 0,6 x 30 x 2,50

	def test_enquanto_espera_a_tela_mostra_desde_quando_conta_e_quanto_ja_deu(self):
		v = self.enviar(self.contratado())
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 2)
			e = self.da_coleta(v)
			self.assertEqual((e["situacao"], e["valor"]), ("Contando", 0))
			self.assertEqual(get_datetime(e["conta_desde"]), add_to_date(now_datetime(), hours=3))
			self.chegou_ha(v, 9)
			self.assertEqual(self.da_coleta(v)["valor"], 300)
		self.assertEqual(frappe.db.count("Estadia"), 0)

	def test_a_capacidade_e_a_do_conjunto_e_nao_a_carga_levada(self):
		self.como(self.eu, cadastro.salvar_veiculo, nome=self.eu.veiculo, eixos=2, tp_rod="03", cap_kg=45000)  # o cavalo puxa, não carrega
		reboques = [self.reboque("TST3C33"), self.reboque("TST4D44")]
		frete = self.aceitar(self.imediato(valor=9000, eixos=6), valor=9000, reboques=reboques)["name"]
		self.registrar(frete)
		self.pedagio(frete)
		self.assertEqual(self.da_coleta(self.esperar(9, self.ver(frete)))["capacidade_kg"], 60000)

	def test_sem_a_capacidade_no_cadastro_fica_a_acertar_e_a_nota_sai_sem_ela(self):
		self.capacidade(0)
		ditos = " ".join(self.como(self.eu, contratacao.condicoes, self.imediato())["avisos"])
		self.assertIn("capacidade", ditos)
		v = self.esperar(9)
		e = self.da_coleta(v)
		self.assertEqual((e["situacao"], e["valor"], self.da_nota(v)), ("A acertar", 0, 0))
		self.assertIsNone(self.parcela(v, ESTADIA))

	def test_dois_liberados_juntos_geram_uma_estadia_so(self):
		v = self.enviar(self.contratado())
		self.chegou_ha(v, 9)
		pedidos = []
		with patch("rota.frete.test_viagem.viagem.registrar", lambda *a, **k: pedidos.append((a, k)) or {"viagem": v}):
			for _vez in range(2):
				self.enviar(v, tipo="Saída")
		pedidos = [(self.eu, "rota.frete.viagem.registrar", {"viagem": a[0], "parada": a[1], "tipo": a[2], **k}) for a, k in pedidos]
		respostas = self.ao_mesmo_tempo(pedidos, [("Carga", v["carga"])])
		self.assertEqual([r.status_code for r in respostas], [200, 200])
		self.assertEqual(frappe.db.count("Estadia", {"frete": v["frete"]}), 1)

	def test_a_api_generica_nao_le_a_estadia(self):
		self.esperar(9)
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, frappe.client.get_list, "Estadia")


class TestMotorista(ComMotorista, ComEstadia):
	"""Quem faz o Cheguei e o Liberado pode ser o Motorista (#112); quem vê e acerta o valor é quem tem o caminhão."""

	def espera_dele(self, v, ator, dono, **saida):
		"""O Motorista registra a chegada, espera 9 horas e registra a saída. Volta o que ele viu nas duas vezes."""
		self.assumir(v, ator, dono)
		na_coleta = self.enviar(v, ator=ator)
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 9)
			contando = self.ver(v["frete"], ator)
			self.assertEqual(self.da_coleta(v, dono)["situacao"], "Contando")
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			return [na_coleta, contando, self.enviar(v, tipo="Saída", ator=ator, **saida), self.ver(v["frete"], ator)]

	def sem_valor(self, v, ator, vistos):
		nome = frappe.db.get_value("Estadia", {"frete": v["frete"]})
		self.assertTrue(nome)
		self.assertEqual({p["estadia"] for tela in vistos for p in tela["paradas"]}, {None})
		avisado = [frappe.get_all("E-mail Simulado", {"destino": ator.email}, ["assunto", "texto"]), self.como(ator, avisos.meus)]
		self.assertNotIn("Estadia", str(avisado))  # nem por e-mail nem na tela Avisos (#121)
		visto = frappe.as_json([vistos, avisado])
		for segredo in ("Estadia de", "tonelada_hora", "capacidade_kg", "300,00", "270,00"):
			self.assertNotIn(segredo, visto)
		for caminho in (f"/api/resource/Estadia/{nome}", "/api/resource/Estadia", "/api/resource/Valor da Estadia"):
			self.assertEqual(self.pela_api(ator, caminho).status_code, 403)
		r = self.pela_api(ator, "/api/method/rota.frete.estadia.contestar", {"estadia": nome, "motivo": MOTIVO})
		self.assertEqual((r.status_code, r.json.get("exc_type")), (403, "PermissionError"), r.json)

	def test_o_motorista_registra_a_espera_e_so_quem_tem_o_caminhao_ve_o_valor(self):
		ator, v = self.do_segundo()
		vistos = self.espera_dele(v, ator, self.eu, posicao=A_1_KM)
		self.assertEqual(self.da_coleta(v)["valor"], 270)  # 4 x 27 x 2,50: a capacidade do segundo caminhão
		self.assertIn("Estadia na coleta", self.avisos_por_email(self.eu))
		self.sem_valor(v, ator, vistos)

	def test_caminhoneiro_que_dirige_para_a_transportadora_nao_ve_a_estadia_dela(self):
		"""Ele tem papel no Frete, mas neste só dirige: ver valor depende do Frete, e não do papel."""
		gestor = self.transportadora(1)
		self.capacidade(30000, gestor)
		self.motorista(gestor, self.eu, cnh=False)
		v = self.fechado(gestor, veiculo=gestor.veiculo)
		vistos = self.espera_dele(v, self.eu, gestor)
		self.assertEqual((self.da_coleta(v, gestor)["valor"], self.da_coleta(v, self.empresa)["valor"]), (300, 300))
		# O Frappe preenche o Link vazio com o dono de quem está logado: a Estadia não pode virar de quem só dirige.
		self.assertEqual(frappe.db.get_value("Estadia", {"frete": v["frete"]}, ["caminhoneiro", "transportadora"]), (None, gestor.empresa))
		self.sem_valor(v, self.eu, vistos)


class TestTabela(ComEstadia):
	def test_contar_desde_a_chegada_cabe_na_tabela_sem_criar_estadia_antes_de_5_horas(self):
		"""A outra leitura do art. 11, § 8º: a equipe põe o desconto em zero, e nada muda no código."""
		self.valor_da_antt(desconto_horas=0)
		self.assertEqual(self.da_coleta(self.esperar(9))["valor"], 675)  # 9 x 30 x 2,50
		agora = now_datetime()
		self.assertIsNone(tabela_da_estadia.calcular(add_to_date(agora, hours=-4), agora, 30000))

	def test_vale_a_tabela_do_dia_da_chegada(self):
		self.valor_da_antt(vigencia_inicio=add_to_date(getdate(), days=1), valor_tonelada_hora=9)
		self.assertEqual(self.da_coleta(self.esperar(9))["valor"], 300)

	def test_a_tabela_recusa_valor_e_horas_sem_sentido(self):
		for ruim in ({"valor_tonelada_hora": 0}, {"carencia_horas": -1}, {"desconto_horas": -1}, {"desconto_horas": 6}):
			with self.subTest(ruim), self.assertRaises(frappe.ValidationError):
				self.valor_da_antt(**ruim)

	def test_sem_tabela_a_producao_avisa_e_a_saida_nao_se_perde(self):
		self.assertEqual(tabela_da_estadia.pendencias(), [])
		v = self.contratado()
		frappe.db.delete("Valor da Estadia")
		self.assertEqual(tabela_da_estadia.pendencias()[0]["trava"], "Frete")
		self.assertEqual(self.esperar(9, v)["situacao"], "Carregado")
		self.assertTrue(frappe.db.exists("Error Log", {"method": ["like", "Estadia sem tabela%"]}))

	def test_o_frete_combina_um_valor_maior_e_nunca_menor(self):
		self.recusa("menor que R\\$ 2,50", self.empresa, carga.publicar, **self.dados(estadia_tonelada_hora=2.49))
		nome = self.publicar()["name"]
		self.assertEqual(self.como(self.eu, carga.ler, nome)["estadia"], {"valor_tonelada_hora": 2.5, "carencia_horas": 5, "desconto_horas": 5})
		v = self.contratado(estadia_tonelada_hora=3)
		self.assertEqual(self.como(self.eu, carga.ler, v["carga"])["estadia"]["valor_tonelada_hora"], 3)
		self.assertEqual(self.da_coleta(self.esperar(9, v))["valor"], 360)  # 4 x 30 x 3,00

	def test_tabela_nova_acima_do_combinado_vence(self):
		v = self.contratado(estadia_tonelada_hora=3)
		self.valor_da_antt(valor_tonelada_hora=4)
		self.assertEqual(self.da_coleta(self.esperar(9, v))["valor"], 480)


class TestContestacao(ComEstadia):
	def contestavel(self):
		self.limpar_emails()
		return self.esperar(9, saida={"posicao": A_1_KM})

	def test_registro_fora_do_raio_aceita_contestacao(self):
		v = self.contestavel()
		e = self.da_coleta(v, self.empresa)
		self.assertEqual((e["situacao"], e["valor"], e["contestavel"], e["pode_contestar"]), ("Valendo", 300, 1, True))
		self.assertIn("Fora do raio", e["motivos"])
		self.assertFalse(self.da_coleta(v)["pode_contestar"])  # só a Empresa contesta
		self.assertIn("Estadia que você pode contestar", self.avisos_por_email(self.empresa))
		self.recusa("Escreva", self.empresa, estadia.contestar, e["name"], " ")

		for _vez in range(2):  # o segundo toque não muda nada
			e = self.contestar(v)
		self.assertEqual((e["situacao"], e["contestacao"]), ("Contestada", MOTIVO))
		self.assertEqual(getdate(e["decidir_ate"]), dias_uteis(getdate(), 5))
		self.assertEqual(self.avisos_por_email(self.eu).count("A Empresa contestou a Estadia"), 1)
		self.assertNotIn(MOTIVO, str(frappe.get_all("E-mail Simulado", {"destino": self.eu.email}, pluck="texto")))  # o que a Empresa escreveu se lê no app, na Viagem (#121)

	def test_registro_sem_sinal_tambem_e_a_chegada_conta(self):
		v = self.contratado()
		frappe.db.set_value("Frete", v["frete"], "contratado_em", add_to_date(now_datetime(), days=-1))
		v = self.esperar(9, v, chegada={"atras": 60})
		self.assertIn("Sem sinal", self.da_coleta(v, self.empresa)["motivos"])

	def test_a_contestavel_nunca_entra_na_primeira_nota_nem_no_que_se_paga_agora(self):
		v = self.contestavel()
		self.assertEqual((self.da_nota(v), self.da_coleta(v)["situacao"]), (0, "Valendo"))
		self.assertIsNone(self.parcela(v, ESTADIA))

	def test_a_contestacao_fecha_em_48_horas(self):
		v = self.contestavel()
		saiu = now_datetime()
		self.assertAlmostEqual((get_datetime(self.da_coleta(v)["contestar_ate"]) - saiu).total_seconds(), 48 * 3600, delta=60)
		with self.freeze_time(add_to_date(saiu, hours=49)):
			self.assertFalse(self.da_coleta(v, self.empresa)["pode_contestar"])
			self.recusa("48 horas", self.empresa, estadia.contestar, self.da_coleta(v, self.empresa)["name"], MOTIVO)

	def test_so_a_empresa_do_frete_contesta(self):
		v = self.contestavel()
		nome = self.da_coleta(v)["name"]
		self.recusa("Só a Empresa", self.eu, estadia.contestar, nome, MOTIVO)

	def test_a_equipe_decide_pelo_registro_e_avisa_os_dois_lados(self):
		for decisao in ("Valendo", "Negada"):
			with self.subTest(decisao):
				v = self.contestavel()
				self.contestar(v)
				self.limpar_emails()
				doc = self.decidir_estadia(v, decisao)
				self.assertEqual((doc.decidido_por, bool(doc.decidido_em)), ("Administrator", True))
				for ator in (self.eu, self.empresa):
					e = self.da_coleta(v, ator)
					self.assertEqual((e["situacao"], e["resposta"], e["pode_contestar"]), (decisao, doc.resposta, False))
					self.assertEqual(self.avisos_por_email(ator), ["Decisão sobre a Estadia"])
					self.assertIn(doc.resposta, self.como(ator, avisos.meus)["avisos"][0]["texto"])
					self.assertNotIn(doc.resposta, str(frappe.get_all("E-mail Simulado", {"destino": ator.email}, pluck="texto")))
				with self.assertRaisesRegex(frappe.ValidationError, "contestada"):
					self.decidir_estadia(v, "Negada" if decisao == "Valendo" else "Valendo")
				frappe.db.rollback()
				self.tearDown()
				self.setUp()

	def test_a_fila_pede_o_texto_tem_alerta_e_esta_no_menu(self):
		v = self.contestavel()
		self.contestar(v)
		with self.assertRaisesRegex(frappe.ValidationError, "Escreva em"):
			self.decidir_estadia(v, "Valendo", resposta=" ")
		frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "Valendo ou Negada"):
			self.decidir_estadia(v, "Paga")
		frappe.db.rollback()
		filas.conferir()
		self.assertFalse(frappe.db.exists("Alerta", {"alvo": "Estadias contestadas", "situacao": "Aberto"}))
		frappe.db.set_value("Estadia", {"frete": v["frete"]}, "decidir_ate", add_to_date(now_datetime(), days=-1))
		filas.conferir()
		self.assertTrue(frappe.db.exists("Alerta", {"alvo": "Estadias contestadas"}))
		self.assertLessEqual({"Estadia", "Valor da Estadia"}, {i.link_to for i in frappe.get_doc("Sidebar", "Emissor").items})


class TestCapacidade(ComEstadia):
	"""A Empresa vê a capacidade antes de fechar e a contesta até o caminhão sair da Parada."""

	OUTRA = "O caminhão é de 25 t, está escrito na porta."

	def contestar_a_capacidade(self, v, i=0, motivo=OUTRA, ator=None):
		return self.como(ator or self.empresa, estadia.contestar_capacidade, v["name"], v["paradas"][i]["parada"], motivo)

	def contestada(self, horas=9, v=None, **saida):
		v = self.enviar(v or self.contratado())
		self.contestar_a_capacidade(v)
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, horas)
			return self.enviar(v, tipo="Saída", **saida)

	def mandar(self, v, ator=None, imagem=None):
		foto = imagem or jpeg("blue")  # outra que a do registro: o Frappe junta arquivos iguais
		nome = frappe.db.get_value("Estadia", {"frete": v["frete"]})
		return self.como(ator or self.eu, estadia.mandar_documento, nome, base64.b64encode(foto).decode(), hashlib.sha256(foto).hexdigest())

	def decidir_a_capacidade(self, v, kg, situacao="Valendo"):
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Estadia", {"frete": v["frete"]})
		doc.update({"situacao": situacao, "resposta": "O CRLV diz 25 t.", "capacidade_decidida_kg": kg})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return doc

	def test_a_empresa_ve_a_capacidade_e_a_hora_parada_antes_de_escolher(self):
		nome = self.publicar()["name"]
		candidatura = self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["name"]
		(x,) = self.como(self.empresa, contratacao.candidatos, nome)
		self.assertEqual(x["parado"], {"capacidade_kg": 30000, "por_hora": 75, "carencia_horas": 5})
		self.capacidade(25000)
		self.recusa("A capacidade do caminhão mudou", self.empresa, contratacao.escolher, candidatura, 30000)
		self.assertEqual(self.como(self.empresa, contratacao.candidatos, nome)[0]["parado"]["por_hora"], 62.5)
		self.assertEqual(self.como(self.empresa, contratacao.escolher, candidatura, 25000)["parado"]["capacidade_kg"], 25000)

	def test_no_aceite_e_no_convite_ela_ve_a_regra_antes_e_a_capacidade_no_aviso(self):
		piso = self.como(self.empresa, carga.calcular_piso, self.paradas(), "Carga Geral", 3)
		self.assertEqual(piso["estadia"], {"valor_tonelada_hora": 2.5, "carencia_horas": 5, "desconto_horas": 5})
		convite = self.publicar(modalidade="Convite")["name"]
		frete = self.como(self.empresa, contratacao.convidar, convite, self.eu.cpf)
		self.assertIsNone(frete["parado"])  # quem foi convidado ainda não escolheu o caminhão
		for fechar in (lambda: self.como(self.eu, contratacao.responder, frete["name"], 1, valor=PISO), lambda: self.aceitar(self.imediato())):
			self.limpar_emails()
			with patch("rota.frete.agenda.exigir"):
				fechar()
			(aviso,) = [a for a in self.avisos_do_frete(self.empresa) if "aceit" in a.assunto]
			self.assertIn("leva 30 t. Depois de 5 horas parado na coleta ou na entrega, cada hora custa R$ 75,00", aviso.texto)
			self.assertIn("antes de o caminhão sair", aviso.texto)

	def test_contestada_o_caminhao_sai_a_nota_vai_sem_ela_e_o_numero_decidido_refaz_a_conta(self):
		v = self.enviar(self.contratado())
		da_empresa = self.ver(v["frete"], self.empresa)["paradas"][0]["capacidade"]
		self.assertEqual((da_empresa["capacidade_kg"], da_empresa["por_hora"], da_empresa["pode_contestar"]), (30000, 75, True))
		self.assertFalse(self.ver(v["frete"])["paradas"][0]["capacidade"]["pode_contestar"])
		self.recusa("Escreva", self.empresa, estadia.contestar_capacidade, v["name"], v["paradas"][0]["parada"], " ")
		self.recusa("Só a Empresa", self.eu, estadia.contestar_capacidade, v["name"], v["paradas"][0]["parada"], self.OUTRA)
		self.limpar_emails()
		v = self.contestada(v=v)
		self.assertEqual(self.avisos_por_email(self.eu).count("A Empresa contestou a capacidade"), 1)
		self.assertNotIn(self.OUTRA, str(self.avisos_do_frete(self.eu)))
		(aviso,) = [a.texto for a in self.avisos_do_frete(self.eu) if a.assunto == "Estadia na coleta"]
		self.assertIn("Mande a foto do documento do caminhão", aviso)

		self.assertEqual((v["situacao"], self.da_nota(v)), ("Carregado", 0))
		e = self.da_coleta(v)
		self.assertEqual((e["situacao"], e["valor"], e["contestacao_da_capacidade"], e["documentos"], e["pode_mandar_documento"]), ("Contestada", 300, self.OUTRA, 0, True))
		self.assertIsNone(self.parcela(v, ESTADIA))
		self.assertEqual(self.mandar(v)["documentos"], 1)
		for errada, texto in ((lambda: self.decidir_a_capacidade(v, 0), "a capacidade"), (lambda: self.decidir_a_capacidade(v, 25000, "Negada"), "Só a capacidade")):
			with self.assertRaisesRegex(frappe.ValidationError, texto):
				errada()
			frappe.db.rollback()
		self.limpar_emails()
		self.decidir_a_capacidade(v, 25000)
		for ator in (self.eu, self.empresa):
			e = self.da_coleta(v, ator)
			self.assertEqual((e["situacao"], e["capacidade_kg"], e["valor"], e["resposta"], e["pode_mandar_documento"]), ("Valendo", 25000, 250, "O CRLV diz 25 t.", False))
			self.assertIn("R$ 250,00", self.avisos_do_frete(ator)[0].texto)
		self.assertEqual(self.da_nota(v), 0)  # a Nota já saiu sem ela
		self.assertEqual(self.ver(v["frete"], self.empresa)["paradas"][1]["capacidade"]["capacidade_kg"], 25000)  # a entrega conta com o número decidido

	def test_a_capacidade_decidida_nao_vai_para_o_caminhao_que_entrou_no_lugar(self):
		v = self.contestada(v=self.enviar(self.contratado()))
		frappe.db.set_value("Frete", v["frete"], "placas", "TST9Z99")  # trocado na estrada (#110), com a mesma capacidade
		self.decidir_a_capacidade(v, 25000)
		self.assertEqual(self.da_coleta(v)["valor"], 250)
		self.assertEqual(frappe.db.get_value("Frete", v["frete"], "capacidade_kg"), 30000)

	def test_ela_contesta_ate_o_caminhao_sair_daquela_parada(self):
		v = self.esperar(9)
		self.assertEqual((self.da_nota(v), self.da_coleta(v)["situacao"]), (300, "No documento"))  # sem contestação, como antes
		self.recusa("O caminhão já saiu", self.empresa, estadia.contestar_capacidade, v["name"], v["paradas"][0]["parada"], self.OUTRA)
		v = self.enviar(self.seguir(self.autorizar(v)), 1, posicao=ENTREGA)
		self.contestar_a_capacidade(v, 1)
		self.canhoto(v)
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 7, i=1)
			v = self.enviar(v, 1, "Saída", posicao=ENTREGA)
		self.assertEqual([p["estadia"]["situacao"] for p in v["paradas"]], ["No documento", "Contestada"])

	def test_contestar_a_capacidade_nao_tira_o_direito_de_contestar_a_hora(self):
		v = self.contestada(posicao=A_1_KM)
		self.assertTrue(self.da_coleta(v, self.empresa)["pode_contestar"])
		e = self.contestar(v)
		self.assertEqual((e["situacao"], e["contestacao"], e["contestacao_da_capacidade"]), ("Contestada", MOTIVO, self.OUTRA))
		self.decidir_a_capacidade(v, 0, "Negada")  # negada pela hora: a capacidade não importa mais
		self.assertEqual(self.da_coleta(v)["situacao"], "Negada")

	def test_a_foto_do_documento_so_e_lida_por_quem_mandou_e_pela_equipe(self):
		v = self.contestada()
		for ator in (self.empresa, self.outro_tac()):
			with self.assertRaises(frappe.PermissionError):
				self.mandar(v, ator)
		self.mandar(v)
		arquivo = frappe.get_doc("File", {"attached_to_doctype": "Estadia"})
		self.assertTrue(arquivo.is_private)
		for ator, le in ((self.eu, True), (self.empresa, False)):
			frappe.set_user(ator.usuario)
			self.assertEqual(arquivo.has_permission("read"), le)
			self.assertEqual(self.pela_api(ator, arquivo.file_url).status_code, 200 if le else 403)
			self.assertEqual(len(self.como(ator, frappe.client.get_list, "File", filters={"attached_to_doctype": "Estadia"})), int(le))
		frappe.set_user("Administrator")
		self.assertNotIn(arquivo.file_url, frappe.as_json([self.ver(v["frete"], self.empresa), self.ver(v["frete"])]))
		for cor in ("green", "black", "white"):
			self.mandar(v, imagem=jpeg(cor))
		self.recusa("4 fotos", self.eu, estadia.mandar_documento, arquivo.attached_to_name, base64.b64encode(jpeg()).decode(), hashlib.sha256(jpeg()).hexdigest())

	def test_quem_chega_antes_da_janela_conta_desde_a_chegada_e_isso_nao_se_contesta(self):
		v = self.enviar(self.contratado())
		frappe.db.set_value("Parada da Carga", v["paradas"][0]["parada"], "janela_inicio", add_to_date(now_datetime(), hours=2))
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 9)
			v = self.enviar(v, tipo="Saída")
		e = self.da_coleta(v, self.empresa)
		self.assertEqual((e["horas"], e["valor"], e["contestavel"], e["pode_contestar"]), (9, 300, 0, False))


class TestPagamentoDaEstadia(ComEstadia):
	def ate_a_entrega(self, **dados):
		v = self.seguir(self.autorizar(self.esperar(9, self.contratado(**dados))))
		v = self.canhoto(self.enviar(v, 1, posicao=ENTREGA))
		return self.enviar(v, 1, "Saída", posicao=ENTREGA)

	def test_a_estadia_da_coleta_nao_e_cobrada_duas_vezes(self):
		v = self.ate_a_entrega()
		parcelas = {p: self.parcela(v, p, self.empresa) for p in (ADIANTAMENTO, FINAL, ESTADIA)}
		self.assertEqual({p: x["valor"] for p, x in parcelas.items()}, {ADIANTAMENTO: 1800, FINAL: 4200, ESTADIA: 300})
		total = notas.por_referencia.total(frappe.db.get_value("Viagem", v["name"], "nota_referencia"))["total"]
		self.assertEqual((total, sum(x["valor"] for x in parcelas.values())), (6300, 6300))
		self.assertEqual(parcelas[ESTADIA]["vence_em"], parcelas[FINAL]["vence_em"])

	def test_a_estadia_tem_o_proprio_recebi_e_vira_paga(self):
		v = self.ate_a_entrega()
		pedido = (self.eu, "rota.frete.pagamento.marcar", {"frete": v["frete"], "parcela": ESTADIA, "recebi": 1})
		respostas = self.ao_mesmo_tempo([pedido, pedido], [("Carga", v["carga"])])
		self.assertEqual([r.status_code for r in respostas], [200, 200])
		self.assertEqual(frappe.db.count(pagamento.DOCTYPE, {"frete": v["frete"]}), 1)
		self.assertEqual([self.parcela(v, p)["situacao"] for p in (ADIANTAMENTO, FINAL, ESTADIA)], ["A pagar", "A pagar", "Recebido"])
		self.assertEqual((self.parcela(v, FINAL)["valor"], self.da_coleta(v)["situacao"]), (4200, "Paga"))
		frappe.set_user("Administrator")
		p = frappe.get_doc(pagamento.DOCTYPE, {"frete": v["frete"]})
		p.update({"situacao": "A pagar", "correcao": "Toque errado"})
		p.save()  # a equipe desfez no Desk
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.da_coleta(v)["situacao"], "No documento")

	def test_nao_recebi_a_estadia_abre_a_contestacao_do_pagamento_com_o_texto_certo(self):
		v = self.ate_a_entrega()
		self.vencer(v)
		self.limpar_emails()
		self.marcar(v, ESTADIA, 0)
		self.assertEqual(self.contestacao(v, ESTADIA).valor, 300)
		(aviso,) = [a.texto for a in self.avisos_do_frete() if a.assunto == "Pagamento não recebido"]
		self.assertIn("não recebeu a Estadia da coleta", aviso)

	def test_a_espera_na_entrega_tem_a_propria_estadia_fora_da_primeira_nota(self):
		v = self.enviar(self.seguir(self.autorizar(self.esperar(9))), 1, posicao=ENTREGA)
		self.canhoto(v)
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 7, i=1)
			v = self.enviar(v, 1, "Saída", posicao=ENTREGA)
		self.assertEqual([(p["estadia"]["valor"], p["estadia"]["situacao"]) for p in v["paradas"]], [(300, "No documento"), (150, "Valendo")])
		self.assertEqual((self.parcela(v, FINAL)["valor"], self.parcela(v, ESTADIA)["valor"]), (4200, 300))

	def test_antes_da_nota_autorizada_a_estadia_ja_aparece_a_parte(self):
		v = self.esperar(9)
		self.assertEqual((self.parcela(v, FINAL)["valor"], self.parcela(v, FINAL)["da_nota"]), (4200, False))
		self.assertEqual(self.parcela(v, ESTADIA)["valor"], 300)
		self.recusa("depois da entrega", self.eu, pagamento.marcar, v["frete"], ESTADIA, 1)

	def test_com_ibs_e_cbs_a_soma_das_parcelas_e_o_total_da_nota(self):
		frappe.db.set_value("Emitente", self.emitente().name, "regime", "3")
		frappe.get_doc({
			"doctype": "Aliquota de ICMS", "tipo_servico": "Normal", "uf_inicio": "GO", "uf_fim": "SP", "cst": "00", "aliquota": 12,
			"inicio_vigencia": "2026-01-01", "fonte": "Teste do #105",
		}).insert()  # fmt: skip
		self.addCleanup(lambda: (frappe.db.delete("Aliquota de ICMS", {"fonte": "Teste do #105"}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		v = self.ate_a_entrega()
		total = notas.por_referencia.total(frappe.db.get_value("Viagem", v["name"], "nota_referencia"))["total"]
		self.assertGreater(total, 6300)
		self.assertEqual(round(sum(self.parcela(v, p)["valor"] for p in (ADIANTAMENTO, FINAL, ESTADIA)), 2), total)

	def test_dentro_da_cidade_a_estadia_fica_para_a_nfse_propria(self):
		v = self.contratado()
		coleta = self.paradas()[0]
		frappe.db.set_value("Parada da Carga", v["paradas"][1]["parada"], {"municipio": coleta["municipio"], "uf": "GO", "cep": "74000001", "cod_mun": "5208707"})
		v = self.esperar(9, v)
		self.assertEqual((self.da_nota(v), self.da_coleta(v)["situacao"], self.da_coleta(v)["valor"]), (0, "Valendo", 300))

	def test_a_nota_montada_no_lugar_da_cancelada_leva_a_mesma_estadia(self):
		v = self.esperar(9)
		nota = frappe.db.get_value("Viagem", v["name"], "nota_referencia")
		frappe.db.set_value("Nota", {"referencia": nota}, "situacao", "Cancelada")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.como(self.eu, notas.montar, v["name"])
		self.assertNotEqual(frappe.db.get_value("Viagem", v["name"], "nota_referencia"), nota)
		self.assertEqual((self.da_nota(v), frappe.db.count("Estadia", {"frete": v["frete"]})), (300, 1))
