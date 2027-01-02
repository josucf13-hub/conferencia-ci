"""O fim do prazo de guarda e a exclusão de conta no Frete (#124), pelas ações do app, pelo Desk e pelo job diário.

MariaDB de verdade e os simuladores de sempre. O relógio é o freeze_time; nada espera de verdade.
"""

import base64
from pathlib import Path
from unittest.mock import patch

import frappe
import pymysql
from frappe.core.doctype.file.utils import get_content_hash
from frappe.utils import add_days, add_years, get_datetime, getdate

from rota.emissor import acoes
from rota.frete import contratacao, fiscalizacao, guarda, localizacao, ocorrencia, pagamento, viagem
from rota.frete.test_carga_recusada import CASO, NO_MESMO_MUNICIPIO, ComRecusa
from rota.frete.test_complementar import ComComplementar
from rota.frete.test_externo import ComExterno
from rota.frete.test_localizacao import ComTrajeto
from rota.frete.test_moderacao import ComModeracao
from rota.frete.test_pagamento import ComPagamento
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import COLETA, ENTREGA, onde_aparece
from rota.nucleo import auditoria, cadastro, conta

LIGADOS = ("Viagem", "Pagamento do Frete", "Registro da Parada", "Convite do Recebedor", "Ponto do Trajeto", "Consulta de Posicao")


class ComGuarda(ComModeracao, ComPagamento, ComTrajeto):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.set_value("Frete", {"processo_em_andamento": 1}, "processo_em_andamento", 0)
		super().tearDown()

	def recebido(self):
		"""O Frete entregue e pago, com pontos do trajeto e as versões que as mudanças deixam."""
		v = self.carregar(self.contratado())
		self.mandar(v, self.ponto(COLETA))
		v = self.canhoto(self.enviar(self.seguir(self.autorizar(v)), 1, posicao=ENTREGA))
		v = self.enviar(v, 1, "Saída", posicao=ENTREGA)
		self.marcar(v)
		self.marcar(v, pagamento.ADIANTAMENTO)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return v

	def no_fim(self, v, dias=0):
		"""O relógio 5 anos depois da conclusão, mais `dias`."""
		fim = getdate(frappe.db.get_value("Frete", v["frete"], "concluido_em"))
		return self.freeze_time(f"{add_days(add_years(fim, 5), dias)} 03:00:00")

	def eventos(self, v):
		"""Quantos eventos deste Frete e da Viagem há na trilha, e quantos ainda têm os dados da pessoa."""
		linhas = frappe.db.sql(
			"""select e.dados, d.name from `tabEvento de Auditoria` e left join `tabDados do Evento` d on d.name = e.dados
			where e.referencia_nome in %s and e.acao not like 'Dados apagados%%'""",
			((v["frete"], v["name"]),),
		)
		return len(linhas), sum(bool(com_dados) for _nome, com_dados in linhas)

	def processo(self, v, valor):
		"""A equipe, no formulário do Desk."""
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Frete", v["frete"])
		doc.processo_em_andamento = valor
		doc.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def convite(self, v):
		return frappe.get_doc({
			"doctype": "Convite do Recebedor", "viagem": v["name"], "parada": v["paradas"][1]["parada"], "nfe_chave": "0" * 44, "documento": "11222333000181",
		}).insert(ignore_permissions=True).name  # fmt: skip

	def excluir(self, ator=None):
		with patch.object(conta, "_pendencias", return_value=[]):  # o MDF-e aberto e o prazo do CT-e são do Emissor
			self.como(ator or self.eu, conta.excluir)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def existe(self, v):
		return bool(frappe.db.exists("Frete", v["frete"]))


