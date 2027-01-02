"""Frete dentro da cidade (#66): sai a NFS-e pelo Emissor Nacional, sem CT-e nem MDF-e. MariaDB de verdade,
a DPS assinada com o A1 fictício do Emitente e validada no XSD oficial 1.02, e o simulador do Emissor
Nacional, que é o mesmo falso do ambiente Simulado.
"""

import base64
import gzip
import io
import json
import ssl
import threading
import zipfile
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import frappe
import frappe.utils
from cryptography import x509
from frappe.tests import IntegrationTestCase
from cryptography.hazmat.primitives.serialization import Encoding
from lxml import etree

from pypdfium2 import PdfDocument

from rota.emissor import assinatura, autorizadores, danfse, emissao, eventos, guarda, nfse, notas, rejeicoes, test_eventos, tributos
from rota.emissor.test_autorizadores import cadeia_do_servidor
from rota.emissor.test_dfe import verificar
from rota.emissor.test_emissao import Emissao, endereco, nota_completa
from rota.emissor.test_subcontratacao import cte_da_transportadora, transportadora
from rota.emissor.montador import Montador
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores, aparelho, cadastro, certificado
from rota.nucleo.test_aparelho import Navegador
from rota.tests.certificados import CONFIG, OID_CNPJ, cadeia
from rota.tests.escritas import aparece

NS = {"n": nfse.NS}
ESQUEMA_DA_NFSE = "nfse-1.02-20261208/NFSe_v1.02.xsd"
JUSTIFICATIVA = "Frete desfeito por quem contratou"
DESISTIU = {"codigo": "2", "justificativa": JUSTIFICATIVA}  # serviço não prestado


def na_cidade(**mudancas):
	"""Um frete de Goiânia a Goiânia: o destinatário também em Goiânia."""
	return {
		"destino_cod_mun": "5208707", "destino_municipio": "Goiânia", "destino_uf": "GO",
		"participantes": [
			{"papel": "Remetente", "documento": "33444555000181", "ie": "102233446", "nome": "REMETENTE FICTICIO",
			 **endereco()},
			{"papel": "Destinatário", "documento": "44555666000181", "ie": "0012345670053",
			 "nome": "DESTINATARIO FICTICIO", **endereco(cep="74100000")},
		],
		"cep_descarga": "74100-000",
		**mudancas,
	}  # fmt: skip


def nfse_completa(xml):
	"""A NFS-e do simulador com o que a Sefin Nacional calcula (ISS, IBS e CBS), na ordem do leiaute 1.02."""
	raiz = etree.fromstring(xml.encode())
	inf = raiz[0]
	valores = inf.find("{*}valores")
	liquido = valores.find("{*}vLiq")
	for tag, valor in (("vBC", "1500.00"), ("pAliqAplic", "2.00"), ("vISSQN", "30.00")):
		el = etree.Element(f"{{{nfse.NS}}}{tag}")
		el.text = valor
		liquido.addprevious(el)
	liquido.text = "1500.00"
	valores.addnext(etree.fromstring(
		f"""<IBSCBS xmlns="{nfse.NS}"><cLocalidadeIncid>5208707</cLocalidadeIncid><xLocalidadeIncid>GOIANIA</xLocalidadeIncid>
		<valores><vBC>1470.00</vBC><uf><pIBSUF>0.10</pIBSUF><pAliqEfetUF>0.10</pAliqEfetUF></uf>
		<fed><pCBS>0.90</pCBS><pAliqEfetCBS>0.90</pAliqEfetCBS></fed></valores>
		<totCIBS><vTotNF>1514.70</vTotNF><gIBS><vIBSTot>1.47</vIBSTot><gIBSUFTot><vIBSUF>1.47</vIBSUF></gIBSUFTot></gIBS>
		<gCBS><vCBS>13.23</vCBS></gCBS></totCIBS></IBSCBS>"""
	))  # fmt: skip
	return etree.tostring(raiz).decode()


