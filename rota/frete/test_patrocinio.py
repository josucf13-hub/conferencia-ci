"""Patrocínio do plano (#119): como a Entidade, a Empresa, o caminhoneiro com CNPJ, a equipe no Desk, o job diário e o webhook.

Preço fictício de R$ 300,00 por caminhão. O relógio é o freeze_time, em fevereiro e março de 2027; o webhook roda no
servidor, com a data de verdade, e por isso leva a do pagamento.
"""

import json
from urllib.parse import urljoin

import frappe
from frappe.permissions import add_user_permission
from frappe.tests.test_api import make_request
from frappe.utils import add_days, add_months, get_url, getdate

from rota.emissor import test_plano
from rota.frete import entidade, patrocinio, test_contratar
from rota.frete.test_entidade import SUSPENSAO, ComEntidade
from rota.nucleo import cadastro as cadastro_do_nucleo, conta, empresa, formatos, plano
from rota.nucleo.adaptadores import CONFIG
from rota.nucleo.test_asaas import AsaasDeTeste
from rota.nucleo.test_certificado import gerar_cnpj
from rota.tests.escritas import aparece

PRECO = 300.0
COBERTURA, PATROCINADOR = "Cobertura", "Patrocinador"


class ComPatrocinio(ComEntidade):
	"""A raiz (Entidade) ou `self.empresa` patrocina `self.eu`, um caminhoneiro com CNPJ, o teste grátis vencido e um caminhão."""

	webhook, com_asaas_local = test_plano.TestPlano.webhook, test_plano.TestPlano.com_asaas_local

	def setUp(self):
		super().setUp()
		config = frappe.get_doc(CONFIG)
		config.update({"cobranca_ativa": 1, "plano_preco_veiculo": PRECO, "plano_preco_fixo": 50, "asaas_token_webhook": test_plano.TOKEN})
		config.save()
		self.acabar_o_teste()

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Cobranca da Assinatura", {"parent": ["in", [self.assinatura(p).name for p in self.patrocinadores()] or ["-"]]})
		frappe.db.delete("Assinatura", {"patrocinador": ["is", "set"]})
		for doctype in (COBERTURA, PATROCINADOR):
			frappe.db.delete(doctype)
		frappe.db.delete("Evento Asaas", {"evento_id": ["like", "evt_%"]})
		frappe.db.delete("__Auth", {"doctype": CONFIG, "fieldname": "asaas_token_webhook"})
		config = frappe.get_doc(CONFIG)
		config.update({
			"cobranca_ativa": 0, "plano_preco_veiculo": None, "plano_preco_fixo": None, "nfse_servico_codigo": None,
			"nfse_impostos": None, "asaas_valor_minimo": None, "plano_desconto_anual": 0,
		})  # fmt: skip
		config.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown da base começa com rollback
		super().tearDown()

	def patrocinadores(self):
		return frappe.get_all("Assinatura", {"patrocinador": ["is", "set"]}, pluck="patrocinador")

	def assinatura(self, p=None):
		return frappe.get_doc("Assinatura", {"patrocinador": p or self.patrocinadores()[0]})

	def acabar_o_teste(self, ator=None):
		frappe.db.set_value("Assinatura", {"cnpj": self.cnpj(ator)}, "teste_ate", add_days(getdate(), -1))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login, a API e o job leem por outra conexão

	def outro_membro(self):
		outro = self.outro_tac()
		self.escolher(outro, self.raiz)
		self.como(self.admin, entidade.responder, self.raiz, self.membro(outro), 1)
		self.acabar_o_teste(outro)
		return outro

	def config(self, **campos):
		for campo, valor in campos.items():
			frappe.db.set_single_value(CONFIG, campo, valor)
		frappe.clear_document_cache(CONFIG, CONFIG)

	def em(self, dia):
		return self.freeze_time(f"{dia} 10:00:00")

	def meu(self, ator=None):
		return self.como(ator or self.eu, plano.meu_plano)

	def bloqueado(self, dia, ator=None):
		with self.em(dia):
			return bool(self.meu(ator)["bloqueio"])

	def convidar_pela_entidade(self, ator=None, ciclo="Mensal"):
		return self.como(self.admin, patrocinio.convidar, self.raiz, self.membro(ator or self.eu), ciclo=ciclo)

	def aceitar_o_convite(self, ator=None):
		[convite] = self.meu(ator)["convites"]
		return self.como(ator or self.eu, plano.aceitar_patrocinio, convite["name"])

	def pela_entidade(self, ator=None, ciclo="Mensal", paga=True):
		self.convidar_pela_entidade(ator, ciclo)
		self.aceitar_o_convite(ator)
		return self.pagar_tudo(ator) if paga else self.meu(ator)

	def pela_empresa(self, ator=None, paga=True):
		self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj(ator))
		self.aceitar_o_convite(ator)
		return self.pagar_tudo(ator) if paga else self.meu(ator)

	def painel(self, ator=None):
		return self.como(ator, patrocinio.painel) if ator else self.como(self.admin, patrocinio.painel, self.raiz)

	def job(self, dia):
		with self.em(dia):
			plano.diario()

	def abertas(self):
		return [c for p in self.patrocinadores() for c in self.assinatura(p).cobrancas if c.situacao in plano.ABERTAS]

	def pagar(self, cobranca, evento="PAYMENT_RECEIVED", status="RECEIVED", id_=None, valor=None, dia=None):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o webhook lê por outra conexão
		resposta = self.webhook({
			"id": id_ or f"evt_teste_{frappe.generate_hash(length=10)}", "event": evento,
			"payment": {
				"id": cobranca.cobranca, "subscription": cobranca.assinatura, "status": status, "dueDate": str(cobranca.vencimento),
				"value": valor or cobranca.valor, "paymentDate": dia,
			},
		})  # fmt: skip
		self.assertEqual(resposta.status_code, 200)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # e o teste passa a ver o que ele gravou

	def pagar_tudo(self, ator=None):
		for c in self.abertas():
			self.pagar(c)
		return self.meu(ator)

	def renovar(self, dia):
		"""O Asaas gera a cobrança do período seguinte e avisa pelo webhook."""
		a = self.assinatura()
		nova = frappe._dict(cobranca=f"pay_teste_{frappe.generate_hash(length=10)}", assinatura=a.asaas_assinatura, vencimento=dia, valor=a.valor)
		self.pagar(nova, "PAYMENT_CREATED", "PENDING")
		return next(c for c in self.assinatura().cobrancas if c.cobranca == nova.cobranca)

	def atrasada(self):
		"""A Entidade paga fevereiro de `self.eu`; a renovação de 1/3 fica em aberto."""
		with self.em("2027-02-01"):
			self.pela_entidade()
		return self.renovar("2027-03-01")

	def avisos(self, ator=None):
		nomes = ("atraso", "acabou")
		return [n for e in self.emails_para(ator or self.eu) for n in nomes if n in e.assunto and "seu plano" in e.assunto]


