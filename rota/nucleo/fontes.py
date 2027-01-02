"""Fontes oficiais: tudo o que vem de um órgão e muda com o tempo passa por aqui, no Emissor e no Frete.

Cada módulo declara as suas em `rota_fontes_oficiais` (hooks). De madrugada um job só pega as que venceram, uma por vez:
pergunta ao site se mudou (ETag), baixa, lê o conteúdo útil e compara a assinatura dele com a última aceita. Igual, só anota
a data. O que vier vazio, quebrado ou fora do esperado não troca nada. A equipe recebe um resumo só, e a emissão nunca espera
por nada disto. São páginas públicas: nenhum dado de cliente sai no pedido, e site que barra programa fica no envio manual.
"""

import gzip
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import frappe
import requests
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate, now_datetime, time_diff_in_hours, today

from rota.nucleo import alertas

DOCTYPE = "Fonte Oficial"
ALVO = "Fontes oficiais"
SOZINHO, PESSOA, AVISO = "Atualiza sozinho", "Espera uma pessoa", "Só avisa"
EM_DIA, RELENDO, MUDOU, ARQUIVO = "Em dia", "Lendo de novo", "Mudou: veja", "Esperando o arquivo"
FORA, RECUSADA, NAO_SEI = "Site fora do ar", "Conteúdo recusado", "Não sei se está atual"
LIMITE_MB, PRAZO_S = 20, 120
FALHAS_ATE_AVISAR = 3
HORAS_ENTRE_LEITURAS = 6
DIAS_SEM_LER = 15


class NaoServe(Exception):
	"""O que veio não é o esperado: vale o que já estava, e a equipe é avisada na hora."""


@dataclass(frozen=True)
class Fonte:
	nome: str
	url: str  # endereço fixo; {ano} vira o ano de hoje
	modo: str
	dias: int
	por_que: str  # o porquê da frequência, para quem abre o registro no Desk
	ler: Callable | None = None  # bytes -> conteúdo útil; levanta NaoServe. None: o site barra programa, envio manual
	gravar: Callable | None = None  # conteúdo útil -> o que mudou, em texto
	dinheiro: bool = False  # mexe em valor: duas leituras iguais, com intervalo, e a equipe fica sabendo
	perto: Callable = lambda dia: False  # perto de data conhecida de mudança a conferência é diária
	pode_faltar: bool = False  # a página do ano novo demora a sair: 404 não é falha
	inicial: str = ""  # a cópia que vai no app, para instalar sem internet
	pedido: str = ""  # sem `ler`: o que a equipe precisa fazer
	mudanca: str = ""  # no lugar do que entrou e saiu, quando o conteúdo não é para gente ler
	aprovar: Callable | None = None  # no modo PESSOA: (conteúdo lido, início da vigência) -> grava
	recebida: Callable | None = None  # sem `ler`: (quando, quantos itens) do último arquivo enviado


def registro():
	return {f.nome: f for caminho in frappe.get_hooks("rota_fontes_oficiais") for f in frappe.get_attr(caminho)}


def madrugada():
	"""O agendador só enfileira: quem espera site oficial é a fila longa."""
	frappe.enqueue(conferir_vencidas, queue="long", timeout=3600, job_id="fontes-oficiais", deduplicate=True)


def conferir_vencidas():
	novidades = []
	for fonte in registro().values():
		doc = _registro_de(fonte)
		if getdate(doc.proxima_conferencia) <= getdate(today()) and _conferir(fonte, doc):
			novidades.append(fonte.nome)
		if not frappe.in_test:
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # uma fonte que quebra não desfaz as anteriores
	_resumir(novidades)


@frappe.whitelist(methods=["POST"])
def conferir_agora(nome: str):
	"""O botão do Desk."""
	frappe.only_for("System Manager")
	frappe.enqueue(
		conferir_uma, queue="long", job_id=f"fonte-{nome}", deduplicate=True, enqueue_after_commit=True, now=frappe.in_test, nome=nome
	)


def conferir_uma(nome):
	fonte = registro()[nome]
	_resumir([nome] if _conferir(fonte, _registro_de(fonte)) else [])


@frappe.whitelist(methods=["POST"])
def ja_vi(nome: str):
	"""Alguém da equipe viu o que mudou, ou olhou a página que o app não consegue ler: sai do resumo."""
	frappe.only_for("System Manager")
	fonte = registro()[nome]
	doc = _registro_de(fonte)
	if doc.situacao == MUDOU:
		doc.situacao = EM_DIA
	elif doc.situacao == ARQUIVO and not fonte.recebida:
		doc.update({"situacao": EM_DIA, "lida_em": now_datetime(), "proxima_conferencia": add_days(today(), fonte.dias)})
	_salvar(doc)
	_resumir([])


