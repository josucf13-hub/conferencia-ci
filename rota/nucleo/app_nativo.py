"""Os apps instalados no Android e no iPhone (#99, #126): login por OAuth 2 com PKCE (ADR 0003), no OAuth do Frappe.

São dois, do mesmo projeto Expo: `frete` (com a emissão dentro) e `nota` (só a emissão). Cada um tem o próprio
cliente OAuth e o próprio endereço de volta. O app abre a tela Entrar no navegador do celular
(front/src/servidor.native.ts). Quem entra com CPF e código toca em voltar ao app, e o `authorize` do Frappe
devolve o código de autorização no endereço de volta, que o app troca pelo token. O Desk mostra os clientes em
OAuth Client.

De qual app é a requisição quem diz é o cliente do token (`app`), nunca um parâmetro do aparelho. O navegador
ocupa o lugar do app `nota`.
"""

import frappe
from frappe import _
from frappe.sessions import clear_sessions

from rota.nucleo import adaptadores, certificado, papel_ativo
from rota.nucleo.doctype.operadora_do_app import operadora_do_app
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada

FRETE, NOTA = "frete", "nota"
CLIENTES = {FRETE: "bom-trecho-app", NOTA: "bom-trecho-nota-app"}
VOLTAS = {FRETE: "bomtrecho://entrar", NOTA: "bomtrechonota://entrar"}  # o `scheme` de cada um em front/app.config.js
NOMES = {FRETE: "Fechou Frete (app)", NOTA: "Nota Fácil Caminhoneiro (app)"}
PRAZO = 600  # segundos entre digitar o código do login e tocar em voltar ao app


def clientes():
	"""Cria o OAuth Client de cada app, se não houver (after_migrate). O segredo não serve: quem prova é o PKCE."""
	for qual, nome in CLIENTES.items():
		if frappe.db.exists("OAuth Client", nome):
			continue
		doc = frappe.get_doc(
			{
				"doctype": "OAuth Client",
				"app_name": NOMES[qual],
				"scopes": "all",
				"redirect_uris": VOLTAS[qual],
				"default_redirect_uri": VOLTAS[qual],
				"grant_type": "Authorization Code",
				"response_type": "Code",
				"token_endpoint_auth_method": "None",
				"skip_authorization": 1,  # quem confirma é a pessoa, no código e no toque de voltar (`conferir_login`)
				"allowed_roles": [{"role": "All"}],
			}
		)
		doc.insert(ignore_permissions=True, set_name=nome)


def app():
	"""De qual app é esta sessão: `frete` ou `nota`, pelo cliente OAuth do token. Sem token (navegador), `nota`."""
	token = _token()
	if not token:
		return NOTA
	do_token = frappe.db.get_value("OAuth Bearer Token", token, "client")
	for qual, nome in CLIENTES.items():
		if nome == do_token:
			return qual
	frappe.throw(_("Volte ao app e toque em Entrar de novo."), frappe.PermissionError)


def sessao():
	"""O nome da sessão deste app, para o que só vale enquanto ela durar (o celular dos avisos, #121)."""
	return _token()


def aberta(sessao):
	return frappe.db.get_value("OAuth Bearer Token", sessao, "status") == "Active"


def _token():
	"""O token que abriu esta sessão, ou None. Não basta o cabeçalho: um token recusado junto com o cookie deixa
	valer a sessão do cookie, que é a única em que o Frappe guarda um sid diferente do usuário."""
	if not getattr(frappe.local, "request", None) or frappe.session.sid != frappe.session.user:
		return None
	tipo, _espaco, token = frappe.get_request_header("Authorization", "").partition(" ")
	return token if tipo.lower() == "bearer" else None


def acabou_de_entrar():
	"""Depois do código do login: esta sessão pode dar um token ao app, uma vez."""
	frappe.cache.set_value(_marca(), 1, expires_in_sec=PRAZO)


