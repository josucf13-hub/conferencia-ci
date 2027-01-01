"""Os dois ambientes no mesmo site de teste: o certificado de verdade fala com a homologação da SEFAZ (aqui, o servidor
de mentira com TLS mútuo) e o fictício segue no Simulado. Nenhum certificado real: a cadeia só tem o nome de uma do ITI."""

import base64
from unittest.mock import PropertyMock, patch

import frappe
from cryptography.hazmat.primitives.serialization import Encoding
from lxml import etree

from rota.emissor import dacte, emissao, eventos
from rota.emissor.test_autorizadores import Servidor
from rota.emissor.test_emissao import Emissao
from rota.nucleo import adaptadores, certificado
from rota.nucleo.cifra import CifraVault
from rota.nucleo.test_certificado import SENHA
from rota.nucleo.test_cifra_e_revogacao import CHAVE_OCID, KmsFalso
from rota.tests.certificados import CONFIG, cadeia, cadeia_com_nome_do_iti, gerar_a1

SIMULADO, HOMOLOGACAO = "SIMULADO, SEM VALOR FISCAL", "HOMOLOGAÇÃO DA SEFAZ, SEM VALOR FISCAL"


class TestOsDoisNoMesmoSite(Servidor, Emissao):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.do_iti = cadeia_com_nome_do_iti()
		confiadas = "".join(c.public_bytes(Encoding.PEM).decode() for c in cls.do_iti[:2])
		cls.servidor.socket.context.load_verify_locations(cadata=confiadas)

	def setUp(self):
		super().setUp()
		self.apontar_para_o_servidor()
		kms = KmsFalso()
		self.enterContext(patch.object(CifraVault, "cliente", new_callable=PropertyMock, side_effect=lambda: kms))
		self.addCleanup(self.configurar, cnpjs_de_verdade=None, vault_chave_ocid=None, vault_endpoint_cripto=None)
		self.configurar(
			ambiente="Simulado", vault_chave_ocid=CHAVE_OCID, vault_endpoint_cripto="https://cripto-ficticio.example.com"
		)

	def configurar(self, **valores):
		frappe.db.set_single_value(CONFIG, valores)
		frappe.clear_document_cache(CONFIG, CONFIG)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como o Salvar do Desk

	def confiar_nas_tres(self):
		raizes = "".join(c.public_bytes(Encoding.PEM).decode() for c in (cadeia()[0], self.do_iti[0]))
		self.configurar(raizes_icp_brasil=raizes + self.raiz_do_servidor)

	def enviar_de_verdade(self, ator, **mudancas):
		cnpj = self.emitente(ator).cnpj
		pfx = base64.b64encode(gerar_a1(cnpj, SENHA, cpf=ator.cpf, emissao=self.do_iti)).decode()
		self.confiar_nas_tres()
		self.configurar(cnpjs_de_verdade=cnpj)
		self.como(ator, certificado.enviar, pfx, SENHA, aceite_do_teste=True)
		frappe.db.commit()  # nosemgrep
		return cnpj

	def test_o_de_verdade_vai_a_homologacao_e_o_ficticio_segue_no_simulado(self):
		outra = self.tac_cnpj()
		cnpj = self.enviar_de_verdade(self.eu)

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual((nota.situacao, nota.ambiente), ("Autorizada", "Homologação"), nota.motivo_situacao)
		[cte] = self.recebidos("CTeRecepcaoSincV4")
		[mdfe] = self.recebidos("MDFeRecepcaoSinc")
		self.assertEqual((cte["cnpj"], mdfe["cnpj"]), (cnpj, cnpj))  # o certificado do próprio Emitente
		for documento in nota.documentos:
			self.assertEqual(documento.ambiente, "Homologação")
			self.assertEqual(etree.fromstring(documento.xml).findtext(".//{*}ide/{*}tpAmb"), "2")
			self.assertIn(HOMOLOGACAO, dacte.html(nota, documento))
			self.assertFalse(frappe.db.exists("Envio Simulado", {"chave": documento.chave}))
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["marca"], HOMOLOGACAO)

		antes = len(self.servidor.recebidos)
		simulada = self.nova_nota(outra)
		self.emitir(simulada, outra)
		self.como(outra, emissao.processar, simulada)
		simulada = frappe.get_doc("Nota", simulada)
		self.assertEqual((simulada.situacao, simulada.ambiente), ("Autorizada", "Simulado"), simulada.motivo_situacao)
		self.assertEqual(len(self.servidor.recebidos), antes)  # nada do fictício sai do site
		self.assertIn(SIMULADO, dacte.html(simulada, self.documento(simulada, "CT-e")))

	def test_o_evento_segue_o_ambiente_em_que_o_documento_nasceu(self):
		simulada = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(simulada.ambiente, "Simulado")
		self.enviar_de_verdade(self.eu)

		resposta = eventos.anotar_evento(simulada, self.documento(simulada, "MDF-e"), "Encerrar", {})

		self.assertIn(resposta.cstat, eventos.REGISTRADO)
		self.assertEqual(self.servidor.recebidos, [])

		verdade = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(verdade.ambiente, "Homologação", verdade.motivo_situacao)
		eventos.anotar_evento(verdade, self.documento(verdade, "MDF-e"), "Encerrar", {})
		self.assertEqual(len(self.recebidos("MDFeRecepcaoEvento")), 1)

	def test_fora_da_lista_do_teste_o_certificado_ja_guardado_nao_emite(self):
		self.enviar_de_verdade(self.eu)
		self.configurar(cnpjs_de_verdade=None)
		with self.assertRaisesRegex(frappe.ValidationError, "lista do teste"):
			self.como(self.eu, certificado.conferir, self.emitente().name)

	def test_nenhum_caminho_chega_a_producao_fora_dela(self):
		for do_site in ("Simulado", "Homologação"):
			self.configurar(ambiente=do_site)
			for integracao in adaptadores.DO_EMITENTE:
				with self.subTest(do_site, integracao=integracao), self.assertRaisesRegex(frappe.ValidationError, "Produção"):
					adaptadores.adaptador(integracao, "Produção")
			for ambiente in ("Simulado", "Homologação", None):
				self.assertEqual(adaptadores.tp_amb(ambiente), 2)
		self.configurar(ambiente="Simulado")
		for integracao in ("autorizador_cte", "autorizador_mdfe"):
			real = adaptadores.adaptador(integracao, "Homologação")
			self.assertEqual((real.tp_amb, real.campo), (2, "url_homologacao"))

	def test_quem_chama_a_sefaz_sem_dizer_o_ambiente_erra_em_vez_de_receber_resposta_simulada(self):
		with self.assertRaises(TypeError):
			adaptadores.adaptador("autorizador_cte")

	def test_em_producao_o_certificado_ficticio_e_recusado(self):
		self.configurar(ambiente="Produção")
		self.addCleanup(self.configurar, ambiente="Simulado")
		pfx = base64.b64encode(gerar_a1(self.emitente().cnpj, SENHA, cpf=self.eu.cpf)).decode()
		with self.assertRaisesRegex(frappe.ValidationError, "certificado de teste"):
			certificado.ler_a1(pfx, SENHA)
		with self.assertRaisesRegex(frappe.ValidationError, "certificado de teste"):
			certificado.conferir(self.emitente().name)

	def test_regime_normal_e_recusado_no_teste_com_a_sefaz_e_o_simples_nao(self):
		from datetime import datetime

		from rota.emissor import tributos

		emitente = self.emitente()
		self.enviar_de_verdade(self.eu)
		doc = frappe._dict(ambiente="Homologação")
		emitente.regime = "3"
		with self.assertRaisesRegex(frappe.ValidationError, "Simples Nacional ou MEI"):
			tributos._ibscbs(doc, emitente, datetime(2027, 4, 1), 1000)
		emitente.regime = "1"
		self.assertIsNone(tributos._ibscbs(doc, emitente, datetime(2027, 1, 5), 1000))
