"""Os e-mails dos avisos do Frete (#127): cada chamada de aviso que existe no código, e não uma amostra.

O dado pessoal é conferido em cada e-mail que qualquer teste do Frete provoca: `NoFrete.guardar_os_emails`.
"""

import ast
import re
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_url
from frappe.utils.jinja import get_email_from_template

from rota.frete.test_entrar_no_frete import NoFrete, vazou
from rota.nucleo import avisos, correio, modelos_de_email

RAIZ = Path(frappe.get_app_path("rota"))
APP = RAIZ.parent / "front" / "src" / "app"
MARCAS = {"nota": "<div>Nota Fácil</div><div>Caminhoneiro</div>", "frete": "<div>Fechou Frete</div>"}


def arquivos():
	"""Os que avisam pelo Frete. O patrocínio do plano e o convite do Motorista moram no Núcleo e nasceram com ele."""
	do_frete = [p for p in (RAIZ / "frete").rglob("*.py") if not p.name.startswith("test_")]
	return [*do_frete, *(RAIZ / "nucleo" / x for x in ("plano/patrocinio.py", "plano/cobertura.py", "motorista.py"))]


def chamadas():
	"""(onde, a chamada) de cada uma que entrega um aviso: `avisos.avisar`, direta ou passada adiante, e o `_avisar` de
	`contratacao`, que quase todo módulo importa. O que só embrulha uma delas é conferido na de dentro."""
	for p in arquivos():
		arvore = ast.parse(p.read_text())
		do_modulo = {n.name for n in ast.walk(arvore) if isinstance(n, ast.FunctionDef)}
		for n in ast.walk(arvore):
			if not isinstance(n, ast.Call):
				continue
			nome, passadas = ast.unparse(n.func), {ast.unparse(a) for a in n.args}
			if nome in do_modulo and nome != "_avisar":  # a que recebe `avisar` para usar lá dentro
				continue
			if nome == "_avisar" and nome in do_modulo and p.name != "contratacao.py":
				continue
			if nome in ("avisar", "_avisar") or {nome, *passadas} & {"avisos.avisar", "avisos.avisar_por_email", "avisos.do_botao"}:
				yield f"{p.relative_to(RAIZ)}:{n.lineno}", n


def telas_de(no):
	"""Os caminhos que uma expressão pode dar, com "1" no lugar de cada valor. Um nome de variável não dá nenhum."""
	if isinstance(no, ast.IfExp):
		return [*telas_de(no.body), *telas_de(no.orelse)]
	if isinstance(no, ast.JoinedStr):
		return ["".join(p.value if isinstance(p, ast.Constant) else "1" for p in no.values)]
	return [no.value] if isinstance(no, ast.Constant) and isinstance(no.value, str) else []


def telas():
	"""(onde, caminho) de toda `tela` escrita no código: no argumento, na variável, no valor padrão ou por posição."""
	for p in arquivos():
		for n in ast.walk(ast.parse(p.read_text())):
			achadas = []
			if isinstance(n, ast.keyword) and n.arg == "tela":
				achadas = telas_de(n.value)
			elif isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "tela":
				achadas = [x for x in telas_de(n.value) if x.partition("?")[0] in avisos.TELAS or "/" in x]
			elif isinstance(n, ast.FunctionDef):
				padroes = zip(reversed(n.args.args), reversed(n.args.defaults), strict=False)
				achadas = [x for a, d in padroes if a.arg == "tela" for x in telas_de(d)]
			elif isinstance(n, ast.Call) and "avisos.avisar_por_email" in {ast.unparse(a) for a in n.args}:
				achadas = telas_de(n.args[-1])
			yield from ((f"{p.relative_to(RAIZ)}:{getattr(n, 'lineno', '')}", x) for x in achadas)


class TestAvisosPorEmail(IntegrationTestCase):
	def test_todo_aviso_diz_a_tela_do_botao(self):
		todas = list(chamadas())
		self.assertGreater(len(todas), 80)  # a varredura ainda acha as chamadas
		sem = [onde for onde, n in todas if "avisos.avisar_por_email" not in {ast.unparse(a) for a in n.args} and "avisos.do_botao" != ast.unparse(n.func) and not any(k.arg == "tela" for k in n.keywords)]
		self.assertEqual(sem, [])

	def test_o_botao_abre_uma_tela_que_existe_com_o_parametro_que_ela_le(self):
		achadas = list(telas())
		self.assertEqual({x.partition("?")[0] for _onde, x in achadas}, set(avisos.TELAS))
		for onde, tela in achadas:
			caminho, _, parametros = tela.partition("?")
			with self.subTest(onde, tela=tela):
				arquivo = next(p for p in (APP / f"{caminho}.tsx", APP / caminho / "index.tsx") if p.exists())
				if parametros:
					lidos = re.search(r"useLocalSearchParams<\{([^}]*)\}", arquivo.read_text())[1]
					self.assertRegex(lidos, rf"\b{parametros.partition('=')[0]}\??:")

	def test_todo_tipo_tem_modelo_e_o_email_sai_com_a_marca_o_botao_e_a_tela(self):
		self.assertEqual(set(avisos.MODELO), set(avisos.TIPOS))
		for tipo, modelo in avisos.MODELO.items():
			for _onde, tela in telas():
				marca = "nota" if tipo == "plano" else "frete"
				dados = {"assunto": "Assunto do aviso", "texto": "O que houve.\n\nO que fazer.", **avisos.do_botao(tela, marca)}
				with self.subTest(tipo, tela=tela):
					assunto, email = correio.montar(modelo, dados)
					html, texto = get_email_from_template(correio.MOLDURA, email)
					self.assertEqual(assunto, "Assunto do aviso")
					self.assertIn(MARCAS[marca], html)
					self.assertIn(f'href="{get_url("/emissor/" + tela)}"', html)
					for parte in ("O que houve.", "O que fazer.", get_url(f"/emissor/{tela}")):
						self.assertIn(parte, texto)

	def test_cada_grupo_sai_no_modelo_combinado(self):
		combinado = {
			"convite": modelos_de_email.TAREFA, "candidatura": modelos_de_email.TAREFA, "pagamento": modelos_de_email.DINHEIRO,
			"conta": modelos_de_email.SEGURANCA, "plataforma": modelos_de_email.DECISAO,
		}  # fmt: skip
		self.assertEqual({t: avisos.MODELO[t] for t in combinado}, combinado)
		self.assertLessEqual({m for t, m in avisos.MODELO.items() if t not in (*combinado, "plano")}, {modelos_de_email.TAREFA, modelos_de_email.ANDAMENTO})

	def test_nenhum_assunto_repete_a_marca_no_comeco(self):
		repetem = [f"{p.relative_to(RAIZ)}: {x}" for p in arquivos() for x in re.findall(r'"((?:Fechou )?(?:Frete|Nota): [^"]*)"', p.read_text())]
		self.assertEqual(repetem, [])


class TestGuarda(NoFrete):
	def test_a_guarda_de_cada_teste_acha_o_dado_pessoal(self):
		cpf = self.eu.cpf
		for texto in (f"CPF {cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}", f"<b>{self.eu.email}</b>"):
			self.assertTrue(vazou(texto), texto)
		self.assertEqual(vazou("O caminhão do Frete de Goiânia, GO para São Paulo, SP chegou."), set())
