"""Painel da CNTA (#70): o Admin da CNTA no Desk, com 2FA e sessão curta, e o que ele nunca lê. MariaDB de
verdade, HTTP de verdade (outra conexão), segundo fator calculado por fora com pyotp, sem serviço real.
"""

import base64
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin

import frappe
import pyotp
from frappe.boot import get_module_sidebars
from cryptography.hazmat.primitives.asymmetric import rsa
from frappe.modules.import_file import import_file_by_path
from frappe.tests.test_api import FrappeAPITestCase, make_request
from frappe.twofactor import get_otpsecret_for_, two_factor_is_enabled_for_
from frappe.utils import add_to_date, get_test_client, get_url, now_datetime
from frappe.utils.password import update_password

from rota.emissor import painel, test_paa
from rota.emissor.demonstracao import PESSOAS
from rota.emissor.patches import data_do_desk
from rota.emissor.test_emissao import Emissao
from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import enviar_a1
from rota.nucleo.test_certificado import SENHA as SENHA_A1
from rota.nucleo.test_configuracao import CNPJ_CNTA
from rota.tests.certificados import CONFIG, gerar_a1

SENHA = "Senha-Ficticia-70-Painel!"  # dado fictício, só deste teste


def url(metodo):
	return urljoin(get_url(), f"/api/method/{metodo}")


def quem(cliente):
	"""Quem o servidor vê neste cliente: o usuário, "Guest" ou nada, se a sessão acabou."""
	return make_request(cliente.get, (url("frappe.auth.get_logged_user"),)).json.get("message")


