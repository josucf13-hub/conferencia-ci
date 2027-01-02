import threading
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_months, add_to_date, add_years, getdate, now_datetime

from rota.nucleo import auditoria
from rota.nucleo.patches import indice_da_pessoa_na_auditoria


def eventos_com(acoes=None, desde=None, **dados):
	"""Eventos de Auditoria com os dados da pessoa ao lado, filtrados por eles (like), na ordem de inclusão."""
	onde = [f"d.`{campo}` like %({campo})s" for campo in dados]
	onde += ["e.acao in %(acoes)s"] if acoes else []
	onde += ["e.momento > %(desde)s"] if desde else []
	return frappe.db.sql(
		f"""select e.name, e.acao, e.papel, e.momento, d.usuario, d.ip, d.cpf, d.aparelho, d.mudanca
		from `tabEvento de Auditoria` e join `tabDados do Evento` d on d.name = e.dados
		where {" and ".join(onde) or "1 = 1"} order by e.name""",
		{**dados, "acoes": acoes, "desde": desde},
		as_dict=True,
	)


class Desfazer(IntegrationTestCase):
	def tearDown(self):
		# Alguns testes adulteram o banco de propósito; cada teste começa da cadeia íntegra.
		frappe.db.rollback()
		super().tearDown()


class TestEventoDeAuditoria(Desfazer):
	def test_evento_grava_quem_papel_hora_ip_aparelho_e_o_que_mudou(self):
		frappe.set_user("Administrator")
		antes = now_datetime()
		evento = auditoria.registrar("Teste", mudanca={"campo": "novo"}, ip="203.0.113.9", aparelho="Safari iPhone")

		self.assertEqual(evento.usuario, "Administrator")
		self.assertIn("System Manager", evento.papel)
		self.assertGreaterEqual(evento.momento, antes.replace(microsecond=0))
		self.assertEqual(evento.ip, "203.0.113.9")
		self.assertEqual(evento.aparelho, "Safari iPhone")
		self.assertEqual(frappe.parse_json(evento.mudanca), {"campo": "novo"})

	def test_hora_e_hash_vem_do_servidor_mesmo_se_alguem_mandar_outros(self):
		evento = frappe.get_doc(
			{"doctype": "Evento de Auditoria", "acao": "Teste", "momento": "2000-01-01", "hash": "x" * 64}
		).insert(ignore_permissions=True)

		self.assertGreater(evento.momento, frappe.utils.get_datetime("2020-01-01"))
		self.assertNotEqual(evento.hash, "x" * 64)

	def test_cada_evento_leva_o_hash_do_anterior(self):
		primeiro = auditoria.registrar("Teste", mudanca={"n": 1})
		segundo = auditoria.registrar("Teste", mudanca={"n": 2})

		self.assertEqual(segundo.hash_anterior, primeiro.hash)
		self.assertEqual(len(segundo.hash), 64)
		self.assertEqual(auditoria.verificar_cadeia(), [])

	def test_o_evento_de_outra_pessoa_no_meio_nao_derruba_a_acao(self):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a outra conexão só vê o que foi gravado
		site, nomes = frappe.local.site, []

		def outra_pessoa():
			frappe.init(site)
			frappe.connect()
			try:
				nomes.append(auditoria.registrar("Teste", mudanca={"n": 1}).name)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
			finally:
				frappe.destroy()

		frappe.db.count("Evento de Auditoria")  # a transação desta ação já leu o banco
		thread = threading.Thread(target=outra_pessoa)
		thread.start()
		thread.join()

		meu = auditoria.registrar("Teste", mudanca={"n": 2})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(meu.hash_anterior, frappe.db.get_value("Evento de Auditoria", nomes[0], "hash"))
		self.assertEqual(auditoria.verificar_cadeia(), [])

	def test_evento_nao_muda_nem_se_apaga(self):
		evento = auditoria.registrar("Teste", mudanca={"n": 1})

		evento.acao = "Outra"
		with self.assertRaises(frappe.ValidationError):
			evento.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Evento de Auditoria", evento.name, ignore_permissions=True)

	def test_gravacoes_ao_mesmo_tempo_nao_travam_uma_a_outra_nem_quebram_a_cadeia(self):
		site, erros, largada = frappe.local.site, [], threading.Barrier(6)

		def gravar():
			frappe.init(site)
			frappe.connect()
			try:
				frappe.set_user("Administrator")
				largada.wait()
				for vez in range(8):
					auditoria.registrar("Teste ao mesmo tempo", mudanca={"vez": vez})
					frappe.db.commit()  # nosemgrep: frappe-manual-commit
			except Exception as erro:
				erros.append(repr(erro))
			finally:
				frappe.destroy()

		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # solta a trava desta conexão
		conexoes = [threading.Thread(target=gravar) for _ in range(6)]
		for conexao in conexoes:
			conexao.start()
		for conexao in conexoes:
			conexao.join()
		self.assertEqual(erros, [])
		frappe.db.rollback()
		self.assertEqual(auditoria.verificar_cadeia(), [])

	def test_adulterar_um_evento_no_banco_quebra_a_cadeia(self):
		evento = auditoria.registrar("Teste", mudanca={"valor": 100})
		auditoria.registrar("Teste", mudanca={"valor": 200})

		frappe.db.set_value("Evento de Auditoria", evento.name, "acao", "Outra")

		self.assertTrue(any(f"Evento {evento.name}:" in problema for problema in auditoria.verificar_cadeia()))

	def test_adulterar_os_dados_da_pessoa_enquanto_existem_quebra_a_cadeia(self):
		evento = auditoria.registrar("Teste", mudanca={"valor": 100})

		frappe.db.set_value("Dados do Evento", evento.dados, "mudanca", '{"valor": 1}')

		self.assertTrue(any(f"Evento {evento.name}:" in problema for problema in auditoria.verificar_cadeia()))


