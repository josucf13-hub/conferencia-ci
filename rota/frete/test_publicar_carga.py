"""Publicar Carga e ver no Mural (#93), como a pessoa logada e como a equipe no Desk.

MariaDB de verdade, o simulador da rota de caminhão e o e-mail simulado. Os coeficientes dos testes são FICTÍCIOS
(a tabela marcada "fictícia"), menos no teste da Portaria SUROC 22/2026, que usa os valores oficiais do seed.
Fictícia: Carga Geral, CCD 5,0000 e CC R$ 500,00 com 3 eixos. A rota Goiânia (74000-000) a São Paulo (01000-000) mede
780 km no simulador, então o piso fictício é 780 x 5 + 500 = R$ 4.400,00.
"""

import re
from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate

from rota.frete import carga, piso, trajeto
from rota.frete.test_entrar_no_frete import NoFrete
from rota.nucleo import adaptadores

TABELAS = ("Coeficiente do Piso", "Tabela do Piso")
FICTICIA = [  # tipo, eixos, CCD, CC: tudo inventado para o teste
	("Carga Geral", 2, 4.0, 400.0), ("Carga Geral", 3, 5.0, 500.0), ("Carga Geral", 5, 7.0, 700.0),
]  # fmt: skip
PISO = 4400.0


def em(dias, hora="08:00"):
	return f"{add_days(getdate(), dias)} {hora}"


class ComCarga(NoFrete):
	"""O Frete ligado, a tabela fictícia do piso e a Empresa (Gestor) que publica."""

	def setUp(self):
		super().setUp()
		self.limpar_pisos()
		self.tabela_ficticia(vigencia=add_days(getdate(), -30))
		adaptadores.escolher_resposta("rota_de_caminhao", "Rota encontrada")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login das próximas pessoas é uma requisição de verdade, e esperaria esta transação
		self.empresa = self.gestor()

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for doctype in ("Parada da Carga", "Entrega da Carga", "Nota da Viagem", "Carga"):
			frappe.db.delete(doctype)
		frappe.db.delete("E-mail Simulado", {"assunto": ["like", "Sua Carga%"]})
		self.limpar_pisos()
		adaptadores.escolher_resposta("rota_de_caminhao", "Rota encontrada")
		super().tearDown()

	def limpar_pisos(self):
		for doctype in TABELAS:
			frappe.db.delete(doctype)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def tabela_ficticia(self, vigencia=None, aumento=0.0, fonte="Tabela de teste FICTÍCIA"):
		"""Uma Tabela do Piso inventada; `aumento` soma ao CCD de todas as linhas."""
		doc = frappe.get_doc({
			"doctype": "Tabela do Piso", "vigencia_inicio": vigencia or getdate(), "fonte": fonte, "ficticia": 1,
			"coeficientes": [{"tipo_carga": t, "eixos": e, "ccd": ccd + aumento, "cc": cc} for t, e, ccd, cc in FICTICIA],
		}).insert()  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		if any(c.args and c.args[0] is carga.recalcular_pisos for c in self.enfileirar.call_args_list):  # o worker, que aqui não roda
			carga.recalcular_pisos()
		return doc

	def paradas(self, **coleta):
		return [
			{
				"tipo": "Coleta", "cep": "74000-000", "municipio": "Goiânia", "uf": "GO", "endereco": "Rua Fictícia, 10",
				"latitude": -16.68, "longitude": -49.26,  # o ponto que a Empresa confirmou (#94b)
				"janela_inicio": em(1), "janela_fim": em(2), "tem_internet": 1, **coleta,
			},
			{
				"tipo": "Entrega", "cep": "01000-000", "municipio": "São Paulo", "uf": "SP", "endereco": "Av. Fictícia, 20",
				"latitude": -23.55, "longitude": -46.63,
				"janela_inicio": em(3), "janela_fim": em(4), "tem_internet": 0,
			},
		]  # fmt: skip

	def noutra_semana(self, n=1):
		"""As mesmas Paradas, `n` semanas depois: cabem na agenda de quem já fechou as de sempre (#96)."""
		dias = {"Coleta": (1, 2), "Entrega": (3, 4)}
		return [{**p, "janela_inicio": em(dias[p["tipo"]][0] + 7 * n), "janela_fim": em(dias[p["tipo"]][1] + 7 * n)} for p in self.paradas()]

	def dados(self, **mudancas):
		return {
			"paradas": self.paradas(), "tipo_carga": "Carga Geral", "eixos": 3, "veiculo_exigido": "Carreta 3 eixos",
			"produto": "Arroz em sacas", "ncm": "1006.30.21", "peso_kg": 25000, "valor": PISO, "quem_paga": "Remetente",
			"forma_de_pagamento": "PIX", "prazo_dias_uteis": 10, "adiantamento": 1800, "modalidade": "Candidatura", "volta_vazia": "Não", **mudancas,
		}  # fmt: skip

	def publicar(self, ator=None, **mudancas):
		return self.como(ator or self.empresa, carga.publicar, **self.dados(**mudancas))

	def no_mural(self, ator=None, **filtros):
		return self.como(ator or self.eu, carga.mural, **filtros)

	def nomes_no_mural(self, ator=None, **filtros):
		return [c["name"] for c in self.no_mural(ator, **filtros)]

	def avisos(self):
		return frappe.get_all("E-mail Simulado", {"assunto": ["like", "Sua Carga%"]}, ["destino", "texto"])


