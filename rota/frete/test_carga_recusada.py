"""A carga recusada na entrega e a devolução (#111), pelas ações públicas e pelo Desk, com o MariaDB de verdade.

João (`self.eu`) é o TAC que trouxe a carga de Goiânia; Lima (`self.empresa`) contrata, e quem age é o Gestor dela. A rota tem
780 km nos dois sentidos, e o piso fictício é R$ 4.400,00.
"""

import base64
import hashlib

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from rota.emissor import acoes, emissao, eventos
from rota.frete import carga, carga_recusada, contratacao, filas, ocorrencia, ponto, recebedor
from rota.frete.test_entrega import ComRecebedor
from rota.frete.test_externo import NOME, SO_NUMEROS, ComExterno
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_ocorrencia import ComOcorrencia
from rota.frete.test_ponto import GOIANIA, SAO_PAULO, VERSAO, ceps_gz
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_repasse import ComRepasse
from rota.frete.test_viagem import ENTREGA, jpeg, relogios
from rota.nucleo import avisos

CASO = "Carga Recusada"
CAMPINAS = "13010000,-22.900000,-47.060000,120,40,CAMPINAS,SP,3509502"
EM_SAO_PAULO = {"uf": "SP", "cod_mun": "3550308"}
NO_MESMO_MUNICIPIO = {"cep": "01000-000", "uf": "SP", "municipio": "São Paulo", "endereco": "Armazém Fictício, 30, com a Ana"}
NOUTRO_MUNICIPIO = {"cep": "13010-000", "uf": "SP", "municipio": "Campinas", "endereco": "Depósito Fictício, 40, com o Rui"}
CIOT_DA_VOLTA = "210987654321"


class ComRecusa(ComOcorrencia):
	def setUp(self):
		super().setUp()
		ponto.carregar(ceps_gz(self, GOIANIA, SAO_PAULO, CAMPINAS), *VERSAO)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Alerta", {"alvo": "Cargas recusadas"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		super().tearDown()

	def no_portao(self, v=None, **dados):
		"""Cheguei na entrega, 3 horas depois de sair."""
		v = self.enviar(v or self.em_390_km(**dados), 1, posicao=ENTREGA)
		self.limpar_emails()
		return v

	def recusar(self, v, recusaram="Total", ator=None, **dados):
		"""O nome da Ocorrência."""
		dados = {"descricao": "Disseram que o pedido foi cancelado.", "parada": v["paradas"][1]["parada"], "posicao": ENTREGA, "recusaram": recusaram, **dados}
		return self.ocorrer(v, "Recusa", ator, **dados)["ocorrencias"][0]["name"]

	def recusada(self, recusaram="Total", **dados):
		v = self.no_portao(**dados)
		return v, self.recusar(v, recusaram)

	def caso(self, v, ator=None):
		return next(o["recusa"] for o in self.ver_ocorrencias(v, ator)["ocorrencias"] if o["recusa"])

	def de_volta(self, **coleta):
		"""Da entrega que recusou para onde a carga foi coletada, a partir de agora."""
		ida, volta = self.paradas()
		agora = now_datetime()
		janela = lambda de, ate: {"janela_inicio": str(add_to_date(agora, hours=de)), "janela_fim": str(add_to_date(agora, hours=ate))}  # noqa: E731
		return [{**volta, "tipo": "Coleta", **janela(-1, 30), **coleta}, {**ida, "tipo": "Entrega", **janela(12, 96)}]

	def devolver(self, nome, ator=None, **dados):
		return self.publicar(ator, **{"devolucao": nome, "paradas": self.de_volta(), "modalidade": "Convite", **dados})

	def da_oferta(self, carga_):
		return frappe.db.get_value("Frete", {"carga": carga_, "situacao": "Convidado"})

	def ao_convite(self, convite, aceita, ator=None, valor=PISO):
		return self.como(ator or self.eu, contratacao.responder, convite, aceita, valor=valor)

	def onde_deixar(self, nome, lugar=NO_MESMO_MUNICIPIO, ator=None):
		return self.como(ator or self.empresa, ocorrencia.onde_deixar, nome, **lugar)

	def liberar(self, v, **dados):
		return self.enviar(v, 1, "Saída", posicao=ENTREGA, **dados)

	def preso(self, v, texto="ainda não tem destino"):
		with self.assertRaisesRegex(frappe.ValidationError, texto):
			self.liberar(v)
		frappe.db.rollback()

	def passar(self, **tempo):
		com_o_tempo = self.freeze_time(add_to_date(now_datetime(), **tempo))
		com_o_tempo.__enter__()
		self.addCleanup(com_o_tempo.__exit__, None, None, None)

	def vencer(self, **tempo):
		self.passar(**(tempo or {"hours": 5, "minutes": 1}))
		carga_recusada.vencer()
		filas.conferir()

	def do_caso(self, nome, *campos):
		return frappe.db.get_value(CASO, {"ocorrencia": nome}, campos if len(campos) > 1 else campos[0])

	def sem_o_endereco(self):
		"""O endereço, com o nome de quem recebe, fica só no app."""
		texto = " ".join(frappe.get_all("E-mail Simulado", {"destino": self.eu.email}, pluck="texto"))
		self.assertIn("São Paulo/SP", texto)
		self.assertNotIn(NO_MESMO_MUNICIPIO["endereco"], texto)
		self.assertIn(NO_MESMO_MUNICIPIO["endereco"], str(self.como(self.eu, avisos.meus)["avisos"]))


