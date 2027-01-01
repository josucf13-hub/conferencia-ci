"""A hora de um registro feito sem sinal (#100): o servidor refaz a conta a partir dos relógios que o aparelho mandou.

Lógica pura, sem banco nem relógio do sistema. Cada marca do aparelho traz três coisas: `relogio`, a hora dele em ms, que a
pessoa pode mudar; `corrido`, ms desde que o app abriu, que só anda para a frente; e `execucao`, para saber se o app foi
fechado no meio (o `corrido` recomeça). São três marcas: a do registro, a do envio e a da última resposta do servidor
(`ancora`, com a hora dele).

O `corrido` é o tempo que passou com certeza, mas para enquanto o celular dorme. Quando o relógio diz que passou mais, ele
só vale se estiver andando junto com o do servidor desde a âncora; senão, foi mudado, e fica o `corrido`.
"""

from collections import namedtuple
from datetime import datetime, timedelta
from math import isfinite

FOLGA = 120  # segundos: até aqui os relógios concordam, e o registro que chega nesse tempo foi feito com sinal

Hora = namedtuple("Hora", "hora offline alterado")


def reconstruir(recebido, minimo, marcas):
	"""A Hora do registro. `minimo`: o último fato da Viagem que o servidor já conhecia. ValueError se faltar marca."""
	try:
		registro, envio = (_marca(marcas[k]) for k in ("registro", "envio"))
		ancora = _marca(marcas["ancora"]) if marcas.get("ancora") else None
		servidor = datetime.fromisoformat(marcas["ancora"]["servidor"]) if ancora else None
		return _reconstruir(recebido, minimo, registro, envio, ancora, servidor)
	except (KeyError, TypeError, AttributeError, OverflowError) as e:
		raise ValueError("marcas") from e


def _reconstruir(recebido, minimo, registro, envio, ancora, servidor):
	corrido, pelo_relogio = _corrido(registro, envio), envio.relogio - registro.relogio
	certo = corrido is not None and abs(pelo_relogio - corrido) <= FOLGA
	if not certo:  # o celular dormiu, o app reabriu ou o relógio mudou
		certo = bool(ancora) and abs((envio.relogio - ancora.relogio) - (recebido - servidor).total_seconds()) <= FOLGA
		if certo or corrido is None:
			corrido = max(pelo_relogio, corrido or 0)
	if ancora and (desde := _corrido(ancora, registro)) is not None:
		minimo = max(minimo, servidor + timedelta(seconds=desde))
	hora = min(max(recebido - timedelta(seconds=max(corrido, 0)), minimo), recebido)
	if (recebido - hora).total_seconds() <= FOLGA:
		return Hora(recebido, False, False)
	return Hora(hora, True, not certo)


_Marca = namedtuple("_Marca", "relogio corrido execucao")


def _marca(m):
	numeros = float(m["relogio"]) / 1000, float(m["corrido"]) / 1000
	if not all(isfinite(n) for n in numeros):  # o JSON do Python aceita NaN
		raise ValueError("marcas")
	return _Marca(*numeros, str(m["execucao"]))


def _corrido(de, ate):
	"""Os segundos entre duas marcas do mesmo uso do app; None se ele fechou no meio."""
	return ate.corrido - de.corrido if de.execucao == ate.execucao else None
