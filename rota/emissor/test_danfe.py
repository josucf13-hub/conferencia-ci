"""Leitura da DANFE e sugestão de quem paga (#56), como o TAC logado: PDF de DANFE feito por um gerador de
fora (brazilfiscalreport) nos leiautes MOC 7.0 e NT 2026.010, MariaDB de verdade e o OCR simulado, que é o
mesmo falso do ambiente Simulado.
"""

import base64
import io
import time
import zlib
from datetime import datetime

import frappe
import pypdfium2
from frappe.utils import formatdate, today
from brazilfiscalreport.danfe import Danfe, DanfeConfig, DanfeLayout
from lxml import etree

from rota.emissor import danfe, dfe, emissao, ocr, subcontratacao
from rota.emissor.test_emissao import Emissao
from rota.emissor import test_empresa
from rota.nucleo import adaptadores, cadastro, isolado
from rota.nucleo.documentos import completar_cnpj

EMISSAO = datetime(2026, 12, 20)
REMETENTE = "11222333000181"
TRANSPORTADORA = "99888777000100"
LEIAUTES = (DanfeLayout.MOC_7_0, DanfeLayout.NT_2026_010)


def chave_nfe(numero=1234, cnpj=REMETENTE):
	return dfe.chave("SP", EMISSAO, cnpj, "55", 1, numero, 87654321)


def xml_nfe(chave, itens=3, mod_frete="0", transportadora=None, frete="0.00", tipo="1"):
	"""Uma NF-e fictícia autorizada (nfeProc), só com o que o gerador da DANFE lê."""
	dets = "".join(
		f"<det nItem='{i}'><prod><cProd>P{i:03d}</cProd><cEAN>SEM GTIN</cEAN>"
		f"<xProd>ARROZ TIPO {i} SACO 50KG</xProd><NCM>10063021</NCM><CFOP>6102</CFOP><uCom>SC</uCom>"
		f"<qCom>10.0000</qCom><vUnCom>{100 + i}.00</vUnCom><vProd>{(100 + i) * 10}.00</vProd>"
		f"<cEANTrib>SEM GTIN</cEANTrib><uTrib>SC</uTrib><qTrib>10.0000</qTrib><vUnTrib>{100 + i}.00</vUnTrib>"
		f"<indTot>1</indTot></prod><imposto><ICMS><ICMSSN102><orig>0</orig><CSOSN>102</CSOSN></ICMSSN102>"
		f"</ICMS></imposto></det>"
		for i in range(1, itens + 1)
	)
	total = sum((100 + i) * 10 for i in range(1, itens + 1))
	transporta = (
		f"<transporta><CNPJ>{transportadora}</CNPJ><xNome>TRANSPORTES RAPIDO LTDA</xNome><IE>123456789</IE>"
		f"<xEnder>RUA DO FRETE 10</xEnder><xMun>CAMPINAS</xMun><UF>SP</UF></transporta>"
		if transportadora
		else ""
	)
	zeros = "".join(
		f"<{t}>0.00</{t}>"
		for t in "vBC vICMS vICMSDeson vFCP vBCST vST vFCPST vFCPSTRet".split()
	)
	return f"""<?xml version="1.0" encoding="UTF-8"?>
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00"><NFe><infNFe Id="NFe{chave}" versao="4.00">
<ide><cUF>35</cUF><cNF>87654321</cNF><natOp>VENDA DE MERCADORIA</natOp><mod>55</mod><serie>1</serie>
<nNF>{int(chave[25:34])}</nNF><dhEmi>2026-12-20T10:00:00-03:00</dhEmi><tpNF>{tipo}</tpNF><idDest>2</idDest>
<cMunFG>3550308</cMunFG><tpImp>1</tpImp><tpEmis>1</tpEmis><cDV>{chave[-1]}</cDV><tpAmb>1</tpAmb>
<finNFe>1</finNFe><indFinal>0</indFinal><indPres>1</indPres><procEmi>0</procEmi><verProc>1</verProc></ide>
<emit><CNPJ>{chave[6:20]}</CNPJ><xNome>ARMAZEM GRAOS DO SUL LTDA</xNome><enderEmit><xLgr>AVENIDA DAS INDUSTRIAS</xLgr>
<nro>500</nro><xBairro>DISTRITO INDUSTRIAL</xBairro><cMun>3550308</cMun><xMun>SAO PAULO</xMun><UF>SP</UF>
<CEP>01000000</CEP></enderEmit><IE>111222333444</IE><CRT>1</CRT></emit>
<dest><CNPJ>44555666000181</CNPJ><xNome>MERCADO BOM PRECO LTDA</xNome><enderDest><xLgr>RUA DAS FLORES</xLgr>
<nro>45</nro><xBairro>CENTRO</xBairro><cMun>3106200</cMun><xMun>BELO HORIZONTE</xMun><UF>MG</UF>
<CEP>30110000</CEP></enderDest><indIEDest>1</indIEDest><IE>0623079040081</IE></dest>
{dets}<total><ICMSTot>{zeros}<vProd>{total}.00</vProd><vFrete>{frete}</vFrete><vSeg>0.00</vSeg><vDesc>0.00</vDesc>
<vII>0.00</vII><vIPI>0.00</vIPI><vIPIDevol>0.00</vIPIDevol><vPIS>0.00</vPIS><vCOFINS>0.00</vCOFINS>
<vOutro>0.00</vOutro><vNF>{total}.00</vNF></ICMSTot></total>
<transp><modFrete>{mod_frete}</modFrete>{transporta}<vol><qVol>10</qVol><esp>SACO</esp><pesoL>500.000</pesoL>
<pesoB>512.500</pesoB></vol></transp><infAdic><infCpl>PEDIDO 778</infCpl></infAdic></infNFe></NFe>
<protNFe versao="4.00"><infProt><tpAmb>1</tpAmb><verAplic>SP</verAplic><chNFe>{chave}</chNFe>
<dhRecbto>2026-12-20T10:00:00-03:00</dhRecbto><nProt>135260000000001</nProt><digVal>x</digVal><cStat>100</cStat>
<xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe></nfeProc>"""


