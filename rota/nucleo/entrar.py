"""Entrar com CPF e código de uso único por e-mail (ou WhatsApp, #76), sem senha (spec #51, Login).

O login é sempre da Pessoa, pelo CPF; o CNPJ entra só pelo certificado. A conta nasce
"Não verificada". Cada bloqueio (limite por CPF, por destino ou por IP, e tentativas esgotadas)
vira Evento de Auditoria.
"""

import hashlib
import hmac
import ipaddress
import secrets

import frappe
from frappe import _
from frappe.database.utils import commit_after_response
from frappe.utils import add_to_date, now_datetime, validate_email_address
from frappe.utils.password import get_encryption_key

from rota.nucleo import app_nativo, auditoria, correio, modelos_de_email, whatsapp
from rota.nucleo.documentos import exigir_cpf

# shortcut: limites fixos no código; o #75 pode levar para a configuração no Desk se a operação pedir.
JANELA_MINUTOS = 60
LIMITES = {"cpf": 5, "destino": 5, "ip": 20}  # códigos pedidos por janela
VALIDADE_MINUTOS = 10
TENTATIVAS = 5
APARELHO = "aparelho"  # Codigo de Acesso.prova do código que registra um aparelho novo com o PIN (#63)
CONVITE = "convite"  # Codigo de Acesso.prova do código que aceita o convite da equipe da Empresa
DIAS_DO_CONVITE = 7
RETOMADA = ["in", ["certificado", "arquivo de chaves"]]


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # é o login; LIMITES por CPF, destino e IP
def pedir_codigo(cpf: str, email: str | None = None):
	"""Responde sempre igual, para não dizer se o CPF tem conta. Com conta, o código vai ao contato cadastrado; sem
	conta, ao `email` digitado; sem conta e sem e-mail, a nenhum lugar, mas o pedido conta nos limites do mesmo jeito.
	Conta sem e-mail (a Empresa de teste do Frete) também a nenhum: o digitado seria de quem só sabe o CPF."""
	# shortcut: quem digita o próprio e-mail ainda vê se o código chega nele (o CPF não tinha conta). Só a prova de
	# dono do CPF no primeiro acesso fecharia isso; LIMITES segura a tentativa em massa.
	cpf = exigir_cpf(cpf)
	email = validate_email_address(email.strip().lower(), throw=True) if email else None
	conta = frappe.db.get_value("Pessoa", {"cpf": cpf}, ["email"], as_dict=True)
	return enviar_codigo(cpf, conta.email if conta else email)


def ip_da_conta():
	"""O IP como os limites contam. No IPv6, a rede /64: é o que uma casa ou um servidor recebe, e quem tem uma troca de
	endereço a cada pedido."""
	try:
		ip = ipaddress.ip_address(frappe.local.request_ip or "")
	except ValueError:
		return frappe.local.request_ip
	if ip.version == 6 and not ip.ipv4_mapped:
		return str(ipaddress.ip_network((ip, 64), strict=False))
	return str(getattr(ip, "ipv4_mapped", None) or ip)


def enviar_codigo(cpf, destino, prova=None, chave=None):
	"""Manda um código novo ao `destino`, com os limites por CPF, destino e IP. Na retomada vão a `prova` já
	conferida e a `chave` pública do aparelho que a fez: o código só vale com ela. Com `prova` APARELHO, é o
	código que registra um aparelho novo com o PIN, também preso à `chave`."""
	ip = ip_da_conta()
	desde = add_to_date(now_datetime(), minutes=-JANELA_MINUTOS)
	# Login, retomada e aparelho contam à parte: quem está na conta não esgota, pedindo códigos, a
	# retomada do dono.
	tipo = {"prova": APARELHO if prova == APARELHO else RETOMADA if prova else ["is", "not set"]}
	for campo, valor in (("cpf", cpf), ("destino", destino), ("ip", ip)):
		if valor and frappe.db.count("Codigo de Acesso", {campo: valor, "creation": [">", desde], **tipo}) >= LIMITES[campo]:
			return bloquear(
				f"limite por {campo}",
				cpf,
				destino,
				_("Muitos pedidos de código. Espere uma hora e tente de novo."),
			)

	pedido = frappe.get_doc(
		{
			"doctype": "Codigo de Acesso",
			"cpf": cpf,
			"destino": destino,
			"ip": ip,
			"codigo_hmac": secrets.token_hex(32),  # nenhum código confere, até `_entregar` gravar o de verdade
			"expira_em": add_to_date(now_datetime(), minutes=VALIDADE_MINUTOS),
			"prova": prova,
		}
	).insert(ignore_permissions=True, ignore_mandatory=True)  # sem conta e sem e-mail, não há destino
	if prova:
		_entregar(pedido, chave)
		return {"enviado": True, "destino": _mascarar(destino)}
	if destino:  # depois de responder: a demora do envio também diria que o CPF tem conta
		commit_after_response(lambda: _entregar_o_do_login(pedido))
	return {"enviado": True}


