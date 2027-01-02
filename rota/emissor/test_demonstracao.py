"""Dados de demonstração (#77): o seed cria e recria tudo no Simulado, pelos caminhos do app, sem duplicar,
e recusa rodar em Produção. MariaDB de verdade e os simuladores de sempre.
"""

from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
import frappe.twofactor
import pyotp
from frappe.apps import get_apps
from frappe.boot import get_module_sidebars
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import get_test_client, get_url
from frappe.utils.password import check_password

from rota.emissor import demonstracao, visao_geral
from rota.emissor.report.documentos_do_paa_por_mes_e_uf import documentos_do_paa_por_mes_e_uf
from rota.emissor.test_painel import rotulos
from rota.nucleo import adaptadores, plano
from rota.nucleo.doctype.operadora_do_app import test_operadora_do_app as operadora

CONFIG = adaptadores.CONFIG
# O que o seed liga na Configuração do Emissor; o teste devolve como estava para os outros testes.
LIGADOS = (
	"ambiente", "cobranca_ativa", "paa_ativo", "plano_preco_veiculo", "plano_preco_fixo", "raizes_icp_brasil",
	"cnta_cnpj", "cnta_razao_social", "cnta_a1_cnpj", "cnta_a1_validade", "cnta_a1_titular",
)  # fmt: skip
SITUACOES_DA_NOTA = (
	"Rascunho", "Pronta para emitir", "Emitindo", "Autorizada", "Só CT-e autorizado", "Rejeitada", "Cancelada",
	"Encerrada",
)  # fmt: skip
SITUACOES_DO_VINCULO = ("Chaves enviadas", "Ativo", "Não confere", "Desfeito", "Substituído")
CONTADOS = (
	"User", "Pessoa", "Caminhoneiro", "Emitente", "Certificado", "Empresa", "Membro da Empresa", "Veiculo", "Motorista",
	"Vinculo PAA", "Assinatura", "Nota", "Documento da Nota", "Aparelho", "Entidade",
)  # fmt: skip


