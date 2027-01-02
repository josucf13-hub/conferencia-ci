"""OCR da DANFE (#69): só para foto ou PDF escaneado; o PDF com texto sai da leitura direta (danfe.ler_texto).

O app pede a URL pré-assinada, o navegador sobe a foto direto para o Object Storage e `ler` põe `ler_agora` na fila.
O Document Understanding da Oracle lê o arquivo no próprio bucket e devolve as linhas; `danfe.ler_ocr` tira os campos.
O app só sugere: cada campo é conferido pela pessoa. A foto é apagada ao confirmar a Nota (`emissao.salvar` com `foto`)
ou em 24 horas (`apagar_vencidas`, de hora em hora). A Oracle não guarda nem treina com o que lê (docs/arquitetura.md).
"""

import json
from datetime import UTC, datetime, timedelta

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, get_url, now_datetime

from rota.emissor import danfe
from rota.nucleo import adaptadores, alertas

TIPOS = {"image/jpeg": "jpg", "image/png": "png", "application/pdf": "pdf"}  # os que o leitor da Oracle aceita
EXEMPLO = "Versão de teste: estes são dados de exemplo, não os da sua foto."
NAO_LEU = "Não achamos a chave da NF-e nesta foto. Tire outra com a DANFE inteira e bem iluminada, ou leia o código de barras."
NAO_COMPLETOU = "Não deu para ler esta foto. Tire outra com a DANFE inteira e bem iluminada, ou siga só com o código."
FORA = "Não conseguimos ler esta foto agora. Leia o código de barras, envie o PDF ou preencha à mão."
HORAS = 23  # a foto não fica mais de 24 horas (spec #51, história 106), e o job só passa de hora em hora
MINUTOS_DA_URL = 15  # validade da URL de envio
TAMANHO_MAXIMO = 8 * 1024 * 1024  # o que o leitor da Oracle aceita por arquivo; o app já reduz a foto antes de subir
POR_DIA = 100  # leituras por pessoa: cada uma custa depois das gratuitas
AVISAR_EM, GRATIS = 4500, 5000  # páginas no mês
ALERTA_DO_MES = "Leituras de foto no mês"
# A leitura no aparelho (#99): uma DANFE tem umas 300 linhas por página; o limite deixa folga e barra o abuso.
MAX_PAGINAS = 3
MAX_LINHAS = 1500
MAX_TEXTO = 300
MAX_CORPO = 1024 * 1024  # em caracteres, quando as páginas chegam como texto


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=POR_DIA, seconds=24 * 60 * 60, ip_based=False, user_based=True)
def pedir_envio(tipo: str):
	"""Cria a Foto e devolve a URL pré-assinada para o navegador subir o arquivo com PUT."""
	if tipo not in TIPOS:
		frappe.throw(_("Envie uma foto (JPEG ou PNG) ou o PDF da DANFE."))
	doc = _nova(tipo)
	url = adaptadores.adaptador("ocr").url_de_envio(doc.objeto, tipo)
	return {"foto": doc.name, "url": url, "metodo": "PUT", "cabecalhos": {"Content-Type": tipo}}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=POR_DIA, seconds=24 * 60 * 60, ip_based=False, user_based=True)
def ler(foto: str, nota: str | None = None, chave: str | None = None, conferida: bool = False):
	"""Põe a foto na fila da leitura. O Simulado lê na hora; o real devolve "Na fila" e a tela pergunta de novo.
	`chave`: a do código de barras, se já foi lida."""
	doc = _minha(foto)
	por_na_fila(doc, ler_agora)
	return resultado(doc.name, nota, chave, conferida)


def por_na_fila(doc, ler_):
	frappe.db.set_value("Foto da DANFE", doc.name, {"situacao": "Na fila", "resultado": None})
	if isinstance(adaptadores.adaptador("ocr"), adaptadores.Real):  # também no site em Simulado com o bucket preenchido
		# A fila `default` tem o worker dela: não segura a emissão (`short`) nem espera a carga do RNTRC (`long`).
		frappe.enqueue(ler_, queue="default", foto=doc.name, job_id=f"foto-{doc.name}", deduplicate=True, enqueue_after_commit=True)
	else:
		ler_(doc.name)


