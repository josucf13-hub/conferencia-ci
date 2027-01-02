"""API de certificados para parceiros aprovados (#84, issue #78). Contrato para o parceiro: docs/api-parceiros.md.

A certificadora aprovada no Desk envia o A1 do cliente com a credencial dela. O arquivo passa pelas
mesmas checagens do envio pelo app (`certificado.ler_a1`) e vai cifrado no mesmo envelope, mas o
Certificado fica "Aguardando o titular", sem Emitente: não emite até a pessoa do CPF informado
confirmar no app. O parceiro não lê nada; a resposta do envio é só a situação.
"""

import frappe
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from frappe import _
from frappe.model import no_value_fields, numeric_fieldtypes
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, get_url, getdate, now_datetime, today
from frappe.utils.password import get_decrypted_password, passlibctx, remove_encrypted_password, set_encrypted_password

from rota.nucleo import adaptadores, aparelho, auditoria, certificado, correio, formatos, jobs, modelos_de_email, whatsapp
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.documentos import exigir_cpf, so_documento

AGUARDANDO = "Aguardando o titular"
PRAZO = 7  # dias para o titular confirmar o que o parceiro enviou (decisão do Josué, 24/12/2026)
AVISO = 5  # dias depois do envio em que o titular é avisado: dois dias antes de apagar
# Do que o titular nunca confirmou fica só isto (LGPD, decisão do Josué, 24/12/2026).
FICA_DO_APAGADO = ("situacao", "parceiro", "removido_em")
AVISADO = "Titular avisado do certificado não confirmado"
PROVA = "senha_do_envio"  # em __Auth: o hash da senha do .pfx, que `confirmar` pede e apaga
RECUSADO = "Envio de parceiro recusado"


# --- API do parceiro ---


@frappe.whitelist(methods=["POST"])
def enviar(cnpj: str, cpf: str, pfx_secret: str, password: str):
	"""Certificado do cliente `cnpj`, para a pessoa do `cpf` confirmar no app. Cada recusa fica na trilha (#84)."""
	for campo in ("pfx_secret", "password"):
		frappe.local.form_dict.pop(campo, None)
	try:
		return _enviar(cnpj, cpf, pfx_secret, password)
	except (frappe.ValidationError, frappe.PermissionError, frappe.TooManyRequestsError) as recusa:
		frappe.db.rollback()
		_recusado(str(recusa))
		frappe.db.commit()  # a recusa volta como erro, que desfaria o evento
		raise


def _recusado(motivo):
	parceiro = frappe.db.get_value("Parceiro de Certificado", {"usuario": frappe.session.user})
	auditoria.registrar(RECUSADO, mudanca={"parceiro": parceiro or frappe.session.user, "motivo": motivo})


