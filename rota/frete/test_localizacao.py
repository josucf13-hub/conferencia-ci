"""Localização no trajeto, previsão de chegada e atraso (#103), como as pessoas logadas dos dois lados.

MariaDB de verdade e rota do Simulado, a 60 km/h. A coleta vai do dia 1 ao dia 2 e a entrega do dia 3 ao dia 4, às 08:00.
"""

from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, get_datetime, getdate, now_datetime
from rq.timeouts import JobTimeoutException

from rota.frete import localizacao, recebedor, trajeto, viagem
from rota.frete.test_entrega import ComRecebedor
from rota.frete.test_viagem import COLETA, ENTREGA, ComViagem
from rota.nucleo import adaptadores

ANAPOLIS = {"latitude": -16.33, "longitude": -48.95, "precisao": 30, "simulada": False}
UBERLANDIA = {"latitude": -18.92, "longitude": -48.28, "precisao": 30, "simulada": False}


def marca(quando, corrido=0, execucao="a"):
	return {"relogio": quando.timestamp() * 1000, "corrido": corrido, "execucao": execucao}


class ComTrajeto(ComViagem):
	def setUp(self):
		super().setUp()
		self.como(self.eu, localizacao.escolher, True, localizacao.TEXTO)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def ponto(self, lugar=ANAPOLIS, atras=0, **mudancas):
		"""Um ponto feito há `atras` minutos, no mesmo uso do app."""
		quando = add_to_date(now_datetime(), minutes=-atras)
		return {**lugar, "id_local": frappe.generate_hash(), "registro": marca(quando, -atras * 60_000), **mudancas}

	def mandar(self, v, *pontos, ator=None, envio=None):
		return self.como(ator or self.eu, localizacao.enviar, v["name"], list(pontos), envio or marca(now_datetime()))

	def pontos(self, v):
		return frappe.get_all("Ponto do Trajeto", {"viagem": v["name"]}, ["*"], order_by="hora")

	def posicao(self, v, ator=None):
		return self.como(ator or self.empresa, localizacao.ver, v["name"])["posicao"]

	def entrega(self, v, ator=None):
		return self.ver(v["frete"], ator or self.empresa)["paradas"][1]

	def daqui_a(self, **tempo):
		return self.freeze_time(add_to_date(now_datetime(), **tempo))

	def no_dia(self, dias, hora):
		return self.freeze_time(f"{add_days(getdate(), dias)} {hora}")

	def atrasos(self):
		return [a for a in self.avisos_do_frete() if a.assunto == "Atraso na chegada"]