class TestAbrir(ComRecusa):
	def test_a_recusa_total_segura_a_parada_a_viagem_nao_vira_entregue_e_a_estadia_conta(self):
		v, nome = self.recusada()
		tela = self.ver(v["frete"])
		self.assertEqual((tela["situacao"], tela["paradas"][1]["situacao"], tela["paradas"][1]["recusa"]["situacao"]), ("Na entrega", "Chegou", "Com a Empresa"))
		self.preso(v)
		self.passar(hours=4)
		self.preso(v)
		tela = self.ver(v["frete"])
		self.assertEqual((tela["situacao"], self.do_frete(v)[0], tela["paradas"][1]["estadia"]["situacao"]), ("Na entrega", "Em execução", "Contando"))
		self.assertGreaterEqual(tela["paradas"][1]["estadia"]["horas"], 4)

		self.passar(hours=3)
		self.onde_deixar(nome)
		v = self.liberar(self.ver(v["frete"]))
		self.assertEqual((v["situacao"], v["paradas"][1]["situacao"], self.do_frete(v)[0]), ("Entregue", "Recusada", "Concluído"))
		horas, valor = frappe.db.get_value("Estadia", {"viagem": v["name"], "parada": v["paradas"][1]["parada"]}, ["horas", "valor"])
		self.assertAlmostEqual(horas, 7, delta=0.05)  # as 7 horas inteiras, até o Liberado
		self.assertGreater(valor, 0)

	def test_a_empresa_e_avisada_do_prazo_e_quem_emite_do_insucesso(self):
		v, _nome = self.recusada()
		((assunto, texto),) = [(a["assunto"], a["texto"]) for a in self.avisos_do_frete()]
		self.assertEqual(assunto, "Ocorrência nova")
		self.assertIn("precisa responder no app até", texto)
		for segredo in ("pedido foi cancelado", "Recusa", "R$"):  # fora do app, nem o tipo nem o que foi escrito
			self.assertNotIn(segredo, texto)
		self.assertEqual(self.avisos_por_email(self.eu), ["Registre o insucesso na entrega"])
		prazo = get_datetime(self.caso(v)["responder_ate"]) - now_datetime()
		self.assertAlmostEqual(prazo.total_seconds(), 5 * 3600, delta=60)

	def test_so_quem_leva_registra_na_entrega_depois_do_cheguei_e_uma_vez(self):
		v = self.em_390_km()
		coleta, entrega = (p["parada"] for p in v["paradas"])
		for ator, dados, texto in (
			(self.eu, {}, "depois do Cheguei"), (self.eu, {"parada": coleta}, "depois do Cheguei"), (self.eu, {"parada": None}, "depois do Cheguei"),
			(self.eu, {"recusaram": None}, "toda ou só uma parte"), (self.empresa, {}, "quem está com ela"),
		):  # fmt: skip
			with self.subTest(dados), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.recusar(v, ator=ator, **{"parada": entrega, **dados})
			frappe.db.rollback()
		v = self.no_portao(v)
		for _vez in range(2):  # a fila sem sinal manda de novo
			self.recusar(v, id_local="do-aparelho")
		with self.assertRaisesRegex(frappe.ValidationError, "já foi registrada"):
			self.recusar(v)
		frappe.db.rollback()
		self.assertEqual((frappe.db.count(CASO, {"viagem": v["name"]}), frappe.db.count("Ocorrencia", {"viagem": v["name"]})), (1, 1))

	def test_quem_recebe_mudou_de_ideia_assina_e_a_parada_conclui_normal(self):
		v, nome = self.recusada()
		oferta = self.devolver(nome)["name"]
		convite = self.da_oferta(oferta)
		v = self.canhoto(self.ver(v["frete"]))
		self.recusa("não espera mais", self.empresa, ocorrencia.onde_deixar, nome, **NO_MESMO_MUNICIPIO)
		v = self.liberar(v)
		self.assertEqual((v["situacao"], v["paradas"][1]["situacao"], self.caso(v)["situacao"]), ("Entregue", "Concluída", "Recebida"))
		self.assertEqual((self.situacao("Carga", oferta), self.situacao("Frete", convite)), ("Cancelada", "Cancelado"))
		self.recusa("já foi respondido", self.eu, contratacao.responder, convite, 1, valor=PISO)

	def test_a_carga_recusada_nao_se_encerra_nem_a_viagem_termina_no_caminho_sem_destino(self):
		v, nome = self.recusada()
		self.recusa("sem destino", self.empresa, ocorrencia.encerrar, nome, "Resolvido")
		pane = next(o["name"] for o in self.ocorrer(v, "Pane")["ocorrencias"] if o["tipo"] == "Pane")
		self.recusa("sem destino", self.empresa, ocorrencia.concluir_parcial, pane)
		self.onde_deixar(nome)
		self.assertEqual(self.concluir(pane)["situacao"], "Entregue")

	def test_cancelado_o_frete_o_caso_fecha_e_a_oferta_cai(self):
		v, nome = self.recusada()
		oferta = self.devolver(nome)["name"]
		self.cancelar(v)
		self.assertEqual((self.do_caso(nome, "situacao"), self.situacao("Carga", oferta)), ("Cancelada", "Cancelada"))


