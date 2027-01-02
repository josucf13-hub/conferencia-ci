"""Os exemplos são os dos próprios roteiros dos estados no SINTEGRA."""

from frappe.tests import UnitTestCase

from rota.nucleo.inscricao import confere

EXEMPLOS = {
	"AC": ["01.004.823/001-12"], "AL": ["240000048"], "AP": ["030123459"], "BA": ["123456-63", "612345-57", "1000003-06"], "CE": ["06000001-5"],
	"ES": ["999999990"], "GO": ["10.987.654-7"], "MA": ["120000385"], "MG": ["062.307.904/0081"], "MT": ["0013000001-9", "130000019"],
	"PA": ["15999999-5", "75000002-3"], "PB": ["06000001-5"], "PE": ["0321418-40", "18.1.001.0000004-9"], "PI": ["012345679"],
	"PR": ["123.45678-50"], "RN": ["20.040.040-1", "20.0.040.040-0"], "RO": ["101.62521-3", "0000000062521-3"], "RS": ["224/3658792"],
	"RR": ["24006628-1", "24001755-6", "24003429-0", "24001360-3", "24008266-8", "24006153-6", "24007356-2", "24005467-4", "24004145-5", "24001340-7"],
	"SC": ["251.040.852"], "SE": ["27123456-3"], "SP": ["110.042.490.114", "P-01100424.3/002"], "TO": ["29 01 022783 6"],
}  # fmt: skip


class TestInscricao(UnitTestCase):
	def test_o_exemplo_de_cada_estado_fecha_e_com_o_digito_trocado_nao(self):
		for uf, exemplos in EXEMPLOS.items():
			for ie in exemplos:
				with self.subTest(uf=uf, ie=ie):
					self.assertIs(confere(uf, ie), True)
					n = 11 if uf == "SP" and ie[0] == "P" else len(ie) - 1  # no produtor rural o dígito não é o último
					self.assertIs(confere(uf, f"{ie[:n]}{(int(ie[n]) + 1) % 10}{ie[n + 1:]}"), False)

	def test_falta_de_numero_nao_fecha_e_sem_roteiro_nao_opina(self):
		self.assertIs(confere("GO", "10987654"), False)
		for uf, ie in (("DF", "0730000100109"), ("RJ", "12345678"), ("GO", "ISENTO"), ("GO", ""), ("", "123"), ("TO", "290227836")):
			with self.subTest(uf=uf, ie=ie):
				self.assertIsNone(confere(uf, ie))
