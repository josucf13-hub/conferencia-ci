"""O MDF-e novo na mesma Nota (mudança 13 da spec #91, #110), pela referência e pelos toques do Emitente, com o autorizador simulado."""

import frappe
from lxml import etree

from rota.emissor import dfe, emissao, por_referencia, rejeicoes, test_eventos, test_varias_coletas as varias
from rota.emissor.situacao import Codigo
from rota.emissor.test_por_referencia import ComReferencia
from rota.nucleo import adaptadores, cadastro

NS = {"m": dfe.MDFE["ns"]}
ONDE_PAROU = {"uf": "GO", "cod_mun": "5205109"}  # Catalão, entre Goiânia e Uberlândia
MARIA = {"condutor_nome": "MARIA", "condutor_cpf": "52998224725"}


class ComMdfeNovo(ComReferencia):
	pedir = test_eventos.TestEventos.pedir

	def setUp(self):
		super().setUp()
		# Só o Frete pede o MDF-e novo, e só com ele ligado o Caminhoneiro tem um segundo caminhão para trocar.
		antes = frappe.db.get_single_value(adaptadores.CONFIG, "frete_ligado")
		self.frete(1)
		self.addCleanup(self.frete, antes)

	def frete(self, ligado):
		frappe.db.set_single_value(adaptadores.CONFIG, "frete_ligado", ligado)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def refazer(self, **campos):
		nota = por_referencia.refazer_mdfe(self.referencia, **campos)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		return frappe.get_doc("Nota", nota)

	def sefaz(self, resposta):
		adaptadores.escolher_resposta("autorizador_mdfe", resposta)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		if resposta != "Autorizar":
			self.addCleanup(self.sefaz, "Autorizar")

	def outro_caminhao(self, placa="NOV1A23"):
		self.como(
			self.eu, cadastro.salvar_veiculo, tipo="Tração", placa=placa, tara=9000, cap_kg=32000, tp_rod="01", tp_car="02", eixos=3, uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return frappe.db.get_value("Veiculo", {"placa": placa, "caminhoneiro": self.caminhoneiro})

	def na_estrada(self, **mudancas):
		"""A Nota com o CT-e e o MDF-e autorizados e a viagem iniciada."""
		nota = self.criar(**mudancas)
		self.assertEqual(self.emitir_e_processar(nota).situacao, "Autorizada")
		self.assertTrue(por_referencia.iniciar_viagem(self.referencia))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return nota

	def parada(self, **mudancas):
		"""O caminhão parou em Catalão, e o Emitente encerrou o MDF-e ali."""
		nota = self.na_estrada(**mudancas)
		self.pedir(nota, "Encerrar", local=ONDE_PAROU)
		return nota

	def mdfes(self, nota):
		return [d for d in nota.documentos if d.tipo == "MDF-e"]

	def ler_xml(self, documento):
		raiz = etree.fromstring(documento.xml.encode())
		dfe.validar(raiz, dfe.MDFE)  # XSD oficial
		return lambda caminho: [x.text for x in raiz.findall(f".//m:{caminho}", NS)]


class TestMdfeNovo(ComMdfeNovo):
	def test_com_o_anterior_encerrado_sai_outro_com_o_caminhao_novo_e_o_cte_nao_muda(self):
		nome, novo, reboque = self.parada(), self.outro_caminhao(), self.com_reboque()
		antes = frappe.get_doc("Nota", nome)
		cte = self.documento(antes, "CT-e").as_dict()
		nota = self.refazer(veiculo=novo, reboques=[{"reboque": reboque}], ciot="210987654321", ciot_documento=antes.ciot_documento, **MARIA)
		self.assertEqual((nota.situacao, por_referencia.ler(self.referencia)["autorizada"]), ("Só CT-e autorizado", False))
		self.assertEqual((nota.motivo_codigo, nota.motivo_cstat), (Codigo.NAO_SAIU, None))  # o aviso é do app: a SEFAZ não recusou nada

		nota = self.emitir_e_processar(nome)

		self.assertEqual((nota.situacao, por_referencia.ler(self.referencia)["autorizada"]), ("Autorizada", True), nota.motivo_situacao)
		velho, mdfe = self.mdfes(nota)
		self.assertEqual((velho.situacao, mdfe.situacao, mdfe.numero), ("Encerrado", "Autorizado", velho.numero + 1))
		self.assertNotEqual(velho.chave, mdfe.chave)
		self.assertEqual({c: self.documento(nota, "CT-e").get(c) for c in ("chave", "xml", "situacao", "protocolo")}, {c: cte[c] for c in ("chave", "xml", "situacao", "protocolo")})
		x = self.ler_xml(mdfe)
		self.assertEqual((x("placa"), x("condutor/m:CPF"), x("infCIOT/m:CIOT")), (["NOV1A23", "RBQ1A11"], ["52998224725"], ["210987654321"]))
		self.assertEqual((x("infCTe/m:chCTe"), x("cMunDescarga"), x("dVenc")), ([cte.chave], [antes.destino_cod_mun], self.ler_xml(velho)("dVenc")))

	def test_o_municipio_de_descarga_e_o_percurso_novos_vao_no_mdfe_e_nao_no_cte(self):
		nome = self.parada()
		nota = self.refazer(descargas={"": {"cod_mun": "3509502", "municipio": "Campinas", "uf": "SP", "cep": "13010000"}}, percurso="MG")
		self.assertEqual(nota.pendencias(), [])
		nota = self.emitir_e_processar(nome)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		x = self.ler_xml(self.mdfes(nota)[1])
		self.assertEqual((x("UFFim"), x("UFPer"), x("cMunDescarga"), x("infLocalDescarrega/m:CEP")), (["SP"], ["MG"], ["3509502"], ["13010000"]))
		self.assertEqual(nota.destino_uf, "MG")
		self.pedir(nome, "Encerrar")  # o "Descarreguei" encerra na descarga nova
		self.assertEqual(etree.fromstring(frappe.get_doc("Nota", nome).eventos[-1].xml.encode()).findtext(".//{*}cMun"), "3509502")
		self.assertIsNone(por_referencia.soltar(self.referencia)["parou_em"])

	def test_o_percurso_novo_sem_divisa_e_recusado_na_emissao(self):
		nome = self.parada()
		self.refazer(percurso="AM")
		with self.assertRaisesRegex(frappe.ValidationError, "não faz divisa"):
			self.emitir(nome)

	def test_leva_so_os_cte_ainda_nao_entregues(self):
		nome = self.parada(**varias.duas_danfe_para_mg())
		nota = self.refazer(entregues=["1"])
		nota = self.emitir_e_processar(nome)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		velho, novo = self.mdfes(nota)
		cte = [d.chave for d in nota.documentos if d.tipo == "CT-e"]
		self.assertEqual((self.ler_xml(velho)("infCTe/m:chCTe"), self.ler_xml(novo)("infCTe/m:chCTe")), (cte, cte[1:]))
		self.assertEqual(self.ler_xml(novo)("qCTe"), ["1"])
		self.pedir(nome, "Encerrar", local=ONDE_PAROU)
		with self.assertRaisesRegex(frappe.ValidationError, "Todas as entregas"):
			por_referencia.refazer_mdfe(self.referencia, entregues=["1", "2"])

	def test_sem_encerrar_o_anterior_ou_com_a_nota_na_sefaz_nao_refaz(self):
		nome = self.na_estrada()
		for situacao, texto in (("Autorizada", "Encerre"), ("Emitindo", "Encerre")):
			frappe.db.set_value("Nota", nome, "situacao", situacao)
			with self.subTest(situacao), self.assertRaisesRegex(frappe.ValidationError, texto):
				por_referencia.refazer_mdfe(self.referencia, veiculo=self.veiculo)
		self.assertIsNone(por_referencia.refazer_mdfe("outra/1"))

	def test_sem_vale_pedagio_o_mdfe_novo_tambem_se_pede(self):
		self.parada()
		nota = self.refazer(**dict.fromkeys(("vale_pedagio_fornecedor", "vale_pedagio_comprovante", "vale_pedagio_valor", "vale_pedagio_pagador", "vale_pedagio_categoria")))
		self.assertEqual((nota.situacao, nota.vale_pedagio_valor, nota.vale_pedagio_comprovante), ("Só CT-e autorizado", 0, None))

	def test_o_veiculo_tem_de_ser_de_quem_emite(self):
		self.parada()
		outro = frappe.db.get_value("Caminhoneiro", {"cpf": self.tac_cnpj().cpf})
		de_outro = frappe.db.get_value("Veiculo", {"tipo": "Tração", "caminhoneiro": outro})
		with self.assertRaisesRegex(frappe.ValidationError, "do seu cadastro"):
			por_referencia.refazer_mdfe(self.referencia, veiculo=de_outro)

	def test_pedir_de_novo_nao_duplica_e_a_rejeicao_repete_o_numero(self):
		nome, novo = self.parada(), self.outro_caminhao()
		self.refazer(veiculo=novo)
		self.refazer(veiculo=novo)
		self.sefaz("Rejeição 611")
		nota = self.emitir_e_processar(nome)
		self.assertEqual((nota.situacao, [d.situacao for d in self.mdfes(nota)]), ("Só CT-e autorizado", ["Encerrado", "Rejeitado"]))
		self.refazer(veiculo=self.outro_caminhao("NOV2B34"))
		nota = self.emitir_e_processar(nome)
		velho, mdfe = self.mdfes(nota)
		self.assertEqual((nota.situacao, mdfe.situacao, mdfe.numero, self.ler_xml(mdfe)("placa")), ("Autorizada", "Autorizado", velho.numero + 1, ["NOV2B34"]))

	def test_com_a_sefaz_muda_consulta_e_nao_emite_um_terceiro(self):
		nome, novo = self.parada(), self.outro_caminhao()
		self.refazer(veiculo=novo)
		self.sefaz(rejeicoes.FORA_DO_AR)
		nota = self.emitir_e_processar(nome)
		self.assertEqual((nota.situacao, [d.situacao for d in self.mdfes(nota)]), ("Emitindo", ["Encerrado", "Enviado"]))
		chave = self.mdfes(nota)[1].chave
		self.sefaz("Autorizar")
		self.como(self.eu, emissao.processar, nome)  # reenviar_pendentes, um minuto depois
		nota = frappe.get_doc("Nota", nome)
		self.assertEqual((nota.situacao, [d.chave for d in self.mdfes(nota)][1:]), ("Autorizada", [chave]))

	def test_troca_duas_vezes_e_cada_mdfe_tem_o_seu_numero(self):
		nome = self.parada()
		for placa in ("NOV1A23", "NOV2B34"):
			self.refazer(veiculo=self.outro_caminhao(placa))
			nota = self.emitir_e_processar(nome)
			self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
			nota = self.pedir(nome, "Encerrar", local=ONDE_PAROU)
		primeiro = self.mdfes(nota)[0].numero
		self.assertEqual([(d.numero, d.situacao) for d in self.mdfes(nota)], [(primeiro + i, "Encerrado") for i in range(3)])
		self.assertEqual(nota.situacao, "Encerrada")

	def test_o_cliente_nao_pede_pela_tela(self):
		nome = self.parada()
		with self.assertRaises(frappe.ValidationError):
			self.emitir(nome)
