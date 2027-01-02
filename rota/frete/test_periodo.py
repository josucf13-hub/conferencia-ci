"""O Contrato por período (#116), como a Empresa, o TAC e a Transportadora logados.

MariaDB de verdade e o piso fictício de test_publicar_carga: Goiânia a São Paulo, 780 km, R$ 4.400,00 com 3 eixos. A viagem
curta (CEP 74100-000) mede 51 km no simulador, com piso de 51 x 5 + 500 = R$ 755,00.
"""

import frappe
from frappe.utils import add_days, add_to_date, flt, getdate, now_datetime

from rota.frete import cancelamento, carga, ciot, contratacao, contratado, externo, periodo
from rota.frete.test_ciot import CIOT
from rota.frete.test_entrar_no_frete import DO_FRETE
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_repasse import ComRepasse
from rota.frete.test_varias_paradas import FINAL, ComVarias, duas_entregas, local, peso
from rota.nucleo import cadastro as cadastro_do_nucleo

CONTRATO = "Contrato por Periodo"
CURTA = {"cep": "74100-000", "municipio": "Aparecida de Goiânia", "uf": "GO"}
RESERVADO = "reservado para uma Empresa"
SEM_ELE = "Este Contratado não pode"
ATE_CAMPINAS = {"municipio_origem": "Goiânia", "uf_origem": "GO", "municipio_destino": "Campinas", "uf_destino": "SP"}


class ComPeriodo(ComRepasse):
	"""A Empresa do contrato (`empresa`), outra Empresa, o TAC (`eu`) e a Transportadora (`dona`), com 4 caminhões."""

	def setUp(self):
		super().setUp()
		self.outra = self.gestor()

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Parametros do Frete", "aviso_do_contrato", 3)
		for doctype in ("Rota do Contrato", CONTRATO):
			frappe.db.delete(doctype)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		super().tearDown()

	def propor(self, ator=None, para=None, **mudancas):
		dados = {
			"documento": para or self.eu.cpf, "inicio": str(getdate()), "fim": str(add_days(getdate(), 20)), "eixos": 3,
			"veiculo_exigido": "Truck 3 eixos", "preco_por": "Km", "valor_km": 6, "forma_de_pagamento": "PIX", "prazo_dias_uteis": 5,
			"adiantamento": 40, **mudancas,
		}  # fmt: skip
		x = self.como(ator or self.empresa, periodo.propor, **dados)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return x

	def ativo(self, ator=None, **mudancas):
		x = self.como(self.eu, periodo.aceitar, self.propor(ator, **mudancas)["name"])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return x

	def da_dona(self, caminhao=0, **mudancas):
		cnpj = frappe.db.get_value("Empresa", self.dona.empresa, "cnpj")
		x = self.como(self.dona, periodo.aceitar, self.propor(para=cnpj, **mudancas)["name"], self.frota()[caminhao])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return x

	def frota(self):
		return [v["name"] for v in self.como(self.dona, periodo.meus)["veiculos"] if v["tipo"] == "Tração"]

	def no_contrato(self, contrato, ator=None, **mudancas):
		dados = {
			"paradas": self.paradas(), "tipo_carga": "Carga Geral", "produto": "Arroz em sacas", "ncm": "1006.30.21", "peso_kg": 12000,
			"quem_paga": "Remetente", "volta_vazia": "Não", **mudancas,
		}  # fmt: skip
		return self.como(ator or self.empresa, periodo.publicar, contrato["name"], **dados)

	def calcular(self, contrato, paradas, ator=None):
		return self.como(ator or self.empresa, periodo.calcular_valor, contrato["name"], paradas, "Carga Geral")

	def curta(self):
		coleta, entrega = self.paradas()
		return [coleta, {**entrega, **CURTA}]

	def da_outra(self, **mudancas):
		return self.publicar(self.outra, **{"modalidade": "Aceite imediato", **mudancas})["name"]

	def textos(self):
		return " ".join(frappe.get_all("E-mail Simulado", DO_FRETE, pluck="texto"))


