"""Validação de XML contra os XSD oficiais guardados em rota/emissor/xsd/.

O esquema é escolhido pelo caminho relativo à pasta, porque há pacotes que
convivem (por exemplo dois de CT-e 4.00): "cte-nt2026005-sn-1.01/cte_v4.00.xsd".
"""

import re
from functools import cache
from pathlib import Path

from lxml import etree

PASTA_XSD = Path(__file__).parent / "xsd"
# O pacote 1.04 do MDF-e aceita o CNPJ com letras em tudo, menos no Id, que ficou em MDFe[0-9]{44}. Vale o MOC (ER48):
# https://moc.sped.fazenda.pr.gov.br/MDFe/TabelasEInformacoes.html. Tirar quando sair o pacote corrigido.
ID_DO_MDFE = re.compile(r"attribute 'Id': .*'MDFe[0-9]{6}[A-Z0-9]{12}[0-9]{26}'")


class XMLInvalido(ValueError):
	def __init__(self, esquema: str, erros: list[str]):
		self.erros = erros
		super().__init__(f"XML fora do esquema {esquema}:\n" + "\n".join(erros))


@cache
def _esquema(esquema: str) -> etree.XMLSchema:
	caminho = (PASTA_XSD / esquema).resolve()
	if not caminho.is_relative_to(PASTA_XSD.resolve()) or not caminho.is_file():
		raise FileNotFoundError(f"XSD não encontrado em {PASTA_XSD}: {esquema}")
	# no_network: os imports dos pacotes oficiais são relativos; nada é buscado fora.
	parser = etree.XMLParser(no_network=True, resolve_entities=False)
	return etree.XMLSchema(etree.parse(str(caminho), parser))


def validar_xml(xml: bytes | str, esquema: str) -> None:
	"""Levanta XMLInvalido com a lista de erros se o XML não seguir o esquema."""
	if isinstance(xml, str):
		xml = xml.encode()
	documento = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))
	validador = _esquema(esquema)
	if not validador.validate(documento):
		erros = [f"linha {e.line}: {e.message}" for e in validador.error_log if not ID_DO_MDFE.search(e.message)]
		if erros:
			raise XMLInvalido(esquema, erros)
