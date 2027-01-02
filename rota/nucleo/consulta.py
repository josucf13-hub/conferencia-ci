"""Endereço pelo CEP e empresa pelo CNPJ: o app preenche o que a pessoa ainda não digitou.

Fonte: BrasilAPI (brasilapi.com.br), aberta e sem chave. /api/cep/v2/{cep} devolve rua, bairro, cidade e UF;
/api/cnpj/v1/{cnpj} devolve o cadastro da Receita. Só os dados da empresa saem daqui: o quadro de sócios, que
também vem na resposta, é descartado. Qualquer falha devolve vazio, e a pessoa digita como antes.

A inscrição estadual do próprio Emitente que a SEFAZ não trouxe vem do CNPJ.ws (publica.cnpj.ws/cnpj/{cnpj}), também
aberto e sem chave, que aceita 3 consultas por minuto de cada IP e, no excesso, bloqueia por uma hora.
"""

import re

import frappe
import requests
from frappe import _
from frappe.rate_limiter import rate_limit

from rota.nucleo import adaptadores, municipios
from rota.nucleo.documentos import cnpj_valido, so_digitos, so_documento

VEZ = "rota:cnpjws:vez"
E_EMPRESA = re.compile(r"\b(LTDA|LIMITADA|EIRELI|SLU)\b|\bS[/.]A\b")  # razão social que não é de MEI

@frappe.whitelist(methods=["GET"])
@rate_limit(limit=60, seconds=60, ip_based=False, user_based=True)  # muitos celulares saem pelo mesmo IP da operadora
def cep(cep: str):
	"""{logradouro, bairro, municipio, uf} do CEP; {} quando não acha ou o serviço não responde."""
	cep = so_digitos(cep)
	return _ou_vazio(lambda: adaptadores.adaptador("consulta").cep(cep)) if len(cep) == 8 else {}


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=60, seconds=60, ip_based=False, user_based=True)  # muitos celulares saem pelo mesmo IP da operadora
def cnpj(cnpj: str):
	"""{nome, endereço, regime, aviso} do CNPJ; o aviso diz quando a Receita não o tem como ativo."""
	cnpj = so_documento(cnpj)
	return _ou_vazio(lambda: adaptadores.adaptador("consulta").cnpj(cnpj)) if cnpj_valido(cnpj) else {}


def da_empresa(cnpj, ambiente):
	"""O cadastro público do CNPJ de um Emitente: a BrasilAPI e, sem ela, o CNPJ.ws."""
	return _ou_vazio(lambda: _do_emitente(ambiente).cnpj(cnpj)) or _ou_vazio(lambda: (_cnpjws(cnpj, ambiente) or {}).get("empresa"))


def inscricoes(cnpj, uf, ambiente):
	"""As inscrições estaduais ativas do CNPJ na UF; None quando não deu para perguntar agora."""
	try:
		achado = _cnpjws(cnpj, ambiente)
	except Exception:
		frappe.log_error("Consulta da inscrição estadual sem resposta")
		return None
	return None if achado is None else [ie for sigla, ie in achado["inscricoes"] if sigla == uf]


def _cnpjws(cnpj, ambiente):
	"""O que o CNPJ.ws diz do CNPJ, guardado por um dia. None: não é a nossa vez (uma pergunta a cada 21 segundos)."""
	guardado = frappe.cache.get_value(f"rota:cnpjws:{cnpj}")
	if guardado:
		return guardado
	quem = _do_emitente(ambiente)
	vez = frappe.cache.make_key(VEZ)
	# O set_value não tem nx, e a vez precisa ser tomada de uma vez só: dois trabalhadores não perguntam juntos.
	if isinstance(quem, adaptadores.Real) and not frappe.cache.set(vez, 1, nx=True, ex=21):  # nosemgrep: frappe-cache-breaks-multitenancy  # a chave já leva o nome do site
		return None
	achado = quem.cnpjws(cnpj)
	if achado is None:  # passou do limite deles: insistir renova o bloqueio
		frappe.cache.set_value(VEZ, 1, expires_in_sec=3600)
		return None
	if isinstance(quem, adaptadores.Real):
		frappe.cache.set_value(f"rota:cnpjws:{cnpj}", achado, expires_in_sec=86400)
	return achado


def _do_emitente(ambiente):
	"""O certificado fictício fica no simulador: o CNPJ dele não existe na Receita."""
	return adaptadores.simulador("consulta")("consulta") if ambiente == "Simulado" else adaptadores.adaptador("consulta")


def _ou_vazio(consultar):
	try:
		return _com_a_cidade_do_ibge({c: v for c, v in (consultar() or {}).items() if v})
	except Exception:
		frappe.log_error("Consulta de CEP ou CNPJ sem resposta")
		return {}


def _com_a_cidade_do_ibge(achado):
	"""A cidade com o nome da lista do app; fora dela, a pessoa escolhe na tela."""
	cidade, uf = achado.pop("municipio", None), achado.pop("uf", None)
	if cidade and municipios.existe(cidade, uf):
		achado["municipio"], achado["uf"] = municipios.nome(municipios.codigo(cidade, uf))
	return achado


def _aviso(situacao):
	if situacao and situacao.upper() != "ATIVA":
		return _("Na Receita, este CNPJ está {0}. Confira antes de emitir.").format(situacao.lower())


def _regime(mei, simples):
	"""O CRT que a Receita sugere; a pessoa confirma. O excesso de sublimite (2) ela não informa, e sem resposta não sugere."""
	return "4" if mei else "1" if simples else "3" if simples is False else None