class TestDadosDaPessoaForaDoHash(Desfazer):
	"""O evento guarda só códigos; nome, CPF, e-mail, PIX, IP e aparelho ficam no Dados do Evento, que se apaga
	no prazo de cada tipo (docs/arquitetura.md, Segurança; docs/fluxos.md, Trilha de auditoria)."""

	CPF = "52998224725"

	def test_a_conta_diaria_dos_prazos_tem_indice(self):
		self.assertTrue(frappe.db.has_index("tabEvento de Auditoria", "referencia"))

	def test_o_historico_de_uma_pessoa_tem_indice_tambem_em_site_que_ja_existia(self):
		frappe.db.sql_ddl("alter table `tabEvento de Auditoria` drop index if exists pessoa")
		indice_da_pessoa_na_auditoria.execute()
		self.assertTrue(frappe.db.has_index("tabEvento de Auditoria", "pessoa"))

	def test_o_evento_no_banco_nao_tem_dado_pessoal_mas_o_desk_mostra(self):
		email = "equipe-auditoria@exemplo.test"
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "Equipe"}).insert(ignore_permissions=True)
		frappe.set_user(email)
		try:
			evento = auditoria.registrar("Teste", mudanca={"cpf": self.CPF}, ip="203.0.113.9", aparelho="Safari iPhone")
		finally:
			frappe.set_user("Administrator")

		linha = frappe.db.sql("select * from `tabEvento de Auditoria` where name = %s", evento.name, as_dict=True)[0]
		for dado in (self.CPF, "203.0.113.9", "Safari iPhone", email):
			self.assertNotIn(dado, str(linha))
		lido = frappe.get_doc("Evento de Auditoria", evento.name)
		self.assertEqual((lido.ip, lido.aparelho, lido.usuario), ("203.0.113.9", "Safari iPhone", email))
		self.assertEqual(frappe.parse_json(lido.mudanca), {"cpf": self.CPF})
		self.assertEqual(lido.as_dict()["ip"], "203.0.113.9")  # o formulário do Desk lê pelo as_dict

	def test_o_evento_leva_o_codigo_da_pessoa(self):
		usuario = frappe.get_doc(
			{"doctype": "User", "email": "pessoa-auditoria@pessoa.localhost", "first_name": "Teste", "user_type": "Website User"}
		).insert(ignore_permissions=True)
		pessoa = frappe.get_doc({"doctype": "Pessoa", "cpf": self.CPF, "usuario": usuario.name}).insert(ignore_permissions=True)
		frappe.set_user(usuario.name)
		try:
			evento = auditoria.registrar("Teste")
		finally:
			frappe.set_user("Administrator")

		self.assertEqual(evento.pessoa, pessoa.name)

	def test_acesso_se_apaga_em_6_meses_e_o_resto_no_fim_do_6o_ano(self):
		acesso = auditoria.registrar("Login bloqueado", mudanca={"cpf": self.CPF})
		outro = auditoria.registrar("Nota enviada para emissão")

		hoje = getdate()
		self.assertEqual(frappe.db.get_value("Dados do Evento", acesso.dados, "apagar_em"), getdate(add_months(hoje, 6)))
		self.assertEqual(frappe.db.get_value("Dados do Evento", outro.dados, "apagar_em"), getdate(f"{hoje.year + 6}-12-31"))

	def test_apagar_no_prazo_mantem_a_cadeia_conferivel(self):
		vencido = auditoria.registrar("Login bloqueado", mudanca={"cpf": self.CPF}, ip="203.0.113.9")
		no_prazo = auditoria.registrar("Login bloqueado", mudanca={"cpf": "11144477735"})
		frappe.db.set_value("Dados do Evento", vencido.dados, "apagar_em", add_to_date(getdate(), days=-1))

		auditoria.apagar_dados_vencidos()

		self.assertFalse(frappe.db.exists("Dados do Evento", vencido.dados))
		self.assertTrue(frappe.db.exists("Dados do Evento", no_prazo.dados))
		lido = frappe.get_doc("Evento de Auditoria", vencido.name)
		self.assertEqual((lido.acao, lido.mudanca, lido.ip), ("Login bloqueado", None, None))
		self.assertEqual(auditoria.verificar_cadeia(), [])

	def test_ip_e_cpf_do_evento_nao_fiscal_saem_no_dia_seguinte_aos_6_meses_e_a_cadeia_confere(self):
		evento = auditoria.registrar("Conta retomada", mudanca={"email_novo": "novo@exemplo.test"}, ip="203.0.113.9", cpf=self.CPF)
		seis_meses = getdate(add_months(getdate(), 6))

		with self.freeze_time(seis_meses):
			auditoria.apagar_dados_vencidos()
		lido = frappe.get_doc("Evento de Auditoria", evento.name)
		self.assertEqual((lido.ip, lido.cpf), ("203.0.113.9", self.CPF))

		with self.freeze_time(add_to_date(seis_meses, days=1)):
			auditoria.apagar_dados_vencidos()
		lido = frappe.get_doc("Evento de Auditoria", evento.name)
		self.assertEqual((lido.ip, lido.cpf), (None, None))
		self.assertEqual((lido.acao, lido.usuario), ("Conta retomada", "Administrator"))
		self.assertEqual(frappe.parse_json(lido.mudanca), {"email_novo": "novo@exemplo.test"})
		self.assertEqual(auditoria.verificar_cadeia(), [])

		# O que fica no Dados do Evento continua protegido pelo hash.
		frappe.db.set_value("Dados do Evento", evento.dados, "usuario", "outro@exemplo.test")
		self.assertTrue(any(f"Evento {evento.name}:" in p for p in auditoria.verificar_cadeia()))

	def test_processo_em_andamento_suspende_o_prazo(self):
		evento = auditoria.registrar("Login bloqueado", mudanca={"cpf": self.CPF})
		dados = frappe.get_doc("Dados do Evento", evento.dados)
		dados.suspenso = 1
		dados.save(ignore_permissions=True)
		frappe.db.set_value("Dados do Evento", evento.dados, "apagar_em", add_to_date(getdate(), days=-1))

		auditoria.apagar_dados_vencidos()

		self.assertTrue(frappe.db.exists("Dados do Evento", evento.dados))

	def test_a_cobranca_conta_5_anos_do_fim_do_plano_ou_do_patrocinio(self):
		def evento(doctype, **campos):
			nome = frappe.generate_hash()
			doc = frappe.get_doc({"doctype": doctype, "name": nome, **campos})
			doc.flags.name_set = True
			doc.db_insert()
			return auditoria.registrar("Teste de cobrança", documento=doc).dados

		hoje = getdate()
		casos = (
			(evento("Assinatura", situacao="Assinada"), None),
			(evento("Assinatura", situacao="Cancelada", cancelada_em="2027-03-10 14:00:00"), getdate("2032-03-10")),
			(evento("Assinatura", situacao="Em teste", teste_ate="2027-01-31"), getdate("2032-01-31")),
			(evento("Cobertura", situacao="Ativa"), None),
			(evento("Cobertura", situacao="Encerrada", fim="2027-06-30"), getdate("2032-06-30")),
			(evento("Cobertura", situacao="Recusada"), add_years(hoje, 5)),
			(evento("Cobertura", situacao="Ativa", patrocinador="ja-saiu"), add_years(hoje, 5)),
		)
		frappe.db.delete("Cobertura", {"patrocinador": "ja-saiu"})
		with patch.object(frappe.db, "commit"):
			auditoria.apagar_dados_vencidos()
			self.assertEqual([frappe.db.get_value("Dados do Evento", dados, "apagar_em") for dados, _fim in casos], [fim for _dados, fim in casos])
			with self.freeze_time("2032-07-01"):
				auditoria.apagar_dados_vencidos()
		ficam = [bool(frappe.db.exists("Dados do Evento", dados)) for dados, _fim in casos]
		self.assertEqual(ficam, [True, False, False, True, False, *[add_years(hoje, 5) >= getdate("2032-07-01")] * 2])
		self.assertEqual(auditoria.verificar_cadeia(), [])

	def test_dados_do_evento_so_muda_a_suspensao(self):
		evento = auditoria.registrar("Teste", mudanca={"cpf": self.CPF})
		dados = frappe.get_doc("Dados do Evento", evento.dados)

		dados.mudanca = '{"cpf": "outro"}'
		with self.assertRaises(frappe.ValidationError):
			dados.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Dados do Evento", evento.dados, ignore_permissions=True)


