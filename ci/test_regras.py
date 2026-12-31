import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from regras import verificar


def doctype(raiz: Path, modulo: str, nome: str, links: tuple[str, ...] = (), tipo: str = "Link", **extra):
	pasta = raiz / "rota" / modulo / "doctype" / nome.lower().replace(" ", "_")
	pasta.mkdir(parents=True)
	campos = [{"fieldname": f"f{i}", "fieldtype": tipo, "options": alvo} for i, alvo in enumerate(links)]
	modulo_label = {"nucleo": "Nucleo", "emissor": "Emissor", "frete": "Frete"}[modulo]
	(pasta / f"{pasta.name}.json").write_text(
		json.dumps({"doctype": "DocType", "name": nome, "module": modulo_label, "fields": campos, "track_changes": 1, **extra})
	)


def codigo(raiz: Path, caminho: str, texto: str):
	arquivo = raiz / "rota" / caminho
	arquivo.parent.mkdir(parents=True, exist_ok=True)
	arquivo.write_text(texto)


class TestRegras(unittest.TestCase):
	def setUp(self):
		self._tmp = tempfile.TemporaryDirectory()
		self.raiz = Path(self._tmp.name)
		doctype(self.raiz, "frete", "Frete")
		doctype(self.raiz, "nucleo", "Empresa")

	def tearDown(self):
		self._tmp.cleanup()

	def test_nome_definido_duas_vezes_no_hooks_e_barrado(self):
		codigo(self.raiz, "hooks.py", 'app_name = "rota"\ntrocas = {"a": 1}\ntrocas["b"] = 2\ntrocas.update({"c": 3})\n')
		self.assertEqual(verificar(self.raiz), [])
		codigo(self.raiz, "hooks.py", 'app_name = "rota"\ntrocas = {"a": 1}\ntrocas = {"b": 2}\n')
		(violacao,) = verificar(self.raiz)
		self.assertIn("rota/hooks.py:3: trocas", violacao)

	def test_arvore_limpa_nao_tem_violacao(self):
		doctype(self.raiz, "emissor", "Nota", links=("Empresa", "User"))
		doctype(self.raiz, "frete", "Viagem", links=("Nota", "Empresa"))
		codigo(self.raiz, "emissor/api.py", "import frappe\nfrappe.get_list('Nota')\n")
		self.assertEqual(verificar(self.raiz), [])

	def tela(self, nome: str, texto: str):
		arquivo = self.raiz / "front/src" / nome
		arquivo.parent.mkdir(parents=True, exist_ok=True)
		arquivo.write_text(texto)

	def test_cor_escrita_na_tela_e_barrada(self):
		for cor in ("color: '#222'", "backgroundColor: 'white'", "borderColor: `rgba(0, 0, 0, 0.5)`", "border: '1px solid #0b3d2e'"):
			self.tela("app/frete/viagem.tsx", f"// (#102)\nconst e = {{ {cor} }};\n")
			(violacao,) = verificar(self.raiz)
			self.assertIn("front/src/app/frete/viagem.tsx:2", violacao)

	def test_a_cor_do_tema_a_transparente_e_a_do_dacte_passam(self):
		self.tela("tema.ts", "export const dia = { tinta: '#0F2419' };\n")
		self.tela("dacte.tsx", "const e = { backgroundColor: '#fff' };\n")
		self.tela("ouvir.tsx", "import { cor } from './tema'; // #102 e (#abc)\nconst e = { color: cor.tinta, backgroundColor: 'transparent' };\n")
		self.assertEqual(verificar(self.raiz), [])

	def test_link_do_emissor_para_o_frete_e_barrado(self):
		doctype(self.raiz, "emissor", "Nota", links=("Frete",))
		(violacao,) = verificar(self.raiz)
		self.assertIn("Nota", violacao)
		self.assertIn("Frete", violacao)

	def test_tabela_filha_do_frete_no_emissor_e_barrada(self):
		doctype(self.raiz, "emissor", "Nota", links=("Frete",), tipo="Table")
		self.assertEqual(len(verificar(self.raiz)), 1)

	def test_nucleo_nao_aponta_para_emissor(self):
		doctype(self.raiz, "emissor", "Nota")
		doctype(self.raiz, "nucleo", "Pessoa", links=("Nota",))
		self.assertEqual(len(verificar(self.raiz)), 1)

	def test_get_all_e_ignore_permissions_no_emissor_sao_barrados(self):
		codigo(
			self.raiz,
			"emissor/api.py",
			"import frappe\n"
			"frappe.get_all('Nota')\n"
			"frappe.db.get_all('Nota')\n"
			"doc.insert(ignore_permissions=True)\n"
			"doc.flags.ignore_permissions = True\n",
		)
		violacoes = verificar(self.raiz)
		self.assertEqual(len(violacoes), 4, violacoes)
		self.assertTrue(all("emissor/api.py" in v for v in violacoes))

	def test_mensagem_com_numero_cru_e_barrada(self):
		codigo(
			self.raiz,
			"nucleo/api.py",
			"from rota.nucleo import formatos\n"
			"_('Placa {0}').format(self.placa)\n"
			"_('CNPJ {0}').format(a['cnpj'])\n"
			"_('Frete {0}').format(round(doc.valor_frete, 2))\n"
			"_(TEXTO).format(ate=doc.recurso_ate)\n"
			"_('Placa {0}').format(formatos.placa(self.placa))\n"
			"_('{0} placas').format(len(placas), numero)\n"
			"f'arquivo-{doc.chave}.xml'\n"
			"correio.enviar(email, MODELO, {'cnpj': c.cnpj, 'nome': c.nome})\n",
		)
		violacoes = verificar(self.raiz)
		self.assertEqual([v.split(":")[1] for v in violacoes], ["2", "3", "4", "5", "9"], violacoes)

	def test_get_all_no_frete_e_barrado(self):
		codigo(self.raiz, "frete/api.py", "frappe.get_all('Frete')\n")
		(violacao,) = verificar(self.raiz)
		self.assertIn("frete/api.py", violacao)

	def test_excecao_listada_vale_so_para_a_funcao_dela(self):
		codigo(
			self.raiz,
			"frete/cadastro.py",
			"def _gravar(doc):\n\tdoc.save(ignore_permissions=True)\n\n\ndef outra(doc):\n\tdoc.save(ignore_permissions=True)\n",
		)
		violacoes = verificar(self.raiz)
		self.assertEqual(len(violacoes), 1, violacoes)
		self.assertIn("rota/frete/cadastro.py:6", violacoes[0])

	def test_testes_e_o_nucleo_ficam_fora_da_regra_de_consulta(self):
		# Exceção do Núcleo registrada na ADR 0004: os DocTypes dele só dão papel ao System Manager.
		codigo(self.raiz, "emissor/doctype/nota/test_nota.py", "doc.insert(ignore_permissions=True)\n")
		codigo(self.raiz, "nucleo/conta.py", "frappe.get_all('Pessoa')\ndoc.save(ignore_permissions=True)\n")
		self.assertEqual(verificar(self.raiz), [])

	def test_doctype_do_emissor_sem_version_e_barrado(self):
		doctype(self.raiz, "emissor", "Nota", track_changes=0)
		doctype(self.raiz, "emissor", "Documento da Nota", track_changes=0, istable=1)  # versionada pela Nota
		doctype(self.raiz, "nucleo", "Pessoa", track_changes=0)
		(violacao,) = verificar(self.raiz)
		self.assertIn("Nota", violacao)
		self.assertIn("track_changes", violacao)