class TestDemonstracao(IntegrationTestCase):
	def setUp(self):
		antes = frappe.db.get_singles_dict(CONFIG)  # sem cast: data vazia voltaria como 0001-01-01
		self.config = {campo: antes.get(campo) for campo in LIGADOS}
		self.idioma = frappe.db.get_single_value("System Settings", "language")

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		demonstracao.apagar()
		frappe.db.set_single_value(CONFIG, {k: v for k, v in self.config.items() if v})
		vazios = [k for k, v in self.config.items() if not v]
		frappe.db.delete("Singles", {"doctype": CONFIG, "field": ("in", vazios)})
		if not self.config["cnta_a1_cnpj"]:  # o A1 fictício que o seed enviou
			frappe.db.delete("__Auth", {"doctype": CONFIG, "fieldname": "cnta_a1_envelope"})
		frappe.clear_document_cache(CONFIG, CONFIG)
		frappe.db.set_single_value("System Settings", "language", self.idioma)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o seed faz commit; o teste devolve o site como achou

	def contagem(self):
		return {doctype: frappe.db.count(doctype) for doctype in CONTADOS}

	def caminhoneiros(self, caminho):
		pessoas = frappe.db.get_values("Caminhoneiro", {"caminho": caminho}, "pessoa", pluck=True)
		return set(frappe.db.get_values("Pessoa", {"name": ["in", pessoas]}, "cpf", pluck=True))

	def test_semear_de_novo_recria_sem_duplicar_com_cada_login_e_cada_situacao(self):
		demonstracao.semear()
		primeira = self.contagem()
		demonstracao.semear()

		self.assertEqual(self.contagem(), primeira)
		# Quem entra no app: CPF e o código que chega no E-mail Simulado.
		pessoas = demonstracao.PESSOAS
		self.assertEqual(len({p["cpf"] for p in pessoas.values()}), len(pessoas))
		for chave, p in pessoas.items():
			usuario = frappe.db.get_value("Pessoa", {"cpf": p["cpf"]}, "usuario")
			self.assertTrue(usuario and frappe.db.get_value("User", usuario, "enabled"), chave)
		self.assertEqual(len(self.caminhoneiros("Certificado próprio") & {p["cpf"] for p in pessoas.values()}), 2)
		self.assertEqual(len(self.caminhoneiros("CNTA") & {p["cpf"] for p in pessoas.values()}), 4)
		papeis = frappe.db.get_values("Membro da Empresa", {"cpf": ["in", [p["cpf"] for p in pessoas.values()]],
			"situacao": "Ativo"}, ["empresa", "papel"])  # fmt: skip
		self.assertEqual(sorted(p for _e, p in papeis), ["Gestor", "Gestor", "Operador", "Operador"])
		# Os dois Gestores entram sozinhos como motoristas da Empresa deles. A frota tem mais três: uma vê no app a viagem aberta e a encerrada, um falta convidar e um só recebe os PDFs.
		frota = frappe.db.get_values("Motorista", {"cpf": ["in", [demonstracao.MOTORISTA["cpf"], *(p["cpf"] for p in pessoas.values())]]},
			["name", "acesso"], as_dict=True)  # fmt: skip
		self.assertEqual(sorted(m.acesso or "" for m in frota), ["", "", "Ativo", "Ativo", "Ativo"])
		dela = frappe.db.get_value("Motorista", {"cpf": pessoas["motorista_no_app"]["cpf"]})
		self.assertEqual(set(frappe.db.get_values("Nota", {"motorista": dela}, "situacao", pluck=True)), {"Autorizada", "Encerrada"})
		# Quem entra no Desk: e-mail e senha, com o papel de cada um.
		for email, papel in (
			(demonstracao.ADMIN_CNTA, "Admin da CNTA"), (demonstracao.CONTADOR, "Contador"),
			(demonstracao.OPERADORA, "System Manager"),
		):  # fmt: skip
			self.assertIn(papel, frappe.get_roles(email))
			check_password(email, demonstracao.SENHA_DESK)
		# Cada situação da Nota e do Vínculo com o PAA, a Nota preparada enviada e os dois planos.
		cnpjs = list(demonstracao.CNPJS.values())
		emitentes = frappe.db.get_values("Emitente", {"cnpj": ["in", cnpjs]}, "name", pluck=True)
		for situacao in SITUACOES_DA_NOTA:
			self.assertTrue(frappe.db.exists("Nota", {"emitente": ["in", emitentes], "situacao": situacao}), situacao)
		empresas = frappe.db.get_values("Empresa", {"emitente": ["in", emitentes]}, "name", pluck=True)
		self.assertTrue(frappe.db.exists("Nota", {"empresa": ["in", empresas], "preparo": "Enviada"}))
		cpfs = [p["cpf"] for p in pessoas.values()]
		for situacao in SITUACOES_DO_VINCULO:
			self.assertTrue(frappe.db.exists("Vinculo PAA", {"cpf": ["in", cpfs], "situacao": situacao}), situacao)
		# O Painel da CNTA tem o que mostrar: a Nota autorizada do autônomo entra em "Documentos do PAA por mês".
		frappe.set_user(demonstracao.ADMIN_CNTA)
		_colunas, linhas, _m, grafico = documentos_do_paa_por_mes_e_uf.execute()
		frappe.set_user("Administrator")
		self.assertGreaterEqual(sum(l["autorizados"] for l in linhas), 2)  # o CT-e e o MDF-e
		self.assertTrue(grafico["data"]["labels"])
		em_dia = frappe.get_doc("Assinatura", {"cnpj": demonstracao.CNPJS["tac_cnpj"]})
		atrasada = frappe.get_doc("Assinatura", {"cnpj": demonstracao.CNPJS["tac_cnpj_atrasado"]})
		self.assertEqual((em_dia.situacao, plano.bloqueio(em_dia)), ("Assinada", None))
		self.assertIn("atrasado", plano.bloqueio(atrasada))

	def test_admin_da_cnta_entra_com_o_codigo_do_app_sem_mandar_e_mail(self):
		demonstracao.semear()
		admin = demonstracao.ADMIN_CNTA
		frappe.form_dict.update({"usr": admin, "pwd": demonstracao.SENHA_DESK})
		self.addCleanup(frappe.form_dict.clear)

		with patch("frappe.twofactor.send_token_via_email", side_effect=AssertionError("mandou e-mail")):
			frappe.twofactor.authenticate_for_2factor(admin)
		verificacao = frappe.local.response["verification"]
		self.assertEqual(verificacao["method"], "OTP App")  # sem o QR Code por e-mail: o app já está configurado
		codigo = pyotp.TOTP(demonstracao.SEGREDO_OTP).now()
		entrada = SimpleNamespace(user=admin)
		self.assertTrue(frappe.twofactor.confirm_otp_token(entrada, otp=codigo, tmp_id=frappe.local.response["tmp_id"]))

	def test_semear_deixa_o_setup_do_site_concluido(self):
		demonstracao.semear()

		self.assertTrue(frappe.is_setup_complete())

	def test_recusa_em_producao_sem_criar_nada(self):
		frappe.db.set_single_value(CONFIG, "ambiente", "Produção")
		antes = self.contagem()

		with self.assertRaisesRegex(frappe.ValidationError, "Produção"):
			demonstracao.semear()

		self.assertEqual(self.contagem(), antes)

	def test_o_desktop_mostra_o_bom_trecho_a_cada_usuario_do_desk(self):
		demonstracao.semear()
		for email in (demonstracao.ADMIN_CNTA, demonstracao.CONTADOR, demonstracao.OPERADORA):
			frappe.set_user(email)
			frappe.local.request_cache.clear()  # get_apps guarda o resultado por requisição
			self.assertIn("Nota Fácil Caminhoneiro", [a["title"] for a in get_apps()], email)
		frappe.set_user("Administrator")

	def test_contador_entra_no_desk_e_so_ve_a_tabela_de_icms(self):
		demonstracao.semear()
		cliente = get_test_client()
		corpo = {"usr": demonstracao.CONTADOR, "pwd": demonstracao.SENHA_DESK}
		resposta = make_request(cliente.post, (urljoin(get_url(), "/api/method/login"),), {"data": corpo})
		self.assertEqual(resposta.status_code, 200, resposta.json)
		self.assertNotIn("verification", resposta.json)

		frappe.set_user(demonstracao.CONTADOR)
		frappe.clear_cache(user=demonstracao.CONTADOR)
		self.assertEqual({k: rotulos(v) for k, v in get_module_sidebars().items()}, {"Emissor": ["Tributos", "Alíquotas de ICMS", "Descontos do autônomo", "PAA da CNTA", "ICMS do autônomo"]})
		self.assertTrue(frappe.has_permission("Aliquota de ICMS", "write"))
		for doctype in ("Nota", "Emitente", "Configuracao do Emissor", "Operadora do App"):
			self.assertFalse(frappe.has_permission(doctype, "read"), doctype)

	def test_a_operadora_de_verdade_ja_preenchida_fica(self):
		operadora.preencher(razao_social="EMPRESA DE VERDADE LTDA", telefone="+55 61 3333-4444")
		self.addCleanup(lambda: (operadora.limpar(), frappe.db.commit()))  # nosemgrep: frappe-manual-commit
		demonstracao.semear()
		doc = frappe.get_doc("Operadora do App")
		self.assertEqual((doc.razao_social, doc.telefone, doc.email), ("EMPRESA DE VERDADE LTDA", "+55 61 3333-4444", operadora.FICTICIA["email"]))

	def test_operadora_ficticia_preenchida_e_a_equipe_entra_na_visao_geral(self):
		demonstracao.semear()
		self.assertFalse([p for p in visao_geral.o_que_falta() if p["item"].startswith("Operadora do app")])
		self.assertIn("FICTICIA", frappe.db.get_single_value("Operadora do App", "razao_social"))
		self.assertEqual(frappe.db.get_value("User", demonstracao.OPERADORA, "default_workspace"), visao_geral.WORKSPACE)
		for email in (demonstracao.ADMIN_CNTA, demonstracao.CONTADOR, demonstracao.OPERADORA):
			self.assertEqual(frappe.db.get_value("User", email, "language"), "pt-BR")  # o Desk em português
		self.assertEqual(frappe.db.get_single_value("System Settings", "language"), "pt-BR")

		demonstracao.apagar()
		self.assertIn("Operadora do app: Razão social", [p["item"] for p in visao_geral.o_que_falta()])