def _e_mei(mei, natureza):
	"""Todo MEI é empresário individual, natureza 213-5 (LC 123/2006, art. 18-A, § 1º). Dele, sem a opção no cadastro, não se sabe:
	o MEI aberto há pouco ainda não está na lista do Simples."""
	return "Sim" if mei else "Não" if mei is False or (natureza and str(natureza) != "2135") else None


class Simulado(adaptadores.Simulador):
	"""Endereço e empresa fictícios: CEP de Goiânia (74...) acha a rua; qualquer CNPJ válido acha a empresa."""

	nome = "Consulta de CEP e CNPJ (BrasilAPI)"
	respostas = ("Responder", "CNPJ baixado", "Fora do ar", "Duas inscrições ativas", "Sem inscrição", "Não é MEI")
	NAO_MEI = ("90731057", "90731062", "90731064")  # raízes das empresas novas da demonstração (rota.emissor.demonstracao.NOVOS)

	@classmethod
	def em_uso(cls, integracao):
		"""É consulta pública, sem chave: só o site de testes automáticos usa o falso."""
		return cls if frappe.conf.allow_tests else BrasilAPI

	def cep(self, cep):
		if self.proxima_resposta() == "Fora do ar" or not cep.startswith("74"):
			return {}
		return {"logradouro": "Rua Simulada", "bairro": "Centro", "municipio": "Goiânia", "uf": "GO"}

	def cnpj(self, cnpj):
		resposta = self.proxima_resposta()
		if resposta == "Fora do ar":
			return {}
		razao = frappe.db.get_value("Emitente", {"cnpj": cnpj}, "razao_social") or ""  # o nome do certificado fictício
		mei = resposta != "Não é MEI" and not cnpj.startswith(self.NAO_MEI) and not E_EMPRESA.search(razao.upper())
		return {
			"nome": "EMPRESA SIMULADA LTDA", "logradouro": "Rua Simulada", "numero": "100", "bairro": "Centro",
			"municipio": "Goiânia", "uf": "GO", "cep": "74000000", "regime": "4" if mei else "1",
			"mei": "Sim" if mei else "Não",
			"aviso": _aviso("Baixada" if resposta == "CNPJ baixado" else "Ativa"),
		}  # fmt: skip

	def cnpjws(self, cnpj):
		resposta = self.proxima_resposta()
		if resposta == "Fora do ar":
			return None
		ies = {"Duas inscrições ativas": ("101234562", "109876547"), "Sem inscrição": ()}.get(resposta, ("101234562",))
		return {"empresa": {}, "inscricoes": [["GO", ie] for ie in ies]}


class BrasilAPI(adaptadores.Real):
	URL = "https://brasilapi.com.br/api"
	CNPJWS = "https://publica.cnpj.ws/cnpj"

	def _get(self, caminho):
		resposta = requests.get(f"{self.URL}/{caminho}", timeout=8)
		return resposta.json() if resposta.status_code == 200 else {}

	def cep(self, cep):
		d = self._get(f"cep/v2/{cep}")
		return {"logradouro": d.get("street"), "bairro": d.get("neighborhood"), "municipio": d.get("city"), "uf": d.get("state")}

	def cnpj(self, cnpj):
		d = self._get(f"cnpj/v1/{cnpj}")
		if not d:
			return {}
		rua = " ".join(p for p in (d.get("descricao_tipo_de_logradouro"), d.get("logradouro")) if p)
		return {
			"nome": d.get("razao_social"), "logradouro": rua, "numero": d.get("numero"), "bairro": d.get("bairro"),
			"municipio": d.get("municipio"), "uf": d.get("uf"), "cep": so_digitos(str(d.get("cep") or "")),
			"regime": _regime(d.get("opcao_pelo_mei"), d.get("opcao_pelo_simples")),
			"mei": _e_mei(d.get("opcao_pelo_mei"), d.get("codigo_natureza_juridica")),
			"aviso": _aviso(d.get("descricao_situacao_cadastral")),
		}  # fmt: skip

	def cnpjws(self, cnpj):
		"""Só a empresa e as inscrições ativas: os sócios, o e-mail e o telefone, que também vêm, são descartados."""
		resposta = requests.get(f"{self.CNPJWS}/{cnpj}", timeout=8)
		if resposta.status_code == 429:
			return None
		d = resposta.json() if resposta.status_code == 200 else {}
		e, opcao = d.get("estabelecimento") or {}, d.get("simples") or {}
		sim = {"Sim": True, "Não": False}
		rua = " ".join(p for p in (e.get("tipo_logradouro"), e.get("logradouro")) if p)
		return {
			"empresa": {
				"nome": d.get("razao_social"), "logradouro": rua, "numero": e.get("numero"), "bairro": e.get("bairro"),
				"municipio": (e.get("cidade") or {}).get("nome"), "uf": (e.get("estado") or {}).get("sigla"),
				"cep": so_digitos(str(e.get("cep") or "")), "regime": _regime(sim.get(opcao.get("mei")), sim.get(opcao.get("simples"))),
				"mei": _e_mei(sim.get(opcao.get("mei")), (d.get("natureza_juridica") or {}).get("id")),
				"aviso": _aviso(e.get("situacao_cadastral")),
			},
			"inscricoes": [
				[(i.get("estado") or {}).get("sigla"), i["inscricao_estadual"]]
				for i in e.get("inscricoes_estaduais") or [] if i.get("ativo") and i.get("inscricao_estadual")
			],
		}  # fmt: skip

	def testar(self):
		requests.get(f"{self.URL}/cep/v2/70040010", timeout=8).raise_for_status()
		return _("Conectou na BrasilAPI.")