class TestCobertura(ComPatrocinio):
	def test_patrocinado_sem_assinatura_propria_emite(self):
		self.recusa("teste grátis acabou", self.eu, lambda: self.nova_nota())
		self.convidar_pela_entidade()
		self.assertIn("teste grátis acabou", self.meu()["bloqueio"])  # o convite sozinho não cobre

		aceito = self.aceitar_o_convite()
		self.assertIn("teste grátis acabou", aceito["bloqueio"])  # nem o aceite: sem pagamento, sem cobertura
		self.assertEqual((aceito["patrocinio"]["quem"], aceito["patrocinio"]["pago"], aceito["convites"]), (self.raiz, False, []))

		meu = self.pagar_tudo()

		self.assertIsNone(meu["bloqueio"])
		self.assertEqual((meu["situacao"], meu["patrocinio"]["pago"], meu["patrocinio"]["fim"]), ("Em teste", True, None))
		self.assertEqual(self.emitir_e_processar(self.nova_nota()).situacao, "Autorizada")

	def test_ele_recusa_ou_sai_e_fica_coberto_ate_o_fim_do_que_esta_pago(self):
		self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())
		[convite] = self.meu()["convites"]
		self.assertEqual(convite["quem"], "TRANSPORTADORA FICTICIA LTDA")
		self.assertEqual(self.como(self.eu, plano.recusar_patrocinio, convite["name"])["convites"], [])
		self.assertEqual([p["situacao"] for p in self.painel(self.empresa)["pessoas"]], ["Recusada"])
		self.recusa("Ninguém paga o seu plano", self.eu, plano.sair_do_patrocinio)

		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-10"):
			saiu = self.como(self.eu, plano.sair_do_patrocinio)["patrocinio"]
			self.assertEqual((str(saiu["fim"]), str(saiu["assumir_ate"]), saiu["ativa"]), ("2027-02-28", "2027-03-07", False))
		self.assertEqual(self.assinatura().situacao, "Cancelada")  # não sobrou ninguém: nada mais é cobrado
		self.assertEqual([c.situacao for c in self.assinatura().cobrancas], ["Paga"])  # nem devolvido: ele usa até o fim
		self.assertEqual([self.bloqueado(d) for d in ("2027-02-28", "2027-03-07", "2027-03-08")], [False, False, True])
		with self.em("2027-03-08"):
			self.assertIsNone(self.meu()["patrocinio"])

	def test_um_pagador_por_vez_e_o_outro_so_paga_depois_do_periodo_pago(self):
		with self.em("2027-02-01"):
			self.pela_entidade()
			self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())
			[outro] = self.meu()["convites"]
			self.recusa("já tem quem pague", self.eu, plano.aceitar_patrocinio, outro["name"])
			self.como(self.eu, plano.sair_do_patrocinio)
			meu = self.como(self.eu, plano.aceitar_patrocinio, outro["name"])
			self.assertEqual((str(meu["patrocinio"]["inicio"]), meu["bloqueio"]), ("2027-03-01", None))
			self.assertEqual([str(c["vencimento"]) for c in self.painel(self.empresa)["cobrancas"]], ["2027-03-01"])

	def test_teste_gratis_e_periodo_ja_pago_nao_sao_cobrados_do_patrocinador(self):
		frappe.db.set_value("Assinatura", {"cnpj": self.cnpj()}, "teste_ate", "2027-02-12")
		with self.em("2027-02-10"):
			self.assertEqual(str(self.pela_entidade()["patrocinio"]["inicio"]), "2027-02-13")
			self.assertEqual([str(c.vencimento) for c in self.assinatura().cobrancas], ["2027-02-13"])
			# Coberto, ele não recebe o aviso de que o teste acaba.
			plano.diario()
			self.assertFalse([e for e in self.emails_para(self.eu) if e.assunto.startswith("Seu teste grátis acaba em")])

	def test_quem_assinou_o_proprio_plano_cancela_antes_de_aceitar(self):
		self.como(self.eu, plano.assinar)
		self.convidar_pela_entidade()
		[convite] = self.meu()["convites"]
		self.recusa("Cancele primeiro", self.eu, plano.aceitar_patrocinio, convite["name"])
		self.como(self.eu, plano.cancelar)
		self.como(self.eu, plano.aceitar_patrocinio, convite["name"])
		self.assertIsNone(self.pagar_tudo()["bloqueio"])

	def test_assinar_o_proprio_plano_acaba_a_cobertura_e_ninguem_paga_o_mesmo_dia_duas_vezes(self):
		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-10"):
			meu = self.como(self.eu, plano.assinar)
			self.assertEqual((meu["situacao"], meu["patrocinio"], meu["bloqueio"]), ("Assinada", None, None))
			self.assertEqual(str(meu["cobrancas"][0]["vencimento"]), "2027-03-01")
			self.assertEqual((str(self.painel()["pessoas"][0]["fim"]), self.painel()["assinada"]), ("2027-02-28", False))

	def test_so_com_a_cobranca_ligada(self):
		self.config(cobranca_ativa=0)
		self.recusa("ainda não está aberta", self.admin, patrocinio.convidar, self.raiz, self.membro(self.eu))
		self.assertFalse(self.painel()["ligada"])

	def test_quem_vira_empresa_segue_coberto_ve_quem_paga_e_sai_mas_nao_recebe_convite(self):
		with self.em("2027-02-01"):
			self.pela_entidade()
			self.como(self.eu, empresa.criar)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			p = self.meu()["patrocinio"]
			self.assertEqual((p["quem"], p["ativa"], p["pago"]), (self.raiz, True, True))
			self.assertFalse(self.bloqueado("2027-02-20"))
			nome = self.como(self.eu, empresa.minha)["empresa"]["name"]
			outro = self.logado()  # o nome da Entidade diz a filiação do dono: a equipe não vê (LGPD, art. 5º, II)
			frappe.get_doc({
				"doctype": "Membro da Empresa", "empresa": nome, "cpf": outro.cpf, "papel": "Operador", "situacao": "Ativo",
				"pessoa": frappe.db.get_value("Pessoa", {"cpf": outro.cpf}),
			}).insert()  # fmt: skip
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			visto = self.meu(outro)
			self.assertTrue(visto["mostrar"])
			self.assertNotIn(self.raiz, frappe.as_json(visto))
			saiu = self.como(self.eu, plano.sair_do_patrocinio)["patrocinio"]
			self.assertEqual((str(saiu["fim"]), saiu["ativa"]), ("2027-02-28", False))
			frappe.db.delete("E-mail Simulado", {"destino": self.eu.email})
			self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())
			self.recusa("Só dá para patrocinar um membro aprovado", self.admin, patrocinio.convidar, self.raiz, self.membro(self.eu))
			self.assertEqual((self.meu()["convites"], self.emails_para(self.eu)), ([], []))