def ler_agora(foto):
	"""A leitura, na fila. Se o leitor falhar, a pessoa recebe os outros jeitos em vez de esperar."""
	achada = frappe.db.get_value("Foto da DANFE", foto, ["objeto", "tipo"])
	if not achada:  # apagada enquanto esperava
		return
	try:
		lido = adaptadores.adaptador("ocr").ler(*achada)
	except Exception:
		frappe.log_error("A leitura da foto da DANFE falhou")
		lido = {"fora": True}
	_gravar(foto, lido)


def ler_escaneado(conteudo, nota=None, chave=None, conferida=False):
	"""O PDF sem texto vai pelo mesmo caminho da foto: guardado no bucket do OCR e posto na fila."""
	if len(conteudo) > TAMANHO_MAXIMO:
		frappe.throw(_("Este PDF escaneado passa de 8 MB. Leia o código de barras ou tire uma foto da folha."))
	doc = _nova("application/pdf")
	adaptadores.adaptador("ocr").guardar(doc.objeto, conteudo, doc.tipo)
	return ler(doc.name, nota, chave, conferida)


@frappe.whitelist(methods=["GET"])
def resultado(foto: str, nota: str | None = None, chave: str | None = None, conferida: bool = False):
	"""Os campos sugeridos, quando o OCR terminou."""
	doc = _minha(foto)
	base = {"foto": doc.name, "situacao": doc.situacao, "origem": "ocr", "marca": adaptadores.marca()}
	if doc.situacao not in ("Lida", "Não leu"):
		return base
	lido = json.loads(doc.resultado)
	if lido.get("fora"):
		return {**base, "erro": _(FORA)}
	if not _serve(lido, chave):
		return {**base, "erro": _(NAO_COMPLETOU if chave else NAO_LEU)}
	base["situacao"] = "Lida"
	if chave and lido.get("exemplo"):  # no Simulado a folha lida é sempre a mesma: vale a chave do código de barras
		lido.update(chave=None, impresso=None, remetente={**lido["remetente"], "documento": None})
	sugestao = danfe.sugerir(lido, nota, chave, conferida)
	if lido.get("exemplo") and "conferencia" in sugestao:
		sugestao["conferencia"]["aviso"] = f"{_(EXEMPLO)} {sugestao['conferencia'].get('aviso') or ''}".strip()
	return {**sugestao, **base}


@frappe.whitelist(methods=["POST"])
def ler_linhas(
	paginas: list | str, nota: str | None = None, android: bool = False, chave: str | None = None, conferida: bool = False,
):  # fmt: skip
	"""A foto lida no aparelho (#99): o app manda as linhas que o Vision (iPhone) ou o ML Kit (Android) acharam, com a
	posição, e a leitura de campos é a mesma do OCR do servidor (`danfe.ler_ocr`). A foto não passa por aqui. O texto
	só é lido e devolvido: não é guardado nem vai para o log. `chave` e `conferida`: como em `ler`."""
	paginas = _linhas_do_aparelho(paginas)
	base = {"origem": "aparelho", "marca": adaptadores.marca()}
	lido = danfe.conferir_leitura_do_aparelho(danfe.ler_ocr(_sem_a_nota_do_leitor(paginas), no_celular=True), paginas, android)
	if not _serve(lido, chave):
		return {**base, "situacao": "Não leu", "erro": _(NAO_COMPLETOU if chave else NAO_LEU)}  # o app usa então o caminho da foto
	lido = danfe.sugerir(lido, nota, chave, conferida)
	if chave and "nao_lidos" in lido:  # o código de barras trouxe os dois
		lido["nao_lidos"] = [c for c in lido["nao_lidos"] if c not in ("chave", "remetente.documento")]
	return {**lido, **base, "situacao": "Lida"}


