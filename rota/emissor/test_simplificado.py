"""CT-e Simplificado (Ajuste SINIEF 09/07, cl. 3ª-B): um CT-e só para várias entregas do mesmo tomador, no Simulado, com o XML
no XSD oficial."""

import base64
from unittest import mock

import frappe
from frappe.utils import now_datetime
from lxml import etree

from rota.emissor import acoes, autorizadores, correcao, dacte, dfe, emissao, eventos, nff, recusas, simplificado, test_eventos
from rota.emissor.test_dacte import quadro
from rota.emissor.test_emissao import Emissao, nota_completa
from rota.emissor.test_paa import JUSTIFICATIVA, ComPAA
from rota.emissor.test_por_referencia import TRANSPORTADORA
from rota.emissor.test_recusas import Mutacoes, mudado
from rota.emissor.test_subcontratacao import cte_da_transportadora, transportadora
from rota.emissor.test_varias_coletas import (
	ANAPOLIS, NFE_A, NFE_C, UBERABA, VENDEDOR_A, VENDEDOR_B, dois_compradores_em_uberlandia, duas_cidades_de_goias, duas_cidades_de_mg,
	duas_danfe_para_mg, goiania_para_uberlandia_e_campinas, parte,
)  # fmt: skip
from rota.nucleo import adaptadores, aparelho


