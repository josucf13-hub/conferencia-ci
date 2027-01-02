"""Conferência da leitura por foto (#99), sem banco: `python -m unittest rota.emissor.test_conferencia_da_foto`.

A chave e o nome do emitente. As séries e o CPF dentro da chave vêm do MOC 7.0, Visão Geral, item 2.2.8, Tabela 2-4."""

import unittest
from datetime import datetime

from rota.emissor import danfe, dfe
from rota.nucleo.documentos import completar_cnpj, completar_cpf

EMISSAO = datetime(2026, 12, 20)
CNPJ = completar_cnpj("112223330001")
OUTRO_CNPJ = completar_cnpj("445556660001")
SEFAZ = completar_cnpj("987654320001")
CPF = completar_cpf("529982247")


def chave(documento, serie=1):
	return dfe.chave("SP", EMISSAO, documento, "55", serie, 1234, 87654321)


def conferir(chave_lida, emitente=None):
	lido = {"chave": chave_lida, "remetente": {"nome": "A", "documento": chave_lida[6:20]}, "destinatario": {}, "transportador": {}}
	return danfe.conferir_leitura_da_foto(lido, emitente)


class TestChaveDaFoto(unittest.TestCase):
	def test_chave_com_o_documento_do_quadro_do_emitente_passa(self):
		lido = conferir(chave(CNPJ), CNPJ)
		self.assertEqual((lido["chave"], lido["remetente"]["documento"], lido["nao_lidos"]), (chave(CNPJ), CNPJ, []))

	def test_sem_o_documento_do_quadro_a_chave_passa_sozinha(self):
		self.assertEqual(conferir(chave(CNPJ), None)["chave"], chave(CNPJ))

	def test_documento_da_chave_com_digito_errado_esvazia_a_chave(self):
		errado = CNPJ[:-1] + str((int(CNPJ[-1]) + 1) % 10)
		lido = conferir(chave(errado), errado)  # o dígito da chave fecha: o dígito do CNPJ de dentro, não
		self.assertEqual((lido["chave"], lido["remetente"]["documento"]), (None, None))
		self.assertEqual(lido["nao_lidos"], ["chave", "remetente.documento"])

	def test_documento_diferente_do_quadro_esvazia_os_dois_sem_escolher(self):
		lido = conferir(chave(CNPJ), OUTRO_CNPJ)
		self.assertEqual((lido["chave"], lido["remetente"]["documento"]), (None, None))
		self.assertEqual(lido["nao_lidos"], ["chave", "remetente.documento"])

	def test_quadro_com_digito_errado_nao_desmente_a_chave(self):
		"""Foto inclinada no Android (30/12/2026): a chave veio certa, e o quadro, com um caractere trocado, a apagava."""
		for quadro in ("I" + CNPJ[1:], CNPJ[1:], CNPJ + "20122026"):
			with self.subTest(quadro=quadro):
				lido = conferir(chave(CNPJ), quadro)
				self.assertEqual((lido["chave"], lido["remetente"]["documento"], lido["nao_lidos"]), (chave(CNPJ), CNPJ, []))

	def test_uf_que_nao_existe_fica_vazia_e_a_que_existe_fica(self):
		"""Foto inclinada no Android: o rótulo do quadro de baixo entrou no lugar da UF."""
		for uf, fica, falta in (("PESO LÍOUIDO", None, ["destinatario.uf"]), ("MG", "MG", []), (None, None, [])):
			with self.subTest(uf=uf):
				lido = danfe.conferir_leitura_da_foto({"chave": chave(CNPJ), "remetente": {}, "destinatario": {"uf": uf}, "transportador": {}}, CNPJ)
				self.assertEqual((lido["destinatario"]["uf"], lido["nao_lidos"]), (fica, falta))

	def test_cpf_do_produtor_rural_vem_com_zeros_na_serie_de_cpf(self):
		for serie in (910, 920, 969):
			with self.subTest(serie=serie):
				lido = conferir(chave(CPF, serie), CPF)
				self.assertEqual((lido["chave"], lido["remetente"]["documento"], lido["nao_lidos"]), (chave(CPF, serie), CPF, []))

	def test_cpf_com_digito_errado_ou_sem_zeros_esvazia_a_chave(self):
		ruim = CPF[:-1] + str((int(CPF[-1]) + 1) % 10)
		self.assertIsNone(conferir(chave(ruim, 920), ruim)["chave"])
		self.assertIsNone(conferir(chave(CNPJ, 920), CNPJ)["chave"])  # série de CPF com CNPJ dentro

	def test_serie_de_orgao_nao_e_comparada_com_o_quadro(self):
		lido = conferir(chave(SEFAZ, 890), CNPJ)  # NFA-e: a chave leva o CNPJ da SEFAZ
		self.assertEqual((lido["chave"], lido["remetente"]["documento"], lido["nao_lidos"]), (chave(SEFAZ, 890), CNPJ, []))
		sem_quadro = conferir(chave(SEFAZ, 899), None)
		self.assertEqual((sem_quadro["chave"], sem_quadro["remetente"]["documento"]), (chave(SEFAZ, 899), None))
		self.assertEqual(sem_quadro["nao_lidos"], ["remetente.documento"])  # não pega o CNPJ da SEFAZ como remetente

	def test_serie_de_orgao_com_cnpj_de_dentro_errado_esvazia_a_chave(self):
		errado = SEFAZ[:-1] + str((int(SEFAZ[-1]) + 1) % 10)
		self.assertIsNone(conferir(chave(errado, 890), CNPJ)["chave"])

	def test_serie_de_orgao_nao_aceita_como_remetente_o_documento_do_destinatario(self):
		lido = {"chave": chave(SEFAZ, 890), "remetente": {"nome": "A"}, "destinatario": {"documento": OUTRO_CNPJ}, "transportador": {}}
		conferido = danfe.conferir_leitura_da_foto(lido, OUTRO_CNPJ)  # o quadro "do emitente" mostrou o do destinatário
		self.assertEqual((conferido["remetente"]["documento"], conferido["nao_lidos"]), (None, ["remetente.documento"]))

	def igual_ao_remetente(self, parte, nome_do_remetente="A", nome_da_parte="B"):
		lido = {"chave": chave(CNPJ), "remetente": {"nome": nome_do_remetente}, "destinatario": {}, "transportador": {}}
		lido[parte] = {"nome": nome_da_parte, "documento": CNPJ}
		return danfe.conferir_leitura_da_foto(lido, CNPJ)

	def test_destinatario_com_o_mesmo_documento_e_outro_nome_fica_vazio(self):
		conferido = self.igual_ao_remetente("destinatario")
		self.assertEqual((conferido["chave"], conferido["destinatario"]["documento"]), (chave(CNPJ), None))
		self.assertEqual(conferido["nao_lidos"], ["destinatario.documento"])

	def test_destinatario_com_o_mesmo_documento_e_sem_nome_fica_vazio(self):
		self.assertIsNone(self.igual_ao_remetente("destinatario", nome_da_parte=None)["destinatario"]["documento"])

	def test_destinatario_com_o_mesmo_documento_e_o_mesmo_nome_fica(self):
		# Produtor que manda carga de uma fazenda sua para outra: o mesmo dono dos dois lados.
		conferido = self.igual_ao_remetente("destinatario", "Fazenda Boa Vista", "FAZENDA BOA VISTA")
		self.assertEqual((conferido["destinatario"]["documento"], conferido["nao_lidos"]), (CNPJ, []))

	def test_transportador_igual_ao_remetente_e_o_caminhao_proprio_e_fica(self):
		conferido = self.igual_ao_remetente("transportador")
		self.assertEqual((conferido["transportador"]["documento"], conferido["nao_lidos"]), (CNPJ, []))

	def test_nome_com_o_documento_da_celula_vizinha_ou_igual_a_um_rotulo_fica_vazio(self):
		for ruim in ("MARIA APARECIDA DOS SANTOS 390.533.447-05", "ARMAZEM 11.222.333/0001-81", "ENDEREÇO BAIRRO / DISTRITO"):
			with self.subTest(ruim=ruim):
				lido = {"chave": None, "remetente": {}, "destinatario": {"nome": ruim}, "transportador": {}}
				conferido = danfe.conferir_leitura_da_foto(lido)
				self.assertEqual((conferido["destinatario"]["nome"], conferido["nao_lidos"]), (None, ["destinatario.nome"]))
		bom = danfe.conferir_leitura_da_foto({"chave": None, "remetente": {}, "destinatario": {"nome": "MARIA APARECIDA DOS SANTOS"}, "transportador": {}})
		self.assertEqual(bom["destinatario"]["nome"], "MARIA APARECIDA DOS SANTOS")

	def test_sem_chave_nada_muda(self):
		lido = danfe.conferir_leitura_da_foto({"chave": None, "remetente": {}, "destinatario": {}, "transportador": {}}, CNPJ)
		self.assertEqual((lido["chave"], lido["nao_lidos"]), (None, []))

	def test_a_chave_deslocada_de_uma_posicao_do_conjunto_d_nao_passa(self):
		# Lida nos dois motores na foto k-amassada: um "0" a mais no começo e o último algarismo perdido.
		certa = "35261299000111000165550010000031411876543217"
		deslocada = "0" + certa[:43]
		self.assertIsNone(conferir(deslocada, None)["chave"])