def _serve(lido, chave):
	"""Com o código de barras já lido, a foto serve mesmo sem a chave impressa legível."""
	return bool(lido.get("chave") or (chave and (lido.get("valor_carga") or (lido.get("destinatario") or {}).get("nome"))))


def _sem_a_nota_do_leitor(paginas):
	"""A confiança que o Vision e o ML Kit dão não é a da Oracle, em que `danfe.CONFIANCA_DO_VALOR` foi medida: aqui só vale
	o 0, que o módulo põe na linha que as passadas leram diferente."""
	return [{**p, "linhas": [{**linha, "confianca": int(linha.get("confianca") != 0)} for linha in p["linhas"]]} for p in paginas]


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


def apagar(foto):
	"""Apaga do bucket e do banco. Chamada ao confirmar a Nota, com as permissões de quem confirma."""
	try:
		doc = _minha(foto)
	except frappe.DoesNotExistError:
		# O rascunho sem sinal (#68) subiu depois das 24 horas: a foto já se foi. A de outra pessoa fica como está.
		return frappe.clear_last_message()
	adaptadores.adaptador("ocr").apagar(doc.objeto)
	doc.delete(delete_permanently=True)


def apagar_vencidas():
	"""De hora em hora: nenhuma foto fica mais de 24 horas, confirmada ou não."""
	limite = add_to_date(now_datetime(), hours=-HORAS)
	ocr = adaptadores.adaptador("ocr")
	for linha in frappe.db.get_values("Foto da DANFE", {"creation": ["<", limite]}, ["name", "objeto"], as_dict=True):
		ocr.apagar(linha.objeto)  # se o bucket falhar, a linha fica e a próxima hora tenta de novo
		frappe.delete_doc("Foto da DANFE", linha.name, delete_permanently=True)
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
	frappe.db.set_value("Foto da DANFE", foto, {"situacao": situacao, "resultado": json.dumps(lido)})


def _contar(paginas):
	"""As páginas lidas no mês: avisa a operadora antes de as gratuitas acabarem."""
	mes = f"ocr_paginas_{now_datetime():%Y_%m}"
	antes = cint(frappe.db.get_global(mes))
	frappe.db.set_global(mes, antes + paginas)
	if antes < AVISAR_EM <= antes + paginas:
		alertas.abrir(ALERTA_DO_MES, _("{0} páginas lidas neste mês. Depois de {1}, a Oracle cobra por leitura.").format(antes + paginas, GRATIS))
	elif not antes:  # mês novo
		alertas.fechar(ALERTA_DO_MES)


# --- adaptadores ---


def pendencias():
	"""Só para conferir, sem travar: a leitura da foto ainda não foi medida com documentos de verdade (#69)."""
	return [{"item": _("Leitura da foto da DANFE: medir se acerta 90% dos campos em 100 documentos reais"), "trava": ""}]


