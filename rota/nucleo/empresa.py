"""Empresa: cadastro pelo A1, equipe do escritório e frota (#87).

O A1 da Empresa é enviado pelo fluxo de sempre (`certificado.enviar`), pela pessoa cujo CPF responde pelo
certificado; ela cadastra a Empresa e vira o primeiro Gestor. Os outros (sócio com outro CPF, escritório)
entram convidados: o Gestor convida pelo CPF e pelo e-mail, a pessoa entra com o código do login e aceita com o
código do convite, que só vai a esse e-mail, e o aparelho dela fica registrado no aceite.

Isolamento (ADR 0004): quem está na equipe tem o papel "Equipe da Empresa" e a User Permission estrita na
Empresa; a Nota da Empresa só abre para ela. Uma pessoa não é Caminhoneiro e equipe ao mesmo tempo: com a
permissão estrita, a Nota de um lado ficaria sem a chave do outro e nenhuma abriria.

A API é a única porta: a Empresa é sempre a da sessão; nada recebe o nome de uma Empresa de outro.
"""

import time

import frappe
from frappe import _
from frappe.utils import now_datetime, sbool, validate_email_address

from rota.nucleo import aparelho, auditoria, avisos, certificado, consulta, correio, entrar, modelos_de_email, papel_ativo, produtor
from rota.nucleo import papel as papel_
from rota.nucleo.doctype.apolice import apolice
from rota.nucleo.doctype.motorista.motorista import ATIVO, CONVIDADO, SEM_ACESSO
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada, logada
from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc
from rota.nucleo.doctype.veiculo.veiculo import CAMPOS_VEICULO, CONTA, gravar_veiculo
from rota.nucleo.documentos import exigir_cpf, so_digitos

PAPEL = "Equipe da Empresa"
CAMPOS_EMPRESA = ("rntrc", "entidade_origem", *CONTA, *apolice.CAMPOS)  # a apólice fica no DocType Apolice (#85); a API não mudou
CAMPOS_MOTORISTA = ("nome", "cpf", "celular", "email")
# O nome no certificado que só uma sociedade tem. "SA" sem barra fica de fora: é também sobrenome.
ESPERAS = (0, 3, 6)  # segundos antes de cada pergunta à Receita, quando a pessoa acabou de enviar o certificado
SEM_EMPRESA = "Você não está na equipe de nenhuma Empresa."
CNPJ_DO_CAMINHONEIRO = "Este certificado é o do seu cadastro de caminhoneiro. Para a Empresa, envie o do CNPJ dela em Cadastrar outra Empresa."
SO_GESTOR = "Só o Gestor da Empresa faz isso."
NAO_EMITE = "Você não tem permissão para emitir por esta Empresa. Peça ao Gestor."
# Ninguém é Caminhoneiro e Gestor ou Operador na primeira versão (#87); cada um lê a recusa do seu lado. Dirigir pela frota pode.
OS_DOIS = (
	"Nesta primeira versão do app, a mesma pessoa não pode ser caminhoneiro "
	"e estar na equipe de uma Empresa."
)
JA_E_CAMINHONEIRO = "Você já tem cadastro de caminhoneiro. " + OS_DOIS
JA_NA_EQUIPE = (
	"Você está na equipe de uma Empresa. " + OS_DOIS
	+ " Para se cadastrar como caminhoneiro, um Gestor da Empresa precisa tirar você da equipe antes."
)
PRODUTOR_NA_EQUIPE = (
	"Você está na equipe de uma Empresa, e nesta primeira versão do app cada conta tem um papel só. Para contratar com o "
	"seu CPF, um Gestor da Empresa precisa tirar você da equipe antes."
)
EM_OUTRA = (
	"Você já está na equipe de outra Empresa, e o app trabalha com uma por pessoa. Antes, outro Gestor de lá precisa "
	"tirar você da equipe. Se só você é Gestor, primeiro faça outra pessoa Gestor."
)

TIRADO_DA_EQUIPE = "Um Gestor tirou você da equipe desta Empresa. Peça a ele um convite novo, ou envie de novo o certificado A1 dela."


class FaltaTerminar(frappe.ValidationError):
	"""Um `rota_virou_empresa` recusa a mudança pelo que só a pessoa pode terminar. Na mudança sozinha, a frase vira aviso."""


def papel():
	"""Papel da equipe, sem acesso ao Desk. Roda no install e no migrate (o sync da Nota pode criá-lo antes)."""
	papel_.garantir(PAPEL, desk_access=0)


# --- cadastro ---


@frappe.whitelist(methods=["POST"])
def criar():
	"""Cadastra a Empresa do A1 que a pessoa logada já enviou (tela Documentos). O CNPJ e a razão social
	vêm do certificado. Se a Empresa já existe (o CNPJ passou para esta conta com um A1 válido), a pessoa
	volta a ser Gestor dela. O A1 enviado antes de um Gestor a tirar da equipe não vale para voltar.
	Quem era Caminhoneiro leva tudo para a Empresa (`_trazer_o_caminhoneiro`), na mesma transação.
	"""
	_criar(exigir_logada("cpf"), certificado.meu_emitente())
	return minha()


