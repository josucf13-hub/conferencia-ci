"""Subcontratação e MDF-e da transportadora (#86), como o caminhoneiro com CNPJ logado: MariaDB de verdade, CT-e validado nos
XSD oficiais e os simuladores do autorizador e da distribuição, que são os mesmos falsos do ambiente Simulado.
"""

import base64
import gzip
from datetime import datetime

import frappe
from lxml import etree

from rota.emissor import correcao, desk, dfe, emissao, notas, subcontratacao
from rota.emissor.test_emissao import Emissao, endereco, nota_completa, pango
from rota.emissor.test_varias_coletas import VENDEDOR_A, goiania_e_depois_anapolis_para_campinas, goiania_para_uberlandia_e_campinas
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores

TRANSPORTADORA = "99888777000100"
NS = {"c": dfe.NS_CTE}


def cte_da_transportadora(numero=777, cnpj=TRANSPORTADORA):
	return dfe.chave("GO", datetime(2026, 12, 22), cnpj, "57", 1, numero, 12345678)


def mdfe_da_transportadora(numero=555, cnpj=TRANSPORTADORA):
	return dfe.chave("GO", datetime(2026, 12, 22), cnpj, "58", 1, numero, 12345678)


def transportadora(documento=TRANSPORTADORA):
	return {"papel": "Tomador", "documento": documento, "ie": "103344551", "nome": "TRANSPORTADORA FICTICIA", **endereco()}


def subcontratada(**mudancas):
	"""A Nota de quem foi contratado pela transportadora: ela paga, e o valor é o que ele recebe."""
	nota = nota_completa()
	return {
		"subcontratacao": 1, "cte_transportadora": cte_da_transportadora(),
		"participantes": [*nota["participantes"], transportadora()], "valor_frete": 900, **mudancas,
	}  # fmt: skip


def pdf_com(texto):
	"""Um PDF com o texto (a chave do documento), como a DACTE ou o DAMDFE impressos."""
	from weasyprint import HTML

	return base64.b64encode(HTML(string=f"<p>Chave de acesso</p><p>{texto}</p>").write_pdf()).decode()


