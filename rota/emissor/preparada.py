"""Nota preparada (#88, spec #51): a Empresa que contrata um TAC preenche o frete, o CIOT e o seguro e manda um link;
o TAC confere, muda só veículo, percurso e a conta ou o PIX em que recebe (a Empresa é avisada), e emite, ou devolve
com motivo.

É uma Nota com `empresa` (quem preparou) e `tac_documento` (o CPF ou CNPJ de quem emite), sem DocType novo e sem Link
para o Frete (ADR 0009). O isolamento é o de sempre (ADR 0004): a Empresa lê a Nota pela User Permission estrita na
Empresa, e o TAC só depois que o link, aberto com o CPF ou o CNPJ indicado, põe o caminhoneiro dele na Nota. A Empresa
não lê as outras Notas do TAC, que não têm `empresa`.

O link leva um código de uso limitado: guardado só o SHA-256, vale uma vez, só para o TAC indicado, e cai quando a
Empresa reenvia ou cancela.
"""

import hashlib
import secrets

import frappe
from frappe import _
from frappe.utils import get_url

from rota.emissor import ciot, emissao, modelos_de_email, notas, quem_pode
from rota.emissor.doctype.nota.nota import CONTA_DO_TAC, EMITIVEL
from rota.nucleo import auditoria, cadastro, correio, empresa, papel_ativo, whatsapp
from rota.nucleo.doctype.pessoa.pessoa import logada

ACOMPANHA = (
	"A {0} vai ver a situação desta Nota e baixar o PDF e o XML dela, para a contabilidade. Ela não vê as suas outras "
	"Notas nem quanto você ganha com outros fretes."
)
LINK_INVALIDO = "Este link não vale mais. Peça à Empresa para mandar de novo, ou abra a Nota na tela Notas."
OUTRO_TAC = "Este link é de outro CPF ou CNPJ. Entre com a conta do TAC que a Empresa indicou."
PLACA_DO_CIOT = (
	"Informe a placa do caminhão do CIOT: o CIOT é ligado a ele, e outro caminhão exige outro CIOT (Portaria SUROC "
	"6/2026, art. 6º, § 2º)."
)


# --- a Empresa ---


@frappe.whitelist(methods=["POST"])
def enviar(nota: str):
	"""Manda (ou reenvia, depois de corrigir a devolvida ou o e-mail) o link ao TAC por e-mail, e por WhatsApp se ligado."""
	doc = _da_minha_empresa(nota)
	if doc.preparo not in ("Preparada", "Devolvida") and (doc.preparo != "Enviada" or doc.recebida()):
		frappe.throw(_("Esta Nota preparada está {0}.").format(doc.preparo.lower()))
	if not frappe.utils.validate_email_address(doc.tac_email or ""):
		frappe.throw(_("Informe o e-mail do TAC."))
	if doc.ciot and not doc.ciot_placa:
		frappe.throw(_(PLACA_DO_CIOT))
	emitente = frappe.db.get_value("Empresa", doc.empresa, "emitente")
	quem_pode.exigir_para_criar(emitente)
	codigo = secrets.token_urlsafe(24)
	doc.db_set({"preparo": "Enviada", "preparo_motivo": None, "link_codigo": _hash(codigo)})
	razao = frappe.db.get_value("Empresa", doc.empresa, "razao_social")
	url = get_url(f"/emissor/preparada?c={codigo}")
	texto = _(  # o do WhatsApp
		"A {0} preparou a nota do frete de {1} a {2} para você conferir e emitir. Abra o link e entre com o seu CPF, mesmo que a nota seja do seu CNPJ; "
		"se ainda não tem conta, o cadastro começa por ali: {3}"
	).format(razao, doc.origem_municipio, doc.destino_municipio, url)
	correio.enviar(
		doc.tac_email,
		modelos_de_email.NOTA_PREPARADA,
		{"empresa": razao, **modelos_de_email.trajeto(doc), "url": url},
	)
	if whatsapp.ligado() and doc.tac_celular:
		whatsapp.tentar(doc.tac_celular, texto)  # o e-mail já saiu: a Meta fora não impede o envio
	auditoria.registrar("Nota preparada enviada", mudanca={"tac": doc.tac_documento}, documento=doc)
	return ler(doc.name)


