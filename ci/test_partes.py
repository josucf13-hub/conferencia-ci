import tempfile
import unittest
from pathlib import Path

from partes import conferir

A = "\nrota.emissor.test_a.TestA\n   \x1b[32m ✔ \x1b[0m test_um \x1b[31m (20.0s)\x1b[0m\n"
B = "\nrota.nucleo.doctype.b.test_b.TestB\n    ✔  test_um\n    ✖  test_dois\n"


class TestPartes(unittest.TestCase):
	def setUp(self):
		pasta = tempfile.TemporaryDirectory()
		self.addCleanup(pasta.cleanup)
		self.raiz = Path(pasta.name)
		for caminho in ("emissor/test_a.py", "nucleo/doctype/b/test_b.py", "public/test_fora.py", "emissor/a.py"):
			arquivo = self.raiz / "rota" / caminho
			arquivo.parent.mkdir(parents=True, exist_ok=True)
			arquivo.touch()

	def test_todas_as_partes_juntas_dao_a_lista_completa(self):
		self.assertEqual(conferir(self.raiz, [A, B]), ([], [], 3))

	def test_parte_que_sumiu_deixa_modulo_de_fora(self):
		self.assertEqual(conferir(self.raiz, [A])[0], ["rota.nucleo.doctype.b.test_b"])

	def test_modulo_listado_sem_teste_nenhum_conta_como_de_fora(self):
		self.assertEqual(conferir(self.raiz, [A, "\nrota.nucleo.doctype.b.test_b.TestB\n"])[0], ["rota.nucleo.doctype.b.test_b"])

	def test_teste_em_duas_partes_e_avisado(self):
		self.assertEqual(conferir(self.raiz, [A, A + B])[1], ["rota.emissor.test_a.TestA.test_um"])


if __name__ == "__main__":
	unittest.main()
