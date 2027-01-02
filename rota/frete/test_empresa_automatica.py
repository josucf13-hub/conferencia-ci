"""A Empresa de teste que responde sozinha: o job de verdade, as ações do app dos dois lados e o MariaDB de verdade."""

from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, flt, now_datetime

from rota.frete import cancelamento, carga, contratacao, empresa_automatica as robo, empresa_de_teste, ocorrencia, pagamento, ponto, viagem
from rota.frete.test_pagamento import ComPagamento
from rota.frete.test_ponto import GOIANIA, SAO_PAULO, VERSAO, ceps_gz
from rota.frete.test_volta_vazia import CONTEINER
from rota.nucleo import adaptadores, empresa
from rota.nucleo.documentos import cnpj_valido, cpf_valido

ARAGUARI = {"latitude": -18.6475, "longitude": -48.1933, "precisao": 12, "simulada": False}


class ComEmpresaDeTeste(ComPagamento):
	def setUp(self):
		with patch("rota.frete.test_publicar_carga.FICTICIA", CONTEINER):
			super().setUp()
		self.apagar_as_de_teste()
		self.chave = patch.dict(frappe.conf, {empresa_de_teste.CHAVE: 1})
		self.chave.start()
		self.addCleanup(self.chave.stop)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		super().tearDown()
		self.apagar_as_de_teste()

	def apagar_as_de_teste(self):
		"""Com uma delas no banco a passagem à Produção trava, e os outros módulos testam essa passagem."""
		empresas = frappe.get_all("Empresa", {"cnpj": ["in", list(empresa_de_teste.EMPRESAS)]}, ["name", "emitente"])
		frappe.db.delete("Carga", {"empresa": ["in", [e.name for e in empresas] or [""]]})
		for e in empresas:
			frappe.db.delete("Membro da Empresa", {"empresa": e.name})
			frappe.db.delete("Empresa", {"name": e.name})
			frappe.db.delete("Emitente", {"name": e.emitente})
		for doctype in (empresa_de_teste.DOCTYPE, "Ponto do CEP"):
			frappe.db.delete(doctype)
		frappe.db.delete("Singles", {"doctype": "Fonte dos Pontos"})
		frappe.db.delete("Error Log", {"method": ["like", "Empresa de teste%"]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def andar(self, *situacoes):
		"""Uma volta do job, só com estas situações, sem erro nenhum."""
		frappe.set_user("Administrator")
		gente, todas = frappe.get_all("Caminhoneiro", {"cpf": ["in", self.cpfs]}, pluck="name"), robo._faltam
		so = lambda: [x for x in todas() if x[1] in gente and x[3] in (situacoes or self.situacoes)]  # noqa: E731  # sobra gente de outros testes no banco
		with patch.object(robo, "_faltam", so):
			robo.andar()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(frappe.get_all("Error Log", {"method": ["like", "Empresa de teste%"]}, pluck="error"), [])

	def andar_depois(self, minutos=15):
		with self.freeze_time(add_to_date(now_datetime(), minutes=minutos)):
			self.andar()

	def minha(self, situacao, ator=None):
		"""A Carga que o job publicou para esta pessoa nesta situação."""
		self.situacoes, self.cpfs = (situacao,), [self.eu.cpf, *([ator.cpf] if ator else [])]
		self.andar()
		para = frappe.db.get_value("Caminhoneiro", {"cpf": (ator or self.eu).cpf})
		return frappe.db.get_value(empresa_de_teste.DOCTYPE, {"para": para, "situacao": situacao, "estado": "Aberta"}, "carga")

	def fechado(self, situacao):
		"""O Frete fechado no toque, com o que a Empresa de teste manda depois."""
		nome = self.minha(situacao)
		frete = self.aceitar(nome, valor=frappe.db.get_value("Carga", nome, "valor"))["name"]
		self.andar()
		return self.ver(frete)

	def na_coleta(self, situacao):
		return self.enviar(self.fechado(situacao))

	def na_estrada(self, v):
		v = self.enviar(v, tipo="Saída")
		lima, self.empresa = self.empresa, frappe._dict(empresa=self.do_frete_agora(v, "contratante"))
		try:
			return self.seguir(self.autorizar(v, destino_cod_mun="3103504", percurso=""))
		finally:
			self.empresa = lima

	def entregue_em_araguari(self, v):
		v = self.canhoto(self.enviar(v, 1, posicao=ARAGUARI), posicao=ARAGUARI)
		v = self.enviar(v, 1, "Saída", posicao=ARAGUARI)
		self.encerrar(frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")}))  # a placa fica livre para a próxima
		return v

	def do_frete_agora(self, v, campo="situacao"):
		return frappe.db.get_value("Frete", v["frete"], campo)


class TestSoPara(ComEmpresaDeTeste):
	def test_uma_pessoa_nao_ve_nem_fecha_a_carga_da_outra_pelo_nome(self):
		outro = self.outro_tac()
		dela = self.minha(robo.TUDO_CERTO)
		do_outro = self.minha(robo.TUDO_CERTO, outro)
		convite = self.minha(robo.CONVITE)
		valor = frappe.db.get_value("Carga", dela, "valor")
		self.assertIn(dela, self.nomes_no_mural())
		self.assertNotIn(do_outro, self.nomes_no_mural())
		self.assertEqual(self.como(self.eu, carga.ler, dela)["teste"]["situacao"], robo.TUDO_CERTO)
		for quem in (outro, self.empresa):
			with self.subTest(quem.cpf):
				self.assertNotIn(dela, self.nomes_no_mural(quem))
				with self.assertRaises(frappe.PermissionError):
					self.como(quem, carga.ler, dela)
				self.assertIn(self.pela_api(quem, f"/api/resource/Carga/{dela}").status_code, (403, 404))
		for tentar in (contratacao.candidatar, contratacao.aceitar):
			for nome in (dela, convite):
				with self.subTest(tentar.__name__, nome=nome), self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
					self.como(outro, tentar, nome, valor=valor)
				frappe.db.rollback()
		with robo._como(robo.PAGA), self.assertRaisesRegex(frappe.ValidationError, "."):  # nem a própria Empresa chama outra pessoa
			contratacao.convidar(convite, outro.cpf)
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("Frete", {"carga": ["in", (dela, convite)], "contratado_em": ["is", "set"]}))

	def test_a_api_nao_aceita_nem_devolve_de_quem_e_a_carga(self):
		dela = self.minha(robo.TUDO_CERTO)
		para = frappe.db.get_value("Carga", dela, "so_para")
		self.assertTrue(para)
		for resposta in (self.pela_api(self.eu, f"/api/resource/Carga/{dela}").get_data(as_text=True), frappe.as_json(self.como(self.eu, carga.ler, dela)), frappe.as_json(self.no_mural())):
			self.assertNotIn("so_para", resposta)
		comum = self.publicar()["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertFalse(frappe.db.get_value("Carga", comum, "so_para"))
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Carga", comum)
		doc.so_para = para
		with self.assertRaisesRegex(frappe.ValidationError, "Só a Empresa de teste"):
			doc.save()
		frappe.db.rollback()

	def test_sem_a_chave_o_mural_e_o_de_sempre_e_nada_nasce(self):
		comum = self.publicar()["name"]
		self.chave.stop()
		try:
			antes = self.contagem()
			frappe.set_user("Administrator")
			robo.andar()
			self.assertEqual(self.contagem(), antes)
			self.assertIn(comum, self.nomes_no_mural())
			self.assertIn(comum, self.nomes_no_mural(self.empresa))
			self.assertIsNone(self.como(self.eu, carga.ler, comum)["teste"])
		finally:
			self.chave.start()

	def contagem(self):
		tabelas = frappe.db.sql("select table_name from information_schema.tables where table_schema = database() and table_type = 'BASE TABLE'", pluck=True)
		return {t: frappe.db.sql(f"select count(*) from `{t}`")[0][0] for t in tabelas}  # nosemgrep: frappe-sql-format-injection  # nomes do próprio banco


class TestProducao(ComEmpresaDeTeste):
	contagem = TestSoPara.contagem

	def test_em_producao_com_a_chave_a_forca_o_job_nao_muda_nenhuma_tabela(self):
		self.minha(robo.TUDO_CERTO)
		antes = self.contagem()
		with patch.object(adaptadores, "ambiente", return_value="Produção"):
			self.andar()
			robo._preparar(robo.PAGA)
			robo._publicar(("x", "x", "caminhoneiro", robo.TUDO_CERTO))
			robo._andar(frappe.db.get_value(empresa_de_teste.DOCTYPE, {}, "name"))
			self.assertEqual(empresa_de_teste.selos(["CARGA-1"]), {})
		self.assertEqual(self.contagem(), antes)

	def test_a_passagem_a_producao_e_recusada_com_a_chave_ou_com_a_empresa_no_banco(self):
		from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import bloqueios

		def trava():
			config = frappe.get_doc("Configuracao do Emissor")
			config.frete_ligado = 0  # mesmo com o Frete desligado
			return [b["item"] for b in bloqueios(config, "Produção") if "Empresa de teste" in b["item"]]

		self.assertEqual(len(trava()), 1)
		with patch.dict(frappe.conf, {empresa_de_teste.CHAVE: 0}):
			self.assertEqual(trava(), [])
		self.minha(robo.TUDO_CERTO)
		with patch.dict(frappe.conf, {empresa_de_teste.CHAVE: 0}):
			self.assertEqual(len(trava()), 1)


class TestSituacoes(ComEmpresaDeTeste):
	def test_a_agenda_deixa_fechar_todas_juntas(self):
		self.situacoes, self.cpfs = tuple(robo.SITUACOES), [self.eu.cpf]
		self.andar()
		para = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		imediatas = [c for c in frappe.get_all("Carga", {"so_para": para}, ["name", "valor", "modalidade"], order_by="coleta_inicio asc") if c.modalidade == "Aceite imediato"]
		self.assertEqual(len(imediatas), 11)
		for c in imediatas:
			self.aceitar(c.name, valor=c.valor)

	def test_os_documentos_ficticios_tem_o_digito_certo_e_cada_pessoa_recebe_uma_de_cada(self):
		self.assertTrue(all(cnpj_valido(c) for c in empresa_de_teste.EMPRESAS) and all(cpf_valido(c) for c in robo.CPFS.values()))
		self.cpfs = [self.eu.cpf]
		self.andar(*robo.SITUACOES)
		self.andar(*robo.SITUACOES)
		para = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		minhas = frappe.get_all(empresa_de_teste.DOCTYPE, {"para": para}, pluck="situacao")
		self.assertEqual(sorted(minhas), sorted(robo.SITUACOES))  # e a segunda volta não repete nenhuma
		emitentes = frappe.get_all("Empresa", {"cnpj": ["in", list(empresa_de_teste.EMPRESAS)]}, pluck="emitente")
		self.assertFalse(frappe.db.exists("Assinatura", {"emitente": ["in", emitentes]}))  # sem plano não há teste que acabe e a faça parar
		self.assertEqual(frappe.db.count("E-mail Simulado", {"destino": ["in", ["", "None"]]}), 0)

	def test_tudo_certo_da_candidatura_ao_recebi(self):
		nome = self.minha(robo.TUDO_CERTO)
		self.como(self.eu, contratacao.candidatar, nome, valor=frappe.db.get_value("Carga", nome, "valor"))
		self.andar()  # escolhe
		self.andar()  # CIOT e Vale-Pedágio
		v = self.ver(frappe.db.get_value("Frete", {"carga": nome}))
		self.assertEqual((v["faltam"], v["teste"]["situacao"]), ([], robo.TUDO_CERTO))
		v = self.entregue_em_araguari(self.na_estrada(self.enviar(v)))
		self.andar()
		self.assertEqual(frappe.db.count(empresa_de_teste.DOCTYPE, {"carga": nome, "estado": "Entregue"}), 1)
		self.andar()
		self.assertNotEqual(self.minha(robo.TUDO_CERTO), nome)  # a próxima já está no Mural
		for parcela in (pagamento.ADIANTAMENTO, pagamento.FINAL):
			self.marcar(v, parcela)
		self.andar()
		self.assertEqual(frappe.db.get_value(empresa_de_teste.DOCTYPE, {"carga": nome}, "estado"), "Fechada")

	def test_cancela_com_o_caminhao_vazio_e_paga_a_ida_e_a_volta(self):
		v = self.fechado(robo.VAZIO)
		self.como(self.eu, viagem.sair, v["name"], **self.de_brasilia())
		self.andar()
		self.assertEqual(self.do_frete_agora(v), "Cancelado")
		ponto.carregar(ceps_gz(self, GOIANIA, SAO_PAULO), *VERSAO)
		self.assertTrue(self.como(self.eu, cancelamento.abrir, v["frete"])["cancelamento"]["conta"]["falta_a_cidade"])
		conta = self.como(self.eu, cancelamento.dizer_onde, v["frete"], "Goiânia", "GO")["cancelamento"]["conta"]
		self.assertEqual((conta["estado"], conta["vazio"]), ("Feita", True))
		self.assertGreater(conta["valor_devido"], 0)

	def de_brasilia(self):
		return {"posicao": {"latitude": -15.79, "longitude": -47.88, "precisao": 12, "simulada": False}}

	def test_cancela_com_a_carga_na_estrada(self):
		v = self.na_estrada(self.na_coleta(robo.NA_ESTRADA))
		self.andar()
		self.assertIn(self.do_frete_agora(v), ("Cancelado", "Cancelamento pendente"))

	def test_as_24_horas_a_estadia_e_a_capacidade_saem_da_chegada_que_recuou(self):
		v = self.na_coleta(robo.SEM_CARREGAR)
		self.andar()
		self.assertEqual(self.como(self.eu, cancelamento.abrir, v["frete"])["motivos"], {cancelamento.SEM_CARREGAR: "Ninguém"})
		frappe.db.set_value("Veiculo", {"caminhoneiro": frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})}, "cap_kg", 30000)
		for situacao in (robo.ESTADIA, robo.CAPACIDADE):
			with self.subTest(situacao):
				v = self.na_coleta(situacao)
				self.andar()
				self.andar()  # não recua outra vez
				self.enviar(v, tipo="Saída")
				horas, capacidade = frappe.db.get_value("Estadia", {"viagem": v["name"]}, ["horas", "contestacao_da_capacidade"])
				self.assertEqual(round(flt(horas)), 9)
				self.assertEqual(bool(capacidade), situacao == robo.CAPACIDADE)

	def test_no_atraso_a_empresa_manda_o_comprovante_e_a_que_nao_paga_vai_a_equipe(self):
		for situacao, vira in ((robo.ATRASADO, "Com a Empresa"), (robo.CALOTE, "Aberta")):
			with self.subTest(situacao):
				v = self.entregue_em_araguari(self.na_estrada(self.na_coleta(situacao)))
				self.andar()
				self.marcar(v, recebi=0)
				self.andar()
				self.andar_depois()
				with self.freeze_time(add_to_date(now_datetime(), minutes=20)):
					frappe.set_user("Administrator")
					pagamento.levar_a_equipe()
				c = self.contestacao(v)
				self.assertEqual((c.situacao, bool(c.comprovante)), (vira, situacao == robo.ATRASADO))

	def test_o_vale_pedagio_que_falta_so_chega_depois_do_cheguei(self):
		v = self.fechado(robo.SEM_DOCUMENTO)
		self.assertEqual(v["faltam"], ["Vale-Pedágio"])
		v = self.enviar(v)
		self.andar()
		self.assertEqual(self.ver(v["frete"])["faltam"], ["Vale-Pedágio"])
		self.andar_depois()
		self.assertEqual(self.ver(v["frete"])["faltam"], [])

	def test_o_conteiner_paga_a_volta_e_a_que_escolhe_outro_tira_a_carga(self):
		nome = self.minha(robo.CONTEINER)
		self.assertGreater(frappe.db.get_value("Carga", nome, "piso_da_volta"), 0)
		nome = self.minha(robo.OUTRO)
		self.como(self.eu, contratacao.candidatar, nome, valor=frappe.db.get_value("Carga", nome, "valor"))
		self.andar()
		self.assertEqual(frappe.db.get_value("Carga", nome, "situacao"), "Cancelada")
		self.andar()
		self.assertNotEqual(self.minha(robo.OUTRO), nome)

	def test_o_convite_recusado_da_lugar_a_outro(self):
		nome = self.minha(robo.CONVITE)
		self.andar()
		frete = frappe.db.get_value("Frete", {"carga": nome, "situacao": "Convidado"})
		self.assertTrue(frete)
		self.como(self.eu, contratacao.responder, frete, 0)
		self.andar()
		self.andar()
		self.assertEqual(frappe.db.get_value("Carga", nome, "situacao"), "Cancelada")
		self.assertNotEqual(self.minha(robo.CONVITE), nome)

	def test_o_convite_de_teste_nao_segura_quem_vira_empresa_e_para_de_vir_para_o_cadastro_antigo(self):
		nome = self.minha(robo.CONVITE)
		self.andar()
		self.assertTrue(frappe.db.exists("Frete", {"carga": nome, "situacao": "Convidado"}))
		self.assertTrue(self.como(self.eu, empresa.criar)["empresa"]["name"])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		frappe.db.set_value("Frete", {"carga": nome}, "situacao", "Cancelado")
		self.limpar_emails()
		self.andar()
		self.andar()
		self.assertFalse(frappe.db.exists(empresa_de_teste.DOCTYPE, {"situacao": robo.CONVITE, "estado": "Aberta", "para": frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})}))

	def test_na_ocorrencia_a_empresa_responde_e_encerra(self):
		v = self.na_coleta(robo.ESTADIA)
		self.como(self.eu, ocorrencia.abrir, v["name"], tipo="Atraso", descricao="Fila na portaria", id_local=frappe.generate_hash())
		self.andar()
		self.assertEqual(frappe.db.get_value("Ocorrencia", {"frete": v["frete"]}, "situacao"), "Aberta")
		self.andar_depois()
		self.assertEqual(frappe.db.get_value("Ocorrencia", {"frete": v["frete"]}, "situacao"), "Encerrada")

	def test_a_surpresa_nao_diz_o_que_sorteou(self):
		with patch.object(robo.random, "choice", return_value=robo.VAZIO):
			nome = self.minha(robo.SURPRESA)
		self.assertEqual(frappe.db.get_value(empresa_de_teste.DOCTYPE, {"carga": nome}, "surpresa"), robo.VAZIO)
		self.assertNotIn(robo.VAZIO, frappe.as_json(self.como(self.eu, carga.ler, nome)))
