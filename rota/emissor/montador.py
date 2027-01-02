"""Monta elementos XML num namespace: o mesmo ajudante para CT-e, MDF-e, eventos, PAA, DPS e assinatura."""

from lxml import etree


# O teclado do celular troca a aspa e o traço sozinho, e o TString dos XSD só vai até o ÿ.
DO_TECLADO = str.maketrans("\u2018\u2019\u201c\u201d\u2013\u2014", "''\"\"--")


class Montador:
	"""`m(pai, nome, valor, **atributos)` cria o filho no namespace `ns`; `m.raiz(nome)` cria a raiz com ele.

	`do_leiaute`: como pedem o CT-e e o MDF-e, o opcional vazio fica de fora e os espaços do texto se juntam
	num só. Sem ele (DPS, eventos, assinatura), o texto vai como veio."""

	def __init__(self, ns, do_leiaute=True):
		self.ns, self.do_leiaute = ns, do_leiaute

	def __call__(self, pai, nome, valor=None, **atributos):
		if self.do_leiaute and valor is not None and str(valor).strip() == "":
			return None
		el = etree.SubElement(pai, f"{{{self.ns}}}{nome}", {k: str(v) for k, v in atributos.items()})
		if valor is not None:
			texto = str(valor).translate(DO_TECLADO)
			el.text = " ".join(texto.split()) if self.do_leiaute else texto
		return el

	def raiz(self, nome, **atributos):
		return etree.Element(f"{{{self.ns}}}{nome}", {k: str(v) for k, v in atributos.items()}, nsmap={None: self.ns})

