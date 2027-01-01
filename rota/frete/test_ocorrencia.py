"""A Ocorrência, a Viagem interrompida e o recurso (#109), pelas ações públicas e pelo Desk, com o MariaDB de verdade.

João (`self.eu`) é o TAC que leva; Lima (`self.empresa`) contrata, e quem age é o Gestor dela. A rota tem 780 km, e a tabela
fictícia do piso é R$ 5,00 por km mais R$ 500,00 de carga e descarga.
"""

import base64
import hashlib
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, get_datetime, now_datetime, today

from rota.frete import cancelamento, ciot, externo, filas, ocorrencia, recurso, trajeto
from rota.frete.test_cancelamento import A_390_KM, ComTrecho
from rota.frete.test_externo import ComExterno
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_pagamento import FINAL
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_repasse import ComRepasse
from rota.frete.test_viagem import ENTREGA, jpeg, relogios

DOCTYPE, RECURSO = "Ocorrencia", "Recurso do Frete"
A_78_KM = {**A_390_KM, "latitude": -16.68 - 78 / 111.32}


class ComOcorrencia(ComTrecho):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Alerta", {"alvo": "Recursos do Frete"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		super().tearDown()

	def limpar_emails(self):
		super().limpar_emails()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a recusa que vier depois desfaz o que não foi gravado

	def ocorrer(self, v, tipo="Pane", ator=None, imagem=None, atras=0, id_local=None, **dados):
		foto = imagem or jpeg()
		corpo = {
			"descricao": "O motor fundiu na subida.", "foto": base64.b64encode(foto).decode(), "foto_hash": hashlib.sha256(foto).hexdigest(),
			"relogios": relogios(atras), "id_local": id_local or frappe.generate_hash(), "posicao": A_390_KM, **dados,
		}  # fmt: skip
		return self.como(ator or self.eu, ocorrencia.abrir, v["name"], tipo, **corpo)

	def ver_ocorrencias(self, v, ator=None):
		return self.como(ator or self.empresa, ocorrencia.ver, v["frete"])

	def interrompida(self, valor=6000, onde=A_390_KM, semana=0, **dados):
		"""Parada no meio da estrada, 3 horas depois de sair. Volta (Viagem, nome da Ocorrência). `semana`: a do segundo Frete do
		mesmo Caminhoneiro, que de tarde já não caberia na agenda desta."""
		v = self.em_390_km(valor, **({"paradas": self.noutra_semana(semana)} if semana else {}))
		tela = self.ocorrer(v, posicao=onde, **dados)
		self.limpar_emails()
		return v, tela["ocorrencias"][0]["name"]

	def concluir(self, nome, ator=None, **dados):
		return self.como(ator or self.empresa, ocorrencia.concluir_parcial, nome, **dados)

	def do_ciot(self, v):
		return frappe.db.get_value("CIOT do Frete", {"parent": v["frete"]}, "situacao")

	def guarda_os_pontos(self, v):
		return frappe.db.get_value("Viagem", v["name"], "guardar_pontos")

	def recorrer(self, v, motivo="O caminhão rodou mais do que isso.", ator=None):
		return self.como(ator or self.eu, recurso.recorrer, v["frete"], motivo)

	def decidir_recurso(self, v, situacao, **dados):
		"""A pessoa da equipe, no formulário do Desk."""
		frappe.set_user("Administrator")
		doc = frappe.get_doc(RECURSO, {"frete": v["frete"]})
		doc.update({"situacao": situacao, "resposta": "Os pontos do trajeto confirmam.", **dados})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return doc

	def numeros(self, v, ator=None):
		return tuple(self.acerto(v, ator)["acerto"][k] for k in ("trecho", "devido", "recebido", "diferenca", "quem_paga"))