class TestConvite(ComPatrocinio):
	def convites_por_email(self):
		return len([e for e in self.emails_para(self.eu) if e.assunto == plano.patrocinio.CONVITE])

	def test_convidar_parar_e_convidar_de_novo_nao_manda_outro_email(self):
		for _ in range(3):
			self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())
			self.assertEqual(len(self.meu()["convites"]), 1)
			self.como(self.empresa, patrocinio.parar, self.painel(self.empresa)["pessoas"][0]["name"])
			self.assertEqual((self.meu()["convites"], self.painel(self.empresa)["pessoas"]), ([], []))
		self.assertEqual(self.convites_por_email(), 1)
		plano.diario()
		self.assertEqual(frappe.db.count(COBERTURA), 1)
		self.job(add_days(getdate(), 31))  # passado o intervalo, o CNPJ sai e o convite é outro
		self.assertEqual(frappe.db.count(COBERTURA), 0)

	def test_quem_recusou_so_recebe_outro_convite_do_mesmo_patrocinador_depois_de_30_dias(self):
		with self.em("2027-02-01"):
			self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())
			self.como(self.eu, plano.recusar_patrocinio, self.meu()["convites"][0]["name"])
			self.recusa("a partir de 03/03/2027", self.empresa, patrocinio.convidar, cnpj=self.cnpj())
			self.convidar_pela_entidade()  # o de outro patrocinador, sim
		with self.em("2027-03-02"):
			self.recusa("a partir de 03/03/2027", self.empresa, patrocinio.convidar, cnpj=self.cnpj())
		with self.em("2027-03-03"):
			self.assertEqual([p["situacao"] for p in self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())["pessoas"]], ["Convidada"])

	def test_a_empresa_convida_quem_tem_cnpj_com_letras(self):
		[pessoa] = self.como(self.empresa, patrocinio.convidar, cnpj="12.ABC.345/01DE-35")["pessoas"]
		self.assertEqual((pessoa["nome"], pessoa["situacao"]), ("CNPJ 12.ABC.345/01DE-35", "Convidada"))
		self.assertTrue(frappe.db.exists(COBERTURA, {"cnpj": "12ABC34501DE35"}))

	def test_ha_limite_de_convites_por_hora(self):
		"""O limite do Frappe só conta em pedido HTTP."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o servidor lê por outra conexão
		url = urljoin(get_url(), "/api/method/rota.frete.patrocinio.convidar")
		pedido = {"json": {"cnpj": "1"}, "headers": {"X-Forwarded-For": self.empresa.ip}}
		respostas = [make_request(self.empresa.cliente.post, (url,), pedido).status_code for _ in range(61)]
		self.assertEqual((set(respostas[:60]), respostas[60]), ({417}, 429))


class TestCobranca(ComPatrocinio):
	def test_uma_cobranca_so_por_periodo_e_nenhum_dia_sem_pagamento(self):
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
			self.assertEqual([(str(c.vencimento), c.valor, c.situacao) for c in self.assinatura().cobrancas], [("2027-02-01", PRECO, "Paga")])
		with self.em("2027-02-15"):
			self.pela_entidade(outro)
		self.assertEqual(self.assinatura().valor, 600.0)
		nova = self.renovar("2027-03-01")
		self.pagar(nova)
		self.assertEqual({str(d) for d in frappe.get_all(COBERTURA, pluck="pago_ate")}, {"2027-03-31"})
		painel = self.painel()
		self.assertEqual((painel["valor"], str(painel["renovacao"]), len(painel["cobrancas"])), (600.0, "2027-04-01", 3))

	def test_quem_paga_recebe_um_email_por_cobranca_e_os_patrocinados_nenhum(self):
		"""O Asaas não avisa ninguém: o e-mail é nosso, um por cobrança, com o total e quantas pessoas ela cobre (#127)."""
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-16"):
			self.pela_entidade(outro)
		with self.em("2027-02-20"):
			nova = self.renovar("2027-03-01")
			self.pagar(nova, "PAYMENT_CREATED", "PENDING")  # o Asaas repete o evento
		self.job("2027-02-21")
		self.job("2027-02-22")
		self.pagar(nova)
		self.job("2027-03-02")
		textos = [e.texto for e in self.emails_para(self.admin) if "cobrança do patrocínio" in e.assunto.lower()]
		partes = [("R$ 300,00", "01/02/2027", "1 pessoa"), ("R$ 139,29", "16/02/2027", "1 pessoa"), ("R$ 600,00", "01/03/2027", "2 pessoas")]
		self.assertEqual(len(textos), 3)
		for texto, esperado in zip(textos, partes, strict=True):
			for parte in esperado:
				self.assertIn(parte, texto)
		for patrocinado in (self.eu, outro):
			recebidos = self.emails_para(patrocinado)
			self.assertIn(plano.patrocinio.COMECOU, [e.assunto for e in recebidos])
			self.assertNotRegex(str(recebidos), r"(?i)cobrança|R\$|pagamento do plano")

	def test_quem_entra_no_meio_do_periodo_e_pago_so_ate_a_renovacao(self):
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-16"):
			self.pela_entidade(outro, paga=False)
			[entrada] = self.abertas()
			# De 16 a 28: 13 dos 28 dias de fevereiro.
			self.assertEqual((str(entrada.vencimento), entrada.valor, entrada.assinatura), ("2027-02-16", 139.29, None))
			self.assertTrue(self.meu(outro)["bloqueio"])
			self.pagar(entrada)
			self.assertIsNone(self.meu(outro)["bloqueio"])
		self.assertEqual([str(d) for d in frappe.get_all(COBERTURA, pluck="pago_ate", order_by="creation asc")], ["2027-02-28", "2027-02-28"])
		self.job("2027-02-17")
		self.job("2027-02-17")
		self.assertEqual((len(self.assinatura().cobrancas), self.assinatura().valor), (2, 600.0))

	def test_mudar_a_tabela_nao_muda_o_preco_de_quem_ja_patrocina(self):
		"""Nem o de quem entra depois na mesma assinatura: o preço é o do dia em que o patrocinador assinou."""
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
		self.config(plano_preco_veiculo=500)
		with self.em("2027-02-16"):
			self.pela_entidade(outro, paga=False)
			[entrada] = self.abertas()
			self.assertEqual(entrada.valor, 139.29)  # 13 dos 28 dias, a R$ 300,00
			self.pagar(entrada)
			self.assertEqual(self.painel()["preco"], PRECO)
		self.job("2027-02-17")
		self.assertEqual((self.assinatura().preco_veiculo, self.assinatura().valor), (PRECO, 600.0))

	def test_ao_entrar_em_producao_o_patrocinio_de_teste_acaba_e_o_de_verdade_fica(self):
		with self.em("2027-02-01"):
			self.pela_entidade()
		a = self.assinatura()
		a.db_set("cobrada_de_verdade", 1)
		plano.ao_entrar_em_producao()
		self.assertEqual((self.assinatura().situacao, frappe.db.count(COBERTURA)), ("Assinada", 1))
		a.db_set("cobrada_de_verdade", 0)
		plano.ao_entrar_em_producao()
		self.assertEqual((self.assinatura().situacao, frappe.db.count(COBERTURA)), ("Cancelada", 0))
		self.assertTrue(self.meu()["bloqueio"] or self.meu()["situacao"] == "Em teste")

	def test_meses_de_30_e_31_dias_e_o_plano_anual(self):
		outro = self.outro_membro()
		for inicio, entra, dias, do_periodo in (
			("2027-03-01", "2027-03-31", 1, 31), ("2027-04-01", "2027-04-16", 15, 30), ("2027-01-31", "2027-02-10", 18, 28),
		):  # fmt: skip
			with self.subTest(inicio):
				with self.em(inicio):
					self.pela_entidade()
				with self.em(entra):
					self.pela_entidade(outro, paga=False)
					self.assertEqual(self.abertas()[0].valor, round(PRECO * dias / do_periodo, 2))
				self.limpar()

		self.config(plano_desconto_anual=10)
		with self.em("2027-02-01"):
			self.pela_entidade(ciclo="Anual")
			self.assertEqual([c.valor for c in self.assinatura().cobrancas], [3240.0])
			self.recusa("Escolha mensal ou anual", self.admin, patrocinio.convidar, self.raiz, self.membro(outro), ciclo="Semanal")
		with self.em("2027-08-01"):
			self.pela_entidade(outro, ciclo="Mensal", paga=False)  # a assinatura já é anual, e segue anual
			self.assertEqual((self.abertas()[0].valor, self.painel()["ciclo"]), (round(3240 * 184 / 365, 2), "Anual"))
			plano.diario()
			self.assertEqual(len(self.assinatura().cobrancas), 2)  # a entrada não é cobrada outra vez como diferença do ano
		self.assertEqual(self.assinatura().valor, 6480.0)

	def limpar(self):
		frappe.db.delete("Cobranca da Assinatura", {"parent": self.assinatura().name})
		frappe.db.delete("Assinatura", {"patrocinador": ["is", "set"]})
		for doctype in (COBERTURA, PATROCINADOR):
			frappe.db.delete(doctype)

	def test_valor_ate_a_renovacao_abaixo_do_minimo_do_asaas_ja_paga_o_periodo_seguinte(self):
		outro = self.outro_membro()
		self.config(asaas_valor_minimo=25)
		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-27"):  # 2 de 28 dias: R$ 21,43
			self.pela_entidade(outro)
		self.assertEqual([c.valor for c in self.assinatura().cobrancas], [PRECO, 321.43])
		self.assertEqual(self.assinatura().valor, PRECO)  # ele não entra na renovação de 1/3, que já pagou
		self.pagar(self.renovar("2027-03-01"))
		self.job("2027-03-02")
		self.assertEqual(self.assinatura().valor, 600.0)  # e entra na de 1/4
		self.assertEqual({str(d) for d in frappe.get_all(COBERTURA, pluck="pago_ate")}, {"2027-03-31"})

	def test_o_minimo_do_asaas_esta_na_lista_do_que_falta_para_producao(self):
		rotulo = "Valor mínimo de uma cobrança no Asaas"
		self.assertIn(rotulo, plano.asaas.Asaas.pendencias(frappe.get_doc(CONFIG)))
		self.config(asaas_valor_minimo=5)
		self.assertNotIn(rotulo, plano.asaas.Asaas.pendencias(frappe.get_doc(CONFIG)))

	def test_split_vai_para_a_origem_de_cada_patrocinado(self):
		"""A Empresa paga dois TACs: um de uma rede de dois níveis e um sem Entidade."""
		outro = self.outro_tac()
		self.escolher(outro, "")
		self.acabar_o_teste(outro)
		_admin, meio = self.abaixo(self.admin, self.raiz)
		frappe.db.set_value("Entidade", self.raiz, {"percentual_repasse": 2, "carteira_asaas": "wallet-raiz", "repasse_revisado": 1})
		frappe.db.set_value("Entidade", meio, {"percentual_repasse": 5, "carteira_asaas": "wallet-meio", "repasse_revisado": 1})
		self.escolher(self.eu, meio)
		with self.em("2027-02-01"):
			self.pela_empresa()
			sozinho = json.loads(self.assinatura().repasse)
			self.pela_empresa(outro)
		self.assertEqual(sozinho, [{"walletId": "wallet-meio", "percentualValue": 5.0}, {"walletId": "wallet-raiz", "percentualValue": 2.0}])
		# 5% e 2% de 300 sobre um total de 600.
		self.assertEqual(
			json.loads(self.assinatura().repasse),
			[{"walletId": "wallet-meio", "percentualValue": 2.5}, {"walletId": "wallet-raiz", "percentualValue": 1.0}],
		)
		self.assertNotIn("wallet", json.dumps(self.painel(self.empresa), default=str))

	def test_na_cadeia_da_cnta_nao_ha_split(self):
		frappe.db.set_value("Entidade", self.raiz, {"percentual_repasse": 5, "carteira_asaas": "wallet-raiz", "repasse_revisado": 1, "cnta": 1})
		with self.em("2027-02-01"):
			self.pela_entidade()
		self.assertEqual(json.loads(self.assinatura().repasse), [])

	def test_aviso_repetido_do_asaas_conta_uma_vez_e_a_nfse_da_entrada_e_uma_so(self):
		self.config(nfse_servico_codigo="01.07", nfse_impostos='{"iss": 2}')
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-16"):
			self.pela_entidade(outro, paga=False)
		[entrada] = self.abertas()
		for _ in range(2):
			self.pagar(entrada, id_="evt_teste_repetido")
		self.pagar(entrada, "PAYMENT_CONFIRMED", "CONFIRMED")  # o cartão avisa duas vezes, com eventos diferentes
		self.pagar(entrada, "PAYMENT_OVERDUE", "OVERDUE")  # fora de ordem não desfaz
		self.assertEqual(frappe.db.count("Evento de Auditoria", {"acao": "Pagamento do plano confirmado", "referencia_nome": self.assinatura().name}), 2)
		self.assertEqual(len([e for e in self.emails_para(outro) if e.assunto == plano.patrocinio.COMECOU]), 1)
		self.job("2027-02-17")
		nfse = self.assinatura().cobrancas[1].nfse
		self.job("2027-02-18")
		self.assertTrue(nfse)
		self.assertEqual((self.assinatura().cobrancas[1].situacao, self.assinatura().cobrancas[1].nfse), ("Paga", nfse))

	def test_resposta_perdida_do_asaas_nao_cria_outra_cobranca(self):
		"""O adaptador da Homologação, com o Asaas falso: a 1ª tentativa criou lá, e a resposta não chegou."""
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
		a = self.assinatura()
		entrada = {"object": "payment", "id": "pay_ficticio_entrada", "status": "RECEIVED", "dueDate": "2027-02-16", "value": 139.29, "invoiceUrl": "https://exemplo.com/fatura"}
		self.com_asaas_local({
			("GET", "/v3/payments"): {"data": []}, ("POST", "/v3/payments"): entrada, ("PUT", f"/v3/subscriptions/{a.asaas_assinatura}"): {},
		})  # fmt: skip
		self.addCleanup(AsaasDeTeste.falhas.clear)
		AsaasDeTeste.falhas.append(("POST", "/v3/payments"))
		with self.em("2027-02-16"):
			self.pela_entidade(outro, paga=False)
			self.assertEqual((len(self.assinatura().cobrancas), self.assinatura().valor), (1, PRECO))
			# O aceite vale; paga pelo e-mail do Asaas nesse meio tempo, ela é achada pela referência.
			self.assertEqual((self.meu(outro)["patrocinio"]["ativa"], bool(self.meu(outro)["bloqueio"])), (True, True))
		criada = next(r["corpo"] for r in AsaasDeTeste.recebidos if r["metodo"] == "POST" and r["caminho"] == "/v3/payments")
		self.com_asaas_local({("GET", "/v3/payments"): {"data": [entrada]}, ("PUT", f"/v3/subscriptions/{a.asaas_assinatura}"): {}})
		self.job("2027-02-17")

		achada = self.assinatura().cobrancas[1]
		self.assertEqual((achada.cobranca, achada.situacao, achada.link), ("pay_ficticio_entrada", "Paga", "https://exemplo.com/fatura"))
		self.assertFalse([r for r in AsaasDeTeste.recebidos if r["metodo"] == "POST" and r["caminho"] == "/v3/payments"])
		self.assertEqual((criada["value"], criada["dueDate"]), (139.29, "2027-02-16"))
		self.assertEqual(criada["externalReference"], frappe.db.get_value(COBERTURA, {"cobranca": "pay_ficticio_entrada"}))
		self.assertFalse(self.bloqueado("2027-02-17", outro))

	def test_dois_aceites_ao_mesmo_tempo_na_virada_do_periodo(self):
		"""Na virada, com a cobrança do dia em aberto, e na primeira de todas: uma assinatura, e cada um cobrado uma vez."""
		mesmo_tempo = test_contratar.ComContrato.ao_mesmo_tempo
		b, c = self.outro_membro(), self.outro_membro()
		for ja_ha in (False, True):
			with self.subTest(virada=ja_ha):
				if ja_ha:
					with self.em(add_months(getdate(), -1)):
						self.pela_entidade()
					self.renovar(str(getdate()))
				pedidos = []
				for ator in (b, c):
					self.convidar_pela_entidade(ator)
					pedidos.append((ator, "rota.nucleo.plano.aceitar_patrocinio", {"convite": self.meu(ator)["convites"][0]["name"]}))
				p = frappe.db.get_value(PATROCINADOR, {"entidade": self.raiz})
				respostas = mesmo_tempo(self, pedidos, [(PATROCINADOR, p)])
				self.assertEqual([r.status_code for r in respostas], [200, 200])
				a = self.assinatura()
				em_aberto = [x for x in a.cobrancas if x.situacao in plano.ABERTAS]
				self.assertEqual((len(em_aberto), em_aberto[0].valor, a.valor), (1, a.valor, PRECO * (3 if ja_ha else 2)))
				self.assertEqual(frappe.db.count("Assinatura", {"patrocinador": ["is", "set"]}), 1)
				self.pagar_tudo()
				for ator in (b, c):
					self.assertIsNone(self.meu(ator)["bloqueio"])
				self.limpar()

	def test_paga_antes_de_a_mudanca_chegar_quem_nao_coube_ganha_a_cobranca_de_entrada(self):
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade(paga=False)
			self.pela_entidade(outro, paga=False)
			[unica] = self.abertas()
			self.assertEqual(unica.valor, 600.0)
			self.pagar(unica, valor=PRECO)
			self.assertEqual(sorted([bool(self.meu()["bloqueio"]), bool(self.meu(outro)["bloqueio"])]), [False, True])
			plano.diario()
			[entrada] = self.abertas()
			self.assertEqual((entrada.valor, entrada.assinatura), (PRECO, None))
			self.pagar(entrada)
			self.assertEqual((self.meu()["bloqueio"], self.meu(outro)["bloqueio"]), (None, None))

	def test_asaas_recebe_o_ciclo_o_total_e_a_origem(self):
		criada = {"object": "payment", "id": "pay_ficticio_1", "status": "PENDING", "dueDate": "2027-02-01", "value": PRECO, "subscription": "sub_ficticio"}
		self.com_asaas_local({
			("POST", "/v3/subscriptions"): {"id": "sub_ficticio"}, ("GET", "/v3/subscriptions"): {"data": []},
			("GET", "/v3/subscriptions/sub_ficticio/payments"): {"data": [criada]},
		})  # fmt: skip
		with self.em("2027-02-01"):
			self.pela_entidade(paga=False)
		corpo = {r["caminho"]: r["corpo"] for r in AsaasDeTeste.recebidos if r["metodo"] == "POST"}
		cliente, assinatura = corpo["/v3/customers"], corpo["/v3/subscriptions"]
		self.assertIs(cliente["notificationDisabled"], True)
		self.assertEqual((cliente["name"], cliente["cpfCnpj"]), (self.raiz, frappe.db.get_value("Entidade", self.raiz, "cnpj")))
		self.assertEqual((assinatura["value"], assinatura["cycle"], assinatura["nextDueDate"]), (PRECO, "MONTHLY", "2027-02-01"))
		self.assertEqual(self.assinatura().asaas_assinatura, "sub_ficticio")

	def test_no_simulado_o_desk_paga_pelo_mesmo_botao_da_assinatura(self):
		self.pela_entidade(paga=False)
		plano.simular_pagamento(self.assinatura().name)
		self.assertIsNone(self.meu()["bloqueio"])

	def test_entrada_nao_paga_em_7_dias_sai_e_nao_atinge_os_outros(self):
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-10"):
			self.pela_entidade(outro, paga=False)
		self.job("2027-02-17")
		self.assertEqual(len(self.abertas()), 1)
		self.job("2027-02-18")
		a = self.assinatura()
		self.assertEqual(([c.situacao for c in a.cobrancas], a.valor, a.pausada_em), (["Paga", "Removida"], PRECO, None))
		self.assertFalse(self.bloqueado("2027-02-18"))
		with self.em("2027-02-18"):
			self.assertEqual((self.meu(outro)["patrocinio"], len(self.painel()["pessoas"])), (None, 1))


	def test_entrada_em_aberto_com_a_renovacao_paga_nao_pausa_o_plano_de_ninguem(self):
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-26"):
			self.pela_entidade(outro, paga=False)
		self.pagar(self.renovar("2027-03-01"))
		self.job("2027-03-06")
		self.assertEqual([c.situacao for c in self.assinatura().cobrancas], ["Paga", "Removida", "Paga"])
		self.assertIsNone(self.assinatura().pausada_em)
		self.assertEqual([self.bloqueado("2027-03-06", x) for x in (self.eu, outro)], [False, False])


class TestAtraso(ComPatrocinio):
	def test_patrocinador_atrasa_a_renovacao_7_dias_de_cobertura_e_7_para_assumir(self):
		self.atrasada()
		for dia, avisos, bloqueado in (
			("2027-03-01", [], False),  # o vencimento
			("2027-03-02", ["atraso"], False),  # 1º dia: avisado
			("2027-03-08", ["atraso"], False),  # 7º: ainda coberto
			("2027-03-09", ["atraso", "acabou"], False),  # 8º: assumir
			("2027-03-15", ["atraso", "acabou"], False),  # 14º: último para assumir
			("2027-03-16", ["atraso", "acabou"], True),  # 15º: a trava normal
		):
			with self.subTest(dia), self.em(dia):
				antes = self.meu()  # a trava não espera o job
				plano.diario()
				plano.diario()
				self.assertEqual(self.avisos(), avisos)
				for meu in (antes, self.meu()):
					self.assertEqual(bool(meu["bloqueio"]), bloqueado)
				if bloqueado:
					self.assertIn("teste grátis acabou", meu["bloqueio"])
					self.recusa("teste grátis acabou", self.eu, lambda: self.nova_nota())
		texto = " ".join(e.assunto + e.texto for e in self.emails_para(self.eu))
		self.assertIn("Até 08/03/2027 nada muda", texto)
		self.assertIn("até 15/03/2027", texto)
		self.assertNotIn(self.raiz, texto)
		# Sem ninguém coberto, a assinatura dele acaba e a cobrança vencida sai.
		self.assertEqual((self.assinatura().situacao, [c.situacao for c in self.assinatura().cobrancas]), ("Cancelada", ["Paga", "Removida"]))

	def test_quem_nao_completou_um_mes_pago_nao_ganha_os_7_dias_para_assumir(self):
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
		with self.em("2027-02-16"):
			self.pela_entidade(outro)
		self.renovar("2027-03-01")
		self.job("2027-03-02")
		self.assertIn("assine o seu próprio plano", " ".join(e.texto for e in self.emails_para(outro) if "atraso" in e.assunto))
		self.assertEqual([self.bloqueado(d, outro) for d in ("2027-03-08", "2027-03-09")], [False, True])
		self.assertEqual([self.bloqueado(d) for d in ("2027-03-09", "2027-03-15", "2027-03-16")], [False, False, True])
		self.job("2027-03-09")
		self.assertEqual(self.avisos(outro), ["atraso", "acabou"])
		self.assertEqual(frappe.db.count(COBERTURA, {"situacao": "Ativa"}), 1)

	def test_no_prazo_ele_assume_sem_herdar_a_divida(self):
		self.atrasada()
		with self.em("2027-03-11"):  # 10º dia
			plano.diario()
			meu = self.como(self.eu, plano.assinar)
			self.assertEqual([(str(c["vencimento"]), c["valor"]) for c in meu["cobrancas"]], [("2027-03-11", PRECO)])
			self.assertEqual((meu["bloqueio"], meu["patrocinio"]), (None, None))
		with self.em("2027-03-18"):  # depois do 15º, só vale o plano dele
			self.assertIsNone(self.meu()["bloqueio"])

	def test_pago_ate_o_7o_dia_nada_muda_e_entre_o_8o_e_o_14o_recomeca_no_dia_do_pagamento(self):
		renovacao = self.atrasada()
		self.pagar(renovacao, dia="2027-03-08")
		self.assertEqual(str(frappe.db.get_value(COBERTURA, {}, "pago_ate")), "2027-03-31")
		abril = self.renovar("2027-04-01")
		self.job("2027-04-09")
		self.assertEqual(str(self.assinatura().pausada_em), "2027-04-09")  # a pausa de toda assinatura
		self.pagar(abril, dia="2027-04-10")
		self.assertEqual((str(frappe.db.get_value(COBERTURA, {}, "pago_ate")), self.assinatura().pausada_em), ("2027-05-09", None))
		self.assertFalse(self.bloqueado("2027-05-09"))
		with self.em("2027-04-11"):
			self.assertIsNone(self.meu()["patrocinio"]["fim"])

	def test_quem_paga_tambem_e_avisado_do_atraso(self):
		self.atrasada()
		self.job("2027-03-02")
		[aviso] = [e for e in self.emails_para(self.admin) if e.assunto == plano.atraso.AVISO_ATRASO]
		self.assertIn("tela Patrocínio", aviso.texto)

	def test_o_aviso_vai_a_quem_administra_hoje_e_nao_a_quem_convidou_primeiro(self):
		self.atrasada()
		novo = self.novo_admin(self.raiz)
		frappe.db.delete("Admin da Entidade", {"cpf": self.admin.cpf})
		self.job("2027-03-02")
		self.assertEqual([len([e for e in self.emails_para(x) if e.assunto == plano.atraso.AVISO_ATRASO]) for x in (self.admin, novo)], [0, 1])

	def test_na_empresa_o_aviso_vai_aos_gestores_de_hoje(self):
		with self.em("2027-02-01"):
			self.pela_empresa(paga=False)
		p = self.patrocinadores()[0]
		frappe.db.set_value(PATROCINADOR, p, "email", None)  # quem convidou excluiu a conta
		plano.cobertura.avisar_quem_paga(p, "teste-dos-gestores", "Assunto do teste", "Texto")
		self.assertIn("Assunto do teste", [e.assunto for e in self.emails_para(self.empresa)])

	def test_com_cobranca_vencida_nao_convida_nem_comeca_outra(self):
		outro = self.outro_tac()
		self.acabar_o_teste(outro)
		with self.em("2027-02-01"):
			self.pela_empresa()
			self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj(outro))
		self.renovar("2027-03-01")
		with self.em("2027-03-02"):
			self.assertEqual(str(self.painel(self.empresa)["venceu_em"]), "2027-03-01")
			self.recusa("Pague primeiro", self.empresa, patrocinio.convidar, cnpj=gerar_cnpj())
			self.recusa("não pode começar agora", outro, plano.aceitar_patrocinio, self.meu(outro)["convites"][0]["name"])

	def test_fim_por_suspensao_saida_ou_desistencia_vale_ate_o_fim_do_que_esta_pago(self):
		outro = self.outro_membro()
		fins = {
			"suspensao": self.suspender,
			"saida": lambda: self.como(self.eu, cadastro_do_nucleo.salvar_caminhoneiro, entidade_origem=""),
			"desistencia": lambda: self.como(self.admin, patrocinio.parar, frappe.db.get_value(COBERTURA, {"cnpj": self.cnpj()}), self.raiz),
		}
		for motivo, acabar in fins.items():
			for mes_inteiro in (True, False):
				with self.subTest(motivo, mes_inteiro=mes_inteiro):
					with self.em("2027-02-01"):
						self.pela_entidade(self.eu if mes_inteiro else outro)
					with self.em("2027-02-10"):
						if not mes_inteiro:
							self.pela_entidade()
						acabar()
						meu = self.meu()
						self.assertEqual((str(meu["patrocinio"]["fim"]), meu["bloqueio"]), ("2027-02-28", None))
						ultimo = "2027-03-07" if mes_inteiro else "2027-02-28"
						textos = " ".join(e.texto for e in self.emails_para(self.eu))
						self.assertIn(f"vai até 28/02/2027. Para não parar de emitir, assine o seu próprio plano na tela Plano até {frappe.utils.formatdate(ultimo, 'dd/MM/yyyy')}", textos)
						frappe.db.delete("E-mail Simulado", {"destino": self.eu.email})
					self.assertEqual([self.bloqueado(d) for d in (ultimo, add_days(ultimo, 1))], [False, True])
				TestCobranca.limpar(self)
				frappe.db.delete(SUSPENSAO)
				self.escolher(self.eu, self.raiz)
				frappe.db.set_value("Caminhoneiro", self.membro(self.eu), "entidade_situacao", "Aprovado")

	def test_desistencia_de_todos_em_7_dias_devolve_e_a_cobertura_acaba_no_dia(self):
		"""A mesma regra da assinatura de quem paga o próprio plano."""
		outro = self.outro_membro()
		with self.em("2027-02-01"):
			self.pela_entidade()
			self.pela_entidade(outro)
		with self.em("2027-02-05"):
			for p in self.painel()["pessoas"]:
				self.como(self.admin, patrocinio.parar, p["name"], self.raiz)
			a = self.assinatura()
			self.assertEqual((a.situacao, {c.situacao for c in a.cobrancas}), ("Cancelada", {"Devolução pedida"}))
			self.assertFalse(self.meu()["bloqueio"])
			# Com o relógio parado, os avisos têm a mesma hora: não dá para pedir o último.
			self.assertTrue([e for e in self.emails_para(self.eu) if "acabou" in e.assunto and "vai até 05/02/2027" in e.texto])
		self.assertEqual([self.bloqueado("2027-02-06", x) for x in (self.eu, outro)], [True, True])

	def test_assinatura_removida_no_painel_do_asaas_acaba_no_fim_do_que_esta_pago(self):
		with self.em("2027-02-01"):
			self.pela_entidade()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o webhook lê por outra conexão
		self.webhook({"id": "evt_teste_removida", "event": "SUBSCRIPTION_DELETED", "subscription": {"id": self.assinatura().asaas_assinatura}})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # e o teste passa a ver o que ele gravou
		self.job("2027-02-11")
		self.assertEqual(self.assinatura().situacao, "Cancelada")  # e o job não assina de novo sozinho
		self.assertEqual([self.bloqueado(d) for d in ("2027-02-28", "2027-03-07", "2027-03-08")], [False, False, True])

	def test_suspensao_tira_o_convite_e_nao_toca_no_que_a_empresa_paga(self):
		self.convidar_pela_entidade()
		self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())
		convite = next(c for c in self.meu()["convites"] if c["quem"] != self.raiz)
		self.como(self.eu, plano.aceitar_patrocinio, convite["name"])
		self.suspender()
		meu = self.meu()
		self.assertEqual((meu["convites"], meu["patrocinio"]["ativa"]), ([], True))


