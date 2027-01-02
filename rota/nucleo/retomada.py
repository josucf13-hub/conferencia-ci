"""Retomada da conta pelo dono do CPF (#63 e #62, decisão do Josué em 23/12/2026).

Quem cadastra primeiro o CPF de outra pessoa com o próprio e-mail recebe todos os códigos dele. O dono
retoma sem estar logado, pela tela Entrar ("Esse e-mail não é meu"): envia o A1 (e-CNPJ com o CPF dele
como responsável) ou, no caminho da CNTA, quando aberto, o arquivo de chaves do PES, que tem de conferir com
o espelho do DFeDistPAA daquele CPF, junto com um e-mail novo. Se o CPF bater, vai um código ao e-mail
novo, que só vale neste aparelho e por pouco tempo (o do login). Só com o código confirmado a conta passa
a ele: e-mail trocado, códigos pendentes, sessões e aparelhos de quem estava antes derrubados, aviso ao
e-mail antigo e Evento de Auditoria; o aparelho que retomou fica registrado. Um e-mail digitado errado
não troca nada. A prova não fica guardada (só qual foi, no Codigo de Acesso): o certificado ou o arquivo
segue pelo envio normal na tela Documentos.

Também não revela se o CPF tem conta: a prova é conferida antes de olhar se o CPF tem conta,
e o arquivo de chaves recebe a mesma recusa com ou sem espelho para o CPF.
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, now_datetime, validate_email_address

from rota.nucleo import aparelho, app_nativo, auditoria, cadastro, certificado, contador, correio, entrar, modelos_de_email, produtor, vinculo_paa
from rota.nucleo.documentos import exigir_cpf

TENTATIVAS_POR_IP = 20  # por hora (entrar.JANELA_MINUTOS), como no pedido de código
TENTATIVAS = ("Retomada tentada",)
# Do cadastro que o intruso pode ter preenchido: onde o frete é pago e para onde vão códigos e avisos.
DE_QUEM_SAIU = ("pix", "banco", "agencia", "celular", "whatsapp_aceito", "aviso_email")
PEDIR_PROVA = "Envie o seu certificado A1 ou o arquivo de chaves do PES."
PEDIR_O_A1 = "Envie o seu certificado A1."
SEM_CONTA = "Este CPF ainda não tem conta. Volte e entre com ele: o código vai para o e-mail que você disser."


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # quem perdeu o acesso; TENTATIVAS_POR_IP
def retomar(
	cpf: str, email: str, pfx_secret: str | None = None, password: str | None = None, arquivo_secret: str | None = None,
	chave_aparelho: str | None = None,
):
	"""O dono do `cpf` prova com o A1 (`pfx_secret` e `password`) ou com o arquivo de chaves
	(`arquivo_secret`) e recebe no `email` o código que `confirmar` pede, neste aparelho."""
	for campo in ("pfx_secret", "password", "arquivo_secret"):
		frappe.local.form_dict.pop(campo, None)
	cpf = exigir_cpf(cpf)
	email = validate_email_address((email or "").strip().lower(), throw=True)
	desde = add_to_date(now_datetime(), minutes=-entrar.JANELA_MINUTOS)
	# shortcut: conta pelos Eventos de Auditoria, sem índice em acao; vira contador próprio se a tabela pesar.
	# Só por IP: por CPF, quem sabe o CPF do dono gastaria as tentativas dele, sem prova nenhuma. Com a prova certa, o
	# limite por CPF é o de entrar.enviar_codigo.
	ip = entrar.ip_da_conta()
	if auditoria.contar(TENTATIVAS, desde, "ip", ip) >= TENTATIVAS_POR_IP:
		return entrar.bloquear("retomada: limite por ip", cpf, email, _("Muitas tentativas. Espere uma hora e tente de novo."))
	# Conta antes de abrir o arquivo, e grava já: quem manda um arquivo que não abre também gasta tentativa.
	auditoria.registrar("Retomada tentada", ip=ip, cpf=cpf)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # sem isto, os pedidos ao mesmo tempo não se veem
	try:
		prova = _provar(cpf, pfx_secret, password, arquivo_secret)
		if chave_aparelho:
			aparelho.conferir_chave(chave_aparelho)
		if not frappe.db.exists("Pessoa", {"cpf": cpf}):
			frappe.throw(_(SEM_CONTA))
	except frappe.ValidationError as erro:
		frappe.local.message_log = []
		auditoria.registrar("Retomada recusada", mudanca={"motivo": str(erro)}, cpf=cpf)
		return entrar.recusar(400, str(erro))
	del pfx_secret, password, arquivo_secret
	return entrar.enviar_codigo(cpf, email, prova, chave_aparelho)


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # o código de retomar, com TENTATIVAS de entrar.usar_codigo
def confirmar(cpf: str, codigo: str, chave_aparelho: str | None = None):
	"""Com o código que `retomar` mandou ao e-mail novo, a conta passa ao dono e ele entra neste aparelho, que
	passa a emitir. O PIN de quem estava antes é apagado: a proteção fica desligada até o dono ligar em Eu. O PIX, a conta e
	o celular do cadastro também saem: podem ser do intruso, e a tela Documentos pede de novo."""
	cpf = exigir_cpf(cpf)
	pedido, recusa = entrar.usar_codigo(cpf, codigo, {"prova": entrar.RETOMADA}, chave_aparelho)
	if recusa:
		return recusa
	pessoa = frappe.db.get_value("Pessoa", {"cpf": cpf}, ["name", "email", "usuario"], as_dict=True)
	email, prova = pedido.destino, pedido.prova

	anterior = pessoa.email
	frappe.db.set_value("Pessoa", pessoa.name, "email", email)
	# Um código já pedido pelo e-mail antigo não entra mais.
	frappe.db.set_value("Codigo de Acesso", {"cpf": cpf, "usado": 0}, "usado", 1)
	aparelho.desconectar(pessoa.name)
	aparelho.apagar_pin(pessoa.name)
	caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa.name}, ["name", *DE_QUEM_SAIU], as_dict=True) or {}
	apagados = [campo for campo in DE_QUEM_SAIU if caminhoneiro.get(campo)]
	if apagados:
		frappe.db.set_value("Caminhoneiro", caminhoneiro.name, {**dict.fromkeys(apagados), "whatsapp_aceito": 0})
	dele = frappe.get_all("Membro da Empresa", {"pessoa": pessoa.name, "papel": "Gestor", "situacao": "Ativo"}, pluck="empresa")
	for dona in frappe.get_all("Empresa", {"name": ["in", dele]}, ["name", *cadastro.CONTA]):  # quem entrou na conta do Gestor podia trocar
		if dona.pix or dona.banco:
			frappe.db.set_value("Empresa", dona.name, dict.fromkeys(cadastro.CONTA))
			apagados.append("onde a Empresa recebe")
	for funcao in frappe.get_hooks("rota_ao_retomar_conta"):
		frappe.get_attr(funcao)(pessoa.name)
	app_nativo.encerrar_sessoes(pessoa.usuario)
	contador.revogar_chaves(pessoa.name)
	auditoria.registrar(
		"Conta retomada",
		mudanca={"email_anterior": anterior, "email_novo": email, "prova": prova, "apagados_do_cadastro": apagados},
		cpf=cpf,
		documento=frappe.get_doc("Pessoa", pessoa.name),
	)
	if anterior != email:
		correio.enviar(
			anterior,
			modelos_de_email.CONTA_RETOMADA,
			{"prova": _(prova), "quando": correio.agora(), "cnta": cadastro.cnta_ativa()},
		)
	frappe.local.login_manager.login_as(pessoa.usuario)
	app_nativo.acabou_de_entrar()
	if chave_aparelho:
		aparelho.registrar(pessoa.name, chave_aparelho, prova)
	return {"situacao": frappe.db.get_value("Pessoa", pessoa.name, "situacao")}


def _provar(cpf, pfx_secret, password, arquivo_secret):
	"""Confere a prova contra o `cpf` e devolve qual foi ("certificado" ou "arquivo de chaves")."""
	if pfx_secret:
		a1 = certificado.ler_a1(pfx_secret, password, aceita_cpf=bool(produtor.empresa_do_cpf(cpf)))  # #123
		certificado.conferir_responsavel(a1.certificado, cpf)
		return "certificado"
	if arquivo_secret:
		if not cadastro.cnta_ativa():
			frappe.throw(_(vinculo_paa.FECHADO))
		marca = vinculo_paa.impressao(vinculo_paa.ler_chaves(arquivo_secret).public_key())
		espelho = frappe.db.get_value("Espelho PAA", cpf, ["situacao", "impressao"], as_dict=True)
		if not (espelho and espelho.impressao == marca):
			frappe.throw(_(vinculo_paa.NAO_CONFERE))
		if espelho.situacao != "Ativo":
			frappe.throw(_(vinculo_paa.DESFEITO))
		return "arquivo de chaves"
	frappe.throw(_(PEDIR_PROVA if cadastro.cnta_ativa() else PEDIR_O_A1))