def codigo_do_convite(cpf, destino, convite):
	"""O código que aceita o `convite` (Membro da Empresa). Só ele prova que quem aceita é quem o Gestor convidou: o CPF
	pode ter sido registrado antes por outra pessoa."""
	codigo = f"{secrets.randbelow(10**6):06d}"
	frappe.get_doc(
		{
			"doctype": "Codigo de Acesso",
			"cpf": cpf,
			"destino": destino,
			"ip": ip_da_conta(),
			"codigo_hmac": _hmac(cpf, codigo, convite),
			"expira_em": add_to_date(now_datetime(), days=DIAS_DO_CONVITE),
			"prova": CONVITE,
			"convite": convite,
		}
	).insert(ignore_permissions=True)
	return codigo


def _entregar_o_do_login(pedido):
	try:
		_entregar(pedido)
	except frappe.ValidationError:  # a resposta já saiu: a pessoa pede outro código
		frappe.clear_last_message()
		frappe.log_error("Código de acesso não enviado")


def _entregar(pedido, chave=None):
	"""Sorteia o código do `pedido`, grava o HMAC e manda."""
	cpf, destino, prova = pedido.cpf, pedido.destino, pedido.prova
	codigo = f"{secrets.randbelow(10**6):06d}"
	pedido.db_set("codigo_hmac", _hmac(cpf, codigo, chave), update_modified=False)
	modelo = modelos_de_email.CODIGO_APARELHO if prova == APARELHO else modelos_de_email.CODIGO
	dados = {"codigo": codigo, "minutos": VALIDADE_MINUTOS}
	if prova:  # retomada e aparelho novo ficam no e-mail: quem tomou a conta pode ter trocado o celular
		correio.enviar(destino, modelo, dados)
		return
	pessoa = frappe.db.get_value("Pessoa", {"cpf": cpf})
	texto = _("Seu código para entrar é {0}. Ele vale por {1} minutos e só uma vez.").format(codigo, VALIDADE_MINUTOS)
	texto += "\n" + _("Se não foi você, ignore esta mensagem.")
	whatsapp.ou_email(pessoa, destino, modelo, dados, texto, whatsapp.CODIGO, [codigo])


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # é o login; TENTATIVAS por código
def entrar(cpf: str, codigo: str):
	cpf = exigir_cpf(cpf)
	pedido, recusa = usar_codigo(cpf, codigo, {"prova": ["is", "not set"]})
	if recusa:
		return recusa
	pessoa = pessoa_do_cpf(cpf, pedido.destino)
	frappe.local.login_manager.login_as(pessoa.usuario)
	app_nativo.acabou_de_entrar()
	return {"situacao": pessoa.situacao}


