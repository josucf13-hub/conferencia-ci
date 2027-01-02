"""Frete externo, despesas e resumo do mês (#107), como o Caminhoneiro logado e como quem não pode ver.

MariaDB de verdade e o piso fictício de test_publicar_carga: Goiânia a São Paulo, 780 km, R$ 4.400,00 com 3 eixos.
O contratante de fora é inventado: não tem conta no app.
"""

from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from rota.emissor.test_emissao import nota_completa
from rota.frete import agenda, atribuicao, cancelamento, ciot, ciot_gerado, contratacao, contratado, estadia, externo, fiscalizacao, pagamento, viagem
from rota.frete.test_cancelamento import A_390_KM
from rota.frete.test_ciot import CIOT, OUTRO
from rota.frete.test_ciot_gerado import ComCiotDoApp
from rota.frete.test_entrar_no_frete import DO_FRETE
from rota.frete.test_estadia import ComEstadia
from rota.frete.test_localizacao import ComTrajeto
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_pagamento import ADIANTAMENTO, FINAL
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import A_1_KM, ENTREGA, relogios
from rota.nucleo import adaptadores, empresa

NOME = "Madeireira Fictícia Ltda"
CNPJ = "11.222.333/0001-81"
SO_NUMEROS = "11222333000181"


class ComExterno(ComMotorista, ComEstadia):
	"""Um Frete fechado fora do app, registrado pelo Caminhoneiro; os próximos tickets usam também."""

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Cancelamento do Frete")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		super().tearDown()

	def do_externo(self, **mudancas):
		return {
			"nome": NOME, "documento": CNPJ, "paradas": self.paradas(), "tipo_carga": "Carga Geral", "produto": "Madeira serrada",
			"ncm": "4407.11.00", "peso_kg": 25000, "valor": 5000, "quem_paga": "Remetente", "forma_de_pagamento": "PIX",
			"prazo_dias_uteis": 10, "ciot": CIOT, **mudancas,
		}  # fmt: skip

	def externo(self, ator=None, **mudancas):
		return self.como(ator or self.eu, externo.registrar, **self.do_externo(**mudancas))

	def em_viagem(self, **mudancas):
		return self.ver(self.externo(**mudancas)["frete"]["name"])

	def cancelar(self, frete, motivo="Dados da carga errados", ator=None):
		return self.como(ator or self.eu, cancelamento.cancelar, frete, motivo)

	def entregue(self, v):
		"""Do começo ao fim sem documento nenhum: o app só lembra."""
		v = self.seguir(self.carregar(v))
		v = self.canhoto(self.enviar(v, 1, posicao=ENTREGA))
		return self.enviar(v, 1, "Saída", posicao=ENTREGA)

	def parcelas(self, frete, ator=None):
		[f] = [f for f in self.como(ator or self.eu, pagamento.meus)["a_receber"] if f["frete"] == frete]
		return f


