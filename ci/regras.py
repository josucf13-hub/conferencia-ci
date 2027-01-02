"""Regras estáticas do CI (ADR 0004 e ADR 0009).

1. DocType de um módulo não aponta (Link ou tabela) para DocType de módulo acima
   dele: Nucleo < Emissor < Frete. O import-linter cobre o mesmo para imports.
2. No Emissor e no Frete, fora dos testes, nada de get_all nem ignore_permissions=True.
   Exceção só listada em EXCECOES. O Núcleo fica fora, e frappe.db.get_value, db.sql e qb também: ver a ADR 0004.
3. JSON que o migrate importa (DocType, Workspace, Sidebar, Report, Number Card,
   Dashboard Chart, Print Format...: todo JSON de documento com "modified") só
   muda de conteúdo com "modified" maior; com o mesmo, um site existente fica sem
   a mudança (frappe/modules/import_file.py). Compara com HEAD, cada pai dele e o
   merge-base com origin/main. Arquivo novo não conta. Data no futuro (hora de Brasília) é recusada.
4. DocType do Emissor que não é tabela filha tem track_changes (docs/arquitetura.md:117);
   a tabela filha entra na Version do pai.
5. Texto traduzido, e-mail ou WhatsApp que mostra documento, telefone, CEP, placa, chave, dinheiro, peso ou data passa por
   rota/nucleo/formatos.py: nada cru para a pessoa ler. O par das telas é front/numero-cru.ts.
6. Cor escrita em tela (front/src), fora de tema.ts e pecas.tsx, some num dos temas: use `cor` de tema.ts. Exceção só
   listada em CORES_FORA_DO_TEMA.
7. Nome de topo definido duas vezes em rota/hooks.py: a segunda definição apaga a primeira, sem erro nenhum.

Uso: python ci/regras.py [raiz do repositório]
"""

import ast
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

CAMADAS = ["nucleo", "emissor", "frete"]
COM_REGRA_DE_CONSULTA = ["emissor", "frete"]  # o Núcleo é exceção registrada na ADR 0004
# Exceções à regra de consulta, uma a uma: "arquivo:função ou classe do topo" -> por quê.
EXCECOES = {
	"rota/emissor/por_referencia.py:criar": "a Nota que outro módulo prepara nasce no job ou no toque do outro lado; quem chama confere antes (#101)",
	"rota/emissor/ciot_da_viagem.py:pedir": "a equipe da Empresa não lê nem grava o CIOT da Viagem; a função confere antes a permissão de emitir (#113)",
	"rota/frete/cadastro.py:_gravar": "o Caminhoneiro só lê a própria validação; RNTRC e CNH quem grava é o servidor (#92)",
	"rota/frete/carga.py:_gravar": "a Empresa só lê a Carga; quem grava é o servidor, depois de conferir o piso (#93)",
	"rota/frete/contratacao.py:_gravar": "os dois lados só leem o Frete e o que nasce dele; quem grava é o servidor, e só os DocTypes de QUEM_GRAVA_E_O_SERVIDOR (#95)",
	"rota/frete/despesa.py:apagar_de_vez": "ninguém no app apaga estes registros; quem chama confere antes que a despesa é do Caminhoneiro (#107), e a guarda apaga o que passou do prazo (#124)",
	"rota/frete/empregado.py:_gravar": "ninguém no app lê a revisão da marca de empregado; quem grava o pedido é o servidor (#112)",
	"rota/frete/agenda.py:_gravar": "o Caminhoneiro só lê a própria revisão de agenda; quem grava o pedido é o servidor (#96)",
	"rota/frete/moderacao.py:_gravar": "quem denuncia ou recorre não lê nem muda a fila do Desk; quem grava é o servidor (#98)",
	"rota/frete/entidade.py:_gravar": "o admin e o membro não leem estes DocTypes; quem grava é o servidor, depois de conferir o acesso (#118)",
}
TEMA = {"front/src/tema.ts", "front/src/pecas.tsx"}
CORES_FORA_DO_TEMA = {
	"front/src/dacte.tsx": "o DACTE é papel: fundo branco nos dois temas",
	"front/src/mapa.tsx": "as cores do mapa são as da folha do MapLibre, que tem fundo próprio",
	"front/src/nota/comecar.tsx": "o visor fica por cima da foto da DANFE, igual de dia e de noite",
	"front/src/nota/documentos.tsx": "os cartões desenham o papel do CT-e e do MDF-e, igual de dia e de noite",
	"front/src/nota/qr-da-nota.tsx": "o leitor da fiscalização só lê o QR em fundo branco",
	"front/src/qr.native.tsx": "o QR é preto no branco também à noite, como na web",
}
COR = re.compile(r"""['"`]#[0-9a-fA-F]{3,8}\b|solid #[0-9a-fA-F]{3}|\b(?:rgb|hsl)a?\(|[cC]olor: ?['"](?!transparent|inherit|currentColor)[a-z]+['"]""")
FUSO = ZoneInfo("America/Sao_Paulo")  # a hora em que os "modified" do app são escritos
COM_FORMATO = re.compile(
	r"(^|_)(cpf|cnpj|documento|celular|telefone|cep|placa|chave|peso|tara|cap_kg|distancia_km|valor|frete|aliquota|validade|vencimento|ate)$"
	r"|^valor_"
)
CAMPOS_COM_DOCTYPE = {"Link", "Table", "Table MultiSelect"}


