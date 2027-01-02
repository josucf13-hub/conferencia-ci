"""Registro de adaptadores por ambiente: cada fronteira com o mundo de fora troca com o ambiente (#75).

Cada integração registra no `hooks.py`, em `rota_adaptadores`, a classe de cada ambiente:

	rota_adaptadores = {"email": {"Simulado": "rota.nucleo.correio.EmailSimulado", ...}}

O Simulado é obrigatório: é o mesmo falso dos testes e do app rodando no ambiente Simulado, até os campos da integração
estarem preenchidos (Simulador.em_uso). Quem usa a
fronteira pede `adaptadores.adaptador("email")` e nunca escolhe a classe. Ambiente sem classe
registrada vira pendência na Configuração do Emissor e não liga; a que espera contrato registra um `SemContrato`. Roteiro: pesquisa/adaptadores.md.
"""

import ipaddress
from urllib.parse import urlsplit

import frappe
from frappe import _

CONFIG = "Configuracao do Emissor"
AMBIENTES = ("Simulado", "Homologação", "Produção")
MARCA = "SIMULADO, SEM VALOR FISCAL"
MARCA_DA_HOMOLOGACAO = "HOMOLOGAÇÃO DA SEFAZ, SEM VALOR FISCAL"
CERTIFICADO_PROPRIO = "Certificado próprio"
CNTA = "CNTA"
FRETE = "Frete"  # trava só o Frete: conta com o Frete ligado (#92)
PRODUTOR = "Produtor rural"  # trava só o produtor rural com CPF: conta com a chave dele ligada (#123)
FUNCAO = "Função sem parecer"  # só aparece com a função ligada, e trava até registrar o Parecer ou desligar (#127)
APP = "App instalado"  # trava só o app do Frete no Android e no iPhone (rota.nucleo.app_nativo)
# Falam com o governo em nome de um Emitente. Num site em Simulado, o do certificado de verdade fala com a Homologação e o
# do fictício com o simulador (certificado.ambiente_do): quem chama diz qual, e esquecer é erro, não resposta simulada.
DO_EMITENTE = (
	"autorizador_cte", "autorizador_mdfe", "distribuicao_mdfe", "emissor_nacional", "consulta_cadastro", "calculadora", "revogacao",
	"conferencia_antt",
)  # fmt: skip


def ambiente():
	return frappe.db.get_single_value(CONFIG, "ambiente") or "Simulado"


def simulado():
	return ambiente() == "Simulado"


def endereco_de_servico(url, rotulo):
	"""O endereço de um serviço próprio, limpo, ou erro. Só a equipe o escreve (Configuração do Emissor);
	nada que a pessoa do app digita entra nele. Fecha o que faria o servidor ir a outro lugar.

	shortcut: confere o texto do endereço, não resolve o nome no DNS; troque por conferência do IP resolvido se
	o nome do serviço passar a vir de fora da equipe.
	"""
	try:
		partes = urlsplit((url or "").strip())
	except ValueError:
		partes = urlsplit("")
	try:
		ip = ipaddress.ip_address(partes.hostname or "")
	except ValueError:
		ip = None  # um nome, não um número
	if (
		partes.scheme not in ("http", "https")
		or not partes.hostname
		or partes.username is not None
		or partes.password is not None
		or partes.query
		or partes.fragment
		or (ip and (ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved))
	):
		frappe.throw(
			_("{0}: use um endereço http ou https de serviço, sem usuário, sem parâmetros e fora de 169.254.x.x.").format(rotulo)
		)
	return url.strip().rstrip("/")


def tp_amb(ambiente_=None):
	"""1 (produção) só no ambiente Produção; em todo o resto, 2."""
	return 1 if (ambiente_ or ambiente()) == "Produção" else 2


def marca(ambiente_=None):
	"""O texto que cada documento, PDF e tela mostra fora de Produção. `ambiente_`: o gravado no documento."""
	return {"Simulado": MARCA, "Homologação": MARCA_DA_HOMOLOGACAO}.get(ambiente_ or ambiente())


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
	return achada.em_uso(integracao) if achada and not ambiente_ and simulado() else achada or None