class TestRegistrar(ComExterno):
	def test_frete_externo_abaixo_do_piso_avisa_e_segue(self):
		r = self.externo(valor=3000)
		self.assertEqual((r["frete"]["situacao"], r["frete"]["valor"], r["frete"]["piso"]), ("Contratado", 3000, PISO))
		self.assertIn("R$ 4.400,00", " ".join(r["avisos"]))
		self.assertFalse(r["frete"]["carga"])
		self.assertEqual((r["frete"]["contratante_nome"], r["frete"]["rota"]), (NOME, "Goiânia/GO para São Paulo/SP"))
		v = self.como(self.eu, viagem.abrir, r["frete"]["name"])["viagem"]
		self.assertEqual((v["situacao"], v["faltam"], v["contratante_nome"]), ("Atribuída", [], NOME))
		self.assertEqual(self.como(self.eu, viagem.sair, v["name"])["viagem"]["situacao"], "A caminho da coleta")

	def test_sem_o_ciot_avisa_e_o_caminhao_sai_e_ele_entra_depois(self):
		r = self.externo(ciot=None)
		self.assertIn("Falta o CIOT", " ".join(r["avisos"]))
		v = self.enviar(self.ver(r["frete"]["name"]))
		self.assertEqual((v["situacao"], v["faltam"]), ("Na coleta", ["CIOT"]))
		tela = self.como(self.eu, ciot.registrar, v["frete"], CIOT, "ABC1D23")
		self.assertEqual((tela["ciot"]["numero"], tela["ciot"]["documento"], tela["sou_eu"], tela["externo"]), (CIOT, SO_NUMEROS, True, True))

	def test_com_uma_coleta_e_uma_entrega_nao_ha_divisao(self):
		r = self.externo()
		self.assertEqual((r["frete"]["divisao"], frappe.db.count("Entrega da Carga", {"parent": r["frete"]["name"]})), ([], 0))
		self.assertEqual(frappe.db.get_value("Frete", r["frete"]["name"], "peso_kg"), 25000)

	def test_quem_contratou_pode_ter_cnpj_com_letras(self):
		frete = self.externo(documento="12.ABC.345/01DE-35")["frete"]["name"]
		self.assertEqual(frappe.db.get_value("Frete", frete, "externo_documento"), "12ABC34501DE35")

	def test_o_que_nao_da_para_registrar(self):
		for mudanca, texto in (
			({"documento": "11.222.333/0001-82"}, "CPF ou o CNPJ"), ({"nome": " "}, "nome de quem contratou"), ({"ciot": "123"}, "12 números"),
			({"valor": 0}, "valor do frete"), ({"tipo_carga": "Perigosa (carga geral)"}, "perigosa"), ({"peso_kg": 0}, "peso"), ({"produto": ""}, "produto"),
		):  # fmt: skip
			with self.subTest(texto):
				self.recusa(self.eu, externo.registrar, **self.do_externo(**mudanca), texto=texto)
		self.recusa(self.empresa, externo.registrar, **self.do_externo(), erro=frappe.PermissionError)
		self.assertEqual(frappe.db.count("Frete"), 0)

	def test_sem_servidor_de_rota_registra_e_avisa_que_nao_conferiu(self):
		adaptadores.escolher_resposta("rota_de_caminhao", "Servidor de rota fora do ar")
		r = self.externo()
		self.assertIn("não conseguiu medir a rota", " ".join(r["avisos"]))
		self.assertEqual((r["frete"]["situacao"], r["frete"]["piso"]), ("Contratado", 0))


class TestAgenda(ComExterno):
	def test_o_externo_que_nao_cabe_avisa_e_segue_e_ocupa_o_tempo_para_os_fretes_do_app(self):
		self.aceitar(self.imediato())
		r = self.externo()
		self.assertIn("não cabe na sua agenda", " ".join(r["avisos"]))
		self.assertEqual(r["frete"]["situacao"], "Contratado")

	def test_o_externo_impede_o_frete_do_app_na_mesma_hora_ate_ser_cancelado(self):
		frete = self.externo()["frete"]["name"]
		carga = self.imediato()
		self.recusa(self.eu, contratacao.aceitar, carga, valor=PISO, erro=agenda.AgendaBloqueada, texto="Goiânia/GO para São Paulo/SP")
		self.assertEqual(self.cancelar(frete)["situacao"], "Cancelado")
		self.assertEqual(self.aceitar(carga)["situacao"], "Contratado")


class TestTerceiro(ComExterno):
	def test_quem_contratou_so_aparece_para_o_dono_do_frete(self):
		frete = self.externo()["frete"]["name"]
		outro, caminho = self.outro_tac(), "/api/resource/Frete"
		for ator in (outro, self.empresa):
			self.assertEqual(self.pela_api(ator, f"{caminho}/{frete}").status_code, 403)
			for doctype in ("Frete", "Viagem"):
				self.assertEqual(self.pela_api(ator, f"/api/resource/{doctype}?limit=100").json["data"], [])
			self.assertEqual(self.pela_api(ator, "/api/resource/CIOT do Frete?parent=Frete&limit=100").json.get("data") or [], [])
		# O dono lê o Frete dele, e nem para ele os dois campos saem pela API genérica: só na tela.
		self.assertEqual(self.pela_api(self.eu, f"{caminho}/{frete}").status_code, 200)
		lista = self.pela_api(self.eu, f'{caminho}?fields=["name","externo_nome","externo_documento"]').text
		self.assertNotIn("Madeireira", lista)
		self.assertNotIn(SO_NUMEROS, lista)

	def test_a_tela_do_dono_traz_os_caminhoes_e_o_documento_de_quem_contratou(self):
		frete = self.externo()["frete"]["name"]
		self.assertEqual([v["name"] for v in self.como(self.eu, externo.abrir)["veiculos"]], [self.eu.veiculo])
		self.assertEqual(self.como(self.eu, externo.abrir, frete)["frete"]["contratante_documento"], SO_NUMEROS)
		for ator in (self.outro_tac(), self.empresa):
			self.recusa(ator, externo.abrir, frete, erro=frappe.PermissionError)

	def test_nome_e_documento_nao_vao_para_aviso_auditoria_nem_registro_de_erro(self):
		desde = {"creation": [">=", now_datetime()]}  # com developer_mode, o 403 de outro teste guarda o pedido no Error Log
		self.entregue(self.em_viagem())
		self.cancelar(self.externo()["frete"]["name"])
		textos = [str(x) for d in ("Aviso", "E-mail Simulado", "Error Log", "Evento de Auditoria", "Version") for x in frappe.get_all(d, desde, ["*"])]
		for texto in textos:
			self.assertNotIn("Madeireira", texto)
			self.assertNotIn(SO_NUMEROS, texto)