@frappe.whitelist(methods=["POST"])
def cancelar(nota: str):
	"""A Empresa desiste da Nota que nada mandou ao autorizador."""
	doc = _da_minha_empresa(nota)
	if doc.preparo == "Cancelada":
		frappe.throw(_("Esta Nota preparada já está cancelada."))
	if foi_ao_autorizador(doc):
		frappe.throw(_("O TAC já emitiu esta Nota. Só ele pode cancelar o CT-e e o MDF-e, dentro do prazo."))
	doc.db_set({"preparo": "Cancelada", "link_codigo": None})
	auditoria.registrar("Nota preparada cancelada", documento=doc)
	return ler(doc.name)


@frappe.whitelist(methods=["GET"])
def listar():
	"""As Notas preparadas que a pessoa lê: a Empresa, as que mandou; o TAC, as que recebeu."""
	nomes = quem_pode.notas_que_le({"tac_documento": ["is", "set"]}, pluck="name", order_by="creation desc")
	return [_resumo(frappe.get_doc("Nota", n)) for n in nomes]


# --- o TAC ---


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # sem login só devolve entrar; o link tem 24 bytes aleatórios
def abrir(codigo: str):
	"""O link do e-mail, depois do login. Só abre para o CPF ou o CNPJ indicado pela Empresa."""
	if frappe.session.user == "Guest":
		return {"entrar": True}  # a tela leva a Entrar (e ao primeiro acesso) e volta ao link
	nome = frappe.db.get_value("Nota", {"link_codigo": _hash(codigo or ""), "preparo": "Enviada"})
	if not nome:
		frappe.throw(_(LINK_INVALIDO))
	doc = frappe.get_doc("Nota", nome)
	pessoa = logada("name", "cpf")
	quem = _quem_recebe(doc, pessoa)
	if doc.recebida() and doc.dono() != quem:
		frappe.throw(_(OUTRO_TAC), frappe.PermissionError)
	antes = {c: doc.get(c) for c in CONTA_DO_TAC}
	conta = frappe.db.get_value(*quem, ["pix", "banco", "agencia"], as_dict=True)
	if conta.pix or conta.banco:  # a conta cadastrada por ele vale mais que a que a Empresa digitou (24/12/2026)
		doc.update({"pagamento_pix": conta.pix, "pagamento_banco": conta.banco, "pagamento_agencia": conta.agencia})
	doc.vincular(**{"contratada" if quem[0] == "Empresa" else "caminhoneiro": quem[1]})
	if {c: doc.get(c) for c in CONTA_DO_TAC} != antes:
		avisar_conta(doc, antes)
	doc.db_set("link_codigo", None)  # uso único: daqui em diante a Nota está na tela Notas do TAC
	return ler(doc.name)


def _quem_recebe(doc, pessoa):
	"""(DocType, nome) do cadastro da pessoa com o CPF ou o CNPJ indicado na Nota. Quem está em uma Empresa recebe por ela."""
	equipes = frappe.db.get_values("Membro da Empresa", {"pessoa": pessoa.name, "situacao": "Ativo", **papel_ativo.so_a_empresa()}, "empresa", pluck=True) if pessoa else []
	for nome in equipes:
		emitente = frappe.db.get_value("Emitente", frappe.db.get_value("Empresa", nome, "emitente"), ["cnpj", "pessoa"], as_dict=True)
		# O CPF só vale o do dono do CNPJ: quem trabalha nela não põe a Empresa em um frete contratado com ele.
		documentos = {emitente.cnpj, pessoa.cpf if emitente.pessoa == pessoa.name else None} - {None}
		if doc.tac_documento in documentos and nome != doc.empresa:
			return "Empresa", nome
	caminhoneiro = pessoa and not equipes and papel_ativo.caminhoneiro()
	if pessoa and papel_ativo.ligado() and not caminhoneiro and frappe.db.exists("Caminhoneiro", {"pessoa": pessoa.name}):
		frappe.throw(_(papel_ativo.TROQUE), frappe.PermissionError)
	if not (caminhoneiro or equipes):
		frappe.throw(_("Faça o seu cadastro de caminhoneiro na tela Documentos e abra o link de novo."))
	if equipes or doc.tac_documento not in {pessoa.cpf, *frappe.db.get_values("Emitente", {"name": ["in", papel_ativo.emitentes(pessoa.name)]}, "cnpj", pluck=True)}:
		frappe.throw(_(OUTRO_TAC), frappe.PermissionError)
	return "Caminhoneiro", caminhoneiro