class OcrSimulado(adaptadores.Simulador):
	"""O leitor nos testes e no Simulado: campos fixos (spec #51). A foto fica no cache por 24 horas, no lugar do bucket."""

	nome = "Leitura da foto da DANFE"
	campos = ("storage_namespace", "ocr_bucket")
	respostas = ("Campos fixos", "Foto ruim", "Não leu", "Fora do ar")
	CHAVE = "52261233444555000181550010000012341000012340"

	def url_de_envio(self, objeto, tipo):
		par = frappe.generate_hash(length=32)
		frappe.cache.set_value(f"rota:ocr-par:{par}", objeto, expires_in_sec=MINUTOS_DA_URL * 60)
		return get_url(f"/api/method/rota.emissor.ocr.envio_simulado?par={par}")

	def guardar(self, objeto, conteudo, tipo):
		frappe.cache.set_value(f"rota:ocr:{objeto}", conteudo, expires_in_sec=HORAS * 3600)

	def ler(self, objeto, tipo):
		resposta = self.proxima_resposta()
		if resposta == "Fora do ar":
			raise ConnectionError("Leitor simulado fora do ar")
		if resposta == "Não leu":
			return {}
		lido = {
			"chave": self.CHAVE,
			"remetente": {"nome": "REMETENTE DO OCR SIMULADO", "documento": self.CHAVE[6:20], "ie": None},
			"destinatario": {
				"nome": "DESTINATARIO DO OCR SIMULADO", "documento": "11444777000161", "ie": "0012345670053", "logradouro": "Avenida João Naves de Ávila",
				"numero": "500", "bairro": "Centro", "municipio": "Uberlândia", "uf": "MG", "cep": "38400000",
			},
			"transportador": {},
			"modalidade": "0",
			"valor_carga": 1000.0,
			"peso": 500.0,
			"produto": "PRODUTO DO OCR SIMULADO",
			"ncm": "10063021",
			"itens": [],
			"exemplo": True,
		}
		if resposta == "Foto ruim":  # o que a folha amassada costuma perder: a pessoa completa
			lido.update(destinatario={}, ncm=None)
		return lido

	def ler_crlv(self, objeto, tipo):
		resposta = self.proxima_resposta()
		if resposta == "Fora do ar":
			raise ConnectionError("Leitor simulado fora do ar")
		if resposta == "Não leu":
			return {}
		if resposta == "Foto ruim":
			return {"placa": _placa_de_exemplo(objeto), "uf": None, "tipo": "Tração", "tp_rod": None, "eixos": None, "tp_car": None, "exemplo": True}
		return {"placa": _placa_de_exemplo(objeto), "uf": "GO", "tipo": "Tração", "tp_rod": "01", "eixos": 3, "tp_car": "02", "exemplo": True}

	def apagar(self, objeto):
		frappe.cache.delete_value(f"rota:ocr:{objeto}")

	@staticmethod
	def guardada(objeto):
		return frappe.cache.get_value(f"rota:ocr:{objeto}") is not None


def _placa_de_exemplo(objeto):
	"""Uma placa por documento: duas contas de teste não disputam o mesmo caminhão."""
	return f"QA{chr(65 + int(objeto[4:8], 36) % 26)}{int(objeto[8:12], 36) % 10000:04d}"


@frappe.whitelist(allow_guest=True, methods=["PUT"])  # nosemgrep: guest-whitelisted-method  # só no Simulado; o par de 32 caracteres vale 15 minutos
def envio_simulado(par: str):
	"""A URL pré-assinada do Simulado: aceita o PUT sem sessão, como a do Object Storage, por 15 minutos."""
	objeto = adaptadores.simulado() and frappe.cache.get_value(f"rota:ocr-par:{par}")
	if not objeto:
		raise frappe.PermissionError
	conteudo = frappe.request.get_data()
	if not conteudo or len(conteudo) > TAMANHO_MAXIMO:
		frappe.throw(_("Arquivo vazio ou maior que 8 MB."))
	OcrSimulado("ocr").guardar(objeto, conteudo, frappe.request.content_type)