class TestNFSe(Emissao):
	ISS = 2  # a alíquota da cidade no servidor falso; o IBS e a CBS são os da resposta gravada da Calculadora
	pedir = test_eventos.TestEventos.pedir  # a ação da Nota como o app faz, assinada pelo aparelho (#60)

	def setUp(self):
		super().setUp()
		for integracao in ("emissor_nacional", "calculadora"):
			self.addCleanup(adaptadores.escolher_resposta, integracao, adaptadores.simulador(integracao).respostas[0])

	def dps(self, documento):
		raiz = etree.fromstring(documento.xml.encode())
		return raiz, raiz.find("n:infDPS", NS)

	def test_frete_na_mesma_cidade_gera_nfse_sem_cte_nem_mdfe(self):
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.tipo for d in nota.documentos], ["NFS-e"])  # sem CT-e nem MDF-e
		documento = self.documento(nota, "NFS-e")
		self.assertEqual((documento.situacao, documento.serie, documento.numero), ("Autorizado", 1, 1))
		validar_xml(documento.xml.encode(), "nfse-1.02-20261208/DPS_v1.02.xsd")  # XSD oficial, com a assinatura
		emitente = self.emitente()
		pem = frappe.db.get_value("Certificado", emitente.certificado, "certificado_pem")
		verificar(documento.xml.encode(), x509.load_pem_x509_certificate(pem.encode()))  # o A1 do próprio Emitente
		_raiz, inf = self.dps(documento)
		# Id da DPS: município emissor, 2 (CNPJ), CNPJ, série com 5 e número com 15 posições.
		self.assertEqual(inf.get("Id"), f"DPS52087072{emitente.cnpj}{'1':0>5}{'1':0>15}")
		self.assertEqual(documento.chave, inf.get("Id")[3:])
		self.assertEqual(inf.findtext("n:serv/n:locPrest/n:cLocPrestacao", namespaces=NS), "5208707")
		self.assertEqual(inf.findtext("n:serv/n:cServ/n:cTribNac", namespaces=NS), "160201")  # LC 116, item 16.02
		self.assertEqual(inf.findtext("n:prest/n:CNPJ", namespaces=NS), emitente.cnpj)
		self.assertEqual(inf.findtext("n:toma/n:CNPJ", namespaces=NS), "33444555000181")  # quem paga: o remetente
		self.assertEqual(inf.findtext("n:valores/n:vServPrest/n:vServ", namespaces=NS), "1500.00")
		self.assertEqual(inf.findtext("n:prest/n:regTrib/n:opSimpNac", namespaces=NS), "3")  # CRT 1: ME ou EPP
		self.assertIsNone(inf.find("n:valores/n:trib/n:tribMun/n:pAliq", NS))  # município do convênio: a Sefin aplica
		self.assertIn("CIOT 123456789012", inf.findtext("n:serv/n:infoCompl/n:xInfComp", namespaces=NS))
		self.assertEqual(len(documento.protocolo), 50)  # a chave de acesso da NFS-e
		self.assertEqual(frappe.db.get_value("Emitente", emitente.name, "ultimo_numero_dps"), 1)

	def test_so_um_trecho_dentro_da_cidade_a_nfse_sai_contra_a_transportadora(self):
		"""Quem paga é também quem entrega (Expedidor) ou recebe (Recebedor) a carga no trecho."""
		dados = na_cidade()
		for papel in ("Expedidor", "Recebedor"):
			ponta = {**transportadora(), "papel": papel}
			nota = self.emitir_e_processar(self.nova_nota(**{
				**dados, "subcontratacao": 1, "trecho": 1, "cte_transportadora": cte_da_transportadora(), "valor_frete": 900,
				"mdfe_transportadora": "Não, eu gerencio a viagem", "participantes": [*dados["participantes"], transportadora(), ponta],
			}))  # fmt: skip
			self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
			_raiz, inf = self.dps(self.documento(nota, "NFS-e"))
			self.assertEqual(inf.findtext("n:toma/n:CNPJ", namespaces=NS), transportadora()["documento"], papel)

	def test_cada_regime_leva_o_que_a_sefin_nacional_exige(self):
		"""Anexo I da NFS-e v1.02: total dos tributos (E0710, E0712 e E0713), NBS (E0322), cIndOp (E0859 e E0860) e IBS e CBS (E0855)."""
		casos = (  # regime, alíquota do Simples, já em 2027, total dos tributos, tem IBS e CBS
			("1", 0, False, {"pTotTribSN": "6.00"}, False),
			("1", 7.3, True, {"pTotTribSN": "7.30"}, True),
			("4", 0, False, {"indTotTrib": "0"}, False),
			("4", 0, True, {"indTotTrib": "0"}, True),
			("3", 0, False, {"pTotTribFed": "0.90", "pTotTribEst": "0.10", "pTotTribMun": f"{self.ISS}.00"}, True),  # ADCT, art. 125
			("3", 0, True, {"pTotTribFed": "11.20", "pTotTribEst": "0.05", "pTotTribMun": f"{self.ISS}.05"}, True),
		)
		emitente = frappe.db.get_value("Nota", self.nova_nota(**na_cidade()), "emitente")
		for regime, aliquota, em_2027, total, com_ibs in casos:
			with self.subTest(regime=regime, em_2027=em_2027), patch.object(tributos, "ANO_2027", date(2026 if em_2027 else 2099, 1, 1)):
				frappe.db.set_value("Emitente", emitente, {"regime": regime, "aliquota_simples": aliquota})
				nota = self.emitir_e_processar(self.nova_nota(**na_cidade(tipo_carga="05")))
				self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
				documento = self.documento(nota, "NFS-e")
				validar_xml(documento.xml.encode(), "nfse-1.02-20261208/DPS_v1.02.xsd")
				_raiz, inf = self.dps(documento)
				folhas = [e for e in inf.find("n:valores/n:trib/n:totTrib", NS).iter() if not len(e)]
				self.assertEqual({etree.QName(e).localname: e.text for e in folhas}, total)
				self.assertEqual(inf.findtext("n:serv/n:cServ/n:cNBS", namespaces=NS), "105011210" if com_ibs else None)
				self.assertEqual(inf.findtext("n:IBSCBS/n:cIndOp", namespaces=NS), "070101" if com_ibs else None)

	def test_quem_emite_nao_pode_ser_quem_paga_a_nfse(self):
		nota = self.nova_nota(**na_cidade())
		cnpj = frappe.db.get_value("Emitente", frappe.db.get_value("Nota", nota, "emitente"), "cnpj")
		doc = frappe.get_doc("Nota", nota)
		doc.participante({"0": "Remetente", "3": "Destinatário", "4": "Tomador"}[doc.toma]).documento = cnpj
		self.assertIn("a NFS-e não aceita o próprio emitente", str(doc.pendencias()))  # E0202

	def test_nfse_sem_ciot_avisa_emite_e_aceita_o_numero_depois(self):
		nota = self.nova_nota(**na_cidade(ciot="", ciot_documento=""))
		lida = self.como(self.eu, emissao.ler, nota)
		self.assertEqual(lida["pendencias"], [])  # o CIOT não segura a NFS-e
		self.assertIn("obrigatório", lida["ciot_aviso"]["texto"])
		self.assertIn("quem contratou", lida["ciot_aviso"]["texto"])
		self.assertIn("Soja em grãos em Goiânia", lida["ciot_aviso"]["mensagem"])  # a mensagem pronta

		emitida = self.emitir_e_processar(nota)

		self.assertEqual(emitida.situacao, "Autorizada", emitida.motivo_situacao)
		self.assertNotIn("CIOT", self.documento(emitida, "NFS-e").xml)
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "NFS-e sem CIOT", "referencia_nome": nota}))
		self.como(self.eu, emissao.salvar, nota=nota, ciot="1234.5678.9012", ciot_documento="33.444.555/0001-81")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		depois = self.como(self.eu, emissao.ler, nota)
		self.assertEqual((depois["situacao"], depois["ciot"], depois["ciot_documento"]), ("Autorizada", "123456789012", "33444555000181"))
		self.assertIsNone(depois["ciot_aviso"])
		self.como(self.eu, emissao.salvar, nota=nota, valor_frete=2000)
		self.assertEqual(frappe.db.get_value("Nota", nota, "valor_frete"), 1500)  # o resto da Nota autorizada não muda

	def test_o_ciot_da_nfse_entra_mesmo_com_o_caminhao_ja_fora_do_cadastro(self):
		self.como(self.eu, cadastro.salvar_veiculo, tipo="Reboque", placa="RBQ1A11", tara=7000, cap_kg=30000, tp_car="02", uf="GO", proprietario_sou_eu=1)
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade(ciot="", ciot_documento=""))).name
		doc = frappe.get_doc("Nota", nota)
		for veiculo in (doc.veiculo, doc.reboques[0].reboque):
			self.como(self.eu, cadastro.remover_veiculo, veiculo)
		frappe.db.commit()  # nosemgrep
		lida = self.como(self.eu, emissao.salvar, nota=nota, ciot="123456789012", ciot_documento="33444555000181")
		self.assertEqual((lida["situacao"], lida["ciot"]), ("Autorizada", "123456789012"))

	def test_contratante_pessoa_fisica_recebe_a_mensagem_de_que_ele_gera_o_ciot(self):
		pf = {"documento": "52998224725", "nome": "CONTRATANTE FICTICIO", "ie": ""}
		participantes = nota_completa()["participantes"]
		participantes = [{**p, **pf} if p["papel"] == "Remetente" else p for p in participantes]
		for dados in (na_cidade(ciot="", ciot_documento="", participantes=participantes), {"ciot": "", "participantes": participantes}):
			aviso = self.como(self.eu, emissao.ler, self.nova_nota(**dados))["ciot_aviso"]
			self.assertIn("a pessoa física que contrata caminhoneiro também precisa gerar", aviso["mensagem"])
		self.assertIn("a Nota sai quando você digitar o número", aviso["texto"])  # entre cidades, sem CIOT não sai
		self.assertIsNone(self.como(self.eu, emissao.ler, self.nova_nota(ciot=""))["ciot_aviso"])

	def regime_normal(self):
		frappe.db.set_value("Emitente", self.emitente().name, "regime", "3")
		frappe.db.commit()  # nosemgrep

	def test_regime_normal_leva_cst_e_classificacao_da_calculadora(self):
		self.regime_normal()
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		_raiz, inf = self.dps(self.documento(nota, "NFS-e"))
		trib = "n:IBSCBS/n:valores/n:trib/n:"
		self.assertEqual((inf.findtext(trib + "CST", namespaces=NS), inf.findtext(trib + "cClassTrib", namespaces=NS)), ("000", "000001"))
		self.assertEqual(inf.findtext("n:prest/n:regTrib/n:opSimpNac", namespaces=NS), "1")  # não optante

	def test_calculadora_fora_a_nfse_nao_sai_e_o_app_explica(self):
		self.regime_normal()
		adaptadores.escolher_resposta("calculadora", "Fora do ar")
		with patch.object(tributos, "ANO_2027", date(2026, 1, 1)):  # em 2026 ela nem é chamada
			nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))

		self.assertEqual(nota.situacao, "Pronta para emitir")
		self.assertIn("A NFS-e não saiu", nota.motivo_situacao)
		self.assertIn("Calculadora", nota.motivo_situacao)
		self.assertFalse(frappe.db.exists("Envio Simulado", {"tipo": "NFS-e", "chave": self.documento(nota, "NFS-e").chave or ""}))

	def test_municipio_fora_do_emissor_nacional_avisa_antes_de_preencher(self):
		self.assertEqual(self.pela_fila(self.eu, emissao.conferir_cidade, "Goiânia", "GO"), {"aviso": None})
		adaptadores.escolher_resposta("emissor_nacional", nfse.FORA)
		frappe.db.commit()  # nosemgrep

		aviso = self.pela_fila(self.eu, emissao.conferir_cidade, "Goiânia", "GO")["aviso"]
		self.assertIn("não emite a NFS-e pelo Emissor Nacional", aviso)
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))  # a consulta do Emitir também vai ao worker
		self.assertEqual(nota.situacao, "Pronta para emitir")
		self.assertIn("site da prefeitura", nota.motivo_situacao)
		self.assertFalse(nota.documentos)

	# --- o XML da NFS-e: baixar, ZIP e guarda legal ---

	def conferir_nfse(self, xml, documento):
		"""A NFS-e da Sefin no XSD oficial, com a DPS assinada dentro."""
		raiz = etree.fromstring(xml.encode() if isinstance(xml, str) else xml)
		self.assertEqual((etree.QName(raiz).localname, raiz[0].get("Id")), ("NFSe", f"NFS{documento.protocolo}"))
		# Relida sozinha: o lxml canoniza o subelemento com xmlns="" a mais, que não está no XML.
		dps = etree.tostring(raiz.find("n:infNFSe/n:DPS", NS), with_tail=False)
		canonicas = [etree.tostring(etree.fromstring(x), method="c14n") for x in (dps, documento.xml.encode())]
		self.assertEqual(*canonicas)
		pem = frappe.db.get_value("Certificado", self.emitente().certificado, "certificado_pem")
		verificar(dps, x509.load_pem_x509_certificate(pem.encode()))  # a assinatura do Emitente continua valendo
		if raiz.find("ds:Signature", {"ds": autorizadores.DS}) is None:  # no Simulado falta só a assinatura da Sefin
			_raiz, ac, chave_da_ac = cadeia()
			assinatura.assinar(raiz, chave_da_ac, ac)
		validar_xml(etree.tostring(raiz), ESQUEMA_DA_NFSE)

	def baixar(self, funcao, *args):
		self.como(self.eu, funcao, *args)
		return frappe.local.response.filecontent

	def test_o_xml_da_nfse_baixa_como_a_sefin_devolveu(self):
		nome = self.autorizada()
		documento = self.documento(frappe.get_doc("Nota", nome), "NFS-e")
		self.conferir_nfse(self.baixar(emissao.baixar, nome, "NFS-e", "xml"), documento)

	def test_o_zip_do_mes_e_o_da_conta_trazem_a_nfse_e_o_cte(self):
		cidade = self.pedir(self.autorizada(), "Cancelar", **DESISTIU)
		viagem = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(viagem.situacao, "Autorizada", viagem.motivo_situacao)
		frappe.db.commit()  # nosemgrep
		documento, cte, mdfe = self.documento(cidade, "NFS-e"), self.documento(viagem, "CT-e"), self.documento(viagem, "MDF-e")
		for funcao, args in ((notas.zip_do_mes, (frappe.utils.today()[:7],)), (notas.zip_da_conta, ())):
			with self.subTest(funcao=funcao.__name__):
				pacote = zipfile.ZipFile(io.BytesIO(self.baixar(funcao, *args)))
				xmls = [n for n in pacote.namelist() if n.endswith(".xml")]
				self.assertEqual(sorted(xmls), sorted([
					f"NFSe-{documento.chave}.xml", f"procEvento-101101-{documento.chave}-1.xml",
					f"CTe-{cte.chave}.xml", f"MDFe-{mdfe.chave}.xml",
				]))  # fmt: skip
				self.conferir_nfse(pacote.read(f"NFSe-{documento.chave}.xml"), documento)

	def test_a_nfse_e_o_cancelamento_vao_para_a_guarda_legal_sem_error_log(self):
		nota = self.pedir(self.autorizada(), "Cancelar", **DESISTIU)
		self.guardar_e_conferir(nota.name)

	def test_sem_o_xml_guardado_o_clique_avisa_e_o_job_busca(self):
		nome = self.autorizada()
		documento = self.documento(frappe.get_doc("Nota", nome), "NFS-e")
		frappe.db.set_value("Documento da Nota", documento.name, "protocolo_xml", None)

		resposta = self.baixar_pelo_http(nome, "NFS-e")
		self.assertEqual(resposta.status_code, 417)
		self.assertIn("buscando o arquivo", resposta.get_data(as_text=True))
		self.assertFalse(emissao.ler(nome)["documentos"][0]["pdf_pronto"])  # a tela não pede o que ainda não existe
		for funcao, args in ((notas.zip_do_mes, (frappe.utils.today()[:7],)), (notas.zip_da_conta, ())):
			with self.assertRaisesRegex(frappe.ValidationError, "buscando o arquivo"):
				self.baixar(funcao, *args)

		self.guardar_e_conferir(nome)
		resposta = self.baixar_pelo_http(nome, "NFS-e")
		self.assertEqual(resposta.status_code, 200)
		self.assertTrue(emissao.ler(nome)["documentos"][0]["pdf_pronto"])
		self.conferir_nfse(resposta.get_data(), documento)

	def guardar_e_conferir(self, nome):
		frappe.db.commit()  # nosemgrep
		guarda.guardar_pendentes()
		nota = frappe.get_doc("Nota", nome)
		for linha in (*nota.documentos, *nota.eventos):
			erros = frappe.get_all("Error Log", {"method": ["like", f"Guarda legal%{linha.name}"]}, pluck="error")
			self.assertEqual(erros, [])
			self.assertTrue(linha.guardado_em and linha.sha256 and linha.guardar_ate, linha.doctype)

	# --- cancelar (evento 101101) ---

	def autorizada(self):
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.enfileirar.reset_mock()
		return nota.name

	def test_o_danfse_segue_a_nota_tecnica_008(self):
		nome = self.autorizada()
		documento = self.documento(frappe.get_doc("Nota", nome), "NFS-e")
		self.como(self.eu, emissao.baixar, nome, "NFS-e")
		self.assertEqual(frappe.local.response.filename, f"DANFSe-{documento.chave}.pdf")
		self.assertEqual(len(PdfDocument(frappe.local.response.filecontent)), 1)  # 2.2: uma página só
		texto = " ".join(etree.HTML(danfse.html(documento)).xpath("string(//main)").split())
		for trecho in (
			"DANFSe v2.1", "Documento Auxiliar da NFS-e", danfse.SEM_VALIDADE, documento.protocolo,
			"DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE", "INTERMEDIÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e",
			"16.02.01", "Goiânia / GO / BR", "Alíquota no Simples Nacional: 6,00 %",
		):  # fmt: skip
			self.assertIn(trecho, texto)
		self.assertEqual(adaptadores.MARCA in texto, adaptadores.simulado())  # fora do Simulado, a marca não sai
		self.assertNotIn("CANCELADA", texto)
		self.assertEqual(danfse.qrcode("1" * 50), "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave=" + "1" * 50)
		self.assertEqual(self.como(self.eu, emissao.ler, nome)["documentos"][0]["qrcode"], danfse.qrcode(documento.protocolo))

		self.pedir(nome, "Cancelar", **DESISTIU)
		self.como(self.eu, emissao.baixar, nome, "NFS-e")  # a cancelada sai, com a marca d'água (2.5.1)
		self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF-"))
		cancelada = self.documento(frappe.get_doc("Nota", nome), "NFS-e")
		self.assertIn("CANCELADA", danfse.html(cancelada))
		self.assertIsNone(self.como(self.eu, emissao.ler, nome)["documentos"][0]["qrcode"])

	def test_o_danfse_entra_no_zip_do_mes(self):
		nome = self.autorizada()
		chave = self.documento(frappe.get_doc("Nota", nome), "NFS-e").chave
		conteudo, _quantos = notas.compactar([nome], lambda _quando: True, pdf=True)
		self.assertIn(f"DANFSe-{chave}.pdf", zipfile.ZipFile(io.BytesIO(conteudo)).namelist())

	def test_o_danfse_mostra_os_valores_que_a_sefin_calculou(self):
		documento = self.documento(frappe.get_doc("Nota", self.autorizada()), "NFS-e")
		documento.protocolo_xml = nfse_completa(documento.protocolo_xml)
		pagina = etree.HTML(danfse.html(documento))
		campo = {
			c.findtext("span"): c.findtext("p") for bloco in ("issqn", "ibscbs", "total") for c in pagina.xpath(f"//*[@id='{bloco}']//div[span]")
		}
		self.assertEqual(campo["ISSQN Apurado"], "R$ 30,00")
		self.assertEqual(campo["Alíquota Aplicada"], "2,00 %")
		self.assertEqual(campo["Alíquota - IBS UF / IBS Mun"], "0,10 % / -")
		self.assertEqual(campo["Total do IBS/CBS"], "R$ 14,70")
		self.assertEqual(campo["VALOR LÍQUIDO DA NFS-e + IBS/CBS"], "R$ 1.514,70")
		self.assertEqual(campo["Benefício Municipal"] if "Benefício Municipal" in campo else None, None)  # nota 6: linha vazia sai
		# Descrição e informações no limite do leiaute ainda cabem na página, com a linha dos tributos (nota 12).
		cheia = etree.fromstring(documento.protocolo_xml.encode())
		cheia.find(".//{*}xDescServ").text = "Frete " * 330
		documento.protocolo_xml = etree.tostring(cheia).decode()
		pdf = PdfDocument(danfse.pdf(documento))
		self.assertEqual(len(pdf), 1)
		self.assertIn("Alíquota no Simples Nacional", pdf[0].get_textpage().get_text_range())

	def test_cancelar_registra_o_evento_no_xsd_com_o_a1_do_emitente(self):
		nome = self.autorizada()
		nota = self.pedir(nome, "Cancelar", **DESISTIU)

		self.assertEqual(nota.situacao, "Cancelada", nota.motivo_situacao)
		documento = self.documento(nota, "NFS-e")
		self.assertEqual(documento.situacao, "Cancelado")
		[evento] = nota.eventos
		self.assertEqual((evento.chave, evento.tipo_evento, evento.sequencia, evento.cstat), (documento.chave, "101101", 1, "e101101"))
		self.assertEqual(evento.protocolo, f"EVT{documento.protocolo}101101001")
		validar_xml(evento.xml, "nfse-1.02-20261208/pedRegEvento_v1.02.xsd")
		emitente = self.emitente()
		pem = frappe.db.get_value("Certificado", emitente.certificado, "certificado_pem")
		verificar(evento.xml.encode(), x509.load_pem_x509_certificate(pem.encode()))
		inf = etree.fromstring(evento.xml.encode())[0]
		self.assertEqual(inf.get("Id"), f"PRE{documento.protocolo}101101")  # chave de acesso e tipo, sem sequência
		self.assertEqual([inf.findtext(f"n:{c}", namespaces=NS) for c in ("tpAmb", "verAplic", "CNPJAutor", "chNFSe")], ["2", "NF Caminhoneiro 1.0", emitente.cnpj, documento.protocolo])
		self.assertEqual([el.text for el in inf.find("n:e101101", NS)], ["Cancelamento de NFS-e", "2", JUSTIFICATIVA])
		self.assertEqual(self.como(self.eu, emissao.ler, nome)["motivo_do_cancelamento"], JUSTIFICATIVA)
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "Evento da Nota registrado", "referencia_nome": nome}))
		self.como(self.eu, notas.baixar_evento, nome, evento.name)  # o evento como veio, com o pedido dentro
		self.assertIn(f"PRE{documento.protocolo}101101", frappe.local.response.filecontent)
		with self.assertRaisesRegex(frappe.ValidationError, "não tem documento autorizado"):
			self.pedir(nome, "Cancelar", **DESISTIU)

	def test_a_nfse_cancela_mesmo_com_o_cte_de_outra_nota_autorizado(self):
		self.assertEqual(self.emitir_e_processar(self.nova_nota()).situacao, "Autorizada")
		self.assertEqual(self.pedir(self.autorizada(), "Cancelar", **DESISTIU).situacao, "Cancelada")

	def test_cancelar_so_abre_o_a1_no_worker_e_o_segundo_toque_espera(self):
		nome = self.autorizada()

		def tocar():
			desafio = aparelho.desafio()["desafio"]
			return eventos.pedir_assinado(nome, "Cancelar", dict(DESISTIU), self.eu.navegador.assinar(desafio, "Cancelar", nome))

		with patch.object(certificado, "carregar", side_effect=AssertionError("A1 aberto na requisição")):
			self.assertEqual(self.como(self.eu, tocar)["situacao"], "Emitindo")
			with self.assertRaisesRegex(frappe.ValidationError, "Espere a resposta"):
				self.como(self.eu, tocar)
		self.enfileirar.assert_called_once()

	def test_cancelar_a_nfse_pede_o_codigo_e_um_motivo_que_cabe_no_leiaute(self):
		nome = self.autorizada()
		for dados, erro in (
			({"justificativa": JUSTIFICATIVA}, "Escolha por que"),
			({"codigo": "3", "justificativa": JUSTIFICATIVA}, "Escolha por que"),
			({"codigo": "9", "justificativa": "desisti"}, "15 a 255"),
			({"codigo": "9", "justificativa": "x" * 256}, "15 a 255"),
			({"codigo": "9", "justificativa": "Frete desfeito \U0001f69a pelo cliente"}, "sem emoji"),
			({"codigo": "9", "justificativa": "Frete desfeito\npelo contratante"}, "uma linha"),
		):
			with self.subTest(dados=dados), self.assertRaisesRegex(frappe.ValidationError, erro):
				self.pedir(nome, "Cancelar", **dados)
		self.enfileirar.assert_not_called()

	def test_nota_de_outra_pessoa_ou_aparelho_de_fora_nao_cancela(self):
		nome = self.autorizada()
		with self.assertRaises(frappe.PermissionError):
			self.pedir(nome, "Cancelar", navegador=Navegador(), **DESISTIU)
		self.eu, dono = self.tac_cnpj(), self.eu
		self.enfileirar.reset_mock()
		with self.assertRaises(frappe.DoesNotExistError):  # Nota alheia responde como inexistente
			self.pedir(nome, "Cancelar", **DESISTIU)
		self.eu = dono
		self.enfileirar.assert_not_called()
		self.assertEqual(frappe.db.get_value("Nota", nome, "situacao"), "Autorizada")

	def test_recusa_do_municipio_diz_o_que_fazer_e_a_nota_continua_valendo(self):
		nome = self.autorizada()
		for codigo, trecho in (
			("E0822", "Passou o prazo.*análise fiscal.*nfse.gov.br/EmissorNacional.*prefeitura"),  # prazo vencido
			("E0823", "limite.*análise fiscal"),
			("E0827", "imposto.*já foi recolhido.*análise fiscal"),
			("E0820", "bloqueou.*setor de ISS da prefeitura"),
			("E0840", "pedido de análise fiscal"),  # já em análise no município
		):
			with self.subTest(codigo=codigo):
				adaptadores.escolher_resposta("emissor_nacional", f"Rejeição {codigo}")
				frappe.db.commit()  # nosemgrep
				nota = self.pedir(nome, "Cancelar", **DESISTIU)
				self.assertEqual((nota.situacao, self.documento(nota, "NFS-e").situacao), ("Autorizada", "Autorizado"))
				self.assertEqual(nota.motivo_situacao, rejeicoes.explicar("NFS-e", codigo, ""))
				self.assertRegex(nota.motivo_situacao, trecho)
				self.assertFalse(nota.eventos)

	def test_cancelou_mas_a_resposta_sumiu_a_consulta_resolve_no_mesmo_pedido(self):
		nome = self.autorizada()
		adaptadores.escolher_resposta("emissor_nacional", "Sem resposta, mas gerou")
		frappe.db.commit()  # nosemgrep
		nota = self.pedir(nome, "Cancelar", **DESISTIU)
		self.assertEqual((nota.situacao, len(nota.eventos)), ("Cancelada", 1), nota.motivo_situacao)

	def test_sem_resposta_a_nota_volta_e_o_novo_toque_cancela(self):
		nome = self.autorizada()
		adaptadores.escolher_resposta("emissor_nacional", "Sem resposta")
		frappe.db.commit()  # nosemgrep
		nota = self.pedir(nome, "Cancelar", **DESISTIU)
		self.assertEqual((nota.situacao, nota.motivo_situacao), ("Autorizada", eventos.SEM_RESPOSTA_DA_NFSE))
		self.assertEqual(self.pedir(nome, "Cancelar", **DESISTIU).situacao, "Cancelada")