class TestAbrir(ComOcorrencia):
	def test_o_caminhoneiro_abre_com_foto_a_viagem_para_e_a_empresa_e_avisada_sem_encerrar_o_ciot(self):
		v = self.em_390_km()
		self.limpar_emails()
		foto = jpeg("blue")
		tela = self.ocorrer(v, imagem=foto)
		(o,) = tela["ocorrencias"]
		self.assertEqual((tela["situacao"], o["tipo"], o["parada_agora"], o["foto"], o["situacao"]), ("Interrompida", "Pane", True, True, "Aberta"))
		self.assertEqual(frappe.db.get_value(DOCTYPE, o["name"], "foto_hash"), hashlib.sha256(foto).hexdigest())
		self.assertEqual((self.do_ciot(v), self.nota(v).situacao, self.do_frete(v)[0]), ("Registrado", "Autorizada", "Em execução"))
		(aviso,) = self.avisos_do_frete()
		self.assertEqual((aviso["assunto"], self.avisos_por_email(self.eu)), ("A Viagem parou", []))
		for segredo in ("motor", "Pane", "R$", "6.000", self.eu.email):
			self.assertNotIn(segredo, aviso["texto"])
		para_fazer = " ".join(self.ver_ocorrencias(v)["o_que_fazer"])
		self.assertIn("CIOT continua aberto", para_fazer)
		self.assertIn("MDF-e", para_fazer)

	def test_a_frase_do_ciot_diz_quando_a_antt_encerra_sozinha_e_nao_fala_em_retificar(self):
		"""Uma carga só é lotação: o art. 18 da Portaria SUROC 6/2026 encerra em 5 dias, e não fala em retificar."""
		v, _nome = self.interrompida()
		fim = self.como(self.empresa, ciot.abrir, v["frete"])["ciot"]["fim_previsto"]
		comeco = "O CIOT continua aberto: parar a Viagem não o encerra. Se ninguém encerrar, a ANTT encerra sozinha 5 dias depois do término previsto"
		for ator in (self.empresa, self.eu):
			self.assertEqual(self.ver_ocorrencias(v, ator)["o_que_fazer"][0], f"{comeco} ({fim:%d/%m/%Y}).")
		frappe.db.set_value("CIOT do Frete", {"parent": v["frete"]}, "fim_previsto", None)
		self.assertEqual(self.ver_ocorrencias(v)["o_que_fazer"][0], f"{comeco}.")
		for dias, continua in ((-5, True), (-6, False)):  # passado o prazo, o app não afirma que continua aberto
			frappe.db.set_value("CIOT do Frete", {"parent": v["frete"]}, "fim_previsto", add_days(today(), dias))
			frase = self.ver_ocorrencias(v)["o_que_fazer"][0]
			self.assertEqual("continua aberto" in frase, continua, frase)
			self.assertEqual("já pode ter encerrado" in frase, not continua, frase)
		self.assertNotIn("retifica", " ".join(self.ver_ocorrencias(v)["o_que_fazer"]))

	def test_a_foto_e_dos_dois_lados_e_de_mais_ninguem(self):
		v, nome = self.interrompida(imagem=jpeg("blue"))
		for ator in (self.eu, self.empresa):
			self.como(ator, ocorrencia.foto, nome)
			self.assertEqual(frappe.local.response.filecontent, jpeg("blue"))
		self.recusa("não é seu", self.outro_tac(), ocorrencia.foto, nome, erro=frappe.PermissionError)
		self.recusa("não é seu", self.gestor(), ocorrencia.ver, v["frete"], erro=frappe.PermissionError)

	def test_sem_sinal_entra_com_a_hora_refeita_e_o_mesmo_registro_nao_conta_duas_vezes(self):
		v = self.em_390_km()
		for _vez in range(2):
			tela = self.ocorrer(v, atras=90, id_local="do-aparelho")
		(o,) = tela["ocorrencias"]
		self.assertTrue(o["offline"])
		self.assertLess(abs((get_datetime(o["hora"]) - add_to_date(now_datetime(), minutes=-90)).total_seconds()), 5)
		self.assertIn("Sem sinal", o["motivos"])

	def test_atraso_avaria_e_o_que_a_empresa_abre_nao_param_a_viagem(self):
		v = self.em_390_km()
		self.assertEqual(self.ocorrer(v, "Atraso")["situacao"], "Em trânsito")
		self.assertEqual(self.ocorrer(v, "Avaria", descricao="Caixa molhada")["situacao"], "Em trânsito")
		self.limpar_emails()
		self.assertEqual(self.ocorrer(v, "Acidente", ator=self.empresa)["situacao"], "Em trânsito")
		self.assertEqual((self.avisos_por_email(self.eu), self.avisos_por_email(self.empresa)), (["Ocorrência nova"], []))

	def test_antes_de_sair_da_coleta_a_pane_so_registra(self):
		v = self.carregar()
		self.assertEqual(self.ocorrer(v)["situacao"], "Carregado")
		self.assertFalse(self.ver_ocorrencias(v)["ocorrencias"][0]["interrompeu"])

	def test_o_que_nao_se_aceita(self):
		v = self.em_390_km()
		for texto, tipo, dados in (("Escolha o que", "Fome", {}), ("Conte o que", "Pane", {"descricao": " "}), ("não é desta Viagem", "Pane", {"parada": "outra"})):
			with self.assertRaisesRegex(frappe.ValidationError, texto):
				self.ocorrer(v, tipo, **dados)
			frappe.db.rollback()

	def test_a_viagem_que_ainda_nao_comecou_nao_tem_ocorrencia(self):
		with self.assertRaisesRegex(frappe.ValidationError, "já começou"):
			self.ocorrer(self.iniciar())

	def test_o_boletim_do_roubo_entra_depois(self):
		v, nome = self.interrompida(tipo="Roubo ou furto", descricao="Levaram a carga")
		self.assertTrue(self.ver_ocorrencias(v, self.eu)["ocorrencias"][0]["pede_boletim"])
		self.recusa("quem leva a carga", self.empresa, ocorrencia.informar_boletim, nome, "1")
		(o,) = self.como(self.eu, ocorrencia.informar_boletim, nome, " 123/2026 ")["ocorrencias"]
		self.assertEqual((o["boletim"], o["pede_boletim"]), ("123/2026", False))


