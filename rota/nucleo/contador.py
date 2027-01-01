"""Contador convidado (#125): quem o Emitente convida para ver e baixar os documentos fiscais dele, só leitura.

Não é o papel Contador do Desk, que cuida da tabela de ICMS. O convidado entra no app com o CPF dele, como todo
mundo, e não ganha papel (Role) nem User Permission: a API genérica do Frappe não lhe mostra nada. A única porta é
rota.emissor.contador, que a cada pedido confere aqui o Acesso do Contador daquele Emitente. Por isso retirar o
acesso vale no pedido seguinte, na sessão aberta e no app instalado, e uma pessoa pode ser contador de vários
Emitentes e também caminhoneiro ou equipe de uma Empresa.
"""

import hashlib
import secrets

import frappe
from frappe import _
from frappe.utils import get_url, getdate, now_datetime, validate_email_address

from rota.nucleo import auditoria, certificado, correio, modelos_de_email, papel_ativo
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.documentos import exigir_cpf
from rota.nucleo.empresa import SO_GESTOR

ACESSO, CHAVE = "Acesso do Contador", "Chave do Contador"
CABECALHO = "X-Chave-do-Contador"
SEM_EMITENTE = "Só quem emite notas convida contador. Termine antes o cadastro, na tela Documentos."
SEM_ACESSO = "Você não tem acesso aos documentos deste Emitente. Peça um convite a ele."
OUTRO_EMAIL = (
	"Este convite foi para outro e-mail. Peça ao Emitente que convide de novo, com o e-mail que você usa para entrar."
)


# --- o Emitente ---


@frappe.whitelist(methods=["GET"])
def contadores():
	"""Quem a pessoa logada convidou e quem tem acesso aos documentos dos Emitentes dela."""
	return _contadores(_meus_emitentes())


@frappe.whitelist(methods=["POST"])
def convidar(cpf: str, email: str):
	"""Convida pelo CPF, que é o login, e pelo e-mail: só aceita quem entra com os dois."""
	emitentes = _meus_emitentes()
	cpf = exigir_cpf(cpf)
	email = validate_email_address((email or "").strip().lower(), throw=True)
	acesso = frappe.db.get_value(ACESSO, {"emitente": emitentes[0], "cpf": cpf})
	acesso = frappe.get_doc(ACESSO, acesso) if acesso else frappe.new_doc(ACESSO)
	if not acesso.is_new() and acesso.situacao != "Retirado":
		frappe.throw(_("Este CPF já foi convidado."))
	acesso.update(
		{"emitente": emitentes[0], "cpf": cpf, "email": email, "situacao": "Convidado", "pessoa": None,
		 "aceito_em": None, "retirado_em": None}
	)  # fmt: skip
	acesso.save(ignore_permissions=True)
	razao = frappe.db.get_value("Emitente", emitentes[0], "razao_social")
	correio.enviar(
		email, modelos_de_email.AVISO,
		{"assunto": _("{0} convidou você como contador no Nota Fácil Caminhoneiro").format(razao),
		 "texto": _("{0} convidou você para ver e baixar os documentos fiscais dele no Nota Fácil Caminhoneiro. Entre em {1} com o seu CPF e "
		  "este e-mail, toque em Sou contador e aceite o convite.").format(razao, get_url("/emissor/entrar"))},
	)  # fmt: skip
	auditoria.registrar("Contador convidado", documento=acesso)
	return _contadores(emitentes)


@frappe.whitelist(methods=["POST"])
def retirar(acesso: str):
	"""Tira o acesso ou desfaz o convite. As chaves de API caem junto."""
	emitentes = _meus_emitentes()
	if frappe.db.get_value(ACESSO, acesso, "emitente") not in emitentes:
		frappe.throw(_("Contador não encontrado."), frappe.DoesNotExistError)
	_retirar(acesso)
	return _contadores(emitentes)


# --- o contador ---


@frappe.whitelist(methods=["GET"])
def meus():
	"""Os convites para a pessoa logada (pelo CPF) e os Emitentes que ela atende."""
	pessoa = exigir_logada("cpf")
	emitentes = _acessos({"pessoa": pessoa.name, "situacao": "Ativo"})
	for e in emitentes:
		e.chaves = frappe.get_all(
			CHAVE, {"acesso": e.name, "revogada_em": ["is", "not set"]}, ["name", "final", "vence_em"], order_by="creation asc"
		)
	return {"convites": _acessos({"cpf": pessoa.cpf, "situacao": "Convidado"}), "emitentes": emitentes}