@frappe.whitelist(methods=["POST"])
def aceitar(nota: str):
	doc = _do_tac(nota, ("Enviada",))
	# O CIOT informado é da combinação com que o TAC aceitou: trocar o reboque depois devolve à Empresa (#88).
	doc.db_set({"preparo": "Aceita", "ciot_veiculos": ciot.combinacao(doc) if doc.ciot else None})
	auditoria.registrar("Nota preparada aceita", documento=doc)
	return ler(doc.name)


@frappe.whitelist(methods=["POST"])
def devolver(nota: str, motivo: str):
	"""Valor, CIOT ou quem paga errado: o TAC não muda, devolve à Empresa com o motivo."""
	doc = _do_tac(nota, ("Enviada", "Aceita"))
	motivo = (motivo or "").strip()
	if len(motivo) < 5:
		frappe.throw(_("Diga o que está errado, para a Empresa corrigir."))
	if foi_ao_autorizador(doc):
		frappe.throw(_("Esta Nota já foi para o autorizador e não volta para a Empresa."))
	doc.db_set({"preparo": "Devolvida", "preparo_motivo": motivo})
	avisar_devolvida(doc)
	return ler(doc.name)


def avisar_devolvida(doc):
	auditoria.registrar("Nota preparada devolvida", mudanca={"motivo": doc.preparo_motivo}, documento=doc)
	email = _email_de_quem_preparou(doc)
	if email:
		correio.enviar(
			email,
			modelos_de_email.NOTA_DEVOLVIDA,
			{**modelos_de_email.trajeto(doc), "motivo": doc.preparo_motivo},
		)


def avisar_conta(doc, antes):
	"""O TAC trocou a conta ou o PIX em que recebe (decisão de 24/12/2026): a Empresa, que paga, fica sabendo."""
	de, para = _conta(antes), _conta(doc)
	auditoria.registrar("Conta do TAC trocada na Nota preparada", mudanca={"de": de, "para": para}, documento=doc)
	email = _email_de_quem_preparou(doc)
	if email:
		correio.enviar(
			email,
			modelos_de_email.TAC_TROCOU_A_CONTA,
			{**modelos_de_email.trajeto(doc), "antes": _conta(antes, mascarar=True), "agora": _conta(doc, mascarar=True)},
		)


def trocar_conta_de_receber(caminhoneiro, antes):
	"""Hook `rota_conta_mudou` do Núcleo: a Nota que copiou a conta do cadastro e ainda não a mandou à SEFAZ (MDF-e) nem à ANTT (CIOT do
	app) passa à conta nova. A que ele digitou na Nota fica."""
	copiada = dict(zip(CONTA_DO_TAC, antes.values(), strict=True))
	if not any(copiada.values()):
		return
	filtros = {"caminhoneiro": caminhoneiro, "situacao": ["in", EMITIVEL], "so_estadia": 0, "ciot_gerado": 0}
	filtros.update({c: v or ["is", "not set"] for c, v in copiada.items()})
	nova = frappe.db.get_value("Caminhoneiro", caminhoneiro, cadastro.CONTA)
	for nome in frappe.db.get_values("Nota", filtros, "name", pluck=True):
		doc = frappe.get_doc("Nota", nome)
		if doc.mdfe_saiu():
			continue
		doc.db_set(dict(zip(CONTA_DO_TAC, nova, strict=True)))
		if doc.tac_documento:
			avisar_conta(doc, copiada)