def perguntar_a_receita(emitente):
	"""O cadastro público do CNPJ, com o que ele diz do MEI guardado no Emitente. Na primeira vez insiste, porque a tela espera."""
	achado = {}
	for espera in (0,) if emitente.mei_buscado_em else ESPERAS:
		time.sleep(espera)
		if achado := consulta.da_empresa(emitente.cnpj, certificado.ambiente_do(emitente.name)):
			break
	mei = achado.get("mei") or (achado and "Não consta") or emitente.mei or None
	emitente.db_set({"mei": mei, "mei_buscado_em": now_datetime()}, update_modified=False)
	return achado


def falta_decidir(emitente):
	"""O CNPJ ainda pode virar Empresa: a Receita não disse que é MEI, ou quem saiu da equipe mandou de novo o certificado dela."""
	if not (emitente.cnpj and emitente.certificado):
		return False
	if not (dona := frappe.db.get_value("Empresa", {"emitente": emitente.name})):
		return emitente.mei != "Sim"
	antes = frappe.db.get_value("Membro da Empresa", {"empresa": dona, "pessoa": emitente.pessoa}, ["situacao", "removido_em"], as_dict=True)
	if not antes or antes.situacao != "Removido":
		return not antes
	return frappe.db.get_value("Certificado", emitente.certificado, "creation") > antes.removido_em


def decidindo(emitente):
	"""A tela espera a resposta: só na primeira pergunta, ou enquanto quem voltou à Empresa não entra."""
	return falta_decidir(emitente) and (not emitente.mei_buscado_em or bool(frappe.db.exists("Empresa", {"emitente": emitente.name})))


def decidir(emitente):
	"""O CNPJ que não é de MEI já nasce Empresa, sem pergunta. Sem resposta da Receita, vale o nome no certificado; sem ele, segue
	como MEI até ela responder. Uma Nota saindo agora adia a mudança (`rota.emissor.liberacao.contas_a_decidir`), e o que a
	pessoa tem de terminar antes também: disso ela recebe um aviso, um só, por mais vezes que o job tente."""
	nao_e_mei = emitente.mei == "Não" or (emitente.mei != "Sim" and consulta.E_EMPRESA.search((emitente.razao_social or "").upper()))
	if not falta_decidir(emitente) or not (nao_e_mei or frappe.db.exists("Empresa", {"emitente": emitente.name})):
		return
	frappe.db.savepoint("decidir")
	try:
		_criar(frappe.db.get_value("Pessoa", emitente.pessoa, ["name", "cpf"], as_dict=True), emitente)
	except (frappe.ValidationError, frappe.PermissionError) as motivo:
		frappe.db.rollback(save_point="decidir")
		frappe.clear_last_message()
		if isinstance(motivo, FaltaTerminar):
			avisos.avisar([emitente.pessoa], "frete", f"virar-empresa:{emitente.name}", _("A mudança para Empresa está esperando"), _(
				"O seu certificado é de uma Empresa, e a sua conta vai passar para ela. {0} Depois disso, a mudança acontece sozinha."
			).format(str(motivo)), tela="frete")  # fmt: skip


def _criar(pessoa, emitente):
	enviado = emitente and emitente.certificado and frappe.db.get_value("Certificado", emitente.certificado, ["situacao", "creation"], as_dict=True)
	if not enviado or enviado.situacao != "Ativo":
		frappe.throw(_("Envie primeiro o certificado A1 da Empresa, em Certificado."))
	caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa.name}, for_update=True)  # dois toques: o segundo espera
	nome = frappe.db.get_value("Empresa", {"emitente": emitente.name})
	if caminhoneiro and papel_ativo.ligado():  # com os vários papéis (#122), os dois cadastros convivem, cada um com o seu CNPJ
		if not nome:
			frappe.throw(_(CNPJ_DO_CAMINHONEIRO))
		caminhoneiro = None
	_so_uma_equipe(pessoa.name, nome)
	antes = nome and _membro_por_cpf(nome, pessoa.cpf)
	if antes and antes.situacao == "Removido" and enviado.creation <= antes.removido_em:
		frappe.throw(_(TIRADO_DA_EQUIPE))
	dele = frappe.db.get_value("Caminhoneiro", caminhoneiro or "", ["rntrc", "rntrc_do_cnpj"], as_dict=True) or {}
	rntrc = (  # o dele pode ser o do CPF: a tabela da ANTT diz o do CNPJ
		(nome and frappe.db.get_value("Empresa", nome, "rntrc"))
		or tabela_do_rntrc.do_cnpj(emitente.cnpj) or (None if dele.get("rntrc_do_cnpj") == "Não" else dele.get("rntrc"))
	)
	criada = cadastrar(emitente, pessoa, cnpj=emitente.cnpj, rntrc=rntrc)
	if caminhoneiro:
		_trazer_o_caminhoneiro(frappe.get_doc("Caminhoneiro", caminhoneiro), criada)
	elif not nome and (dono := certificado.responsavel(emitente.certificado)):  # quem é dono e dirige não se cadastra de novo
		na_frota(criada, pessoa.cpf, dono, pessoa=pessoa.name)


