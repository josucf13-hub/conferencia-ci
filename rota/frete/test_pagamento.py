"""A pagar e a receber, com "Recebi" (#104), como as pessoas logadas dos dois lados e a equipe no Desk.

MariaDB de verdade e os simuladores de sempre. O João é o TAC (`self.eu`) e a Lima é a Empresa (`self.empresa`). Para o
tempo passar, o teste recua as datas gravadas ou usa o freeze_time. Contas, chaves e comprovantes são FICTÍCIOS.
"""

import base64
import io
from unittest.mock import patch

import frappe
from frappe.utils import add_days, get_datetime, getdate, now_datetime
from PIL import Image

from rota.emissor.suspensao import dias_uteis
from rota.frete import atribuicao, carga, contratacao, filas, localizacao, pagamento
from rota.frete.test_entrega import ComEntrega
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import ENTREGA
from rota.nucleo import conta as conta_da_pessoa
from rota.nucleo import empresa

ADIANTAMENTO, FINAL = "Adiantamento", "Pagamento final"
PIX = {"parentesco": "A própria pessoa ou Empresa", "pix": "joao@exemplo.com"}
DOCTYPES = ("Pagamento do Frete", "Contestacao do Pagamento", "Conta do Contratado")


def imagem(formato):
	saida = io.BytesIO()
	Image.new("RGB", (8, 8), "white").save(saida, formato)
	return saida.getvalue()


PDF = imagem("PDF")


def anexo(conteudo=PDF):
	return base64.b64encode(conteudo).decode()


