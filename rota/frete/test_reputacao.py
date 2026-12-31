"""Reputação (#120): a avaliação dos dois lados, a média, o cancelamento com culpa e a contestação, pelas ações públicas.

MariaDB de verdade. João (`self.eu`) é o TAC que leva; Lima (`self.empresa`) contrata, e quem age é o Gestor dela. O tempo
anda com `freeze_time` ou gravando a hora do fato para trás.
"""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, get_datetime, getdate, now_datetime

from rota.emissor.suspensao import dias_uteis
from rota.frete import atribuicao, avaliacao, cancelamento, carga, contratacao, contratado, filas, reputacao
from rota.frete.test_cancelamento import ComCancelamento
from rota.frete.test_externo import ComExterno
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_pagamento import FINAL
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import ENTREGA
from rota.nucleo import conta as conta_da_pessoa

BOA = {"pagamento_em_dia": 5, "espera": 4, "informacao_correta": 5}
RUIM = {"pontualidade": 2, "cuidado_com_a_carga": 3, "comunicacao": 1}
AVALIACAO, CONTESTACAO = "Avaliacao do Frete", "Contestacao da Reputacao"


class ComReputacao(ComCancelamento):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for doctype in (AVALIACAO, CONTESTACAO):
			frappe.db.delete(doctype)
		frappe.db.delete("Alerta", {"alvo": "Reputação contestada"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		super().tearDown()

	def concluido(self):
		"""Entregue, e o João já marcou o Recebi: os dois lados podem avaliar."""
		v = self.entregue()
		self.marcar(v)
		self.limpar_emails()
		return v

	def avaliar(self, v, notas, ator=None):
		return self.como(ator or (self.eu if "espera" in notas else self.empresa), avaliacao.avaliar, v["frete"], notas)

	def notas(self, *medias, contratado=None, **mudancas):
		"""Uma avaliação já visível para cada média, da mais antiga à mais nova, dada à Lima ou, com `contratado`, a ele."""
		campos = reputacao.CRITERIOS["Contratante" if contratado else "Contratado"]
		for i, media in enumerate(medias):
			doc = frappe.get_doc({
				"doctype": AVALIACAO, "frete": frappe.generate_hash(), "lado": "Contratante" if contratado else "Contratado", "carga": frappe.db.get_value("Carga", {}),
				**({"contratante": frappe.generate_hash(), **contratado} if contratado else {"contratante": self.empresa.empresa}),
				"aparece_em": add_to_date(now_datetime(), days=-30, minutes=i), **dict.fromkeys(campos, media), **mudancas,
			})  # fmt: skip
			doc.flags.ignore_links = True
			doc.insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def culpas_de(self, ator, horas=0):
		"""Quantos cancelamentos contam contra ele, `horas` depois de agora, na conta que o outro lado vê."""
		with self.freeze_time(add_to_date(now_datetime(), hours=horas, seconds=5)):
			return self.minha(ator)["reputacoes"][0]["cancelamentos"]

	def contestar(self, item, ator=None, texto="Não foi assim: a Carga estava certa."):
		return self.como(ator or self.eu, avaliacao.contestar, item["sobre"], item["name"], texto)

	def decidir_no_desk(self, situacao, resposta="Conferi as mensagens dos dois lados."):
		"""A pessoa da equipe, no formulário do Desk."""
		frappe.set_user("Administrator")
		doc = frappe.get_last_doc(CONTESTACAO)
		doc.update({"situacao": situacao, "resposta": resposta})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return doc

	def textos(self, ator):
		return frappe.get_all("Aviso", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": ator.cpf})}, ["texto", "texto_fora", "assunto", "tipo"], order_by="creation asc")

	def do_joao(self):
		return {"caminhoneiro": frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})}

	def da_lima(self, nome=None, ator=None):
		"""O que o João vê da Lima antes de fechar."""
		return self.como(ator or self.eu, carga.ler, nome or self.imediato())["reputacao"]

	def minha(self, ator=None):
		return self.como(ator or self.eu, avaliacao.minha)


class TestAvaliar(ComReputacao):
	def test_cada_lado_avalia_o_outro_de_1_a_5_nos_criterios_dele(self):
		v = self.concluido()
		(do_joao,), (da_lima,) = self.minha()["a_avaliar"], self.minha(self.empresa)["a_avaliar"]
		self.assertEqual(list(do_joao["criterios"].values()), ["Pagamento em dia", "Espera", "Informação correta"])
		self.assertEqual(list(da_lima["criterios"].values()), ["Pontualidade", "Cuidado com a carga", "Comunicação"])
		self.assertEqual((do_joao["frete"], da_lima["frete"]), (v["frete"], v["frete"]))

		self.assertEqual(self.avaliar(v, BOA)["a_avaliar"], [])
		self.avaliar(v, RUIM)

		(do_joao,), (da_lima,) = self.minha()["recebidas"], self.minha(self.empresa)["recebidas"]
		self.assertEqual(do_joao["notas"], {"Pontualidade": 2, "Cuidado com a carga": 3, "Comunicação": 1})
		self.assertEqual(da_lima["notas"], {"Pagamento em dia": 5, "Espera": 4, "Informação correta": 5})

	def test_ninguem_ve_a_nota_do_outro_antes_de_avaliar_ou_de_o_prazo_acabar(self):
		v = self.concluido()
		self.avaliar(v, RUIM)
		self.assertEqual(self.minha()["recebidas"], [])
		self.assertNotIn("Pontualidade", frappe.as_json(self.minha()["recebidas"]))
		(pedido,) = self.minha()["a_avaliar"]
		for depois, vistas in ((-1, 0), (1, 1)):
			with self.subTest(depois), self.freeze_time(add_to_date(pedido["ate"], seconds=depois)):
				self.assertEqual(len(self.minha()["recebidas"]), vistas)

	def test_o_prazo_e_de_14_dias_depois_do_vencimento_do_pagamento_final(self):
		v = self.concluido()
		vence = get_datetime(self.parcela(v, FINAL)["vence_em"])
		(pedido,) = self.minha(self.empresa)["a_avaliar"]
		self.assertEqual(pedido["ate"], add_days(vence, 14))
		with self.freeze_time(add_days(vence, 15)):
			self.assertEqual(self.minha(self.empresa)["a_avaliar"], [])
			self.recusa("prazo para avaliar", self.empresa, avaliacao.avaliar, v["frete"], RUIM)

	def test_quem_leva_so_avalia_depois_de_marcar_o_pagamento_ou_de_ele_vencer(self):
		v = self.entregue()
		self.assertEqual(self.minha()["a_avaliar"], [])
		self.recusa("depois de marcar o pagamento", self.eu, avaliacao.avaliar, v["frete"], BOA)
		self.assertEqual(len(self.minha(self.empresa)["a_avaliar"]), 1)  # quem contratou já sabe o que avaliar
		with self.freeze_time(add_to_date(self.parcela(v, FINAL)["vence_em"], seconds=1)):
			self.assertEqual(len(self.minha()["a_avaliar"]), 1)

	def test_toque_repetido_fica_a_primeira_nota(self):
		v = self.concluido()
		self.avaliar(v, BOA)
		self.avaliar(v, {**BOA, "espera": 1})
		self.avaliar(v, RUIM)
		self.avaliar(v, {**BOA, "espera": 1})
		self.assertEqual([x["notas"]["Espera"] for x in self.minha(self.empresa)["recebidas"]], [4])

	def test_nota_fora_de_1_a_5_criterio_do_outro_lado_e_falta_de_nota_nao_passam(self):
		v = self.concluido()
		for notas in (RUIM, {}, {"espera": 5}, {**BOA, "espera": 0}, {**BOA, "espera": 6}, {**BOA, "espera": 4.5}, {**BOA, "espera": True}, {**BOA, "texto": "oi"}, "[5, 5, 5]"):
			with self.subTest(notas):
				self.recusa("nota de 1 a 5", self.eu, avaliacao.avaliar, v["frete"], notas)
		self.assertFalse(frappe.db.count(AVALIACAO))

	def test_so_o_frete_concluido_se_avalia(self):
		v = self.contratado()
		self.recusa("concluído", self.empresa, avaliacao.avaliar, v["frete"], RUIM)
		self.cancelar(v)
		self.recusa("concluído", self.empresa, avaliacao.avaliar, v["frete"], RUIM)
		self.assertEqual(self.minha(self.empresa)["a_avaliar"], [])


class TestAoMesmoTempo(ComReputacao):
	"""Por HTTP, com a Carga presa até todos esperarem por ela."""

	def test_dois_toques_juntos_gravam_uma_nota_so(self):
		v = self.concluido()
		pedidos = [(self.eu, "rota.frete.avaliacao.avaliar", {"frete": v["frete"], "notas": {**BOA, "espera": n}}) for n in (1, 5)]
		respostas = self.ao_mesmo_tempo(pedidos, [("Carga", v["carga"])])
		self.assertEqual([r.status_code for r in respostas], [200, 200])
		self.assertEqual(frappe.db.count(AVALIACAO, {"frete": v["frete"]}), 1)

	def test_os_dois_lados_avaliam_juntos_e_as_duas_notas_aparecem(self):
		v = self.concluido()
		pedidos = [(ator, "rota.frete.avaliacao.avaliar", {"frete": v["frete"], "notas": notas}) for ator, notas in ((self.eu, BOA), (self.empresa, RUIM))]
		self.assertEqual([r.status_code for r in self.ao_mesmo_tempo(pedidos, [("Carga", v["carga"])])], [200, 200])
		self.assertEqual((len(self.minha()["recebidas"]), len(self.minha(self.empresa)["recebidas"])), (1, 1))


class TestMedia(ComReputacao):
	def test_a_media_da_empresa_aparece_antes_de_fechar_so_com_5_avaliacoes(self):
		nome = self.imediato()
		self.notas(5, 4, 4, 4)
		r = self.da_lima(nome)
		self.assertEqual((r["media"], r["criterios"], r["avaliacoes"], r["minimo"]), (None, None, 0, 5))  # nem quantas há
		self.notas(3, espera=1)
		r = self.da_lima(nome)
		self.assertEqual((r["media"], r["avaliacoes"]), (3.9, 5))
		self.assertEqual(r["criterios"], {"Pagamento em dia": 4, "Espera": 3.6, "Informação correta": 4})

	def test_a_media_anda_de_5_em_5_para_ninguem_descobrir_a_nota_que_acabou_de_entrar(self):
		nome = self.imediato()
		self.notas(4, 4, 4, 4, 4)
		antes = self.da_lima(nome)
		for faltam in range(4, 0, -1):
			with self.subTest(faltam):
				self.notas(1, aparece_em=now_datetime())
				self.assertEqual(self.da_lima(nome), antes)
		self.notas(1, aparece_em=now_datetime())
		self.assertEqual((self.da_lima(nome)["media"], self.da_lima(nome)["avaliacoes"]), (2.5, 10))

	def test_a_nota_que_o_avaliado_ainda_nao_ve_nao_mexe_na_media(self):
		nome = self.imediato()
		self.notas(4, 4, 4, 4)
		self.notas(1, aparece_em=add_days(now_datetime(), 1))
		self.assertIsNone(self.da_lima(nome)["media"])

	def test_a_empresa_ve_a_media_de_quem_se_candidatou_e_nao_a_de_quem_so_convidou_pelo_cpf(self):
		self.notas(5, 5, 5, 5, 2, contratado=self.do_joao())
		nome = self.publicar(modalidade="Candidatura")["name"]
		self.como(self.eu, contratacao.candidatar, nome, valor=PISO)
		(x,) = self.como(self.empresa, contratacao.candidatos, nome)
		self.assertEqual((x["perfil"]["reputacao"]["media"], list(x["perfil"]["reputacao"]["criterios"])), (4.4, ["Pontualidade", "Cuidado com a carga", "Comunicação"]))

		de_convite = self.publicar(modalidade="Convite")["name"]
		frete = self.como(self.empresa, contratacao.convidar, de_convite, self.eu.cpf)
		self.assertIsNone(frete["contratado"]["reputacao"])  # senão o convite viraria consulta por CPF

	def test_a_transportadora_tem_uma_reputacao_como_quem_contrata_e_outra_como_quem_leva(self):
		nome = self.imediato()
		self.notas(5, 5, 5, 5, 5)
		self.notas(1, 1, 1, 1, 1, contratado={"transportadora": self.empresa.empresa})
		self.assertEqual(self.da_lima(nome)["media"], 5)
		self.assertEqual(contratado.perfil(frappe._dict(transportadora=self.empresa.empresa))["reputacao"]["media"], 1)
		self.assertEqual({r["lado"]: r["media"] for r in self.minha(self.empresa)["reputacoes"]}, {"Contratante": 5, "Contratado": 1})

	def test_a_nota_e_de_quem_tem_os_caminhoes_e_nunca_do_motorista(self):
		"""O João com 2 ou 3 caminhões tem uma Reputação só; o DocType nem tem onde pôr quem dirigiu."""
		self.assertFalse({f.fieldname for f in frappe.get_meta(AVALIACAO).fields if f.options in ("Motorista", "Pessoa", "Veiculo", "Viagem")})

	def test_a_pior_reputacao_nao_bloqueia_nao_esconde_e_nao_muda_a_ordem(self):
		outro = self.outro_tac()
		nome = self.publicar(modalidade="Candidatura")["name"]
		for ator in (self.eu, outro):
			self.como(ator, contratacao.candidatar, nome, valor=PISO)
		ordem = lambda: [x["perfil"]["nome"] for x in self.como(self.empresa, contratacao.candidatos, nome)]  # noqa: E731
		no_mural, candidatos = self.nomes_no_mural(outro), ordem()

		self.notas(1, 1, 1, 1, 1, contratado=self.do_joao())
		self.notas(1, 1, 1, 1, 1)
		self.notas(5, 5, 5, 5, 5, contratado={"caminhoneiro": frappe.db.get_value("Caminhoneiro", {"cpf": outro.cpf})})

		self.assertEqual((self.nomes_no_mural(outro), ordem()), (no_mural, candidatos))
		self.assertIsNone(self.como(self.eu, contratacao.condicoes, nome)["impedimento"])
		x = next(x for x in self.como(self.empresa, contratacao.candidatos, nome) if x["perfil"]["reputacao"]["media"] == 1)
		self.assertEqual(self.como(self.empresa, contratacao.escolher, x["name"])["situacao"], "Contratado")
		self.imediato()  # e a Lima, com a pior nota, ainda publica


class TestFreteExterno(ComExterno, ComReputacao):
	def test_frete_externo_nao_se_avalia_nem_conta(self):
		"""O Frete que o Caminhoneiro registrou por fora (#107): concluído ou cancelado, a Reputação nem muda."""
		concluido = self.entregue(self.em_viagem())["frete"]
		self.assertEqual(self.situacao("Frete", concluido), "Concluído")
		cancelado = self.em_viagem()["frete"]
		self.cancelar(cancelado, "Caminhoneiro desistiu")
		self.assertEqual(self.situacao("Frete", cancelado), "Cancelado")
		with self.freeze_time(add_days(now_datetime(), 20)):  # o pagamento final já venceu
			tela = self.minha()
			(r,) = tela["reputacoes"]
			self.assertEqual((tela["a_avaliar"], tela["culpas"], r["concluidos"], r["cancelamentos"]), ([], [], 0, 0))
			with self.assertRaisesRegex(frappe.ValidationError, "contratado pelo app"):
				self.como(self.eu, avaliacao.avaliar, concluido, BOA)


class TestCulpa(ComReputacao):
	def test_quem_poe_a_culpa_em_si_mesmo_conta_na_hora(self):
		nome = self.imediato()
		self.cancelar(self.iniciar(carga=nome), "Caminhoneiro desistiu", self.eu)
		self.assertEqual((self.culpas_de(self.eu), self.culpas_de(self.empresa)), (1, 0))
		self.cancelar(self.iniciar(carga=nome), "Carga cancelada", self.empresa)
		self.assertEqual((self.culpas_de(self.eu), self.culpas_de(self.empresa)), (1, 1))
		self.assertEqual(self.da_lima(nome)["cancelamentos"], 1)
		self.assertEqual(self.minha()["culpas"], [])  # contra si mesmo não há o que contestar

	def test_a_culpa_posta_no_outro_lado_so_conta_depois_de_48_horas_e_ele_e_avisado_com_o_prazo(self):
		for quem, acusado, motivo in ((self.eu, self.empresa, "Dados da carga errados"), (self.empresa, self.eu, "Veículo indisponível")):
			with self.subTest(motivo):
				v = self.iniciar()
				self.cancelar(v, motivo, quem)
				ate = add_to_date(self.do_cancelamento(v, "concluido_em")[0], hours=48)
				self.assertEqual([self.culpas_de(acusado, h) for h in (0, 47.9, 48.1)], [0, 0, 1])
				self.assertEqual(self.culpas_de(quem, 49), 0 if acusado is self.empresa else 1)  # o de antes, já sem prazo
				(aviso,) = [a for a in self.textos(acusado) if a.assunto == "Frete cancelado"]
				self.assertIn(ate.strftime("%d/%m/%Y %H:%M"), aviso.texto)
				self.assertIn("conteste", aviso.texto)
				(culpa,) = self.minha(acusado)["culpas"]
				self.assertEqual((culpa["motivo"], culpa["contestar_ate"], culpa["pode_contestar"], culpa["conta"]), (motivo, ate, True, False))

	def test_contestada_so_conta_se_a_equipe_confirmar(self):
		for decisao, conta in (("Mantida", 1), ("Retirada", 0)):
			with self.subTest(decisao):
				v = self.iniciar()
				self.cancelar(v, "Caminhoneiro desistiu", self.empresa)
				(culpa,) = [c for c in self.minha()["culpas"] if c["frete"] == v["frete"]]
				self.contestar(culpa)
				self.assertEqual(self.culpas_de(self.eu, 24 * 60), 0)  # nem com o prazo da equipe vencido
				self.decidir_no_desk(decisao)
				self.assertEqual(self.culpas_de(self.eu), conta)
				frappe.db.delete(CONTESTACAO)
				frappe.db.delete("Cancelamento do Frete")
				frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_depois_de_48_horas_nao_se_contesta_mais(self):
		v = self.iniciar()
		self.cancelar(v, "Caminhoneiro desistiu", self.empresa)
		(culpa,) = self.minha()["culpas"]
		with self.freeze_time(add_to_date(culpa["contestar_ate"], seconds=1)):
			self.assertFalse(self.minha()["culpas"][0]["pode_contestar"])
			self.recusa("prazo para contestar", self.eu, avaliacao.contestar, culpa["sobre"], culpa["name"], "Texto fictício")

	def test_forca_maior_24_horas_sem_carregar_e_convite_recusado_ou_vencido_nao_contam(self):
		self.cancelar(self.iniciar(), "Força maior", self.eu)
		v = self.enviar(self.iniciar())
		with self.freeze_time(add_to_date(v["paradas"][0]["chegada"]["hora"], hours=24, seconds=1)):
			self.cancelar(v, "24 horas sem carregar", self.eu)
		for vencer in (False, True):
			nome = self.publicar(modalidade="Convite")["name"]
			frete = self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)["name"]
			if vencer:
				frappe.db.set_value("Frete", frete, "convite_vence_em", add_days(now_datetime(), -1))
				contratacao.vencer()
			else:
				self.como(self.eu, contratacao.responder, frete, 0)
			self.assertEqual(self.situacao("Frete", frete), "Cancelado")
		self.assertEqual((self.culpas_de(self.eu, 100), self.culpas_de(self.empresa, 100)), (0, 0))
		self.assertEqual((self.minha()["culpas"], self.minha(self.empresa)["culpas"]), ([], []))

	def test_o_cancelamento_pendente_ou_desfeito_nao_conta(self):
		v = self.autorizado()
		self.cancelar(v)  # a Lima põe a culpa nela mesma, e o CT-e ainda precisa cair
		self.assertEqual(self.do_frete(v)[0], "Cancelamento pendente")
		self.assertEqual(self.culpas_de(self.empresa), 0)
		frappe.db.set_value("Cancelamento do Frete", {"frete": v["frete"]}, "situacao", "Desfeito")
		self.assertEqual(self.culpas_de(self.empresa), 0)
		frappe.db.set_value("Cancelamento do Frete", {"frete": v["frete"]}, {"situacao": "Mantido", "concluido_em": now_datetime()})
		self.assertEqual(self.culpas_de(self.empresa), 1)