def do_produtor(pessoa, titular):
	"""O Emitente do produtor rural (#123) para o e-CPF que ele enviou; na primeira vez, cadastra a Empresa dele, com o
	CPF no lugar do CNPJ. O Emitente fica sem documento: com `cpf` ele seria o do autônomo, que emite pelo PAA."""
	if nome := produtor.empresa_do_cpf(pessoa.cpf):
		return frappe.get_doc("Emitente", frappe.db.get_value("Empresa", nome, "emitente"))
	if frappe.db.exists("Caminhoneiro", {"pessoa": pessoa.name}):  # o produtor segue com um papel só, mesmo com a chave dos vários papéis (#122)
		frappe.throw(_(JA_E_CAMINHONEIRO))
	if frappe.db.exists("Membro da Empresa", {"pessoa": pessoa.name, "situacao": "Ativo"}):
		frappe.throw(_(PRODUTOR_NA_EQUIPE))
	seus = certificado.emitentes_da_pessoa(pessoa.name)
	if frappe.db.exists("Certificado", {"emitente": ["in", [*seus, ""]], "situacao": "Ativo"}):
		frappe.throw(_("Esta conta já tem o certificado de um CNPJ. Para entrar com o seu CPF, remova antes o do CNPJ."))
	emitente = frappe.new_doc("Emitente").update({"pessoa": pessoa.name, "razao_social": titular})
	emitente.insert(ignore_permissions=True)
	cadastrar(emitente, pessoa, cpf=pessoa.cpf)
	return emitente


def cadastrar(emitente, pessoa, **documento):
	nome = frappe.db.get_value("Empresa", {"emitente": emitente.name})
	empresa = frappe.get_doc("Empresa", nome) if nome else frappe.new_doc("Empresa")
	empresa.update({"emitente": emitente.name, "razao_social": emitente.razao_social, **documento})
	empresa.save(ignore_permissions=True)
	if not nome:
		auditoria.registrar("Empresa cadastrada", mudanca={"cnpj": empresa.cnpj}, documento=empresa, cpf=empresa.cpf)
	membro = _membro_por_cpf(empresa.name, pessoa.cpf) or frappe.new_doc("Membro da Empresa")
	membro.update({"empresa": empresa.name, "cpf": pessoa.cpf, "papel": "Gestor", "pode_emitir": int(not empresa.cpf)})
	_ativar(membro, pessoa)
	return empresa.name


def _trazer_o_caminhoneiro(caminhoneiro, empresa):
	"""O caminhão, os reboques, o seguro e as Notas passam à Empresa, e ele entra como motorista dela. O certificado, a numeração
	e o plano são do Emitente, e o aparelho é da Pessoa: não mudam. O registro dele fica: as Notas antigas de outro CNPJ, do CPF
	ou preparadas por outra Empresa seguem no nome dele."""
	veiculos = frappe.get_all("Veiculo", {"caminhoneiro": caminhoneiro.name}, ["name", "placa"])
	motoristas = frappe.get_all("Motorista", {"caminhoneiro": caminhoneiro.name}, ["name", "cpf"])  # quem dirige os caminhões dele (#112)
	apolice_ = apolice.da("caminhoneiro", caminhoneiro.name)
	if not (veiculos or motoristas or apolice_ or frappe.db.exists("Nota", {"caminhoneiro": caminhoneiro.name, "empresa": ["is", "not set"]})):
		if frappe.db.exists("Motorista", {"empresa": empresa, "pessoa": caminhoneiro.pessoa}):
			return  # já tinha passado
	motorista = na_frota(empresa, caminhoneiro.cpf, caminhoneiro.nome, caminhoneiro.celular, caminhoneiro.pessoa)
	for m in motoristas:
		if not frappe.db.exists("Motorista", {"empresa": empresa, "cpf": m.cpf}):
			frappe.db.set_value("Motorista", m.name, {"caminhoneiro": None, "empresa": empresa})
	da_empresa = frappe.get_all("Veiculo", {"empresa": empresa}, pluck="placa")
	levados = [v for v in veiculos if v.placa not in da_empresa]  # a placa que a Empresa já tem não entra duas vezes
	for v in levados:
		frappe.db.set_value("Veiculo", v.name, {"caminhoneiro": None, "empresa": empresa})
	if apolice_ and not apolice.da("empresa", empresa):
		frappe.db.set_value("Apolice", apolice_.name, {"caminhoneiro": None, "empresa": empresa})
	# O aceite do WhatsApp era do cadastro que ele deixa de editar: sem onde trocar o número, o código volta a ir por e-mail.
	frappe.db.set_value("Caminhoneiro", caminhoneiro.name, "whatsapp_aceito", 0)
	dona = frappe.get_doc("Empresa", empresa)
	if not (dona.pix or dona.banco):
		dona.update({c: caminhoneiro.get(c) for c in CONTA})
		dona.save(ignore_permissions=True)
	for funcao in frappe.get_hooks("rota_virou_empresa"):  # o Emissor leva as Notas, ou recusa no meio de uma emissão
		frappe.get_attr(funcao)(caminhoneiro.name, empresa, motorista)
	auditoria.registrar(
		"Caminhoneiro virou Empresa", mudanca={"empresa": empresa, "placas": [v.placa for v in levados]}, documento=caminhoneiro
	)