class ComPagamento(ComEntrega):
	"""Um Frete de R$ 6.000,00 com adiantamento de R$ 1.800,00 e 10 dias úteis; os próximos tickets usam também."""

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for nome in frappe.get_all("File", {"attached_to_doctype": pagamento.CONTESTACAO}, pluck="name"):
			frappe.delete_doc("File", nome, force=True)
		for doctype in DOCTYPES:
			frappe.db.delete(doctype)
		frappe.db.delete("Alerta", {"alvo": "Pagamentos contestados"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		super().tearDown()

	def contratado(self, ator=None, valor=6000, **dados):
		"""O Frete fechado, com CIOT e Vale-Pedágio, ainda sem carregar."""
		frete = self.aceitar(self.imediato(valor=valor, **dados), ator, valor=valor)["name"]
		self.registrar(frete)
		self.pedagio(frete)
		return self.ver(frete, ator)

	def entregue(self, **dados):
		return self.ate_o_fim(self.contratado(**dados))

	def dinheiro(self, ator=None):
		return self.como(ator or self.eu, pagamento.meus)

	def parcela(self, v, qual, ator=None):
		"""A parcela deste Frete, na tela de quem paga ou de quem recebe."""
		tela = self.dinheiro(ator)
		(frete,) = [f for f in (*tela["a_pagar"], *tela["a_receber"]) if f["frete"] == v["frete"]]
		return next((p for p in frete["parcelas"] if p["parcela"] == qual), None)

	def marcar(self, v, qual=FINAL, recebi=1, ator=None, **dados):
		return self.como(ator or self.eu, pagamento.marcar, v["frete"], qual, recebi, **dados)

	def vencer(self, v, dias=60):
		"""Como se o Frete tivesse concluído há `dias`."""
		frappe.db.set_value("Frete", v["frete"], "concluido_em", add_days(now_datetime(), -dias))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def contestacao(self, v, qual=FINAL):
		return frappe.get_doc(pagamento.CONTESTACAO, {"frete": v["frete"], "parcela": qual})

	def nao_recebi(self, qual=FINAL):
		"""O João entregou, o prazo passou e ele marca que não recebeu."""
		v = self.entregue()
		self.vencer(v)
		self.limpar_emails()
		self.marcar(v, qual, 0)
		return v

	def sem_resposta(self, v):
		"""Os 2 dias úteis da Empresa passaram e o job rodou."""
		frappe.db.set_value(pagamento.CONTESTACAO, self.contestacao(v).name, "responder_ate", add_days(now_datetime(), -1))
		pagamento.levar_a_equipe()

	def decidir(self, v, situacao, resposta="Conferido com o comprovante e o extrato."):
		"""A pessoa da equipe, no formulário do Desk."""
		frappe.set_user("Administrator")
		doc = self.contestacao(v)
		doc.update({"situacao": situacao, "resposta": resposta})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return doc

	def divida(self):
		v = self.nao_recebi()
		self.sem_resposta(v)
		self.decidir(v, "Dívida confirmada")
		return v

	def recusa(self, texto, ator, funcao, *args, **dados):
		with self.assertRaisesRegex(frappe.ValidationError, texto) as erro:
			self.como(ator, funcao, *args, **dados)
		frappe.db.rollback()
		return str(erro.exception)


class TestQuantoEAteQuando(ComPagamento):
	def test_joao_aceita_emite_entrega_marca_o_adiantamento_de_1800_e_a_lima_ve_4200_a_pagar(self):
		v = self.entregue()
		antes = self.parcela(v, ADIANTAMENTO)
		self.assertEqual((antes["situacao"], antes["valor"]), ("A pagar", 1800))

		self.marcar(v, ADIANTAMENTO)

		lima = self.dinheiro(self.empresa)
		self.assertEqual((len(lima["a_pagar"]), lima["a_receber"]), (1, []))
		adiantamento, final = lima["a_pagar"][0]["parcelas"]
		self.assertEqual((adiantamento["situacao"], adiantamento["valor"], adiantamento["informado_por"]), ("Recebido", 1800, "Contratado"))
		self.assertEqual((final["situacao"], final["valor"], final["da_nota"]), ("A pagar", 4200, True))
		concluido = self.do_frete(v, "concluido_em")
		self.assertEqual(getdate(final["vence_em"]), dias_uteis(concluido, 10))

	def test_sem_estadia_o_valor_a_pagar_e_igual_ao_total_mostrado_antes_de_contratar(self):
		nome = self.imposto()
		tela = self.como(self.eu, contratacao.condicoes, nome)
		self.assertGreater(tela["total"], tela["valor"])  # com IBS e CBS por cima
		frete = self.aceitar(nome)["name"]
		self.registrar(frete)
		self.pedagio(frete)
		combinado = self.parcela({"frete": frete}, FINAL)
		self.assertEqual((combinado["da_nota"], combinado["vence_em"], combinado["valor"]), (False, None, round(tela["total"] - 1800, 2)))

		v = self.ate_o_fim(self.ver(frete))

		parcelas = [self.parcela(v, p, self.empresa) for p in (ADIANTAMENTO, FINAL)]
		self.assertEqual(round(sum(p["valor"] for p in parcelas), 2), tela["total"])
		self.assertTrue(parcelas[1]["da_nota"])

	def imposto(self):
		"""Uma Carga aceita por quem é do regime normal: a Nota leva IBS e CBS (como em test_contratar)."""
		frappe.db.set_value("Emitente", self.emitente().name, "regime", "3")
		frappe.get_doc({
			"doctype": "Aliquota de ICMS", "tipo_servico": "Normal", "uf_inicio": "GO", "uf_fim": "SP", "cst": "00", "aliquota": 12,
			"inicio_vigencia": "2026-01-01", "fonte": "Teste do #104",
		}).insert()  # fmt: skip
		self.addCleanup(lambda: (frappe.db.delete("Aliquota de ICMS", {"fonte": "Teste do #104"}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return self.imediato()

	def test_o_valor_vem_da_nota_e_nao_da_conta_do_frete(self):
		v = self.entregue()
		frappe.db.set_value("Frete", v["frete"], {"total": 1, "valor": 1})
		self.assertEqual(self.parcela(v, FINAL)["valor"], 4200)

	def test_sem_adiantamento_ha_uma_parcela_so(self):
		v = self.entregue(adiantamento=0)
		self.assertIsNone(self.parcela(v, ADIANTAMENTO))
		self.assertEqual(self.parcela(v, FINAL)["valor"], 6000)

	def test_o_vencimento_nao_passa_de_30_dias_uteis_da_emissao(self):
		v = self.entregue(prazo_dias_uteis=30)
		emissao = getdate(add_days(getdate(), -20))
		frappe.db.set_value("Documento da Nota", {"parent": self.nota_do_frete(v), "tipo": "CT-e"}, "emissao", emissao)
		self.assertEqual(getdate(self.parcela(v, FINAL)["vence_em"]), dias_uteis(emissao, 30))

	def nota_do_frete(self, v):
		return frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})


class TestInssEsSest(ComPagamento):
	def aviso(self, v):
		lados = ((self.eu, "a_receber"), (self.empresa, "a_pagar"))
		return [next(f["retem_inss"] for f in self.como(ator, pagamento.meus)[lista] if f["frete"] == v["frete"]) for ator, lista in lados]

	def test_so_avisa_quando_quem_paga_e_pessoa_juridica_e_quem_leva_nao_tem_cnpj(self):
		v = self.entregue()
		self.assertEqual(self.aviso(v), [False, False])  # com CNPJ não há desconto
		emitente = frappe.db.get_value("Emitente", {"cnpj": self.cnpj(self.eu)})
		frappe.db.set_value("Emitente", emitente, {"cnpj": None, "cpf": self.eu.cpf})
		frappe.db.set_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})}, "caminho", "CNTA")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.aviso(v), [True, True])
		frappe.db.set_value("Empresa", self.empresa.empresa, {"cnpj": None, "cpf": "52998224725"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.aviso(v), [False, False])  # o produtor rural com CPF não desconta (Lei 10.666/2003, art. 4º, § 3º)


class TestRecebi(ComPagamento):
	def test_marcar_recebi_duas_vezes_conta_uma(self):
		v = self.entregue()
		for _vez in range(2):
			resposta = self.marcar(v, ADIANTAMENTO, id_local="toque-1", relogios={})
		self.assertEqual(resposta["parcelas"][0]["situacao"], "Recebido")
		self.assertEqual(frappe.db.count(pagamento.DOCTYPE, {"frete": v["frete"]}), 1)
		self.assertEqual(frappe.db.count("Evento de Auditoria", {"acao": "Pagamento recebido", "referencia_nome": f"{v['frete']}-{ADIANTAMENTO}"}), 1)

	def test_dois_toques_juntos_contam_um(self):
		v = self.entregue()
		pedido = (self.eu, "rota.frete.pagamento.marcar", {"frete": v["frete"], "parcela": FINAL, "recebi": 1})
		respostas = self.ao_mesmo_tempo([pedido, pedido], [("Carga", v["carga"])])
		self.assertEqual([r.status_code for r in respostas], [200, 200])
		self.assertEqual(frappe.db.count(pagamento.DOCTYPE, {"frete": v["frete"]}), 1)

	def test_recebi_so_vale_para_o_valor_que_a_pessoa_viu(self):
		"""Guardada sem sinal, a marca chega depois de o valor mudar, e só a plataforma desfaz um Recebi."""
		v = self.entregue()
		visto = self.parcela(v, FINAL)["valor"]
		with self.assertRaisesRegex(frappe.ValidationError, "valor deste pagamento mudou"):
			self.marcar(v, valor=visto - 1)
		self.assertEqual(frappe.db.count(pagamento.DOCTYPE, {"frete": v["frete"]}), 0)
		self.assertEqual(self.marcar(v, valor=visto)["parcelas"][1]["situacao"], "Recebido")

	def test_nao_recebi_so_abre_depois_do_vencimento(self):
		v = self.contratado()
		self.recusa("depois do vencimento", self.eu, pagamento.marcar, v["frete"], ADIANTAMENTO, 0)
		v = self.ate_o_fim(v)
		self.recusa("depois do vencimento", self.eu, pagamento.marcar, v["frete"], FINAL, 0)
		vence = get_datetime(self.parcela(v, FINAL)["vence_em"])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		with self.freeze_time(vence):
			self.recusa("depois do vencimento", self.eu, pagamento.marcar, v["frete"], FINAL, 0)
		with self.freeze_time(add_days(vence, 1)):
			self.assertEqual(self.marcar(v, FINAL, 0)["parcelas"][1]["situacao"], "Não recebido")

	def test_o_pagamento_final_so_se_marca_com_o_frete_concluido(self):
		v = self.carregar(self.contratado())
		self.recusa("depois da entrega", self.eu, pagamento.marcar, v["frete"], FINAL, 1)
		self.recusa("não existe", self.eu, pagamento.marcar, v["frete"], "Estadia", 1)

	def test_quem_marcou_nao_recebi_pode_marcar_recebi_e_o_repetido_atrasado_nao_volta(self):
		v = self.nao_recebi()
		self.assertEqual(self.marcar(v, FINAL, 0)["parcelas"][1]["situacao"], "Não recebido")  # de novo, nada muda
		self.assertEqual(self.marcar(v)["parcelas"][1]["situacao"], "Recebido")
		self.assertEqual(self.marcar(v, FINAL, 0)["parcelas"][1]["situacao"], "Recebido")  # o toque sem sinal chegou depois
		self.assertEqual(self.contestacao(v).situacao, "Recebido")
		self.assertEqual(frappe.db.get_value(pagamento.DOCTYPE, {"frete": v["frete"]}, "resultado"), "Com atraso")

	def test_quem_se_enganou_no_nao_recebi_diz_que_caiu_no_prazo(self):
		v = self.nao_recebi()
		self.marcar(v, no_prazo=1)
		self.assertEqual(frappe.db.get_value(pagamento.DOCTYPE, {"frete": v["frete"]}, "resultado"), "Sem atraso")

	def test_quem_errou_o_recebi_pede_a_equipe_que_volta_com_o_motivo(self):
		v = self.entregue()
		self.vencer(v)
		self.marcar(v)
		doc = frappe.get_doc(pagamento.DOCTYPE, {"frete": v["frete"], "parcela": FINAL})
		with self.assertRaisesRegex(frappe.ValidationError, "motivo"):
			doc.update({"situacao": "A pagar"}).save()
		doc.reload()
		doc.update({"situacao": "A pagar", "correcao": "Tocou no botão errado, contou no chamado."})
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.parcela(v, FINAL)["situacao"], "A pagar")
		self.assertEqual(self.marcar(v, FINAL, 0)["parcelas"][1]["situacao"], "Não recebido")
		doc.reload()
		with self.assertRaisesRegex(frappe.ValidationError, "Só o Recebido"):
			doc.update({"situacao": "Recebido", "correcao": "x"}).save()

	def test_adiantamento_nao_recebido_depois_de_emitir_espera_sem_culpa(self):
		v = self.contratado()
		self.assertIsNone(pagamento.espera_sem_culpa(v["frete"]))
		v = self.autorizar(self.carregar(v))
		self.assertIsNone(pagamento.espera_sem_culpa(v["frete"]))  # vencido, mas ninguém disse que não caiu
		self.assertTrue(self.parcela(v, ADIANTAMENTO)["pode_nao_recebi"])

		self.marcar(v, ADIANTAMENTO, 0)

		self.assertEqual(getdate(pagamento.espera_sem_culpa(v["frete"])), getdate())
		for ator in (self.eu, self.empresa):
			self.assertTrue(self.parcela(v, ADIANTAMENTO, ator)["espera_sem_culpa"])
		self.assertFalse(self.parcela(v, FINAL)["espera_sem_culpa"])
		self.marcar(v, ADIANTAMENTO)
		self.assertIsNone(pagamento.espera_sem_culpa(v["frete"]))


	def test_o_aviso_de_atraso_a_empresa_nao_culpa_quem_espera_o_adiantamento(self):
		v = self.carregar(self.contratado())
		self.marcar(v, ADIANTAMENTO, 0)
		with self.freeze_time(add_days(now_datetime(), 10)):  # parado na estrada, a entrega já passou da hora
			localizacao.prever()
			(aviso,) = [a for a in self.avisos_do_frete() if a.assunto == "Atraso na chegada"]
			self.assertIn("A espera por ele não conta como atraso", aviso.texto)


