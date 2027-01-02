"""Leitura da DANFE e sugestão de quem paga (#56). Contrato para a tela Criar nota: pesquisa/danfe.md.

- `conferir_chave(chave, nota)`: a chave lida pelo código de barras (ou digitada) tem 44 posições, é de NF-e,
  o dígito confere e não está em outra Nota da pessoa.
- `ler_arquivo(arquivo)`: o XML da NF-e (nfe_xml.py) ou o PDF da DANFE, pelo conteúdo e não pelo nome. A chave e os campos
  do PDF saem do texto (pdfplumber, em nucleo/isolado.py), sem OCR; PDF sem texto vai ao adaptador `ocr`. Nada é guardado: a pessoa confere na tela e a tela salva a Nota com `emissao.salvar`.
- `sugerir_quem_paga(...)`: transportadora diferente do TAC é subcontratação; senão a modalidade do frete
  decide (0 remetente, 1 destinatário); senão pergunta. A pessoa sempre confirma.
"""

import base64
import binascii
import itertools
import math
import re
import unicodedata
from difflib import SequenceMatcher

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from rota.emissor import dfe, nfe_xml, quem_pode
from rota.nucleo import adaptadores, formatos, isolado, municipios, papel_ativo
from rota.nucleo.documentos import documento_valido
from rota.nucleo.doctype.pessoa.pessoa import logada

MAX_PDF = 10 * 1024 * 1024
POR_HORA = 120  # arquivos por pessoa: uma viagem tem dezenas de NF-e
# cUF e AAMM, o CNPJ (alfanumérico desde a NT 2025.001), modelo, série, número, tpEmis, código e dígito.
CHAVE = re.compile(r"\d{6}[0-9A-Z]{14}\d{24}")
NUMERO = re.compile(r"^\d{1,3}(?:\.\d{3})*,\d+$|^\d+,\d+$")
NCM = re.compile(r"(\d{8})(?=$|\s)")  # na foto, o CST ao lado às vezes vem na mesma caixa
TOMA = {"0": "0", "1": "3"}  # modalidade do frete na NF-e -> toma3 do CT-e (0 remetente, 3 destinatário)
ENTRADA = "NF-e de entrada: confira quem manda e quem recebe."
PERGUNTA = "A DANFE não diz quem paga o frete. Escolha quem paga."

SECAO_DEST = "DESTINATÁRIO / REMETENTE"
SECAO_TRANSP = "TRANSPORTADOR / VOLUMES TRANSPORTADOS"
SECOES_PRODUTOS = ("DADOS DOS PRODUTOS / SERVIÇOS", "DADOS DO PRODUTO / SERVIÇO")
FIM_PRODUTOS = ("DADOS ADICIONAIS", "CÁLCULO DO ISSQN")
MODALIDADE = ("FRETE POR CONTA", "MODALIDADE DO FRETE", "FRETE")
# Os rótulos que a leitura procura, para o OCR acertar a grafia (ex.: "FRLETEPOR CONIA").
ROTULOS = (
	SECAO_DEST, SECAO_TRANSP, *SECOES_PRODUTOS, *FIM_PRODUTOS, "FRETE POR CONTA", "MODALIDADE DO FRETE",
	"NOME / RAZÃO SOCIAL", "CNPJ / CPF", "ENDEREÇO", "BAIRRO / DISTRITO", "MUNICÍPIO", "INSCRIÇÃO ESTADUAL",
	"VALOR TOTAL DA NOTA", "VALOR DO FRETE", "PESO BRUTO", "DESCRIÇÃO DO PRODUTO / SERVIÇO", "NATUREZA DA OPERAÇÃO",
)  # fmt: skip
# Os que a leitura não procura, mas que não podem virar valor do quadro vizinho.
OUTROS_ROTULOS = (
	"CEP", "UF", "FONE / FAX", "DATA DA EMISSÃO", "DATA DA ENTRADA / SAÍDA", "HORA DE ENTRADA / SAÍDA",
	"INSCRIÇÃO ESTADUAL DO SUBST. TRIB", "TOTAL DOS PRODUTOS E TOTAL DA NOTA", "CÁLCULO DO IMPOSTO", "VALOR TOTAL DOS PRODUTOS",
	"VALOR DO SEGURO", "DESCONTO", "OUTRAS DESPESAS ACESSÓRIAS", "BASE DE CÁLCULO DO ICMS", "VALOR DO ICMS", "VALOR DO IPI",
	"CÓDIGO ANTT", "PLACA DO VEÍCULO", "QUANTIDADE", "ESPÉCIE", "NUMERAÇÃO", "PESO LÍQUIDO",
)  # fmt: skip
DOCUMENTO_NO_FIM = re.compile(r"\s*\b(?:[0-9A-Z]{2}\.[0-9A-Z]{3}\.[0-9A-Z]{3}/[0-9A-Z]{4}-\d{2}|\d{3}\.\d{3}\.\d{3}-\d{2}|\d{14}|\d{11})$")
CNPJ_IMPRESSO = r"\b[0-9A-Z]{2}\.[0-9A-Z]{3}\.[0-9A-Z]{3}/[0-9A-Z]{4}-\d{2}\b"
FORMATO_IE = re.compile(r"ISENTO|P?\d{8,14}")  # a de produtor rural de SP começa com P
# No quadro do emitente, que não tem rótulos: o que não é endereço e o que é complemento, não bairro.
SEM_ENDERECO = re.compile(
	r"(?:FONE|TELEFONE|TEL|FAX)\b[\s/.:]*(?:FAX)?[\s:()\d.+-]*|\S+@\S+|(?:HTTPS?://|WWW\.)\S+|(?:CNPJ|IE)\b[\s:]*[\d./-]+", re.IGNORECASE
)
CEP = re.compile(r"\bCEP\b[\s:.]*(\d{2}\.?\d{3}[\s-]?\d{3})\b|\b(\d{2}\.?\d{3}-\d{3})\b", re.IGNORECASE)
LOGRADOURO = re.compile(r"(R|RUA|AV|AVE|AVENIDA|ROD|RODOVIA|EST|ESTRADA|TRAV|TRAVESSA|PRACA|PRAÇA|PC|PÇA|AL|ALAMEDA|LARGO|VIA|QUADRA|QD|SITIO|SÍTIO|FAZENDA|FAZ)\b", re.IGNORECASE)
COMPLEMENTO = re.compile(r"^(KM|SALA|SL|LOJA|LJ|GALPAO|GALPÃO|GP|BLOCO|BL|ANDAR|LOTE|LT|QUADRA|QD|CONJ|CJ|BOX|APTO|FUNDOS|PREDIO|PRÉDIO)\b", re.IGNORECASE)
ENTRE_LINHAS = 20  # pontos: mais longe que isto do item, é carimbo ou anotação à mão, não a descrição dele
LARGURA_DANFE = 575  # pontos de PDF entre as bordas da DANFE em A4
CONFIANCA_DO_VALOR = 0.6  # abaixo disto, em 51 folhas de papel, o OCR trocou algarismo do total
TOLERANCIA_OCR = 3  # o OCR mede a altura das linhas com folga de alguns pixels
CABECALHO_DESCRICAO = {"DESCRICAO", "DO", "DOS", "PROD", "PRODUTO", "PRODUTOS", "SERVICO", "SERVICOS", ""}


