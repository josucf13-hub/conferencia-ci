"""A Estadia que sai em documento próprio (#106), como as pessoas logadas dos dois lados, a equipe no Desk e o job.

MariaDB de verdade e os simuladores de sempre. Conta de mão, com o caminhão de 30 t e R$ 2,50: 9 horas na coleta, 4 x 30 x 2,50 =
R$ 300,00; 7 horas na entrega, 2 x 30 x 2,50 = R$ 150,00.
"""

import threading
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, get_datetime, getdate, now_datetime
from lxml import etree

from rota.emissor import emissao, eventos, por_referencia
from rota.emissor.suspensao import dias_uteis
from rota.frete import complementar, contratacao, estadia, pagamento, recebedor, resumo
from rota.frete.test_cancelamento import ComCancelamento
from rota.frete.test_entrega import ComRecebedor
from rota.frete.test_estadia import ESTADIA, ComEstadia
from rota.frete.test_externo import NOME, SO_NUMEROS, ComExterno
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_pagamento import ADIANTAMENTO, FINAL
from rota.frete.test_repasse import ComRepasse
from rota.frete.test_viagem import A_1_KM, ENTREGA
from rota.nucleo import adaptadores, aparelho, empresa

DA_ENTREGA = "Estadia da entrega"
PRONTA, LEMBRETE = "A Nota da Estadia está pronta", "Falta emitir a Nota da Estadia"