class TestFretesAntigos(ComPagamento):
	"""O terminado que ninguém mexe há mais de 90 dias sai das duas listas, e volta quando a pessoa pede ou quando pede algo dela."""

	def nas_listas(self, v, ator, **dados):
		fretes = self.como(ator, contratacao.meus, **dados)
		contas = self.como(ator, pagamento.meus, **dados)
		self.assertEqual(fretes["antigos"], contas["antigos"])
		na_de_pagar = [f["frete"] for f in (*contas["a_pagar"], *contas["a_receber"])]
		return v["frete"] in [f["name"] for f in fretes["fretes"]], v["frete"] in na_de_pagar, fretes["antigos"]

	def test_o_antigo_sai_das_listas_e_volta_quando_a_pessoa_pede(self):
		v = self.recebido()
		for ator in (self.eu, self.empresa):
			self.assertEqual(self.nas_listas(v, ator), (True, True, 0))
		self.envelhecer(v, 91)
		for ator in (self.eu, self.empresa):
			self.assertEqual(self.nas_listas(v, ator), (False, False, 1))
			self.assertEqual(self.nas_listas(v, ator, todos=1), (True, True, 0))

	def test_o_que_ninguem_marcou_como_recebido_continua_na_soma(self):
		v = self.entregue()
		self.envelhecer(v, 91)
		for ator in (self.eu, self.empresa):
			self.assertEqual(self.nas_listas(v, ator), (True, True, 0))

	def test_o_antigo_que_ainda_pede_algo_continua_na_lista(self):
		v = self.recebido()
		frappe.db.set_value("CIOT do Frete", {"parent": v["frete"]}, "situacao", "Encerrado")
		self.envelhecer(v, 91)
		frappe.db.set_value("CIOT do Frete", {"parent": v["frete"]}, "situacao", "A encerrar")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.nas_listas(v, self.empresa), (True, True, 0))
		frappe.db.set_value("CIOT do Frete", {"parent": v["frete"]}, "situacao", "Encerrado")
		self.assertEqual(self.nas_listas(v, self.empresa), (False, False, 1))
		frappe.db.set_value("Pagamento do Frete", {"frete": v["frete"], "parcela": "Adiantamento"}, "situacao", "Não recebido")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.nas_listas(v, self.eu), (True, True, 0))

	def recebido(self):
		v = self.entregue()
		for parcela in ("Adiantamento", pagamento.FINAL):
			self.como(self.eu, pagamento.marcar, v["frete"], parcela, 1)
		return v

	def envelhecer(self, v, dias):
		frappe.db.set_value("CIOT do Frete", {"parent": v["frete"], "situacao": "A encerrar"}, "situacao", "Encerrado")
		frappe.db.set_value("Frete", v["frete"], "modified", add_days(now_datetime(), -dias), update_modified=False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit


class TestContestacao(ComPagamento):
	def test_caminhoneiro_marca_nao_recebi_a_empresa_nao_responde_a_plataforma_confirma_e_ela_nao_publica_ate_pagar(self):
		v = self.nao_recebi()
		c = self.contestacao(v)
		self.assertEqual((c.situacao, c.responder_ate), ("Com a Empresa", get_datetime(f"{dias_uteis(getdate(), 2)} 23:59:59")))
		self.assertEqual(self.avisos_por_email(self.empresa), ["Pagamento não recebido"])
		pagamento.levar_a_equipe()
		self.assertEqual(self.contestacao(v).situacao, "Com a Empresa")  # ainda no prazo dela

		self.sem_resposta(v)
		c = self.contestacao(v)
		self.assertEqual((c.situacao, c.decidir_ate), ("Aberta", get_datetime(f"{add_days(getdate(), 5)} 23:59:59")))
		self.publicar()  # sem decisão, nada está bloqueado

		self.decidir(v, "Dívida confirmada")

		self.assertIn("dívida confirmada", self.recusa("Pague, e quem", self.empresa, carga.publicar, **self.dados()))
		self.assertTrue(self.parcela(v, FINAL, self.empresa)["divida"])
		self.marcar(v)
		self.publicar()
		self.assertEqual(frappe.db.get_value(pagamento.DOCTYPE, {"frete": v["frete"]}, "resultado"), "Dívida confirmada")  # fica no histórico

	def test_com_divida_a_empresa_nao_contrata_por_porta_nenhuma_e_o_resto_segue(self):
		v = self.entregue()
		self.vencer(v)
		imediato, com_candidatura = self.imediato(), self.publicar()["name"]
		candidato = self.outro_tac()
		candidatura = self.como(candidato, contratacao.candidatar, com_candidatura, valor=PISO)["name"]
		de_convite = self.publicar(modalidade="Convite")["name"]
		self.marcar(v, FINAL, 0)
		self.sem_resposta(v)
		self.decidir(v, "Dívida confirmada")

		for funcao, args in ((carga.mudar_valor, (imediato, PISO + 100)), (contratacao.escolher, (candidatura,)), (contratacao.convidar, (de_convite, candidato.cpf))):
			with self.subTest(funcao.__name__):
				self.recusa("dívida confirmada", self.empresa, funcao, *args)
		self.assertEqual(self.no_mural(candidato), [])
		for funcao, nome in ((contratacao.aceitar, imediato), (contratacao.candidatar, com_candidatura)):  # quem pega não lê o motivo
			self.assertNotIn("dívida", self.recusa("Esta Empresa não pode fechar", candidato, funcao, nome, PISO).lower())
		self.assertEqual(self.ver(v["frete"], self.empresa)["situacao"], "Entregue")
		self.dinheiro(self.empresa)

	def test_a_transportadora_com_divida_ainda_leva_frete_dos_outros(self):
		gestor = self.transportadora(1)
		v = self.entregue()
		frappe.db.set_value("Frete", v["frete"], "contratante", gestor.empresa)
		self.vencer(v)
		self.marcar(v, FINAL, 0)
		self.sem_resposta(v)
		self.decidir(v, "Dívida confirmada")
		self.recusa("dívida confirmada", gestor, carga.publicar, **self.dados())
		self.assertEqual(self.aceitar(self.imediato(), gestor)["situacao"], "Contratado")

	def test_a_empresa_responde_com_o_comprovante_e_a_equipe_decide_que_pagou(self):
		v = self.nao_recebi()
		self.limpar_emails()
		self.como(self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo())
		self.assertEqual(self.avisos_por_email(self.eu), ["A Empresa enviou o comprovante"])
		self.como(self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo())  # outro comprovante é outra novidade (#121)
		self.assertEqual(self.avisos_por_email(self.eu), ["A Empresa enviou o comprovante"] * 2)
		self.sem_resposta(v)
		self.decidir(v, "Pago no prazo")
		p = self.parcela(v, FINAL)
		self.assertEqual((p["situacao"], p["informado_por"], p["resposta"]), ("Recebido", "Plataforma", "Conferido com o comprovante e o extrato."))
		self.publicar()
		self.assertIn("Decisão sobre o pagamento", self.avisos_por_email(self.eu))
		self.assertIn("Decisão sobre o pagamento", self.avisos_por_email(self.empresa))

	def test_depois_da_divida_o_comprovante_volta_a_equipe_e_o_bloqueio_segue_ate_a_decisao(self):
		v = self.divida()
		self.como(self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo())
		self.assertEqual(self.contestacao(v).situacao, "Aberta")
		self.recusa("dívida confirmada", self.empresa, carga.publicar, **self.dados())
		self.decidir(v, "Pago com atraso")
		self.publicar()
		self.assertEqual(frappe.db.get_value(pagamento.DOCTYPE, {"frete": v["frete"]}, "resultado"), "Dívida confirmada")

	def test_a_equipe_so_decide_o_que_esta_aberto_com_texto_e_a_fila_tem_alerta(self):
		v = self.nao_recebi()
		with self.assertRaisesRegex(frappe.ValidationError, "prazo da Empresa"):
			self.decidir(v, "Dívida confirmada")
		frappe.db.rollback()
		self.sem_resposta(v)
		with self.assertRaisesRegex(frappe.ValidationError, "Escreva em"):
			self.decidir(v, "Dívida confirmada", resposta=" ")
		frappe.db.rollback()
		frappe.db.set_value(pagamento.CONTESTACAO, self.contestacao(v).name, "decidir_ate", add_days(now_datetime(), -1))
		filas.conferir()
		self.assertTrue(frappe.db.exists("Alerta", {"alvo": "Pagamentos contestados"}))
		c = self.decidir(v, "Dívida confirmada")
		self.assertEqual((c.decidido_por, bool(c.decidido_em)), ("Administrator", True))
		self.marcar(v)
		with self.assertRaisesRegex(frappe.ValidationError, "já marcou"):
			self.decidir(v, "Dívida confirmada")

	def test_a_fila_esta_no_menu_do_frete_no_desk(self):
		links = {i.link_to for i in frappe.get_doc("Sidebar", "Emissor").items}
		self.assertLessEqual({"Contestacao do Pagamento", "Pagamento do Frete"}, links)

	def test_o_comprovante_e_pdf_ou_imagem_pelo_conteudo_e_sem_url_publica(self):
		v = self.nao_recebi()
		for ruim, texto in (
			(b"<html><script>alert(1)</script></html>", "PDF"), (b"MZ programa", "PDF"), (b"%PDF-1.4 mentira", "este PDF"), (b"\x89PNG\r\n\x1a\nmentira", "PDF"),
			(PDF + b"0" * pagamento.ARQUIVO_MAXIMO, "10 MB"), (b"", "PDF"),
		):  # fmt: skip
			with self.subTest(ruim[:8]):
				self.recusa(texto, self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo(ruim))
		self.recusa("PDF", self.empresa, pagamento.comprovar, v["frete"], FINAL, "isto não é base64")
		self.como(self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo(imagem("PNG")))
		self.como(self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo())
		arquivos = frappe.get_all("File", {"attached_to_doctype": pagamento.CONTESTACAO}, ["file_url", "is_private"])
		self.assertEqual([a.is_private for a in arquivos], [1, 1])  # o primeiro fica como prova
		self.assertTrue(all(a.file_url.startswith("/private/") for a in arquivos))

		baixar = f"/api/method/rota.frete.pagamento.comprovante?frete={v['frete']}&parcela={FINAL}"
		for ator in (self.eu, self.empresa):
			resposta = self.pela_api(ator, baixar)
			self.assertEqual((resposta.status_code, resposta.data), (200, PDF))
			self.assertIn("attachment", resposta.headers["Content-Disposition"])
		de_fora = self.outro_tac()
		self.assertEqual(self.pela_api(de_fora, baixar).status_code, 403)
		for a in arquivos:
			self.assertEqual(self.pela_api(de_fora, a.file_url).status_code, 403)

	def test_sem_contestacao_nao_ha_onde_anexar(self):
		v = self.entregue()
		self.recusa("não espera comprovante", self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo())


class TestVirouEmpresa(ComPagamento):
	"""O dinheiro do cadastro de caminhoneiro, quando o CNPJ dele vira Empresa."""

	EM_ABERTO = "pagamento em aberto como caminhoneiro"

	def test_o_adiantamento_contestado_de_um_frete_cancelado_segura_a_mudanca(self):
		v = self.autorizar(self.carregar(self.contratado()))
		self.marcar(v, ADIANTAMENTO, 0)
		frappe.db.set_value("Frete", v["frete"], "situacao", "Cancelado")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusa(self.EM_ABERTO, self.eu, empresa.criar)
		self.marcar(v, ADIANTAMENTO)
		self.assertTrue(self.como(self.eu, empresa.criar)["empresa"]["name"])

	def test_com_a_divida_confirmada_ele_vira_empresa_baixa_o_comprovante_e_ainda_marca_recebi(self):
		v = self.divida()
		self.marcar(v, ADIANTAMENTO)
		self.como(self.eu, empresa.criar)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertTrue(self.parcela(v, FINAL)["divida"])
		self.assertEqual([f["lado"] for f in self.dinheiro()["a_receber"]], ["Contratado"])
		self.como(self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo())
		self.como(self.eu, pagamento.comprovante, v["frete"], FINAL)
		self.assertEqual(frappe.local.response.filecontent, PDF)
		self.marcar(v)
		self.assertEqual(self.parcela(v, FINAL)["situacao"], "Recebido")
		self.assertIsNone(self.dinheiro(self.empresa)["impedimento"])

	def test_so_aparece_o_frete_dele_que_teve_contestacao(self):
		cancelado, alheio = self.contratado(), self.contratado(self.outro_tac())
		self.marcar(cancelado, ADIANTAMENTO)
		frappe.db.set_value("Frete", cancelado["frete"], "situacao", "Cancelado")
		v = self.divida()
		self.marcar(v, ADIANTAMENTO)
		self.como(self.eu, empresa.criar)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual([f["frete"] for f in self.dinheiro()["a_receber"]], [v["frete"]])
		for funcao, args in ((pagamento.marcar, (ADIANTAMENTO, 1)), (pagamento.comprovante, (ADIANTAMENTO,))):
			with self.assertRaises(frappe.PermissionError):
				self.como(self.eu, funcao, alheio["frete"], *args)


class TestConta(ComPagamento):
	def salvar(self, ator=None, **dados):
		return self.como(ator or self.eu, pagamento.salvar_conta, **{**PIX, **dados})

	def test_a_empresa_daquele_frete_ve_a_conta_e_nao_altera(self):
		v = self.contratado()
		self.assertIsNone(self.dinheiro(self.empresa)["a_pagar"][0]["conta"])
		self.salvar()
		conta = self.dinheiro(self.empresa)["a_pagar"][0]["conta"]
		nome = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}, "nome")
		self.assertEqual((conta["pix"], conta["titular"], conta["parentesco"], conta["mudou_em"]), (PIX["pix"], nome, PIX["parentesco"], None))
		meu = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		antes = frappe.get_all(pagamento.CONTA, {"caminhoneiro": meu}, ["*"])  # outros módulos deixam contas no site
		self.salvar(self.empresa, pix="lima@exemplo.com")  # grava a conta da própria Lima, nunca a do João
		self.assertEqual(self.dinheiro(self.empresa)["a_pagar"][0]["conta"]["pix"], PIX["pix"])
		self.assertEqual(frappe.get_all(pagamento.CONTA, {"name": antes[0].name}, ["*"]), antes)
		v = self.ate_o_fim(v)
		for parcela in (ADIANTAMENTO, FINAL):
			self.marcar(v, parcela)
		self.assertIsNone(self.dinheiro(self.empresa)["a_pagar"][0]["conta"])  # tudo recebido: ela não precisa mais

	def test_conta_de_parente_pede_o_nome_do_titular_e_so_aceita_ate_o_segundo_grau(self):
		self.recusa("nome do titular", self.eu, pagamento.salvar_conta, parentesco="Irmão ou irmã", pix="maria@exemplo.com")
		for parentesco in ("Primo ou prima", "", "Amigo"):
			self.recusa("segundo grau", self.eu, pagamento.salvar_conta, parentesco=parentesco, titular="Maria Souza", pix="maria@exemplo.com")
		tela = self.salvar(parentesco="Irmão ou irmã", titular="  Maria   Souza ", pix="maria@exemplo.com")
		self.assertEqual((tela["conta"]["titular"], tela["conta"]["parentesco"]), ("Maria Souza", "Irmão ou irmã"))

	def test_chave_pix_ou_banco_agencia_e_conta(self):
		propria = PIX["parentesco"]
		self.recusa("chave Pix", self.eu, pagamento.salvar_conta, parentesco=propria)
		for falta in ({"banco": "001"}, {"banco": "001", "agencia": "1234"}, {"banco": "1", "agencia": "1234", "conta": "55555-5"}, {"pix": "a" * 61}):
			with self.subTest(falta):
				self.recusa("chave Pix|Banco|Pix tem", self.eu, pagamento.salvar_conta, parentesco=propria, **falta)
		tela = self.salvar(pix=None, banco="001", agencia="1234", conta="55555-5")
		self.assertEqual((tela["conta"]["pix"], tela["conta"]["conta"]), (None, "55555-5"))

	def test_trocar_a_conta_com_frete_em_aberto_avisa_a_empresa_e_o_dono_e_deixa_trilha(self):
		self.salvar()
		v = self.contratado()
		self.limpar_emails()
		self.salvar()  # a mesma conta: nada mudou
		self.assertEqual(self.avisos_por_email(self.empresa), [])

		self.salvar(pix="golpe@exemplo.com")

		(aviso,) = self.avisos_do_frete()
		self.assertEqual(aviso.assunto, "A conta de quem recebe mudou")
		self.assertNotIn("golpe", aviso.texto)
		self.assertEqual(self.avisos_por_email(self.eu), ["A sua conta para receber mudou"])
		self.assertTrue(self.dinheiro(self.empresa)["a_pagar"][0]["conta"]["mudou_em"])
		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Conta para receber mudou", "pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})})
		dados = frappe.as_json(evento.as_dict()) + frappe.as_json(frappe.db.get_value("Dados do Evento", evento.dados, "mudanca"))
		self.assertIn("com", dados)
		for inteiro in ("golpe@exemplo.com", PIX["pix"]):
			self.assertNotIn(inteiro, dados)
		v = self.ate_o_fim(v)
		self.marcar(v, ADIANTAMENTO)
		self.marcar(v)
		self.limpar_emails()
		self.salvar(pix="outra@exemplo.com")
		self.assertEqual(self.avisos_por_email(self.empresa), [])  # não há mais nada a pagar

	def test_so_o_gestor_muda_a_conta_da_transportadora(self):
		gestor = self.transportadora(1)
		self.como(gestor, pagamento.salvar_conta, **PIX)
		frappe.db.set_value("Membro da Empresa", {"empresa": gestor.empresa}, "papel", "Operador")
		with self.assertRaises(frappe.PermissionError):
			self.como(gestor, pagamento.salvar_conta, **{**PIX, "pix": "x@exemplo.com"})
		self.assertEqual(self.dinheiro(gestor)["conta"]["pix"], PIX["pix"])

	def test_a_nota_sai_com_a_conta_informada_no_frete(self):
		self.salvar(pix="da-tela@exemplo.com")
		v = self.carregar(self.contratado())
		nota = frappe.db.get_value("Viagem", v["name"], "nota_referencia")
		self.assertEqual(frappe.db.get_value("Nota", {"referencia": nota}, "pagamento_pix"), "da-tela@exemplo.com")


