"""A foto ou o PDF do CRLV-e preenche o caminhão no cadastro, pelo mesmo leitor da foto da DANFE (ocr.py).

Os rótulos são os do modelo da Resolução Contran 999/2023. Do documento saem só placa, UF, tipo, carroceria e eixos: nome, CPF,
Renavam e chassi não são guardados, e o arquivo é apagado assim que a leitura termina. A tara não está no documento: está
escrita no próprio veículo (CTB, art. 117), e a pessoa digita.
"""

import json
import re
import unicodedata

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from rota.emissor import danfe, ocr
from rota.nucleo import adaptadores

NAO_LEU = "Não achamos a placa nesta foto. Tire outra do documento inteiro e bem iluminado, ou preencha à mão."
FORA = "Não conseguimos ler o documento agora. Tente de novo daqui a pouco ou preencha à mão."
PLACA = r"[A-Z]{3}\s?-?\d[A-Z0-9]\d{2}"
UFS = "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
# Na linha do rótulo, o que limita a coluna do valor. Os outros rótulos do quadro, para um não virar valor do outro.
ROTULOS = (
	"PLACA ANTERIOR", "PLACA", "EXERCICIO", "ANO FABRICACAO", "ANO MODELO", "CODIGO RENAVAM", "NUMERO DO CRV", "MARCA", "ESPECIE", "CHASSI",
	"COR PREDOMINANTE", "COMBUSTIVEL", "CATEGORIA", "CAPACIDADE", "POTENCIA", "PESO BRUTO", "MOTOR", "CMT", "EIXOS", "LOTACAO",
	"CARROCERIA", "NOME", "CPF", "LOCAL", "DATA", "CAT", "CODIGO DE SEGURANCA",
)  # fmt: skip
# Códigos de tpCar do MDF-e (mdfeModalRodoviario_v3.00.xsd) pelo nome da carroceria no documento.
CARROCERIAS = (
	("SIDER", "05"), ("CONTEINER", "04"), ("CONTAINER", "04"), ("GRANEL", "03"), ("FECH", "02"), ("FURGAO", "02"), ("BAU", "02"), ("ABER", "01"),
)  # fmt: skip


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=ocr.POR_DIA, seconds=24 * 60 * 60, ip_based=False, user_based=True)
def ler(foto: str):
	"""Lê a `foto` que `ocr.pedir_envio` criou. O Simulado lê na hora; o leitor de verdade fica na fila."""
	doc = ocr._minha(foto)
	ocr.por_na_fila(doc, ler_agora)
	return resultado(doc.name)


def ler_agora(foto):
	achada = frappe.db.get_value("Foto da DANFE", foto, ["objeto", "tipo"])
	if not achada:
		return
	leitor = adaptadores.adaptador("ocr")
	try:
		lido = leitor.ler_crlv(*achada)
	except Exception:
		frappe.log_error("A leitura do CRLV-e falhou")
		lido = {"fora": True}
	frappe.db.set_value("Foto da DANFE", foto, {"situacao": "Lida" if lido.get("placa") else "Não leu", "resultado": json.dumps(lido)})
	try:
		leitor.apagar(achada[0])
	except Exception:  # a limpeza de hora em hora tenta de novo
		frappe.log_error("A foto do CRLV-e não foi apagada na hora")


@frappe.whitelist(methods=["GET"])
def resultado(foto: str):
	doc = ocr._minha(foto)
	base = {"foto": doc.name, "situacao": doc.situacao}
	if doc.situacao not in ("Lida", "Não leu"):
		return base
	lido = json.loads(doc.resultado)
	if doc.situacao == "Não leu":
		return {**base, "erro": _(FORA if lido.get("fora") else NAO_LEU)}
	return {**base, "veiculo": lido, "aviso": _("Versão de teste: estes são dados de exemplo, não os do seu documento.") if lido.pop("exemplo", None) else None}


def ler_paginas(paginas):
	"""Os campos do veículo nas linhas que o OCR leu, no formato de `danfe.ler_ocr`. O que não deu para ler fica vazio."""
	linhas = [linha for p in paginas or [] for linha in danfe._palavras_do_ocr(p.get("linhas") or [])]
	palavras = [{**p, "norma": _norma(p["text"])} for linha in linhas for p in linha]
	placa = re.match(PLACA, _valor(palavras, "PLACA"))
	especie, carroceria, eixos = (_valor(palavras, r) for r in ("ESPECIE", "CARROCERIA", "EIXOS"))
	eixos = int(eixos) if re.fullmatch(r"0?[1-9]", eixos) else None
	tipo, tp_rod = _tipo(especie, eixos)
	return {
		"placa": re.sub(r"[^A-Z0-9]", "", placa[0]) if placa else None,
		"uf": _uf(palavras), "tipo": tipo, "tp_rod": tp_rod, "eixos": eixos,
		"tp_car": "00" if tp_rod == "03" else next((codigo for nome, codigo in CARROCERIAS if nome in carroceria), None),
	}  # fmt: skip


def _norma(texto):
	"""Maiúsculas sem acento, com os espaços: os rótulos do documento têm mais de uma palavra."""
	return " ".join(unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().upper().split())


def _rotulo(palavra):
	if re.match(r"CARROCERIA \w", palavra["norma"]):  # "CARROCERIA ABERTA" é o valor, não o rótulo
		return None
	return next((r for r in ROTULOS if re.match(rf"{r}\b", palavra["norma"])), None)


def _valor(palavras, rotulo):
	"""O texto logo abaixo do rótulo, até a coluna do rótulo seguinte. Vazio se o rótulo não apareceu."""
	achado = next((p for p in palavras if _rotulo(p) == rotulo), None)
	if not achado:
		return ""
	ao_lado = [p["x0"] for p in palavras if _rotulo(p) and p["x0"] > achado["x0"] + 2 and abs(p["top"] - achado["top"]) < 6]
	fim = min(ao_lado, default=float("inf"))
	abaixo = [
		p for p in palavras
		if not _rotulo(p) and achado["top"] + 2 < p["top"] < achado["top"] + 30 and achado["x0"] - 6 <= p["x0"] < fim - 2
	]  # fmt: skip
	if not abaixo:
		return ""
	topo = min(p["top"] for p in abaixo)
	return " ".join(p["norma"] for p in sorted(abaixo, key=lambda p: p["x0"]) if p["top"] - topo < 6)


def _uf(palavras):
	"""A UF do DETRAN no alto do documento ou, sem ela, a do fim do LOCAL."""
	for p in palavras:
		if achada := re.search(r"DETRAN\W*([A-Z]{2})\b", p["norma"]):
			return achada[1] if achada[1] in UFS else None
	achada = re.search(r"\b([A-Z]{2})$", _valor(palavras, "LOCAL"))
	return achada[1] if achada and achada[1] in UFS else None


def _tipo(especie, eixos):
	"""(tipo, tpRod do MDF-e). O caminhão de 2 eixos é toco e o de 3 ou mais, truck; sem os eixos, a pessoa toca no dela."""
	if "REBOQUE" in especie:
		return "Reboque", None
	if "TRATOR" in especie:
		return "Tração", "03"
	if "CAMINHAO" in especie:
		return "Tração", ("02" if eixos == 2 else "01") if eixos else None
	if "CAMINHONETE" in especie or "CAMIONETA" in especie:
		return "Tração", "05"
	return ("Tração" if especie else None), None
