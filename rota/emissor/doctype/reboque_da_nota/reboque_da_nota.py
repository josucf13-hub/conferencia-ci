from rota.nucleo.isolamento import Isolado


class ReboquedaNota(Isolado):
	def get_invalid_links(self, *args, **kwargs):
		reboque = self.reboque
		_invalidos, cancelados = super().get_invalid_links(*args, **kwargs)
		self.reboque = reboque
		return [], cancelados  # o dono do veículo é conferido em Nota._conferir_reboques, com a mesma recusa para os dois