class TestQuemNaoPode(ComPagamento):
	def test_outra_empresa_e_outro_contratado_nao_leem_nem_marcam(self):
		v = self.nao_recebi()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o código de acesso chega por outra conexão
		outra, outro = self.gestor(), self.outro_tac()
		for ator in (outra, outro):
			tela = self.dinheiro(ator)
			self.assertEqual((tela["a_pagar"], tela["a_receber"]), ([], []))
			for funcao, args in ((pagamento.marcar, (FINAL, 1)), (pagamento.comprovar, (FINAL, anexo())), (pagamento.comprovante, (FINAL,))):
				with self.subTest(funcao.__name__), self.assertRaises(frappe.PermissionError):
					self.como(ator, funcao, v["frete"], *args)
				frappe.db.rollback()

	def test_cada_lado_so_faz_o_que_e_dele(self):
		v = self.nao_recebi()
		with self.assertRaises(frappe.PermissionError):  # a Empresa não marca Recebi por ele
			self.marcar(v, ator=self.empresa)
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, pagamento.comprovar, v["frete"], FINAL, anexo())

	def test_a_api_generica_nao_devolve_conta_pagamento_nem_contestacao(self):
		self.como(self.eu, pagamento.salvar_conta, **PIX)
		v = self.nao_recebi()
		for ator in (self.eu, self.empresa):
			for doctype in DOCTYPES:
				nome = frappe.get_all(doctype, pluck="name")[0]
				for caminho in (
					f"/api/resource/{doctype}", f"/api/resource/{doctype}/{nome}", f"/api/v2/document/{doctype}/{nome}",
					f"/api/method/frappe.client.get_value?doctype={doctype}&fieldname=name", f"/api/method/frappe.client.get_count?doctype={doctype}",
				):  # fmt: skip
					with self.subTest(caminho):
						resposta = self.pela_api(ator, caminho)
						self.assertEqual(resposta.status_code, 403)
						self.assertNotIn("joao@exemplo.com", resposta.get_data(as_text=True))
		self.assertNotIn("joao@exemplo.com", frappe.as_json(self.ver(v["frete"], self.empresa)))
		self.assertNotIn("joao@exemplo.com", frappe.as_json(self.como(self.empresa, contratacao.meus)))

	def test_a_equipe_no_desk_nao_le_a_conta(self):
		self.como(self.eu, pagamento.salvar_conta, **PIX)
		frappe.set_user("Administrator")
		doc = frappe.get_doc(pagamento.CONTA, frappe.get_all(pagamento.CONTA, pluck="name")[0])
		visiveis = {f.fieldname for f in frappe.get_meta(pagamento.CONTA).fields if not f.permlevel}
		self.assertFalse(visiveis & {"pix", "banco", "agencia", "conta", "titular", "parentesco"})
		self.assertFalse([p for p in frappe.get_meta(pagamento.CONTA).permissions if p.permlevel or p.write])
		self.assertEqual(doc.pix, PIX["pix"])

	def test_quem_nao_entrou_e_quem_so_confirma_entrega_ou_cuida_de_entidade_nao_leem_nada(self):
		v = self.contratado()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		sem_cadastro = self.entrar()  # como o Recebedor e o Admin da Entidade: entram, sem ser Caminhoneiro nem Empresa
		for caminho in ("meus", f"comprovante?frete={v['frete']}&parcela={FINAL}", f"historico?carga={v['carga']}"):
			with self.subTest(caminho):
				self.assertEqual(self.pela_api(sem_cadastro, f"/api/method/rota.frete.pagamento.{caminho}").status_code, 403)
				frappe.set_user("Guest")
				with self.assertRaises(frappe.PermissionError):
					pagamento.meus()

	def test_desligado_o_frete_nada_responde(self):
		self.configurar(frete_ligado=0)
		with self.assertRaisesRegex(frappe.PermissionError, "ainda não está aberto"):
			self.dinheiro()


