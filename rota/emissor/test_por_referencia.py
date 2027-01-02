"""A Nota que outro módulo prepara (#101), vista de dentro do Emissor, sem o Frete: a referência aqui é um texto qualquer.

MariaDB de verdade e o autorizador simulado de test_emissao. Quem ouve o hook é um duplo: a outra ponta é do Frete.
"""

import re
import threading
import time
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, flt, getdate
from lxml import etree

from rota.emissor import acoes, correcao, dacte, dfe, emissao, eventos, por_referencia, suspensao, test_varias_coletas as varias
from rota.emissor.suspensao import dias_uteis
from rota.emissor.test_emissao import Emissao, nota_completa
from rota.emissor.test_nfse import na_cidade, nfse_completa
from rota.emissor.test_subcontratacao import TRANSPORTADORA, cte_da_transportadora, subcontratada
from rota.nucleo import aparelho, cadastro, plano


def dados(**mudancas):
	"""O que o outro módulo sabe: quem contratou é o Remetente fictício de nota_completa, e as parcelas vêm do prazo."""
	return nota_completa(**{
		"toma": "0", "ciot_digitado": 1, "pagamento_forma": "PIX", "pagamento_prazo": 10, "pagamento_adiantamento": 500, "pagamento_pix": "ze@exemplo.com",
		"seguro_responsavel": "1", "seguro_documento": None, **mudancas,
	})  # fmt: skip


