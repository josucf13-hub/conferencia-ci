"""As duas Notas da subcontratação ligadas por quem as criou (#114), vistas de dentro do Emissor, sem o Frete.

A transportadora repassa o frete a um TAC: ela não tem caminhão próprio nem gera CIOT, e as duas Notas saem na ordem CT-e
dela, CT-e dele e MDF-e. MariaDB de verdade, XSD oficiais e o autorizador simulado de test_emissao.
"""

import frappe
from lxml import etree

from rota.emissor import ciot, dfe, emissao, por_referencia, subcontratacao
from rota.emissor.test_emissao import endereco, nota_completa
from rota.emissor.test_empresa import ComEmpresa
from rota.nucleo import adaptadores, aparelho, cadastro

CTE, MDFE = {"n": dfe.NS_CTE}, {"n": dfe.NS_MDFE}
CIOT_DO_TAC = "999888777666"


class ComRepasse(ComEmpresa):
	def setUp(self):
		super().setUp()
		self.dona = self.gestor()
		self.pai, self.filho = (f"teste-{frappe.generate_hash(length=8)}/{n}" for n in (1, 2))
		self.caminhoneiro = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		self.como(
			self.eu, cadastro.salvar_veiculo,
			tipo="Reboque", placa="RBQ1A11", tara=7000, cap_kg=30000, tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		self.veiculo = frappe.db.get_value("Veiculo", {"caminhoneiro": self.caminhoneiro, "tipo": "Tração"})
		self.reboque = frappe.db.get_value("Veiculo", {"caminhoneiro": self.caminhoneiro, "tipo": "Reboque"})
		self.dela = frappe.db.get_value("Emitente", {"name": frappe.db.get_value("Empresa", self.dona.empresa, "emitente")}, ["name", "cnpj"], as_dict=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def criar(self, **mudancas):
		"""As duas Notas, como o outro módulo as prepara: o valor de cada uma é o do contrato dela."""
		do_tac = {
			"veiculo": self.veiculo, "reboques": [{"reboque": self.reboque}], "condutor_nome": "JOSE CAMINHONEIRO", "condutor_cpf": self.eu.cpf,
			"ciot": CIOT_DO_TAC, "ciot_documento": self.dela.cnpj, "ciot_digitado": 1, "ligada": 1, "pagamento_forma": "PIX", "pagamento_prazo": 0,
			**mudancas,
		}  # fmt: skip
		self.nota_pai = por_referencia.criar(self.pai, self.dela.name, nota_completa(**{
			"toma": "0", "valor_frete": 5000, "seguro_responsavel": "1", "seguro_documento": None, **do_tac,
		}), empresa=self.dona.empresa)  # fmt: skip
		self.nota_filho = por_referencia.criar(self.filho, self.emitente().name, nota_completa(**{
			"subcontratacao": 1, "valor_frete": 3000, "toma": "4", "pagamento_nome": "TRANSPORTADORA FICTICIA LTDA", "pagamento_documento": self.dela.cnpj,
			"participantes": [*nota_completa()["participantes"], {"papel": "Tomador", "documento": self.dela.cnpj, "ie": "101234567", "nome": "TRANSPORTADORA FICTICIA LTDA", **endereco()}],
			"mdfe_transportadora": "Não, eu gerencio a viagem" if mudancas.get("mdfe_de_quem_leva") else "Sim",
			"seguro_responsavel": "2", "seguro_documento": self.dela.cnpj, "seguradora": None, "seguradora_cnpj": None, "apolice": None, "averbacao": None, **do_tac,
		}), caminhoneiro=self.caminhoneiro)  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama

	def informar(self, referencia, **campos):
		mudou = por_referencia.informar(referencia, **campos)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		return mudou

	def sair(self, nota, ator):
		return self.processar(nota, ator).situacao

	def chave(self, nota, tipo):
		return self.documento(frappe.get_doc("Nota", nota), tipo).chave

	def xml(self, nota, tipo):
		raiz = etree.fromstring(self.documento(frappe.get_doc("Nota", nota), tipo).xml.encode())
		dfe.validar(raiz, dfe.CTE if tipo == "CT-e" else dfe.MDFE)
		return raiz


class TestRepasse(ComRepasse):
	def test_saem_o_cte_dela_o_cte_dele_e_o_mdfe_dela_com_o_caminhao_e_o_ciot_dele(self):
		self.criar()
		pendencias = self.como(self.eu, emissao.ler, self.nota_filho)["pendencias"]
		self.assertIn("CT-e da transportadora", " ".join(pendencias))
		self.assertEqual(self.sair(self.nota_pai, self.dona), "Só CT-e autorizado")
		self.assertIn("Falta o CT-e de quem leva", frappe.db.get_value("Nota", self.nota_pai, "motivo_situacao"))
		with self.assertRaisesRegex(frappe.ValidationError, "CT-e de quem leva a carga"):  # o MDF-e dela não passa na frente
			self.emitir(self.nota_pai, ator=self.dona)
		frappe.db.rollback()

		self.assertTrue(self.informar(self.filho, cte_transportadora=self.chave(self.nota_pai, "CT-e")))
		self.assertFalse(self.informar(self.filho, cte_transportadora=self.chave(self.nota_pai, "CT-e")))
		self.assertEqual(self.sair(self.nota_filho, self.eu), "Só CT-e autorizado")
		anterior = self.xml(self.nota_filho, "CT-e").findtext(".//n:docAnt//n:chCTe", namespaces=CTE)
		self.assertEqual(anterior, self.chave(self.nota_pai, "CT-e"))
		self.assertFalse(por_referencia.ler(self.filho)["autorizada"])

		self.informar(self.pai, mdfe_liberado=1)
		self.assertEqual(self.sair(self.nota_pai, self.dona), "Autorizada")
		mdfe = self.xml(self.nota_pai, "MDF-e")
		texto = lambda caminho: mdfe.findtext(f".//{caminho}", namespaces=MDFE)  # noqa: E731
		placas = frappe.db.get_value("Veiculo", self.veiculo, "placa"), "RBQ1A11"
		self.assertEqual((texto("n:veicTracao/n:placa"), texto("n:veicReboque/n:placa")), placas)
		self.assertEqual((texto("n:infCIOT/n:CIOT"), texto("n:condutor/n:CPF")), (CIOT_DO_TAC, self.eu.cpf))
		self.assertEqual((texto("n:veicTracao/n:prop/n:CNPJ"), texto("n:veicTracao/n:prop/n:tpProp")), (self.emitente().cnpj, "1"))
		self.assertEqual(texto("n:infMunDescarga//n:chCTe"), self.chave(self.nota_pai, "CT-e"))

		self.informar(self.filho, mdfes=[self.chave(self.nota_pai, "MDF-e")])
		self.assertTrue(por_referencia.ler(self.filho)["autorizada"] and por_referencia.ler(self.pai)["autorizada"])

	def test_quem_leva_pode_emitir_o_mdfe_com_o_seguro_dela(self):
		self.criar(mdfe_de_quem_leva=1)
		self.assertEqual(self.sair(self.nota_pai, self.dona), "Autorizada")
		self.assertEqual([d.tipo for d in frappe.get_doc("Nota", self.nota_pai).documentos], ["CT-e"])
		lido = por_referencia.ler(self.pai)
		self.assertTrue(lido["autorizada"])
		self.informar(self.filho, cte_transportadora=self.chave(self.nota_pai, "CT-e"), **lido["seguro"])
		self.assertEqual(self.sair(self.nota_filho, self.eu), "Autorizada")
		mdfe = self.xml(self.nota_filho, "MDF-e")
		self.assertEqual(mdfe.findtext(".//n:infResp/n:CNPJ", namespaces=MDFE), self.dela.cnpj)
		self.assertEqual(mdfe.findtext(".//n:seg/n:nAver", namespaces=MDFE), "AVERB456")

	def test_o_mdfe_que_era_de_quem_levava_passa_a_ser_dela(self):
		"""Quem levava saiu do Frete, e quem segue é outro: a Nota dela, já autorizada só com o CT-e, passa a pedir o MDF-e."""
		self.criar(mdfe_de_quem_leva=1)
		self.assertEqual(self.sair(self.nota_pai, self.dona), "Autorizada")
		por_referencia.refazer_mdfe(self.pai, mdfe_de_quem_leva=0, mdfe_liberado=1)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama
		self.assertEqual(frappe.db.get_value("Nota", self.nota_pai, "situacao"), "Só CT-e autorizado")
		self.assertEqual(self.sair(self.nota_pai, self.dona), "Autorizada")
		self.assertEqual(self.xml(self.nota_pai, "MDF-e").findtext(".//n:chCTe", namespaces=MDFE), self.chave(self.nota_pai, "CT-e"))
		with self.assertRaisesRegex(frappe.ValidationError, "Encerre antes"):  # agora há um aberto
			por_referencia.refazer_mdfe(self.pai, mdfe_de_quem_leva=0)

	def test_a_averbacao_que_falta_e_pedida_a_ela_tambem_quando_o_mdfe_e_dele(self):
		self.criar(mdfe_de_quem_leva=1)
		self.como(self.dona, emissao.salvar, nota=self.nota_pai, averbacao="")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(self.sair(self.nota_pai, self.dona), "Só CT-e autorizado")
		self.como(self.dona, self.averbar)
		self.como(self.dona, emissao.processar, self.nota_pai)
		self.assertEqual(frappe.db.get_value("Nota", self.nota_pai, "situacao"), "Autorizada")
		self.assertEqual(por_referencia.ler(self.pai)["seguro"]["averbacao"], "AVERB9")

	def averbar(self):
		desafio = aparelho.desafio()["desafio"]
		return emissao._completar_averbacao(self.nota_pai, "AVERB9", self.dona.navegador.assinar(desafio, "Emitir", self.nota_pai))

	def test_ninguem_muda_o_que_veio_do_outro_lado_nem_busca_o_arquivo_dela(self):
		self.criar()
		self.informar(self.filho, cte_transportadora=dfe.chave("GO", frappe.utils.now_datetime(), self.dela.cnpj, "57", 1, 7, 12345678))
		ligados = ["cte_transportadora", "mdfe_transportadora", "subcontratacao"]
		antes = frappe.db.get_value("Nota", self.nota_filho, ligados)
		self.como(self.eu, emissao.salvar, nota=self.nota_filho, cte_transportadora=None, mdfe_transportadora="Não sei", subcontratacao=0)
		self.assertEqual(frappe.db.get_value("Nota", self.nota_filho, ligados), antes)  # a tela aberta antes manda o valor velho
		with self.assertRaisesRegex(frappe.ValidationError, "não mudam aqui"):
			self.como(self.eu, emissao.salvar, nota=self.nota_filho, condutor_nome="OUTRO", condutor_cpf="52998224725")
		frappe.db.rollback()
		self.como(self.dona, emissao.salvar, nota=self.nota_pai, ligada=0, mdfe_liberado=1, mdfe_de_quem_leva=1)
		self.assertEqual(frappe.db.get_value("Nota", self.nota_pai, ["ligada", "mdfe_liberado", "mdfe_de_quem_leva"]), (1, 0, 0))
		for funcao, dados in ((subcontratacao.buscar_mdfe, {}), (subcontratacao.guardar_mdfe, {"chave": "1" * 44})):
			with self.assertRaisesRegex(frappe.ValidationError, "chega sozinho"):
				self.como(self.eu, funcao, self.nota_filho, **dados)
			frappe.db.rollback()

	def test_a_nota_dela_nunca_gera_ciot_nem_com_a_frota_grande(self):
		self.criar()
		doc = frappe.get_doc("Nota", self.nota_pai)
		doc.ciot_digitado, doc.ciot = 0, None  # com o CIOT de quem leva na Nota, ela não geraria nem sem o repasse
		frappe.db.set_single_value(adaptadores.CONFIG, "ciot_ativo", 1)
		try:
			for _vez in range(4):
				frappe.get_doc({**frappe.get_doc("Veiculo", self.dona.veiculo).as_dict(), "name": None, "placa": f"FRT{_vez}A11"}).insert()
			self.assertFalse(ciot.gera(doc))
			doc.ligada = 0
			self.assertTrue(ciot.gera(doc))  # a mesma Nota, sem o repasse, geraria
		finally:
			frappe.db.rollback()

	def test_outro_tac_no_lugar_usa_o_mesmo_cte_dela(self):
		self.criar()
		self.sair(self.nota_pai, self.dona)
		self.informar(self.pai, mdfe_liberado=1)
		self.assertTrue(self.informar(self.pai, mdfe_liberado=0, reboques=[], ciot="111222333444", condutor_nome="MARIA", condutor_cpf="52998224725"))
		doc = frappe.get_doc("Nota", self.nota_pai)
		self.assertEqual((doc.reboques, doc.ciot, doc.condutor_nome, doc.situacao), ([], "111222333444", "MARIA", "Só CT-e autorizado"))
		self.informar(self.pai, mdfe_liberado=1)
		self.assertEqual(self.sair(self.nota_pai, self.dona), "Autorizada")
		self.assertEqual(self.xml(self.nota_pai, "MDF-e").findtext(".//n:infCIOT/n:CIOT", namespaces=MDFE), "111222333444")