class TestRetomar(ComOcorrencia):
	def test_o_caminhao_segue_a_viagem_volta_a_andar_e_entrega_normalmente(self):
		v, nome = self.interrompida()
		self.recusa("Quem diz", self.empresa, ocorrencia.retomar, v["name"], erro=frappe.PermissionError)
		for _vez in range(2):  # o segundo toque não muda nada
			tela = self.como(self.eu, ocorrencia.retomar, v["name"], relogios=relogios())
		self.assertEqual((tela["situacao"], self.avisos_por_email(self.empresa)), ("Em trânsito", ["A Viagem seguiu"]))
		self.recusa("não está mais parada", self.empresa, ocorrencia.concluir_parcial, nome)
		v = self.enviar(self.canhoto(self.enviar(self.ver(v["frete"]), 1, posicao=ENTREGA)), 1, "Saída", posicao=ENTREGA)
		self.assertEqual((v["situacao"], self.do_frete(v)[0]), ("Entregue", "Concluído"))
		self.assertEqual(self.guarda_os_pontos(v), 1)  # a Ocorrência continua aberta até a Empresa encerrar
		self.recusa("Só o Gestor", self.eu, ocorrencia.encerrar, nome, "ok", erro=frappe.PermissionError)
		(o,) = self.como(self.empresa, ocorrencia.encerrar, nome, "Trocou a mangueira e seguiu")["ocorrencias"]
		self.assertEqual((o["situacao"], o["resolucao"], self.guarda_os_pontos(v)), ("Encerrada", "Trocou a mangueira e seguiu", 0))

	def test_parou_no_patio_da_entrega_e_volta_para_a_entrega(self):
		v = self.enviar(self.em_390_km(), 1, posicao=ENTREGA)
		self.assertEqual(self.ocorrer(v, posicao=ENTREGA)["situacao"], "Interrompida")
		self.assertEqual(self.como(self.eu, ocorrencia.retomar, v["name"])["situacao"], "Na entrega")

	def test_parada_nao_recebe_registro_nem_se_encerra_antes_da_escolha(self):
		v, nome = self.interrompida()
		with self.assertRaises(frappe.ValidationError):
			self.enviar(v, 1, posicao=ENTREGA)
		frappe.db.rollback()
		self.recusa("está parada por esta Ocorrência", self.empresa, ocorrencia.encerrar, nome, "ok")


class TestConclusaoParcial(ComOcorrencia):
	def test_viagem_quebrada_na_metade_paga_metade_do_trecho_ou_o_piso_dos_km_rodados_se_ele_for_maior(self):
		for semana, (valor, esperado) in enumerate(((6000, (3000, 2450, 3000)), (PISO, (2200, 2450, 2450)))):
			with self.subTest(valor):
				v, nome = self.interrompida(valor, semana=semana)
				conta_ = self.concluir(nome)["ocorrencias"][0]["conta"]
				self.assertEqual((conta_["km"], conta_["km_total"], conta_["ate_onde"]), (390, 780, "onde a Viagem parou"))
				self.assertEqual((conta_["valor_do_trecho"], conta_["piso_do_trecho"], conta_["valor_devido"]), esperado)
				self.encerrada(self.nota(v).name)

	def test_o_frete_conclui_o_ciot_fica_a_encerrar_e_os_dois_lados_sabem_o_que_fazer(self):
		v, nome = self.interrompida()
		self.recusa("Só o Gestor", self.eu, ocorrencia.concluir_parcial, nome, erro=frappe.PermissionError)
		for _vez in range(2):
			tela = self.concluir(nome, resolucao="Outro caminhão leva o resto")
		self.assertEqual((tela["situacao"], self.do_frete(v)[0], self.do_ciot(v)), ("Entregue", "Concluído", "A encerrar"))
		self.assertEqual((tela["ocorrencias"][0]["situacao"], tela["ocorrencias"][0]["caminho"]), ("Encerrada", "Conclusão parcial"))
		para_fazer = " ".join(tela["o_que_fazer"])
		self.assertIn("encerra o MDF-e no município onde o caminhão parou", para_fazer)
		self.assertIn("CIOT ainda precisa ser encerrado", para_fazer)
		self.assertEqual(self.avisos_por_email(self.eu), ["A Viagem terminou no caminho"])
		self.assertEqual(self.guarda_os_pontos(v), 0)
		self.recusa("não está mais|não dá para seguir", self.eu, ocorrencia.retomar, v["name"])

	def test_o_que_falta_pagar_e_so_o_trecho(self):
		v, nome = self.interrompida()
		self.marcar(v, "Adiantamento")
		self.concluir(nome)
		self.assertEqual((self.parcela(v, FINAL)["valor"], self.parcela(v, FINAL, self.empresa)["valor"]), (1200, 1200))
		self.assertIsNone(self.acerto(v)["acerto"])  # as parcelas já dizem tudo
		self.marcar(v, FINAL)
		self.assertEqual(self.parcela(v, FINAL)["situacao"], "Recebido")

	def test_adiantamento_maior_que_o_devido_vira_valor_a_acertar(self):
		v, nome = self.interrompida(onde=A_78_KM)  # 78 km: R$ 600,00 de trecho, com o piso de R$ 890,00
		self.marcar(v, "Adiantamento")
		self.concluir(nome)
		for ator in (self.eu, self.empresa):
			self.assertEqual(self.numeros(v, ator), (890, 890, 1800, 910, "Contratado"))
		self.assertEqual(self.parcela(v, "Adiantamento")["situacao"], "Recebido")  # nada se desfaz
		p = self.parcela(v, FINAL)
		self.assertEqual((p["valor"], p["pode_recebi"], p["pode_nao_recebi"]), (0, False, False))

	def test_adiantamento_que_ainda_nao_saiu_nao_passa_do_devido(self):
		v, nome = self.interrompida(onde=A_78_KM)
		self.concluir(nome)
		self.assertEqual((self.parcela(v, "Adiantamento")["valor"], self.parcela(v, FINAL)["valor"]), (890, 0))

	def test_sem_lugar_provado_espera_o_encerramento_do_mdf_e_e_nao_inventa_valor(self):
		self.com_a_tabela_de_cep()
		v = self.em_390_km()  # a localização do trajeto está ligada, mas a pessoa só concordou em usá-la no cancelamento
		nome = self.ocorrer(v, posicao=None)["ocorrencias"][0]["name"]
		self.assertEqual(self.concluir(nome)["ocorrencias"][0]["conta"], {"estado": "A fazer"})
		self.assertFalse(self.parcela(v, FINAL)["pode_recebi"])
		self.evento(v, "Encerrar", local={"uf": "GO", "cod_mun": "5208707"})
		ocorrencia.acompanhar()
		conta_ = self.ver_ocorrencias(v)["ocorrencias"][0]["conta"]
		self.assertEqual((conta_["estado"], conta_["ate_onde"]), ("Feita", "GOIANIA/GO, onde o MDF-e foi encerrado"))

	def test_com_o_servidor_de_rota_fora_do_ar_o_job_faz_a_conta_depois(self):
		v, nome = self.interrompida()
		with patch.object(trajeto.Simulado, "trechos", side_effect=ConnectionError):
			self.assertEqual(self.concluir(nome)["ocorrencias"][0]["conta"], {"estado": "A fazer"})
		ocorrencia.acompanhar()
		self.assertEqual(self.ver_ocorrencias(v)["ocorrencias"][0]["conta"]["valor_devido"], 3000)

	def test_a_entrega_concluida_vale_inteira_na_conta(self):
		"""Hoje a Carga só tem uma entrega (#115): a conta já mede a rota que passa pelas feitas."""
		v, nome = self.interrompida()
		f, doc = frappe.get_doc("Frete", v["frete"]), frappe.get_doc("Viagem", v["name"])
		doc.paradas[-1].saiu_em = now_datetime()  # fechada, e o caminhão seguiu para outra que não aconteceu
		with patch.object(trajeto, "distancia", return_value=(500, None)) as rota:
			conta_ = cancelamento.conta_do_trecho(f, doc, now_datetime(), now_datetime(), None, False)
		self.assertEqual((len(rota.call_args.args[0]), conta_["km"]), (3, 500))


