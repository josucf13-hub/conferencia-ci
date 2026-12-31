"""Leitura da DANFE e sugestão de quem paga (#56). Contrato para a tela Criar nota: pesquisa/danfe.md.

- `conferir_chave(chave, nota)`: a chave lida pelo código de barras (ou digitada) tem 44 posições, é de NF-e,
  o dígito confere e não está em outra Nota da pessoa.
- `ler_pdf(arquivo)`: a chave e os campos saem do texto do PDF (pdfplumber), sem OCR; PDF sem texto vai ao
  adaptador `ocr`. Nada é guardado: a pessoa confere na tela e a tela salva a Nota com `emissao.salvar`.
- `sugerir_quem_paga(...)`: transportadora diferente do TAC é subcontratação; senão a modalidade do frete
  decide (0 remetente, 1 destinatário); senão pergunta. A pessoa sempre confirma.
"""

import base64
import binascii
import io
import math
import re
import unicodedata
from difflib import SequenceMatcher

import frappe
import pdfplumber
from frappe import _

from rota.emissor import dfe, quem_pode
from rota.nucleo import adaptadores, formatos, municipios
from rota.nucleo.doctype.pessoa.pessoa import logada

MAX_PDF = 10 * 1024 * 1024
# cUF e AAMM, o CNPJ (alfanumérico desde a NT 2025.001), modelo, série, número, tpEmis, código e dígito.
CHAVE = re.compile(r"\d{6}[0-9A-Z]{14}\d{24}")
NUMERO = re.compile(r"^\d{1,3}(?:\.\d{3})*,\d+$|^\d+,\d+$")
TOMA = {"0": "0", "1": "3"}  # modalidade do frete na NF-e -> toma3 do CT-e (0 remetente, 3 destinatário)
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
# No quadro do emitente, que não tem rótulos: o que não é endereço e o que é complemento, não bairro.
SEM_ENDERECO = re.compile(
	r"(?:FONE|TELEFONE|TEL|FAX)\b[\s/.:]*(?:FAX)?[\s:()\d.+-]*|\S+@\S+|(?:HTTPS?://|WWW\.)\S+|(?:CNPJ|IE)\b[\s:]*[\d./-]+", re.IGNORECASE
)
CEP_DO_EMITENTE = re.compile(r"\bCEP\b[\s:.]*(\d{2}\.?\d{3}[\s-]?\d{3})\b|\b(\d{2}\.?\d{3}-\d{3})\b", re.IGNORECASE)
LOGRADOURO = re.compile(r"(R|RUA|AV|AVE|AVENIDA|ROD|RODOVIA|EST|ESTRADA|TRAV|TRAVESSA|PRACA|PRAÇA|PC|PÇA|AL|ALAMEDA|LARGO|VIA|QUADRA|QD|SITIO|SÍTIO|FAZENDA|FAZ)\b", re.IGNORECASE)
COMPLEMENTO = re.compile(r"^(KM|SALA|SL|LOJA|LJ|GALPAO|GALPÃO|GP|BLOCO|BL|ANDAR|LOTE|LT|QUADRA|QD|CONJ|CJ|BOX|APTO|FUNDOS|PREDIO|PRÉDIO)\b", re.IGNORECASE)
LARGURA_DANFE = 575  # pontos de PDF entre as bordas da DANFE em A4
TOLERANCIA_OCR = 3  # o OCR mede a altura das linhas com folga de alguns pixels
CABECALHO_DESCRICAO = {"DESCRICAO", "DO", "DOS", "PRODUTO", "PRODUTOS", "SERVICO", "SERVICOS", ""}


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
def ler_pdf(arquivo: str, nota: str | None = None):
	"""O PDF da DANFE em base64. Devolve os campos para a pessoa conferir e a sugestão de quem paga."""
	conteudo = _pdf(arquivo)
	leitura = ler_texto(conteudo)
	if leitura is None:  # escaneado: vai pela fila do OCR, como a foto
		from rota.emissor import ocr  # o ocr usa a leitura daqui

		lido = ocr.ler_escaneado(conteudo, nota)
		if lido["situacao"] == "Não leu":
			frappe.throw(_("Não achamos a chave da NF-e neste PDF. Leia o código de barras ou digite a chave."))
		return lido
	if not leitura.get("chave"):
		frappe.throw(_("Não achamos a chave da NF-e neste PDF. Leia o código de barras ou digite a chave."))
	return {**sugerir(leitura, nota), "origem": "texto", "marca": adaptadores.marca()}


def sugerir(leitura, nota=None):
	"""Os campos lidos com a conferência da chave e a sugestão de quem paga."""
	transportador = leitura.get("transportador") or {}
	return {
		**leitura,
		"conferencia": conferir_chave(leitura["chave"], nota),
		"sugestao": sugerir_quem_paga(leitura.get("modalidade"), transportador.get("documento"), transportador.get("nome")),
	}