# --- o que o app chama ---


@frappe.whitelist(methods=["POST"])
def conferir_chave(chave: str, nota: str | None = None):
	"""A chave lida no navegador, conferida de novo aqui. `erro` vazio: pode usar.
	`outra_nota`: a Nota (não cancelada) da pessoa que já tem esta NF-e; a tela avisa."""
	chave = re.sub(r"[^0-9A-Z]", "", (chave or "").upper())
	resultado = {"chave": chave, "erro": None, "outra_nota": None}
	if len(chave) != 44 or not CHAVE.fullmatch(chave):
		resultado["erro"] = _("A chave da NF-e tem 44 posições; esta tem {0}.").format(len(chave))
	elif chave[20:22] != "55":
		resultado["erro"] = _("Esta chave não é de uma NF-e. Leia o código de barras da DANFE.")
	elif dfe.digito(chave[:43]) != chave[43]:
		resultado["erro"] = _("O último número da chave não confere. Leia de novo ou digite a chave.")
	elif not dfe.chave_valida(chave, "55"):
		resultado["erro"] = _("Esta chave tem o estado, a data, o CNPJ ou o número da NF-e errado. Leia de novo ou digite a chave.")
	else:
		resultado.update(remetente_documento=chave[6:20], serie=int(chave[22:25]), numero=int(chave[25:34]))
		notas = frappe.db.get_values("NF-e da Nota", {"chave": chave, "parenttype": "Nota"}, "parent", pluck=True)
		if nota and nota in notas and frappe.has_permission("Nota", "read", nota):
			resultado["erro"] = _("Esta NF-e já está nesta Nota.")
			return resultado
		filtros = {"name": ["in", [n for n in notas if n != nota]], "situacao": ["!=", "Cancelada"]}
		campos = ["name", "creation", "origem_municipio", "destino_municipio"]
		outra = quem_pode.notas_que_le(filtros, fields=campos, order_by="creation desc", limit=1) if filtros["name"][1] else []
		if outra:
			[achada] = outra
			resultado["outra_nota"] = achada.name
			criada = formatos.data(achada.creation)
			resultado["aviso"] = (
				_("Esta NF-e já está na sua Nota de {0} para {1}, criada em {2}.").format(achada.origem_municipio, achada.destino_municipio, criada)
				if achada.origem_municipio and achada.destino_municipio
				else _("Esta NF-e já está em outra Nota sua, criada em {0}.").format(criada)
			)
	return resultado


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=POR_HORA, seconds=60 * 60, ip_based=False, user_based=True)
def ler_arquivo(arquivo: str, nota: str | None = None, chave: str | None = None, conferida: bool = False):
	"""O XML da NF-e ou o PDF da DANFE, em base64. Devolve os campos para a pessoa conferir e a sugestão de quem paga.
	`chave`: a do código de barras, se já foi lida. `conferida`: a pessoa disse que é ela, e não a impressa."""
	conteudo = _arquivo(arquivo)
	if nfe_xml.e_xml(conteudo):
		leitura = nfe_xml.ler(conteudo)
		avisos = leitura.pop("avisos")
		lido = sugerir(leitura, nota, chave, conferida)
		if "conferencia" in lido:
			lido["conferencia"]["aviso"] = " ".join([*avisos, lido["conferencia"].get("aviso") or ""]).strip() or None
		return {**lido, "origem": "xml", "marca": adaptadores.marca()}
	leitura = ler_texto(conteudo)
	if leitura is None:  # escaneado: vai pela fila do OCR, como a foto
		from rota.emissor import ocr  # o ocr usa a leitura daqui

		lido = ocr.ler_escaneado(conteudo, nota, chave, conferida)
		if lido["situacao"] == "Não leu":
			frappe.throw(_("Não achamos a chave da NF-e neste PDF. Leia o código de barras ou digite a chave."))
		return lido
	if not (chave or leitura.get("chave")):
		frappe.throw(_("Não achamos a chave da NF-e neste PDF. Leia o código de barras ou digite a chave."))
	return {**sugerir(leitura, nota, chave, conferida), "origem": "texto", "marca": adaptadores.marca()}


def sugerir(leitura, nota=None, chave=None, conferida=False):
	"""Os campos lidos com a conferência da chave e a sugestão de quem paga. Se a `chave` do código de barras e a impressa
	divergem, só as duas em `duvida`: a pessoa olha o papel, e a tela pede de novo com a que ela escolheu, `conferida`."""
	impresso = leitura.get("impresso") or {}
	entrada = leitura.get("entrada")
	leitura = {c: v for c, v in leitura.items() if c not in ("impresso", "entrada")}
	if chave:
		if not conferida and leitura.get("chave") not in (None, chave):
			return {"duvida": [conferir_chave(chave, nota), conferir_chave(leitura["chave"], nota)]}
		remetente, destinatario = leitura.get("remetente") or {}, leitura.get("destinatario") or {}
		if not remetente.get("documento") and destinatario.get("documento") != chave[6:20]:  # igual, é o XML de entrada
			remetente = {**remetente, "documento": chave[6:20]}
		leitura = {**leitura, "chave": chave, "remetente": remetente}
	transportador = leitura.get("transportador") or {}
	documento = transportador.get("documento")
	if documento in [(leitura.get(papel) or {}).get("documento") for papel in ("remetente", "destinatario")]:
		documento = None  # frete próprio de quem manda ou recebe: não é outra transportadora
	conferencia = conferir_chave(leitura["chave"], nota)
	if entrada:
		conferencia["aviso"] = " ".join(a for a in (_(ENTRADA), conferencia.get("aviso")) if a)
	return {
		**leitura,
		"conferencia": {**conferencia, "divergencia": divergencia(leitura["chave"], impresso)},
		"sugestao": sugerir_quem_paga(leitura.get("modalidade"), documento, transportador.get("nome")),
	}


def divergencia(chave, impresso):
	"""O que a folha diz diferente da chave, para a pessoa conferir; None quando bate ou quando a folha não deu para ler."""
	numeros, series, documentos = impresso.get("numeros"), impresso.get("series"), impresso.get("documentos")
	partes = []
	if numeros and int(chave[25:34]) not in numeros:
		partes.append(_("o número da NF-e é {0}").format(numeros[0]))
	if series and int(chave[22:25]) not in series:
		partes.append(_("a série é {0}").format(series[0]))
	if documentos and chave[6:20] not in documentos:
		partes.append(_("o CNPJ de quem emitiu é {0}").format(formatos.documento(documentos[0])))
	if partes:
		return _("Na DANFE, {0}, diferente do que está na chave. Confira a chave.").format(", ".join(partes))