def na_frota(empresa, cpf, nome, celular=None, pessoa=None):
	"""O Motorista deste CPF na Empresa, criado se faltar. Com `pessoa`, o dono ou o Gestor que também dirige: vê as viagens sem convite."""
	existente = frappe.db.get_value("Motorista", {"empresa": empresa, "cpf": cpf})
	if existente and not pessoa:
		return existente
	doc = frappe.get_doc("Motorista", existente) if existente else frappe.new_doc("Motorista")
	doc.update({"empresa": empresa, "cpf": cpf, "nome": doc.nome or nome, "celular": doc.celular or celular})
	if pessoa:
		doc.update({"pessoa": pessoa, "acesso": "Ativo", "email": doc.email or frappe.db.get_value("Pessoa", pessoa, "email")})
	doc.save(ignore_permissions=True)
	auditoria.registrar("Motorista salvo", documento=doc)
	return doc.name


@frappe.whitelist(methods=["POST"])
def eu_dirijo():
	"""O Gestor que também dirige entra nos motoristas com um toque: o CPF é o da conta, e o nome, o do certificado que ele enviou."""
	pessoa, empresa = exigir_logada("cpf"), _gestor().empresa
	emitente = certificado.meu_emitente()
	nome = emitente and certificado.responsavel(emitente.certificado)
	if not nome:
		frappe.throw(_("Não achamos o seu nome no certificado. Toque em Adicionar motorista e informe o seu nome e o seu CPF."))
	na_frota(empresa, pessoa.cpf, nome, pessoa=pessoa.name)
	return minha()


@frappe.whitelist(methods=["GET"])
def minha():
	"""A Empresa da sessão, com a frota; o Gestor vê também a equipe e os aparelhos."""
	membro = _meu_membro(obrigatorio=False)
	if not membro:
		return {"empresa": None, "convites": convites(), "produtor_rural": produtor.ligado()}
	empresa = frappe.get_doc("Empresa", membro.empresa)
	resposta = {
		"empresa": {
			**{c: empresa.get(c) for c in ("name", "cnpj", "cpf", "razao_social", "rntrc", *CONTA)},
			**{c: (apolice.da("empresa", empresa.name) or {}).get(c) for c in apolice.CAMPOS},
			**frappe.db.get_value("Emitente", empresa.emitente, ["regime", "inscricao_estadual", *certificado.ENDERECO, *certificado.CAMPOS_SIMPLES], as_dict=True),
		},
		"eu": {
			"membro": membro.name, "papel": membro.papel, "pode_emitir": membro.pode_emitir,
			"dirige": bool(frappe.db.exists("Motorista", {"empresa": empresa.name, "pessoa": membro.pessoa})),
		},
		"aviso": produtor.impedimento(empresa.name),  # o produtor rural com a chave desligada (#123)
		"veiculos": frappe.get_all(
			"Veiculo", {"empresa": empresa.name}, ["name", *CAMPOS_VEICULO], order_by="creation"
		),
		"motoristas": frappe.get_all(
			"Motorista", {"empresa": empresa.name}, ["name", *CAMPOS_MOTORISTA, "acesso"], order_by="nome"
		),
		"convites": convites(),
		"aviso_rntrc": tabela_do_rntrc.parado(empresa.rntrc),
	}
	if membro.papel == "Gestor":
		resposta["empresa"]["entidade_origem"] = empresa.entidade_origem
		a1 = frappe.db.get_value("Emitente", empresa.emitente, "certificado")
		resposta["certificado_validade"] = a1 and frappe.db.get_value("Certificado", a1, "validade")
		equipe = frappe.get_all(
			"Membro da Empresa",
			{"empresa": empresa.name, "situacao": ["!=", "Removido"]},
			["name", "cpf", "email", "pessoa", "papel", "pode_emitir", "situacao"],
			order_by="creation",
		)
		pessoas = [m.pessoa for m in equipe if m.pessoa]
		resposta["equipe"] = [{c: m[c] for c in m if c != "pessoa"} for m in equipe]
		resposta["aparelhos"] = [
			{"name": a.name, "cpf": next(m.cpf for m in equipe if m.pessoa == a.pessoa), "app": a.app, "descricao": a.descricao,
			 "registrado_em": a.registrado_em}
			for a in frappe.get_all(
				"Aparelho", {"pessoa": ["in", pessoas], "situacao": "Ativo"},
				["name", "pessoa", "app", "descricao", "registrado_em"],
				order_by="creation",
			)
		]  # fmt: skip
	return resposta


