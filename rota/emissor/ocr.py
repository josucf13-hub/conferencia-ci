"""OCR da DANFE (#69): só para foto ou PDF escaneado; o PDF com texto sai da leitura direta (danfe.ler_texto).

O app pede a URL pré-assinada, o navegador sobe a foto direto para o Object Storage, `ler` põe a mensagem na OCI
Queue e o worker (servicos/ocr-danfe, PP-OCRv6 small, sem rede para fora) devolve as linhas em `receber`. O app
só sugere: cada campo é conferido pela pessoa. A foto é apagada ao confirmar a Nota (`emissao.salvar` com
`foto`) ou em 24 horas (`apagar_vencidas`, de hora em hora). A imagem e o texto não saem da infraestrutura.
"""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import frappe
from frappe import _
from frappe.utils import add_to_date, get_url, now_datetime

from rota.emissor import danfe
from rota.nucleo import adaptadores

TIPOS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
NAO_LEU = "Não achamos a chave da NF-e nesta foto. Tire outra com a DANFE inteira e bem iluminada, ou leia o código de barras."
HORAS = 23  # a foto não fica mais de 24 horas (spec #51, história 106), e o job só passa de hora em hora
MINUTOS_DA_URL = 15  # validade da URL de envio
TAMANHO_MAXIMO = 15 * 1024 * 1024  # uma foto de celular de 12 MP em JPEG fica bem abaixo
# A leitura no aparelho (#99): uma DANFE tem umas 300 linhas por página; o limite deixa folga e barra o abuso.
MAX_PAGINAS = 3
MAX_LINHAS = 1500
MAX_TEXTO = 300
MAX_CORPO = 1024 * 1024  # em caracteres, quando as páginas chegam como texto


@frappe.whitelist(methods=["POST"])
def pedir_envio(tipo: str):
	"""Cria a Foto e devolve a URL pré-assinada para o navegador subir o arquivo com PUT."""
	if tipo not in TIPOS:
		frappe.throw(_("Envie uma foto (JPEG, PNG ou WebP) ou o PDF da DANFE."))
	doc = _nova(tipo)
	url = adaptadores.adaptador("ocr").url_de_envio(doc.objeto, tipo)
	return {"foto": doc.name, "url": url, "metodo": "PUT", "cabecalhos": {"Content-Type": tipo}}


@frappe.whitelist(methods=["POST"])
def ler(foto: str, nota: str | None = None):
	"""Põe a foto na fila do OCR. O Simulado lê na hora; o real devolve "Na fila" e a tela pergunta de novo."""
	doc = _minha(foto)
	token = frappe.generate_hash(length=40)
	frappe.db.set_value("Foto da DANFE", doc.name, {"situacao": "Na fila", "token": _hash(token), "resultado": None})
	mensagem = {
		"foto": doc.name,
		"objeto": doc.objeto,
		"tipo": doc.tipo,
		"retorno": {"url": get_url("/api/method/rota.emissor.ocr.receber"), "token": token},
	}
	lido = adaptadores.adaptador("ocr").enfileirar(mensagem)
	if lido is not None:
		_gravar(doc.name, lido)
	return resultado(doc.name, nota)


def ler_escaneado(conteudo, nota=None):
	"""O PDF sem texto vai pelo mesmo caminho da foto: guardado no bucket do OCR e posto na fila."""
	doc = _nova("application/pdf")
	adaptadores.adaptador("ocr").guardar(doc.objeto, conteudo, doc.tipo)
	return ler(doc.name, nota)


@frappe.whitelist(methods=["GET"])
def resultado(foto: str, nota: str | None = None):
	"""Os campos sugeridos, quando o OCR terminou."""
	doc = _minha(foto)
	base = {"foto": doc.name, "situacao": doc.situacao, "origem": "ocr", "marca": adaptadores.marca()}
	if doc.situacao == "Não leu":
		return {**base, "erro": _(NAO_LEU)}
	if doc.situacao != "Lida":
		return base
	return {**danfe.sugerir(json.loads(doc.resultado), nota), **base}


