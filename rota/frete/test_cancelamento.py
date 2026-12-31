"""Cancelar um Frete (#108), pelas ações públicas e pela decisão da equipe no Desk, com o MariaDB de verdade.

João (`self.eu`) é o TAC que leva; Lima (`self.empresa`) contrata, e quem age é o Gestor dela. Os simuladores respondem pelos
serviços de fora. O tempo anda com `freeze_time` ou gravando a hora do fato para trás.
"""

import base64
import hashlib
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from rota.emissor import emissao, eventos
from rota.frete import cancelamento, ciot, contratacao, estadia, filas, nota as notas, pagamento, trajeto, viagem
from rota.frete.test_ciot import CIOT
from rota.frete.test_estadia import ESTADIA, ComEstadia
from rota.frete.test_localizacao import ComTrajeto
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_nota import ComNota
from rota.frete.test_pagamento import FINAL
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import A_1_KM, ENTREGA, jpeg, relogios
from rota.nucleo import aparelho, avisos

DOCTYPE = "Cancelamento do Frete"
SEM_CARREGAR = "24 horas sem carregar"


class ComCancelamento(ComEstadia, ComNota, ComTrajeto):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete(DOCTYPE)
		frappe.db.delete("Alerta", {"alvo": "Cancelamentos pendentes"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		super().tearDown()

	def cancelar(self, v, motivo="Carga cancelada", ator=None):
		return self.como(ator or self.empresa, cancelamento.cancelar, v["frete"], motivo)

	def tela(self, v, ator=None):
		return self.como(ator or self.empresa, cancelamento.abrir, v["frete"])

	def recusa(self, texto, *args, erro=frappe.ValidationError, **dados):
		with self.assertRaisesRegex(erro, texto):
			self.como(*args, **dados)
		frappe.db.rollback()

	def autorizado(self):
		"""Carregado, com o CT-e e o MDF-e autorizados e o caminhão ainda no pátio."""
		v = self.autorizar(self.carregar())
		self.limpar_emails()
		return v

	def autorizado_em(self, v):
		return get_datetime(frappe.db.get_value("Documento da Nota", {"parent": self.nota(v).name, "tipo": "MDF-e"}, "autorizado_em"))

	def evento(self, v, acao, **dados):
		"""O toque do Emitente na tela da Nota, o worker com a SEFAZ simulada e os avisos do Emissor."""
		nota = self.nota(v).name

		def assinado():
			return eventos.pedir_assinado(nota, acao, dados, self.eu.navegador.assinar(aparelho.desafio()["desafio"], acao, nota))

		self.como(self.eu, assinado)
		k = next(c.kwargs for c in reversed(self.enfileirar.call_args_list) if c.args and c.args[0] is eventos.processar_evento)
		self.como(self.eu, eventos.processar_evento, nota=nota, acao=acao, antes=k["antes"], dados=k["dados"])
		self.entregar_avisos()

	def cancelar_documentos(self, v):
		self.evento(v, "Cancelar", justificativa="Frete cancelado antes de sair")

	def entregar_avisos(self):
		pedidos = [c for c in self.enfileirar.call_args_list if c.args and c.args[0] is cancelamento.reler]
		super().entregar_avisos()
		for c in pedidos:
			cancelamento.reler(c.kwargs["referencia"])

	def do_cancelamento(self, v, *campos):
		return tuple(frappe.db.get_value(DOCTYPE, {"frete": v["frete"]}, campos, as_dict=True).values())

	def do_frete(self, v, *campos):
		return frappe.db.get_value("Frete", v["frete"], campos or ["situacao", "motivo_do_cancelamento", "culpa"])


class TestAteOCheckIn(ComCancelamento):
	def test_ate_o_check_in_qualquer_lado_cancela_com_motivo_e_a_carga_volta(self):
		nome = self.imediato()
		for ator, outro, motivo, culpa in (
			(self.eu, self.empresa, "Caminhoneiro desistiu", "Contratado"), (self.empresa, self.eu, "Dados da carga errados", "Publicador"),
			(self.empresa, self.eu, "Força maior", "Ninguém"),
		):  # fmt: skip
			v = self.iniciar(carga=nome)  # da segunda vez em diante, a Carga que voltou é contratada de novo
			self.assertEqual(self.cancelar(v, motivo, ator)["situacao"], "Cancelado")
			self.assertEqual(self.do_frete(v), ("Cancelado", motivo, culpa))
			self.assertEqual(self.situacao("Viagem", v["name"]), "Cancelada")
			self.assertEqual((self.situacao("Carga", nome), self.nomes_no_mural()), ("Publicada", [nome]))
			self.assertEqual((self.avisos_por_email(outro), self.avisos_por_email(ator)), (["Frete cancelado"], []))

	def test_motivo_fora_da_lista_ou_de_outro_caso_e_recusado(self):
		v = self.iniciar()
		for motivo in ("Porque sim", SEM_CARREGAR, "Convite recusado ou vencido", ""):
			self.recusa("motivos da lista", self.eu, cancelamento.cancelar, v["frete"], motivo)
		self.assertEqual(self.do_frete(v)[0], "Contratado")

	def test_a_carga_volta_a_modalidade_de_onde_veio_e_quem_foi_escolhido_pode_se_candidatar_de_novo(self):
		nome = self.publicar()["name"]
		minha = self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["name"]
		frete = self.como(self.empresa, contratacao.escolher, minha)["name"]
		self.cancelar({"frete": frete})
		self.assertEqual(frappe.db.get_value("Carga", nome, ["situacao", "modalidade"]), ("Publicada", "Candidatura"))
		self.assertEqual(self.situacao("Candidatura", minha), "Recusada")
		self.assertEqual(self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["situacao"], "Enviada")
		self.assertEqual(self.como(self.eu, contratacao.meus)["fretes"][0]["situacao"], "Cancelado")

	def test_depois_do_check_in_so_o_gestor_do_contratante_cancela(self):
		v = self.enviar(self.iniciar())
		self.recusa("só o Gestor da Empresa que contratou", self.eu, cancelamento.cancelar, v["frete"], "Força maior", erro=frappe.PermissionError)
		frappe.db.set_value("Membro da Empresa", {"empresa": self.empresa.empresa}, "papel", "Operador")
		self.recusa("só o Gestor cancela", self.empresa, cancelamento.cancelar, v["frete"], "Força maior", erro=frappe.PermissionError)
		self.assertEqual(self.tela(v)["motivos"], {})
		frappe.db.set_value("Membro da Empresa", {"empresa": self.empresa.empresa}, "papel", "Gestor")
		self.assertEqual(self.cancelar(v)["situacao"], "Cancelado")

	def test_ate_o_check_in_o_operador_tambem_cancela(self):
		v = self.iniciar()
		frappe.db.set_value("Membro da Empresa", {"empresa": self.empresa.empresa}, "papel", "Operador")
		self.assertEqual(self.cancelar(v)["situacao"], "Cancelado")


class TestVinteEQuatroHoras(ComCancelamento):
	def test_24_horas_sem_carregar_desiste_sem_culpa(self):
		v = self.enviar(self.iniciar())
		chegou = get_datetime(v["paradas"][0]["chegada"]["hora"])
		self.assertIn(add_to_date(chegou, hours=24).strftime("%d/%m/%Y %H:%M"), self.tela(v, self.eu)["impedimento"])
		with self.freeze_time(add_to_date(chegou, hours=23, minutes=59)):
			self.recusa("só o Gestor", self.eu, cancelamento.cancelar, v["frete"], SEM_CARREGAR, erro=frappe.PermissionError)
		with self.freeze_time(add_to_date(chegou, hours=24, seconds=1)):
			self.assertEqual(self.tela(v, self.eu)["motivos"], {SEM_CARREGAR: "Ninguém"})
			self.assertNotIn(SEM_CARREGAR, self.tela(v)["motivos"])  # só quem esperou usa este motivo
			self.recusa("motivos da lista", self.eu, cancelamento.cancelar, v["frete"], "Carga cancelada")
			self.cancelar(v, SEM_CARREGAR, self.eu)
		self.assertEqual(self.do_frete(v), ("Cancelado", SEM_CARREGAR, "Ninguém"))
		tela = self.tela(v)["cancelamento"]
		self.assertEqual((get_datetime(tela["espera_desde"]), get_datetime(tela["espera_ate"])), (chegou, add_to_date(chegou, hours=24, seconds=1)))

	def test_a_empresa_e_avisada_uma_vez_antes_das_24_horas(self):
		v = self.enviar(self.iniciar())
		chegou = get_datetime(v["paradas"][0]["chegada"]["hora"])
		self.limpar_emails()
		self.como(self.empresa, avisos.escolher, "viagem", "email", False)  # chegadas e saídas ela desligou; este chega assim mesmo
		for horas, quantos in ((19, 0), (21, 1), (22, 1), (25, 1)):
			with self.freeze_time(add_to_date(chegou, hours=horas)):
				cancelamento.acompanhar()
				self.assertEqual(self.avisos_por_email(self.empresa), ["Caminhão esperando na coleta"] * quantos, horas)
		self.assertIn(add_to_date(chegou, hours=24).strftime("%d/%m/%Y %H:%M"), self.avisos_do_frete()[0].texto)
		self.assertEqual(self.avisos_por_email(self.eu), [])

	def test_a_hora_que_o_aparelho_diz_nao_antecipa_as_24_horas(self):
		v = self.iniciar()
		marcas = relogios()
		marcas["registro"]["relogio"] -= 25 * 3600 * 1000  # o aparelho diz que chegou ontem, sem o contador que comprove
		v = self.enviar(v, relogios=marcas)
		self.assertEqual(self.tela(v, self.eu)["motivos"], {})

	def test_carregado_nao_sai_mais_por_24_horas(self):
		v = self.carregar()
		with self.freeze_time(add_to_date(now_datetime(), hours=30)):
			self.recusa("só o Gestor", self.eu, cancelamento.cancelar, v["frete"], SEM_CARREGAR, erro=frappe.PermissionError)

	def test_com_o_relogio_do_aparelho_nao_conferido_as_24_horas_contam_do_que_o_servidor_recebeu(self):
		v = self.iniciar()
		ontem = add_to_date(now_datetime(), hours=-30)
		frappe.db.set_value("Frete", v["frete"], "contratado_em", ontem)
		marcas = relogios(atras=25 * 60)
		marcas["registro"]["execucao"] = "outra"  # o app reabriu: só o relógio do aparelho diz que chegou ontem
		v = self.enviar(v, relogios=marcas)
		self.assertIn("Relógio do aparelho não conferido", v["paradas"][0]["chegada"]["motivos"])
		self.assertEqual(self.tela(v, self.eu)["motivos"], {})


class TestComDocumento(ComCancelamento):
	def test_nota_que_nao_saiu_nao_segura_e_nao_se_emite_mais(self):
		v = self.carregar()
		nota = self.completar(v)["name"]
		self.assertEqual(self.cancelar(v)["situacao"], "Cancelado")
		self.assertEqual(self.situacao("Nota", nota), "Cancelada")
		with self.assertRaisesRegex(frappe.ValidationError, "já está cancelada"):
			self.emitir(nota)
		frappe.db.rollback()
		self.recusa("liberado na coleta", self.eu, notas.montar, v["name"])

	def test_com_documento_fica_pendente_ate_o_emitente_cancelar(self):
		v = self.autorizado()
		tela = self.cancelar(v)
		self.assertEqual((tela["situacao"], tela["cancelamento"]["acao"]), ("Cancelamento pendente", "Cancelar"))
		self.assertEqual(frappe.db.get_value("Viagem", v["name"], ["situacao", "guardar_pontos"]), ("Carregado", 1))
		self.assertEqual(self.do_frete(v), ("Cancelamento pendente", "Carga cancelada", "Publicador"))
		self.recusa("cancelamento", self.eu, viagem.iniciar_trajeto, v["name"])
		self.assertEqual(self.avisos_por_email(self.eu), ["Cancelamento pendente"])
		self.cancelar_documentos(v)
		self.assertEqual(self.do_frete(v)[0], "Cancelado")
		self.assertEqual(frappe.db.get_value("Viagem", v["name"], ["situacao", "guardar_pontos"]), ("Cancelada", 0))
		self.assertIn("Frete cancelado", self.avisos_por_email(self.eu))
		self.assertIn("Frete cancelado", self.avisos_por_email(self.empresa))

	def test_pedido_de_cancelamento_feito_12_horas_depois_da_autorizacao_do_mdf_e_mostra_limite_de_12_horas(self):
		v = self.autorizado()
		autorizado = self.autorizado_em(v)
		with self.freeze_time(add_to_date(autorizado, hours=12)):
			self.cancelar(v)
			for ator in (self.empresa, self.eu):  # a hora limite aparece para os dois
				limite = get_datetime(self.tela(v, ator)["cancelamento"]["limite"])
				self.assertEqual(limite - now_datetime(), timedelta(hours=12))
		quando = add_to_date(autorizado, hours=24).strftime("%d/%m/%Y %H:%M")
		self.assertIn(quando, self.avisos_do_frete(self.eu)[-1].texto)

	def test_logo_depois_da_autorizacao_valem_as_24_horas_do_pedido_e_o_prazo_da_equipe_muda(self):
		self.addCleanup(frappe.clear_document_cache, "Parametros do Frete", "Parametros do Frete")
		self.addCleanup(frappe.db.delete, "Singles", {"doctype": "Parametros do Frete"})
		frappe.get_doc("Parametros do Frete").update({"prazo_do_cancelamento": 6}).save()
		v = self.autorizado()
		self.cancelar(v)
		pedido, limite = self.do_cancelamento(v, "pedido_em", "limite")
		self.assertEqual(limite - pedido, timedelta(hours=6))

	def test_passado_o_prazo_do_mdf_e_o_app_nao_oferece_cancelar_e_guarda_a_pendencia_do_contador(self):
		v = self.autorizado()
		with self.freeze_time(add_to_date(self.autorizado_em(v), hours=25)):
			tela = self.cancelar(v)
			self.assertEqual(tela["cancelamento"]["acao"], "Encerrar")
			self.encerrar(self.nota(v).name)
			self.entregar_avisos()
			tela = self.tela(v, self.eu)
		self.assertEqual(tela["situacao"], "Cancelado")
		cte = self.nota(v).autorizados("CT-e")[0]
		self.assertIn(cte.chave, tela["cancelamento"]["para_o_contador"])
		self.assertIsNone(self.tela(v)["cancelamento"].get("para_o_contador"))  # é do Emitente

	def test_depois_da_saida_o_mdf_e_se_encerra_onde_parou_e_o_ct_e_fica(self):
		v = self.em_transito()
		tela = self.cancelar(v)
		self.assertEqual((tela["situacao"], tela["cancelamento"]["acao"]), ("Cancelamento pendente", "Encerrar"))
		with self.assertRaisesRegex(frappe.ValidationError, "viagem"):
			self.cancelar_documentos(v)
		frappe.db.rollback()
		self.evento(v, "Encerrar", local={"uf": "MG", "cod_mun": "3170206"})
		self.assertEqual(self.do_frete(v)[0], "Cancelado")
		self.assertEqual({(d.tipo, d.situacao) for d in self.nota(v).documentos}, {("CT-e", "Autorizado"), ("MDF-e", "Encerrado")})

	def test_emitindo_espera_a_resposta_da_sefaz(self):
		v = self.carregar()
		nota = self.completar(v)["name"]
		self.emitir(nota)
		self.assertEqual(self.cancelar(v)["cancelamento"]["acao"], "Esperar")
		self.como(self.eu, emissao.processar, nota)
		self.entregar_avisos()
		tela = self.tela(v)["cancelamento"]
		self.assertEqual((tela["acao"], tela["situacao"]), ("Cancelar", "Com quem emite"))
		self.cancelar_documentos(v)
		self.assertEqual(self.do_frete(v)[0], "Cancelado")

	def test_o_aviso_perdido_do_emissor_e_corrigido_pelo_job(self):
		v = self.autorizado()
		self.cancelar(v)
		self.enfileirar.reset_mock()
		with patch.object(cancelamento, "reler"):
			self.cancelar_documentos(v)
		self.assertEqual(self.do_frete(v)[0], "Cancelamento pendente")
		cancelamento.acompanhar()
		self.assertEqual(self.do_frete(v)[0], "Cancelado")


class TestPlataforma(ComCancelamento):
	def pendente(self):
		v = self.autorizado()
		self.cancelar(v)
		self.limpar_emails()
		return v

	def no_limite(self, v, **depois):
		return self.freeze_time(add_to_date(self.do_cancelamento(v, "limite")[0], **depois))

	def decidir(self, v, situacao, resposta="Conferi com os dois lados."):
		c = frappe.get_doc(DOCTYPE, {"frete": v["frete"]})
		c.update({"situacao": situacao, "resposta": resposta})
		c.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def test_cancelamento_com_documento_emitido_e_sem_resposta_em_24_horas_vai_para_a_plataforma(self):
		v = self.pendente()
		with self.no_limite(v, hours=-3):
			cancelamento.acompanhar()
			self.assertEqual(self.do_cancelamento(v, "situacao")[0], "Com quem emite")
			with self.assertRaisesRegex(frappe.ValidationError, "Quem emite tem até"):
				self.decidir(v, "Mantido")
			frappe.db.rollback()
		with self.no_limite(v, hours=-1):  # chega à equipe antes de o prazo vencer
			cancelamento.acompanhar()
			cancelamento.acompanhar()
			self.assertEqual(self.do_cancelamento(v, "situacao", "decidir_ate"), ("Aberta", self.do_cancelamento(v, "limite")[0]))
			self.assertEqual((self.avisos_por_email(self.eu), self.avisos_por_email(self.empresa)), (["Cancelamento com a plataforma"],) * 2)
			filas.conferir()
			self.assertFalse(frappe.db.exists("Alerta", {"alvo": "Cancelamentos pendentes", "resolvido_em": ["is", "not set"]}))
		with self.no_limite(v, minutes=1):
			filas.conferir()
			self.assertTrue(frappe.db.exists("Alerta", {"alvo": "Cancelamentos pendentes", "resolvido_em": ["is", "not set"]}))
			self.assertEqual(self.do_frete(v)[0], "Cancelamento pendente")

	def test_mantido_cancela_o_frete_e_guarda_o_que_quem_emite_ainda_resolve(self):
		v = self.pendente()
		with self.no_limite(v, hours=1):
			cancelamento.acompanhar()
			self.assertEqual(self.tela(v)["cancelamento"]["acao"], "Encerrar")  # o prazo do MDF-e passou
			with self.assertRaisesRegex(frappe.ValidationError, "Fundamento"):
				self.decidir(v, "Mantido", resposta="")
			frappe.db.rollback()
			self.decidir(v, "Mantido")
		self.assertEqual((self.do_frete(v)[0], self.situacao("Viagem", v["name"])), ("Cancelado", "Cancelada"))
		self.assertIn("MDF-e", self.tela(v, self.eu)["cancelamento"]["para_o_contador"])
		self.assertIn("Decisão sobre o cancelamento", self.avisos_por_email(self.eu))
		self.assertIn("Leia com atenção", frappe.db.get_value("E-mail Simulado", {"destino": self.eu.email, "assunto": "Decisão sobre o cancelamento"}, "html"))
		# Uma linha por etapa, por Pessoa, do tipo que não se desliga; o que a equipe escreveu só aparece no app (#121).
		for ator in (self.eu, self.empresa):
			etapas = frappe.get_all("Aviso", {"pessoa": frappe.db.get_value("Pessoa", {"usuario": ator.usuario}), "tipo": "cancelamento"}, ["assunto", "texto", "texto_fora"], order_by="creation")
			assuntos = [a.assunto for a in etapas]  # com o relógio parado, a ordem entre elas não se vê
			self.assertEqual([assuntos.count(x) for x in ("Cancelamento com a plataforma", "Decisão sobre o cancelamento")], [1, 1])
			da_equipe = next(a for a in etapas if a.assunto == "Decisão sobre o cancelamento")
			resposta = frappe.db.get_value(DOCTYPE, {"frete": v["frete"]}, "resposta")
			self.assertIn(resposta, da_equipe.texto)
			self.assertNotIn(resposta, da_equipe.texto_fora)
			self.assertNotIn(resposta, str(self.avisos_do_frete(ator)))
		with self.assertRaisesRegex(frappe.ValidationError, "já terminou"):
			self.decidir(v, "Desfeito")

	def test_desfeito_o_frete_volta_a_correr_e_conclui(self):
		v = self.pendente()
		with self.no_limite(v, hours=1):
			cancelamento.acompanhar()
			self.decidir(v, "Desfeito")
		self.assertEqual(self.do_frete(v), ("Em execução", None, None))
		self.assertEqual(frappe.db.get_value("Viagem", v["name"], ["situacao", "guardar_pontos"]), ("Carregado", 0))
		self.assertEqual(self.tela(v)["cancelamento"], None)
		v = self.canhoto(self.enviar(self.seguir(v), 1, posicao=ENTREGA))
		self.assertEqual(self.liberar(v)["situacao"], "Entregue")
		self.assertEqual(self.do_frete(v)[0], "Concluído")

	def test_entregue_com_o_cancelamento_pendente_so_conclui_se_ele_for_desfeito(self):
		v = self.em_transito()
		self.cancelar(v)
		v = self.liberar(self.canhoto(self.enviar(v, 1, posicao=ENTREGA)))
		self.assertEqual(self.do_frete(v)[0], "Cancelamento pendente")
		with self.no_limite(v, hours=1):
			cancelamento.acompanhar()
			self.decidir(v, "Desfeito")
		self.assertEqual(self.do_frete(v)[0], "Concluído")


class TestCiot(ComCancelamento):
	def test_antes_da_coleta_quem_gerou_cancela_e_a_carga_nao_espera(self):
		v = self.iniciar()  # do TAC, quem gera é a Empresa
		self.cancelar(v, "Caminhoneiro desistiu", self.eu)
		self.assertEqual(len(self.nomes_no_mural()), 1)
		self.assertIn(CIOT, self.avisos_do_frete()[-1].texto)
		(meu,) = [f for f in self.como(self.empresa, contratacao.meus)["fretes"] if f["name"] == v["frete"]]
		self.assertEqual([x.numero for x in meu["a_cancelar"]], [CIOT])
		self.assertEqual(self.como(self.eu, contratacao.meus)["fretes"][0]["a_cancelar"], [])  # não é dele
		self.recusa("não foi você que gerou", self.eu, ciot.cancelei, v["frete"], CIOT)
		tela = self.como(self.empresa, ciot.cancelei, v["frete"], CIOT)
		self.assertEqual((tela["a_cancelar"], tela["a_encerrar"]), ([], []))
		self.assertEqual(frappe.db.get_value("CIOT do Frete", {"parent": v["frete"]}, "situacao"), "Cancelado")

	def test_se_a_antt_recusar_cancelar_fica_a_encerrar(self):
		v = self.iniciar()
		self.cancelar(v)
		tela = self.como(self.empresa, ciot.cancelei, v["frete"], CIOT, recusou=1)
		self.assertEqual((tela["a_cancelar"], [x.numero for x in tela["a_encerrar"]]), ([], [CIOT]))
		self.assertEqual(self.como(self.empresa, ciot.encerrei, v["frete"], CIOT)["a_encerrar"], [])

	def test_depois_da_coleta_o_ciot_se_encerra(self):
		v = self.carregar()
		self.cancelar(v)
		self.assertEqual([x.numero for x in self.como(self.empresa, ciot.abrir, v["frete"])["a_encerrar"]], [CIOT])

	def test_enquanto_pende_o_ciot_continua_valendo(self):
		v = self.autorizado()
		self.cancelar(v)
		self.assertEqual(frappe.db.get_value("CIOT do Frete", {"parent": v["frete"]}, "situacao"), "Registrado")
		self.cancelar_documentos(v)
		self.assertEqual(frappe.db.get_value("CIOT do Frete", {"parent": v["frete"]}, "situacao"), "A encerrar")


class TestCargaColetada(ComCancelamento):
	def test_carga_coletada_so_volta_depois_de_devolvida(self):
		v = self.carregar()
		nome = frappe.db.get_value("Frete", v["frete"], "carga")
		self.assertTrue(self.cancelar(v)["cancelamento"]["espera_devolucao"])
		self.assertEqual(self.situacao("Carga", nome), "Contratada")
		self.recusa("Só quem contratou", self.eu, cancelamento.devolvida, v["frete"], erro=frappe.PermissionError)
		for _vez in range(2):  # o segundo toque não muda nada
			tela = self.como(self.empresa, cancelamento.devolvida, v["frete"])
		self.assertTrue(tela["cancelamento"]["devolvida_em"])
		self.assertEqual(frappe.db.get_value("Carga", nome, ["situacao", "modalidade"]), ("Publicada", "Aceite imediato"))

	def test_pendente_ainda_nao_volta(self):
		v = self.autorizado()
		self.cancelar(v)
		self.recusa("não espera a devolução", self.empresa, cancelamento.devolvida, v["frete"])


# A tabela fictícia dos testes: R$ 5,00 por km mais R$ 500,00, com 3 eixos. A rota tem 780 km.
A_390_KM = {"latitude": -16.68 - 390 / 111.32, "longitude": -49.26, "precisao": 10, "simulada": 0}


class ComTrecho(ComCancelamento):
	def em_390_km(self, valor=6000, v=None, **dados):
		"""O caminhão no meio do caminho, 3 horas depois de sair, com a localização ligada."""
		v = v or self.em_transito(self.contratado(valor=valor, **dados))
		com_o_tempo = self.freeze_time(add_to_date(now_datetime(), hours=3))
		com_o_tempo.__enter__()
		self.addCleanup(com_o_tempo.__exit__, None, None, None)
		self.mandar(v, self.ponto(A_390_KM))
		return v

	def acerto(self, v, ator=None):
		tela = self.dinheiro(ator)
		(frete,) = [f for f in (*tela["a_pagar"], *tela["a_receber"]) if f["frete"] == v["frete"]]
		return frete


class TestTrechoFeito(ComTrecho):
	def test_cancelamento_com_trecho_feito_mostra_o_valor_devido(self):
		v = self.em_390_km()
		for ator in (self.empresa, self.eu):
			conta = (self.cancelar(v) if ator is self.empresa else self.tela(v, ator))["cancelamento"]["conta"]
			self.assertEqual((conta["km"], conta["km_total"], conta["valor_do_frete"]), (390, 780, 6000))
			self.assertEqual(conta["ate_onde"], "o último ponto da localização")
			self.assertEqual((conta["valor_do_trecho"], conta["piso_do_trecho"], conta["valor_devido"]), (3000, 2450, 3000))

	def test_o_valor_devido_nao_fica_abaixo_do_piso_dos_km_rodados_nem_passa_do_frete(self):
		v = self.em_390_km(valor=PISO)
		conta = self.cancelar(v)["cancelamento"]["conta"]
		self.assertEqual((conta["valor_do_trecho"], conta["piso_do_trecho"], conta["valor_devido"]), (2200, 2450, 2450))
		f = frappe.get_doc("Frete", v["frete"])
		self.assertEqual(cancelamento.valor_do_trecho(f, 779)["valor_devido"], 4395)
		self.assertEqual(cancelamento.valor_do_trecho(f, 900)["valor_devido"], PISO)

	def test_sem_a_localizacao_vale_o_municipio_onde_o_mdf_e_foi_encerrado(self):
		self.com_a_tabela_de_cep()
		v = self.em_transito(self.contratado())
		self.assertEqual(self.cancelar(v)["cancelamento"]["conta"], {"estado": "A fazer"})
		self.evento(v, "Encerrar", local={"uf": "GO", "cod_mun": "5208707"})  # ainda em Goiânia
		conta = self.tela(v)["cancelamento"]["conta"]
		self.assertEqual((conta["estado"], conta["ate_onde"]), ("Feita", "GOIANIA/GO, onde o MDF-e foi encerrado"))
		self.assertLess(conta["km"], 30)

	def test_sem_saber_onde_parou_os_dois_lados_combinam(self):
		v = self.em_transito(self.contratado())
		self.cancelar(v)
		self.encerrar(self.nota(v).name)  # "Descarreguei": o município é o do destino e não prova o trecho
		self.entregar_avisos()
		self.assertEqual(self.tela(v)["cancelamento"]["conta"], {"estado": "Sem local"})
		self.assertIsNone(self.acerto(v, self.eu)["acerto"]["devido"])

	def test_com_o_servidor_de_rota_fora_do_ar_o_job_faz_a_conta_depois(self):
		v = self.em_390_km()
		with patch.object(trajeto.Simulado, "trechos", side_effect=ConnectionError):
			self.assertEqual(self.cancelar(v)["cancelamento"]["conta"], {"estado": "A fazer"})
		cancelamento.acompanhar()
		self.assertEqual(self.tela(v)["cancelamento"]["conta"]["valor_devido"], 3000)

	def test_sem_sair_da_coleta_nao_ha_trecho(self):
		v = self.carregar()
		self.assertIsNone(self.cancelar(v)["cancelamento"]["conta"])


class TestAcerto(ComTrecho):
	def test_adiantamento_recebido_e_menor_que_o_devido_a_empresa_paga_a_diferenca(self):
		v = self.em_390_km()
		self.marcar(v, "Adiantamento")
		self.cancelar(v)
		self.evento(v, "Encerrar", local={"uf": "MG", "cod_mun": "3170206"})
		for ator in (self.empresa, self.eu):
			self.assertEqual(self.acerto(v, ator)["acerto"], {"trecho": 3000, "volta": 3000, "estadias": [], "devido": 6000, "recebido": 1800, "diferenca": 4200, "quem_paga": "Contratante"})

	def test_adiantamento_de_frete_cancelado_sem_trecho_vira_valor_a_acertar_sem_estorno(self):
		v = self.contratado()
		self.marcar(v, "Adiantamento")
		self.cancelar(v)
		frete = self.acerto(v)
		self.assertEqual(frete["acerto"], {"trecho": 0, "volta": 0, "estadias": [], "devido": 0, "recebido": 1800, "diferenca": 1800, "quem_paga": "Contratado"})
		self.assertEqual([(p["parcela"], p["situacao"]) for p in frete["parcelas"]], [("Adiantamento", "Recebido")])  # nada se desfaz

	def test_quem_recebeu_e_nao_tinha_marcado_ainda_marca_e_nao_ha_nao_recebi(self):
		v = self.carregar(self.contratado())
		self.cancelar(v)
		p = self.parcela(v, "Adiantamento")
		self.assertEqual((p["pode_recebi"], p["pode_nao_recebi"]), (True, False))
		self.recusa("Não recebi", self.eu, pagamento.marcar, v["frete"], "Adiantamento", 0)
		self.assertNotIn(v["frete"], [f["frete"] for f in self.dinheiro(self.empresa)["a_pagar"]])  # nada a pagar nem a acertar
		self.marcar(v, "Adiantamento")
		self.assertEqual(self.acerto(v, self.empresa)["acerto"]["diferenca"], 1800)
		self.assertIsNone(self.parcela(v, FINAL))


class TestEstadiaDoCancelado(ComTrecho):
	"""A espera continua devida (#105). 9 horas: 4 x 30 t x R$ 2,50 = R$ 300,00."""

	def estadias(self, v):
		return [(e["tipo"], e["situacao"], e["valor"]) for e in self.acerto(v)["acerto"]["estadias"]]

	def numeros(self, v):
		return tuple(self.acerto(v)["acerto"][k] for k in ("trecho", "devido", "recebido", "diferenca", "quem_paga"))

	def test_24_horas_sem_carregar_mostra_a_espera_e_o_valor_da_tabela_sem_documento(self):
		v = self.enviar(self.contratado())
		self.marcar(v, "Adiantamento")
		chegou = get_datetime(v["paradas"][0]["chegada"]["hora"])
		with self.freeze_time(add_to_date(chegou, hours=24)):
			self.cancelar(v, SEM_CARREGAR, self.eu)
		with self.freeze_time(add_to_date(chegou, hours=60)):  # não continua contando
			for ator in (self.eu, self.empresa):
				(e,) = self.tela(v, ator)["cancelamento"]["estadias"]
				self.assertEqual((e["tipo"], e["situacao"], e["horas"], e["valor"]), ("Coleta", "A acertar", 24, 1425))  # 19 x 30 x 2,50
				self.assertEqual((self.da_coleta(v, ator)["situacao"], self.da_coleta(v, ator)["pode_contestar"]), ("A acertar", False))
		self.assertEqual(self.numeros(v), (0, 1425, 1800, 375, "Contratado"))
		self.assertFalse(frappe.db.exists("Nota", {"referencia": ["like", f"{v['frete']}/%"]}))

	def test_o_gestor_que_cancela_com_o_caminhao_esperando_tambem_deve_a_espera(self):
		v = self.enviar(self.contratado())
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 9)
			self.cancelar(v)
		self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "A acertar", 300)], (0, 300, 0, 300, "Contratante")))

	def test_a_capacidade_contestada_com_o_caminhao_esperando_tambem_vai_para_a_equipe(self):
		v = self.enviar(self.contratado())
		self.como(self.empresa, estadia.contestar_capacidade, v["name"], v["paradas"][0]["parada"], "O caminhão é de 25 t.")
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 9)
			self.cancelar(v)
		self.assertEqual(self.estadias(v), [("Coleta", "Contestada", 300)])
		self.assertTrue(self.da_coleta(v)["pode_mandar_documento"])

	def test_espera_curta_nao_vira_estadia_e_para_de_contar(self):
		v = self.enviar(self.contratado())
		self.cancelar(v)
		with self.freeze_time(add_to_date(now_datetime(), hours=30)):
			self.assertIsNone(self.da_coleta(v))
			self.assertEqual(self.tela(v)["cancelamento"]["estadias"], [])

	def test_sem_a_capacidade_no_cadastro_os_lados_combinam(self):
		self.capacidade(0)
		v = self.enviar(self.contratado())
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 9)
			self.cancelar(v)
		self.assertEqual(self.estadias(v), [("Coleta", "A acertar", 0)])

	def test_valendo_continua_devida(self):
		v = self.esperar(9, self.contratado(), saida={"posicao": A_1_KM})
		self.cancelar(v)
		self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "Valendo", 300)], (0, 300, 0, 300, "Contratante")))

	def test_contestada_aparece_fora_da_soma_ate_a_equipe_decidir(self):
		for decisao, estadias, devido in (("Valendo", [("Coleta", "Valendo", 300)], 300), ("Negada", None, None)):
			with self.subTest(decisao):
				v = self.esperar(9, self.contratado(), saida={"posicao": A_1_KM})
				self.contestar(v)
				self.cancelar(v)
				self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "Contestada", 300)], (0, 0, 0, 0, None)))
				self.decidir_estadia(v, decisao)
				if devido:
					self.assertEqual((self.estadias(v), self.numeros(v)[1]), (estadias, devido))
				else:  # negada: não sobrou nada a acertar
					self.assertNotIn(v["frete"], [f["frete"] for f in self.dinheiro(self.empresa)["a_pagar"]])

	def test_no_documento_com_o_ct_e_valendo_soma_com_o_trecho_e_com_a_volta(self):
		v = self.em_390_km(v=self.seguir(self.autorizar(self.esperar(9, self.contratado()))))
		self.marcar(v, "Adiantamento")
		self.cancelar(v)
		self.evento(v, "Encerrar", local={"uf": "MG", "cod_mun": "3170206"})
		self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "No documento", 300)], (3000, 6300, 1800, 4500, "Contratante")))

	def test_com_a_nota_cancelada_a_estadia_sai_do_documento_e_continua_devida(self):
		v = self.autorizar(self.esperar(9, self.contratado()))
		self.cancelar(v)
		self.cancelar_documentos(v)
		self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "A acertar", 300)], (0, 300, 0, 300, "Contratante")))

	def test_paga_nao_vira_dinheiro_a_devolver(self):
		v = self.seguir(self.autorizar(self.esperar(9, self.contratado())))
		v = self.enviar(self.canhoto(self.enviar(v, 1, posicao=ENTREGA)), 1, "Saída", posicao=ENTREGA)
		self.marcar(v, ESTADIA)
		# Hoje o Recebi da Estadia só abre com o Frete concluído, que não se cancela: o estado é posto no banco.
		frappe.db.set_value("Frete", v["frete"], "situacao", "Cancelado")
		self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "Paga", 300)], (0, 300, 300, 0, None)))