class TestEnvio(ComTrajeto):
	def test_so_vale_do_liberado_da_primeira_coleta_ao_cheguei_da_ultima_entrega(self):
		v = self.enviar(self.iniciar())
		with self.assertRaisesRegex(frappe.ValidationError, "ainda não saiu da primeira coleta"):
			self.mandar(v, self.ponto())
		frappe.db.rollback()
		v = self.autorizar(self.enviar(v, tipo="Saída"))
		with self.daqui_a(hours=5):
			de_antes = self.ponto(atras=5 * 60 + 10)  # dez minutos antes do Liberado
			self.assertEqual(self.mandar(v, de_antes, self.ponto(atras=60), self.ponto()), {"recebidos": 2, "continua": True})
			self.enviar(self.seguir(v), 1, posicao=ENTREGA)
		with self.daqui_a(hours=6):
			do_caminho = self.ponto(UBERLANDIA, atras=120)  # sem sinal: chega depois do Cheguei, feito antes dele
			self.assertEqual(self.mandar(v, do_caminho, self.ponto()), {"recebidos": 1, "continua": False})
		self.assertEqual(len(self.pontos(v)), 3)

	def test_a_viagem_concluida_no_caminho_para_de_receber_pontos(self):
		"""Concluída com o que foi feito (#110), ela nunca tem o Cheguei da última entrega: o trajeto acaba quando ela acaba."""
		v = self.carregar()
		with self.daqui_a(hours=3):
			frappe.db.set_value("Viagem", v["name"], {"situacao": "Entregue", "entregue_em": now_datetime()})  # como ocorrencia._concluir_parcial
		with self.daqui_a(hours=5):
			de_antes = self.ponto(atras=150)  # sem sinal: feito antes do fim
			self.assertEqual(self.mandar(v, de_antes, self.ponto(UBERLANDIA)), {"recebidos": 1, "continua": False})

	def test_lote_repetido_e_fora_de_ordem_conta_uma_vez_com_a_hora_de_cada_ponto(self):
		v = self.carregar()
		with self.daqui_a(hours=3):
			agora = now_datetime()
			novo, velho = self.ponto(UBERLANDIA, atras=10), self.ponto(atras=130)
			for lote in ((novo,), (velho, novo), (novo, velho)):
				self.mandar(v, *lote)
			horas = [round((agora - p.hora).total_seconds() / 60) for p in self.pontos(v)]
			self.assertEqual(horas, [130, 10])
			self.assertEqual(self.posicao(v)["latitude"], UBERLANDIA["latitude"])  # o último é o mais novo, não o que chegou por último

	def test_relogio_adiantado_do_celular_nao_muda_a_hora_do_ponto(self):
		v = self.carregar()
		with self.no_dia(1, "12:00"):  # congelado, o .timestamp() perde o fuso: perto da meia-noite o dia mudava
			agora = now_datetime()
			errado = lambda atras: add_to_date(agora, days=2, minutes=-atras)  # noqa: E731
			ancora = {**marca(errado(170), 0, "z"), "servidor": str(add_to_date(agora, minutes=-170))}
			# O app fechou no meio: só a âncora diz que o relógio está sempre os mesmos dois dias à frente.
			self.mandar(v, self.ponto(registro=marca(errado(40), 0, "b"), ancora=ancora), envio=marca(errado(0), 0, "c"))
			p = self.pontos(v)[0]
			self.assertEqual((round((agora - p.hora).total_seconds() / 60), p.relogio_nao_conferido), (40, 0))
			self.assertEqual(p.hora_do_aparelho.date(), errado(40).date())

	def test_relogio_mudado_no_caminho_entra_marcado_e_nao_vira_a_ultima_posicao(self):
		v = self.carregar()
		with self.daqui_a(hours=3):
			agora = now_datetime()
			self.mandar(v, self.ponto(atras=60), self.ponto(UBERLANDIA, registro=marca(add_to_date(agora, days=-9), 0, "b")))
			marcado = next(p for p in self.pontos(v) if p.relogio_nao_conferido)
			self.assertGreaterEqual(marcado.hora, get_datetime(frappe.db.get_value("Parada da Viagem", {"parent": v["name"], "idx": 1}, "saiu_em")))
			self.assertEqual(self.posicao(v)["latitude"], ANAPOLIS["latitude"])

	def test_ponto_de_outra_pessoa_e_recusado_e_o_quebrado_nao_entra(self):
		outro = self.outro_tac()
		v = self.carregar()
		for ator in (outro, self.empresa):
			with self.assertRaises(frappe.PermissionError):
				self.mandar(v, self.ponto(), ator=ator)
			frappe.db.rollback()
		quebrados = [{}, None, self.ponto(latitude=95), self.ponto(registro={}), self.ponto(id_local="")]
		self.assertEqual(self.mandar(v, *quebrados)["recebidos"], 0)
		with self.assertRaisesRegex(frappe.ValidationError, "Envio inválido"):
			self.mandar(v, *[self.ponto()] * 201)
		self.assertEqual(self.pontos(v), [])

	def test_o_ponto_nao_entra_na_viagem_cancelada(self):
		v = self.carregar()
		frappe.db.set_value("Viagem", v["name"], "situacao", "Cancelada")
		self.assertEqual(self.mandar(v, self.ponto()), {"recebidos": 0, "continua": False})

	def test_quem_aceitou_o_texto_antigo_so_volta_a_mandar_pontos_depois_de_aceitar_o_novo(self):
		"""#108: o texto passou a dizer que o ponto também serve à conta do trecho feito."""
		v = self.carregar()
		pessoa = frappe.db.get_value("Pessoa", {"usuario": self.eu.usuario})
		nada = {"recebidos": 0, "continua": False, "aceitar": True}
		with self.daqui_a(hours=1):
			for aceito in (None, "2026-12-25"):  # de antes de o servidor guardar a versão, e a versão anterior
				frappe.db.set_value("Pessoa", pessoa, "localizacao_texto", aceito)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
				self.assertEqual(self.mandar(v, self.ponto()), nada)
			with self.assertRaisesRegex(frappe.ValidationError, "Atualize o app"):  # app antigo, com a explicação antiga
				self.como(self.eu, localizacao.escolher, True, "2026-12-25")
			frappe.db.rollback()
			self.assertEqual(self.mandar(v, self.ponto()), nada)
			self.como(self.eu, localizacao.escolher, True, localizacao.TEXTO)
			self.assertEqual(self.mandar(v, self.ponto()), {"recebidos": 1, "continua": True})
			self.como(self.eu, localizacao.escolher, False, "2026-12-25")  # parar vale com qualquer versão
			self.assertEqual(self.mandar(v, self.ponto()), nada)
		self.assertEqual(len(self.pontos(v)), 1)

	def test_o_app_e_o_servidor_falam_da_mesma_versao_do_texto(self):
		no_app = (Path(frappe.get_app_path("rota")).resolve().parent / "front/src/localizacao-texto.ts").read_text()
		self.assertIn(f" TEXTO = '{localizacao.TEXTO}'", no_app)
		self.assertIn(f" TEXTO_DO_EMPREGADO = '{localizacao.TEXTO_DO_EMPREGADO}'", no_app)

	def test_a_escolha_fica_na_auditoria_com_a_versao_do_texto(self):
		self.como(self.eu, localizacao.escolher, True, localizacao.TEXTO)
		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Localização no trajeto ligada", "pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})})
		self.assertIn("2026-12-25", evento.as_json())
		with self.assertRaises(frappe.PermissionError):
			self.como(self.empresa, localizacao.escolher, True, localizacao.TEXTO)


