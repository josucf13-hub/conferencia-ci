from unittest.mock import patch

from frappe.tests import UnitTestCase

from rota.nucleo import consulta

# Formato da BrasilAPI (pages/docs/doc/cnpj.json e cep.json do repositório brasilapi/brasilapi), com dados fictícios.
CNPJ = {
	"razao_social": "TRANSPORTES FICTICIOS LTDA", "descricao_tipo_de_logradouro": "AVENIDA", "logradouro": "GOIAS",
	"numero": "10", "bairro": "CENTRO", "municipio": "GOIANIA", "uf": "GO", "cep": "74000000",
	"descricao_situacao_cadastral": "BAIXADA", "qsa": [{"nome_socio": "NAO SAI DAQUI"}],
}  # fmt: skip
CEP = {"cep": "74000000", "state": "GO", "city": "Goiânia", "neighborhood": "Centro", "street": "Rua 1"}


class Resposta:
	def __init__(self, corpo, status=200):
		self.corpo, self.status_code = corpo, status

	def json(self):
		return self.corpo


class TestConsulta(UnitTestCase):
	def test_brasilapi_devolve_so_a_empresa_e_avisa_o_cnpj_baixado(self):
		with patch.object(consulta.requests, "get", return_value=Resposta(CNPJ)) as get:
			achou = consulta.BrasilAPI("consulta").cnpj("11222333000181")
		self.assertEqual(get.call_args.args[0], "https://brasilapi.com.br/api/cnpj/v1/11222333000181")
		self.assertEqual(achou["nome"], "TRANSPORTES FICTICIOS LTDA")
		self.assertEqual(achou["logradouro"], "AVENIDA GOIAS")
		self.assertIn("baixada", achou["aviso"])
		self.assertNotIn("NAO SAI DAQUI", str(achou))  # o quadro de sócios fica de fora

	def test_o_regime_sugerido_vem_das_opcoes_da_receita(self):
		for mei, simples, crt in ((True, True, "4"), (False, True, "1"), (False, False, "3"), (None, None, None)):
			dados = {**CNPJ, "opcao_pelo_mei": mei, "opcao_pelo_simples": simples}
			with patch.object(consulta.requests, "get", return_value=Resposta(dados)):
				self.assertEqual(consulta.BrasilAPI("consulta").cnpj("11222333000181")["regime"], crt)

	def test_brasilapi_cep_e_resposta_ruim_vira_vazio(self):
		with patch.object(consulta.requests, "get", return_value=Resposta(CEP)):
			self.assertEqual(consulta.BrasilAPI("consulta").cep("74000000")["municipio"], "Goiânia")
		with patch.object(consulta.requests, "get", return_value=Resposta({"message": "CEP NAO ENCONTRADO"}, 404)):
			self.assertEqual(consulta.BrasilAPI("consulta").cnpj("11222333000181"), {})

	def test_a_cidade_vem_com_o_nome_do_ibge_e_a_que_nao_esta_na_lista_nao_entra(self):
		casos = {
			("GOIANIA", "GO"): {"cep": "74000000", "municipio": "Goiânia", "uf": "GO"},
			("CIDADE INVENTADA", "GO"): {"cep": "74000000"},
			("Goiânia", "SP"): {"cep": "74000000"},
		}
		for (cidade, uf), esperado in casos.items():
			# O CEP geral da cidade vem sem rua nem bairro: a tela pede os dois.
			achado = {"cep": "74000000", "logradouro": "", "bairro": None, "municipio": cidade, "uf": uf}
			with self.subTest(cidade=cidade, uf=uf), patch.object(consulta.Simulado, "cep", return_value=achado):
				self.assertEqual(consulta.cep("74000-000"), esperado)

	def test_no_simulado_o_cep_de_goiania_acha_a_rua_e_o_cnpj_invalido_nem_consulta(self):
		self.assertEqual(consulta.cep("74000-000")["municipio"], "Goiânia")
		self.assertEqual(consulta.cep("123"), {})
		self.assertEqual(consulta.cnpj("11222333000180"), {})  # dígito errado

	def test_brasilapi_fora_do_ar_devolve_vazio_e_nao_trava(self):
		with patch.object(consulta.requests, "get", side_effect=consulta.requests.ConnectionError("fora do ar")):
			with patch.object(consulta.adaptadores, "adaptador", return_value=consulta.BrasilAPI("consulta")):
				self.assertEqual(consulta.cep("74000-000"), {})
				self.assertEqual(consulta.cnpj("11222333000181"), {})