def pdf_danfe(leiaute=DanfeLayout.NT_2026_010, chave=None, **kwargs):
	"""A DANFE em PDF, em base64, como a tela manda."""
	xml = xml_nfe(chave or chave_nfe(), **kwargs)
	return base64.b64encode(bytes(Danfe(xml=xml.encode(), config=DanfeConfig(layout=leiaute)).output())).decode()


def escaneado(arquivo):
	"""A mesma DANFE impressa e escaneada: só imagem, sem texto."""
	pdf = pypdfium2.PdfDocument(base64.b64decode(arquivo))
	saida = io.BytesIO()
	pdf[0].render(scale=2).to_pil().convert("RGB").save(saida, "PDF")
	return base64.b64encode(saida.getvalue()).decode()


def pdf_cru(conteudo, paginas=1):
	"""Um PDF mínimo em que todas as páginas repetem o mesmo `conteudo`, comprimido."""
	fluxo = zlib.compress(conteudo, 9)
	folhas = b" ".join(b"%d 0 R" % (5 + i) for i in range(paginas))
	folha = b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 3 0 R/Resources<</Font<</F1 4 0 R>>>>>>"
	pdf, posicoes = b"%PDF-1.4\n", []
	for i, objeto in enumerate([
		b"<</Type/Catalog/Pages 2 0 R>>",
		b"<</Type/Pages/Kids[" + folhas + b"]/Count %d>>" % paginas,
		b"<</Length %d/Filter/FlateDecode>>\nstream\n" % len(fluxo) + fluxo + b"\nendstream",
		b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
		*[folha] * paginas,
	], 1):  # fmt: skip
		posicoes.append(len(pdf))
		pdf += b"%d 0 obj\n" % i + objeto + b"\nendobj\n"
	tabela = b"".join(b"%010d 00000 n \n" % p for p in posicoes)
	fim = b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(posicoes) + 1, len(pdf))
	return pdf + b"xref\n0 %d\n0000000000 65535 f \n" % (len(posicoes) + 1) + tabela + fim