class TestQuemConsulta(ComTrajeto):
	def test_a_empresa_do_frete_ve_a_posicao_e_o_caminhoneiro_ve_quem_consultou(self):
		outra = self.gestor()
		v = self.carregar()
		self.mandar(v, self.ponto(UBERLANDIA))
		with self.assertRaises(frappe.PermissionError):
			self.posicao(v, outra)
		self.assertEqual(self.como(self.eu, localizacao.tela), {"dias": 30, "empregado": False, "consultas": []})
		p = self.posicao(v)
		self.assertEqual((p.latitude, p.longitude, p.precisao_m), (-18.92, -48.28, 30))
		(c,) = self.como(self.eu, localizacao.tela)["consultas"]
		self.assertEqual((c["papel"], c["rota"]), ("Gestor", "Goiânia/GO para São Paulo/SP"))
		self.assertEqual(c["empresa"], frappe.db.get_value("Empresa", self.empresa.empresa, "razao_social"))
		self.assertEqual(self.como(self.outro_tac(), localizacao.tela)["consultas"], [])

	def test_quem_nao_compartilha_responde_igual_a_quem_esta_sem_sinal(self):
		v = self.carregar()
		self.como(self.eu, localizacao.escolher, False, "2026-12-25")
		self.assertEqual(self.como(self.empresa, localizacao.ver, v["name"]), {"posicao": None})
		self.assertEqual(self.como(self.eu, localizacao.tela)["consultas"], [])  # nada foi visto
		self.assertNotIn("localiza", frappe.as_json({**self.ver(v["frete"], self.empresa), "paradas": []}).lower())

	def test_depois_do_cheguei_na_ultima_entrega_a_posicao_nao_aparece_mais(self):
		v = self.seguir(self.autorizar(self.carregar()))
		self.mandar(v, self.ponto())
		self.assertIsNotNone(self.posicao(v))
		self.enviar(v, 1, posicao=ENTREGA)
		self.assertIsNone(self.posicao(v))

	def test_pela_api_generica_ninguem_le_os_pontos_nem_as_consultas(self):
		v = self.carregar()
		self.mandar(v, self.ponto())
		self.posicao(v)
		for ator in (self.eu, self.empresa):
			for doctype in ("Ponto do Trajeto", "Consulta de Posicao"):
				with self.assertRaises(frappe.PermissionError):
					self.como(ator, frappe.client.get_list, doctype)


