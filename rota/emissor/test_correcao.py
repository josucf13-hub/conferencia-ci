"""Corrigir o CT-e já autorizado: o complementar e o substituto, do pedido ao XML no XSD oficial, no Simulado."""

from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import format_date, now_datetime
from lxml import etree

from rota.emissor import acoes, autorizadores, correcao, dacte, emissao, notas, test_eventos
from rota.emissor.test_emissao import Emissao, endereco, nota_completa
from rota.nucleo import adaptadores


class TestCorrecao(Emissao):
	autorizada = test_eventos.TestEventos.autorizada

	def corrigir(self, nota, motivo, **dados):
		"""Prepara, emite e devolve a Nota da correção."""
		nome = self.preparar(nota, motivo, **dados)
		return self.emitir_e_processar(nome)

	def preparar(self, nota, motivo, **dados):
		nome = self.pela_fila(self.eu, correcao.preparar, nota, motivo, **dados)
		frappe.db.commit()  # nosemgrep
		return nome

	def quadro(self, nota):
		return self.como(self.eu, emissao.ler, nota)["correcao"][0]

	def raiz(self, nota):
		return etree.fromstring(self.documento(nota, "CT-e").xml.encode())

	def da_autorizacao(self, nota, dias):
		"""O CT-e da Nota como se tivesse saído há `dias`."""
		frappe.db.set_value("Documento da Nota", {"parent": nota, "tipo": "CT-e"}, "autorizado_em", now_datetime() - timedelta(days=dias))
		frappe.db.commit()  # nosemgrep

	def test_cobrou_a_menos_sai_o_complementar_so_da_diferenca_sem_mdfe_nem_ciot(self):
		nota = self.autorizada()
		original = self.documento(frappe.get_doc("Nota", nota), "CT-e")

		nova = self.corrigir(nota, "valor_a_menos", valor=1800)

		self.assertEqual((nova.situacao, [d.tipo for d in nova.documentos]), ("Autorizada", ["CT-e"]), nova.motivo_situacao)
		raiz = self.raiz(nova)
		self.assertEqual([raiz.findtext(f".//{{*}}{c}") for c in ("tpCTe", "tpServ", "vTPrest")], ["1", "0", "300.00"])
		self.assertEqual(raiz.findtext(".//{*}infCteComp/{*}chCTe"), original.chave)
		self.assertIsNone(raiz.find(".//{*}infCTeNorm"))
		self.assertIn("CT-e complementado", dacte.html(nova, self.documento(nova, "CT-e")))
		# O segundo complementar parte do valor já corrigido, e a original não cancela com ele de pé nem aceita substituto.
		quadro = self.quadro(nota)
		self.assertEqual((quadro["valor"], quadro["feitas"]), (1800, [{"nota": nova.name, "tipo": "Complementar"}]))
		self.assertIn("complementar", quadro["sem_substituto"])
		self.assertEqual(acoes.cancelar(frappe.get_doc("Nota", nota))["motivo"], acoes.COM_COMPLEMENTAR)
		self.assertEqual(self.como(self.eu, notas.listar)["valor_autorizado"], 1800)

	def test_cobrou_a_mais_sai_o_substituto_com_a_frase_da_lei_e_o_errado_nao_recebe_mais_nada(self):
		nota = self.autorizada()
		original = self.documento(frappe.get_doc("Nota", nota), "CT-e")

		nova = self.corrigir(nota, "valor_a_mais", valor="1200")

		self.assertEqual((nova.situacao, [d.tipo for d in nova.documentos]), ("Autorizada", ["CT-e"]), nova.motivo_situacao)
		raiz = self.raiz(nova)
		self.assertEqual([raiz.findtext(f".//{{*}}{c}") for c in ("tpCTe", "vTPrest", "chCte", "indAlteraToma")], ["3", "1200.00", original.chave, None])
		self.assertEqual(
			raiz.findtext(".//{*}compl/{*}xObs"),
			f"Este documento substitui o CT-e {original.numero} de {format_date(original.emissao, 'dd/MM/yyyy')} em virtude de valor do frete informado a maior.",
		)
		self.assertEqual([x.text for x in raiz.findall(".//{*}infNFe/{*}chave")], [n.chave for n in frappe.get_doc("Nota", nota).nfes])
		self.assertEqual(self.como(self.eu, notas.listar)["valor_autorizado"], 1200)
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(acoes.cancelar(doc)["motivo"], acoes.COM_SUBSTITUTO)
		self.assertEqual(acoes.cancelar(nova)["motivo"], acoes.SUBSTITUTO_NAO_CANCELA)
		self.assertNotIn("Carta de correção", acoes.da_nota(doc))
		self.assertIn("Encerrar", acoes.da_nota(doc))  # o MDF-e da viagem segue sendo o da original
		self.assertNotIn(acoes.INSUCESSO, acoes.da_nota(nova))
		with self.assertRaisesRegex(frappe.ValidationError, "já foi substituído"):
			self.preparar(nota, "valor_a_mais", valor=1000)
		self.assertIsNone(self.quadro(nova.name)["sem_substituto"])  # o substituto também pode ser substituído (regra G085)

	def test_sem_o_desacordo_de_quem_paga_nada_e_criado(self):
		nota = self.autorizada()
		adaptadores.escolher_resposta("autorizador_cte", autorizadores.SEM_DESACORDO)
		with self.assertRaisesRegex(frappe.ValidationError, "ainda não tem o desacordo"):
			self.preparar(nota, "valor_a_mais", valor=1200)
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("Nota", {"so_estadia": 1, "emitente": frappe.db.get_value("Nota", nota, "emitente")}))

	def test_o_desacordo_vale_na_consulta_enquanto_nao_foi_cancelado(self):
		def evento(tipo, cstat="135"):
			return f"<procEventoCTe versao='4.00'><eventoCTe/><retEventoCTe><infEvento><cStat>{cstat}</cStat><tpEvento>{tipo}</tpEvento></infEvento></retEventoCTe></procEventoCTe>"

		for eventos, vale in (
			([], False), (["610110"], True), (["610110", "610111"], False), (["610110", "610111", "610110"], True), (["110110"], False),
		):  # fmt: skip
			ret = etree.fromstring(f"<retConsSitCTe xmlns='http://www.portalfiscal.inf.br/cte'>{''.join(evento(x) for x in eventos)}</retConsSitCTe>")
			with self.subTest(eventos):
				self.assertEqual(autorizadores.desacordo_vale(ret), vale)

	def test_trocar_quem_paga_so_para_parte_do_mesmo_estado(self):
		nota = self.autorizada()
		self.assertEqual(self.quadro(nota)["pagadores"], {})  # Goiás paga e o destinatário é de Minas
		with self.assertRaisesRegex(frappe.ValidationError, "mesmo estado"):
			self.preparar(nota, "quem_paga", toma="3")
		frappe.db.rollback()

		dados = nota_completa()
		dados["participantes"][1].update({**endereco(), "ie": ""})
		dados.update({"destino_cod_mun": "5201108", "destino_municipio": "Anápolis", "destino_uf": "GO"})
		dentro = self.emitir_e_processar(self.nova_nota(**dados))
		self.assertEqual(dentro.situacao, "Autorizada", dentro.motivo_situacao)
		self.assertEqual(self.quadro(dentro.name)["pagadores"], {"3": "DESTINATARIO FICTICIO"})
		raiz = self.raiz(self.corrigir(dentro.name, "quem_paga", toma="3"))
		self.assertEqual([raiz.findtext(f".//{{*}}{c}") for c in ("tpCTe", "toma", "indAlteraToma")], ["3", "3", "1"])
		self.assertEqual(raiz.findtext(".//{*}indIEToma"), "9")  # quem passou a pagar não tem inscrição estadual

	def test_a_correcao_nao_se_edita_mas_preparar_de_novo_troca_os_dados(self):
		nota = self.autorizada()
		nome = self.preparar(nota, "carga", peso=30000, valor_carga=48000.5)
		with self.assertRaisesRegex(frappe.ValidationError, "não muda"):
			self.como(self.eu, emissao.salvar, nota=nome, valor_frete=1)
		frappe.db.rollback()
		self.assertEqual(self.preparar(nota, "carga", peso=31000, valor_carga=48000.5), nome)
		self.assertEqual(frappe.db.get_value("Nota", nome, ["peso", "situacao"]), (31000, "Pronta para emitir"))
		self.assertEqual(self.quadro(nota)["em_curso"], nome)

	def test_pela_api_ninguem_marca_uma_nota_como_correcao(self):
		nota = self.nova_nota(so_estadia=1, cte_substituido="5" * 44, valor_substituido=10)
		self.assertEqual(frappe.db.get_value("Nota", nota, ["so_estadia", "cte_substituido", "valor_substituido"]), (0, None, 0))

	def test_prazos_e_valores_que_a_sefaz_recusaria(self):
		nota = self.autorizada()
		for motivo, dados, texto in (
			("valor_a_menos", {"valor": 1500}, "maior que"), ("valor_a_mais", {"valor": 1500}, "menor que"), ("valor_a_mais", {}, "menor que"),
			("carga", {"peso": 32000, "valor_carga": 48000.5}, "peso e o valor"), ("outro", {}, "o que saiu errado"),
		):  # fmt: skip
			with self.subTest(motivo, **dados), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.preparar(nota, motivo, **dados)
			frappe.db.rollback()
		self.da_autorizacao(nota, 61)
		self.assertIn("60 dias", self.quadro(nota)["sem_substituto"])
		self.assertIsNone(self.quadro(nota)["sem_complementar"])
		self.da_autorizacao(nota, 400)
		self.assertIn("12 meses", self.quadro(nota)["sem_complementar"])

	def test_o_que_mudou_entre_preparar_e_emitir_segura_a_correcao(self):
		# MOC do CT-e: G160 (269, mesmo CNPJ), G173 (805, mesma inscrição) e o prazo de 60 dias do substituto (563).
		nota = self.autorizada()
		nome = self.preparar(nota, "valor_a_mais", valor=1200)
		emitente = frappe.db.get_value("Nota", nota, "emitente")
		pendencias = lambda: str(frappe.get_doc("Nota", nome).pendencias())
		self.assertEqual(pendencias(), "[]")
		for campo, valor, texto in (("inscricao_estadual", "102233446", "mesma inscrição"), ("cnpj", "44555666000181", "mesmo emitente")):
			antes = frappe.db.get_value("Emitente", emitente, campo)
			self.assertNotEqual(antes, valor)
			frappe.db.set_value("Emitente", emitente, campo, valor)
			self.assertIn(texto, pendencias())
			frappe.db.set_value("Emitente", emitente, campo, antes)
		self.da_autorizacao(nota, 61)
		self.assertIn("60 dias", pendencias())

	def test_corrige_mesmo_com_o_plano_atrasado(self):
		nota = self.autorizada()
		nome = self.preparar(nota, "valor_a_menos", valor=1800)
		with patch("rota.nucleo.plano.exigir_em_dia", side_effect=frappe.ValidationError("plano")):
			self.assertEqual(self.emitir_e_processar(nome).situacao, "Autorizada")