def usar_codigo(cpf, codigo, filtro, chave=None, ja_provou=None):
	"""Gasta o último código do `cpf` que cai no `filtro`. Devolve (pedido, None) ou (None, a recusa).
	`ja_provou`: o e-mail que a sessão provou; o código mandado a ele não se digita, mas vence e se gasta igual."""
	# Só o último código pedido vale: pedir outro invalida os anteriores.
	pedido = frappe.db.get_value(
		"Codigo de Acesso",
		{"cpf": cpf, **filtro},
		["name", "destino", "codigo_hmac", "expira_em", "tentativas", "usado", "prova"],
		as_dict=True,
		order_by="creation desc",
		for_update=True,
	)
	if not pedido or pedido.usado or pedido.tentativas >= TENTATIVAS or pedido.expira_em < now_datetime():
		vencido = _("Este convite venceu. Peça ao Gestor para convidar de novo.") if ja_provou else _("Código vencido ou já usado. Peça outro.")
		return None, recusar(401, vencido)

	if not (ja_provou and pedido.destino == ja_provou) and not hmac.compare_digest(pedido.codigo_hmac, _hmac(cpf, str(codigo).strip(), chave)):
		tentativas = pedido.tentativas + 1
		frappe.db.set_value("Codigo de Acesso", pedido.name, "tentativas", tentativas)
		if tentativas >= TENTATIVAS:
			return None, bloquear(
				"tentativas esgotadas", cpf, pedido.destino, _("Código errado muitas vezes. Peça outro.")
			)
		return None, recusar(401, _("Código errado."))

	frappe.db.set_value("Codigo de Acesso", pedido.name, "usado", 1)
	return pedido, None


def visitante_sem_cookie():
	"""after_request: o Frappe manda `sid=Guest` e `user_id=Guest` a quem vem sem o cookie. O navegador pede manifest, ícone
	e service worker por conta própria, e essa resposta, ao chegar depois do login, apagava a sessão do aparelho."""
	cookies = getattr(getattr(frappe.local, "cookie_manager", None), "cookies", {})
	if cookies.get("sid", {}).get("value") == "Guest":
		for nome in ("sid", "user_id", "full_name", "system_user", "user_image"):
			cookies.pop(nome, None)


def sem_sessao(response):
	"""after_request: diz ao app que a recusa é por não haver sessão (ela acabou, ou outro aparelho passou a emitir).
	Sem isto, o 403 é igual ao de quem está logado e não tem permissão."""
	if response.status_code in (401, 403) and getattr(frappe.session, "user", None) == "Guest":
		response.headers["X-Rota-Sem-Sessao"] = "1"


def pessoa_do_cpf(cpf, destino):
	nome = frappe.db.get_value("Pessoa", {"cpf": cpf})
	if nome:
		return frappe.get_doc("Pessoa", nome)
	pessoa = frappe.get_doc({"doctype": "Pessoa", "cpf": cpf, "email": destino})
	pessoa.insert(ignore_permissions=True)
	# O usuário do Frappe é técnico e não leva o CPF: o id dele vai para cookies e logs. O domínio
	# .localhost (RFC 6761) nunca sai para a rede; o Frappe recusa .invalid fora dos testes.
	usuario = frappe.get_doc(
		{
			"doctype": "User",
			"email": f"{pessoa.name}@pessoa.localhost",
			"first_name": _("Caminhoneiro"),
			"user_type": "Website User",
			"send_welcome_email": 0,
		}
	).insert(ignore_permissions=True)
	pessoa.db_set("usuario", usuario.name)
	return pessoa


def bloquear(motivo, cpf, destino, mensagem):
	auditoria.registrar("Login bloqueado", mudanca={"motivo": motivo, "destino": destino}, cpf=cpf)
	return recusar(429, mensagem)


def recusar(status, mensagem):
	# Sem exceção, para a requisição fazer commit do contador e do Evento de Auditoria.
	frappe.local.response.http_status_code = status
	return {"erro": mensagem}


def _hmac(cpf, codigo, chave=None):
	# A chave do aparelho entra no HMAC: o código da retomada não vale em outro aparelho.
	texto = f"{cpf}:{codigo}" + (f":{chave}" if chave else "")
	return hmac.new(get_encryption_key().encode(), texto.encode(), hashlib.sha256).hexdigest()


def _mascarar(destino):
	usuario, dominio = destino.split("@", 1)
	return f"{usuario[0]}***@{dominio}"