# --- os dois ---


@frappe.whitelist(methods=["GET"])
def ler(nota: str):
	"""A Nota como em emissao.ler, com quem preparou, o que a Empresa acompanha e, para o TAC, os veículos dele."""
	dados = emissao.ler(nota)
	doc = frappe.get_doc("Nota", nota)
	razao = frappe.db.get_value("Empresa", doc.empresa, "razao_social")
	dados.update(empresa_nome=razao, acompanha=_(ACOMPANHA).format(razao), sou_tac=doc.eh_o_tac(), recebida=doc.recebida())
	if dados["sou_tac"] and doc.contratada:
		frota = {"empresa": doc.contratada}
		dados["veiculos"] = frappe.db.get_values("Veiculo", {**frota, "tipo": "Tração"}, ["name", "placa"], order_by="creation", as_dict=True)
		dados["motoristas"] = frappe.db.get_values("Motorista", frota, ["name", "nome"], order_by="nome", as_dict=True)
	elif dados["sou_tac"]:
		dados["veiculos"] = [  # os do cadastro do TAC da sessão (eh_o_tac), como na tela Documentos
			{"name": v.name, "placa": v.placa} for v in cadastro.veiculos(doc.caminhoneiro) if v.tipo == "Tração"
		]
	return dados


# --- apoio ---


def _hash(codigo):
	return hashlib.sha256(codigo.encode()).hexdigest()


def _preparada(nota):
	doc = frappe.get_doc("Nota", nota, for_update=True)  # quem emite no mesmo instante espera, e confere em Nota.travar
	doc.check_permission("read")
	if not doc.tac_documento:
		frappe.throw(_("Esta não é uma Nota preparada."))
	return doc


def _da_minha_empresa(nota):
	doc = _preparada(nota)
	empresa.minha_empresa(doc.empresa)  # PermissionError se a pessoa não está na equipe dela
	return doc


def foi_ao_autorizador(doc):
	"""Rejeitado ou só reservado não saiu: a Nota ainda volta à Empresa (o erro pode ser dela, como a IE de quem paga)."""
	return doc.situacao == "Emitindo" or any(d.situacao not in ("Reservado", "Rejeitado") for d in doc.documentos)


def _do_tac(nota, preparos):
	doc = _preparada(nota)
	if not doc.eh_o_tac():
		frappe.throw(_("Só o TAC indicado responde à Nota preparada."), frappe.PermissionError)
	if doc.preparo not in preparos:
		frappe.throw(_("Esta Nota preparada está {0}.").format((doc.preparo or "").lower()))
	return doc


def _email_de_quem_preparou(doc):
	# O User tem um e-mail de sistema (@pessoa.localhost); o contato é o da Pessoa (entrar.py).
	return frappe.db.get_value("Pessoa", {"usuario": doc.owner}, "email")


def _conta(c, mascarar=False):
	"""`mascarar` para o e-mail: o dado completo só aparece na tela, com login."""
	parte = _mascarar if mascarar else str
	if c.get("pagamento_pix"):
		return _("o PIX {0}").format(parte(c.get("pagamento_pix")))
	if c.get("pagamento_banco"):
		return _("o banco {0}, agência {1}").format(c.get("pagamento_banco"), parte(c.get("pagamento_agencia") or ""))
	return _("nenhuma conta")


def _mascarar(dado):
	"""f***@exemplo.com no e-mail; nos outros (CPF, CNPJ, telefone, chave aleatória, agência), só o final."""
	usuario, arroba, dominio = dado.partition("@")
	if arroba:
		return f"{usuario[:1]}***@{dominio}"
	return _("final {0}").format(dado[-min(4, len(dado) // 2) :]) if len(dado) > 1 else "***"


def _resumo(doc):
	return {
		**notas.resumo(doc),
		**{c: doc.get(c) for c in ("tac_documento", "preparo", "preparo_motivo", "valor_frete")},
		"empresa_nome": frappe.db.get_value("Empresa", doc.empresa, "razao_social"),
	}