def conferir_login(doc, _evento=None):
	"""Na criação do código de autorização: só com PKCE e logo depois do código do login. Sem isto, qualquer
	app do celular que usasse o mesmo endereço de volta pegaria a conta de quem já está logado no navegador,
	e uma sessão do Desk viraria um token sem o segundo fator."""
	if doc.client not in CLIENTES.values():
		return
	_exigir_a_notificacao(doc.client)
	if doc.code_challenge_method != "s256" or not frappe.cache.delete(frappe.cache.make_key(_marca())):
		frappe.throw(_("Volte ao app e toque em Entrar de novo."), frappe.PermissionError)


def conferir_renovacao(doc, _evento=None):
	"""Na criação do token: a renovação só serve ao app que a recebeu. O Frappe não confere isso, e sem a
	checagem um app trocaria o token dele por um do outro."""
	_exigir_a_notificacao(doc.client)
	for renovada in renovadas():
		if frappe.db.get_value("OAuth Bearer Token", renovada, "client") != doc.client:
			frappe.throw(_("Volte ao app e toque em Entrar de novo."), frappe.PermissionError)


def _exigir_a_notificacao(cliente):
	"""O app do Frete não abre no ambiente sem adaptador da notificação do celular: quem o instala conta com ela (#127)."""
	if cliente == CLIENTES[FRETE] and not adaptadores.pronta("celular"):
		frappe.throw(_("O app do Fechou Frete ainda não está aberto. Entre pelo navegador do celular: o Frete é o mesmo."), frappe.PermissionError)


def renovadas():
	"""Os tokens que este pedido de token novo substitui; None no lugar da renovação que não existe."""
	pedido = getattr(frappe.local, "request", None)
	return [frappe.db.get_value("OAuth Bearer Token", {"refresh_token": r}) for r in (pedido.values.getlist("refresh_token") if pedido else ())]


def encerrar_sessoes(usuario, menos_a_atual=False, app=None):
	"""As sessões do navegador e os tokens dos dois apps, ou só as do lugar de um `app` (o navegador é do `nota`).
	O token revogado também não renova, e o código de autorização ainda não trocado não vira token."""
	if app != FRETE:
		clear_sessions(usuario, keep_current=menos_a_atual, force=True)
	do_app = {"client": CLIENTES[app]} if app else {}
	frappe.db.set_value("OAuth Authorization Code", {"user": usuario, "validity": "Valid", **do_app}, "validity", "Invalid")
	filtro = {"user": usuario, "status": "Active", **do_app}
	if menos_a_atual and (atual := _token()):
		filtro["name"] = ["!=", atual]
	if encerradas := frappe.get_all("OAuth Bearer Token", filtro, pluck="name"):
		frappe.db.delete("Celular do Aviso", {"sessao": ["in", encerradas]})  # sem sessão, sem notificação (#121)
	frappe.db.set_value("OAuth Bearer Token", filtro, "status", "Revoked")


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method  # o mesmo que o index.html já mostra
def inicio():
	"""O que toda tela precisa saber antes do login. Na web vai no index.html (rota/web.py). `papel`: em qual a pessoa
	logada está, se a chave dos vários papéis estiver ligada (#122)."""
	eu = papel_ativo.atual()
	return {
		"marca": certificado.marca_da_conta(),
		"termos": texto_legal.falta_aceitar(),
		"suporte": operadora_do_app.contato(),
		"frete": bool(frappe.db.get_single_value(adaptadores.CONFIG, "frete_ligado")),  # #92: mostra a entrada
		**({"papel": eu.chave} if eu else {}),
	}


@frappe.whitelist(methods=["GET"])
def conta():
	"""A situação da conta, que na web vem na resposta do login e no app não cabe na volta do OAuth. `usuario` é o do cookie
	`user_id` da web, sem dado pessoal: diz ao app se o que ficou guardado no aparelho é de quem entrou."""
	return {"situacao": frappe.db.get_value("Pessoa", exigir_logada().name, "situacao"), "usuario": frappe.session.user}


def _marca():
	return f"rota:app:entrou:{frappe.session.sid}"
