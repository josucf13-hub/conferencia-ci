"""Cliente do Asaas para a Assinatura: o simulado e o real (#90, ADR 0008)."""

import frappe
import requests
from frappe import _
from frappe.utils import escape_html, getdate

from rota.nucleo import adaptadores
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import com_operadora

FORA = "O Asaas não respondeu. Tente de novo em alguns minutos."


DE_PRODUCAO, DE_TESTES = "$aact_prod_", "$aact_hmlg_"  # como começa a chave (docs.asaas.com/docs/autenticação-1)
SIMULADO = "_simulado_"  # vai em todo id que o simulador cria


def adaptador(a=None):
	"""Com a Assinatura `a`, o que o simulador criou continua com ele: o Asaas de testes não conhece esses ids."""
	if a and adaptadores.ambiente() != "Produção" and SIMULADO in (a.asaas_assinatura or (a.cobrancas and a.cobrancas[-1].cobranca) or ""):
		return Simulado("asaas")
	return adaptadores.adaptador("asaas")


def chave_gravada():
	return frappe.get_doc(adaptadores.CONFIG).get_password("asaas_chave", raise_exception=False) or ""


def conferir_chave(config):
	"""Ao salvar a Configuração do Emissor: chave de testes nunca em Produção, chave de produção só nela. O token é do
	webhook criado com a chave antiga: trocada ou tirada a chave, ele sai."""
	if config.asaas_chave and not config.is_dummy_password(config.asaas_chave):
		config.asaas_chave = config.asaas_chave.strip()
	chave_secret = config.asaas_chave and config.get_password("asaas_chave", raise_exception=False) or ""
	if chave_gravada() not in ("", chave_secret) and config.is_dummy_password(config.asaas_token_webhook or ""):
		config.asaas_token_webhook = None
	if not chave_secret:
		return
	if not chave_secret.startswith((DE_PRODUCAO, DE_TESTES)):
		frappe.throw(
			_("Isto não parece uma chave de API do Asaas: ela começa com {0} (testes) ou {1} (produção).").format(DE_TESTES, DE_PRODUCAO)
		)
	if config.ambiente == "Produção" and chave_secret.startswith(DE_TESTES):
		frappe.throw(_("A chave de testes do Asaas não entra em Produção. Cole a chave de produção, que começa com {0}.").format(DE_PRODUCAO))
	if config.ambiente != "Produção" and chave_secret.startswith(DE_PRODUCAO):
		frappe.throw(
			_("A chave de produção do Asaas cobra de verdade e só entra com o Ambiente em Produção. Aqui, use a chave de testes, que começa com {0}.").format(DE_TESTES)
		)


class Simulado(adaptadores.Simulador):
	"""Nada sai para a rede. No Desk, o botão Simular pagamento faz o papel do webhook."""

	nome = "Cobrança (Asaas)"
	respostas = ("Aceitar", "Asaas fora do ar")
	chave = "cobranca_ativa"
	respostas_fora = ("Asaas fora do ar",)

	@classmethod
	def em_uso(cls, integracao):
		return AsaasDeTestes if chave_gravada().startswith(DE_TESTES) else cls

	def _responder(self, prefixo):
		if self.proxima_resposta() == "Asaas fora do ar":
			frappe.throw(_(FORA))
		return f"{prefixo}{SIMULADO}{frappe.generate_hash(length=12)}"

	def cliente(self, nome, cpf_cnpj, email, referencia):
		return self._responder("cus")

	def assinar(self, cliente, valor, ciclo, vencimento, descricao, referencia, repasse):
		id_ = self._responder("sub")
		primeira = {
			"id": f"pay_{id_}", "vencimento": vencimento, "valor": valor, "situacao": "Pendente", "link": None,
			"assinatura": id_,
		}  # fmt: skip
		return {"id": id_, "cobrancas": [primeira]}

	def avulsa(self, cliente, valor, vencimento, descricao, referencia, repasse):
		return {"id": self._responder("pay"), "vencimento": vencimento, "valor": valor, "situacao": "Pendente", "link": None}

	def da_referencia(self, referencia):
		return None  # no Simulado nenhuma resposta se perde no caminho

	def mudar(self, assinatura, valor, repasse):
		self._responder("sub")

	def mudar_forma(self, assinatura):
		self._responder("sub")

	def cancelar(self, assinatura):
		self._responder("sub")

	def pausar(self, assinatura):
		self._responder("sub")

	def retomar(self, assinatura, proxima):
		self._responder("sub")

	def remover(self, cobranca):
		self._responder("pay")

	def devolver(self, cobranca, forma):
		self._responder("pay")
		return None  # no Simulado não há página de devolução do boleto

	def nfse(self, assinatura, servico, descricao, impostos):
		self._responder("inv")

	def nfse_avulsa(self, cobranca, valor, servico, descricao, impostos):
		return self._responder("inv")