class TestSigiloDoPatrocinio(ComPatrocinio):
	def test_quem_paga_ve_so_nome_e_ate_quando(self):
		self.pela_entidade()
		painel = self.painel()
		self.assertEqual(set(painel["pessoas"][0]), {"name", "nome", "situacao", "pago", "inicio", "fim"})
		self.assertEqual(set(painel["cobrancas"][0]), {"vencimento", "valor", "situacao", "link", "devolucao_link"})
		texto = json.dumps(painel, default=str)
		for segredo in (self.cnpj(), self.eu.cpf, self.eu.email):
			self.assertFalse(aparece(segredo, texto), segredo)  # nem cru, nem com os pontos

	def test_a_empresa_nao_descobre_conta_pagador_nem_filiacao(self):
		self.pela_entidade()
		respostas = []
		for cnpj in (self.cnpj(), gerar_cnpj()):  # coberto pela Entidade, e sem conta nenhuma
			painel = self.como(self.empresa, patrocinio.convidar, cnpj=cnpj)
			respostas.append({**painel["pessoas"][-1], "name": None, "nome": painel["pessoas"][-1]["nome"].replace(formatos.documento(cnpj), "x")})
		self.assertEqual(respostas[0], respostas[1])
		self.assertEqual(respostas[0]["nome"], "CNPJ x")
		self.assertNotIn(self.raiz, json.dumps(self.painel(self.empresa), default=str))
		# E o convite não diz por e-mail de quem é.
		emails = " ".join(e.assunto + e.texto for e in self.emails_para(self.eu))
		self.assertIn("convite para ter o plano pago", emails)
		self.assertNotIn("TRANSPORTADORA", emails)

	def test_ao_contratar_a_empresa_le_a_trava_de_sempre(self):
		"""Bloqueado pelo patrocinador que não pagou, a recusa é igual à de quem nunca foi patrocinado."""
		self.atrasada()
		self.job("2027-03-16")
		with self.em("2027-03-16"):
			bloqueio = self.meu()["bloqueio"]
		frappe.db.delete(COBERTURA)
		with self.em("2027-03-16"):
			self.assertEqual(self.meu()["bloqueio"], bloqueio)
		self.assertNotIn(self.raiz, bloqueio)

	def test_cada_um_mexe_so_no_que_e_seu(self):
		self.pela_entidade()
		coberto = self.painel()["pessoas"][0]["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login lê por outra conexão
		operador = self.convidado(self.empresa)
		outro_admin, meio = self.abaixo(self.admin, self.raiz)
		for ator, acao, *args in (
			(operador, patrocinio.painel), (self.eu, patrocinio.painel), (outro_admin, patrocinio.painel, self.raiz),
			(self.empresa, patrocinio.painel, self.raiz), (self.empresa, patrocinio.parar, coberto, self.raiz),
		):  # fmt: skip
			with self.subTest(acao.__name__, args=args), self.assertRaises(frappe.PermissionError):
				self.como(ator, acao, *args)
		for ator, *args in ((self.empresa, coberto), (outro_admin, coberto, meio)):
			with self.assertRaises(frappe.DoesNotExistError):
				self.como(ator, patrocinio.parar, *args)
		outro = self.outro_tac()
		self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())
		[convite] = self.meu()["convites"]
		for ator in (outro, self.empresa):
			with self.assertRaises(frappe.DoesNotExistError):
				self.como(ator, plano.aceitar_patrocinio, convite["name"])
		self.recusa("membro aprovado", self.admin, patrocinio.convidar, self.raiz, self.membro(outro))

	def test_a_api_generica_e_o_desk_nao_dizem_quem_paga_por_quem(self):
		self.pela_entidade()
		for ator in (self.eu, self.admin, self.empresa):
			for doctype in (COBERTURA, PATROCINADOR, "Assinatura"):
				self.assertEqual(self.pela_api(ator, f"/api/resource/{doctype}").status_code, 403)
		for doctype, campos in ((COBERTURA, ("patrocinador", "motivo", "cobranca")), ("Assinatura", ("patrocinador",))):
			for campo in campos:
				f = frappe.get_meta(doctype).get_field(campo)
				self.assertEqual((f.permlevel, f.report_hide, f.print_hide, f.in_list_view), (1, 1, 1, 0), campo)

	def test_a_permissao_de_quem_convida_nao_entra_no_registro(self):
		"""O Frappe preenche Link vazio com a User Permission de quem cria: o Gestor que também é caminhoneiro, por exemplo."""
		outro = self.outro_tac()
		for ator, doctype, nome in (
			(self.admin, "Empresa", frappe.db.get_value("Membro da Empresa", {"cpf": self.empresa.cpf}, "empresa")),
			(self.empresa, "Caminhoneiro", self.membro(outro)),
		):  # fmt: skip
			add_user_permission(doctype, nome, frappe.db.get_value("Pessoa", {"cpf": ator.cpf}, "usuario"), ignore_permissions=True)
		self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())
		self.convidar_pela_entidade()
		self.assertEqual(self.meu(outro)["convites"], [])
		self.assertEqual({c["quem"] for c in self.meu()["convites"]}, {self.raiz, "TRANSPORTADORA FICTICIA LTDA"})

	def test_a_empresa_nao_tem_patrocinio_no_plano_dela(self):
		meu = self.meu(self.empresa)
		self.assertNotIn("patrocinio", meu)
		self.assertNotIn("convites", meu)