class TestContestarAvaliacao(ComReputacao):
	def recebida(self, notas=RUIM):
		v = self.concluido()
		self.avaliar(v, BOA)
		self.avaliar(v, notas)
		self.limpar_emails()
		return self.minha()["recebidas"][0]

	def test_a_avaliacao_contestada_sai_da_media_ate_uma_pessoa_responder(self):
		item = self.recebida()
		self.notas(4, 4, 4, 4, contratado=self.do_joao())
		media = lambda: self.minha()["reputacoes"][0]["media"]  # noqa: E731
		self.assertEqual(media(), 3.6)
		tela = self.contestar(item, texto="Cheguei antes da hora, está no Cheguei.")
		self.assertIsNone(media())
		(contestada,) = [x for x in tela["recebidas"] if x["name"] == item["name"]]
		self.assertEqual((contestada["contestacao"]["situacao"], contestada["pode_contestar"]), ("Aberta", False))
		doc = self.decidir_no_desk("Mantida", "O Cheguei foi depois da janela.")
		self.assertEqual((media(), doc.decidido_por, bool(doc.decidido_em)), (3.6, "Administrator", True))
		self.assertEqual([x["contestacao"]["resposta"] for x in self.minha()["recebidas"] if x["name"] == item["name"]], ["O Cheguei foi depois da janela."])
		self.decidir_no_desk("Retirada")  # a equipe viu que errou
		self.assertIsNone(media())

	def test_a_resposta_da_equipe_chega_aos_dois_lados_e_o_texto_so_a_quem_contestou(self):
		self.contestar(self.recebida(), texto="Relato fictício do João")
		self.decidir_no_desk("Retirada", "Fundamento fictício")
		do_joao, da_lima = self.textos(self.eu)[-1], self.textos(self.empresa)[-1]
		self.assertEqual((do_joao.assunto, do_joao.tipo, da_lima.assunto), ("Decisão sobre a contestação", "plataforma", "Decisão sobre a contestação"))
		self.assertIn("Fundamento fictício", do_joao.texto)
		self.assertNotIn("Fundamento fictício", f"{do_joao.texto_fora}{da_lima.texto}{da_lima.texto_fora}")
		self.assertNotIn("Relato fictício", frappe.as_json([*self.textos(self.eu), *self.textos(self.empresa), self.minha(self.empresa)]))

	def test_contesta_se_em_7_dias_e_a_equipe_tem_5_dias_uteis(self):
		item = self.recebida()
		with self.freeze_time(add_to_date(item["contestar_ate"], seconds=1)):
			self.recusa("prazo para contestar", self.eu, avaliacao.contestar, item["sobre"], item["name"], "Texto fictício")
		self.recusa("Escreva", self.eu, avaliacao.contestar, item["sobre"], item["name"], "  ")
		self.contestar(item)
		self.contestar(item, texto="De novo")  # o toque repetido fica com a primeira
		(doc,) = frappe.get_all(CONTESTACAO, fields=["pedido", "decidir_ate", "lado"])
		self.assertEqual((doc.pedido, doc.decidir_ate, doc.lado), ("Não foi assim: a Carga estava certa.", get_datetime(f"{dias_uteis(getdate(), 5)} 23:59:59"), "Contratado"))

	def test_a_decisao_no_desk_pede_o_fundamento_e_nao_reabre(self):
		self.contestar(self.recebida())
		for situacao, resposta, texto in (("Retirada", " ", "Escreva em"), ("Mantida", "ok", None), ("Aberta", "ok", "já foi decidido")):
			with self.subTest(situacao):
				if texto:
					with self.assertRaisesRegex(frappe.ValidationError, texto):
						self.decidir_no_desk(situacao, resposta)
					frappe.db.rollback()
				else:
					self.decidir_no_desk(situacao, resposta)

	def test_a_fila_vencida_abre_alerta_no_desk(self):
		self.contestar(self.recebida())
		alerta = {"alvo": "Reputação contestada", "resolvido_em": ["is", "not set"]}
		with self.freeze_time(add_to_date(frappe.get_last_doc(CONTESTACAO).decidir_ate, seconds=1)):
			filas.conferir()
			self.assertEqual(frappe.db.count("Alerta", alerta), 1)
			self.decidir_no_desk("Mantida")
			filas.conferir()
			self.assertEqual(frappe.db.count("Alerta", alerta), 0)

	def test_quem_foi_avaliado_e_avisado_quando_a_nota_aparece(self):
		v = self.concluido()
		self.avaliar(v, RUIM)
		avaliacao.avisar()
		self.assertEqual(self.avisos_por_email(self.eu), [])
		(pedido,) = self.minha()["a_avaliar"]
		with self.freeze_time(add_to_date(pedido["ate"], seconds=1)):
			avaliacao.avisar()
			avaliacao.avisar()
			self.assertEqual(self.avisos_por_email(self.eu), ["Você foi avaliado"])

	def test_com_as_duas_notas_os_dois_lados_sao_avisados_na_hora(self):
		v = self.concluido()
		self.avaliar(v, BOA)
		self.limpar_emails()
		self.avaliar(v, RUIM)
		self.assertEqual([self.avisos_por_email(a) for a in (self.eu, self.empresa)], [["Você foi avaliado"]] * 2)

	def test_duas_contestacoes_juntas_ficam_uma(self):
		item = self.recebida()
		pedidos = [(self.eu, "rota.frete.avaliacao.contestar", {"sobre": item["sobre"], "registro": item["name"], "texto": t}) for t in ("um", "dois")]
		self.assertEqual([r.status_code for r in self.ao_mesmo_tempo(pedidos, [("Carga", frappe.db.get_value("Frete", item["frete"], "carga"))])], [200, 200])
		self.assertEqual(frappe.db.count(CONTESTACAO), 1)