# --- o adaptador real contra um Emissor Nacional de mentira, local, com TLS mútuo ---


class TestErrorLogDaNFSe(IntegrationTestCase):
	def test_resposta_fora_do_esperado_vai_ao_error_log_sem_os_valores(self):
		"""A resposta do Emissor Nacional e da ANTT traz CPF e nome: o Error Log guarda só os nomes dos campos."""
		cpf, nome = "52998224725", "FULANO FICTICIO"
		real = nfse.EmissorNacional("nfse", url="https://emissor.invalid")
		resposta = (502, {"tomador": {"cpf": cpf, "nome": nome}})
		http502 = {"method": "NFS-e: Emissor Nacional HTTP 502"}
		antes = frappe.get_all("Error Log", http502, pluck="name")
		with patch.object(real, "_certificado"), patch.object(real, "_json", return_value=resposta):
			with self.assertRaises(nfse.SemResposta):
				real.autorizar("1" * 50, "<DPS/>")
		[log] = frappe.get_all("Error Log", {**http502, "name": ["not in", antes or [""]]}, ["error"])
		self.assertIn("tomador", log.error)
		self.assertFalse(aparece(cpf, log.error))
		self.assertNotIn(nome, log.error)


def convenio(aberto_a_todos):
	"""A resposta real de Brasília (31/12/2026); a cidade que só atende o Simples muda a situação do emissor."""
	return {
		"parametrosConvenio": {
			"aderenteAmbienteNacional": 1, "aderenteEmissorNacional": 1, "aderenteMAN": 0, "permiteAproveitametoDeCreditos": True,
			"situacaoEmissaoPadraoContribuintesRFB": int(aberto_a_todos),
		},
		"mensagem": "Parâmetros do convênio recuperados com sucesso.",
	}  # fmt: skip