@frappe.whitelist(methods=["POST"])
def salvar(**campos):
	"""RNTRC, onde recebe o frete e apólice do seguro da carga, que a Nota da Empresa usa, e a Entidade de origem (#118)."""
	empresa = frappe.get_doc("Empresa", _gestor().empresa)
	produtor.so_contrata(empresa.name)
	atual = apolice.da("empresa", empresa.name) or {}
	antes = {**atual, **{c: empresa.get(c) for c in ("rntrc", "entidade_origem", *CONTA)}}
	mudou = [c for c in CAMPOS_EMPRESA if c in campos and campos[c] != antes.get(c)]
	if do_cadastro := {c: campos[c] or None for c in ("rntrc", "entidade_origem", *CONTA) if c in campos}:
		empresa.update(do_cadastro)
		empresa.save(ignore_permissions=True)
	da_apolice = {c: campos[c] for c in apolice.CAMPOS if c in campos}
	if any(da_apolice.values()):
		apolice.salvar("empresa", empresa.name, da_apolice)
	elif da_apolice and atual:  # os três vazios: a Empresa tirou a apólice
		frappe.delete_doc("Apolice", atual.name, force=True, ignore_permissions=True, delete_permanently=True)
	auditoria.registrar("Empresa salva", mudanca={"campos": mudou}, documento=empresa)
	return minha()


# --- equipe ---


@frappe.whitelist(methods=["POST"])
def convidar(cpf: str, email: str | None = None, papel: str = "Operador", pode_emitir: bool = 0):
	"""Convida pelo CPF. O convite, com o código que `aceitar` pede, vai sempre ao e-mail digitado aqui: o da conta pode ser
	de quem registrou o CPF antes do dono. O Gestor não fica sabendo se o CPF tem conta nem se é de caminhoneiro: a
	regra vai no e-mail de todo convite, e a recusa só aparece para a própria pessoa, em `aceitar`."""
	gestor = _gestor()
	produtor.so_contrata(gestor.empresa)
	cpf = exigir_cpf(cpf)
	if papel not in ("Gestor", "Operador"):
		frappe.throw(_("Escolha Gestor ou Operador."))
	membro = _membro_por_cpf(gestor.empresa, cpf)
	if membro and membro.situacao != "Removido":
		frappe.throw(_("Este CPF já está na equipe."))
	if not email:  # sempre, para a recusa não dizer se o CPF tem conta
		frappe.throw(_("Informe o e-mail de quem você convida."))
	email = validate_email_address(email.strip().lower(), throw=True)
	membro = membro or frappe.new_doc("Membro da Empresa")
	membro.update(
		{"empresa": gestor.empresa, "cpf": cpf, "email": email, "papel": papel,
		 "pode_emitir": int(sbool(pode_emitir)), "situacao": "Convidado", "pessoa": None, "removido_em": None}
	)  # fmt: skip
	membro.save(ignore_permissions=True)
	razao = frappe.db.get_value("Empresa", gestor.empresa, "razao_social")
	codigo = entrar.codigo_do_convite(cpf, email, membro.name)
	dados = {"empresa": razao, "regra": "" if papel_ativo.ligado() else _(OS_DOIS), "codigo": codigo, "dias": entrar.DIAS_DO_CONVITE}
	correio.enviar(email, modelos_de_email.CONVITE, dados)
	auditoria.registrar(
		"Pessoa convidada para a equipe", mudanca={"papel": papel, "pode_emitir": membro.pode_emitir}, documento=membro
	)
	return minha()


@frappe.whitelist(methods=["GET"])
def convites():
	"""Convites esperando a pessoa logada (pelo CPF dela): para a equipe e para dirigir."""
	pessoa = exigir_logada("cpf", "email")
	cpf = pessoa.cpf
	equipe = frappe.get_all("Membro da Empresa", {"cpf": cpf, "situacao": "Convidado"}, ["name", "empresa", "papel", "email"])
	# O convite do Frete é um link, sem código para digitar aqui (rota/nucleo/motorista.py).
	dirigir = frappe.get_all("Motorista", {"cpf": cpf, "acesso": CONVIDADO, "convite": ["is", "not set"]}, ["name", "empresa", "email"])
	return [
		{"name": m.name, "empresa": frappe.db.get_value("Empresa", m.empresa, "razao_social"), "papel": m.get("papel") or "Motorista",
		 "pede_codigo": not pessoa.email or m.email != pessoa.email}
		for m in equipe + dirigir
	]