def _enviar(cnpj, cpf, pfx_secret, password):
	parceiro = _parceiro()
	cpf = exigir_cpf(cpf)
	hoje = frappe.db.count("Certificado", {"parceiro": parceiro.name, "creation": [">=", today()]})
	if hoje >= parceiro.limite_diario:
		frappe.throw(
			_("O limite de {0} envios por dia foi atingido. Tente amanhã.").format(parceiro.limite_diario),
			frappe.TooManyRequestsError,
		)
	a1 = certificado.ler_a1(pfx_secret, password)
	hash_da_senha = passlibctx.hash(password or "")
	del pfx_secret, password
	if a1.cnpj != so_documento(cnpj):
		frappe.throw(_("O CNPJ do certificado não é o CNPJ informado."))
	certificado.conferir_responsavel(a1.certificado, cpf)
	pessoa = frappe.db.get_value("Pessoa", {"cpf": cpf})
	if pessoa and frappe.db.exists("Permissao Retirada", {"pessoa": pessoa, "parceiro": parceiro.name}):
		_recusado("Permissão retirada pelo titular")
		return {"situacao": AGUARDANDO}  # como o aceito: a API não diz se o CPF tem conta no app
	# Um pendente por pessoa: o envio novo descarta o que ela ainda não confirmou, com os dados pessoais.
	for anterior in aguardando_o_cpf(cpf):
		descartar(anterior, "Substituído")
	novo = frappe.get_doc(
		{
			"doctype": "Certificado",
			"situacao": AGUARDANDO,
			"parceiro": parceiro.name,
			"cpf_titular": cpf,
			"cnpj": a1.cnpj,
			"titular": a1.titular,
			"tipo": a1.tipo,
			"de_verdade": a1.de_verdade,
			"validade": certificado.dia_de_brasilia(a1.certificado.not_valid_after_utc),
			"emissor": a1.emissor.subject.rfc4514_string(),
			"numero_serie": format(a1.certificado.serial_number, "x"),
			"revogacao_conferida_em": now_datetime(),
			"certificado_pem": a1.certificado.public_bytes(Encoding.PEM).decode(),
			"emissor_pem": a1.emissor.public_bytes(Encoding.PEM).decode(),
		}
	).insert(ignore_permissions=True)
	set_encrypted_password("Certificado", novo.name, certificado.envelope(a1), "envelope")
	del a1
	set_encrypted_password("Certificado", novo.name, hash_da_senha, PROVA)
	auditoria.registrar(
		"Certificado recebido de parceiro",
		# Sem CNPJ: o evento não se apaga e o titular pode nunca confirmar (o que guarda é o Certificado).
		mudanca={"parceiro": parceiro.name, "tipo": novo.tipo, "validade": novo.validade},
		documento=novo,
	)
	return {"situacao": AGUARDANDO}


def _parceiro():
	if not frappe.db.get_single_value(adaptadores.CONFIG, "api_parceiros_ativa"):
		frappe.throw(_("A API de parceiros está desligada."), frappe.PermissionError)
	parceiro = frappe.db.get_value(
		"Parceiro de Certificado",
		{"usuario": frappe.session.user},
		["name", "situacao", "limite_diario"],
		as_dict=True,
	)
	if not parceiro:
		frappe.throw(_("Esta credencial não é de um parceiro."), frappe.PermissionError)
	if parceiro.situacao == "Suspenso":
		frappe.throw(_("Parceiro suspenso pela plataforma: envios recusados."), frappe.PermissionError)
	if parceiro.situacao != "Aprovado":
		frappe.throw(_("Parceiro ainda não aprovado pela plataforma."), frappe.PermissionError)
	return parceiro


# --- API do titular ---


@frappe.whitelist(methods=["GET"])
def meus_parceiros():
	"""O certificado que aguarda a minha confirmação e os parceiros que podem enviar para mim."""
	pessoa = exigir_logada("cpf")
	retirados = frappe.get_all("Permissao Retirada", {"pessoa": pessoa.name}, pluck="parceiro")
	enviaram = frappe.get_all(
		"Certificado",
		[["cpf_titular", "=", pessoa.cpf], ["parceiro", "not in", [*retirados, ""]], ["parceiro", "is", "set"]],
		pluck="parceiro",
		distinct=True,
		order_by="parceiro",
	)
	aguardando = None
	if nome := next(iter(aguardando_o_cpf(pessoa.cpf)), None):
		c = frappe.db.get_value("Certificado", nome, ["parceiro", "cnpj", "titular", "validade"], as_dict=True)
		aguardando = {**c, "parceiro": frappe.db.get_value("Parceiro de Certificado", c.parceiro, "nome")}
	return {
		"aguardando": aguardando,
		"parceiros": [
			{"parceiro": p, "nome": frappe.db.get_value("Parceiro de Certificado", p, "nome")} for p in enviaram
		],
	}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60, ip_based=False, user_based=True)  # a senha não se acha por tentativa