class TestCancelamento(ComOcorrencia):
	def test_a_empresa_que_cancela_paga_o_trecho_e_a_volta(self):
		v, nome = self.interrompida()
		self.assertTrue(self.tela(v)["na_estrada"])
		conta_ = self.cancelar(v)["cancelamento"]["conta"]
		self.assertEqual((conta_["ate_onde"], conta_["valor_devido"]), ("onde a Viagem parou", 3000))
		self.assertEqual(conta_["volta"], {"destino": "Goiânia/GO", "km": 390, "valor": 3000, "novo_destino": False})
		(o,) = self.ver_ocorrencias(v)["ocorrencias"]
		self.assertEqual((o["situacao"], o["caminho"]), ("Encerrada", "Cancelamento"))
		self.evento(v, "Encerrar", local={"uf": "MG", "cod_mun": "3170206"})
		self.assertEqual(self.situacao("Viagem", v["name"]), "Cancelada")
		self.assertEqual(self.numeros(v), (3000, 6000, 0, 6000, "Contratante"))

	def test_a_volta_nao_fica_abaixo_do_piso_do_deslocamento_sem_repetir_a_carga_e_descarga(self):
		v, _nome = self.interrompida(PISO)
		f = frappe.get_doc("Frete", v["frete"])
		self.assertEqual(cancelamento.valor_da_volta(f, 390), 2200)  # o valor por km do Frete, maior que 390 x 5,00
		f.valor = 3000
		self.assertEqual(cancelamento.valor_da_volta(f, 390), 1950)

	def test_o_novo_destino_troca_a_volta(self):
		self.com_a_tabela_de_cep()
		v, _nome = self.interrompida()
		self.recusa("Não achamos o CEP", self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada", "99999-999")
		volta = self.como(self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada", "01000-000")["cancelamento"]["conta"]["volta"]
		self.assertEqual((volta["destino"].upper(), volta["novo_destino"]), ("SAO PAULO/SP", True))
		self.assertGreater(volta["valor"], 0)

	def test_no_roubo_nao_ha_o_que_levar_de_volta(self):
		v, _nome = self.interrompida(tipo="Roubo ou furto")
		self.assertFalse(self.tela(v)["na_estrada"])
		self.assertIsNone(self.cancelar(v)["cancelamento"]["conta"]["volta"])

	def test_no_roubo_nao_se_espera_a_devolucao_nem_a_carga_volta_ao_mural(self):
		v, _nome = self.interrompida(tipo="Roubo ou furto")
		self.assertFalse(self.cancelar(v)["cancelamento"]["espera_devolucao"])
		self.evento(v, "Encerrar", local={"uf": "MG", "cod_mun": "3170206"})
		self.assertEqual(self.do_frete(v)[0], "Cancelado")
		self.assertEqual(self.situacao("Carga", frappe.db.get_value("Frete", v["frete"], "carga")), "Contratada")
		self.assertEqual(self.do_ciot(v), "A encerrar")  # depois da coleta não se cancela
		self.recusa("não espera a devolução", self.empresa, cancelamento.devolvida, v["frete"])

	def test_cancelamento_desfeito_devolve_a_escolha_a_empresa(self):
		v, nome = self.interrompida()
		self.cancelar(v)
		self.recusa("cancelamento pendente", self.eu, ocorrencia.retomar, v["name"])
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Cancelamento do Frete", {"frete": v["frete"]})
		doc.update({"situacao": cancelamento.ABERTA})
		doc.db_set("situacao", cancelamento.ABERTA)
		doc = frappe.get_doc("Cancelamento do Frete", doc.name)
		doc.update({"situacao": cancelamento.DESFEITO, "resposta": "O MDF-e seguiu valendo."})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		(o,) = self.ver_ocorrencias(v)["ocorrencias"]
		self.assertEqual((o["situacao"], o["pode_escolher"], self.guarda_os_pontos(v)), ("Aberta", True, 1))
		self.assertEqual(self.concluir(nome)["situacao"], "Entregue")


class TestAvaria(ComOcorrencia):
	def avaria(self, tipo="Avaria"):
		v = self.em_390_km()
		return v, self.ocorrer(v, tipo, descricao="Dez caixas molhadas")["ocorrencias"][0]["name"]

	def test_avaria_so_vale_com_o_acordo_dos_dois_lados_e_nunca_sai_do_frete(self):
		v, nome = self.avaria()
		self.assertIsNone(self.ver_ocorrencias(v)["ocorrencias"][0]["acordo"])
		self.limpar_emails()
		self.como(self.empresa, ocorrencia.propor, nome, 400)
		self.assertEqual(self.acerto(v)["avarias"], [])  # proposta não é dívida
		self.assertEqual(self.avisos_por_email(self.eu), ["Valor proposto na Ocorrência"])
		self.recusa("é o outro lado", self.empresa, ocorrencia.responder, nome, 1, 400, erro=frappe.PermissionError)
		self.recusa("mudou para R\\$ 400,00", self.eu, ocorrencia.responder, nome, 1, 300)
		self.recusa("sem resposta", self.empresa, ocorrencia.encerrar, nome, "ok")
		(o,) = self.como(self.eu, ocorrencia.responder, nome, 1, 400)["ocorrencias"]
		self.assertEqual((o["acordo"]["situacao"], o["acordo"]["valor"]), ("Acordado", 400))
		for ator in (self.eu, self.empresa):
			frete = self.acerto(v, ator)
			self.assertEqual([(a["tipo"], a["valor"]) for a in frete["avarias"]], [("Avaria", 400)])
			self.assertEqual([p["valor"] for p in frete["parcelas"]], [1800, 4200])  # o frete inteiro
		self.recusa("já tem acordo", self.empresa, ocorrencia.propor, nome, 900)

	def test_recusada_nada_se_deve_e_da_para_propor_de_novo(self):
		v, nome = self.avaria("Falta")
		self.como(self.empresa, ocorrencia.propor, nome, 400)
		(o,) = self.como(self.eu, ocorrencia.responder, nome, 0, 400)["ocorrencias"]
		self.assertEqual((o["acordo"]["situacao"], o["pode_propor"], self.acerto(v)["avarias"]), ("Recusado", True, []))
		self.como(self.eu, ocorrencia.propor, nome, 100)
		self.como(self.empresa, ocorrencia.responder, nome, 1, 100)
		self.assertEqual(self.acerto(v)["avarias"][0]["valor"], 100)

	def test_a_avaria_nao_muda_o_trecho_da_viagem_que_parou(self):
		v, nome = self.interrompida()
		avaria = next(o["name"] for o in self.ocorrer(v, "Avaria")["ocorrencias"] if o["tipo"] == "Avaria")
		self.como(self.empresa, ocorrencia.propor, avaria, 500)
		self.como(self.eu, ocorrencia.responder, avaria, 1, 500)
		self.concluir(nome)
		self.assertEqual((self.parcela(v, "Adiantamento")["valor"], self.parcela(v, FINAL)["valor"]), (1800, 1200))
		self.assertEqual(self.acerto(v)["avarias"][0]["valor"], 500)

	def test_so_avaria_e_falta_tem_acordo_e_o_operador_nao_acerta_valor(self):
		_v, nome = self.interrompida()
		self.recusa("Só avaria e falta", self.empresa, ocorrencia.propor, nome, 100)
		frappe.db.set_value("Membro da Empresa", {"empresa": self.empresa.empresa}, "papel", "Operador")
		self.recusa("Só o Caminhoneiro ou o Gestor", self.empresa, ocorrencia.propor, nome, 100, erro=frappe.PermissionError)
		frappe.db.set_value("Membro da Empresa", {"empresa": self.empresa.empresa}, "papel", "Operador")  # a recusa desfez
		self.recusa("Só o Gestor", self.empresa, ocorrencia.concluir_parcial, nome, erro=frappe.PermissionError)


class TestRecurso(ComOcorrencia):
	def terminada(self, **dados):
		v, nome = self.interrompida(**dados)
		self.concluir(nome)
		self.limpar_emails()
		return v

	def test_o_contratado_recorre_em_48_horas_e_a_plataforma_decide_em_4(self):
		v = self.terminada()
		r = self.ver_ocorrencias(v, self.eu)["recurso"]
		self.assertEqual((r["pode"], r["pedido"]), (True, None))
		self.assertFalse(self.ver_ocorrencias(v)["recurso"]["pode"])
		self.recusa("Só quem leva", self.empresa, recurso.recorrer, v["frete"], "Não", erro=frappe.PermissionError)
		for _vez in range(2):
			pedido = self.recorrer(v)["pedido"]
		self.assertEqual((get_datetime(pedido["decidir_ate"]) - get_datetime(pedido["pedido_em"])).total_seconds(), 4 * 3600)
		self.assertEqual((self.avisos_por_email(self.empresa), self.guarda_os_pontos(v)), (["Recurso do Contratado"], 1))
		self.assertEqual(self.do_frete(v)[0], "Concluído")  # a carga segue: o recurso não desfaz a escolha

	def test_depois_de_48_horas_nao_se_recorre(self):
		v = self.terminada()
		with self.freeze_time(add_to_date(now_datetime(), hours=48, minutes=1)):
			self.assertFalse(self.ver_ocorrencias(v, self.eu)["recurso"]["pode"])
			self.recusa("O prazo para recorrer", self.eu, recurso.recorrer, v["frete"], "Rodei mais")

	def test_as_48_horas_contam_de_quando_a_conta_saiu(self):
		v, nome = self.interrompida()
		with patch.object(trajeto.Simulado, "trechos", side_effect=ConnectionError):
			self.concluir(nome)
		with self.freeze_time(add_to_date(now_datetime(), hours=20)):
			ocorrencia.acompanhar()
		with self.freeze_time(add_to_date(now_datetime(), hours=60)):
			self.assertTrue(self.ver_ocorrencias(v, self.eu)["recurso"]["pode"])
		with self.freeze_time(add_to_date(now_datetime(), hours=69)):
			self.assertFalse(self.ver_ocorrencias(v, self.eu)["recurso"]["pode"])

	def test_o_prazo_da_decisao_se_ajusta_no_desk(self):
		self.addCleanup(frappe.db.set_single_value, "Parametros do Frete", "prazo_do_recurso", 4)
		frappe.get_doc("Parametros do Frete").update({"prazo_do_recurso": 8}).save()
		pedido = self.recorrer(self.terminada())["pedido"]
		self.assertEqual((get_datetime(pedido["decidir_ate"]) - get_datetime(pedido["pedido_em"])).total_seconds(), 8 * 3600)

	def test_a_decisao_muda_o_valor_devido_e_a_parcela(self):
		v = self.terminada()
		self.recorrer(v)
		with self.assertRaisesRegex(frappe.ValidationError, "do piso da ANTT"):
			self.decidir_recurso(v, "Revista", valor_devido=2000)
		frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "do piso da ANTT"):
			self.decidir_recurso(v, "Revista", valor_devido=6001)
		frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "culpa só existe"):
			self.decidir_recurso(v, "Revista", culpa="Publicador")
		frappe.db.rollback()
		self.decidir_recurso(v, "Revista", valor_devido=3500)
		self.assertEqual((self.parcela(v, FINAL)["valor"], self.guarda_os_pontos(v)), (1700, 0))
		self.assertEqual(self.ver_ocorrencias(v, self.eu)["ocorrencias"][0]["conta"]["valor_devido"], 3500)
		self.assertIn("Decisão do recurso", self.avisos_por_email(self.eu))
		self.assertIn("Decisão do recurso", self.avisos_por_email(self.empresa))

	def test_mantida_nada_muda_e_nao_se_decide_de_novo(self):
		v = self.terminada()
		self.recorrer(v)
		self.assertEqual(self.decidir_recurso(v, "Mantida", valor_devido=5000).valor_devido, 3000)
		self.assertEqual(self.parcela(v, FINAL)["valor"], 1200)
		with self.assertRaisesRegex(frappe.ValidationError, "já foi decidido"):
			self.decidir_recurso(v, "Revista", valor_devido=3500)
		frappe.db.rollback()

	def test_no_cancelamento_da_empresa_o_recurso_discute_tambem_a_culpa(self):
		v, _nome = self.interrompida()
		self.cancelar(v, "Força maior")
		self.recusa("Só dá para recorrer", self.eu, recurso.recorrer, v["frete"], "Não foi força maior")  # ainda pendente
		self.evento(v, "Encerrar", local={"uf": "MG", "cod_mun": "3170206"})
		self.assertEqual(self.recorrer(v)["pedido"]["culpa_antes"], "Ninguém")
		self.decidir_recurso(v, "Revista", culpa="Publicador", valor_da_volta=3200)
		self.assertEqual(self.do_frete(v)[2], "Publicador")
		self.assertEqual(self.numeros(v), (3000, 6200, 0, 6200, "Contratante"))

	def test_recurso_atrasado_abre_alerta_no_desk(self):
		v = self.terminada()
		self.recorrer(v)
		with self.freeze_time(add_to_date(now_datetime(), hours=4, minutes=1)):
			filas.conferir()
		self.assertTrue(frappe.db.exists("Alerta", {"alvo": "Recursos do Frete"}))