def pronta(integracao):
	"""A integração funciona no ambiente atual: há classe registrada e nada falta nela."""
	classe_ = classe(integracao)
	return bool(classe_) and not classe_.pendencias(frappe.get_cached_doc(CONFIG))


def simulador(integracao):
	classe_ = classe(integracao, "Simulado")
	if not classe_:
		frappe.throw(_("A integração {0} não registrou o simulador.").format(integracao))
	return classe_


def adaptador(integracao, ambiente_=None):
	"""O adaptador da integração no ambiente do site. As de DO_EMITENTE exigem `ambiente_`, o do documento ou do Emitente."""
	if integracao in DO_EMITENTE and not ambiente_:
		raise TypeError(f"{integracao}: diga o ambiente do documento ou do Emitente")
	if ambiente_ == "Produção" and ambiente() != "Produção":
		frappe.throw(_("Este site não está em Produção, e nada daqui sai para a Produção da SEFAZ."))
	classe_ = classe(integracao, ambiente_)
	if ambiente_ == "Simulado":  # a Calculadora do Emitente fictício também é a de verdade, com o endereço preenchido
		classe_ = classe_.em_uso(integracao)
	if not classe_:
		frappe.throw(
			_("Ainda não há adaptador de {0} para o ambiente {1}.").format(simulador(integracao).nome, ambiente_ or ambiente())
		)
	achado = classe_(integracao)
	achado.ambiente = ambiente_
	return achado


def quem_atende():
	"""Para o Desk: o que sai de verdade agora e o que o simulador responde."""
	nomes = {n: simulador(n).nome for n in integracoes()}
	da_sefaz = [n for n in DO_EMITENTE if n != "calculadora"]
	de_verdade = [n for n in nomes if n not in da_sefaz and issubclass(classe(n) or Simulador, Real)]
	return _("De verdade: {0}. Pelo certificado de cada cliente: {1}. No simulador: {2}.").format(
		", ".join(nomes[n] for n in de_verdade) or _("nenhuma"),
		", ".join(nomes[n] for n in da_sefaz if n in nomes),
		", ".join(nomes[n] for n in nomes if n not in da_sefaz and n not in de_verdade) or _("nenhuma"),
	)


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
	frappe.db.after_rollback.run()  # o commit daqui zera esta fila: o que ainda espera nela sai antes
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
	trava = CERTIFICADO_PROPRIO  # CNTA quando a integração só serve ao PAA; FRETE, só ao Frete
	chave = None  # campo Check da Configuração que liga a integração, se houver
	campos = ()  # os da Configuração que, todos preenchidos, põem a integração de verdade no lugar do simulador
	respostas_fora = ()  # as respostas que o operador escolhe para simular a fronteira fora do ar (#73)

	def __init__(self, integracao):
		self.integracao = integracao

	@classmethod
	def em_uso(cls, integracao):
		"""Quem atende no Simulado. A SEFAZ não declara `campos`: ela sai do certificado do Emitente, nunca de campo preenchido."""
		if cls.campos and all(frappe.db.get_single_value(CONFIG, campo) for campo in cls.campos):
			return classe(integracao, "Homologação")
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
	"""Base dos adaptadores que saem para a rede. No Simulado, o registro só entrega um por `Simulador.em_uso`
	ou para o Emitente com certificado de verdade."""

	ambiente = None  # o do documento, que `adaptador` preenche; None: o do site
	tp_amb = property(lambda self: tp_amb(self.ambiente))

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


class SemContrato(Real):
	"""A integração que espera contrato ou conta: declara o que vai pedir, diz o que falta e não sai para a rede."""

	falta = ""

	def _recusar(self):
		frappe.throw(_("Ainda não há adaptador de {0}: {1}.").format(simulador(self.integracao).nome, self.falta))

	def testar(self):
		self._recusar()

	@classmethod
	def pendencias(cls, config):
		return [cls.falta]