class TestFimDoPrazo(ComGuarda):
	def test_apagar_os_dados_vencidos_nao_muda_o_resultado_da_conferencia_da_trilha(self):
		v = self.recebido()
		antes, (quantos, com_dados) = auditoria.verificar_cadeia(), self.eventos(v)
		self.assertEqual(antes, [])
		self.assertGreater(quantos, 3)
		self.assertEqual(com_dados, quantos)
		with self.no_fim(v):
			guarda.diario()
			self.assertEqual(self.eventos(v), (quantos, quantos))
		with self.no_fim(v, 1):
			guarda.diario()
			self.assertEqual(self.eventos(v), (quantos, 0))  # o evento fica; quem, o aparelho e o que mudou saem
			self.assertEqual(auditoria.verificar_cadeia(), antes)

	def test_o_frete_sai_inteiro_5_anos_depois_de_concluido_e_a_nota_fica(self):
		v = self.recebido()
		nota = frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		carga = frappe.db.get_value("Frete", v["frete"], "carga")
		fotos = frappe.get_all("File", {"attached_to_doctype": "Registro da Parada"}, pluck="name")
		self.assertTrue(nota and fotos)
		with self.no_fim(v):
			guarda.diario()
			self.assertTrue(self.existe(v))
		with self.no_fim(v, 1):
			guarda.diario()
		self.assertFalse(self.existe(v))
		for doctype in LIGADOS:
			campo = "viagem" if frappe.get_meta(doctype).has_field("viagem") else "frete"
			self.assertEqual(frappe.db.count(doctype, {campo: v["name" if campo == "viagem" else "frete"]}), 0, doctype)
		self.assertEqual(frappe.db.count("File", {"name": ["in", fotos]}), 0)
		self.assertEqual(frappe.db.count("Version", {"docname": ["in", [v["frete"], v["name"]]]}), 0)
		self.assertEqual(frappe.db.count("Deleted Document", {"deleted_name": ["in", [v["frete"], v["name"]]]}), 0)
		self.assertTrue(frappe.db.exists("Nota", nota))
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "Dados apagados no fim do prazo", "referencia_nome": v["frete"]}))
		# A Carga sai quando nenhum Frete precisa mais dela, contando da última mudança nela.
		with self.no_fim(v, 400):
			frappe.db.set_value("Carga", carga, {"modified": "2020-01-01", "situacao": "Contratada"}, update_modified=False)
			guarda.diario()
		self.assertFalse(frappe.db.exists("Carga", carga))

	def test_o_email_de_quem_recebe_sai_30_dias_depois_do_frete(self):
		v = self.recebido()
		convite = frappe.db.get_value("Convite do Recebedor", {"viagem": v["name"]}) or self.convite(v)
		frappe.db.set_value("Convite do Recebedor", convite, {"email": "doca@exemplo.test", "codigo": "hash-ficticio"})
		fim = getdate(frappe.db.get_value("Frete", v["frete"], "concluido_em"))
		for dias, email in ((30, "doca@exemplo.test"), (31, None)):
			with self.freeze_time(f"{add_days(fim, dias)} 03:00:00"):
				guarda.diario()
			self.assertEqual(frappe.db.get_value("Convite do Recebedor", convite, "email"), email)
		self.assertIsNone(frappe.db.get_value("Convite do Recebedor", convite, "codigo"))

	def test_o_frete_que_nao_acabou_nao_tem_prazo(self):
		v = self.contratado()
		with self.freeze_time(f"{add_years(getdate(), 9)} 03:00:00"):
			guarda.diario()
			quantos, com_dados = self.eventos(v)
			self.assertTrue(self.existe(v))
			self.assertTrue(quantos)
			self.assertEqual(com_dados, quantos)

	def test_o_fim_de_um_frete_conta_a_ocorrencia_do_repasse_sem_ler_as_dos_outros(self):
		pai, filho = frappe.generate_hash(length=10), frappe.generate_hash(length=10)
		for nome, do_pai in ((pai, None), (filho, pai)):
			frappe.db.sql("""insert into `tabFrete` (name, creation, modified, situacao, concluido_em, frete_pai)
				values (%s, '2026-01-01', '2026-01-01', 'Concluído', '2026-01-02', %s)""", (nome, do_pai))  # fmt: skip
		frappe.db.sql("""insert into `tabOcorrencia` (name, creation, modified, frete, encerrada_em)
			select concat('outra-', seq), now(), now(), concat('outro-', seq), now() from seq_1_to_3000""")
		# Os dois na mesma consulta, como na conta diária: um a um, o banco acharia o caminho curto sozinho.
		fins = lambda: [str(getdate(x)) for x in frappe.db.sql(f"select {guarda.ACABOU_EM} from `tabFrete` f where f.name in %s order by f.frete_pai", ((pai, filho),), pluck=True)]  # noqa: E731
		lidas = lambda: sum(int(n) for _nome, n in frappe.db.sql("show session status like 'Handler_read%%'"))  # noqa: E731
		antes = lidas()
		self.assertEqual(fins(), ["2026-01-02", "2026-01-02"])
		self.assertLess(lidas() - antes, 200)
		for dono, dia in ((pai, "2026-02-01"), (filho, "2026-03-01")):  # a de um empurra o prazo dos dois
			frappe.db.sql("insert into `tabOcorrencia` (name, creation, modified, frete, encerrada_em) values (%s, now(), now(), %s, %s)", (dono, dono, dia))
			self.assertEqual(fins(), [dia, dia])

	def test_a_conta_diaria_solta_a_trilha_a_cada_doctype(self):
		self.recebido()
		conf, meus, vistos = frappe.conf, guarda._doctypes(), [None]
		outra = pymysql.connect(
			host=conf.db_host or "127.0.0.1", port=int(conf.db_port or 3306), unix_socket=conf.db_socket, user=conf.db_user or conf.db_name, password=conf.db_password, database=conf.db_name,
		)  # fmt: skip

		def vigiar(original):
			def chamar(doctype, *resto, **mais):
				if doctype in meus and doctype != vistos[-1]:  # quem emite uma Nota agora grava na trilha sem esperar
					with outra.cursor() as c:
						c.execute("select name from `tabEvento de Auditoria` order by name desc limit 1 for update nowait")
					outra.rollback()
					vistos.append(doctype)
				return original(doctype, *resto, **mais)

			return chamar

		try:
			with patch.object(auditoria, "suspender", vigiar(auditoria.suspender)), patch.object(auditoria, "contar_da_conclusao", vigiar(auditoria.contar_da_conclusao)):
				guarda.diario()
		finally:
			outra.close()
		self.assertEqual(vistos[1:], meus)

	def test_sem_frete_vencido_nada_se_apaga_nem_o_que_tem_o_campo_em_branco(self):
		v = self.contratado()
		frappe.db.set_value("Viagem", v["name"], "frete", None)
		guarda.apagar([])
		self.assertTrue(self.existe(v))
		self.assertTrue(frappe.db.exists("Viagem", v["name"]))
		frappe.db.set_value("Viagem", v["name"], "frete", v["frete"])


