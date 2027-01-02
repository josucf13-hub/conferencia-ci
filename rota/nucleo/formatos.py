"""O que a pessoa lê, no formato do Brasil e num lugar só: mensagens, e-mails, WhatsApp, PDF nosso e relatórios.

É o par de front/src/formatos.ts. O banco, a API e o XML continuam com o valor cru; DACTE, DAMDFE e DANFSe seguem a
norma deles. O que não tem o tamanho esperado volta como veio: nunca some nem se corta um dado. Não depende da
configuração do site. A regra 5 de ci/regras.py barra a mensagem que mostra um destes campos sem passar por aqui.
"""

import re

from frappe.utils import flt, format_datetime, formatdate

from rota.nucleo.documentos import cpf_valido, so_digitos

CPF, CNPJ = "000.000.000-00", "00.000.000/0000-00"


def _encaixar(cru, *moldes):
	"""O molde que tem o mesmo número de lugares, com cada caractere no lugar dele."""
	for molde in moldes:
		if molde.count("0") == len(cru):
			lugares = iter(cru)
			return "".join(next(lugares) if c == "0" else c for c in molde)


def _letras_e_numeros(valor):
	return re.sub(r"[^0-9A-Z]", "", str(valor or "").upper())


def documento(valor):
	"""CPF ou CNPJ; o CNPJ pode ter letras (NT Conjunta 2025.001)."""
	return _encaixar(_letras_e_numeros(valor), CPF, CNPJ) or str(valor or "")


def telefone(valor):
	digitos = so_digitos(str(valor or ""))
	if len(digitos) > 11 and digitos.startswith("55"):
		digitos = digitos[2:]
	return _encaixar(digitos, "(00) 00000-0000", "(00) 0000-0000") or str(valor or "")


def cep(valor):
	return _encaixar(so_digitos(str(valor or "")), "00000-000") or str(valor or "")


def placa(valor):
	"""ABC-1234 na antiga; a Mercosul (ABC1D23) vai sem traço."""
	cru = _letras_e_numeros(valor)
	return f"{cru[:3]}-{cru[3:]}" if re.fullmatch(r"[A-Z]{3}\d{4}", cru) else str(valor or "")


def placas(valor):
	"""Os veículos de um conjunto, "ABC1234, DEF1D23": cada placa no formato dela."""
	return ", ".join(placa(p) for p in str(valor or "").split(", "))


def chave(valor):
	"""A chave de acesso de 4 em 4; várias, uma por linha, saem separadas por vírgula."""
	return ", ".join(" ".join(re.findall(".{4}", c)) if len(c) == 44 else c for c in str(valor or "").split("\n") if c)


def pix(valor):
	"""A chave PIX: CPF, CNPJ e celular ganham os pontos; e-mail e chave aleatória ficam como estão."""
	valor = str(valor or "")
	if re.fullmatch(r"\+55\d{10,11}", valor) or (re.fullmatch(r"\d{11}", valor) and not cpf_valido(valor)):
		return telefone(valor)
	return documento(valor) if re.fullmatch(r"\d{11}|[0-9A-Z]{12}\d{2}", valor) else valor


def numero(valor, casas=3):
	"""8500.5: "8.500,5"."""
	inteiro, _ponto, resto = f"{flt(valor):,.{casas}f}".partition(".")
	resto = resto.rstrip("0")
	return inteiro.replace(",", ".") + (f",{resto}" if resto else "")


def peso(valor):
	return f"{numero(valor)} kg"


def percentual(valor):
	return f"{numero(valor, 4)}%"


def reais(valor):
	return "R$ " + f"{flt(valor):,.2f}".translate(str.maketrans(",.", ".,"))


def data(valor):
	return formatdate(valor, "dd/MM/yyyy") if valor else ""


def data_hora(valor):
	return format_datetime(valor, "dd/MM/yyyy HH:mm") if valor else ""


def _decimal(valor):  # até a nona casa, a do banco: a latitude e a alíquota do Simples não perdem dígito
	return numero(valor, 9)


def resposta_da_antt(guardada):
	"""A resposta guardada em JSON (rota.emissor.antt), como a equipe lê no Desk."""
	numeros = "".join(f" {nome} {guardada[c]}." for c, nome in (("codigo", "Código"), ("protocolo", "Protocolo")) if guardada.get(c))
	return f"{guardada['situacao']}, em {data_hora(guardada['em'])}. {guardada['texto']}{numeros}"


# O campo pelo nome dele, para o que é montado por lista de campos (Baixar meus dados).
_PELO_NOME = (
	(r"(^|_)(cpf|cnpj|documento)(_|$)", documento), (r"celular|telefone", telefone), (r"^cep", cep), (r"placa$", placa),
	(r"placas$", placas), (r"pix$", pix), (r"^(tara|cap_kg)$|_(kg|km|m)$", numero),
	(r"^caminho$", lambda v: "Só tenho CPF" if v == "CNTA" else v),
)  # fmt: skip
_PELO_TIPO = {"Currency": reais, "Float": _decimal, "Percent": percentual, "Date": data, "Datetime": data_hora}


def do_campo(campo, tipo, valor):
	"""O valor de um campo do DocType como a pessoa lê."""
	if valor is None or valor == "":
		return ""
	if tipo in _PELO_TIPO:
		return _PELO_TIPO[tipo](valor)
	return next((formatar(valor) for nome, formatar in _PELO_NOME if re.search(nome, campo)), str(valor))
