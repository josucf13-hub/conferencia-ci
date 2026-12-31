"""Endereço pelo CEP e empresa pelo CNPJ: o app preenche o que a pessoa ainda não digitou.

Fonte: BrasilAPI (brasilapi.com.br), aberta e sem chave. /api/cep/v2/{cep} devolve rua, bairro, cidade e UF;
/api/cnpj/v1/{cnpj} devolve o cadastro da Receita. Só os dados da empresa saem daqui: o quadro de sócios, que
também vem na resposta, é descartado. Qualquer falha devolve vazio, e a pessoa digita como antes.
"""

import frappe
import requests
from frappe import _
from frappe.rate_limiter import rate_limit

from rota.nucleo import adaptadores, municipios
from rota.nucleo.documentos import cnpj_valido, so_digitos, so_documento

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


class Simulado(adaptadores.Simulador):
	"""Endereço e empresa fictícios: CEP de Goiânia (74...) acha a rua; qualquer CNPJ válido acha a empresa."""

	nome = "Consulta de CEP e CNPJ (BrasilAPI)"
	respostas = ("Responder", "CNPJ baixado", "Fora do ar")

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
		return {
			"nome": "EMPRESA SIMULADA LTDA", "logradouro": "Rua Simulada", "numero": "100", "bairro": "Centro",
			"municipio": "Goiânia", "uf": "GO", "cep": "74000000", "regime": "4",
			"aviso": _aviso("Baixada" if resposta == "CNPJ baixado" else "Ativa"),
		}  # fmt: skip


class BrasilAPI(adaptadores.Real):
	URL = "https://brasilapi.com.br/api"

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
			"aviso": _aviso(d.get("descricao_situacao_cadastral")),
		}  # fmt: skip

	def testar(self):
		requests.get(f"{self.URL}/cep/v2/70040010", timeout=8).raise_for_status()
		return _("Conectou na BrasilAPI.")