class TestProcessoEmAndamento(ComGuarda):
	def test_suspende_tudo_e_ao_encerrar_o_que_venceu_sai(self):
		v = self.recebido()
		frappe.get_doc({"doctype": "Abertura do DACTE", "viagem": v["name"], "hora": get_datetime(), "pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})}).insert(ignore_permissions=True)
		self.como(self.empresa, localizacao.ver, v["name"])
		ips = lambda: frappe.db.sql("""select count(*) from `tabEvento de Auditoria` e join `tabDados do Evento` d on d.name = e.dados
			where e.referencia_nome = %s and d.sal_do_acesso is not null""", v["frete"])[0][0]  # noqa: E731  # fmt: skip
		self.processo(v, 1)
		com_ip, pontos, consultas = ips(), len(self.pontos(v)), frappe.db.count("Consulta de Posicao")
		self.assertTrue(com_ip and pontos)
		with self.no_fim(v, 30):
			for job in (guarda.diario, localizacao.apagar, fiscalizacao.apagar):
				job()
			self.assertTrue(self.existe(v))
			quantos, com_dados = self.eventos(v)
			self.assertEqual((com_dados, ips(), len(self.pontos(v))), (quantos, com_ip, pontos))
			self.assertEqual((frappe.db.count("Consulta de Posicao"), frappe.db.count("Abertura do DACTE", {"viagem": v["name"]})), (consultas, 1))
			self.processo(v, 0)
			for job in (guarda.diario, localizacao.apagar, fiscalizacao.apagar):
				job()
			self.assertFalse(self.existe(v))
			self.assertEqual((self.eventos(v)[1], len(self.pontos(v))), (0, 0))
			self.assertEqual(auditoria.verificar_cadeia(), [])

	def test_segura_tambem_o_convite_que_nunca_teve_viagem(self):
		convite = self.como(self.empresa, contratacao.convidar, self.publicar(modalidade="Convite")["name"], self.eu.cpf)["name"]
		self.como(self.eu, contratacao.responder, convite, 0)
		self.processo({"frete": convite}, 1)
		with self.freeze_time(f"{add_years(getdate(), 6)} 03:00:00"):
			guarda.diario()
			self.assertTrue(frappe.db.exists("Frete", convite))
			self.processo({"frete": convite}, 0)
			guarda.diario()
			self.assertTrue(frappe.db.exists("Frete", convite))  # desmarcar conta como mudança: mais 5 anos

	def test_a_equipe_so_marca_o_processo_e_a_marca_fica_na_trilha(self):
		v = self.contratado()
		self.processo(v, 1)
		self.processo(v, 0)
		acoes = frappe.get_all("Evento de Auditoria", {"referencia_nome": v["frete"], "acao": ["like", "Processo%"]}, pluck="acao", order_by="name asc")
		self.assertEqual(acoes, ["Processo em andamento marcado", "Processo em andamento encerrado"])
		doc = frappe.get_doc("Frete", v["frete"])
		doc.valor = 1
		with self.assertRaisesRegex(frappe.ValidationError, "só marca o processo"):
			doc.save()
		for ator in (self.eu, self.empresa):
			with self.assertRaises(frappe.PermissionError):
				self.como(ator, lambda: frappe.get_doc("Frete", v["frete"]).save())


class TestPendencias(ComGuarda):
	def faltam(self, ator=None):
		return " ".join(self.como(ator or self.eu, conta.antes_de_excluir)["pendencias"])

	def test_com_frete_aberto_ou_valor_pendente_o_app_diz_o_que_resolver(self):
		self.assertEqual(self.faltam(), "")
		v = self.contratado()
		self.assertIn("1 Frete em aberto", self.faltam())
		self.recusa("cancele o Frete em Meus Fretes", self.eu, conta.excluir)
		v = self.ate_o_fim(v)
		self.assertNotIn("em aberto", self.faltam())
		self.assertIn("Falta resolver o pagamento de 1 Frete", self.faltam())
		self.marcar(v)
		self.assertIn("Falta resolver", self.faltam())  # o adiantamento também
		self.marcar(v, pagamento.ADIANTAMENTO)
		self.assertNotIn("Falta resolver", self.faltam())

	def test_a_contestacao_segura_ate_a_decisao_e_a_divida_confirmada_nao(self):
		v = self.nao_recebi()
		self.marcar(v, pagamento.ADIANTAMENTO)
		self.assertIn("Falta resolver", self.faltam())
		self.sem_resposta(v)
		self.assertIn("Falta resolver", self.faltam())
		self.decidir_pagamento(v)
		self.assertNotIn("Falta resolver", self.faltam())

	def decidir_pagamento(self, v):
		ComPagamento.decidir(self, v, "Dívida confirmada")


class TestExcluirConta(ComGuarda):
	def test_nome_cpf_e_email_somem_do_frete_e_o_frete_fica_com_o_codigo(self):
		v = self.recebido()
		pessoa = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}, ["pessoa as name", "nome"], as_dict=True)
		self.assertTrue(onde_aparece(self.eu.cpf, pessoa.nome))
		self.assertTrue(frappe.db.get_value("Pessoa", pessoa.name, "localizacao_texto"))
		self.excluir()
		self.assertEqual(onde_aparece(self.eu.cpf, self.eu.email, pessoa.nome), set())
		self.assertEqual(frappe.db.get_value("Viagem", v["name"], "condutor"), pessoa.name)
		self.assertEqual(frappe.db.get_value("Pessoa", pessoa.name, ["papel_ativo", "localizacao_texto"]), (None, None))
		self.assertEqual(self.pontos(v), [])
		self.assertTrue(self.registros(v))  # Cheguei, Liberado e o comprovante são a prova do outro lado

	def test_candidatura_sai_o_convite_se_encerra_e_o_dos_outros_fica(self):
		outro = self.outro_tac()
		com_candidatura = self.publicar(paradas=self.noutra_semana())["name"]
		dele = self.como(outro, contratacao.candidatar, com_candidatura, valor=PISO)["name"]
		self.como(self.eu, contratacao.candidatar, com_candidatura, valor=PISO)
		convite = self.como(self.empresa, contratacao.convidar, self.publicar(modalidade="Convite")["name"], self.eu.cpf)["name"]
		self.excluir()
		self.assertEqual(frappe.get_all("Candidatura", {"carga": com_candidatura}, pluck="name"), [dele])
		self.assertEqual(frappe.db.get_value("Frete", convite, "situacao"), "Cancelado")

	def test_o_bloqueio_liberado_sai_e_o_em_vigor_fica_so_com_o_cpf(self):
		de_outro = self.bloquear(self.outro_tac().cpf)
		liberado = self.bloquear(self.eu.cpf)
		liberado.update({"situacao": "Liberado", "liberacao": "Engano da equipe."})
		liberado.save()
		em_vigor = self.bloquear(self.eu.cpf)
		frappe.db.set_value("Bloqueio do Frete", de_outro.name, "nome", "Outra Pessoa")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.excluir()
		self.assertFalse(frappe.db.exists("Bloqueio do Frete", liberado.name))
		self.assertEqual(frappe.db.get_value("Bloqueio do Frete", em_vigor.name, ["documento", "nome"]), (self.eu.cpf, None))
		self.assertEqual(frappe.db.get_value("Bloqueio do Frete", de_outro.name, "nome"), "Outra Pessoa")

	def test_o_frete_com_processo_guarda_quem_dirigiu(self):
		v = self.recebido()
		self.processo(v, 1)
		versao = frappe.get_doc({"doctype": "Version", "ref_doctype": "Frete", "docname": v["frete"], "data": f'{{"changed": [["condutor_cpf", "{self.eu.cpf}", null]]}}'}).insert(ignore_permissions=True)
		self.excluir()
		self.assertTrue(frappe.db.exists("Version", versao.name))
		self.assertEqual(frappe.db.get_value("Frete", v["frete"], "condutor_cpf"), self.eu.cpf)
		self.assertTrue(self.pontos(v))

	def test_o_cpf_de_quem_recebe_fica_enquanto_a_viagem_esta_aberta(self):
		aberta = self.contratado()
		convite = self.convite(aberta)
		frappe.db.set_value("Convite do Recebedor", convite, "documento", self.eu.cpf)
		self.excluir()
		self.assertEqual(frappe.db.get_value("Convite do Recebedor", convite, "documento"), self.eu.cpf)
		frappe.db.set_value("Frete", aberta["frete"], "situacao", "Concluído")
		guarda._tirar_o_cpf(self.eu.cpf)
		self.assertIsNone(frappe.db.get_value("Convite do Recebedor", convite, "documento"))

	def test_conta_sem_cpf_nao_mexe_nos_registros_dos_outros(self):
		motorista = frappe.get_doc({"doctype": "Motorista", "name": "motorista-sem-cpf"})
		revisao = frappe.get_doc({"doctype": "Revisao do Vinculo", "name": "revisao-de-outro", "motorista": motorista.name, "situacao": "Aberta"})
		for doc in (motorista, revisao):
			doc.db_insert()
		guarda.ao_excluir_conta("pessoa-sem-cpf", [])
		self.assertTrue(frappe.db.exists("Revisao do Vinculo", revisao.name))

	def test_a_tela_diz_o_que_some_o_que_fica_e_por_quanto_tempo(self):
		textos = self.como(self.eu, conta.antes_de_excluir)
		apaga, fica = " ".join(textos["apaga"]), " ".join(textos["fica"])
		for some in ("localização", "Reputação", "Candidaturas", "Entidade"):
			self.assertIn(some, apaga)
		self.assertIn("a da Estadia que você ainda não emitiu", apaga)
		self.assertIn("onde a carga recusada ficou e quem a recebeu", " ".join(fica.split()))
		self.assertIn("DACTE para a fiscalização", fica)
		for prazo in ("6 meses", "5 anos depois da conclusão", "31/12 do 6º ano", "processo em andamento"):
			self.assertIn(prazo, fica)


