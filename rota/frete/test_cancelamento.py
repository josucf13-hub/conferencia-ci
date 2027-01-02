"""Cancelar um Frete (#108), pelas ações públicas e pela decisão da equipe no Desk, com o MariaDB de verdade.

João (`self.eu`) é o TAC que leva; Lima (`self.empresa`) contrata, e quem age é o Gestor dela. Os simuladores respondem pelos
serviços de fora. O tempo anda com `freeze_time` ou gravando a hora do fato para trás.
"""

import base64
import hashlib
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.database.mariadb.schema import MariaDBTable
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, get_datetime, now_datetime

from rota.emissor import emissao, eventos
from rota.frete import cancelamento, ciot, contratacao, estadia, filas, localizacao, nota as notas, pagamento, recurso, trajeto, viagem
from rota.frete.test_ciot import CIOT
from rota.frete.test_estadia import ESTADIA, ComEstadia
from rota.frete.test_localizacao import ComTrajeto
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_nota import ComNota
from rota.frete.test_pagamento import FINAL
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import A_1_KM, COLETA, ENTREGA, jpeg, relogios
from rota.nucleo import aparelho, avisos, empresa, formatos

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


class TestCancelarACarga(ComCancelamento):
	"""A Empresa tira do Mural a Carga que publicou: errada, repetida ou que não vai mais (#93, estado "Cancelada")."""

	def cancelar_a_carga(self, nome, ator=None):
		return self.como(ator or self.empresa, cancelamento.cancelar_carga, nome)

	def test_a_carga_publicada_sai_do_mural_e_quem_se_candidatou_e_avisado(self):
		nome = self.publicar()["name"]
		minha = self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["name"]
		self.limpar_emails()
		for _vez in range(2):  # o segundo toque não muda nada
			self.assertEqual(self.cancelar_a_carga(nome)["situacao"], "Cancelada")
		self.assertEqual((self.nomes_no_mural(), self.situacao("Candidatura", minha)), ([], "Recusada"))
		self.assertEqual(self.avisos_por_email(self.eu), ["A Carga foi cancelada"])

	def test_o_convite_sem_resposta_cai_junto_sem_culpa(self):
		nome = self.publicar(modalidade="Convite")["name"]
		frete = self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)["name"]
		self.limpar_emails()
		self.cancelar_a_carga(nome)
		self.assertEqual(self.avisos_por_email(self.eu), ["A Carga foi cancelada"])
		self.assertEqual(frappe.db.get_value("Frete", frete, ["situacao", "culpa"]), ("Cancelado", "Ninguém"))
		with self.assertRaises(frappe.ValidationError):
			self.como(self.eu, contratacao.responder, frete, aceita=1)

	def test_com_frete_fechado_so_os_caminhoes_que_faltam_saem_do_mural(self):
		nome = self.publicar(modalidade="Aceite imediato", caminhoes=3)["name"]
		frete = self.aceitar(nome)["name"]
		carga = self.cancelar_a_carga(nome)
		self.assertEqual((carga["situacao"], carga["caminhoes"], self.nomes_no_mural()), ("Contratada", 1, []))
		self.assertEqual(self.situacao("Frete", frete), "Contratado")

	def test_carga_ja_contratada_ou_de_outra_empresa_nao_se_cancela_por_aqui(self):
		outra, nome = self.gestor(), self.imediato()
		self.aceitar(nome)
		self.recusa("cancele o Frete", self.empresa, cancelamento.cancelar_carga, nome)
		self.recusa("outra Empresa", outra, cancelamento.cancelar_carga, nome, erro=frappe.PermissionError)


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

A_120_KM = {**A_390_KM, "latitude": -16.68 - 120 / 111.32}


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

	def test_sem_sair_da_coleta_nao_ha_trecho_e_sim_a_ida_e_a_volta(self):
		v = self.carregar()  # foi direto ao Cheguei: o app não guardou de onde ele saiu
		self.assertEqual(self.cancelar(v)["cancelamento"]["conta"], {"estado": "Sem local", "vazio": True, "falta_a_cidade": False})


