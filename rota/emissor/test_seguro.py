"""Seguro da carga, averbação e vale-pedágio (#85), no Simulado: MariaDB de verdade, XML nos XSD oficiais,
assinatura com o A1 fictício e o mesmo simulador do autorizador do ambiente Simulado.
"""

import frappe
from lxml import etree

from rota.emissor import dfe, emissao
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_varias_coletas import duas_cidades_de_mg
from rota.nucleo import adaptadores, cadastro

NS = {"m": dfe.NS_MDFE}
VALE_PEDAGIO = {
	"vale_pedagio_fornecedor": "11222333000181", "vale_pedagio_comprovante": "12345678901234567890",
	"vale_pedagio_valor": 85.4, "vale_pedagio_pagador": "33444555000181", "vale_pedagio_categoria": "06",
}  # fmt: skip


class TestSeguro(Emissao):
	def completar(self, nota, averbacao):
		def assinado():
			from rota.nucleo import aparelho

			desafio = aparelho.desafio()["desafio"]
			return emissao._completar_averbacao(nota, averbacao, self.eu.navegador.assinar(desafio, "Emitir", nota))

		return self.como(self.eu, assinado)

	def test_com_outra_viagem_aberta_na_mesma_placa_a_averbacao_nao_manda_o_mdfe(self):
		"""O CT-e saiu sem a averbação e, antes dela, outra viagem abriu com a mesma placa: a SEFAZ recusaria o MDF-e (F85, 611)."""
		parada = self.emitir_e_processar(self.nova_nota(averbacao=""))
		self.assertEqual(parada.situacao, "Só CT-e autorizado")
		aberta = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(aberta.situacao, "Autorizada", aberta.motivo_situacao)
		self.assertIn("encerrar a viagem de", str(self.como(self.eu, emissao.ler, parada.name)["pendencias"]))  # a tela não oferece o MDF-e
		with self.assertRaisesRegex(frappe.ValidationError, "encerrar a viagem de"):
			self.completar(parada.name, "AVERB-DEPOIS")
		frappe.db.rollback()
		self.encerrada(aberta.name)
		self.assertEqual(self.como(self.eu, emissao.ler, parada.name)["pendencias"], [])
		self.completar(parada.name, "AVERB-DEPOIS")
		self.como(self.eu, emissao.processar, parada.name)
		self.assertEqual(parada.reload().situacao, "Autorizada", parada.motivo_situacao)

	def test_duas_notas_na_fila_com_a_mesma_placa_so_uma_manda_o_mdfe(self):
		"""As duas passaram pelo Emitir antes de qualquer MDF-e sair: quem confere de novo é o worker."""
		notas = [self.nova_nota(), self.nova_nota()]
		for nota in notas:
			self.emitir(nota)
		for nota in notas:
			self.como(self.eu, emissao.processar, nota)
		primeira, segunda = (frappe.get_doc("Nota", nota) for nota in notas)
		self.assertEqual((primeira.situacao, segunda.situacao), ("Autorizada", "Só CT-e autorizado"))
		self.assertIn("ainda não pode sair. Falta encerrar a viagem de", segunda.motivo_situacao)
		self.assertEqual([d.tipo for d in segunda.documentos], ["CT-e"])  # nada foi à SEFAZ

	def mdfe(self, nota):
		raiz = etree.fromstring(self.documento(nota, "MDF-e").xml.encode())
		dfe.validar(raiz, dfe.MDFE)  # XSD oficial do MDF-e e do modal rodoviário
		return raiz

	def test_sem_averbacao_sai_so_o_cte_e_o_mdfe_sai_quando_o_numero_entra(self):
		nota = self.emitir_e_processar(self.nova_nota(averbacao=None))

		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertIn("averbação", nota.motivo_situacao)
		self.assertIn("ainda não pode sair", nota.motivo_situacao)
		self.assertEqual([(d.tipo, d.situacao) for d in nota.documentos], [("CT-e", "Autorizado")])  # MDF-e sem número
		cte = self.documento(nota, "CT-e")

		# O XML do CT-e para mandar à seguradora.
		self.como(self.eu, emissao.baixar, nota.name, "CT-e", "xml")
		self.assertIn(cte.chave, frappe.safe_decode(frappe.local.response.filecontent))
		self.assertTrue(frappe.local.response.filename.endswith(".xml"))

		with self.assertRaisesRegex(frappe.ValidationError, "averbação"):
			self.completar(nota.name, "  ")
		self.assertEqual(self.completar(nota.name, "AVERB789")["situacao"], "Emitindo")
		self.como(self.eu, emissao.processar, nota.name)
		nota = frappe.get_doc("Nota", nota.name)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.mdfe(nota).xpath("//m:seg/m:nAver/text()", namespaces=NS), ["AVERB789"])
		self.assertEqual(frappe.db.get_value("Envio Simulado", cte.chave, "envios"), 1)  # o CT-e não é reenviado
		guardado = self.documento(nota, "CT-e")  # completar a averbação salva a Nota, e o CT-e autorizado fica como veio
		self.assertEqual((guardado.xml, guardado.protocolo_xml), (cte.xml, cte.protocolo_xml))

	def test_com_dois_cte_a_seguradora_da_um_numero_para_cada_e_os_dois_vao_no_mdfe(self):
		"""XSD do MDF-e: seg/nAver de 0 a n, cada um com até 40."""
		nota = self.emitir_e_processar(self.nova_nota(**duas_cidades_de_mg(averbacao=None)))
		self.assertEqual([(d.tipo, d.situacao) for d in nota.documentos], [("CT-e", "Autorizado")] * 2)
		self.completar(nota.name, "AVERB-UM \n\nAVERB-DOIS")
		self.como(self.eu, emissao.processar, nota.name)

		self.assertEqual(self.mdfe(frappe.get_doc("Nota", nota.name)).xpath("//m:seg/m:nAver/text()", namespaces=NS), ["AVERB-UM", "AVERB-DOIS"])
		lida = self.como(self.eu, emissao.ler, self.nova_nota(averbacao="A" * 40 + "\n" + "B" * 41))
		self.assertIn("40 na averbação", " ".join(lida["pendencias"]))

	def test_rejeicao_698_explica_e_aponta_o_seguro_e_so_o_seguro_muda_depois_do_cte(self):
		adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 698")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertIn("698", nota.motivo_situacao)
		self.assertIn("Seguro da carga", nota.motivo_situacao)  # aponta a placa e os campos
		self.assertIn("apólice", nota.motivo_situacao)

		# Com o CT-e autorizado, só o que vai apenas no MDF-e muda (seguro e vale-pedágio).
		self.como(self.eu, emissao.salvar, nota=nota.name, produto="Milho", apolice="APOL999")
		self.assertEqual(frappe.db.get_value("Nota", nota.name, ["produto", "apolice"]), ("Soja em grãos", "APOL999"))

		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.mdfe(nota).xpath("//m:seg/m:nApol/text()", namespaces=NS), ["APOL999"])

	def test_rejeicao_699_explica_os_dados_incompletos_do_seguro(self):
		adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 699")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertIn("699", nota.motivo_situacao)
		for campo in ("seguradora", "CNPJ", "apólice", "averbação"):
			self.assertIn(campo, nota.motivo_situacao)

	def test_vale_pedagio_informado_vai_no_mdfe(self):
		nota = self.emitir_e_processar(self.nova_nota(**VALE_PEDAGIO))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		raiz = self.mdfe(nota)
		disp = "//m:infANTT/m:valePed/m:disp"
		self.assertEqual(raiz.xpath(f"{disp}/m:CNPJForn/text()", namespaces=NS), ["11222333000181"])
		self.assertEqual(raiz.xpath(f"{disp}/m:CNPJPg/text()", namespaces=NS), ["33444555000181"])
		self.assertEqual(raiz.xpath(f"{disp}/m:nCompra/text()", namespaces=NS), ["12345678901234567890"])
		self.assertEqual(raiz.xpath(f"{disp}/m:vValePed/text()", namespaces=NS), ["85.40"])
		self.assertEqual(raiz.xpath("//m:valePed/m:categCombVeic/text()", namespaces=NS), ["06"])

	def test_vale_pedagio_incompleto_o_app_pede_antes_de_enviar(self):
		casos = (
			({"vale_pedagio_categoria": None}, "categoria"),  # F95
			({"vale_pedagio_fornecedor": "11222333000180"}, "fornecedora"),  # F96: dígito errado
			({"vale_pedagio_pagador": "12345678900"}, "pagou"),  # F98: CPF inválido
		)
		for mudanca, texto in casos:
			with self.subTest(texto):
				lida = self.como(self.eu, emissao.ler, self.nova_nota(**{**VALE_PEDAGIO, **mudanca}))
				self.assertEqual(lida["situacao"], "Rascunho")
				self.assertIn(texto, " ".join(lida["pendencias"]))
		sem = self.como(self.eu, emissao.ler, self.nova_nota())  # sem vale-pedágio não falta nada
		self.assertEqual(sem["pendencias"], [])

	def test_apolice_guardada_em_documentos_entra_em_cada_nota_do_seguro_proprio(self):
		cadastro_ = self.como(
			self.eu, cadastro.salvar_apolice,
			seguradora="SEGURADORA DO TAC", seguradora_cnpj="55.666.777/0001-81", apolice="APOL-TAC",
		)  # fmt: skip
		self.assertEqual(cadastro_["apolice"]["seguradora_cnpj"], "55666777000181")
		sem_apolice = {"seguradora": None, "seguradora_cnpj": None, "apolice": None}

		propria = frappe.get_doc("Nota", self.nova_nota(seguro_responsavel="1", **sem_apolice))
		self.assertEqual((propria.seguradora, propria.apolice), ("SEGURADORA DO TAC", "APOL-TAC"))

		# Seguro de quem contratou: a apólice é a dele, o app não põe a do TAC.
		lida = self.como(self.eu, emissao.ler, self.nova_nota(seguro_responsavel="2", **sem_apolice))
		self.assertIsNone(lida["apolice"])
		self.assertIn("seguro", " ".join(lida["pendencias"]))

		with self.assertRaisesRegex(frappe.ValidationError, "CNPJ da seguradora"):
			self.como(self.eu, cadastro.salvar_apolice, seguradora="X", seguradora_cnpj="5566677700015", apolice="A")
		self.assertIsNone(self.como(self.eu, cadastro.remover_apolice)["apolice"])