class TestComprovante(ComOcorrencia):
	def test_sem_quem_assine_a_ocorrencia_na_entrega_libera_a_saida_e_o_frete_conclui(self):
		v = self.enviar(self.em_390_km(), 1, posicao=ENTREGA)
		with self.assertRaisesRegex(frappe.ValidationError, "abra uma Ocorrência"):
			self.enviar(v, 1, "Saída", posicao=ENTREGA)
		frappe.db.rollback()
		parada = v["paradas"][1]["parada"]
		self.ocorrer(v, "Outro", descricao="Descarregou e ninguém quis assinar", parada=parada, posicao=ENTREGA)
		self.assertTrue(self.ver(v["frete"])["paradas"][1]["sem_comprovante"])
		v = self.enviar(self.ver(v["frete"]), 1, "Saída", posicao=ENTREGA)
		self.assertEqual((v["situacao"], self.do_frete(v)[0]), ("Entregue", "Concluído"))


class TestAoMesmoTempo(ComOcorrencia):
	"""Por HTTP, com a Carga presa até todos esperarem por ela."""

	def juntos(self, v, *pedidos):
		carga = frappe.db.get_value("Frete", v["frete"], "carga")
		return [r.status_code for r in self.ao_mesmo_tempo(pedidos, [("Carga", carga)])]

	def test_a_escolha_da_empresa_junto_com_um_registro_da_parada(self):
		v, nome = self.interrompida()
		foto = jpeg()
		chegada = {
			"viagem": v["name"], "parada": v["paradas"][1]["parada"], "tipo": "Chegada", "foto": base64.b64encode(foto).decode(),
			"foto_hash": hashlib.sha256(foto).hexdigest(), "relogios": relogios(), "id_local": frappe.generate_hash(), "posicao": None,
		}  # fmt: skip
		escolheu, chegou = self.juntos(v, (self.empresa, "rota.frete.ocorrencia.concluir_parcial", {"ocorrencia": nome}), (self.eu, "rota.frete.viagem.registrar", chegada))
		self.assertEqual((escolheu, chegou == 200), (200, False))
		self.assertEqual((self.situacao("Viagem", v["name"]), self.do_frete(v)[0]), ("Entregue", "Concluído"))
		self.assertEqual(frappe.db.count("Registro da Parada", {"viagem": v["name"], "parada": chegada["parada"]}), 0)

	def test_a_escolha_da_empresa_junto_com_o_caminhao_que_seguiu_um_dos_dois_vale(self):
		v, nome = self.interrompida()
		escolheu, seguiu = self.juntos(
			v, (self.empresa, "rota.frete.ocorrencia.concluir_parcial", {"ocorrencia": nome}), (self.eu, "rota.frete.ocorrencia.retomar", {"viagem": v["name"], "relogios": relogios()})
		)
		self.assertEqual(sorted((escolheu == 200, seguiu == 200)), [False, True])  # nunca os dois
		self.assertEqual((self.situacao("Viagem", v["name"]), self.do_frete(v)[0]), ("Entregue", "Concluído") if escolheu == 200 else ("Em trânsito", "Em execução"))

	def test_dois_toques_abrem_uma_ocorrencia_so(self):
		v = self.em_390_km()
		dados = {"viagem": v["name"], "tipo": "Pane", "descricao": "Parou", "id_local": "o-mesmo", "relogios": relogios()}
		self.assertEqual(self.juntos(v, *[(self.eu, "rota.frete.ocorrencia.abrir", dados)] * 2), [200, 200])
		self.assertEqual(frappe.db.count(DOCTYPE, {"viagem": v["name"]}), 1)


