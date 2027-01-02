"""Confere a divisão dos testes do servidor no CI (.github/workflows/ci.yml).

A lista completa sai dos arquivos test_*.py do app, sem perguntar ao Frappe, que é quem divide. O que rodou sai do
texto de cada parte. Módulo que não rodou em nenhuma é erro; teste que rodou duas vezes é aviso.

Uso: python ci/partes.py parte-1.txt parte-2.txt ...
"""

import re
import sys
from collections import Counter
from pathlib import Path

COR = re.compile(r"\x1b\[[0-9;]*m")
CLASSE = re.compile(r"(rota\.[\w.]*test_\w+)\.\w+")
TESTE = re.compile(r"\s+\S\s+(test_\w+)")
FORA = {"node_modules", "locals", "public", "__pycache__"}  # as pastas que o Frappe também pula


def modulos(raiz: Path) -> set[str]:
	arquivos = (a.relative_to(raiz) for a in (raiz / "rota").rglob("test_*.py") if a.name != "test_runner.py")
	return {".".join(a.with_suffix("").parts) for a in arquivos if not FORA & set(a.parts)}


def rodados(texto: str) -> Counter:
	"""Quantas vezes cada (módulo, classe, teste) aparece na saída do run-tests."""
	vistos, classe = Counter(), None
	for linha in COR.sub("", texto).splitlines():
		if achou := CLASSE.fullmatch(linha.strip()):
			classe = achou
		elif classe and (teste := TESTE.match(linha)):
			vistos[classe[1], classe[0], teste[1]] += 1
	return vistos


def conferir(raiz: Path, textos: list[str]) -> tuple[list[str], list[str], int]:
	"""(módulos que não rodaram, testes repetidos, testes que rodaram)"""
	vistos = sum((rodados(t) for t in textos), Counter())
	faltam = modulos(raiz) - {modulo for modulo, _, _ in vistos}
	repetidos = [f"{classe}.{teste}" for (_, classe, teste), vezes in vistos.items() if vezes > 1]
	return sorted(faltam), sorted(repetidos), vistos.total()


if __name__ == "__main__":
	raiz = Path(__file__).resolve().parent.parent
	faltam, repetidos, total = conferir(raiz, [Path(p).read_text(errors="replace") for p in sys.argv[1:]])
	for teste in repetidos:
		print(f"::warning::{teste} rodou mais de uma vez")
	for modulo in faltam:
		print(f"::error::{modulo} não rodou em nenhuma parte")
	print(f"{total} testes de {len(modulos(raiz))} módulos em {len(sys.argv) - 1} partes; {len(faltam)} módulos de fora")
	sys.exit(bool(faltam))
