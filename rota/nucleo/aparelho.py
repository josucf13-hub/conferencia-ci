"""Aparelho registrado (#63): só o aparelho que enviou o certificado ou o arquivo de chaves emite.

Vale uma chave ativa por app e por pessoa (#126): quem tem o app do Frete e o da Nota emite pelos dois. O app é o
de `app_nativo.app` (o cliente OAuth do token); o navegador ocupa o lugar do app da Nota. Registrar um aparelho
novo troca só a chave daquele app; `bloquear` (perda ou roubo) derruba as duas.

No envio, o navegador gera um par ECDSA P-256 WebCrypto não exportável, guardado no IndexedDB, e manda só
a chave pública (SPKI em base64), que `registrar` guarda. Um aparelho novo só lê até reenviar.

Para quem implementa uma ação que exige o aparelho (emitir, cancelar, carta de correção, encerrar CIOT,
incluir condutor): o front pede `desafio`, assina `mensagem(desafio, acao, referencia)` e manda no
cabeçalho X-Rota-Aparelho; a ação chama `exigir(acao, referencia)` na requisição, antes de enfileirar
o job. É a checagem única de "este aparelho pode emitir".

Aparelho novo sem o arquivo à mão: `emitir_por_este`. Quem acabou de entrar com o código do e-mail só toca no
botão; a sessão mais antiga pede outro código (`pedir_codigo`, preso à chave deste aparelho), para uma sessão
roubada não virar aparelho que emite.

O PIN de 6 números é uma proteção a mais, desligada por padrão (Josué, 30/12/2026): a pessoa liga e desliga em Eu
(`pedir_pin`), pelo aparelho que emite. Ligado, o aparelho novo pede o código e o PIN. O servidor guarda só o hash
do Frappe para senha (pbkdf2 no __Auth). 5 erros travam este caminho até a pessoa reenviar o certificado ou o
arquivo de chaves, que também troca o PIN.
"""

import base64
import binascii
import secrets
from datetime import timedelta

import frappe
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_public_key
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime
from frappe.utils.password import Auth, check_password, remove_encrypted_password, update_password

from rota.nucleo import app_nativo, auditoria, correio, entrar, modelos_de_email
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada

CABECALHO = "X-Rota-Aparelho"
VALIDADE_DO_DESAFIO = 120  # segundos
SO_LE = (
	"Este aparelho só lê. Para emitir daqui, toque em Emitir por este aparelho, em Aparelho que emite."
)
DESAFIO_VENCIDO = "A confirmação deste aparelho expirou. Tente de novo."
CHAVE_INVALIDA = "Não conseguimos registrar este aparelho. Atualize a página e envie de novo."
ERROS_DO_PIN = 5  # como entrar.TENTATIVAS
PROVAS = ("certificado", "arquivo de chaves")  # as que destravam e trocam o PIN
COM_PIN = "código e PIN"
CONVITE = "convite"  # da equipe da Empresa
CODIGO = "código por e-mail"
ENTRADA_RECENTE = timedelta(minutes=10)  # o código que abriu a sessão ainda vale como prova
ENTRE_DE_NOVO = "Por segurança, saia, entre de novo com o código do e-mail e repita aqui em até 10 minutos."
PECA_O_CODIGO = "Já faz tempo que você entrou. Peça o código do e-mail para emitir por este aparelho."
CRIE_O_PIN = "Crie um PIN de 6 números."
PIN_FRACO = "Escolha um PIN de 6 números sem repetição, sequência ou trecho do seu CPF."
PIN_TRAVADO = (
	"O PIN foi errado 5 vezes e este caminho travou. Para emitir daqui, envie de novo o seu certificado A1 "
	"(ou o arquivo de chaves) em Aparelho que emite; lá você pode criar um PIN novo."
)


def mensagem(desafio, acao, referencia):
	"""O texto que o aparelho assina: liga a assinatura ao desafio, à ação e ao documento."""
	return f"{desafio}\n{acao}\n{referencia}"