def linha(texto, x0, top, altura, largura=None):
	return {"text": texto, "x0": x0, "x1": x0 + (largura or 8 * len(texto)), "top": top, "bottom": top + altura}


def quadro(*nome, endereco=("AVENIDA DAS INDUSTRIAS, 500", "SAO PAULO - SP"), margem=None):
	"""A faixa do emitente de uma DANFE: o nome em letra de 14, o endereço de 8, "DANFE" à direita e a natureza abaixo."""
	linhas = [[linha("DANFE", 300, 20, 14)]]
	topo = 20
	for texto in nome:
		linhas.append([linha(texto, margem if margem is not None else 40, topo, 14)])
		topo += 15
	for texto in endereco:
		linhas.append([linha(texto, 60, topo + 8, 8)])
		topo += 10
	linhas.append([linha("NATUREZA DA OPERAÇÃO", 10, topo + 10, 6)])
	return linhas


class TestNomeDoEmitente(unittest.TestCase):
	def test_nome_de_uma_duas_e_tres_linhas_com_o_endereco_logo_abaixo(self):
		cases = (
			("ZE DA ROCA AGRICOLA ME",),
			("INDUSTRIA E COMERCIO DE", "PRODUTOS ALIMENTICIOS LTDA"),
			("INDUSTRIA E COMERCIO DE", "PRODUTOS ALIMENTICIOS SAO", "FRANCISCO DE ASSIS LTDA"),
		)
		for nome in cases:
			with self.subTest(linhas=len(nome)):
				self.assertEqual(danfe._emitente_nas_linhas_do_celular(quadro(*nome)), " ".join(nome))

	def test_nome_centralizado_tambem_junta(self):
		linhas = [[linha("DANFE", 300, 20, 14)], [linha("COMERCIAL AGRICOLA", 80, 20, 14)], [linha("DO NORTE LTDA", 100, 35, 14)]]
		linhas.append([linha("NATUREZA DA OPERAÇÃO", 10, 80, 6)])
		self.assertEqual(danfe._emitente_nas_linhas_do_celular(linhas), "COMERCIAL AGRICOLA DO NORTE LTDA")

	def test_continuacao_colada_sem_margem_nem_centro_deixa_o_nome_vazio(self):
		linhas = quadro("COMERCIAL AGRICOLA DO NORTE")
		linhas.insert(2, [linha("LTDA FILIAL DOIS", 150, 35, 14)])  # parecida e colada, mas em outro lugar
		self.assertIsNone(danfe._emitente_nas_linhas_do_celular(linhas))

	def test_quatro_linhas_do_mesmo_tamanho_nao_se_sabe_onde_acaba(self):
		self.assertIsNone(danfe._emitente_nas_linhas_do_celular(quadro("AAAA AAAA", "BBBB BBBB", "CCCC CCCC", "DDDD DDDD")))

	def test_canhoto_acima_da_fileira_de_recebimento_nao_vira_nome(self):
		linhas = quadro("ZE DA ROCA AGRICOLA ME")
		linhas.insert(0, [linha("BELO HORIZONTE - MG, CNPJ: 21.131.141/0001", 1, 2, 30)])  # letra miúda lida alta demais
		linhas.insert(1, [linha("DATA DE RECEBIMENTO", 1, 15, 6)])
		self.assertEqual(danfe._emitente_nas_linhas_do_celular(linhas), "ZE DA ROCA AGRICOLA ME")

	def test_sem_texto_no_quadro_nao_acha_nome(self):
		self.assertIsNone(danfe._emitente_nas_linhas_do_celular([[linha("DANFE", 300, 20, 14)]]))