@frappe.whitelist(methods=["POST"])
def ler_linhas(paginas: list | str, nota: str | None = None, android: bool = False):
	"""A foto lida no aparelho (#99): o app manda as linhas que o Vision (iPhone) ou o ML Kit (Android) acharam, com a
	posição, e a leitura de campos é a mesma do OCR do servidor (`danfe.ler_ocr`). A foto não passa por aqui. O texto
	só é lido e devolvido: não é guardado nem vai para o log."""
	paginas = _linhas_do_aparelho(paginas)
	base = {"origem": "aparelho", "marca": adaptadores.marca()}
	lido = danfe.conferir_leitura_do_aparelho(danfe.ler_ocr(paginas), paginas, android)
	if not lido.get("chave"):
		return {**base, "situacao": "Não leu", "erro": _(NAO_LEU)}  # o app usa então o caminho da foto
	return {**danfe.sugerir(lido, nota), **base, "situacao": "Lida"}


def _linhas_do_aparelho(paginas):
	"""Confere o tamanho e o formato: {linhas: [{texto, caixa: 4 cantos [x, y]}]} por página."""
	if isinstance(paginas, str):
		if len(paginas) > MAX_CORPO:
			frappe.throw(_("Linhas demais para uma DANFE."))
		paginas = json.loads(paginas)
	if not isinstance(paginas, list) or not 0 < len(paginas) <= MAX_PAGINAS:
		frappe.throw(_("Mande de uma a {0} páginas.").format(MAX_PAGINAS))
	total = 0
	for pagina in paginas:
		linhas = pagina.get("linhas") if isinstance(pagina, dict) else None
		if not isinstance(linhas, list):
			frappe.throw(_("Página sem linhas."))
		total += len(linhas)
		for linha in linhas:
			caixa = linha.get("caixa") if isinstance(linha, dict) else None
			ok = isinstance(linha, dict) and isinstance(linha.get("texto"), str) and len(linha["texto"]) <= MAX_TEXTO
			if not ok or not (isinstance(caixa, list) and len(caixa) == 4 and all(_ponto(c) for c in caixa)):
				frappe.throw(_("Linha inválida."))
	if total > MAX_LINHAS:
		frappe.throw(_("Linhas demais para uma DANFE."))
	return paginas


def _ponto(c):
	return isinstance(c, list | tuple) and len(c) == 2 and all(isinstance(v, int | float) and not isinstance(v, bool) for v in c)


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # o worker do OCR não tem sessão; o token de 40 caracteres vale uma vez
def receber(foto: str, token: str, paginas: list | str | None = None, erro: str | None = None):
	"""O worker devolve as linhas lidas (ou o erro). O token da mensagem vale uma vez."""
	esperado = frappe.db.get_value("Foto da DANFE", foto, "token")
	if not esperado or not hmac.compare_digest(esperado, _hash(str(token))):
		raise frappe.PermissionError
	if isinstance(paginas, str):
		paginas = json.loads(paginas)
	_gravar(foto, {} if erro else danfe.ler_ocr(paginas))
	return {"ok": True}


def apagar(foto):
	"""Apaga do bucket e do banco. Chamada ao confirmar a Nota, com as permissões de quem confirma."""
	try:
		doc = _minha(foto)
	except frappe.DoesNotExistError:
		# O rascunho sem sinal (#68) subiu depois das 24 horas: a foto já se foi. A de outra pessoa fica como está.
		return frappe.clear_last_message()
	adaptadores.adaptador("ocr").apagar(doc.objeto)
	doc.delete()


