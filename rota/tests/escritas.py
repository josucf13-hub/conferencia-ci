"""Como um dado pessoal pode aparecer para quem lê: cru ou no formato do Brasil. Quem procura só o cru não enxerga
o CPF com pontos."""

import re

from rota.nucleo import formatos

FORMATOS = (formatos.documento, formatos.telefone, formatos.cep, formatos.placa, formatos.chave, formatos.pix)


def escritas(valor):
	"""O valor cru e em cada formato de rota/nucleo/formatos.py."""
	if not valor:
		return set()
	# O número com ponto é dinheiro ou coordenada: na tela ele vira "R$ 5.123,45" ou "-16,3512".
	numero = {formatos.do_campo("", tipo, valor) for tipo in ("Currency", "Float")} if re.fullmatch(r"-?\d+\.\d+", str(valor)) else set()
	return {str(valor), *(formatar(valor) for formatar in FORMATOS), *numero}


def aparece(valor, texto):
	return any(escrita in texto for escrita in escritas(valor))