class TestAntesDeCancelar(ComTrecho):
	"""A Empresa lê a conta antes de confirmar: a mesma que o cancelamento grava, e nada muda por ela ter olhado."""

	def conferir(self, v, ator=None, **dados):
		return self.como(ator or self.empresa, cancelamento.conferir, v["frete"], **dados)

	def test_na_estrada_a_empresa_ve_o_trecho_e_a_volta_e_nada_e_gravado(self):
		v = self.em_390_km()
		conta = self.conferir(v)["conta"]
		self.assertEqual((conta["valor_devido"], conta["volta"]["valor"], conta["volta"]["km"]), (3000, 3000, 390))
		self.assertEqual((self.do_frete(v, "situacao"), frappe.db.count(DOCTYPE)), ("Em execução", 0))
		self.assertEqual(self.cancelar(v)["cancelamento"]["conta"], conta)

	def test_sem_saber_onde_o_caminhao_esta_diz_quanto_custa_cada_km(self):
		self.assertEqual(self.conferir(self.em_transito(self.contratado())), {"conta": None, "por_km": 7.69})  # 6.000 / 780

	def test_com_o_servidor_de_rota_fora_do_ar_tambem_diz_o_km(self):
		v = self.em_390_km()
		with patch.object(trajeto.Simulado, "trechos", side_effect=ConnectionError):
			self.assertEqual(self.conferir(v), {"conta": None, "por_km": 7.69})

	def test_antes_de_sair_com_a_carga_a_conta_e_a_do_caminhao_vazio(self):
		"""Sem a posição da saída, a Empresa lê que os dois lados combinam; a volta da mercadoria não entra."""
		self.assertEqual(self.conferir(self.carregar()), {"conta": {"estado": "Sem local", "vazio": True, "falta_a_cidade": False}, "por_km": None})

	def test_so_a_empresa_que_contratou_confere_e_o_cep_tem_de_existir(self):
		v = self.em_390_km()
		self.recusa("Só quem contratou faz isto", self.eu, cancelamento.conferir, v["frete"], erro=frappe.PermissionError)
		self.recusa("Não achamos o CEP 99999-999", self.empresa, cancelamento.conferir, v["frete"], novo_destino="99999-999")