def apagar_vencidas():
	"""De hora em hora: nenhuma foto fica mais de 24 horas, confirmada ou não."""
	limite = add_to_date(now_datetime(), hours=-HORAS)
	ocr = adaptadores.adaptador("ocr")
	for linha in frappe.db.get_values("Foto da DANFE", {"creation": ["<", limite]}, ["name", "objeto"], as_dict=True):
		ocr.apagar(linha.objeto)  # se o bucket falhar, a linha fica e a próxima hora tenta de novo
		frappe.delete_doc("Foto da DANFE", linha.name)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # cada foto apagada fica apagada


def _nova(tipo):
	objeto = f"ocr/{frappe.generate_hash(length=32)}.{TIPOS[tipo]}"
	return frappe.get_doc({"doctype": "Foto da DANFE", "objeto": objeto, "tipo": tipo}).insert()


def _minha(foto):
	doc = frappe.get_doc("Foto da DANFE", foto)
	doc.check_permission("read")  # if_owner: só quem pediu o envio
	return doc


def _gravar(foto, lido):
	situacao = "Lida" if lido.get("chave") else "Não leu"
	frappe.db.set_value("Foto da DANFE", foto, {"situacao": situacao, "token": None, "resultado": json.dumps(lido)})


def _hash(token):
	return hashlib.sha256(token.encode()).hexdigest()


# --- adaptadores ---


def pendencias():
	"""Só para conferir, sem travar: a leitura da foto ainda não foi medida com documentos de verdade (#69)."""
	return [{"item": _("Leitura da foto da DANFE: medir se acerta 90% dos campos em 100 documentos reais"), "trava": ""}]


class OcrSimulado(adaptadores.Simulador):
	"""A fila do OCR nos testes e no Simulado: síncrona, com campos fixos (spec #51). A foto fica no cache por
	24 horas, no lugar do bucket; "Fica na fila" guarda a mensagem para o teste fazer o papel do worker."""

	nome = "OCR da DANFE"
	respostas = ("Campos fixos", "Não leu", "Fica na fila")
	CHAVE = "52261233444555000181550010000012341000012340"

	def url_de_envio(self, objeto, tipo):
		par = frappe.generate_hash(length=32)
		frappe.cache.set_value(f"rota:ocr-par:{par}", objeto, expires_in_sec=MINUTOS_DA_URL * 60)
		return get_url(f"/api/method/rota.emissor.ocr.envio_simulado?par={par}")

	def guardar(self, objeto, conteudo, tipo):
		frappe.cache.set_value(f"rota:ocr:{objeto}", conteudo, expires_in_sec=HORAS * 3600)

	def enfileirar(self, mensagem):
		resposta = self.proxima_resposta()
		if resposta == "Fica na fila":
			frappe.cache.set_value(f"rota:ocr-fila:{mensagem['foto']}", mensagem, expires_in_sec=HORAS * 3600)
			return None
		if resposta == "Não leu":
			return {}
		return {
			"chave": self.CHAVE,
			"remetente": {"nome": "REMETENTE DO OCR SIMULADO", "documento": self.CHAVE[6:20], "ie": None},
			"destinatario": {},
			"transportador": {},
			"modalidade": "0",
			"valor_carga": 1000.0,
			"peso": 500.0,
			"produto": "PRODUTO DO OCR SIMULADO",
			"ncm": None,
			"itens": [],
		}

	def apagar(self, objeto):
		frappe.cache.delete_value(f"rota:ocr:{objeto}")

	@staticmethod
	def guardada(objeto):
		return frappe.cache.get_value(f"rota:ocr:{objeto}") is not None

	@staticmethod
	def mensagem(foto):
		return frappe.cache.get_value(f"rota:ocr-fila:{foto}")


@frappe.whitelist(allow_guest=True, methods=["PUT"])  # nosemgrep: guest-whitelisted-method  # só no Simulado; o par de 32 caracteres vale 15 minutos
def envio_simulado(par: str):
	"""A URL pré-assinada do Simulado: aceita o PUT sem sessão, como a do Object Storage, por 15 minutos."""
	objeto = adaptadores.simulado() and frappe.cache.get_value(f"rota:ocr-par:{par}")
	if not objeto:
		raise frappe.PermissionError
	conteudo = frappe.request.get_data()
	if not conteudo or len(conteudo) > TAMANHO_MAXIMO:
		frappe.throw(_("Arquivo vazio ou maior que 15 MB."))
	OcrSimulado("ocr").guardar(objeto, conteudo, frappe.request.content_type)