class TestExecucao(ComExterno):
	def test_a_viagem_vai_ate_o_fim_sem_documento_e_ninguem_de_fora_recebe_aviso(self):
		v = self.entregue(self.em_viagem())
		self.assertEqual((v["situacao"], self.situacao("Frete", v["frete"])), ("Entregue", "Concluído"))
		self.assertEqual(self.como(self.eu, ciot.abrir, v["frete"])["a_encerrar"], [])  # o CIOT é de quem contratou
		destinos = set(frappe.get_all("E-mail Simulado", DO_FRETE, pluck="destino"))
		self.assertLessEqual(destinos, {self.eu.email})

	def test_a_nota_sai_com_quem_contratou_de_fora_e_pede_o_plano_na_emissao(self):
		v = self.carregar(self.em_viagem())
		nota = frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		[remetente] = nota.participantes
		self.assertEqual((remetente.papel, remetente.nome, remetente.documento), ("Remetente", NOME, SO_NUMEROS))
		self.assertEqual((nota.valor_frete, nota.ciot, nota.produto, nota.plano_liberado), (5000, CIOT, "Madeira serrada", 0))

	def test_a_nota_que_esperava_o_ciot_fica_pronta_quando_ele_chega(self):
		v = self.carregar(self.em_viagem(ciot=None))
		self.assertIsNone(v["nota"])
		self.como(self.eu, ciot.registrar, v["frete"], CIOT, "ABC1D23")
		self.assertEqual(self.ver(v["frete"])["nota"]["situacao"], "Rascunho")

	def test_a_estadia_do_externo_nao_tem_contestacao(self):
		v = self.esperar(9, self.em_viagem(), chegada={"posicao": A_1_KM})
		e = self.da_coleta(v)
		self.assertEqual((e["valor"], e["contestavel"], e["contestar_ate"], e["pode_contestar"]), (300, 0, None, False))

	def test_trocar_o_caminhao_refaz_o_piso_e_so_avisa(self):
		frete = self.externo()["frete"]["name"]
		tela = self.como(self.eu, ciot.trocar_caminhao, frete, self.eu.veiculo, [self.reboque()])
		self.assertEqual((tela["eixos"], tela["piso"], tela["falta_para_o_piso"], tela["externo"]), (5, 6160, 0, True))


class TestRecebimento(ComExterno):
	def test_ele_mesmo_marca_o_recebimento_sem_adiantamento_nem_reputacao(self):
		frete = self.externo()["frete"]["name"]
		f = self.parcelas(frete)
		self.assertEqual((f["outro_lado"], [(p["parcela"], p["valor"], p["situacao"]) for p in f["parcelas"]]), (NOME, [(FINAL, 5000, "A pagar")]))
		self.recusa(self.eu, pagamento.marcar, frete, FINAL, 0, texto="quem contratou não usa o app")
		self.recusa(self.eu, pagamento.marcar, frete, ADIANTAMENTO, 1, texto="não existe")
		self.como(self.eu, pagamento.marcar, frete, FINAL, 1)  # quem contratou pagou antes de sair
		p = frappe.get_doc("Pagamento do Frete", {"frete": frete})
		self.assertEqual((p.situacao, p.resultado or None, p.informado_por), ("Recebido", None, "Contratado"))
		self.assertEqual(frappe.db.count("Contestacao do Pagamento"), 0)

	def test_o_concluido_e_nao_marcado_segura_quem_vira_empresa(self):
		frete = self.externo()["frete"]["name"]
		frappe.db.set_value("Frete", frete, "situacao", "Concluído")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusa(self.eu, empresa.criar, texto="pagamento em aberto como caminhoneiro")
		self.como(self.eu, pagamento.marcar, frete, FINAL, 1)
		self.assertTrue(self.como(self.eu, empresa.criar)["empresa"]["name"])


