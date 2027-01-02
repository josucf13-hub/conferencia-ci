"""Como o frete se divide entre as entregas (#115): uma linha para cada coleta e entrega que trocam carga, e um CT-e por linha.

Peso vezes distância, a mesma conta da Nota do Emissor. A Empresa vê e ajusta, com motivo, antes de contratar; no
Frete externo (#107), quem registra. Com uma coleta e uma entrega não há o que dividir, e a tabela fica vazia. O Frete guarda a
divisão do dia em que fechou.
"""

from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import cint, flt

from rota.emissor import por_referencia
from rota.emissor.doctype.nota.nota import _por_peso_e_distancia
from rota.frete import contratado, trajeto
from rota.nucleo import formatos, produtor


def montar(paradas, linhas, eixos):
	"""As linhas conferidas, com a distância de cada coleta à sua entrega; vazia com uma coleta e uma entrega."""
	if len(paradas) == 2:
		return []
	tipos = {p["ordem"]: p["tipo"] for p in paradas}
	por_par = {}
	for x in frappe.parse_json(linhas) or []:
		par, peso = (cint(x.get("coleta")), cint(x.get("entrega"))), flt(x.get("peso_kg"), 2)
		if (tipos.get(par[0]), tipos.get(par[1])) != ("Coleta", "Entrega") or par in por_par or peso < 0:
			frappe.throw(_("Confira o peso que sai de cada coleta para cada entrega."))
		if flt(x.get("valor")) and not (x.get("ajuste_motivo") or "").strip():  # sem o motivo, a conta passaria por cima do valor escrito
			frappe.throw(_("Escreva o motivo do ajuste do valor."))
		if peso:
			por_par[par] = {"coleta": par[0], "entrega": par[1], "peso_kg": peso, "valor": flt(x.get("valor"), 2), "ajuste_motivo": (x.get("ajuste_motivo") or "").strip() or None}
	if set(tipos) - {ordem for par in por_par for ordem in par}:
		frappe.throw(_("Informe o peso que sai de cada coleta e o que chega em cada entrega."))
	por_ordem = {p["ordem"]: p for p in paradas}
	um_mdfe_por_estado([(por_ordem[c], por_ordem[e]) for c, e in por_par])
	return [{**x, "distancia_km": trajeto.distancia([por_ordem[c], por_ordem[e]], eixos)[0]} for (c, e), x in sorted(por_par.items())]


def um_mdfe_por_estado(pares):
	"""Cada estado de coleta tem a sua Nota, e a SEFAZ recusa dois MDF-e abertos da mesma placa para a mesma UF de descarga (611, F85)."""
	# shortcut: recusa a Carga inteira; rever depois da resposta do contador, se um MDF-e só puder levar CT-e de coletas de dois estados.
	de = {}
	for coleta, entrega in pares:
		if not mesma_cidade(coleta, entrega):  # dentro da cidade sai NFS-e, sem MDF-e
			de.setdefault(entrega.get("uf"), set()).add(coleta.get("uf"))
	for uf, coletas in de.items():
		if len(coletas) > 1:
			frappe.throw(_("As entregas em {0} recebem carga coletada em {1}. Um caminhão não pode ter dois MDF-e abertos para o mesmo estado de entrega. Faça um Frete para cada estado de coleta.").format(uf, " e ".join(sorted(coletas))))


def dividir(total, linhas):
	"""Põe o valor em cada linha. A que tem motivo fica como a Empresa quis; as outras dividem o resto. Sem linhas, é uma coleta e uma entrega."""
	if not linhas:
		return []
	linhas = [frappe._dict(x) if isinstance(x, dict) else x for x in linhas]
	livres = [x for x in linhas if not x.ajuste_motivo]
	resto = Decimal(str(flt(total, 2))) - sum(Decimal(str(flt(x.valor, 2))) for x in linhas if x.ajuste_motivo)
	for x, valor in zip(livres, _por_peso_e_distancia(resto, [frappe._dict(peso=x.peso_kg, distancia_km=Decimal(str(x.distancia_km))) for x in livres])):
		x.valor = float(valor)
	if any(flt(x.valor) <= 0 for x in linhas) or (not livres and resto):

		frappe.throw(_("A divisão entre as entregas precisa somar {0}, com valor em todas. Confira os ajustes.").format(formatos.reais(total)))
	return linhas