class Asaas(adaptadores.Real):
	"""API v3 do Asaas (docs.asaas.com, conferida em 23/12/2026): chave no cabeçalho access_token e
	User-Agent obrigatório."""

	URL = "https://api.asaas.com/v3"
	EXIGE = ("asaas_chave", "asaas_valor_minimo", "nfse_servico_codigo", "nfse_impostos")
	CICLO = {"Mensal": "MONTHLY", "Anual": "YEARLY"}
	SITUACAO = {
		"PENDING": "Pendente", "OVERDUE": "Vencida",
		"RECEIVED": "Paga", "CONFIRMED": "Paga", "RECEIVED_IN_CASH": "Paga",
		"REFUND_REQUESTED": "Devolução pedida", "REFUND_IN_PROGRESS": "Devolução pedida", "REFUNDED": "Devolvida",
	}  # fmt: skip

	def __init__(self, integracao="asaas", url=None, chave_secret=None):  # "secret" no nome: o Error Log esconde o valor
		super().__init__(integracao)
		chave_secret = chave_secret or chave_gravada()
		if not chave_secret:
			frappe.throw(_("O Asaas está sem chave de API. Configure antes de sair do modo Simulado."))
		self.url = (url or self.URL).rstrip("/")
		self.sessao = requests.Session()
		self.sessao.headers.update({"access_token": chave_secret, "User-Agent": "NotaFacilCaminhoneiro/1.0", "Accept": "application/json"})

	@classmethod
	def pendencias(cls, config):
		faltas = [_(config.meta.get_label(c)) for c in cls.EXIGE if not config.get(c)]
		if cls is Asaas and (config.get_password("asaas_chave", raise_exception=False) or "").startswith(DE_TESTES):
			faltas.append(_("chave de API de produção (a gravada é a de testes)"))
		return faltas

	@classmethod
	def cobranca(cls, p):
		return {
			"id": p["id"], "vencimento": p.get("dueDate"), "valor": p.get("value"), "link": p.get("invoiceUrl"),
			"forma": p.get("billingType"), "assinatura": p.get("subscription"),
			"situacao": "Removida" if p.get("deleted") else cls.SITUACAO.get(p.get("status"), "Pendente"),
		}  # fmt: skip

	def testar(self):
		self._chamar("GET", "/customers", no_desk=True, params={"limit": 1})
		return _("Conectou no Asaas ({0}).").format("sandbox" if "sandbox" in self.url else "produção")

	def cliente(self, nome, cpf_cnpj, email, referencia):
		# notificationDisabled: o Asaas não manda nenhum e-mail nem SMS de cobrança (docs.asaas.com/reference/criar-novo-cliente,
		# conferida em 26/12/2026). Quem avisa é o app (plano/avisos.py).
		corpo = {
			"name": nome, "cpfCnpj": cpf_cnpj, "email": email, "externalReference": referencia, "notificationDisabled": True,
		}  # fmt: skip
		return self._chamar("POST", "/customers", json=corpo)["id"]

	def assinar(self, cliente, valor, ciclo, vencimento, descricao, referencia, repasse):
		corpo = {
			"customer": cliente, "billingType": "UNDEFINED", "value": valor, "nextDueDate": str(vencimento),
			"cycle": self.CICLO[ciclo], "description": descricao, "externalReference": referencia,
		}  # fmt: skip
		if repasse:
			corpo["split"] = repasse
		# A de uma tentativa anterior cuja resposta se perdeu sai antes, para não cobrar duas vezes. Só se assina
		# sem assinatura gravada, então a ativa com esta referência não tem dono aqui (GET /v3/subscriptions com
		# externalReference e status, docs.asaas.com/reference/listar-assinaturas, conferida em 24/12/2026).
		for orfa in self._chamar("GET", "/subscriptions", params={"externalReference": referencia, "status": "ACTIVE"})["data"]:
			self.cancelar(orfa["id"])
		id_ = self._chamar("POST", "/subscriptions", json=corpo)["id"]
		# A cobrança nasce 40, 14 ou 7 dias antes do vencimento, conforme a conta (FAQ de assinaturas):
		# a primeira pode ainda não existir. Nesse caso a lista vem vazia e o PAYMENT_CREATED traz depois.
		pagamentos = self._chamar("GET", f"/subscriptions/{id_}/payments")["data"]
		return {"id": id_, "cobrancas": [self.cobranca(p) for p in pagamentos]}

	def mudar(self, assinatura, valor, repasse):
		# PUT /v3/subscriptions/{id} (FAQ de assinaturas: muda o valor; sem updatePendingPayments só nas
		# cobranças futuras). Com ele, a cobrança já gerada e ainda não paga também passa a ter o valor novo.
		corpo = {"value": valor, "updatePendingPayments": True, "split": repasse}
		self._chamar("PUT", f"/subscriptions/{assinatura}", json=corpo)

	def mudar_forma(self, assinatura):
		"""PUT /v3/subscriptions/{id} com billingType UNDEFINED (docs.asaas.com/reference/atualizar-assinatura-existente,
		conferida em 26/12/2026): vale para as próximas cobranças e, com updatePendingPayments, para a já gerada. O
		pagador escolhe a forma ao abrir cada fatura (docs.asaas.com/reference/criar-nova-cobranca)."""
		corpo = {"billingType": "UNDEFINED", "updatePendingPayments": True}
		self._chamar("PUT", f"/subscriptions/{assinatura}", json=corpo)

	def cancelar(self, assinatura):
		self._chamar("DELETE", f"/subscriptions/{assinatura}")

	# Pausa e volta pelo PUT /v3/subscriptions/{id} (docs.asaas.com/reference/atualizar-assinatura-existente
	# e docs/subscriptions-faq, conferidas em 24/12/2026): com status INACTIVE a assinatura deixa de gerar
	# novas cobranças e as existentes ficam como estão; para reativar, status ACTIVE com um nextDueDate
	# novo, que é o vencimento da próxima cobrança a gerar e não muda as que já existem.
	def pausar(self, assinatura):
		self._chamar("PUT", f"/subscriptions/{assinatura}", json={"status": "INACTIVE"})

	def retomar(self, assinatura, proxima):
		corpo = {"status": "ACTIVE", "nextDueDate": str(proxima)}
		self._chamar("PUT", f"/subscriptions/{assinatura}", json=corpo)

	def remover(self, cobranca):
		"""DELETE /v3/payments/{id} (docs.asaas.com/reference/excluir-cobranca, conferida em 24/12/2026): a
		cobrança deixa de estar disponível para pagamento; o Asaas avisa com PAYMENT_DELETED."""
		self._chamar("DELETE", f"/payments/{cobranca}")

	def avulsa(self, cliente, valor, vencimento, descricao, referencia, repasse):
		"""Cobrança fora da assinatura: POST /v3/payments (docs.asaas.com/reference/criar-nova-cobranca,
		conferida em 24/12/2026), com a página do Asaas para Pix, boleto ou cartão."""
		corpo = {
			"customer": cliente, "billingType": "UNDEFINED", "value": valor, "dueDate": str(vencimento),
			"description": descricao, "externalReference": referencia,
		}  # fmt: skip
		if repasse:
			corpo["split"] = repasse
		return self.cobranca(self._chamar("POST", "/payments", json=corpo))

	def da_referencia(self, referencia):
		"""A cobrança já criada com esta referência, ou None: a de uma tentativa cuja resposta se perdeu. GET /v3/payments
		com externalReference (docs.asaas.com/reference/list-payments, conferida em 25/12/2026)."""
		achadas = self._chamar("GET", "/payments", params={"externalReference": referencia})["data"]
		return next((self.cobranca(p) for p in achadas if not p.get("deleted")), None)

	def devolver(self, cobranca, forma):
		"""Pede a devolução total. Devolve o link do Asaas onde o pagador do boleto informa os dados
		bancários (docs.asaas.com/reference/refund-bank-slip): sem isso, o boleto não é devolvido."""
		if forma == "BOLETO":
			return self._chamar("POST", f"/payments/{cobranca}/bankSlip/refund", json={})["requestUrl"]
		# Rascunho: texto sujeito à revisão jurídica.
		self._chamar("POST", f"/payments/{cobranca}/refund", json={"description": "Desistência em até 7 dias"})
		return None

	def nfse(self, assinatura, servico, descricao, impostos):
		corpo = {
			"municipalServiceCode": servico, "municipalServiceName": descricao,
			"effectiveDatePeriod": "ON_PAYMENT_CONFIRMATION", "taxes": impostos,
		}  # fmt: skip
		self._chamar("POST", f"/subscriptions/{assinatura}/invoiceSettings", json=corpo)

	def nfse_avulsa(self, cobranca, valor, servico, descricao, impostos):
		"""NFS-e de uma cobrança paga fora da assinatura, emitida no dia: POST /v3/invoices
		(docs.asaas.com/docs/issuing-service-invoices, conferida em 24/12/2026)."""
		corpo = {
			"payment": cobranca, "serviceDescription": com_operadora(descricao or _("Plano Nota Fácil Caminhoneiro")), "value": valor,
			"deductions": 0, "effectiveDate": str(getdate()), "municipalServiceCode": servico,
			"municipalServiceName": descricao, "taxes": impostos,
		}  # fmt: skip
		return self._chamar("POST", "/invoices", json=corpo)["id"]

	def webhook(self, url, email, eventos, token):
		"""Cria o webhook deste endereço ou, se já existe, troca o token e reativa a fila parada. Devolve se criou."""
		dados = {"enabled": True, "interrupted": False, "sendType": "SEQUENTIALLY", "events": list(eventos), "authToken": token}
		lista = self._chamar("GET", "/webhooks", no_desk=True, params={"limit": 100})["data"]  # o Asaas aceita até 10 por conta
		existente = next((w for w in lista if w["url"] == url), None)
		if existente:
			self._chamar("PUT", f"/webhooks/{existente['id']}", no_desk=True, json=dados)
		else:
			novo = {"name": "Nota Fácil Caminhoneiro", "url": url, "email": email, "apiVersion": 3, **dados}
			self._chamar("POST", "/webhooks", no_desk=True, json=novo)
		return not existente

	def _chamar(self, metodo, caminho, no_desk=False, **kwargs):
		"""`no_desk`: quem chamou é a equipe, que precisa do motivo que o Asaas deu."""
		try:
			resposta = self.sessao.request(metodo, self.url + caminho, timeout=20, **kwargs)
			resposta.raise_for_status()
			return resposta.json()
		except (requests.RequestException, ValueError) as e:
			detalhe = getattr(getattr(e, "response", None), "text", "")[:2000]
			frappe.log_error(f"Asaas: {metodo} {caminho} falhou", detalhe)
			motivo = no_desk and _motivo(getattr(e, "response", None))
			frappe.throw(_("O Asaas recusou: {0}").format(escape_html(motivo)) if motivo else _(FORA))


