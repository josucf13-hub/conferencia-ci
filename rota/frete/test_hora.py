"""A hora de um registro feito sem sinal (#100), sem banco: o que o aparelho mandou e o que o servidor conclui.

Nos exemplos o registro foi feito às 10:00 e chegou ao servidor às 13:00. `relogio` é a hora do aparelho, que a pessoa
pode mudar; `corrido` só anda para a frente, mas para quando o celular dorme e recomeça quando o app reabre.
"""

from datetime import datetime, timedelta
from unittest import TestCase

from rota.frete import hora

RECEBIDO = datetime(2027, 1, 5, 13, 0)
MANHA = datetime(2027, 1, 5, 6, 0)  # o último fato que o servidor já conhecia
MINUTO = 60_000


def marca(hhmm, corrido, execucao="a", adiantado=0):
	"""O aparelho às `hhmm` de verdade; `corrido` em minutos desde que o app abriu; `adiantado`: quanto o relógio mente."""
	quando = datetime.strptime(f"2027-01-05 {hhmm}", "%Y-%m-%d %H:%M") + timedelta(minutes=adiantado)
	return {"relogio": quando.timestamp() * 1000, "corrido": corrido * MINUTO, "execucao": execucao}


class TestHora(TestCase):
	def conferir(self, registro, envio, ancora=None, minimo=MANHA):
		ancora = ancora and {**ancora[1], "servidor": f"2027-01-05 {ancora[0]}:00"}
		r = hora.reconstruir(RECEBIDO, minimo, {"registro": registro, "envio": envio, "ancora": ancora})
		return f"{r.hora:%H:%M}", r.offline, r.alterado

	def test_com_sinal_vale_a_hora_do_servidor(self):
		self.assertEqual(self.conferir(marca("12:59", 59), marca("13:00", 60)), ("13:00", False, False))
		# O relógio do aparelho errado não muda nada.
		self.assertEqual(self.conferir(marca("12:59", 59, adiantado=-500), marca("13:00", 60, adiantado=-500)), ("13:00", False, False))

	def test_sem_sinal_desconta_o_tempo_que_correu_no_aparelho(self):
		self.assertEqual(self.conferir(marca("10:00", 0), marca("13:00", 180)), ("10:00", True, False))
		self.assertEqual(self.conferir(marca("10:00", 0, adiantado=300), marca("13:00", 180, adiantado=300)), ("10:00", True, False))

	def test_relogio_do_aparelho_mudado_antes_de_enviar_nao_aumenta_a_espera(self):
		# Correram 30 minutos; adiantando o relógio, o aparelho diria 5 horas.
		mudado = marca("13:00", 30), marca("13:00", 30, adiantado=270)
		ancora = "12:00", marca("12:00", -30)
		self.assertEqual(self.conferir(marca("12:30", 0), mudado[0], ancora), ("12:30", True, False))
		self.assertEqual(self.conferir(marca("12:30", 0), mudado[1], ancora), ("12:30", True, True))
		self.assertEqual(self.conferir(marca("12:30", 0), mudado[1]), ("12:30", True, True))  # e sem contato antes, igual

	def test_celular_que_dormiu_ou_app_reaberto_usa_o_relogio_conferido_com_o_do_servidor(self):
		ancora = "09:30", marca("09:30", -30, adiantado=7)  # sete minutos adiantado, e sempre os mesmos sete
		dormiu = marca("13:00", 5, adiantado=7)
		reabriu = marca("13:00", 1, execucao="b", adiantado=7)
		self.assertEqual(self.conferir(marca("10:00", 0, adiantado=7), dormiu, ancora), ("10:00", True, False))
		self.assertEqual(self.conferir(marca("10:00", 0, adiantado=7), reabriu, ancora), ("10:00", True, False))

	def test_sem_como_conferir_o_relogio_a_hora_sai_dele_com_a_marca(self):
		self.assertEqual(self.conferir(marca("10:00", 0), marca("13:00", 1, execucao="b")), ("10:00", True, True))

	def test_a_hora_nunca_passa_do_que_o_servidor_ja_sabia(self):
		reabriu = marca("13:00", 1, execucao="b")
		self.assertEqual(self.conferir(marca("02:00", 0), reabriu)[0], "06:00")  # antes da saída para a coleta não dá
		# Relógio atrasado só para registrar e certo no envio: já tinham corrido 60 minutos desde o contato das 10:00.
		self.assertEqual(self.conferir(marca("11:00", 60, adiantado=-240), marca("13:00", 90), ("10:00", marca("10:00", 0)))[0], "11:00")
		# Relógio adiantado no registro: diria que ainda vai acontecer.
		self.assertEqual(self.conferir(marca("12:00", 0, adiantado=600), reabriu)[0], "13:00")

	def test_marcas_que_nao_sao_numeros_sao_recusadas(self):
		for ruim in ({"registro": {}}, {}, None, {"registro": marca("10:00", 0), "envio": {**marca("13:00", 0), "relogio": "x"}},
				{"registro": marca("10:00", 0), "envio": {**marca("13:00", 0), "relogio": float("nan")}}):  # fmt: skip
			with self.subTest(ruim), self.assertRaises(ValueError):
				hora.reconstruir(RECEBIDO, MANHA, ruim)