class TestCargaRecusada(ComRecusa, ComGuarda):
	"""O outro lugar (#111) é endereço e nome de quem não tem conta no app, em texto livre."""

	def deixada(self):
		"""Recusada, com foto, e deixada noutro armazém: o Frete concluiu."""
		v, nome = self.recusada()
		self.onde_deixar(nome)
		self.liberar(self.ver(v["frete"]))
		self.assertEqual(frappe.db.get_value("Frete", v["frete"], "situacao"), "Concluído")
		self.assertIn(f"{CASO}.endereco", onde_aparece(NO_MESMO_MUNICIPIO["endereco"]))
		self.assertTrue(self.fotos(nome))
		return v, nome

	def fotos(self, nome):
		return frappe.db.count("File", {"attached_to_doctype": "Ocorrencia", "attached_to_name": nome})

	def test_o_caso_o_endereco_e_a_foto_saem_com_o_frete_e_o_processo_segura(self):
		v, nome = self.deixada()
		self.como(self.empresa, ocorrencia.encerrar, nome, "Ficou no armazém combinado")  # aberta, ela também segura
		self.processo(v, 1)
		with self.no_fim(v, 1):
			guarda.diario()
			self.assertEqual(self.do_caso(nome, "endereco"), NO_MESMO_MUNICIPIO["endereco"])
			self.processo(v, 0)
			guarda.diario()
		self.assertFalse(self.existe(v))
		self.assertIsNone(self.do_caso(nome, "name"))
		self.assertEqual(onde_aparece(NO_MESMO_MUNICIPIO["endereco"]), set())  # nem nas versões
		self.assertEqual(self.fotos(nome), 0)

	def test_excluida_a_conta_o_caso_fica_com_o_codigo_e_o_texto_como_foi_escrito(self):
		v, nome = self.deixada()
		pessoa = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}, "nome")
		self.excluir()
		self.assertEqual(self.do_caso(nome, "endereco"), NO_MESMO_MUNICIPIO["endereco"])
		self.assertEqual(onde_aparece(self.eu.cpf, pessoa), set())
		self.assertTrue(self.fotos(nome))

	def test_a_foto_do_insucesso_nao_fica_guardada(self):
		v, _nome = self.recusada()
		foto = base64.b64encode(b"foto ficticia da tentativa").decode()
		self.evento(v, acoes.INSUCESSO, motivo="2", foto=foto)
		(evento,) = self.nota(v).eventos
		self.assertIn("<hashTentativaEntrega>", evento.xml)
		self.assertNotIn(foto, evento.xml)
		self.assertFalse(frappe.db.exists("File", {"content_hash": get_content_hash(b"foto ficticia da tentativa")}))
		self.assertEqual(frappe.db.count("Dados do Evento", {"mudanca": ["like", f"%{foto}%"]}), 0)


