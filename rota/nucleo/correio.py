"""Envio de e-mail: a fronteira com o mundo de fora, trocada pelo ambiente (#75).

Todo e-mail sai por um Email Template do Desk, que a equipe edita: o corpo dele só chama as PECAS, com os dados do
envio em `d` e os endereços do app por `link("/emissor/...")`, e a moldura fica em templates/emails/rota_email.html. O padrão de cada um mora nos módulos do hook
`rota_modelos_de_email` e entra no Desk só se faltar. Apagado ou quebrado lá, vale o padrão.

No Simulado (o padrão) o e-mail não sai para a rede: vira um E-mail Simulado, a mesma caixa que os
testes leem e que o Desk lista só no Simulado. Fora dele, vai pela fila de e-mail do Frappe, com a
conta de envio configurada no Desk.
"""

import re
from email.utils import formataddr

import frappe
from frappe import _
from frappe.utils import escape_html, get_url, now_datetime, strip_html
from frappe.utils.jinja import get_email_from_template

from rota.nucleo import adaptadores
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import identificacao
from rota.nucleo.doctype.texto_legal import texto_legal

MOLDURA = "rota_email"
# As do corpo, na ordem em que o modelo chama, e as do e-mail inteiro.
PECAS = ("estado", "titulo", "valor", "texto", "codigo", "dados", "anexos", "botao", "depois")
DO_EMAIL = ("marca", "previa", "rodape")


def modelos():
	"""{nome do Email Template: (assunto, corpo)} com os padrões de todos os módulos."""
	todos = {}
	for caminho in frappe.get_hooks("rota_modelos_de_email"):
		todos |= frappe.get_attr(caminho)
	return todos


def semear():
	"""Cria no Desk os modelos que faltam e atualiza os que ninguém editou. O editado nunca é tocado."""
	for nome, (assunto, corpo) in modelos().items():
		if atual := frappe.db.get_value("Email Template", nome, ["creation", "modified"], as_dict=True):
			if atual.creation == atual.modified:  # salvar no Desk muda o modified
				frappe.db.set_value("Email Template", nome, {"subject": assunto, "response_html": corpo}, update_modified=False)
		else:
			frappe.get_doc(
				{"doctype": "Email Template", "name": nome, "subject": assunto, "use_html": 1, "response_html": corpo}
			).insert(ignore_permissions=True)


def enviar(destino, modelo, dados, anexos=()):
	"""`modelo`: o nome do Email Template. `dados`: o `d` dele. `anexos`: lista de (nome do arquivo, bytes)."""
	assunto, email = montar(modelo, dados)
	caixa = EmailFrappe("email") if _de_verdade_no_simulado(destino) else adaptadores.adaptador("email")
	caixa.enviar(destino, assunto, email, anexos)


def chamado(destino, assunto, html, nome, responder_para, referencia, anexos=()):
	"""O chamado para o Helpdesk (#74), sem modelo nem moldura: vira o texto do ticket. No Simulado, só o de quem
	testa de fora (emails_de_verdade) sai, com a marca no assunto."""
	caixa = adaptadores.adaptador("email")
	if _de_verdade_no_simulado(responder_para):
		caixa, assunto = EmailFrappe("email"), f"[Homologação] {assunto}"
	caixa.chamado(destino, assunto, html, nome, responder_para, referencia, anexos)


def _de_verdade_no_simulado(destino):
	"""Quem testa o app de fora recebe o e-mail mesmo no Simulado, se está na Configuração e o Desk tem conta de envio."""
	lista = frappe.db.get_single_value(adaptadores.CONFIG, "emails_de_verdade") if adaptadores.simulado() else None
	return (destino or "").lower() in (lista or "").lower().split() and bool(_conta())


def montar(modelo, dados):
	"""(assunto, o que a MOLDURA recebe). O modelo do Desk; se faltar ou quebrar, o padrão do app."""
	padrao = modelos()[modelo]
	try:
		do_desk = frappe.get_doc("Email Template", modelo)
		assunto, email = _montar(do_desk.subject, do_desk.response_, dados)
		# Variável com nome errado sai "{{ d.x }}" no texto; e um código de acesso não pode sumir do e-mail.
		# A conferência usa os dados sem chaves: um nome com "{{" não é erro do modelo.
		titulo, conferido = _montar(do_desk.subject, do_desk.response_, _sem_chaves(dados))
		if "{{" in titulo + conferido["texto_puro"] or str(dados.get("codigo") or "") not in email["texto_puro"]:
			raise ValueError("o modelo não mostra todos os dados")
		get_email_from_template(MOLDURA, email)  # estado ou marca que não existe quebra aqui, e não no envio
		return assunto, email
	except Exception:
		frappe.clear_last_message()
		frappe.log_error(f"Modelo de e-mail com problema no Desk, saiu o padrão: {modelo}")
		return _montar(*padrao, dados)


