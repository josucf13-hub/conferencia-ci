"""WhatsApp: canal opcional, desligado de início, ligado no Desk (`whatsapp_ativo`) com a conta Meta (#76).

Ligado, é o canal preferido do código de acesso e do lembrete do MDF-e para o Caminhoneiro que aceitou em Eu
(`whatsapp_aceito`), com e-mail de reserva se o envio falhar. A Meta só permite mensagem a quem deu opt-in
(Política do WhatsApp Business, seção 1), e o aceite se desfaz no mesmo lugar (LGPD art. 8º, § 5º).

Fora da janela de 24 horas a Meta só entrega mensagem de modelo aprovado: cada envio diz qual `modelo` usa
(nomes na Configuração do Emissor) e os `parametros` dele. O Simulado guarda o texto num WhatsApp Simulado.
"""

import re

import frappe
import requests
from frappe import _

from rota.nucleo import adaptadores, correio

CODIGO, LEMBRETE, AVISO = "codigo", "lembrete", "aviso"
# Versão dos exemplos da documentação da Meta em 24/12/2026 (Cloud API, copy code e upload de mídia).
GRAPH = "https://graph.facebook.com/v27.0"


def ligado():
	return bool(frappe.db.get_single_value(adaptadores.CONFIG, "whatsapp_ativo"))


def enviar(numero, texto, anexos=(), modelo=AVISO, parametros=None):
	"""`anexos`: lista de (nome do arquivo, bytes). `parametros`: os do modelo; o padrão é o próprio texto."""
	if not ligado():
		frappe.throw(_("O envio por WhatsApp não está ligado. Use o e-mail."))
	adaptadores.adaptador("whatsapp").enviar(numero, texto, anexos, modelo, parametros or [texto])


def celular_aceito(pessoa):
	"""O celular do Caminhoneiro da `pessoa` se o canal está ligado e ele aceitou; senão None."""
	if not ligado():
		return None
	return frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa, "whatsapp_aceito": 1}, "celular") or None


def ou_email(pessoa, email, modelo_de_email, dados, texto, modelo, parametros):
	"""`texto` no WhatsApp de quem aceitou; se não der, o e-mail pelo modelo com os `dados`. Devolve o celular usado, ou None se foi por e-mail."""
	celular = celular_aceito(pessoa)
	if celular and tentar(celular, texto, modelo=modelo, parametros=parametros):
		return celular
	correio.enviar(email, modelo_de_email, dados)
	return None


def tentar(celular, texto, modelo=AVISO, parametros=None):
	"""Envia se der; quem chama já mandou (ou manda) o e-mail. Devolve se saiu pelo WhatsApp."""
	try:
		enviar(celular, texto, modelo=modelo, parametros=parametros)
		return True
	except frappe.ValidationError:
		frappe.clear_last_message()  # a reserva cobre: a falha não vira erro na tela
		frappe.log_error(f"WhatsApp: {modelo} caiu no e-mail")
		return False


class Simulado(adaptadores.Simulador):
	nome = "WhatsApp"
	respostas = ("Entregar", "Falha no envio")
	chave = "whatsapp_ativo"

	def enviar(self, numero, texto, anexos=(), modelo=AVISO, parametros=None):
		if self.proxima_resposta() == "Falha no envio":
			frappe.throw(_("Não conseguimos enviar pelo WhatsApp agora. Tente de novo em alguns minutos."))
		frappe.get_doc(
			{
				"doctype": "WhatsApp Simulado",
				"numero": numero,
				"texto": texto,
				"anexos": "\n".join(n for n, _c in anexos),
			}
		).insert(ignore_permissions=True)


