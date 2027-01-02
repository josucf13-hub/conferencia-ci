"""Motorista com login (#112): quem dirige para uma Empresa ou para um Caminhoneiro com 2 ou 3 caminhões.

O convite é um link com código sorteado, que vai para o e-mail do cadastro: vale uma vez, por 3 dias, e só para quem
entra com o CPF cadastrado. Reenviar derruba o anterior. A resposta de quem convida é sempre a mesma lista, então não
diz se aquele CPF já tem conta.

O Motorista não ganha papel (Role) nem User Permission, como o contador convidado (#125): a API genérica não lhe mostra
nada, e ele não emite. O que ele vê da Viagem sai de `rota.frete`, campo a campo. Tirar o acesso vale no pedido seguinte.
Uma pessoa dirige para quantos a convidarem, e pode ser também Caminhoneiro ou equipe de uma Empresa.
"""

import hashlib
import secrets

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, get_datetime, get_url, now_datetime

from rota.nucleo import auditoria, avisos, correio, empresa, modelos_de_email, papel_ativo, produtor
from rota.nucleo.doctype.motorista.motorista import ATIVO, CONVIDADO, SEM_ACESSO
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada, logada
from rota.nucleo.documentos import so_digitos

DOCTYPE = "Motorista"
CAMPOS = (*empresa.CAMPOS_MOTORISTA, "empregado")
HORAS_DO_CONVITE = 72
MINUTOS_ENTRE_CONVITES = 10
MAX_CONVITES = 5  # por e-mail
CONVITE_INVALIDO = "Este convite não vale mais. Peça outro a quem convidou você."
OUTRA_PESSOA = "Este convite é para outra pessoa. Entre com o CPF de quem foi convidado."
UM_CAMINHAO = "Com um caminhão, quem dirige é você. Cadastre o segundo caminhão em Documentos para ter motorista."
NAO_ENCONTRADO = "Motorista não encontrado."
CONFIRME = "Para tirar a marca, confirme que esta pessoa não é mais empregado. Leia o aviso antes de salvar."
MARCA_MUDOU = "Marca de empregado mudou"
SAIU = {"empregado": 0, "confirmou": "não é mais empregado"}


# --- quem tem os caminhões ---


@frappe.whitelist(methods=["GET"])
def da_frota():
	"""Os motoristas de quem está logado, com o convite de cada um."""
	return _lista(_dono())


@frappe.whitelist(methods=["POST"])
def salvar(motorista: str | None = None, nao_e_mais_empregado: bool = False, **campos):
	"""Tirar a marca "empregado" pede a confirmação de que a pessoa não é mais empregada; a auditoria guarda quem e quando.
	Pôr outro CPF no lugar de um empregado tira a marca dele do mesmo jeito."""
	dono = _dono()
	doc = _meu(dono, motorista) if motorista else frappe.new_doc(DOCTYPE)
	doc.update(dono)
	doc.editar({c: campos[c] for c in CAMPOS if c in campos})
	doc.empregado = cint(doc.empregado)
	antes = frappe._dict() if doc.is_new() else frappe.db.get_value(DOCTYPE, doc.name, ["cpf", "empregado"], as_dict=True)
	trocou = bool(antes.cpf) and so_digitos(doc.cpf) != antes.cpf
	saiu = antes.empregado and (trocou or not doc.empregado)
	if saiu and not nao_e_mais_empregado:
		frappe.throw(_(CONFIRME))
	if trocou:
		doc.empregado_desde = now_datetime() if doc.empregado else None
	doc.save(ignore_permissions=True)
	auditoria.registrar("Motorista salvo", documento=doc)
	if saiu:
		auditoria.registrar(MARCA_MUDOU, SAIU, documento=doc, cpf=antes.cpf)
	if doc.empregado and (trocou or not antes.empregado):
		auditoria.registrar(MARCA_MUDOU, {"empregado": 1}, documento=doc)
	return _lista(dono)


@frappe.whitelist(methods=["POST"])
def remover(motorista: str, nao_e_mais_empregado: bool = False):
	"""Tira da frota: ele deixa de ver as Viagens daqui no pedido seguinte. A conta e o aparelho são dele e continuam.
	A marca "empregado" sai junto, e pede a mesma confirmação de `salvar`."""
	dono = _dono()
	doc = _meu(dono, motorista)
	if doc.empregado and not nao_e_mais_empregado:
		frappe.throw(_(CONFIRME))
	doc.sair()  # antes do registro: o gancho grava no meio, e a saída que falhasse deixaria "removido" de quem ficou
	if doc.empregado:
		auditoria.registrar(MARCA_MUDOU, SAIU, documento=doc, cpf=doc.cpf)
	auditoria.apagar("Motorista removido da frota", doc)
	papel_ativo.aplicar(doc.pessoa)
	return _lista(dono)