class TestContrato(ComPeriodo):
	def test_a_empresa_propoe_o_contratado_aceita_e_cada_carga_vira_frete_direto(self):
		proposta = self.propor()
		self.assertEqual((proposta["situacao"], proposta["lado"], proposta["placas"]), ("Proposto", "Contratante", None))
		[dele] = self.como(self.eu, periodo.meus)["contratos"]
		self.assertEqual((dele["lado"], dele["valor_km"], dele["eixos_pedidos"]), ("Contratado", 6, 3))
		with self.assertRaisesRegex(frappe.ValidationError, "não está ativo"):
			self.no_contrato(proposta)

		x = self.como(self.eu, periodo.aceitar, proposta["name"])
		self.assertEqual((x["situacao"], x["placas"], x["eixos"], x["ativo"]), ("Ativo", "ABC1D23", 3, True))
		saida = self.no_contrato(x)
		self.assertIsNone(saida["motivo"])
		f = frappe.get_doc("Frete", saida["frete"])
		self.assertEqual((f.situacao, f.modalidade, f.contrato, f.caminhoneiro, f.placas), ("Contratado", "Contrato por período", x["name"], frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}), "ABC1D23"))
		self.assertEqual((f.valor, f.piso, f.adiantamento, f.forma_de_pagamento, f.prazo_dias_uteis), (4680, PISO, 1872, "PIX", 5))  # 780 km x R$ 6,00
		self.assertEqual(self.situacao("Carga", saida["carga"]), "Contratada")
		self.assertTrue(frappe.db.exists("Viagem", {"frete": f.name}))
		self.assertEqual(frappe.db.count("Candidatura"), 0)
		self.registrar(f.name)
		self.assertEqual(self.abrir(f.name)["ciot"]["numero"], CIOT)
		self.assertIn("Carga nova no seu contrato por período", self.avisos_por_email(self.eu))

	def test_o_mesmo_envio_repetido_devolve_a_carga_e_o_frete_que_ja_nasceram(self):
		x = self.ativo()
		primeira = self.no_contrato(x, id_local="envio-1")
		self.assertTrue(primeira["frete"])
		self.assertEqual(self.no_contrato(x, id_local="envio-1"), primeira)
		self.assertEqual((frappe.db.count("Carga"), frappe.db.count("Frete")), (1, 1))

	def test_a_proposta_pode_ser_recusada_ou_retirada_e_nao_volta(self):
		for ator, motivo in ((self.eu, "Proposta recusada"), (self.empresa, "Proposta retirada")):
			nome = self.propor()["name"]
			x = self.como(ator, periodo.encerrar, nome)
			self.assertEqual((x["situacao"], x["motivo"]), ("Encerrado", motivo))
			with self.assertRaisesRegex(frappe.ValidationError, "já foi respondido ou terminou"):
				self.como(self.eu, periodo.aceitar, nome)

	def test_o_preco_por_rota_vale_para_a_rota_combinada_e_so_para_ela(self):
		rota = {"municipio_origem": "goiania", "uf_origem": "go", "municipio_destino": "Sao Paulo", "uf_destino": "SP", "valor": 5000}
		with self.assertRaisesRegex(frappe.ValidationError, "aparece duas vezes"):
			self.propor(preco_por="Rota", rotas=[rota, {**rota, "municipio_origem": "Goiânia"}])
		x = self.ativo(preco_por="Rota", rotas=[rota])
		antes_de_fechar = self.calcular(x, self.paradas())
		self.assertEqual((antes_de_fechar["valor"], antes_de_fechar["explicacao"]), (5000, "O contrato paga R$ 5.000,00 pela rota de Goiânia/GO para São Paulo/SP."))
		self.assertEqual(frappe.db.get_value("Frete", self.no_contrato(x)["frete"], "valor"), 5000)
		antes = frappe.db.count("Carga")
		with self.assertRaisesRegex(frappe.ValidationError, "não tem preço para a rota de Goiânia/GO para Aparecida de Goiânia/GO"):
			self.no_contrato(x, paradas=self.curta())
		self.assertEqual(frappe.db.count("Carga"), antes)

	def test_o_que_nao_da_para_propor(self):
		ontem = str(add_days(getdate(), -1))
		for mudanca, recusa in (
			({"inicio": ontem}, "Informe o período"), ({"fim": ontem}, "Informe o período"), ({"fim": ""}, "Informe o período"),
			({"valor_km": 0}, "valor por km"), ({"preco_por": "Rota"}, "pelo menos uma rota"), ({"eixos": 1}, "2 a 9 eixos"),
			({"adiantamento": 101}, "de 0 a 100%"), ({"prazo_dias_uteis": 31}, "30 dias úteis"), ({"prazo_dias_uteis": ""}, "prazo para quitar"),
			({"forma_de_pagamento": "Fiado"}, "forma de pagamento"), ({"documento": "12345678909"}, "Não achamos"),
		):  # fmt: skip
			with self.subTest(mudanca), self.assertRaisesRegex(frappe.ValidationError, recusa):
				self.propor(**mudanca)
		pede_5 = self.propor(eixos=5)["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "O contrato pede 5 eixos"):
			self.como(self.eu, periodo.aceitar, pede_5)

	def test_a_coleta_fora_do_periodo_e_recusada_e_a_carga_nao_vai_ao_mural(self):
		x = self.ativo(fim=str(add_days(getdate(), 5)))
		with self.assertRaisesRegex(frappe.ValidationError, "dentro do contrato"):
			self.no_contrato(x, paradas=self.noutra_semana())
		with self.assertRaisesRegex(frappe.ValidationError, "Escolha o contrato por período"):  # nem pela porta das outras modalidades
			self.publicar(modalidade="Contrato por período")

	def test_a_agenda_cheia_deixa_a_carga_esperando_fora_do_mural_e_ela_fecha_depois(self):
		x = self.ativo()
		primeiro = self.no_contrato(x)
		self.limpar_emails()
		saida = self.no_contrato(x)  # a mesma janela: ele não está em dois lugares
		self.assertIsNone(saida["frete"])
		self.assertIn(SEM_ELE, saida["motivo"])  # a agenda é só dele: a Empresa não lê o motivo
		self.assertEqual(self.situacao("Carga", saida["carga"]), "Publicada")
		self.assertIn("A sua agenda não deixou fechar", self.avisos_por_email(self.eu))
		self.assertEqual(self.nomes_no_mural(), [])
		outro = self.outro_tac()
		self.assertEqual(self.pela_api(self.eu, f"/api/resource/Carga/{saida['carga']}").status_code, 200)
		self.assertEqual(self.pela_api(outro, f"/api/resource/Carga/{saida['carga']}").status_code, 403)
		with self.assertRaisesRegex(frappe.ValidationError, "é o do contrato por período"):
			self.como(self.empresa, carga.mudar_valor, saida["carga"], 9000)
		with self.assertRaises(frappe.ValidationError):  # e não se aceita como as outras
			self.aceitar(saida["carga"], outro, valor=4680)

		self.assertTrue(self.como(self.eu, contratacao.condicoes, saida["carga"])["agenda"]["motivo"])  # ele lê e pede a revisão
		self.como(self.empresa, cancelamento.cancelar, primeiro["frete"], "Carga cancelada")
		self.assertEqual(self.situacao("Carga", primeiro["carga"]), "Publicada")  # a que caiu volta para o contrato
		saida = self.como(self.empresa, periodo.fechar, saida["carga"])
		self.assertEqual((saida["motivo"], self.situacao("Frete", saida["frete"])), (None, "Contratado"))


class TestReserva(ComPeriodo):
	def test_o_caminhao_reservado_nao_aceita_frete_de_outra_empresa_ate_o_fim_do_periodo(self):
		x = self.ativo()
		imediato = self.da_outra(paradas=self.noutra_semana(4))
		candidatos = self.publicar(self.outra, paradas=self.noutra_semana(4))["name"]
		convite = self.publicar(self.outra, modalidade="Convite", paradas=self.noutra_semana(4))["name"]
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.aceitar(imediato)
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.como(self.eu, contratacao.candidatar, candidatos, valor=PISO)
		frete = self.como(self.outra, contratacao.convidar, convite, self.eu.cpf)["name"]
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.como(self.eu, contratacao.responder, frete, 1, valor=PISO)
		self.assertEqual(frappe.db.count("Frete", {"situacao": "Contratado"}), 0)

		with self.freeze_time(f"{add_days(x['fim'], 1)} 00:00:01"):  # antes até de o job passar
			self.assertEqual(self.aceitar(imediato)["situacao"], "Contratado")

	def test_a_empresa_nao_escolhe_quem_reservou_o_caminhao_depois_de_se_candidatar(self):
		nome = self.publicar(self.outra)["name"]
		candidatura = self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["name"]
		self.ativo()
		with self.assertRaisesRegex(frappe.ValidationError, SEM_ELE) as erro:
			self.como(self.outra, contratacao.escolher, candidatura)
		self.assertNotIn("reservado", str(erro.exception))  # a outra Empresa não sabe do contrato

	def test_a_empresa_do_contrato_ainda_contrata_o_caminhao_pelo_mural(self):
		self.ativo()
		self.assertEqual(self.aceitar(self.imediato())["situacao"], "Contratado")

	def test_os_outros_caminhoes_do_contratado_continuam_livres(self):
		reservado, livre, *_ = self.frota()
		self.da_dona()
		nome = self.da_outra()
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.aceitar(nome, self.dona, veiculo=reservado)
		frete = self.aceitar(nome, self.dona, veiculo=livre)["name"]
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):  # nem trocando depois de fechar
			self.como(self.dona, ciot.trocar_caminhao, frete, veiculo=reservado)
		v = self.ver(frete, self.dona)
		motorista = self.motorista(self.dona)
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):  # nem na hora de dizer quem dirige
			self.atribuir(v, motorista, self.dona, veiculo=reservado)
		self.assertEqual(self.situacao("Viagem", v["name"]), "A atribuir")

	def test_o_repasse_nao_leva_o_caminhao_reservado_nem_repassa_o_frete_do_contrato(self):
		self.ativo()
		filho = self.repassar(self.do_pai())["name"]
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.aceitar(filho, valor=4611.33)

		x = self.da_dona(1)
		frete = self.no_contrato(x, paradas=self.noutra_semana())["frete"]
		with self.assertRaisesRegex(frappe.ValidationError, "quem leva é o caminhão reservado"):
			self.repassar(frete)

	def test_o_frete_externo_tambem_respeita_a_reserva_menos_o_da_propria_empresa(self):
		self.ativo()
		dados = {
			"nome": "Madeireira Fictícia Ltda", "documento": "11.222.333/0001-81", "paradas": self.paradas(), "tipo_carga": "Carga Geral",
			"produto": "Madeira serrada", "ncm": "4407.11.00", "peso_kg": 12000, "valor": 5000, "quem_paga": "Remetente",
			"forma_de_pagamento": "PIX", "prazo_dias_uteis": 10, "ciot": CIOT,
		}  # fmt: skip
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.como(self.eu, externo.registrar, **dados)
		dela = frappe.db.get_value("Empresa", self.empresa.empresa, "cnpj")
		self.assertTrue(self.como(self.eu, externo.registrar, **{**dados, "documento": dela})["frete"])

	def test_a_mesma_placa_cadastrada_de_novo_nao_escapa_da_reserva(self):
		self.ativo()
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, nome=self.eu.veiculo, placa="TST2B22")
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.aceitar(self.da_outra())

	def test_o_contrato_e_o_frete_de_outra_empresa_ao_mesmo_tempo_so_um_leva_o_caminhao(self):
		"""Os dois param na trava do Veículo. Quem passa primeiro leva; se foi o Frete, ele já estava fechado antes da reserva."""
		contrato, nome = self.propor()["name"], self.da_outra()
		respostas = self.ao_mesmo_tempo(
			[(self.eu, "rota.frete.periodo.aceitar", {"contrato": contrato}), (self.eu, "aceitar", {"carga": nome, "valor": PISO})],
			segurar=[("Veiculo", self.eu.veiculo)],
		)
		self.assertEqual(respostas[0].status_code, 200, respostas[0].text)
		aceito_em = frappe.db.get_value(CONTRATO, contrato, "aceito_em")
		if respostas[1].status_code == 200:
			self.assertLessEqual(frappe.db.get_value("Frete", {"carga": nome}, "contratado_em"), aceito_em)
		else:
			self.assertIn(RESERVADO, respostas[1].text)
			self.assertFalse(frappe.db.exists("Frete", {"carga": nome}))
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.aceitar(self.da_outra(paradas=self.noutra_semana()))

	def test_a_reserva_gravada_enquanto_o_frete_espera_a_trava_recusa_o_frete(self):
		"""O Frete de outra Empresa já passou por todas as conferências e espera o Veículo; o contrato é aceito nessa hora."""
		contrato, nome = self.propor()["name"], self.da_outra()

		def reservar():
			frappe.db.set_value(CONTRATO, contrato, {
				"situacao": "Ativo", "aceito_em": now_datetime(), "veiculo": self.eu.veiculo, "placa": "ABC1D23", "placas": "ABC1D23", "eixos": 3,
			})  # fmt: skip
			frappe.db.commit()  # nosemgrep: frappe-manual-commit

		[r] = self.ao_mesmo_tempo([(self.eu, "aceitar", {"carga": nome, "valor": PISO})], segurar=[("Veiculo", self.eu.veiculo)], no_meio=reservar)
		self.assertEqual(r.status_code, 417, r.text)
		self.assertIn(RESERVADO, r.text)
		self.assertFalse(frappe.db.exists("Frete", {"carga": nome}))

	def test_dois_contratos_no_mesmo_caminhao_ao_mesmo_tempo_so_um_fica_ativo(self):
		contratos = [self.propor()["name"], self.propor(self.outra)["name"]]
		respostas = self.ao_mesmo_tempo(
			[(self.eu, "rota.frete.periodo.aceitar", {"contrato": c}) for c in contratos], segurar=[("Veiculo", self.eu.veiculo)],
		)
		self.assertEqual(sorted(r.status_code for r in respostas), [200, 417])
		self.assertIn("já está reservado em outro contrato", next(r.text for r in respostas if r.status_code == 417))
		self.assertEqual(sorted(self.situacao(CONTRATO, c) for c in contratos), ["Ativo", "Proposto"])