@frappe.whitelist(methods=["POST"])
def aceitar(acesso: str):
	pessoa = exigir_logada("cpf", "email")
	doc = frappe.db.exists(ACESSO, {"name": acesso, "cpf": pessoa.cpf, "situacao": "Convidado"}) and frappe.get_doc(ACESSO, acesso)
	if not doc:
		frappe.throw(_("Convite não encontrado."), frappe.DoesNotExistError)
	if doc.email != pessoa.email:  # um CPF cadastrado por outra pessoa não basta para ler os documentos
		frappe.throw(_(OUTRO_EMAIL))
	doc.update({"pessoa": pessoa.name, "situacao": "Ativo", "aceito_em": now_datetime()})
	doc.save(ignore_permissions=True)
	auditoria.registrar("Convite de contador aceito", documento=doc)
	return meus()


@frappe.whitelist(methods=["POST"])
def criar_chave(acesso: str, vence_em: str):
	"""Uma chave de API só de leitura para os documentos daquele Emitente. O valor só aparece nesta resposta."""
	if not frappe.db.exists(ACESSO, {"name": acesso, "pessoa": exigir_logada().name, "situacao": "Ativo"}):
		frappe.throw(_(SEM_ACESSO), frappe.PermissionError)
	vence_em = getdate(vence_em)
	if not vence_em or vence_em < getdate():
		frappe.throw(_("Escolha uma data de fim de hoje em diante."))
	valor_secret = "btc_" + secrets.token_urlsafe(32)
	chave = frappe.get_doc(
		{"doctype": CHAVE, "acesso": acesso, "resumo": _resumo(valor_secret), "final": valor_secret[-4:], "vence_em": vence_em}
	).insert(ignore_permissions=True)
	auditoria.registrar("Chave de contador criada", mudanca={"chave_de_api": chave.name, "vence_em": vence_em}, documento=frappe.get_doc(ACESSO, acesso))
	return {"name": chave.name, "chave": valor_secret, **meus()}


@frappe.whitelist(methods=["POST"])
def revogar_chave(chave: str):
	"""O contador revoga a dele; o Emitente, retirando o acesso, derruba todas."""
	pessoa = exigir_logada().name  # antes de procurar: a recusa de quem não tem cadastro não diz se a chave existe
	acesso = frappe.db.get_value(CHAVE, chave, "acesso")
	if not acesso or frappe.db.get_value(ACESSO, acesso, "pessoa") != pessoa:
		frappe.throw(_("Chave não encontrada."), frappe.DoesNotExistError)
	_revogar({"name": chave})
	return meus()


# --- para a conta e a retomada ---


def ao_excluir_conta(pessoa, emitentes):
	"""Os acessos que a pessoa deu e os que recebeu acabam com a conta dela, sem CPF nem e-mail (#72)."""
	dela = frappe.get_all(
		ACESSO, or_filters={"emitente": ["in", [*emitentes, ""]], "pessoa": pessoa.name, "cpf": pessoa.cpf}, fields=["name", "situacao"]
	)
	for acesso in dela:
		if acesso.situacao != "Retirado":
			_retirar(acesso.name)
		frappe.db.set_value(ACESSO, acesso.name, {"cpf": None, "email": None})


def revogar_chaves(pessoa):
	"""Na retomada da conta: como as sessões, as chaves que o intruso criou deixam de valer."""
	for acesso in frappe.get_all(ACESSO, {"pessoa": pessoa}, pluck="name"):
		_revogar({"acesso": acesso})


# --- para o Emissor ---


def exigir_acesso(emitente=None):
	"""O Acesso ativo de quem pede àquele Emitente, conferido no banco a cada pedido: pela chave de API do
	cabeçalho, que já diz o Emitente, ou pela pessoa logada."""
	if chave_secret := getattr(frappe.local, "request", None) and frappe.get_request_header(CABECALHO):
		return _pela_chave(chave_secret, emitente)
	acesso = emitente and frappe.db.get_value(ACESSO, {"pessoa": exigir_logada().name, "emitente": emitente, "situacao": "Ativo"})
	if not acesso:
		frappe.throw(_(SEM_ACESSO), frappe.PermissionError)
	return frappe.get_doc(ACESSO, acesso)