@frappe.whitelist(methods=["POST"])
def convidar(motorista: str):
	"""Manda, ou manda de novo, o link para o e-mail do cadastro."""
	dono = _dono()
	if dono.get("caminhoneiro") and not tem_mais_de_um_caminhao(dono["caminhoneiro"]):
		frappe.throw(_(UM_CAMINHAO))
	doc = _meu(dono, motorista, travar=True)
	if doc.acesso == ATIVO:
		frappe.throw(_("Este motorista já aceitou o convite."))
	if not doc.email:
		frappe.throw(_("Cadastre o e-mail do motorista antes de convidar."))
	agora = now_datetime()
	if cint(doc.convites_enviados) >= MAX_CONVITES:
		frappe.throw(_("O convite já foi enviado {0} vezes para este e-mail. Confira o endereço com o motorista.").format(MAX_CONVITES))
	if doc.convite_enviado_em and get_datetime(doc.convite_enviado_em) > add_to_date(agora, minutes=-MINUTOS_ENTRE_CONVITES):
		frappe.throw(_("O convite acabou de sair. Espere {0} minutos para enviar outro.").format(MINUTOS_ENTRE_CONVITES))
	codigo = secrets.token_urlsafe(24)
	doc.update({
		"acesso": CONVIDADO, "convite": _resumo(codigo), "convite_enviado_em": agora, "convites_enviados": cint(doc.convites_enviados) + 1,
		"convite_vence_em": add_to_date(agora, hours=HORAS_DO_CONVITE),
	})  # fmt: skip
	doc.save(ignore_permissions=True)
	auditoria.registrar("Motorista convidado", {"envio": doc.convites_enviados}, documento=doc)
	tela = f"frete/motorista?convite={codigo}"
	correio.enviar(
		doc.email, modelos_de_email.TAREFA,
		{"assunto": _("Convite para dirigir"),  # sem o nome de quem convidou, que o app mostra antes do aceite
		 "texto": _("Você foi convidado para dirigir os fretes de outra pessoa ou Empresa no app. Entre com o seu CPF por este link, veja quem convidou e aceite o convite: {0}").format(
			get_url(f"/emissor/{tela}")
		) + "\n\n" + _("O link é só seu e vale por {0} horas. Se você não conhece quem convidou, não aceite.").format(HORAS_DO_CONVITE),
		 **avisos.do_botao(tela, convidado=True)},
	)  # fmt: skip
	return _lista(dono)


# --- o Motorista ---


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # sem login só devolve entrar; o código tem 24 bytes aleatórios
@rate_limit(limit=30, seconds=600)
def abrir_convite(codigo: str):
	"""Quem convidou, para a pessoa conferir antes de aceitar."""
	if frappe.session.user == "Guest":
		return {"entrar": True}
	doc = _convite(codigo)
	return {"dono": nome_do_dono(doc), "nome": doc.nome, "empregado": bool(doc.empregado)}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=600)
def aceitar(codigo: str):
	pessoa = exigir_logada("cpf")
	doc = _convite(codigo, travar=True)
	doc.update({**SEM_ACESSO, "acesso": ATIVO, "pessoa": pessoa.name, "aceito_em": now_datetime(), "convites_enviados": 0})
	doc.save(ignore_permissions=True)
	auditoria.registrar("Convite de motorista aceito", documento=doc)
	papel_ativo.entrar(pessoa.name, "motorista")
	return onde_dirijo()


@frappe.whitelist(methods=["GET"])
def onde_dirijo():
	"""Para quem a pessoa logada dirige, e se está marcada como empregada de lá."""
	pessoa = exigir_logada().name
	return [] if papel_ativo.fora_de(papel_ativo.MOTORISTA) else [
		{"name": m.name, "dono": nome_do_dono(m), "empregado": bool(m.empregado)}
		for m in frappe.get_all(DOCTYPE, {"pessoa": pessoa, "acesso": ATIVO}, ["name", "empresa", "caminhoneiro", "empregado"], order_by="creation asc")
	]


@frappe.whitelist(methods=["POST"])
def deixar(motorista: str):
	"""O próprio Motorista sai. O cadastro da frota fica com quem tem os caminhões."""
	pessoa = exigir_logada().name
	doc = not papel_ativo.fora_de(papel_ativo.MOTORISTA) and frappe.db.exists(DOCTYPE, {"name": motorista, "pessoa": pessoa, "acesso": ATIVO}) and frappe.get_doc(DOCTYPE, motorista)
	if not doc:
		frappe.throw(_(NAO_ENCONTRADO), frappe.DoesNotExistError)
	empresa.sem_acesso(doc)
	return onde_dirijo()


