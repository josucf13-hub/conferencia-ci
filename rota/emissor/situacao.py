"""As situações que o código compara, num lugar só: a do Documento da Nota e a da Nota."""

from enum import StrEnum

AUTORIZADO = "Autorizado"  # Documento da Nota (CT-e, MDF-e, NFS-e)
SAIU = ("Enviado", AUTORIZADO, "Cancelado", "Encerrado")  # o Documento já foi ao autorizador
AUTORIZADA = "Autorizada"  # Nota
SO_CTE = "Só CT-e autorizado"
NA_NFF = "Feita na Nota Fiscal Fácil"  # só com CPF: os documentos são do aplicativo do governo, e o app não confere na SEFAZ


class Codigo(StrEnum):
	"""Por que a Nota está nesta situação (`motivo_codigo`). A tela e o código leem o código; a frase é só para a pessoa."""

	RECUSADO = "Recusado"  # o autorizador disse não; o cStat vai em `motivo_cstat`
	SEM_RESPOSTA = "Sem resposta"  # o autorizador não respondeu
	PAROU = "Parou no meio"  # o trabalho morreu, ou parou com um documento enviado e sem consulta; o app tenta de novo
	NAO_SAIU = "Não saiu"  # o app não chegou a enviar: certificado, imposto, CIOT, leiaute
	REGISTRADO = "Registrado"  # o evento foi registrado
	FALTA_AVERBACAO = "Falta a averbação"
	FALTA_COLETA = "Falta a coleta"
	MDFE_DA_TRANSPORTADORA = "MDF-e da transportadora"
	ESPERA_QUEM_LEVA = "Espera quem leva"  # Frete repassado: falta a averbação ou o CT-e de quem leva
	MDFE_NA_NFF = "MDF-e na Nota Fiscal Fácil"
	MDFE_ANTERIOR = "MDF-e anterior aberto"
	SEM_VINCULO = "Sem vínculo"  # PAA: o evento sai, com aviso


class Motivo(str):
	"""O motivo da situação da Nota: o texto para a pessoa, o código e, na recusa, o cStat do autorizador."""

	def __new__(cls, texto, codigo, cstat=None):
		motivo = super().__new__(cls, texto)
		motivo.codigo, motivo.cstat = codigo, cstat
		return motivo


class Falta(str):
	"""Pendência da Nota: o texto para a pessoa e os campos em que ela se resolve, quando são da Nota (`campos_com_erro`)."""

	def __new__(cls, texto, *campos):
		falta = super().__new__(cls, texto)
		falta.campos = campos
		return falta
