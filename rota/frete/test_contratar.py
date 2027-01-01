"""Contratar pelo Mural ou por convite (#95), como as pessoas logadas dos dois lados.

MariaDB de verdade, os simuladores de sempre e o piso fictício de test_publicar_carga: Goiânia a São Paulo, 780 km,
R$ 4.400,00 com 3 eixos e R$ 6.160,00 com 5. As corridas são requisições HTTP ao mesmo tempo, cada uma na sua conexão.
"""

import time
from datetime import date
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
import pymysql
from frappe.tests.test_api import ThreadWithReturnValue, make_request
from frappe.utils import add_days, add_to_date, get_url, getdate, now_datetime

from rota.emissor import tributos
from rota.frete import cadastro, carga, contratacao, contratado
from rota.frete.test_entrar_no_frete import CNH, DO_FRETE
from rota.frete.test_publicar_carga import PISO, ComCarga
from rota.nucleo import adaptadores, cadastro as cadastro_do_nucleo
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.test_tabela_do_rntrc import linha


class ComContrato(ComCarga):
	"""Uma Empresa que publica e um caminhoneiro com CNPJ apto, com caminhão de 3 eixos; os próximos tickets usam também."""

	def setUp(self):
		super().setUp()
		self.na_antt = []
		self.pronto()

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for doctype in ("Ponto do Trajeto", "Consulta de Posicao", "Convite do Recebedor", "Recebedor", "Registro da Parada", "Recusa da Viagem", "Abertura do DACTE", "Parada da Viagem", "Viagem", "Candidatura", "CIOT do Frete", "Frete", "Revisao da Agenda", "Ocorrencia", "Carga Recusada", "Recurso do Frete"):
			frappe.db.delete(doctype)
		for foto in frappe.get_all("File", {"attached_to_doctype": ["in", ["Registro da Parada", "Ocorrencia"]]}, pluck="name"):
			frappe.delete_doc("File", foto, force=True)
		frappe.db.delete("E-mail Simulado", DO_FRETE)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a limpeza de cima começa desfazendo o que não foi gravado
		super().tearDown()

	def pronto(self, ator=None, rntrc="12345678", eixos=3):
		"""O Caminhoneiro que pode trabalhar: RNTRC na tabela da ANTT, CNH conferida e o caminhão com os eixos."""
		ator = ator or self.eu
		self.como(ator, cadastro_do_nucleo.salvar_caminhoneiro, caminho="Certificado próprio", rntrc=rntrc)
		ator.veiculo = self.como(ator, cadastro_do_nucleo.meu_cadastro)["veiculos"][0]["name"]
		self.como(ator, cadastro_do_nucleo.salvar_veiculo, nome=ator.veiculo, eixos=eixos)
		self.na_antt.append(linha(rntrc, self.cnpj(ator)))
		self.tabela(*self.na_antt)
		self.como(ator, cadastro.salvar_cnh, **CNH)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return ator

	def outro_tac(self, **dados):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login é uma requisição de verdade, e esperaria esta transação
		return self.pronto(self.tac_cnpj(), rntrc="23456789", **dados)

	def imediato(self, **mudancas):
		return self.publicar(modalidade="Aceite imediato", **mudancas)["name"]

	def aceitar(self, nome, ator=None, valor=PISO, **dados):
		return self.como(ator or self.eu, contratacao.aceitar, nome, valor=valor, **dados)

	def avisos_por_email(self, ator):
		return frappe.get_all("E-mail Simulado", {"destino": ator.email, **DO_FRETE}, pluck="assunto")

	def situacao(self, doctype, nome):
		return frappe.db.get_value(doctype, nome, "situacao")

	def ao_mesmo_tempo(self, pedidos, segurar, ja_travadas=(), no_meio=None):
		"""Faz os `pedidos` [(ator, método, dados)] de uma vez, por HTTP. Uma conexão à parte segura as linhas `segurar`
		[(tabela, nome)] até todos estarem esperando no banco: assim a corrida acontece sempre, e não por sorte.
		Nessa hora, confere que as `ja_travadas` estão com um deles e roda `no_meio`."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		com = {k: frappe.conf.get(f"db_{k}") for k in ("host", "port", "socket")}
		trava = pymysql.connect(
			user=frappe.conf.db_user or frappe.conf.db_name, password=frappe.conf.db_password, database=frappe.conf.db_name,
			**({"unix_socket": com["socket"]} if com["socket"] else {"host": com["host"] or "127.0.0.1", "port": int(com["port"] or 3306)}),
		)  # fmt: skip
		try:
			with trava.cursor() as c:
				for tabela, nome in segurar:
					c.execute(f"select name from `tab{tabela}` where name = %s for update", (nome,))
				threads = []
				for ator, metodo, dados in pedidos:
					url = urljoin(get_url(), f"/api/method/{metodo if '.' in metodo else f'rota.frete.contratacao.{metodo}'}")
					threads.append(ThreadWithReturnValue(
						target=ator.cliente.post, args=(url,), kwargs={"json": dados, "headers": {"X-Forwarded-For": ator.ip}},
					))  # fmt: skip
					threads[-1].start()
				for _ in range(200):
					c.execute("select count(*) from information_schema.processlist where db = database() and info like 'select name from%%for update'")
					if c.fetchone()[0] >= len(pedidos):
						break
					time.sleep(0.05)
				else:
					self.fail("os pedidos não chegaram juntos na trava do banco")
				for tabela, nome in ja_travadas:
					with self.assertRaises(pymysql.err.OperationalError, msg=f"{tabela} ainda solta"):
						c.execute(f"select name from `tab{tabela}` where name = %s for update nowait", (nome,))
				if no_meio:
					no_meio()
		finally:
			trava.close()  # solta as linhas
		respostas = [t.join() for t in threads]
		frappe.db.rollback()  # nova leitura: enxerga o que as requisições gravaram
		return respostas



class TestTermosDeUso(ComContrato):
	"""Sem o aceite dos Termos de uso em vigor, o servidor recusa tudo o que cria obrigação no Frete."""

	def sem_aceite(self, *atores, versao=None):
		for ator in atores:
			frappe.db.set_value("Pessoa", {"cpf": ator.cpf}, "termos_versao", versao)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def recusa_o_aceite(self, ator, funcao, *args, **kwargs):
		with self.subTest(funcao=funcao.__name__), self.assertRaisesRegex(frappe.ValidationError, "aceite os Termos de uso"):
			self.como(ator, funcao, *args, **kwargs)
		frappe.db.rollback()

	def test_sem_o_aceite_ninguem_publica_se_candidata_convida_nem_fecha(self):
		imediata, com_escolha, por_convite = self.imediato(), self.publicar()["name"], self.publicar(modalidade="Convite")["name"]
		self.como(self.eu, contratacao.candidatar, com_escolha, valor=PISO)
		candidatura = frappe.db.get_value("Candidatura", {"carga": com_escolha})
		antes = {d: frappe.db.count(d) for d in ("Carga", "Candidatura", "Frete")}
		self.sem_aceite(self.eu, self.empresa)

		self.recusa_o_aceite(self.empresa, carga.publicar, **self.dados())
		self.recusa_o_aceite(self.empresa, contratacao.escolher, candidatura)
		self.recusa_o_aceite(self.empresa, contratacao.convidar, por_convite, self.eu.cpf)
		self.recusa_o_aceite(self.eu, contratacao.aceitar, imediata, valor=PISO)
		outra = self.publicar_de_novo()
		self.recusa_o_aceite(self.eu, contratacao.candidatar, outra, valor=PISO)
		self.assertEqual({d: frappe.db.count(d) for d in antes}, {**antes, "Carga": antes["Carga"] + 1})

		texto = frappe.get_doc("Texto Legal", texto_legal.TERMOS)
		self.como(self.eu, texto_legal.aceitar, versao=texto.versao)
		self.assertEqual(self.aceitar(imediata)["situacao"], "Contratado")  # com o aceite, segue
		guardado = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, ["termos_versao", "termos_hash"], as_dict=True)
		self.assertEqual((guardado.termos_versao, bool(guardado.termos_hash)), (texto.versao, True))

	def publicar_de_novo(self):
		"""Outra Carga da mesma Empresa, com o aceite dela, sem devolver o do Caminhoneiro."""
		self.sem_aceite(self.empresa, versao=frappe.db.get_value("Texto Legal", texto_legal.TERMOS, "versao"))
		return self.publicar()["name"]

	def test_quem_aceitou_a_versao_anterior_segue_ate_a_nova_valer(self):
		texto, nome = frappe.get_doc("Texto Legal", texto_legal.TERMOS), self.imediato()
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.clear_document_cache, "Texto Legal", texto.name)
		self.addCleanup(frappe.db.set_value, "Texto Legal", texto.name, "vale_desde", texto.vale_desde)
		self.sem_aceite(self.eu, versao="0.1, antiga")
		for dias, passa in ((0, False), (10, True)):
			frappe.db.set_value("Texto Legal", texto.name, "vale_desde", add_days(getdate(), dias))
			frappe.clear_document_cache("Texto Legal", texto.name)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			if passa:
				self.assertEqual(self.aceitar(nome)["situacao"], "Contratado")
			else:
				self.recusa_o_aceite(self.eu, contratacao.aceitar, nome, valor=PISO)

class TestAceiteImediato(ComContrato):
	def test_aceite_imediato_so_publica_com_valor_forma_prazo_e_adiantamento(self):
		for campo, texto in (
			("valor", "valor do frete"), ("forma_de_pagamento", "forma de pagamento"), ("prazo_dias_uteis", "prazo"),
			("adiantamento", "adiantamento"),
		):  # fmt: skip
			with self.subTest(campo), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.imediato(**{campo: ""})
		self.assertEqual(self.no_mural(), [])
		self.imediato(adiantamento="0", prazo_dias_uteis="0")  # sem adiantamento e à vista, mas dito
		self.publicar(modalidade="Candidatura", adiantamento="")
		self.assertEqual(len(self.no_mural()), 2)

	def test_aceitar_fecha_o_frete_com_o_combinado_e_tira_a_carga_do_mural(self):
		nome = self.imediato()
		frete = self.aceitar(nome)
		self.assertEqual(frete["situacao"], "Contratado")
		doc = frappe.get_doc("Frete", frete["name"])
		self.assertEqual((doc.carga, doc.contratante, doc.modalidade), (nome, self.empresa.empresa, "Aceite imediato"))
		self.assertEqual((doc.valor, doc.adiantamento, doc.prazo_dias_uteis, doc.forma_de_pagamento), (PISO, 1800, 10, "PIX"))
		self.assertEqual((doc.condutor_cpf, doc.veiculo, doc.eixos, doc.piso), (self.eu.cpf, self.eu.veiculo, 3, PISO))
		self.assertEqual(self.situacao("Carga", nome), "Contratada")
		self.assertEqual(self.no_mural(), [])

	def test_dois_aceites_ao_mesmo_tempo_so_um_leva(self):
		nome, outro = self.imediato(), self.outro_tac()
		pedido = {"carga": nome, "valor": PISO}
		respostas = self.ao_mesmo_tempo([(self.eu, "aceitar", pedido), (outro, "aceitar", pedido)], [("Carga", nome)])
		self.assertEqual(sorted(r.status_code for r in respostas), [200, 417], [r.get_data(as_text=True)[:600] for r in respostas])
		perdeu = next(r for r in respostas if r.status_code == 417)
		self.assertIn("não está mais disponível", frappe.parse_json(perdeu.json["_server_messages"])[0])
		(frete,) = frappe.get_all("Frete", {"carga": nome}, ["name", "situacao"])
		self.assertEqual(frete.situacao, "Contratado")
		self.assertEqual(next(r for r in respostas if r.status_code == 200).json["message"]["name"], frete.name)

	def test_aceitar_trava_a_carga_depois_o_cpf_e_depois_o_caminhao(self):
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		linhas = [("Carga", None), ("Pessoa", pessoa), ("Veiculo", self.eu.veiculo)]
		for i, (tabela, nome) in enumerate(linhas):
			with self.subTest(tabela):
				linhas[0] = ("Carga", self.imediato(paradas=self.noutra_semana(i)))
				pedido = (self.eu, "aceitar", {"carga": linhas[0][1], "valor": PISO})
				(resposta,) = self.ao_mesmo_tempo([pedido], [(tabela, nome or linhas[0][1])], ja_travadas=linhas[:i])
				self.assertEqual(resposta.status_code, 200)

	def test_a_mesma_pessoa_aceita_duas_cargas_no_mesmo_horario_ao_mesmo_tempo_so_uma_passa(self):
		"""Os dois aceites se enfileiram no CPF, e o segundo já vê na agenda o Frete do primeiro (#96)."""
		cargas = [self.imediato(), self.imediato()]
		outro_aparelho = frappe._dict(vars(self.eu))
		respostas = self.ao_mesmo_tempo(
			[(a, "aceitar", {"carga": c, "valor": PISO}) for a, c in zip((self.eu, outro_aparelho), cargas)],
			[("Pessoa", frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}))],
		)
		textos = [r.get_data(as_text=True) for r in respostas]
		self.assertEqual(sorted(r.status_code for r in respostas), [200, 417], [t[:600] for t in textos])
		self.assertIn("não cabe na sua agenda", next(t for r, t in zip(respostas, textos) if r.status_code == 417))
		self.assertEqual(sorted(self.situacao("Carga", c) for c in cargas), ["Contratada", "Publicada"])
		self.assertEqual(frappe.db.count("Frete", {"situacao": "Contratado"}), 1)

	def test_o_piso_e_conferido_de_novo_com_os_eixos_do_caminhao_e_dos_reboques(self):
		nome = self.imediato()  # publicada com 3 eixos: piso de R$ 4.400,00
		self.como(
			self.eu, cadastro_do_nucleo.salvar_veiculo,
			tipo="Reboque", placa="REB1D23", tara=7000, cap_kg=30000, eixos=2, tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		reboque = frappe.db.get_value("Veiculo", {"placa": "REB1D23"})
		self.addCleanup(lambda: frappe.db.delete("Veiculo", {"placa": "REB1D23"}))
		antes = lambda reboques: self.como(self.eu, contratacao.condicoes, nome, veiculo=self.eu.veiculo, reboques=reboques)["abaixo_do_piso"]  # noqa: E731
		self.assertIsNone(antes([]))
		self.assertRegex(antes([reboque]).replace("\xa0", " "), r"Com 5 eixos, o piso da ANTT é R\$ 6\.160,00")  # sabe antes de tocar em Aceitar
		with self.assertRaisesRegex(frappe.ValidationError, r"5 eixos.*R\$ 6\.160,00.*Carga paga R\$ 4\.400,00"):
			self.aceitar(nome, reboques=[reboque])
		self.assertEqual((self.situacao("Carga", nome), frappe.db.count("Frete")), ("Publicada", 0))
		self.como(self.empresa, carga.mudar_valor, nome, 6160)
		with self.assertRaisesRegex(frappe.ValidationError, r"agora é R\$ 6\.160,00"):  # viu o valor antigo na tela
			self.aceitar(nome, reboques=[reboque])
		frete = self.aceitar(nome, valor=6160, reboques=[reboque])
		self.assertEqual((frete["eixos"], frete["piso"], frete["placas"]), (5, 6160, "ABC1D23, REB1D23"))

	def test_sem_os_eixos_no_cadastro_ou_com_caminhao_de_outro_nao_fecha(self):
		nome = self.imediato()
		with self.assertRaisesRegex(frappe.ValidationError, "Veículo não encontrado"):
			self.aceitar(nome, veiculo=self.empresa.veiculo)
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, nome=self.eu.veiculo, eixos=0)
		with self.assertRaisesRegex(frappe.ValidationError, "quantos eixos tem o veículo ABC1D23"):
			self.aceitar(nome)
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, nome=self.eu.veiculo, eixos=2, tp_rod="03")
		with self.assertRaisesRegex(frappe.ValidationError, "Marque o reboque"):
			self.aceitar(nome)

	def test_no_aceite_imediato_caminhao_com_menos_eixos_que_o_pedido_nao_fecha(self):
		"""Ali a Empresa não escolhe quem leva. Na Candidatura e no Convite ela escolhe, e o app só avisa."""
		de_5 = {"eixos": 5, "valor": 6160}
		nome = self.imediato(**de_5)
		with self.assertRaisesRegex(frappe.ValidationError, r"pede 5 eixos \(Carreta 3 eixos\).*tem 3"):
			self.aceitar(nome, valor=6160)
		self.assertEqual((self.situacao("Carga", nome), frappe.db.count("Frete")), ("Publicada", 0))

		com_candidatura, convite = self.publicar(**de_5)["name"], self.publicar(modalidade="Convite", paradas=self.noutra_semana(), **de_5)["name"]
		minha = self.como(self.eu, contratacao.candidatar, com_candidatura, valor=6160)["name"]
		self.assertEqual(self.como(self.empresa, contratacao.escolher, minha)["situacao"], "Contratado")
		frete = self.como(self.empresa, contratacao.convidar, convite, self.eu.cpf)["name"]
		self.assertEqual(self.como(self.eu, contratacao.responder, frete, 1, valor=6160)["eixos"], 3)

	def test_a_transportadora_aceita_com_caminhao_da_frota_mas_nao_a_propria_carga(self):
		nome = self.imediato()
		with self.assertRaisesRegex(frappe.ValidationError, "sua própria Empresa"):
			self.aceitar(nome, self.empresa)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login do gestor é uma requisição de verdade
		outra = self.gestor(caminhoes=2)
		with self.assertRaisesRegex(frappe.ValidationError, "Escolha o caminhão"):
			self.aceitar(nome, outra)
		frete = self.aceitar(nome, outra, veiculo=outra.veiculo)
		doc = frappe.get_doc("Frete", frete["name"])
		self.assertEqual((doc.transportadora, doc.caminhoneiro, doc.condutor_cpf), (outra.empresa, None, None))
		self.assertEqual(self.como(outra, carga.ler, nome)["situacao"], "Contratada")  # segue lendo a Carga que vai levar