class TestTroca(ComPeriodo):
	def test_trocar_o_caminhao_pede_o_aceite_da_empresa(self):
		antigo, novo, terceiro, _quarto = self.frota()
		for veiculo, kg in ((antigo, 30000), (novo, 25000)):
			frappe.db.set_value("Veiculo", veiculo, "cap_kg", kg)
		x = self.da_dona()
		frete = self.no_contrato(x)["frete"]
		with self.assertRaisesRegex(frappe.ValidationError, "pede a troca em Contratos por período"):
			self.como(self.dona, ciot.trocar_caminhao, frete, veiculo=novo)
		pedido = self.como(self.dona, periodo.pedir_troca, x["name"], novo)
		(visto,) = self.como(self.empresa, periodo.meus)["contratos"]  # a Empresa vê os dois antes de aceitar
		self.assertEqual([visto[k]["capacidade_kg"] for k in ("parado", "troca_parado")], [30000, 25000])
		self.assertEqual(visto["troca_parado"]["por_hora"] * 6, visto["parado"]["por_hora"] * 5)
		self.assertEqual(pedido["placas"], x["placas"])  # ainda é o de antes
		self.aceitar(self.da_outra(), self.dona, veiculo=novo)  # o novo só fica reservado com o aceite
		with self.assertRaises(frappe.PermissionError):
			self.como(self.dona, periodo.responder_troca, x["name"], pedido["troca_placas"], 1)
		x = self.como(self.empresa, periodo.responder_troca, x["name"], pedido["troca_placas"], 1)
		self.assertEqual((x["placas"], x["troca_placas"]), (pedido["troca_placas"], None))
		self.assertEqual(self.como(self.dona, ciot.trocar_caminhao, frete, veiculo=novo)["placas"], x["placas"])

		semana = self.noutra_semana()
		with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):
			self.aceitar(self.da_outra(paradas=semana), self.dona, veiculo=novo)
		self.assertTrue(self.aceitar(self.da_outra(paradas=semana), self.dona, veiculo=antigo))  # o antigo ficou livre

		pedido = self.como(self.dona, periodo.pedir_troca, x["name"], terceiro)
		with self.assertRaisesRegex(frappe.ValidationError, "não vale mais"):  # a Empresa responde ao que viu
			self.como(self.empresa, periodo.responder_troca, x["name"], "ZZZ9Z99", 1)
		recusado = self.como(self.empresa, periodo.responder_troca, x["name"], pedido["troca_placas"], 0)
		self.assertEqual((recusado["placas"], recusado["troca_placas"]), (x["placas"], None))

	def test_o_caminhao_ja_reservado_em_outro_contrato_nao_entra_na_troca(self):
		x, outro = self.da_dona(0), self.da_dona(1)
		with self.assertRaisesRegex(frappe.ValidationError, "já está reservado em outro contrato"):
			self.como(self.dona, periodo.pedir_troca, x["name"], outro["veiculo"])

	def test_o_tac_que_mudou_a_placa_no_cadastro_tambem_precisa_do_aceite(self):
		x = self.ativo()
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, nome=self.eu.veiculo, placa="TST2B22")
		with self.assertRaisesRegex(frappe.ValidationError, "mudou o cadastro do caminhão"):
			self.no_contrato(x)
		self.como(self.eu, periodo.pedir_troca, x["name"], self.eu.veiculo)
		self.como(self.empresa, periodo.responder_troca, x["name"], "TST2B22", 1)
		self.assertEqual(frappe.db.get_value("Frete", self.no_contrato(x)["frete"], "placas"), "TST2B22")