class TestSimplificado(Mutacoes, Emissao):
	def salvar(self, **mudancas):
		return self.como(self.eu, emissao.salvar, **nota_completa(**mudancas))

	def recusas(self, **mudancas):
		return " ".join(simplificado.recusas(frappe.get_doc("Nota", self.salvar(**mudancas)["name"])))

	def test_o_app_sugere_o_simplificado_quando_todas_as_condicoes_batem(self):
		lida = self.salvar(**dois_compradores_em_uberlandia())
		self.assertEqual(lida["cte_simplificado"], {"pode": True, "motivos": []})
		self.assertFalse(lida["simplificado"])  # sugerir não é escolher: o comum continua valendo
		self.assertEqual(lida["previstos"], "Vão sair 2 CT-e e 1 MDF-e.")

	def test_diz_por_que_nao_da_em_cada_condicao_da_norma(self):
		um_sem_nfe = dois_compradores_em_uberlandia(declaracao="Mudança")
		um_sem_nfe["entregas"][1]["nfes"] = None
		casos = (
			(duas_danfe_para_mg() | {"toma": "0"}, "quem paga o frete tem de ser o mesmo"),  # caput: um único tomador
			(um_sem_nfe, "NF-e"),  # § 1º, II
			(goiania_para_uberlandia_e_campinas() | {"toma": "0"}, "terminar no mesmo estado"),  # § 1º, IV
			(duas_cidades_de_mg(), "tudo descarrega na mesma cidade"),  # MOC do MDF-e, F26 (616) e F28 (668)
		)
		for viagem, trecho in casos:
			with self.subTest(trecho):
				self.assertIn(trecho, self.recusas(**viagem))

	def test_uma_entrega_so_nem_tem_a_opcao(self):
		self.assertIsNone(self.salvar()["cte_simplificado"])

	def test_o_cte_da_transportadora_que_cobre_duas_cidades_nao_cabe_no_simplificado(self):
		viagem, dela = duas_cidades_de_goias(), cte_da_transportadora()
		viagem |= {
			"toma": "4", "subcontratacao": 1, "mdfe_transportadora": "Não, eu gerencio a viagem", "participantes": [*viagem["participantes"], transportadora()],
			"entregas": [{**e, "cte_transportadora": dela} for e in viagem["entregas"]],
		}  # fmt: skip
		self.assertIn("o mesmo CT-e da transportadora em duas cidades", self.recusas(**viagem))  # MOC do CT-e, G025 (543)

	def test_escolhido_sem_poder_fica_pendente_com_o_motivo(self):
		lida = self.salvar(**goiania_para_uberlandia_e_campinas(), simplificado=1, toma="0")
		self.assertTrue([p for p in lida["pendencias"] if "terminar no mesmo estado" in p], lida["pendencias"])

	def test_a_nota_ja_no_simplificado_que_ganha_outra_cidade_volta_ao_cte_comum(self):
		lida = self.salvar(**dois_compradores_em_uberlandia(simplificado=1))
		self.assertEqual(lida["pendencias"], [])
		viagem = dois_compradores_em_uberlandia()
		viagem["entregas"][1].update(UBERABA)
		salvar = lambda **c: self.como(self.eu, emissao.salvar, nota=lida["name"], **c)  # noqa: E731

		mudou = salvar(entregas=viagem["entregas"])
		self.assertTrue([p for p in mudou["pendencias"] if "o CT-e comum no lugar do Simplificado" in p], mudou["pendencias"])
		self.assertEqual(mudou["cte_simplificado"]["pode"], False)

		comum = salvar(simplificado=0)
		self.assertEqual((comum["pendencias"], comum["previstos"]), ([], "Vão sair 2 CT-e e 1 MDF-e."))

	def test_tirar_a_segunda_entrega_volta_ao_comum_sem_travar(self):
		lida = self.salvar(**dois_compradores_em_uberlandia(simplificado=1))
		uma = dois_compradores_em_uberlandia()["entregas"][:1]

		lida = self.como(self.eu, emissao.salvar, nota=lida["name"], entregas=uma)

		self.assertEqual((lida["simplificado"], lida["cte_simplificado"], lida["pendencias"]), (0, None, []))

	def test_com_um_cte_autorizado_o_simplificado_deixa_de_ser_oferecido(self):
		lida = self.salvar(**dois_compradores_em_uberlandia())
		self.assertTrue(lida["cte_simplificado"]["pode"])
		nota = self.emitir_e_processar(lida["name"])
		self.assertIsNone(self.como(self.eu, emissao.ler, nota.name)["cte_simplificado"])

	def test_recusado_no_comum_o_simplificado_usa_o_mesmo_numero_e_nao_sobra_recusa(self):
		lida = self.salvar(**dois_compradores_em_uberlandia())
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(lida["name"])
		self.assertEqual([(d.grupo, d.situacao) for d in nota.documentos], [("1", "Rejeitado")])
		numero = nota.documentos[0].numero

		lida = self.como(self.eu, emissao.salvar, nota=nota.name, simplificado=1)
		self.assertEqual((lida["pendencias"], lida["documentos"]), ([], []))  # a recusa era do CT-e que não existe mais
		nota = self.emitir_e_processar(nota.name)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([(d.tipo, d.grupo, d.situacao) for d in nota.documentos], [("CT-e", None, "Autorizado"), ("MDF-e", "MG", "Autorizado")])
		self.assertEqual((nota.documentos[0].numero, self.xml(nota.documentos[0]).findtext(".//{*}nCT")), (numero, str(numero)))

	def test_o_substituto_de_duas_coletas_nao_pede_coleta(self):
		viagem = dois_compradores_em_uberlandia(simplificado=1)
		viagem["entregas"][1].update(ANAPOLIS)
		nota = self.emitir_e_processar(self.salvar(**viagem)["name"])
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)

		substituto = self.corrigir(nota, correcao.A_MENOS, valor=1800)

		self.assertEqual((substituto.situacao, substituto.motivo_situacao or None), ("Autorizada", None))
		lida = self.como(self.eu, emissao.ler, substituto.name)
		self.assertEqual((lida["proxima_coleta"], lida["previstos"]), (None, None))

	def xml(self, documento):
		raiz = etree.fromstring(documento.xml.encode())
		dfe.validar(raiz, dfe.CTE if documento.tipo == "CT-e" else dfe.MDFE)  # XSD oficial
		return raiz

	def test_um_cte_so_leva_as_duas_entregas_e_o_mdfe_diz_o_que_desce_em_cada_cidade(self):
		lida = self.salvar(**dois_compradores_em_uberlandia(simplificado=1))
		self.assertEqual((lida["pendencias"], lida["previstos"]), ([], "Vai sair 1 CT-e Simplificado e 1 MDF-e."))
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(lida["name"])

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.tipo for d in nota.documentos], ["CT-e", "MDF-e"])
		cte, mdfe = (self.xml(d) for d in nota.documentos)
		t = lambda *caminho: ["".join(cte.xpath(c, namespaces={"c": dfe.CTE["ns"]})) for c in caminho]  # noqa: E731
		self.assertEqual(etree.QName(cte).localname, "CTeSimp")
		self.assertEqual(
			t("//c:ide/c:tpCTe/text()", "//c:ide/c:tpServ/text()", "//c:ide/c:UFIni/text()", "//c:ide/c:UFFim/text()", "//c:toma/c:toma/text()", "//c:toma/c:CNPJ/text()"),
			["5", "0", "GO", "MG", "0", VENDEDOR_A],
		)
		itens = [
			(d.get("nItem"), *(d.findtext(f"{{*}}{c}") for c in ("xMunIni", "xMunFim", "vPrest", "vRec")), [n.text for n in d.findall(".//{*}chNFe")])
			for d in cte.findall(".//{*}det")
		]  # fmt: skip
		self.assertEqual(itens, [("1", "Goiânia", "Uberlândia", "1000.00", "1000.00", [NFE_A]), ("2", "Goiânia", "Uberlândia", "500.00", "500.00", [NFE_C])])
		self.assertEqual(t("//c:total/c:vTPrest/text()", "//c:total/c:vTRec/text()", "//c:infCarga/c:vCarga/text()"), ["1500.00", "1500.00", "40000.00"])

		# Entre estados a chave do CT-e só pode aparecer uma vez no MDF-e (MOC do MDF-e, F28, rejeição 668).
		descargas = mdfe.findall(".//{*}infMunDescarga")
		self.assertEqual([(d.findtext("{*}xMunDescarga"), [c.text for c in d.findall(".//{*}chCTe")]) for d in descargas], [("Uberlândia", [nota.documentos[0].chave])])
		self.assertEqual((mdfe.findtext(".//{*}qCTe"), mdfe.find(".//{*}indPrestacaoParcial")), ("1", None))

	def test_dois_contratantes_nao_cabem_num_cte_so(self):
		"""Caput da cl. 3ª-B, um único tomador: vale quem paga cada entrega, e não o Tomador da Nota (#117)."""
		viagem = dois_compradores_em_uberlandia(toma="4")
		viagem["participantes"] = [*viagem["participantes"], parte("Tomador", TRANSPORTADORA, "UMA"), parte("Tomador", VENDEDOR_B, "OUTRA")]
		for linha, quem in zip(viagem["entregas"], (TRANSPORTADORA, VENDEDOR_B), strict=True):
			linha["tomador"] = quem
		self.assertIn("quem paga o frete tem de ser o mesmo", self.recusas(**viagem))
		viagem["entregas"][1]["tomador"] = TRANSPORTADORA
		self.assertNotIn("quem paga o frete", self.recusas(**viagem))

	def test_o_pedagio_entra_no_valor_do_cte_e_de_cada_entrega(self):
		nome = self.salvar(**dois_compradores_em_uberlandia(simplificado=1))["name"]
		frappe.db.set_value("Entrega da Nota", {"parent": nome, "idx": 1}, "valor_pedagio", 60)
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(nome)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		cte = self.xml(nota.documentos[0])
		self.assertEqual([d.findtext("{*}vPrest") for d in cte.findall(".//{*}det")], ["1060.00", "500.00"])
		self.assertEqual([(c.findtext("{*}xNome"), c.findtext("{*}vComp")) for c in cte.findall(".//{*}det/{*}Comp")], [("FRETE", "1000.00"), ("PEDAGIO", "60.00")])
		self.assertEqual((cte.findtext(".//{*}total/{*}vTPrest"), cte.findtext(".//{*}total/{*}vTRec")), ("1560.00", "1560.00"))

	def test_com_estadia_so_o_cte_comum(self):
		nome = self.salvar(**dois_compradores_em_uberlandia())["name"]
		frappe.db.set_value("Entrega da Nota", {"parent": nome, "idx": 1}, "valor_estadia", 300)
		self.assertIn("não pode haver Estadia", " ".join(simplificado.recusas(frappe.get_doc("Nota", nome))))

	def autorizada(self, **mudancas):
		lida = self.salvar(**dois_compradores_em_uberlandia(simplificado=1, **mudancas))
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(lida["name"])
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		return nota

	def corrigir(self, nota, motivo, **dados):
		nome = self.pela_fila(self.eu, correcao.preparar, nota.name, motivo, **dados)
		frappe.db.commit()  # nosemgrep
		return self.emitir_e_processar(nome)

	def test_cobrou_a_menos_no_simplificado_sai_substituto_e_nunca_complementar(self):
		"""Cl. 3ª-B, §§ 3º e 4º: valor a menor só com CT-e de substituição, e sem o evento de desacordo."""
		nota = self.autorizada()
		[quadro] = self.como(self.eu, emissao.ler, nota.name)["correcao"]
		self.assertEqual((quadro["valor"], quadro["peso"], quadro["valor_carga"]), (1500, 30000, 40000))
		self.assertIn("Simplificado", quadro["sem_complementar"])

		nova = self.corrigir(nota, correcao.A_MENOS, valor=1800)

		self.assertEqual((nova.situacao, len(nova.documentos)), ("Autorizada", 1), nova.motivo_situacao)
		raiz = self.xml(nova.documentos[0])
		self.assertEqual((raiz.findtext(".//{*}tpCTe"), raiz.findtext(".//{*}chCte"), raiz.findtext(".//{*}vTPrest")), ("6", nota.documentos[0].chave, "1800.00"))
		self.assertEqual([d.findtext("{*}vPrest") for d in raiz.findall(".//{*}det")], ["1200.00", "600.00"])  # na proporção de antes
		self.assertEqual([n.text for n in raiz.findall(".//{*}det//{*}chNFe")], [NFE_A, NFE_C])  # as mesmas NF-e (G062, 734)
		with self.assertRaisesRegex(frappe.ValidationError, "já foi substituído"):
			self.corrigir(nota, correcao.A_MENOS, valor=1900)

	def test_os_outros_erros_do_simplificado_pedem_o_desacordo(self):
		nota = self.autorizada()
		adaptadores.escolher_resposta("autorizador_cte", autorizadores.SEM_DESACORDO)
		with self.assertRaisesRegex(frappe.ValidationError, "desacordo"):  # MOC do CT-e, G056, rejeição 739
			self.corrigir(nota, correcao.A_MAIS, valor=1200)
		frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "no mesmo estado de quem pagava"):  # nenhum comprador é o mesmo nas duas
			self.corrigir(nota, correcao.QUEM_PAGA, toma="3")

	def descargas(self, documento):
		"""[(cidade, chaves de CT-e, NF-e da prestação parcial)] do MDF-e."""
		return [
			(d.findtext("{*}xMunDescarga"), [c.text for c in d.findall("{*}infCTe/{*}chCTe")], [n.text for n in d.findall(".//{*}infNFePrestParcial/{*}chNFe")])
			for d in self.xml(documento).findall(".//{*}infMunDescarga")
		]  # fmt: skip

	def test_dentro_do_estado_o_mdfe_repete_o_cte_em_cada_cidade_com_as_nfe_de_la(self):
		"""MOC do MDF-e, F28 (668) e F36a (524): na viagem interna a chave só não repete dentro da mesma cidade."""
		lida = self.salvar(**duas_cidades_de_goias(simplificado=1))
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(lida["name"])

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		cte, mdfe = nota.documentos
		self.assertEqual(self.descargas(mdfe), [("Anápolis", [cte.chave], [NFE_A]), ("Rio Verde", [cte.chave], [NFE_C])])
		self.assertEqual(self.xml(mdfe).findtext(".//{*}indPrestacaoParcial"), "1")

	def test_coleta_em_duas_cidades_sai_um_cte_so_e_o_mdfe_diz_o_que_ja_esta_no_caminhao(self):
		viagem = dois_compradores_em_uberlandia(simplificado=1)
		viagem["entregas"][1].update(ANAPOLIS)
		lida = self.salvar(**viagem)
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(lida["name"])

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		[cte] = [d for d in nota.documentos if d.tipo == "CT-e"]
		self.assertEqual(self.descargas(nota.documentos[1]), [("Uberlândia", [cte.chave], [NFE_A])])
		lida = self.como(self.eu, emissao.ler, nota.name)
		self.assertEqual(lida["proxima_coleta"], "Anápolis")
		self.assertIn("O CT-e é o mesmo", nota.motivo_situacao)

		nota = self.emitir_e_processar(nota.name)

		self.assertEqual([(d.tipo, d.situacao) for d in nota.documentos], [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		self.assertEqual(self.descargas(nota.documentos[2]), [("Uberlândia", [cte.chave], [])])  # a carga toda a bordo

	def test_no_regime_normal_o_ibs_e_a_cbs_vao_em_cada_entrega_e_o_total_e_a_soma(self):
		"""NT CT-e 2024.002: ICMS único do documento; IBSCBS em cada det e IBSCBSTot com a soma (regras 348 a 359)."""
		lida = self.salvar(**dois_compradores_em_uberlandia(simplificado=1))
		frappe.db.set_value("Emitente", frappe.db.get_value("Nota", lida["name"], "emitente"), "regime", "3")
		linha = frappe.get_doc({"doctype": "Aliquota de ICMS", "uf_inicio": "GO", "uf_fim": "MG", "cst": "00", "aliquota": 12,
			"inicio_vigencia": "2026-01-01", "fonte": "https://teste-simplificado.invalid"}).insert(ignore_permissions=True)  # fmt: skip
		self.addCleanup(frappe.db.commit)  # nosemgrep
		self.addCleanup(frappe.db.delete, "Aliquota de ICMS", linha.name)
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(lida["name"])

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		raiz = self.xml(nota.documentos[0])
		self.assertEqual(raiz.findtext(".//{*}imp/{*}ICMS/{*}ICMS00/{*}vICMS"), "180.00")
		itens = raiz.findall(".//{*}det")
		self.assertEqual([d.findtext(".//{*}gIBSCBS/{*}vBC") for d in itens], ["880.00", "440.00"])  # cada frete sem o ICMS dele
		self.assertEqual([d.findtext(".//{*}gCBS/{*}vCBS") for d in itens], ["7.92", "3.96"])  # 0,90%
		self.assertEqual([d.findtext(".//{*}gIBSUF/{*}vIBSUF") for d in itens], ["0.88", "0.44"])  # 0,10%
		total = raiz.find(".//{*}total/{*}IBSCBSTot")
		self.assertEqual([total.findtext(c) for c in ("{*}vBCIBSCBS", "{*}gIBS/{*}vIBS", "{*}gCBS/{*}vCBS")], ["1320.00", "1.32", "11.88"])
		tot = "total/IBSCBSTot"
		self.conferir(raiz, [
			("954", {"ide/CFOP": "6932"}), ("531", {"total/vTRec": "99999.00"}), ("349", {tot: None}), ("942", {"ide/tpServ": "1"}),
			("352", {f"{tot}/gIBS/gIBSUF/vIBSUF": "9.99"}), ("355", {f"{tot}/gIBS/gIBSMun/vIBSMun": "9.99"}),
			("356", {f"{tot}/gIBS/vIBS": "9.99"}), ("359", {f"{tot}/gCBS/vCBS": "9.99"}),
		])  # fmt: skip
		sem_nfe = mudado(raiz, {})
		for nfe in sem_nfe.findall(".//{*}det/{*}infNFe"):
			nfe.getparent().remove(nfe)
		self.assertEqual(recusas.recusa(etree.tostring(sem_nfe)), "941")

	def test_subcontratado_leva_o_cte_da_transportadora_no_lugar_das_nfe(self):
		"""Cl. 3ª-B, § 2º; MOC do CT-e, G016 (942): subcontratação leva infDocAnt."""
		viagem, delas = dois_compradores_em_uberlandia(simplificado=1), [cte_da_transportadora(1), cte_da_transportadora(2)]
		viagem |= {
			"toma": "4", "subcontratacao": 1, "mdfe_transportadora": "Não, eu gerencio a viagem", "participantes": [*viagem["participantes"], transportadora()],
			"entregas": [{**e, "cte_transportadora": c} for e, c in zip(viagem["entregas"], delas, strict=True)],
		}  # fmt: skip
		lida = self.salvar(**viagem)
		self.assertEqual(lida["pendencias"], [])
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(lida["name"])

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		raiz = self.xml(nota.documentos[0])
		self.assertEqual((raiz.findtext(".//{*}tpServ"), raiz.findtext(".//{*}toma/{*}toma")), ("1", "4"))
		self.assertEqual([[c.text for c in d.findall(".//{*}infDocAnt/{*}chCTe")] for d in raiz.findall(".//{*}det")], [[c] for c in delas])
		self.assertEqual(raiz.findall(".//{*}det/{*}infNFe"), [])
		de_outra = "52261211222333000181570010000000011123456780"[:43]
		self.conferir(raiz, [("944", {"det/infDocAnt/chCTe": de_outra + dfe.digito(de_outra)})])

	def test_a_dacte_mostra_quem_paga_cada_entrega_e_o_total(self):
		nota = self.autorizada()
		html = dacte.html(nota, nota.documentos[0])
		self.assertIn("Simplificado", quadro(html, "servico"))
		self.assertIn("Goiânia (GO)", quadro(html, "servico"))
		self.assertIn("33.444.555/0001-81", quadro(html, "tomador"))
		for trecho in ("Uberlândia", "1.000,00", NFE_A, "500,00", NFE_C):
			self.assertIn(trecho, quadro(html, "entregas"))
		self.assertIn("1.500,00", quadro(html, "prestacao"))
		self.assertIn("Peso bruto da NF-e", quadro(html, "carga"))

	def test_cancelar_a_nota_cancela_o_mdfe_e_o_simplificado(self):
		nota = self.autorizada()
		self.enfileirar.reset_mock()
		nota = test_eventos.TestEventos.pedir(self, nota.name, "Cancelar", justificativa=test_eventos.JUSTIFICATIVA)
		self.assertEqual(nota.situacao, "Cancelada", nota.motivo_situacao)
		self.assertEqual([d.situacao for d in nota.documentos], ["Cancelado", "Cancelado"])
		for documento in nota.documentos:
			emissao.proc(documento)  # cteSimpProc e mdfeProc no XSD oficial, para a guarda e o contador

	def test_nao_consegui_entregar_diz_qual_nfe_ficou_de_fora(self):
		nota = self.autorizada()
		self.enfileirar.reset_mock()
		dados = {"motivo": "1", "foto": base64.b64encode(b"foto").decode()}
		with self.assertRaisesRegex(frappe.ValidationError, "Escolha as NF-e"):
			test_eventos.TestEventos.pedir(self, nota.name, acoes.INSUCESSO, **dados)
		frappe.db.rollback()
		nota = test_eventos.TestEventos.pedir(self, nota.name, acoes.INSUCESSO, nfes=NFE_C, **dados)
		self.assertIn("135", nota.motivo_situacao)
		self.assertIn(NFE_C, nota.eventos[-1].xml)
		self.assertNotIn(NFE_A, nota.eventos[-1].xml)


class TestVariasEntregasPeloPAA(ComPAA):
	def test_o_autonomo_pela_cnta_emite_o_simplificado_com_as_duas_assinaturas(self):
		nota = self.nova_nota(self.tac, **dois_compradores_em_uberlandia(simplificado=1))
		self.emitir(nota, self.tac)
		self.como(self.tac, emissao.processar, nota)

		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		cte = self.documento(doc, "CT-e")
		raiz = self.conferir_paa(cte.xml)  # infPAA com a chave do vínculo, e a XMLDSig da CNTA
		dfe.validar(raiz, dfe.CTE)
		self.assertTrue(dfe.eh_simplificado(cte.xml))
		self.assertEqual((cte.serie, raiz.findtext(".//{*}ide/{*}procEmi"), raiz.findtext(".//{*}ide/{*}tpCTe")), (971, "4", "5"))

	def conferidos(self, doc, tipo):
		"""Os XML autorizados deste tipo, cada um no XSD oficial e com as duas assinaturas (a do vínculo e a da CNTA)."""
		raizes = {}
		for d in doc.documentos:
			if d.tipo == tipo and d.situacao == "Autorizado":
				raizes[d.grupo] = self.conferir_paa(d.xml)
				dfe.validar(raizes[d.grupo], dfe.CTE if tipo == "CT-e" else dfe.MDFE)
		return raizes

	def test_descargas_em_dois_estados_saem_2_cte_e_2_mdfe_e_cada_mdfe_encerra_na_cidade_dele(self):
		doc = self.autorizada(**goiania_para_uberlandia_e_campinas())
		self.assertEqual([c.findtext(".//{*}ide/{*}UFFim") for c in self.conferidos(doc, "CT-e").values()], ["MG", "SP"])
		mdfes = self.conferidos(doc, "MDF-e")
		self.assertEqual([m.findtext(".//{*}ide/{*}UFFim") for m in mdfes.values()], ["MG", "SP"])
		self.assertEqual(sorted((d.tipo, d.serie, d.numero) for d in doc.documentos), [
			("CT-e", 971, 1), ("CT-e", 971, 2), ("MDF-e", 971, 1), ("MDF-e", 971, 2),
		])  # fmt: skip

		mg, sp = (d.chave for d in doc.documentos if d.tipo == "MDF-e")
		for chave, situacao, cidade in ((mg, "Autorizada", "3170206"), (sp, "Encerrada", "3509502")):
			_lida, doc = self.pedir(doc.name, "Encerrar", chave=chave)
			evento = self.conferir_paa(doc.eventos[-1].xml)
			self.assertEqual((doc.situacao, evento.findtext(".//{*}chMDFe"), evento.findtext(".//{*}cMun")), (situacao, chave, cidade))

	def test_a_entrega_recusada_segura_o_mdfe_e_o_reenvio_so_manda_o_que_faltou(self):
		"""O app para na primeira recusa: sem todos os CT-e o caminhão não sai, e o que já foi autorizado fica."""
		responder = adaptadores.proxima_resposta
		for recusada, antes in ((1, ["Rejeitado"]), (2, ["Autorizado", "Rejeitado"])):
			with self.subTest(entrega_recusada=recusada):
				nota, pedidos = self.nova_nota(self.tac, **duas_cidades_de_mg()), []

				def da_vez(integracao, pedidos=pedidos, recusada=recusada):
					if integracao != "autorizador_cte":
						return responder(integracao)
					pedidos.append(integracao)
					return "Rejeição 746" if len(pedidos) == recusada else responder(integracao)

				with mock.patch.object(adaptadores, "proxima_resposta", da_vez):
					self.emitir(nota, self.tac)
					self.como(self.tac, emissao.processar, nota)
					doc = frappe.get_doc("Nota", nota)
					self.assertEqual((doc.situacao, [d.situacao for d in doc.documentos]), ("Rejeitada", antes))
					self.assertIn(f"entrega {recusada}", doc.motivo_situacao)
					sairam = [d.chave for d in doc.documentos if d.situacao == "Autorizado"]

					self.emitir(nota, self.tac)
					self.como(self.tac, emissao.processar, nota)
				doc = frappe.get_doc("Nota", nota)
				self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
				ctes = [d.chave for d in doc.documentos if d.tipo == "CT-e" and d.situacao == "Autorizado"]
				self.assertEqual((len(ctes), set(sairam) <= set(ctes)), (2, True))
				(mdfe,) = self.conferidos(doc, "MDF-e").values()
				self.assertEqual(sorted(mdfe.xpath("//*[local-name()='chCTe']/text()")), sorted(ctes))
				self.encerrada(nota)

	def test_cancelar_cancela_o_mdfe_e_os_dois_cte(self):
		doc = self.autorizada(**duas_cidades_de_mg())
		_lida, doc = self.pedir(doc.name, "Cancelar", justificativa=JUSTIFICATIVA)
		self.assertEqual(doc.situacao, "Cancelada", doc.motivo_situacao)
		self.assertEqual({d.situacao for d in doc.documentos}, {"Cancelado"})
		eventos = [self.conferir_paa(e.xml) for e in doc.eventos]
		self.assertEqual([e.findtext(".//{*}tpEvento") for e in eventos], ["110111"] * 3)
		self.assertIsNotNone(eventos[0].find(".//{*}chMDFe"))  # o MDF-e primeiro: a SEFAZ não cancela CT-e que está num MDF-e aberto

	def test_a_averbacao_de_cada_cte_entra_depois_e_vai_no_mdfe(self):
		nota = self.nova_nota(self.tac, **duas_cidades_de_mg(averbacao=None))
		self.emitir(nota, self.tac)
		self.como(self.tac, emissao.processar, nota)
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Só CT-e autorizado")

		def completar():
			desafio = aparelho.desafio()["desafio"]
			return emissao._completar_averbacao(nota, "AVERB-UM\nAVERB-DOIS", self.tac.navegador.assinar(desafio, "Emitir", nota))

		self.como(self.tac, completar)
		self.como(self.tac, emissao.processar, nota)
		(mdfe,) = self.conferidos(frappe.get_doc("Nota", nota), "MDF-e").values()
		self.assertEqual(mdfe.xpath("//*[local-name()='nAver']/text()"), ["AVERB-UM", "AVERB-DOIS"])

	def test_serie_recusada_em_dois_estados_da_os_dados_e_guarda_a_chave_de_cada_mdfe(self):
		nota = self.nova_nota(self.tac, **goiania_para_uberlandia_e_campinas())

		de_verdade = adaptadores.proxima_resposta

		def recusa(integracao):
			return "Rejeição 233" if integracao == "autorizador_mdfe" else de_verdade(integracao)

		self.emitir(nota, self.tac)
		with mock.patch.object(adaptadores, "proxima_resposta", recusa):
			self.como(self.tac, emissao.processar, nota)

		lida = self.como(self.tac, emissao.ler, nota)
		self.assertEqual((lida["situacao"], lida["nff"]["mdfes"]), ("Só CT-e autorizado", 2))
		self.assertEqual([d["situacao"] for d in lida["documentos"]], ["Autorizado", "Autorizado", "Rejeitado", "Rejeitado"])
		rotulos = [r for r, *_ in lida["nff"]["dados"]]
		for uf in ("MG", "SP"):
			self.assertIn(f"MDF-e para {uf}: Chave do CT-e", rotulos)

		uma, outra = (dfe.chave("GO", now_datetime(), self.tac.cpf, "58", 1, n, 12345678) for n in (7, 8))
		with self.assertRaisesRegex(frappe.ValidationError, "tem 2 MDF-e"):
			self.como(self.tac, nff.guardar_mdfe, nota, uma)
		lida = self.como(self.tac, nff.guardar_mdfe, nota, f"{uma}\n{outra}")
		self.assertEqual(lida["mdfe_nff_chave"], f"{uma}\n{outra}")
		self.assertEqual(self.como(self.tac, nff.encerrei, nota)["situacao"], "Encerrada")

	def test_com_um_mdfe_no_app_e_outro_na_nff_os_dois_precisam_encerrar(self):
		nota = self.nova_nota(self.tac, **goiania_para_uberlandia_e_campinas())
		enviar = emissao._enviar

		def recusa_sp(doc, documento):
			if documento.grupo == "SP":
				adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 233")
			return enviar(doc, documento)

		self.emitir(nota, self.tac)
		with mock.patch.object(emissao, "_enviar", recusa_sp):
			self.como(self.tac, emissao.processar, nota)
		da_nff = dfe.chave("GO", now_datetime(), self.tac.cpf, "58", 1, 7, 12345678)
		self.como(self.tac, nff.guardar_mdfe, nota, da_nff)
		with self.assertRaisesRegex(frappe.ValidationError, "MDF-e da descarga em MG"):
			self.como(self.tac, nff.encerrei, nota)

		eventos.processar_evento(nota, "Encerrar", "Só CT-e autorizado", {})
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Só CT-e autorizado")
		self.assertEqual(self.como(self.tac, nff.encerrei, nota)["situacao"], "Encerrada")

	def test_subcontratado_com_duas_descargas_liga_cada_cte_ao_da_transportadora(self):
		viagem, dela = goiania_para_uberlandia_e_campinas(), [cte_da_transportadora(777), cte_da_transportadora(778)]
		viagem |= {
			"subcontratacao": 1, "participantes": [*viagem["participantes"], transportadora()], "valor_frete": 900,
			"entregas": [{**e, "cte_transportadora": c} for e, c in zip(viagem["entregas"], dela, strict=True)],
		}  # fmt: skip
		for resposta, mdfes in (("Sim", 0), ("Não, eu gerencio a viagem", 2)):
			with self.subTest(mdfe_da_transportadora=resposta):
				nota = self.nova_nota(self.tac, **viagem, mdfe_transportadora=resposta)
				self.emitir(nota, self.tac)
				self.como(self.tac, emissao.processar, nota)
				doc = frappe.get_doc("Nota", nota)
				ctes = self.conferidos(doc, "CT-e").values()
				self.assertEqual([c.findtext(".//{*}docAnt//{*}chCTe") for c in ctes], dela)
				self.assertEqual({c.findtext(".//{*}ide/{*}tpServ") for c in ctes}, {"1"})
				self.assertEqual(len(self.conferidos(doc, "MDF-e")), mdfes, doc.motivo_situacao)