class EmissorFalso(BaseHTTPRequestHandler):
	"""Responde pelas rotas da Sefin (Manual dos Contribuintes, APIs, v1.2) e do ADN (manual dos municípios, API do
	Emissor Público, v1.3, 14/12/2026). Os nomes dos campos JSON são os que o
	adaptador supõe; o que o teste prova é o lado do app: DPS no XSD, A1 do emitente no TLS e a idempotência."""

	def log_message(self, *args):
		pass

	def do_HEAD(self):
		self._registrar()
		self._responder(200 if self._id() in self.server.geradas else 404, b"")

	def do_GET(self):
		self._registrar()
		partes = self.path.split("/")
		if "eventos" in partes:
			if self.server.consulta_fora:
				self.close_connection = True
				return
			evento = self.server.eventos.get(partes[-4])
			self._json(200, {"eventoXmlGZipB64": evento}) if evento else self._json(404, {})
		elif partes[-2:-1] == ["dps"]:
			self._json(200, {"chaveAcesso": self.server.geradas[self._id()]})
		elif partes[-2] == "nfse" and self.server.xml_fora:
			self._json(500, {})
		elif partes[-2] == "nfse":
			self._json(200, {"chaveAcesso": partes[-1], "nfseXmlGZipB64": self.server.xmls[partes[-1]]})
		elif partes[-1] == "convenio":
			self._json(404, {}) if partes[-2] in self.server.fora else self._json(200, convenio(partes[-2] not in self.server.so_simples))
		elif len(partes[-3]) != 12:
			self._json(400, {"mensagem": "O código do serviço deve ser composto por nove dígitos."})
		else:
			linha = {"Incidencia": "SIM", "Aliq": 5.00, "DtIni": "2026-10-27T00:00:00", "DtFim": None}
			self._json(200, {"aliquotas": {partes[-3]: [linha]}, "mensagem": "Alíquotas recuperadas com sucesso."})

	def do_POST(self):
		corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
		if self.path.endswith("/eventos"):
			return self._evento(corpo)
		dps = gzip.decompress(base64.b64decode(corpo["dpsXmlGZipB64"]))
		validar_xml(dps, nfse.ESQUEMA)  # a DPS que chegou, assinada, no XSD oficial
		identificador = etree.fromstring(dps)[0].get("Id")
		self._registrar(dps=dps)
		if self.server.recusa:
			primeiro = {"codigo": self.server.recusa, "descricao": "Texto da Sefin.", "complemento": "Campo cTribNac"}
			return self._json(400, {"erros": [primeiro, {"codigo": "E9998", "descricao": "Outro erro"}]})
		chave = self.server.geradas.setdefault(identificador, f"{identificador[3:10]}2{len(self.server.geradas) + 1:042d}")
		self.server.xmls[chave] = self._assinada(etree.fromstring(nfse.nfse_do_simulador(chave, dps).encode()), ESQUEMA_DA_NFSE)
		if self.server.sumir:  # gerou, mas a resposta não chega
			self.server.sumir = False
			self.close_connection = True
			return
		if self.server.trocar:  # a resposta que chega é a da nota de outro
			outra = etree.fromstring(nfse.nfse_do_simulador("9" * 50, dps.replace(identificador.encode(), b"DPS" + b"9" * 42)).encode())
			return self._json(201, {"chaveAcesso": "9" * 50, "nfseXmlGZipB64": nfse._gzip_b64(etree.tostring(outra))})
		self._json(201, {"chaveAcesso": chave, "idDps": identificador, "nfseXmlGZipB64": self.server.xmls[chave]})

	def _evento(self, corpo):
		pedido = gzip.decompress(base64.b64decode(corpo["pedidoRegistroEventoXmlGZipB64"]))
		validar_xml(pedido, nfse.ESQUEMA_DO_EVENTO)  # o pedido que chegou, assinado, no XSD oficial
		self._registrar(pedido=pedido)
		chave = self.path.split("/")[-2]
		recusa = "E0840" if chave in self.server.eventos else self.server.recusa
		if recusa:
			return self._json(400, {"tipoAmbiente": 2, "erro": {"codigo": recusa, "descricao": "Texto da Sefin"}})
		self.server.eventos[chave] = self._registrado(pedido)
		if self.server.sumir:  # registrou, mas a resposta não chega
			self.server.sumir = False
			self.close_connection = True
			return
		self._json(201, {"eventoXmlGZipB64": self.server.eventos[chave][:self.server.cortar]})

	def _registrado(self, pedido):
		"""O evento registrado, com o pedido dentro."""
		el = Montador(nfse.NS, do_leiaute=False)
		raiz = el.raiz("evento", versao="1.02")
		pedido = etree.fromstring(pedido)
		inf = el(raiz, "infEvento", Id=f"EVT{pedido[0].get('Id')[3:]}001")
		for nome, valor in (
			("verAplic", "FALSO"), ("ambGer", 2), ("nSeqEvento", "001"), ("dhProc", "2026-12-26T10:00:00-03:00"), ("nDFSe", 7),
		):  # fmt: skip
			el(inf, nome, valor)
		inf.append(pedido)
		return self._assinada(raiz, "nfse-1.02-20261208/evento_v1.02.xsd")

	def _assinada(self, raiz, esquema):
		"""No XSD oficial, com a assinatura da Sefin (aqui, a da AC fictícia dos testes)."""
		_raiz, ac, chave_da_ac = cadeia()
		assinatura.assinar(raiz, chave_da_ac, ac)
		xml = etree.tostring(raiz)
		validar_xml(xml, esquema)
		return base64.b64encode(gzip.compress(xml)).decode()

	def _id(self):
		return self.path.split("/")[-1]

	def _registrar(self, **dados):
		der = self.connection.getpeercert(binary_form=True)
		san = x509.load_der_x509_certificate(der).extensions.get_extension_for_class(x509.SubjectAlternativeName)
		cnpj = next(o.value for o in san.value if isinstance(o, x509.OtherName) and o.type_id == OID_CNPJ)[2:].decode()
		self.server.recebidos.append({"metodo": self.command, "caminho": self.path, "cnpj": cnpj, **dados})

	def _json(self, status, dados):
		self._responder(status, json.dumps(dados).encode(), "application/json")

	def _responder(self, status, corpo, tipo="application/json"):
		self.send_response(status)
		self.send_header("Content-Type", tipo)
		self.send_header("Content-Length", str(len(corpo)))
		self.end_headers()
		self.wfile.write(corpo)