class TestValor(ComPeriodo):
	def test_na_viagem_curta_o_preco_por_km_abaixo_do_piso_da_lugar_ao_piso(self):
		f = frappe.get_doc("Frete", self.no_contrato(self.ativo(), paradas=self.curta())["frete"])
		self.assertEqual((f.distancia_km, f.piso, f.valor, f.adiantamento), (51, 755, 755, 302))  # 51 km x R$ 6,00 = R$ 306,00

	def test_o_piso_do_dia_do_ciot_sobe_o_valor_sozinho_e_os_dois_sabem(self):
		frete = self.no_contrato(self.ativo())["frete"]
		self.limpar_emails()
		self.tabela_ficticia(aumento=1)  # o piso vai de R$ 4.400,00 a R$ 5.180,00, acima dos R$ 4.680,00 combinados
		tela = self.abrir(frete)
		self.assertEqual((tela["valor"], tela["piso"], tela["falta_para_o_piso"], tela["pode_desistir"]), (5180, 5180, 0, False))
		f = frappe.get_doc("Frete", frete)
		self.assertEqual((f.adiantamento, f.total), (2072, contratado.total(f, frappe.get_doc("Carga", f.carga), 5180)["total"]))
		for ator in (self.empresa, self.eu):
			self.assertEqual(self.avisos_por_email(ator), ["Mudou o valor da Viagem do contrato"])
		self.assertEqual(self.registrar(frete)["ciot"]["numero"], CIOT)

	def test_o_piso_que_continua_abaixo_do_combinado_nao_muda_o_valor(self):
		frete = self.no_contrato(self.ativo())["frete"]
		self.tabela_ficticia(aumento=0.1)  # R$ 4.478,00
		tela = self.abrir(frete)
		self.assertEqual((tela["valor"], tela["piso"]), (4680, 4478))

	def test_mais_eixos_do_que_a_empresa_aceitou_nao_sobem_o_valor_sozinhos(self):
		x = self.ativo()
		frete, reboque = self.no_contrato(x)["frete"], self.reboque()
		with self.assertRaisesRegex(frappe.ValidationError, "pede a troca em Contratos por período"):
			self.como(self.eu, ciot.trocar_caminhao, frete, veiculo=self.eu.veiculo, reboques=[reboque])
		frappe.db.set_value(CONTRATO, x["name"], "termina_em", add_days(now_datetime(), -1))  # acabou: a troca volta a ser dele
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		tela = self.como(self.eu, ciot.trocar_caminhao, frete, veiculo=self.eu.veiculo, reboques=[reboque])
		self.assertEqual((tela["valor"], tela["piso"], tela["falta_para_o_piso"]), (4680, 6160, 1480))  # quem decide é a Empresa


