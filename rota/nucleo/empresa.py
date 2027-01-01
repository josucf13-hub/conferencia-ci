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

import frappe
from frappe import _
from frappe.utils import now_datetime, sbool, validate_email_address

from rota.nucleo import aparelho, auditoria, certificado, correio, entrar, modelos_de_email, papel_ativo, produtor
from rota.nucleo import papel as papel_
from rota.nucleo.doctype.apolice import apolice
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada, logada
from rota.nucleo.doctype.veiculo.veiculo import CAMPOS_VEICULO, gravar_veiculo
from rota.nucleo.documentos import exigir_cpf

PAPEL = "Equipe da Empresa"
CAMPOS_EMPRESA = ("rntrc", "entidade_origem", *apolice.CAMPOS)  # a apólice fica no DocType Apolice (#85); a API não mudou
CAMPOS_MOTORISTA = ("nome", "cpf", "celular", "email")
SEM_EMPRESA = "Você não está na equipe de nenhuma Empresa."
CNPJ_DO_CAMINHONEIRO = "Este certificado é o do seu cadastro de caminhoneiro. Para a Empresa, envie o do CNPJ dela em Cadastrar outra Empresa."
SO_GESTOR = "Só o Gestor da Empresa faz isso."
NAO_EMITE = "Você não tem permissão para emitir por esta Empresa. Peça ao Gestor."
# Ninguém é Caminhoneiro e equipe de Empresa na primeira versão (#87); cada um lê a recusa do seu lado.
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


def papel():
	"""Papel da equipe, sem acesso ao Desk. Roda no install e no migrate (o sync da Nota pode criá-lo antes)."""
	papel_.garantir(PAPEL, desk_access=0)


# --- cadastro ---


@frappe.whitelist(methods=["POST"])
def criar():
	"""Cadastra a Empresa do A1 que a pessoa logada já enviou (tela Documentos). O CNPJ e a razão social
	vêm do certificado. Se a Empresa já existe (o CNPJ passou para esta conta com um A1 válido), a pessoa
	volta a ser Gestor dela.
	"""
	pessoa = exigir_logada("cpf")
	emitente = certificado.meu_emitente()
	situacao = emitente and emitente.certificado and frappe.db.get_value("Certificado", emitente.certificado, "situacao")
	if situacao != "Ativo":
		frappe.throw(_("Envie primeiro o certificado A1 da Empresa, em Certificado."))
	_nao_e_caminhoneiro(pessoa.name)
	if papel_ativo.caminhoneiro():
		frappe.throw(_(CNPJ_DO_CAMINHONEIRO))
	cadastrar(emitente, pessoa, cnpj=emitente.cnpj)
	return minha()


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


@frappe.whitelist(methods=["GET"])
def minha():
	"""A Empresa da sessão, com a frota; o Gestor vê também a equipe e os aparelhos."""
	membro = _meu_membro(obrigatorio=False)
	if not membro:
		return {"empresa": None, "convites": convites(), "produtor_rural": produtor.ligado()}
	empresa = frappe.get_doc("Empresa", membro.empresa)
	resposta = {
		"empresa": {
			**{c: empresa.get(c) for c in ("name", "cnpj", "cpf", "razao_social", "rntrc")},
			**{c: (apolice.da("empresa", empresa.name) or {}).get(c) for c in apolice.CAMPOS},
			**frappe.db.get_value("Emitente", empresa.emitente, ["regime", "inscricao_estadual", "uf", *certificado.CAMPOS_SIMPLES], as_dict=True),
		},
		"eu": {"papel": membro.papel, "pode_emitir": membro.pode_emitir},
		"aviso": produtor.impedimento(empresa.name),  # o produtor rural com a chave desligada (#123)
		"veiculos": frappe.get_all(
			"Veiculo", {"empresa": empresa.name}, ["name", *CAMPOS_VEICULO], order_by="creation"
		),
		"motoristas": frappe.get_all(
			"Motorista", {"empresa": empresa.name}, ["name", *CAMPOS_MOTORISTA], order_by="nome"
		),
		"convites": convites(),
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
	"""RNTRC e apólice do seguro da carga, que a Nota da Empresa usa, e a Entidade de origem (#118)."""
	empresa = frappe.get_doc("Empresa", _gestor().empresa)
	produtor.so_contrata(empresa.name)
	atual = apolice.da("empresa", empresa.name) or {}
	antes = {**atual, "rntrc": empresa.rntrc, "entidade_origem": empresa.entidade_origem}
	mudou = [c for c in CAMPOS_EMPRESA if c in campos and campos[c] != antes.get(c)]
	if do_cadastro := {c: campos[c] or None for c in ("rntrc", "entidade_origem") if c in campos}:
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
	"""Convites esperando a pessoa logada (pelo CPF dela)."""
	return [
		{"name": m.name, "empresa": frappe.db.get_value("Empresa", m.empresa, "razao_social"), "papel": m.papel}
		for m in frappe.get_all(
			"Membro da Empresa", {"cpf": exigir_logada("cpf").cpf, "situacao": "Convidado"}, ["name", "empresa", "papel"]
		)
	]


@frappe.whitelist(methods=["POST"])
def aceitar(membro: str, codigo: str, chave_aparelho: str, pin_secret: str | None = None):
	"""A pessoa entrou com o código do login e aceita com o `codigo` que o convite levou ao e-mail digitado pelo Gestor: este aparelho passa a ser o que emite por ela (#63).
	`pin_secret`: o PIN dela, se ligou a proteção em Eu."""
	frappe.local.form_dict.pop("pin_secret", None)
	pessoa = exigir_logada("cpf")
	convite = frappe.db.get_value("Membro da Empresa", membro, ["cpf", "situacao"], as_dict=True)
	if not convite or convite.cpf != pessoa.cpf or convite.situacao != "Convidado":
		frappe.throw(_("Convite não encontrado."), frappe.DoesNotExistError)
	_nao_e_caminhoneiro(pessoa.name)
	produtor.recusar(pessoa.cpf)
	aparelho.conferir_chave(chave_aparelho)
	if not aparelho.tem_pin(pessoa.name):
		aparelho.exigir_entrada_recente(pessoa.name, chave_aparelho)
	elif recusa := aparelho.pin_errado(pessoa.name, pin_secret):  # só o e-mail não registra aparelho
		return recusa
	_pedido, recusa = entrar.usar_codigo(
		pessoa.cpf, codigo, {"prova": entrar.CONVITE, "convite": membro}, membro
	)
	if recusa:
		return recusa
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
	doc.update({c: campos[c] for c in CAMPOS_MOTORISTA if c in campos})
	doc.save(ignore_permissions=True)
	auditoria.registrar("Motorista salvo", documento=doc)
	return minha()


@frappe.whitelist(methods=["POST"])
def remover_da_frota(doctype: str, nome: str):
	acao = {"Veiculo": "Veículo removido da frota", "Motorista": "Motorista removido da frota"}.get(doctype)
	if not acao:
		frappe.throw(_("Escolha um veículo ou um motorista."))
	doc = _da_frota(doctype, nome, _gestor().empresa)
	auditoria.apagar(acao, doc)
	return minha()


# --- para o Emissor ---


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