@frappe.whitelist(methods=["POST"])
def desafio():
	"""Desafio de uso único, por 2 minutos, para o aparelho assinar a próxima ação."""
	exigir_logada()
	valor = secrets.token_urlsafe(32)
	frappe.cache.set_value(_chave(valor), 1, expires_in_sec=VALIDADE_DO_DESAFIO)
	return {"desafio": valor}


@frappe.whitelist(methods=["GET"])
def meu_aparelho():
	"""A chave pública do aparelho que emite por este app; o front compara com a dele para mostrar "só lê". `pin`:
	a proteção está ligada; `pede_codigo`: este aparelho só passa a emitir com um código novo do e-mail."""
	pessoa = exigir_logada().name
	ativo = _ativo(pessoa, ["chave_publica", "descricao", "registrado_em"]) or frappe._dict()
	return {
		"chave_publica": ativo.chave_publica,
		"nome": ativo.descricao,
		"registrado_em": ativo.registrado_em,
		"pin": tem_pin(pessoa),
		"pede_codigo": tem_pin(pessoa) or not _acabou_de_entrar(),
		"pin_travado": _travado(pessoa),
	}


@frappe.whitelist(methods=["POST"])
def pedir_codigo(chave_aparelho: str):
	"""Aparelho novo: código por e-mail só para registrar este aparelho. Não serve para entrar."""
	pessoa = exigir_logada()
	conferir_chave(chave_aparelho)
	_conferir_caminho(pessoa.name)
	cpf, email = frappe.db.get_value("Pessoa", pessoa.name, ["cpf", "email"])
	return entrar.enviar_codigo(cpf, email, entrar.APARELHO, chave_aparelho)


@frappe.whitelist(methods=["POST"])
def emitir_por_este(chave_aparelho: str, codigo: str | None = None, pin_secret: str | None = None):
	"""Este aparelho passa a ser o que emite por este app; o anterior é desconectado. Basta ter acabado de entrar ou mandar o
	código de `pedir_codigo`; com a proteção ligada, o código e o PIN."""
	frappe.local.form_dict.pop("pin_secret", None)
	pessoa = exigir_logada().name
	conferir_chave(chave_aparelho)
	_conferir_caminho(pessoa)
	com_pin = tem_pin(pessoa)
	if com_pin or not _acabou_de_entrar():
		if not codigo:
			return entrar.recusar(401, _(PECA_O_CODIGO))
		cpf = frappe.db.get_value("Pessoa", pessoa, "cpf")
		_pedido, recusa = entrar.usar_codigo(cpf, codigo, {"prova": entrar.APARELHO}, chave_aparelho)
		if recusa:
			return recusa
	if com_pin and (recusa := pin_errado(pessoa, pin_secret, _("PIN errado. Peça outro código e tente de novo."))):
		return recusa
	registrar(pessoa, chave_aparelho, COM_PIN if com_pin else CODIGO)
	return meu_aparelho()


@frappe.whitelist(methods=["POST"])
def pedir_pin(ligado: int, pin_secret: str | None = None):
	"""Liga (cria o PIN) ou desliga (confere o PIN atual) a proteção "Pedir PIN para emitir em outro celular". Só
	pelo aparelho que emite: uma sessão roubada não tranca o dono nem gasta as tentativas dele."""
	frappe.local.form_dict.pop("pin_secret", None)
	pessoa = exigir_logada().name
	exigir("Pedir PIN", "conta")
	_conferir_caminho(pessoa)
	if cint(ligado) and not tem_pin(pessoa):
		if not pin_secret:
			frappe.throw(_(CRIE_O_PIN))
		_gravar_pin(frappe.get_doc("Pessoa", pessoa), pin_secret)
	elif not cint(ligado) and tem_pin(pessoa):
		if recusa := pin_errado(pessoa, pin_secret):
			return recusa
		apagar_pin(pessoa)
		auditoria.registrar("PIN desligado", documento=frappe.get_doc("Pessoa", pessoa))
	return meu_aparelho()


def _acabou_de_entrar():
	"""A sessão nasceu do código do e-mail há menos de 10 minutos. A da equipe que entrou como a pessoa não conta."""
	sessao = frappe.session.data or {}
	criada = sessao.get("creation")
	return bool(criada) and not sessao.get("impersonated_by") and now_datetime() - get_datetime(criada) < ENTRADA_RECENTE