class ComReferencia(Emissao):
	def setUp(self):
		super().setUp()
		self.referencia = f"teste-{frappe.generate_hash(length=8)}/1"
		self.avisos = []
		hooks, chamar = frappe.get_hooks, frappe.call
		for nome, duplo in (
			("get_hooks", lambda hook=None, *a, **k: ["teste.ouvir"] if hook == por_referencia.HOOK else hooks(hook, *a, **k)),
			("call", lambda fn, *a, **k: self.avisos.append(k["aviso"]) if fn == "teste.ouvir" else chamar(fn, *a, **k)),
		):  # fmt: skip
			p = patch.object(frappe, nome, duplo)
			p.start()
			self.addCleanup(p.stop)
		self.caminhoneiro = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		self.veiculo = frappe.db.get_value("Veiculo", {"caminhoneiro": self.caminhoneiro, "tipo": "Tração"})

	def criar(self, referencia=None, **mudancas):
		nome = por_referencia.criar(
			referencia or self.referencia, self.emitente().name, dados(**{"veiculo": self.veiculo, "reboques": [], **mudancas}), caminhoneiro=self.caminhoneiro
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		return nome

	def salvar(self, nota, **campos):
		return self.como(self.eu, emissao.salvar, nota=nota, **campos)

	def com_reboque(self):
		self.como(
			self.eu, cadastro.salvar_veiculo,
			tipo="Reboque", placa="RBQ1A11", tara=7000, cap_kg=30000, tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return frappe.db.get_value("Veiculo", {"placa": "RBQ1A11", "caminhoneiro": self.caminhoneiro})

	def cancelar_assinado(self, nota):
		return self.pedir_assinado(nota, "Cancelar", {"justificativa": "Carga devolvida no caminho"})

	def pedir_assinado(self, nota, acao, dados):
		desafio = aparelho.desafio()["desafio"]
		return eventos.pedir_assinado(nota, acao, dados, self.eu.navegador.assinar(desafio, acao, nota))


class TestCriar(ComReferencia):
	def test_a_nota_nasce_do_emitente_pronta_e_a_mesma_referencia_nao_cria_outra(self):
		nota = self.criar()
		self.assertEqual(self.criar(valor_frete=9999), nota)
		lida = self.como(self.eu, emissao.ler, nota)
		self.assertEqual((lida["situacao"], lida["pendencias"], lida["valor_frete"], lida["referencia"]), ("Pronta para emitir", [], 1500, self.referencia))
		self.assertIn("valor_frete", lida["travados"])
		self.assertEqual(self.como(self.eu, emissao.ler, self.nova_nota())["travados"], [])

	def test_duas_chamadas_ao_mesmo_tempo_criam_uma_nota_so(self):
		nomes, erros, juntas = [], [], threading.Barrier(2, timeout=30)
		emitente, site = self.emitente().name, frappe.local.site

		def chamar():
			frappe.init(site)
			frappe.connect()
			try:
				frappe.set_user("Administrator")
				frappe.db.get_value("Nota", {"referencia": self.referencia})  # as duas leem "não existe" antes
				juntas.wait()
				for vez in (1, 2):
					try:
						nomes.append(por_referencia.criar(self.referencia, emitente, dados(veiculo=self.veiculo, reboques=[]), caminhoneiro=self.caminhoneiro))
						frappe.db.commit()
						return
					except frappe.QueryDeadlockError:  # quem chama repete em outra transação
						frappe.db.rollback()
						erros.append(vez)
			finally:
				frappe.destroy()

		threads = [threading.Thread(target=chamar) for _ in range(2)]
		[t.start() for t in threads]
		[t.join() for t in threads]
		frappe.db.rollback()
		self.assertEqual((len(nomes), len(set(nomes)), erros), (2, 1, [1]))
		self.assertEqual(frappe.db.count("Nota", {"referencia": self.referencia}), 1)

	def test_o_cliente_nao_muda_a_referencia_nem_a_marca_do_plano(self):
		nota = self.criar()
		self.salvar(nota, referencia="outra", plano_liberado=0, viagem_iniciada=1, pagamento_forma="", peso=31000)
		for campo, valor in (("referencia", "outra"), ("plano_liberado", 0)):
			self.como(self.eu, frappe.client.set_value, "Nota", nota, campo, valor)
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual((doc.referencia, doc.plano_liberado, doc.viagem_iniciada, doc.pagamento_forma, doc.peso), (self.referencia, 1, 0, "PIX", 31000))
		minha = self.nova_nota(referencia=self.referencia + "x", plano_liberado=1)
		self.assertEqual(frappe.db.get_value("Nota", minha, ["referencia", "plano_liberado"]), (None, 0))


class TestTravados(ComReferencia):
	def test_valor_quem_paga_forma_prazo_ciot_e_caminhao_sao_recusados_no_servidor(self):
		nota, reboque = self.criar(), self.com_reboque()
		outro = [{**p, "documento": "44555666000105"} if p["papel"] == "Remetente" else p for p in nota_completa()["participantes"]]
		for mudanca in (
			{"valor_frete": 1600}, {"toma": "3"}, {"participantes": outro}, {"pagamento_nome": "OUTRO"}, {"pagamento_documento": "44555666000105"},
			{"pagamento_a_prazo": 0}, {"pagamento_adiantamento": 600}, {"parcelas": [{"vencimento": str(add_days(getdate(), 40)), "valor": 1000}]},
			{"pagamento_banco": "001", "pagamento_agencia": "1234", "pagamento_pix": ""}, {"ciot": "210987654321"}, {"ciot_documento": "44555666000105"},
			{"ciot_digitado": 0},
			{"reboques": [{"reboque": reboque}]},
		):  # fmt: skip
			with self.subTest(mudanca), self.assertRaisesRegex(frappe.ValidationError, "vêm do frete fechado"):
				self.salvar(nota, **mudanca)
			frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "vêm do frete fechado"):  # também pela API genérica
			self.como(self.eu, frappe.client.set_value, "Nota", nota, "valor_frete", 1600)
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Nota", nota, "valor_frete"), 1500)

	def test_peso_nfe_averbacao_e_a_conta_de_quem_recebe_continuam_livres(self):
		nota = self.criar()
		atual = self.como(self.eu, emissao.ler, nota)
		iguais = {c: atual[c] for c in atual["travados"]}  # a tela manda o formulário inteiro: o que não mudou passa
		lida = self.salvar(nota, **iguais, peso=30500, averbacao="OUTRA99", pagamento_pix="11999990000", nfes=[])
		self.assertEqual((lida["peso"], lida["averbacao"], lida["pagamento_pix"], lida["nfes"]), (30500, "OUTRA99", "11999990000", []))

	def test_o_nome_corrigido_no_cadastro_vai_para_a_nota_e_nao_a_trava(self):
		nota = self.criar()
		self.como(self.eu, cadastro.salvar_caminhoneiro, nome="ZE CORRIGIDO")
		self.assertEqual(self.salvar(nota, peso=30500)["peso"], 30500)
		self.assertEqual(frappe.db.get_value("Nota", nota, "condutor_nome"), "ZE CORRIGIDO")

	def test_na_transferencia_a_conta_e_banco_e_agencia(self):
		nota = self.criar(pagamento_forma="Transferência bancária", pagamento_pix=None)
		self.assertIn("banco, de 3 a 5 números, e agência", str(self.como(self.eu, emissao.ler, nota)["pendencias"]))
		with self.assertRaisesRegex(frappe.ValidationError, "Transferência bancária"):
			self.salvar(nota, pagamento_pix="ze@exemplo.com")
		frappe.db.rollback()
		self.assertEqual(self.salvar(nota, pagamento_banco="001", pagamento_agencia="1234")["pendencias"], [])

	def test_a_subcontratacao_poe_quem_contratou_como_tomador(self):
		nota = self.criar()
		contratante = {**nota_completa()["participantes"][0], "papel": "Tomador"}
		lida = self.salvar(nota, subcontratacao=1, participantes=[*nota_completa()["participantes"], contratante])
		self.assertEqual((lida["toma"], lida["valor_frete"]), ("4", 1500))


class TestTotalDaNfse(ComReferencia):
	def test_o_total_soma_o_ibs_e_a_cbs_que_a_sefin_calculou(self):
		nota = self.emitir_e_processar(self.criar(**na_cidade()))
		(documento,) = [d for d in nota.documentos if d.tipo == "NFS-e"]
		documento.db_set("protocolo_xml", nfse_completa(documento.protocolo_xml))
		# R$ 1.500,00 de serviço, R$ 1,47 de IBS e R$ 13,23 de CBS: o vTotNF do mesmo XML.
		self.assertEqual(por_referencia.total(self.referencia)["total"], 1514.70)


class TestEstadia(ComReferencia):
	"""O valor de Estadia próprio (#105): componente do total e da base do imposto do CT-e daquela coleta."""

	def emitida(self, **mudancas):
		"""(total da Nota, os XML dos CT-e e o do MDF-e), conferidos nos XSD oficiais."""
		nota = self.emitir_e_processar(self.criar(**mudancas))
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		xmls = {tipo: [etree.fromstring(d.xml.encode()) for d in nota.documentos if d.tipo == tipo] for tipo in ("CT-e", "MDF-e")}
		for tipo, esquema in (("CT-e", dfe.CTE), ("MDF-e", dfe.MDFE)):
			for raiz in xmls[tipo]:
				dfe.validar(raiz, esquema)
		return por_referencia.total(self.referencia), xmls["CT-e"], xmls["MDF-e"][0]

	def textos(self, raiz, *campos):
		return [raiz.findtext(f".//{{*}}{c}") for c in campos]

	def componentes(self, raiz):
		return [(c.findtext("{*}xNome"), c.findtext("{*}vComp")) for c in raiz.iterfind(".//{*}vPrest/{*}Comp")]

	def test_a_estadia_entra_no_total_e_na_base_do_icms_e_do_ibs_cbs_e_nao_no_pagamento_do_mdfe(self):
		frappe.db.set_value("Emitente", self.emitente().name, "regime", "3")
		frappe.get_doc({
			"doctype": "Aliquota de ICMS", "tipo_servico": "Normal", "uf_inicio": "GO", "uf_fim": "MG", "cst": "00", "aliquota": 12,
			"inicio_vigencia": "2026-01-01", "fonte": "Teste do #105",
		}).insert()  # fmt: skip
		self.addCleanup(lambda: (frappe.db.delete("Aliquota de ICMS", {"fonte": "Teste do #105"}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit
		total, (cte,), mdfe = self.emitida(valor_estadia=300)
		self.assertEqual(self.textos(cte, "vTPrest", "vRec"), ["1800.00", "1800.00"])
		self.assertEqual(self.componentes(cte), [("FRETE", "1500.00"), ("ESTADIA", "300.00")])
		icms, ibscbs = cte.find(".//{*}ICMS00"), cte.find(".//{*}gIBSCBS")
		self.assertEqual(self.textos(icms, "vBC", "vICMS"), ["1800.00", "216.00"])  # 12% de 1.800
		self.assertEqual(self.textos(ibscbs, "vBC"), ["1584.00"])  # 1.800 sem o ICMS
		self.assertEqual(total["total"], flt(1800 + sum(flt(v) for v in self.textos(ibscbs, "vIBS", "vCBS")), 2))
		self.assertEqual(self.textos(mdfe.find(".//{*}infPag"), "vComp", "vContrato"), ["1500.00", "1500.00"])

	def test_com_mais_de_um_cte_na_coleta_divide_pelo_criterio_do_frete_sem_perder_centavo(self):
		total, ctes, _mdfe = self.emitida(**varias.duas_danfe_para_mg(), pagamento_documento=varias.VENDEDOR_A, valor_estadia=100.01)
		self.assertEqual([self.componentes(c) for c in ctes], [
			[("FRETE", "1000.00"), ("ESTADIA", "66.67")], [("FRETE", "500.00"), ("ESTADIA", "33.34")],
		])  # 20 t e 10 t, mesma distância; o centavo que sobra vai no último
		self.assertEqual([self.textos(c, "vTPrest") for c in ctes], [["1066.67"], ["533.34"]])
		self.assertEqual(total["total"], 1600.01)

	def test_a_estadia_vai_so_nos_cte_daquela_coleta(self):
		nota = frappe.get_doc("Nota", self.criar(
			**varias.goiania_e_depois_anapolis_para_campinas(), pagamento_documento=varias.VENDEDOR_A, valor_estadia=300,
		))  # fmt: skip
		self.assertEqual([(g.origem["municipio"], g.valor_estadia) for g in nota.grupos()], [("Goiânia", 300), ("Anápolis", 0)])

	def test_sem_estadia_o_cte_sai_como_antes_e_a_pessoa_nao_muda_o_valor(self):
		_total, (cte,), _mdfe = self.emitida()
		self.assertEqual((self.textos(cte, "vTPrest"), self.componentes(cte)), (["1500.00"], []))
		self.referencia += "x"
		nota = self.criar(valor_estadia=300)
		self.assertEqual(self.salvar(nota, valor_estadia=900)["valor_estadia"], 300)
		with self.assertRaisesRegex(frappe.ValidationError, "vêm do frete fechado"):
			self.como(self.eu, frappe.client.set_value, "Nota", nota, "valor_estadia", 900)
		frappe.db.rollback()


class TestPrazo(ComReferencia):
	def test_o_vencimento_conta_do_dia_da_emissao(self):
		nota = self.criar(pagamento_prazo=0)
		ontem = add_days(getdate(), -1)
		frappe.db.set_value("Parcela da Nota", {"parent": nota}, "vencimento", ontem)  # montada ontem, emitida hoje
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		doc = self.emitir_e_processar(nota)
		self.assertEqual(doc.situacao, "Autorizada")
		self.assertEqual([(p.vencimento, p.valor) for p in doc.parcelas], [(getdate(), 1000)])
		self.assertIn(f"<dVenc>{getdate()}</dVenc>", self.documento(doc, "MDF-e").xml)

	def test_dez_dias_uteis_e_a_vista(self):
		doc = frappe.get_doc("Nota", self.criar())
		self.assertEqual([(p.vencimento, p.valor) for p in doc.parcelas], [(dias_uteis(getdate(), 10), 1000)])
		a_vista = frappe.get_doc("Nota", self.criar(self.referencia + "b", pagamento_prazo=0, pagamento_adiantamento=0))
		self.assertEqual((a_vista.pagamento_a_prazo, a_vista.parcelas, a_vista.pendencias()), (0, [], []))

	def test_emitir_junto_com_quem_grava_a_nota_nao_trava_o_banco(self):
		"""Todo db_set do Frappe trava a Nota e depois as parcelas. A conferência na ANTT faz isso com a pessoa já no Emitir."""
		nota, site = self.criar(), frappe.local.site
		prendeu, erros = threading.Event(), []

		def gravar():
			frappe.init(site)
			frappe.connect()
			try:
				frappe.db.get_value("Nota", nota, "name", for_update=True)
				prendeu.set()
				time.sleep(1)  # o Emitir chega à Nota e espera
				frappe.db.sql("select name from `tabParcela da Nota` where parent = %s for update", nota)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim do job
			except frappe.QueryDeadlockError as e:
				erros.append(e)
			finally:
				frappe.destroy()

		outro = threading.Thread(target=gravar)
		outro.start()
		prendeu.wait(30)
		try:
			self.emitir(nota)
		finally:
			outro.join()
		self.assertEqual((erros, frappe.db.get_value("Nota", nota, "situacao")), ([], "Emitindo"))


class TestAviso(ComReferencia):
	def test_o_hook_leva_cada_mudanca_da_nota_e_dos_documentos_com_a_referencia(self):
		nota = self.criar(averbacao=None)
		self.emitir_e_processar(nota)
		self.assertEqual({a["referencia"] for a in self.avisos}, {self.referencia})
		self.assertEqual(self.avisos[-1]["situacao"], "Só CT-e autorizado")
		self.assertIn("averba", self.avisos[-1]["motivo"])
		self.assertFalse(self.avisos[-1]["autorizada"])
		self.como(self.eu, emissao.salvar, nota=nota, averbacao="AVERB456")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.emitir_e_processar(nota)
		vistas = [a["situacao"] for a in self.avisos]
		for situacao in ("Pronta para emitir", "Emitindo", "Só CT-e autorizado", "Autorizada"):
			self.assertIn(situacao, vistas)
		dos_documentos = {(d["tipo"], d["situacao"]) for a in self.avisos for d in a["documentos"]}
		self.assertLessEqual({("CT-e", "Enviado"), ("CT-e", "Autorizado"), ("MDF-e", "Enviado"), ("MDF-e", "Autorizado")}, dos_documentos)
		self.assertTrue(self.avisos[-1]["autorizada"])
		self.assertEqual(por_referencia.ler(self.referencia), self.avisos[-1])

	def test_a_nota_do_emissor_sozinho_nao_avisa_ninguem(self):
		self.emitir_e_processar(self.nova_nota())
		self.assertEqual(self.avisos, [])

	def test_quem_ouve_e_falha_nao_atrapalha_a_emissao(self):
		call = frappe.call

		def so_quem_ouve_falha(metodo, *args, **kwargs):  # o has_permission do Frappe também passa por frappe.call
			if "aviso" in kwargs:
				raise RuntimeError("fora")
			return call(metodo, *args, **kwargs)

		nota = self.criar()
		with patch.object(por_referencia, "_resumo", return_value={}), patch.object(frappe, "call", side_effect=so_quem_ouve_falha) as chamou:
			doc = self.emitir_e_processar(nota)
		self.assertEqual(doc.situacao, "Autorizada")
		self.assertTrue([c for c in chamou.call_args_list if "aviso" in c.kwargs])

	def test_o_tempo_real_vai_para_quem_emite_e_nao_para_quem_criou(self):
		nota = self.criar()
		with patch.object(frappe, "publish_realtime") as publicar:
			self.emitir_e_processar(nota)
		self.assertEqual({c.kwargs["user"] for c in publicar.call_args_list if c.args[0] == "nota"}, {self.eu.usuario})


class TestPlano(ComReferencia):
	def test_com_o_plano_atrasado_a_liberada_sai_e_a_comum_nao(self):
		nota, comum = self.criar(), self.nova_nota()
		with patch.object(plano, "exigir_em_dia", side_effect=frappe.ValidationError("plano atrasado")):
			with self.assertRaisesRegex(frappe.ValidationError, "plano atrasado"):
				self.emitir(comum)
			self.assertEqual(self.emitir_e_processar(nota).situacao, "Autorizada")


class TestViagemIniciada(ComReferencia):
	def test_so_inicia_com_tudo_autorizado_e_dai_em_diante_a_nota_nao_se_cancela(self):
		nota = self.criar()
		self.assertFalse(por_referencia.iniciar_viagem(self.referencia))
		self.emitir_e_processar(nota)
		self.assertTrue(por_referencia.iniciar_viagem(self.referencia))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		with self.assertRaisesRegex(frappe.ValidationError, "viagem"):
			self.como(self.eu, self.cancelar_assinado, nota)


class TestReboques(ComReferencia):
	"""Item 14 da spec #91: o que foi informado vale, também "sem reboque"."""

	def test_sem_reboque_informado_fica_sem_reboque(self):
		reboque = self.com_reboque()
		nota = self.criar(reboques=[])
		self.salvar(nota, peso=31000)
		self.assertEqual(frappe.get_doc("Nota", nota).reboques, [])
		minha = self.nova_nota(reboques=[])
		self.salvar(minha, peso=31000)
		self.assertEqual(frappe.get_doc("Nota", minha).reboques, [])
		sem_dizer = frappe.get_doc("Nota", self.nova_nota())
		self.assertEqual([r.reboque for r in sem_dizer.reboques], [reboque])  # como sempre, o do cadastro


class TestSoltar(ComReferencia):
	"""Quem preparou a Nota desistiu dela (#108): a que não saiu morre aqui, e a que saiu diz o que falta ao Emitente."""

	def soltar(self):
		resposta = por_referencia.soltar(self.referencia)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como quem chama, na transação dela
		return resposta

	def autorizada(self):
		nota = self.criar()
		self.emitir_e_processar(nota)
		return frappe.get_doc("Nota", nota)

	def test_a_que_nao_saiu_vira_cancelada_e_nao_se_emite_mais(self):
		nota = self.criar()
		self.assertEqual(self.soltar(), {"acao": None, "ate": None, "ficam": [], "parou_em": None})
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Cancelada")
		with self.assertRaisesRegex(frappe.ValidationError, "já está cancelada"):
			self.emitir(nota)

	def test_sem_nota_nao_falta_nada(self):
		self.assertIsNone(por_referencia.soltar("nao-existe/1")["acao"])

	def test_emitindo_espera_a_sefaz(self):
		nota = self.criar()
		self.emitir(nota)
		self.assertEqual(self.soltar()["acao"], "Esperar")
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Emitindo")

	def test_autorizada_cancela_ate_24_horas_do_mdfe_e_depois_encerra_e_o_cte_fica(self):
		doc = self.autorizada()
		mdfe, cte = doc.autorizados("MDF-e")[0], doc.autorizados("CT-e")[0]
		limite = add_to_date(mdfe.autorizado_em, hours=24)  # Ajuste SINIEF 21/10, cl. 13ª
		self.assertEqual((self.soltar()["acao"], self.soltar()["ate"]), ("Cancelar", limite))
		with self.freeze_time(add_to_date(limite, seconds=1)):
			self.assertEqual((self.soltar()["acao"], self.soltar()["ficam"]), ("Encerrar", [f"CT-e {cte.chave}", f"MDF-e {mdfe.chave}"]))
		frappe.db.set_value("Documento da Nota", mdfe.name, "situacao", "Encerrado")
		self.assertEqual((self.soltar()["acao"], self.soltar()["ficam"]), (None, [f"CT-e {cte.chave}"]))  # encerrado o MDF-e, o CT-e não se cancela mais

	def test_so_o_cte_cancela_ate_168_horas(self):
		doc = self.autorizada()
		cte = doc.autorizados("CT-e")[0]
		frappe.db.set_value("Documento da Nota", doc.autorizados("MDF-e")[0].name, "situacao", "Cancelado")
		limite = add_to_date(cte.autorizado_em, hours=168)  # Ajuste SINIEF 09/07, cl. 14ª
		self.assertEqual((self.soltar()["acao"], self.soltar()["ate"]), ("Cancelar", limite))
		with self.freeze_time(add_to_date(limite, seconds=1)):
			self.assertEqual((self.soltar()["acao"], self.soltar()["ficam"]), (None, [f"CT-e {cte.chave}"]))

	def test_depois_da_saida_so_encerra(self):
		doc = self.autorizada()
		por_referencia.iniciar_viagem(self.referencia)
		self.assertEqual((self.soltar()["acao"], self.soltar()["ate"]), ("Encerrar", None))
		frappe.db.set_value("Documento da Nota", doc.autorizados("MDF-e")[0].name, "situacao", "Encerrado")
		self.assertIsNone(self.soltar()["acao"])

	def test_o_mdfe_feito_na_nff_so_se_encerra(self):
		doc = self.autorizada()
		frappe.db.set_value("Documento da Nota", doc.autorizados("MDF-e")[0].name, "situacao", "Cancelado")
		doc.reload()
		doc.db_set("mdfe_nff_chave", "3" * 44)
		self.assertEqual(self.soltar()["acao"], "Encerrar")

	def test_a_nota_solta_no_meio_do_emitir_nao_sai(self):
		"""A pior ordem: o Emitir já leu a Nota pronta quando quem preparou desiste dela, em outra transação."""
		nota, site, conferir = self.criar(), frappe.local.site, suspensao.exigir_ativo
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama

		def soltar():
			frappe.init(site)
			frappe.connect()
			try:
				por_referencia.soltar(self.referencia)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit  # outra transação, como a de quem cancela
			finally:
				frappe.destroy()

		def no_meio(*args, **kwargs):
			t = threading.Thread(target=soltar)
			t.start()
			t.join()
			return conferir(*args, **kwargs)

		with patch.object(suspensao, "exigir_ativo", no_meio), self.assertRaisesRegex(frappe.ValidationError, "acabou de mudar"):
			self.emitir(nota)
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Cancelada")


class TestComplementar(ComReferencia):
	"""A Nota só da Estadia (#106): CT-e complementar de valor ou, dentro da cidade, a NFS-e só dela."""

	def complementar(self, valor=300, vez=1):
		nome = por_referencia.complementar(self.referencia, f"{self.referencia}-estadia/{vez}", valor)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		return nome

	def cte(self, nota):
		doc = next(d for d in nota.documentos if d.tipo == "CT-e")
		raiz = etree.fromstring(doc.xml.encode())
		dfe.validar(raiz, dfe.CTE)  # XSD oficial
		return doc, raiz, lambda campo: [e.text for e in raiz.iterfind(f".//{{*}}{campo}")]

	def test_a_nota_do_frete_fechado_nao_se_corrige_por_fora_do_combinado(self):
		"""O valor e quem paga vêm do frete: a Nota nova da tela Corrigir não levaria a Estadia nem o pedágio."""
		original = self.emitir_e_processar(self.criar())
		quadro = self.como(self.eu, emissao.ler, original.name)["correcao"]
		self.assertEqual({(c["sem_complementar"], c["sem_substituto"]) for c in quadro}, {(correcao.COMBINADA, correcao.COMBINADA)})
		for motivo in correcao.MOTIVOS:
			with self.subTest(motivo=motivo), self.assertRaisesRegex(frappe.ValidationError, "combinados no frete fechado"):
				self.pela_fila(self.eu, correcao.preparar, original.name, motivo, valor=9000)
		self.assertFalse(frappe.get_all("Nota", {"cte_substituido": ["is", "set"], "referencia": ["is", "not set"], "tac_documento": original.tac_documento}))

	def test_o_cte_complementar_leva_so_a_estadia_e_a_chave_do_original_que_nao_muda(self):
		original = self.emitir_e_processar(self.criar())
		antes = [(d.tipo, d.chave, d.xml) for d in original.documentos]
		nota = self.complementar()
		self.assertEqual(self.complementar(999), nota)  # a mesma referência não cria outra
		self.assertEqual(self.como(self.eu, emissao.ler, nota)["pendencias"], [])

		feita = self.emitir_e_processar(nota)

		self.assertEqual((feita.situacao, [d.tipo for d in feita.documentos], feita.ciot), ("Autorizada", ["CT-e"], None), feita.motivo_situacao)
		(primeiro, um, do_original), (_, raiz, campo) = self.cte(original), self.cte(feita)
		self.assertEqual((do_original("tpCTe"), campo("tpCTe"), campo("chCTe")), (["0"], ["1"], [primeiro.chave]))
		self.assertEqual((campo("vTPrest"), campo("xNome")[-1], campo("vComp"), campo("infCTeNorm")), (["300.00"], "ESTADIA", ["300.00"], []))
		iguais = ("tpServ", "cMunIni", "cMunFim", "toma", "CFOP")  # e as partes: o autorizador confere com o original
		self.assertEqual([campo(c) for c in iguais], [do_original(c) for c in iguais])
		for parte in ("emit", "rem", "dest"):
			self.assertEqual(*(etree.tostring(r.find(f".//{{*}}{parte}")) for r in (um, raiz)))
		original.reload()
		self.assertEqual([(d.tipo, d.chave, d.xml) for d in original.documentos], antes)
		self.assertEqual(por_referencia.total(f"{self.referencia}-estadia/1")["total"], 300)
		self.assertTrue(por_referencia.autorizada(feita))
		self.assertIn(primeiro.chave, re.sub(r"\D", "", dacte.html(feita, feita.documentos[0])))
		with self.assertRaisesRegex(frappe.ValidationError, "não tem entrega para registrar"):  # não há entrega no complementar (#111)
			self.como(self.eu, self.pedir_assinado, nota, acoes.INSUCESSO, {"motivo": "2"})

	def test_sem_o_original_valendo_nao_ha_complementar(self):
		nota = self.criar()
		with self.assertRaisesRegex(frappe.ValidationError, "ainda não foi autorizado"):
			self.complementar()
		frappe.db.rollback()
		self.emitir_e_processar(nota)
		complementar = self.complementar()
		frappe.db.set_value("Documento da Nota", {"parent": nota, "tipo": "CT-e"}, "situacao", "Cancelado")
		self.assertIn("o complementar só sai", self.como(self.eu, emissao.ler, complementar)["pendencias"][0])
		with self.assertRaisesRegex(frappe.ValidationError, "complementar"):
			self.emitir(complementar)

	def test_o_valor_e_os_dados_nao_mudam_pela_tela_nem_pela_api(self):
		self.emitir_e_processar(self.criar())
		nota = self.complementar()
		self.salvar(nota, valor_estadia=1, so_estadia=0, cte_complementado="")
		for campo, valor in (("so_estadia", 0), ("cte_complementado", "")):
			self.como(self.eu, frappe.client.set_value, "Nota", nota, campo, valor)
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual((doc.valor_estadia, doc.so_estadia, len(doc.cte_complementado)), (300, 1, 44))
		for campo, valor in (("valor_estadia", 1), ("valor_frete", 10), ("destino_uf", "BA")):
			with self.subTest(campo), self.assertRaisesRegex(frappe.ValidationError, "não muda"):
				self.como(self.eu, frappe.client.set_value, "Nota", nota, campo, valor)
			frappe.db.rollback()

	def test_o_cte_com_complementar_autorizado_nao_se_cancela_antes_dele(self):
		original = self.criar()
		self.emitir_e_processar(original)
		self.emitir_e_processar(self.complementar())
		doc = frappe.get_doc("Nota", original)
		with self.assertRaisesRegex(frappe.ValidationError, "Cancele o complementar primeiro"):
			acoes.exigir(doc, "Cancelar")

	def test_na_subcontratacao_o_tipo_de_servico_e_o_do_original_sem_o_documento_anterior(self):
		original = self.emitir_e_processar(self.nova_nota(**subcontratada(mdfe_transportadora="Não, eu gerencio a viagem")))
		self.assertEqual(original.situacao, "Autorizada", original.motivo_situacao)
		frappe.db.set_value("Nota", original.name, {"referencia": self.referencia, "pagamento_documento": TRANSPORTADORA})
		_, _, campo = self.cte(self.emitir_e_processar(self.complementar()))
		self.assertEqual((campo("tpServ"), campo("tpCTe"), campo("docAnt")), (["1"], ["1"], []))

	def test_dentro_da_cidade_sai_a_nfse_so_da_estadia_sem_carga_nem_ciot(self):
		from rota.emissor.test_nfse import na_cidade

		original = self.emitir_e_processar(self.criar(**na_cidade()))
		self.assertEqual(original.situacao, "Autorizada", original.motivo_situacao)
		feita = self.emitir_e_processar(self.complementar(150))
		self.assertEqual((feita.situacao, [d.tipo for d in feita.documentos]), ("Autorizada", ["NFS-e"]), feita.motivo_situacao)
		raiz = etree.fromstring(feita.documentos[0].xml.encode())
		campo = {n: next(raiz.iterfind(f".//{{*}}{n}")).text for n in ("vServ", "xDescServ")}
		self.assertEqual(campo, {"vServ": "150.00", "xDescServ": "Estadia do caminhão no frete dentro de Goiânia (GO)"})
		self.assertNotIn("CIOT", feita.documentos[0].xml)
		self.assertIsNone(self.como(self.eu, emissao.ler, feita.name)["ciot_aviso"])


class TestPorEntrega(ComReferencia):
	"""A Nota com várias entregas que outro módulo prepara (#115): cada cidade de coleta entra quando o caminhão carrega nela."""

	def linha(self, coleta, descarga, frete, **mudancas):
		return {**coleta, **descarga, "peso": 10000, "distancia_km": 900, "valor_frete": frete, **mudancas}

	def abrir(self, *entregas, **mudancas):
		"""Só o que quem prepara sabe: quem paga, as rotas e o valor de cada entrega."""
		total = sum(e["valor_frete"] for e in entregas)
		return self.criar(**{
			"participantes": [varias.parte("Tomador", TRANSPORTADORA, "QUEM CONTRATOU")], "toma": "4", "pagamento_documento": TRANSPORTADORA, "nfes": [],
			"entregas": list(entregas), "valor_frete": total, "pagamento_adiantamento": total / 2, "valor_estadia": sum(e.get("valor_estadia", 0) for e in entregas), "percurso": "MG", **mudancas,
		})  # fmt: skip

	def informar(self, nota, *linhas, **campos):
		"""O Emitente preenche, em cada entrega, quem manda, quem recebe e a NF-e."""
		doc = frappe.get_doc("Nota", nota)
		entregas = [{**{c: e.get(c) for c in e.as_dict() if c not in ("name", "parent", "creation", "modified")}, **novo} for e, novo in zip(doc.entregas, linhas)]
		partes = {(p["papel"], p["documento"]): p for p in (
			varias.parte("Tomador", TRANSPORTADORA, "QUEM CONTRATOU"), varias.parte("Remetente", varias.VENDEDOR_A, "VENDEDOR A"),
			varias.parte("Remetente", varias.VENDEDOR_B, "VENDEDOR B", "5201108", "Anápolis", "GO", "75000000"),
			varias.parte("Destinatário", varias.COMPRADOR_SP, "COMPRADOR SP", "3509502", "Campinas", "SP", "13010000"),
			varias.parte("Destinatário", varias.COMPRADOR_MG, "COMPRADOR MG", "3170206", "Uberlândia", "MG", "38400000"),
		)}  # fmt: skip
		usadas = {("Tomador", TRANSPORTADORA)} | {(papel, e[campo]) for papel, campo in (("Remetente", "remetente"), ("Destinatário", "destinatario")) for e in entregas if e.get(campo)}
		campos.setdefault("averbacao", "\n".join(f"AVERB{i}" for i, _e in enumerate(entregas, 1)))  # um número por CT-e, senão a Nota pergunta antes do MDF-e
		return self.salvar(nota, entregas=entregas, participantes=[p for quem, p in partes.items() if quem in usadas], **campos)

	A = {"remetente": varias.VENDEDOR_A, "destinatario": varias.COMPRADOR_SP, "nfes": varias.NFE_A, "valor_carga": 20000}
	B = {"remetente": varias.VENDEDOR_B, "destinatario": varias.COMPRADOR_SP, "nfes": varias.NFE_B, "valor_carga": 30000}

	def carregar_nas_duas(self):
		"""Saiu de Goiânia com documento e carregou de novo em Anápolis."""
		nota = self.abrir(self.linha(varias.GOIANIA, varias.CAMPINAS, 1000))
		self.assertEqual(self.informar(nota, self.A)["pendencias"], [])
		primeira = self.emitir_e_processar(nota)
		self.assertEqual((primeira.situacao, por_referencia.ler(self.referencia)["autorizada"]), ("Autorizada", True), primeira.motivo_situacao)
		por_referencia.acrescentar(self.referencia, [self.linha(varias.ANAPOLIS, varias.CAMPINAS, 600, valor_estadia=80)], pagamento_adiantamento=800)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		return nota, primeira

	def test_a_outra_cidade_entra_na_mesma_nota_e_o_mdfe_novo_leva_os_dois_cte(self):
		nota, primeira = self.carregar_nas_duas()
		self.assertFalse(por_referencia.ler(self.referencia)["autorizada"])  # falta o documento do que acabou de carregar
		self.assertIn("Confira com a seguradora se a averbação cobre também a carga nova", frappe.db.get_value("Nota", nota, "motivo_situacao"))
		lida = self.como(self.eu, emissao.ler, nota)
		self.assertIn("na entrega 2, o remetente (documento, nome e endereço)", lida["pendencias"])
		self.assertEqual(self.informar(nota, self.A, {**self.B, "peso": 25000})["pendencias"], [])

		feita = self.emitir_e_processar(nota)

		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		ctes, mdfes = ([d for d in feita.documentos if d.tipo == tipo] for tipo in ("CT-e", "MDF-e"))
		self.assertEqual([d.situacao for d in (*ctes, *mdfes)], ["Autorizado", "Autorizado", "Encerrado", "Autorizado"])
		# O que o autorizador já tem fica byte a byte, mesmo com a Nota salva de novo: o save do Frappe limpa o HTML do texto comum.
		self.assertEqual([(d.xml, d.protocolo_xml) for d in (ctes[0], mdfes[0])], [(d.xml, d.protocolo_xml) for d in primeira.documentos])
		self.assertEqual([etree.fromstring(d.xml.encode()).findtext(".//{*}vTPrest") for d in ctes], ["1000.00", "680.00"])  # o peso da balança não divide de novo
		mdfe = etree.fromstring(mdfes[1].xml.encode())
		dfe.validar(mdfe, dfe.MDFE)  # XSD oficial
		self.assertEqual([c.text for c in mdfe.iterfind(".//{*}chCTe")], [d.chave for d in ctes])
		self.assertEqual((mdfe.findtext(".//{*}vContrato"), mdfe.findtext(".//{*}vAdiant")), ("1600.00", "800.00"))
		self.assertTrue(por_referencia.ler(self.referencia)["autorizada"])

	def test_o_que_foi_fechado_e_o_que_ja_saiu_nao_mudam(self):
		nota, _ = self.carregar_nas_duas()
		for mudanca, recusa in (
			(({**self.A, "valor_frete": 1200}, {**self.B, "valor_frete": 400}), "já tem CT-e enviado"), ((self.A, {**self.B, "valor_frete": 400}), "tem de fechar com o valor combinado"),
			((self.A, {**self.B, "distancia_km": 10}), "vêm do frete fechado"),
			(({**self.A, "valor_carga": 1}, self.B), "já tem CT-e enviado"),
		):  # fmt: skip
			with self.assertRaisesRegex(frappe.ValidationError, recusa):
				self.informar(nota, *mudanca)
			frappe.db.rollback()

	def test_a_divisao_do_frete_fechado_nao_muda_na_tela(self):
		nota = self.abrir(self.linha(varias.GOIANIA, varias.CAMPINAS, 1000), self.linha(varias.GOIANIA, varias.UBERLANDIA, 600))
		b = {**self.B, "remetente": varias.VENDEDOR_A, "destinatario": varias.COMPRADOR_MG}
		with self.assertRaisesRegex(frappe.ValidationError, "vêm do frete fechado"):
			self.informar(nota, {**self.A, "valor_frete": 1200, "ajuste_motivo": "Combinamos assim"}, {**b, "valor_frete": 400, "ajuste_motivo": "Combinamos assim"})

	def test_a_estadia_sai_num_complementar_de_cada_cte_da_entrega(self):
		nota, _ = self.carregar_nas_duas()
		self.informar(nota, self.A, self.B)
		original = self.emitir_e_processar(nota)
		chaves = [d.chave for d in original.documentos if d.tipo == "CT-e"]
		nova = por_referencia.complementar(self.referencia, f"{self.referencia}-e", 90, {"1": 60, "2": 30})
		so_do_segundo = por_referencia.complementar(self.referencia, f"{self.referencia}-f", 10, {"2": 10})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama

		for nome, esperado in ((nova, [(chaves[0], "60.00"), (chaves[1], "30.00")]), (so_do_segundo, [(chaves[1], "10.00")])):
			feita = self.emitir_e_processar(nome)
			self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
			raizes = [etree.fromstring(d.xml.encode()) for d in feita.documentos]
			for raiz in raizes:
				dfe.validar(raiz, dfe.CTE)  # XSD oficial
			self.assertEqual([(r.findtext(".//{*}chCTe"), r.findtext(".//{*}vTPrest")) for r in raizes], esperado)
		with self.assertRaisesRegex(frappe.ValidationError, "a viagem já aconteceu"):  # o MDF-e da primeira cidade encerrou na segunda
			self.como(self.eu, self.cancelar_assinado, nota)
		with patch.object(acoes, "_viagem_encerrada", return_value=False), self.assertRaisesRegex(frappe.ValidationError, "Cancele o complementar primeiro"):
			self.como(self.eu, self.cancelar_assinado, nota)

	def test_na_subcontratacao_cada_cte_leva_a_chave_do_cte_da_transportadora_da_mesma_entrega(self):
		linhas = [self.linha(varias.GOIANIA, descarga, frete) for descarga, frete in ((varias.UBERLANDIA, 1000), (varias.CAMPINAS, 500))]
		nota = self.abrir(*linhas, subcontratacao=1, mdfe_transportadora="Não, eu gerencio a viagem")
		uma, outra = (cte_da_transportadora(numero) for numero in (1234, 1235))
		duas = ({**self.A, "destinatario": varias.COMPRADOR_MG}, {**self.B, "remetente": varias.VENDEDOR_A})
		self.assertIn("o CT-e da transportadora", " ".join(self.informar(nota, *duas)["pendencias"]))
		self.assertTrue(por_referencia.informar(self.referencia, ctes={"1": uma}))
		self.assertIn("o CT-e da transportadora", " ".join(self.como(self.eu, emissao.ler, nota)["pendencias"]))
		self.assertTrue(por_referencia.informar(self.referencia, ctes={"1": uma, "2": outra}))
		self.assertFalse(por_referencia.informar(self.referencia, ctes={"1": uma, "2": outra}))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama

		feita = self.emitir_e_processar(nota)

		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		raizes = [etree.fromstring(d.xml.encode()) for d in feita.documentos if d.tipo == "CT-e"]
		self.assertEqual([r.findtext(".//{*}docAnt//{*}chCTe") for r in raizes], [uma, outra])


class TestDoisContratantes(ComReferencia):
	"""Duas empresas contratam a mesma viagem (#117): um CT-e pago por cada uma, e um MDF-e só."""

	OUTRA = varias.VENDEDOR_B  # quem contratou a segunda carga também é quem a envia
	linha, informar = TestPorEntrega.linha, TestPorEntrega.informar

	def contratante(self, documento, nome, **mudancas):
		return {"documento": documento, "nome": nome, "ind_ie_toma": "1", "forma": "PIX", "adiantamento": 0, "prazo": 0, **mudancas}

	def abrir(self, **mudancas):
		return self.criar(**{
			"participantes": [varias.parte("Tomador", TRANSPORTADORA, "QUEM CONTRATOU"), varias.parte("Tomador", self.OUTRA, "OUTRA EMPRESA")],
			"toma": "4", "pagamento_documento": TRANSPORTADORA, "nfes": [], "valor_frete": 1600, "pagamento_adiantamento": 0, "valor_estadia": 0, "percurso": "MG",
			"pagamento_banco": "001", "pagamento_agencia": "1234",
			"entregas": [
				self.linha(varias.GOIANIA, varias.CAMPINAS, 1000, tomador=TRANSPORTADORA, valor_pedagio=60),
				self.linha(varias.ANAPOLIS, varias.CAMPINAS, 600, tomador=self.OUTRA, valor_pedagio=40),
			],
			"contratantes": [
				self.contratante(TRANSPORTADORA, "QUEM CONTRATOU", adiantamento=500, prazo=10),
				self.contratante(self.OUTRA, "OUTRA EMPRESA", forma="Transferência bancária"),
			], **mudancas,
		})  # fmt: skip

	def emitida(self):
		nota = self.abrir()
		self.assertEqual(self.informar(nota, TestPorEntrega.A, TestPorEntrega.B)["pendencias"], [])
		self.emitir_e_processar(nota)
		feita = self.emitir_e_processar(nota)  # a segunda coleta
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		return feita

	def test_o_mdfe_leva_um_grupo_de_contratante_e_um_de_pagamento_para_cada(self):
		feita = self.emitida()
		mdfe = etree.fromstring([d for d in feita.documentos if d.tipo == "MDF-e"][-1].xml.encode())
		dfe.validar(mdfe, dfe.MDFE)  # XSD oficial
		self.assertEqual([c.text for c in mdfe.iterfind(".//{*}infContratante/{*}CNPJ")], [TRANSPORTADORA, self.OUTRA])
		pagos = [
			{t: p.findtext(f"{{*}}{t}") for t in ("CNPJ", "vContrato", "indPag", "vAdiant")} | {
				"partes": [(c.findtext("{*}tpComp"), c.findtext("{*}vComp")) for c in p.iterfind("{*}Comp")],
				"parcelas": [x.text for x in p.iterfind(".//{*}vParcela")], "pix": bool(p.findtext(".//{*}PIX")), "banco": p.findtext(".//{*}codBanco"),
			} for p in mdfe.iterfind(".//{*}infPag")
		]  # fmt: skip
		self.assertEqual(pagos, [
			{"CNPJ": TRANSPORTADORA, "vContrato": "1060.00", "indPag": "1", "vAdiant": "500.00", "partes": [("04", "1000.00"), ("99", "60.00")], "parcelas": ["560.00"], "pix": True, "banco": None},
			{"CNPJ": self.OUTRA, "vContrato": "640.00", "indPag": "0", "vAdiant": None, "partes": [("04", "600.00"), ("99", "40.00")], "parcelas": [], "pix": False, "banco": "001"},
		])  # fmt: skip

	def test_o_cte_de_cada_uma_leva_o_pedagio_dela_e_nada_da_outra(self):
		feita = self.emitida()
		ctes = [d.xml for d in feita.documentos if d.tipo == "CT-e"]
		for xml, partes, total in (ctes[0], ["1000.00", "60.00"], "1060.00"), (ctes[1], ["600.00", "40.00"], "640.00"):
			raiz = etree.fromstring(xml.encode())
			dfe.validar(raiz, dfe.CTE)  # XSD oficial
			self.assertEqual([c.text for c in raiz.iterfind(".//{*}vPrest/{*}Comp/{*}xNome")], ["FRETE", "PEDAGIO"])
			self.assertEqual([c.text for c in raiz.iterfind(".//{*}vPrest/{*}Comp/{*}vComp")], partes)
			self.assertEqual(raiz.findtext(".//{*}vTPrest"), total)
			self.assertEqual(raiz.findtext(".//{*}ICMS//{*}vBC") or total, total)  # o pedágio está na base
		self.assertIn(TRANSPORTADORA, ctes[0])
		self.assertEqual([etree.fromstring(x.encode()).findtext(".//{*}ide//{*}toma") for x in ctes], ["4", "0"])  # a segunda paga e envia
		for segredo in (self.OUTRA, "OUTRA EMPRESA", "600.00", "640.00", varias.NFE_B):
			self.assertNotIn(segredo, ctes[0])
		for segredo in (TRANSPORTADORA, "QUEM CONTRATOU", "1000.00", "1060.00", varias.NFE_A):
			self.assertNotIn(segredo, ctes[1])
		cada = [por_referencia.total(self.referencia, quem)["total"] for quem in (TRANSPORTADORA, self.OUTRA)]
		self.assertEqual(flt(sum(cada), 2), por_referencia.total(self.referencia)["total"])
		self.assertGreaterEqual(cada[1], 640)

	def test_a_tela_nao_troca_quem_paga_nem_apaga_a_outra_contratante(self):
		nota = self.abrir()
		self.informar(nota, TestPorEntrega.A, TestPorEntrega.B, contratantes=[])  # a tela só manda uma delas em participantes
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual([c.documento for c in doc.contratantes], [TRANSPORTADORA, self.OUTRA])
		self.assertEqual({p.documento for p in doc.participantes if p.papel == "Tomador"}, {TRANSPORTADORA, self.OUTRA})
		with self.assertRaisesRegex(frappe.ValidationError, "vêm do frete fechado"):
			self.informar(nota, {**TestPorEntrega.A, "tomador": self.OUTRA}, TestPorEntrega.B)
		frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "vêm do frete fechado"):
			self.informar(nota, {**TestPorEntrega.A, "valor_pedagio": 1}, TestPorEntrega.B)

	def test_quem_contratou_depois_entra_na_mesma_nota(self):
		nota = self.abrir(
			entregas=[self.linha(varias.GOIANIA, varias.CAMPINAS, 1000, tomador=TRANSPORTADORA)], valor_frete=1000,
			contratantes=[self.contratante(TRANSPORTADORA, "QUEM CONTRATOU")], participantes=[varias.parte("Tomador", TRANSPORTADORA, "QUEM CONTRATOU")],
		)  # fmt: skip
		self.informar(nota, TestPorEntrega.A)
		self.assertEqual(self.emitir_e_processar(nota).situacao, "Autorizada")
		por_referencia.acrescentar(
			self.referencia, [self.linha(varias.ANAPOLIS, varias.CAMPINAS, 600, tomador=self.OUTRA)],
			contratantes=[self.contratante(self.OUTRA, "OUTRA EMPRESA", prazo=5)], participantes=[varias.parte("Tomador", self.OUTRA, "OUTRA EMPRESA")],
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual([(c.documento, c.valor, c.vencimento) for c in doc.contratantes], [(TRANSPORTADORA, 1000, None), (self.OUTRA, 600, getdate(dias_uteis(getdate(), 5)))])
		self.assertEqual((doc.valor_frete, doc.pagamento_a_prazo, [p.valor for p in doc.parcelas]), (1600, 1, [600]))

	def test_quem_saiu_da_viagem_leva_as_entregas_que_ainda_nao_foram(self):
		nota = self.abrir(
			entregas=[self.linha(varias.GOIANIA, varias.CAMPINAS, 1000, tomador=TRANSPORTADORA)], valor_frete=1000,
			contratantes=[self.contratante(TRANSPORTADORA, "QUEM CONTRATOU")], participantes=[varias.parte("Tomador", TRANSPORTADORA, "QUEM CONTRATOU")],
		)  # fmt: skip
		self.informar(nota, TestPorEntrega.A)
		antes = self.emitir_e_processar(nota)
		self.assertFalse(por_referencia.retirar(self.referencia, TRANSPORTADORA))  # já saiu: quem emite cancela o documento
		por_referencia.acrescentar(
			self.referencia, [self.linha(varias.ANAPOLIS, varias.CAMPINAS, 600, tomador=self.OUTRA, valor_pedagio=40)],
			contratantes=[self.contratante(self.OUTRA, "OUTRA EMPRESA", prazo=5)], participantes=[varias.parte("Tomador", self.OUTRA, "OUTRA EMPRESA")],
		)  # fmt: skip
		self.assertFalse(por_referencia.retirar(self.referencia, TRANSPORTADORA))
		self.assertTrue(por_referencia.retirar(self.referencia, self.OUTRA))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(([e.tomador for e in doc.entregas], [c.documento for c in doc.contratantes]), ([TRANSPORTADORA], [TRANSPORTADORA]))
		self.assertEqual((doc.situacao, doc.valor_frete, doc.peso, doc.pagamento_a_prazo), ("Autorizada", 1000, antes.peso, 0))
		self.assertEqual([p.nome for p in doc.participantes if p.papel == "Tomador"], ["QUEM CONTRATOU"])
		self.assertTrue(por_referencia.ler(self.referencia)["autorizada"])

	def test_a_estadia_de_uma_sai_num_complementar_pago_so_por_ela(self):
		self.emitida()
		nova = por_referencia.complementar(self.referencia, f"{self.referencia}-e", 90, {"2": 90})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		feita = self.emitir_e_processar(nova)
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		[cte] = feita.documentos
		raiz = etree.fromstring(cte.xml.encode())
		self.assertEqual((raiz.findtext(".//{*}vTPrest"), raiz.findtext(".//{*}ide//{*}toma")), ("90.00", "0"))
		self.assertNotIn("QUEM CONTRATOU", cte.xml + frappe.as_json(feita.as_dict()))
