"""Os adaptadores reais do certificado (#82), sem sair para a rede de fora.

CifraVault fala com um KmsCryptoClient falso que devolve os modelos do próprio SDK da OCI (GeneratedKey e
DecryptedData, com chave e texto em base64, como na documentação do SDK 2.195.1). A LCR vem de um
servidor HTTP local, assinada pela AC fictícia.
"""

import base64
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

import frappe
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import pkcs12
from frappe.tests import IntegrationTestCase
from frappe.utils.password import get_decrypted_password
from oci.key_management.models import DecryptedData, GeneratedKey

from rota.nucleo import certificado, cifra, revogacao
from rota.nucleo.cifra import CifraVault
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import (
	carregar_a1,
	enviar_a1,
	testar_conexao,
)
from rota.tests.certificados import CONFIG, cadeia, cadeia_brainpool, cadeia_com_nome_do_iti, gerar_a1, gerar_lcr

CLIENTE = CifraVault.cliente  # o de verdade, que confere a Configuração antes de chamar a OCI
CHAVE_OCID = "ocid1.key.oc1.sa-saopaulo-1.ficticia"


class KmsFalso:
	"""No lugar do KmsCryptoClient: a chave mestra fica aqui dentro, como no Vault."""

	def __init__(self):
		self.mestra = AESGCM(AESGCM.generate_key(256))

	def generate_data_encryption_key(self, detalhes):
		assert (
			detalhes.key_id == CHAVE_OCID
			and detalhes.include_plaintext_key
			and detalhes.key_shape.length == 32
		)
		chave = os.urandom(32)
		nonce = os.urandom(12)
		embrulhada = base64.b64encode(nonce + self.mestra.encrypt(nonce, chave, None)).decode()
		return SimpleNamespace(
			data=GeneratedKey(ciphertext=embrulhada, plaintext=base64.b64encode(chave).decode())
		)

	def decrypt(self, detalhes):
		assert detalhes.key_id == CHAVE_OCID
		bruto = base64.b64decode(detalhes.ciphertext)
		chave = self.mestra.decrypt(bruto[:12], bruto[12:], None)
		return SimpleNamespace(
			data=DecryptedData(plaintext=base64.b64encode(chave).decode(), key_id=CHAVE_OCID)
		)


class TestCifraVault(IntegrationTestCase):
	def setUp(self):
		frappe.db.set_single_value(CONFIG, "vault_chave_ocid", CHAVE_OCID)
		frappe.clear_document_cache(CONFIG, CONFIG)

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache(CONFIG, CONFIG)

	def test_envelope_guarda_so_a_chave_embrulhada_e_so_o_vault_abre(self):
		segredo = b"-----BEGIN PRIVATE KEY-----\nficticia\n"
		vault = KmsFalso()
		envelope = CifraVault(cliente=vault).cifrar(segredo)
		self.assertEqual(json.loads(envelope)["cifra"], "vault")
		self.assertNotIn(b"ficticia", base64.b64decode(json.loads(envelope)["dados"]))
		self.assertEqual(CifraVault(cliente=vault).decifrar(envelope), segredo)
		with self.assertRaises(InvalidTag):
			CifraVault(cliente=KmsFalso()).decifrar(envelope)  # outra chave mestra

	def test_testar_conexao_gera_e_abre_uma_chave_de_dados(self):
		self.assertIn("Conectou no OCI Vault", CifraVault(cliente=KmsFalso()).testar())


class Cofre(IntegrationTestCase):
	"""Com o cofre configurado, todo segredo novo vai para ele, também no Simulado, e a marca do envelope diz quem o
	abre. Sem o cofre, o Simulado só guarda certificado fictício."""

	def setUp(self):
		self.addCleanup(self.limpar)
		self.kms = KmsFalso()
		self.enterContext(patch.object(CifraVault, "cliente", new_callable=PropertyMock, side_effect=lambda: self.kms))
		self.enterContext(patch.object(revogacao.LCR, "revogado", return_value=False))  # o de verdade consulta a LCR da AC também no Simulado
		self.configurar(ambiente="Simulado", vault_chave_ocid=None, vault_endpoint_cripto=None)

	def limpar(self):
		frappe.db.rollback()
		frappe.clear_document_cache(CONFIG, CONFIG)

	def configurar(self, **valores):
		frappe.db.set_single_value(CONFIG, valores)
		frappe.clear_document_cache(CONFIG, CONFIG)

	def com_cofre(self):
		self.configurar(vault_chave_ocid=CHAVE_OCID, vault_endpoint_cripto="https://cripto-ficticio.example.com")