class TestCargaRecusadaNoExterno(ComRecusa, ComExterno, ComGuarda):
	def test_as_minhas_fotos_saem_do_disco_e_a_igual_do_outro_fica(self):
		outro, caminhos = self.outro_tac(), []
		self.como(outro, cadastro.salvar_veiculo, nome=outro.veiculo, placa="TST9J99")
		for ator in (self.eu, outro):
			v = self.ver(self.externo(ator)["frete"]["name"], ator)
			self.como(ator, viagem.sair, v["name"])
			self.enviar(v, ator=ator)
			[url] = frappe.get_all("File", {"attached_to_doctype": "Registro da Parada", "owner": ator.usuario}, pluck="file_url")
			caminhos.append(Path(frappe.get_site_path(url.lstrip("/"))))
		iguais = {c.read_bytes() for c in caminhos}
		self.assertEqual((len({*caminhos}), len(iguais)), (2, 1))
		self.excluir()
		self.assertEqual([c.exists() for c in caminhos], [False, True])
		self.assertEqual({caminhos[1].read_bytes()}, iguais)
		self.excluir(outro)
		self.assertEqual([c.exists() for c in caminhos], [False, False])

	def test_no_externo_o_caso_sai_com_a_conta(self):
		v = self.no_portao(self.seguir(self.carregar(self.em_viagem())))
		nome = self.recusar(v)
		self.onde_deixar(nome, ator=self.eu)
		self.liberar(self.ver(v["frete"]))
		self.excluir()
		self.assertIsNone(self.do_caso(nome, "name"))
		self.assertEqual(onde_aparece(NO_MESMO_MUNICIPIO["endereco"]), set())


class TestNotaDaEstadia(ComComplementar, ComGuarda):
	def test_excluida_a_conta_o_job_nao_monta_a_nota_da_estadia_nem_lembra(self):
		v = self.entregue_com_espera(posicao=None)  # a da coleta espera 48 horas; a da entrega já tem a Nota pronta
		da = lambda tipo: frappe.db.get_value("Estadia", {"viagem": v["name"], "tipo": tipo}, ["nota_referencia", "lembrete_em"], as_dict=True)  # noqa: E731
		pronta = da("Entrega").nota_referencia
		self.assertTrue(pronta and frappe.db.exists("Nota", {"referencia": pronta}))
		self.excluir()
		self.passar(days=2, minutes=1)
		self.passar(days=3)
		self.assertFalse(frappe.db.exists("Nota", {"referencia": pronta}))
		self.assertIsNone(da("Coleta").nota_referencia)
		self.assertEqual((da("Coleta").lembrete_em, da("Entrega").lembrete_em), (None, None))
		self.assertEqual(frappe.db.count("Error Log", {"method": ["like", f"Nota da Estadia%: {v['frete']}%"]}), 0)
