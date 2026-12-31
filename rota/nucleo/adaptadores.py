"""Registro de adaptadores por ambiente: cada fronteira com o mundo de fora troca com o ambiente (#75).

Cada integração registra no `hooks.py`, em `rota_adaptadores`, a classe de cada ambiente:

	rota_adaptadores = {"email": {"Simulado": "rota.nucleo.correio.EmailSimulado", ...}}

O Simulado é obrigatório: é o mesmo falso dos testes e do app rodando no ambiente Simulado. Quem usa a
fronteira pede `adaptadores.adaptador("email")` e nunca escolhe a classe. Ambiente sem classe
registrada vira pendência na Configuração do Emissor e não liga. Roteiro: pesquisa/adaptadores.md.
"""

import frappe
from frappe import _

CONFIG = "Configuracao do Emissor"
AMBIENTES = ("Simulado", "Homologação", "Produção")
MARCA = "SIMULADO, SEM VALOR FISCAL"
CERTIFICADO_PROPRIO = "Certificado próprio"
CNTA = "CNTA"


def ambiente():
	return frappe.db.get_single_value(CONFIG, "ambiente") or "Simulado"


def simulado():
	return ambiente() == "Simulado"


def marca():
	"""O texto que cada documento, PDF e tela mostra no Simulado; None fora dele."""
	return MARCA if simulado() else None


def integracoes():
	"""{integração: {ambiente: caminho da classe}}, como registrado nos hooks."""
	return {
		integracao: {amb: caminhos[-1] for amb, caminhos in por_ambiente.items()}
		for integracao, por_ambiente in frappe.get_hooks("rota_adaptadores").items()
	}


def classe(integracao, ambiente_=None):
	"""A classe registrada para o ambiente, ou None se ainda não há. Sem `ambiente_`, a que vale agora."""
	caminho = integracoes().get(integracao, {}).get(ambiente_ or ambiente())
	achada = caminho and frappe.get_attr(caminho)
	return achada.em_uso() if achada and not ambiente_ and simulado() else achada or None


def simulador(integracao):
	classe_ = classe(integracao, "Simulado")
	if not classe_:
		frappe.throw(_("A integração {0} não registrou o simulador.").format(integracao))
	return classe_


def adaptador(integracao):
	"""O adaptador da integração no ambiente atual."""
	classe_ = classe(integracao)
	if not classe_:
		frappe.throw(
			_("Ainda não há adaptador de {0} para o ambiente {1}.").format(simulador(integracao).nome, ambiente())
		)
	return classe_(integracao)


def proxima_resposta(integracao):
	"""A resposta que o operador escolheu no Desk. Vale uma vez: depois volta para a padrão."""
	padrao = simulador(integracao).respostas[0]
	linha = frappe.db.get_value(
		"Resposta do Simulador",
		{"parent": CONFIG, "integracao": integracao},
		["name", "resposta"],
		as_dict=True,
		for_update=True,
	)
	if not linha or not linha.resposta or linha.resposta == padrao:
		return padrao
	frappe.db.set_value("Resposta do Simulador", linha.name, "resposta", padrao)
	# Uma resposta de falha desfaz a transação; a escolha precisa ser gasta mesmo assim.
	frappe.db.after_rollback.add(lambda: _gastar(linha.name, padrao))
	return linha.resposta


def _gastar(linha, padrao):
	frappe.db.set_value("Resposta do Simulador", linha, "resposta", padrao)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # fora da transação desfeita


def escolher_resposta(integracao, resposta):
	"""Escolhe a próxima resposta do simulador, como o operador faz no Desk (e os testes)."""
	config = frappe.get_doc(CONFIG)
	linha = next((r for r in config.respostas_simulador if r.integracao == integracao), None)
	if not linha:
		linha = config.append("respostas_simulador", {"integracao": integracao})
	linha.resposta = resposta
	config.save(ignore_permissions=True)


class Simulador:
	"""Base dos simuladores. Os atributos descrevem a integração para o Desk e a lista de pendências."""

	nome = ""  # como aparece no Desk e nas mensagens
	respostas = ("Responder",)  # a primeira é a padrão; o operador escolhe a próxima no Desk
	trava = CERTIFICADO_PROPRIO  # CNTA quando a integração só serve ao PAA
	chave = None  # campo Check da Configuração que liga a integração, se houver
	respostas_fora = ()  # as respostas que o operador escolhe para simular a fronteira fora do ar (#73)

	def __init__(self, integracao):
		self.integracao = integracao

	@classmethod
	def em_uso(cls):
		"""Quem atende no Simulado. Só o Asaas troca, pelo ambiente de testes dele, com a chave de testes no Desk."""
		return cls

	def proxima_resposta(self):
		return proxima_resposta(self.integracao)

	def fora(self):
		"""O que está fora do ar, para os alertas (#73). Olha a resposta escolhida no Desk sem gastá-la."""
		escolhida = frappe.db.get_value("Resposta do Simulador", {"parent": CONFIG, "integracao": self.integracao}, "resposta")
		return [_("{0}: {1}").format(self.nome, escolhida)] if escolhida in self.respostas_fora else []

	def testar(self):
		return _("Simulado: {0} responde aqui mesmo, sem conexão. Nada sai para a rede.").format(self.nome)

	@classmethod
	def pendencias(cls, config):
		return []


class Real:
	"""Base dos adaptadores que saem para a rede. No Simulado, o registro só entrega um por `Simulador.em_uso`."""

	def __init__(self, integracao):
		self.integracao = integracao

	def testar(self):
		raise NotImplementedError

	def fora(self):
		"""O que está fora do ar, para os alertas (#73): o Testar falhou. Quem fala com vários serviços troca."""
		try:
			self.testar()
		except Exception as erro:
			frappe.log_error(f"Alerta: {self.integracao} fora do ar")
			return [str(erro)]
		return []

	@classmethod
	def pendencias(cls, config):
		"""O que falta na configuração para esta integração funcionar. Lista de textos."""
		return []
