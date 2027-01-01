"""Trilha do Marco Civil (#73). O que é do app tem prova aqui; Traefik, Loki, Grafana e o bucket real ficam em
deploy/trilha, sem prova local."""

import base64
import gzip
import json
import os
import tempfile
import threading
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import frappe
from frappe.core.doctype.log_settings.log_settings import run_log_clean_up
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import add_months, add_to_date, formatdate, get_url, now_datetime

from rota.nucleo import adaptadores, trilha
from rota.nucleo.patches import numero_do_brasil
from rota.nucleo.test_armazenamento import BUCKET, NS, ObjectStorageFalso, cliente_do_sdk
from rota.nucleo.test_entrar import Login, gerar_cpf


class TestCabecalho(Login):
	def test_cada_resposta_leva_o_hash_do_usuario_e_nunca_o_cpf(self):
		self.chamar("pedir_codigo", cpf=self.cpf, email=self.email)
		self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido())

		resposta = make_request(
			target=self.cliente.get, args=(urljoin(get_url(), "/api/method/frappe.auth.get_logged_user"),)
		)
		usuario = resposta.json["message"]
		self.assertEqual(resposta.headers[trilha.CABECALHO], trilha.hash_do_usuario(usuario))
		self.assertRegex(resposta.headers[trilha.CABECALHO], r"^[0-9a-f]{32}$")
		self.assertNotIn(self.cpf, str(resposta.headers))

	def test_visitante_sem_login_nao_leva_cabecalho(self):
		resposta = make_request(target=self.cliente.get, args=(urljoin(get_url(), "/api/method/ping"),))
		self.assertEqual(resposta.status_code, 200)
		self.assertNotIn(trilha.CABECALHO, resposta.headers)


class Papeis(IntegrationTestCase):
	def setUp(self):
		trilha.semear()
		self.usuarios = []
		self.addCleanup(self.limpar)

	def limpar(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.db.sql(
			"""delete e, d from `tabEvento de Auditoria` e join `tabDados do Evento` d on d.name = e.dados
			where d.usuario in %s""",
			[[*self.usuarios, ""]],
		)
		frappe.db.delete("Pessoa", {"usuario": ["in", self.usuarios]})
		for usuario in self.usuarios:
			frappe.delete_doc("User", usuario, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep

	def usuario(self, *papeis):
		email = f"trilha-{frappe.generate_hash(length=8)}@exemplo.test"
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "Teste", "send_welcome_email": 0,
						"roles": [{"role": p} for p in papeis]}).insert(ignore_permissions=True)  # fmt: skip
		self.usuarios.append(email)
		return email

	def eventos(self, acao):
		return frappe.db.sql(
			"""select d.usuario, e.papel, d.mudanca from `tabEvento de Auditoria` e
			join `tabDados do Evento` d on d.name = e.dados where e.acao = %s and d.usuario in %s order by e.name desc""",
			[acao, [*self.usuarios, ""]],
			as_dict=True,
		)


