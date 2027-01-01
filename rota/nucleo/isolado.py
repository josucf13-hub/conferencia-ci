"""Abre num processo à parte o arquivo que a pessoa enviou (.pfx e PDF).

Um .pfx de 2 KB pode pedir milhões de iterações, e um PDF de poucos KB pode virar gigabytes ao abrir. O processo filho
tem teto de processador, de memória e de relógio; quem estoura morre sozinho, e o servidor segue atendendo.
O arquivo e a senha vão pela entrada padrão e a resposta volta pela saída: nada passa por argumento nem por disco.

Este arquivo é também o programa do filho: por isso não importa o frappe.
"""

import base64
import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path

MEMORIA = 384 * 1024 * 1024  # uma DANFE de 10 páginas usa 80 MB
PAGINAS = 10
RESPOSTA = 8 * 1024 * 1024  # as palavras de 10 páginas de DANFE não chegam a 2 MB
# Segundos de processador e de relógio. O relógio tem folga para o servidor ocupado.
PRAZO = {"a1": (3, 15), "palavras": (15, 40), "textos": (15, 40)}


def abrir(tarefa: str, conteudo: bytes, password: str = ""):
	"""O que a `tarefa` leu do arquivo, ou None se ele não abre ou estoura o teto."""
	entrada = json.dumps({"tarefa": tarefa, "arquivo": base64.b64encode(conteudo).decode(), "password": password})
	try:
		filho = subprocess.run(
			[sys.executable, "-I", __file__],
			input=entrada.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=PRAZO[tarefa][1], env={},
		)  # fmt: skip
	except subprocess.TimeoutExpired:
		return None
	return json.loads(filho.stdout) if filho.returncode == 0 else None


# --- no processo filho ---


def _limitar(segundos):
	import resource

	resource.setrlimit(resource.RLIMIT_CPU, (segundos, segundos + 1))
	os.nice(10)
	with contextlib.suppress(ValueError, OSError):  # o macOS recusa o teto de memória
		resource.setrlimit(resource.RLIMIT_AS, (MEMORIA, MEMORIA))
	with contextlib.suppress(OSError):  # faltando memória no contêiner, o Linux derruba este processo, e não o servidor
		Path("/proc/self/oom_score_adj").write_text("1000")


def _a1(conteudo, password):
	from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, pkcs12

	private_key, certificado, cadeia = pkcs12.load_key_and_certificates(conteudo, password.encode())
	if not (private_key and certificado):
		return None
	der = private_key.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())
	return {
		"private_key": base64.b64encode(der).decode(),
		"certificados": [base64.b64encode(c.public_bytes(Encoding.DER)).decode() for c in (certificado, *cadeia)],
	}


def _pdf(conteudo, ler):
	import io

	import pdfplumber

	with pdfplumber.open(io.BytesIO(conteudo)) as pdf:
		lidas = []
		for pagina in pdf.pages[:PAGINAS]:
			lidas.append(ler(pagina))
			pagina.close()
		return {"paginas": lidas, "cortado": len(pdf.pages) > PAGINAS}


def _palavras(pagina):
	# A marca d'água (SEM VALOR FISCAL, CANCELADA) vem em letras enormes e quebra as palavras.
	pagina = pagina.filter(lambda o: o.get("object_type") != "char" or o["size"] <= 20)
	return [{c: p[c] for c in ("text", "x0", "x1", "top", "bottom")} for p in pagina.extract_words()]


def _principal():
	pedido = json.loads(sys.stdin.buffer.read())
	tarefa, conteudo = pedido["tarefa"], base64.b64decode(pedido["arquivo"])
	_limitar(PRAZO[tarefa][0])
	if tarefa == "a1":
		lido = _a1(conteudo, pedido["password"])
	else:
		lido = _pdf(conteudo, _palavras if tarefa == "palavras" else lambda pagina: pagina.extract_text() or "")
	resposta = json.dumps(lido)
	if len(resposta) > RESPOSTA:
		sys.exit(1)
	sys.stdout.write(resposta)


if __name__ == "__main__":
	_principal()