def ajustar(doc, ajustes):
	"""Os `ajustes` da Empresa: [{"coleta", "entrega", "valor", "ajuste_motivo"}]. A linha que não vem volta à conta."""
	novos = {(cint(x.get("coleta")), cint(x.get("entrega"))): x for x in frappe.parse_json(ajustes) or []}
	if set(novos) - {(x.coleta, x.entrega) for x in doc.divisao}:
		frappe.throw(_("Esta entrega não é desta Carga."))
	for x in doc.divisao:
		novo = novos.get((x.coleta, x.entrega)) or {}
		x.update({"valor": flt(novo.get("valor"), 2), "ajuste_motivo": (novo.get("ajuste_motivo") or "").strip() or None})
		if novo and not x.ajuste_motivo:
			frappe.throw(_("Escreva o motivo do ajuste do valor."))


def do_frete(f, carga):
	"""As linhas do Frete com as Paradas: [{coleta, entrega, peso_kg, distancia_km, valor, ajuste_motivo, pedagio}]. Uma só, a do Frete
	inteiro, com uma coleta e uma entrega. O valor que mudou depois de fechar (o complemento do piso) sobe por igual. `pedagio`: a
	parte de cada linha no pedágio rateado da Carga dividida (#117)."""
	linhas = _linhas(f, carga)
	com = [x for x in linhas if flt(f.get("pedagio")) and peso_do_pedagio(x)]
	for x, valor in zip(com, partes(f.get("pedagio"), [peso_do_pedagio(x) for x in com])):
		x.pedagio = valor
	return linhas


def peso_do_pedagio(linha):
	"""A NFS-e da entrega dentro da cidade não tem componente de pedágio: ela não entra no rateio."""
	return 0 if mesma_cidade(linha.coleta, linha.entrega) else flt(linha.peso_kg) * flt(linha.distancia_km)


def _linhas(f, carga):
	if not f.divisao:
		return [frappe._dict(coleta=carga.paradas[0], entrega=carga.paradas[-1], peso_kg=carga.peso_kg, distancia_km=f.distancia_km, valor=flt(f.valor), ajuste_motivo=None, pedagio=0)]
	por_ordem = {p.ordem: p for p in carga.paradas}
	valores = partes(f.valor, [x.valor for x in f.divisao])
	return [
		frappe._dict(coleta=por_ordem[x.coleta], entrega=por_ordem[x.entrega], peso_kg=x.peso_kg, distancia_km=x.distancia_km, valor=v, ajuste_motivo=x.ajuste_motivo, pedagio=0)
		for x, v in zip(f.divisao, valores)
	]  # fmt: skip


def partes(total, pesos):
	"""O `total` na proporção dos `pesos`; os centavos que sobram vão na última."""
	return [float(v) for v in _por_peso_e_distancia(Decimal(str(flt(total, 2))), [frappe._dict(peso=p, distancia_km=1) for p in pesos])]


def cidades(paradas):
	"""As coletas em ordem, agrupadas por cidade: o caminhão sai de cada uma com documento."""
	blocos = []
	for p in paradas:
		if p.get("tipo") != "Coleta":
			continue
		if blocos and mesma_cidade(blocos[-1][-1], p):
			blocos[-1].append(p)
		else:
			blocos.append([p])
	return blocos


def mesma_cidade(a, b):
	codigos = [contratado.cod_mun(frappe._dict(p) if isinstance(p, dict) else p) for p in (a, b)]
	if all(codigos):
		return codigos[0] == codigos[1]
	return (a.get("municipio").casefold(), a.get("uf")) == (b.get("municipio").casefold(), b.get("uf"))


def visao(doc):
	return [{k: x.get(k) for k in ("coleta", "entrega", "peso_kg", "distancia_km", "valor", "ajuste_motivo")} for x in doc.divisao]


def rota_da_entrega(carga, parada):
	"""A coleta e a entrega de quem recebe, e só elas: um Recebedor não vê a entrega do outro."""
	entrega = next(p for p in carga.paradas if p.name == parada)
	de = next((x.coleta for x in carga.divisao if x.entrega == entrega.ordem), carga.paradas[0].ordem)
	coleta = next(p for p in carga.paradas if p.ordem == de)
	return _("{0}/{1} para {2}/{3}").format(coleta.municipio, coleta.uf, entrega.municipio, entrega.uf)


def lidas(v):
	"""As Notas da Viagem já montadas, lidas agora."""
	return [nota for r in referencias(v) if r and (nota := por_referencia.ler(r))]