class TestConsultaAuditada(Papeis):
	CONSULTA = '{app="rota"} |= "203.0.113.7"'

	def test_consulta_de_quem_tem_papel_vira_evento_de_auditoria_em_nome_dele(self):
		jurista, auditor = self.usuario("Jurídico"), self.usuario(trilha.AUDITOR)

		frappe.set_user(auditor)
		self.assertEqual(trilha.registrar_consulta(jurista, self.CONSULTA), {"permitido": True})

		(evento,) = self.eventos("Consulta à trilha do Marco Civil")
		self.assertEqual(evento.usuario, jurista)
		self.assertIn("Jurídico", evento.papel)
		self.assertEqual(json.loads(evento.mudanca)["consulta"], self.CONSULTA)
		self.assertEqual(frappe.session.user, auditor)

	def test_quem_nao_tem_papel_e_recusado_sem_evento(self):
		curioso, auditor = self.usuario("System Manager"), self.usuario(trilha.AUDITOR)
		frappe.set_user(auditor)
		with self.assertRaises(frappe.PermissionError):
			trilha.registrar_consulta(curioso, self.CONSULTA)
		with self.assertRaises(frappe.PermissionError):
			trilha.registrar_consulta("ninguem@exemplo.test", self.CONSULTA)
		self.assertEqual(self.eventos("Consulta à trilha do Marco Civil"), [])

	def test_so_o_auditor_registra_consulta(self):
		encarregado = self.usuario("Encarregado de Dados")
		frappe.set_user(encarregado)
		with self.assertRaises(frappe.PermissionError):
			trilha.registrar_consulta(encarregado, self.CONSULTA)

	def test_identificar_um_cpf_pelo_hash_e_auditado(self):
		encarregado, caminhoneiro = self.usuario("Encarregado de Dados"), self.usuario()
		cpf = gerar_cpf()
		frappe.get_doc({"doctype": "Pessoa", "cpf": cpf, "usuario": caminhoneiro}).insert(ignore_permissions=True)
		frappe.set_user(encarregado)

		self.assertEqual(trilha.identificar(cpf=cpf), {"hash": trilha.hash_do_usuario(caminhoneiro)})
		self.assertEqual(
			trilha.identificar(hash_usuario=trilha.hash_do_usuario(caminhoneiro)), {"usuario": caminhoneiro, "cpf": cpf}
		)
		eventos = self.eventos("Identificação na trilha do Marco Civil")
		self.assertEqual(len(eventos), 2)
		self.assertNotIn(cpf, str(eventos))

		frappe.set_user(caminhoneiro)
		with self.assertRaises(frappe.PermissionError):
			trilha.identificar(cpf=cpf)


def linha(roteador, ip="203.0.113.7", porta=51234):
	# Campos do access log JSON do Traefik (doc.traefik.io, "Access Logs", conferido em 24/12/2026).
	return json.dumps({"StartUTC": "2026-12-23T13:00:00Z", "ClientHost": ip, "ClientPort": str(porta),
					   "RouterName": roteador, "RequestPath": "/api/method/ping", "DownstreamStatus": 200,
					   "downstream_X-Trilha-Usuario": "0" * 32, "request_X-Porta-Origem": "40001"})  # fmt: skip