class TestMotorista(ComOcorrencia, ComMotorista):
	def test_quem_so_dirige_abre_e_segue_mas_nunca_ve_valor(self):
		gestor = self.transportadora(1)
		v = self.fechado(gestor)
		dirige = self.motorista(gestor)
		self.assumir(v, dirige, gestor)
		self.enviar(self.ver(v["frete"], dirige), ator=dirige)
		v = self.enviar(self.ver(v["frete"], dirige), tipo="Saída", ator=dirige)
		self.limpar_emails()
		tela = self.ocorrer(v, "Avaria", ator=dirige, posicao=None)
		nome = tela["ocorrencias"][0]["name"]
		self.assertEqual((self.avisos_por_email(self.empresa), self.avisos_por_email(gestor)), (["Ocorrência nova"], ["Ocorrência nova"]))
		self.como(self.empresa, ocorrencia.propor, nome, 400)
		self.recusa("Só o Caminhoneiro ou o Gestor", dirige, ocorrencia.responder, nome, 1, 400, erro=frappe.PermissionError)
		tela = self.ver_ocorrencias(v, dirige)
		self.assertEqual((tela["so_dirijo"], tela["recurso"]), (True, None))
		for segredo in ("400", "acordo", "conta", "valor", "R$"):
			self.nao_vaza(segredo, frappe.as_json(tela["ocorrencias"]))
		(o,) = self.como(gestor, ocorrencia.responder, nome, 1, 400)["ocorrencias"]
		self.assertEqual(o["acordo"]["situacao"], "Acordado")

	def test_ninguem_le_nem_grava_pela_api_generica(self):
		v, nome = self.interrompida()
		self.concluir(nome)
		self.recorrer(v)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição é de verdade
		for doctype, doc in ((DOCTYPE, nome), (RECURSO, frappe.db.get_value(RECURSO, {"frete": v["frete"]}))):
			for ator in (self.eu, self.empresa):
				for caminho, dados in ((f"/api/resource/{doctype}", None), (f"/api/resource/{doctype}/{doc}", None), (f"/api/resource/{doctype}", {"frete": v["frete"]})):
					self.assertEqual(self.pela_api(ator, caminho, dados).status_code, 403, caminho)