class TestPrevisao(ComTrajeto):
	def test_sem_localizacao_a_previsao_parte_da_saida_com_as_pausas_da_lei(self):
		v = self.carregar()
		saiu = get_datetime(self.entrega_saiu(v))
		localizacao.prever()
		p = self.entrega(v)
		# 780 km a 60 km/h: 13 h de volante. 5h30, pausa, 4h30 e as 3 h que faltam só depois de completar 24 h.
		self.assertEqual((get_datetime(p["previsao"]) - saiu).total_seconds(), 27 * 3600)
		self.assertFalse(p["atrasada"])
		self.assertNotIn("previsao", self.ver(v["frete"])["paradas"][1])  # a tela de quem dirige não muda

	def entrega_saiu(self, v):
		return frappe.db.get_value("Parada da Viagem", {"parent": v["name"], "idx": 1}, "saiu_em")

	def test_com_ponto_a_previsao_parte_dele_e_a_rota_nao_e_pedida_a_cada_consulta(self):
		v = self.carregar()
		localizacao.prever()
		with self.daqui_a(hours=6):
			feito = now_datetime()
			self.mandar(v, self.ponto({**ENTREGA, "latitude": -23.0}))  # 61 km em linha reta: uma hora
			localizacao.prever()
			previsao = get_datetime(self.entrega(v)["previsao"])
			self.assertAlmostEqual((previsao - feito).total_seconds() / 60, 62, delta=1)
			adaptadores.escolher_resposta("rota_de_caminhao", "Servidor de rota fora do ar")
			self.entrega(v)
			self.posicao(v)
			localizacao.prever()  # nada de novo: nem pergunta
			self.assertEqual(get_datetime(self.entrega(v)["previsao"]), previsao)

	def test_com_a_rota_fora_do_ar_fica_a_previsao_anterior_e_a_proxima_vez_conserta(self):
		v = self.carregar()
		adaptadores.escolher_resposta("rota_de_caminhao", "Servidor de rota fora do ar")
		localizacao.prever()
		self.assertIsNone(self.entrega(v)["previsao"])
		adaptadores.escolher_resposta("rota_de_caminhao", "Rota encontrada")
		localizacao.prever()
		self.assertIsNotNone(self.entrega(v)["previsao"])

	def test_com_a_rota_fora_do_ar_o_job_para_de_perguntar_e_ainda_avisa_o_atraso(self):
		self.carregar()
		self.limpar_emails()
		lista = frappe.db.get_values
		muitas = lambda doctype, *a, **k: lista(doctype, *a, **k) * (8 if a and a[0] == {"situacao": ["not in", localizacao.SEM_CONTA]} else 1)  # noqa: E731
		with self.no_dia(4, "09:00:00"), patch.object(frappe.db, "get_values", muitas), patch.object(trajeto.Simulado, "trechos", side_effect=ConnectionError) as pedidos:
			localizacao.prever()
		self.assertEqual(pedidos.call_count, 3)  # cada pergunta pode esperar 23 segundos
		self.assertEqual(len(self.atrasos()), 1)

	def test_o_tempo_do_job_que_acaba_encerra_o_job_e_a_conta_mais_antiga_vem_primeiro(self):
		self.carregar()
		with patch.object(localizacao, "_prever", side_effect=JobTimeoutException), self.assertRaises(JobTimeoutException):
			localizacao.prever()
		for nome, conta in (("zz-antiga", "2026-01-01"), ("zz-nunca", None), ("zz-nova", "2026-01-02")):
			frappe.db.sql("insert into `tabViagem` (name, creation, modified, situacao, previsao_de) values (%s, now(), now(), 'Em viagem', %s)", (nome, conta))
		with patch.object(localizacao, "_prever") as feitas:
			localizacao.prever()
		self.assertEqual([c.args[0] for c in feitas.call_args_list if c.args[0].startswith("zz-")], ["zz-nunca", "zz-antiga", "zz-nova"])

	def test_atraso_avisa_a_empresa_uma_vez_e_de_novo_so_num_atraso_novo(self):
		v = self.carregar()
		self.limpar_emails()
		with self.no_dia(4, "07:30:00"):
			for atras in (30, 15, 0):  # três pontos com a entrega marcada até as 08:00 e uma hora de estrada pela frente
				self.mandar(v, self.ponto({**ENTREGA, "latitude": -23.0}, atras=atras))
				localizacao.prever()
			self.assertTrue(self.entrega(v)["atrasada"])
			(aviso,) = self.atrasos()
			self.assertRegex(aviso.texto, r"Entrega em São Paulo/SP, marcada até \d{2}/\d{2}/\d{4} 08:00: previsão de \d{2}/\d{2}/\d{4} 08:17")
			self.assertNotIn("adiantamento", aviso.texto)
		with self.no_dia(4, "07:50:00"):  # recuperou
			self.mandar(v, self.ponto({**ENTREGA, "latitude": -23.52}))
			localizacao.prever()
			self.assertFalse(self.entrega(v)["atrasada"])
		with self.no_dia(4, "08:14:00"):  # dentro da tolerância
			localizacao.prever()
			self.assertEqual(len(self.atrasos()), 1)
		for hora in ("08:20:00", "09:00:00", "12:00:00"):  # parou de vez, sem mandar mais nada
			with self.no_dia(4, hora):
				localizacao.prever()
		self.assertEqual(len(self.atrasos()), 2)
		self.assertIn("ainda sem a chegada", self.atrasos()[1].texto)
		with self.no_dia(4, "13:00:00"):
			self.enviar(self.seguir(self.autorizar(v)), 1, posicao=ENTREGA)
			self.assertTrue(self.entrega(v)["atrasada"])  # chegou depois da hora
			localizacao.prever()
		self.assertEqual(len(self.atrasos()), 2)

	def test_quem_nao_chegou_a_coleta_tambem_atrasa_e_a_viagem_encerrada_nao(self):
		v = self.iniciar()
		self.limpar_emails()
		with self.no_dia(2, "08:16:00"):
			localizacao.prever()
			self.assertIn("Coleta em Goiânia/GO", self.atrasos()[0].texto)
			frappe.db.set_value("Viagem", v["name"], "situacao", "Cancelada")
			self.assertFalse(self.ver(v["frete"], self.empresa)["paradas"][0]["atrasada"])
		with self.no_dia(5, "08:00:00"):
			localizacao.prever()
		self.assertEqual(len(self.atrasos()), 1)