@frappe.whitelist(methods=["POST"])
def aceitar(membro: str, codigo: str, chave_aparelho: str, pin_secret: str | None = None):
	"""A pessoa entrou com o código do login e aceita o convite: este aparelho passa a ser o que emite por ela (#63).
	`codigo`: o que o convite levou ao e-mail digitado pelo Gestor. Vazio só quando esse e-mail é o do login, que ela já provou
	neste aparelho; com outro e-mail, é a única prova de que a conta com este CPF é de quem o Gestor convidou.
	`pin_secret`: o PIN dela, se ligou a proteção em Eu."""
	frappe.local.form_dict.pop("pin_secret", None)
	pessoa = exigir_logada("cpf", "email")
	convite = frappe.db.get_value("Membro da Empresa", membro, ["cpf", "situacao", "empresa"], as_dict=True)
	dirigir = not convite and frappe.db.get_value("Motorista", membro, ["cpf", "acesso as situacao", "empresa"], as_dict=True)
	convite = convite or dirigir
	if not convite or convite.cpf != pessoa.cpf or convite.situacao != "Convidado":
		frappe.throw(_("Convite não encontrado."), frappe.DoesNotExistError)
	if not dirigir:  # dirigir pela frota não dá papel nem acesso ao escritório: a conta de caminhoneiro serve
		_nao_e_caminhoneiro(pessoa.name)
		produtor.recusar(pessoa.cpf)
		_so_uma_equipe(pessoa.name, convite.empresa)
	aparelho.conferir_chave(chave_aparelho)
	if not aparelho.tem_pin(pessoa.name):
		aparelho.exigir_entrada_recente(pessoa.name, chave_aparelho)
	elif recusa := aparelho.pin_errado(pessoa.name, pin_secret):  # só o e-mail não registra aparelho
		return recusa
	_pedido, recusa = entrar.usar_codigo(
		pessoa.cpf, codigo, {"prova": entrar.CONVITE, "convite": membro}, membro, ja_provou=pessoa.email
	)
	if recusa:
		return recusa
	if dirigir:  # sem papel nem User Permission: só as portas de rota.emissor.viagens abrem para ele
		motorista = frappe.get_doc("Motorista", membro)
		motorista.update({**SEM_ACESSO, "acesso": ATIVO, "pessoa": pessoa.name, "aceito_em": now_datetime(), "convites_enviados": 0})
		motorista.save(ignore_permissions=True)
		auditoria.registrar("Motorista entrou no app", documento=motorista)
		papel_ativo.entrar(pessoa.name, "motorista")
	else:
		_ativar(frappe.get_doc("Membro da Empresa", membro), pessoa)
	aparelho.registrar(pessoa.name, chave_aparelho, aparelho.CONVITE)
	return minha()


@frappe.whitelist(methods=["POST"])
def mudar(membro: str, papel: str | None = None, pode_emitir: bool | None = None):
	"""O Gestor marca quem pode emitir e quem é Gestor."""
	membro = _da_equipe(membro)
	if papel is not None:
		if papel not in ("Gestor", "Operador"):
			frappe.throw(_("Escolha Gestor ou Operador."))
		membro.papel = papel
	if pode_emitir is not None:
		membro.pode_emitir = int(sbool(pode_emitir))
	membro.save(ignore_permissions=True)
	if membro.papel != "Gestor":
		assumir_o_cnpj(membro)
	auditoria.registrar(
		"Permissão na equipe mudou", mudanca={"papel": membro.papel, "pode_emitir": membro.pode_emitir}, documento=membro
	)
	return minha()


@frappe.whitelist(methods=["POST"])
def remover(membro: str):
	"""Tira a pessoa da equipe: na próxima requisição ela já não abre nada da Empresa, e ela para de emitir e sai
	dos dois apps e do navegador."""
	membro = _da_equipe(membro)
	membro.update({"situacao": "Removido", "removido_em": now_datetime()})
	membro.save(ignore_permissions=True)
	assumir_o_cnpj(membro)
	if membro.pessoa:
		papel_ativo.aplicar(membro.pessoa)
		if not papel_ativo.ligado() or not papel_ativo.papeis(membro.pessoa):  # com outro papel, o aparelho segue nele (#122)
			aparelho.bloquear(membro.pessoa)
	auditoria.registrar("Pessoa removida da equipe", documento=membro)
	return minha()


@frappe.whitelist(methods=["POST"])
def remover_aparelho(nome: str):
	"""Perda ou roubo, pelo Gestor: a pessoa da equipe dona do aparelho para de emitir e sai dos dois apps. Para
	emitir de novo, ela entra e registra o aparelho com o código e o PIN."""
	gestor = _gestor()
	pessoa = frappe.db.get_value("Aparelho", nome, "pessoa")
	if not (pessoa and frappe.db.exists("Membro da Empresa", {"empresa": gestor.empresa, "pessoa": pessoa, "situacao": "Ativo"})):
		frappe.throw(_("Aparelho não encontrado."), frappe.DoesNotExistError)
	aparelho.bloquear(pessoa)
	auditoria.registrar("Aparelho removido pelo Gestor", documento=frappe.get_doc("Aparelho", nome))
	return minha()


# --- frota ---


