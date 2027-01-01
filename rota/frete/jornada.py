"""A conta de horas da agenda (#96): quando a pessoa chega à próxima coleta, com as pausas e o descanso da lei.

Lógica pura, sem banco nem relógio do sistema: quem chama passa os horários e o `agora`. Tudo em minutos.

O pior caso (#14): sem registro, a pessoa sai no fim da janela da coleta e termina no fim da janela da entrega; dentro
da Viagem nada conta como descanso feito; e só depois de 11 h seguidas sem Viagem ela parte de novo, também vazia.
CTB, art. 67-C: 5h30 seguidas ao volante (caput), 30 min a cada 6 h (§ 1º), 11 h de descanso em 24 h (§ 3º, sem
fracionar desde a ADI 5.322) e descanso cumprido antes de partir (§ 6º), com ou sem carga (§ 5º).
"""

from collections import deque, namedtuple
from datetime import timedelta

DIA = 24 * 60

# `diaria`: direção em 24 h ou, com `espera_conta` (empregado), direção mais espera na coleta e na entrega.
# `refeicao` (empregado): 1 h, que pode coincidir com a parada obrigatória (CLT, art. 235-C, § 2º). A lei não diz a hora
# dela; aqui é a primeira pausa depois de cada descanso, o que nunca encurta a conta.
Regras = namedtuple("Regras", "diaria continua pausa ciclo descanso espera_conta refeicao", defaults=(0,))
# `saiu` (check-out da última coleta) e `entregou` (check-out da última entrega) são os horários registrados.
Viagem = namedtuple(
	"Viagem", "nome coleta_inicio coleta_fim entrega_inicio entrega_fim direcao saiu entregou", defaults=(None, None)
)
# Entre `anterior` e `seguinte` não dá; sem `anterior`, é a própria Carga que não cabe no prazo dela.
Bloqueio = namedtuple("Bloqueio", "anterior seguinte termina chega limite")


class _Relogio:
	"""Quem dirige, minuto a minuto, desde uma partida com o descanso cumprido."""

	def __init__(self, regras, partida):
		self.r = regras
		self._descansado(partida)

	def _descansado(self, quando):
		self.agora = quando
		self.ultimas_24h = deque([0] * DIA, maxlen=DIA)
		self.soma = self.seguidos = self.parado = self.desde_o_descanso = 0
		self.comeu = False

	def _minuto(self, conta, parado):
		self.soma += conta - self.ultimas_24h[0]
		self.ultimas_24h.append(conta)
		self.agora += timedelta(minutes=1)
		self.parado = self.parado + 1 if parado else 0
		if self.parado >= (self.r.pausa if self.comeu else max(self.r.pausa, self.r.refeicao)):
			self.seguidos = 0
			self.comeu = True
		if self.parado >= self.r.descanso:
			self.comeu = False
		self.desde_o_descanso = 0 if self.parado >= self.r.descanso else self.desde_o_descanso + 1

	def _pode_dirigir(self):
		return (
			self.seguidos < min(self.r.continua, self.r.ciclo - self.r.pausa)
			and self.desde_o_descanso < DIA - self.r.descanso
			and self.soma - self.ultimas_24h[0] < self.r.diaria
		)

	def dirigir(self, minutos):
		while minutos > 0:
			if self._pode_dirigir():
				self._minuto(1, parado=False)
				self.seguidos += 1
				minutos -= 1
			else:
				self._minuto(0, parado=True)

	def descansar(self, minutos):
		if minutos >= DIA:
			return self._descansado(self.agora + timedelta(minutes=minutos))
		for _ in range(minutos):
			self._minuto(0, parado=True)

	def esperar(self, ate):
		"""Parado, mas com a Viagem ativa: não é descanso."""
		minutos = _minutos(ate - self.agora)
		for _ in range(min(minutos, DIA)):
			self._minuto(int(self.r.espera_conta), parado=False)
		if (resto := minutos - DIA) > 0:  # depois de 24 h iguais, cada minuto só soma: a janela longa não prende o servidor
			self.agora += timedelta(minutes=resto)
			self.desde_o_descanso += resto


def _minutos(intervalo):
	return max(int(intervalo.total_seconds() // 60), 0)


def dirigir(regras, partida, minutos):
	"""A chegada de quem parte descansado e roda `minutos` ao volante."""
	relogio = _Relogio(regras, partida)
	relogio.dirigir(minutos)
	return relogio.agora


def ordem(viagens):
	"""A que já saiu da coleta vem antes; as outras, pelo fim da janela da coleta."""
	return sorted(viagens, key=lambda v: (v.saiu is None, v.saiu or v.coleta_fim))


def perde(regras, agora, janelas, pernas):
	"""(índice, chegada) da primeira Parada em que quem parte na primeira hora chega depois do fim da janela, ou None. `janelas`:
	(início, fim) na ordem do caminho; `pernas`: os minutos de uma à outra. É o melhor caso, com a espera em cada Parada."""
	relogio = _Relogio(regras, max(agora, janelas[0][0]))
	for i, (inicio, fim) in enumerate(janelas):
		if i:
			relogio.dirigir(pernas[i - 1])
		if relogio.agora > fim:
			return i, relogio.agora
		folga = _minutos(inicio - relogio.agora)
		relogio.descansar(folga) if folga >= regras.descanso else relogio.esperar(inicio)
	return None


def conferir(outras, nova, vazio, regras, agora):
	"""O primeiro Bloqueio que a `nova` causa entre as `outras`, ou None. `vazio(a, b)`: minutos da entrega de a à coleta de b."""
	chega = dirigir(regras, max(agora, nova.coleta_inicio), nova.direcao)
	if chega > nova.entrega_fim:  # nem saindo na primeira hora
		return Bloqueio(None, nova.nome, None, chega, nova.entrega_fim)
	relogio = anterior = None
	com_a_nova = False
	for v in ordem([*outras, nova]):
		com_a_nova = com_a_nova or v is nova
		saida = v.saiu or max(v.coleta_fim, agora)
		if relogio:
			termina = relogio.agora
			relogio.descansar(max(regras.descanso, _minutos(agora - termina)))  # quem já entregou não parte antes de agora
			relogio.dirigir(vazio(anterior, v))
			if com_a_nova and relogio.agora > v.coleta_fim:
				return Bloqueio(anterior.nome, v.nome, termina, relogio.agora, v.coleta_fim)
			folga = _minutos(saida - relogio.agora)
			relogio.descansar(folga) if folga >= regras.descanso else relogio.esperar(saida)
		else:
			relogio = _Relogio(regras, saida)
		relogio.dirigir(v.direcao)
		if v.entregou:
			relogio.agora = v.entregou  # a direção feita segue na conta das 24 h
		else:
			relogio.esperar(max(v.entrega_fim, agora))
		anterior = v
	return None