class TestEmissorNacionalReal(TestNFSe):
	ISS = 5

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		raiz, ac, _chave = cadeia()
		contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
		contexto.minimum_version = ssl.TLSVersion.TLSv1_2
		cls.raiz_do_servidor, arquivo = cadeia_do_servidor()
		contexto.load_cert_chain(arquivo)
		contexto.verify_mode = ssl.CERT_REQUIRED
		contexto.load_verify_locations(cadata=(raiz.public_bytes(Encoding.PEM) + ac.public_bytes(Encoding.PEM)).decode())
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), EmissorFalso)
		cls.servidor.socket = contexto.wrap_socket(cls.servidor.socket, server_side=True)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
		cls.url = f"https://127.0.0.1:{cls.servidor.server_address[1]}/SefinNacional"
		cls.url_parametros = f"https://127.0.0.1:{cls.servidor.server_address[1]}/parametrizacao"  # o ADN, outro host

	@classmethod
	def tearDownClass(cls):
		cls.servidor.shutdown()
		cls.servidor.server_close()
		super().tearDownClass()

	def setUp(self):
		super().setUp()
		self.servidor.recebidos, self.servidor.geradas, self.servidor.fora, self.servidor.sumir = [], {}, set(), False
		self.servidor.cortar, self.servidor.trocar = None, False
		self.servidor.so_simples = set()
		self.servidor.xmls, self.servidor.xml_fora = {}, False
		self.servidor.eventos, self.servidor.recusa, self.servidor.consulta_fora = {}, None, False
		self.anterior = frappe.db.get_single_value(CONFIG, "emissor_nacional_url_homologacao")
		self.anterior_parametros = frappe.db.get_single_value(CONFIG, "emissor_nacional_parametros_url_homologacao")
		frappe.db.set_single_value(CONFIG, {
			"ambiente": "Homologação", "emissor_nacional_url_homologacao": self.url,
			"emissor_nacional_parametros_url_homologacao": self.url_parametros,
			"raizes_icp_brasil": cadeia()[0].public_bytes(Encoding.PEM).decode() + self.raiz_do_servidor,
		})  # fmt: skip
		frappe.db.commit()  # nosemgrep
		self.addCleanup(self.voltar_ao_simulado)
		# Só o Emissor Nacional sai do Simulado: a Calculadora e o resto continuam nos falsos do #75.
		so_ele = {
			integracao: amb if integracao == "emissor_nacional" else {**amb, "Homologação": amb["Simulado"]}
			for integracao, amb in adaptadores.integracoes().items()
		}
		registro = patch.object(adaptadores, "integracoes", return_value=so_ele)
		registro.start()
		self.addCleanup(registro.stop)

	def voltar_ao_simulado(self):
		frappe.db.rollback()
		frappe.db.set_single_value(CONFIG, {
			"ambiente": "Simulado", "emissor_nacional_url_homologacao": self.anterior,
			"emissor_nacional_parametros_url_homologacao": self.anterior_parametros,
		})  # fmt: skip
		frappe.db.commit()  # nosemgrep

	def recebidos(self, metodo):
		return [r for r in self.servidor.recebidos if r["metodo"] == metodo]

	# Os que escolhem a resposta de um simulador não valem aqui (a Configuração não salva em Homologação); os
	# outros testes de TestNFSe rodam de novo, agora contra o Emissor Nacional de mentira.
	test_municipio_fora_do_emissor_nacional_avisa_antes_de_preencher = None
	test_calculadora_fora_a_nfse_nao_sai_e_o_app_explica = None
	test_recusa_do_municipio_diz_o_que_fazer_e_a_nota_continua_valendo = None
	test_cancelou_mas_a_resposta_sumiu_a_consulta_resolve_no_mesmo_pedido = None
	test_sem_resposta_a_nota_volta_e_o_novo_toque_cancela = None

	def pedidos_de_evento(self):
		return [r for r in self.recebidos("POST") if r["caminho"].endswith("/eventos")]

	def test_o_cancelamento_consulta_e_depois_pede_com_o_a1_do_emitente(self):
		nota = self.pedir(self.autorizada(), "Cancelar", **DESISTIU)
		self.assertEqual(nota.situacao, "Cancelada", nota.motivo_situacao)
		chave, cnpj = self.documento(nota, "NFS-e").protocolo, self.emitente().cnpj
		dos_eventos = [(r["metodo"], r["caminho"], r["cnpj"]) for r in self.servidor.recebidos if "/eventos" in r["caminho"]]
		self.assertEqual(dos_eventos, [
			("GET", f"/SefinNacional/nfse/{chave}/eventos/101101/1", cnpj),
			("POST", f"/SefinNacional/nfse/{chave}/eventos", cnpj),
		])  # fmt: skip
		with self.assertRaises(nfse.SemResposta):  # o evento de outra nota na resposta não cancela
			nfse._cancelada("9" * 50, nota.eventos[0].retorno)

	def test_a_recusa_da_sefin_aparece_inteira_para_a_pessoa(self):
		self.servidor.recusa = "E9999"  # fora da tabela: o texto da Sefin como veio, com o complemento e os outros erros
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))
		self.assertNotEqual(nota.situacao, "Autorizada")
		self.assertIn("E9999: Texto da Sefin. Campo cTribNac; E9998: Outro erro", nota.motivo_situacao)

	def test_o_prazo_do_municipio_vencido_volta_explicado(self):
		nome, self.servidor.recusa = self.autorizada(), "E0822"
		nota = self.pedir(nome, "Cancelar", **DESISTIU)
		self.assertEqual((nota.situacao, nota.motivo_situacao), ("Autorizada", rejeicoes.explicar("NFS-e", "E0822", "")))
		self.servidor.recusa = "E9999"  # fora da tabela: o texto da Sefin como veio
		self.assertEqual(self.pedir(nome, "Cancelar", **DESISTIU).motivo_situacao, "E9999: Texto da Sefin")

	def test_sem_resposta_consulta_antes_de_pedir_de_novo_e_so_um_pedido_sai(self):
		nome = self.autorizada()
		self.servidor.consulta_fora = True  # sem saber se já cancelou, não pede
		nota = self.pedir(nome, "Cancelar", **DESISTIU)
		self.assertEqual((nota.situacao, nota.motivo_situacao), ("Autorizada", eventos.SEM_RESPOSTA_DA_NFSE))
		self.assertEqual(self.pedidos_de_evento(), [])

		self.servidor.consulta_fora, self.servidor.sumir = False, True  # registra, a resposta some e a consulta acha
		nota = self.pedir(nome, "Cancelar", **DESISTIU)
		self.assertEqual((nota.situacao, len(nota.eventos)), ("Cancelada", 1), nota.motivo_situacao)
		self.assertEqual(len(self.pedidos_de_evento()), 1)

	def test_evento_registrado_com_a_resposta_cortada_vale_pela_consulta(self):
		nome, self.servidor.cortar = self.autorizada(), 400
		nota = self.pedir(nome, "Cancelar", **DESISTIU)
		self.assertEqual((nota.situacao, len(nota.eventos)), ("Cancelada", 1), nota.motivo_situacao)
		self.assertEqual(len(self.pedidos_de_evento()), 1)

	def test_a_nfse_de_outra_dps_na_resposta_nao_autoriza_esta(self):
		self.servidor.trocar = True
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))
		documento = self.documento(nota, "NFS-e")
		self.assertEqual((nota.situacao, documento.protocolo), ("Autorizada", self.servidor.geradas[f"DPS{documento.chave}"]))

	def test_cancelada_por_um_envio_anterior_mostra_o_motivo_que_foi_registrado(self):
		nome = self.autorizada()
		self.servidor.sumir = True  # registrou, a resposta sumiu e a consulta caiu
		with patch.object(nfse.EmissorNacional, "consultar_evento", side_effect=[None, nfse.SemResposta("x")]):
			self.assertEqual(self.pedir(nome, "Cancelar", **DESISTIU).situacao, "Autorizada")

		nota = self.pedir(nome, "Cancelar", codigo="1", justificativa="Valor do frete digitado errado")
		self.assertEqual(nota.situacao, "Cancelada", nota.motivo_situacao)
		self.assertEqual(self.como(self.eu, emissao.ler, nome)["motivo_do_cancelamento"], JUSTIFICATIVA)
		self.assertEqual(len(self.pedidos_de_evento()), 1)

	def test_em_homologacao_a_nfse_sai_por_rest_com_tls_mutuo_e_o_a1_do_emitente(self):
		self.regime_normal()
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		documento = self.documento(nota, "NFS-e")
		[envio] = self.recebidos("POST")
		emitente = self.emitente()
		self.assertEqual((envio["caminho"], envio["cnpj"]), ("/SefinNacional/nfse", emitente.cnpj))
		self.assertEqual(envio["dps"].decode(), documento.xml)
		self.assertEqual(documento.protocolo, self.servidor.geradas[f"DPS{documento.chave}"])
		caminhos = [r["caminho"] for r in self.recebidos("GET")]
		self.assertIn("/parametrizacao/5208707/convenio", caminhos)  # conferido antes de emitir
		self.assertIn(f"/parametrizacao/5208707/16.02.01.000/{frappe.utils.today()}/aliquota", caminhos)  # a alíquota do ISS

	def test_sem_resposta_consulta_pela_dps_e_nao_reenvia(self):
		self.servidor.sumir = True
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		documento = self.documento(nota, "NFS-e")
		self.assertEqual(len(self.recebidos("POST")), 1)  # gerou na primeira: a consulta achou, sem segundo envio
		self.assertEqual([r["caminho"] for r in self.recebidos("HEAD")], [f"/SefinNacional/dps/DPS{documento.chave}"])
		self.assertIn(f"/SefinNacional/nfse/{documento.protocolo}", [r["caminho"] for r in self.recebidos("GET")])
		self.conferir_nfse(documento.protocolo_xml, documento)  # a DPS só dá a chave: o XML veio por ela
		self.assertEqual(documento.protocolo, self.servidor.geradas[f"DPS{documento.chave}"])

	def test_sem_o_xml_na_consulta_a_nota_sai_e_o_job_busca_depois(self):
		self.servidor.sumir = self.servidor.xml_fora = True
		nome = self.autorizada()
		self.assertFalse(self.documento(frappe.get_doc("Nota", nome), "NFS-e").protocolo_xml)
		self.servidor.xml_fora = False
		self.guardar_e_conferir(nome)
		self.assertEqual(len(self.recebidos("POST")), 1)

	def test_cidade_que_nao_liberou_o_emissor_so_barra_quem_nao_e_do_simples(self):
		"""E0039 (Anexo I de 10/12/2026): MEI e, desde 01/11/2026, a ME/EPP com o ISS no Simples emitem mesmo assim. Sem convênio, ninguém (E0037)."""
		emitente = frappe.db.get_value("Nota", self.nova_nota(**na_cidade()), "emitente")
		self.servidor.so_simples.add("5208707")
		for regime, passa in (("1", True), ("2", False), ("4", True), ("3", False)):
			frappe.db.set_value("Emitente", emitente, "regime", regime)
			aviso = nfse.fora_do_emissor(emitente, "5208707")
			self.assertEqual(aviso is None, passa, (regime, aviso))
		self.servidor.fora.add("5208707")
		frappe.db.set_value("Emitente", emitente, "regime", "1")
		self.assertIn("não emite a NFS-e pelo Emissor Nacional", nfse.fora_do_emissor(emitente, "5208707"))

	def test_municipio_sem_convenio_avisa_antes_de_preencher(self):
		self.servidor.fora.add("5208707")
		aviso = self.pela_fila(self.eu, emissao.conferir_cidade, "Goiânia", "GO")["aviso"]
		self.assertIn("não emite a NFS-e pelo Emissor Nacional", aviso)
		self.assertTrue(self.a1_no_job)  # o A1 abriu, mas no worker (ADR 0007)