class TestMotorista(ComMotorista, ComPagamento):
	def test_o_motorista_que_dirige_o_frete_nao_ve_valor_conta_nem_comprovante(self):
		self.como(self.eu, pagamento.salvar_conta, **PIX)
		ator, v = self.do_segundo()
		dele = self.enviar(self.enviar(self.assumir(v, ator), ator=ator), tipo="Saída", ator=ator)
		self.autorizar(v)  # quem emite é o dono
		dele = self.enviar(self.seguir(dele, ator), 1, ator=ator, posicao=ENTREGA)
		self.enviar(self.canhoto(dele, ator=ator), 1, "Saída", ator=ator, posicao=ENTREGA)
		self.vencer(v)
		self.marcar(v, recebi=0)
		self.como(self.empresa, pagamento.comprovar, v["frete"], FINAL, anexo())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		nomes = {d: frappe.get_all(d, pluck="name")[0] for d in DOCTYPES}
		nomes["File"] = frappe.get_all("File", {"attached_to_doctype": pagamento.CONTESTACAO}, pluck="name")[0]
		self.assertEqual(self.pela_api(self.eu, "/api/method/rota.frete.pagamento.meus").status_code, 200)  # o dono vê
		self.assertEqual(self.pela_api(ator, "/api/method/rota.frete.atribuicao.minhas").status_code, 200)  # e ele está logado
		frete = {"frete": v["frete"], "parcela": FINAL}
		for metodo, dados in (
			("meus", None), (f"comprovante?frete={v['frete']}&parcela={FINAL}", None), (f"historico?carga={v['carga']}", None),
			("marcar", {**frete, "recebi": 1}), ("comprovar", {**frete, "arquivo": anexo()}), ("salvar_conta", PIX),
		):  # fmt: skip
			with self.subTest(metodo):
				resposta = self.pela_api(ator, f"/api/method/rota.frete.pagamento.{metodo}", dados)
				self.assertEqual((resposta.status_code, resposta.json.get("exc_type")), (403, "PermissionError"))
		for doctype, nome in nomes.items():
			with self.subTest(doctype):
				self.assertEqual(self.pela_api(ator, f"/api/resource/{doctype}/{nome}").status_code, 403)
				lista = self.pela_api(ator, f"/api/resource/{doctype}?limit=0")
				vistos = lista.json["data"] if lista.status_code == 200 else []
				if doctype == "File":  # as fotos das Paradas são dele; nenhum outro arquivo aparece
					vistos = [x for x in vistos if frappe.db.get_value("File", x["name"], ["owner", "attached_to_doctype"]) != (ator.usuario, "Registro da Parada")]
				self.assertFalse(vistos)
		arquivo = frappe.db.get_value("File", nomes["File"], "file_url")
		self.assertEqual(self.pela_api(ator, arquivo).status_code, 403)
		visto = frappe.as_json([self.ver(v["frete"], ator), self.como(ator, atribuicao.minhas)])
		for segredo in ("joao@exemplo.com", "4400", "4.400", "valor", "pix"):
			self.nao_vaza(segredo, visto)