class TestMotorista(ComExterno):
	def test_quem_so_dirige_nao_ve_quem_contratou_nem_o_valor(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		frete = self.externo(veiculo=self.eu.segundo)["frete"]["name"]
		v = self.assumir(self.ver(frete), ator)
		self.assertEqual((v["dirijo"], v["so_dirijo"], v["contratante_nome"], v["contratado"]), (True, True, None, None))
		self.nao_vaza("5000", frappe.as_json(v))
		self.assertEqual(self.enviar(v, ator=ator)["situacao"], "Na coleta")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for metodo, dados in (("frete.externo.registrar", self.do_externo()), ("frete.cancelamento.cancelar", {"frete": frete, "motivo": "Força maior"}), ("frete.ciot.abrir", {"frete": frete})):
			self.assertEqual(self.pela_api(ator, f"/api/method/rota.{metodo}", dados).status_code, 403, metodo)
		self.assertFalse(self.le_pela_api(ator, "Frete", frete))

	def test_a_recusa_do_motorista_no_externo_aparece_na_tela_dele_com_a_rota(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu, empregado=1)  # só o motivo do empregado se guarda
		v = self.ver(self.externo(veiculo=self.eu.segundo)["frete"]["name"])
		self.atribuir(v, ator)
		self.como(ator, atribuicao.responder, v["name"], 0, "Saúde")
		tela = self.como(ator, atribuicao.minhas)
		self.assertEqual([(r["motivo"], r["rota"]) for r in tela["recusas"]], [("Saúde", "Goiânia/GO para São Paulo/SP")])

	def test_no_externo_ninguem_contesta_a_capacidade_e_apagar_leva_a_recusa_e_a_abertura_do_dacte(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		frete = self.externo(veiculo=self.eu.segundo)["frete"]["name"]
		v = self.assumir(self.ver(frete), ator)
		self.recusa(self.eu, estadia.contestar_capacidade, v["name"], v["paradas"][0]["parada"], "Não confere", texto="Só a Empresa")
		self.como(ator, fiscalizacao.abriu, v["name"], "abertura-1", relogios())
		self.assertEqual(len(self.ver(frete)["aberturas"]), 1)
		dirige = frappe.db.get_value("Viagem", v["name"], ["motorista", "condutor"], as_dict=True)
		frappe.get_doc({"doctype": "Recusa da Viagem", "viagem": v["name"], "motorista": dirige.motorista, "pessoa": dirige.condutor, "motivo": "x"}).insert(ignore_permissions=True)
		externo.apagar_de([frappe.db.get_value("Viagem", v["name"], "caminhoneiro")])
		for doctype in ("Abertura do DACTE", "Recusa da Viagem"):
			self.assertEqual(frappe.db.count(doctype, {"viagem": v["name"]}), 0, doctype)


class TestCancelar(ComExterno, ComTrajeto):
	"""O cancelamento do #108, sem Carga, sem outro lado e sem culpa."""

	def test_so_o_dono_cancela_sem_culpa_e_sem_aviso_a_ninguem(self):
		frete = self.externo()["frete"]["name"]
		for ator in (self.outro_tac(), self.empresa):
			self.recusa(ator, cancelamento.cancelar, frete, "Força maior", erro=frappe.PermissionError)
		self.limpar_emails()
		avisos = frappe.db.count("Aviso")
		tela = self.cancelar(frete)
		self.assertEqual((tela["situacao"], tela["externo"], tela["cancelamento"]["lado"], tela["cancelamento"]["culpa"], tela["a_cancelar"]), ("Cancelado", True, "Contratado", "Ninguém", []))
		self.assertEqual(frappe.db.get_value("Viagem", {"frete": frete}, "situacao"), "Cancelada")
		self.assertEqual((frappe.db.count("Aviso"), frappe.db.count("E-mail Simulado", DO_FRETE)), (avisos, 0))

	def test_parado_na_coleta_a_espera_fica_a_acertar_e_ele_nao_espera_24_horas_para_sair(self):
		v = self.enviar(self.em_viagem(), posicao=A_1_KM)
		chegou = frappe.db.get_value("Parada da Viagem", {"parent": v["name"], "tipo": "Coleta"}, "chegou_em")
		with self.freeze_time(add_to_date(chegou, hours=9)):  # 9 horas certas: cada segundo a mais conta
			self.assertEqual(self.cancelar(v["frete"])["situacao"], "Cancelado")
		[e] = frappe.get_all("Estadia", {"frete": v["frete"]}, ["situacao", "valor", "contestavel"])
		self.assertEqual((e.situacao, e.valor, e.contestavel), ("A acertar", 300, 0))

	def test_no_meio_do_caminho_mostra_o_valor_do_trecho_e_nao_espera_devolucao(self):
		v = self.seguir(self.carregar(self.em_viagem(valor=6000)))
		with self.daqui_a(hours=3):
			self.mandar(v, self.ponto(A_390_KM))
			c = self.cancelar(v["frete"])["cancelamento"]
		self.assertEqual((c["conta"]["km"], c["conta"]["valor_do_trecho"], c["conta"]["piso_do_trecho"], c["conta"]["valor_devido"]), (390, 3000, 2450, 3000))
		self.assertFalse(c["espera_devolucao"])

	def test_sem_a_rota_medida_o_trecho_fica_sem_conta(self):
		v = self.seguir(self.carregar(self.em_viagem()))
		frappe.db.set_value("Frete", v["frete"], "distancia_km", 0)
		self.assertEqual(self.cancelar(v["frete"])["cancelamento"]["conta"], {"estado": "Sem local"})

	def test_com_documento_autorizado_espera_ele_mesmo_cancelar_a_nota(self):
		completa = nota_completa()
		remetente, destinatario = completa["participantes"]
		v = self.autorizar(self.carregar(self.em_viagem()), participantes=[{**remetente, "nome": NOME, "documento": SO_NUMEROS}, destinatario])
		tela = self.cancelar(v["frete"])
		self.assertEqual((tela["situacao"], tela["cancelamento"]["acao"]), ("Cancelamento pendente", "Cancelar"))
		self.assertTrue(tela["cancelamento"]["nota"])
		self.recusa(self.eu, cancelamento.cancelei_nfse, v["frete"], texto="não espera o cancelamento de uma NFS-e")
		desde = now_datetime()
		cancelamento.acompanhar()  # o job passa por ele sem Carga
		self.assertEqual(self.como(self.eu, cancelamento.abrir, v["frete"])["situacao"], "Cancelamento pendente")
		self.assertEqual(frappe.db.count("Error Log", {"method": ["like", "%Cancelamento%"], "creation": [">=", desde]}), 0)


class TestCiotDeFora(ComExterno, ComCiotDoApp):
	"""Com o gerador do #113 ligado e o pagamento por PIX, o CIOT do externo continua sendo de quem contratou."""

	def do_app(self, frete):
		return frappe.db.count("CIOT da Viagem"), frappe.db.count("CIOT do Frete", {"parent": frete, "referencia": ["is", "set"]})

	def test_o_app_nunca_gera_cancela_nem_encerra_o_ciot_do_externo(self):
		v = self.em_viagem(ciot=None)
		self.segundo_caminhao()
		frete, ator = v["frete"], self.motorista(self.eu)
		desde = now_datetime()
		self.recusa(self.eu, ciot_gerado.gerar, frete, "ABC1D23", texto="O app não gera o CIOT deste Frete")
		self.assertIsNone(self.atribuir(v, ator, destinatario=SO_NUMEROS)["ciot"])
		self.atribuir(v, None)
		tela = self.como(self.eu, ciot.abrir, frete)
		self.assertEqual((tela["app"], tela["gerando"], tela["sou_eu"]), (None, False, True))
		self.como(self.eu, ciot.registrar, frete, CIOT, tela["placas"])
		tela = self.como(self.eu, ciot.trocar_caminhao, frete, self.eu.segundo)
		self.assertEqual([x["numero"] for x in tela["a_encerrar"]], [CIOT])
		self.como(self.eu, ciot_gerado.encerrar, frete, f"{frete}/ciot/1")
		self.como(self.eu, ciot.registrar, frete, OUTRO, tela["placas"])
		ciot_gerado.conferir()
		self.cancelar(frete)
		self.rodar()
		self.assertEqual(self.do_app(frete), (0, 0))
		self.assertEqual(frappe.db.count("Error Log", {"creation": [">=", desde], "method": ["like", "%CIOT%"]}), 0)

	def test_a_viagem_inteira_leva_o_ciot_digitado_e_termina_sem_pedir_nada_a_antt(self):
		v = self.em_viagem()
		self.entregue(v)
		self.rodar()
		nota = frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		self.assertEqual((nota.ciot, nota.ciot_digitado, nota.plano_liberado), (CIOT, 1, 0))
		self.assertEqual(self.do_app(v["frete"]), (0, 0))

	def test_nem_se_o_cadastro_disser_que_quem_leva_gera(self):
		f = frappe.get_doc("Frete", self.externo(ciot=None)["frete"]["name"])
		with patch.object(contratado, "gera_o_ciot", return_value="Contratado"):
			self.assertFalse(ciot_gerado.pelo_app(f))