def _doctypes(raiz: Path) -> dict[str, tuple[str, Path, dict]]:
	achados = {}
	for modulo in CAMADAS:
		for arquivo in (raiz / "rota" / modulo).glob("**/doctype/*/*.json"):
			dados = json.loads(arquivo.read_text())
			if dados.get("doctype") == "DocType":
				achados[dados["name"]] = (modulo, arquivo, dados)
	return achados


def _links_proibidos(raiz: Path) -> list[str]:
	doctypes = _doctypes(raiz)
	violacoes = []
	for nome, (modulo, arquivo, dados) in doctypes.items():
		for campo in dados.get("fields", []):
			if campo.get("fieldtype") not in CAMPOS_COM_DOCTYPE:
				continue
			alvo = doctypes.get(campo.get("options"))
			if alvo and CAMADAS.index(alvo[0]) > CAMADAS.index(modulo):
				violacoes.append(
					f"{arquivo.relative_to(raiz)}: {nome}.{campo['fieldname']} aponta para "
					f"{campo['options']} ({alvo[0]}); {modulo} não pode depender de {alvo[0]}"
				)
	return violacoes


def _consultas_proibidas(raiz: Path) -> list[str]:
	violacoes = []
	for arquivo in sorted(a for m in COM_REGRA_DE_CONSULTA for a in (raiz / "rota" / m).glob("**/*.py")):
		if arquivo.name.startswith("test_"):
			continue
		local = arquivo.relative_to(raiz)
		topo = ast.parse(arquivo.read_text(), str(arquivo)).body
		conferir = [n for n in topo if f"{local.as_posix()}:{getattr(n, 'name', '')}" not in EXCECOES]
		for no in (n for parte in conferir for n in ast.walk(parte)):
			if isinstance(no, ast.Call):
				funcao = no.func.attr if isinstance(no.func, ast.Attribute) else getattr(no.func, "id", "")
				if funcao == "get_all":
					violacoes.append(f"{local}:{no.lineno}: get_all ignora permissões; use get_list")
				for kw in no.keywords:
					if kw.arg == "ignore_permissions" and _verdadeiro(kw.value):
						violacoes.append(f"{local}:{no.lineno}: ignore_permissions=True")
			elif isinstance(no, ast.Assign) and _verdadeiro(no.value):
				for alvo in no.targets:
					if isinstance(alvo, ast.Attribute) and alvo.attr == "ignore_permissions":
						violacoes.append(f"{local}:{no.lineno}: ignore_permissions = True")
	return violacoes


def _nome(no: ast.AST) -> str:
	if isinstance(no, ast.Subscript) and isinstance(no.slice, ast.Constant):
		return str(no.slice.value)
	return getattr(no, "attr", None) or getattr(no, "id", "")


def _crus(no: ast.AST) -> list[str]:
	"""Os campos com formato que aparecem em `no` sem passar por formatos.* (a conta de itens, len, não mostra o valor)."""
	if isinstance(no, ast.Call) and (_nome(no.func) == "len" or _nome(getattr(no.func, "value", no)) == "formatos"):
		return []
	if isinstance(no, ast.Attribute | ast.Name | ast.Subscript):
		return [_nome(no)] if COM_FORMATO.search(_nome(no)) else []
	return [cru for filho in ast.iter_child_nodes(no) for cru in _crus(filho)]


def _mostrados(no: ast.AST) -> list[ast.expr]:
	"""O que a pessoa lê: o que entra em _("...").format() e os dados de um e-mail ou WhatsApp."""
	if not isinstance(no, ast.Call):
		return []
	if _nome(no.func) == "format" and isinstance(getattr(no.func, "value", None), ast.Call) and _nome(no.func.value.func) == "_":
		return [*no.args, *(kw.value for kw in no.keywords)]
	if _nome(no.func) in ("enviar", "ou_email", "_avisar"):
		return [v for a in no.args if isinstance(a, ast.Dict | ast.List) for v in (a.values if isinstance(a, ast.Dict) else a.elts)]
	return []


def _mensagens_com_numero_cru(raiz: Path) -> list[str]:
	violacoes = []
	for arquivo in sorted((raiz / "rota").glob("**/*.py")):
		if arquivo.name.startswith("test_"):
			continue
		for no in ast.walk(ast.parse(arquivo.read_text(), str(arquivo))):
			violacoes += [
				f"{arquivo.relative_to(raiz)}:{valor.lineno}: {cru} sem o formato do Brasil; use rota/nucleo/formatos.py"
				for valor in _mostrados(no)
				for cru in _crus(valor)
			]
	return violacoes


def _sem_version(raiz: Path) -> list[str]:
	return [
		f"{arquivo.relative_to(raiz)}: {nome} sem track_changes; o Emissor guarda a Version de tudo"
		for nome, (modulo, arquivo, dados) in _doctypes(raiz).items()
		if modulo == "emissor" and not dados.get("istable") and not dados.get("track_changes")
	]