@frappe.whitelist(methods=["POST"])
def salvar_veiculo(nome: str | None = None, **campos):
	empresa = _gestor().empresa
	produtor.so_contrata(empresa)
	veiculo = _da_frota("Veiculo", nome, empresa) if nome else frappe.new_doc("Veiculo")
	veiculo.empresa = empresa
	gravar_veiculo(veiculo, campos)
	return minha()


@frappe.whitelist(methods=["POST"])
def salvar_motorista(motorista: str | None = None, **campos):
	empresa = _gestor().empresa
	produtor.so_contrata(empresa)
	doc = _da_frota("Motorista", motorista, empresa) if motorista else frappe.new_doc("Motorista")
	doc.empresa = empresa
	antes = doc.cpf
	doc.editar({c: campos[c] for c in CAMPOS_MOTORISTA if c in campos})
	if so_digitos(doc.cpf) != antes:
		_sem_a_marca(doc)
	doc.save(ignore_permissions=True)
	auditoria.registrar("Motorista salvo", documento=doc)
	return minha()


@frappe.whitelist(methods=["POST"])
def convidar_motorista(motorista: str, email: str | None = None):
	"""O Gestor deixa o motorista da frota ver no app as viagens que dirige. O código vai ao e-mail dele e vale como o do
	convite da equipe. Convidar de novo manda outro código."""
	doc = _da_frota("Motorista", motorista, _gestor().empresa)
	if doc.acesso == ATIVO:
		frappe.throw(_("Este motorista já entra no app."))
	doc.email = doc.email if email is None else email  # apagado na tela não vale o antigo
	if not doc.email:
		frappe.throw(_("Informe o e-mail do motorista."))
	doc.update({**SEM_ACESSO, "acesso": CONVIDADO})  # o link do Frete, se havia um, deixa de valer
	doc.save(ignore_permissions=True)
	dados = {
		"empresa": frappe.db.get_value("Empresa", doc.empresa, "razao_social"), "motorista": doc.nome,
		"codigo": entrar.codigo_do_convite(doc.cpf, doc.email, doc.name), "dias": entrar.DIAS_DO_CONVITE,
	}  # fmt: skip
	correio.enviar(doc.email, modelos_de_email.CONVITE_DO_MOTORISTA, dados)
	auditoria.registrar("Motorista convidado para o app", documento=doc)
	return minha()


@frappe.whitelist(methods=["POST"])
def tirar_acesso(motorista: str):
	"""Na próxima requisição ele já não vê nada, nem as viagens antigas. O cadastro da frota e as Notas ficam como estão."""
	doc = _da_frota("Motorista", motorista, _gestor().empresa)
	sem_acesso(doc)
	return minha()


def _sem_a_marca(doc):
	"""A marca de empregado só sai pela tela do Frete, que pede a confirmação e a registra (rota/nucleo/motorista.py)."""
	if doc.get("empregado"):
		frappe.throw(_("{0} está marcado como empregado. Para trocar o CPF ou remover, abra Meus motoristas, no Frete.").format(doc.nome))


@frappe.whitelist(methods=["POST"])
def remover_da_frota(doctype: str, nome: str):
	acao = {"Veiculo": "Veículo removido da frota", "Motorista": "Motorista removido da frota"}.get(doctype)
	if not acao:
		frappe.throw(_("Escolha um veículo ou um motorista."))
	doc = _da_frota(doctype, nome, _gestor().empresa)
	_sem_a_marca(doc)
	auditoria.apagar(acao, doc)
	return minha()


# --- para o Emissor ---


def sem_acesso(motorista):
	"""Tira o acesso ao app; o cadastro da frota fica com quem tem os caminhões. Recusa com uma Viagem do Frete em andamento."""
	pessoa = motorista.pessoa
	motorista.sair()
	motorista.update(SEM_ACESSO)
	motorista.save(ignore_permissions=True)
	auditoria.registrar("Motorista saiu do app", documento=motorista)
	papel_ativo.aplicar(pessoa)


def minha_empresa(empresa=None):
	"""A Empresa pela qual a pessoa logada trabalha (`empresa`, se ela está em mais de uma), ou None."""
	pessoa = logada()
	filtro = {"pessoa": pessoa or "", "situacao": "Ativo", **papel_ativo.so_a_empresa()}
	nomes = [n for n in frappe.get_all("Membro da Empresa", filtro, pluck="empresa") if n == (empresa or n)]
	if empresa and not nomes:
		frappe.throw(_(SEM_EMPRESA), frappe.PermissionError)
	if len(nomes) > 1:
		frappe.throw(_("Escolha por qual Empresa é a Nota."))
	return nomes[0] if nomes else None


def exigir_emissao(empresa):
	"""Recusa se a pessoa logada não está na equipe com a permissão de emitir."""
	if not pode_emitir(empresa):
		frappe.throw(_(NAO_EMITE), frappe.PermissionError)


