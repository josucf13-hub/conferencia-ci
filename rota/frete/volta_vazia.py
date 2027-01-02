"""A volta vazia que a ANTT manda pagar junto com a ida.

Resolução ANTT 5.867/2020, art. 3º, § 4º: obrigatória no contêiner e no veículo dedicado ou fidelizado por razão sanitária ou por
certificação que delimite o produto. Art. 5º, § 6º: 92% do CCD da composição vezes a distância de retorno, que o contrato fixa.
Não é a volta da Empresa que cancela na estrada (`cancelamento`): ali o caminhão volta com a mercadoria.

A Carga guarda a resposta da Empresa e os km; a conta é a de `piso.calcular`, que soma a volta à ida.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from rota.frete import ponto, trajeto
from rota.nucleo import formatos, municipios
from rota.nucleo.documentos import so_digitos

CONTEINER = ("Conteinerizada", "Perigosa (conteinerizada)")
NAO, DO_CONTEINER = "Não", "Contêiner"
DEDICADO = ("Regra sanitária", "Certificação")
CAMPOS = ("volta_vazia", "volta_contratada", "destino_da_volta", "km_da_volta")


def da_carga(paradas, tipo_carga, eixos, volta_vazia=None, volta_contratada=None, volta_cep=None, exigir=True):
	"""Os `CAMPOS` da Carga. `volta_vazia`: se o caminhão só pode levar um tipo de produto, e por quê; no contêiner não se pergunta.
	`volta_contratada`: a Empresa declara que já há outra carga para a volta, que aí não é vazia. `volta_cep`: para onde ele volta; sem ele,
	o lugar da coleta. `exigir`: só para ver o piso, a resposta ainda pode faltar."""
	resposta = DO_CONTEINER if tipo_carga in CONTEINER else volta_vazia or (None if exigir else NAO)
	if resposta not in (DO_CONTEINER, NAO, *DEDICADO) or (resposta == DO_CONTEINER and tipo_carga not in CONTEINER):
		frappe.throw(_("Responda se este caminhão só pode levar um tipo de produto, por regra sanitária ou por certificação."))
	if exigir and resposta != NAO and volta_contratada in (None, ""):
		frappe.throw(_("Responda se o caminhão já tem outra carga contratada para a volta. Se não tem, a ANTT manda pagar a volta vazia."))
	nada = {"volta_vazia": resposta, "volta_contratada": cint(resposta != NAO and cint(volta_contratada)), "destino_da_volta": None, "km_da_volta": 0}
	if resposta == NAO or nada["volta_contratada"]:
		return nada
	destino = _lugar(volta_cep) if so_digitos(volta_cep) else next(p for p in paradas if p.get("tipo") == "Coleta")
	km = trajeto.distancia([paradas[-1], destino], eixos)[0]
	return {**nada, "destino_da_volta": f"{destino.get('municipio')}/{destino.get('uf')}", "km_da_volta": km}


def _lugar(cep):
	cep = so_digitos(cep)
	if not (achado := ponto.do_cep(cep)):
		frappe.throw(_("Não achamos o CEP {0}. Confira o CEP de onde o caminhão volta vazio.").format(formatos.cep(cep)))
	oficial = municipios.nome(ponto.cod_mun(cep, achado.municipio, achado.uf))  # a tabela de CEP escreve sem acento
	return {**achado, "cep": cep, "municipio": oficial[0] if oficial else achado.municipio}


def so_a_ida(f):
	"""O valor do Frete sem a volta vazia: é ele que se divide pelos km da ida."""
	return flt(flt(f.valor) - flt(f.piso_da_volta), 2)