class TestComRecebedor(ComRecebedor, ComTrajeto):
	def test_quem_recebe_nao_ve_a_posicao_nem_a_previsao(self):
		v = self.carregar()
		self.mandar_nfe(v)
		v = self.seguir(self.autorizar(v))
		self.mandar(v, self.ponto())
		localizacao.prever()
		self.assertIsNotNone(self.entrega(v)["previsao"])
		ator = self.recebe(v)
		visto = self.como(ator, recebedor.minhas)
		self.assertEqual(visto["entregas"][0]["situacao"], "A caminho")
		self.assertNotRegex(frappe.as_json(visto).lower(), "previs|atras|latitude|longitude|posic")
		for funcao, *args in ((localizacao.ver, v["name"]), (localizacao.tela,), (viagem.abrir, v["frete"])):
			with self.assertRaises(frappe.PermissionError):
				self.como(ator, funcao, *args)
			frappe.db.rollback()

	def test_parada_terminada_com_ressalva_nao_tem_previsao_nem_aviso_de_atraso(self):
		v = self.pronta()
		self.confirmar(self.recebe(v), ressalva="Uma saca rasgada")
		self.enviar(v, 1, "Saída", posicao=ENTREGA)
		self.limpar_emails()
		with self.no_dia(5, "08:00:00"):
			localizacao.prever()
			p = self.entrega(v)
		self.assertEqual((p["situacao"], p["previsao"], p["atrasada"]), ("Concluída com ressalva", None, False))
		self.assertEqual(self.atrasos(), [])