@frappe.whitelist(methods=["POST"])
def sugerir_quem_paga(
	modalidade: str | int | None = None, transportador_documento: str | None = None, transportador_nome: str | None = None
):
	"""Para a tela pedir de novo depois que a pessoa corrige a modalidade ou a transportadora."""
	documento = re.sub(r"[^0-9A-Z]", "", (transportador_documento or "").upper())
	if documento and documento not in _meus_documentos():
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
			"motivo": _("Modalidade do frete {0} na DANFE: quem paga é {1}.").format(modalidade, quem),
		}
	return {"subcontratacao": False, "toma": None, "motivo": _(PERGUNTA)}


# --- leitura do texto do PDF ---


def ler_texto(conteudo):
	"""Os campos da DANFE a partir do texto do PDF, ou None se o PDF não tem texto (escaneado)."""
	paginas = _paginas(conteudo)
	return _campos(paginas) if any(paginas) else None


def ler_ocr(paginas):
	"""Os campos da DANFE a partir das linhas que o worker do OCR leu na foto (#69): [{largura, altura, linhas:
	[{texto, confianca, caixa: 4 cantos [x, y]}]}]. A foto torta é desentortada pelo ângulo das linhas e a
	escala vira pontos de PDF, para valer a mesma leitura por quadros do PDF com texto."""
	paginas = [_palavras_do_ocr(p.get("linhas") or []) for p in paginas or []]
	if not any(paginas):
		return {}
	lido = _campos(paginas)
	if not lido["remetente"]["nome"]:  # o canhoto tem letra miúda demais para a foto; o nome grande do emitente serve
		lido["remetente"]["nome"] = _emitente_em_destaque(paginas[0])
	return lido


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
	maior = _quadro_do_emitente(linhas)[1]
	return maior and maior["text"]


def _linhas_do_endereco(linhas):
	"""O texto do quadro do emitente abaixo do nome: letra menor, à esquerda da coluna "DOCUMENTO AUXILIAR"."""
	quadro, maior = _quadro_do_emitente(linhas)
	if not maior:
		return []
	coluna = [p["x0"] for linha in linhas for p in linha if p["top"] > maior["top"] - _altura(maior) and _norm(p["text"]).startswith(("DOCUMENTO", "0ENTRADA", "1SAIDA"))]
	direita = min(coluna, default=float("inf"))
	abaixo = [p for p in quadro if p["top"] > maior["top"] + _altura(maior) / 2 and _altura(p) < 0.95 * _altura(maior) and p["x1"] <= direita]
	return [_texto(linha) for linha in _linhas(abaixo)]


def endereco_do_emitente(linhas):
	"""O endereço no quadro do emitente, que cada emissor escreve de um jeito. A cidade é a da lista do IBGE escrita junto
	da UF, e o endereço é o que vem antes dela. Sem essa cidade, só o CEP."""
	texto = "\n".join(linhas)
	achado = CEP_DO_EMITENTE.search(texto)
	lido = {"cep": _documento(achado[1] or achado[2])} if achado else {}
	texto = SEM_ENDERECO.sub("\n", CEP_DO_EMITENTE.sub("\n", texto))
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
	elif junto := re.fullmatch(r"(.*\w)\s+(\d+|S/N)", rua, re.IGNORECASE):
		if not re.search(r"\b(BR|KM|[A-Z]{2})$", junto[1]):  # "ROD BR 153" não é o número 153
			rua, numero = junto.groups()
	bairro = next((p for p in reversed(resto) if not COMPLEMENTO.match(p)), None)
	return {"logradouro": rua, "numero": numero, "complemento": ", ".join(p for p in resto if p != bairro) or None, "bairro": bairro}


