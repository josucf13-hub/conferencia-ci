"""A conta de horas da agenda (#96): lógica pura, com o relógio na mão e sem banco.

Os limites são os da lei (CTB, art. 67-C, depois da ADI 5.322; CLT, art. 235-C). Cada hora esperada foi feita à mão, no
comentário ao lado, e não pela conta do código.
"""

from datetime import datetime, timedelta
from unittest import TestCase

from rota.frete import jornada
from rota.frete.jornada import Regras, Viagem, conferir, dirigir, perde

H = 60
TAC = Regras(diaria=10 * H, continua=int(5.5 * H), pausa=30, ciclo=6 * H, descanso=11 * H, espera_conta=False)
EMPREGADO = TAC._replace(espera_conta=True)
AGORA = datetime(2027, 3, 1, 6)


def em(dia, hora=0, minuto=0):
	"""Dia de março de 2027."""
	return datetime(2027, 3, dia, hora, minuto)


def viagem(nome, coleta, entrega, horas=2.0, **registrado):
	return Viagem(nome, *coleta, *entrega, int(horas * H), **registrado)


class TestDirigir(TestCase):
	def test_ate_5h30_sem_parar_nao_pede_pausa(self):
		self.assertEqual(dirigir(TAC, em(1, 8), 330), em(1, 13, 30))

	def test_um_minuto_a_mais_pede_30_minutos_de_pausa(self):
		self.assertEqual(dirigir(TAC, em(1, 8), 331), em(1, 14, 1))

	def test_10_horas_cabem_no_dia_com_uma_pausa(self):
		self.assertEqual(dirigir(TAC, em(1, 8), 10 * H), em(1, 18, 30))

	def test_depois_do_teto_so_volta_24_horas_depois_da_partida_e_a_viagem_vira_o_dia(self):
		# 10 h até 18:30; descanso de 11 h até 05:30, mas às 05:30 as últimas 24 h ainda têm 10 h; volta às 08:00.
		self.assertEqual(dirigir(TAC, em(1, 8), 12 * H), em(2, 10))

	def test_com_12_horas_de_teto_o_dia_fecha_com_duas_pausas_e_11_horas_de_descanso(self):
		no_teto = TAC._replace(diaria=12 * H)
		self.assertEqual(dirigir(no_teto, em(1, 8), 12 * H), em(1, 21))  # 5h30, pausa, 5h30, pausa, 1h
		self.assertEqual(dirigir(no_teto, em(1, 8), 13 * H), em(2, 9))  # 21:00 mais 11 h: 08:00

	def test_o_empregado_para_uma_hora_para_a_refeicao_em_cada_jornada(self):
		com_refeicao = EMPREGADO._replace(refeicao=H)
		self.assertEqual(dirigir(com_refeicao, em(1, 8), 331), em(1, 14, 31))  # 13:30 mais 1 h, mais 1 min
		self.assertEqual(dirigir(com_refeicao, em(1, 8), 10 * H), em(1, 19))  # 5h30, 1 h, 4h30
		# Com 12 h de teto, a segunda parada volta a ser de 30 min: 20:00, 20:30 e mais 30 min, as 13 h acordado.
		self.assertEqual(dirigir(com_refeicao._replace(diaria=12 * H), em(1, 8), 11 * H + 30), em(1, 21))
		self.assertEqual(dirigir(com_refeicao, em(1, 8), 10 * H + 331), em(2, 14, 31))  # no outro dia, outra refeição


