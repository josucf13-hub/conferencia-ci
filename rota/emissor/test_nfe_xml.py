"""O XML da NF-e enviado por terceiro: assinado com A1 fictício, e o que muda, falta ou não é NF-e."""

import base64

import frappe
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree

from rota.emissor import assinatura, danfe
from rota.emissor.test_danfe import REMETENTE, chave_nfe, pdf_danfe, xml_nfe
from rota.emissor.test_emissao import Emissao
from rota.tests.certificados import gerar_a1

SENHA = "senha-ficticia"
NFE = "{http://www.portalfiscal.inf.br/nfe}"


class TestXmlDaNfe(Emissao):
	def assinada(self, xml=None, cnpj=REMETENTE):
		"""A nfeProc fictícia, assinada como a de verdade, com o digest no protocolo."""
		raiz = etree.fromstring((xml or xml_nfe(chave_nfe())).encode())
		nfe = raiz.find(f"{NFE}NFe")
		chave, certificado, _ = pkcs12.load_key_and_certificates(gerar_a1(cnpj, SENHA), SENHA.encode())
		assinatura.assinar(nfe, chave, certificado)
		raiz.find(f".//{NFE}digVal").text = nfe.findtext(".//{*}DigestValue")
		return raiz

	def ler(self, xml, *mais):
		conteudo = xml if isinstance(xml, bytes) else etree.tostring(xml, xml_declaration=True, encoding="UTF-8")
		return self.como(self.eu, danfe.ler_arquivo, base64.b64encode(conteudo).decode(), None, *mais)

	def recusa(self, xml, motivo):
		with self.assertRaisesRegex(frappe.ValidationError, motivo):
			self.ler(xml)

	def test_o_xml_traz_o_mesmo_que_o_pdf_da_mesma_nota(self):
		do_xml, do_pdf = self.ler(self.assinada()), self.como(self.eu, danfe.ler_arquivo, pdf_danfe())
		self.assertEqual((do_xml["origem"], do_pdf["origem"]), ("xml", "texto"))
		for campo in ("chave", "modalidade", "valor_carga", "valor_frete", "peso", "produto", "ncm", "sugestao"):
			self.assertEqual(do_xml[campo], do_pdf[campo], campo)
		for parte in ("remetente", "destinatario"):
			for campo in ("nome", "documento", "ie", "cep", "uf"):
				self.assertEqual(do_xml[parte][campo], do_pdf[parte][campo], campo)
		self.assertIsNone(do_xml["conferencia"]["aviso"])
		self.assertIsNone(do_xml["conferencia"]["divergencia"])
		self.assertEqual(self.ler(b"\xef\xbb\xbf" + etree.tostring(self.assinada()))["chave"], chave_nfe())  # com BOM

	def test_na_nfe_de_entrada_quem_emitiu_recebe_a_carga(self):
		saida, entrada = self.ler(self.assinada()), self.ler(self.assinada(xml_nfe(chave_nfe(), tipo="0")))
		self.assertEqual((entrada["remetente"], entrada["destinatario"]), (saida["destinatario"], saida["remetente"]))
		self.assertIsNone(entrada["conferencia"]["divergencia"])

	def test_na_importacao_o_cnpj_de_quem_emitiu_nao_vira_o_de_quem_manda(self):
		xml = xml_nfe(chave_nfe(), tipo="0").replace("<dest><CNPJ>44555666000181</CNPJ>", "<dest><idEstrangeiro>X1</idEstrangeiro>")
		self.assertIsNone(self.ler(self.assinada(xml), chave_nfe())["remetente"]["documento"])

	def test_mudou_depois_de_assinado_ou_sem_assinatura_nao_entra(self):
		mudou = self.assinada()
		mudou.find(f".//{NFE}vNF").text = "1.00"
		self.recusa(mudou, "mudou depois de assinado")
		outra_assinatura = self.assinada()
		outra_assinatura.find(".//{*}SignatureValue").text = self.assinada().findtext(".//{*}SignatureValue")
		self.recusa(outra_assinatura, "mudou depois de assinado")
		outro_id = self.assinada()
		outro_id.find(".//{*}Reference").set("URI", "#outro")
		self.recusa(outro_id, "mudou depois de assinado")
		self.recusa(xml_nfe(chave_nfe()).encode(), "sem assinatura")

	def test_sem_o_protocolo_ou_com_o_de_outra_nota_avisa_e_nao_trata_como_autorizada(self):
		sem = self.assinada()
		sem.remove(sem.find(f"{NFE}protNFe"))
		so_a_nfe = self.assinada().find(f"{NFE}NFe")
		de_outra = self.assinada()
		de_outra.find(f".//{NFE}digVal").text = "x"
		for xml in (sem, so_a_nfe, de_outra):
			lido = self.ler(xml)
			self.assertEqual(lido["chave"], chave_nfe())
			self.assertIn("não traz a autorização", lido["conferencia"]["aviso"])
		negada = self.assinada()
		negada.find(f".//{NFE}cStat").text = "110"
		self.assertIn("não autorizou", self.ler(negada)["conferencia"]["aviso"])

	def test_assinado_por_outro_cnpj_e_local_de_entrega_diferente_viram_aviso(self):
		self.assertIn("Quem assinou", self.ler(self.assinada(cnpj="44555666000181"))["conferencia"]["aviso"])
		local = "<entrega><CNPJ>44555666000181</CNPJ><xLgr>RODOVIA BR 040</xLgr><nro>KM 5</nro><xBairro>CDI</xBairro><cMun>3118601</cMun><xMun>CONTAGEM</xMun><UF>MG</UF></entrega>"
		xml = xml_nfe(chave_nfe()).replace("</dest>", f"</dest>{local}")
		self.assertIn("entregar em outro lugar: RODOVIA BR 040, KM 5, CDI, CONTAGEM, MG", self.ler(self.assinada(xml))["conferencia"]["aviso"])

	def test_chave_que_nao_bate_com_a_nota_e_chave_de_outra_folha(self):
		trocado = self.assinada(xml_nfe(chave_nfe()).replace("<nNF>1234<", "<nNF>1235<"))
		self.assertIn("o número da NF-e é 1235", self.ler(trocado)["conferencia"]["divergencia"])
		duas = self.ler(self.assinada(), chave_nfe(numero=1235))["duvida"]
		self.assertEqual([c["chave"] for c in duas], [chave_nfe(numero=1235), chave_nfe()])

	def test_arquivo_de_terceiro_nao_abre_entidade_nem_passa_do_tamanho(self):
		corpo = etree.tostring(self.assinada()).decode()
		for dtd in ('<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]>', '<!DOCTYPE a [<!ENTITY x "y">]>'):
			self.recusa((dtd + corpo.replace("PEDIDO 778", "&x;")).encode(), "não é de uma NF-e")
		self.recusa(b"<a>" + b" " * 1024 * 1024 + b"</a>", "1 MB")
		self.recusa(b"<CTe xmlns='http://www.portalfiscal.inf.br/cte'/>", "não é de uma NF-e")
		self.recusa(b"<nfeProc", "abrir este XML")
		self.recusa(b"PK\x03\x04", "Envie o XML da NF-e ou o PDF")