class TestCofreDesdeOPrimeiroEnvio(Cofre):
	def enviar(self, raiz_de_verdade=False):
		"""Envia o A1 da plataforma pelo caminho do Desk e devolve a marca do envelope guardado."""
		cnpj = "11222333000181"
		emissao = cadeia_com_nome_do_iti() if raiz_de_verdade else None
		enviar_a1("plataforma", base64.b64encode(gerar_a1(cnpj, "s", emissao=emissao)).decode(), "s")
		return json.loads(get_decrypted_password(CONFIG, CONFIG, "plataforma_a1_envelope"))["cifra"]

	def test_o_a1_enviado_no_simulado_com_cofre_abre_depois_da_troca_de_ambiente(self):
		frappe.db.set_single_value(CONFIG, "cnpjs_de_verdade", "11222333000181")
		self.com_cofre()
		self.assertEqual(self.enviar(raiz_de_verdade=True), "vault")
		for ambiente in ("Simulado", "Homologação", "Produção"):
			with self.subTest(ambiente):
				self.configurar(ambiente=ambiente)
				self.assertEqual(certificado.cnpj_de(carregar_a1("plataforma")[1]), "11222333000181")

	def test_cofre_com_defeito_recusa_o_envio_e_nada_fica_com_a_chave_do_site(self):
		self.com_cofre()
		self.kms = SimpleNamespace(generate_data_encryption_key=lambda detalhes: 1 / 0)
		with self.assertRaisesRegex(frappe.ValidationError, "nada foi guardado"):
			self.enviar()
		self.assertIsNone(get_decrypted_password(CONFIG, CONFIG, "plataforma_a1_envelope", raise_exception=False))

	def test_cofre_pela_metade_nao_cai_para_a_chave_do_site(self):
		for campo, falta in (("vault_chave_ocid", "a chave mestra"), ("vault_endpoint_cripto", "o endereço do cofre")):
			with self.subTest(campo):
				self.com_cofre()
				self.configurar(**{campo: None})
				with (
					patch.object(CifraVault, "cliente", CLIENTE),
					self.assertRaisesRegex(frappe.ValidationError, f"falta {falta}, na Configuração"),
				):
					cifra.cifrar(b"ficticia")

	def test_certificado_de_verdade_sem_cofre_e_recusado_e_o_ficticio_entra(self):
		with self.assertRaisesRegex(frappe.ValidationError, "certificado de verdade.*Nada foi guardado"):
			self.enviar(raiz_de_verdade=True)
		self.assertIsNone(get_decrypted_password(CONFIG, CONFIG, "plataforma_a1_envelope", raise_exception=False))
		self.assertEqual(self.enviar(), "local")

	def test_quem_envia_o_certificado_nao_le_o_nome_do_fornecedor_do_cofre(self):
		with self.assertRaises(frappe.ValidationError) as sem_cofre:
			self.enviar(raiz_de_verdade=True)
		self.configurar(vault_chave_ocid=CHAVE_OCID)
		with patch.object(CifraVault, "cliente", CLIENTE), self.assertRaises(frappe.ValidationError) as pela_metade:
			self.enviar()
		for texto in (certificado.TEXTO_DO_TESTE, str(sem_cofre.exception), str(pela_metade.exception)):
			self.assertIn("cofre", texto)
			self.assertNotRegex(texto, r"(?i)\b(oracle|oci|ocid|vault)\b")

	def test_no_teste_so_entra_certificado_de_verdade_de_cnpj_da_lista(self):
		self.com_cofre()
		for lista in ("", "11.222.333/0001-82"):
			frappe.db.set_single_value(CONFIG, "cnpjs_de_verdade", lista)
			with self.assertRaisesRegex(frappe.ValidationError, "não está na lista do teste. Nada foi guardado"):
				self.enviar(raiz_de_verdade=True)
			self.assertIsNone(get_decrypted_password(CONFIG, CONFIG, "plataforma_a1_envelope", raise_exception=False))
		frappe.db.set_single_value(CONFIG, "cnpjs_de_verdade", "00.000.000/0001-91\n11.222.333/0001-81")
		self.assertEqual(self.enviar(raiz_de_verdade=True), "vault")
		self.assertEqual(self.enviar(), "vault")  # o fictício não depende da lista

	def test_o_fim_do_teste_apaga_todas_as_chaves_e_nao_roda_em_producao(self):
		self.com_cofre()
		frappe.db.set_single_value(CONFIG, "cnpjs_de_verdade", "11222333000181")
		self.enviar(raiz_de_verdade=True)
		with patch.object(certificado.adaptadores, "ambiente", return_value="Produção"):
			with self.assertRaisesRegex(frappe.ValidationError, "não roda em Produção"):
				certificado.apagar_todos_do_teste()
		self.assertTrue(get_decrypted_password(CONFIG, CONFIG, "plataforma_a1_envelope", raise_exception=False))
		self.assertEqual(certificado.apagar_todos_do_teste()["restantes"], 0)
		self.assertIsNone(get_decrypted_password(CONFIG, CONFIG, "plataforma_a1_envelope", raise_exception=False))
		self.assertFalse(frappe.db.get_single_value(CONFIG, "cnpjs_de_verdade"))

	def test_testar_conexao_no_simulado_fala_com_o_cofre_configurado(self):
		self.assertNotIn("OCI Vault: gerou", testar_conexao("cifra"))
		self.com_cofre()
		self.assertIn("OCI Vault: gerou", testar_conexao("cifra"))

	def test_ambiente_sem_cifra_registrada_nao_usa_a_chave_do_site(self):
		envelope = cifra.cifrar(b"ficticia")
		with patch.object(cifra.adaptadores, "classe", return_value=None):
			with self.assertRaisesRegex(frappe.ValidationError, "guardado em outro ambiente"):
				cifra.decifrar(envelope)
			with (
				patch.object(CifraVault, "cliente", CLIENTE),
				self.assertRaisesRegex(frappe.ValidationError, "falta a chave mestra e o endereço do cofre"),
			):
				cifra.cifrar(b"ficticia")

	def test_envelope_do_site_nao_abre_fora_do_simulado(self):
		envelope = cifra.cifrar(b"ficticia")
		self.com_cofre()
		self.assertEqual(cifra.decifrar(envelope), b"ficticia")  # no Simulado, a marca manda
		for ambiente in ("Homologação", "Produção"):
			with self.subTest(ambiente):
				self.configurar(ambiente=ambiente)
				with self.assertRaisesRegex(frappe.ValidationError, "guardado em outro ambiente"):
					cifra.decifrar(envelope)