class TestDanfe(Emissao):
	"""Usa o caminhoneiro com CNPJ, a Nota e a emissão do test_emissao."""

	def ler(self, arquivo, ator=None, nota=None):
		return self.como(ator or self.eu, danfe.ler_arquivo, arquivo, nota)

	# --- PDF com texto ---

	def test_pdf_da_danfe_preenche_os_campos_nos_dois_leiautes(self):
		for leiaute in LEIAUTES:
			with self.subTest(leiaute=leiaute):
				lido = self.ler(pdf_danfe(leiaute))
				self.assertEqual(lido["origem"], "texto")
				self.assertEqual(lido["chave"], chave_nfe())
				self.assertIsNone(lido["conferencia"]["erro"])
				self.assertEqual(
					lido["remetente"],
					{
						"nome": "ARMAZEM GRAOS DO SUL LTDA", "documento": REMETENTE, "ie": "111222333444",
						"logradouro": "AVENIDA DAS INDUSTRIAS", "numero": "500", "complemento": None,
						"bairro": "DISTRITO INDUSTRIAL", "cep": "01000000", "municipio": "SAO PAULO", "uf": "SP",
					},
				)  # fmt: skip
				self.assertIsNone(lido["valor_frete"])  # zero na DANFE não é frete de graça: a tela pergunta
				self.assertEqual(
					lido["destinatario"],
					{
						"nome": "MERCADO BOM PRECO LTDA", "documento": "44555666000181", "logradouro": "RUA DAS FLORES",
						"numero": "45", "complemento": None, "bairro": "CENTRO", "cep": "30110000",
						"municipio": "BELO HORIZONTE", "uf": "MG", "ie": "0623079040081",
					},
				)  # fmt: skip
				self.assertEqual(lido["transportador"], {})
				self.assertEqual((lido["valor_carga"], lido["peso"]), (3060.0, 512.5))
				self.assertEqual((lido["produto"], lido["ncm"]), ("ARROZ TIPO 3 SACO 50KG", "10063021"))
				self.assertEqual(lido["sugestao"]["toma"], "0")  # modalidade 0: o remetente

	def test_o_valor_do_frete_da_danfe_vem_como_sugestao(self):
		for leiaute in LEIAUTES:
			with self.subTest(leiaute=leiaute):
				self.assertEqual(self.ler(pdf_danfe(leiaute, frete="1250.50"))["valor_frete"], 1250.5)

	def test_com_a_danfe_e_o_cadastro_a_nota_pergunta_so_o_que_nao_esta_neles(self):
		"""Os campos da tela "Falta só isto" na primeira e na segunda Nota, com o corpo que o formulário manda depois da leitura."""

		def perguntas():
			lida = self.ler(pdf_danfe(LEIAUTES[0], frete="1250.50"))
			de, para = lida["remetente"], lida["destinatario"]
			nota = self.como(
				self.eu, emissao.salvar, nfes=[{"chave": lida["chave"]}],
				participantes=[{"papel": "Remetente", **de}, {"papel": "Destinatário", **para}],
				origem_municipio=de["municipio"], origem_uf=de["uf"], cep_carga=de["cep"],
				destino_municipio=para["municipio"], destino_uf=para["uf"], cep_descarga=para["cep"],
				produto=lida["produto"], ncm=lida["ncm"], valor_carga=lida["valor_carga"], peso=lida["peso"],
				toma="0", tipo_carga="05", seguro_responsavel="1",
			)  # fmt: skip
			return {c["campo"] for c in nota["campos_com_erro"]}

		frappe.db.set_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"usuario": self.eu.usuario})}, "pix", "pix-ficticio@exemplo.test")
		frappe.db.commit()  # nosemgrep
		sempre = {"valor_frete", "ciot"}  # quem gerou o CIOT já vem com quem paga o frete; a averbação vem depois do CT-e, da seguradora (#85)
		self.assertEqual(perguntas(), sempre | {"seguradora", "seguradora_cnpj", "apolice"})
		self.como(self.eu, cadastro.salvar_apolice, "SEGURADORA FICTICIA", "55666777000181", "APOL123")
		self.assertEqual(perguntas(), sempre)

	def test_o_quadro_do_emitente_nos_formatos_dos_emissores(self):
		casos = {
			("RUA X, 1200 - CENTRO", "CAMPINAS - SP - CEP: 13010-000", "Fone: (19) 3333-4444"):
				("RUA X", "1200", None, "CENTRO", "13010000", "CAMPINAS", "SP"),
			("Rod. BR 153 KM 12, S/N, Galpão 3", "Distrito Agroindustrial", "Anápolis/GO CEP 75132-020 Fone/Fax 62 33334444"):
				("Rod. BR 153 KM 12", "S/N", "Galpão 3", "Distrito Agroindustrial", "75132020", "Anápolis", "GO"),
			("AV. DOS ESTADOS, 77, SANTA LUZIA, BELO HORIZONTE, MG, 30110-000", "www.empresa.com.br nfe@empresa.com.br"):
				("AV. DOS ESTADOS", "77", None, "SANTA LUZIA", "30110000", "BELO HORIZONTE", "MG"),
			("IMPORTADORA E EXPORTADORA LTDA", "RUA Y, 5", "BAIRRO NOVO", "GOIANIA - GO"):
				("RUA Y", "5", None, "BAIRRO NOVO", None, "GOIANIA", "GO"),
			("PRAÇA DA SÉ 10", "SÉ", "01001-000 SÃO PAULO SP"): ("PRAÇA DA SÉ", "10", None, "SÉ", "01001000", "SÃO PAULO", "SP"),
		}  # fmt: skip
		campos = ("logradouro", "numero", "complemento", "bairro", "cep", "municipio", "uf")
		for linhas, esperado in casos.items():
			with self.subTest(linhas=linhas):
				self.assertEqual(danfe.endereco_do_emitente(linhas), dict(zip(campos, esperado, strict=True)))
		# Sem cidade do IBGE no quadro, só o CEP: o resto do texto pode ser qualquer coisa, e o app acha pelo CEP.
		self.assertEqual(danfe.endereco_do_emitente(["QUALQUER COISA 10", "CIDADE QUE NAO EXISTE - SP 01000-000"]), {"cep": "01000000"})
		self.assertEqual(danfe.endereco_do_emitente([]), {})

	def test_danfe_de_tres_paginas_traz_todos_os_itens(self):
		for leiaute in LEIAUTES:
			with self.subTest(leiaute=leiaute):
				lido = self.ler(pdf_danfe(leiaute, itens=60))
				self.assertGreaterEqual(len(pypdfium2.PdfDocument(base64.b64decode(pdf_danfe(leiaute, itens=60)))), 2)
				self.assertEqual([i["descricao"] for i in lido["itens"]], [f"ARROZ TIPO {i} SACO 50KG" for i in range(1, 61)])
				self.assertEqual(sum(i["valor"] for i in lido["itens"]), lido["valor_carga"])
				self.assertEqual(lido["produto"], "ARROZ TIPO 60 SACO 50KG")  # o item de maior valor

	def test_pdf_pequeno_que_estoura_ao_abrir_e_recusado_sem_prender_o_servidor(self):
		"""`process_time` não conta o processo filho, que é quem abre o arquivo e morre no teto."""
		bomba = pdf_cru(b"BT /F1 8 Tf 10 700 Td " + b"(ab cd) Tj " * 1_000_000 + b"ET")
		self.assertLess(len(bomba), 50_000)
		for ler in (danfe.ler_texto, lambda pdf: subcontratacao._chave_do_pdf(pdf, "58")):
			antes = time.process_time()
			with self.assertRaisesRegex(frappe.ValidationError, "Não conseguimos abrir este PDF"):
				ler(bomba)
			self.assertLess(time.process_time() - antes, 1)

	def test_pdf_de_muitas_paginas_le_so_as_primeiras(self):
		pdf = isolado.abrir("textos", pdf_cru(b"BT /F1 8 Tf 10 700 Td (ab cd) Tj ET", paginas=50))
		self.assertEqual(pdf, {"paginas": ["ab cd"] * isolado.PAGINAS, "cortado": True})

	def test_danfe_com_mais_paginas_do_que_as_lidas_deixa_o_produto_para_a_pessoa(self):
		lido = self.ler(pdf_danfe(itens=400))
		self.assertEqual(lido["chave"], chave_nfe())
		self.assertGreater(lido["valor_carga"], 0)
		self.assertIsNone(lido["produto"])  # o item de maior valor está nas páginas que ninguém leu

	# --- quem paga ---

	def test_transportadora_diferente_do_tac_e_subcontratacao(self):
		lido = self.ler(pdf_danfe(mod_frete="1", transportadora=TRANSPORTADORA))
		self.assertEqual(lido["transportador"], {"nome": "TRANSPORTES RAPIDO LTDA", "documento": TRANSPORTADORA})
		self.assertTrue(lido["sugestao"]["subcontratacao"])
		self.assertEqual(lido["sugestao"]["toma"], "4")
		self.assertEqual(lido["sugestao"]["tomador"]["documento"], TRANSPORTADORA)

	def test_nfe_de_entrada_avisa_para_conferir_quem_manda_e_quem_recebe(self):
		for leiaute in LEIAUTES:
			with self.subTest(leiaute=leiaute):
				self.assertIn("NF-e de entrada", self.ler(pdf_danfe(leiaute, tipo="0"))["conferencia"].get("aviso", ""))
				self.assertNotIn("aviso", self.ler(pdf_danfe(leiaute))["conferencia"])

	def test_transportadora_que_manda_ou_recebe_a_carga_nao_e_subcontratacao(self):
		"""A fábrica que entrega com frete próprio sai no quadro da transportadora: ela não contratou o caminhoneiro como transportadora."""
		for documento, modalidade, toma in ((REMETENTE, "0", "0"), ("44555666000181", "1", "3")):
			with self.subTest(documento=documento):
				lido = self.ler(pdf_danfe(mod_frete=modalidade, transportadora=documento))
				self.assertEqual((lido["sugestao"]["subcontratacao"], lido["sugestao"]["toma"]), (False, toma))

	def test_transportadora_igual_ao_tac_segue_a_modalidade(self):
		lido = self.ler(pdf_danfe(mod_frete="1", transportadora=self.emitente().cnpj))
		self.assertFalse(lido["sugestao"]["subcontratacao"])
		self.assertEqual(lido["sugestao"]["toma"], "3")  # modalidade 1: o destinatário
		self.assertEqual(lido["sugestao"]["motivo"], "Pela DANFE, quem paga o frete é o destinatário.")

	def test_a_filial_da_mesma_transportadora_nao_e_subcontratacao(self):
		filial = completar_cnpj(self.emitente().cnpj[:8] + "0099")
		sugestao = self.ler(pdf_danfe(mod_frete="1", transportadora=filial))["sugestao"]
		self.assertEqual((sugestao["subcontratacao"], sugestao["toma"]), (False, "3"))

	def test_outra_modalidade_pergunta(self):
		for modalidade in ("2", "9"):
			with self.subTest(modalidade=modalidade):
				lido = self.ler(pdf_danfe(mod_frete=modalidade))
				self.assertEqual(lido["modalidade"], modalidade)
				self.assertIsNone(lido["sugestao"]["toma"])
				self.assertEqual(lido["sugestao"]["motivo"], danfe.PERGUNTA)

	def test_sugestao_de_novo_depois_que_a_pessoa_corrige(self):
		sugerir = danfe.sugerir_quem_paga
		self.assertEqual(self.como(self.eu, sugerir, modalidade="1")["toma"], "3")
		self.assertEqual(self.como(self.eu, sugerir, modalidade="0", transportador_documento="")["toma"], "0")
		self.assertTrue(self.como(self.eu, sugerir, modalidade="0", transportador_documento="99.888.777/0001-00")["subcontratacao"])

	# --- PDF sem texto e arquivos que não servem ---

	def test_pdf_escaneado_cai_no_ocr(self):
		lido = self.ler(escaneado(pdf_danfe()))
		self.assertEqual(lido["origem"], "ocr")
		self.assertEqual(lido["chave"], ocr.OcrSimulado.CHAVE)
		self.assertIsNone(lido["conferencia"]["erro"])
		self.assertEqual(lido["marca"], adaptadores.MARCA)

		adaptadores.escolher_resposta("ocr", "Não leu")
		with self.assertRaisesRegex(frappe.ValidationError, "Não achamos a chave"):
			self.ler(escaneado(pdf_danfe()))

	def test_arquivo_que_nao_e_pdf_e_recusado(self):
		for arquivo in ("", base64.b64encode(b"<html>nota</html>").decode(), "%%%"):
			with self.subTest(arquivo=arquivo), self.assertRaisesRegex(frappe.ValidationError, "Envie o XML"):
				self.ler(arquivo)

	def test_pdf_com_duas_danfes_pede_uma_de_cada_vez(self):
		from pypdf import PdfReader, PdfWriter

		saida, escritor = io.BytesIO(), PdfWriter()
		for numero in (1, 2):
			escritor.append(PdfReader(io.BytesIO(base64.b64decode(pdf_danfe(chave=chave_nfe(numero))))))
		escritor.write(saida)
		with self.assertRaisesRegex(frappe.ValidationError, "mais de uma DANFE"):
			self.ler(base64.b64encode(saida.getvalue()).decode())

	# --- a chave do código de barras ---

	def conferir(self, chave, nota=None, ator=None):
		return self.como(ator or self.eu, danfe.conferir_chave, chave, nota)

	def test_chave_com_digito_errado_ou_de_outro_documento_e_avisada(self):
		certa = chave_nfe()
		errada = certa[:43] + str((int(certa[43]) + 1) % 10)
		self.assertIn("último número", self.conferir(errada)["erro"])
		self.assertIn("44 posições", self.conferir(certa[:40])["erro"])
		cte = dfe.chave("SP", EMISSAO, REMETENTE, "57", 1, 1, 1)
		self.assertIn("não é de uma NF-e", self.conferir(cte)["erro"])
		self.assertIsNone(self.conferir(" ".join(certa[i : i + 4] for i in range(0, 44, 4)))["erro"])

	def test_chave_com_cnpj_alfanumerico_confere_e_fica_na_nota(self):
		chave = chave_nfe(cnpj="12ABC34501DE35")
		self.assertIsNone(self.conferir(chave.lower())["erro"])
		nota = self.nova_nota(nfes=[{"chave": chave}])
		self.assertEqual(frappe.get_doc("Nota", nota).nfes[0].chave, chave)

	def test_chave_que_ja_esta_em_outra_nota_e_avisada(self):
		chave = chave_nfe()
		nota = self.nova_nota(nfes=[{"chave": chave}])
		self.assertEqual(self.conferir(chave)["outra_nota"], nota)
		hoje = formatdate(today(), "dd/MM/yyyy")
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(
			self.conferir(chave)["aviso"],
			f"Esta NF-e já está na sua Nota de {doc.origem_municipio} para {doc.destino_municipio}, criada em {hoje}.",
		)
		doc.db_set({"origem_municipio": None, "destino_municipio": None})
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.conferir(chave)["aviso"], f"Esta NF-e já está em outra Nota sua, criada em {hoje}.")
		self.assertIsNone(self.conferir(chave, nota)["outra_nota"])  # a própria Nota não conta
		outro = self.tac_cnpj()
		self.assertIsNone(self.conferir(chave, ator=outro)["outra_nota"])  # nem a Nota de outro TAC aparece

	def test_chave_repetida_na_mesma_nota_e_recusada(self):
		chave = chave_nfe()
		nota = self.nova_nota(nfes=[{"chave": chave}])
		self.assertEqual(self.conferir(chave, nota)["erro"], "Esta NF-e já está nesta Nota.")
		self.assertIsNone(self.conferir(chave_nfe(numero=2), nota)["erro"])  # outra NF-e segue

		nota = self.nova_nota(nfes=[{"chave": chave}, {"chave": chave.lower()}])  # digitada duas vezes
		self.assertIn(f"cada NF-e uma vez só (a {chave} está repetida)", emissao.ler(nota)["pendencias"])

	# --- carga sem NF-e ---

	def test_carga_sem_nfe_sai_como_declaracao(self):
		nota = self.nova_nota(nfes=[])
		self.assertIn("descrição da carga sem NF-e", " ".join(emissao.ler(nota)["pendencias"]))

		nota = self.nova_nota(nfes=[], declaracao="MUDANCA RESIDENCIAL: MOVEIS E CAIXAS")
		feita = self.emitir_e_processar(nota)
		self.assertEqual(feita.situacao, "Autorizada")
		cte = etree.fromstring(self.documento(feita, "CT-e").xml.encode())
		ns = {"c": dfe.NS_CTE}
		self.assertEqual(cte.findtext(".//c:infDoc/c:infOutros/c:tpDoc", namespaces=ns), "00")
		self.assertEqual(
			cte.findtext(".//c:infDoc/c:infOutros/c:descOutros", namespaces=ns), "MUDANCA RESIDENCIAL: MOVEIS E CAIXAS"
		)
		self.assertIsNone(cte.find(".//c:infNFe", namespaces=ns))


class TestDanfeDaEmpresa(test_empresa.TestEmpresa):
	def test_transportadora_igual_a_empresa_da_equipe_segue_a_modalidade(self):
		gestor = self.gestor()
		operador = self.convidado(gestor, pode_emitir=1)
		cnpj = frappe.db.get_value("Empresa", gestor.empresa, "cnpj")
		for ator in (gestor, operador):
			with self.subTest(papel="gestor" if ator is gestor else "operador"):
				lido = self.como(ator, danfe.ler_arquivo, pdf_danfe(mod_frete="0", transportadora=cnpj))
				self.assertFalse(lido["sugestao"]["subcontratacao"])
				self.assertEqual(lido["sugestao"]["toma"], "0")


# Os testes do test_empresa rodam lá; aqui só os passos dele.
for _nome in [n for n in vars(test_empresa.TestEmpresa) if n.startswith("test_")]:
	setattr(TestDanfeDaEmpresa, _nome, None)
