from unittest.mock import patch

import frappe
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

	def test_quem_e_mei_vem_da_opcao_e_sem_ela_da_natureza_juridica(self):
		for mei, natureza, esperado in (
			(True, 2135, "Sim"), (False, 2135, "Não"), (None, 2062, "Não"), (None, 2135, None), (None, None, None),
		):  # fmt: skip
			dados = {**CNPJ, "opcao_pelo_mei": mei, "codigo_natureza_juridica": natureza}
			with self.subTest(mei=mei, natureza=natureza), patch.object(consulta.requests, "get", return_value=Resposta(dados)):
				self.assertEqual(consulta.BrasilAPI("consulta").cnpj("11222333000181")["mei"], esperado)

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


# Formato do CNPJ.ws (publica.cnpj.ws/cnpj/{cnpj}, lido em 01/01/2027), com dados fictícios.
def _ie(numero, uf, ativo=True):
	return {"inscricao_estadual": numero, "ativo": ativo, "estado": {"sigla": uf}}


def cnpjws(*inscricoes, **mudancas):
	return {
		"razao_social": "TRANSPORTES FICTICIOS LTDA", "simples": {"simples": "Sim", "mei": "Não"}, "socios": [{"nome": "NAO SAI DAQUI"}],
		"estabelecimento": {
			"tipo_logradouro": "RUA", "logradouro": "A", "numero": "1", "bairro": "CENTRO", "cep": "60000000", "email": "naosai@daqui",
			"cidade": {"nome": "Fortaleza"}, "estado": {"sigla": "CE"}, "situacao_cadastral": "Ativa", "inscricoes_estaduais": [*inscricoes], **mudancas,
		},
	}  # fmt: skip


class TestCNPJws(UnitTestCase):
	def setUp(self):
		super().setUp()
		for chave in (consulta.VEZ, "rota:cnpjws:11222333000181"):
			frappe.cache.delete_value(chave)
			self.addCleanup(frappe.cache.delete_value, chave)
		real = patch.object(consulta.adaptadores, "adaptador", return_value=consulta.BrasilAPI("consulta"))
		real.start()
		self.addCleanup(real.stop)

	def perguntar(self, resposta, uf="CE"):
		with patch.object(consulta.requests, "get", return_value=resposta) as self.get:
			return consulta.inscricoes("11222333000181", uf, "Produção")

	def test_so_a_ativa_do_estado_e_nada_dos_socios(self):
		corpo = cnpjws(_ie("1", "CE"), _ie("2", "CE", ativo=False), _ie("3", "SP"), _ie(None, "CE"))
		self.assertEqual(self.perguntar(Resposta(corpo)), ["1"])
		guardado = str(frappe.cache.get_value("rota:cnpjws:11222333000181"))
		self.assertNotIn("NAO SAI DAQUI", guardado)
		self.assertNotIn("naosai", guardado)
		self.assertEqual(self.perguntar(Resposta({}, 500), "SP"), ["3"])  # guardado: não pergunta de novo
		self.get.assert_not_called()

	def test_quem_pediu_para_omitir_os_dados_vem_sem_inscricao(self):
		self.assertEqual(self.perguntar(Resposta(cnpjws(inscricoes_estaduais=None))), [])

	def test_uma_pergunta_por_vez_e_o_429_para_por_uma_hora(self):
		self.assertIsNone(self.perguntar(Resposta({}, 429)))
		self.assertGreater(frappe.cache.ttl(frappe.cache.make_key(consulta.VEZ)), 3500)
		self.assertIsNone(self.perguntar(Resposta(cnpjws(_ie("1", "CE")))))
		self.get.assert_not_called()

	def test_sem_a_brasilapi_o_endereco_e_o_regime_vem_daqui(self):
		with patch.object(consulta.BrasilAPI, "cnpj", side_effect=OSError), patch.object(consulta.requests, "get", return_value=Resposta(cnpjws())):
			achado = consulta.da_empresa("11222333000181", "Produção")
		self.assertEqual((achado["municipio"], achado["uf"], achado["regime"], achado["logradouro"]), ("Fortaleza", "CE", "1", "RUA A"))


class TestSimulado(UnitTestCase):
	def test_certificado_ficticio_com_nome_de_sociedade_nao_e_mei(self):
		de_verdade = frappe.db.get_value
		for razao, mei, regime in (("TRANSPORTES DO ENSAIO LTDA", "Não", "1"), ("ZE DA ESTRADA TRANSPORTES", "Sim", "4"), (None, "Sim", "4")):
			with self.subTest(razao), patch.object(frappe.db, "get_value", side_effect=lambda dt, *a, **k: razao if dt == "Emitente" else de_verdade(dt, *a, **k)):
				achado = consulta.Simulado("consulta").cnpj("11222333000181")
				self.assertEqual((achado["mei"], achado["regime"]), (mei, regime))