class TestAgenda(TestCase):
	def conferir(self, nova, *outras, vazio=0.0, regras=TAC, agora=AGORA):
		return conferir(list(outras), nova, lambda a, b: int(vazio * H), regras, agora)

	def test_agenda_vazia_passa(self):
		self.assertIsNone(self.conferir(viagem("B", (em(2, 8), em(2, 18)), (em(3, 8), em(3, 18)))))

	def test_com_8_horas_de_folga_entre_duas_viagens_bloqueia_e_com_11_passa(self):
		atual = viagem("A", (em(2, 6), em(2, 8)), (em(2, 10), em(2, 12)))
		oito = self.conferir(viagem("B", (em(2, 14), em(2, 20)), (em(4, 8), em(4, 18))), atual)
		self.assertEqual((oito.anterior, oito.seguinte), ("A", "B"))
		self.assertEqual((oito.termina, oito.chega, oito.limite), (em(2, 12), em(2, 23), em(2, 20)))
		# As janelas que se encostam no minuto: 12:00 mais 11 h é 23:00.
		self.assertIsNone(self.conferir(viagem("B", (em(2, 14), em(2, 23)), (em(4, 8), em(4, 18))), atual))
		self.assertIsNotNone(self.conferir(viagem("B", (em(2, 14), em(2, 22, 59)), (em(4, 8), em(4, 18))), atual))

	def test_a_estrada_vazia_ate_a_proxima_coleta_vem_depois_do_descanso(self):
		atual = viagem("A", (em(2, 6), em(2, 8)), (em(2, 10), em(2, 12)))
		nova = viagem("B", (em(3, 0), em(3, 2)), (em(4, 8), em(4, 18)))
		self.assertIsNone(self.conferir(nova, atual, vazio=3))  # 23:00 mais 3 h: 02:00
		self.assertEqual(self.conferir(nova, atual, vazio=3.5).chega, em(3, 2, 30))

	def test_a_direcao_da_viagem_anterior_conta_nas_24_horas(self):
		# A: sai 08:00, roda 10 h e chega 18:30. Descanso até 05:30 do dia 3, mas só há direção livre às 08:00.
		atual = viagem("A", (em(2, 6), em(2, 8)), (em(2, 10), em(2, 18, 30)), horas=10)
		nova = viagem("B", (em(3, 6), em(3, 7)), (em(4, 8), em(4, 18)))
		self.assertEqual(self.conferir(nova, atual, vazio=1).chega, em(3, 9))

	def test_duas_cargas_no_mesmo_horario_bloqueiam(self):
		a = viagem("A", (em(2, 8), em(2, 18)), (em(3, 8), em(3, 18)))
		self.assertIsNotNone(self.conferir(a._replace(nome="B"), a))

	def test_a_carga_nova_nao_pode_atropelar_a_que_ja_esta_fechada_depois(self):
		depois = viagem("C", (em(4, 6), em(4, 8)), (em(5, 8), em(5, 18)))
		aperta = self.conferir(viagem("B", (em(2, 8), em(2, 18)), (em(3, 8), em(3, 23))), depois)
		self.assertEqual((aperta.anterior, aperta.seguinte, aperta.chega), ("B", "C", em(4, 10)))
		self.assertIsNone(self.conferir(viagem("B", (em(2, 8), em(2, 18)), (em(3, 8), em(3, 21))), depois))

	def test_atraso_que_ja_existia_entre_outras_viagens_nao_culpa_a_nova(self):
		a = viagem("A", (em(2, 6), em(2, 8)), (em(2, 10), em(2, 12)))
		b = viagem("B", (em(2, 14), em(2, 20)), (em(3, 8), em(3, 12)))
		self.assertIsNone(self.conferir(viagem("C", (em(9, 8), em(9, 18)), (em(10, 8), em(10, 18))), a, b))

	def test_a_saida_registrada_da_coleta_vale_no_lugar_do_fim_da_janela(self):
		# Janela da coleta até 18:00 do dia 2; a pessoa saiu às 09:00 e roda 9 h, com pausa: 18:30, e não 03:30.
		atual = viagem("A", (em(2, 8), em(2, 18)), (em(2, 8), em(2, 18)), horas=9)
		nova = viagem("B", (em(3, 5), em(3, 6)), (em(4, 8), em(4, 18)))
		self.assertEqual(self.conferir(nova, atual).termina, em(3, 3, 30))
		self.assertIsNone(self.conferir(nova, atual._replace(saiu=em(2, 9)), agora=em(2, 10)))

	def test_a_entrega_registrada_antes_do_previsto_adianta_o_descanso(self):
		atual = viagem("A", (em(2, 6), em(2, 8)), (em(2, 10), em(2, 18)), saiu=em(2, 8))
		nova = viagem("B", (em(2, 20), em(2, 23)), (em(4, 8), em(4, 18)))
		self.assertEqual(self.conferir(nova, atual, agora=em(2, 9)).chega, em(3, 5))
		self.assertIsNone(self.conferir(nova, atual._replace(entregou=em(2, 11)), agora=em(2, 12)))

	def test_quem_entregou_ha_tempo_parte_para_a_coleta_a_partir_de_agora(self):
		atual = viagem("A", (em(2, 6), em(2, 8)), (em(2, 10), em(2, 18)), saiu=em(2, 8), entregou=em(2, 11))
		nova = viagem("B", (em(3, 0), em(3, 9)), (em(4, 8), em(4, 18)))
		self.assertEqual(self.conferir(nova, atual, vazio=3, agora=em(3, 8)).chega, em(3, 11))  # e não 01:00

	def test_viagem_sem_entrega_registrada_e_com_o_prazo_vencido_ainda_nao_terminou(self):
		atual = viagem("A", (em(2, 6), em(2, 8)), (em(2, 10), em(2, 12)))
		nova = viagem("B", (em(6, 8), em(6, 18)), (em(7, 8), em(7, 18)))
		self.assertEqual(self.conferir(nova, atual, agora=em(6, 9)).termina, em(6, 11))  # sai agora e roda as 2 h

	def test_prazo_da_entrega_que_nao_comporta_as_pausas_e_o_descanso_bloqueia_a_carga_sozinha(self):
		# 24 h de direção saindo 08:00 do dia 2: 10 h por dia, chega 12:00 do dia 4.
		nova = viagem("B", (em(2, 8), em(2, 18)), (em(3, 8), em(4, 11, 59)), horas=24)
		so = self.conferir(nova)
		self.assertEqual((so.anterior, so.seguinte, so.chega, so.limite), (None, "B", em(4, 12), em(4, 11, 59)))
		self.assertIsNone(self.conferir(nova._replace(entrega_fim=em(4, 12))))
		# A janela já abriu: conta de agora, e não do começo dela.
		self.assertIsNotNone(self.conferir(nova._replace(entrega_fim=em(4, 12)), agora=em(2, 8, 1)))

	def test_para_o_empregado_a_espera_na_entrega_conta_como_trabalho(self):
		# Sai 08:00, roda 2 h, espera das 10:00 às 18:00: são 10 h de trabalho. Descansa até 05:00; ainda há 10 h nas
		# últimas 24 h, então só dirige de novo às 08:00. Para o TAC só contam as 2 h de direção.
		atual = viagem("A", (em(2, 6), em(2, 8)), (em(2, 10), em(2, 18)))
		nova = viagem("B", (em(3, 5), em(3, 7)), (em(4, 8), em(4, 18)))
		self.assertIsNone(self.conferir(nova, atual, vazio=1))
		self.assertEqual(self.conferir(nova, atual, vazio=1, regras=EMPREGADO).chega, em(3, 9))

	def test_a_empresa_que_baixa_o_teto_aperta_a_conta(self):
		nova = viagem("B", (em(2, 8), em(2, 18)), (em(2, 8), em(2, 18)), horas=9)
		self.assertIsNone(self.conferir(nova, regras=EMPREGADO))
		self.assertEqual(self.conferir(nova, regras=EMPREGADO._replace(diaria=8 * H)).chega, em(3, 9))