class TestAntesDeAceitar(ComContrato):
	def test_o_contratado_ve_pagamento_total_e_o_que_falta_de_seguro(self):
		nome = self.imediato()
		tela = self.como(self.eu, contratacao.condicoes, nome)
		self.assertEqual((tela["adiantamento"], tela["prazo_dias_uteis"], tela["forma_de_pagamento"], tela["total"]), (1800, 10, "PIX", PISO))
		self.assertIsNone(tela["impedimento"])
		self.assertRegex(" ".join(tela["avisos"]), r"Falta a apólice.*RCTR-C e RC-DC.*RC-V")
		self.aceitar(nome)  # avisa e não barra

		self.como(self.eu, cadastro_do_nucleo.salvar_apolice, seguradora="SEGURADORA", seguradora_cnpj="55666777000181", apolice="A1")
		avisos = " ".join(self.como(self.eu, contratacao.condicoes, self.imediato())["avisos"])
		self.assertNotIn("Falta a apólice", avisos)
		self.assertIn("RC-V", avisos)

	def test_tac_cpf_ve_o_mural_e_nao_aceita(self):
		nome, com_candidatura = self.imediato(), self.publicar()["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		ator = self.logado()
		self.como(ator, cadastro_do_nucleo.salvar_caminhoneiro, caminho="CNTA", celular="61988887777")
		self.assertEqual({c["name"] for c in self.no_mural(ator)}, {nome, com_candidatura})
		with self.assertRaisesRegex(frappe.ValidationError, "CNTA.*ainda não abriu.*CNPJ e certificado A1.*Nota Fiscal Fácil"):
			self.aceitar(nome, ator)
		with self.assertRaisesRegex(frappe.ValidationError, "CNTA"):
			self.como(ator, contratacao.candidatar, com_candidatura, valor=PISO)
		self.assertEqual((frappe.db.count("Frete"), frappe.db.count("Candidatura")), (0, 0))

		frappe.db.set_value("Caminhoneiro", {"cpf": ator.cpf}, "avisado_em", now_datetime())  # já avisado: a CNTA abriu e fechou
		tela = self.como(ator, contratacao.condicoes, nome)
		self.assertIn("CNTA", tela["impedimento"])
		self.assertEqual((tela["pode_pedir_aviso"], tela["aviso_pedido"]), (True, False))
		self.como(ator, cadastro_do_nucleo.pedir_aviso_da_cnta)
		self.assertTrue(self.como(ator, contratacao.condicoes, nome)["aviso_pedido"])
		cadastro_do_nucleo.avisar_abertura()
		self.assertTrue(frappe.db.exists("E-mail Simulado", {"destino": ator.email, "assunto": "O caminho da CNTA abriu"}))
		with self.assertRaises(frappe.ValidationError):  # quem tem CNPJ não pede este aviso
			self.como(self.eu, cadastro_do_nucleo.pedir_aviso_da_cnta)

	def test_tac_cpf_fecha_com_a_emissao_pela_cnta_ligada(self):
		self.configurar(paa_ativo=1)
		nome = self.imediato()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		ator = self.logado()
		self.como(ator, cadastro_do_nucleo.salvar_caminhoneiro, caminho="CNTA", nome="MARIA", celular="61988887777", rntrc="87654321")
		self.como(ator, cadastro_do_nucleo.salvar_veiculo, tipo="Tração", placa="CPF1D23", tara=9000, eixos=3, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1)
		self.na_antt.append(linha("87654321", f"{ator.cpf[:3]}.***.***-{ator.cpf[-2:]}", categoria="TAC"))
		self.tabela(*self.na_antt)
		self.como(ator, cadastro.salvar_cnh, **CNH)
		self.assertEqual(self.aceitar(nome, ator)["situacao"], "Contratado")

	def test_quem_nao_esta_em_ordem_nao_fecha(self):
		nome = self.imediato()
		frappe.db.delete("Validacao do Caminhoneiro", {"tipo": "CNH"})
		with self.assertRaisesRegex(frappe.ValidationError, "em ordem: CNH"):
			self.aceitar(nome)

	def test_plano_bloqueado_nao_aceita_frete_novo_nem_a_empresa_contrata(self):
		fechado = self.aceitar(self.imediato())["name"]
		semana_que_vem = self.noutra_semana()
		nome, com_candidatura = self.imediato(paradas=semana_que_vem), self.publicar(paradas=semana_que_vem)["name"]
		frappe.db.set_single_value(adaptadores.CONFIG, {"cobranca_ativa": 1, "plano_preco_veiculo": 11.11, "plano_preco_fixo": 33.33})
		self.addCleanup(lambda: (frappe.db.set_single_value(adaptadores.CONFIG, {"cobranca_ativa": 0, "plano_preco_veiculo": None, "plano_preco_fixo": None}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit
		ontem = add_days(getdate(), -1)
		meu, da_empresa = {"emitente": self.emitente().name}, {"emitente": frappe.db.get_value("Empresa", self.empresa.empresa, "emitente")}
		frappe.db.set_value("Assinatura", meu, "teste_ate", ontem)
		with self.assertRaisesRegex(frappe.ValidationError, "teste grátis acabou"):
			self.aceitar(nome)
		with self.assertRaisesRegex(frappe.ValidationError, "teste grátis acabou"):
			self.como(self.eu, contratacao.candidatar, com_candidatura, valor=PISO)
		self.assertEqual(self.situacao("Frete", fechado), "Contratado")  # o que já estava fechado vai até o fim

		frappe.db.set_value("Assinatura", meu, "teste_ate", add_days(ontem, 30))
		candidatura = self.como(self.eu, contratacao.candidatar, com_candidatura, valor=PISO)["name"]
		frappe.db.set_value("Assinatura", da_empresa, "teste_ate", ontem)
		with self.assertRaisesRegex(frappe.ValidationError, "Esta Empresa não pode fechar") as erro:  # sem contar o motivo a quem aceita
			self.aceitar(nome)
		self.assertNotIn("teste", str(erro.exception))
		with self.assertRaisesRegex(frappe.ValidationError, "teste grátis acabou"):
			self.como(self.empresa, contratacao.escolher, candidatura)
		self.assertEqual(frappe.db.count("Frete"), 1)


class TestCandidatura(ComContrato):
	def candidatar(self, nome, ator=None, valor=PISO, **dados):
		return self.como(ator or self.eu, contratacao.candidatar, nome, valor=valor, **dados)

	def test_a_empresa_ve_perfil_e_total_com_imposto_de_cada_um_e_escolhe(self):
		nome = self.publicar()["name"]
		outro = self.outro_tac(eixos=2)
		# Regime normal: ICMS de 12% por dentro; IBS e CBS de teste (0,10% e 0,90%), que a SEFAZ exige até 28/02/2027, sobre 3.872,00.
		corte = patch.object(tributos, "INICIO_GTRIBSN", date(2099, 1, 1))  # a coleta do teste anda com o dia de hoje
		corte.start()
		self.addCleanup(corte.stop)
		frappe.get_doc({
			"doctype": "Aliquota de ICMS", "tipo_servico": "Normal", "uf_inicio": "GO", "uf_fim": "SP", "cst": "00", "aliquota": 12,
			"inicio_vigencia": "2026-01-01", "fonte": "Teste do #95",
		}).insert()  # fmt: skip
		self.addCleanup(lambda: (frappe.db.delete("Aliquota de ICMS", {"fonte": "Teste do #95"}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit
		frappe.db.set_value("Emitente", self.emitente(outro).name, "regime", "3")
		minha, dele = self.candidatar(nome)["name"], self.candidatar(nome, outro)["name"]
		self.assertEqual(self.candidatar(nome)["name"], minha)  # a mesma, atualizada: não é outra novidade
		self.assertEqual(self.avisos_por_email(self.empresa), ["Candidatura nova"] * 2)

		por_nome = {x["name"]: x for x in self.como(self.empresa, contratacao.candidatos, nome)}
		self.assertEqual(set(por_nome), {minha, dele})
		eu = por_nome[minha]
		self.assertEqual((eu["perfil"]["nome"], eu["perfil"]["tipo"], eu["perfil"]["documento"]), ("ZE DA ESTRADA", "Caminhoneiro com CNPJ", self.cnpj()))
		self.assertEqual((eu["perfil"]["rntrc"], eu["perfil"]["seguro"], eu["eixos"]), ("12345678", False, 3))
		self.assertEqual((eu["ibs"], eu["cbs"], eu["total"]), (0, 0, 4400))  # Simples: nada por cima
		self.assertEqual((por_nome[dele]["ibs"], por_nome[dele]["cbs"], por_nome[dele]["total"]), (3.87, 34.85, 4438.72))

		frete = self.como(self.empresa, contratacao.escolher, dele)
		self.assertEqual((frete["situacao"], frete["total"], frete["lado"]), ("Contratado", 4438.72, "Contratante"))
		self.assertEqual((self.situacao("Candidatura", dele), self.situacao("Candidatura", minha)), ("Escolhida", "Recusada"))
		self.assertEqual(self.situacao("Carga", nome), "Contratada")
		self.assertEqual((self.avisos_por_email(outro), self.avisos_por_email(self.eu)), (["Você foi escolhido"], ["Candidatura não escolhida"]))
		with self.assertRaisesRegex(frappe.ValidationError, "não está mais aberta"):
			self.como(self.empresa, contratacao.escolher, minha)

	def test_calculadora_fora_do_ar_mostra_o_valor_sem_inventar_o_total(self):
		nome = self.publicar()["name"]
		frappe.db.set_value("Emitente", self.emitente().name, "regime", "3")  # sem alíquota de ICMS na tabela do contador
		self.candidatar(nome)
		(x,) = self.como(self.empresa, contratacao.candidatos, nome)
		self.assertEqual((x["valor"], x["total"]), (PISO, None))

	def test_candidato_com_mais_eixos_so_fecha_se_a_empresa_subir_o_valor(self):
		nome = self.publicar()["name"]
		self.como(self.eu, cadastro_do_nucleo.salvar_veiculo, nome=self.eu.veiculo, eixos=4)  # coluna de 3 eixos na tabela
		self.assertIsNone(self.candidatar(nome)["aviso"])
		nova = self.tabela_ficticia()
		nova.append("coeficientes", {"tipo_carga": "Carga Geral", "eixos": 4, "ccd": 6.0, "cc": 600.0})
		nova.save()
		resposta = self.candidatar(nome)
		self.assertRegex(resposta["aviso"], r"4 eixos.*R\$ 5\.280,00")
		(x,) = self.como(self.empresa, contratacao.candidatos, nome)
		self.assertEqual((x["piso"], x["abaixo_do_piso"]), (5280, True))
		with self.assertRaisesRegex(frappe.ValidationError, r"pelo menos R\$ 5\.280,00"):
			self.como(self.empresa, contratacao.escolher, resposta["name"])
		self.como(self.empresa, carga.mudar_valor, nome, 5280)
		self.assertEqual(self.como(self.empresa, contratacao.escolher, resposta["name"])["valor"], 5280)

	def test_valor_que_baixou_pede_candidatura_nova_e_quem_retirou_nao_e_escolhido(self):
		nome = self.publicar(valor=5000)["name"]
		minha = self.candidatar(nome, valor=5000)["name"]
		self.como(self.empresa, carga.mudar_valor, nome, PISO)
		with self.assertRaisesRegex(frappe.ValidationError, "se candidatar de novo"):
			self.como(self.empresa, contratacao.escolher, minha)
		self.assertEqual(self.candidatar(nome)["name"], minha)  # a mesma, com o valor de agora
		self.como(self.eu, contratacao.retirar, minha)
		self.assertEqual(self.como(self.empresa, contratacao.candidatos, nome), [])
		with self.assertRaisesRegex(frappe.ValidationError, "não está mais aberta"):
			self.como(self.empresa, contratacao.escolher, minha)

	def test_duas_escolhas_ao_mesmo_tempo_so_uma_vale(self):
		nome, outro = self.publicar()["name"], self.outro_tac()
		escolhas = [{"candidatura": self.candidatar(nome)["name"]}, {"candidatura": self.candidatar(nome, outro)["name"]}]
		respostas = self.ao_mesmo_tempo([(self.empresa, "escolher", e) for e in escolhas], [("Carga", nome)])
		self.assertEqual(sorted(r.status_code for r in respostas), [200, 417])
		self.assertEqual(frappe.db.count("Frete", {"carga": nome}), 1)
		self.assertEqual(sorted(frappe.get_all("Candidatura", {"carga": nome}, pluck="situacao")), ["Escolhida", "Recusada"])

	def test_carga_vencida_leva_a_candidatura_junto(self):
		nome = self.publicar()["name"]
		minha = self.candidatar(nome)["name"]
		with self.freeze_time(f"{add_days(getdate(), 2)} 12:00:00"):  # a janela da coleta acabou às 08:00
			with self.assertRaisesRegex(frappe.ValidationError, "janela da coleta já passou"):
				self.como(self.empresa, contratacao.escolher, minha)
			carga.vencer()
			contratacao.vencer()
		self.assertEqual(self.situacao("Candidatura", minha), "Vencida")


class TestConvite(ComContrato):
	def test_quem_tem_cnpj_com_letras_e_achado_pelo_documento(self):
		c = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		frappe.db.set_value("Emitente", self.emitente().name, "cnpj", "12ABC34501DE35")  # sem commit: o tearDown desfaz
		for digitado in ("12.ABC.345/01DE-35", "12abc34501de35"):
			with self.subTest(digitado):
				self.assertEqual((contratado.por_documento(digitado) or {}).get("caminhoneiro"), c)

	def test_o_perfil_so_diz_mei_pelo_regime_e_nunca_afirma_etc(self):
		c = frappe._dict(caminhoneiro=frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}))
		for regime, tipo in (("1", "Caminhoneiro com CNPJ"), ("4", "Autônomo inscrito como MEI")):
			with self.subTest(regime):
				frappe.db.set_value("Emitente", self.emitente().name, "regime", regime)
				self.assertEqual(contratado.perfil(c)["tipo"], tipo)

	def convidar(self, ator=None):
		nome = self.publicar(modalidade="Convite")["name"]
		return nome, self.como(self.empresa, contratacao.convidar, nome, (ator or self.eu).cpf)["name"]

	def test_o_convidado_ve_a_carga_e_aceita(self):
		nome, convite = self.convidar()
		self.assertEqual(self.avisos_por_email(self.eu), ["Você recebeu um convite"])
		self.assertEqual(self.no_mural(), [])
		self.assertEqual(self.como(self.eu, carga.ler, nome)["adiantamento"], 1800)
		(meu,) = self.como(self.eu, contratacao.meus)["fretes"]
		self.assertEqual((meu["name"], meu["situacao"], meu["lado"], meu["valor"]), (convite, "Convidado", "Contratado", PISO))
		with self.assertRaisesRegex(frappe.ValidationError, "Já há um convite aberto"):
			self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)
		frete = self.como(self.eu, contratacao.responder, convite, 1, valor=PISO)
		self.assertEqual((frete["name"], frete["situacao"], frete["modalidade"], frete["eixos"]), (convite, "Contratado", "Convite", 3))
		self.assertEqual(self.situacao("Carga", nome), "Contratada")
		self.assertEqual(self.avisos_por_email(self.empresa), ["Convite aceito", "Falta o CIOT e o Vale-Pedágio"])
		with self.assertRaisesRegex(frappe.ValidationError, "já foi respondido"):
			self.como(self.eu, contratacao.responder, convite, 0)

	def test_convite_recusado_vira_cancelado_sem_culpa_e_a_empresa_convida_outro(self):
		nome, convite = self.convidar()
		self.assertEqual(self.como(self.eu, contratacao.responder, convite, 0)["situacao"], "Cancelado")
		doc = frappe.get_doc("Frete", convite)
		self.assertEqual((doc.motivo_do_cancelamento, doc.culpa), ("Convite recusado ou vencido", "Ninguém"))
		self.assertEqual(self.avisos_por_email(self.empresa), ["Convite recusado"])
		self.assertEqual(self.situacao("Carga", nome), "Publicada")
		with self.assertRaises(frappe.PermissionError):  # recusou: a Carga de Convite não é mais dele
			self.como(self.eu, carga.ler, nome)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		outra = self.gestor()
		cnpj = frappe.db.get_value("Empresa", outra.empresa, "cnpj")
		self.assertEqual(self.como(self.empresa, contratacao.convidar, nome, cnpj)["contratado"]["tipo"], "Transportadora")

	def test_convite_vencido_vira_cancelado_sem_culpa(self):
		_nome, convite = self.convidar()
		contratacao.vencer()
		self.assertEqual(self.situacao("Frete", convite), "Convidado")  # ainda no prazo
		with self.freeze_time(add_to_date(now_datetime(), hours=24, minutes=1)):
			with self.assertRaisesRegex(frappe.ValidationError, "venceu"):
				self.como(self.eu, contratacao.responder, convite, 1, valor=PISO)
			contratacao.vencer()
			contratacao.vencer()  # o job seguinte não avisa de novo
		doc = frappe.get_doc("Frete", convite)
		self.assertEqual((doc.situacao, doc.motivo_do_cancelamento, doc.culpa), ("Cancelado", "Convite recusado ou vencido", "Ninguém"))
		self.assertEqual(self.avisos_por_email(self.empresa), ["Convite vencido"])

	def test_o_prazo_do_convite_nao_passa_da_janela_da_coleta(self):
		fim = add_to_date(now_datetime(), hours=3).replace(microsecond=0, second=0)
		paradas = self.paradas(janela_inicio=str(add_to_date(fim, hours=-4)), janela_fim=str(fim))
		nome = self.publicar(modalidade="Convite", paradas=paradas)["name"]
		self.assertEqual(self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)["convite_vence_em"], fim)

	def test_so_convida_quem_existe_e_pode_sem_dizer_o_motivo(self):
		nome = self.publicar(modalidade="Convite")["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "Não achamos"):
			self.como(self.empresa, contratacao.convidar, nome, "11144477735")
		frappe.db.delete("Validacao do Caminhoneiro", {"tipo": "CNH"})
		with self.assertRaises(frappe.ValidationError) as erro:
			self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)
		self.assertNotIn("CNH", str(erro.exception))
		with self.assertRaisesRegex(frappe.ValidationError, "não é de Convite"):
			self.como(self.empresa, contratacao.convidar, self.publicar()["name"], self.eu.cpf)


class TestVazamento(ComContrato):
	"""Duas Empresas que publicam, uma Transportadora e dois Caminhoneiros: cada um só alcança o que é dele."""

	def test_ninguem_le_nem_responde_o_que_nao_e_seu(self):
		outro = self.outro_tac()
		transportadora, terceira = self.gestor(), self.gestor()
		com_candidatos, do_convite, dela = self.publicar()["name"], self.publicar(modalidade="Convite")["name"], self.imediato()
		minha = self.como(self.eu, contratacao.candidatar, com_candidatos, valor=PISO)["name"]
		dele = self.como(outro, contratacao.candidatar, com_candidatos, valor=PISO)["name"]
		convite = self.como(self.empresa, contratacao.convidar, do_convite, self.eu.cpf)["name"]
		da_frota = self.aceitar(dela, transportadora)["name"]

		ve = [
			("Frete", self.eu, {convite}), ("Frete", outro, set()), ("Frete", transportadora, {da_frota}), ("Frete", terceira, set()),
			("Frete", self.empresa, {convite, da_frota}), ("Candidatura", self.eu, {minha}), ("Candidatura", outro, {dele}),
			("Candidatura", transportadora, set()), ("Candidatura", terceira, set()), ("Candidatura", self.empresa, {minha, dele}),
		]  # fmt: skip
		todos = {"Frete": {convite, da_frota}, "Candidatura": {minha, dele}}
		for doctype, ator, nomes in ve:
			with self.subTest(doctype=doctype, ve=len(nomes)):
				lista = self.pela_api(ator, f"/api/resource/{doctype}?limit=100").json["data"]
				self.assertEqual({r["name"] for r in lista}, nomes)
				for nome in todos[doctype]:
					status = self.pela_api(ator, f"/api/resource/{doctype}/{nome}").status_code
					self.assertEqual(status, 200 if nome in nomes else 403)
		# A Carga de Convite é da Empresa e do convidado; a contratada, dos dois lados do Frete.
		for ator, le in ((self.eu, {do_convite}), (outro, set()), (transportadora, {dela}), (terceira, set())):
			for nome in (do_convite, dela):
				status = self.pela_api(ator, f"/api/resource/Carga/{nome}").status_code
				self.assertEqual(status, 200 if nome in le else 403)
		paradas = "/api/resource/Parada%20da%20Carga?parent=Carga&limit=100&fields=" + '["parent"]'
		self.assertNotIn(do_convite, {r["parent"] for r in self.pela_api(outro, paradas).json["data"]})

		negadas = [
			(terceira, contratacao.candidatos, (com_candidatos,)), (self.eu, contratacao.candidatos, (com_candidatos,)),
			(terceira, contratacao.escolher, (minha,)), (self.eu, contratacao.escolher, (minha,)),
			(terceira, contratacao.convidar, (do_convite, outro.cpf)), (outro, contratacao.retirar, (minha,)),
			(self.empresa, contratacao.retirar, (minha,)), (outro, contratacao.responder, (convite, 1)),
			(self.empresa, contratacao.responder, (convite, 1)), (outro, contratacao.condicoes, (do_convite,)),
		]  # fmt: skip
		for ator, acao, args in negadas:
			with self.subTest(acao.__name__), self.assertRaises(frappe.PermissionError):
				self.como(ator, acao, *args)
		self.assertEqual(self.como(outro, contratacao.da_carga, do_convite), [])
		self.assertEqual(self.como(outro, contratacao.meus)["fretes"], [])
		with self.assertRaisesRegex(frappe.ValidationError, "não está mais disponível"):  # nem pelo caminho do aceite
			self.aceitar(do_convite, outro)

	def test_o_cpf_de_quem_dirige_nao_sai_pela_api_generica(self):
		frete = self.aceitar(self.imediato())["name"]
		self.assertEqual(frappe.db.get_value("Frete", frete, "condutor_cpf"), self.eu.cpf)
		for ator in (self.empresa, self.eu):
			self.assertNotIn(self.eu.cpf, self.pela_api(ator, f"/api/resource/Frete/{frete}").get_data(as_text=True))
			lista = self.pela_api(ator, '/api/resource/Frete?fields=["name","condutor_cpf"]')
			self.assertNotIn(self.eu.cpf, lista.get_data(as_text=True))
		self.assertNotIn(self.eu.cpf, frappe.as_json(self.como(self.empresa, contratacao.da_carga, frappe.db.get_value("Frete", frete, "carga"))))

	def test_antes_do_aceite_quem_convida_ve_so_o_primeiro_nome_e_a_inicial(self):
		nome = self.publicar(modalidade="Convite")["name"]
		convite = self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)
		so_isto = {"nome": "ZE E", "tipo": None, "documento": None, "rntrc": None, "seguro": None, "reputacao": None}
		self.assertEqual(convite["contratado"], so_isto)
		self.assertEqual(self.como(self.empresa, contratacao.meus)["fretes"][0]["contratado"], so_isto)
		m = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}, ["name", "pessoa"], as_dict=True)
		campos = '["name","caminhoneiro","caminhoneiro.nome","caminhoneiro.cpf","caminhoneiro.pessoa"]'
		for url in (
			f"/api/resource/Frete/{convite['name']}", f"/api/resource/Frete/{convite['name']}?expand_links=true",
			f"/api/v2/document/Frete/{convite['name']}", "/api/resource/Frete?expand=[\"caminhoneiro\"]",
			f"/api/resource/Frete?fields={campos}", f"/api/v2/document/Frete?fields={campos}",
			f"/api/resource/Caminhoneiro/{m.name}", f"/api/resource/Pessoa/{m.pessoa}", "/api/resource/Caminhoneiro",
			f"/api/method/frappe.desk.search.get_link_title?doctype=Caminhoneiro&docname={m.name}",
			"/api/method/frappe.desk.search.search_link?doctype=Caminhoneiro&txt=ZE",
			f"/api/method/frappe.client.get_value?doctype=Caminhoneiro&filters={m.name}&fieldname=nome",
			f"/api/method/frappe.desk.form.load.getdoc?doctype=Frete&name={convite['name']}",
		):  # fmt: skip
			with self.subTest(url):
				texto = self.pela_api(self.empresa, url).get_data(as_text=True)
				for dado in ("ESTRADA", self.eu.cpf, self.cnpj(), self.eu.email):
					self.assertNotIn(dado, texto)

		self.como(self.eu, contratacao.responder, convite["name"], 0)
		self.assertEqual(self.como(self.empresa, contratacao.da_carga, nome)[0]["contratado"], so_isto)  # recusou: segue assim
		outro = self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)["name"]
		self.como(self.eu, contratacao.responder, outro, 1, valor=PISO)
		fechado = self.como(self.empresa, contratacao.da_carga, nome)[0]["contratado"]
		self.assertEqual((fechado["nome"], fechado["documento"]), ("ZE DA ESTRADA", self.cnpj()))

	def test_o_convidado_nao_aceita_sem_dizer_o_valor_que_viu(self):
		nome = self.publicar(modalidade="Convite")["name"]
		convite = self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)["name"]
		with self.assertRaisesRegex(frappe.ValidationError, r"agora é R\$ 4\.400,00"):
			self.como(self.eu, contratacao.responder, convite, 1)

	def test_ninguem_grava_pela_api_generica(self):
		frete = self.aceitar(self.imediato())["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for ator in (self.eu, self.empresa):
			url = urljoin(get_url(), f"/api/resource/Frete/{frete}")
			resposta = make_request(ator.cliente.put, (url,), {"json": {"valor": 1}, "headers": {"X-Forwarded-For": ator.ip}})
			self.assertEqual(resposta.status_code, 403)
		self.assertEqual(frappe.db.get_value("Frete", frete, "valor"), PISO)

	def test_so_o_que_nasce_do_frete_se_grava_sem_a_permissao_de_quem_esta_logado(self):
		caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})})
		for doctype, nome, campo in (("Caminhoneiro", caminhoneiro, "nome"), ("Empresa", self.empresa.empresa, "razao_social")):
			doc = frappe.get_doc(doctype, nome)
			antes = doc.get(campo)
			doc.set(campo, "OUTRO NOME")
			with self.assertRaises(frappe.PermissionError):
				contratacao._gravar(doc)
			self.assertEqual(frappe.db.get_value(doctype, nome, campo), antes)

	def test_com_o_frete_desligado_nada_responde(self):
		nome = self.imediato()
		self.aceitar(nome)
		self.configurar(frete_ligado=0)
		for ator in (self.eu, self.empresa):
			for doctype in ("Frete", "Candidatura"):
				self.assertEqual(self.pela_api(ator, f"/api/resource/{doctype}").json["data"], [])
			with self.assertRaisesRegex(frappe.PermissionError, "ainda não está aberto"):
				self.como(ator, contratacao.meus)