@frappe.whitelist(methods=["POST"])
def aprovar(nome: str, inicio: str):
	"""O toque de quem conferiu: o que o app leu na fonte passa a valer a partir de `inicio`."""
	frappe.only_for("System Manager")
	fonte = registro()[nome]
	doc = _registro_de(fonte)
	if not fonte.aprovar or doc.situacao != MUDOU:
		frappe.throw(_("Não há mudança esperando aprovação aqui."))
	fonte.aprovar(json.loads(doc.conteudo), getdate(inicio))
	ja_vi(nome)


def carga_inicial():
	"""Install e migrate: o registro de cada fonte e a cópia que vai no app, sem internet. Não mexe no que já foi lido."""
	for fonte in registro().values():
		if frappe.db.exists(DOCTYPE, fonte.nome):
			continue
		doc = _registro_de(fonte)
		if fonte.inicial:
			corpo = (Path(__file__).parent / "listas_iniciais" / fonte.inicial).read_bytes()
			_aceitar(fonte, doc, fonte.ler(gzip.decompress(corpo) if fonte.inicial.endswith(".gz") else corpo))
		_salvar(doc)


def _registro_de(fonte):
	doc = frappe.get_doc(DOCTYPE, fonte.nome) if frappe.db.exists(DOCTYPE, fonte.nome) else frappe.new_doc(DOCTYPE, nome=fonte.nome)
	doc.update({"endereco": fonte.url, "modo": fonte.modo, "dias": fonte.dias, "por_que": fonte.por_que})
	return doc


def _salvar(doc):
	doc.flags.ignore_permissions = True
	doc.save()


def _conferir(fonte, doc):
	"""Confere uma fonte. True quando há novidade para a equipe."""
	antes = doc.situacao
	doc.conferida_em = now_datetime()
	if not fonte.ler:
		if fonte.recebida:
			doc.lida_em, doc.quantidade = fonte.recebida()
		# A página que só gente abre foi lida antes de o app sair: o primeiro lembrete conta da instalação.
		desde = doc.lida_em or (None if fonte.recebida else doc.creation)
		vence = getdate(add_days(desde, fonte.dias)) if desde else getdate(today())
		vencida = vence <= getdate(today())
		doc.situacao = ARQUIVO if vencida else EM_DIA
		doc.proxima_conferencia = add_days(today(), 7) if vencida else vence
		_salvar(doc)
		return vencida and antes != ARQUIVO
	try:
		doc.situacao = _ler(fonte, doc) or (MUDOU if antes == MUDOU else EM_DIA)
		doc.erro, doc.falhas, doc.lida_em = None, 0, now_datetime()
		diaria = doc.situacao == RELENDO or fonte.perto(getdate(today()))
		espera = 1 if diaria else fonte.dias
	except (requests.RequestException, NaoServe) as erro:
		doc.falhas = cint(doc.falhas) + 1
		doc.situacao = RECUSADA if isinstance(erro, NaoServe) else FORA
		if doc.lida_em and get_datetime(doc.lida_em) < get_datetime(add_days(now_datetime(), -DIAS_SEM_LER)):
			doc.situacao = NAO_SEI
		doc.erro = str(erro)[:500]
		espera = min(2 ** (doc.falhas - 1), 7, fonte.dias)
	doc.proxima_conferencia = add_days(today(), espera)
	_salvar(doc)
	if doc.situacao == MUDOU:
		return antes != MUDOU or doc.flags.mudou
	return doc.situacao != antes and _aberta(doc)


def _ler(fonte, doc):
	"""Baixa, compara e grava. Devolve a situação, ou None se nada mudou."""
	try:
		corpo, etag, modificada = baixar(fonte.url.replace("{ano}", str(getdate(today()).year)), doc.etag, doc.modificada)
	except requests.HTTPError as erro:
		if fonte.pode_faltar and erro.response.status_code == 404:
			return None
		raise
	if corpo is None:
		return None
	try:
		conteudo = fonte.ler(corpo)
	except (ValueError, KeyError, TypeError, AttributeError, IndexError) as erro:
		raise NaoServe(_("o formato mudou: {0}").format(str(erro))) from erro
	mudou = False
	if (assinatura := _assinatura(conteudo)) != doc.assinatura:
		if fonte.dinheiro and not _segunda_leitura(doc, assinatura):
			return RELENDO
		_aceitar(fonte, doc, conteudo)
		mudou = bool(doc.resumo) and (fonte.dinheiro or fonte.modo != SOZINHO)
		doc.flags.mudou = mudou
	# Só do que foi aceito: senão o 304 seguinte esconderia o que foi recusado.
	doc.etag, doc.modificada = etag, modificada
	return MUDOU if mudou else None