class TestVariasParadas(ComVarias, ComPeriodo):
	"""Goiânia, Uberlândia e Campinas: 709,9 km e piso de R$ 4.049,50. Direto a Campinas seriam 659,9 km e R$ 3.799,50."""

	def ate_campinas(self, valor):
		return self.ativo(preco_por="Rota", rotas=[{**ATE_CAMPINAS, "valor": valor}])

	def com_duas(self, contrato):
		dados = duas_entregas()
		return self.no_contrato(contrato, paradas=dados["paradas"], divisao=dados["divisao"], peso_kg=0)["frete"]

	def ate_o_pagamento(self, frete, dos_ctes):
		"""Do CIOT ao pagamento, com um CT-e para cada entrega."""
		self.registrar(frete)
		self.pedagio(frete)
		v = self.na_parada(self.ver(frete), 0)
		(nota,) = self.notas_da(frete)
		feita = self.emitir_a(nota, percurso="MG")
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		self.assertEqual([x.findtext(".//{*}vTPrest") for x in self.xmls(feita, "CT-e")], dos_ctes)
		v = self.seguir(self.ver(frete))
		for i in (1, 2):
			v = self.entregar(v, i)
		self.assertEqual(v["situacao"], "Entregue")
		return self.parcela(v, FINAL)["valor"]

	def test_o_preco_por_rota_vale_da_primeira_coleta_a_ultima_entrega_ate_o_pagamento(self):
		x = self.ate_campinas(6000)
		conta = self.calcular(x, duas_entregas()["paradas"])
		self.assertEqual((conta["valor"], conta["adiantamento"]), (6000, 2400))
		self.assertEqual(conta["explicacao"], "O contrato paga R$ 6.000,00 pela rota de Goiânia/GO para Campinas/SP. Com várias Paradas, vale a rota da primeira coleta até a última entrega, e parada no meio não soma preço.")
		frete = self.com_duas(x)
		self.assertEqual(frappe.db.get_value("Frete", frete, ["valor", "piso", "distancia_km"]), (6000, 4049.5, 709.9))
		self.assertEqual(self.ate_o_pagamento(frete, ["1745.17", "4254.83"]), 3600)  # os R$ 6.000,00, menos os 40% do adiantamento

	def test_o_preco_da_rota_abaixo_do_piso_do_caminho_todo_da_lugar_ao_piso(self):
		x = self.ate_campinas(4000)  # acima do piso de quem fosse direto
		conta = self.calcular(x, duas_entregas()["paradas"])
		self.assertEqual(conta["valor"], 4049.5)
		self.assertRegex(conta["explicacao"], r"^O contrato paga R\$ 4\.000,00 pela rota de Goiânia/GO para Campinas/SP\..* O piso da ANTT do caminho todo é maior, e o valor subiu até ele: R\$ 4\.049,50 \(709,9 km x ")
		frete = self.com_duas(x)
		self.assertEqual(frappe.db.get_value("Frete", frete, ["valor", "adiantamento"]), (4049.5, 1619.8))
		self.assertEqual(self.ate_o_pagamento(frete, ["1177.85", "2871.65"]), 2429.7)

	def test_vale_a_primeira_coleta_e_a_rota_fora_do_contrato_e_recusada_com_as_duas_cidades(self):
		x = self.ate_campinas(6000)
		goiania, anapolis, campinas = local("Coleta", "Goiânia", 1, 2), local("Coleta", "Anápolis", 1, 3), local("Entrega", "Campinas", 3, 6)
		self.assertEqual(self.calcular(x, [goiania, anapolis, campinas])["valor"], 6000)
		antes = frappe.db.count("Carga")
		for paradas, divisao, cidades in (
			([anapolis, goiania, campinas], [peso(1, 3, 10000), peso(2, 3, 15000)], "Anápolis/GO para Campinas/SP"),
			([goiania, {**campinas, "janela_inicio": local("Entrega", "Campinas", 2, 4)["janela_inicio"]}, local("Entrega", "Uberlândia", 3, 6)], [peso(1, 2, 10000), peso(1, 3, 15000)], "Goiânia/GO para Uberlândia/MG"),
		):  # fmt: skip
			with self.subTest(cidades):
				recusa = f"não tem preço para a rota de {cidades}"
				self.recusa(recusa, self.empresa, periodo.calcular_valor, x["name"], paradas, "Carga Geral")
				with self.assertRaisesRegex(frappe.ValidationError, recusa):
					self.no_contrato(x, paradas=paradas, divisao=divisao, peso_kg=0)
		self.assertEqual(frappe.db.count("Carga"), antes)

	def test_no_contrato_por_periodo_o_preco_por_km_e_o_da_rota_inteira_dividido(self):
		dados = duas_entregas()
		paradas = dados["paradas"]
		f = self.no_contrato(self.ativo(), paradas=paradas, divisao=dados["divisao"], peso_kg=0)
		doc = frappe.get_doc("Carga", f["carga"])
		self.assertEqual((doc.situacao, doc.peso_kg, len(doc.divisao)), ("Contratada", 25000, 2))
		self.assertEqual(doc.valor, flt(doc.distancia_km * 6, 2))
		self.assertEqual(flt(sum(x.valor for x in doc.divisao), 2), doc.valor)
		conta = self.calcular({"name": doc.contrato}, paradas)
		self.assertEqual((conta["valor"], conta["explicacao"]), (4259.4, "O contrato paga R$ 6,00 por km, e a Viagem tem 709,9 km."))


