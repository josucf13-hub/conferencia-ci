"""Seguro da carga, averbação e vale-pedágio (#85), no Simulado: MariaDB de verdade, XML nos XSD oficiais,
assinatura com o A1 fictício e o mesmo simulador do autorizador do ambiente Simulado.
"""

import frappe
from frappe.utils import add_days, getdate
from lxml import etree

from rota.emissor import dfe, emissao, notas
from rota.emissor.patches import frota_removida
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_varias_coletas import duas_cidades_de_mg, goiania_e_depois_anapolis_para_campinas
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
		self.assertEqual(self.completar(nota.name, " AVERB789 \r\n")["situacao"], "Emitindo")  # colado com espaço e quebra de linha
		self.como(self.eu, emissao.processar, nota.name)
		nota = frappe.get_doc("Nota", nota.name)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.mdfe(nota).xpath("//m:seg/m:nAver/text()", namespaces=NS), ["AVERB789"])
		self.assertEqual(frappe.db.get_value("Envio Simulado", cte.chave, "envios"), 1)  # o CT-e não é reenviado
		guardado = self.documento(nota, "CT-e")  # completar a averbação salva a Nota, e o CT-e autorizado fica como veio
		self.assertEqual((guardado.xml, guardado.protocolo_xml), (cte.xml, cte.protocolo_xml))

	def test_conta_retomada_com_o_mdfe_por_sair_perde_o_pix_de_quem_saiu_e_pede_o_do_dono(self):
		caminhoneiro = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}, ["name", "pessoa"], as_dict=True)
		nota = self.emitir_e_processar(self.nova_nota(averbacao=None, pagamento_pix="intruso@exemplo.com"))
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		frappe.db.set_value("Caminhoneiro", caminhoneiro.name, {"pix": None, "banco": None, "agencia": None})  # o que a retomada faz
		notas.limpar_conta_de_receber(caminhoneiro.pessoa)
		frappe.db.commit()  # nosemgrep

		lida = self.como(self.eu, emissao.ler, nota.name)
		self.assertIsNone(lida["pagamento_pix"])
		self.assertIn("pagamento_pix", [c["campo"] for c in lida["campos_com_erro"]])
		with self.assertRaisesRegex(frappe.ValidationError, "PIX"):
			self.completar(nota.name, "AVERB789")

		# O dono informa a chave no cadastro: a Nota que espera o MDF-e pega sozinha.
		self.como(self.eu, cadastro.salvar_caminhoneiro, pix="dono@exemplo.com")
		self.assertEqual(self.completar(nota.name, "AVERB789")["situacao"], "Emitindo")
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "pagamento_pix"), "dono@exemplo.com")
		self.como(self.eu, emissao.processar, nota.name)

		notas.limpar_conta_de_receber(caminhoneiro.pessoa)  # com o MDF-e emitido, a conta que foi nele fica
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "pagamento_pix"), "dono@exemplo.com")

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

	def test_depois_do_cte_muda_tudo_o_que_vai_so_no_mdfe(self):
		"""A recusa 663 do percurso, a 301 do NCM, a 684 do CIOT e a 302 do pagamento mandam corrigir o campo: ele muda."""
		adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 301")
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(nota.situacao, "Só CT-e autorizado")

		certo = {"ncm": "10059010", "ciot": "210987654321", "pagamento_pix": "44555666000181"}
		self.como(self.eu, emissao.salvar, nota=nota.name, valor_frete=9, **certo)

		nota = self.emitir_e_processar(nota.name)
		self.assertEqual((nota.situacao, nota.valor_frete), ("Autorizada", 1500), nota.motivo_situacao)
		raiz = self.mdfe(nota)
		self.assertEqual([raiz.xpath(f"string(//m:{c})", namespaces=NS) for c in ("NCM", "CIOT", "PIX")], list(certo.values()))

	def test_a_averbacao_que_chega_depois_do_vencimento_da_parcela_ainda_fecha_o_mdfe(self):
		prazo = lambda dia: {"pagamento_a_prazo": 1, "parcelas": [{"vencimento": str(dia), "valor": 1500}]}  # noqa: E731
		esperando = self.emitir_e_processar(self.nova_nota(averbacao=None, **prazo(add_days(getdate(), 3)))).name
		frappe.db.set_value("Parcela da Nota", {"parent": esperando}, "vencimento", add_days(getdate(), -1))
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.ValidationError, "a primeira de hoje em diante"):
			self.completar(esperando, "AVERB789")

		self.como(self.eu, emissao.salvar, nota=esperando, **prazo(add_days(getdate(), 5)))
		self.completar(esperando, "AVERB789")
		self.como(self.eu, emissao.processar, esperando)
		self.encerrada(esperando)

	def meu_caminhao(self):
		return frappe.db.get_value("Veiculo", {"caminhoneiro": self.como(self.eu, emissao._meu_caminhoneiro), "tipo": "Tração"}, ["name", "placa"])

	def trocar_de_caminhao(self, placa):
		self.como(self.eu, cadastro.remover_veiculo, self.meu_caminhao()[0])
		frappe.db.commit()  # nosemgrep
		no_meio = [self.como(self.eu, emissao.ler, n)["pendencias"] for n in self.abertas]
		self.como(self.eu, cadastro.salvar_veiculo, tipo="Tração", placa=placa, tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1)
		frappe.db.commit()  # nosemgrep
		return no_meio

	def test_trocar_de_caminhao_nao_trava_as_notas_abertas(self):
		pronta, esperando = self.nova_nota(), self.emitir_e_processar(self.nova_nota(averbacao=None)).name
		self.abertas = [pronta, esperando]
		falta, _pendencias = self.trocar_de_caminhao("XYZ9Z88")
		self.assertIn("veículo de tração", " ".join(falta))

		self.completar(esperando, "AVERB789")
		self.como(self.eu, emissao.processar, esperando)
		self.assertIn("<placa>XYZ9Z88</placa>", self.documento(frappe.get_doc("Nota", esperando), "MDF-e").xml)
		self.encerrada(esperando)
		self.assertEqual(self.como(self.eu, emissao.ler, pronta)["pendencias"], [])
		self.assertIn("<placa>XYZ9Z88</placa>", self.documento(self.emitir_e_processar(pronta), "MDF-e").xml)

	def test_a_nota_que_ficou_com_veiculo_removido_abre_depois_do_patch(self):
		nota = self.nova_nota()
		frappe.db.delete("Veiculo", {"name": self.meu_caminhao()[0]})  # como ficou antes de a Nota largar o que sai
		frappe.db.commit()  # nosemgrep
		frota_removida.execute()
		lida = self.como(self.eu, emissao.ler, nota)
		self.assertEqual((lida["situacao"], lida["veiculo"]), ("Rascunho", None))

	def test_o_caminhao_da_nota_que_esta_saindo_nao_se_remove(self):
		self.emitir(self.nova_nota())
		with self.assertRaisesRegex(frappe.ValidationError, "ABC1D23"):
			self.como(self.eu, cadastro.remover_veiculo, self.meu_caminhao()[0])

	def test_o_caminhao_do_mdfe_aberto_so_se_remove_depois_de_descarregar(self):
		nota = self.emitir_e_processar(self.nova_nota()).name
		with self.assertRaisesRegex(frappe.ValidationError, "ABC1D23"):
			self.como(self.eu, cadastro.remover_veiculo, self.meu_caminhao()[0])
		self.encerrada(nota)
		self.como(self.eu, cadastro.remover_veiculo, self.meu_caminhao()[0])

	def test_com_um_mdfe_na_estrada_e_outro_recusado_o_caminhao_fica(self):
		"""Os MDF-e da viagem vão no mesmo caminhão: sem ele, a Nota não aceitaria outro, e o segundo não sairia."""
		nota = frappe.get_doc("Nota", self.emitir_e_processar(self.nova_nota()).name)
		nota.db_set("situacao", "Só CT-e autorizado")
		self.documento(nota, "MDF-e").db_set("situacao", "Encerrado")
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.ValidationError, "ABC1D23"):
			self.como(self.eu, cadastro.remover_veiculo, self.meu_caminhao()[0])

	def test_o_caminhao_da_viagem_com_coleta_por_fazer_nao_se_remove(self):
		nota = self.emitir_e_processar(self.nova_nota(**goiania_e_depois_anapolis_para_campinas()))
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		with self.assertRaisesRegex(frappe.ValidationError, "ABC1D23"):
			self.como(self.eu, cadastro.remover_veiculo, self.meu_caminhao()[0])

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

	def test_a_apolice_da_primeira_nota_emitida_entra_sozinha_na_proxima(self):
		proprio = {"seguro_responsavel": "1", "seguro_documento": None}
		sem = {**proprio, "seguradora": None, "seguradora_cnpj": None, "apolice": None}
		self.nova_nota(**proprio)  # só digitar não guarda: vale a que foi emitida
		self.assertIsNone(frappe.get_doc("Nota", self.nova_nota(**sem)).apolice)

		self.emitir(self.nova_nota(**proprio))
		proxima = frappe.get_doc("Nota", self.nova_nota(**sem))
		self.assertEqual((proxima.seguradora_cnpj, proxima.apolice), ("55666777000181", "APOL123"))

		self.encerrada(frappe.get_last_doc("Nota", {"situacao": ["!=", "Rascunho"]}).name)
		self.emitir(self.nova_nota(**proprio, apolice="SO-DESTA-VIAGEM"))  # a guardada só muda em Documentos
		self.assertEqual(frappe.get_doc("Nota", self.nova_nota(**sem)).apolice, "APOL123")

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