def soltar(v):
	"""`por_referencia.soltar` em todas as Notas da Viagem, com o que falta em todas juntas: um passo do Emitente por vez."""
	from rota.frete import dividida  # importa este módulo

	outra = dividida.outra_viagem(v, andando=True)
	# O caminhão da Carga dividida (#117) já saiu e segue com a outra: esta larga só os CT-e dela, e o MDF-e continua.
	segue = outra and (v.trajeto_em or outra.trajeto_em) and set(referencias(outra))
	passos = [_so_desta(v, r) if segue and r in segue else _soltar(v, r) for r in referencias(v) if r] if v else []
	ordem = ("Esperar", "Cancelar", "Encerrar", "Cancelar a NFS-e")
	acao = min((x["acao"] for x in passos if x["acao"]), key=ordem.index, default=None)
	return {
		"acao": acao, "ate": min((x["ate"] for x in passos if x["ate"]), default=None), "ficam": [d for x in passos for d in x["ficam"]],
		"parou_em": next((x["parou_em"] for x in reversed(passos) if x["parou_em"]), None),
	}  # fmt: skip


def _soltar(v, referencia):
	passo, nota = por_referencia.soltar(referencia), por_referencia.ler(referencia)
	return {**passo, "ficam": [d for d in passo["ficam"] if d in _documentos(v, nota)]} if nota and nota["tomador_da_entrega"] else passo


def _so_desta(v, referencia):
	nota = por_referencia.ler(referencia)
	# shortcut: o CT-e já autorizado fica, mesmo que ainda desse para cancelar só ele; mudar quando o Emissor cancelar um CT-e por vez.
	return {"acao": "Esperar" if nota["situacao"] == "Emitindo" else None, "ate": None, "ficam": _documentos(v, nota), "parou_em": None}


def _documentos(v, nota):
	"""Os CT-e que valem e são desta Viagem, na Nota com o contratante de cada um. Os da outra Empresa não entram."""
	dela = grupos(v, nota)
	return [f"CT-e {chave}" for chave in dict.fromkeys(chave for grupo, chave in nota["ctes"].items() if grupo in dela)]


def grupos(v, nota):
	"""Os grupos dos CT-e desta Viagem na Nota, na ordem das linhas dela: todos ou, na de duas Empresas (#117), só os da contratante."""
	if por_grupo := nota["tomador_da_entrega"]:
		dela = produtor.documento(frappe.db.get_value("Viagem", v.name, "contratante"))
		return [g for g, documento in por_grupo.items() if documento == dela]
	return [str(i) for i in range(1, nota["entregas"] + 1)] or [""]


def referencias(v):
	"""As das Notas da Viagem, na ordem de `nota.partes`: a primeira e as outras. None na que ainda não foi montada."""
	outras = v.get("outras_notas")
	if outras is None:
		outras = frappe.db.get_values("Nota da Viagem", {"parent": v.name}, ["parte", "referencia"], as_dict=True)
	todas = {1: v.nota_referencia or None, **{x.parte: x.referencia for x in outras}}
	return [todas.get(i) for i in range(1, max(todas) + 1)]


def viagem_da(referencia):
	"""A Viagem de uma das Notas."""
	return next(iter(viagens_da(referencia)), None)


def viagens_da(referencia):
	"""Na Nota da Carga dividida (#117), as duas."""
	if not referencia:
		return []
	principais = frappe.db.get_values("Viagem", {"nota_referencia": referencia}, "name", order_by="creation asc", pluck=True)
	return list(dict.fromkeys([*principais, *frappe.db.get_values("Nota da Viagem", {"referencia": referencia}, "parent", order_by="creation asc", pluck=True)]))


def consulta_das_notas(user=None, doctype=None):
	"""permission_query_conditions da Nota da Viagem: as de quem pode ler a Viagem, também pela API genérica."""
	from rota.frete import contratacao

	condicao = contratacao.consulta(user, "Viagem")
	return f"`tabNota da Viagem`.`parent` in (select `name` from `tabViagem` where {condicao})" if condicao else ""


def consulta(user=None, doctype=None):
	"""permission_query_conditions da Entrega da Carga: a de quem pode ler a Carga ou o Frete dela."""
	from rota.frete import carga, contratacao

	da_carga, do_frete_ = carga.consulta(user), contratacao.consulta(user, "Frete")
	if not da_carga:
		return ""
	return (
		f"((`tabEntrega da Carga`.`parenttype` = 'Carga' and `tabEntrega da Carga`.`parent` in (select `name` from `tabCarga` where {da_carga}))"
		f" or (`tabEntrega da Carga`.`parenttype` = 'Frete' and `tabEntrega da Carga`.`parent` in (select `name` from `tabFrete` where {do_frete_ or '1 = 1'})))"
	)