@frappe.whitelist(methods=["POST"])
def sugerir_quem_paga(
	modalidade: str | int | None = None, transportador_documento: str | None = None, transportador_nome: str | None = None
):
	"""Para a tela pedir de novo depois que a pessoa corrige a modalidade ou a transportadora."""
	documento = re.sub(r"[^0-9A-Z]", "", (transportador_documento or "").upper())
	if documento and not _e_meu(documento):
		return {
			"subcontratacao": True,
			"toma": "4",
			"tomador": {"documento": documento, "nome": transportador_nome},
			"motivo": _("A DANFE traz a transportadora {0}: você foi subcontratado por ela, e ela paga o frete.").format(
				transportador_nome or formatos.documento(documento)
			),
		}
	modalidade = str(modalidade) if modalidade not in (None, "") else None
	if modalidade in TOMA:
		quem = _("o remetente") if modalidade == "0" else _("o destinatário")
		return {
			"subcontratacao": False,
			"toma": TOMA[modalidade],
			"motivo": _("Pela DANFE, quem paga o frete é {0}.").format(quem),
		}
	return {"subcontratacao": False, "toma": None, "motivo": _(PERGUNTA)}


# --- leitura do texto do PDF ---


def ler_texto(conteudo):
	"""Os campos da DANFE a partir do texto do PDF, ou None se o PDF não tem texto (escaneado)."""
	pdf = isolado.abrir("palavras", conteudo)
	if not pdf:
		frappe.throw(_("Não conseguimos abrir este PDF. Envie o arquivo da DANFE de novo."))
	paginas = [_linhas(palavras) for palavras in pdf["paginas"]]
	return _campos(paginas, pdf["cortado"]) if any(paginas) else None


def ler_ocr(paginas, no_celular=False):
	"""Os campos da DANFE a partir das linhas que o OCR leu na foto (#69): [{largura, altura, linhas:
	[{texto, confianca, caixa: 4 cantos [x, y]}]}]. A foto torta é desentortada pelo ângulo das linhas e a
	escala vira pontos de PDF, para valer a mesma leitura por quadros do PDF com texto. `no_celular`: as linhas são do
	Vision ou do ML Kit (#99), que erram mais, e passam também por `conferir_leitura_da_foto`."""
	paginas = [_palavras_do_ocr(p.get("linhas") or []) for p in paginas or []]
	if not any(paginas):
		return {}
	lido = _campos(paginas, foto=True)
	if not lido["remetente"]["nome"]:  # o canhoto tem letra miúda demais para a foto; o nome grande do emitente serve
		lido["remetente"]["nome"] = (_emitente_nas_linhas_do_celular if no_celular else _emitente_em_destaque)(paginas[0])
	return _conferir_as_do_celular(lido, paginas[0]) if no_celular else _so_o_que_tem_forma(lido)


def _conferir_as_do_celular(lido, pagina):
	duvidas = [] if lido["remetente"]["nome"] else ["remetente.nome"]
	emitente = _documento(_campo(pagina, "CNPJ / CPF", 0))  # o do quadro do emitente, para conferir com o da chave
	uf = lido["remetente"].get("uf")
	antes = [(f"{p}.{c}", p, c) for p, c in PERDIVEIS if lido[p].get(c)]
	lido = _so_o_que_tem_forma(lido)
	duvidas += [campo for campo, p, c in antes if not lido[p].get(c)]
	lido = conferir_leitura_da_foto(lido, emitente, duvidas)
	if not lido["chave"]:
		lido["remetente"]["uf"] = uf  # a do quadro: a da chave que não valeu sai com ela
	return lido


# O que `_so_o_que_tem_forma` pode esvaziar e a pessoa precisa preencher.
PERDIVEIS = (("remetente", "nome"), ("destinatario", "nome"), ("destinatario", "municipio"), ("destinatario", "uf"), ("transportador", "nome"))


def _so_o_que_tem_forma(lido):
	"""Na foto, o OCR gruda quadros e lê rótulo como valor. O que não tem a forma do campo fica vazio, e o app pergunta."""
	for parte in [p for p in (lido["remetente"], lido["destinatario"], lido["transportador"]) if p]:
		parte["nome"] = DOCUMENTO_NO_FIM.sub("", parte.get("nome") or "").strip() or None
		if "ie" in parte:
			ie = _documento(parte["ie"]) or ""
			parte["ie"] = ie if FORMATO_IE.fullmatch(ie) and ie != parte.get("documento") else None
	dest = lido["destinatario"]
	if dest:
		ufs = municipios.estados(dest["municipio"])
		dest["municipio"] = dest["municipio"] if ufs else None
		if dest["uf"] not in (ufs or dfe.UF_IBGE):  # a cidade que só existe em um estado diz qual é
			dest["uf"] = ufs[0] if len(ufs) == 1 else None
		bairro = dest["bairro"] or ""
		junto = CEP.search(bairro)
		cep = dest["cep"] if re.fullmatch(r"\d{8}", dest["cep"] or "") else junto and _documento(junto[1] or junto[2])
		bairro = CEP.sub("", bairro).strip(" ,-")
		dest.update(cep=cep, bairro=bairro if re.search(r"[^\W\d]", bairro) else None)
	if lido["chave"]:  # a chave começa pelo código da UF de quem emitiu, e o dígito dela confere
		lido["remetente"]["uf"] = next((uf for uf, codigo in dfe.UF_IBGE.items() if codigo == lido["chave"][:2]), None)
	if not (lido["transportador"].get("nome") or lido["transportador"].get("documento")):
		lido["transportador"] = {}
	return lido


# Só a leitura no celular passa por aqui: o PDF com texto não erra letra nem algarismo, e a da Oracle foi medida sem isto.
# Descrição emendada: coluna vizinha (CSOSN, CFOP), código do item seguinte, NCM de 8 algarismos ou valor com vírgula
# soltos, ou o mesmo texto lido duas vezes.
COLUNAS_DA_TABELA = re.compile(
	r"\b(CSOSN|CFOP|CST)\b|\b[A-Z]{0,3}\d{1,6}:(?=[A-Z])|\b\d{8}\b|(?<![\w,.])\d{1,3}(?:\.\d{3})*,\d{2,4}(?![\w,])|^(.{6,}?) \2$"
)


# Série da NF-e e o que a chave leva no lugar do CNPJ: Manual de Orientação do Contribuinte, MOC 7.0 Visão Geral, item
# 2.2.8, Tabela 2-4 (confaz.fazenda.gov.br/legislacao/arquivo-manuais/moc7-visao-geral.pdf, p. 21): 000 a 889 e 900 a 909
# o CNPJ do emitente; 890 a 899 (NFA-e, emitida pelo site da SEFAZ) o CNPJ da SEFAZ, "independentemente do emitente
# (CPF ou CNPJ)"; 910 a 969 o CPF do emitente, "precedido por zeros, completando 14 posições". A tabela não diz nada de
# 970 a 999: tratadas como CNPJ do emitente.
SERIES_DE_ORGAO = range(890, 900)
SERIES_DE_CPF = range(910, 970)