class ComComplementar(ComEstadia):
	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Error Log", {"method": ["like", "Nota da Estadia%"]})
		super().tearDown()

	def espera_na_entrega(self, v, horas=7, ator=None, **saida):
		v = self.canhoto(self.enviar(v, 1, posicao=ENTREGA, ator=ator), ator=ator)
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, horas, i=1)
			return self.enviar(v, 1, "Saída", **{"posicao": ENTREGA, "ator": ator, **saida})

	def entregue_com_espera(self, **saida):
		"""9 horas na coleta e 7 na entrega, com a primeira Nota autorizada no meio."""
		self.limpar_emails()
		return self.espera_na_entrega(self.seguir(self.autorizar(self.esperar(9, saida=saida))))

	def da_parada(self, v, i=1, ator=None):
		return self.ver(v["frete"], ator)["paradas"][i]["estadia"]

	def emitir_a_estadia(self, v, i=1, ator=None):
		"""O único toque: Emitir, na Nota que o app deixou pronta."""
		nota = self.da_parada(v, i, ator)["nota"]["nota"]
		self.emitir(nota, ator)
		self.como(ator or self.eu, emissao.processar, nota)
		self.entregar_avisos()
		return frappe.get_doc("Nota", nota)

	def passar(self, **tempo):
		"""O tempo passou e o job rodou."""
		with self.freeze_time(add_to_date(now_datetime(), **tempo)):
			complementar.conferir()

	def no_xml(self, nota, campo, tipo="CT-e"):
		xml = next(d.xml for d in nota.documentos if d.tipo == tipo)
		return [e.text for e in etree.fromstring(xml.encode()).iterfind(f".//{{*}}{campo}")]

	def original(self, v):
		return frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})

	def da_cidade(self):
		v = self.contratado()
		coleta = self.paradas()[0]
		frappe.db.set_value("Parada da Carga", v["paradas"][1]["parada"], {"municipio": coleta["municipio"], "uf": "GO", "cep": "74000001", "cod_mun": "5208707"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return v

	def autorizar_nfse(self, v):
		from rota.emissor.test_emissao import nota_completa

		remetente, destinatario = nota_completa()["participantes"]
		remetente["documento"] = frappe.db.get_value("Empresa", self.empresa.empresa, "cnpj")
		return self.autorizar(
			v, participantes=[remetente, {**destinatario, "cod_mun": "5208707", "municipio": "Goiânia", "uf": "GO"}], percurso="",
			destino_cod_mun="5208707", destino_municipio="Goiânia", destino_uf="GO",
		)  # fmt: skip


class TestEmitir(ComComplementar):
	def test_a_estadia_da_coleta_sai_no_cte_original_e_a_da_entrega_no_complementar(self):
		v = self.entregue_com_espera()
		original = self.original(v)
		antes = [(d.name, d.situacao, d.chave, d.xml) for d in original.documentos]
		self.assertEqual((self.no_xml(original, "vTPrest"), self.no_xml(original, "vComp")), (["6300.00"], ["6000.00", "300.00"]))
		na_tela = self.da_parada(v)["nota"]
		self.assertEqual((na_tela["situacao"], getdate(na_tela["emitir_ate"])), ("Pronta para emitir", getdate(add_to_date(now_datetime(), days=3))))
		self.assertIn(PRONTA, self.avisos_por_email(self.eu))
		self.assertNotIn(PRONTA, self.avisos_por_email(self.empresa))
		self.assertEqual(self.no_banco(v), ("Valendo", 0))  # nada sai sozinho

		nota = self.emitir_a_estadia(v)

		chave = next(d.chave for d in original.documentos if d.tipo == "CT-e")
		self.assertEqual([self.no_xml(nota, c) for c in ("tpCTe", "chCTe", "vTPrest", "vComp")], [["1"], [chave], ["150.00"], ["150.00"]])
		self.assertEqual([d.tipo for d in nota.documentos], ["CT-e"])
		original.reload()
		self.assertEqual([(d.name, d.situacao, d.chave, d.xml) for d in original.documentos], antes)
		self.assertEqual((self.da_parada(v)["situacao"], self.da_parada(v)["nota"]["situacao"]), ("No documento", "Autorizada"))

	def test_com_a_estadia_fora_de_documento_quem_leva_ainda_nao_vira_empresa(self):
		"""Ela só vira parcela quando a Nota dela sai: o resto pago não basta."""
		v = self.entregue_com_espera()
		for qual in (ADIANTAMENTO, FINAL, ESTADIA):
			self.como(self.eu, pagamento.marcar, v["frete"], qual, 1)
		with self.assertRaisesRegex(frappe.ValidationError, "Estadia ainda sem documento"):
			self.como(self.eu, empresa.criar)
		frappe.db.rollback()
		self.emitir_a_estadia(v)
		self.como(self.eu, pagamento.marcar, v["frete"], "Estadia da entrega", 1)
		self.assertTrue(self.como(self.eu, empresa.criar)["empresa"])

	def no_banco(self, v):
		e = frappe.db.get_value("Estadia", {"frete": v["frete"], "tipo": "Entrega"}, ["situacao", "nota_referencia"], as_dict=True)
		return e.situacao, len(frappe.get_doc("Nota", {"referencia": e.nota_referencia}).autorizados())

	def test_pendente_o_frete_conclui_e_o_pagamento_final_nao_muda_nem_depois_de_emitido(self):
		v = self.entregue_com_espera()
		self.assertEqual(frappe.db.get_value("Frete", v["frete"], "situacao"), "Concluído")
		antes = {p: self.parcela(v, p) for p in (ADIANTAMENTO, FINAL, ESTADIA)}
		self.assertIsNone(self.parcela(v, DA_ENTREGA))
		self.emitir_a_estadia(v)
		self.assertEqual({p: self.parcela(v, p) for p in antes}, antes)
		nova = self.parcela(v, DA_ENTREGA, self.empresa)
		self.assertEqual((nova["valor"], nova["situacao"], getdate(nova["vence_em"])), (150, "A pagar", dias_uteis(getdate(), 10)))

	def test_o_recebi_da_parcela_dela_so_muda_ela(self):
		v = self.entregue_com_espera()
		self.emitir_a_estadia(v)
		self.marcar(v, DA_ENTREGA)
		self.assertEqual([p["estadia"]["situacao"] for p in self.ver(v["frete"])["paradas"]], ["No documento", "Paga"])
		linhas = self.como(self.eu, resumo.do_mes, f"{now_datetime():%Y-%m}")["linhas"]
		self.assertIn(("Recebido", DA_ENTREGA, 150), [(x["grupo"], x["o_que"], x["valor"]) for x in linhas])

	def test_o_toque_repetido_e_a_preparacao_ao_mesmo_tempo_nao_duplicam(self):
		v = self.entregue_com_espera()
		nome = self.da_parada(v)["name"]
		frappe.db.set_value("Estadia", nome, {"nota_referencia": None})
		frappe.db.delete("Nota", {"referencia": ["like", f"{nome}/%"]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		site, erros, juntas = frappe.local.site, [], threading.Barrier(2, timeout=30)

		def preparar():
			frappe.init(site)
			frappe.connect()
			try:
				frappe.set_user("Administrator")
				e = complementar._ler(nome)  # as duas leem "sem Nota" antes
				juntas.wait()
				complementar.preparar(e)
			except Exception as erro:
				erros.append(erro)
			finally:
				frappe.destroy()

		threads = [threading.Thread(target=preparar) for _ in range(2)]
		[t.start() for t in threads]
		[t.join() for t in threads]
		frappe.db.rollback()
		self.assertEqual((erros, frappe.db.count("Nota", {"referencia": ["like", f"{nome}/%"]})), ([], 1))
		nota = self.emitir_a_estadia(v)
		with self.assertRaises(frappe.ValidationError):
			self.emitir(nota.name)
		frappe.db.rollback()
		complementar.reler(nota.referencia)
		self.passar(minutes=5)
		self.assertEqual(frappe.db.count("Pagamento do Frete", {"frete": v["frete"], "parcela": DA_ENTREGA}), 1)
		self.assertEqual(frappe.db.count("Nota", {"referencia": ["like", f"{nome}/%"]}), 1)

	def test_se_a_nota_nao_monta_a_prova_fica_e_o_job_tenta_de_novo(self):
		with patch.object(por_referencia, "complementar", side_effect=frappe.ValidationError("fora do ar")):
			v = self.entregue_com_espera()
		self.assertEqual((v["situacao"], self.da_parada(v)["nota"]), ("Entregue", None))
		self.passar(minutes=5)
		self.assertEqual(self.da_parada(v)["nota"]["situacao"], "Pronta para emitir")

	def test_a_recusa_avisa_uma_vez_quem_emite_e_a_estadia_continua_esperando(self):
		v = self.entregue_com_espera()
		self.addCleanup(adaptadores.escolher_resposta, "autorizador_cte", "Autorizar")
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
		self.emitir_a_estadia(v)
		self.passar(minutes=5)
		self.assertEqual(self.avisos_por_email(self.eu).count("A Nota da Estadia foi rejeitada"), 1)
		self.assertEqual((self.da_parada(v)["situacao"], self.parcela(v, DA_ENTREGA)), ("Valendo", None))
		adaptadores.escolher_resposta("autorizador_cte", "Autorizar")
		self.assertEqual(self.emitir_a_estadia(v).situacao, "Autorizada")

	def test_cancelado_o_complementar_sai_do_a_pagar_e_o_app_prepara_outro(self):
		v = self.entregue_com_espera()
		nota = self.emitir_a_estadia(v)

		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return eventos.pedir_assinado(nota.name, "Cancelar", {"justificativa": "Valor da espera errado"}, self.eu.navegador.assinar(desafio, "Cancelar", nota.name))

		self.como(self.eu, assinado)
		k = next(c.kwargs for c in reversed(self.enfileirar.call_args_list) if c.args and c.args[0] is eventos.processar_evento)
		self.como(self.eu, eventos.processar_evento, nota=nota.name, acao="Cancelar", antes=k["antes"], dados=k["dados"])
		self.entregar_avisos()
		self.assertEqual((self.da_parada(v)["situacao"], self.parcela(v, DA_ENTREGA)), ("Valendo", None))
		self.passar(minutes=5)
		self.assertNotEqual(self.da_parada(v)["nota"]["nota"], nota.name)
		self.assertEqual(self.no_xml(self.emitir_a_estadia(v), "vTPrest"), ["150.00"])


class TestPrazo(ComComplementar):
	def test_complementar_nao_emitido_no_segundo_dia_gera_aviso(self):
		v = self.entregue_com_espera()
		self.limpar_emails()
		self.passar(days=1, hours=23)
		self.assertNotIn(LEMBRETE, self.avisos_por_email(self.eu))
		self.passar(days=2, minutes=1)
		self.passar(days=2, minutes=6)
		self.assertEqual(self.avisos_por_email(self.eu).count(LEMBRETE), 1)
		self.assertNotIn(LEMBRETE, self.avisos_por_email(self.empresa))
		(pendente,) = self.nos_meus_fretes(v)
		self.assertEqual((pendente["tipo"], pendente["valor"]), ("Entrega", 150))

	def nos_meus_fretes(self, v, ator=None):
		return next(f for f in self.como(ator or self.eu, contratacao.meus)["fretes"] if f["name"] == v["frete"])["estadias_a_emitir"]

	def test_emitido_a_tempo_nao_lembra_e_sai_do_painel(self):
		v = self.entregue_com_espera()
		self.assertEqual(self.nos_meus_fretes(v, self.empresa), [])
		self.emitir_a_estadia(v)
		self.limpar_emails()
		self.passar(days=2, hours=1)
		self.assertEqual((self.avisos_por_email(self.eu), self.nos_meus_fretes(v)), ([], []))

	def test_coleta_sem_sinal_a_estadia_nao_sai_no_primeiro_cte_e_sai_no_complementar_depois_de_48_horas(self):
		self.limpar_emails()
		v = self.autorizar(self.esperar(9, saida={"posicao": None}))
		self.assertEqual((self.no_xml(self.original(v), "vTPrest"), self.da_parada(v, 0)["contestavel"]), (["6000.00"], 1))
		self.passar(hours=47)
		self.assertIsNone(self.da_parada(v, 0)["nota"])
		self.passar(hours=48, minutes=1)
		na_tela = self.da_parada(v, 0)
		self.assertEqual(get_datetime(na_tela["nota"]["emitir_ate"]), add_to_date(get_datetime(na_tela["contestar_ate"]), days=3))
		self.assertIn(PRONTA, self.avisos_por_email(self.eu))
		nota = self.emitir_a_estadia(v, 0)
		self.assertEqual((self.no_xml(nota, "tpCTe"), self.no_xml(nota, "vTPrest")), (["1"], ["300.00"]))
		self.assertEqual((self.parcela(v, ESTADIA)["valor"], self.parcela(v, FINAL)["valor"]), (300, 4200))

	def test_a_contestada_espera_a_equipe_e_o_prazo_conta_da_decisao(self):
		v = self.autorizar(self.esperar(9, saida={"posicao": A_1_KM}))
		self.contestar(v)
		self.passar(days=4)
		self.assertIsNone(self.da_parada(v, 0)["nota"])
		decidida = self.decidir_estadia(v, "Valendo")
		complementar.conferir()
		self.assertEqual(get_datetime(self.da_parada(v, 0)["nota"]["emitir_ate"]), add_to_date(get_datetime(decidida.decidido_em), days=3))

	def test_com_a_capacidade_decidida_pela_equipe_sai_o_valor_refeito(self):
		v = self.enviar(self.contratado())
		self.como(self.empresa, estadia.contestar_capacidade, v["name"], v["paradas"][0]["parada"], "O caminhão é de 25 t.")
		with self.freeze_time(now_datetime()):
			self.chegou_ha(v, 9)
			v = self.enviar(v, tipo="Saída")
		v = self.autorizar(v)
		self.passar(days=1)
		self.assertIsNone(self.da_parada(v, 0)["nota"])
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Estadia", {"frete": v["frete"]})
		doc.update({"situacao": "Valendo", "resposta": "O CRLV diz 25 t.", "capacidade_decidida_kg": 25000})
		doc.save()
		complementar.conferir()
		self.assertEqual(self.no_xml(self.emitir_a_estadia(v, 0), "vTPrest"), ["250.00"])  # 4 x 25 x 2,50

	def test_a_negada_nao_tem_documento(self):
		v = self.autorizar(self.esperar(9, saida={"posicao": A_1_KM}))
		self.contestar(v)
		self.decidir_estadia(v, "Negada")
		self.passar(days=3)
		self.assertEqual(self.da_parada(v, 0)["situacao"], "Negada")
		self.assertEqual(frappe.db.count("Estadia", {"frete": v["frete"], "nota_referencia": ["is", "set"]}), 0)

	def test_a_que_falta_acertar_nao_tem_documento(self):
		self.capacidade(0)
		v = self.entregue_com_espera()
		self.passar(days=3)
		self.assertEqual([p["estadia"]["situacao"] for p in self.ver(v["frete"])["paradas"]], ["A acertar", "A acertar"])
		self.assertEqual(frappe.db.count("Estadia", {"frete": v["frete"], "nota_referencia": ["is", "set"]}), 0)


class TestNaCidade(ComComplementar):
	def test_dentro_da_cidade_sai_a_nfse_so_da_estadia_depois_da_nota_do_frete(self):
		v = self.esperar(9, self.da_cidade())
		self.passar(minutes=5)
		self.assertIsNone(self.da_parada(v, 0)["nota"])  # a do frete ainda não saiu
		self.autorizar_nfse(v)
		self.passar(minutes=5)
		nota = self.emitir_a_estadia(v, 0)
		self.assertEqual([d.tipo for d in nota.documentos], ["NFS-e"])
		self.assertEqual((self.no_xml(nota, "vServ", "NFS-e"), self.no_xml(self.original(v), "vServ", "NFS-e")), (["300.00"], ["6000.00"]))
		self.assertEqual((self.parcela(v, ESTADIA)["valor"], self.parcela(v, FINAL)["valor"]), (300, 4200))


class TestVazamento(ComMotorista, ComRecebedor, ComComplementar):
	def test_o_motorista_nao_ve_a_nota_da_estadia_nem_recebe_aviso(self):
		ator, v = self.do_segundo()
		self.assumir(v, ator, self.eu)
		v = self.seguir(self.autorizar(self.enviar(self.enviar(v, ator=ator), tipo="Saída", ator=ator)), ator)
		self.limpar_emails()
		visto = self.espera_na_entrega(v, ator=ator)
		nota = self.da_parada(v)["nota"]["nota"]
		self.assertEqual({p["estadia"] for p in visto["paradas"]}, {None})
		self.assertNotIn(nota, frappe.as_json([visto, self.ver(v["frete"], ator)]))
		self.assertNotIn(PRONTA, self.avisos_por_email(ator))
		self.assertIn(PRONTA, self.avisos_por_email(self.eu))
		with self.assertRaises(frappe.DoesNotExistError):  # como a que não existe
			self.como(ator, emissao.ler, nota)

	def test_quem_contratou_ve_a_situacao_sem_a_nota_e_outra_empresa_nada(self):
		v = self.entregue_com_espera()
		nota = self.da_parada(v)["nota"]["nota"]
		self.assertEqual(self.da_parada(v, ator=self.empresa)["nota"], {"situacao": "Pronta para emitir"})
		self.assertNotIn(nota, frappe.as_json([self.ver(v["frete"], self.empresa), self.dinheiro(self.empresa), self.como(self.empresa, contratacao.meus)]))
		outra = self.gestor()
		for ator in (self.empresa, outra):
			with self.assertRaises(frappe.DoesNotExistError):  # como a que não existe
				self.como(ator, emissao.ler, nota)
			frappe.db.rollback()
		with self.assertRaises(frappe.PermissionError):
			self.ver(v["frete"], outra)

	def test_o_recebedor_nao_ve_a_estadia_nem_a_nota_dela(self):
		v = self.pronta(self.contratado())
		ator = self.recebe(v)
		v = self.espera_na_entrega(v)
		nota = self.da_parada(v)["nota"]["nota"]
		visto = frappe.as_json([self.como(ator, recebedor.minhas), frappe.get_all("E-mail Simulado", {"destino": ator.email}, ["assunto", "texto"])])
		for segredo in (nota, "Estadia", "150,00"):
			self.assertNotIn(segredo, visto)
		with self.assertRaises(frappe.DoesNotExistError):  # como a que não existe
			self.como(ator, emissao.ler, nota)


class TestRepasse(ComRepasse, ComComplementar):
	def test_cada_um_emite_a_estadia_do_seu_frete_ligada_ao_seu_cte(self):
		pai, v = self.fechado_com_o_tac()
		v = self.esperar(1, v)
		self.emitir_a_dela(pai)
		dele = self.emitir_a_dele(self.ver(v["frete"]))
		dela = self.sair(self.nota_do(pai).name, self.dona)  # o MDF-e dela só sai depois do CT-e dele
		self.limpar_emails()
		v = self.espera_na_entrega(self.seguir(v))
		do_pai = self.ver(pai, self.dona)
		notas_ = {"dela": self.emitir_a_estadia(do_pai, ator=self.dona), "dele": self.emitir_a_estadia(v)}
		for qual, original in (("dela", dela), ("dele", dele)):
			chave = next(d.chave for d in original.documentos if d.tipo == "CT-e")
			self.assertEqual((notas_[qual].emitente, self.no_xml(notas_[qual], "chCTe")), (original.emitente, [chave]))
		self.assertEqual(self.no_xml(notas_["dele"], "tpServ"), ["1"])
		self.assertNotIn(notas_["dele"].name, frappe.as_json(self.ver(pai, self.empresa)))
		self.assertEqual((self.parcela({"frete": pai}, DA_ENTREGA, self.empresa)["valor"], self.parcela(v, DA_ENTREGA, self.dona)["valor"]), (150, 150))


class TestExterno(ComExterno, ComComplementar):
	def test_no_frete_externo_tambem_sai_o_complementar(self):
		from rota.emissor.test_emissao import nota_completa

		remetente, destinatario = nota_completa()["participantes"]
		v = self.autorizar(self.carregar(self.em_viagem()), participantes=[{**remetente, "nome": NOME, "documento": SO_NUMEROS}, destinatario])
		v = self.espera_na_entrega(self.seguir(v))
		self.assertEqual(self.no_xml(self.emitir_a_estadia(v), "vTPrest"), ["150.00"])
		(da_estadia,) = [p for p in self.parcelas(v["frete"])["parcelas"] if p["parcela"] == DA_ENTREGA]
		self.assertEqual((da_estadia["valor"], da_estadia["pode_nao_recebi"]), (150, False))


class TestCancelado(ComCancelamento, ComComplementar):
	def cancelar_o_frete(self, v):
		self.cancelar(v)
		self.entregar_avisos()

	def test_a_estadia_que_nunca_tera_nota_nao_prende_quem_vira_empresa_e_a_contestada_espera(self):
		for contestada in (True, False):
			with self.subTest(contestada=contestada):
				v = self.esperar(9, self.contratado(), saida={"posicao": A_1_KM})
				if contestada:
					self.contestar(v)
				self.cancelar_o_frete(v)
				estado = "Contestada" if contestada else "Valendo"
				self.assertEqual(frappe.db.get_value("Estadia", {"frete": v["frete"]}, "situacao"), estado)
				with self.freeze_time(add_to_date(now_datetime(), hours=49)):
					if contestada:
						self.recusa("Estadia", self.eu, empresa.criar)
						frappe.db.rollback()
						frappe.db.set_value("Estadia", {"frete": v["frete"]}, "situacao", "Negada")  # a equipe decidiu
						frappe.db.commit()  # nosemgrep: frappe-manual-commit
					else:
						self.assertTrue(self.como(self.eu, empresa.criar)["empresa"])

	def test_com_o_cte_cancelado_a_estadia_nao_tem_documento_nem_lembrete(self):
		v = self.autorizar(self.esperar(9, saida={"posicao": A_1_KM}))
		self.passar(days=2, minutes=1)
		self.assertTrue(self.da_parada(v, 0)["nota"])
		self.cancelar_o_frete(v)
		self.cancelar_documentos(v)
		self.limpar_emails()
		self.passar(days=5)
		self.assertIsNone(self.da_parada(v, 0)["nota"])
		self.assertNotIn(LEMBRETE, self.avisos_por_email(self.eu))
