"""A ida da Nota ao autorizador quando algo não dá certo: ela nunca fica presa em Emitindo sem hora de tentar de novo, e o
motivo guarda um código que a tela lê no lugar da frase."""

import base64
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from rota.emissor import acoes, dfe, emissao, eventos, rejeicoes, test_eventos, test_nfse
from rota.emissor.autorizadores import SemResposta
from rota.emissor.patches import motivo_da_nota
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_eventos import JUSTIFICATIVA
from rota.emissor.validacao_xml import XMLInvalido
from rota.nucleo import adaptadores, certificado, formatos
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.tests.certificados import gerar_a1

FORA_DO_LEIAUTE = XMLInvalido("cte_v4.00.xsd", [
	"linha 1: Element '{http://www.portalfiscal.inf.br/cte}xNome': [facet 'maxLength'] The value 'FULANO DE TAL' has a length of '61'."
])  # fmt: skip


class TestEnvio(Emissao):
	autorizada, pedir = test_eventos.TestEventos.autorizada, test_eventos.TestEventos.pedir
	regime_normal = test_nfse.TestNFSe.regime_normal

	def setUp(self):
		super().setUp()
		for integracao in ("autorizador_cte", "autorizador_mdfe", "emissor_nacional"):
			self.addCleanup(adaptadores.escolher_resposta, integracao, adaptadores.simulador(integracao).respostas[0])

	def responder(self, integracao, resposta):
		adaptadores.escolher_resposta(integracao, resposta)
		frappe.db.commit()  # nosemgrep

	def motivo(self, nota):
		return nota.situacao, nota.motivo_codigo, nota.motivo_cstat

	def test_xml_fora_do_leiaute_devolve_a_nota_e_o_log_diz_o_campo_sem_o_valor(self):
		with patch.object(dfe, "validar_xml", side_effect=FORA_DO_LEIAUTE):
			nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(self.motivo(nota), ("Pronta para emitir", "Não saiu", None))
		self.assertNotIn("linha 1", nota.motivo_situacao)
		log = frappe.get_last_doc("Error Log", {"method": ["like", f"%{nota.name}%"]})
		self.assertIn("xNome (maxLength)", log.error)
		self.assertNotIn("FULANO", log.error)
		self.assertEqual(self.emitir_e_processar(nota.name).situacao, "Autorizada")

	def test_evento_fora_do_leiaute_devolve_a_nota_a_situacao_de_antes(self):
		nota = self.autorizada()
		with patch.object(eventos, "validar_xml", side_effect=FORA_DO_LEIAUTE):
			nota = self.pedir(nota, "Encerrar")
		self.assertEqual(self.motivo(nota), ("Autorizada", "Não saiu", None))
		self.assertNotIn("linha 1", nota.motivo_situacao)

	def test_a_aliquota_do_iss_sem_resposta_marca_a_hora_de_tentar_de_novo(self):
		self.regime_normal()
		with patch.object(type(adaptadores.adaptador("emissor_nacional", "Simulado")), "aliquota", side_effect=SemResposta("5208707")):
			nota = self.emitir_e_processar(self.nova_nota(**test_nfse.na_cidade()))

		self.assertEqual(self.motivo(nota), ("Emitindo", "Sem resposta", None))
		self.assertGreater(nota.reenviar_em, now_datetime())
		self.como(self.eu, emissao.processar, nota.name)
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "situacao"), "Autorizada")

	def test_trocar_de_cnpj_nao_apaga_a_chave_da_nota_que_espera_a_sefaz(self):
		"""Sem a chave, a consulta não sai, e a Nota ficaria em Emitindo para sempre."""
		self.responder("autorizador_cte", rejeicoes.FORA_DO_AR)
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(self.motivo(nota), ("Emitindo", "Sem resposta", None))
		self.responder("autorizador_cte", "Autorizar")
		pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, cpf=self.eu.cpf)).decode()

		resposta = self.como(self.eu, certificado.enviar, pfx, SENHA)

		self.assertIn(formatos.documento(frappe.db.get_value("Emitente", nota.emitente, "cnpj")), resposta["aviso"])
		self.como(self.eu, emissao.processar, nota.name)
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "situacao"), "Autorizada")

	def test_nota_recusada_que_muda_de_cnpj_sai_com_outro_numero_pelo_cnpj_novo(self):
		"""Com o documento antigo, a resposta se buscaria com o certificado do CNPJ de antes, já apagado: Emitindo para sempre."""
		self.responder("autorizador_cte", "Rejeição 746")
		nota = self.emitir_e_processar(self.nova_nota())
		antigo = nota.documentos[0]
		self.responder("autorizador_cte", "Autorizar")
		cnpj = gerar_cnpj()
		self.como(self.eu, certificado.enviar, base64.b64encode(gerar_a1(cnpj, SENHA, cpf=self.eu.cpf)).decode(), SENHA)
		self.como(
			self.eu, certificado.salvar_emitente, regime="1", inscricao_estadual="101234562", logradouro="Rua Fictícia",
			numero="10", bairro="Centro", codigo_municipio="5208707", municipio="Goiânia", uf="GO", cep="74000000",
		)  # fmt: skip

		nota = self.emitir_e_processar(nota.name)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		novo = nota.autorizados("CT-e")[0]
		self.assertEqual((novo.emitente, novo.chave[6:20]), (nota.emitente, cnpj))
		self.assertNotEqual(novo.name, antigo.name)
		self.assertNotIn(antigo.name, [d["name"] for d in self.como(self.eu, emissao.ler, nota.name)["documentos"]])  # a tela não mostra a recusa velha

	def test_cada_motivo_tem_o_seu_codigo(self):
		self.responder("autorizador_cte", "Rejeição 746")
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(self.motivo(nota), ("Rejeitada", "Recusado", "746"))

		self.responder("autorizador_cte", rejeicoes.FORA_DO_AR)
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(self.motivo(nota), ("Emitindo", "Sem resposta", None))

		self.responder("autorizador_cte", "Autorizar")
		self.como(self.eu, emissao.processar, nota.name)
		nota.reload()
		self.assertEqual(self.motivo(nota), ("Autorizada", None, None))

		self.encerrada(nota.name)
		sem_seguro = self.emitir_e_processar(self.nova_nota(averbacao=None))
		self.assertEqual(self.motivo(sem_seguro), ("Só CT-e autorizado", "Falta a averbação", None))

	def test_a_nota_de_antes_ganha_o_codigo_pela_frase(self):
		nota = self.emitir_e_processar(self.nova_nota())
		frase = emissao.NAO_RESPONDEU.format("do CT-e")
		for motivo, esperado in (
			("746: Escolha quem paga o frete.", ("Recusado", "746")),
			("MDF-e da descarga em MG: 611: Há um MDF-e aberto.", ("Recusado", "611")),
			("E0718: Falta a procuração.", ("Recusado", "E0718")),
			("135: Evento registrado e vinculado", ("Registrado", "135")),
			("e101101: Cancelamento de NFS-e registrado", ("Registrado", "e101101")),
			(frase, ("Sem resposta", None)),
			(emissao.ESPERANDO_AVERBACAO, (None, None)),
		):
			with self.subTest(motivo=motivo[:30]):
				frappe.db.set_value("Nota", nota.name, {"motivo_situacao": motivo, "motivo_codigo": None, "motivo_cstat": None})
				motivo_da_nota.execute()
				self.assertEqual(frappe.db.get_value("Nota", nota.name, ["motivo_codigo", "motivo_cstat"]), esperado)

	def test_mdfe_cancelado_e_cte_nao_a_frase_vem_do_servidor_e_o_motivo_e_so_o_da_recusa(self):
		nota = self.autorizada()
		self.responder("autorizador_cte", "Recusar o evento")
		nota = self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA)
		self.assertEqual(self.motivo(nota), ("Só CT-e autorizado", "Recusado", "220"))
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["mdfe_cancelado"], acoes.MDFE_CANCELADO)
		self.assertNotIn(acoes.MDFE_CANCELADO, nota.motivo_situacao)