class TestAcesso(ComReputacao, ComMotorista):
	def recusado(self, ator, *pedidos):
		for metodo, dados in pedidos:
			with self.subTest(metodo):
				resposta = self.pela_api(ator, f"/api/method/rota.frete.avaliacao.{metodo}", dados)
				self.assertEqual((resposta.status_code, resposta.json.get("exc_type")), (403, "PermissionError"))

	def nada_pela_api_generica(self, ator):
		for doctype in (AVALIACAO, CONTESTACAO):
			nome = frappe.get_all(doctype, pluck="name")[0]
			for caminho in (
				f"/api/resource/{doctype}", f"/api/resource/{doctype}/{nome}", f"/api/v2/document/{doctype}/{nome}",
				f"/api/method/frappe.client.get_value?doctype={doctype}&fieldname=name", f"/api/method/frappe.client.get_count?doctype={doctype}",
			):  # fmt: skip
				with self.subTest(caminho):
					self.assertEqual(self.pela_api(ator, caminho).status_code, 403)

	def test_quem_nao_e_parte_nao_avalia_nao_contesta_e_nao_le(self):
		v = self.concluido()
		self.avaliar(v, BOA)
		self.avaliar(v, RUIM)
		item = self.minha()["recebidas"][0]
		self.contestar(item)
		outro = self.outro_tac()
		sem_cadastro = self.entrar()  # como o Recebedor e o Admin da Entidade: entram, sem ser Caminhoneiro nem Empresa
		pedidos = (("avaliar", {"frete": v["frete"], "notas": BOA}), ("contestar", {"sobre": item["sobre"], "registro": item["name"], "texto": "Texto fictício"}))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusado(outro, *pedidos)
		self.recusado(sem_cadastro, ("minha", None), *pedidos)
		self.recusado(self.empresa, pedidos[1])  # quem deu a nota não contesta por quem recebeu
		for ator in (self.eu, self.empresa, outro, sem_cadastro):
			self.nada_pela_api_generica(ator)
		self.assertEqual(self.pela_api(self.eu, "/api/method/rota.frete.avaliacao.minha").status_code, 200)

	def test_o_operador_nao_avalia_nem_contesta_pela_empresa(self):
		v = self.concluido()
		frappe.db.set_value("Membro da Empresa", {"empresa": self.empresa.empresa}, "papel", "Operador")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		contestar = {"sobre": AVALIACAO, "registro": "x", "texto": "Texto fictício"}
		self.recusado(self.empresa, ("minha", None), ("avaliar", {"frete": v["frete"], "notas": RUIM}), ("contestar", contestar))

	def test_o_motorista_que_dirigiu_nao_avalia_nao_le_e_a_nota_e_de_quem_tem_o_caminhao(self):
		ator, v = self.do_segundo()
		dele = self.enviar(self.enviar(self.assumir(v, ator), ator=ator), tipo="Saída", ator=ator)
		self.autorizar(v)
		dele = self.enviar(self.seguir(dele, ator), 1, ator=ator, posicao=ENTREGA)
		self.enviar(self.canhoto(dele, ator=ator), 1, "Saída", ator=ator, posicao=ENTREGA)
		self.marcar(v)
		self.avaliar(v, BOA)
		self.avaliar(v, RUIM)
		item = self.minha()["recebidas"][0]  # do João, que tem os caminhões
		self.contestar(item)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.pela_api(ator, "/api/method/rota.frete.atribuicao.minhas").status_code, 200)  # ele está logado
		self.recusado(ator, ("minha", None), ("avaliar", {"frete": v["frete"], "notas": BOA}), ("contestar", {"sobre": item["sobre"], "registro": item["name"], "texto": "oi"}))
		self.nada_pela_api_generica(ator)
		visto = frappe.as_json([self.ver(v["frete"], ator), self.como(ator, atribuicao.minhas), self.textos(ator)])
		self.assertNotIn("reputacao", visto)
		self.assertNotIn("avaliou", visto)

	def test_desligado_o_frete_nada_responde(self):
		self.configurar(frete_ligado=0)
		self.recusa("ainda não está aberto", self.eu, avaliacao.minha, erro=frappe.PermissionError)
		avaliacao.avisar()