def confirmar(
	password: str | None = None, chave_aparelho: str | None = None, pin_secret: str | None = None, aceite_do_termo: bool = False
):
	"""O titular confirma o certificado que o parceiro enviou: ele passa a valer como o enviado pelo app.

	`password`: a senha do .pfx. Só o CPF não prova o titular: outra pessoa pode ter registrado a conta antes dele.
	`chave_aparelho`: chave pública do aparelho que confirma, que passa a ser o que emite (#63); `pin_secret`,
	o PIN de 6 números que cria ou troca (opcional).
	"""
	for campo in ("password", "pin_secret"):
		frappe.local.form_dict.pop(campo, None)
	pessoa = exigir_logada("cpf")
	if chave_aparelho:
		aparelho.conferir_chave(chave_aparelho)
		aparelho.exigir_entrada_recente(pessoa.name, chave_aparelho)  # o arquivo veio do parceiro, não daqui
		aparelho.conferir_pin(pin_secret, pessoa.cpf)
	nome = next(iter(aguardando_o_cpf(pessoa.cpf)), None)
	if not nome:
		frappe.throw(_("Não há certificado para confirmar."))
	hash_da_senha = get_decrypted_password("Certificado", nome, PROVA, raise_exception=False)
	if not hash_da_senha:
		frappe.throw(_("Peça à certificadora para enviar o certificado de novo."))
	if not passlibctx.verify(password or "", hash_da_senha):
		frappe.throw(_("A senha do certificado não confere. É a que a certificadora mandou ou você criou."))
	termo = texto_legal.aceite_do_a1(aceite_do_termo)
	novo = frappe.get_doc("Certificado", nome)
	if getdate(novo.validade) < getdate():
		frappe.throw(_("Este certificado venceu antes da confirmação. Peça um novo à certificadora."))
	if adaptadores.adaptador("revogacao", certificado.ambiente_com(novo.de_verdade)).revogado(
		x509.load_pem_x509_certificate(novo.certificado_pem.encode()),
		x509.load_pem_x509_certificate(novo.emissor_pem.encode()),
	):
		frappe.throw(_("Este certificado foi revogado pela certificadora e não vale mais. Peça um novo a ela."))
	emitente = certificado.emitente_para(novo.cnpj, pessoa)
	emitente.save(ignore_permissions=True)
	novo.db_set({"emitente": emitente.name, "situacao": "Ativo"})
	remove_encrypted_password("Certificado", nome, PROVA)
	anterior = certificado.ativar(novo, emitente, pessoa, chave_aparelho, pin_secret)
	auditoria.registrar(
		"Certificado confirmado pelo titular",
		mudanca={"parceiro": novo.parceiro, "cnpj": novo.cnpj, "validade": novo.validade, "anterior": anterior, **termo},
		documento=novo,
	)
	return certificado.meu_certificado()


@frappe.whitelist(methods=["POST"])
def tirar_permissao(parceiro: str):
	"""Impede novos envios deste parceiro para mim e descarta o que aguardava a minha confirmação.
	O certificado já ativo segue até eu remover."""
	pessoa = exigir_logada("cpf")
	if not frappe.db.exists("Parceiro de Certificado", parceiro):
		frappe.throw(_("Parceiro não encontrado."))
	if not frappe.db.exists("Permissao Retirada", {"pessoa": pessoa.name, "parceiro": parceiro}):
		frappe.get_doc({"doctype": "Permissao Retirada", "pessoa": pessoa.name, "parceiro": parceiro}).insert(
			ignore_permissions=True
		)
	descartados = aguardando_o_cpf(pessoa.cpf, parceiro=parceiro)
	for nome in descartados:
		descartar(nome, "Removido")
	auditoria.registrar(
		"Permissão do parceiro retirada",
		mudanca={"parceiro": parceiro, "descartados": len(descartados)},
		documento=frappe.get_doc("Pessoa", pessoa.name),
	)
	return meus_parceiros()


# --- prazo para confirmar ---