class LcrDeTeste(BaseHTTPRequestHandler):
	conteudo = b""

	def do_GET(self):
		self.send_response(200)
		self.send_header("Content-Type", "application/pkix-crl")
		self.end_headers()
		self.wfile.write(self.conteudo)

	def log_message(self, *args):
		pass


class TestRevogacaoLCR(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), LcrDeTeste)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()

	@classmethod
	def tearDownClass(cls):
		cls.servidor.shutdown()
		super().tearDownClass()

	def tearDown(self):
		frappe.db.rollback()

	def certificado(self, porta=None, emissao=None):
		url = f"http://127.0.0.1:{porta or self.servidor.server_port}/ac.crl"
		_chave, certificado, _cadeia = pkcs12.load_key_and_certificates(
			gerar_a1("11222333000181", "s", lcr=url, emissao=emissao), b"s"
		)
		return certificado

	def test_lcr_de_ac_na_brainpool_por_extenso_raiz_v4_e_v13(self):
		emissao = cadeia_brainpool()
		certificado = self.certificado(emissao=emissao)
		LcrDeTeste.conteudo = gerar_lcr(emissao=emissao)
		self.assertFalse(revogacao.LCR().revogado(certificado, emissao[1]))
		LcrDeTeste.conteudo = gerar_lcr([certificado.serial_number], emissao=emissao)
		self.assertTrue(revogacao.LCR().revogado(certificado, emissao[1]))
		LcrDeTeste.conteudo = gerar_lcr()  # assinada por outra AC
		with self.assertRaisesRegex(frappe.ValidationError, "Não conseguimos conferir"):
			revogacao.LCR().revogado(certificado, emissao[1])

	def test_le_a_lcr_da_ac_e_acha_o_revogado(self):
		certificado = self.certificado()
		ac = cadeia()[1]
		LcrDeTeste.conteudo = gerar_lcr()
		self.assertFalse(revogacao.LCR().revogado(certificado, ac))
		LcrDeTeste.conteudo = gerar_lcr([certificado.serial_number])
		self.assertTrue(revogacao.LCR().revogado(certificado, ac))

	def test_lcr_que_nao_e_da_ac_ou_fora_do_ar_nao_decide(self):
		certificado = self.certificado()
		LcrDeTeste.conteudo = gerar_lcr()
		with self.assertRaisesRegex(frappe.ValidationError, "Não conseguimos conferir"):
			revogacao.LCR().revogado(certificado, cadeia()[0])  # a raiz não assinou esta LCR
		fora = ThreadingHTTPServer(("127.0.0.1", 0), LcrDeTeste)
		porta = fora.server_port
		fora.server_close()
		with self.assertRaisesRegex(frappe.ValidationError, "Não conseguimos conferir"):
			revogacao.LCR().revogado(self.certificado(porta), cadeia()[1])
		pfx = pkcs12.load_key_and_certificates(gerar_a1("11222333000181", "senha"), b"senha")[1]
		with self.assertRaisesRegex(frappe.ValidationError, "Não conseguimos conferir"):  # sem o endereço da LCR (A04 e D05)
			revogacao.LCR().revogado(pfx, cadeia()[1])