def _cores_escritas(raiz: Path) -> list[str]:
	return [
		f"{local}:{n}: cor escrita na tela; use `cor` de front/src/tema.ts"
		for arquivo in sorted((raiz / "front/src").glob("**/*.ts*"))
		if (local := arquivo.relative_to(raiz).as_posix()) not in TEMA | set(CORES_FORA_DO_TEMA)
		for n, linha in enumerate(arquivo.read_text().splitlines(), 1)
		if COR.search(linha.split("//")[0])
	]


def _verdadeiro(no: ast.expr) -> bool:
	return isinstance(no, ast.Constant) and no.value in (True, 1)


def _git(raiz: Path, *args: str) -> str | None:
	r = subprocess.run(["git", *args], cwd=raiz, capture_output=True, text=True)
	return r.stdout.strip() if r.returncode == 0 else None


def _hooks_repetidos(raiz: Path) -> list[str]:
	arquivo = raiz / "rota/hooks.py"
	linhas, violacoes = {}, []
	for no in ast.parse(arquivo.read_text()).body if arquivo.exists() else []:
		alvos = no.targets if isinstance(no, ast.Assign) else [no.target] if isinstance(no, ast.AnnAssign) else []
		for nome in (a.id for a in alvos if isinstance(a, ast.Name)):
			if nome in linhas:
				violacoes.append(f"rota/hooks.py:{no.lineno}: {nome} já foi definido na linha {linhas[nome]}, e esta definição apaga aquela; junte as duas")
			linhas[nome] = no.lineno
	return violacoes


def _modified_no_futuro(raiz: Path) -> list[str]:
	"""Data no futuro trava o arquivo: o site a guarda, e a próxima mudança, com a data de verdade, fica menor e não entra."""
	agora = datetime.now(FUSO).replace(tzinfo=None)
	violacoes = []
	for arquivo in sorted((raiz / "rota").glob("**/*.json")):
		dados = json.loads(arquivo.read_text())
		for doc in dados if isinstance(dados, list) else [dados]:
			if isinstance(doc, dict) and "doctype" in doc and doc.get("modified") and datetime.fromisoformat(doc["modified"]) > agora:
				violacoes.append(f'{arquivo.relative_to(raiz)}: o "modified" ({doc["modified"]}) está no futuro; use a data e a hora de agora')
	return violacoes


def _modified_sem_aumento(raiz: Path) -> list[str]:
	topo = _git(raiz, "rev-parse", "--show-toplevel")
	if not topo or Path(topo).resolve() != raiz.resolve():
		return []  # fora de um repositório git não há versão base para comparar
	if _git(raiz, "rev-parse", "--is-shallow-repository") == "true":
		return ["repositório raso: a regra do modified precisa do histórico (fetch-depth: 0 no checkout)"]
	# HEAD (para mudança ainda não commitada), os pais dele e o merge-base com origin/main
	bases = (_git(raiz, "rev-list", "--parents", "-n", "1", "HEAD") or "").split()
	bases.append(_git(raiz, "merge-base", "HEAD", "origin/main"))
	violacoes = []
	for base in dict.fromkeys(b for b in bases if b):
		feita_em = datetime.fromisoformat(_git(raiz, "show", "-s", "--format=%cI", base)).astimezone(FUSO).replace(tzinfo=None)
		mudados = _git(raiz, "diff", "--name-only", "--diff-filter=M", base, "--", "rota/*.json") or ""
		for caminho in mudados.splitlines():
			atual = json.loads((raiz / caminho).read_text())
			# shortcut: só JSON de um documento (dict); lista de documentos não aparece no app hoje
			if not isinstance(atual, dict) or "doctype" not in atual or "modified" not in atual:
				continue
			antes = json.loads(_git(raiz, "show", f"{base}:{caminho}"))
			if atual == antes or not antes.get("modified"):
				continue
			if datetime.fromisoformat(antes["modified"]) > feita_em:
				continue  # a data de lá estava no futuro: a certa é menor (_modified_no_futuro)
			if datetime.fromisoformat(atual["modified"]) <= datetime.fromisoformat(antes["modified"]):
				violacoes.append(
					f'{caminho}: o conteúdo mudou desde {base[:7]} e o "modified" ({atual["modified"]}) '
					f'não é maior que o de lá ({antes["modified"]}); o migrate não importaria a mudança'
				)
	return violacoes


def verificar(raiz: Path) -> list[str]:
	return (
		_links_proibidos(raiz) + _consultas_proibidas(raiz) + _modified_no_futuro(raiz) + _modified_sem_aumento(raiz)
		+ _sem_version(raiz) + _mensagens_com_numero_cru(raiz) + _cores_escritas(raiz) + _hooks_repetidos(raiz)
	)


if __name__ == "__main__":
	raiz = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
	violacoes = verificar(raiz)
	for v in violacoes:
		print(v)
	print(f"{len(violacoes)} violação(ões) das regras estáticas.")
	sys.exit(1 if violacoes else 0)