def git(raiz: Path, *args: str) -> str:
	return subprocess.run(
		["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
		cwd=raiz, check=True, capture_output=True, text=True,
	).stdout.strip()


def menu(raiz: Path, modified: str, itens: tuple[str, ...]):
	arquivo = raiz / "rota" / "emissor" / "sidebar" / "emissor" / "emissor.json"
	arquivo.parent.mkdir(parents=True, exist_ok=True)
	arquivo.write_text(json.dumps({"doctype": "Sidebar", "name": "Emissor", "modified": modified, "items": list(itens)}, indent=1))


def commit(raiz: Path, mensagem: str):
	git(raiz, "add", "-A")
	git(raiz, "commit", "-qm", mensagem)


class TestModified(unittest.TestCase):
	"""O migrate só importa um JSON se o "modified" dele for maior que o do banco."""

	def setUp(self):
		self._tmp = tempfile.TemporaryDirectory()
		self.raiz = Path(self._tmp.name)
		git(self.raiz, "init", "-q", "-b", "main")
		menu(self.raiz, "2026-12-24 21:00:00.000000", ("Notas",))
		commit(self.raiz, "base")

	def tearDown(self):
		self._tmp.cleanup()

	def test_mudanca_sem_modified_novo_e_barrada(self):
		menu(self.raiz, "2026-12-24 21:00:00.000000", ("Notas", "Foto da DANFE"))
		commit(self.raiz, "muda o menu")
		(violacao,) = verificar(self.raiz)
		self.assertIn("rota/emissor/sidebar/emissor/emissor.json", violacao)
		self.assertIn("modified", violacao)

	def test_mudanca_com_modified_novo_e_arquivo_novo_passam(self):
		menu(self.raiz, "2026-12-24 22:00:00.000000", ("Notas", "Foto da DANFE"))
		doctype(self.raiz, "emissor", "Nota")
		commit(self.raiz, "muda o menu e cria a Nota")
		self.assertEqual(verificar(self.raiz), [])

	def test_juncao_de_dois_ramos_com_o_mesmo_modified_e_barrada(self):
		# o caso de 53298b6 (Junta 69): cada ramo subiu o menu para 22:00 e a junção ficou com 22:00
		git(self.raiz, "checkout", "-qb", "ramo71")
		menu(self.raiz, "2026-12-24 22:00:00.000000", ("Notas", "Suspensão do Emitente"))
		commit(self.raiz, "71")
		git(self.raiz, "checkout", "-q", "main")
		menu(self.raiz, "2026-12-24 22:00:00.000000", ("Notas", "Foto da DANFE"))
		commit(self.raiz, "69")
		git(self.raiz, "merge", "-q", "ramo71", "-X", "ours", "-m", "junta")
		menu(self.raiz, "2026-12-24 22:00:00.000000", ("Notas", "Foto da DANFE", "Suspensão do Emitente"))
		git(self.raiz, "-c", "user.name=t", "commit", "-q", "--amend", "-a", "--no-edit")
		self.assertEqual(len(verificar(self.raiz)), 2, verificar(self.raiz))
		menu(self.raiz, "2026-12-24 23:00:00.000000", ("Notas", "Foto da DANFE", "Suspensão do Emitente"))
		commit(self.raiz, "data nova (673519d)")
		self.assertEqual(verificar(self.raiz), [])

	def test_modified_no_futuro_e_barrado_e_voltar_para_a_data_certa_passa(self):
		menu(self.raiz, "2099-01-01 09:00:00.000000", ("Notas", "Foto da DANFE"))
		commit(self.raiz, "data no futuro")
		(violacao,) = verificar(self.raiz)
		self.assertIn("rota/emissor/sidebar/emissor/emissor.json", violacao)
		self.assertIn("futuro", violacao)
		menu(self.raiz, "2026-12-24 22:00:00.000000", ("Notas", "Foto da DANFE", "Avisos"))
		commit(self.raiz, "a data certa, menor que a do futuro")
		self.assertEqual(verificar(self.raiz), [])

	def test_clone_raso_avisa_que_falta_historico(self):
		with tempfile.TemporaryDirectory() as raso:
			git(Path(raso), "clone", "-q", "--depth", "1", f"file://{self.raiz}", ".")
			(violacao,) = verificar(Path(raso))
			self.assertIn("fetch-depth", violacao)