class TestEnderecosDoEmissorNacional(IntegrationTestCase):
	"""Os endereços que os manuais publicam já vêm na Configuração; o que falta continua como pendência."""

	def tearDown(self):
		frappe.db.rollback()

	def test_site_novo_traz_os_enderecos_publicados_e_nao_troca_os_da_equipe(self):
		frappe.db.set_single_value(CONFIG, {c: None for c in nfse.ENDERECOS} | {"emissor_nacional_url_producao": "x"})
		nfse.enderecos_padrao()
		valores = {c: frappe.db.get_single_value(CONFIG, c) for c in nfse.ENDERECOS}
		self.assertEqual(valores["emissor_nacional_url_homologacao"], "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional")
		self.assertEqual(valores["emissor_nacional_parametros_url_homologacao"], "https://adn.producaorestrita.nfse.gov.br/parametrizacao")
		self.assertEqual(valores["emissor_nacional_parametros_url_producao"], "https://adn.nfse.gov.br/parametrizacao")
		self.assertEqual(valores["calculadora_url"], tributos.CALCULADORA_PILOTO)
		self.assertEqual(valores["emissor_nacional_url_producao"], "x")

	def test_o_piloto_da_calculadora_nao_vale_em_producao(self):
		config = frappe.get_doc(CONFIG)
		for ambiente, url, falta in (
			("Homologação", tributos.CALCULADORA_PILOTO, False),
			("Produção", tributos.CALCULADORA_PILOTO, True),
			("Produção", None, True),
			("Produção", "https://calculadora.exemplo.test/api", False),
		):
			with self.subTest(ambiente=ambiente, url=url):
				config.update({"ambiente": ambiente, "calculadora_url": url})
				self.assertEqual("04/01/2027" in str(tributos.Calculadora.pendencias(config)), falta)

	def test_producao_sem_o_endereco_do_adn_fica_pendente(self):
		config = frappe.get_doc(CONFIG)
		config.update({"ambiente": "Produção", "emissor_nacional_url_producao": "https://sefin.nfse.gov.br/v2"})
		config.emissor_nacional_parametros_url_producao = None
		self.assertEqual(nfse.EmissorNacional.pendencias(config), ["Emissor Nacional: falta o endereço dos parâmetros municipais (ADN) de produção"])