class TestCaminhaoVazio(ComCancelamento):
	"""O caminhão que saiu para a coleta e não pegou a estrada com a carga: a Empresa paga a ida rodada e a volta, por km do piso."""

	def sair(self, v, posicao=A_120_KM, ha=3, **cidade):
		"""Saiu há `ha` horas: o servidor de rota simulado anda a 60 km/h, e 120 km levam duas."""
		v = self.como(self.eu, viagem.sair, v["name"], posicao=posicao, **cidade)["viagem"]
		quando = add_to_date(frappe.db.get_value("Viagem", v["name"], "iniciada_em"), hours=-ha)
		frappe.db.set_value("Ponto do Trajeto", {"viagem": v["name"]}, "hora", quando)
		frappe.db.set_value("Viagem", v["name"], "iniciada_em", quando, update_modified=False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return v

	def conta(self, v, ator=None):
		return self.tela(v, ator)["cancelamento"]["conta"]

	def test_na_coleta_sem_carga_a_empresa_ve_antes_e_paga_a_ida_e_a_volta(self):
		v = self.enviar(self.sair(self.iniciar()))
		antes = self.como(self.empresa, cancelamento.conferir, v["frete"])["conta"]
		self.assertEqual((antes["km"], antes["valor_dos_km"], antes["parte_fixa"], antes["valor_devido"]), (120, 1200, 0, 1200))
		self.assertEqual(self.do_frete(v, "situacao"), "Em execução")  # conferir não cancela
		self.cancelar(v)
		for ator in (self.empresa, self.eu):
			self.assertEqual(self.conta(v, ator), antes)

	def test_com_a_carga_no_caminhao_soma_a_parte_fixa_do_piso(self):
		v = self.carregar(self.sair(self.iniciar()))
		conta = self.cancelar(v)["cancelamento"]["conta"]
		self.assertEqual((conta["valor_dos_km"], conta["parte_fixa"], conta["valor_devido"]), (1200, 500, 1700))

	def dizer(self, v, municipio="Goiânia", uf="GO", ator=None):
		return self.como(ator or self.eu, cancelamento.dizer_onde, v["frete"], municipio, uf)["cancelamento"]["conta"]

	def nao_vira_empresa(self):
		self.recusa("a conta dele ainda pode mudar", self.eu, empresa.criar)
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("Membro da Empresa", {"cpf": self.eu.cpf}))

	def test_quem_leva_so_vira_empresa_com_a_conta_feita_e_o_prazo_do_recurso_vencido(self):
		self.com_a_tabela_de_cep()
		v = self.sair(self.iniciar(), ha=1)
		self.cancelar(v)
		self.nao_vira_empresa()  # só ele diz em que cidade estava
		self.dizer(v)
		self.nao_vira_empresa()  # as 48 horas correm
		with self.freeze_time(add_to_date(now_datetime(), hours=49)):
			self.assertTrue(self.como(self.eu, empresa.criar)["empresa"])

	def test_com_o_recurso_sem_resposta_ele_tambem_espera(self):
		v = self.enviar(self.sair(self.iniciar()))
		self.cancelar(v)
		self.como(self.eu, recurso.recorrer, v["frete"], "Rodei mais.")
		with self.freeze_time(add_to_date(now_datetime(), hours=49)):
			self.nao_vira_empresa()

	def test_antes_de_chegar_a_empresa_ve_o_maximo_e_a_conta_espera_a_cidade(self):
		self.com_a_tabela_de_cep()
		v = self.sair(self.iniciar(), ha=1)
		antes = self.como(self.empresa, cancelamento.conferir, v["frete"])["conta"]
		self.assertIsNone(antes["ate_onde"])
		self.assertAlmostEqual(antes["valor_devido"], 875, delta=5)  # 1 hora de estrada e os 10 minutos de PARA_LER, com a folga
		self.assertEqual(self.cancelar(v)["cancelamento"]["conta"], {"estado": "A fazer", "vazio": True, "falta_a_cidade": True})
		cancelamento.acompanhar()  # o job não inventa os km
		self.assertEqual(self.conta(v)["estado"], "A fazer")
		self.recusa("Não achamos Goiania dos Ipes", self.eu, cancelamento.dizer_onde, v["frete"], "Goiania dos Ipes", "GO")
		self.recusa("Só quem", self.empresa, cancelamento.dizer_onde, v["frete"], "Goiânia", "GO", erro=frappe.PermissionError)
		conta = self.dizer(v)
		self.assertEqual((conta["km"], conta["valor_devido"], conta["ate_onde"]), (75, 750, "GOIANIA/GO"))
		self.assertEqual(self.conta(v), conta)  # a Empresa lê de onde veio o dado
		self.assertEqual(self.dizer(v, "São Paulo", "SP"), conta)  # de novo, não muda
		self.assertEqual([self.tela(v, ator)["recurso"]["pode"] for ator in (self.empresa, self.eu)], [True, True])

	def test_o_maximo_que_a_empresa_viu_e_um_teto_de_verdade(self):
		"""A conta cresce com o tempo de estrada: demorou a confirmar, ela lê o valor novo antes. O que vale nunca passa do que ela viu."""
		self.com_a_tabela_de_cep()
		v = self.sair(self.iniciar(), ha=0.5)
		visto = self.como(self.empresa, cancelamento.conferir, v["frete"])["conta"]["valor_devido"]
		with self.freeze_time(add_to_date(now_datetime(), minutes=40)):
			self.recusa("O valor mudou", self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada", valor_visto=visto)
			self.assertEqual(self.do_frete(v, "situacao"), "Em execução")
			visto = self.como(self.empresa, cancelamento.conferir, v["frete"])["conta"]["valor_devido"]
		with self.freeze_time(add_to_date(now_datetime(), minutes=45)):  # leu, pensou 5 minutos e confirmou
			self.como(self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada", valor_visto=visto)
			conta = self.dizer(v)
		self.assertEqual(conta["estado"], "Feita")
		self.assertLessEqual(conta["valor_devido"], visto)

	def test_a_conta_que_sai_depois_respeita_o_que_a_empresa_aceitou(self):
		"""Com o servidor de rota fora do ar na hora, a conta sai pelo job; se ele responder mais, vale o que ela viu."""
		v = self.enviar(self.sair(self.iniciar()))
		with patch.object(cancelamento, "_exigir_o_que_viu"), patch.object(trajeto.Simulado, "trechos", side_effect=ConnectionError):
			self.como(self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada", valor_visto=900)
		with self.freeze_time(add_to_date(now_datetime(), hours=1)):
			cancelamento.acompanhar()
		conta = self.conta(v)
		self.assertEqual((conta["estado"], conta["valor_dos_km"], conta["valor_devido"]), ("Feita", 1200, 900))

	def test_o_caminhao_saiu_enquanto_a_empresa_decidia(self):
		"""A tela não mostrou valor nenhum, e agora há o que pagar."""
		v = self.iniciar()
		self.assertIsNone(self.como(self.empresa, cancelamento.conferir, v["frete"]))
		self.sair(v)
		self.recusa("O valor mudou", self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada", valor_visto=0)

	def test_sem_a_cidade_em_48_horas_as_partes_combinam(self):
		v = self.sair(self.iniciar())
		self.cancelar(v)
		with self.freeze_time(add_to_date(now_datetime(), hours=49)):
			cancelamento.acompanhar()
			self.assertEqual(self.conta(v)["estado"], "Sem local")
			self.recusa("não espera mais a cidade", self.eu, cancelamento.dizer_onde, v["frete"], "Goiânia", "GO")

	def test_saida_sem_posicao_vale_a_cidade_informada_e_a_empresa_contesta(self):
		self.com_a_tabela_de_cep()
		v = self.enviar(self.sair(self.iniciar(), None, ha=40, municipio="São Paulo", uf="SP"))
		conta = self.cancelar(v)["cancelamento"]["conta"]
		self.assertEqual((conta["saiu_de"], conta["ate_onde"]), ("SAO PAULO/SP", "a coleta"))
		self.assertGreater(conta["km"], 600)
		self.como(self.empresa, recurso.recorrer, v["frete"], "Ele estava em Anápolis.")
		r = frappe.get_doc("Recurso do Frete", {"frete": v["frete"]})
		self.assertEqual(r.pedido_por, "Contratante")
		r.update({"situacao": "Revista", "valor_devido": 1000, "resposta": "A portaria confirma."})
		r.save()
		self.assertEqual(self.conta(v, self.eu)["valor_devido"], 1000)

	def test_quando_os_dois_lados_podem_recorrer_o_recurso_de_um_nao_fecha_o_do_outro(self):
		self.com_a_tabela_de_cep()
		v = self.enviar(self.sair(self.iniciar(), None, ha=40, municipio="São Paulo", uf="SP"))
		self.cancelar(v)
		self.como(self.eu, recurso.recorrer, v["frete"], "Rodei mais.")
		tela = self.tela(v)["recurso"]
		self.assertEqual((tela["pode"], tela["pedido"], tela["do_outro"]["motivo"]), (True, None, "Rodei mais."))
		for _vez in range(2):  # de novo, não muda nada
			self.como(self.empresa, recurso.recorrer, v["frete"], "Ele estava em Anápolis.")
		self.assertEqual(sorted(frappe.get_all("Recurso do Frete", {"frete": v["frete"]}, pluck="pedido_por")), ["Contratado", "Contratante"])

		r = frappe.get_doc("Recurso do Frete", {"frete": v["frete"], "pedido_por": "Contratante"})
		r.update({"situacao": "Revista", "valor_devido": 1000, "resposta": "A portaria confirma."}).save()
		r = frappe.get_doc("Recurso do Frete", {"frete": v["frete"], "pedido_por": "Contratado"})
		r.update({"situacao": "Mantida", "resposta": "Nada novo."}).save()
		self.assertEqual(self.conta(v, self.eu)["valor_devido"], 1000)  # manter é manter o que a primeira decisão deixou
		tela = self.tela(v, self.eu)["recurso"]
		self.assertEqual((tela["pedido"]["valor_antes"], tela["pedido"]["valor_devido"], tela["do_outro"]["valor_devido"]), (1000, 1000, 1000))

	def test_a_decisao_que_muda_o_valor_da_48_horas_a_quem_ainda_nao_recorreu(self):
		"""Quem leva concordou com o valor antigo; a equipe baixou depois do prazo dele, e ele ainda pode discordar do novo."""
		self.com_a_tabela_de_cep()
		v, agora = self.enviar(self.sair(self.iniciar(), None, ha=40, municipio="São Paulo", uf="SP")), now_datetime()
		self.cancelar(v)
		with self.freeze_time(add_to_date(agora, hours=47)):
			self.como(self.empresa, recurso.recorrer, v["frete"], "Ele estava em Anápolis.")
		with self.freeze_time(add_to_date(agora, hours=50)):
			self.assertFalse(self.tela(v, self.eu)["recurso"]["pode"])
			r = frappe.get_doc("Recurso do Frete", {"frete": v["frete"]})
			r.update({"situacao": "Revista", "valor_devido": 1000, "resposta": "A portaria confirma."}).save()
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
			self.assertEqual([self.tela(v, ator)["recurso"]["pode"] for ator in (self.empresa, self.eu)], [False, True])
			aviso = {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}), "assunto": "Decisão do recurso"}
			prazo = formatos.data_hora(add_to_date(agora, hours=98))
			self.assertIn(f"Quem ainda não recorreu pode recorrer até {prazo}.", frappe.db.get_value("Aviso", aviso, "texto"))
		with self.freeze_time(add_to_date(agora, hours=99)):
			self.recusa("O prazo para recorrer", self.eu, recurso.recorrer, v["frete"], "Rodei mais.")
		with self.freeze_time(add_to_date(agora, hours=97)):
			self.assertEqual(self.como(self.eu, recurso.recorrer, v["frete"], "Rodei mais.")["pedido"]["valor_antes"], 1000)

	def test_excluir_a_conta_tira_so_o_recurso_de_quem_escreveu(self):
		"""Quem levou informou a cidade e excluiu a conta: a Empresa ainda tem a decisão que pediu."""
		self.com_a_tabela_de_cep()
		v = self.enviar(self.sair(self.iniciar(), None, ha=40, municipio="São Paulo", uf="SP"))
		self.cancelar(v)
		for ator in (self.eu, self.empresa):
			self.como(ator, recurso.recorrer, v["frete"], "Texto pessoal")
		frappe.set_user("Administrator")
		recurso.ao_excluir_conta(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}), [])
		self.assertEqual(frappe.get_all("Recurso do Frete", {"frete": v["frete"]}, pluck="pedido_por"), ["Contratante"])
		r = frappe.get_doc("Recurso do Frete", {"frete": v["frete"]})
		r.update({"situacao": "Revista", "valor_devido": 1000, "resposta": "A portaria confirma."}).save()
		self.assertEqual(self.conta(v)["valor_devido"], 1000)
		frappe.set_user("Administrator")
		recurso.ao_excluir_conta("pessoa-sem-cadastro", [frappe.db.get_value("Empresa", self.empresa.empresa, "emitente")])  # o produtor rural que contrata
		self.assertFalse(frappe.db.exists("Recurso do Frete", {"frete": v["frete"]}))

	def test_a_posicao_inventada_so_vale_ate_onde_o_tempo_deixa(self):
		"""A 900 km, com o Cheguei 5 minutos depois: a Empresa paga só o que cabe em 5 minutos de estrada."""
		v = self.enviar(self.sair(self.iniciar(), {**A_120_KM, "latitude": COLETA["latitude"] - 900 / 111.32}, ha=5 / 60))
		conta = self.cancelar(v)["cancelamento"]["conta"]
		self.assertLess(conta["km"], 8)
		self.assertLess(conta["valor_devido"], 80)

	def test_nunca_passa_do_valor_do_frete(self):
		v = self.enviar(self.sair(self.iniciar(), {**A_120_KM, "latitude": COLETA["latitude"] - 900 / 111.32}, ha=16))
		self.assertEqual(self.cancelar(v)["cancelamento"]["conta"]["valor_devido"], self.do_frete(v, "valor"))

	def test_24_horas_sem_carregar_a_empresa_deve_a_mesma_conta_e_pode_contestar(self):
		v = self.enviar(self.sair(self.iniciar()))
		with self.freeze_time(add_to_date(now_datetime(), hours=25)):
			self.cancelar(v, SEM_CARREGAR, self.eu)
			self.assertEqual(self.conta(v)["valor_devido"], 1200)
			self.assertEqual([self.tela(v, ator)["recurso"]["pode"] for ator in (self.empresa, self.eu)], [True, False])
			self.recusa("Empresa", self.eu, recurso.recorrer, v["frete"], "quero mais", erro=frappe.PermissionError)
			self.como(self.empresa, recurso.recorrer, v["frete"], "A doca chamou e ele não estava.")
			r = frappe.get_doc("Recurso do Frete", {"frete": v["frete"]})
			self.assertEqual(r.pedido_por, "Contratante")
			r.update({"situacao": "Revista", "valor_devido": 300, "resposta": "A portaria confirma."})
			r.save()
			self.assertEqual(self.conta(v, self.eu)["valor_devido"], 300)

	def test_quem_desiste_por_vontade_propria_nao_recebe(self):
		v = self.sair(self.iniciar())
		self.assertIsNone(self.cancelar(v, "Caminhoneiro desistiu", self.eu)["cancelamento"]["conta"])

	def test_antes_de_sair_para_a_coleta_nao_ha_conta(self):
		v = self.iniciar()
		self.assertIsNone(self.como(self.empresa, cancelamento.conferir, v["frete"]))
		self.assertIsNone(self.cancelar(v)["cancelamento"]["conta"])

	def test_sem_posicao_que_sirva_na_saida_as_partes_combinam(self):
		for posicao in (None, {**A_120_KM, "simulada": 1}, {**A_120_KM, "precisao": 20_000}):
			with self.subTest(posicao):
				v = self.sair(self.iniciar(), posicao)
				self.assertEqual(self.cancelar(v)["cancelamento"]["conta"], {"estado": "Sem local", "vazio": True, "falta_a_cidade": False})
				self.assertFalse(frappe.db.exists("Ponto do Trajeto", {"viagem": v["name"]}))

	def test_a_empresa_nao_ve_de_onde_o_caminhao_saiu(self):
		v = self.sair(self.iniciar())
		self.assertIsNone(self.como(self.empresa, localizacao.ver, v["name"])["posicao"])
		self.assertNotIn(str(round(A_120_KM["latitude"], 4)), frappe.as_json(self.cancelar(v)))