class OcrOci(adaptadores.Real):
	"""Bucket próprio do OCR (ocr_bucket, sem a retenção da guarda legal, com regra de ciclo de vida de 1 dia como rede de
	segurança) e o Document Understanding, que lê o arquivo dali. A credencial é a do usuário do sistema que roda o app
	(~/.oci/config), como na guarda legal."""

	def __init__(self, integracao="ocr", storage=None, leitor=None):
		super().__init__(integracao)
		config = frappe.get_cached_doc(adaptadores.CONFIG)
		self.namespace, self.bucket = config.storage_namespace, config.ocr_bucket
		self._storage, self._leitor = storage, leitor  # o teste passa clientes do SDK apontados para o falso local

	@property
	def storage(self):
		if not self._storage:
			import oci  # importação pesada: só quem fala com a OCI paga

			self._storage = oci.object_storage.ObjectStorageClient(oci.config.from_file())
		return self._storage

	@property
	def leitor(self):
		if not self._leitor:
			import oci

			# Tenta de novo, espaçado, em 429 e 5xx; a tela espera até 3 minutos.
			espera = oci.retry.RetryStrategyBuilder(total_elapsed_time_seconds=120).get_retry_strategy()
			self._leitor = oci.ai_document.AIServiceDocumentClient(oci.config.from_file(), timeout=(10, 60), retry_strategy=espera)
		return self._leitor

	def url_de_envio(self, objeto, tipo):
		import oci

		detalhes = oci.object_storage.models.CreatePreauthenticatedRequestDetails(
			name=f"ocr-{frappe.generate_hash(length=8)}", object_name=objeto, access_type="ObjectWrite",
			time_expires=datetime.now(UTC) + timedelta(minutes=MINUTOS_DA_URL),
		)  # fmt: skip
		par = self.storage.create_preauthenticated_request(self.namespace, self.bucket, detalhes).data
		# `endpoint` sai como modelo, com um trecho por resolver; `get_endpoint` resolve.
		return self.storage.base_client.get_endpoint() + par.access_uri

	def guardar(self, objeto, conteudo, tipo):
		self.storage.put_object(self.namespace, self.bucket, objeto, conteudo, content_type=tipo)

	def ler(self, objeto, tipo):
		return danfe.ler_ocr(self._paginas(objeto))

	def ler_crlv(self, objeto, tipo):
		from rota.emissor import crlv  # o crlv usa a fila daqui

		return crlv.ler_paginas(self._paginas(objeto))

	def _paginas(self, objeto):
		"""As linhas de cada página no formato de `danfe.ler_ocr`."""
		import oci

		modelos = oci.ai_document.models
		lidas = self.leitor.analyze_document(
			modelos.AnalyzeDocumentDetails(
				features=[modelos.DocumentTextExtractionFeature()],
				document=modelos.ObjectStorageDocumentDetails(namespace_name=self.namespace, bucket_name=self.bucket, object_name=objeto),
				compartment_id=self.storage.get_bucket(self.namespace, self.bucket).data.compartment_id,
				language="POR",
			)
		).data.pages or []
		_contar(len(lidas))
		paginas = []
		for pagina in lidas:
			escala = 200 if pagina.dimensions.unit == "INCH" else 1  # o PDF volta em polegadas, e a leitura espera pixels
			largura, altura = pagina.dimensions.width * escala, pagina.dimensions.height * escala
			linhas = [
				{
					"texto": linha.text, "confianca": linha.confidence,
					"caixa": [[v.x * largura, v.y * altura] for v in linha.bounding_polygon.normalized_vertices],
				}
				for linha in pagina.lines or []
			]  # fmt: skip
			paginas.append({"largura": largura, "altura": altura, "linhas": linhas})
		return paginas

	def apagar(self, objeto):
		import oci

		try:
			self.storage.delete_object(self.namespace, self.bucket, objeto)
		except oci.exceptions.ServiceError as e:
			if e.status != 404:  # já apagado (pelo ciclo de vida ou numa tentativa anterior) está certo
				raise

	def testar(self):
		"""Lê de verdade uma imagem de uma palavra: prova o bucket, a permissão do leitor e a leitura no bucket."""
		from io import BytesIO

		from PIL import Image, ImageDraw

		imagem, objeto = Image.new("RGB", (600, 200), "white"), f"ocr/teste-{frappe.generate_hash(length=12)}.png"
		ImageDraw.Draw(imagem).text((60, 60), "DANFE", fill="black", font_size=72)
		conteudo = BytesIO()
		imagem.save(conteudo, "PNG")
		self.guardar(objeto, conteudo.getvalue(), "image/png")
		try:
			lido = " ".join(linha["texto"] for pagina in self._paginas(objeto) for linha in pagina["linhas"])
		finally:
			self.apagar(objeto)
		return _("Conectou no bucket {0} e leu a imagem de teste: {1}.").format(self.bucket, lido or _("nada"))

	@classmethod
	def pendencias(cls, config):
		return [] if config.get("ocr_bucket") else [_(frappe.get_meta(adaptadores.CONFIG).get_label("ocr_bucket"))]