class TestEncerrar(ComPeriodo):
	def test_qualquer_lado_encerra_antes_com_3_dias_de_aviso_e_os_fretes_fechados_vao_ate_o_fim(self):
		for ator, outro, de in ((self.eu, self.empresa, "Contratado"), (self.empresa, self.eu, "Contratante")):
			with self.subTest(de):
				x = self.ativo()
				frete = self.no_contrato(x)["frete"]
				self.limpar_emails()
				antes = now_datetime()
				x = self.como(ator, periodo.encerrar, x["name"])
				self.assertEqual((x["situacao"], x["aviso_de"], x["ativo"]), ("Ativo", de, True))
				self.assertEqual(getdate(x["termina_em"]), getdate(add_days(antes, 3)))
				self.assertEqual(self.avisos_por_email(outro), ["O contrato por período vai terminar antes"])
				with self.assertRaisesRegex(frappe.ValidationError, "aviso já foi dado"):
					self.como(outro, periodo.encerrar, x["name"])
				nome = self.da_outra(paradas=self.noutra_semana(2))
				with self.assertRaisesRegex(frappe.ValidationError, RESERVADO):  # nos 3 dias ainda está reservado
					self.aceitar(nome)
				with self.assertRaisesRegex(frappe.ValidationError, "dentro do contrato"):
					self.no_contrato(x, paradas=self.noutra_semana())

				with self.freeze_time(add_to_date(antes, days=3, minutes=1)):
					periodo.vencer()
					self.assertEqual(frappe.db.get_value(CONTRATO, x["name"], ["situacao", "motivo"]), ("Encerrado", "Aviso de um dos lados"))
					self.assertEqual(self.aceitar(nome)["situacao"], "Contratado")
					self.assertEqual(self.situacao("Frete", frete), "Contratado")
					self.assertEqual(self.registrar(frete)["ciot"]["numero"], CIOT)
				frappe.db.rollback()
				for doctype in ("CIOT do Frete", "Viagem", "Frete", CONTRATO):
					frappe.db.delete(doctype)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_o_aviso_e_ajustavel_no_desk_e_cada_contrato_guarda_o_seu(self):
		antigo = self.propor()
		p = frappe.get_doc("Parametros do Frete")
		p.aviso_do_contrato = 0
		with self.assertRaises(frappe.ValidationError):
			p.save()
		p.reload()
		p.aviso_do_contrato = 7
		p.save()
		novo = self.propor()
		self.assertIn("aviso de 3 dias", " ".join(antigo["termos"]))
		self.assertIn("aviso de 7 dias", " ".join(novo["termos"]))
		self.como(self.eu, periodo.aceitar, novo["name"])
		x = self.como(self.eu, periodo.encerrar, novo["name"])
		self.assertEqual(getdate(x["termina_em"]), getdate(add_days(now_datetime(), 7)))

	def test_retirar_a_proposta_nao_encerra_o_contrato_que_o_outro_acabou_de_aceitar(self):
		x = self.ativo()
		for vista in ("Proposto", "inventada"):
			with self.subTest(vista), self.assertRaisesRegex(frappe.ValidationError, "já foi respondido"):
				self.como(self.empresa, periodo.encerrar, x["name"], situacao=vista)
		self.assertFalse(frappe.db.get_value(periodo.DOCTYPE, x["name"], "aviso_de"))
		self.assertEqual(self.como(self.empresa, periodo.encerrar, x["name"], situacao="Ativo")["aviso_de"], "Contratante")

	def test_o_aviso_nao_estica_o_contrato_que_acaba_antes(self):
		x = self.ativo(fim=str(add_days(getdate(), 1)))
		x = self.como(self.empresa, periodo.encerrar, x["name"])
		self.assertEqual(getdate(x["termina_em"]), add_days(getdate(), 1))

	def test_o_fim_do_periodo_encerra_e_a_proposta_sem_resposta_vence(self):
		x, sem_resposta = self.ativo(), self.propor()
		self.limpar_emails()
		with self.freeze_time(f"{add_days(x['fim'], 1)} 00:10:00"):
			periodo.vencer()
			periodo.vencer()  # de novo não avisa de novo
		self.assertEqual(frappe.db.get_value(CONTRATO, x["name"], ["situacao", "motivo"]), ("Encerrado", "Fim do período"))
		self.assertEqual(frappe.db.get_value(CONTRATO, sem_resposta["name"], ["situacao", "motivo"]), ("Encerrado", "Proposta sem resposta"))
		self.assertEqual(self.avisos_por_email(self.eu), ["O contrato por período terminou"])
		self.assertCountEqual(self.avisos_por_email(self.empresa), ["O contrato por período terminou", "A proposta de contrato acabou"])

	def test_a_conta_excluida_encerra_o_contrato_e_avisa_o_outro_lado(self):
		x = self.ativo()
		self.limpar_emails()
		periodo.ao_excluir_conta(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}), [])
		self.assertEqual(frappe.db.get_value(CONTRATO, x["name"], ["situacao", "motivo"]), ("Encerrado", "Conta excluída"))
		self.assertEqual(self.avisos_por_email(self.empresa), ["O contrato por período terminou"])


