from rota.nucleo.auditoria import SoInclusao


class EventoAsaas(SoInclusao):
	"""Só inclusão: a chave do evento é o que impede pagar duas vezes o mesmo webhook (#90)."""
