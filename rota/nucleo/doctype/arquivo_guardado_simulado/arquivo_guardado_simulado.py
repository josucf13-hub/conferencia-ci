from rota.nucleo.auditoria import SoInclusao


class ArquivoGuardadoSimulado(SoInclusao):
	"""O bucket da guarda legal no modo Simulado (#67): só inclusão, como o bucket com retenção travada."""
