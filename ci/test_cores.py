import tempfile
import unittest
from pathlib import Path

from cores import verificar


class TestCores(unittest.TestCase):
	def setUp(self):
		self._tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self._tmp.cleanup)
		self.raiz = Path(self._tmp.name)

	def _verificar(self, codigo: str, caminho="app/frete/tela.tsx", fixas=None, a_corrigir=None):
		arquivo = self.raiz / "front" / "src" / caminho
		arquivo.parent.mkdir(parents=True, exist_ok=True)
		arquivo.write_text(codigo)
		return verificar(self.raiz, fixas or {}, a_corrigir or {})

	def test_cor_do_tema_passa(self):
		self.assertEqual(self._verificar("const e = { caixa: { color: cor.tinta, backgroundColor: 'transparent' } };\n"), [])

	def test_cor_escrita_e_barrada_em_cada_forma(self):
		for escrita in ("'#888'", '"#0b3d2e"', "'#0b3d2eff'", "'rgba(0,0,0,.4)'", "'hsl(10 20% 30%)'", "'white'", "`1px solid #ddd`"):
			with self.subTest(escrita):
				(violacao,) = self._verificar(f"const e = 1;\nconst x = {{ color: {escrita} }};\n")
				self.assertIn("front/src/app/frete/tela.tsx:2", violacao)

	def test_cor_dentro_de_uma_escolha_e_barrada(self):
		self.assertEqual(len(self._verificar("const x = { color: erro ? 'red' : cor.tinta };\n")), 1)

	def test_cor_no_meio_do_estilo_e_barrada(self):
		for estilo in (
			"border: '1px solid red'", "boxShadow: '0 2px 4px black'", "backgroundImage: 'linear-gradient(white, navy)'",
			"color: `${a ? 'red' : cor.tinta}`", "color: 'RGB(0,0,0)'", "color: 'hwb(194 0% 0%)'",
		):
			with self.subTest(estilo):
				self.assertTrue(self._verificar(f"const x = {{ {estilo} }};\n"))

	def test_palavra_e_numero_que_nao_sao_cor_passam(self):
		for codigo in ("const t = 'Pedido #123';", "const t = `Chamado #4512 aberto`;", "const opcoes = ['Coral', 'Outra'];", "const x = { border: '1px solid transparent' };"):
			with self.subTest(codigo):
				self.assertEqual(self._verificar(codigo + "\n"), [])

	def test_numero_de_ticket_em_comentario_nao_e_cor(self):
		self.assertEqual(self._verificar("// Meus Fretes (#95)\n/* a Estadia (#105),\n * e o convite (#112) */\n"), [])

	def test_endereco_nao_vira_comentario(self):
		self.assertEqual(len(self._verificar("const a = 'https://exemplo.com'; const b = { color: '#fff' };\n")), 1)

	def test_texto_sem_estilo_e_barrado_e_o_de_dentro_nao(self):
		self.assertEqual(len(self._verificar("<Text>Oi</Text>\n")), 1)
		self.assertEqual(self._verificar("<Text style={e.texto}>\n  <Text>Oi</Text>\n</Text>\n"), [])
		self.assertEqual(self._verificar("<Text onPress={() => ir(a > b)} style={e.texto}>Oi</Text>\n"), [])

	def test_pecas_e_pasta_de_fora_nao_contam(self):
		self.assertEqual(self._verificar("const x = '#fff';\n", "pecas.tsx"), [])
		self.assertEqual(self._verificar("const x = '#fff';\n", "nota/conferir.tsx"), [])
		self.assertEqual(len(self._verificar("const x = '#fff';\n", "mapa.tsx")), 1)

	def test_a_lista_do_que_falta_so_diminui(self):
		tela = "front/src/app/frete/tela.tsx"
		duas = "const x = ['#fff', '#000'];\n"
		self.assertEqual(self._verificar(duas, a_corrigir={tela: 2}), [])
		self.assertEqual(len(self._verificar(duas, a_corrigir={tela: 1})), 2)
		(violacao,) = self._verificar("const x = ['#fff'];\n", a_corrigir={tela: 2})
		self.assertIn("baixe o número", violacao)

	def test_cor_fixa_com_motivo_passa(self):
		tela = "front/src/app/frete/tela.tsx"
		self.assertEqual(self._verificar("const x = '#000';\n", fixas={tela: (1, "fundo da câmera")}), [])

	def test_o_app_segue_a_regra(self):
		self.assertEqual(verificar(Path(__file__).resolve().parents[1]), [])


if __name__ == "__main__":
	unittest.main()