class TestMotorista(ComCancelamento, ComMotorista):
	def test_o_motorista_nao_ve_valor_nenhum_do_cancelamento(self):
		gestor = self.transportadora(1)
		self.capacidade(30000, gestor)
		dirige = self.motorista(gestor)
		v = self.fechado(gestor)
		self.assumir(v, dirige, gestor)
		self.enviar(v, ator=dirige)
		with self.freeze_time(add_to_date(now_datetime(), hours=24, seconds=1)):
			self.cancelar(v, SEM_CARREGAR, gestor)
			# 19 x 30 x 2,50, e 2 centavos por segundo desde o Cheguei
			self.assertAlmostEqual(self.tela(v, gestor)["cancelamento"]["estadias"][0]["valor"], 1425, delta=0.9)
			visto = [self.ver(v["frete"], dirige), self.como(dirige, avisos.meus), self.avisos_do_frete(dirige)]
		self.assertIn("Viagem cancelada", str(visto))
		for segredo in ("R$", "1425", "1.425", "tonelada_hora", "capacidade_kg", "Estadia"):
			self.nao_vaza(segredo, frappe.as_json(visto))
		estadia = frappe.db.get_value("Estadia", {"frete": v["frete"]}, ["name", "caminhoneiro", "transportadora"], as_dict=True)
		self.assertEqual((estadia.caminhoneiro, estadia.transportadora), (None, gestor.empresa))
		for caminho, dados in (
			(f"/api/resource/Estadia/{estadia.name}", None), (f"/api/resource/{DOCTYPE}", None), ("/api/method/rota.frete.pagamento.meus", None),
			("/api/method/rota.frete.cancelamento.abrir", {"frete": v["frete"]}),
		):  # fmt: skip
			self.assertEqual(self.pela_api(dirige, caminho, dados).status_code, 403, caminho)