class TestProdutoPelasPassadas(unittest.TestCase):
	def paginas(self, confianca):
		return [{"linhas": [{"texto": "P003:ARROZ TIPO 3 SACO 50KG [NCM 10063021]", "confianca": confianca}, {"texto": "OUTRA", "confianca": 1}]}]

	def test_passadas_que_discordam_esvaziam_o_produto(self):
		lido = danfe.conferir_produto_pelas_passadas({"produto": "ARROZ TIPO 3 SACO 50KG", "nao_lidos": []}, self.paginas(0))
		self.assertEqual((lido["produto"], lido["nao_lidos"]), (None, ["produto"]))

	def test_passadas_que_concordam_deixam_o_produto(self):
		lido = danfe.conferir_produto_pelas_passadas({"produto": "ARROZ TIPO 3 SACO 50KG", "nao_lidos": []}, self.paginas(0.9))
		self.assertEqual((lido["produto"], lido["nao_lidos"]), ("ARROZ TIPO 3 SACO 50KG", []))

	def test_o_aparelho_deixa_vazio_o_que_ainda_erra_mais_que_o_servidor(self):
		lido = danfe.conferir_leitura_do_aparelho({"produto": "ARROZ TIPO 3 SACO 50KG", "nao_lidos": []}, self.paginas(1))
		self.assertEqual((lido["produto"], lido["nao_lidos"]), (None, ["produto"]))

	def test_no_android_tambem_os_nomes_o_peso_e_o_documento_do_destinatario(self):
		def lido():
			pessoa = {"nome": "ARMAZEM GRAOS", "documento": "11222333000181"}
			return {"remetente": {**pessoa}, "destinatario": {**pessoa}, "peso": 512.5, "valor_carga": 3060.0, "nao_lidos": []}

		android = danfe.conferir_leitura_do_aparelho(lido(), self.paginas(1), android=True)
		self.assertEqual(android["remetente"], {"nome": None, "documento": "11222333000181"})
		self.assertEqual(android["destinatario"], {"nome": None, "documento": None})
		self.assertEqual((android["peso"], android["valor_carga"]), (None, 3060.0))
		self.assertEqual(android["nao_lidos"], ["remetente.nome", "destinatario.nome", "destinatario.documento", "peso"])
		self.assertEqual(danfe.conferir_leitura_do_aparelho(lido(), self.paginas(1)), lido())  # no iPhone eles ficam


