"""O ponto no mapa de cada Parada (#94b): a rota e o check-in de 500 m partem dele.

O ponto sugerido sai do CEP, pela tabela Ponto do CEP (CNEFE do Censo 2022, IBGE, resumido pelo Ipea). Quem vale é o
ponto que a Empresa confirma ao publicar. Nada aqui usa a rede: do que a pessoa cola só se lê o texto.
"""

import csv
import gzip
import re
import unicodedata
from math import ceil, cos, hypot, radians
from urllib.parse import unquote_plus

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime

from rota.emissor.liberacao import UFS
from rota.nucleo import formatos, municipios

TABELA = "Ponto do CEP"
FONTE = "Fonte dos Pontos"
COLUNAS = ["cep", "latitude", "longitude", "raio_m", "enderecos", "municipio", "uf", "cod_mun"]
# Latitude mínima e máxima, longitude mínima e máxima, com Fernando de Noronha e Trindade.
# shortcut: retângulo, então um ponto num país vizinho passa e só leva o aviso de longe do CEP; trocar pelo contorno do
# IBGE se isso acontecer de verdade.
BRASIL = (-34.0, 5.5, -74.5, -28.0)


def no_brasil(latitude, longitude):
	"""A comparação também recusa NaN e o ponto vazio (0, 0)."""
	return BRASIL[0] <= latitude <= BRASIL[1] and BRASIL[2] <= longitude <= BRASIL[3]


# --- a tabela de CEP para ponto ---


def do_cep(cep):
	"""{"latitude", "longitude", "raio_m", "municipio", "uf"} do CEP de 8 dígitos, ou None."""
	return frappe.db.get_value(TABELA, cep, ["latitude", "longitude", "raio_m", "municipio", "uf"], as_dict=True)


def cod_mun(cep, municipio, uf):
	"""O código IBGE do `municipio` que a pessoa digitou, ou None. Um CEP pode estar em mais de um município e a tabela
	guarda um só: o código do CEP vale quando o nome e a UF batem; senão, vale o do próprio município, da lista do IBGE."""
	do_cep_ = frappe.db.get_value(TABELA, cep, ["municipio", "uf", "cod_mun"], as_dict=True)
	if do_cep_ and do_cep_.uf == uf and _so_letras(do_cep_.municipio) == _so_letras(municipio):
		return do_cep_.cod_mun
	return municipios.achar(municipio, uf)


def do_municipio(cod_mun):
	"""O meio dos CEPs do município, com o nome, ou None sem a tabela: serve a uma conta de estrada, não a um endereço."""
	p = frappe.db.sql(
		"select avg(latitude) as latitude, avg(longitude) as longitude, max(municipio) as municipio, max(uf) as uf from `tabPonto do CEP` where cod_mun = %s",
		cod_mun, as_dict=True,
	)[0]  # fmt: skip
	return p if p.municipio else None


def _so_letras(texto):
	"""SANTA BARBARA DOESTE para Santa Bárbara d'Oeste."""
	return re.sub(r"[^A-Z]", "", unicodedata.normalize("NFKD", texto.upper()))


def carregar(arquivo, versao, publicada_em):
	"""Troca a tabela inteira pelo ceps.csv.gz feito do arquivo do Ipea (receita em docs/rota-de-caminhao.md).

	A equipe roda no servidor (bench execute). `versao` e `publicada_em` são as do release, e aparecem no Desk.

	Lê e grava em lotes, numa transação só: até o fim, e se der erro, vale a tabela de antes. Linha inválida ou CEP
	repetido fica de fora e entra na conta das recusadas.
	"""
	lidas = 0
	agora = now_datetime()

	def linhas():
		nonlocal lidas
		for valores in leitor:
			lidas += 1
			if ok := _linha(valores):
				yield (ok[0], agora, agora, "Administrator", "Administrator", *ok[1:])

	try:
		with gzip.open(arquivo, "rt", encoding="utf-8", newline="") as aberto:
			leitor = csv.reader(aberto)
			if next(leitor, None) != COLUNAS:
				frappe.throw(_("O arquivo precisa começar com o cabeçalho {0}.").format(",".join(COLUNAS)))
			frappe.db.delete(TABELA)
			campos = ["name", "creation", "modified", "owner", "modified_by", *COLUNAS[1:]]
			frappe.db.bulk_insert(TABELA, campos, linhas(), ignore_duplicates=True, chunk_size=5000)
		ceps = frappe.db.count(TABELA)
		if not ceps:
			frappe.throw(_("O arquivo não tem nenhum CEP válido."))
		frappe.db.set_single_value(FONTE, {"versao": versao, "publicada_em": getdate(publicada_em), "carregada_em": agora, "ceps": ceps})
	except Exception:
		frappe.db.rollback()
		raise
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
	return {"ceps": ceps, "recusadas": lidas - ceps}