class TestPublicar(ComCarga):
	def test_o_mural_vem_de_50_em_50_e_o_nome_das_empresas_numa_consulta_so(self):
		modelo = self.publicar()["name"]
		campos = "empresa, modalidade, situacao, municipio_origem, uf_origem, municipio_destino, uf_destino, coleta_fim, valor"
		frappe.db.sql(
			f"insert into `tabCarga` (name, creation, modified, coleta_inicio, {campos}) "
			f"select concat('zz-', seq), now(), now(), coleta_inicio + interval seq minute, {campos} from `tabCarga`, seq_1_to_60 where name = %s", modelo,
		)  # fmt: skip
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as consultas:
			primeiras = self.nomes_no_mural()
		self.assertEqual(primeiras, [modelo, *(f"zz-{n}" for n in range(1, 50))])  # a coleta mais próxima primeiro
		self.assertLessEqual(sum("`tabEmpresa`" in str(c.args[0]) and "razao_social" in str(c.args[0]) for c in consultas.call_args_list), 1)
		self.assertEqual(self.nomes_no_mural(limite=1), [modelo])
		self.assertEqual(len(self.no_mural(limite=100)), 61)
		self.assertEqual({c["empresa_nome"] for c in self.no_mural()}, {frappe.db.get_value("Empresa", self.no_mural(limite=1)[0]["empresa"], "razao_social")})
		for ruim in (0, -5):
			self.assertEqual(len(self.no_mural(limite=ruim)), 50)

	def test_a_empresa_publica_e_o_caminhoneiro_ve_no_mural_com_rota_valor_veiculo_e_janela(self):
		minha = self.publicar()
		self.assertEqual((minha["situacao"], minha["piso"], minha["distancia_km"]), ("Publicada", PISO, 780.0))
		self.assertEqual(minha["distancia_fonte"], "Rota de caminhão")

		# O Caminhoneiro ainda nem está apto a trabalhar (sem RNTRC, CNH): o Mural é de todos.
		[no_mural] = self.no_mural()
		self.assertEqual(no_mural["name"], minha["name"])
		self.assertEqual((no_mural["origem"], no_mural["destino"]), ("Goiânia/GO", "São Paulo/SP"))
		self.assertEqual(no_mural["valor_anuncio"], "R$ 4.400,00, mais IBS e CBS, se houver")
		self.assertEqual((no_mural["veiculo_exigido"], no_mural["eixos"], no_mural["tipo_carga"]), ("Carreta 3 eixos", 3, "Carga Geral"))
		self.assertEqual(str(no_mural["coleta_inicio"]), f"{em(1)}:00")
		self.assertEqual(str(no_mural["coleta_fim"]), f"{em(2)}:00")

		# A Empresa e o Caminhoneiro veem o mesmo detalhe: Paradas em ordem, janela, CEP, internet, pagamento e o piso.
		for ator in (self.eu, self.empresa):
			detalhe = self.como(ator, carga.ler, minha["name"])
			self.assertEqual([(p["ordem"], p["tipo"], p["cep"], p["tem_internet"]) for p in detalhe["paradas"]], [(1, "Coleta", "74000000", 1), (2, "Entrega", "01000000", 0)])
			self.assertEqual(
				(detalhe["ncm"], detalhe["peso_kg"], detalhe["quem_paga"], detalhe["adiantamento"], detalhe["forma_de_pagamento"], detalhe["prazo_dias_uteis"]),
				("10063021", 25000, "Remetente", 1800, "PIX", 10),
			)
			self.assertEqual(detalhe["tabela_do_piso"]["fonte"], "Tabela de teste FICTÍCIA")
		self.assertEqual([c["name"] for c in self.como(self.empresa, carga.minhas)], [minha["name"]])

	def test_o_mesmo_envio_repetido_devolve_a_carga_que_ja_nasceu(self):
		primeira = self.publicar(id_local="envio-1")
		self.assertEqual(self.publicar(id_local="envio-1")["name"], primeira["name"])
		self.assertEqual(frappe.db.count("Carga"), 1)
		self.assertNotEqual(self.publicar(id_local="envio-2")["name"], primeira["name"])
		self.publicar()  # o app antigo não manda o código, e duas sem código não se confundem
		self.publicar()
		self.assertEqual(frappe.db.count("Carga"), 4)

	def test_publicar_abaixo_do_piso_nao_passa_e_mostra_o_valor_certo(self):
		with self.assertRaisesRegex(frappe.ValidationError, r"R\$ 4\.399,99 está abaixo do piso.*R\$ 4\.400,00 \(780 km x R\$ 5,0000 por km \+ R\$ 500,00\)"):
			self.publicar(valor=4399.99)
		self.assertEqual(frappe.db.count("Carga"), 0)
		self.assertEqual(self.nomes_no_mural(), [])
		self.assertEqual(self.publicar(valor=PISO)["situacao"], "Publicada")  # no piso passa

	def test_a_distancia_vem_do_adaptador_de_rota(self):
		for resposta, texto in (("Sem rota", "Não achamos uma rota de caminhão"), ("Servidor de rota fora do ar", "fora do ar")):
			adaptadores.escolher_resposta("rota_de_caminhao", resposta)
			with self.assertRaisesRegex(frappe.ValidationError, texto):
				self.publicar()
		self.assertEqual(frappe.db.count("Carga"), 0)
		# Um CEP mais perto, uma rota mais curta e um piso menor: 74000-000 a 75000-000 = 50 + 10 km.
		curta = self.paradas()
		curta[1]["cep"] = "75000-000"
		calculo = self.como(self.empresa, carga.calcular_piso, curta, "Carga Geral", 3)
		self.assertEqual((calculo["distancia_km"], calculo["piso"]), (60.0, 800.0))
		self.assertEqual(calculo["distancia_fonte"], trajeto.Simulado.nome)

	def test_a_tabela_oficial_da_portaria_22_calcula_a_conta_da_pesquisa(self):
		self.limpar_pisos()
		tabela = piso.carregar_ato(piso.PORTARIA_22)
		self.assertEqual(frappe.db.get_value("Tabela do Piso", tabela.name, "ficticia"), 0)
		self.assertEqual(piso.calcular("Granel sólido", 2, 500.0).piso, 2513.39)  # 500 x 4,1056 + 460,59
		self.assertEqual(piso.calcular("Granel sólido", 5, 500.0).piso, 4092.23)  # 500 x 6,8548 + 664,83
		self.assertEqual(piso.calcular("Granel sólido", 8, 500.0).piso, piso.calcular("Granel sólido", 7, 500.0).piso)  # eixos sem coluna
		self.assertEqual(piso.calcular("Granel sólido", 10, 500.0).piso, piso.calcular("Granel sólido", 9, 500.0).piso)
		self.assertEqual(piso.pendencias(), [])
		# Pela API: 10000-000 a 55000-000 são 500 km no simulador.
		longa = self.paradas()
		longa[0]["cep"], longa[1]["cep"] = "10000-000", "55000-000"
		with self.assertRaisesRegex(frappe.ValidationError, r"R\$ 2\.513,39"):
			self.publicar(paradas=longa, tipo_carga="Granel sólido", eixos=2, valor=2513.38)
		self.assertEqual(self.publicar(paradas=longa, tipo_carga="Granel sólido", eixos=2, valor=2513.39)["piso"], 2513.39)

	def test_a_tabela_da_resolucao_6097_so_vale_a_partir_do_dia_que_a_equipe_confirma(self):
		def no_dia(dia):
			return [piso.calcular("Carga Geral", 6, km, piso.vigente(dia)).piso for km in (900, 100)]

		antiga, nova = [7453.16, 1425.40], [7378.35, 1424.43]  # km x 7,5347 + 671,93 e km x 7,4424 + 680,19
		self.limpar_pisos()
		piso.carregar_oficiais()
		piso.carregar_oficiais()  # rodar de novo não repete tabela
		self.assertEqual(frappe.db.count("Tabela do Piso"), 2)
		self.assertEqual(frappe.db.count("Coeficiente do Piso"), 2 * 78)
		self.assertEqual((no_dia("2027-01-06"), no_dia("2027-01-07")), (antiga, nova))
		# A equipe corrige o dia no Desk, e carregar de novo respeita o que ela pôs.
		resolucao = frappe.get_doc("Tabela do Piso", {"fonte": ["like", "%6.097%"]})
		resolucao.vigencia_inicio = "2027-01-06"
		resolucao.save()
		piso.carregar_oficiais()
		self.assertEqual(frappe.db.count("Tabela do Piso"), 2)
		self.assertEqual((no_dia("2027-01-05"), no_dia("2027-01-06")), (antiga, nova))

	def test_sem_tabela_ou_com_tabela_ficticia_falta_para_producao(self):
		self.assertEqual(len(piso.pendencias()), 1)  # a do teste é fictícia
		self.limpar_pisos()
		self.assertEqual(len(piso.pendencias()), 1)
		with self.assertRaisesRegex(frappe.ValidationError, "Ainda não há tabela do piso"):
			self.publicar()
		self.assertEqual(self.nomes_no_mural(), [])

	def test_eixos_sem_coluna_usam_a_inferior_e_depois_a_superior(self):
		self.assertEqual(self.como(self.empresa, carga.calcular_piso, self.paradas(), "Carga Geral", 4)["piso"], PISO)  # 3 eixos
		self.assertEqual(self.como(self.empresa, carga.calcular_piso, self.paradas(), "Carga Geral", 9)["piso"], 780 * 7 + 700)  # 5 eixos

	def test_quitacao_so_em_ate_30_dias_uteis(self):
		with self.assertRaisesRegex(frappe.ValidationError, r"até 30 dias úteis \(Lei 13\.703, art\. 7º, § 12\)"):
			self.publicar(prazo_dias_uteis=31)
		self.assertEqual(self.publicar(prazo_dias_uteis=30)["prazo_dias_uteis"], 30)
		self.assertEqual(self.publicar(prazo_dias_uteis=0)["prazo_dias_uteis"], 0)  # à vista

	def test_carga_perigosa_e_recusada_com_explicacao(self):
		for tipo in ("Perigosa (carga geral)", "Perigosa (granel líquido)"):
			with self.assertRaisesRegex(frappe.ValidationError, "Carga perigosa ainda não é atendida pelo app.*não foi publicada"):
				self.publicar(tipo_carga=tipo)
			with self.assertRaisesRegex(frappe.ValidationError, "Carga perigosa ainda não é atendida"):
				self.como(self.empresa, carga.calcular_piso, self.paradas(), tipo, 3)
		self.assertEqual(frappe.db.count("Carga"), 0)

	def test_o_que_a_carga_pede_e_conferido(self):
		coleta_passada = self.paradas(janela_inicio=em(-2), janela_fim=em(-1))
		entrega_antes = self.paradas()
		entrega_antes[1].update(janela_inicio=em(-5), janela_fim=em(-4))
		so_coleta = self.paradas()[:1]
		invertidas = list(reversed(self.paradas()))
		for erro, mudanca in (
			("uma coleta e, depois, uma entrega", {"paradas": so_coleta}),
			("uma coleta e, depois, uma entrega", {"paradas": invertidas}),
			("CEP da coleta inválido", {"paradas": self.paradas(cep="740")}),
			("Escolha a UF da coleta", {"paradas": self.paradas(uf="XX")}),
			("município e o endereço da coleta", {"paradas": self.paradas(endereco=" ")}),
			("Informe a janela da coleta", {"paradas": self.paradas(janela_fim=em(1, "07:00"))}),
			("janela da coleta já passou", {"paradas": coleta_passada}),
			("janela da entrega precisa terminar depois", {"paradas": entrega_antes}),
			("NCM inválido", {"ncm": "1006"}),
			("Informe o peso", {"peso_kg": 0}),
			("Informe o valor", {"valor": 0}),
			("adiantamento não pode ser maior", {"adiantamento": PISO + 1}),
			("adiantamento não pode ser negativo", {"adiantamento": -500}),
			("Informe o produto", {"produto": " "}),
			("Informe o veículo exigido", {"veiculo_exigido": ""}),
			("Escolha quem paga o frete", {"quem_paga": "Vizinho"}),
			("Escolha a modalidade", {"modalidade": "Leilão"}),
			("Escolha o tipo de carga", {"tipo_carga": "Mudança"}),
			("de 2 a 9 eixos", {"eixos": 1}),
		):  # fmt: skip
			with self.subTest(erro), self.assertRaisesRegex(frappe.ValidationError, erro):
				self.publicar(**mudanca)
		self.assertEqual(frappe.db.count("Carga"), 0)

	def test_seguro_proprio_so_guarda_a_apolice_quando_marcado(self):
		com = self.publicar(seguro_proprio=1, seguro_apolice=" AP-123 ")
		sem = self.publicar(seguro_proprio=0, seguro_apolice="AP-999")
		self.assertEqual((com["seguro_proprio"], com["seguro_apolice"]), (1, "AP-123"))
		self.assertEqual((sem["seguro_proprio"], sem["seguro_apolice"]), (0, None))

	def test_o_operador_da_empresa_tambem_publica(self):
		operador = self.convidado(self.empresa)
		self.assertEqual(self.publicar(operador)["empresa"], self.empresa.empresa)

	def test_o_caminhoneiro_nao_publica_nem_muda_valor(self):
		minha = self.publicar()
		for acao, args in ((carga.publicar, self.dados()), (carga.calcular_piso, {"paradas": self.paradas(), "tipo_carga": "Carga Geral", "eixos": 3}), (carga.mudar_valor, {"carga": minha["name"], "valor": 9000}), (carga.minhas, {})):
			with self.assertRaisesRegex(frappe.PermissionError, "Só uma Empresa"):
				self.como(self.eu, acao, **args)