class TestExcluirAConta(ComReputacao):
	def test_a_reputacao_sai_com_a_conta_e_a_nota_que_a_pessoa_deu_fica_sem_o_nome(self):
		v = self.concluido()
		self.avaliar(v, BOA)
		self.avaliar(v, RUIM)
		self.contestar(self.minha()["recebidas"][0], texto="Relato fictício")
		dono = self.do_joao()
		textos = self.como(self.eu, conta_da_pessoa.antes_de_excluir)
		self.assertTrue(any("Reputação" in t for t in textos["apaga"]) and any("avaliações que você deu" in t for t in textos["fica"]))
		with patch.object(conta_da_pessoa, "_pendencias", return_value=[]):  # o MDF-e aberto e o prazo do CT-e são do Emissor
			self.como(self.eu, conta_da_pessoa.excluir)
		self.assertEqual((frappe.db.count(CONTESTACAO), frappe.db.count(AVALIACAO, {"lado": "Contratante"})), (0, 0))
		self.assertEqual(reputacao.de(**dono)["avaliacoes"], 0)
		(da_lima,) = self.minha(self.empresa)["recebidas"]
		self.assertEqual(da_lima["notas"]["Espera"], 4)
		self.assertFalse([x for x in frappe.get_all("Version", {"ref_doctype": ["in", (AVALIACAO, CONTESTACAO)]}, pluck="data") if "Relato fictício" in x])
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": ["in", (AVALIACAO, CONTESTACAO)]}))
		# Quem saiu não se avalia mais.
		self.assertEqual(self.minha(self.empresa)["a_avaliar"], [])
		self.recusa("não está mais no app", self.empresa, avaliacao.avaliar, v["frete"], RUIM)

	def test_quem_volta_com_o_mesmo_cpf_comeca_sem_avaliacao(self):
		self.notas(1, 1, 1, 1, 1, contratado=self.do_joao())
		with patch.object(conta_da_pessoa, "_pendencias", return_value=[]):
			self.como(self.eu, conta_da_pessoa.excluir)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		with patch("rota.nucleo.test_cadastro.gerar_cpf", return_value=self.eu.cpf):
			de_novo = self.tac_cnpj()
		(r,) = self.minha(de_novo)["reputacoes"]
		self.assertEqual((r["media"], r["concluidos"], r["cancelamentos"]), (None, 0, 0))