class TestEspera(TestCase):
	def test_a_espera_longa_da_o_mesmo_que_contar_minuto_a_minuto(self):
		for regras in (TAC, EMPREGADO):
			for minutos in (60, 24 * 60, 24 * 60 + 1, 3 * 24 * 60 + 17):
				um, outro = jornada._Relogio(regras, em(1)), jornada._Relogio(regras, em(1))
				um.dirigir(200)
				outro.dirigir(200)
				um.esperar(um.agora + timedelta(minutes=minutos))
				for _ in range(minutos):
					outro._minuto(int(regras.espera_conta), parado=False)
				self.assertEqual(vars(um), vars(outro), (regras, minutos))

	def test_a_janela_de_mil_anos_nao_prende_o_servidor(self):
		relogio, conta = jornada._Relogio(TAC, em(1)), 0
		minuto = relogio._minuto

		def contado(*args, **dados):
			nonlocal conta
			conta += 1
			self.assertLessEqual(conta, 24 * 60)
			minuto(*args, **dados)

		relogio._minuto = contado
		relogio.esperar(em(1) + timedelta(days=365_000))
		self.assertEqual(relogio.agora, em(1) + timedelta(days=365_000))


class TestCaminhoComVariasJanelas(TestCase):
	"""A Carga dividida (#117): o caminhão passa pelas Paradas de duas Empresas, cada uma com a janela dela."""

	def test_diz_a_primeira_janela_que_se_perde_saindo_na_primeira_hora(self):
		janelas = [(em(1, 8), em(1, 10)), (em(1, 8), em(1, 9)), (em(2, 8), em(2, 18))]
		self.assertEqual(perde(TAC, em(1, 6), janelas, [2 * H, 5 * H]), (1, em(1, 10)))
		janelas[1] = (em(1, 8), em(1, 10))
		self.assertIsNone(perde(TAC, em(1, 6), janelas, [2 * H, 5 * H]))

	def test_a_espera_longa_vale_de_descanso(self):
		janelas = [(em(1, 8), em(1, 9)), (em(2, 8), em(2, 9)), (em(2, 18), em(2, 19))]
		self.assertIsNone(perde(TAC, em(1, 6), janelas, [5 * H, 10 * H - 30]))  # chega às 13:00 e espera 19 horas; roda 9h30 com uma pausa