class TestMural(ComCarga):
	def test_filtros_do_mural(self):
		goiania_sp = self.publicar()["name"]
		outra = self.paradas()
		outra[0].update(cep="30000-000", municipio="Belo Horizonte", uf="MG")
		outra[1].update(cep="80000-000", municipio="Curitiba", uf="PR")
		belo_curitiba = self.publicar(paradas=outra, eixos=5, valor=900000)["name"]  # 5 eixos, valor alto
		self.assertEqual(set(self.nomes_no_mural()), {goiania_sp, belo_curitiba})
		for filtros, esperado in (
			({"uf_origem": "GO"}, [goiania_sp]),
			({"uf_destino": "PR"}, [belo_curitiba]),
			({"uf_origem": "MG", "uf_destino": "SP"}, []),
			({"eixos": 5}, [belo_curitiba]),
			({"tipo_carga": "Carga Geral", "eixos": 3}, [goiania_sp]),
			({"tipo_carga": "Neogranel"}, []),
			({"valor_minimo": 5000}, [belo_curitiba]),
			({"valor_minimo": 4400}, [goiania_sp, belo_curitiba]),
		):
			with self.subTest(filtros):
				self.assertCountEqual(self.nomes_no_mural(**filtros), esperado)

	def test_convite_e_pausada_nao_aparecem_no_mural(self):
		convite = self.publicar(modalidade="Convite")["name"]
		aceite = self.publicar(modalidade="Aceite imediato")["name"]
		pausada = self.publicar()["name"]
		self.tabela_ficticia(aumento=0.5)  # o piso passa a 4.790 e as duas de 4.400 pausam
		self.como(self.empresa, carga.mudar_valor, aceite, 5000)
		self.assertEqual(self.nomes_no_mural(), [aceite])
		self.assertEqual(frappe.db.get_value("Carga", pausada, "situacao"), "Pausada")
		self.assertEqual(frappe.db.get_value("Carga", convite, "situacao"), "Pausada")
		self.assertEqual(frappe.db.get_value("Carga", aceite, "situacao"), "Publicada")

	def test_o_mural_so_responde_com_o_frete_ligado_e_com_cadastro(self):
		self.publicar()
		self.configurar(frete_ligado=0)
		for ator in (self.eu, self.empresa):
			with self.assertRaisesRegex(frappe.PermissionError, "O Frete ainda não está aberto"):
				self.como(ator, carga.mural)
		self.configurar(frete_ligado=1)
		sem_cadastro = self.logado()
		with self.assertRaisesRegex(frappe.PermissionError, "cadastro"):
			self.como(sem_cadastro, carga.mural)

	def test_carga_com_a_janela_da_coleta_vencida_sai_do_mural(self):
		minha = self.publicar()["name"]
		longe = self.paradas(janela_inicio=em(20), janela_fim=em(21))
		longe[1].update(janela_inicio=em(22), janela_fim=em(23))
		duradoura = self.publicar(paradas=longe)["name"]
		self.assertCountEqual(self.nomes_no_mural(), [minha, duradoura])

		with self.freeze_time(f"{add_days(getdate(), 2)} 12:00:00"):  # a janela da coleta acabou às 08:00
			self.assertEqual(self.nomes_no_mural(), [duradoura])  # nem espera o job
			carga.vencer()
			self.assertEqual(frappe.db.get_value("Carga", minha, "situacao"), "Vencida")
			self.assertEqual(frappe.db.get_value("Carga", duradoura, "situacao"), "Publicada")
			self.assertEqual({c["name"]: c["situacao"] for c in self.como(self.empresa, carga.minhas)}, {minha: "Vencida", duradoura: "Publicada"})
			with self.assertRaisesRegex(frappe.ValidationError, "Só dá para mudar o valor de uma Carga publicada ou pausada"):
				self.como(self.empresa, carga.mudar_valor, minha, 9000)