class TestConferenciaDaFoto(unittest.TestCase):
	def lido(self, **campos):
		return {
			"remetente": {"nome": "A", "documento": "11222333000181"},
			"destinatario": {"nome": "B", "documento": "52998224725"},
			"transportador": {},
			"produto": "ARROZ TIPO 3 SACO 50KG",
			"ncm": "10063021",
			**campos,
		}

	def test_leitura_certa_passa_inteira(self):
		lido = self.lido()
		conferido = danfe.conferir_leitura_da_foto(dict(lido))
		self.assertEqual(conferido, {**lido, "nao_lidos": []})

	def test_documento_com_digito_que_nao_fecha_fica_vazio_e_marcado(self):
		conferido = danfe.conferir_leitura_da_foto(
			self.lido(destinatario={"nome": "B", "documento": "5299822472"}, transportador={"documento": "99888777000167"})
		)
		self.assertIsNone(conferido["destinatario"]["documento"])
		self.assertEqual(conferido["destinatario"]["nome"], "B")  # o resto do quadro fica
		self.assertIsNone(conferido["transportador"]["documento"])
		self.assertEqual(conferido["remetente"]["documento"], "11222333000181")
		self.assertEqual(conferido["nao_lidos"], ["destinatario.documento", "transportador.documento"])

	def test_cnpj_alfanumerico_certo_passa(self):
		conferido = danfe.conferir_leitura_da_foto(self.lido(remetente={"documento": "12ABC34501DE35"}))
		self.assertEqual(conferido["remetente"]["documento"], "12ABC34501DE35")

	def test_descricao_emendada_na_coluna_vizinha_ou_no_item_seguinte_esvazia_o_produto(self):
		for emendada in (
			"ARROZ TIPO 3 SACO 50KG CSOSN 0102 10,0000",
			"ARROZ TIPO 2 SACO 50KG P003:ARROZ TIPO 3 SACO 50KG",
			"ARROZ CFOP 6102 SC",
			"QUEIJO MUSSARELA PECA 4KG 04061010 0102 6102 SC",
			"QUEIJO MUSSARELA PECA 4KG 10,0000 102,0000",
			"QUEIJO MUSSARELA PECA 4KG CX 10UN QUEIJO MUSSARELA PECA 4KG CX 10UN",
		):
			with self.subTest(emendada=emendada):
				conferido = danfe.conferir_leitura_da_foto(self.lido(produto=emendada))
				self.assertEqual((conferido["produto"], conferido["ncm"]), (None, "10063021"))
				self.assertEqual(conferido["nao_lidos"], ["produto"])

	def test_descricao_comum_nao_e_apagada(self):
		for comum in ("REFRIGERANTE COLA PET 2L CX 6UN", "SUCO DE UVA 1,5L", "OLEO 900ML CX 20UN", "MILHO EM GRAOS SACO 60KG"):
			with self.subTest(comum=comum):
				self.assertEqual(danfe.conferir_leitura_da_foto(self.lido(produto=comum))["produto"], comum)