def exigir_entrada_recente(pessoa, chave_publica):
	"""Para o que registra o aparelho sem o arquivo, o código nem o PIN (o convite e o certificado do parceiro)."""
	ativo = _ativo(pessoa, ["chave_publica"])
	if not (ativo and ativo.chave_publica == chave_publica) and not _acabou_de_entrar():
		frappe.throw(_(ENTRE_DE_NOVO), frappe.PermissionError)


def pin_errado(pessoa, pin_secret, recado=None):
	"""Confere o PIN guardado: devolve a recusa (e conta o erro) ou None. Travado, nem confere."""
	_conferir_caminho(pessoa)
	try:
		check_password(pessoa, str(pin_secret or ""), "Pessoa", "pin", delete_tracker_cache=False)
	except frappe.AuthenticationError:
		return _errou_pin(pessoa, recado)
	frappe.db.set_value("Pessoa", pessoa, "pin_erros", 0)


def exigir(acao, referencia, assinatura=None):
	"""Recusa (PermissionError com a mensagem para a pessoa) se a requisição não vier assinada pelo
	aparelho registrado da pessoa logada neste app. Devolve o nome do Aparelho, para a auditoria da ação.

	`assinatura` é "desafio.assinatura em base64" (r e s de 32 bytes, como o WebCrypto devolve); por
	padrão vem do cabeçalho X-Rota-Aparelho.
	"""
	if assinatura is None and getattr(frappe.local, "request", None):
		assinatura = frappe.get_request_header(CABECALHO)
	valor, _ponto, assinada = (assinatura or "").partition(".")
	if not valor:  # o navegador sem o par de chaves não assina: tentar de novo não resolve
		frappe.throw(_(SO_LE), frappe.PermissionError)
	# delete devolve quantas chaves apagou: o desafio só vale uma vez, mesmo com duas requisições juntas.
	if not frappe.cache.delete(frappe.cache.make_key(_chave(valor))):
		frappe.throw(_(DESAFIO_VENCIDO), frappe.PermissionError)
	ativo = _ativo(exigir_logada().name, ["name", "chave_publica"])
	if not (ativo and _confere(ativo.chave_publica, assinada, mensagem(valor, acao, referencia))):
		frappe.throw(_(SO_LE), frappe.PermissionError)
	return ativo.name


def registrar(pessoa, chave_publica, prova="certificado", pin_secret=None):
	"""No envio do certificado ou do arquivo de chaves (`prova`: "certificado" ou "arquivo de chaves"), no
	convite da equipe (CONVITE), só com o código (CODIGO) ou com o código e o PIN (COM_PIN): este aparelho passa a ser
	o que emite pela `pessoa` (nome) neste app. O anterior do mesmo app é desconectado (as outras sessões desse app
	caem) e a pessoa é avisada; o outro app segue como está. A chave que já emite pelo outro app é recusada. O
	certificado e o arquivo de chaves destravam o PIN e, com `pin_secret`, trocam (valide antes com `conferir_pin`).
	"""
	conferir_chave(chave_publica)
	app = app_nativo.app()
	if prova in PROVAS:
		_destravar(pessoa, pin_secret)
	ativos = _ativos(pessoa)
	if mesma := next((a for a in ativos if a.chave_publica == chave_publica), None):
		if mesma.app != app:
			frappe.throw(_(CHAVE_INVALIDA))  # cada app tem a própria chave
		return  # o mesmo aparelho (renovação)
	anteriores = [a.name for a in ativos if a.app == app]
	navegador = frappe.get_request_header("User-Agent") if getattr(frappe.local, "request", None) else None
	novo = frappe.get_doc(
		{
			"doctype": "Aparelho",
			"pessoa": pessoa,
			"app": app,
			"chave_publica": chave_publica,
			"descricao": nome_curto(navegador),
			"registrado_em": now_datetime(),
		}
	).insert(ignore_permissions=True)
	auditoria.registrar("Aparelho registrado", mudanca={"app": app, "anteriores": anteriores}, documento=novo)
	usuario, email = frappe.db.get_value("Pessoa", pessoa, ["usuario", "email"])
	if anteriores:
		desconectar(pessoa, por=novo)
		app_nativo.encerrar_sessoes(usuario, menos_a_atual=True, app=app)
	from rota.nucleo import cadastro  # cadastro importa empresa, que importa este

	primeiro = not anteriores and prova != COM_PIN
	correio.enviar(
		email,
		modelos_de_email.PRIMEIRO_APARELHO if primeiro else modelos_de_email.OUTRO_APARELHO,
		{"prova": prova, "trocou": bool(anteriores), "aparelho": novo.descricao or _("Não identificado"), "quando": correio.agora(), "cnta": cadastro.cnta_ativa()},
	)