def conferir_chave_da_foto(chave, emitente, destinatario=None):
	"""(chave, documento do emitente, nao_lidos). Chave com documento sem dígito próprio certo, ou diferente do documento
	válido que o quadro do emitente mostra, sai vazia (e o documento do emitente também, porque não dá para saber qual dos
	dois foi lido errado). Série de órgão (NFA-e) não é comparada: a chave leva o CNPJ da SEFAZ."""
	if not chave:
		return chave, None, []
	documento, serie = chave[6:20], int(chave[22:25])
	if serie in SERIES_DE_CPF:
		certo = documento[:3] == "000" and documento_valido(documento[3:]) and len(documento[3:]) == 11
		documento = documento[3:]
	else:
		certo = documento_valido(documento) and len(documento) == 14
	if not certo:
		return None, None, ["chave", "remetente.documento"]
	if serie in SERIES_DE_ORGAO:  # quem emitiu foi o órgão: o remetente é o do quadro, se ele tiver dígito certo e não for o do destinatário
		if emitente and documento_valido(emitente) and emitente != destinatario:
			return chave, emitente, []
		return chave, None, ["remetente.documento"]
	# O quadro com dígito errado foi mal lido e não desmente a chave, que fecha os dígitos dela e os do documento de dentro.
	if documento_valido(emitente) and emitente != documento:
		return None, None, ["chave", "remetente.documento"]
	return chave, documento, []


def conferir_produto_pelas_passadas(lido, paginas):
	"""Leitura no aparelho: o módulo marca com confiança 0 a linha que a passada inteira e as faixas leram diferente
	(leitor-danfe). Produto tirado de linha assim fica vazio e em `nao_lidos`."""
	produto = _norm(lido.get("produto") or "")
	discordou = any(
		produto in _norm(linha["texto"]) for pagina in paginas for linha in pagina.get("linhas", []) if linha.get("confianca") == 0
	)
	if produto and discordou:
		lido["produto"] = None
		lido["nao_lidos"] = list(dict.fromkeys([*lido.get("nao_lidos", []), "produto"]))
	return lido


# Campos que a leitura no aparelho deixa vazios por ainda errarem mais que o servidor nas medições do #99 (26/12/2026,
# conjuntos A a E de fotos sintéticas): produto, com letra trocada que nenhuma conferência prova. A pessoa preenche.
VAZIOS_NO_APARELHO = ("produto",)
# No Android, também os que o ML Kit errou mais que o servidor em 179 fotos sintéticas (30/12/2026): nome do remetente 66
# contra 20, nome do destinatário 29 contra 15, peso 10 contra 1 e documento do destinatário 4 contra 0.
VAZIOS_NO_ANDROID = (*VAZIOS_NO_APARELHO, "remetente.nome", "destinatario.nome", "destinatario.documento", "peso")


def conferir_leitura_do_aparelho(lido, paginas, android=False):
	"""A conferência que só vale para as linhas que o celular leu (`ocr.ler_linhas`)."""
	lido = conferir_produto_pelas_passadas(lido, paginas)
	for campo in VAZIOS_NO_ANDROID if android else VAZIOS_NO_APARELHO:
		parte, _ponto, nome = campo.rpartition(".")
		dono = lido.get(parte) or {} if parte else lido
		if dono.get(nome):
			dono[nome] = None
			lido["nao_lidos"] = list(dict.fromkeys([*lido.get("nao_lidos", []), campo]))
	return lido


DOCUMENTO_FORMATADO = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}")


def _nome_contaminado(nome):
	"""Nome que traz o CPF ou CNPJ da célula vizinha, ou que só tem texto de rótulos da DANFE: veio de outro quadro."""
	resto = _norm(nome)
	for rotulo in sorted((_norm(r) for r in ROTULOS), key=len, reverse=True):
		resto = resto.replace(rotulo, "")
	return bool(DOCUMENTO_FORMATADO.search(nome)) or not resto  # só rótulos, como "ENDEREÇO BAIRRO / DISTRITO"


def _confunde_com_o_remetente(lido, documento):
	"""Destinatário com o mesmo documento do remetente: carga de uma fazenda para outra do mesmo dono é nota certa, e
	então os dois nomes lidos são o mesmo. Nomes diferentes, ou um deles faltando, é o OCR com o quadro vizinho.
	O transportador igual ao remetente é o caminhão próprio (modalidade 3) e não passa por aqui."""
	if documento != lido["remetente"].get("documento"):
		return False
	remetente, destinatario = _norm(lido["remetente"].get("nome") or ""), _norm(lido["destinatario"].get("nome") or "")
	return not (remetente and remetente == destinatario)


def conferir_leitura_da_foto(lido, emitente=None, nao_lidos=()):
	"""Campo que a foto não deixa ter certeza fica vazio, e `nao_lidos` diz quais, para a tela pedir que a pessoa preencha.
	- chave: ver `conferir_chave_da_foto`;
	- documento (CPF ou CNPJ, numérico ou alfanumérico) com dígito verificador que não fecha: o OCR trocou um caractere;
	- UF que não existe: o OCR pegou o texto do quadro vizinho;
	- produto quando a descrição trouxe o texto da coluna vizinha ou o código do item seguinte: ela veio emendada.
	Peso e valor da carga não têm outro número no papel que os prove, então ficam como lidos."""
	nao_lidos = list(nao_lidos)
	if lido.get("chave"):
		destinatario = (lido.get("destinatario") or {}).get("documento")
		lido["chave"], lido["remetente"]["documento"], duvidas = conferir_chave_da_foto(lido["chave"], emitente, destinatario)
		nao_lidos += duvidas
	for parte in ("remetente", "destinatario", "transportador"):
		nome = (lido.get(parte) or {}).get("nome")
		if nome and _nome_contaminado(nome):
			lido[parte]["nome"] = None
			nao_lidos.append(f"{parte}.nome")
		documento = (lido.get(parte) or {}).get("documento")
		igual = parte == "destinatario" and documento and _confunde_com_o_remetente(lido, documento)
		if documento and (igual or not documento_valido(documento)):
			lido[parte]["documento"] = None
			nao_lidos.append(f"{parte}.documento")
	uf = (lido.get("destinatario") or {}).get("uf")
	if uf and uf not in dfe.UF_IBGE:
		lido["destinatario"]["uf"] = None
		nao_lidos.append("destinatario.uf")
	if COLUNAS_DA_TABELA.search(lido.get("produto") or ""):
		lido["produto"] = None  # o NCM tem 8 algarismos no próprio texto e não depende da descrição inteira
		nao_lidos.append("produto")
	return {**lido, "nao_lidos": list(dict.fromkeys(nao_lidos))}


def _quadro_do_emitente(linhas):
	"""As palavras à esquerda de "DANFE" e acima da natureza da operação, e a mais alta delas, que é do nome."""
	palavras = [p for linha in linhas for p in linha]
	danfe_ = next((p for p in palavras if _norm(p["text"]) == "DANFE"), None)
	direita = danfe_["x0"] if danfe_ else LARGURA_DANFE * 0.4
	fim = _topo(linhas, "NATUREZA DA OPERAÇÃO") or float("inf")
	quadro = [p for p in palavras if p["x1"] <= direita and p["bottom"] <= fim]
	return quadro, max((p for p in quadro if len(_norm(p["text"])) > 3), key=_altura, default=None)