class OcrOci(adaptadores.Real):
	"""Bucket próprio do OCR (ocr_bucket, sem a retenção da guarda legal, com regra de ciclo de vida de 1 dia como
	rede de segurança) e a OCI Queue (ocr_fila_ocid, ocr_fila_endpoint). A credencial é a do usuário do sistema
	que roda o app (~/.oci/config), como na guarda legal. O worker lê a foto por uma URL pré-assinada de leitura
	que vai na mensagem, sem credencial da OCI para o bucket."""

	def __init__(self, integracao="ocr", storage=None, fila=None):
		super().__init__(integracao)
		config = frappe.get_cached_doc(adaptadores.CONFIG)
		self.namespace, self.bucket = config.storage_namespace, config.ocr_bucket
		self.fila, self.endpoint = config.ocr_fila_ocid, config.ocr_fila_endpoint
		self._storage, self._fila = storage, fila  # o teste passa clientes do SDK apontados para o falso local

	@property
	def storage(self):
		if not self._storage:
			import oci  # importação pesada: só quem fala com a OCI paga

			self._storage = oci.object_storage.ObjectStorageClient(oci.config.from_file())
		return self._storage

	@property
	def cliente_fila(self):
		if not self._fila:
			import oci

			self._fila = oci.queue.QueueClient(oci.config.from_file(), service_endpoint=self.endpoint)
		return self._fila

	def url_de_envio(self, objeto, tipo):
		return self._par(objeto, "ObjectWrite", MINUTOS_DA_URL)

	def guardar(self, objeto, conteudo, tipo):
		self.storage.put_object(self.namespace, self.bucket, objeto, conteudo, content_type=tipo)

	def enfileirar(self, mensagem):
		import oci

		mensagem = {**mensagem, "leitura": self._par(mensagem["objeto"], "ObjectRead", HORAS * 60)}
		entrada = oci.queue.models.PutMessagesDetailsEntry(content=json.dumps(mensagem))
		self.cliente_fila.put_messages(self.fila, oci.queue.models.PutMessagesDetails(messages=[entrada]))
		# o worker devolve em `receber`

	def apagar(self, objeto):
		import oci

		try:
			self.storage.delete_object(self.namespace, self.bucket, objeto)
		except oci.exceptions.ServiceError as e:
			if e.status != 404:  # já apagado (pelo ciclo de vida ou numa tentativa anterior) está certo
				raise

	def testar(self):
		self.storage.get_bucket(self.namespace, self.bucket)
		stats = self.cliente_fila.get_stats(self.fila).data.queue
		return _("Conectou no bucket {0} e na fila do OCR ({1} mensagens esperando).").format(
			self.bucket, stats.visible_messages
		)

	@classmethod
	def pendencias(cls, config):
		faltas = {  # o namespace e o OCID da fila já estão nos campos obrigatórios da Configuração
			"ocr_bucket": "bucket das fotos do OCR",
			"ocr_fila_endpoint": "endpoint de mensagens da fila do OCR",
		}
		return [_(nome) for campo, nome in faltas.items() if not config.get(campo)]

	def _par(self, objeto, acesso, minutos):
		import oci

		detalhes = oci.object_storage.models.CreatePreauthenticatedRequestDetails(
			name=f"ocr-{frappe.generate_hash(length=8)}", object_name=objeto, access_type=acesso,
			time_expires=datetime.now(UTC) + timedelta(minutes=minutos),
		)  # fmt: skip
		par = self.storage.create_preauthenticated_request(self.namespace, self.bucket, detalhes).data
		return self.storage.base_client.endpoint + par.access_uri