class AsaasDeTestes(Asaas):
	"""O sandbox do Asaas: na Homologação e, com a chave de testes gravada, também no Simulado."""

	URL = "https://api-sandbox.asaas.com/v3"
	EXIGE = ("asaas_chave",)

	def testar(self):
		conectou = super().testar()
		config = frappe.get_cached_doc(adaptadores.CONFIG)
		if not config.asaas_token_webhook:
			conectou += " " + _("Falta apertar Criar webhook do Asaas: sem ele, o app não fica sabendo do pagamento.")
		falta = [_(config.meta.get_label(c)) for c in Asaas.EXIGE if c not in self.EXIGE and not config.get(c)]
		if falta:
			conectou += " " + _("A cobrança de teste funciona sem a NFS-e. Antes de ir para Produção, preencha: {0}.").format("; ".join(falta))
		return conectou


def pendencias_de_producao():
	"""Só para conferir, sem travar: o botão precisa da chave de produção salva, que só entra com o Ambiente em Produção."""
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	if not config.cobranca_ativa or (config.asaas_token_webhook and chave_gravada().startswith(DE_PRODUCAO)):
		return []
	texto = _("Cobrança (Asaas): em Produção, salve a chave e aperte Criar webhook do Asaas. Até lá, ninguém é cobrado nem bloqueado")
	return [{"item": texto, "trava": ""}]


def _motivo(resposta):
	"""A descrição do erro no formato do Asaas ({"errors": [{"code", "description"}]}), ou vazio."""
	try:
		return "; ".join(e["description"] for e in resposta.json()["errors"])
	except (AttributeError, KeyError, TypeError, ValueError):
		return ""