class TestExcluirConta(ComPatrocinio):
	def test_o_patrocinado_que_sai_nao_deixa_nome_nem_documento(self):
		with self.em("2027-02-01"):
			self.pela_entidade()
			self.como(self.empresa, patrocinio.convidar, cnpj=self.cnpj())  # outro convite, só pelo CNPJ digitado
		with self.em("2027-02-14"):
			self.como(self.eu, conta.excluir)
		[c] = frappe.get_all(COBERTURA, fields=["*"])
		self.assertEqual((c.situacao, str(c.fim), c.cnpj, c.caminhoneiro), ("Encerrada", "2027-02-28", None, None))
		self.assertEqual((self.assinatura().situacao, [x.situacao for x in self.assinatura().cobrancas]), ("Cancelada", ["Paga"]))
		with self.em("2027-02-15"):
			self.assertEqual([p["nome"] for p in self.painel()["pessoas"]], ["Conta excluída"])

	def test_quem_administra_o_patrocinador_sai_e_a_cobertura_segue(self):
		"""Quem paga é a Entidade ou a Empresa, não a pessoa. Fica sem o e-mail dela."""
		self.pela_entidade()
		self.como(self.admin, conta.excluir)
		self.assertEqual(frappe.db.get_value(PATROCINADOR, {"entidade": self.raiz}, "email"), None)
		self.assertEqual((self.meu()["patrocinio"]["fim"], self.assinatura().situacao), (None, "Assinada"))