class TestNfse(ComCancelamento):
	def test_a_nfse_se_cancela_fora_do_app_e_quem_emite_marca(self):
		v = self.carregar()
		doc = self.nota(v)
		doc.append("documentos", {"tipo": "NFS-e", "situacao": "Autorizado", "chave": "5" * 50, "autorizado_em": now_datetime()})
		doc.documentos[-1].db_insert()
		doc.db_set("situacao", "Autorizada")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(self.cancelar(v)["cancelamento"]["acao"], "Cancelar a NFS-e")
		self.recusa("Só quem leva", self.empresa, cancelamento.cancelei_nfse, v["frete"], erro=frappe.PermissionError)
		tela = self.como(self.eu, cancelamento.cancelei_nfse, v["frete"])
		self.assertEqual((tela["situacao"], tela["cancelamento"]["para_o_contador"]), ("Cancelado", None))


class TestQuemPode(ComCancelamento, ComMotorista):
	def test_quem_nao_e_parte_o_motorista_e_a_api_generica_nao_cancelam(self):
		gestor = self.transportadora(1)
		v = self.fechado(gestor)
		estranho, outra = self.outro_tac(), self.gestor()
		dirige = self.motorista(gestor)
		frete = v["frete"]
		for ator in (estranho, outra, dirige):
			for metodo, dados in (("abrir", {}), ("cancelar", {"motivo": "Força maior"}), ("devolvida", {}), ("cancelei_nfse", {})):
				r = self.pela_api(ator, f"/api/method/rota.frete.cancelamento.{metodo}", {"frete": frete, **dados})
				self.assertEqual((r.status_code, r.json["exc_type"]), (403, "PermissionError"), (metodo, r.json))
		self.cancelar(v)
		nome = frappe.db.get_value(DOCTYPE, {"frete": frete})
		for ator in (self.empresa, gestor, estranho, dirige):  # nem quem é parte lê ou escreve pela API genérica
			for caminho, dados in ((f"/api/resource/{DOCTYPE}", None), (f"/api/resource/{DOCTYPE}/{nome}", None), (f"/api/resource/{DOCTYPE}", {"frete": frete, "carga": v["carga"]})):
				r = self.pela_api(ator, caminho, dados)
				self.assertEqual((r.status_code, r.json["exc_type"]), (403, "PermissionError"), caminho)
		for ator in (self.empresa, gestor):
			r = self.pela_api(ator, "/api/method/frappe.client.set_value", {"doctype": "Frete", "name": frete, "fieldname": "situacao", "value": "Contratado"})
			self.assertEqual((r.status_code, r.json["exc_type"]), (403, "PermissionError"))
		self.assertEqual(self.do_frete(v)[0], "Cancelado")

	def test_cancelar_solta_o_motorista_a_agenda_e_o_caminhao(self):
		gestor = self.transportadora(1)
		v = self.fechado(gestor)
		dirige = self.motorista(gestor)
		self.assumir(v, dirige, gestor)
		self.limpar_emails()
		self.cancelar(v)
		self.assertEqual(self.avisos_por_email(dirige), ["Viagem cancelada"])
		self.assertIsNone(self.como(dirige, viagem.abrir)["viagem"])
		outro = self.fechado(gestor)  # as mesmas datas, o mesmo motorista e o mesmo caminhão
		self.assumir(outro, dirige, gestor)
		self.assertEqual(self.situacao("Viagem", outro["name"]), "Atribuída")


