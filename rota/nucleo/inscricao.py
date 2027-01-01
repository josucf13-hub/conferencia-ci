"""Dígito verificador da inscrição estadual, pelo roteiro de cada estado no SINTEGRA (sintegra.gov.br, Cad_Estados, lidos em
31/12/2026). Serve para avisar, não para barrar: há inscrição antiga com regra que o roteiro não conta. O do DF está vazio e o
do RJ não traz os pesos: nesses dois o app não opina."""

import re

SEM_ROTEIRO = ("DF", "RJ")
TAMANHOS = {
	"AC": (13,), "BA": (8, 9), "MG": (13,), "MT": (11,), "PE": (9, 14), "PR": (10,), "RN": (9, 10), "RO": (9, 14), "RS": (10,), "TO": (11,),
}  # fmt: skip


def _resto(numero, pesos, modulo=11):
	return sum(int(d) * p for d, p in zip(numero, pesos, strict=True)) % modulo


def _pesos(quantos, maior=9):
	"""Da direita para a esquerda, de 2 a `maior`, e recomeça."""
	return [2 + i % (maior - 1) for i in range(quantos)][::-1]


def _dv(numero, maior=9, modulo=11):
	falta = modulo - _resto(numero, _pesos(len(numero), maior), modulo)
	return str(0 if falta >= 10 else falta)


def _dois(numero, maior, segundo=None):
	primeiro = _dv(numero, maior)
	return primeiro + _dv(numero + primeiro, segundo or maior)


def _menos_dez(numero, pesos):
	"""RO e a inscrição antiga de PE: 10 e 11 perdem 10, em vez de virar zero."""
	falta = 11 - _resto(numero, pesos)
	return str(falta - 10 if falta > 9 else falta)


def _ap(numero):
	n = int(numero)
	p, d = (5, 0) if 3000001 <= n <= 3017000 else (9, 1) if 3017001 <= n <= 3019022 else (0, 0)
	falta = 11 - (p + _resto(numero, _pesos(8))) % 11
	return str({10: 0, 11: d}.get(falta, falta))


def _ba(numero):
	base = numero[:-2]
	modulo = 11 if base[len(base) - 6] in "679" else 10
	segundo = _dv(base, 9, modulo)
	return _dv(base + segundo, 9, modulo) + segundo


def _mg(base):
	produtos = "".join(str(int(d) * p) for d, p in zip(base[:3] + "0" + base[3:], [1, 2] * 6, strict=True))
	primeiro = str(-sum(int(d) for d in produtos) % 10)
	return primeiro + _dv(base + primeiro, 11)


def _sp(ie):
	if ie.startswith("P"):  # produtor rural: os 3 últimos não entram na conta
		return ie[9] == str(_resto(ie[1:9], (1, 3, 4, 5, 6, 7, 8, 10)))[-1]
	return (ie[8], ie[11]) == (
		str(_resto(ie[:8], (1, 3, 4, 5, 6, 7, 8, 10)))[-1], str(_resto(ie[:11], (3, 2, 10, 9, 8, 7, 6, 5, 4, 3, 2)))[-1],
	)  # fmt: skip


def confere(uf, ie):
	"""True se a inscrição fecha com o roteiro do estado, False se não fecha, None se não há como saber."""
	uf, ie = (uf or "").strip().upper(), re.sub(r"[^0-9A-Z]", "", (ie or "").upper())
	if len(uf) != 2 or uf in ("EX", *SEM_ROTEIRO) or not ie or ie == "ISENTO" or (uf == "TO" and len(ie) == 9):  # TO: o roteiro é de 11
		return None
	if uf == "SP":
		return bool(re.fullmatch(r"\d{12}|P\d{12}", ie)) and _sp(ie)
	if uf == "MT":
		ie = ie.zfill(11)
	if not ie.isdigit() or len(ie) not in TAMANHOS.get(uf, (9,)):
		return False
	base = ie[:-1]
	match uf:
		case "AC":
			return ie[11:] == _dois(ie[:11], 9)
		case "AP":
			return ie[8] == _ap(base)
		case "BA":
			return ie[-2:] == _ba(ie)
		case "MG":
			return ie[11:] == _mg(ie[:11])
		case "PE" if len(ie) == 9:
			return ie[7:] == _dois(ie[:7], 9)
		case "PE":
			return ie[13] == _menos_dez(base, (5, 4, 3, 2, 1, 9, 8, 7, 6, 5, 4, 3, 2))
		case "PR":
			return ie[8:] == _dois(ie[:8], 7)
		case "RN":
			return ie[-1] == _dv(base, 10)
		case "RO":
			base = base[3:] if len(ie) == 9 else base  # antes de agosto de 2000, os 3 primeiros eram o município
			return ie[-1] == _menos_dez(base, _pesos(len(base)))
		case "RR":
			return ie[8] == str(_resto(base, range(1, 9), 9))
		case "TO":
			return ie[10] == _dv(ie[:2] + ie[4:10])
	return ie[-1] == _dv(base)