class TestHistorico(ComPagamento):
	def test_o_historico_da_empresa_aparece_antes_do_aceite_so_com_numeros_e_a_partir_de_5_fretes(self):
		nome = self.imediato()
		ler = lambda: self.como(self.eu, pagamento.historico, nome)  # noqa: E731
		self.assertEqual(ler(), {"minimo": 5, "suficiente": False})
		self.frete_pago("Sem atraso", 3)
		self.frete_pago("Com atraso", 1)
		self.assertFalse(ler()["suficiente"])
		self.frete_pago("Dívida confirmada", 1)
		self.assertEqual(ler(), {"minimo": 5, "suficiente": True, "fretes": 5, "sem_atraso": 3, "com_atraso": 1, "divida": 1})
		self.recusa_de_quem_nao_ve_a_carga()

	def frete_pago(self, resultado, vezes):
		for _vez in range(vezes):
			frete = frappe.generate_hash()
			for parcela in (ADIANTAMENTO, FINAL):  # o Frete conta uma vez, pela pior parcela
				doc = frappe.get_doc({
					"doctype": pagamento.DOCTYPE, "frete": frete, "parcela": parcela, "contratante": self.empresa.empresa, "situacao": "Recebido",
					"valor": 100, "resultado": resultado if parcela == FINAL else "Sem atraso",
				})  # fmt: skip
				doc.flags.do_app = doc.flags.ignore_links = True
				doc.insert()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def recusa_de_quem_nao_ve_a_carga(self):
		de_convite = self.publicar(modalidade="Convite")["name"]
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, pagamento.historico, de_convite)


class TestExcluirAConta(ComPagamento):
	def test_ao_excluir_a_conta_o_banco_sai_e_o_pagamento_fica_como_prova(self):
		self.como(self.eu, pagamento.salvar_conta, parentesco="Irmão ou irmã", titular="Maria Souza", pix="maria@exemplo.com")
		v = self.nao_recebi()
		self.assertIn("Maria Souza", self.contestacao(v).conta)
		self.assertTrue(any("conta em que recebe" in t for t in self.como(self.eu, conta_da_pessoa.antes_de_excluir)["apaga"]))
		with patch.object(conta_da_pessoa, "_pendencias", return_value=[]):  # o MDF-e aberto e o prazo do CT-e são do Emissor
			self.como(self.eu, conta_da_pessoa.excluir)
		self.assertEqual(frappe.db.count(pagamento.CONTA), 0)
		self.assertIsNone(self.contestacao(v).conta)
		self.assertEqual(frappe.db.count(pagamento.DOCTYPE, {"frete": v["frete"]}), 1)
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": pagamento.CONTA}))
		versoes = frappe.get_all("Version", {"ref_doctype": ["in", DOCTYPES]}, pluck="data")
		self.assertFalse([v for v in versoes if "Maria Souza" in v or "maria@" in v])