# --- para os outros módulos ---


def de(dono, pessoa):
	"""O Motorista ativo desta pessoa na frota do `dono` ({"empresa"} ou {"caminhoneiro"}), ou None."""
	return frappe.db.get_value(DOCTYPE, {**dono, "pessoa": pessoa, "acesso": ATIVO})


def dirige():
	"""A pessoa logada, no papel de Motorista, dirige para alguém?"""
	pessoa = not papel_ativo.fora_de(papel_ativo.MOTORISTA) and logada()
	return bool(pessoa and frappe.db.exists(DOCTYPE, {"pessoa": pessoa, "acesso": ATIVO}))


def empregado(pessoa):
	"""A pessoa tem a marca "empregado" em alguma frota em que dirige?"""
	return bool(frappe.db.exists(DOCTYPE, {"pessoa": pessoa, "acesso": ATIVO, "empregado": 1}))


def nome_do_dono(m):
	if m.empresa:
		return frappe.db.get_value("Empresa", m.empresa, "razao_social")
	return frappe.db.get_value("Caminhoneiro", m.caminhoneiro, "nome")


def tem_mais_de_um_caminhao(caminhoneiro):
	return frappe.db.count("Veiculo", {"caminhoneiro": caminhoneiro, "tipo": "Tração"}) > 1


def ao_excluir_conta(pessoa):
	"""Ele sai de todas as frotas em que dirige; os motoristas que ele cadastrou, dados de outras pessoas, são apagados."""
	for nome in frappe.get_all(DOCTYPE, {"pessoa": pessoa.name}, pluck="name"):
		empresa.sem_acesso(frappe.get_doc(DOCTYPE, nome))
	for caminhoneiro in frappe.get_all("Caminhoneiro", {"pessoa": pessoa.name}, pluck="name"):
		for nome in frappe.get_all(DOCTYPE, {"caminhoneiro": caminhoneiro}, pluck="name"):
			doc = frappe.get_doc(DOCTYPE, nome)
			doc.sair()  # como em `remover`
			auditoria.apagar("Motorista removido da frota", doc)


# --- apoio ---


def _dono():
	"""Quem tem os caminhões: o Caminhoneiro logado, ou a Empresa dele, só com o Gestor."""
	exigir_logada("cpf")
	caminhoneiro = papel_ativo.caminhoneiro()
	if caminhoneiro and (papel_ativo.ligado() or not empresa.minha_empresa()):  # quem virou Empresa tem os motoristas nela
		return {"caminhoneiro": caminhoneiro}
	da_empresa = empresa._gestor().empresa
	produtor.so_contrata(da_empresa)
	return {"empresa": da_empresa}


def _meu(dono, motorista, travar=False):
	(campo, valor), = dono.items()
	if frappe.db.get_value(DOCTYPE, motorista, campo, for_update=travar) != valor:  # o de outro responde como se não existisse
		frappe.throw(_(NAO_ENCONTRADO), frappe.DoesNotExistError)
	return frappe.get_doc(DOCTYPE, motorista)


def _lista(dono):
	campos = ["name", *CAMPOS, "acesso", "convite_vence_em"]
	motoristas = frappe.get_all(DOCTYPE, dono, campos, order_by="nome asc")
	for m in motoristas:
		vence = m.pop("convite_vence_em")
		m.situacao = m.pop("acesso") or "Sem convite"
		m.convite_vencido = m.situacao == CONVIDADO and bool(vence) and get_datetime(vence) <= now_datetime()  # o do Emissor é por código, sem prazo aqui
	caminhoneiro = dono.get("caminhoneiro")
	return {"motoristas": motoristas, "empresa": "empresa" in dono, "aviso": _(UM_CAMINHAO) if caminhoneiro and not tem_mais_de_um_caminhao(caminhoneiro) else None}


def _convite(codigo, travar=False):
	nome = frappe.db.get_value(DOCTYPE, {"convite": _resumo(codigo or ""), "acesso": CONVIDADO}, for_update=travar)
	doc = nome and frappe.get_doc(DOCTYPE, nome)
	if not doc or get_datetime(doc.convite_vence_em) <= now_datetime():
		frappe.throw(_(CONVITE_INVALIDO))
	if doc.cpf != exigir_logada("cpf").cpf:
		frappe.throw(_(OUTRA_PESSOA))
	return doc


def _resumo(codigo):
	return hashlib.sha256(codigo.encode()).hexdigest()  # sem sal basta: o código tem 24 bytes aleatórios