class TestSubcontratacao(Emissao):
	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("File", {"attached_to_doctype": "Nota", "file_name": ["like", "MDFe-%"]})
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	def cte(self, nota):
		raiz = etree.fromstring(self.documento(nota, "CT-e").xml.encode())
		dfe.validar(raiz, dfe.CTE)  # XSD oficial
		return raiz

	# --- os três do ticket ---

	def test_subcontratado_sem_o_cte_da_transportadora_nao_emite(self):
		for chave in (None, cte_da_transportadora()[:-1] + "0", mdfe_da_transportadora()):
			with self.subTest(chave=chave):
				nota = self.nova_nota(**subcontratada(cte_transportadora=chave, mdfe_transportadora="Sim"))

				lida = self.como(self.eu, emissao.ler, nota)
				self.assertEqual(lida["situacao"], "Rascunho")
				self.assertIn("CT-e da transportadora", " ".join(lida["pendencias"]))
				with self.assertRaisesRegex(frappe.ValidationError, "CT-e da transportadora"):
					self.emitir(nota)
				self.enfileirar.assert_not_called()

	def test_transportadora_ja_fez_o_mdfe_sai_so_o_cte(self):
		# O MDF-e é dela: nada do que só vai no MDF-e (CIOT digitado, pagamento, seguro, CEP) é pedido.
		nota = self.nova_nota(**subcontratada(
			mdfe_transportadora="Sim", ciot=None, pagamento_pix=None, seguradora=None, averbacao=None, cep_descarga=None,
		))  # fmt: skip

		nota = self.emitir_e_processar(nota)

		self.assertEqual(nota.situacao, "Só CT-e autorizado", nota.motivo_situacao)
		self.assertIn("MDF-e desta viagem é o da transportadora", nota.motivo_situacao)
		self.assertEqual([d.tipo for d in nota.documentos], ["CT-e"])
		self.assertEqual(self.documento(nota, "CT-e").situacao, "Autorizado")
		raiz = self.cte(nota)
		self.assertEqual(raiz.findtext(".//c:ide/c:tpServ", namespaces=NS), "1")
		self.assertEqual(raiz.findtext(".//c:toma4/c:CNPJ", namespaces=NS), TRANSPORTADORA)
		self.assertEqual(raiz.findtext(".//c:vPrest/c:vTPrest", namespaces=NS), "900.00")  # o que ele recebe
		emi = raiz.find(".//c:infCTeNorm/c:docAnt/c:emiDocAnt", NS)
		self.assertEqual(emi.findtext("c:CNPJ", namespaces=NS), TRANSPORTADORA)
		self.assertEqual(emi.findtext(".//c:idDocAntEle/c:chCTe", namespaces=NS), cte_da_transportadora())
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["pendencias"], [])

	def test_o_que_falta_da_transportadora_e_dito_pelo_nome(self):
		sem_rua = {**transportadora(), "logradouro": "", "numero": "", "bairro": ""}
		for parte, falta in (
			(sem_rua, "o endereço da transportadora"),
			(None, "a transportadora (documento, nome e endereço)"),
		):
			nota = self.nova_nota(**subcontratada(mdfe_transportadora="Sim", participantes=[*nota_completa()["participantes"], *([parte] if parte else [])]))
			pendencias = self.como(self.eu, emissao.ler, nota)["pendencias"]
			self.assertIn(falta, pendencias)
			self.assertNotIn("tomador", " ".join(pendencias))

	def test_a_emissao_do_subcontratado_termina_no_cte(self):
		def estado(nome):
			na_lista = next(n for n in self.como(self.eu, notas.listar)["notas"] if n["name"] == nome)["mdfe_dela"]
			self.assertEqual(self.como(self.eu, emissao.ler, nome)["mdfe_dela"], na_lista)
			return na_lista

		nome = self.nova_nota(**subcontratada(mdfe_transportadora="Sim"))
		self.assertIsNone(estado(nome))
		self.emitir_e_processar(nome)
		self.assertEqual(estado(nome), "falta")
		self.assertIn("guardar o MDF-e da transportadora", desk.resumo(nome)["fazer"])
		self.como(self.eu, subcontratacao.guardar_mdfe, nome, mdfe_da_transportadora())
		self.assertEqual(estado(nome), "guardado")
		self.assertIn("A emissão terminou", desk.resumo(nome)["fazer"])

		# Duas descargas em dois estados: um MDF-e dela para cada.
		nome = self.varias(cte_da_transportadora(), cte_da_transportadora(), mdfe_transportadora="Sim")
		self.emitir_e_processar(nome)
		self.como(self.eu, subcontratacao.guardar_mdfe, nome, mdfe_da_transportadora())
		self.assertEqual(estado(nome), "falta")
		self.como(self.eu, subcontratacao.guardar_mdfe, nome, mdfe_da_transportadora(556))
		self.assertEqual(estado(nome), "guardado")

	def test_nao_fez_e_ele_gerencia_saem_os_dois(self):
		nota = self.emitir_e_processar(self.nova_nota(**subcontratada(mdfe_transportadora="Não, eu gerencio a viagem")))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(sorted(d.tipo for d in nota.documentos), ["CT-e", "MDF-e"])
		cte = self.documento(nota, "CT-e")
		self.assertEqual(self.cte(nota).findtext(".//c:ide/c:tpServ", namespaces=NS), "1")
		mdfe = self.documento(nota, "MDF-e")
		dfe.validar(etree.fromstring(mdfe.xml.encode()), dfe.MDFE)
		self.assertIn(cte.chave, mdfe.xml)

	# --- várias descargas (ordem de 30/12/2026) ---

	def varias(self, *ctes, viagem=goiania_para_uberlandia_e_campinas, **mudancas):
		"""A viagem de várias entregas de quem foi contratado pela transportadora: cada entrega com o CT-e dela."""
		v = viagem()
		return self.nova_nota(**{
			**v, "subcontratacao": 1, "participantes": [*v["participantes"], transportadora()], "valor_frete": 900,
			"entregas": [{**e, "cte_transportadora": c} for e, c in zip(v["entregas"], ctes, strict=True)], **mudancas,
		})  # fmt: skip

	def anteriores(self, nota):
		"""{entrega: a chave do CT-e da transportadora que foi no CT-e dela}, com o XML conferido no XSD oficial."""
		achadas = {}
		for d in nota.documentos:
			if d.tipo == "CT-e":
				raiz = etree.fromstring(d.xml.encode())
				dfe.validar(raiz, dfe.CTE)
				achadas[d.grupo] = [c.text for c in raiz.findall(".//c:docAnt//c:chCTe", NS)]
		return achadas

	def test_cada_entrega_sai_ligada_ao_cte_da_transportadora_que_a_cobre(self):
		um, outro = cte_da_transportadora(777), cte_da_transportadora(778)
		nota = self.emitir_e_processar(self.varias(um, outro, mdfe_transportadora="Sim"))

		self.assertEqual(nota.situacao, "Só CT-e autorizado", nota.motivo_situacao)
		self.assertEqual(self.anteriores(nota), {"1": [um], "2": [outro]})
		self.assertEqual({d.tipo for d in nota.documentos}, {"CT-e"})  # o MDF-e da viagem é da transportadora

	def test_um_cte_simplificado_dela_cobre_varias_entregas(self):
		dela = cte_da_transportadora()
		nota = self.emitir_e_processar(self.varias(dela, dela, mdfe_transportadora="Sim"))

		self.assertEqual(self.anteriores(nota), {"1": [dela], "2": [dela]})

	def test_a_entrega_sem_o_cte_da_transportadora_nao_emite_e_a_tela_marca_qual(self):
		lida = self.como(self.eu, emissao.ler, self.varias(cte_da_transportadora(), None, mdfe_transportadora="Sim"))

		self.assertEqual(lida["situacao"], "Rascunho")
		self.assertIn("na entrega 2, o CT-e da transportadora", " ".join(lida["pendencias"]))
		self.assertNotIn("na entrega 1", " ".join(lida["pendencias"]))
		self.assertIn("entregas.2.cte_transportadora", [c["campo"] for c in lida["campos_com_erro"]])

	def test_o_cte_de_outra_transportadora_numa_das_entregas_nao_emite(self):
		lida = self.como(self.eu, emissao.ler, self.varias(cte_da_transportadora(), cte_da_transportadora(cnpj="11222333000181"), mdfe_transportadora="Sim"))

		self.assertIn("na entrega 2, a transportadora que paga o frete", " ".join(lida["pendencias"]))

	def test_quem_gerencia_a_viagem_emite_um_mdfe_por_estado_de_descarga(self):
		nota = self.emitir_e_processar(self.varias(
			cte_da_transportadora(777), cte_da_transportadora(778), mdfe_transportadora="Não, eu gerencio a viagem"
		))  # fmt: skip

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		ctes = {d.grupo: d.chave for d in nota.documentos if d.tipo == "CT-e"}
		mdfes = {d.grupo: d.xml for d in nota.documentos if d.tipo == "MDF-e"}
		self.assertEqual(set(mdfes), {"MG", "SP"})
		self.assertIn(ctes["1"], mdfes["MG"])
		self.assertNotIn(ctes["2"], mdfes["MG"])
		self.assertIn(ctes["2"], mdfes["SP"])

	def test_coletas_em_duas_cidades_com_o_mdfe_da_transportadora_saem_os_dois_cte(self):
		um, outro = cte_da_transportadora(777), cte_da_transportadora(778)
		nota = self.emitir_e_processar(self.varias(um, outro, viagem=goiania_e_depois_anapolis_para_campinas, mdfe_transportadora="Sim"))
		self.assertEqual(self.anteriores(nota), {"1": [um]})  # em Goiânia, só a carga que já está no caminhão
		self.assertIn("Anápolis", nota.motivo_situacao)
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["proxima_coleta"], "Anápolis")

		nota = self.emitir_e_processar(nota.name)  # em Anápolis
		self.assertEqual(self.anteriores(nota), {"1": [um], "2": [outro]})
		self.assertEqual({d.tipo for d in nota.documentos}, {"CT-e"})

	def test_a_correcao_de_uma_entrega_leva_o_cte_da_transportadora_dela(self):
		um, outro = cte_da_transportadora(777), cte_da_transportadora(778)
		nota = self.emitir_e_processar(self.varias(um, outro, mdfe_transportadora="Sim"))
		cte2 = next(d.chave for d in nota.documentos if d.grupo == "2")

		nova = self.pela_fila(self.eu, correcao.preparar, nota.name, "valor_a_menos", valor=5000, chave=cte2)

		self.assertEqual(frappe.db.get_value("Nota", nova, "cte_transportadora"), outro)

	def test_a_copia_da_nota_nao_leva_o_cte_da_transportadora_de_nenhuma_entrega(self):
		nota = self.varias(cte_da_transportadora(777), cte_da_transportadora(778), mdfe_transportadora="Sim")

		copia = self.como(self.eu, emissao.copiar, nota)

		copia = frappe.get_doc("Nota", copia)
		self.assertEqual([(e.remetente, e.cte_transportadora) for e in copia.entregas], [(VENDEDOR_A, None)] * 2)

	# --- o resto das regras ---

	def test_sem_saber_se_ela_fez_o_mdfe_o_app_orienta_a_perguntar(self):
		for resposta in (None, "Não sei"):
			with self.subTest(resposta=resposta):
				nota = self.nova_nota(**subcontratada(mdfe_transportadora=resposta))

				pendencias = " ".join(self.como(self.eu, emissao.ler, nota)["pendencias"])
				self.assertIn("já fez o MDF-e desta viagem", pendencias)
				if resposta:
					self.assertIn("pergunte à transportadora", pendencias)

	def test_cte_de_outra_transportadora_que_nao_a_que_paga_nao_emite(self):
		nota = self.nova_nota(**subcontratada(mdfe_transportadora="Sim", cte_transportadora=cte_da_transportadora(cnpj="11222333000181")))

		self.assertIn("a transportadora que paga o frete", " ".join(self.como(self.eu, emissao.ler, nota)["pendencias"]))

	def test_quem_paga_e_a_transportadora(self):
		nota = self.nova_nota(**subcontratada(mdfe_transportadora="Sim", toma="0"))

		self.assertEqual(frappe.db.get_value("Nota", nota, "toma"), "4")

	def test_cte_da_transportadora_pelo_xml_pelo_pdf_e_pelo_codigo_de_barras(self):
		if not pango():
			self.skipTest("sem o Pango, o WeasyPrint não gera o PDF")
		nota = self.emitir_e_processar(self.nova_nota())
		xml = base64.b64encode(self.documento(nota, "CT-e").xml.encode()).decode()  # um CT-e de verdade, de outro
		chave = self.documento(nota, "CT-e").chave

		lido = self.como(self.eu, subcontratacao.ler_cte, arquivo=xml)
		self.assertEqual((lido["chave"], lido["erro"]), (chave, None))
		self.assertEqual(lido["tomador"]["documento"], self.emitente().cnpj)
		self.assertNotIn("valor_frete", lido)  # o valor é o que o Emitente recebe, não o do CT-e dela
		self.assertEqual(self.como(self.eu, subcontratacao.ler_cte, arquivo=pdf_com(chave))["chave"], chave)
		self.assertIsNone(self.como(self.eu, subcontratacao.ler_cte, chave=chave)["erro"])
		self.assertIn("não é de um CT-e", self.como(self.eu, subcontratacao.ler_cte, chave=mdfe_da_transportadora())["erro"])

	# --- o MDF-e da transportadora ---

	def test_busca_acha_o_mdfe_dela_pelo_cte_e_guarda_na_nota(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "busca_mdfe_ativa", 1)
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(self.nova_nota(**subcontratada(mdfe_transportadora="Sim")))

		lida = self.pela_fila(self.eu, subcontratacao.buscar_mdfe, nota.name)

		(guardado,) = lida["mdfes_da_transportadora"]
		chave = guardado["chave"]
		self.assertNotIn("xml", guardado)  # o XML sai por baixar_mdfe, não na leitura da Nota
		self.assertEqual((chave[6:20], chave[20:22]), (TRANSPORTADORA, "58"))
		self.assertTrue(dfe.chave_valida(chave, "58"))
		self.assertIn(cte_da_transportadora(), frappe.db.get_value("MDF-e da Transportadora", {"parent": nota.name}, "xml"))
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "situacao"), "Só CT-e autorizado")
		if pango():
			self.assertTrue(self.baixar(nota.name).startswith(b"%PDF"))

	def test_busca_desligada_ou_sem_achar_explica_e_nao_trava(self):
		nota = self.emitir_e_processar(self.nova_nota(**subcontratada(mdfe_transportadora="Sim")))
		frappe.db.set_single_value(adaptadores.CONFIG, "busca_mdfe_ativa", 0)
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.ValidationError, "busca do MDF-e no governo está desligada"):
			self.pela_fila(self.eu, subcontratacao.buscar_mdfe, nota.name)

		frappe.db.set_single_value(adaptadores.CONFIG, "busca_mdfe_ativa", 1)
		adaptadores.escolher_resposta("distribuicao_mdfe", "Nada achado")
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.ValidationError, "código de barras"):
			self.pela_fila(self.eu, subcontratacao.buscar_mdfe, nota.name)
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "situacao"), "Só CT-e autorizado")

	def test_mdfe_dela_pelo_codigo_de_barras_com_qr_code_de_consulta(self):
		if not pango():
			self.skipTest("sem o Pango, o WeasyPrint não gera o PDF")
		nota = self.emitir_e_processar(self.nova_nota(**subcontratada(mdfe_transportadora="Sim")))
		with self.assertRaisesRegex(frappe.ValidationError, "não confere"):
			self.como(self.eu, subcontratacao.guardar_mdfe, nota.name, chave=mdfe_da_transportadora()[:-1] + "0")

		chave = mdfe_da_transportadora()
		lida = self.como(self.eu, subcontratacao.guardar_mdfe, nota.name, chave=" ".join(chave[i : i + 4] for i in range(0, 44, 4)))

		self.assertEqual([m["chave"] for m in lida["mdfes_da_transportadora"]], [chave])
		self.assertEqual(subcontratacao.qrcode(chave), f"https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode?chMDFe={chave}&tpAmb=2")
		self.assertIn(subcontratacao.PDF_COMPLETO, subcontratacao.folha(frappe.get_doc("Nota", nota.name).mdfes_da_transportadora[0]))
		contingencia = chave[:34] + "2" + chave[35:43]
		self.assertIsNone(subcontratacao.qrcode(contingencia + dfe.digito(contingencia)))  # leva a assinatura dela
		self.assertTrue(self.baixar(nota.name).startswith(b"%PDF"))

	def test_mdfe_dela_pelo_pdf_anexado_abre_o_mesmo_pdf(self):
		if not pango():
			self.skipTest("sem o Pango, o WeasyPrint não gera o PDF")
		nota = self.nova_nota(**subcontratada())
		arquivo = pdf_com(mdfe_da_transportadora())

		lida = self.como(self.eu, subcontratacao.guardar_mdfe, nota, arquivo=arquivo)

		self.assertEqual((lida["mdfe_transportadora"], [m["chave"] for m in lida["mdfes_da_transportadora"]]), ("Sim", [mdfe_da_transportadora()]))
		self.assertEqual(self.baixar(nota), base64.b64decode(arquivo))
		self.assertNotIn("transportadora já fez", " ".join(lida["pendencias"]))  # com o dela guardado, não sai outro

	def test_o_pdf_sem_chave_de_um_estado_nao_se_junta_com_a_chave_do_outro(self):
		nota = self.varias(cte_da_transportadora(777), cte_da_transportadora(778), mdfe_transportadora="Sim")
		self.assertEqual(self.como(self.eu, emissao.ler, nota)["previstos"], "Vão sair 2 CT-e. O MDF-e é o da transportadora.")
		ilegivel = pdf_com("SEM CHAVE")

		self.como(self.eu, subcontratacao.guardar_mdfe, nota, arquivo=ilegivel)
		lida = self.como(self.eu, subcontratacao.guardar_mdfe, nota, chave=mdfe_da_transportadora(556))

		linhas = [(m["chave"] or None, bool(m["pdf"])) for m in lida["mdfes_da_transportadora"]]
		self.assertEqual(linhas, [(None, True), (mdfe_da_transportadora(556), False)])
		self.assertEqual(self.baixar(nota, mdfe=lida["mdfes_da_transportadora"][0]["name"]), base64.b64decode(ilegivel))

	def test_descargas_em_dois_estados_guardam_um_mdfe_dela_por_estado(self):
		if not pango():
			self.skipTest("sem o Pango, o WeasyPrint não gera o PDF")
		nota = self.emitir_e_processar(self.varias(cte_da_transportadora(777), cte_da_transportadora(778), mdfe_transportadora="Sim")).name
		mg, sp = mdfe_da_transportadora(555), mdfe_da_transportadora(556)
		arquivo = pdf_com(sp)

		self.como(self.eu, subcontratacao.guardar_mdfe, nota, chave=mg)
		self.como(self.eu, subcontratacao.guardar_mdfe, nota, arquivo=arquivo)
		lida = self.como(self.eu, subcontratacao.guardar_mdfe, nota, chave=mg)  # de novo: não repete

		self.assertEqual([m["chave"] for m in lida["mdfes_da_transportadora"]], [mg, sp])
		de_mg, de_sp = (m["name"] for m in lida["mdfes_da_transportadora"])
		self.assertEqual(self.baixar(nota, mdfe=de_sp), base64.b64decode(arquivo))
		self.assertNotEqual(self.baixar(nota, mdfe=de_mg), base64.b64decode(arquivo))

		lida = self.como(self.eu, subcontratacao.tirar_mdfe, nota, lida["mdfes_da_transportadora"][0]["name"])
		self.assertEqual([m["chave"] for m in lida["mdfes_da_transportadora"]], [sp])  # a chave digitada errada sai

	def test_o_pdf_sem_chave_legivel_e_a_chave_digitada_ficam_no_mesmo_mdfe(self):
		if not pango():
			self.skipTest("sem o Pango, o WeasyPrint não gera o PDF")
		nota = self.nova_nota(**subcontratada())

		self.como(self.eu, subcontratacao.guardar_mdfe, nota, arquivo=pdf_com("folha escaneada"))
		lida = self.como(self.eu, subcontratacao.guardar_mdfe, nota, chave=mdfe_da_transportadora())

		(so_um,) = lida["mdfes_da_transportadora"]
		self.assertEqual(so_um["chave"], mdfe_da_transportadora())
		self.assertTrue(so_um["pdf"])

	def test_busca_guarda_o_mdfe_dela_de_cada_estado(self):
		um, outro, alheio = cte_da_transportadora(777), cte_da_transportadora(778), cte_da_transportadora(999)

		def mdfe(numero, cte, placa="ABC1D23"):
			return (
				f'<mdfeProc xmlns="{dfe.NS_MDFE}"><MDFe><infMDFe Id="MDFe{mdfe_da_transportadora(numero)}"><veicTracao><placa>{placa}</placa>'
				f"</veicTracao><infCTe><chCTe>{cte}</chCTe></infCTe></infMDFe></MDFe></mdfeProc>"
			)

		mg, sp, de_outra_viagem = mdfe(1, um), mdfe(2, outro), mdfe(3, alheio)
		self.assertEqual(subcontratacao.escolher([mg, de_outra_viagem, sp], {um, outro}, "ABC1D23"), [mg, sp])
		self.assertEqual(subcontratacao.escolher([de_outra_viagem], {um, outro}, "ABC1D23"), [de_outra_viagem])  # pela placa
		self.assertEqual(subcontratacao.escolher([de_outra_viagem], {um, outro}, "XYZ9Z99"), [])

	def test_quem_nao_e_subcontratado_nao_guarda_mdfe_de_transportadora(self):
		nota = self.nova_nota()
		with self.assertRaisesRegex(frappe.ValidationError, "contratado por uma transportadora"):
			self.como(self.eu, subcontratacao.guardar_mdfe, nota, chave=mdfe_da_transportadora())

	def test_pedido_e_retorno_da_distribuicao_nos_xsd(self):
		pedido = subcontratacao.pedido_distribuicao(2, TRANSPORTADORA, 0)
		validar_xml(pedido, "mdfe-distdfe-1.00/distDFeInt_v1.00.xsd")
		mdfe = subcontratacao.SimuladoDistribuicao("distribuicao_mdfe")._mdfe(
			frappe._dict(name="NOTA-1", cte_transportadora=cte_da_transportadora(), veiculo=None)
		)
		zip_ = base64.b64encode(gzip.compress(mdfe.encode())).decode()
		ret = (
			f'<retDistDFeInt xmlns="{dfe.NS_MDFE}" versao="1.00"><tpAmb>2</tpAmb><verAplic>SVRS1</verAplic>'
			f"<cStat>138</cStat><xMotivo>Documento localizado</xMotivo><dhResp>2026-12-23T10:00:00</dhResp>"
			f"<ultNSU>000000000000001</ultNSU><maxNSU>000000000000001</maxNSU><loteDistDFeInt>"
			f'<docZip NSU="000000000000001" schema="procMDFe_v3.00.xsd">{zip_}</docZip></loteDistDFeInt></retDistDFeInt>'
		)
		validar_xml(ret, "mdfe-distdfe-1.00/retDistDFeInt_v1.00.xsd")

		ultimo, maximo, xmls = subcontratacao.documentos_do_lote(etree.fromstring(ret.encode()))

		self.assertEqual((ultimo, maximo, xmls), ("000000000000001", "000000000000001", [mdfe]))
		self.assertEqual(subcontratacao.escolher(xmls, {cte_da_transportadora()}, None), [mdfe])
		self.assertEqual(subcontratacao.escolher(xmls, {cte_da_transportadora(1)}, "ZZZ9Z99"), [])

	def baixar(self, nota, **qual):
		self.como(self.eu, subcontratacao.baixar_mdfe, nota, **qual)
		return frappe.local.response.filecontent