class TestRepasse(ComOcorrencia, ComRepasse):
	"""No repasse (#114) o caminhão é o do TAC: quem escolhe é a Transportadora, e o Embarcador só acompanha."""

	def parado_no_repasse(self, **dados):
		pai, v = self.fechado_com_o_tac()
		v = self.carregar(v)
		dela = self.emitir_a_dela(pai)
		self.emitir_a_dele(self.ver(v["frete"]))
		self.sair(dela.name, self.dona)  # o MDF-e, que esperava o CT-e do TAC
		v = self.em_390_km(v=self.seguir(self.ver(v["frete"])))
		self.limpar_emails()
		return pai, v, self.ocorrer(v, **dados)["ocorrencias"][0]["name"]

	def test_o_embarcador_sabe_e_ve_sem_valor_e_a_transportadora_escolhe(self):
		pai, v, nome = self.parado_no_repasse()
		for ator in (self.dona, self.empresa):
			self.assertIn("Ocorrência nova" if ator is self.empresa else "A Viagem parou", self.avisos_por_email(ator))
		do_pai = self.ver_ocorrencias({"frete": pai})
		(o,) = do_pai["ocorrencias"]
		self.assertEqual((do_pai["situacao"], o["name"], o["descricao"], o["parada_agora"], o["pode_escolher"], o["pode_encerrar"]), ("Interrompida", nome, "O motor fundiu na subida.", True, False, False))
		for segredo in ("conta", "acordo", "CIOT"):
			self.assertNotIn(segredo, frappe.as_json(do_pai))
		self.assertEqual([o["name"] for o in self.do_embarcador(pai)["ocorrencias"]], [nome])
		self.como(self.empresa, ocorrencia.foto, nome)
		self.assertTrue(frappe.response.filecontent)
		self.recusa("não é seu", self.empresa, ocorrencia.concluir_parcial, nome, erro=frappe.PermissionError)
		self.recusa("Caminhoneiro que está levando", self.dona, ocorrencia.retomar, frappe.db.get_value("Viagem", {"frete": pai}), erro=frappe.PermissionError)
		self.assertTrue(self.ver_ocorrencias(v, self.dona)["ocorrencias"][0]["pode_escolher"])

	def test_o_tac_segue_e_a_viagem_dos_dois_volta_a_andar(self):
		pai, v, _nome = self.parado_no_repasse()
		self.como(self.eu, ocorrencia.retomar, v["name"])
		self.assertEqual((self.do_embarcador(pai)["situacao"], self.ver(v["frete"])["situacao"]), ("Em trânsito", "Em trânsito"))
		self.assertIn("A Viagem seguiu", self.avisos_por_email(self.empresa))

	def test_o_embarcador_cancela_e_cada_frete_tem_a_sua_conta_do_mesmo_lugar(self):
		pai, v, _nome = self.parado_no_repasse()
		self.cancelar({"frete": pai})
		contas = [frappe.db.get_value("Cancelamento do Frete", {"frete": f}, ["ate_onde", "km", "km_da_volta", "valor_devido"]) for f in (pai, v["frete"])]
		self.assertEqual([c[:3] for c in contas], [("onde a Viagem parou", 390, 390)] * 2)
		self.assertEqual([c[3] for c in contas], [3658.86, 2450])  # metade de R$ 7.317,71; no do TAC, o piso dos km

	def test_a_transportadora_cancela_o_do_tac_e_a_viagem_dela_volta_a_atribuir(self):
		pai, v, nome = self.parado_no_repasse()
		self.cancelar(v, "Força maior", ator=self.dona)
		self.assertEqual(frappe.db.get_value(DOCTYPE, nome, ["situacao", "caminho"]), ("Encerrada", "Cancelamento"))
		self.assertEqual((self.do_embarcador(pai)["situacao"], self.do_embarcador(pai)["ocorrencias"]), ("A atribuir", []))