class TestAoMesmoTempo(ComCancelamento):
	"""Por HTTP, com a Carga presa até todos esperarem por ela."""

	def juntos(self, v, *pedidos):
		carga = frappe.db.get_value("Frete", v["frete"], "carga")
		return [(r.status_code, r.json) for r in self.ao_mesmo_tempo(pedidos, [("Carga", carga)])]

	def pedido(self, v, ator, motivo):
		return ator, "rota.frete.cancelamento.cancelar", {"frete": v["frete"], "motivo": motivo}

	def test_os_dois_lados_cancelam_juntos_e_vale_o_primeiro(self):
		v = self.iniciar()
		respostas = self.juntos(v, self.pedido(v, self.eu, "Caminhoneiro desistiu"), self.pedido(v, self.empresa, "Carga cancelada"))
		self.assertEqual([s for s, _r in respostas], [200, 200])
		(c,) = frappe.get_all(DOCTYPE, {"frete": v["frete"]}, ["motivo", "culpa", "lado"])
		self.assertEqual(self.do_frete(v), ("Cancelado", c.motivo, c.culpa))
		self.assertEqual({r["message"]["cancelamento"]["motivo"] for _s, r in respostas}, {c.motivo})
		self.assertEqual(len(self.avisos_por_email(self.eu) + self.avisos_por_email(self.empresa)), 1)

	def test_cancelar_junto_com_o_cheguei_um_dos_dois_vale(self):
		v = self.iniciar()
		foto = jpeg()
		chegada = {
			"viagem": v["name"], "parada": v["paradas"][0]["parada"], "tipo": "Chegada", "foto": base64.b64encode(foto).decode(),
			"foto_hash": hashlib.sha256(foto).hexdigest(), "relogios": relogios(), "id_local": frappe.generate_hash(), "posicao": None,
		}  # fmt: skip
		(cancelou, _r), (chegou, _r2) = self.juntos(v, self.pedido(v, self.eu, "Caminhoneiro desistiu"), (self.eu, "rota.frete.viagem.registrar", chegada))
		self.assertEqual(sorted((cancelou == 200, chegou == 200)), [False, True])  # nunca os dois
		frete, da_viagem = self.do_frete(v)[0], self.situacao("Viagem", v["name"])
		self.assertEqual((frete, da_viagem), ("Cancelado", "Cancelada") if cancelou == 200 else ("Em execução", "Na coleta"))

	def test_cancelar_junto_com_o_recebi_nao_perde_o_adiantamento(self):
		v = self.contratado()
		respostas = self.juntos(
			v, self.pedido(v, self.empresa, "Carga cancelada"), (self.eu, "rota.frete.pagamento.marcar", {"frete": v["frete"], "parcela": "Adiantamento", "recebi": 1})
		)
		self.assertEqual([s for s, _r in respostas], [200, 200])
		(frete,) = self.dinheiro()["a_receber"]
		self.assertEqual((frete["situacao"], frete["acerto"]["diferenca"]), ("Cancelado", 1800))

	def test_cancelar_junto_com_o_iniciar_trajeto_nao_deixa_o_caminhao_sair(self):
		v = self.autorizado()
		(cancelou, _r), (saiu, _r2) = self.juntos(v, self.pedido(v, self.empresa, "Carga cancelada"), (self.eu, "rota.frete.viagem.iniciar_trajeto", {"viagem": v["name"], "relogios": relogios()}))
		self.assertEqual(cancelou, 200)
		self.assertEqual(self.do_cancelamento(v, "acao")[0], "Encerrar" if saiu == 200 else "Cancelar")

	def test_falha_no_envio_do_aviso_nao_desfaz_o_cancelamento(self):
		v = self.iniciar()
		with patch("rota.nucleo.correio.enviar", side_effect=RuntimeError):
			self.assertEqual(self.cancelar(v)["situacao"], "Cancelado")
		self.assertEqual(self.do_frete(v)[0], "Cancelado")
		frappe.db.delete("Error Log", {"method": ["like", "Aviso não enviado%"]})