class TestDevolucao(ComRecusa, ComMotorista):
	def test_a_devolucao_e_um_frete_novo_pago_acima_do_piso_e_oferecido_primeiro_a_quem_trouxe(self):
		v, nome = self.recusada()
		tela = self.como(self.empresa, ocorrencia.restante, nome)
		self.assertEqual((tela["coleta"]["cep"], tela["entrega"]["cep"], tela["a_quem_trouxe"], tela["impedimento"]), ("01000000", "74000000", True, None))
		self.recusa("abaixo do piso", self.empresa, carga.publicar, **self.dados(devolucao=nome, paradas=self.de_volta(), modalidade="Convite", valor=PISO - 1))
		self.recusa("primeira oferta", self.empresa, carga.publicar, **self.dados(devolucao=nome, paradas=self.de_volta(), modalidade="Aceite imediato"))
		self.limpar_emails()

		nova = self.devolver(nome, valor=5000)
		self.assertEqual((nova["devolucao"], nova["municipio_origem"], nova["municipio_destino"], nova["empresa"]), (True, "São Paulo", "Goiânia", self.empresa.empresa))
		self.assertEqual(self.avisos_por_email(self.eu), ["Devolução paga da carga recusada"])
		self.preso(v)  # a oferta ainda não é destino
		convite = self.caso(v, self.eu)["convite"]
		frete = self.ao_convite(convite, 1, valor=5000)
		self.assertEqual((frete["situacao"], frete["valor"], self.do_frete(v)[0]), ("Contratado", 5000, "Em execução"))
		self.assertNotEqual(frete["name"], v["frete"])
		self.assertEqual(frappe.db.get_value("Frete", frete["name"], ["contratante", "caminhoneiro"]), frappe.db.get_value("Frete", v["frete"], ["contratante", "caminhoneiro"]))
		self.assertEqual((self.caso(v)["situacao"], self.caso(v)["destino"]), ("Com destino", "Devolução"))

	def test_a_volta_so_comeca_depois_do_liberado_e_so_sai_com_a_nota_dela(self):
		v, nome = self.recusada()
		convite = self.da_oferta(self.devolver(nome)["name"])
		self.ao_convite(convite, 1)
		volta = self.ver(convite)
		self.registrar(convite, CIOT_DA_VOLTA)
		self.pedagio(convite, comprovante="999888777")
		with self.assertRaisesRegex(frappe.ValidationError, "Toque antes em Liberado"):
			self.enviar(volta, 0, posicao=ENTREGA)
		frappe.db.rollback()
		v = self.liberar(self.ver(v["frete"]))
		self.assertEqual((v["situacao"], v["paradas"][1]["situacao"]), ("Entregue", "Recusada"))
		volta = self.enviar(self.enviar(volta, 0, posicao=ENTREGA), 0, "Saída", posicao=ENTREGA)
		self.assertEqual(volta["situacao"], "Carregado")
		with self.assertRaisesRegex(frappe.ValidationError, "CT-e e o MDF-e autorizados"):
			self.seguir(volta)
		frappe.db.rollback()

	def test_ele_recusa_sem_culpa_e_a_empresa_manda_outro_caminhao(self):
		v, nome = self.recusada()
		oferta = self.devolver(nome)["name"]
		self.recusa("convite aberto", self.empresa, ocorrencia.onde_deixar, nome, **NO_MESMO_MUNICIPIO)
		convite = self.da_oferta(oferta)
		self.ao_convite(convite, 0)
		self.assertEqual(frappe.db.get_value("Frete", convite, ["situacao", "culpa"]), ("Cancelado", "Ninguém"))
		caso = self.caso(v)
		self.assertEqual((caso["situacao"], caso["primeiro"], caso["pode_devolver"], caso["pode_indicar"]), ("Com a Empresa", False, True, True))
		self.assertAlmostEqual((get_datetime(caso["responder_ate"]) - now_datetime()).total_seconds(), 5 * 3600, delta=60)
		self.preso(v)

		nova = self.devolver(nome, modalidade="Aceite imediato")["name"]
		self.assertEqual(self.situacao("Carga", oferta), "Cancelada")  # uma devolução por vez
		self.preso(v)
		outro = self.outro_tac()
		self.aceitar(nova, outro)
		self.assertEqual((self.caso(v)["situacao"], self.caso(v)["destino"]), ("Com destino", "Outro caminhão"))
		self.assertEqual(self.liberar(self.ver(v["frete"]))["paradas"][1]["situacao"], "Recusada")

	def test_o_convite_que_vence_devolve_o_caso_a_empresa(self):
		v, nome = self.recusada()
		self.devolver(nome)
		self.passar(hours=24, minutes=1)
		contratacao.vencer()
		self.assertEqual((self.caso(v)["situacao"], self.caso(v)["primeiro"]), ("Com a Empresa", False))

	def test_a_devolucao_leva_a_mesma_carga_da_mesma_entrega_e_repetir_nao_duplica(self):
		v, nome = self.recusada()
		for dados in ({"peso_kg": 26000}, {"ncm": "1005.90.10"}, {"tipo_carga": "Neogranel"}, {"paradas": self.de_volta(cep="13010-000", municipio="Campinas")}):
			with self.subTest(dados), self.assertRaisesRegex(frappe.ValidationError, "mesma carga|NCM|coeficiente"):
				self.devolver(nome, **dados)
			frappe.db.rollback()
		self.devolver(nome)
		with self.assertRaisesRegex(frappe.ValidationError, "convite aberto"):
			self.devolver(nome)
		frappe.db.rollback()
		self.assertEqual(frappe.db.count("Carga", {"devolucao_de": v["carga"]}), 1)
		self.recusa("não é seu", self.gestor(), carga.publicar, **self.dados(devolucao=nome, paradas=self.de_volta(), modalidade="Convite"), erro=frappe.PermissionError)

	def test_o_frete_da_devolucao_caiu_e_a_carga_volta_a_esperar_destino(self):
		v, nome = self.recusada()
		convite = self.da_oferta(self.devolver(nome)["name"])
		self.ao_convite(convite, 1)
		self.cancelar({"frete": convite}, "Caminhoneiro desistiu", ator=self.eu)
		self.assertEqual((self.caso(v)["situacao"], self.caso(v)["destino"]), ("Com a Empresa", None))
		self.preso(v)