class TestQuemPode(ComPeriodo):
	def test_ninguem_le_nem_mexe_no_contrato_dos_outros(self):
		rotas = [{"municipio_origem": "Goiânia", "uf_origem": "GO", "municipio_destino": "São Paulo", "uf_destino": "SP", "valor": 5000}]
		nome = self.propor(preco_por="Rota", rotas=rotas)["name"]
		outro = self.outro_tac()
		filhas = '/api/resource/Rota%20do%20Contrato?parent=Contrato%20por%20Periodo&fields=["parent","valor"]'
		for ator, ve in ((self.empresa, True), (self.eu, True), (self.outra, False), (self.dona, False), (outro, False)):
			with self.subTest(ve=ve):
				self.assertEqual(self.pela_api(ator, f"/api/resource/Contrato%20por%20Periodo/{nome}").status_code, 200 if ve else 403)
				self.assertEqual(len(self.pela_api(ator, "/api/resource/Contrato%20por%20Periodo").json["data"]), int(ve))
				self.assertEqual(len(self.pela_api(ator, filhas).json["data"]), int(ve))
				self.assertEqual(len(self.como(ator, periodo.meus)["contratos"]), int(ve))
		for ator, acao, args in (
			(outro, periodo.aceitar, (nome,)), (self.outra, periodo.encerrar, (nome,)), (self.empresa, periodo.aceitar, (nome,)),
			(self.dona, periodo.pedir_troca, (nome, self.dona.veiculo)), (self.eu, periodo.responder_troca, (nome, "ABC1D23", 1)),
		):  # fmt: skip
			with self.subTest(acao.__name__), self.assertRaises(frappe.PermissionError):
				self.como(ator, acao, *args)
		x = self.como(self.eu, periodo.aceitar, nome)
		with self.assertRaises(frappe.PermissionError):
			self.no_contrato(x, self.outra)
		with self.assertRaises(frappe.PermissionError):
			self.calcular(x, self.paradas(), self.outra)

	def test_nenhum_texto_do_contrato_usa_a_palavra_proibida(self):
		x = self.ativo()
		self.no_contrato(x)
		self.como(self.eu, periodo.encerrar, x["name"])
		self.assertEqual(len(x["termos"]), 5)
		self.assertNotRegex((" ".join(x["termos"]) + self.textos()).lower(), "agregad")