def _palavras_do_ocr(linhas):
	caixas = [(l["texto"].strip(), l["caixa"]) for l in linhas if l.get("texto", "").strip() and len(l.get("caixa") or []) == 4]
	if not caixas:
		return []
	angulos = sorted(
		math.atan2(c[1][1] - c[0][1], c[1][0] - c[0][0])
		for _t, c in caixas
		if math.dist(c[0], c[1]) > 3 * math.dist(c[0], c[3])  # só linhas compridas dizem o ângulo
	)
	angulo = angulos[len(angulos) // 2] if angulos else 0
	cos, sen = math.cos(-angulo), math.sin(-angulo)
	retas = []
	for texto, caixa in caixas:
		xs, ys = zip(*((x * cos - y * sen, x * sen + y * cos) for x, y in caixa), strict=True)
		retas.append((_corrigir_ocr(texto), min(xs), max(xs), min(ys), max(ys)))
	esquerda, direita = min(r[1] for r in retas), max(r[2] for r in retas)
	escala = LARGURA_DANFE / ((direita - esquerda) or 1)
	palavras = [
		{"text": t, "x0": (x0 - esquerda) * escala, "x1": (x1 - esquerda) * escala, "top": y0 * escala, "bottom": y1 * escala}
		for t, x0, x1, y0, y1 in retas
	]
	return _linhas(palavras, tolerancia=TOLERANCIA_OCR)


def _corrigir_ocr(texto):
	"""Rótulo lido com letra trocada vira o rótulo certo; '3.060.00' vira '3.060,00' (a DANFE sempre tem
	decimais, e o OCR às vezes lê a vírgula como ponto)."""
	if "," not in texto and (decimal := re.fullmatch(r"(\d{1,3}(?:\.\d{3})*)\.(\d{2,4})", texto)):
		return f"{decimal[1]},{decimal[2]}"
	texto = re.sub(r"^([^\s:]{1,60}): (?=\S)", r"\1:", texto)  # "P001: ARROZ" no leiaute da NT 2026.010 é "P001:ARROZ"
	alvo = _norm(texto)
	if 3 < len(alvo) <= 40:
		parecido = max(ROTULOS, key=lambda r: SequenceMatcher(None, alvo, _norm(r)).ratio())
		if SequenceMatcher(None, alvo, _norm(parecido)).ratio() >= 0.8:
			return parecido
	return texto


def _campos(paginas):
	chaves = {c for c in (_chave(p) for p in paginas) if c}
	if len(chaves) > 1:
		frappe.throw(_("Este PDF tem mais de uma DANFE. Envie uma de cada vez."))
	p1 = paginas[0]
	dest = _topo(p1, SECAO_DEST)
	transp = _topo(p1, SECAO_TRANSP)
	if transp is None:  # título da seção ilegível na foto: a linha de rótulos dela começa no "FRETE POR CONTA"
		transp = _topo(p1, "FRETE POR CONTA")
	chave = chaves.pop() if chaves else None
	endereco = _endereco(_campo(p1, "ENDEREÇO", dest))

	def parte(depois):
		return {
			"nome": _campo(p1, "NOME / RAZÃO SOCIAL", depois),
			"documento": _documento(_campo(p1, "CNPJ / CPF", depois)),
		}

	canhoto = re.search(r"RECEBEMOS DE (.+?) OS PRODUTOS", " ".join(_texto(linha) for linha in p1))
	itens = [item for pagina in paginas for item in _itens(pagina)]
	principal = max(itens, key=lambda i: i["valor"], default={})
	modalidade = next((m for r in MODALIDADE if (m := _campo(p1, r, transp))), None)
	transportador = parte(transp) if transp is not None else {}
	return {
		"chave": chave,
		"remetente": {
			"nome": canhoto and canhoto.group(1).strip(),
			"documento": chave and chave[6:20],
			"ie": _campo(p1, "INSCRIÇÃO ESTADUAL", 0),
			**endereco_do_emitente(_linhas_do_endereco(p1)),
		},
		"destinatario": {
			**parte(dest),
			**endereco,
			"bairro": _campo(p1, "BAIRRO / DISTRITO", dest),
			"cep": _documento(_campo(p1, "CEP", dest)),
			"municipio": _campo(p1, "MUNICÍPIO", dest),
			"uf": _campo(p1, "UF", dest),
			"ie": _campo(p1, "INSCRIÇÃO ESTADUAL", dest),
		}
		if dest is not None
		else {},
		"transportador": transportador if transportador.get("documento") or transportador.get("nome") else {},
		"modalidade": (re.search(r"\d", modalidade or "") or [None])[0],
		"valor_carga": _numero(_campo(p1, "VALOR TOTAL DA NOTA", 0)),
		"valor_frete": _numero(_campo(p1, "VALOR DO FRETE", 0)) or None,  # zero não diz que o frete é de graça
		"peso": _numero(_campo(p1, "PESO BRUTO", transp or 0)),
		"produto": principal.get("descricao"),
		"ncm": principal.get("ncm"),
		"itens": itens,
	}


def _pdf(arquivo):
	try:
		conteudo = base64.b64decode((arquivo or "").split(",")[-1], validate=True)
	except binascii.Error, ValueError:
		conteudo = b""
	if not conteudo.startswith(b"%PDF"):
		frappe.throw(_("Envie o PDF da DANFE."))
	if len(conteudo) > MAX_PDF:
		frappe.throw(_("O PDF passa de 10 MB. Envie só a DANFE."))
	return conteudo


def _paginas(conteudo):
	"""Cada página como linhas de palavras (com posição), de cima para baixo e da esquerda para a direita."""
	try:
		with pdfplumber.open(io.BytesIO(conteudo)) as pdf:
			paginas = []
			for pagina in pdf.pages:
				# A marca d'água (SEM VALOR FISCAL, CANCELADA) vem em letras enormes e quebra as palavras.
				pagina = pagina.filter(lambda o: o.get("object_type") != "char" or o["size"] <= 20)
				paginas.append(_linhas(pagina.extract_words()))
			return paginas
	except Exception:  # o pdfminer levanta vários tipos para PDF quebrado
		frappe.throw(_("Não conseguimos abrir este PDF. Envie o arquivo da DANFE de novo."))


def _linhas(palavras, tolerancia=2):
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


def _campo(linhas, rotulo, depois):
	"""O valor de um quadro da DANFE: rótulo pequeno em cima, valor logo abaixo, entre o começo do rótulo e o
	rótulo seguinte da mesma linha."""
	if depois is None:
		return None
	achado = _achar(linhas, rotulo, depois)
	if not achado:
		return None
	i, inicio, seguinte = achado
	fim = seguinte["x0"] if seguinte else float("inf")
	altura = inicio["bottom"] - inicio["top"]
	for linha in linhas[i + 1 : i + 3]:
		if linha[0]["top"] - inicio["bottom"] > 1.6 * altura:
			break  # quadro vazio: a próxima linha já é de outros rótulos
		dentro = [p for p in linha if inicio["x0"] - 2 <= p["x0"] < fim - 1]
		if dentro:
			return _texto(dentro)
	return None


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
		return {"logradouro": texto}
	return {"logradouro": partes[0], "numero": partes[1], "complemento": ", ".join(partes[2:]) or None}


def _itens(linhas):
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
	itens = []
	for linha in linhas[i + 1 :]:
		if linha[0]["top"] >= fim:
			break
		descricao = [p for p in linha if esquerda <= p["x0"] < direita - 4]  # a coluna seguinte começa ali
		valores = _quantidade_unitario_total(linha)
		if valores:
			fora = [p["text"] for p in linha if p not in descricao]
			itens.append({"partes": [_texto(descricao)], "fora": fora, "quantidade": valores[0], "valor": valores[2]})
		elif itens and descricao:
			itens[-1]["partes"].append(_texto(descricao))
	return [_item(i) for i in itens]


def _coluna_descricao(linhas, depois):
	"""(linha do cabeçalho, começo e fim da coluna da descrição) na tabela de produtos."""
	for i, linha in enumerate(linhas):
		if linha[0]["top"] < depois:
			continue
		for j, p in enumerate(linha):
			if _norm(p["text"]).startswith("DESCRI"):
				seguinte = next((q for q in linha[j + 1 :] if _norm(q["text"]) not in CABECALHO_DESCRICAO), None)
				return i, linha[j - 1]["x1"] if j else 0, seguinte["x0"] if seguinte else float("inf")
	return None


def _quantidade_unitario_total(linha):
	numeros = [_numero(p["text"]) for p in linha if NUMERO.match(p["text"])]
	for q, u, t in zip(numeros, numeros[1:], numeros[2:], strict=False):
		if t > 0 and abs(q * u - t) <= 0.01 + q * 0.005:
			return q, u, t
	return None


def _item(item):
	texto = " ".join(item["partes"])
	ncm = re.search(r"NCM\s*(\d{8})", texto) or next(
		(re.match(r"(\d{8})$", t) for t in item["fora"] if re.fullmatch(r"\d{8}", t)), None
	)
	descricao = re.sub(r"\[[^\]]*\]", "", texto)  # [NCM ...] e [cClassTrib ...] do leiaute da NT 2026.010
	descricao = re.sub(r"^[^\s:]{1,60}:(?=\S)", "", descricao.strip())  # o código do produto, no mesmo leiaute
	return {
		"descricao": re.sub(r"\s+", " ", descricao).strip(),
		"ncm": ncm and ncm.group(1),
		"quantidade": item["quantidade"],
		"valor": item["valor"],
	}


# --- OCR (o #69 traz a foto, a fila e o adaptador real) ---


def _meus_documentos():
	"""CPF de quem está logado, CNPJ dos Emitentes dela e das Empresas em que está na equipe: a transportadora
	igual a um deles é a própria, não subcontratação."""
	pessoa = logada("name", "cpf")
	if not pessoa:
		return set()
	cnpjs = frappe.db.get_values("Emitente", {"pessoa": pessoa.name}, "cnpj", pluck=True)
	empresas = frappe.db.get_values("Membro da Empresa", {"pessoa": pessoa.name, "situacao": "Ativo"}, "empresa", pluck=True)
	if empresas:
		cnpjs += frappe.db.get_values("Empresa", {"name": ["in", empresas]}, "cnpj", pluck=True)
	return {pessoa.cpf, *cnpjs} - {None}