class TestCopiaDiaria(IntegrationTestCase):
	DESTINO = "alertas-trilha@exemplo.test"

	def setUp(self):
		self.pasta = Path(tempfile.mkdtemp())
		frappe.db.set_single_value(
			adaptadores.CONFIG,
			{"trilha_pasta": str(self.pasta), "trilha_roteador": "rota-", "alertas_destino": self.DESTINO},
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a falha do bucket desfaz a transação do job
		self.addCleanup(self.limpar)

	def limpar(self):
		frappe.db.rollback()
		adaptadores.escolher_resposta("trilha", "Guardar")
		frappe.db.set_single_value(adaptadores.CONFIG, {"trilha_pasta": None, "trilha_roteador": None, "alertas_destino": None})
		frappe.db.delete("Arquivo Guardado Simulado", {"nome": ["like", "trilha/%"]})
		frappe.db.delete("Alerta", {"alvo": trilha.COPIA})
		frappe.db.delete("E-mail Simulado", {"destino": self.DESTINO})
		frappe.db.commit()  # nosemgrep

	def girado(self, nome, *linhas, horas=2):
		arquivo = self.pasta / nome
		arquivo.write_text("".join(f"{x}\n" for x in linhas))
		quando = now_datetime().timestamp() - horas * 3600
		os.utime(arquivo, (quando, quando))
		return arquivo

	def guardado(self, nome):
		conteudo = frappe.db.get_value("Arquivo Guardado Simulado", f"trilha/{nome}.jsonl.gz", "conteudo")
		return gzip.decompress(base64.b64decode(conteudo)).decode().splitlines()

	def test_so_as_linhas_do_app_vao_para_o_bucket_e_repetir_nao_duplica(self):
		self.girado("access.log-20261223", linha("rota-api@docker"), linha("erp-desk@docker"), "lixo", linha("rota-web@docker"))
		(self.pasta / "access.log").write_text(linha("rota-api@docker"))  # o de hoje, ainda aberto pelo Traefik

		trilha.copiar_do_dia()
		trilha.copiar_do_dia()

		linhas = self.guardado("access.log-20261223")
		self.assertEqual([json.loads(x)["RouterName"] for x in linhas], ["rota-api@docker", "rota-web@docker"])
		self.assertEqual(json.loads(linhas[0])["ClientPort"], "51234")
		self.assertEqual(frappe.db.count("Arquivo Guardado Simulado", {"nome": ["like", "trilha/%"]}), 1)
		self.assertFalse(frappe.db.exists("Alerta", {"alvo": trilha.COPIA}))

	def test_sem_log_girado_no_dia_abre_alerta(self):
		self.girado("access.log-20261201", linha("rota-api@docker"), horas=24 * 22)
		trilha.copiar_do_dia()
		self.assertIn("26 horas", frappe.db.get_value("Alerta", {"alvo": trilha.COPIA}, "motivo"))

	def test_bucket_fora_abre_alerta_e_a_proxima_rodada_fecha(self):
		self.girado("access.log-20261223", linha("rota-api@docker"))
		adaptadores.escolher_resposta("trilha", "Sem resposta")
		trilha.copiar_do_dia()
		self.assertFalse(frappe.db.exists("Arquivo Guardado Simulado", {"nome": ["like", "trilha/%"]}))

		trilha.copiar_do_dia()
		self.assertTrue(self.guardado("access.log-20261223"))
		assuntos = frappe.get_all("E-mail Simulado", {"destino": self.DESTINO}, pluck="assunto", order_by="creation")
		self.assertEqual(assuntos, [f"Alerta: {trilha.COPIA}", f"Resolvido: {trilha.COPIA}"])


class TestLimpeza(IntegrationTestCase):
	def test_codigo_de_acesso_sai_depois_dos_6_meses(self):
		cpf = gerar_cpf()
		self.addCleanup(lambda: (frappe.db.delete("Codigo de Acesso", {"cpf": cpf}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit  # limpeza do teste
		nomes = []
		for meses in (7, 5):
			doc = frappe.get_doc({"doctype": "Codigo de Acesso", "cpf": cpf, "canal": "E-mail", "destino": "x@exemplo.test",
								  "ip": "203.0.113.9", "codigo_hmac": "h", "expira_em": now_datetime()})  # fmt: skip
			doc.insert(ignore_permissions=True)
			frappe.db.set_value("Codigo de Acesso", doc.name, "creation", add_months(now_datetime(), -meses))
			nomes.append(doc.name)

		trilha.limpar()

		self.assertFalse(frappe.db.exists("Codigo de Acesso", nomes[0]))
		self.assertTrue(frappe.db.exists("Codigo de Acesso", nomes[1]))

	def test_version_sai_depois_dos_180_dias(self):
		"""O Log Settings do Frappe não limpa o Version."""
		nomes = []
		for dias in (181, 179):
			doc = frappe.get_doc({"doctype": "Version", "ref_doctype": "Alerta", "docname": "teste", "data": "{}"}).insert(ignore_permissions=True)
			frappe.db.set_value("Version", doc.name, "creation", add_to_date(now_datetime(), days=-dias), update_modified=False)
			nomes.append(doc.name)
		self.addCleanup(lambda: (frappe.db.delete("Version", {"docname": "teste"}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit  # limpeza do teste
		trilha.limpar()
		self.assertEqual([bool(frappe.db.exists("Version", nome)) for nome in nomes], [False, True])


class TestLogsDoFrappe(IntegrationTestCase):
	"""Log Settings do Frappe: os logs com IP ou dado de acesso não passam de 180 dias (art. 13, § 2º)."""

	def dias(self):
		return {linha.ref_doctype: linha.days for linha in frappe.get_single("Log Settings").logs_to_clear}

	def test_depois_do_migrate_nenhum_log_de_acesso_passa_de_180_dias(self):
		trilha.semear()

		dias = self.dias()
		for doctype in trilha.LOGS_DO_FRAPPE:
			self.assertLessEqual(dias.get(doctype, 0), 180, doctype)
			self.assertGreater(dias.get(doctype, 0), 0, doctype)

	def test_prazo_maior_no_desk_volta_a_180_dias_e_o_error_log_a_14(self):
		trilha.semear()
		ajustes = frappe.get_single("Log Settings")
		for linha in ajustes.logs_to_clear:
			linha.days = 365
		ajustes.save()

		dias = {doctype: self.dias()[doctype] for doctype in trilha.LOGS_DO_FRAPPE}
		self.assertEqual(dias.pop("Error Log"), 14)  # pode ter o CPF do pedido (form_dict)
		self.assertEqual(set(dias.values()), {180})

	def test_limpeza_diaria_do_frappe_apaga_o_access_log_vencido(self):
		trilha.semear()
		nomes = []
		for dias in (181, 179):
			log = frappe.get_doc({"doctype": "Access Log", "user": "Administrator", "export_from": "Nota"})
			log.insert(ignore_permissions=True)
			frappe.db.set_value("Access Log", log.name, "creation", add_to_date(now_datetime(), days=-dias))
			nomes.append(log.name)
		self.addCleanup(lambda: (frappe.db.delete("Access Log", {"name": ["in", nomes]}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit  # limpeza do teste

		run_log_clean_up()

		self.assertFalse(frappe.db.exists("Access Log", nomes[0]))
		self.assertTrue(frappe.db.exists("Access Log", nomes[1]))


class TestBucketDaTrilha(IntegrationTestCase):
	"""O mesmo Object Storage falso da guarda legal, com a regra de 6 meses."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), ObjectStorageFalso)
		threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()
		cls.addClassCleanup(cls.servidor.shutdown)

	def setUp(self):
		frappe.db.set_single_value(adaptadores.CONFIG, {"storage_namespace": NS, "trilha_bucket": BUCKET})
		self.adaptador = trilha.BucketDaTrilha("trilha", cliente=cliente_do_sdk(self.servidor.server_port))
		regras = ObjectStorageFalso.regras
		self.addCleanup(setattr, ObjectStorageFalso, "regras", regras)
		self.regra = lambda quantidade, unidade: [{**regras[0], "duration": {"timeAmount": quantidade, "timeUnit": unidade}}]

	def test_testar_aceita_6_meses_e_recusa_7_anos(self):
		ObjectStorageFalso.regras = self.regra(183, "DAYS")
		self.assertIn("bloqueio de apagar", self.adaptador.testar())

		for quantidade, unidade in ((7, "YEARS"), (30, "DAYS")):
			ObjectStorageFalso.regras = self.regra(quantidade, unidade)
			with self.assertRaisesRegex(frappe.ValidationError, "entre 181 e 186 dias"):
				self.adaptador.testar()

	def test_guarda_no_bucket_da_trilha(self):
		ObjectStorageFalso.objetos.clear()
		self.adaptador.guardar("trilha/access.log-20261223.jsonl.gz", b"x", {"origem": "traefik"})
		self.assertIn("trilha/access.log-20261223.jsonl.gz", ObjectStorageFalso.objetos)



class TestSiteDoBrasil(IntegrationTestCase):
	"""O site novo, sem ninguém passar pelo assistente do Frappe, já nasce com o Brasil, o fuso de Brasília e a data
	dia/mês/ano. O Frappe sem isso usa Asia/Kolkata, 8h30 à frente, e 2026-12-26."""

	CAMPOS = ("country", "time_zone", "date_format", "number_format")

	def setUp(self):
		self.addCleanup(self.limpar)

	def limpar(self):
		frappe.db.rollback()
		self.esquecer()  # o rollback não tira da memória: os testes seguintes gravariam outra hora

	def esquecer(self):
		frappe.clear_cache()
		frappe.local.user_date_format = None

	def site_com(self, *valores):
		for campo, valor in zip(self.CAMPOS, valores, strict=True):
			frappe.db.set_single_value("System Settings", campo, valor)
			frappe.db.set_default(campo, valor)
		self.esquecer()

	def semear(self):
		trilha.semear()
		self.esquecer()
		return tuple(frappe.db.get_single_value("System Settings", c) for c in self.CAMPOS)

	def test_site_sem_pais_fica_com_o_brasil_a_hora_de_brasilia_e_a_data_do_brasil(self):
		# O segundo é o que o assistente do Frappe grava quando ninguém escolhe o país.
		for vazio in (("", "", "", ""), ("", "Asia/Kolkata", "yyyy-mm-dd", "#,###.##")):
			with self.subTest(vazio):
				self.site_com(*vazio)
				brasilia = datetime.now(ZoneInfo("America/Sao_Paulo")).replace(tzinfo=None)
				self.assertGreater(now_datetime() - brasilia, timedelta(hours=8))  # sem o app, o Frappe erra a hora

				self.assertEqual(self.semear(), ("Brazil", "America/Sao_Paulo", "dd/mm/yyyy", "#.###,##"))
				self.assertLess(abs(now_datetime() - brasilia), timedelta(minutes=1))
				self.assertEqual(formatdate("2026-12-26"), "26/12/2026")

	def test_site_configurado_nao_muda(self):
		for escolhido in (("Brazil", "America/Manaus", "dd-mm-yyyy", "# ###,##"), ("Portugal", "Europe/Lisbon", "yyyy-mm-dd", "#,###.##")):
			with self.subTest(escolhido):
				self.site_com(*escolhido)
				self.assertEqual(self.semear(), escolhido)

	def test_so_o_fuso_vazio_fica_no_de_brasilia(self):
		self.site_com("Brazil", "", "dd-mm-yyyy", "#.###,##")
		self.assertEqual(self.semear(), ("Brazil", "America/Sao_Paulo", "dd-mm-yyyy", "#.###,##"))

	def test_patch_poe_o_numero_do_brasil_so_no_padrao_do_frappe(self):
		for pais, antes, depois in (("Brazil", "#,###.##", "#.###,##"), ("Brazil", "# ###,##", "# ###,##"), ("Portugal", "#,###.##", "#,###.##")):
			with self.subTest(pais=pais, antes=antes):
				self.site_com(pais, "America/Sao_Paulo", "dd/mm/yyyy", antes)
				numero_do_brasil.execute()
				self.assertEqual(frappe.db.get_single_value("System Settings", "number_format"), depois)

	def test_trabalho_agendado_no_fuso_da_india_nao_espera_8h30(self):
		"""O Frappe agenda os trabalhos dele antes de o app entrar, com a hora da Índia, e só os rodaria depois dela."""
		self.site_com("", "", "", "")
		novo, rodou, certo = frappe.get_all("Scheduled Job Type", pluck="name", limit=3)
		india, ontem = now_datetime(), add_to_date(now_datetime(), days=-1)
		for nome, criado, ultima in ((novo, india, None), (rodou, ontem, india), (certo, ontem, ontem)):
			frappe.db.set_value("Scheduled Job Type", nome, {"creation": criado, "last_execution": ultima, "cron_format": "* * * * *", "frequency": "Cron"})

		self.semear()

		limite = add_to_date(now_datetime(), minutes=1)
		for nome in (novo, rodou):
			self.assertLessEqual(frappe.get_doc("Scheduled Job Type", nome).get_next_execution(), limite)
		self.assertEqual(frappe.db.get_value("Scheduled Job Type", certo, ["creation", "last_execution"]), (ontem, ontem))
		self.assertFalse(frappe.db.exists("Scheduled Job Type", {"creation": [">", now_datetime()]}))

	def test_neste_site_nenhum_trabalho_agendado_nasceu_no_futuro(self):
		"""No CI o site acabou de ser instalado: é a prova da instalação de verdade."""
		self.assertEqual(frappe.get_all("Scheduled Job Type", {"creation": [">", now_datetime()]}, pluck="name"), [])