class TestOutroLugar(ComRecusa):
	def test_no_mesmo_municipio_o_mdfe_continua_e_ele_e_liberado(self):
		v, nome = self.recusada()
		self.recusa("Informe o CEP", self.empresa, ocorrencia.onde_deixar, nome, **{**NO_MESMO_MUNICIPIO, "endereco": " "})
		self.recusa("Não achamos", self.empresa, ocorrencia.onde_deixar, nome, **{**NO_MESMO_MUNICIPIO, "municipio": "Lugar Nenhum"})
		self.onde_deixar(nome)
		self.assertIn("Destino da carga recusada", self.avisos_por_email(self.eu))
		self.sem_o_endereco()
		self.assertEqual((self.caso(v, self.eu)["endereco"], self.caso(v)["falta"]), (NO_MESMO_MUNICIPIO["endereco"], None))
		self.recusa("não espera mais", self.empresa, ocorrencia.onde_deixar, nome, **NOUTRO_MUNICIPIO)
		with self.assertRaisesRegex(frappe.ValidationError, "já tem destino"):
			self.canhoto(v)
		frappe.db.rollback()
		self.assertEqual(self.liberar(self.ver(v["frete"]))["paradas"][1]["situacao"], "Recusada")

	def test_noutro_municipio_so_sai_com_o_mdfe_novo_da_mesma_nota_para_la(self):
		v, nome = self.recusada()
		self.evento(v, acoes.INSUCESSO, motivo="2")
		self.assertFalse(self.caso(v)["falta_o_insucesso"])
		self.onde_deixar(nome, NOUTRO_MUNICIPIO)
		self.assertIn("encerra o MDF-e antigo", self.caso(v)["falta"])
		self.preso(v, "falta o MDF-e novo.*encerra o MDF-e antigo")
		self.limpar_emails()
		self.evento(v, "Encerrar", local=EM_SAO_PAULO)
		self.assertIn("Emita o MDF-e do novo destino", self.avisos_por_email(self.eu))
		self.preso(v, "falta o MDF-e novo.*toca em Emitir")
		nota = self.nota(v).name
		self.emitir(nota)
		self.como(self.eu, emissao.processar, nota)
		self.entregar_avisos()
		self.assertEqual([(d.tipo, d.situacao) for d in self.nota(v).documentos], [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		self.assertIn("<cMunDescarga>3509502</cMunDescarga>", self.nota(v).documentos[-1].xml)
		self.assertEqual(self.liberar(self.ver(v["frete"]))["paradas"][1]["situacao"], "Recusada")
		self.assertEqual(self.do_frete(v)[0], "Concluído")

	def test_o_insucesso_leva_a_hora_e_a_foto_da_recusa(self):
		v, nome = self.recusada()
		self.assertTrue(self.caso(v, self.eu)["falta_o_insucesso"])
		self.evento(v, acoes.INSUCESSO, motivo="2")
		(evento,) = self.nota(v).eventos
		cte = next(d for d in self.nota(v).documentos if d.tipo == "CT-e")
		self.assertIn(f"<hashTentativaEntrega>{eventos.hash_da_tentativa(cte.chave, base64.b64encode(jpeg()).decode())}</hashTentativaEntrega>", evento.xml)
		hora = get_datetime(frappe.db.get_value("Ocorrencia", nome, "hora")).replace(microsecond=0)
		self.assertIn(f"<dhTentativaEntrega>{hora.isoformat()}-03:00</dhTentativaEntrega>", evento.xml)


class TestParcial(ComRecusa):
	def test_a_parte_recebida_conclui_com_o_comprovante_e_a_recusada_espera_destino(self):
		v, nome = self.recusada("Parcial")
		v = self.canhoto(v)
		self.preso(v)
		self.devolver(nome, peso_kg=5000)
		self.ao_convite(self.caso(v, self.eu)["convite"], 1)
		v = self.liberar(self.ver(v["frete"]))
		self.assertEqual((v["situacao"], v["paradas"][1]["situacao"], self.do_frete(v)[0]), ("Entregue", "Concluída com ressalva", "Concluído"))

	def test_depois_do_comprovante_so_se_registra_a_recusa_de_uma_parte(self):
		v = self.canhoto(self.no_portao())
		with self.assertRaisesRegex(frappe.ValidationError, "já assinou"):
			self.recusar(v)
		frappe.db.rollback()
		self.recusar(v, "Parcial")
		self.preso(v)

	def test_com_destino_mas_sem_comprovante_a_parte_recebida_nao_conclui(self):
		v, nome = self.recusada("Parcial")
		self.onde_deixar(nome)
		self.preso(v, "comprovante")
		self.assertEqual(self.liberar(self.canhoto(self.ver(v["frete"])))["paradas"][1]["situacao"], "Concluída com ressalva")


class TestSemResposta(ComRecusa):
	def test_carga_recusada_sem_resposta_da_empresa_no_prazo(self):
		v, nome = self.recusada()
		self.vencer(hours=4, minutes=50)
		self.assertEqual((self.do_caso(nome, "situacao"), frappe.db.exists("Alerta", {"alvo": "Cargas recusadas"})), ("Com a Empresa", None))
		self.limpar_emails()
		for _vez in range(2):  # o job roda a cada 5 minutos
			self.vencer(minutes=11)
		self.assertEqual(self.do_caso(nome, "situacao"), "Com a plataforma")
		self.assertTrue(frappe.db.exists("Alerta", {"alvo": "Cargas recusadas"}))
		for ator in (self.eu, self.empresa):
			self.assertEqual(self.avisos_por_email(ator), ["Carga recusada sem resposta"])
		self.preso(v)
		self.assertEqual(self.ver(v["frete"])["paradas"][1]["estadia"]["situacao"], "Contando")

		doc = frappe.get_doc(CASO, {"ocorrencia": nome})
		doc.update({"situacao": "Com destino", "destino": "Devolução", "resposta": "Falei com os dois."})
		frappe.set_user("Administrator")
		with self.assertRaisesRegex(frappe.ValidationError, "Outro lugar"):
			doc.save()
		frappe.db.rollback()
		doc = frappe.get_doc(CASO, {"ocorrencia": nome})
		doc.update({"situacao": "Com destino", "destino": "Outro lugar", "resposta": "Falei com os dois.", **NO_MESMO_MUNICIPIO})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual((doc.decidido_por, doc.cod_mun), ("Administrator", "3550308"))
		filas.conferir()
		self.assertFalse(frappe.db.exists("Alerta", {"alvo": "Cargas recusadas", "situacao": "Aberto"}))
		self.assertIn("Destino da carga recusada", self.avisos_por_email(self.eu))
		self.sem_o_endereco()
		self.assertEqual(self.liberar(self.ver(v["frete"]))["paradas"][1]["situacao"], "Recusada")

	def test_a_empresa_ainda_responde_com_o_caso_na_plataforma(self):
		v, nome = self.recusada()
		self.vencer()
		self.onde_deixar(nome)
		self.assertEqual(self.do_caso(nome, "situacao"), "Com destino")

	def prazo(self, horas):
		frappe.set_user("Administrator")
		frappe.get_doc("Parametros do Frete").update({"prazo_da_carga_recusada": horas}).save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def test_o_prazo_e_o_dos_parametros(self):
		self.addCleanup(self.prazo, 5)
		self.prazo(2)
		_v, nome = self.recusada()
		self.vencer(hours=2, minutes=1)
		self.assertEqual(self.do_caso(nome, "situacao"), "Com a plataforma")


class TestQuemVe(ComRecusa, ComMotorista, ComRecebedor):
	def test_o_motorista_registra_e_nao_ve_valor_nem_a_oferta(self):
		gestor = self.transportadora(1)
		v = self.fechado(gestor)
		dirige = self.motorista(gestor)
		self.assumir(v, dirige, gestor)
		self.enviar(self.ver(v["frete"], dirige), ator=dirige)
		v = self.enviar(self.ver(v["frete"], dirige), tipo="Saída", ator=dirige)
		self.autorizar(v, gestor)
		v = self.enviar(self.seguir(v, dirige), 1, ator=dirige, posicao=ENTREGA)
		self.limpar_emails()
		nome = self.recusar(v, ator=dirige)
		self.assertIn("Ocorrência nova", self.avisos_por_email(gestor))
		self.devolver(nome, valor=4987)
		for tela in (self.ver_ocorrencias(v, dirige), self.ver(v["frete"], dirige)):
			for segredo in ("4987", "4.987", "R$", "valor"):
				self.nao_vaza(segredo, frappe.as_json(tela))
		caso = self.caso(v, dirige)
		self.assertEqual((caso["devolucao"], caso["convite"], caso["pode_devolver"], caso["pode_indicar"]), (None, None, False, False))
		self.assertTrue(self.caso(v, gestor)["convite"])
		self.recusa("Só o Gestor", dirige, ocorrencia.onde_deixar, nome, erro=frappe.PermissionError, **NO_MESMO_MUNICIPIO)
		self.recusa("Só o Gestor", gestor, ocorrencia.onde_deixar, nome, erro=frappe.PermissionError, **NO_MESMO_MUNICIPIO)

	def test_o_recebedor_nao_sabe_do_caso_e_a_carga_com_destino_ele_nao_confirma(self):
		v = self.pronta()
		quem = self.recebe(v)
		antes = self.como(quem, recebedor.minhas)
		nome = self.recusar(v)
		self.devolver(nome, valor=4987)
		self.assertEqual(self.como(quem, recebedor.minhas), antes)
		self.ao_convite(self.caso(v, self.eu)["convite"], 1, valor=4987)
		self.assertEqual(self.como(quem, recebedor.minhas), antes)
		self.recusa("já tem destino", quem, recebedor.confirmar, antes["entregas"][0]["entrega"])
		self.recusa("cadastro", quem, ocorrencia.ver, v["frete"], erro=frappe.PermissionError)

	def test_outra_empresa_e_outro_tac_nao_veem_nem_decidem_e_ninguem_le_pela_api(self):
		v, nome = self.recusada()
		oferta = self.devolver(nome)["name"]
		for ator in (self.gestor(), self.outro_tac()):
			self.recusa("não é seu", ator, ocorrencia.ver, v["frete"], erro=frappe.PermissionError)
			self.recusa("não é seu", ator, ocorrencia.onde_deixar, nome, erro=frappe.PermissionError, **NO_MESMO_MUNICIPIO)
			self.assertNotIn(oferta, self.nomes_no_mural(ator))
			with self.assertRaises(frappe.PermissionError):
				self.como(ator, carga.ler, oferta)
			frappe.db.rollback()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição é de verdade
		for ator in (self.eu, self.empresa):
			for caminho in (f"/api/resource/{CASO}", f"/api/resource/{CASO}/{frappe.db.get_value(CASO, {'ocorrencia': nome})}"):
				self.assertEqual(self.pela_api(ator, caminho).status_code, 403, caminho)


class TestAoMesmoTempo(ComRecusa):
	"""Por HTTP, com a Carga presa até todos esperarem por ela."""

	def juntos(self, cargas, *pedidos):
		return [r.status_code for r in self.ao_mesmo_tempo(pedidos, [("Carga", c) for c in cargas])]

	def test_dois_toques_publicam_uma_devolucao_so(self):
		v, nome = self.recusada()
		dados = self.dados(devolucao=nome, paradas=self.de_volta(), modalidade="Convite")
		codigos = self.juntos([v["carga"]], *[(self.empresa, "rota.frete.carga.publicar", dados)] * 2)
		self.assertEqual(sorted(c == 200 for c in codigos), [False, True])
		self.assertEqual((frappe.db.count("Carga", {"devolucao_de": v["carga"]}), frappe.db.count("Frete", {"situacao": "Convidado"})), (1, 1))

	def test_o_aceite_junto_com_quem_recebeu_mudando_de_ideia_um_dos_dois_vale(self):
		v, nome = self.recusada()
		oferta = self.devolver(nome)["name"]
		convite = self.da_oferta(oferta)
		foto = base64.b64encode(jpeg()).decode()
		canhoto = {
			"viagem": v["name"], "parada": v["paradas"][1]["parada"], "tipo": "Canhoto", "foto": foto, "foto_hash": hashlib.sha256(jpeg()).hexdigest(),
			"relogios": relogios(), "id_local": frappe.generate_hash(), "posicao": None, "nome": "Maria da Doca", "cpf_inicio": "123",
		}  # fmt: skip
		aceitou, assinou = self.juntos(
			[v["carga"], oferta], (self.eu, "rota.frete.contratacao.responder", {"frete": convite, "aceita": 1, "valor": PISO}), (self.eu, "rota.frete.viagem.registrar", canhoto)
		)
		self.assertEqual(sorted((aceitou == 200, assinou == 200)), [False, True])
		self.assertEqual(self.do_caso(nome, "situacao"), "Com destino" if aceitou == 200 else "Recebida")


class TestRepasse(ComRecusa, ComRepasse):
	def test_quem_escolhe_e_a_transportadora_e_o_embarcador_ve_sem_valor(self):
		pai, v = self.fechado_com_o_tac()
		v = self.carregar(v)
		dela = self.emitir_a_dela(pai)
		self.emitir_a_dele(self.ver(v["frete"]))
		self.sair(dela.name, self.dona)
		v = self.no_portao(self.seguir(self.ver(v["frete"])))
		nome = self.recusar(v)
		self.assertIn("Registre o insucesso na entrega", self.avisos_por_email(self.dona))  # ela também emitiu um CT-e
		self.recusa("não é seu", self.empresa, ocorrencia.onde_deixar, nome, erro=frappe.PermissionError, **NO_MESMO_MUNICIPIO)
		nova = self.devolver(nome, self.dona, valor=4987)
		self.assertEqual(nova["empresa"], self.dona.empresa)
		tela = self.ver_ocorrencias({"frete": pai})
		self.assertEqual((tela["ocorrencias"][0]["recusa"]["situacao"], tela["ocorrencias"][0]["recusa"]["devolucao"]), ("Oferta feita", None))
		self.nao_vaza("4987", frappe.as_json(tela))
		self.ao_convite(self.caso(v, self.eu)["convite"], 1, valor=4987)
		self.liberar(self.ver(v["frete"]))
		do_pai = self.do_embarcador(pai)
		self.assertEqual((do_pai["situacao"], do_pai["paradas"][1]["situacao"], self.situacao("Frete", pai)), ("Entregue", "Recusada", "Concluído"))


class TestExterno(ComRecusa, ComExterno):
	def test_no_externo_quem_registrou_diz_sozinho_onde_deixou_sem_prazo(self):
		v = self.no_portao(self.seguir(self.carregar(self.em_viagem())))
		nome = self.recusar(v)
		caso = self.caso(v, self.eu)
		self.assertEqual((caso["responder_ate"], caso["pode_devolver"], caso["pode_indicar"]), (None, False, True))
		self.vencer()
		self.assertEqual(self.do_caso(nome, "situacao"), "Com a Empresa")
		self.preso(v)
		self.onde_deixar(nome, NOUTRO_MUNICIPIO, self.eu)
		self.assertEqual(self.liberar(self.ver(v["frete"]))["paradas"][1]["situacao"], "Recusada")
		self.assertEqual((self.do_frete(v)[0], self.avisos_por_email(self.eu)), ("Concluído", ["Estadia na entrega"]))  # nada sobre a recusa

	def recusada_com_documento(self):
		from rota.emissor.test_emissao import nota_completa

		remetente, destinatario = nota_completa()["participantes"]
		v = self.autorizar(self.carregar(self.em_viagem()), participantes=[{**remetente, "nome": NOME, "documento": SO_NUMEROS}, destinatario])
		v = self.no_portao(self.seguir(v))
		return v, self.recusar(v)

	def com_o_mdfe_novo(self, lugar):
		"""O XML do MDF-e novo, que sai depois de encerrar o antigo, e o caminhão liberado."""
		v, nome = self.recusada_com_documento()
		self.onde_deixar(nome, lugar, self.eu)
		self.assertIn("encerra o MDF-e antigo", self.caso(v, self.eu)["falta"])
		self.evento(v, "Encerrar", local=EM_SAO_PAULO)
		self.assertIn("toca em Emitir", self.caso(v, self.eu)["falta"])
		nota = self.nota(v).name
		self.emitir(nota)
		self.como(self.eu, emissao.processar, nota)
		self.entregar_avisos()
		documentos = self.nota(v).documentos
		self.assertEqual([(d.tipo, d.situacao) for d in documentos], [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		self.assertEqual(self.liberar(self.ver(v["frete"]))["paradas"][1]["situacao"], "Recusada")
		self.assertEqual(self.do_frete(v)[0], "Concluído")
		return documentos[-1].xml

	def test_com_a_nota_do_app_a_carga_vai_para_outra_cidade_com_o_mdfe_novo(self):
		self.assertIn("<cMunDescarga>3509502</cMunDescarga>", self.com_o_mdfe_novo(NOUTRO_MUNICIPIO))

	def test_a_carga_que_volta_a_quem_mandou_sai_no_mdfe_novo_para_la(self):
		"""O externo não tem devolução: quem registrou indica o lugar da coleta."""
		xml = self.com_o_mdfe_novo({"cep": "74000-000", "uf": "GO", "municipio": "Goiânia", "endereco": "Rua Fictícia, 1"})
		self.assertIn("<cMunDescarga>5208707</cMunDescarga>", xml)
		self.assertIn("<UFFim>GO</UFFim>", xml)

	def test_com_o_mdfe_antigo_aberto_o_app_lembra_e_nao_prende(self):
		v, nome = self.recusada_com_documento()
		self.onde_deixar(nome, NOUTRO_MUNICIPIO, self.eu)
		self.assertIn("antes do Liberado", self.caso(v, self.eu)["falta"])
		self.assertEqual(self.liberar(self.ver(v["frete"]))["paradas"][1]["situacao"], "Recusada")
		self.assertEqual(([d.situacao for d in self.nota(v).documentos], self.caso(v, self.eu)["falta"]), (["Autorizado"] * 2, None))

	def test_sem_a_nota_do_app_ele_so_lembra_do_mdfe_de_fora(self):
		v = self.no_portao(self.seguir(self.carregar(self.em_viagem())))
		self.onde_deixar(self.recusar(v), NOUTRO_MUNICIPIO, self.eu)
		self.assertRegex(self.caso(v, self.eu)["falta"], "Campinas/SP.*fora do app")
		self.assertEqual(self.liberar(self.ver(v["frete"]))["paradas"][1]["situacao"], "Recusada")