class TestExterno(ComOcorrencia, ComExterno):
	def test_no_externo_quem_registrou_abre_escolhe_e_encerra_sozinho_sem_aviso_nem_recurso(self):
		v = self.seguir(self.carregar(self.em_viagem()))
		self.limpar_emails()
		tela = self.ocorrer(v)
		nome = tela["ocorrencias"][0]["name"]
		self.assertEqual((tela["situacao"], tela["decide"], tela["externo"]), ("Interrompida", True, True))
		tela = self.concluir(nome, self.eu)
		self.assertEqual((tela["situacao"], tela["situacao_do_frete"], tela["recurso"]), ("Entregue", "Concluído", None))
		self.assertEqual(tela["ocorrencias"][0]["conta"]["valor_devido"], 2500)
		self.assertEqual((self.avisos_por_email(self.eu), self.avisos_por_email(self.empresa)), ([], []))
		self.recusa("Só dá para recorrer", self.eu, recurso.recorrer, v["frete"], "ok")

	def test_no_externo_ele_encerra_a_avaria_sem_acordo_no_app(self):
		v = self.seguir(self.carregar(self.em_viagem()))
		nome = self.ocorrer(v, "Avaria")["ocorrencias"][0]["name"]
		self.recusa("contratado pelo app", self.eu, ocorrencia.propor, nome, 100)
		self.assertEqual(self.como(self.eu, ocorrencia.encerrar, nome, "Acertado por fora")["ocorrencias"][0]["situacao"], "Encerrada")

	def test_excluir_a_conta_apaga_a_ocorrencia_do_externo_com_a_foto(self):
		v = self.seguir(self.carregar(self.em_viagem()))
		nome = self.ocorrer(v, "Avaria")["ocorrencias"][0]["name"]
		frappe.set_user("Administrator")
		externo.ao_excluir_conta(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}), [])
		self.assertFalse(frappe.db.exists(DOCTYPE, nome) or frappe.db.exists("File", {"attached_to_name": nome}))


class TestExcluirConta(ComOcorrencia):
	def test_sai_o_texto_do_recurso_e_fica_o_valor_decidido(self):
		v, nome = self.interrompida()
		self.concluir(nome)
		self.recorrer(v, "Texto pessoal")
		frappe.set_user("Administrator")
		recurso.ao_excluir_conta(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}), [])
		self.assertFalse(frappe.db.exists(RECURSO, {"frete": v["frete"]}))
		self.assertEqual((self.guarda_os_pontos(v), frappe.db.get_value(DOCTYPE, nome, "valor_devido")), (0, 3000))


class TestDesk(ComOcorrencia):
	def test_a_conta_do_trecho_acompanha_o_cancelamento_e_nao_tem_duas_versoes(self):
		"""Mesma parada, mesmo valor: pela conclusão parcial ou pelo cancelamento."""
		v, nome = self.interrompida()
		parcial = self.concluir(nome)["ocorrencias"][0]["conta"]
		self.encerrada(self.nota(v).name)
		outra, _nome = self.interrompida(semana=1)
		cancelada = self.cancelar(outra)["cancelamento"]["conta"]
		self.assertEqual({**parcial, "volta": None}, {**cancelada, "volta": None})