def apagar_nao_confirmados():
	"""Diário: o que o parceiro enviou e o titular não confirmou no prazo é apagado com a chave e os dados
	pessoais; do registro fica só FICA_DO_APAGADO. O parceiro pode enviar de novo depois.

	O titular é avisado AVISO dias depois do envio, e o aviso marca a data de apagar: PRAZO dias depois do
	envio, ou dois dias depois do aviso se a conferência ficou parada. Só se apaga o que já foi avisado.
	"""
	pendentes = frappe.get_all(
		"Certificado",
		{"situacao": AGUARDANDO, "creation": ["<=", add_days(now_datetime(), -AVISO)]},
		["name", "parceiro", "apagar_em"],
	)
	jobs.um_a_um("Prazo de confirmação do certificado", [(c.name, c.parceiro, c.apagar_em) for c in pendentes], _conferir_prazo)


def _conferir_prazo(item):
	nome, parceiro, apagar_em = item
	if not apagar_em:
		_avisar_titular(frappe.get_doc("Certificado", nome))
	elif getdate(apagar_em) <= getdate():
		descartar(nome, "Removido")
		auditoria.registrar(
			"Certificado não confirmado apagado", mudanca={"parceiro": parceiro}, documento=frappe.get_doc("Certificado", nome)
		)


def descartar(nome, situacao):
	"""O certificado que o titular nunca confirmou sai com a chave e os dados pessoais (LGPD, #84c e #72): nunca
	assinou nada, então não há guarda legal; do registro fica só FICA_DO_APAGADO."""
	certificado.apagar_chave(nome, situacao)
	remove_encrypted_password("Certificado", nome, PROVA)
	apagar_campos("Certificado", nome, FICA_DO_APAGADO)


def apagar_campos(doctype, nome, fica):
	"""Esvazia todos os campos do registro, menos `fica`, sem Version nem Deleted Document."""
	# Pelo meta, e não por lista: campo novo também some sem ninguém lembrar dele aqui.
	frappe.db.set_value(
		doctype,
		nome,
		{
			campo.fieldname: 0 if campo.fieldtype in numeric_fieldtypes else None
			for campo in frappe.get_meta(doctype).fields
			if campo.fieldtype not in no_value_fields and campo.fieldname not in fica
		},
	)


def _avisar_titular(novo):
	prazo = max(getdate(add_days(novo.creation, PRAZO)), getdate(add_days(today(), PRAZO - AVISO)))
	limite = formatos.data(prazo)
	certificadora = frappe.db.get_value("Parceiro de Certificado", novo.parceiro, "nome")
	texto = _(  # o do WhatsApp
		"A certificadora {0} enviou o certificado A1 do CNPJ {1} para você. Confirme no app até {2}: depois "
		"disso ele é apagado e a certificadora precisa enviar de novo. {3}"
	).format(certificadora, formatos.documento(novo.cnpj), limite, get_url("/emissor/documentos"))
	pessoa = frappe.db.get_value("Pessoa", {"cpf": novo.cpf_titular}, ["name", "email"], as_dict=True)
	canais = []
	if pessoa and pessoa.email:
		correio.enviar(
			pessoa.email,
			modelos_de_email.CONFIRMAR_A1,
			{"certificadora": certificadora, "cnpj": formatos.documento(novo.cnpj), "ate": limite},
		)
		canais.append("e-mail")
	celular = pessoa and whatsapp.celular_aceito(pessoa.name)  # só quem aceitou em Eu (#76)
	if celular:
		whatsapp.enviar(celular, texto)
		canais.append("WhatsApp")
	# Sem conta para o CPF não há a quem avisar; a data marcada faz o prazo seguir.
	novo.db_set("apagar_em", prazo)
	auditoria.registrar(
		AVISADO, mudanca={"parceiro": novo.parceiro, "ate": prazo, "canais": canais}, documento=novo
	)


def aguardando_o_cpf(cpf, **filtros):
	"""Certificados enviados por parceiro que aguardam a pessoa do `cpf`, do mais novo ao mais velho."""
	return frappe.get_all(
		"Certificado",
		{"cpf_titular": cpf, "situacao": AGUARDANDO, **filtros},
		pluck="name",
		order_by="creation desc",
	)
