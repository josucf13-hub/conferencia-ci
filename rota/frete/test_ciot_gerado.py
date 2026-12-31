"""O CIOT que o app gera para a Transportadora com mais de 3 caminhões (#113), como as pessoas logadas dos dois lados.

O Emissor de verdade com o falso da ANTT; a fila é rodada à mão (`rodar`), na ordem em que os jobs entraram.
"""

from unittest.mock import patch

import frappe

from rota.emissor import ciot as ciot_do_emissor, ciot_da_viagem, eventos
from rota.frete import atribuicao, cancelamento, ciot, ciot_gerado, nota as notas, pagamento
from rota.frete.test_cancelamento import ComCancelamento
from rota.frete.test_ciot import OUTRO
from rota.frete.test_entrar_no_frete import CONFIG
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_nota import ComNota
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import ENTREGA
from rota.nucleo import adaptadores, aparelho, avisos

RECEBE = "11222333000181"
DA_FILA = (ciot_da_viagem.trabalhar, ciot_gerado.reler, ciot_gerado.reconferir, notas.reler, cancelamento.reler)


class ComCiotDoApp(ComMotorista, ComNota):
	def setUp(self):
		super().setUp()
		self.com_a_tabela_de_cep()
		frappe.db.set_single_value(CONFIG, "ciot_ativo", 1)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.set_single_value(CONFIG, "ciot_ativo", 0)
		for doctype in ("Reboque da Nota", "Parcela da Nota"):
			frappe.db.delete(doctype, {"parenttype": ciot_da_viagem.DOCTYPE})
		frappe.db.delete(ciot_da_viagem.DOCTYPE)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		super().tearDown()

	def grande(self):
		"""A Transportadora com 4 caminhões, a chave PIX informada e um motorista que já entrou."""
		dono = self.transportadora(4)
		self.como(dono, pagamento.salvar_conta, pagamento.PROPRIA, pix="ze@exemplo.com")
		dono.dirige = self.motorista(dono)
		dono.outro = frappe.db.get_value("Veiculo", {"empresa": dono.empresa, "tipo": "Tração", "name": ["!=", dono.veiculo]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return dono

	def fechado_com(self, dono, **dados):
		"""O Frete fechado, com o Vale-Pedágio e sem o CIOT."""
		frete = self.aceitar(self.imediato(**dados), dono, veiculo=dono.veiculo)["name"]
		self.pedagio(frete)
		self.limpar_emails()
		return self.ver(frete, dono)

	def escolher(self, v, dono, ator=None, **dados):
		dados.setdefault("destinatario", RECEBE)
		return self.atribuir(v, dono.dirige, ator or dono, **dados)

	def rodar(self):
		while pedidos := [c for c in self.enfileirar.call_args_list if c.args and c.args[0] in DA_FILA]:
			self.enfileirar.reset_mock()
			for c in pedidos:
				c.args[0](**{k: x for k, x in c.kwargs.items() if k not in ("queue", "enqueue_after_commit", "job_id", "deduplicate")})
		frappe.db.rollback()

	def antt(self, resposta):
		adaptadores.escolher_resposta("ciot", resposta)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def espiar(self, metodo):
		p = patch.object(ciot_do_emissor.Simulado, metodo, autospec=True, side_effect=getattr(ciot_do_emissor.Simulado, metodo))
		self.addCleanup(p.stop)
		return p.start()

	def linhas(self, v):
		return [(x.situacao, x.numero, x.placas) for x in frappe.get_doc("Frete", v["frete"]).ciots]

	def com_ciot(self):
		dono = self.grande()
		v = self.fechado_com(dono)
		self.escolher(v, dono)
		self.rodar()
		return dono, v, self.abrir(v["frete"], dono)["ciot"]["numero"]


class TestDoTicket(ComCiotDoApp):
	def test_a_transportadora_atribui_o_caminhao_o_ciot_sai_a_viagem_comeca_e_a_nota_usa_o_mesmo_numero(self):
		dono = self.grande()
		v, declarar = self.fechado_com(dono), self.espiar("declarar")
		self.assertIn("CIOT", self.abrir(v["frete"], dono)["faltam"])

		tela = self.escolher(v, dono)
		declarar.assert_not_called()  # a ANTT nunca espera no toque
		self.assertEqual((tela["situacao"], tela["ciot"]["gerando"]), ("Aguardando Motorista", True))
		self.assertIn("CIOT", self.abrir(v["frete"], dono)["faltam"])  # sem a resposta, o caminhão não sai
		self.rodar()

		lida = self.abrir(v["frete"], dono)
		numero = lida["ciot"]["numero"]
		self.assertEqual((len(numero), lida["faltam"], lida["app"], lida["gerando"]), (12, [], None, False))
		mensagem = declarar.call_args.args[1]
		f = frappe.get_doc("Frete", v["frete"])
		self.assertEqual((mensagem["ValorFrete"], [x["Placa"] for x in mensagem["Veiculos"]]), (PISO, [f.placas]))
		self.assertEqual((mensagem["CpfCnpjDestinatario"], mensagem["CpfCnpjContratante"]), (RECEBE, frappe.db.get_value("Empresa", self.empresa.empresa, "cnpj")))
		self.assertEqual(mensagem["OrigemDestino"][0]["Destino"]["CodigoMunicipioDestino"], 3550308)
		self.assertEqual(self.abrir(v["frete"])["ciot"]["numero"], numero)  # o contratante também vê

		self.responder(v, dono.dirige)
		dele = self.ver(v["frete"], dono.dirige)
		dele = self.enviar(self.enviar(dele, ator=dono.dirige), tipo="Saída", ator=dono.dirige)  # a Viagem começou
		gerar = self.espiar("gerar")
		self.autorizar(v, dono)
		nota = self.nota(v)
		self.assertEqual((nota.situacao, nota.ciot, nota.ciot_gerado, nota.ciot_digitado), ("Autorizada", numero, 1, 0), nota.motivo_situacao)
		self.assertIn(numero, next(d for d in nota.documentos if d.tipo == "MDF-e").xml)
		gerar.assert_not_called()

	def test_o_motorista_nao_ve_valor_nem_o_ciot_da_empresa(self):
		dono, v, _numero = self.com_ciot()
		self.responder(v, dono.dirige)
		dele = frappe.as_json(self.ver(v["frete"], dono.dirige))
		for segredo in ("valor", "4400", "piso", RECEBE, "destinatario_documento"):
			self.nao_vaza(segredo, dele)
		for acao in ((ciot.abrir, v["frete"]), (ciot_gerado.gerar, v["frete"], v["placas"]), (atribuicao.opcoes, v["name"])):
			self.recusa(dono.dirige, *acao, erro=frappe.PermissionError)
		self.assertFalse(self.le_pela_api(dono.dirige, "Frete", v["frete"]))

	def test_a_viagem_termina_e_o_ciot_encerra_com_o_ultimo_mdfe(self):
		dono, v, numero = self.com_ciot()
		quem, encerrar = dono.dirige, self.espiar("encerrar")
		self.responder(v, quem)
		dele = self.enviar(self.enviar(self.ver(v["frete"], quem), ator=quem), tipo="Saída", ator=quem)
		self.autorizar(v, dono)
		dele = self.seguir(dele, quem)
		dele = self.enviar(dele, 1, posicao=ENTREGA, ator=quem)
		dele = self.enviar(dele, 1, "Canhoto", posicao=ENTREGA, nome="Maria da Doca", cpf_inicio="123", ator=quem)
		self.limpar_emails()
		self.enviar(dele, 1, "Saída", posicao=ENTREGA, ator=quem)
		self.rodar()

		self.assertEqual(self.linhas(v), [("A encerrar", numero, v["placas"])])  # entregue, e o MDF-e continua aberto
		encerrar.assert_not_called()
		self.assertIn("Encerre o CIOT", self.avisos_por_email(dono))
		self.assertTrue(self.abrir(v["frete"], dono)["a_encerrar"][0]["mdfe_aberto"])

		nota = self.nota(v).name

		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return eventos.pedir_assinado(nota, "Encerrar", {}, dono.navegador.assinar(desafio, "Encerrar", nota))

		self.como(dono, assinado)
		job = {k: x for k, x in self.enfileirar.call_args.kwargs.items() if k in ("nota", "acao", "antes", "dados")}
		self.como(dono, eventos.processar_evento, **job)
		self.rodar()
		self.assertEqual(self.linhas(v), [("Encerrado", numero, v["placas"])])


class TestQuemPode(ComCiotDoApp):
	def test_operador_sem_permissao_atribui_a_tela_diz_quem_gera_e_quem_pode_e_avisado(self):
		dono = self.grande()
		operador = self.convidado(dono)
		v = self.fechado_com(dono)
		tela = self.escolher(v, dono, operador)
		self.assertEqual((tela["situacao"], tela["ciot"]["posso"], tela["ciot"]["quem_emite"]), ("Aguardando Motorista", False, ["Gestor"]))
		self.assertEqual(self.linhas(v), [])
		self.assertIn("Gere o CIOT", self.avisos_por_email(dono))
		self.recusa(operador, ciot_gerado.gerar, v["frete"], v["placas"], RECEBE, erro=frappe.PermissionError)

		self.como(dono, ciot_gerado.gerar, v["frete"], v["placas"], RECEBE)
		self.rodar()
		self.assertEqual(self.linhas(v)[0][0], "Registrado")

	def test_operador_que_pode_emitir_gera_no_toque_de_atribuir(self):
		dono = self.grande()
		operador = self.convidado(dono, pode_emitir=1)
		v = self.fechado_com(dono)
		self.escolher(v, dono, operador)
		self.rodar()
		self.assertEqual(self.linhas(v)[0][0], "Registrado")

	def test_sem_o_documento_de_quem_recebe_atribui_e_a_tela_pede(self):
		dono = self.grande()
		v = self.fechado_com(dono)
		tela = self.escolher(v, dono, destinatario=None)
		self.assertEqual((tela["situacao"], tela["ciot"]["pede_destinatario"], tela["ciot"]["faltam"], self.linhas(v)), ("Aguardando Motorista", True, [], []))
		self.recusa(dono, ciot_gerado.gerar, v["frete"], v["placas"], "123", texto="quem recebe a carga")
		self.recusa(dono, ciot_gerado.gerar, v["frete"], v["placas"], texto="quem recebe a carga")
		self.assertEqual(self.como(dono, ciot_gerado.gerar, v["frete"], v["placas"], RECEBE)["gerando"], True)

	def test_sem_a_chave_pix_a_tela_diz_o_que_falta_e_o_aviso_nao_pede_para_digitar(self):
		dono = self.grande()
		frappe.db.delete("Conta do Contratado", {"transportadora": dono.empresa})
		self.limpar_emails()
		frete = self.aceitar(self.imediato(), dono, veiculo=dono.veiculo)["name"]
		(aviso,) = [a for a in self.avisos_do_frete(dono) if a.assunto == "Falta o CIOT"]
		self.assertIn("O app gera", aviso.texto)
		self.assertEqual(self.abrir(frete, dono)["app"]["faltam"], [ciot_da_viagem.PIX])

	def test_se_quem_paga_e_o_destinatario_o_app_ja_sabe_o_documento(self):
		dono = self.grande()
		v = self.fechado_com(dono, quem_paga="Destinatário")
		self.escolher(v, dono, destinatario=None)
		self.assertEqual(self.linhas(v)[0][0], "Gerando")

	def test_pagamento_por_transferencia_continua_com_o_numero_digitado(self):
		dono = self.grande()
		v = self.fechado_com(dono, forma_de_pagamento="Transferência bancária")
		self.assertIsNone(self.escolher(v, dono)["ciot"])
		self.assertEqual(self.registrar(v["frete"], ator=dono)["ciot"]["numero"], "123456789012")
		self.assertEqual(self.linhas(v)[0][0], "Registrado")

	def test_o_contratante_e_quem_nao_e_do_frete_nao_geram(self):
		dono = self.grande()
		v = self.fechado_com(dono)
		for ator in (self.empresa, self.eu):
			self.recusa(ator, ciot_gerado.gerar, v["frete"], v["placas"], RECEBE, erro=frappe.PermissionError)


class TestUmSo(ComCiotDoApp):
	def test_dois_toques_juntos_pedem_um_ciot_so(self):
		dono = self.grande()
		v = self.fechado_com(dono)
		self.ao_mesmo_tempo([(dono, "rota.frete.ciot_gerado.gerar", {"frete": v["frete"], "placas": v["placas"], "destinatario": RECEBE})] * 2, [("Carga", v["carga"])])
		frappe.db.rollback()
		self.assertEqual([x[0] for x in self.linhas(v)], ["Gerando"])
		self.assertEqual(frappe.db.count(ciot_da_viagem.DOCTYPE), 1)

	def test_o_toque_repetido_e_outro_motorista_no_mesmo_caminhao_nao_geram_outro(self):
		dono, v, numero = self.com_ciot()
		self.escolher(v, dono)
		self.atribuir(v, self.motorista(dono), dono)
		self.rodar()
		self.assertEqual(self.linhas(v), [("Registrado", numero, v["placas"])])

	def test_enquanto_gera_ninguem_digita_por_cima(self):
		dono = self.grande()
		v = self.fechado_com(dono)
		self.escolher(v, dono)
		self.recusa(dono, ciot.registrar, v["frete"], OUTRO, v["placas"], texto="Espere a resposta")

	def test_a_resposta_que_a_fila_perdeu_chega_pelo_job(self):
		dono = self.grande()
		v = self.fechado_com(dono)
		self.escolher(v, dono)
		ciot_da_viagem.trabalhar(frappe.db.get_value(ciot_da_viagem.DOCTYPE, {}))
		self.enfileirar.reset_mock()
		ciot_gerado.conferir()
		self.assertEqual(self.linhas(v)[0][0], "Registrado")

	def test_gerador_fora_a_tela_diz_o_motivo_e_da_para_gerar_de_novo_ou_digitar(self):
		dono = self.grande()
		v = self.fechado_com(dono)
		self.escolher(v, dono)
		self.antt("Gerador fora")
		self.rodar()
		self.assertIn("gerador do CIOT não respondeu", self.abrir(v["frete"], dono)["app"]["recusado"])
		self.assertIn("O CIOT não saiu", self.avisos_por_email(dono))
		self.assertNotIn("não respondeu", " ".join(frappe.get_all("E-mail Simulado", {"destino": dono.email}, pluck="texto")))  # o motivo, só no app
		self.assertIn("não respondeu", str(self.como(dono, avisos.meus)["avisos"]))
		self.como(dono, ciot_gerado.gerar, v["frete"], v["placas"])  # o destinatário já está no Frete
		self.rodar()
		self.assertEqual([x[0] for x in self.linhas(v)], ["Recusado", "Registrado"])


class TestEquiparada(ComCiotDoApp):
	def test_a_314_passa_a_pedir_o_numero_ao_contratante_tambem_nos_fretes_ja_fechados_sem_ciot(self):
		dono = self.grande()
		v = self.fechado_com(dono)
		outro = self.aceitar(self.imediato(paradas=self.noutra_semana(1)), dono, veiculo=dono.outro)["name"]
		self.limpar_emails()
		self.escolher(v, dono)
		self.antt("Rejeição 314")
		self.rodar()

		self.assertEqual(frappe.db.get_value("Empresa", dono.empresa, "ciot_equiparada"), 1)
		for frete in (v["frete"], outro):
			tela = self.abrir(frete)
			self.assertEqual((tela["quem_gera"], tela["sou_eu"], tela["ciot"]), ("Contratante", True, None))
		self.assertEqual(self.avisos_por_email(self.empresa).count("Mudou quem gera o CIOT"), 2)
		self.assertEqual(self.registrar(v["frete"])["faltam"], [])  # o contratante digita, e a Viagem pode começar


class TestTrocar(ComCiotDoApp):
	def trocar(self, dono, v):
		return self.como(dono, ciot.trocar_caminhao, v["frete"], dono.outro)

	def test_trocar_o_caminhao_cancela_o_ciot_e_gera_outro(self):
		dono, v, antes = self.com_ciot()
		cancelar = self.espiar("cancelar")
		self.trocar(dono, v)
		self.rodar()
		velha, nova = self.linhas(v)
		self.assertEqual((velha, nova[0]), (("Cancelado", antes, v["placas"]), "Registrado"))
		self.assertNotEqual(nova[1:], (antes, v["placas"]))
		self.assertIn("Troca do caminhão", cancelar.call_args.args[1]["MotivoCancelamento"])

	def test_na_atribuicao_com_outro_caminhao_tambem(self):
		dono, v, antes = self.com_ciot()
		self.escolher(v, dono, veiculo=dono.outro)
		self.rodar()
		self.assertEqual([x[0] for x in self.linhas(v)], ["Cancelado", "Registrado"])

	def test_se_a_antt_recusar_o_cancelamento_fica_a_encerrar_e_quem_emite_encerra(self):
		dono, v, antes = self.com_ciot()
		self.trocar(dono, v)
		pedidos = [c for c in self.enfileirar.call_args_list if c.args and c.args[0] is ciot_da_viagem.trabalhar]
		self.antt("Rejeição 221")  # a do cancelamento, que entrou primeiro na fila
		self.assertEqual(len(pedidos), 2)
		self.rodar()
		self.assertEqual([x[0] for x in self.linhas(v)], ["A encerrar", "Registrado"])
		self.assertIn("Encerre o CIOT", self.avisos_por_email(dono))
		(linha_,) = self.abrir(v["frete"], dono)["a_encerrar"]
		self.assertIn("221", linha_["motivo"])
		self.recusa(self.convidado(dono), ciot_gerado.encerrar, v["frete"], linha_["referencia"], erro=frappe.PermissionError)

		self.como(dono, ciot_gerado.encerrar, v["frete"], linha_["referencia"])
		self.rodar()
		self.assertEqual([x[0] for x in self.linhas(v)], ["Encerrado", "Registrado"])

	def test_quem_nao_emite_troca_o_app_cancela_o_que_gerou_e_quem_emite_gera_o_outro(self):
		dono, v, _antes = self.com_ciot()
		operador = self.convidado(dono)
		self.limpar_emails()
		self.como(operador, ciot.trocar_caminhao, v["frete"], dono.outro)
		self.rodar()
		self.assertEqual([x[0] for x in self.linhas(v)], ["Cancelado"])
		self.assertIn("Gere o CIOT", self.avisos_por_email(dono))
		self.como(dono, ciot_gerado.gerar, v["frete"], self.abrir(v["frete"], dono)["placas"])
		self.rodar()
		self.assertEqual([x[0] for x in self.linhas(v)], ["Cancelado", "Registrado"])

	def test_trocar_enquanto_gera_nao_leva_o_primeiro_a_antt(self):
		dono = self.grande()
		v, gerar = self.fechado_com(dono), self.espiar("gerar")
		self.escolher(v, dono)
		self.trocar(dono, v)
		self.rodar()
		self.assertEqual([x[0] for x in self.linhas(v)], ["Cancelado", "Registrado"])
		self.assertEqual(gerar.call_count, 1)


class TestCancelarOFrete(ComCiotDoApp, ComCancelamento):
	def carregado(self):
		dono, v, numero = self.com_ciot()
		self.responder(v, dono.dirige)
		dele = self.enviar(self.enviar(self.ver(v["frete"], dono.dirige), ator=dono.dirige), tipo="Saída", ator=dono.dirige)
		self.limpar_emails()
		return dono, dele, numero

	def test_antes_da_coleta_o_app_cancela_na_antt_e_nao_pede_nada_no_parceiro(self):
		dono, v, numero = self.com_ciot()
		cancelar = self.espiar("cancelar")
		self.limpar_emails()
		self.cancelar(v, "Carga cancelada")
		textos = " ".join(a.texto for a in self.avisos_do_frete(dono))
		self.assertIn("O app está cancelando na ANTT", textos)
		self.assertNotIn("parceiro", textos)
		self.recusa(dono, ciot.cancelei, v["frete"], numero)  # não é da pessoa marcar
		self.rodar()
		self.assertEqual(self.linhas(v), [("Cancelado", numero, v["placas"])])
		self.assertIn("Frete cancelado", cancelar.call_args.args[1]["MotivoCancelamento"])

	def test_se_a_antt_recusar_fica_a_encerrar_e_quem_emite_encerra_no_frete_cancelado(self):
		dono, v, numero = self.com_ciot()
		self.cancelar(v, "Carga cancelada")
		self.limpar_emails()
		self.antt("Rejeição 221")
		self.rodar()
		self.assertEqual(self.linhas(v)[0][0], "A encerrar")
		self.assertIn("Encerre o CIOT", self.avisos_por_email(dono))
		self.como(dono, ciot_gerado.encerrar, v["frete"], self.abrir(v["frete"], dono)["a_encerrar"][0]["referencia"])
		self.rodar()
		self.assertEqual(self.linhas(v), [("Encerrado", numero, v["placas"])])

	def test_com_o_ciot_ainda_na_fila_nada_vai_a_antt(self):
		dono = self.grande()
		v, gerar = self.fechado_com(dono), self.espiar("gerar")
		self.escolher(v, dono)
		self.cancelar(v, "Carga cancelada")
		self.rodar()
		self.assertEqual(self.linhas(v)[0][0], "Cancelado")
		gerar.assert_not_called()

	def test_depois_da_coleta_o_ciot_nao_se_cancela_fica_a_encerrar(self):
		dono, v, numero = self.carregado()
		cancelar = self.espiar("cancelar")
		self.cancelar(v, "Carga cancelada")
		self.rodar()
		self.assertEqual(self.linhas(v), [("A encerrar", numero, v["placas"])])
		cancelar.assert_not_called()
		self.assertIn("Encerrar na ANTT", " ".join(a.texto for a in self.avisos_do_frete(dono)))

	def test_o_cancelamento_pendente_nao_mexe_no_ciot_e_desfeito_a_viagem_segue_com_ele(self):
		dono, v, numero = self.carregado()
		self.autorizar(v, dono)
		self.cancelar(v, "Carga cancelada")
		self.rodar()
		self.assertEqual((self.situacao("Frete", v["frete"]), self.linhas(v)[0][0]), ("Cancelamento pendente", "Registrado"))
		frappe.db.set_value(cancelamento.DOCTYPE, {"frete": v["frete"]}, {"situacao": "Aberta"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		c = frappe.get_doc(cancelamento.DOCTYPE, {"frete": v["frete"]})
		c.update({"situacao": "Desfeito", "resposta": "Conferi com os dois lados."})
		c.save()  # a equipe, no Desk
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.rodar()
		self.assertEqual((self.situacao("Frete", v["frete"]), self.linhas(v)), ("Em execução", [("Registrado", numero, v["placas"])]))
		self.assertEqual(ciot_da_viagem.ler(f"{v['frete']}/ciot/1")["situacao"], "Declarado")
		self.assertEqual(self.seguir(v, dono.dirige)["situacao"], "Em trânsito")