class ComAdmin(FrappeAPITestCase):
	"""Um admin da CNTA fictício e o cliente HTTP dele."""

	def setUp(self):
		super().setUp()
		self.usuarios = []
		self.conta_de_envio()
		self.admin = self.novo_usuario(painel.PAPEL)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for usuario in self.usuarios:
			frappe.delete_doc("User", usuario, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o HTTP de verdade gravou em outra conexão
		super().tearDown()

	def conta_de_envio(self):
		"""O Frappe manda o QR do segundo fator pela fila dele, que pede uma conta de envio. No teste nada sai
		(frappe.in_test); em produção é a mesma conta de envio da Configuração do Emissor."""
		if frappe.db.exists("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}):
			return
		conta = frappe.get_doc(
			{
				"doctype": "Email Account", "email_account_name": "Teste 70 envio", "email_id": "envio-70@exemplo.test",
				"enable_outgoing": 1, "default_outgoing": 1, "smtp_server": "smtp.exemplo.test", "smtp_port": 587,
				"use_tls": 1, "awaiting_password": 1,
			}
		).insert(ignore_permissions=True)  # fmt: skip
		self.addCleanup(lambda: (frappe.delete_doc("Email Account", conta.name, force=True), frappe.db.commit()))  # nosemgrep

	def novo_usuario(self, *papeis):
		email = f"admin-cnta-{frappe.generate_hash(length=8)}@exemplo.com"
		frappe.get_doc(
			{
				"doctype": "User", "email": email, "first_name": "Admin Fictício", "send_welcome_email": 0,
				"roles": [{"role": papel} for papel in papeis],
			}
		).insert(ignore_permissions=True)  # fmt: skip
		update_password(email, SENHA)
		self.usuarios.append(email)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o HTTP de verdade lê de outra conexão
		return email

	def entrar_admin(self, usuario=None):
		"""Entra pelo HTTP, com o segundo fator se o servidor pedir. Devolve (cliente, resposta do login)."""
		usuario = usuario or self.admin
		cliente = get_test_client()
		resposta = make_request(cliente.post, (url("login"),), {"data": {"usr": usuario, "pwd": SENHA}})
		if resposta.json.get("verification"):
			frappe.db.rollback()
			codigo = pyotp.TOTP(get_otpsecret_for_(usuario)).now()
			resposta = make_request(
				cliente.post,
				(url("login"),),
				{"data": {"usr": usuario, "pwd": SENHA, "otp": codigo, "tmp_id": resposta.json["tmp_id"]}},
			)
		return cliente, resposta


class TestPapel(ComAdmin):
	def test_papel_do_desk_com_2fa_obrigatorio_e_so_dele(self):
		papel = frappe.get_doc("Role", painel.PAPEL)
		self.assertEqual((papel.desk_access, papel.two_factor_auth), (1, 1))
		self.assertTrue(frappe.get_system_settings("enable_two_factor_auth"))
		self.assertTrue(two_factor_is_enabled_for_(self.admin))
		# O segundo fator é só do admin: o Contador e o Caminhoneiro entram como sempre.
		contador = self.novo_usuario("Contador")
		self.assertFalse(two_factor_is_enabled_for_(contador))

	def test_login_do_admin_sem_o_segundo_fator_nao_abre_sessao(self):
		cliente = get_test_client()
		r = make_request(cliente.post, (url("login"),), {"data": {"usr": self.admin, "pwd": SENHA}})

		self.assertTrue(r.json.get("verification"))
		self.assertNotEqual(r.json.get("message"), "Logged In")
		self.assertNotEqual(quem(cliente), self.admin)

	def test_login_com_o_segundo_fator_certo_abre_e_o_errado_nao(self):
		cliente = get_test_client()
		r = make_request(cliente.post, (url("login"),), {"data": {"usr": self.admin, "pwd": SENHA}})
		frappe.db.rollback()
		errado = make_request(
			cliente.post, (url("login"),),
			{"data": {"usr": self.admin, "pwd": SENHA, "otp": "000000", "tmp_id": r.json["tmp_id"]}},
		)  # fmt: skip
		self.assertNotEqual(errado.json.get("message"), "Logged In")

		cliente, certo = self.entrar_admin()
		self.assertEqual(certo.json["message"], "Logged In")
		self.assertEqual(quem(cliente), self.admin)

	def test_sessao_do_admin_expira_em_meia_hora_parada(self):
		cliente, _ = self.entrar_admin()
		hash_sid, dados = frappe.db.get_value("Sessions", {"user": self.admin}, ["sid", "sessiondata"], order_by="lastupdate desc")
		dados = frappe.parse_json(dados)
		self.assertEqual(dados["session_expiry"], painel.SESSAO_PARADA)
		self.assertTrue(dados["session_end"])  # e um teto, mesmo com uso contínuo
		self.assertEqual(quem(cliente), self.admin)

		# 31 minutos sem uso: o Frappe, com o prazo global de dias, ainda manteria; com o do papel, não.
		dados["last_updated"] = str(add_to_date(now_datetime(), minutes=-31))
		frappe.cache.hset("session", hash_sid, dados)
		self.assertNotEqual(quem(cliente), self.admin)

	def test_sessao_do_admin_tem_teto_mesmo_em_uso_continuo(self):
		cliente, _ = self.entrar_admin()
		hash_sid, dados = frappe.db.get_value("Sessions", {"user": self.admin}, ["sid", "sessiondata"], order_by="lastupdate desc")
		dados = frappe.parse_json(dados)
		dados["session_end"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
		frappe.cache.hset("session", hash_sid, dados)
		self.assertNotEqual(quem(cliente), self.admin)

	def test_admin_nao_acumula_caminhoneiro_nem_equipe_de_empresa(self):
		for papel in ("Caminhoneiro", "Equipe da Empresa"):
			with self.assertRaises(frappe.ValidationError):
				frappe.get_doc("User", self.admin).add_roles(papel)
			self.assertNotIn(papel, frappe.get_roles(self.admin))


def certidao(**mudancas):
	return {
		"doctype": "Certidao do PES", "tipo": "Certidão negativa federal", "validade": add_to_date(None, days=90),
		"arquivo": "/private/files/certidao-ficticia.pdf", **mudancas,
	}  # fmt: skip


class TestCertidoes(ComAdmin):
	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Certidao do PES")
		frappe.db.delete("E-mail Simulado", {"destino": ["in", self.usuarios]})
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	def como(self, usuario, funcao, *args, **kwargs):
		frappe.set_user(usuario)
		try:
			return funcao(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def cadastrar(self, usuario=None, **mudancas):
		return self.como(usuario or self.admin, lambda: frappe.get_doc(certidao(**mudancas)).insert())

	def test_admin_cadastra_a_certidao_com_tipo_validade_e_pdf(self):
		doc = self.cadastrar()
		doc = frappe.get_doc("Certidao do PES", doc.name)
		self.assertEqual(
			(doc.tipo, str(doc.validade), doc.arquivo),
			("Certidão negativa federal", str(add_to_date(None, days=90).date()), "/private/files/certidao-ficticia.pdf"),
		)

	def test_pede_tipo_validade_e_um_pdf(self):
		for mudanca in ({"tipo": ""}, {"validade": None}, {"arquivo": ""}, {"arquivo": "/private/files/foto.png"}):
			with self.assertRaises(frappe.ValidationError, msg=str(mudanca)):
				self.cadastrar(**mudanca)

	def test_so_o_admin_e_a_plataforma_mexem_nas_certidoes(self):
		contador = self.novo_usuario("Contador")
		with self.assertRaises(frappe.PermissionError):
			self.cadastrar(contador)
		doc = self.cadastrar()
		self.assertFalse(frappe.has_permission("Certidao do PES", "read", doc=doc, user=contador))
		self.assertTrue(frappe.has_permission("Certidao do PES", "read", doc=doc, user="Administrator"))

	def test_avisa_o_admin_uma_vez_quando_faltam_30_dias_ou_menos(self):
		perto = self.cadastrar(tipo="Estadual", validade=add_to_date(None, days=30))
		longe = self.cadastrar(tipo="Municipal", validade=add_to_date(None, days=31))

		painel.avisar_certidoes()
		painel.avisar_certidoes()  # no mesmo dia, de novo: nada

		avisos = frappe.get_all("E-mail Simulado", {"destino": self.admin}, ["assunto", "texto"])
		self.assertEqual(len(avisos), 1)
		self.assertIn("Estadual", avisos[0].texto)
		self.assertNotIn("Municipal", avisos[0].texto)
		self.assertTrue(frappe.db.get_value("Certidao do PES", perto.name, "avisada_em"))
		self.assertFalse(frappe.db.get_value("Certidao do PES", longe.name, "avisada_em"))

	def test_o_prazo_da_certidao_vai_por_extenso(self):
		self.assertEqual(
			[painel._prazo(d) for d in (15, 1, 0, -1, -6)],
			["vence em 15 dias", "vence em 1 dia", "vence hoje", "venceu há 1 dia", "venceu há 6 dias"],
		)

	def test_renovar_a_certidao_rearma_o_aviso(self):
		doc = self.cadastrar(validade=add_to_date(None, days=10))
		painel.avisar_certidoes()
		doc.reload()
		self.assertTrue(doc.avisada_em)

		doc.validade = add_to_date(None, days=365)
		doc.save(ignore_permissions=True)
		self.assertFalse(doc.avisada_em)


# --- o que o painel mostra e o que nunca mostra ---

RELATORIO_EMITENTES = "Emitentes do PAA"
RELATORIO_DOCUMENTOS = "Documentos do PAA por mes e UF"
RELATORIO_CERTIDOES = "Certidoes do PES"
# O que não pode sair do painel, nem como coluna nem como valor (spec #51, seção do Admin da CNTA).
PROIBIDOS = ("valor", "nfe", "nf-e", "tomador", "toma", "chave", "cnpj", "peso", "ciot", "xml")
# DocTypes do app que o admin da CNTA não lê, nem pelo HTTP: só enxerga o painel.
SEM_LEITURA = (
	"Nota", "Documento da Nota", "NF-e da Nota", "Participante da Nota", "Caminhoneiro", "Emitente", "Vinculo PAA",
	"Espelho PAA", "Certificado", "Pessoa", "Empresa", "Veiculo", "Motorista", "Apolice", "Assinatura",
	"Evento de Auditoria", "Aparelho", "Configuracao do Emissor", "Chamado",
)  # fmt: skip


class TestPainel(ComAdmin, Emissao):
	"""Um caminhoneiro com CNPJ, um autônomo no PAA (dois Caminhoneiros) e um admin da CNTA, tudo no Simulado."""

	zerar_feed = test_paa.TestPAA.zerar_feed
	svrs_vincula = test_paa.TestPAA.svrs_vincula
	tac_cpf = test_paa.TestPAA.tac_cpf
	restaurar = test_paa.TestPAA.restaurar
	autorizada = test_paa.TestPAA.autorizada
	desfazer_vinculo = test_paa.TestPAA.desfazer_vinculo

	def setUp(self):
		super().setUp()
		antes = frappe.db.get_singles_dict(CONFIG)
		antes = {c: antes.get(c) for c in test_paa.CAMPOS_CNTA}
		self.addCleanup(self.restaurar, antes)
		frappe.db.set_single_value(CONFIG, {"paa_ativo": 1, "cnta_cnpj": CNPJ_CNTA, "cnta_razao_social": "CNTA FICTICIA"})
		pfx = gerar_a1(CNPJ_CNTA, SENHA_A1, "CNTA FICTICIA", cpf=test_paa.CPF_RESPONSAVEL_CNTA)
		enviar_a1("cnta", base64.b64encode(pfx).decode(), SENHA_A1)
		frappe.db.commit()  # nosemgrep
		self.zerar_feed()
		self.chave = rsa.generate_private_key(public_exponent=65537, key_size=1024)
		self.tac = self.tac_cpf()
		for integracao in ("autorizador_cte", "autorizador_mdfe", "emissor_nacional"):
			self.addCleanup(adaptadores.escolher_resposta, integracao, adaptadores.simulador(integracao).respostas[0])
		self.nota_paa = self.autorizada()
		self.nota_a1 = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(self.nota_a1.situacao, "Autorizada")
		self.cliente_admin, _ = self.entrar_admin()

	def tearDown(self):
		frappe.db.rollback()
		vinculos = frappe.get_all("Vinculo PAA", {"cpf": ["in", self.cpfs]}, pluck="name")
		frappe.db.delete("__Auth", {"doctype": "Vinculo PAA", "name": ["in", vinculos]})
		frappe.db.delete("Vinculo PAA", {"name": ["in", vinculos]})
		self.zerar_feed()
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	def relatorio(self, cliente, nome, **filtros):
		r = make_request(
			cliente.post, (url("frappe.desk.query_report.run"),), {"json": {"report_name": nome, "filters": filtros}}
		)
		return r.status_code, r.json.get("message")

	def linhas(self, nome):
		status, resultado = self.relatorio(self.cliente_admin, nome)
		self.assertEqual(status, 200, resultado)
		return resultado["result"]

	def test_emitentes_so_do_caminho_paa_com_cpf_nome_e_situacao_do_vinculo(self):
		status, r = self.relatorio(self.cliente_admin, RELATORIO_EMITENTES)

		self.assertEqual(status, 200)
		self.assertEqual({c["fieldname"] for c in r["columns"]}, {"cpf", "nome", "situacao", "serie", "ativo_em", "ativo"})
		demonstracao = {p["cpf"] for p in PESSOAS.values()}  # o site pode estar semeado (dev/wt semear)
		meus = [l for l in r["result"] if l["cpf"] not in demonstracao]
		self.assertEqual(len(meus), 1)  # o caminhoneiro com CNPJ não está no PAA
		linha = meus[0]
		self.assertEqual((linha["cpf"], linha["nome"], linha["situacao"], linha["serie"]), (self.tac.cpf, "ZE DO PAA", "Ativo", 971))
		self.assertEqual(linha["ativo"], 1)

	def test_vinculo_desfeito_aparece_com_a_situacao_e_nao_conta_como_ativo(self):
		self.desfazer_vinculo()

		linha = next(l for l in self.linhas(RELATORIO_EMITENTES) if l["cpf"] == self.tac.cpf)

		self.assertEqual((linha["situacao"], linha["ativo"]), ("Desfeito", 0))

	def test_notas_por_mes_e_uf_contam_so_o_paa_e_sem_valor_nem_tomador(self):
		status, r = self.relatorio(self.cliente_admin, RELATORIO_DOCUMENTOS)

		self.assertEqual(status, 200)
		self.assertEqual([c["fieldname"] for c in r["columns"]], ["mes", "uf", "autorizados", "rejeitados"])
		documentos = len([d for d in self.nota_paa.documentos if d.autorizado_em])
		self.assertGreaterEqual(documentos, 2)  # CT-e e MDF-e
		self.assertEqual(
			r["result"], [{"mes": now_datetime().strftime("%m/%Y"), "uf": "GO", "autorizados": documentos, "rejeitados": 0}]
		)
		self.assertEqual(r["chart"]["data"]["labels"], [now_datetime().strftime("%m/%Y")])

	def test_documento_rejeitado_entra_na_contagem_de_rejeitados_do_mes(self):
		cte = self.documento(self.nota_paa, "CT-e")
		frappe.db.set_value("Documento da Nota", cte.name, {"situacao": "Rejeitado", "autorizado_em": None})
		frappe.db.commit()  # nosemgrep

		linha = self.linhas(RELATORIO_DOCUMENTOS)[0]

		self.assertEqual(linha["rejeitados"], 1)

	def test_nada_de_valor_nfe_tomador_nem_dado_do_outro_caminho_no_que_o_painel_devolve(self):
		nota = frappe.get_doc("Nota", self.nota_paa.name)
		sensiveis = [str(nota.valor_frete), str(nota.valor_carga), nota.produto, self.documento(nota, "CT-e").chave]
		sensiveis += [n.chave for n in nota.nfes if n.chave] + [self.emitente().cnpj or "sem-cnpj"]
		for nome in (RELATORIO_EMITENTES, RELATORIO_DOCUMENTOS, RELATORIO_CERTIDOES):
			_, r = self.relatorio(self.cliente_admin, nome)
			texto = frappe.as_json(r).lower()
			for campo in {c["fieldname"] for c in r["columns"]}:
				self.assertFalse(any(p in campo for p in PROIBIDOS), f"{nome}: coluna {campo}")
			for dado in sensiveis:
				self.assertNotIn(str(dado).lower(), texto, f"{nome} devolveu {dado}")

	def test_admin_nao_le_nenhum_outro_doctype_do_app_nem_pelo_http(self):
		for doctype in SEM_LEITURA:
			self.assertFalse(frappe.has_permission(doctype, "read", user=self.admin), doctype)
		for metodo, dados in (
			("frappe.client.get_list", {"doctype": "Nota", "fields": ["name", "valor_frete"]}),
			("frappe.client.get", {"doctype": "Nota", "name": self.nota_paa.name}),
			("frappe.client.get_list", {"doctype": "Emitente", "fields": ["name", "cnpj"]}),
			("frappe.client.get_list", {"doctype": "Caminhoneiro", "fields": ["name", "cpf"]}),
			("frappe.client.get_count", {"doctype": "Nota"}),
		):
			r = make_request(self.cliente_admin.post, (url(metodo),), {"json": dados})
			self.assertEqual(r.status_code, 403, f"{metodo} {dados}: {r.json}")
		r = make_request(self.cliente_admin.post, (url("frappe.desk.reportview.get"),), {"json": {"doctype": "Nota", "fields": ["name"]}})
		self.assertEqual(r.status_code, 403)

	def test_admin_nao_roda_relatorio_de_outro_doctype(self):
		for nome in ("Permitted Documents For User", "Database Storage Usage By Tables"):
			status, _ = self.relatorio(self.cliente_admin, nome)
			self.assertEqual(status, 403, nome)

	def test_caminhoneiros_e_contador_nao_abrem_o_painel(self):
		contador = self.novo_usuario("Contador")
		cliente_contador, _ = self.entrar_admin(contador)
		for ator, cliente in (("Caminhoneiro com CNPJ", self.eu.cliente), ("Autônomo", self.tac.cliente), ("Contador", cliente_contador)):
			for nome in (RELATORIO_EMITENTES, RELATORIO_DOCUMENTOS, RELATORIO_CERTIDOES):
				status, _ = self.relatorio(cliente, nome)
				self.assertEqual(status, 403, f"{ator}: {nome}")
			r = make_request(cliente.post, (url("frappe.client.get_list"),), {"json": {"doctype": "Certidao do PES"}})
			self.assertEqual(r.status_code, 403, ator)

	def test_ler_os_emitentes_fica_na_trilha_de_auditoria_sem_cpf(self):
		antes = frappe.db.count("Evento de Auditoria", {"acao": "Painel da CNTA lido"})
		self.linhas(RELATORIO_EMITENTES)
		frappe.db.rollback()

		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Painel da CNTA lido"}, order_by="name desc")
		self.assertEqual(frappe.db.count("Evento de Auditoria", {"acao": "Painel da CNTA lido"}), antes + 1)
		self.assertEqual(evento.usuario, self.admin)
		self.assertNotIn(self.tac.cpf, evento.mudanca or "")


# --- o Desk: área de trabalho, menu lateral e cartões ---

MENU_DO_ADMIN = [
	"PAA da CNTA", "Painel da CNTA", "Emitentes do PAA", "Suspensões do Emitente", "Documentos por mês e UF",
	"Certidões do PES", "Relatório de certidões",
]  # fmt: skip


def rotulos(sidebar):
	"""O que o Desk mostra: o servidor deixa o título de seção sem links, e o Desk o esconde."""
	itens = sidebar["items"]
	return [
		i["label"] for k, i in enumerate(itens)
		if i["type"] != "Section Break" or (k + 1 < len(itens) and itens[k + 1].get("child"))
	]  # fmt: skip


class TestDesk(ComAdmin):
	def test_admin_novo_entra_no_painel_com_o_menu_so_do_painel(self):
		usuario = frappe.get_doc("User", self.admin)
		self.assertEqual((usuario.default_workspace, usuario.module_profile), (painel.WORKSPACE, painel.PAPEL))

		frappe.set_user(self.admin)
		try:
			menus = get_module_sidebars()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(list(menus), ["Emissor"])
		self.assertEqual(rotulos(menus["Emissor"]), MENU_DO_ADMIN)

	def test_quem_e_tambem_da_plataforma_mantem_o_desk_inteiro(self):
		usuario = self.novo_usuario(painel.PAPEL, "System Manager")
		self.assertFalse(any(frappe.db.get_value("User", usuario, ["module_profile", "default_workspace"])))

	def test_painel_abre_para_o_admin_com_cartoes_grafico_e_atalhos(self):
		cliente, _ = self.entrar_admin()
		r = make_request(
			cliente.post, (url("frappe.desk.desktop.get_desktop_page"),),
			{"json": {"page": frappe.as_json({"name": painel.WORKSPACE, "title": painel.WORKSPACE, "public": 1})}},
		)  # fmt: skip
		self.assertEqual(r.status_code, 200, r.json)
		pagina = r.json["message"]
		self.assertEqual(
			sorted(c["label"] for c in pagina["number_cards"]["items"]),
			["Certidões a vencer ou vencidas", "Emitentes ativos no PAA"],
		)
		self.assertEqual([c["chart_name"] for c in pagina["charts"]["items"]], ["Documentos do PAA por mes"])
		self.assertEqual(len(pagina["shortcuts"]["items"]), 4)

	def test_cartoes_calculam_pelos_relatorios_e_sem_outra_permissao(self):
		for cartao in ("Emitentes ativos no PAA", "Certidoes a vencer ou vencidas"):
			doc = frappe.get_doc("Number Card", cartao)
			self.assertEqual(doc.type, "Report")
			colunas = [c["fieldname"] for c in frappe.get_attr(
				f"rota.emissor.report.{frappe.scrub(doc.report_name)}.{frappe.scrub(doc.report_name)}.colunas")()]
			self.assertIn(doc.report_field, colunas)


GRUPOS = [
	"Dia a dia", "Clientes", "Frete", "Tributos", "Configurações", "Auditoria e privacidade", "PAA da CNTA", "Simulador",
]  # fmt: skip
# Fora do menu, de propósito: abre pela ligação de um cadastro ou é só mecanismo. O suporte técnico chega pela busca.
PELA_LIGACAO = {"Caminhoneiro", "Veiculo", "Apolice", "Aparelho", "Membro da Empresa", "Motorista", "Certificado"}
MECANISMO = {
	"Arquivo Guardado Simulado", "Dados do Evento", "Hash do Dia", "Cursor do DFeDistPAA", "Vinculo Simulado", "Espelho PAA",
	"Evento Asaas", "Foto da DANFE", "Permissao Retirada", "Tabela do RNTRC",
}  # fmt: skip
# Palavras comuns de rótulo em inglês. Siglas e nomes técnicos (CNPJ, cStat, bucket, token) ficam de fora.
INGLES = {
	"name", "status", "date", "type", "amount", "description", "enabled", "disabled", "active", "inactive",
	"pending", "draft", "submitted", "cancelled", "canceled", "open", "closed", "yes", "error", "success", "failed",
	"settings", "user", "created", "updated", "title", "details", "notes", "address", "phone", "company", "customer",
	"value", "from", "start", "end", "new", "edit", "delete", "save", "none", "other", "approved", "rejected", "paid",
	"unpaid", "overdue", "sent", "received", "reason", "comment", "attachment", "file", "label", "number", "owner",
	"payment", "invoice", "subscription", "certificate", "vehicle", "driver", "note", "the", "and", "of", "for", "with",
}  # fmt: skip


def em_ingles(texto):
	return sorted(INGLES & set(frappe.scrub(texto or "").split("_")))


class TestMenuLateral(FrappeAPITestCase):
	"""O menu lateral do Desk é um só (#77): os grupos em pt-BR, com todo DocType do app, sem link quebrado."""

	# O grupo "Frete" do menu é dividido por assunto (#127); o Emissor sem Frete não tem nenhum deles.
	SUBGRUPOS_DO_FRETE = (
		"Frete: Cargas e Fretes", "Frete: Viagens", "Frete: Dinheiro", "Frete: Pessoas e Entidades", "Frete: Filas da equipe",
		"Frete: Tabelas e parâmetros",
	)  # fmt: skip

	def itens(self):
		return frappe.get_doc("Sidebar", "Emissor").items

	def test_um_menu_so_com_os_grupos_em_ordem_e_icone_em_cada_um(self):
		self.assertNotIn("Nucleo", get_module_sidebars())  # o Núcleo é só código: o menu dele está no do Emissor
		secoes = [i for i in self.itens() if i.type == "Section Break"]
		esperados = [r for g in GRUPOS for r in (self.SUBGRUPOS_DO_FRETE if g == "Frete" else (g,))]
		self.assertEqual([i.label for i in secoes], esperados)
		self.assertTrue(all(i.icon for i in secoes))
		# todo link vem dentro de um grupo
		self.assertEqual(self.itens()[0].type, "Section Break")
		self.assertTrue(all(i.child for i in self.itens() if i.type == "Link"))

	def test_o_menu_importado_com_data_no_futuro_entra_de_novo_no_migrate(self):
		menu = frappe.get_app_path("rota", "emissor", "sidebar", "emissor", "emissor.json")
		frappe.db.delete("Sidebar Item", {"parent": "Emissor", "label": ["like", "Frete: %"]})
		frappe.db.set_value("Sidebar", "Emissor", "modified", "2027-01-06 09:00:00", update_modified=False)
		import_file_by_path(menu)
		self.assertFalse([i for i in self.itens() if (i.label or "").startswith("Frete: ")])  # a data maior faz o Frappe pular
		data_do_desk.execute()
		import_file_by_path(menu)
		self.assertTrue([i for i in self.itens() if (i.label or "").startswith("Frete: ")])

	def test_todo_link_do_menu_aponta_para_algo_que_existe(self):
		for item in self.itens():
			if item.type == "Link":
				self.assertTrue(frappe.db.exists(item.link_type, item.link_to), f"{item.label} -> {item.link_to}")

	def test_todo_doctype_do_app_esta_num_grupo(self):
		"""Quem cria um DocType do app põe uma linha num grupo do menu (rota/emissor/sidebar) ou diz aqui por que ele fica fora."""
		no_menu = {i.link_to for i in self.itens() if i.type == "Link" and i.link_type == "DocType"}
		do_app = set(frappe.get_all("DocType", {"module": ["in", frappe.get_module_list("rota")], "istable": 0, "custom": 0}, pluck="name"))
		self.assertEqual(do_app - no_menu, PELA_LIGACAO | MECANISMO, "fora de um grupo do menu")
		self.assertEqual(no_menu - do_app, set(), "no menu, mas não é do app")

	def test_rotulos_e_opcoes_em_portugues(self):
		achados = [f"menu: {i.label}" for i in self.itens() if em_ingles(i.label)]
		for doctype in frappe.get_all("DocType", {"module": ["in", frappe.get_module_list("rota")]}, pluck="name"):
			for campo in frappe.get_meta(doctype).fields:
				textos = [campo.label] + ((campo.options or "").split("\n") if campo.fieldtype == "Select" else [])
				achados += [f"{doctype}.{campo.fieldname}: {t}" for t in textos if em_ingles(t)]
		self.assertEqual(achados, [])