def _pela_chave(chave_secret, emitente):
	chave = frappe.db.get_value(CHAVE, {"resumo": _resumo(chave_secret)}, ["name", "acesso", "vence_em", "revogada_em"], as_dict=True)
	if not chave or chave.revogada_em or chave.vence_em < getdate():
		frappe.throw(_("Chave de API inválida, vencida ou revogada."), frappe.AuthenticationError)
	acesso = frappe.get_doc(ACESSO, chave.acesso)
	usuario = frappe.db.get_value("Pessoa", acesso.pessoa, "usuario")
	if acesso.situacao != "Ativo" or not frappe.db.get_value("User", usuario, "enabled"):
		frappe.throw(_("Chave de API inválida, vencida ou revogada."), frappe.AuthenticationError)
	if emitente and emitente != acesso.emitente:
		frappe.throw(_(SEM_ACESSO), frappe.PermissionError)
	frappe.set_user(usuario)  # nosemgrep: frappe-setuser  # chave, prazo, acesso e conta conferidos acima; só neste pedido, para a trilha dizer quem leu
	acesso.flags.chave = chave.name
	return acesso


def registrar_leitura(acesso, acao, **mudanca):
	"""A leitura também entra na trilha: o GET, que o Frappe desfaz no fim, aqui grava."""
	if acesso.flags.chave:
		mudanca["chave_de_api"] = acesso.flags.chave
	auditoria.registrar(acao, mudanca=mudanca, documento=acesso)
	frappe.local.flags.commit = True


# --- apoio ---


def _resumo(chave_secret):
	# SHA-256 sem sal basta: a chave é sorteada com 256 bits, não dá para adivinhar.
	return hashlib.sha256(chave_secret.encode()).hexdigest()


def _retirar(acesso):
	frappe.db.set_value(ACESSO, acesso, {"situacao": "Retirado", "retirado_em": now_datetime()})
	_revogar({"acesso": acesso})
	auditoria.registrar("Acesso do contador retirado", documento=frappe.get_doc(ACESSO, acesso))


def _revogar(filtro):
	for chave in frappe.get_all(CHAVE, {**filtro, "revogada_em": ["is", "not set"]}, ["name", "acesso"]):
		frappe.db.set_value(CHAVE, chave.name, "revogada_em", now_datetime())
		auditoria.registrar("Chave de contador revogada", mudanca={"chave_de_api": chave.name}, documento=frappe.get_doc(ACESSO, chave.acesso))


def _meus_emitentes():
	"""Os Emitentes por quem a pessoa logada responde: os da Empresa, só para o Gestor, ou os dela. Nunca vazio."""
	pessoa = exigir_logada("cpf").name
	equipe = frappe.get_all("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo", **papel_ativo.so_a_empresa()}, ["empresa", "papel"], order_by="creation asc")
	if not equipe:
		emitentes = papel_ativo.emitentes(pessoa) if papel_ativo.ligado() else certificado.emitentes_da_pessoa(pessoa)
		if not emitentes:
			frappe.throw(_(SEM_EMITENTE))
		return emitentes
	emitentes = [frappe.db.get_value("Empresa", m.empresa, "emitente") for m in equipe if m.papel == "Gestor"]
	if not emitentes:
		frappe.throw(_(SO_GESTOR), frappe.PermissionError)
	return emitentes


def _contadores(emitentes):
	return _acessos({"emitente": ["in", emitentes], "situacao": ["!=", "Retirado"]}, "cpf", "email", "situacao", "aceito_em")


def _acessos(filtros, *campos):
	acessos = frappe.get_all(ACESSO, filtros, ["name", "emitente", *campos], order_by="creation asc")
	for a in acessos:
		dono = frappe.db.get_value("Emitente", a.emitente, ["razao_social", "cnpj", "cpf"], as_dict=True)
		a.update({"razao_social": dono.razao_social, "documento": dono.cnpj or dono.cpf})
	return acessos