def nome_curto(navegador):
	"""O aparelho pelo User-Agent, que não fica guardado: "Android, Chrome", "iPhone, Safari"; None se não der para saber."""
	# shortcut: o iPad se apresenta como Mac e sai "Computador"; distinguir pediria o front mandar os toques da tela.
	def achar(marcas):
		return next((nome for marca, nome in marcas if marca in (navegador or "")), None)

	tipo = achar((
		("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
		("Windows", "Computador"), ("Macintosh", "Computador"), ("X11", "Computador"),
	))  # fmt: skip
	programa = achar((  # todos dizem Safari, e quase todos dizem Chrome: os outros vêm antes
		("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"),
		("FxiOS", "Firefox"), ("CriOS", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari"),
	))  # fmt: skip
	return ", ".join(p for p in (tipo, programa) if p) if tipo else None


def conferir_pin(pin_secret, cpf):
	"""Recusa o PIN que não tenha 6 números ou seja óbvio: repetição, sequência ou trecho do CPF. Sem PIN, nada a conferir."""
	if not pin_secret:
		return
	pin = pin_secret if isinstance(pin_secret, str) else ""
	if not (len(pin) == 6 and pin.isascii() and pin.isdigit()) or _obvio(pin) or pin in cpf:
		frappe.throw(_(PIN_FRACO))


def _obvio(pin):
	passos = {int(b) - int(a) for a, b in zip(pin, pin[1:])}
	return passos in ({0}, {1}, {-1}) or pin[:3] == pin[3:] or pin[:2] * 3 == pin


def tem_pin(pessoa):
	return bool(
		frappe.qb.from_(Auth)
		.select(Auth.name)
		.where((Auth.doctype == "Pessoa") & (Auth.name == pessoa) & (Auth.fieldname == "pin"))
		.run()
	)


def apagar_pin(pessoa):
	"""Ao desligar a proteção e na retomada da conta: o PIN de quem estava antes não vale para o dono."""
	remove_encrypted_password("Pessoa", pessoa, "pin")
	frappe.db.set_value("Pessoa", pessoa, "pin_erros", 0)


def _travado(pessoa):
	return (frappe.db.get_value("Pessoa", pessoa, "pin_erros") or 0) >= ERROS_DO_PIN


def _conferir_caminho(pessoa):
	if _travado(pessoa):
		frappe.throw(_(PIN_TRAVADO))


def _errou_pin(pessoa, recado=None):
	erros = (frappe.db.get_value("Pessoa", pessoa, "pin_erros", for_update=True) or 0) + 1
	frappe.db.set_value("Pessoa", pessoa, "pin_erros", erros)
	doc = frappe.get_doc("Pessoa", pessoa)
	auditoria.registrar("PIN errado", mudanca={"erros": erros}, documento=doc)
	if erros < ERROS_DO_PIN:
		return entrar.recusar(401, recado or _("PIN errado. Tente de novo."))
	auditoria.registrar("PIN travado", documento=doc)
	return entrar.recusar(403, _(PIN_TRAVADO))


def _destravar(pessoa, pin_secret):
	doc = frappe.get_doc("Pessoa", pessoa)
	if erros := doc.pin_erros:
		doc.db_set("pin_erros", 0)
		if erros >= ERROS_DO_PIN:
			auditoria.registrar("PIN destravado", documento=doc)
	if pin_secret:
		_gravar_pin(doc, pin_secret)


def _gravar_pin(doc, pin_secret):
	conferir_pin(pin_secret, doc.cpf)
	acao = "PIN trocado" if tem_pin(doc.name) else "PIN criado"
	update_password(doc.name, pin_secret, "Pessoa", "pin")
	auditoria.registrar(acao, documento=doc)


@frappe.whitelist(methods=["POST"])
def perdi():
	"""Perda ou roubo do celular, pela própria pessoa, de qualquer aparelho em que ela entrou. Este continua
	aberto, mas também só lê até registrar de novo."""
	pessoa = exigir_logada().name
	bloquear(pessoa)
	auditoria.registrar("Perda ou roubo do celular", documento=frappe.get_doc("Pessoa", pessoa))
	return meu_aparelho()


def bloquear(pessoa):
	"""Perda, roubo ou saída da equipe: a `pessoa` para de emitir pelos dois apps e sai dos dois, menos desta
	sessão, se for dela."""
	desconectar(pessoa)
	if usuario := frappe.db.get_value("Pessoa", pessoa, "usuario"):  # vazio, o Frappe encerraria as de quem pediu
		app_nativo.encerrar_sessoes(usuario, menos_a_atual=True)


def desconectar(pessoa, por=None):
	"""Os aparelhos ativos da `pessoa` passam a Desconectado (só leem), cada um com o seu Evento de Auditoria:
	os dois apps, ou só o app do Aparelho `por`, que os substitui."""
	agora = now_datetime()
	for a in _ativos(pessoa):
		if por and (a.name == por.name or a.app != por.app):
			continue
		frappe.db.set_value("Aparelho", a.name, {"situacao": "Desconectado", "desconectado_em": agora})
		auditoria.registrar(
			"Aparelho desconectado", mudanca={"por": por and por.name}, documento=frappe.get_doc("Aparelho", a.name)
		)


def _chave(valor):
	return f"rota:aparelho:desafio:{app_nativo.app()}:{frappe.session.user}:{valor}"


def _ativo(pessoa, campos):
	return frappe.db.get_value(
		"Aparelho", {"pessoa": pessoa, "situacao": "Ativo", "app": app_nativo.app()}, campos,
		as_dict=isinstance(campos, list), order_by="creation desc",
	)  # fmt: skip


def _ativos(pessoa):
	"""Os aparelhos ativos dos dois apps, com a Pessoa travada: de duas trocas juntas, a segunda espera e enxerga a
	chave da primeira, ou o banco a recusa e a pessoa tenta de novo."""
	frappe.db.get_value("Pessoa", pessoa, "name", for_update=True)
	campos = ["name", "app", "situacao", "chave_publica"]
	# Só pela Pessoa: com a situação no filtro, a trava poderia pegar os aparelhos ativos de todo mundo.
	todos = frappe.db.get_values("Aparelho", {"pessoa": pessoa}, campos, as_dict=True, for_update=True)
	return [a for a in todos if a.situacao == "Ativo"]


def conferir_chave(spki):
	try:
		chave = load_der_public_key(base64.b64decode(spki or "", validate=True))
	except ValueError, binascii.Error:
		chave = None
	if not (isinstance(chave, ec.EllipticCurvePublicKey) and isinstance(chave.curve, ec.SECP256R1)):
		frappe.throw(_(CHAVE_INVALIDA))
	# A mesma chave escrita de outro jeito (ponto comprimido) passaria por outra na comparação de `registrar`.
	if base64.b64encode(chave.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).decode() != spki:
		frappe.throw(_(CHAVE_INVALIDA))
	return chave


def _confere(spki, assinada, texto):
	try:
		bruta = base64.b64decode(assinada or "", validate=True)
		if len(bruta) != 64:
			return False
		r, s = int.from_bytes(bruta[:32]), int.from_bytes(bruta[32:])
		conferir_chave(spki).verify(encode_dss_signature(r, s), texto.encode(), ec.ECDSA(hashes.SHA256()))
		return True
	except ValueError, binascii.Error, InvalidSignature:
		return False