class TestHashDoDia(Desfazer):
	def ontem_as_23h(self):
		return add_to_date(frappe.utils.getdate(), hours=-1)

	def test_fechar_o_dia_guarda_o_hash_do_ultimo_evento_e_ele_nao_muda(self):
		with self.freeze_time(self.ontem_as_23h()):
			auditoria.registrar("Teste", mudanca={"n": 1})
			ultimo = auditoria.registrar("Teste", mudanca={"n": 2})

		auditoria.fechar_dias()

		dia = frappe.get_doc("Hash do Dia", str(ultimo.momento.date()))
		self.assertEqual(dia.hash, ultimo.hash)
		self.assertEqual(dia.ultimo_evento, str(ultimo.name))
		dia.hash = "0" * 64
		with self.assertRaises(frappe.ValidationError):
			dia.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Hash do Dia", dia.name, ignore_permissions=True)

	def test_hoje_nao_fecha_antes_de_acabar(self):
		auditoria.registrar("Teste")
		auditoria.fechar_dias()
		self.assertFalse(frappe.db.exists("Hash do Dia", str(frappe.utils.getdate())))

	def test_evento_trocado_depois_do_fechamento_nao_bate_com_o_hash_do_dia(self):
		with self.freeze_time(self.ontem_as_23h()):
			ultimo = auditoria.registrar("Teste", mudanca={"n": 1})
		auditoria.fechar_dias()

		frappe.db.set_value("Evento de Auditoria", ultimo.name, "hash", "f" * 64)

		self.assertTrue(any(str(ultimo.momento.date()) in problema for problema in auditoria.verificar_cadeia()))