class TestPrazos(ComTrajeto):
	def test_os_pontos_saem_30_dias_depois_da_entrega_e_o_cheguei_e_o_liberado_ficam(self):
		v = self.carregar()
		self.mandar(v, self.ponto(COLETA))
		self.autorizar(v)
		with self.daqui_a(days=40):
			localizacao.apagar()
			self.assertEqual(len(self.pontos(v)), 1)  # a Viagem ainda não terminou
			v = self.seguir(v)
			self.enviar(self.canhoto(self.enviar(v, 1, posicao=ENTREGA)), 1, "Saída", posicao=ENTREGA)
		with self.daqui_a(days=69):
			localizacao.apagar()
			self.assertEqual(len(self.pontos(v)), 1)
		with self.daqui_a(days=71):
			frappe.db.set_value("Viagem", v["name"], "guardar_pontos", 1)  # Ocorrência ou processo
			localizacao.apagar()
			self.assertEqual(len(self.pontos(v)), 1)
			frappe.db.set_value("Viagem", v["name"], "guardar_pontos", 0)
			localizacao.apagar()
			self.assertEqual(self.pontos(v), [])
		self.assertEqual([bool(r.latitude) for r in self.registros(v)], [True] * 5)  # com o canhoto

	def test_o_prazo_muda_no_desk_e_vale_tambem_para_a_viagem_cancelada(self):
		self.addCleanup(frappe.clear_document_cache, "Parametros do Frete", "Parametros do Frete")
		self.addCleanup(frappe.db.delete, "Singles", {"doctype": "Parametros do Frete"})
		v = self.carregar()
		self.mandar(v, self.ponto())
		frappe.db.set_value("Viagem", v["name"], "situacao", "Cancelada")
		frappe.get_doc("Parametros do Frete").update({"dias_dos_pontos": 10}).save()
		self.assertEqual(self.como(self.eu, localizacao.tela)["dias"], 10)
		with self.daqui_a(days=9):
			localizacao.apagar()
			self.assertEqual(len(self.pontos(v)), 1)
		with self.daqui_a(days=11):
			localizacao.apagar()
			self.assertEqual(self.pontos(v), [])
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("Parametros do Frete").update({"dias_dos_pontos": 365}).save()

	def test_quem_consultou_sai_em_6_meses(self):
		v = self.carregar()
		self.mandar(v, self.ponto())
		self.posicao(v)
		for dias, sobram in ((170, 1), (190, 0)):
			with self.daqui_a(days=dias):
				localizacao.apagar()
				self.assertEqual(len(self.como(self.eu, localizacao.tela)["consultas"]), sobram)