class TestIndiceDoRecurso(IntegrationTestCase):
	def test_o_site_que_ja_tinha_a_tabela_deixa_de_exigir_um_recurso_so_por_frete(self):
		"""A troca de índice que o migrate faz, numa cópia vazia da tabela com o índice único de antes."""
		copia = "tabRecurso do Frete de Antes"
		frappe.db.sql_ddl("create or replace table `tabRecurso do Frete de Antes` like `tabRecurso do Frete`")
		self.addCleanup(frappe.db.sql_ddl, "drop table if exists `tabRecurso do Frete de Antes`")
		frappe.db.sql_ddl("alter table `tabRecurso do Frete de Antes` drop index if exists `frete`, drop index if exists `frete_index`")
		frappe.db.sql_ddl("alter table `tabRecurso do Frete de Antes` add unique index `frete` (`frete`)")
		self.assertTrue(frappe.db.get_column_index(copia, "frete", unique=True))
		tabela = MariaDBTable("Recurso do Frete")
		tabela.table_name = copia
		tabela.setup_table_columns()
		tabela.alter()
		self.assertFalse(frappe.db.get_column_index(copia, "frete", unique=True))
		self.assertTrue(frappe.db.get_column_index(copia, "frete", unique=False))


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
		v = self.contratado()
		self.cancelar(v)
		p = self.parcela(v, "Adiantamento")
		self.assertEqual((p["pode_recebi"], p["pode_nao_recebi"]), (True, False))
		self.recusa("Não recebi", self.eu, pagamento.marcar, v["frete"], "Adiantamento", 0)
		self.assertNotIn(v["frete"], [f["frete"] for f in self.dinheiro(self.empresa)["a_pagar"]])  # nada a pagar nem a acertar
		self.marcar(v, "Adiantamento")
		self.assertEqual(self.acerto(v, self.empresa)["acerto"]["diferenca"], 1800)
		self.assertIsNone(self.parcela(v, FINAL))


