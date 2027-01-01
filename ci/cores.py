"""Cor escrita na tela do app (#127): toda tela lê cor de front/src/tema.ts, para trocar sozinha entre dia e noite
e entre Fechou Frete e Nota Fácil Caminhoneiro.

Recusa, em front/src/app/** e front/src/*.tsx, menos pecas.tsx (tema.ts não é .tsx):
1. cor em hex, rgb(), hsl() ou nome de cor do CSS dentro de um texto do código. Comentário não conta;
2. <Text> sem `style` que não está dentro de outro <Text>: sai com a cor padrão, preta também de noite.

FIXAS: a cor é mesmo para não trocar, com o motivo. A_CORRIGIR: o que ainda viola. O número de cada arquivo é exato:
corrigiu, baixe o número ou tire a linha. Arquivo novo não entra em A_CORRIGIR.

Uso: python ci/cores.py [raiz do repositório]
"""

import re
import sys
from pathlib import Path

FORA = {"front/src/pecas.tsx"}
FIXAS: dict[str, tuple[int, str]] = {
	"front/src/dacte.tsx": (1, "o papel do DACTE é branco, de dia e de noite"),
	"front/src/mapa.tsx": (10, "o CSS do MapLibre, sobre a imagem clara do mapa e dentro de um WebView, que não tem as variáveis do app"),
	"front/src/qr.native.tsx": (2, "o leitor de QR precisa de preto no branco"),
}
A_CORRIGIR: dict[str, int] = {}

_NOMES = (
	"aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood "
	"cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray "
	"darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen "
	"darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue "
	"firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew "
	"hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan "
	"lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray "
	"lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue "
	"mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred "
	"midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid "
	"palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple "
	"rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue "
	"slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white "
	"whitesmoke yellow yellowgreen"
)
NOMES = frozenset(_NOMES.split())
COR = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b|\b(?:(?:rgb|hsl)a?|hwb|lab|lch|oklab|oklch|color)\(", re.I)
# Nome de cor solto só conta no estilo: 'Coral' numa lista de opções é uma palavra. Na borda, na sombra e no degradê ele vem
# no meio do texto ('1px solid red').
ESTILO = re.compile(r"\b(?:\w*[cC]olor|cor|fundo|tinta|border\w*|outline\w*|background\w*|boxShadow|textShadow|filter|fill|stroke)\s*[:=][^,;}\n]*$")
PALAVRA = re.compile(r"[a-z]+")
FUNDO = re.compile(r"\$\{((?:[^{}]|\{[^{}]*\})*)\}")
# Comentário, ou texto entre aspas (na mesma linha) ou crases (em várias).
PEDACO = re.compile(
	r"(?P<comentario>//[^\n]*|/\*.*?\*/)|(?P<texto>'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`)", re.S
)
TAG = re.compile(r"</Text\s*>|<Text(?=[\s>/])")


def _linha(codigo: str, posicao: int) -> int:
	return codigo.count("\n", 0, posicao) + 1


def _cores(codigo: str) -> list[tuple[int, str]]:
	achadas = []
	for m in PEDACO.finditer(codigo):
		if not m["texto"]:
			continue
		miolo = m["texto"][1:-1]
		no_estilo = bool(ESTILO.search(codigo[max(0, m.start() - 200) : m.start()]))
		sem_conta = FUNDO.sub(lambda c: " " * len(c[0]), miolo) if m["texto"][0] == "`" else miolo
		if no_estilo:
			achadas += [(_linha(codigo, m.start() + 1 + p.start()), p[0]) for p in PALAVRA.finditer(sem_conta.lower()) if p[0] in NOMES]
		for c in COR.finditer(sem_conta):
			# "Pedido #123" é um número; "#123" sozinho, num estilo ou depois de "color:" num CSS, é cor.
			numero = c[0].startswith("#") and c[0][1:].isdigit() and sem_conta.strip() != c[0]
			if numero and not no_estilo and not re.search(r"\b[a-z-]+:[^;{}]*$", sem_conta[: c.start()]):
				continue
			achadas.append((_linha(codigo, m.start() + 1 + c.start()), c[0].rstrip("(")))
		if m["texto"][0] == "`":
			for c in FUNDO.finditer(miolo):  # o código dentro de ${}
				achadas += [(_linha(codigo, m.start() + 1 + c.start()) + n - 1, q) for n, q in _cores(f"{'color: ' if no_estilo else ''}{c[1]}")]
	return achadas


def _fim_da_tag(codigo: str, inicio: int) -> int:
	chaves = 0
	for i in range(inicio, len(codigo)):
		if codigo[i] in "{}":
			chaves += 1 if codigo[i] == "{" else -1
		elif codigo[i] == ">" and not chaves:
			return i
	return len(codigo)


def _textos_sem_estilo(codigo: str) -> list[tuple[int, str]]:
	# Sem comentário nem o miolo dos textos, e com as mesmas posições.
	limpo = PEDACO.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), codigo)
	achados, dentro = [], 0
	for m in TAG.finditer(limpo):
		if m[0].startswith("</"):
			dentro = max(dentro - 1, 0)
			continue
		fim = _fim_da_tag(limpo, m.end())
		abertura = limpo[m.end() : fim]
		if not dentro and not re.search(r"\bstyle\s*=|\{\s*\.\.\.", abertura):
			achados.append((_linha(codigo, m.start()), "<Text> sem style"))
		if not abertura.endswith("/"):
			dentro += 1
	return achados


def verificar(raiz: Path, fixas: dict = FIXAS, a_corrigir: dict = A_CORRIGIR) -> list[str]:
	pasta = raiz / "front" / "src"
	vistos, violacoes = {}, []
	for arquivo in sorted({*(pasta / "app").glob("**/*.tsx"), *pasta.glob("*.tsx")}):
		local = arquivo.relative_to(raiz).as_posix()
		if local not in FORA:
			codigo = arquivo.read_text()
			vistos[local] = sorted(_cores(codigo) + _textos_sem_estilo(codigo))
	for local, achados in vistos.items():
		permitidas = fixas.get(local, (0, ""))[0] + a_corrigir.get(local, 0)
		if len(achados) > permitidas:
			violacoes += [f"{local}:{linha}: {o_que}; use a cor de front/src/tema.ts" for linha, o_que in achados]
	for local in sorted({*fixas, *a_corrigir}):
		permitidas = fixas.get(local, (0, ""))[0] + a_corrigir.get(local, 0)
		if len(vistos.get(local, [])) < permitidas:
			violacoes.append(
				f"{local}: a lista de ci/cores.py diz {permitidas} e só há {len(vistos.get(local, []))}; baixe o número"
			)
	return violacoes


if __name__ == "__main__":
	achadas = verificar(Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve())
	for v in achadas:
		print(v)
	print(f"{len(achadas)} violação(ões) da regra de cor.")
	sys.exit(1 if achadas else 0)