class TestTabelaNova(ComCarga):
	def test_tabela_nova_pausa_a_carga_que_ficou_abaixo_e_avisa_com_o_valor_certo(self):
		abaixo = self.publicar()["name"]  # no piso de 4.400
		folgada = self.publicar(valor=6000)["name"]
		self.assertCountEqual(self.nomes_no_mural(), [abaixo, folgada])

		# A equipe cadastra a tabela nova no Desk: CCD 0,50 maior, piso 780 x 5,50 + 500 = 4.790.
		nova = self.tabela_ficticia(aumento=0.5, fonte="Tabela NOVA de teste FICTÍCIA")

		pausada = frappe.get_doc("Carga", abaixo)
		self.assertEqual((pausada.situacao, pausada.piso, pausada.tabela_do_piso), ("Pausada", 4790.0, nova.name))
		self.assertIn("passou a ser R$ 4.790,00", pausada.motivo_da_pausa)
		self.assertIn("valor anunciado é R$ 4.400,00", pausada.motivo_da_pausa)
		self.assertEqual(frappe.db.get_value("Carga", folgada, "situacao"), "Publicada")  # acima do piso novo: só o piso muda
		self.assertEqual(frappe.db.get_value("Carga", folgada, "piso"), 4790.0)
		self.assertEqual(self.nomes_no_mural(), [folgada])

		# Quem publicou é avisado com o valor certo, uma vez.
		[aviso] = self.avisos()
		self.assertEqual(aviso["destino"], self.empresa.email)
		self.assertIn(abaixo, aviso["texto"])
		self.assertIn("R$ 4.790,00", aviso["texto"])
		self.assertIn("Goiânia/GO para São Paulo/SP", aviso["texto"])
		carga.recalcular_pisos()  # nada mudou: nem pausa de novo nem aviso repetido
		self.assertEqual(len(self.avisos()), 1)

		# A Empresa vê a pausa e o valor certo; abaixo dele não volta, no piso novo volta ao Mural.
		[minha] = [c for c in self.como(self.empresa, carga.minhas) if c["name"] == abaixo]
		self.assertEqual((minha["situacao"], minha["piso"]), ("Pausada", 4790.0))
		with self.assertRaisesRegex(frappe.ValidationError, r"R\$ 4\.700,00 está abaixo do piso.*R\$ 4\.790,00"):
			self.como(self.empresa, carga.mudar_valor, abaixo, 4700)
		volta = self.como(self.empresa, carga.mudar_valor, abaixo, 4790)
		self.assertEqual((volta["situacao"], volta["motivo_da_pausa"], volta["valor"]), ("Publicada", None, 4790.0))
		self.assertCountEqual(self.nomes_no_mural(), [abaixo, folgada])

	def test_tabela_que_so_comeca_amanha_nao_muda_nada_hoje_e_pausa_quando_comecar(self):
		minha = self.publicar()["name"]
		amanha = add_days(getdate(), 1)
		self.tabela_ficticia(vigencia=amanha, aumento=0.5)
		self.assertEqual(frappe.db.get_value("Carga", minha, "situacao"), "Publicada")
		self.assertEqual(frappe.db.get_value("Carga", minha, "piso"), PISO)
		with self.freeze_time(f"{amanha} 00:30:00"):  # o job diário da madrugada
			carga.recalcular_pisos()
		self.assertEqual(frappe.db.get_value("Carga", minha, ["situacao", "piso"]), ("Pausada", 4790.0))

	def test_a_pausada_pelo_piso_diz_o_valor_da_tabela_de_agora(self):
		minha = self.publicar()["name"]
		self.tabela_ficticia(aumento=0.5)
		self.tabela_ficticia(aumento=1.0)  # 780 x 6 + 500 = 5.180
		texto = frappe.db.get_value("Carga", minha, "motivo_da_pausa")
		self.assertIn("R$ 5.180,00", texto)
		self.assertNotIn("R$ 4.790,00", texto)

	def test_tabela_que_baixa_o_piso_so_atualiza_o_piso_e_nao_tira_ninguem_do_mural(self):
		minha = self.publicar()["name"]
		self.tabela_ficticia(aumento=-1.0)  # 780 x 4 + 500 = 3.620
		self.assertEqual(frappe.db.get_value("Carga", minha, ["situacao", "piso"]), ("Publicada", 3620.0))
		self.assertEqual(self.avisos(), [])

	def test_tabela_que_nao_cobre_o_tipo_deixa_o_piso_de_antes(self):
		minha = self.publicar()["name"]
		frappe.get_doc({
			"doctype": "Tabela do Piso", "vigencia_inicio": getdate(), "fonte": "Só granel FICTÍCIA", "ficticia": 1,
			"coeficientes": [{"tipo_carga": "Granel sólido", "eixos": 3, "ccd": 5.0, "cc": 500.0}],
		}).insert()  # fmt: skip
		self.assertEqual(frappe.db.get_value("Carga", minha, ["situacao", "piso"]), ("Publicada", PISO))  # fica com o piso de antes