def _texto(conteudo):
	return json.dumps(conteudo, ensure_ascii=False, sort_keys=True, default=str)


def _assinatura(conteudo):
	return hashlib.sha256(_texto(conteudo).encode()).hexdigest()


def _aceitar(fonte, doc, conteudo):
	doc.resumo = _gravar(fonte, conteudo) if fonte.gravar else _diferenca(fonte, doc, conteudo)
	doc.update({"assinatura": _assinatura(conteudo), "mudou_em": now_datetime(), "quantidade": 0 if fonte.dinheiro else len(conteudo)})
	doc.candidata = doc.candidata_em = None
	if not fonte.gravar or fonte.aprovar:
		doc.conteudo = _texto(conteudo)


def _segunda_leitura(doc, assinatura):
	if doc.candidata != assinatura:
		doc.candidata, doc.candidata_em = assinatura, now_datetime()
		return False
	return time_diff_in_hours(now_datetime(), doc.candidata_em) >= HORAS_ENTRE_LEITURAS


def _gravar(fonte, conteudo):
	frappe.db.savepoint("fonte_oficial")
	try:
		return fonte.gravar(conteudo)
	except NaoServe:
		frappe.db.rollback(save_point="fonte_oficial")
		raise
	except Exception as erro:
		frappe.db.rollback(save_point="fonte_oficial")
		frappe.log_error(f"Fonte oficial: {fonte.nome}")
		raise NaoServe(_("erro ao gravar: veja o Error Log")) from erro


def _diferenca(fonte, doc, conteudo):
	if not doc.assinatura:
		return ""  # a primeira leitura é o ponto de partida
	if fonte.mudanca:
		return _(fonte.mudanca)
	antes = json.loads(doc.conteudo or "[]")
	linhas = [_("Entrou: {0}").format(x) for x in conteudo if x not in antes]
	linhas += [_("Saiu: {0}").format(x) for x in antes if x not in conteudo]
	return "\n".join(linhas[:10] + ([_("e mais {0}").format(len(linhas) - 10)] if len(linhas) > 10 else []))


def _aberta(doc):
	"""Pede alguém da equipe. Site fora só conta depois de três falhas seguidas."""
	if doc.situacao == FORA:
		return cint(doc.falhas) >= FALHAS_ATE_AVISAR
	return doc.situacao in (MUDOU, ARQUIVO, RECUSADA, NAO_SEI)


def _resumir(novidades):
	"""Um Alerta só, com tudo o que espera a equipe; e-mail só quando há novidade."""
	abertas = [
		d for d in frappe.get_all(DOCTYPE, fields=["name", "situacao", "resumo", "erro", "falhas"], order_by="name") if _aberta(d)
	]
	if not abertas:
		return alertas.fechar(ALVO)
	conhecidas = registro()
	linhas = []
	for d in abertas:
		pedido = conhecidas[d.name].pedido if d.situacao == ARQUIVO and d.name in conhecidas else d.erro
		linhas.append(f"{d.name}: {(d.resumo if d.situacao == MUDOU else _(pedido or '')) or d.situacao}")
	alertas.abrir(ALVO, "\n".join(linhas), de_novo=bool(novidades))


def baixar(url, etag=None, modificada=None):
	"""(corpo, ETag, Last-Modified). O corpo é None quando o site responde que não mudou."""
	cabecalhos = {nome: valor for nome, valor in (("If-None-Match", etag), ("If-Modified-Since", modificada)) if valor}
	limite = time.monotonic() + PRAZO_S
	with requests.get(url, headers=cabecalhos, timeout=(10, 30), stream=True) as resposta:
		if resposta.status_code == 304:
			return None, etag, modificada
		resposta.raise_for_status()
		if urlsplit(resposta.url)[:2] != urlsplit(url)[:2]:
			raise NaoServe(_("o site mandou para outro endereço"))
		corpo = bytearray()
		for pedaco in resposta.iter_content(65536):
			corpo += pedaco
			if len(corpo) > LIMITE_MB * 1024 * 1024 or time.monotonic() > limite:
				raise NaoServe(_("o arquivo passou do tamanho ou do tempo esperado"))
		return bytes(corpo), resposta.headers.get("ETag"), resposta.headers.get("Last-Modified")