def _sem_chaves(dado):
	if isinstance(dado, dict):
		return {k: _sem_chaves(v) for k, v in dado.items()}
	if isinstance(dado, list | tuple):
		return [_sem_chaves(v) for v in dado]
	return dado.replace("{", "") if isinstance(dado, str) else dado


def _montar(assunto, corpo, dados):
	usadas = []

	def peca(nome):
		def usar(*args):
			usadas.append((nome, args))
			return f"\x00{len(usadas) - 1}\x00"

		return usar

	contexto = {"d": dados, "link": get_url, **{nome: peca(nome) for nome in PECAS + DO_EMAIL}}
	# O modelo é do app ou do Email Template, que só o System Manager edita. O que a pessoa digita entra como dado.
	assunto = frappe.render_template(assunto, contexto, is_path=False)  # nosemgrep: frappe-ssti  # modelo do System Manager
	assunto = " ".join(assunto.split())
	corpo = frappe.render_template(corpo, contexto, is_path=False)  # nosemgrep: frappe-ssti  # modelo do System Manager
	partes, do_email = [], {"marca": "nota", "previa": "", "rodape": ""}
	for i, trecho in enumerate(re.split("\x00(\\d+)\x00", corpo)):
		if not i % 2:  # escrito fora das peças: vira parágrafo, para não sumir
			if solto := strip_html(trecho).strip():
				partes.append(("texto", (solto,)))
			continue
		nome, args = usadas[int(trecho)]
		if nome in DO_EMAIL:
			do_email[nome] = args[0]
		else:
			partes.append((nome, args))
	if not partes:
		raise ValueError("modelo sem corpo")
	operadora = identificacao()
	legais = [(texto_legal.TITULOS[e], get_url(f"/{e}")) for e in (texto_legal.TERMOS, "privacidade")]
	puro = [_em_texto(nome, args) for nome, args in partes] + [do_email["rodape"], operadora, *(f"{t}: {url}" for t, url in legais)]
	return assunto, {
		**do_email, "assunto": assunto, "partes": partes, "operadora": operadora, "legais": legais, "frase": _frase,
		"texto_puro": "\n\n".join(str(t) for t in puro if t), "imagens": get_url("/assets/rota/email"),
	}  # fmt: skip


def _em_texto(nome, args):
	if nome in ("dados", "anexos"):
		return "\n".join(f"{rotulo}: {dado}" for rotulo, dado in args[0])
	return args[1] if nome == "estado" else ": ".join(str(a) for a in args)


def agora():
	"""O momento do aviso, para a linha Quando: "26/12/2026, às 14h40"."""
	return now_datetime().strftime("%d/%m/%Y, às %Hh%M")


def _frase(texto):
	"""Escapado, com as quebras de linha, e sem partir CT-e ou e-mail no hífen."""
	texto = escape_html(str(texto)).replace("\n", "<br>")
	return re.sub(r"\b(e-mail|CT-e|MDF-e|NF-e|NFS-e)\b", r'<span style="white-space:nowrap">\1</span>', texto)


def apagar(destino):
	"""Os e-mails já enviados para `destino`, na exclusão da conta (#72)."""
	adaptadores.adaptador("email").apagar(destino)
	if adaptadores.simulado():
		EmailFrappe("email").apagar(destino)  # o de verdade, de quem testa de fora