class TestIsolamento(ComCarga):
	def test_uma_empresa_nao_muda_nem_le_a_carga_pausada_da_outra(self):
		outra = self.gestor()
		minha = self.publicar()["name"]
		self.tabela_ficticia(aumento=0.5)  # pausa
		self.assertEqual(frappe.db.get_value("Carga", minha, "situacao"), "Pausada")
		with self.assertRaisesRegex(frappe.PermissionError, "outra Empresa"):
			self.como(outra, carga.mudar_valor, minha, 9000)
		for ator in (outra, self.eu):  # nem a outra Empresa nem o Caminhoneiro
			with self.assertRaises(frappe.PermissionError):
				self.como(ator, carga.ler, minha)
		self.assertEqual(self.como(outra, carga.minhas), [])
		self.assertEqual(self.como(self.empresa, carga.ler, minha)["situacao"], "Pausada")

	def test_a_carga_de_outra_empresa_responde_como_a_que_nao_existe(self):
		"""O nome da Carga é em sequência: a diferença entre as duas respostas diria quais existem."""
		outra, minha = self.gestor(), self.publicar(modalidade="Convite")["name"]
		nenhuma = f"{minha}9"
		self.assertFalse(frappe.db.exists("Carga", nenhuma))
		self.assertEqual(self.pela_api(self.empresa, "/api/method/rota.frete.carga.ler", {"carga": minha}).status_code, 200)
		for metodo, dados in (
			("carga.ler", {}), ("contratacao.condicoes", {}), ("pagamento.historico", {}), ("moderacao.denunciar", {"motivo": "Outro", "relato": "Relato fictício"}),
		):  # fmt: skip
			for quem, ator in (("outra Empresa", outra), ("Caminhoneiro", self.eu)):
				with self.subTest(metodo=metodo, quem=quem):
					respostas = []
					for nome in (minha, nenhuma):
						r = self.pela_api(ator, f"/api/method/rota.frete.{metodo}", {"carga": nome, **dados})
						textos = [str(r.json.get(c)).replace(nome, "<carga>") for c in ("exc_type", "exception", "_server_messages")]
						textos[2] = re.sub(r'(__frappe_exc_id\\*": *\\*")[0-9a-f]+', r"\1", textos[2])  # frappe.generate_hash(), sorteado a cada recusa
						respostas.append((r.status_code, *textos))
					self.assertEqual(*respostas)
					self.assertEqual(respostas[0][0], 403)

	def test_a_api_generica_so_entrega_o_mural_e_o_que_e_da_empresa(self):
		publicada = self.publicar()["name"]
		convite = self.publicar(modalidade="Convite")["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login da outra Empresa é uma requisição de verdade
		outra = self.gestor()
		lista = "/api/resource/Carga?limit=100&fields=" + '["name","valor","situacao"]'
		self.assertEqual({r["name"] for r in self.pela_api(self.eu, lista).json["data"]}, {publicada})
		self.assertEqual({r["name"] for r in self.pela_api(outra, lista).json["data"]}, {publicada})
		self.assertEqual({r["name"] for r in self.pela_api(self.empresa, lista).json["data"]}, {publicada, convite})
		self.assertEqual(self.pela_api(self.eu, f"/api/resource/Carga/{convite}").status_code, 403)
		self.assertEqual(self.pela_api(self.eu, f"/api/resource/Carga/{publicada}").status_code, 200)
		# As Paradas seguem a Carga: só as da publicada e as da própria Empresa.
		paradas = "/api/resource/Parada%20da%20Carga?parent=Carga&limit=100&fields=" + '["parent"]'
		self.assertEqual({r["parent"] for r in self.pela_api(self.eu, paradas).json["data"]}, {publicada})
		self.assertEqual({r["parent"] for r in self.pela_api(self.empresa, paradas).json["data"]}, {publicada, convite})

	def test_com_o_frete_desligado_a_api_generica_nao_entrega_nada(self):
		self.publicar()
		self.configurar(frete_ligado=0)
		for ator in (self.eu, self.empresa):
			self.assertEqual(self.pela_api(ator, "/api/resource/Carga").json["data"], [])

