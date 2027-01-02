"""Posso emitir? A resposta única para o Início, Eu e o menu: o que falta a quem está logado, pelas mesmas regras que a
emissão cobra em cada módulo. Aqui não há regra nova, só a ordem das perguntas."""

import frappe

from rota.emissor import caminho, liberacao, suspensao, tributos
from rota.nucleo import adaptadores, aparelho, cadastro, certificado, contador, empresa, papel_ativo, plano
from rota.nucleo.doctype.pessoa.pessoa import logada


@frappe.whitelist(methods=["GET"])
def posso_emitir():
	"""`falta`: os códigos do que falta, na ordem em que se resolve; vazio, `pode`. `aparelho`: a chave pública do que emite,
	que a tela compara com a dela. A liberação do estado não trava o Emitir (#83), mas a SEFAZ recusa sem ela: conta aqui.
	Quem é de uma Empresa emite com o CNPJ, o RNTRC e a frota dela."""
	minha = empresa.minha()
	if minha["empresa"]:
		dono, veiculos = minha["empresa"], minha["veiculos"]
		eu = {"nome": dono["razao_social"], "caminho": None}
		emitente = frappe.db.get_value("Empresa", dono["name"], "emitente")
	else:
		lido = cadastro.meu_cadastro()
		dono = eu = lido["caminhoneiro"] or {}
		veiculos = lido["veiculos"]
		emitente = _meu_emitente(eu)
	caminhoes = sum(v["tipo"] == "Tração" for v in veiculos)
	pelo_paa = eu.get("caminho") == adaptadores.CNTA
	resposta = {"emitente": None, "certificado": None, "liberacao": None}
	if emitente:
		falta = _do_emitente(frappe.get_doc("Emitente", emitente), resposta)
	else:
		falta = ["vinculo" if pelo_paa else "certificado"]
	if pelo_paa and not cadastro.cnta_ativa():
		falta = []  # com a CNTA fechada ele monta a Nota aqui e emite na Nota Fiscal Fácil: não falta certificado nem vínculo
	sem_icms = bool(emitente) and tributos.sem_tabela(frappe.get_doc("Emitente", emitente))
	falta += [] if dono.get("rntrc") else ["rntrc"]
	falta += [] if caminhoes else ["caminhao"]
	if minha["empresa"] and not minha["eu"]["pode_emitir"]:
		falta.append("permissao")
	return {
		**resposta,
		"pode": not falta,
		"emite": _emite(),
		"falta": falta,
		"sem_icms": sem_icms,  # avisa sem travar: a Nota se guarda, e o frete na cidade sai por NFS-e
		"nome": eu.get("nome"),
		"caminho": eu.get("caminho"),
		"da_empresa": bool(minha["empresa"]),
		"cnta_ativa": cadastro.cnta_ativa(),
		"caminhoes": caminhoes,
		"viagens": _tem_viagens(minha["empresa"]),
		"so_cpf": pelo_paa and not cadastro.cnta_ativa(),
		"aparelho": aparelho.meu_aparelho()["chave_publica"],
	}


def _emite():
	"""Quem só dirige, administra Entidade ou lê como contador não emite: a tela não cobra dele o certificado e o caminhão.
	Quem acabou de entrar ainda não tem papel nenhum e vê o que falta."""
	pessoa, ativo = logada(), papel_ativo.atual()
	papeis = [ativo] if ativo else papel_ativo.papeis(pessoa)
	if papeis:
		return any(p.get("caminhoneiro") or p.get("empresa") for p in papeis)
	if any(frappe.get_attr(f)(pessoa) for f in frappe.get_hooks("rota_nao_emite")):
		return False
	return not frappe.db.exists(contador.ACESSO, {"pessoa": pessoa, "situacao": "Ativo"})


def _tem_viagens(da_equipe):
	"""O motorista da frota tem a tela Suas viagens. Quem é da equipe já vê essas Notas em Notas: para ele, só quando há viagem dele."""
	cadastros = [m.name for m in empresa.onde_dirige(logada())]
	if not (cadastros and da_equipe):
		return bool(cadastros)
	antes_de_sair = ("Rascunho", "Pronta para emitir", "Rejeitada")
	return bool(frappe.db.exists("Nota", {"motorista": ["in", cadastros], "situacao": ["not in", antes_de_sair]}))


def _meu_emitente(caminhoneiro):
	if caminhoneiro.get("caminho") == adaptadores.CNTA:
		return frappe.db.get_value("Emitente", {"cpf": caminhoneiro["cpf"]})
	meu = certificado.meu_emitente()
	return meu and meu.name


def _do_emitente(emitente, resposta):
	"""O que falta no Emitente. Preenche `emitente`, `certificado` e `liberacao` da resposta."""
	via = caminho.do(emitente.name)
	em_dia = not _recusa(via.conferir)
	resposta["emitente"] = {"cnpj": emitente.cnpj, "razao_social": emitente.razao_social}
	if emitente.certificado:
		c = frappe.db.get_value("Certificado", emitente.certificado, ["situacao", "validade"], as_dict=True)
		venceu = c.situacao == "Ativo" and not em_dia  # a conferência diária ainda não passou por ele
		resposta["certificado"] = {"situacao": "Vencido" if venceu else c.situacao, "validade": c.validade, "em_dia": em_dia}
	if em_dia and not via.paa:  # o credenciamento no estado é só do CNPJ
		do_estado = liberacao.estado(emitente)
		resposta["liberacao"] = {c: do_estado[c] for c in ("situacao", "uf", "liberado")}
	perguntas = (
		("vinculo" if via.paa else "certificado", not em_dia),
		("suspensao", _recusa(suspensao.exigir_ativo, emitente.name)),
		("plano", _recusa(plano.exigir_em_dia, emitente.name)),
		("emitente", not via.cadastro_completo()),
		("estado", resposta["liberacao"] and not resposta["liberacao"]["liberado"]),
	)
	return [codigo for codigo, falta in perguntas if falta]


def _recusa(regra, *args):
	"""A regra que responde com frappe.throw, perguntada sem mostrar a recusa na tela."""
	try:
		regra(*args)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return True
	return False
