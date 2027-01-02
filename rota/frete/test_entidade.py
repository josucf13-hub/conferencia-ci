"""Entidade: rede, benefícios e indicadores (#118), como o admin, o membro, a Empresa e a equipe no Desk.

Rede de teste com 3 níveis: raiz > meio > base. O admin nunca lê Carga, Frete, Candidatura, Convite, Ocorrência, Denúncia
nem Nota, por porta nenhuma. A filiação só aparece para a própria pessoa e para a Entidade que ela autorizou.
"""

from urllib.parse import urlencode

import frappe
from frappe.utils import add_days, add_months, add_to_date, get_first_day, getdate, now_datetime

from rota.emissor import visao_geral
from rota.frete import cadastro, carga, contratacao, entidade, filas, prioridade
from rota.frete.test_contratar import ComContrato
from rota.frete.test_publicar_carga import PISO
from rota.nucleo import adaptadores, cadastro as cadastro_do_nucleo, conta, empresa
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import bloqueios
from rota.nucleo.test_aparelho import PIN
from rota.nucleo.test_certificado import gerar_cnpj

ADMIN, SUSPENSAO = entidade.ADMIN, entidade.SUSPENSAO
MOTIVO = "Uso indevido de um benefício"


class ComEntidade(ComContrato):
	"""A raiz é a Entidade de origem do Caminhoneiro de sempre (`self.eu`), já aprovado; `self.admin` a administra."""

	def setUp(self):
		self.redes = []
		super().setUp()
		self.raiz = self.entidade
		frappe.db.set_value("Entidade", self.raiz, {"teto_da_rede": 10, "cnpj": gerar_cnpj()})
		self.admin = self.novo_admin(self.raiz)
		self.como(self.admin, entidade.responder, self.raiz, self.membro(self.eu), 1)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login, a API e a fila leem por outra conexão

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete(SUSPENSAO)
		frappe.db.delete(ADMIN)
		frappe.db.delete("Alerta", {"alvo": "Recursos contra Entidade"})
		frappe.db.delete("E-mail Simulado", {"assunto": ["like", "%Fechou Frete%"]})
		self.configurar(prioridade_ligada=0)
		redes = self.redes
		super().tearDown()
		frappe.db.delete("Entidade", {"name": ["in", redes]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login, a API e a fila leem por outra conexão

	def membro(self, ator):
		return frappe.db.get_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": ator.cpf})})

	def situacao_do_membro(self, ator=None):
		return frappe.db.get_value("Caminhoneiro", self.membro(ator or self.eu), "entidade_situacao")

	def novo_admin(self, nome):
		"""A equipe convida no Desk e a pessoa aceita no app."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login, a API e a fila leem por outra conexão
		ator = self.logado()
		frappe.get_doc({"doctype": ADMIN, "entidade": nome, "cpf": ator.cpf, "email": ator.email}).insert()
		[convite] = self.como(ator, entidade.minhas)["convites"]
		self.como(ator, entidade.aceitar, convite["name"])
		return ator

	def abaixo(self, admin, de, com_termo=True):
		"""Cria uma Entidade abaixo pelo app; o admin convidado aceita o convite e o termo da rede."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login, a API e a fila leem por outra conexão
		novo, nome = self.logado(), f"Entidade de teste {frappe.generate_hash(length=6)}"
		self.redes.append(nome)
		self.como(admin, entidade.criar_abaixo, de, nome, gerar_cnpj(), novo.cpf, novo.email)
		self.como(novo, entidade.aceitar, self.como(novo, entidade.minhas)["convites"][0]["name"])
		if com_termo:
			self.como(novo, entidade.aceitar_termo, nome, entidade.TERMO_VERSAO)
		return novo, nome

	def escolher(self, ator, nome):
		return self.como(ator, cadastro_do_nucleo.salvar_caminhoneiro, entidade_origem=nome, entidade_aceite=1)

	def suspender(self, **mudancas):
		dados = {"motivo": MOTIVO, "descricao": "Fato fictício do teste.", **mudancas}
		self.como(self.admin, entidade.suspender, self.raiz, self.membro(self.eu), **dados)
		return frappe.get_last_doc(SUSPENSAO, {"caminhoneiro": self.membro(self.eu)}).name

	def decidir(self, nome, situacao, resposta="Conferido com os documentos."):
		doc = frappe.get_doc(SUSPENSAO, nome)
		doc.update({"situacao": situacao, "resposta": resposta})
		doc.save()

	def recusa(self, texto, ator, funcao, *args, **dados):
		with self.assertRaisesRegex(frappe.ValidationError, texto):
			self.como(ator, funcao, *args, **dados)

	def emails_para(self, ator):
		return frappe.get_all("E-mail Simulado", {"destino": ator.email}, ["assunto", "texto"], order_by="creation, name")


class TestRede(ComEntidade):
	def test_rede_de_tres_niveis_com_convite_termo_e_percentual_ate_o_teto(self):
		admin_meio, meio = self.abaixo(self.admin, self.raiz, com_termo=False)
		# Sem o termo, só o termo: nada de membros nem de números.
		so_o_termo = self.como(admin_meio, entidade.painel, meio)
		self.assertEqual(set(so_o_termo), {"entidade", "termo"})
		self.recusar_sem_acesso(admin_meio, entidade.criar_abaixo, meio, "Outra", gerar_cnpj(), "", "")
		self.recusa("O termo mudou", admin_meio, entidade.aceitar_termo, meio, "versao-velha")
		self.como(admin_meio, entidade.aceitar_termo, meio, entidade.TERMO_VERSAO)

		admin_base, base = self.abaixo(admin_meio, meio)
		self.assertFalse(self.como(admin_base, entidade.painel, base)["cria_abaixo"])
		self.recusa("no máximo 3 níveis", admin_base, entidade.criar_abaixo, base, "Quarto nível", gerar_cnpj(), admin_base.cpf, admin_base.email)

		self.como(self.admin, entidade.definir_percentual, self.raiz, 4)
		self.como(self.admin, entidade.definir_percentual, meio, 3)
		painel = self.como(self.admin, entidade.definir_percentual, base, 3)
		self.assertEqual([(r["entidade"], r["nivel"], r["percentual"], r["recebe"]) for r in painel["rede"]], [(meio, 1, 3.0, False), (base, 2, 3.0, False)])
		self.recusa("passaria do teto da rede, que é 10", self.admin, entidade.definir_percentual, base, 3.01)
		for ator, nome in ((admin_meio, meio), (admin_meio, base), (admin_base, base)):  # só a primeira divide
			self.recusar_sem_acesso(ator, entidade.definir_percentual, nome, 1)

	def recusar_sem_acesso(self, ator, funcao, *args):
		with self.assertRaises(frappe.PermissionError):
			self.como(ator, funcao, *args)

	def test_na_cadeia_da_cnta_o_percentual_fica_em_zero(self):
		frappe.db.set_value("Entidade", self.raiz, "cnta", 1)
		frappe.clear_document_cache("Entidade", self.raiz)
		_admin, meio = self.abaixo(self.admin, self.raiz)
		for nome in (self.raiz, meio):
			self.recusa("fica em zero até o parecer", self.admin, entidade.definir_percentual, nome, 1)

	def test_cada_admin_so_abre_a_propria_entidade_e_o_convite_e_de_quem_foi_convidado(self):
		admin_meio, meio = self.abaixo(self.admin, self.raiz)
		for ator, nome in ((admin_meio, self.raiz), (self.admin, meio), (self.admin, "Não existe"), (self.eu, self.raiz), (self.empresa, self.raiz)):
			self.recusar_sem_acesso(ator, entidade.painel, nome)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login, a API e a fila leem por outra conexão
		outro = self.logado()
		convite = frappe.get_doc({"doctype": ADMIN, "entidade": self.raiz, "cpf": outro.cpf, "email": "outro@exemplo.com"}).insert()
		self.recusa("foi para outro e-mail", outro, entidade.aceitar, convite.name)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(self.admin, entidade.aceitar, convite.name)
		# Retirado no Desk: perde o acesso no pedido seguinte.
		doc = frappe.get_doc(ADMIN, {"cpf": self.admin.cpf})
		doc.update({"situacao": "Retirado"}).save()
		self.recusar_sem_acesso(self.admin, entidade.painel, self.raiz)
		with self.assertRaisesRegex(frappe.ValidationError, "Só a própria pessoa aceita"):
			doc.update({"situacao": "Ativo"}).save()

	def test_por_enquanto_o_admin_nao_e_caminhoneiro_nem_da_equipe_de_uma_empresa(self):
		convite = frappe.get_doc({"doctype": ADMIN, "entidade": self.raiz, "cpf": self.eu.cpf, "email": self.eu.email}).insert()
		self.recusa("não pode ser também caminhoneiro", self.eu, entidade.aceitar, convite.name)
		self.recusa(
			"Você administra uma Entidade", self.admin, cadastro_do_nucleo.salvar_caminhoneiro,
			caminho="Certificado próprio", nome="ADMIN", celular="61999990000", rntrc="12345678",
		)  # fmt: skip
		self.como(self.empresa, empresa.convidar, self.admin.cpf, self.admin.email, "Operador", 0)
		self.recusa("Você administra uma Entidade", self.admin, empresa.aceitar, self.como(self.admin, empresa.convites)[0]["name"], self.codigo_do_convite(self.admin.email), self.admin.navegador.publica(), PIN)


class TestMembros(ComEntidade):
	def test_a_entidade_nova_so_entra_com_autorizacao_e_sair_nao_pede_nada(self):
		_admin, meio = self.abaixo(self.admin, self.raiz)
		self.recusa("autoriza o uso", self.eu, cadastro_do_nucleo.salvar_caminhoneiro, entidade_origem=meio)
		self.recusa("autoriza o uso", self.eu, cadastro_do_nucleo.salvar_caminhoneiro, convite=frappe.db.get_value("Entidade", meio, "convite"))
		self.como(self.eu, cadastro_do_nucleo.salvar_caminhoneiro, nome="ZE NOVO", entidade_origem=self.raiz)  # a mesma: nada a pedir
		self.assertEqual(self.situacao_do_membro(), "Aprovado")
		self.como(self.eu, cadastro_do_nucleo.salvar_caminhoneiro, entidade_origem="")
		c = frappe.get_doc("Caminhoneiro", self.membro(self.eu))
		self.assertFalse(c.entidade_origem or c.entidade_situacao or c.entidade_aceite_em or c.entidade_desde)
		self.assertEqual(self.como(self.admin, entidade.painel, self.raiz)["membros"], [])
		self.assertEqual(self.como(self.eu, entidade.minha), {"entidade": None})

	def test_o_admin_ve_so_o_cadastro_dos_proprios_membros_com_cpf_mascarado(self):
		admin_meio, _meio = self.abaixo(self.admin, self.raiz)
		painel = self.como(self.admin, entidade.painel, self.raiz)
		[m] = painel["membros"]
		self.assertEqual(set(m), {"name", "nome", "cpf", "caminho", "situacao", "desde"})
		self.assertEqual((m["nome"], m["situacao"]), ("ZE DA ESTRADA", "Aprovado"))
		self.assertNotIn(self.eu.cpf, frappe.as_json(painel))
		self.assertEqual(self.como(admin_meio, entidade.painel, _meio)["membros"], [])
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(admin_meio, entidade.responder, _meio, m["name"], 0)

	def test_recusado_ou_sem_resposta_muda_so_os_beneficios_e_aprova_sozinho_em_48_horas(self):
		_admin, meio = self.abaixo(self.admin, self.raiz)
		self.escolher(self.eu, meio)
		self.assertFalse(self.situacao_do_membro())
		self.assertIsNone(prioridade.beneficio(self.membro(self.eu)))
		[convite] = [e for e in self.emails_para(_admin) if "Convite" in e.assunto]
		self.assertNotIn(meio, convite.assunto + convite.texto)  # quem administra é ligado a ela, e filiação é dado sensível (#121)
		pedido = self.emails_para(_admin)[-1]
		self.assertIn("Pedido de entrada", pedido.assunto)
		for segredo in ("ZE DA ESTRADA", meio, self.eu.cpf):
			self.assertNotIn(segredo, pedido.assunto + pedido.texto)
		for horas, situacao in ((47, None), (49, "Aprovado")):
			with self.freeze_time(add_to_date(now_datetime(), hours=horas)):
				entidade.aprovar_sozinho()
			self.assertEqual(self.situacao_do_membro() or None, situacao)
		# Aprovado, só sai por suspensão, que tem motivo, aviso e recurso.
		self.recusa("suspenda", _admin, entidade.responder, meio, self.membro(self.eu), 0)
		self.assertEqual(self.situacao_do_membro(), "Aprovado")
		self.escolher(self.eu, self.raiz)
		self.como(self.admin, entidade.responder, self.raiz, self.membro(self.eu), 0)
		self.assertEqual(self.situacao_do_membro(), "Recusado")
		self.assertEqual(self.como(self.eu, contratacao.candidatar, self.publicar()["name"], valor=PISO)["situacao"], "Enviada")

	def test_link_de_convite_diz_a_entidade_e_a_empresa_tambem_escolhe_a_origem(self):
		link = self.como(self.admin, entidade.painel, self.raiz)["link"]
		self.assertEqual(self.como(self.eu, cadastro_do_nucleo.entidade_do_convite, link.split("entidade=")[1]), {"entidade": self.raiz})
		self.como(self.empresa, empresa.salvar, entidade_origem=self.raiz)
		self.assertEqual(self.como(self.empresa, empresa.minha)["empresa"]["entidade_origem"], self.raiz)
		self.assertEqual([e["razao_social"] for e in self.como(self.admin, entidade.painel, self.raiz)["empresas"]], ["TRANSPORTADORA FICTICIA LTDA"])
		operador = self.convidado(self.empresa)
		self.assertNotIn("entidade_origem", self.como(operador, empresa.minha)["empresa"])

	def test_excluir_a_conta_apaga_a_filiacao_e_as_suspensoes(self):
		self.suspender()
		membro = self.membro(self.eu)
		self.como(self.eu, conta.excluir)
		self.assertFalse(frappe.db.get_value("Caminhoneiro", membro, "entidade_origem"))
		self.assertEqual(frappe.db.count(SUSPENSAO), 0)


class TestSuspensao(ComEntidade):
	def test_suspenso_pela_entidade_continua_se_candidatando_aceitando_e_recebendo_convite(self):
		nome = self.suspender()
		self.assertEqual(self.situacao_do_membro(), "Suspenso")
		self.assertIsNone(prioridade.beneficio(self.membro(self.eu)))

		self.assertTrue(self.como(self.eu, cadastro.entrar)["apto"])
		self.assertEqual(frappe.db.count("Bloqueio do Frete"), 0)
		self.assertEqual(self.como(self.eu, contratacao.candidatar, self.publicar()["name"], valor=PISO)["situacao"], "Enviada")
		self.assertEqual(self.aceitar(self.imediato())["situacao"], "Contratado")
		de_convite = self.publicar(modalidade="Convite", paradas=self.noutra_semana())["name"]
		convite = self.como(self.empresa, contratacao.convidar, de_convite, self.eu.cpf)["name"]
		self.assertEqual(self.como(self.eu, contratacao.responder, convite, 1, PISO)["situacao"], "Contratado")

		aviso = self.emails_para(self.eu)[0]
		minha = self.como(self.eu, entidade.minha)
		self.assertEqual((minha["suspensao"]["motivo"], minha["suspensao"]["pode_recorrer"]), (MOTIVO, True))
		self.assertEqual(minha["suspensao"]["name"], nome)
		self.assertIn("7 dias", " ".join(e.texto for e in self.emails_para(self.eu)))
		self.assertNotIn(self.raiz, " ".join(e.assunto + e.texto for e in self.emails_para(self.eu)), aviso)

	def test_quem_vira_empresa_ainda_ve_a_suspensao_na_entrada_do_frete_e_recorre(self):
		nome = self.suspender()
		self.como(self.eu, empresa.criar)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		tela = self.como(self.eu, cadastro.entrar)
		self.assertEqual((tela["papel"], tela["entidade_situacao"]), ("Gestor", "Suspenso"))
		self.assertTrue(self.como(self.eu, entidade.minha)["suspensao"]["pode_recorrer"])
		self.assertEqual(self.como(self.eu, entidade.recorrer, nome, "Texto fictício")["suspensao"]["situacao"], "Aberta")
		self.assertNotIn("entidade_situacao", self.como(self.empresa, cadastro.entrar))

	def test_recurso_em_sete_dias_na_fila_da_equipe_e_a_decisao_vale_na_hora(self):
		for decisao, depois in (("Mantida", "Suspenso"), ("Anulada", "Aprovado")):
			with self.subTest(decisao):
				nome = self.suspender()
				with self.assertRaisesRegex(frappe.ValidationError, "só decide recurso aberto"):
					self.decidir(nome, "Anulada")
				with self.freeze_time(add_days(now_datetime(), 8)):
					self.recusa("O prazo do recurso acabou", self.eu, entidade.recorrer, nome, "Texto fictício")
				self.recusa("Escreva o seu recurso", self.eu, entidade.recorrer, nome, " ")
				with self.assertRaises(frappe.DoesNotExistError):
					self.como(self.empresa, entidade.recorrer, nome, "Texto fictício")
				with self.freeze_time(add_days(now_datetime(), 6)):
					minha = self.como(self.eu, entidade.recorrer, nome, "Texto fictício")
				self.assertEqual((minha["suspensao"]["situacao"], minha["situacao"]), ("Aberta", "Suspenso"))
				self.recusa("Você já recorreu", self.eu, entidade.recorrer, nome, "De novo")

				with self.freeze_time(add_to_date(frappe.db.get_value(SUSPENSAO, nome, "decidir_ate"), seconds=1)):
					filas.conferir()
				self.assertEqual(frappe.db.count("Alerta", {"alvo": filas.FILAS[SUSPENSAO], "resolvido_em": ["is", "not set"]}), 1)
				with self.assertRaisesRegex(frappe.ValidationError, "Escreva em"):
					self.decidir(nome, decisao, resposta="")
				self.decidir(nome, decisao, resposta=f"Fundamento de {decisao}")
				self.assertEqual(self.situacao_do_membro(), depois)
				self.assertTrue(frappe.db.exists("Aviso", {"assunto": "Decisão do seu recurso", "texto": ["like", f"%Fundamento de {decisao}"]}))
				self.assertNotIn("Fundamento", " ".join(e.texto for e in self.emails_para(self.eu)))  # texto livre fica no app (#121)
				if decisao == "Mantida":
					self.como(self.admin, entidade.retirar_suspensao, self.raiz, self.membro(self.eu))
					self.assertEqual(self.situacao_do_membro(), "Aprovado")

	def test_a_equipe_abre_a_suspensao_no_desk_e_a_pessoa_recebe_o_prazo_para_recorrer(self):
		nome = self.suspender()
		aviso = frappe.get_last_doc("Aviso", {"assunto": "A sua Entidade suspendeu os benefícios"})
		self.assertIn("recorra por lá em até 7 dias", aviso.texto)
		frappe.local.response = frappe._dict(docs=[])
		frappe.call(frappe.get_attr(frappe.override_whitelisted_method("frappe.desk.form.load.getdoc")), doctype=SUSPENSAO, name=nome)
		(na_tela,) = frappe.response.docs
		self.assertEqual((na_tela.situacao, getdate(na_tela.recurso_ate)), ("Sem recurso", getdate(add_days(getdate(), 7))))

	def test_sair_e_voltar_nao_apaga_a_suspensao_e_outra_entidade_nao_a_herda(self):
		self.suspender()
		admin_meio, meio = self.abaixo(self.admin, self.raiz)
		self.escolher(self.eu, meio)
		self.assertFalse(self.situacao_do_membro())
		self.escolher(self.eu, self.raiz)
		self.assertEqual(self.situacao_do_membro(), "Suspenso")
		self.recusa("está suspenso", self.admin, entidade.responder, self.raiz, self.membro(self.eu), 1)
		self.recusa("Só dá para suspender", self.admin, entidade.suspender, self.raiz, self.membro(self.eu), MOTIVO, "Outra vez")
		self.assertEqual(self.como(admin_meio, entidade.painel, meio)["membros"], [])


class TestSigilo(ComEntidade):
	def test_o_admin_nao_le_nada_do_frete_nem_nota_em_nenhum_nivel_da_rede(self):
		self.como(self.empresa, empresa.salvar, entidade_origem=self.raiz)
		publicada, contratada = self.publicar()["name"], self.imediato()
		candidatura = self.como(self.eu, contratacao.candidatar, publicada, valor=PISO)["name"]
		frete = self.aceitar(contratada)["name"]
		de_convite = self.publicar(modalidade="Convite", paradas=self.noutra_semana())["name"]
		convite = self.como(self.empresa, contratacao.convidar, de_convite, self.eu.cpf)["name"]
		suspensao = self.suspender()
		membro = self.membro(self.eu)
		admin_meio, meio = self.abaixo(self.admin, self.raiz)
		admin_base, _base = self.abaixo(admin_meio, meio)

		documentos = [("Carga", publicada), ("Candidatura", candidatura), ("Frete", frete), ("Frete", convite), (SUSPENSAO, suspensao), ("Caminhoneiro", membro), ("Entidade", self.raiz)]
		doctypes = frappe.get_all("DocType", {"module": ["in", ("Frete", "Emissor", "Nucleo")], "istable": 0, "issingle": 0}, pluck="name")
		for proibido in ("Carga", "Frete", "Candidatura", "Denuncia", "Nota", "Caminhoneiro"):
			self.assertIn(proibido, doctypes)
		relatorios = frappe.get_all("Report", {"module": ["in", ("Frete", "Emissor", "Nucleo")]}, pluck="name")
		self.assertTrue(relatorios)
		for nivel, ator in enumerate((self.admin, admin_meio, admin_base), 1):
			for doctype in doctypes:
				with self.subTest(nivel=nivel, lista=doctype):
					for caminho in (
						f"/api/resource/{doctype}?limit_page_length=5",
						"/api/method/frappe.client.get_list?" + urlencode({"doctype": doctype}),
						"/api/method/frappe.desk.reportview.get?" + urlencode({"doctype": doctype, "fields": '["name"]'}),
					):
						self.vazio(self.pela_api(ator, caminho))
			for doctype, nome in documentos:
				with self.subTest(nivel=nivel, documento=doctype):
					for caminho in (f"/api/resource/{doctype}/{nome}", "/api/method/frappe.client.get?" + urlencode({"doctype": doctype, "name": nome})):
						self.assertIn(self.pela_api(ator, caminho).status_code, (403, 404), caminho)
			for relatorio in relatorios:
				with self.subTest(nivel=nivel, relatorio=relatorio):
					self.assertEqual(self.pela_api(ator, "/api/method/frappe.desk.query_report.run?" + urlencode({"report_name": relatorio})).status_code, 403)
			for funcao, args in ((carga.mural, ()), (carga.ler, (publicada,)), (contratacao.candidatos, (publicada,)), (contratacao.meus, ())):
				with self.subTest(nivel=nivel, acao=funcao.__name__), self.assertRaises(frappe.PermissionError):
					self.como(ator, funcao, *args)

	def vazio(self, resposta):
		if resposta.status_code == 200:
			dados = resposta.json.get("data", resposta.json.get("message"))
			self.assertFalse(dados and (dados.get("values") if isinstance(dados, dict) else dados), dados)
		else:
			self.assertEqual(resposta.status_code, 403)

	def test_a_filiacao_nao_aparece_para_a_empresa_no_mural_no_convite_nem_no_contrato(self):
		nome = self.publicar()["name"]
		self.como(self.eu, contratacao.candidatar, nome, valor=PISO)
		self.aceitar(self.imediato())
		de_convite = self.publicar(modalidade="Convite", paradas=self.noutra_semana())["name"]
		self.como(self.empresa, contratacao.convidar, de_convite, self.eu.cpf)
		outro = self.outro_tac()
		for ator, funcao, args in (
			(self.empresa, contratacao.candidatos, (nome,)), (self.empresa, contratacao.meus, ()), (self.empresa, contratacao.da_carga, (de_convite,)),
			(self.empresa, carga.ler, (nome,)), (self.empresa, carga.minhas, ()), (outro, carga.mural, ()), (outro, carga.ler, (nome,)),
		):  # fmt: skip
			with self.subTest(funcao.__name__):
				resposta = frappe.as_json(self.como(ator, funcao, *args)).lower()
				self.assertNotIn(self.raiz.lower(), resposta)
				self.assertNotIn('"entidade', resposta)
		for ator in (self.empresa, outro):
			self.assertIn(self.pela_api(ator, f"/api/resource/Caminhoneiro/{self.membro(self.eu)}").status_code, (403, 404))

	def test_no_desk_nenhum_papel_le_a_filiacao_nem_a_acha_na_busca(self):
		meta = frappe.get_meta("Caminhoneiro")
		for campo in ("entidade_origem", "entidade_situacao", "entidade_desde", "entidade_aceite_em"):
			f = meta.get_field(campo)
			self.assertEqual((f.permlevel, f.in_global_search, f.in_list_view, f.in_standard_filter, f.report_hide, f.print_hide), (1, 0, 0, 0, 1, 1), campo)
			self.assertNotIn(campo, meta.search_fields or "")
		self.assertFalse([p for p in meta.permissions if p.permlevel])
		equipe = self.usuario_da_equipe()
		linhas = self.como(equipe, lambda: frappe.get_list("Caminhoneiro", fields=["name", "nome"]))
		self.assertTrue(linhas)
		doc = self.como(equipe, lambda: frappe.client.get("Caminhoneiro", self.membro(self.eu)))
		self.assertNotIn(self.raiz, frappe.as_json(doc))
		with self.assertRaises(frappe.PermissionError):
			self.como(equipe, lambda: frappe.get_list("Caminhoneiro", {"entidade_origem": self.raiz}))

	def usuario_da_equipe(self):
		email = f"equipe-{frappe.generate_hash(length=8)}@exemplo.com"
		usuario = frappe.get_doc({"doctype": "User", "email": email, "first_name": "Equipe", "send_welcome_email": 0, "roles": [{"role": "System Manager"}]}).insert()
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.delete_doc("User", usuario.name, force=True)))
		return frappe._dict(usuario=usuario.name, email=email, ip="127.0.0.1")