def _altura(palavra):
	return palavra["bottom"] - palavra["top"]


def _emitente_em_destaque(linhas):
	"""O nome grande do emitente, que pode ocupar duas linhas. Sem o rótulo de baixo, o quadro não tem fim: melhor vazio."""
	quadro, maior = _quadro_do_emitente(linhas)
	if not maior or _topo(linhas, "NATUREZA DA OPERAÇÃO") is None:
		return None
	altura = _altura(maior)
	nome = [
		linha for linha in _linhas(quadro, TOLERANCIA_OCR)
		if _altura(linha[0]) >= 0.85 * altura and abs(linha[0]["top"] - maior["top"]) < 1.6 * altura and not LOGRADOURO.match(linha[0]["text"])
	]  # fmt: skip
	return " ".join(_texto(linha) for linha in nome) or None


def _emitente_nas_linhas_do_celular(linhas):
	"""O nome do emitente, em letra grande, à esquerda de "DANFE" e acima da natureza da operação. Nome comprido quebra
	em até três linhas de tamanho parecido, uma logo abaixo da outra e com a mesma margem ou o mesmo centro; o endereço, de
	letra menor, não entra. Linha parecida e colada que não segue a margem: não dá para saber, e o nome fica vazio.
	Medido nas linhas do Vision e do ML Kit (#99); as da Oracle usam a de cima, medida nas dela."""
	inicio = _topo(linhas, "DATA DE RECEBIMENTO") or 0  # acima dessa fileira é o canhoto, de letra miúda
	quadro = [p for p in _quadro_do_emitente(linhas)[0] if inicio < p["top"] and len(_norm(p["text"])) > 3]
	maior = max(quadro, key=_altura, default=None)
	if maior is None:
		return None
	altura = maior["bottom"] - maior["top"]
	do_tamanho = sorted((p for p in quadro if abs(p["bottom"] - p["top"] - altura) <= altura * 0.5), key=lambda p: p["top"])
	pos = do_tamanho.index(maior)
	nome = [maior]
	for passo in (-1, 1):
		atual, i = maior, pos + passo
		while 0 <= i < len(do_tamanho):
			p = do_tamanho[i]
			vao = p["top"] - atual["bottom"] if passo == 1 else atual["top"] - p["bottom"]
			if vao > altura * 0.4:
				break  # o endereço começa mais longe do que a linha seguinte do nome
			margem = abs(p["x0"] - atual["x0"]) <= altura
			centro = abs((p["x0"] + p["x1"]) / 2 - (atual["x0"] + atual["x1"]) / 2) <= altura
			if not (margem or centro) or len(nome) == 3:
				return None
			nome.append(p)
			atual, i = p, i + passo
	return " ".join(p["text"] for p in sorted(nome, key=lambda p: p["top"]))


def _linhas_do_endereco(linhas):
	"""O texto do quadro do emitente abaixo do nome: letra menor, à esquerda da coluna "DOCUMENTO AUXILIAR"."""
	quadro, maior = _quadro_do_emitente(linhas)
	if not maior:
		return []
	coluna = [p["x0"] for linha in linhas for p in linha if p["top"] > maior["top"] - _altura(maior) and _norm(p["text"]).startswith(("DOCUMENTO", "0ENTRADA", "1SAIDA"))]
	direita = min(coluna, default=float("inf"))
	abaixo = _linhas([p for p in quadro if p["top"] > maior["top"] + _altura(maior) / 2 and p["x1"] <= direita])
	# O nome pode ocupar duas linhas: o endereço começa na primeira de letra menor. Dali em diante vale tudo, porque na foto
	# torta a altura das linhas do endereço varia.
	return [_texto(linha) for linha in itertools.dropwhile(lambda linha: _altura(linha[0]) >= 0.95 * _altura(maior), abaixo)]


def endereco_do_emitente(linhas):
	"""O endereço no quadro do emitente, que cada emissor escreve de um jeito. A cidade é a da lista do IBGE escrita junto
	da UF, e o endereço é o que vem antes dela. Sem essa cidade, só o CEP."""
	texto = "\n".join(linhas)
	achado = CEP.search(texto)
	lido = {"cep": _documento(achado[1] or achado[2])} if achado else {}
	texto = SEM_ENDERECO.sub("\n", CEP.sub("\n", texto))
	texto = re.sub(r"\bS/N\b", "S|N", texto, flags=re.IGNORECASE)
	partes = [p.strip(" .:-") for p in re.split(r"[\n,;/]|\s[-–]\s|-(?=[A-Z]{2}\b)", texto)]
	partes = [p.replace("S|N", "S/N") for p in partes if p]
	for i, parte in enumerate(partes):
		junto = re.fullmatch(r"(.+?)\s*\(?([A-Z]{2})\)?", parte)
		if junto and municipios.existe(junto[1], junto[2]):
			cidade, uf = junto.groups()
		elif i and municipios.existe(partes[i - 1], parte):
			cidade, uf, i = partes[i - 1], parte, i - 1
		else:
			continue
		return {**_rua(partes[:i]), **{"cep": None}, **lido, "municipio": cidade, "uf": uf}
	return lido


def _rua(partes):
	# O nome comprido desce para a linha de baixo: a rua começa onde aparece "RUA", "AV" e afins.
	partes = partes[next((i for i, p in enumerate(partes) if LOGRADOURO.match(p)), 0) :]
	if not partes:
		return {}
	rua, resto, numero = partes[0], partes[1:], None
	if resto and re.fullmatch(r"(?:N[º°O.]*\s*)?(\d[\w-]*|S/N|SN)", resto[0], re.IGNORECASE):
		numero, resto = re.sub(r"^N[º°O.]*\s*(?=\d)", "", resto[0], flags=re.IGNORECASE), resto[1:]
	else:
		rua, numero = _numero_no_fim(rua)
	bairro = next((p for p in reversed(resto) if not COMPLEMENTO.match(p)), None)
	return {"logradouro": rua, "numero": numero, "complemento": ", ".join(p for p in resto if p != bairro) or None, "bairro": bairro}


def _numero_no_fim(rua):
	"""'AVENIDA FARRAPOS 3301' -> a rua e o número. "ROD BR 153", "RUA 7" e "QUADRA 12" não têm o número da casa."""
	junto = re.fullmatch(r"(.*\w)\s+(\d+|S/N)", rua, re.IGNORECASE)
	if not junto or (junto[2].isdigit() and re.search(r"\b(KM|[A-Z]{2}|CONJUNTO|" + LOGRADOURO.pattern + r")$", junto[1], re.IGNORECASE)):
		return rua, None
	return junto.groups()


