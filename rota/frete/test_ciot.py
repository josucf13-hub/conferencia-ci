"""CIOT digitado e Vale-Pedágio (#97), como as pessoas logadas dos dois lados.

MariaDB de verdade e o piso fictício de test_publicar_carga: Goiânia a São Paulo, 780 km, R$ 4.400,00 com 3 eixos e
R$ 6.160,00 com 5. Os números de CIOT e de Vale-Pedágio são inventados. O app não fala com a ANTT nem com o parceiro.
"""

import frappe
from frappe.utils import add_days, getdate, today

from rota.frete import carga, ciot, contratacao
from rota.frete.test_contratar import ComContrato
from rota.frete.test_entrar_no_frete import CONFIG, DO_FRETE
from rota.frete.test_publicar_carga import PISO, em
from rota.nucleo import adaptadores, cadastro as cadastro_do_nucleo, empresa
from rota.nucleo.test_tabela_do_rntrc import linha

CIOT = "123456789012"
OUTRO = "210987654321"
FORNECEDORA = "11222333000181"


class ComFrete(ComContrato):
	"""Um Frete Contratado; os próximos tickets usam também."""

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Veiculo", {"placa": ["like", "TST%"]})
		super().tearDown()

	def fechar(self, ator=None, **dados):
		frete = self.aceitar(self.imediato(), ator, **dados)
		return frete["name"]

	def abrir(self, frete, ator=None):
		return self.como(ator or self.empresa, ciot.abrir, frete)

	def registrar(self, frete, numero=CIOT, ator=None, **dados):
		ator = ator or self.empresa
		dados.setdefault("placas", frappe.db.get_value("Frete", frete, "placas"))
		return self.como(ator, ciot.registrar, frete, numero, **dados)

	def pedagio(self, frete, ator=None, **dados):
		dados = {
			"placas": frappe.db.get_value("Frete", frete, "placas"), "fornecedor": "11.222.333/0001-81", "comprovante": "555444333",
			"valor": 210.5, **dados,
		}  # fmt: skip
		return self.como(ator or self.empresa, ciot.informar_pedagio, frete, **dados)

	def transportadora(self, caminhoes, categoria="ETC", equiparado="NÃO"):
		"""Uma Transportadora com `caminhoes` e a linha dela na tabela da ANTT."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login do gestor é uma requisição de verdade
		gestor = self.gestor(caminhoes=caminhoes)
		cnpj = frappe.db.get_value("Empresa", gestor.empresa, "cnpj")
		self.na_antt.append({**linha("87654321", cnpj, categoria=categoria), "equiparado": equiparado})
		self.tabela(*self.na_antt)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return gestor

	def reboque(self, placa="TST3C33"):
		dados = {"tipo": "Reboque", "placa": placa, "tara": 7000, "cap_kg": 30000, "eixos": 2, "tp_car": "02", "uf": "GO", "proprietario_sou_eu": 1}
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, **dados)
		return frappe.db.get_value("Veiculo", {"placa": placa})

	def limpar_emails(self):
		frappe.db.delete("E-mail Simulado", DO_FRETE)


class TestQuemGera(ComFrete):
	def test_do_tac_o_contratante_gera_e_digita_uma_vez_so(self):
		frete = self.fechar()
		tela = self.abrir(frete)
		self.assertEqual((tela["quem_gera"], tela["sou_eu"], tela["ciot"]), ("Contratante", True, None))
		self.assertEqual(tela["faltam"], ["CIOT", "Vale-Pedágio"])
		self.assertEqual(self.avisos_por_email(self.empresa), ["Carga aceita", "Falta o CIOT e o Vale-Pedágio"])
		with self.assertRaisesRegex(frappe.ValidationError, "é o contratante que gera"):
			self.registrar(frete, ator=self.eu)
		tela = self.registrar(frete, "1234 5678 9012")
		self.assertEqual((tela["ciot"]["numero"], tela["ciot"]["placas"]), (CIOT, "ABC1D23"))
		self.assertEqual(tela["ciot"]["documento"], frappe.db.get_value("Empresa", self.empresa.empresa, "cnpj"))
		self.assertEqual(self.abrir(frete, self.eu)["faltam"], ["Vale-Pedágio"])  # o Caminhoneiro já pode sair para a coleta

	def test_quem_gerou_e_quem_vendeu_o_pedagio_podem_ter_cnpj_com_letras(self):
		frete = self.fechar()
		self.assertEqual(self.registrar(frete, documento="12.ABC.345/01DE-35")["ciot"]["documento"], "12ABC34501DE35")
		self.pedagio(frete, fornecedor="12.ABC.345/01DE-35")
		self.assertEqual(frappe.db.get_value("Frete", frete, "vale_pedagio_fornecedor"), "12ABC34501DE35")

	def test_ciot_incompleto_nao_entra(self):
		frete = self.fechar()
		for numero, documento in (("12345678901", None), (CIOT, "123")):
			with self.subTest(numero), self.assertRaisesRegex(frappe.ValidationError, "CIOT tem 12 números"):
				self.registrar(frete, numero, documento=documento)

	def test_cooperativa_com_10_caminhoes_o_contratante_digita_o_ciot(self):
		cooperativa = self.transportadora(10, categoria="CTC")
		frete = self.fechar(cooperativa, veiculo=cooperativa.veiculo)
		self.assertEqual(self.abrir(frete)["quem_gera"], "Contratante")
		self.assertEqual(self.registrar(frete)["ciot"]["numero"], CIOT)

	def test_transportadora_com_mais_de_3_caminhoes_digita_o_proprio_ciot(self):
		transportadora = self.transportadora(4)
		self.limpar_emails()
		frete = self.fechar(transportadora, veiculo=transportadora.veiculo)
		self.assertEqual(self.avisos_por_email(transportadora), ["Falta o CIOT"])
		self.assertEqual(self.avisos_por_email(self.empresa), ["Carga aceita", "Falta o Vale-Pedágio"])
		self.assertEqual(self.abrir(frete)["quem_gera"], "Contratado")
		with self.assertRaisesRegex(frappe.ValidationError, "é a Transportadora que gera"):
			self.registrar(frete)
		self.assertEqual(self.registrar(frete, ator=transportadora)["ciot"]["numero"], CIOT)

	def test_reboque_nao_conta_e_na_duvida_quem_gera_e_o_contratante(self):
		transportadora = self.transportadora(3)
		self.como(
			transportadora, empresa.salvar_veiculo,
			tipo="Reboque", placa="TST1A11", tara=7000, cap_kg=30000, eixos=2, tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		quem = lambda: self.abrir(self.fechar(transportadora, veiculo=transportadora.veiculo))["quem_gera"]  # noqa: E731
		self.assertEqual(quem(), "Contratante")
		quarto = frappe.get_doc("Veiculo", transportadora.veiculo).as_dict()
		self.como(
			transportadora, empresa.salvar_veiculo,
			tipo="Tração", placa="TST1A22", eixos=3, **{k: quarto[k] for k in ("tara", "tp_rod", "tp_car", "uf")}, proprietario_sou_eu=1,
		)  # fmt: skip
		self.assertEqual(quem(), "Contratado")
		cnpj = frappe.db.get_value("Empresa", transportadora.empresa, "cnpj")
		for caso, na_antt in (
			("equiparada na ANTT", {**linha("87654321", cnpj), "equiparado": "SIM"}),
			("RNTRC de outro CNPJ", linha("87654321", "99888777000166")),
			("fora da tabela", linha("11111111", cnpj)),
		):
			with self.subTest(caso):
				self.tabela(*self.na_antt[:1], na_antt)
				self.assertEqual(quem(), "Contratante")
		self.tabela(*self.na_antt)
		frappe.db.set_value("Empresa", transportadora.empresa, "ciot_equiparada", 1)  # a ANTT já recusou com a 314
		self.assertEqual(quem(), "Contratante")

	def test_transportadora_com_4_caminhoes_na_contratacao_e_3_no_ciot_passa_a_pedir_o_ciot_ao_contratante(self):
		transportadora = self.transportadora(4)
		frete = self.fechar(transportadora, veiculo=transportadora.veiculo)
		outro = frappe.db.get_value("Veiculo", {"empresa": transportadora.empresa, "name": ["!=", transportadora.veiculo]})
		self.como(transportadora, empresa.remover_da_frota, "Veiculo", outro)
		self.limpar_emails()
		with self.assertRaisesRegex(frappe.ValidationError, "é o contratante que gera"):
			self.registrar(frete, ator=transportadora)
		frappe.db.rollback()  # a requisição que recusa desfaz o que não foi gravado
		for ator in (self.empresa, transportadora):
			self.assertEqual(self.avisos_por_email(ator), ["Mudou quem gera o CIOT"])
		self.assertEqual(self.abrir(frete, transportadora)["quem_gera"], "Contratante")
		self.assertEqual(self.registrar(frete)["ciot"]["numero"], CIOT)
		self.assertEqual(len(self.avisos_por_email(self.empresa)), 1)  # avisa uma vez só


class TestPisoNaHoraDoCiot(ComFrete):
	def test_tabela_nova_entre_contratar_e_gerar_o_ciot_pede_complemento(self):
		frete = self.fechar()
		self.tabela_ficticia(aumento=1)  # CCD de 5 para 6: 780 x 6 + 500 = R$ 5.180,00
		self.limpar_emails()
		with self.assertRaisesRegex(frappe.ValidationError, r"piso.*R\$ 5\.180,00.*Faltam R\$ 780,00"):
			self.registrar(frete)
		frappe.db.rollback()
		tela = self.abrir(frete)
		self.assertEqual((tela["valor"], tela["piso"], tela["falta_para_o_piso"], tela["ciot"]), (PISO, 5180, 780, None))
		for ator in (self.empresa, self.eu):
			self.assertEqual(self.avisos_por_email(ator), ["Valor abaixo do piso da ANTT"])
		with self.assertRaisesRegex(frappe.ValidationError, r"pelo menos R\$ 5\.180,00"):
			self.como(self.empresa, ciot.completar, frete, 5000)
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, ciot.completar, frete, 5180)
		tela = self.como(self.empresa, ciot.completar, frete, 5180)
		self.assertEqual((tela["valor"], tela["falta_para_o_piso"]), (5180, 0))
		(combinado,) = self.como(self.eu, contratacao.meus)["fretes"]
		self.assertEqual((combinado["valor"], combinado["total"]), (5180, 5180))  # o total com imposto acompanha
		self.assertIn("A Empresa completou o valor", self.avisos_por_email(self.eu))
		self.assertEqual(self.registrar(frete)["ciot"]["numero"], CIOT)

	def test_sem_o_complemento_o_contratado_desiste_sem_culpa_e_a_carga_volta(self):
		frete = self.fechar()
		nome = frappe.db.get_value("Frete", frete, "carga")
		with self.assertRaisesRegex(frappe.ValidationError, "só vale quando o valor está abaixo do piso"):
			self.como(self.eu, ciot.desistir, frete)
		self.tabela_ficticia(aumento=1)
		self.assertTrue(self.abrir(frete, self.eu)["pode_desistir"])
		with self.assertRaises(frappe.PermissionError):
			self.como(self.empresa, ciot.desistir, frete)
		self.como(self.eu, ciot.desistir, frete)
		self.assertEqual(
			frappe.db.get_value("Frete", frete, ["situacao", "motivo_do_cancelamento", "culpa"]),
			("Cancelado", "Valor abaixo do piso da ANTT", "Ninguém"),
		)
		(minha,) = self.como(self.empresa, carga.minhas)  # volta, mas pausada: o valor dela também ficou abaixo
		self.assertEqual((minha["name"], minha["situacao"], minha["piso"]), (nome, "Pausada", 5180))
		self.como(self.empresa, carga.mudar_valor, nome, 5180)
		self.assertEqual(self.aceitar(nome, valor=5180)["situacao"], "Contratado")

	def test_carga_que_ainda_chega_ao_piso_volta_ao_mural(self):
		nome = self.imediato(valor=6160)  # publicada com 3 eixos, contratada com 5
		frete = self.aceitar(nome, valor=6160, reboques=[self.reboque()])["name"]
		self.tabela_ficticia(aumento=1)  # 5 eixos: R$ 6.940,00; 3 eixos: R$ 5.180,00
		self.como(self.eu, ciot.desistir, frete)
		self.assertEqual(self.nomes_no_mural(), [nome])

	def test_quem_foi_escolhido_e_desistiu_pode_se_candidatar_de_novo(self):
		nome = self.publicar()["name"]
		minha = self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["name"]
		frete = self.como(self.empresa, contratacao.escolher, minha)["name"]
		self.tabela_ficticia(aumento=1)
		self.como(self.eu, ciot.desistir, frete)
		self.assertEqual(self.como(self.empresa, contratacao.candidatos, nome), [])
		self.como(self.empresa, carga.mudar_valor, nome, 5180)
		self.assertEqual(self.como(self.eu, contratacao.candidatar, nome, valor=5180)["situacao"], "Enviada")

	def test_depois_do_ciot_a_tabela_nova_nao_mexe_no_frete(self):
		frete = self.fechar()
		self.registrar(frete)
		self.tabela_ficticia(aumento=1)
		tela = self.abrir(frete, self.eu)
		self.assertEqual((tela["falta_para_o_piso"], tela["pode_desistir"]), (0, False))
		with self.assertRaises(frappe.ValidationError):
			self.como(self.eu, ciot.desistir, frete)


class TestTrocarOCaminhao(ComFrete):
	def outro_caminhao(self, placa="TST2B22"):
		"""O TAC tem um caminhão só no cadastro: outro caminhão é outra placa."""
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, nome=self.eu.veiculo, placa=placa)

	def trocar(self, frete, ator=None, **dados):
		return self.como(ator or self.eu, ciot.trocar_caminhao, frete, **{"veiculo": self.eu.veiculo, **dados})

	def test_trocar_o_caminhao_gera_outro_ciot_e_o_anterior_fica_a_encerrar(self):
		frete = self.fechar(veiculo=self.eu.veiculo)
		self.registrar(frete)
		self.pedagio(frete)
		self.limpar_emails()
		self.outro_caminhao()
		self.assertEqual([v["placa"] for v in self.abrir(frete, self.eu)["veiculos"]], ["TST2B22"])
		self.assertEqual(self.abrir(frete)["veiculos"], [])  # a frota do Contratado não é da conta da Empresa
		tela = self.trocar(frete)
		self.assertEqual((tela["placas"], tela["ciot"], tela["faltam"]), ("TST2B22", None, ["CIOT", "Vale-Pedágio"]))
		self.assertEqual(self.avisos_por_email(self.empresa), ["O caminhão mudou"])

		with self.assertRaisesRegex(frappe.ValidationError, "caminhão deste Frete mudou"):  # gerou para o caminhão antigo
			self.registrar(frete, OUTRO, placas="ABC1D23")
		with self.assertRaisesRegex(frappe.ValidationError, "é do caminhão anterior"):
			self.registrar(frete, CIOT)
		tela = self.registrar(frete, OUTRO)
		self.assertEqual((tela["ciot"]["numero"], tela["ciot"]["placas"]), (OUTRO, "TST2B22"))
		self.assertEqual([x["numero"] for x in tela["a_encerrar"]], [CIOT])
		(meu,) = self.como(self.empresa, contratacao.meus)["fretes"]
		self.assertEqual([x["numero"] for x in meu["a_encerrar"]], [CIOT])
		(dele,) = self.como(self.eu, contratacao.meus)["fretes"]
		self.assertEqual(dele["a_encerrar"], [])  # quem encerra é quem gerou

		with self.assertRaisesRegex(frappe.ValidationError, "não está a encerrar"):
			self.como(self.empresa, ciot.encerrei, frete, OUTRO)
		with self.assertRaisesRegex(frappe.ValidationError, "não está a encerrar"):
			self.como(self.eu, ciot.encerrei, frete, CIOT)
		self.assertEqual(self.como(self.empresa, ciot.encerrei, frete, CIOT)["a_encerrar"], [])

	def test_trocar_refaz_o_piso_e_a_diferenca_da_troca_nao_da_desistencia_sem_culpa(self):
		frete = self.fechar(veiculo=self.eu.veiculo)
		reboque = self.reboque()
		tela = self.trocar(frete, reboques=[reboque])
		self.assertEqual((tela["eixos"], tela["piso"], tela["falta_para_o_piso"], tela["pode_desistir"]), (5, 6160, 1760, False))
		with self.assertRaisesRegex(frappe.ValidationError, "veio da troca do caminhão"):
			self.como(self.eu, ciot.desistir, frete)
		with self.assertRaisesRegex(frappe.ValidationError, r"R\$ 6\.160,00"):
			self.registrar(frete)
		tela = self.trocar(frete)  # volta ao combinado
		self.assertEqual((tela["piso"], tela["falta_para_o_piso"]), (PISO, 0))
		self.trocar(frete, reboques=[reboque])
		self.como(self.empresa, ciot.completar, frete, 6160)  # ou a Empresa aceita pagar a diferença
		self.assertEqual(self.registrar(frete)["ciot"]["numero"], CIOT)

	def test_so_o_contratado_troca_por_caminhao_dele_e_antes_da_saida(self):
		frete = self.fechar(veiculo=self.eu.veiculo)
		with self.assertRaisesRegex(frappe.ValidationError, "já é o caminhão deste Frete"):
			self.trocar(frete)
		with self.assertRaises(frappe.PermissionError):
			self.trocar(frete, self.empresa)
		with self.assertRaisesRegex(frappe.ValidationError, "Veículo não encontrado"):
			self.trocar(frete, veiculo=self.empresa.veiculo)
		self.outro_caminhao()
		frappe.db.set_value("Frete", frete, "situacao", "Em execução")  # a saída é do #100
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		with self.assertRaisesRegex(frappe.ValidationError, "antes de o caminhão sair"):
			self.trocar(frete)

	def test_no_aceite_imediato_o_caminhao_novo_tambem_tem_os_eixos_pedidos(self):
		reboque = self.reboque()
		frete = self.aceitar(self.imediato(eixos=5, valor=6160), valor=6160, veiculo=self.eu.veiculo, reboques=[reboque])["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "pede 5 eixos"):
			self.trocar(frete)

	def test_a_transportadora_maior_troca_e_encerra_o_ciot_dela(self):
		transportadora = self.transportadora(4)
		frete = self.fechar(transportadora, veiculo=transportadora.veiculo)
		self.registrar(frete, ator=transportadora)
		outro = frappe.db.get_value("Veiculo", {"empresa": transportadora.empresa, "name": ["!=", transportadora.veiculo]})
		tela = self.trocar(frete, transportadora, veiculo=outro)
		self.assertEqual((tela["placas"], [x["numero"] for x in tela["a_encerrar"]]), (frappe.db.get_value("Veiculo", outro, "placa"), [CIOT]))
		self.assertEqual(self.abrir(frete)["a_encerrar"], [])
		self.assertEqual(self.como(transportadora, ciot.encerrei, frete, CIOT)["a_encerrar"], [])


class TestValePedagio(ComFrete):
	def test_a_empresa_informa_o_numero_com_a_validacao_da_nota(self):
		frete = self.fechar()
		for erro, dados in (
			("CNPJ da fornecedora", {"fornecedor": "11222333000199"}), ("valor do vale-pedágio", {"valor": 0}),
			("número do comprovante", {"comprovante": ""}), ("até 20 números", {"comprovante": "1" * 21}),
			("caminhão deste Frete mudou", {"placas": "TST9Z99"}),
		):  # fmt: skip
			with self.subTest(erro), self.assertRaisesRegex(frappe.ValidationError, erro):
				self.pedagio(frete, **dados)
		with self.assertRaises(frappe.PermissionError):  # o pedágio cabe a quem contrata
			self.pedagio(frete, ator=self.eu)
		tela = self.pedagio(frete)
		self.assertEqual(tela["vale_pedagio"], {"tipo": "Informado", "fornecedor": FORNECEDORA, "comprovante": "555444333", "valor": 210.5})
		doc = frappe.get_doc("Frete", frete)  # os campos da Nota (#101): quem paga é a contratante, e a categoria sai dos eixos
		cnpj = frappe.db.get_value("Empresa", self.empresa.empresa, "cnpj")
		self.assertEqual((doc.vale_pedagio_pagador, doc.vale_pedagio_categoria), (cnpj, "04"))
		self.assertEqual(self.abrir(frete, self.eu)["faltam"], ["CIOT"])

	def test_ou_declara_rota_sem_pedagio(self):
		frete = self.fechar()
		self.pedagio(frete)
		tela = self.como(self.empresa, ciot.sem_pedagio, frete, "ABC1D23")
		self.assertEqual(tela["vale_pedagio"], {"tipo": "Rota sem pedágio", "fornecedor": None, "comprovante": None, "valor": 0})
		self.assertEqual(tela["faltam"], ["CIOT"])

	def test_a_empresa_e_avisada_na_vespera_e_so_do_que_falta(self):
		frota = self.transportadora(1)  # três Cargas no mesmo dia: numa Transportadora, sem barrar na agenda (#96)
		frete, outro, pronto = (self.fechar(frota, veiculo=frota.veiculo) for _vez in range(3))  # a coleta abre amanhã
		self.registrar(frete)
		for f in (outro, pronto):
			self.registrar(f, OUTRO)
			self.pedagio(f)
		self.limpar_emails()
		with self.freeze_time(f"{add_days(today(), -1)} 08:00:00"):  # dois dias antes
			ciot.avisar_na_vespera()
		self.assertEqual(self.avisos_por_email(self.empresa), [])
		frappe.db.set_single_value(CONFIG, "frete_ligado", 0)
		ciot.avisar_na_vespera()
		self.assertEqual(self.avisos_por_email(self.empresa), [])
		with self.assertRaises(frappe.PermissionError):
			self.abrir(frete)
		frappe.db.set_single_value(CONFIG, "frete_ligado", 1)
		ciot.avisar_na_vespera()
		self.assertEqual(self.avisos_por_email(self.empresa), ["Falta o Vale-Pedágio"])


class TestDataDeFim(ComFrete):
	def test_sugere_o_fim_pelo_pior_caso_com_descanso_e_guarda_o_que_a_empresa_informou(self):
		# Coleta até depois de amanhã; 780 km pedem 2 dias, com 10 h de direção em cada 24 h.
		frete = self.fechar()
		self.assertEqual(str(self.abrir(frete)["fim_sugerido"]), add_days(today(), 4))
		paradas = self.noutra_semana()
		paradas[1].update(janela_inicio=em(12), janela_fim=em(16))  # a entrega só abre depois: o caminhão espera
		outro = self.aceitar(self.imediato(paradas=paradas))["name"]
		self.assertEqual(str(self.abrir(outro)["fim_sugerido"]), add_days(today(), 16))

		self.assertEqual(str(self.registrar(frete)["ciot"]["fim_previsto"]), add_days(today(), 4))
		self.assertIsNone(self.abrir(frete)["fim_sugerido"])  # já tem CIOT: vale a data dele
		tela = self.registrar(frete, fim=add_days(today(), 6))
		self.assertEqual(str(tela["ciot"]["fim_previsto"]), add_days(today(), 6))
		for fim in ("ontem", str(getdate())):
			with self.subTest(fim), self.assertRaisesRegex(frappe.ValidationError, "data de fim"):
				self.registrar(frete, fim=fim)

	def test_a_conta_da_estrada_e_a_da_agenda_e_nao_para_sem_o_servidor_de_rota(self):
		# 13 h de direção (780 km a 60 km/h, FICTÍCIO) desde as 08:00 de depois de amanhã: 10 h no dia e 3 h no seguinte.
		paradas = self.paradas()
		paradas[1].update(janela_inicio=em(2, "10:00"), janela_fim=em(2, "20:00"))  # fecha antes: manda a estrada
		frete = self.aceitar(self.imediato(paradas=paradas))["name"]
		self.assertEqual(str(self.abrir(frete)["fim_sugerido"]), add_days(today(), 3))
		adaptadores.escolher_resposta("rota_de_caminhao", "Servidor de rota fora do ar")
		self.assertEqual(str(self.abrir(frete)["fim_sugerido"]), add_days(today(), 3))
		self.assertEqual(str(self.registrar(frete)["ciot"]["fim_previsto"]), add_days(today(), 3))


class TestVazamento(ComFrete):
	def test_ciot_e_vale_pedagio_so_aparecem_para_os_dois_lados(self):
		terceiro, outra = self.outro_tac(), self.transportadora(4)
		frete = self.fechar()
		self.registrar(frete)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		url = '/api/resource/CIOT do Frete?parent=Frete&fields=["numero"]'
		for ator, ve in ((self.empresa, [CIOT]), (self.eu, [CIOT]), (terceiro, []), (outra, [])):
			self.assertEqual([x["numero"] for x in self.pela_api(ator, url).json["data"]], ve)
		for ator in (terceiro, outra):
			for acao, args in (
				(ciot.abrir, ()), (ciot.registrar, (OUTRO, "ABC1D23")), (ciot.completar, (5000,)), (ciot.desistir, ()),
				(ciot.trocar_caminhao, (self.eu.veiculo,)), (ciot.informar_pedagio, ("ABC1D23", FORNECEDORA, "1", 1)),
				(ciot.sem_pedagio, ("ABC1D23",)), (ciot.encerrei, (CIOT,)),
			):  # fmt: skip
				with self.subTest(acao.__name__), self.assertRaises(frappe.PermissionError):
					self.como(ator, acao, frete, *args)
