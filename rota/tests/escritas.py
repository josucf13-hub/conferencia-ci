"""Como um dado pessoal pode aparecer para quem lê: cru ou no formato do Brasil. Quem procura só o cru não enxerga
o CPF com pontos."""

from rota.nucleo import formatos

FORMATOS = (formatos.documento, formatos.telefone, formatos.cep, formatos.placa, formatos.chave, formatos.pix)


def escritas(valor):
	"""O valor cru e em cada formato de rota/nucleo/formatos.py."""
	return {str(valor), *(formatar(valor) for formatar in FORMATOS)} if valor else set()


def aparece(valor, texto):
	return any(escrita in texto for escrita in escritas(valor))
