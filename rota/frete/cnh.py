"""CNH conferida no Datavalid do Serpro (#92). Sem scraping e sem CAPTCHA; a reserva é uma pessoa no Desk.

Só o Simulado, como no DFeDistPAA. O Datavalid v5 é público (POST /datavalid/v5/pessoa-fisica/validacao, documentação em
apicenter.estaleiro.serpro.gov.br/documentacao/datavalid, conferida em 25/12/2026) e responde verdadeiro ou falso por
campo, mas cada consulta leva um token da gerenciadora de consentimento (GCC, Portaria Senatran 139/2025), e o pedido
desse token muda conforme a GCC contratada. O adaptador real entra no lugar do `SemContrato` daqui; até lá fica em "O que falta".
"""

from rota.nucleo import adaptadores

NAO_CONFERE = "Dados não conferem"
FORA = "Datavalid fora do ar"


class Simulado(adaptadores.Simulador):
	nome = "CNH (Datavalid)"
	respostas = ("Tudo confere", NAO_CONFERE, FORA)
	trava = adaptadores.FRETE
	respostas_fora = (FORA,)

	def conferir(self, cpf, numero, categoria, validade):
		"""Os campos que não batem com a base da Senatran; vazio quando tudo confere."""
		resposta = self.proxima_resposta()
		if resposta == FORA:
			raise ConnectionError(FORA)
		return ["número de registro", "validade"] if resposta == NAO_CONFERE else []


class SemContrato(adaptadores.SemContrato):
	falta = "falta o contrato com o Serpro e com a gerenciadora de consentimento (GCC)"

	def conferir(self, cpf, numero, categoria, validade):
		self._recusar()