class TestIndicadores(ComEntidade):
	def test_numero_so_com_cinco_pessoas_atras_e_arredondado(self):
		self.assertEqual([entidade.numero(n) for n in (0, 1, 4, 5, 7, 8, 12, 13)], [None, None, None, 5, 5, 10, 10, 15])
		self.assertIsNone(entidade.numero(4, 400))  # muitos Fretes de poucas pessoas também identificam
		self.assertEqual(entidade.numero(5, 401), 400)

	def test_so_numeros_do_mes_fechado_e_poucas_pessoas_saem_como_menos_de_cinco(self):
		self.como(self.empresa, empresa.salvar, entidade_origem=self.raiz)
		self.aceitar(self.imediato())
		inicio = add_months(get_first_day(getdate()), -1)
		frappe.db.sql("update `tabFrete` set contratado_em = %s", (inicio,))
		frappe.db.sql("update `tabCarga` set publicada_em = %s", (inicio,))
		vazio = {"caminhoneiros": None, "empresas": None, "cargas": None, "fretes": None}
		indicadores = self.como(self.admin, entidade.painel, self.raiz)["indicadores"]
		self.assertEqual(indicadores, {"mes": f"{inicio:%m/%Y}", "minimo": 5, "entidade": vazio, "abaixo": None})

		# Sete membros com um Frete cada: 7 vira 5 e nenhum nome, rota ou valor sai.
		frete, eu = frappe.get_last_doc("Frete", {"caminhoneiro": self.membro(self.eu)}), frappe.get_doc("Caminhoneiro", self.membro(self.eu))
		copias = []
		for _n in range(6):
			c = frappe.copy_doc(eu)
			c.update({"name": frappe.generate_hash(length=10), "pessoa": None, "cpf": None})
			c.db_insert()
			f = frappe.copy_doc(frete)
			f.update({"name": frappe.generate_hash(length=10), "caminhoneiro": c.name, "contratado_em": inicio})
			f.db_insert()
			copias.append(c.name)
		self.addCleanup(self.apagar_copias, copias)
		painel = self.como(self.admin, entidade.painel, self.raiz)
		self.assertEqual(painel["indicadores"]["entidade"], {"caminhoneiros": 5, "empresas": None, "cargas": None, "fretes": 5})
		for segredo in (frete.name, frete.carga, "Goiânia", "São Paulo"):
			self.assertNotIn(segredo, frappe.as_json(painel))
		self.assertNotRegex(frappe.as_json(painel), r"\b4400\b")  # o valor; um CNPJ sorteado pode ter 4400 no meio

	def apagar_copias(self, nomes):
		frappe.db.delete("Caminhoneiro", {"name": ["in", nomes]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login, a API e a fila leem por outra conexão

	def test_da_entidade_de_baixo_so_saem_numeros(self):
		_admin, meio = self.abaixo(self.admin, self.raiz)
		self.escolher(self.eu, meio)
		painel = self.como(self.admin, entidade.painel, self.raiz)
		self.assertEqual(painel["membros"], [])
		self.assertIsNone(painel["rede"][0]["membros"])
		self.assertNotIn("ZE DA ESTRADA", frappe.as_json(painel))


class TestPrioridade(ComEntidade):
	def publicar_com_prioridade(self, horas=2, **mudancas):
		return self.publicar(prioridade_entidade=self.raiz, prioridade_horas=horas, **mudancas)["name"]

	def test_nasce_desligada_e_aparece_na_lista_do_que_falta(self):
		self.assertEqual(frappe.get_meta(adaptadores.CONFIG).get_field("prioridade_ligada").default, "0")
		self.recusa("ainda não está aberta", self.empresa, carga.publicar, **self.dados(prioridade_entidade=self.raiz, prioridade_horas=2))
		falta = [i["item"] for i in visao_geral.o_que_falta()]
		for texto in ("Repasse na cadeia da CNTA", "Janela de prioridade de Entidade: desligada", "Termo da rede"):
			self.assertTrue([i for i in falta if texto in i], texto)
		config = frappe.get_doc(adaptadores.CONFIG)
		self.assertFalse([b for b in bloqueios(config, "Produção") if "prioridade" in b])  # avisa, mas não trava

	def test_ligada_so_o_membro_aprovado_ve_ate_abrir_para_todos(self):
		self.configurar(prioridade_ligada=1)
		outro = self.outro_tac()
		nome = self.publicar_com_prioridade()
		self.assertEqual(self.nomes_no_mural(), [nome])
		self.assertTrue(self.como(self.eu, carga.ler, nome)["prioridade_ate"])
		self.assertEqual(self.nomes_no_mural(outro), [])
		self.assertEqual(self.pela_api(outro, "/api/resource/Carga").json["data"], [])
		self.assertIn(self.pela_api(outro, f"/api/resource/Carga/{nome}").status_code, (403, 404))
		self.recusa("não está mais disponível", outro, contratacao.candidatar, nome, valor=PISO)  # a mensagem de sempre
		self.suspender()  # o benefício acaba, e com ele a prioridade
		self.assertEqual(self.nomes_no_mural(), [])
		with self.freeze_time(add_to_date(now_datetime(), hours=2, minutes=1)):
			self.assertEqual((self.nomes_no_mural(), self.nomes_no_mural(outro)), ([nome], [nome]))
			self.assertIsNone(self.como(outro, carga.ler, nome)["prioridade_ate"])

	def test_a_empresa_nao_descobre_quem_e_membro(self):
		self.configurar(prioridade_ligada=1)
		outro = self.outro_tac()
		nome = self.publicar_com_prioridade()
		candidatura = self.como(self.eu, contratacao.candidatar, nome, valor=PISO)["name"]
		self.assertEqual(self.como(self.empresa, contratacao.candidatos, nome), [])
		tela = self.como(self.empresa, carga.ler, nome)
		self.assertTrue(tela["candidatos_em"])
		self.assertIsNone(tela["prioridade_ate"])
		self.assertEqual([e for e in self.emails_para(self.empresa) if "candidatura" in e.assunto], [])
		self.recusa("não está mais aberta", self.empresa, contratacao.escolher, candidatura)
		self.sem_hora_pela_api(nome, candidatura)

		with self.freeze_time(add_to_date(now_datetime(), hours=3)):  # aberta para todos, e ainda sem lista
			segunda = self.como(outro, contratacao.candidatar, nome, valor=PISO)["name"]
			self.assertEqual(self.como(self.empresa, contratacao.candidatos, nome), [])
		with self.freeze_time(add_to_date(now_datetime(), hours=4, minutes=1)):
			lista = self.como(self.empresa, contratacao.candidatos, nome)
			self.assertEqual([c["name"] for c in lista], sorted([candidatura, segunda]))  # sem a ordem de chegada
			self.assertNotIn("creation", frappe.as_json(lista))
			self.assertEqual(self.como(self.empresa, contratacao.escolher, segunda)["situacao"], "Contratado")
		self.sem_hora_pela_api(nome, candidatura)

	def sem_hora_pela_api(self, nome, candidatura):
		self.assertEqual(self.pela_api(self.empresa, "/api/resource/Candidatura").json["data"], [])
		self.assertIn(self.pela_api(self.empresa, f"/api/resource/Candidatura/{candidatura}").status_code, (403, 404))
		doc = self.pela_api(self.empresa, f"/api/resource/Carga/{nome}").json["data"]
		for campo in ("prioridade_entidade", "prioridade_ate", "candidatos_em"):
			self.assertNotIn(campo, doc)

	def test_so_na_candidatura_com_limite_de_horas_e_antes_da_coleta(self):
		self.configurar(prioridade_ligada=1)
		for texto, mudancas in (
			("só vale na modalidade Candidatura", {"modalidade": "Aceite imediato"}),
			("de 1 a 24 horas", {"prioridade_horas": 25}),
			("de 1 a 24 horas", {"prioridade_horas": 0}),
			("Escolha a Entidade", {"prioridade_entidade": "Não existe"}),
			("depois do começo da coleta", {"prioridade_horas": 24}),
		):
			with self.subTest(texto):
				self.recusa(texto, self.empresa, carga.publicar, **{**self.dados(prioridade_entidade=self.raiz, prioridade_horas=2), **mudancas})

	def test_desligar_a_chave_abre_a_carga_para_todos_sem_adiantar_a_lista(self):
		self.configurar(prioridade_ligada=1)
		outro = self.outro_tac()
		nome = self.publicar_com_prioridade()
		self.como(self.eu, contratacao.candidatar, nome, valor=PISO)
		self.configurar(prioridade_ligada=0)
		self.assertEqual(self.nomes_no_mural(outro), [nome])
		self.assertEqual(self.como(self.empresa, contratacao.candidatos, nome), [])
