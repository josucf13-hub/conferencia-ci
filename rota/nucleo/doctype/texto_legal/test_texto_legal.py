"""Textos legais: a página pública, a versão e o aceite dos Termos de uso. Só dados fictícios."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate, today
from frappe.website.serve import get_response

from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import pendencias
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.entrar import pessoa_do_cpf
from rota.nucleo.patches import consultas_nos_textos_legais, prazos_dos_textos_legais, rascunhos_dos_textos_legais
from rota.nucleo.test_auditoria import eventos_com
from rota.nucleo.test_entrar import Login


class TextosLegais(Login):
	def sem_termos(self):
		"""Aqui o aceite vale."""

	def setUp(self):
		super().setUp()
		self.termos = frappe.get_doc("Texto Legal", texto_legal.TERMOS)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()
		frappe.clear_document_cache("Texto Legal", texto_legal.TERMOS)

	def publicar(self, **campos):
		self.termos.update(campos).save()

	def pessoa(self):
		pessoa = pessoa_do_cpf(self.cpf, self.email)
		frappe.set_user(pessoa.usuario)
		return pessoa


class TestPagina(TextosLegais):
	def test_cada_texto_abre_sem_login_com_quem_opera_o_app(self):
		operadora = frappe._dict(frappe.get_cached_doc("Operadora do App").as_dict(), razao_social="FICTICIA <b> LTDA", cnpj="11222333000181")
		frappe.set_user("Guest")
		with patch.object(texto_legal.frappe, "get_cached_doc", side_effect=_troca("Operadora do App", operadora)):
			for endereco, titulo in texto_legal.TITULOS.items():
				with self.subTest(endereco=endereco):
					resposta = get_response(endereco)
					html = resposta.get_data(as_text=True)
					self.assertEqual(resposta.status_code, 200)
					self.assertIn(f"<h1>{titulo}</h1>", html)
					self.assertIn("Versão de teste. Texto ainda em revisão por advogado.", html)
					self.assertNotIn("{razao_social}", html)
			self.assertIn("FICTICIA &lt;b&gt; LTDA", get_response("termos").get_data(as_text=True))

	def test_em_producao_o_aviso_some_so_com_a_revisao(self):
		with patch.object(texto_legal.adaptadores, "ambiente", return_value="Produção"):
			self.assertTrue(self.termos.em_revisao())
			self.termos.revisado = 1
			self.assertFalse(self.termos.em_revisao())


class TestVersao(TextosLegais):
	def test_o_rascunho_nao_conta_como_revisado_e_trava_a_producao(self):
		itens = [p["item"] for p in pendencias(frappe.get_doc(adaptadores.CONFIG), "Produção")]
		self.assertIn("Texto legal: Termos de uso, revisado por advogado", itens)

	def test_o_que_foi_editado_no_desk_nao_e_trocado(self):
		self.publicar(texto="<p>Editado no Desk</p>", versao="2.0")
		texto_legal.semear()
		self.assertIn("Editado no Desk", frappe.db.get_value("Texto Legal", texto_legal.TERMOS, "texto"))

	def test_mudar_o_texto_pede_outra_versao_desmarca_a_revisao_e_avisa_com_30_dias(self):
		self.publicar(revisado=1)
		with self.assertRaisesRegex(frappe.ValidationError, "Mude também a versão"):
			self.publicar(texto="<p>Outro</p>")
		self.termos.reload()
		self.publicar(texto="<p>Outro</p>", versao="2.0")
		self.assertFalse(self.termos.revisado)
		self.assertEqual(getdate(self.termos.vale_desde), getdate(add_days(today(), 30)))


class TestRascunhoDoRepositorio(TextosLegais):
	def por(self, endereco, **campos):
		frappe.db.set_value("Texto Legal", endereco, {"versao": "1.0, de 30/12/2026", "revisado": 0, "texto": "<p>Antigo</p>", **campos})
		frappe.clear_document_cache("Texto Legal", endereco)

	def test_o_rascunho_antigo_recebe_o_texto_novo_e_o_resto_fica(self):
		self.por("privacidade")
		self.por("cobranca", versao="2.0, editada no Desk")
		self.por("certificado-a1", revisado=1)
		self.por(texto_legal.TERMOS)
		rascunhos_dos_textos_legais.execute()
		self.assertIn("o seu nome, o seu e-mail, o texto que você escreveu", frappe.db.get_value("Texto Legal", "privacidade", "texto"))
		self.assertEqual(frappe.db.get_value("Texto Legal", "privacidade", "versao"), texto_legal.RASCUNHO)
		for endereco in ("cobranca", "certificado-a1", texto_legal.TERMOS):
			self.assertEqual(frappe.db.get_value("Texto Legal", endereco, "texto"), "<p>Antigo</p>", endereco)


	def test_os_prazos_novos_chegam_ao_rascunho_ja_gravado_e_quem_aceitou_tem_30_dias(self):
		for endereco in (texto_legal.TERMOS, "cobranca"):
			self.por(endereco, versao="1.1, de 31/12/2026", vale_desde="2026-12-31")
		prazos_dos_textos_legais.execute()
		for endereco in (texto_legal.TERMOS, "cobranca"):
			doc = frappe.get_doc("Texto Legal", endereco)
			self.assertIn("de segunda a sexta, das 10h às 18h", doc.texto)
			self.assertEqual((doc.versao, getdate(doc.vale_desde)), (texto_legal.RASCUNHO, getdate(add_days(getdate(), 30))))
		self.assertIn("responde em até 5 dias corridos", frappe.db.get_value("Texto Legal", texto_legal.TERMOS, "texto"))

	def test_as_consultas_e_o_crlv_chegam_aos_quatro_textos_ja_gravados_e_o_revisado_fica(self):
		citam = {"termos": "CRLV-e", "certificado-a1": "perguntar à ANTT", "privacidade": "CNPJ.ws", "tratamento-de-dados": "CNPJ.ws"}
		for endereco in citam:
			self.por(endereco, versao="1.2, de 01/01/2027")
		consultas_nos_textos_legais.execute()
		for endereco, texto in citam.items():
			doc = frappe.get_doc("Texto Legal", endereco)
			self.assertIn(texto, doc.texto)
			self.assertEqual(doc.versao, texto_legal.RASCUNHO)
		self.por("privacidade", versao="1.2, de 01/01/2027", revisado=1)
		consultas_nos_textos_legais.execute()
		self.assertEqual(frappe.db.get_value("Texto Legal", "privacidade", "texto"), "<p>Antigo</p>")


class TestAceite(TextosLegais):
	def test_conta_nova_so_faz_nota_depois_de_aceitar(self):
		pessoa = self.pessoa()
		self.assertEqual(texto_legal.falta_aceitar()["ja_aceitou"], False)
		with self.assertRaisesRegex(frappe.ValidationError, "aceite os Termos de uso"):
			texto_legal.exigir()
		with self.assertRaisesRegex(frappe.ValidationError, "mudaram agora"):
			texto_legal.aceitar("0.9")
		inicio = frappe.utils.now_datetime()
		texto_legal.aceitar(self.termos.versao)
		self.assertIsNone(texto_legal.falta_aceitar())
		texto_legal.exigir()
		gravado = frappe.db.get_value("Pessoa", pessoa.name, ["termos_versao", "termos_aceitos_em", "termos_hash"], as_dict=True)
		self.assertEqual(gravado.termos_versao, self.termos.versao)
		self.assertGreaterEqual(gravado.termos_aceitos_em, inicio)
		self.assertEqual(len(gravado.termos_hash), 64)
		frappe.set_user("Administrator")
		self.assertEqual(len(eventos_com(["Termos de uso aceitos"], inicio)), 1)

	def test_versao_nova_pede_outro_aceite_e_so_trava_quando_passa_a_valer(self):
		usuario = self.pessoa().usuario
		texto_legal.aceitar(self.termos.versao)
		for vale_desde, trava in ((add_days(today(), 30), False), (today(), True)):
			frappe.set_user("Administrator")
			self.publicar(versao=f"2.0 de {vale_desde}", vale_desde=vale_desde)
			frappe.set_user(usuario)
			with self.subTest(vale_desde=vale_desde):
				self.assertTrue(texto_legal.falta_aceitar()["ja_aceitou"])
				if trava:
					self.assertRaises(frappe.ValidationError, texto_legal.exigir)
				else:
					texto_legal.exigir()


class TestTermoDoCertificado(TextosLegais):
	def test_sem_o_aceite_recusa_e_com_ele_diz_a_versao_e_o_hash(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Termo de guarda e uso"):
			texto_legal.aceite_do_a1("0")
		gravado = texto_legal.aceite_do_a1("1")
		self.assertEqual(gravado["termo_do_certificado"], frappe.db.get_value("Texto Legal", texto_legal.TERMO_DO_A1, "versao"))
		self.assertEqual(len(gravado["termo_do_certificado_hash"]), 64)


def _troca(doctype, doc):
	original = frappe.get_cached_doc
	return lambda *a, **k: doc if a[0] == doctype else original(*a, **k)