class EmailSimulado(adaptadores.Simulador):
	nome = "E-mail"
	respostas = ("Entregar", "Falha no envio")

	def enviar(self, destino, assunto, email, anexos=()):
		if self.proxima_resposta() == "Falha no envio":
			frappe.throw(_("Não conseguimos enviar o e-mail agora. Tente de novo em alguns minutos."))
		html, texto = get_email_from_template(MOLDURA, email)
		frappe.get_doc(
			{"doctype": "E-mail Simulado", "destino": destino, "assunto": assunto, "texto": texto, "html": html,
			 "anexos": "\n".join(nome for nome, _conteudo in anexos) or None}
		).insert(ignore_permissions=True)  # fmt: skip

	def chamado(self, destino, assunto, html, nome, responder_para, referencia, anexos=()):
		if self.proxima_resposta() == "Falha no envio":
			raise OSError("Falha no envio, escolhida no simulador")
		frappe.get_doc(
			{"doctype": "E-mail Simulado", "destino": destino, "de": nome, "responder_para": responder_para, "assunto": assunto,
			 "texto": strip_html(html.replace("</p>", "</p>\n")).strip(), "html": html,
			 "anexos": "\n".join(nome for nome, _conteudo in anexos) or None}
		).insert(ignore_permissions=True)  # fmt: skip

	def apagar(self, destino):
		frappe.db.delete("E-mail Simulado", {"destino": destino})
		frappe.db.delete("E-mail Simulado", {"responder_para": destino})


class EmailFrappe(adaptadores.Real):
	def enviar(self, destino, assunto, email, anexos=()):
		frappe.sendmail(
			recipients=[destino], subject=assunto, template=MOLDURA, args=email, raw_html=True, add_css=False, now=True,
			attachments=[{"fname": nome, "fcontent": conteudo} for nome, conteudo in anexos],
		)  # fmt: skip

	def chamado(self, destino, assunto, html, nome, responder_para, referencia, anexos=()):
		"""Entra na fila do Frappe na mesma transação do Chamado; ela manda, tenta de novo e, se desiste, a equipe recebe um
		Alerta (alertas.conferir). O autor do ticket é o Reply-To: sem ele, a resposta iria para nao-responda@."""
		if falta := _falta_o_reply_to():
			frappe.throw(falta)
		frappe.sendmail(
			recipients=[destino], subject=assunto, message=html, raw_html=True, add_css=False,
			sender=formataddr((nome, frappe.db.get_value("Email Account", _conta(), "email_id"))), reply_to=responder_para,
			reference_doctype="Chamado", reference_name=referencia, redact_message_after_send=True,
			attachments=[{"fname": nome, "fcontent": conteudo} for nome, conteudo in anexos],  # só dentro da mensagem: sai com ela
		)  # fmt: skip

	def apagar(self, destino):
		# A fila do Frappe guarda o texto (e os anexos) de cada e-mail; sem isto, some em 31 dias (Log Settings).
		self._tirar_da_fila(frappe.get_all("Email Queue Recipient", {"recipient": destino}, pluck="parent", distinct=True))
		# O chamado vai para o suporte, com o nome e o e-mail da pessoa no cabeçalho. O que ainda não saiu fica: é um pedido dela.
		chamados = frappe.get_all("Chamado", {"pessoa.email": destino}, pluck="name")
		if chamados:
			self._tirar_da_fila(frappe.get_all("Email Queue", {"reference_doctype": "Chamado", "reference_name": ["in", chamados], "status": "Sent"}, pluck="name"))

	def _tirar_da_fila(self, nomes):
		for nome in nomes:  # o on_trash do Frappe só deixa o Administrator, e aqui quem pede é a pessoa
			frappe.delete_doc("Email Queue", nome, ignore_permissions=True, force=True, delete_permanently=True, ignore_on_trash=True)

	def testar(self):
		conta = _conta()
		if not conta:
			return _("Falta a conta de envio de e-mail no Desk.")
		frappe.get_doc("Email Account", conta).get_smtp_server().session
		return _("Conectou no servidor de e-mail de {0}.").format(conta)

	@classmethod
	def pendencias(cls, config):
		return [] if _conta() else [_("conta de envio padrão no Desk (Email Account)")]


def _conta():
	return frappe.db.get_value("Email Account", {"default_outgoing": 1, "enable_outgoing": 1})


def _falta_o_reply_to():
	conta = frappe.db.get_value("Email Account", _conta(), ["name", "add_reply_to_header"], as_dict=True) if _conta() else None
	if conta and (not conta.add_reply_to_header or frappe.db.exists("Reply To Address", {"parent": conta.name})):
		return _("Na conta de envio {0}, marque Add Reply-To header e deixe vazia a lista de Reply-To: sem isso, a resposta do chamado não chega à pessoa.").format(conta.name)


def ao_sair_do_simulado():
	"""Os e-mails simulados (com códigos de acesso) aparecem só no Simulado: saindo dele, somem."""
	frappe.db.delete("E-mail Simulado")