def _palavras_do_ocr(linhas):
	caixas = [(l["texto"], l["caixa"], l.get("confianca", 1)) for l in linhas if l.get("texto", "").strip("| ") and len(l.get("caixa") or []) == 4]
	if not caixas:
		return []
	angulos = sorted(
		math.atan2(c[1][1] - c[0][1], c[1][0] - c[0][0])
		for _texto_lido, c, _confianca in caixas
		if math.dist(c[0], c[1]) > 3 * math.dist(c[0], c[3])  # só linhas compridas dizem o ângulo
	)
	angulo = angulos[len(angulos) // 2] if angulos else 0
	cos, sen = math.cos(-angulo), math.sin(-angulo)
	retas = []
	for texto, caixa, confianca in caixas:
		xs, ys = zip(*((x * cos - y * sen, x * sen + y * cos) for x, y in caixa), strict=True)
		retas.append((texto, min(xs), max(xs), min(ys), max(ys), confianca))
	esquerda, direita = min(r[1] for r in retas), max(r[2] for r in retas)
	escala = LARGURA_DANFE / ((direita - esquerda) or 1)
	partes = []
	for texto, x0, x1, y0, y1, confianca in retas:
		caixa = {"text": texto, "x0": (x0 - esquerda) * escala, "x1": (x1 - esquerda) * escala, "top": y0 * escala, "bottom": y1 * escala}
		for parte in _fatiar({**caixa, "confianca": confianca}, r"[^|\s][^|]*"):  # "|" é a borda do quadro: são duas colunas
			numeros = re.fullmatch(r"(\d[\d.]*[.,]\d+\s*)+", parte["text"])  # "42,9000 13.728,00" também são duas
			partes += _fatiar(parte, r"\S+") if numeros else [parte]
	return _linhas_da_foto([{**p, "text": _corrigir_ocr(p["text"])} for p in partes])


def _fatiar(palavra, padrao):
	letra = (palavra["x1"] - palavra["x0"]) / len(palavra["text"])
	return [
		{**palavra, "text": m[0].strip(), "x0": palavra["x0"] + m.start() * letra, "x1": palavra["x0"] + m.end() * letra}
		for m in re.finditer(padrao, palavra["text"])
	]


def _linhas_da_foto(palavras):
	"""Cada palavra segue a vizinha da esquerda, não uma altura fixa: o que sobra de inclinação ou de papel curvo se
	acumula de uma ponta à outra da folha e partia a linha do produto em duas."""
	linhas = []
	for p in sorted(palavras, key=lambda p: p["x0"]):
		antes = [linha for linha in linhas if linha[-1]["x1"] <= p["x0"] + TOLERANCIA_OCR]
		perto = min(antes, key=lambda linha: abs(linha[-1]["top"] - p["top"]), default=None)
		if perto and abs(perto[-1]["top"] - p["top"]) < TOLERANCIA_OCR:
			perto.append(p)
		else:
			linhas.append([p])
	return sorted(linhas, key=lambda linha: linha[0]["top"])


def _corrigir_ocr(texto):
	"""Rótulo lido com letra trocada vira o rótulo certo; '3.060.00' vira '3.060,00' (a DANFE sempre tem
	decimais, e o OCR às vezes lê a vírgula como ponto)."""
	if "," not in texto and (decimal := re.fullmatch(r"(\d{1,3}(?:\.\d{3})*)\.(\d{2,4})", texto)):
		return f"{decimal[1]},{decimal[2]}"
	texto = re.sub(r"^([^\s:]{1,60}): (?=\S)", r"\1:", texto)  # "P001: ARROZ" no leiaute da NT 2026.010 é "P001:ARROZ"
	return _rotulo(texto, ROTULOS) or texto


def _rotulo(texto, rotulos):
	"""O rótulo que `texto` é, com até uma em cada cinco letras trocada; os de até 3 letras, só iguais ("CE" não é "CEP")."""
	alvo = _norm(texto)
	if len(alvo) <= 3:
		return alvo if alvo in rotulos else None
	if len(alvo) > 40:
		return None
	parecido = max(rotulos, key=lambda r: SequenceMatcher(None, alvo, _norm(r)).ratio())
	return parecido if SequenceMatcher(None, alvo, _norm(parecido)).ratio() >= 0.8 else None


def _campos(paginas, cortado=False, foto=False):
	chaves = {c for c in (_chave(p) for p in paginas) if c}
	if len(chaves) > 1:
		frappe.throw(_("Este PDF tem mais de uma DANFE. Envie uma de cada vez."))
	p1 = paginas[0]
	dest = _topo(p1, SECAO_DEST)
	transp = _topo(p1, SECAO_TRANSP)
	if transp is None:  # título da seção ilegível na foto: a linha de rótulos dela começa no "FRETE POR CONTA"
		transp = _topo(p1, "FRETE POR CONTA")
	# O quadro do destinatário acaba onde começam os valores, mesmo que o título da seção seguinte não saia na foto.
	valores = dest and next((a[1]["top"] for r in ("VALOR DO FRETE", "VALOR TOTAL DA NOTA") if (a := _achar(p1, r, dest))), transp)
	chave = chaves.pop() if chaves else None
	endereco = _endereco(_campo(p1, "ENDEREÇO", dest, valores))

	def parte(depois, ate=None):
		return {
			"nome": _campo(p1, "NOME / RAZÃO SOCIAL", depois, ate),
			"documento": _documento(_campo(p1, "CNPJ / CPF", depois, ate)),
		}

	canhoto = re.search(r"RECEBEMOS DE (.+?) OS PRODUTOS", " ".join(_texto(linha) for linha in p1))
	valor_carga = _valor_da_carga(p1)
	todos = [item for pagina in paginas for item in _itens(pagina, valor_carga)]
	itens = [item for item in todos if item["valor"]]
	principal = max(itens, key=lambda i: i["valor"], default={})
	# O que falta para fechar o total pode ser um item que ninguém leu. Se ele pode ser maior que o maior dos lidos, a pessoa é
	# quem diz o produto. O PDF com texto só perde item quando sabe que perdeu; na foto, a linha some sem avisar.
	perdeu = cortado or len(itens) < len(todos)
	falta = (valor_carga or math.inf) - sum(i["valor"] for i in itens) if perdeu or (foto and valor_carga) else 0
	if principal and falta > principal["valor"]:
		principal = {}
	modalidade = next((m for r in MODALIDADE if (m := _campo(p1, r, transp))), None)
	transportador = parte(transp) if transp is not None else {}
	topo = " ".join(_texto(linha) for linha in p1 if dest is None or linha[0]["top"] < dest)
	return {
		"chave": chave,
		"entrada": _e_de_entrada(p1, dest),
		"impresso": _impresso(topo, _documento(_campo(p1, "CNPJ / CPF", dest, valores))),
		"remetente": {
			"nome": canhoto and canhoto.group(1).strip(),
			"documento": chave and chave[6:20],
			"ie": _campo(p1, "INSCRIÇÃO ESTADUAL", 0, dest),
			**endereco_do_emitente(_linhas_do_endereco(p1)),
		},
		"destinatario": {
			**parte(dest, valores),
			**endereco,
			"bairro": _campo(p1, "BAIRRO / DISTRITO", dest, valores),
			"cep": _documento(_campo(p1, "CEP", dest, valores)),
			"municipio": _campo(p1, "MUNICÍPIO", dest, valores),
			"uf": _campo(p1, "UF", dest, valores),
			"ie": _campo(p1, "INSCRIÇÃO ESTADUAL", dest, valores),
		}
		if dest is not None
		else {},
		"transportador": transportador if transportador.get("documento") or transportador.get("nome") else {},
		"modalidade": (re.search(r"(?<![\d./-])\d(?![\d./])", modalidade or "") or [None])[0],
		"valor_carga": valor_carga,
		"valor_frete": _numero(_campo(p1, "VALOR DO FRETE", 0)) or None,  # zero não diz que o frete é de graça
		"peso": _numero(_campo(p1, "PESO BRUTO", transp or 0)),
		"produto": principal.get("descricao") or None,
		"ncm": principal.get("ncm"),
		"itens": itens,
	}


def _e_de_entrada(linhas, dest):
	"""O 0 no quadrinho à direita de "0 - ENTRADA / 1 - SAÍDA", no alto da folha.
	shortcut: quadrinho em outro lugar fica sem aviso; rever com folhas de outros emissores."""
	palavras = [p for linha in linhas if dest is None or linha[0]["top"] < dest for p in linha]
	rotulo = next((p for p in palavras if re.fullmatch(r"0?ENTRADA", _norm(p["text"]))), None)
	return rotulo is not None and any(
		p["text"].strip() == "0" and 0 < p["x0"] - rotulo["x1"] < 60 and abs(p["top"] - rotulo["top"]) < 2 * _altura(rotulo) for p in palavras
	)


def _impresso(topo, destinatario):
	"""Número, série e CNPJ de quem emitiu, escritos na folha acima do destinatário, para comparar com os da chave. O
	canhoto também traz o CNPJ do destinatário: sem saber qual é ele, o CNPJ não se compara."""
	documentos = [_documento(d) for d in re.findall(CNPJ_IMPRESSO, topo)] if destinatario else []
	return {
		"numeros": [int(n.replace(".", "")) for n in re.findall(r"N\s?[º°o]?\.?:?\s*(\d{3}\.\d{3}\.\d{3})\b", topo)],
		"series": [int(s) for s in re.findall(r"S[ÉE]RIE:?\s*(\d{1,3})\b", topo, re.IGNORECASE)],
		"documentos": [d for d in documentos if d != destinatario],
	}


def _arquivo(arquivo):
	try:
		conteudo = base64.b64decode((arquivo or "").split(",")[-1], validate=True)
	except binascii.Error, ValueError:
		conteudo = b""
	if not conteudo.startswith(b"%PDF") and not nfe_xml.e_xml(conteudo):
		frappe.throw(_("Envie o XML da NF-e ou o PDF da DANFE."))
	if len(conteudo) > MAX_PDF:
		frappe.throw(_("O PDF passa de 10 MB. Envie só a DANFE."))
	return conteudo


def _valor_da_carga(linhas):
	"""O total da nota, ou None para o app perguntar: sem os centavos ele saiu cortado, e com pouca confiança do OCR só
	vale se outro quadro da folha traz o mesmo número."""
	lido = (_palavras_do_campo(linhas, "VALOR TOTAL DA NOTA", 0) or [{"text": ""}])[0]
	valor = _numero(lido["text"])
	if valor is None or not re.search(r",\d\d(?!\d)", lido["text"]):
		return None
	iguais = [p for linha in linhas for p in linha if _numero(p["text"]) == valor]
	return valor if any(p.get("confianca", 1) >= CONFIANCA_DO_VALOR for p in iguais) else None


def _linhas(palavras, tolerancia=2):
	"""As palavras (com posição) de uma página em linhas, de cima para baixo e da esquerda para a direita."""
	linhas = []
	for p in sorted(palavras, key=lambda p: (round(p["top"]), p["x0"])):
		if linhas and abs(linhas[-1][0]["top"] - p["top"]) < tolerancia:
			linhas[-1].append(p)
		else:
			linhas.append([p])
	return [sorted(linha, key=lambda p: p["x0"]) for linha in linhas]


def _norm(texto):
	sem_acento = unicodedata.normalize("NFKD", texto.upper()).encode("ascii", "ignore").decode()
	return re.sub(r"[^A-Z0-9]", "", sem_acento)


def _texto(palavras):
	return " ".join(p["text"] for p in palavras)


def _achar(linhas, rotulo, depois=0):
	"""(linha, primeira palavra, palavra seguinte ou None) do rótulo, na primeira linha abaixo de `depois`."""
	alvo = _norm(rotulo)
	for i, linha in enumerate(linhas):
		if linha[0]["top"] < depois:
			continue
		for j in range(len(linha)):
			junto = ""
			for k in range(j, len(linha)):
				junto += _norm(linha[k]["text"])
				if junto == alvo:
					return i, linha[j], linha[k + 1] if k + 1 < len(linha) else None
				if not alvo.startswith(junto):
					break
	return None


def _topo(linhas, rotulo):
	achado = _achar(linhas, rotulo)
	return achado and linhas[achado[0]][0]["top"]


def _campo(linhas, rotulo, depois, ate=None):
	dentro = _palavras_do_campo(linhas, rotulo, depois, ate)
	return _texto(dentro) if dentro else None


def _palavras_do_campo(linhas, rotulo, depois, ate=None):
	"""O valor de um quadro da DANFE: rótulo pequeno em cima, valor logo abaixo, entre o começo do rótulo e o
	rótulo seguinte da mesma altura. `ate`: o começo da seção seguinte, para não ler o quadro de outra pessoa."""
	if depois is None:
		return None
	achado = _achar(linhas, rotulo, depois)
	if not achado:
		return None
	i, inicio, seguinte = achado
	if ate and inicio["top"] >= ate:
		return None
	altura = _altura(inicio)
	# Na foto torta, os rótulos da mesma altura podem ter caído em linhas diferentes.
	vizinhos = [p for linha in linhas[max(i - 2, 0) : i + 3] for p in linha if abs(p["top"] - inicio["top"]) < altura and p["x0"] > inicio["x1"]]
	fim = min([p["x0"] for p in vizinhos if _eh_rotulo(p)] + ([seguinte["x0"]] if seguinte else []), default=float("inf"))
	for linha in linhas[i + 1 : i + 4]:
		if linha[0]["top"] - inicio["bottom"] > 1.6 * altura:
			break  # quadro vazio: a próxima linha já é de outros rótulos
		dentro = [p for p in linha if inicio["x0"] - 3 <= p["x0"] < fim - 3 and not _eh_rotulo(p)]
		if dentro:
			return dentro
	return None


def _eh_rotulo(palavra):
	return bool(_rotulo(palavra["text"], (*ROTULOS, *OUTROS_ROTULOS)))


def _chave(linhas):
	for texto in [re.sub(r"\s", "", _texto(linha)) for linha in linhas]:
		for achado in re.finditer(f"(?=({CHAVE.pattern}))", texto):  # com sobreposição: a linha tem outros números
			chave = achado.group(1)
			if chave[20:22] == "55" and dfe.digito(chave[:43]) == chave[43]:
				return chave
	return None


def _documento(texto):
	return re.sub(r"[^0-9A-Z]", "", (texto or "").upper()) or None


def _numero(texto):
	texto = (texto or "").split(" ")[0]
	return float(texto.replace(".", "").replace(",", ".")) if NUMERO.match(texto) else None


def _endereco(texto):
	"""'RUA DAS FLORES, 45, SALA 2' -> logradouro, número e complemento."""
	if not texto:
		return {}
	partes = [p.strip() for p in texto.split(",")]
	if len(partes) == 1:
		return dict(zip(("logradouro", "numero"), _numero_no_fim(texto), strict=True))
	return {"logradouro": partes[0], "numero": partes[1], "complemento": ", ".join(partes[2:]) or None}


def _itens(linhas, valor_carga=None):
	"""Os itens da tabela de produtos de uma página. Uma linha de item tem quantidade, valor unitário e valor
	total seguidos (quantidade x unitário = total); as linhas seguintes sem isso continuam a descrição."""
	secao = next((t for s in SECOES_PRODUTOS if (t := _topo(linhas, s)) is not None), None)
	if secao is None:
		return []
	coluna = _coluna_descricao(linhas, secao)
	if not coluna:
		return []
	i, esquerda, direita = coluna
	fim = min((t for r in FIM_PRODUTOS if (t := _topo(linhas, r)) is not None and t > secao), default=float("inf"))
	itens, nomes, deslocada, anterior = [], [], False, 0
	for linha in linhas[i + 1 :]:
		if linha[0]["top"] >= fim:
			break
		meio = (esquerda + direita) / 2  # o NCM da foto torta começa um pouco antes da coluna dele
		ncms = [p for p in linha if p["x0"] > meio and NCM.match(p["text"])]
		descricao = [p for p in linha if esquerda - 4 <= p["x0"] < direita - 4 and p not in ncms]  # a coluna seguinte começa ali
		valores = _quantidade_unitario_total(linha)
		if not valores and ncms and valor_carga and any(_numero(p["text"]) == valor_carga for p in linha):
			valores = None, None, valor_carga  # a conta não fecha, mas a linha traz o total da nota: é o item inteiro
		if itens and not (valores or ncms) and linha[0]["top"] - anterior > ENTRE_LINHAS:
			continue
		if descricao or valores or ncms:
			anterior = linha[0]["top"]
		if any(_norm(p["text"]) not in CABECALHO_DESCRICAO for p in descricao):
			nomes.append(_texto(descricao))
		if valores or ncms:  # com NCM e sem a conta fechando, é um item que não deu para ler
			fora = [p["text"] for p in linha if p not in descricao]
			quantidade, _unitario, valor = valores or (None, None, None)
			itens.append({"partes": [_texto(descricao)], "fora": fora, "quantidade": quantidade, "valor": valor})
		elif itens and descricao:
			itens[-1]["partes"].append(_texto(descricao))
		elif nomes and not itens:
			deslocada = True  # nome sem valores antes do primeiro item: na foto torta, cada nome caiu no item de baixo
	if deslocada:  # um nome para cada item casa pela ordem; senão, sem nome
		if len(itens) == 1 and valor_carga and itens[0]["valor"] == valor_carga:
			nomes = [" ".join(nomes)]  # o único item vale a nota inteira: todo o texto é dele
		nomes = nomes if len(nomes) == len(itens) else [""] * len(itens)
		itens = [{**item, "partes": [nome]} for item, nome in zip(itens, nomes, strict=True)]
	return [_item(i) for i in itens]


def _coluna_descricao(linhas, depois):
	"""(linha do cabeçalho, começo e fim da coluna da descrição) na tabela de produtos."""
	for i, linha in enumerate(linhas):
		if linha[0]["top"] < depois:
			continue
		for j, p in enumerate(linha):
			if _norm(p["text"]).startswith("DESCRI"):
				# Na foto torta, os títulos das outras colunas podem ter caído na linha de cima ou na de baixo.
				perto = [q for l in linhas[max(i - 1, 0) : i + 2] for q in l if abs(q["top"] - p["top"]) < _altura(p)]
				seguintes = [q["x0"] for q in perto if q["x0"] > p["x1"] and _norm(q["text"]) not in CABECALHO_DESCRICAO]
				antes = linha[j - 1]["x1"] if j else max((q["x1"] for q in perto if q["x1"] < p["x0"]), default=0)
				return i, antes, min(seguintes, default=float("inf"))
	return None


def _quantidade_unitario_total(linha):
	"""Três números seguidos em que a conta fecha, ou quatro, com o desconto entre o unitário e o total. Só a quantidade
	pode vir sem decimais, e só vale se a conta não fechou sem os inteiros: o CST e o CFOP também são."""
	for quantidade in (NUMERO, re.compile(NUMERO.pattern + r"|^\d{1,6}$")):
		textos = [p["text"] for p in linha if quantidade.match(p["text"])]
		for i, texto in enumerate(textos):
			q = float(texto.replace(".", "").replace(",", "."))
			u, a, b = (*[_numero(t) for t in textos[i + 1 : i + 4]], None, None, None)[:3]
			for desconto, total in ((0, a), (a, b)):
				if u and total and desconto is not None and abs(q * u - desconto - total) <= 0.01 + q * 0.005:
					return q, u, total
	return None


def _item(item):
	texto = " ".join(item["partes"])
	ncm = re.search(r"NCM\s*(\d{8})", texto) or next(
		(m for t in item["fora"] if (m := NCM.match(t))), None
	)
	descricao = re.sub(r"\[[^\]]*\]", "", texto)  # [NCM ...] e [cClassTrib ...] do leiaute da NT 2026.010
	descricao = re.sub(r"^[^\s:]{1,60}:(?=\S)", "", descricao.strip())  # o código do produto, no mesmo leiaute
	if not re.search(r"[^\W\d_]{3}", descricao):  # sem palavra nenhuma, são os números das outras colunas
		descricao = ""
	return {
		"descricao": re.sub(r"\s+", " ", descricao).strip(),
		"ncm": ncm and ncm.group(1),
		"quantidade": item["quantidade"],
		"valor": item["valor"],
	}


# --- OCR (o #69 traz a foto, a fila e o adaptador real) ---


def _e_meu(documento):
	"""No CNPJ valem os 8 primeiros: a matriz e a filial são a mesma empresa, e uma não subcontrata a outra."""
	return any(documento == meu or (len(documento) == len(meu) == 14 and documento[:8] == meu[:8]) for meu in _meus_documentos())


def _meus_documentos():
	"""CPF de quem está logado, CNPJ dos Emitentes dela e das Empresas em que está na equipe: a transportadora
	igual a um deles é a própria, não subcontratação."""
	pessoa = logada("name", "cpf")
	if not pessoa:
		return set()
	cnpjs = frappe.db.get_values("Emitente", {"name": ["in", papel_ativo.emitentes(pessoa.name)]}, "cnpj", pluck=True)
	empresas = frappe.db.get_values("Membro da Empresa", {"pessoa": pessoa.name, "situacao": "Ativo", **papel_ativo.so_a_empresa()}, "empresa", pluck=True)
	if empresas:
		cnpjs += frappe.db.get_values("Empresa", {"name": ["in", empresas]}, "cnpj", pluck=True)
	return {pessoa.cpf, *cnpjs} - {None}