class CloudApi(adaptadores.Real):
	"""A Cloud API da Meta: mensagem de modelo em POST /{número}/messages, PDF antes em POST /{número}/media.

	Formatos dos exemplos oficiais (developers.facebook.com, documentation/business-messaging/whatsapp):
	authentication-templates/copy-code-button (código no corpo e no botão url de índice "0"),
	templates/template-media (parâmetros de cabeçalho e corpo), business-phone-numbers/media (upload),
	business-phone-numbers/phone-numbers (GET do número) e support/error-codes (corpo do erro).
	"""

	MODELOS = {
		CODIGO: "whatsapp_modelo_codigo",
		LEMBRETE: "whatsapp_modelo_lembrete",
		AVISO: "whatsapp_modelo_aviso",
		"documento": "whatsapp_modelo_documento",
	}

	def __init__(self, integracao="whatsapp", url=GRAPH):
		super().__init__(integracao)
		config = frappe.get_doc(adaptadores.CONFIG)
		token = config.get_password("whatsapp_token", raise_exception=False)
		if not (token and config.whatsapp_numero_id):
			frappe.throw(_("O WhatsApp está sem token ou número. Configure antes de sair do modo Simulado."))
		self.url = f"{url.rstrip('/')}/{config.whatsapp_numero_id}"
		self.idioma = config.whatsapp_idioma or "pt_BR"
		self.sessao = requests.Session()
		self.sessao.headers.update({"Authorization": f"Bearer {token}"})

	@classmethod
	def pendencias(cls, config):
		faltas = [] if config.get_password("whatsapp_token", raise_exception=False) else ["whatsapp_token"]
		faltas += [c for c in ("whatsapp_numero_id", *cls.MODELOS.values()) if not config.get(c)]
		return [_(config.meta.get_label(c)) for c in faltas]

	def testar(self):
		numero = self._chamar("GET", "")
		return _("Conectou no número {0} ({1}).").format(
			numero.get("display_phone_number"), numero.get("verified_name")
		)

	def enviar(self, numero, texto, anexos=(), modelo=AVISO, parametros=None):
		parametros = parametros or [texto]
		if anexos:
			for nome, conteudo in anexos:
				midia = self._chamar(
					"POST", "/media", data={"messaging_product": "whatsapp"},
					files={"file": (nome, conteudo, "application/pdf")},
				)["id"]  # fmt: skip
				cabecalho = {
					"type": "header",
					"parameters": [{"type": "document", "document": {"id": midia, "filename": nome}}],
				}
				self._modelo(numero, "documento", [cabecalho, _corpo(parametros)])
			return
		componentes = [_corpo(parametros)]
		if modelo == CODIGO:  # o botão Copiar código leva o código de novo
			componentes.append(
				{"type": "button", "sub_type": "url", "index": "0", "parameters": [_texto(parametros[0])]}
			)
		self._modelo(numero, modelo, componentes)

	def _modelo(self, numero, modelo, componentes):
		campo = self.MODELOS[modelo]
		nome = frappe.db.get_single_value(adaptadores.CONFIG, campo)
		if not nome:
			rotulo = frappe.get_meta(adaptadores.CONFIG).get_label(campo)
			frappe.throw(_("Falta no Desk o nome do modelo de WhatsApp: {0}.").format(_(rotulo)))
		self._chamar("POST", "/messages", json={
			"messaging_product": "whatsapp",
			"recipient_type": "individual",
			"to": "55" + numero,  # o celular fica com DDD e só dígitos (Caminhoneiro e Motorista)
			"type": "template",
			"template": {"name": nome, "language": {"code": self.idioma}, "components": componentes},
		})  # fmt: skip

	def _chamar(self, metodo, caminho, **kwargs):
		try:
			resposta = self.sessao.request(metodo, self.url + caminho, timeout=15, **kwargs)
			if not resposta.ok:
				frappe.log_error(f"WhatsApp: {metodo} {caminho} recusado", _recusa_da_meta(resposta))
				frappe.throw(
					_("Não conseguimos enviar pelo WhatsApp agora. Tente de novo em alguns minutos.")
				)
			return resposta.json()
		except requests.RequestException, ValueError:
			frappe.log_error(f"WhatsApp: {metodo} {caminho} falhou")
			frappe.throw(_("Não conseguimos enviar pelo WhatsApp agora. Tente de novo em alguns minutos."))


def _recusa_da_meta(resposta):
	"""Só o que identifica a recusa: o corpo da Meta pode trazer o celular e os parâmetros (revisão de padrões C)."""
	try:
		erro = resposta.json().get("error") or {}
	except ValueError, AttributeError:
		erro = {}
	return frappe.as_json({"status": resposta.status_code, **{c: erro.get(c) for c in ("code", "error_subcode", "type", "fbtrace_id")}})


def _texto(valor):
	# A Meta recusa parâmetro com quebra de linha, tabulação ou mais de 4 espaços seguidos (mensagem do erro
	# relatada em fóruns; a página oficial de erros não traz o texto).
	return {"type": "text", "text": re.sub(r"\s+", " ", str(valor)).strip()}


def _corpo(parametros):
	return {"type": "body", "parameters": [_texto(p) for p in parametros]}