def _linha(valores):
	"""(cep, latitude, longitude, raio_m, enderecos) já em número, ou None se a linha não presta."""
	try:
		cep, latitude, longitude, raio, enderecos, municipio, uf, cod_mun = valores
		linha = cep, float(latitude), float(longitude), int(raio), int(enderecos), municipio.strip(), uf, cod_mun
	except ValueError:
		return None
	ok = re.fullmatch(r"[0-9]{8}", cep) and re.fullmatch(r"[0-9]{7}", cod_mun) and linha[5] and uf in UFS
	ok = ok and no_brasil(*linha[1:3]) and 0 <= linha[3] < 5_000_000 and 0 < linha[4] < 2**31
	return linha if ok else None


# --- o ponto que a Empresa confirma ---

FOLGA_M = 500  # o raio do check-in: abaixo disso, estar fora da área do CEP não muda nada
N = r"(-?\d{1,3}\.\d{1,20})"
# Do mais certo para o menos: o lugar marcado no Google (!3d !4d), o marcador do OpenStreetMap, um par solto ou depois de
# "=", "/", ":" ou "(", e só então o meio da tela (@ no Google, #map no OpenStreetMap).
FORMATOS = (rf"!3d{N}!4d{N}", rf"mlat={N}&mlon={N}", rf"(?:^|[=/:(])\s*{N}\s*,\s*{N}", rf"@{N},{N}", rf"#map=[\d.]+/{N}/{N}")
EXEMPLO = "-16.68, -49.26"


def ler(colado):
	"""(latitude, longitude) do texto colado: a coordenada ou um link comprido de mapa. O link nunca é aberto."""
	texto = unquote_plus(colado.strip()[:4000])
	for formato in FORMATOS:
		achados = {(float(a), float(b)) for a, b in re.findall(formato, texto)}
		if len(achados) > 1:
			frappe.throw(_("Este link traz mais de um lugar. Copie só a localização do portão, como {0}.").format(EXEMPLO))
		if achados:
			return achados.pop()
	if re.match(r"https?://|\S+\.\w+/", texto):
		frappe.throw(
			_("Este link é encurtado ou não traz o ponto. Abra o link no navegador, espere o mapa aparecer e copie o endereço comprido da barra. Ou toque e segure no local, no mapa, e copie os números, como {0}.").format(EXEMPLO)
		)
	frappe.throw(_("Não achamos a localização no que você colou. Cole os números copiados do mapa, como {0}, ou o link comprido do mapa.").format(EXEMPLO))


def conferir(latitude, longitude):
	"""O ponto dentro do Brasil, com 6 casas (uns 10 cm); fora dele, recusa."""
	try:
		latitude, longitude = round(float(latitude), 6), round(float(longitude), 6)
	except (TypeError, ValueError):
		latitude = longitude = 0
	if not no_brasil(latitude, longitude):
		frappe.throw(_("Este ponto fica fora do Brasil. Confira os números e o sinal de menos, como em {0}.").format(EXEMPLO))
	return latitude, longitude


def metros(a, b):
	"""A distância em linha reta entre dois pontos, no plano: dentro de um município o erro não passa de poucos metros."""
	por_grau = 111_320  # metros
	return hypot((a.latitude - b.latitude) * por_grau, (a.longitude - b.longitude) * por_grau * cos(radians(b.latitude)))


def tamanho(metros):
	"""A distância como a pessoa fala: 150 m, 2,4 km, 35 km."""
	if metros < 1000:
		return f"{max(1, ceil(metros / 50)) * 50} m"
	return f"{formatos.numero(metros / 1000, 0 if metros >= 10_000 else 1)} km"


def longe(cep, latitude, longitude):
	"""O aviso, se o ponto confirmado cai fora da área do CEP. Só avisa: 1 em cada 20 endereços fica mesmo fora dela."""
	do_mapa = do_cep(cep)
	if not do_mapa:
		return None
	distancia = metros(frappe._dict(latitude=latitude, longitude=longitude), do_mapa)
	if distancia <= do_mapa.raio_m + FOLGA_M:
		return None
	return _("O local marcado fica a {0} do CEP {1}. Confira se o CEP e o local estão certos.").format(
		tamanho(distancia), formatos.cep(cep)
	)