class TestEstadiaDoCancelado(ComTrecho):
	"""A espera continua devida (#105). 9 horas: 4 x 30 t x R$ 2,50 = R$ 300,00. O caminhão sai de ao lado da coleta: a ida e a
	volta vazias, que a Empresa também deve, dão zero e não escondem a conta da espera. Com a carga já no caminhão, entram os
	R$ 500,00 da parte fixa do piso."""

	def contratado(self, *args, **dados):
		v = super().contratado(*args, **dados)
		return self.como(self.eu, viagem.sair, v["name"], posicao=COLETA)["viagem"]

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
		self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "Valendo", 300)], (500, 800, 0, 800, "Contratante")))

	def test_contestada_aparece_fora_da_soma_ate_a_equipe_decidir(self):
		for decisao, estadias, devido in (("Valendo", [("Coleta", "Valendo", 300)], 800), ("Negada", [], 500)):
			with self.subTest(decisao):
				v = self.esperar(9, self.contratado(), saida={"posicao": A_1_KM})
				self.contestar(v)
				self.cancelar(v)
				self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "Contestada", 300)], (500, 500, 0, 500, "Contratante")))
				self.decidir_estadia(v, decisao)
				self.assertEqual((self.estadias(v), self.numeros(v)[1]), (estadias, devido))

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
		self.assertEqual((self.estadias(v), self.numeros(v)), ([("Coleta", "A acertar", 300)], (500, 800, 0, 800, "Contratante")))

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