def pode_emitir(empresa):
	if papel_ativo.so_a_empresa().get("empresa", empresa) != empresa:
		return False
	return bool(frappe.db.exists("Membro da Empresa", {"empresa": empresa, "pessoa": logada() or "", "situacao": "Ativo", "pode_emitir": 1}))


def onde_dirige(pessoa):
	"""Os cadastros de motorista da `pessoa` com acesso ao app: um por Empresa. Com vários papéis, só no de Motorista."""
	if not pessoa or papel_ativo.fora_de(papel_ativo.MOTORISTA):
		return []
	return frappe.get_all("Motorista", {"pessoa": pessoa, "acesso": ATIVO, "empresa": ["is", "set"]}, ["name", "empresa"])


def gestores(empresa):
	"""(pessoa, email) dos Gestores ativos, para os avisos da viagem."""
	ativos = {"empresa": empresa, "papel": "Gestor", "situacao": "Ativo"}
	pessoas = frappe.get_all("Membro da Empresa", ativos, pluck="pessoa")
	return [frappe._dict(pessoa=p, email=frappe.db.get_value("Pessoa", p, "email")) for p in pessoas]


def nao_e_membro(pessoa):
	"""Para o cadastro do Caminhoneiro: quem está na equipe de uma Empresa não vira Caminhoneiro."""
	produtor.recusar(frappe.db.get_value("Pessoa", pessoa, "cpf"))
	if not papel_ativo.ligado() and frappe.db.exists("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo"}):
		frappe.throw(_(JA_NA_EQUIPE))


# --- apoio ---


def _ativar(membro, pessoa):
	membro.update({"pessoa": pessoa.name, "situacao": "Ativo", "removido_em": None})
	membro.save(ignore_permissions=True)
	papel_ativo.entrar(pessoa.name, f"empresa:{membro.empresa}")
	auditoria.registrar("Entrou na equipe da Empresa", mudanca={"papel": membro.papel}, documento=membro)


def usuario_da_equipe(nome):
	usuario = frappe.get_doc("User", nome)
	usuario.flags.ignore_permissions = True  # quem está na equipe não mexe nos papéis (permlevel 1 do User)
	return usuario


def _nao_e_caminhoneiro(pessoa):
	if not papel_ativo.ligado() and frappe.db.exists("Caminhoneiro", {"pessoa": pessoa}):
		frappe.throw(_(JA_E_CAMINHONEIRO))


def _so_uma_equipe(pessoa, empresa):
	"""Sem os vários papéis, nenhuma tela pergunta por qual Empresa se trabalha: em duas, a Nota e o Plano não abririam."""
	if not papel_ativo.ligado() and frappe.db.exists("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo", "empresa": ["!=", empresa or ""]}):
		frappe.throw(_(EM_OUTRA))


def _meu_membro(obrigatorio=True):
	nome = frappe.db.get_value(
		"Membro da Empresa", {"pessoa": exigir_logada("cpf").name, "situacao": "Ativo", **papel_ativo.so_a_empresa()}, order_by="creation asc"
	)
	if not nome and obrigatorio:
		frappe.throw(_(SEM_EMPRESA), frappe.PermissionError)
	return nome and frappe.get_doc("Membro da Empresa", nome)


def _gestor():
	membro = _meu_membro()
	if membro.papel != "Gestor":
		frappe.throw(_(SO_GESTOR), frappe.PermissionError)
	return membro


def _membro_por_cpf(empresa, cpf):
	nome = frappe.db.get_value("Membro da Empresa", {"empresa": empresa, "cpf": cpf})
	return nome and frappe.get_doc("Membro da Empresa", nome)


def assumir_o_cnpj(membro, pessoa=None):
	"""Quem enviou o A1 e deixou de ser Gestor não responde mais pelo CNPJ: o Emitente passa a quem o tirou, ou a `pessoa`."""
	pessoa = pessoa or logada()
	emitente = frappe.db.get_value("Empresa", membro.empresa, "emitente")
	if membro.pessoa and frappe.db.get_value("Emitente", emitente, "pessoa") == membro.pessoa:
		frappe.db.set_value("Emitente", emitente, "pessoa", pessoa)
		auditoria.registrar("Emitente mudou de conta", mudanca={"de": membro.pessoa, "para": pessoa}, documento=frappe.get_doc("Emitente", emitente))


def _da_equipe(nome):
	gestor = _gestor()
	if frappe.db.get_value("Membro da Empresa", nome, "empresa") != gestor.empresa:
		frappe.throw(_("Pessoa não encontrada na equipe."), frappe.DoesNotExistError)
	if nome == gestor.name:
		frappe.throw(_("Peça a outro Gestor para mudar o seu acesso."))
	return frappe.get_doc("Membro da Empresa", nome)


def _da_frota(doctype, nome, empresa):
	# Da frota de outra Empresa responde como se não existisse.
	if frappe.db.get_value(doctype, nome, "empresa") != empresa:
		frappe.throw(_("Não encontrado na frota."), frappe.DoesNotExistError)
	return frappe.get_doc(doctype, nome)
