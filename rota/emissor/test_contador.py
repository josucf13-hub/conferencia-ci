"""Contador convidado (#125), pelo HTTP de verdade: convite, leitura e download dos documentos do Emitente, chave de
API só de leitura, fim do acesso na hora, trilha e vazamento entre Emitentes. A Nota é emitida no Simulado.
"""

import base64
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode, urljoin

import frappe
from frappe.deferred_insert import save_to_db
from frappe.tests.test_api import make_request
from frappe.utils import add_days, add_months, get_test_client, get_url, getdate
from frappe.utils.xlsxutils import read_xlsx_file_from_attached_file

from rota.emissor import test_eventos
from rota.emissor.test_emissao import pango
from rota.emissor.test_empresa import ComEmpresa
from rota.nucleo import auditoria
from rota.nucleo.test_app_nativo import NoApp
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.nucleo.test_entrar import novo_ip
from rota.tests.certificados import gerar_a1

LER = "rota.emissor.contador"
CONTADOR = "rota.nucleo.contador"
ACESSO, CHAVE = "Acesso do Contador", "Chave do Contador"


class ComContador(ComEmpresa):
	"""Um Emitente com uma Nota autorizada e o contador que ele convidou; o Frete usa também."""

	autorizada = test_eventos.TestEventos.autorizada
	pedir = test_eventos.TestEventos.pedir
	no_app, autorizar, codigo, token, com_token = NoApp.no_app, NoApp.autorizar, NoApp.codigo, NoApp.token, NoApp.com_token
	no_celular_novo = NoApp.no_celular_novo

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		acessos = frappe.get_all(ACESSO, {"emitente": ["in", self.emitentes()]}, pluck="name")
		frappe.db.delete(CHAVE, {"acesso": ["in", acessos]})
		frappe.db.delete(ACESSO, {"name": ["in", acessos]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		super().tearDown()

	def emitentes(self):
		pessoas = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")
		return frappe.get_all("Emitente", {"pessoa": ["in", pessoas]}, pluck="name")

	def http(self, ator, metodo, corpo=None, **query):
		"""GET, ou POST com `corpo`, como o app do `ator`."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão
		url = urljoin(get_url(), f"/api/method/{metodo}" + (f"?{urlencode(query)}" if query else ""))
		opcoes = {"headers": {"X-Forwarded-For": ator.ip, "User-Agent": "Teste/1.0", **getattr(ator, "cabecalhos", {})}}
		if corpo is None:
			resposta = make_request(ator.cliente.get, (url,), opcoes)
		else:
			resposta = make_request(ator.cliente.post, (url,), {"json": corpo, **opcoes})
		frappe.db.rollback()  # nova leitura
		return resposta

	def ok(self, *args, **kwargs):
		resposta = self.http(*args, **kwargs)
		self.assertEqual(resposta.status_code, 200, resposta.data[:500])
		return resposta.json["message"] if resposta.is_json else resposta

	def contador_de(self, *emitentes):
		"""Uma pessoa nova que cada Emitente convida e que aceita."""
		ator = self.logado()
		for emitente in emitentes:
			self.ok(emitente, f"{CONTADOR}.convidar", {"cpf": ator.cpf, "email": ator.email})
		for convite in self.ok(ator, f"{CONTADOR}.meus")["convites"]:
			self.ok(ator, f"{CONTADOR}.aceitar", {"acesso": convite["name"]})
		return ator

	def acesso(self, ator, emitente):
		return next(e for e in self.ok(ator, f"{CONTADOR}.meus")["emitentes"] if e["emitente"] == emitente)

	def por_chave(self, ator, emitente, dias=30):
		"""O sistema do contador: sem sessão, só com a chave de API."""
		chave = self.ok(ator, f"{CONTADOR}.criar_chave", {
			"acesso": self.acesso(ator, emitente)["name"], "vence_em": str(add_days(getdate(), dias)),
		})  # fmt: skip
		return SimpleNamespace(
			cliente=get_test_client(), ip=ator.ip, chave=chave["chave"], name=chave["name"],
			cabecalhos={"X-Chave-do-Contador": chave["chave"]},
		)  # fmt: skip

	@property
	def mes(self):
		return str(getdate())[:7]


class TestContador(ComContador):
	def test_convidado_aceita_e_ve_e_baixa_os_documentos_do_emitente(self):
		nota = frappe.get_doc("Nota", self.autorizada())
		eu = nota.emitente
		contador = self.contador_de(self.eu)

		lista = self.ok(contador, f"{LER}.documentos", emitente=eu, mes=self.mes)
		self.assertEqual({(d["tipo"], d["chave"]) for d in lista}, {(d.tipo, d.chave) for d in nota.documentos})
		cte = next(d for d in nota.documentos if d.tipo == "CT-e")

		xml = self.http(contador, f"{LER}.baixar", emitente=eu, chave=cte.chave, formato="xml")
		self.assertIn(b"<protCTe", xml.data)
		self.assertIn(f"CTe-{cte.chave}.xml", xml.headers["Content-Disposition"])

	def test_pdf_do_autorizado_e_do_encerrado_e_so_xml_do_cancelado(self):
		if not pango():
			self.skipTest("sem o Pango")
		nota = self.pedir(self.autorizada(), "Encerrar")
		contador = self.contador_de(self.eu)
		for d in nota.documentos:
			pdf = self.http(contador, f"{LER}.baixar", emitente=nota.emitente, chave=d.chave, formato="pdf")
			self.assertTrue(pdf.data.startswith(b"%PDF"), d.tipo)
		cancelada = self.pedir(self.autorizada(), "Cancelar", justificativa=test_eventos.JUSTIFICATIVA)
		chave = cancelada.documentos[0].chave
		self.assertEqual(self.http(contador, f"{LER}.baixar", emitente=nota.emitente, chave=chave, formato="pdf").status_code, 417)
		self.assertEqual(self.http(contador, f"{LER}.baixar", emitente=nota.emitente, chave=chave, formato="xml").status_code, 200)

	def eventos(self, ator, emitente):
		"""[(ação, pessoa, mudança)] da trilha daquele acesso, do mais velho ao mais novo."""
		nomes = frappe.get_all(
			"Evento de Auditoria", {"referencia_tipo": ACESSO, "referencia_nome": self.acesso(ator, emitente)["name"]},
			pluck="name", order_by="name",
		)  # fmt: skip
		docs = [frappe.get_doc("Evento de Auditoria", n) for n in nomes]
		return [(d.acao, d.pessoa, json.loads(d.mudanca or "{}")) for d in docs]

	def test_toda_leitura_e_download_fica_na_trilha_com_quem_leu(self):
		nota = frappe.get_doc("Nota", self.autorizada())
		contador = self.contador_de(self.eu)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": contador.cpf})
		chave = nota.documentos[0].chave
		sistema = self.por_chave(contador, nota.emitente)
		for quem in (contador, sistema):
			antes = len(self.eventos(contador, nota.emitente))
			self.ok(quem, f"{LER}.documentos", emitente=nota.emitente, mes=self.mes)
			self.ok(quem, f"{LER}.baixar", emitente=nota.emitente, chave=chave)
			self.ok(quem, f"{LER}.zip_do_mes", emitente=nota.emitente, mes=self.mes)
			self.ok(quem, f"{LER}.relacao_do_mes", emitente=nota.emitente, mes=self.mes)
			novos = self.eventos(contador, nota.emitente)[antes:]
			self.assertEqual([e[0] for e in novos], ["Contador viu os documentos"] + 3 * ["Contador baixou documento"])
			self.assertEqual({e[1] for e in novos}, {pessoa})
			self.assertEqual({e[2].get("chave_de_api") for e in novos}, {getattr(quem, "name", None)})
			self.assertEqual(novos[1][2]["arquivo"], f"CTe-{chave}.xml")
		prazos = frappe.get_all("Dados do Evento", {"usuario": contador.usuario, "mudanca": ["like", "%arquivo%"]}, pluck="apagar_em")
		self.assertEqual({getdate(p) for p in prazos}, {getdate(add_months(getdate(), 6))})  # leitura é acesso
		self.assertEqual(auditoria.verificar_cadeia(), [])

	def test_zip_e_relacao_do_mes(self):
		nota = self.pedir(self.autorizada(), "Encerrar")
		contador = self.contador_de(self.eu)
		pacote = self.http(contador, f"{LER}.zip_do_mes", emitente=nota.emitente, mes=self.mes)
		nomes = zipfile.ZipFile(io.BytesIO(pacote.data)).namelist()
		self.assertEqual(
			sorted(n.split("-")[0] for n in nomes), ["CTe", "MDFe", "procEvento"]
		)
		relacao = self.http(contador, f"{LER}.relacao_do_mes", emitente=nota.emitente, mes=self.mes)
		self.assertIn(f"documentos-{self.mes}.xlsx", relacao.headers["Content-Disposition"])
		cabecalho, *resto = read_xlsx_file_from_attached_file(fcontent=relacao.data)
		linhas = {linha[0]: dict(zip(cabecalho, linha, strict=True)) for linha in resto}
		cte = next(d for d in nota.documentos if d.tipo == "CT-e")
		self.assertEqual(linhas["CT-e"]["Chave"], cte.chave)
		self.assertEqual(linhas["CT-e"]["Valor do serviço"], 1500)
		self.assertEqual(linhas["CT-e"]["Origem"], "Goiânia/GO")
		self.assertEqual((linhas["MDF-e"]["Situação"], linhas["MDF-e"]["Valor do serviço"]), ("Encerrado", None))
		vazio = self.http(contador, f"{LER}.relacao_do_mes", emitente=nota.emitente, mes="2020-01")
		self.assertEqual(vazio.status_code, 417)

	def test_retirado_perde_o_acesso_na_hora_na_sessao_no_app_e_na_chave(self):
		emitente = frappe.get_doc("Nota", self.autorizada()).emitente
		contador = self.contador_de(self.eu)
		app, sistema = self.no_app(contador), self.por_chave(contador, emitente)
		ler = lambda quem: self.http(quem, f"{LER}.documentos", emitente=emitente, mes=self.mes).status_code  # noqa: E731
		self.assertEqual([ler(q) for q in (contador, app, sistema)], [200, 200, 200])

		lista = self.ok(self.eu, f"{CONTADOR}.contadores")
		self.assertEqual([(c["cpf"], c["email"], c["situacao"]) for c in lista], [(contador.cpf, contador.email, "Ativo")])
		self.assertEqual(self.ok(self.eu, f"{CONTADOR}.retirar", {"acesso": lista[0]["name"]}), [])

		self.assertEqual([ler(q) for q in (contador, app, sistema)], [403, 403, 401])
		# Convidado de novo, volta a ler; a chave antiga não volta com ele.
		self.ok(self.eu, f"{CONTADOR}.convidar", {"cpf": contador.cpf, "email": contador.email})
		self.assertEqual(ler(contador), 403)  # convite não é acesso
		self.ok(contador, f"{CONTADOR}.aceitar", {"acesso": lista[0]["name"]})
		self.assertEqual([ler(q) for q in (contador, app, sistema)], [200, 200, 401])

	def test_chave_aparece_uma_vez_e_nao_fica_em_claro_em_lugar_nenhum(self):
		emitente = self.emitente().name
		contador = self.contador_de(self.eu)
		sistema = self.por_chave(contador, emitente)
		self.assertGreater(len(sistema.chave), 40)
		self.ok(sistema, f"{LER}.documentos", mes=self.mes)
		self.assertNotIn(sistema.chave, json.dumps(self.acesso(contador, emitente)))
		frappe.cache.delete_value("insert_queue_for_Error Log")  # os 403 dos outros testes: o save_to_db para em 10 mil, e este não chegaria
		falha = f"falha na conferência {sistema.name}"  # só desta rodada: a de outra não serve de prova
		with patch("rota.nucleo.contador.getdate", side_effect=RuntimeError(falha)):  # erro 500 com a chave na mão
			self.assertEqual(self.http(sistema, f"{LER}.documentos", mes=self.mes).status_code, 500)
		self.ok(contador, f"{CONTADOR}.revogar_chave", {"chave": sistema.name})
		self.assertEqual(self.http(sistema, f"{LER}.documentos", mes=self.mes).status_code, 401)
		self.assertEqual(self.acesso(contador, emitente)["chaves"], [])

		save_to_db()  # o Error Log espera no Redis até o scheduler
		colunas = frappe.db.sql(
			"""select table_name, column_name from information_schema.columns where table_schema = database()
			and data_type in ('varchar', 'text', 'mediumtext', 'longtext', 'json')""",
		)  # fmt: skip
		por_tabela = {}
		for tabela, coluna in colunas:
			por_tabela.setdefault(tabela, []).append(f"ifnull(`{coluna}`, '') like %(chave)s")
		com_a_chave = [
			tabela for tabela, onde in por_tabela.items()
			if frappe.db.sql(f"select 1 from `{tabela}` where {' or '.join(onde)} limit 1", {"chave": f"%{sistema.chave}%"})
		]  # fmt: skip
		self.assertEqual(com_a_chave, [])
		erro = frappe.get_last_doc("Error Log", {"error": ["like", f"%{falha}%"]}).error
		self.assertRegex(erro, r"chave_secret = \*+")  # o log guarda as variáveis, e esta sai tapada
		for log in Path(frappe.get_site_path("logs")).glob("*.log"):
			self.assertNotIn(sistema.chave, log.read_text(errors="ignore"), log.name)

	def test_chave_vence_no_fim_do_dia_marcado(self):
		emitente = self.emitente().name
		contador = self.contador_de(self.eu)
		sistema = self.por_chave(contador, emitente, dias=0)
		self.ok(sistema, f"{LER}.documentos", mes=self.mes)
		with patch("rota.nucleo.contador.getdate", lambda *dia: getdate(*dia) if dia else add_days(getdate(), 1)):
			self.assertEqual(self.http(sistema, f"{LER}.documentos", mes=self.mes).status_code, 401)
		ontem = {"acesso": self.acesso(contador, emitente)["name"], "vence_em": str(add_days(getdate(), -1))}
		self.assertEqual(self.http(contador, f"{CONTADOR}.criar_chave", ontem).status_code, 417)

	def test_chave_so_le_os_documentos_do_emitente_dela(self):
		outro = self.tac_cnpj()
		contador = self.contador_de(self.eu, outro)
		sistema = self.por_chave(contador, self.emitente().name)
		self.assertEqual(self.http(sistema, f"{LER}.documentos", mes=self.mes, emitente=self.emitente(outro).name).status_code, 403)
		self.assertEqual(self.http(sistema, f"{LER}.documentos", {"mes": self.mes}).status_code, 403)  # POST não existe
		for metodo in (f"{CONTADOR}.meus", f"{CONTADOR}.contadores", "rota.emissor.notas.listar", "rota.nucleo.conta.antes_de_excluir"):
			self.assertIn(self.http(sistema, metodo).status_code, (401, 403), metodo)
		self.assertIn(self.http(sistema, f"{CONTADOR}.criar_chave", {"acesso": self.acesso(contador, self.emitente().name)["name"], "vence_em": self.mes}).status_code, (401, 403))
		# A chave não abre sessão: sem ela, o mesmo cliente volta a ser um visitante.
		self.ok(sistema, f"{LER}.documentos", mes=self.mes)
		sistema.cabecalhos = {}
		self.assertEqual(self.http(sistema, "frappe.auth.get_logged_user").status_code, 403)
		self.assertEqual(self.http(sistema, f"{LER}.documentos", mes=self.mes, emitente=self.emitente().name).status_code, 403)

	def test_chave_cai_se_a_plataforma_desliga_o_usuario(self):
		sistema = self.por_chave(contador := self.contador_de(self.eu), self.emitente().name)
		frappe.db.set_value("User", contador.usuario, "enabled", 0)
		self.assertEqual(self.http(sistema, f"{LER}.documentos", mes=self.mes).status_code, 401)

	def test_contador_de_varios_emitentes_nao_mistura_e_nao_le_quem_nao_convidou(self):
		meu = frappe.get_doc("Nota", self.autorizada())
		gestor = self.gestor()
		da_empresa = self.processar(self.nota_da_empresa(gestor), gestor)
		self.assertEqual(da_empresa.situacao, "Autorizada", da_empresa.motivo_situacao)
		contador, so_da_empresa = self.contador_de(self.eu, gestor), self.contador_de(gestor)

		chaves = lambda nota: {d.chave for d in nota.documentos}  # noqa: E731
		for nota in (meu, da_empresa):
			lista = self.ok(contador, f"{LER}.documentos", emitente=nota.emitente, mes=self.mes)
			self.assertEqual({d["chave"] for d in lista}, chaves(nota))
			pacote = zipfile.ZipFile(io.BytesIO(self.http(contador, f"{LER}.zip_do_mes", emitente=nota.emitente, mes=self.mes).data))
			self.assertEqual({n.split("-")[-1].removesuffix(".xml") for n in pacote.namelist()}, chaves(nota))
		# O documento de um pedido com o Emitente do outro não sai, mesmo atendendo os dois.
		trocado = self.http(contador, f"{LER}.baixar", emitente=meu.emitente, chave=da_empresa.documentos[0].chave)
		self.assertEqual(trocado.status_code, 404)

		for acao, dados in (
			("documentos", {"mes": self.mes}), ("zip_do_mes", {"mes": self.mes}), ("relacao_do_mes", {"mes": self.mes}),
			("baixar", {"chave": meu.documentos[0].chave}),
		):  # fmt: skip
			for quem in (so_da_empresa, self.logado(), SimpleNamespace(cliente=get_test_client(), ip=self.ip)):
				self.assertEqual(self.http(quem, f"{LER}.{acao}", emitente=meu.emitente, **dados).status_code, 403, acao)
				self.assertEqual(self.http(quem, f"{LER}.{acao}", **dados).status_code, 403, acao)
		self.assertEqual([e["emitente"] for e in self.ok(so_da_empresa, f"{CONTADOR}.meus")["emitentes"]], [da_empresa.emitente])

	def test_a_api_generica_do_frappe_nao_mostra_nada_ao_contador(self):
		nota = frappe.get_doc("Nota", self.autorizada())
		contador = self.contador_de(self.eu)
		sistema = self.por_chave(contador, nota.emitente)
		self.assertEqual(set(frappe.get_roles(contador.usuario)), {"All", "Guest"})
		do_app = frappe.get_all("DocType", {"module": ["in", frappe.get_module_list("rota")], "issingle": 0}, pluck="name")
		self.assertIn("Nota", do_app)
		self.assertIn("Carga", do_app)
		self.assertEqual(self.http(self.eu, "../resource/Nota").status_code, 200)  # o caminho do teste é o de verdade
		for quem in (contador, sistema):
			for doctype in do_app:
				self.assertIn(self.http(quem, f"../resource/{doctype}").status_code, (401, 403), doctype)
				lista = self.http(quem, "frappe.client.get_list", doctype=doctype, parent="Nota")
				self.assertIn(lista.status_code, (401, 403), doctype)
			self.assertIn(self.http(quem, f"../resource/Nota/{nota.name}").status_code, (401, 403))
			self.assertIn(self.http(quem, "rota.emissor.emissao.ler", nota=nota.name).status_code, (401, 403))
			self.assertIn(self.http(quem, "rota.emissor.emissao.baixar", nota=nota.name, tipo="CT-e", formato="xml").status_code, (401, 403))

	def test_convite_so_vale_para_quem_entra_com_o_cpf_e_o_email_dele(self):
		contador, curioso = self.logado(), self.logado()
		self.ok(self.eu, f"{CONTADOR}.convidar", {"cpf": contador.cpf, "email": f"outro-{contador.email}"})
		self.emails.append(f"outro-{contador.email}")
		convite = self.ok(contador, f"{CONTADOR}.meus")["convites"][0]["name"]
		self.assertEqual(self.http(contador, f"{CONTADOR}.aceitar", {"acesso": convite}).status_code, 417)
		self.assertEqual(self.http(curioso, f"{CONTADOR}.aceitar", {"acesso": convite}).status_code, 404)
		self.assertEqual(self.http(curioso, f"{CONTADOR}.retirar", {"acesso": convite}).status_code, 417)  # não é Emitente
		self.assertEqual(self.http(self.tac_cnpj(), f"{CONTADOR}.retirar", {"acesso": convite}).status_code, 404)
		texto = frappe.db.get_value("E-mail Simulado", {"destino": f"outro-{contador.email}"}, "texto")
		self.assertIn("/emissor/entrar", texto)

	def test_na_empresa_quem_convida_e_o_gestor(self):
		gestor = self.gestor()
		operador = self.convidado(gestor)
		contador = self.contador_de(gestor)
		self.assertEqual(self.http(operador, f"{CONTADOR}.contadores").status_code, 403)
		self.assertEqual(self.http(operador, f"{CONTADOR}.convidar", {"cpf": contador.cpf, "email": contador.email}).status_code, 403)
		emitente = frappe.db.get_value("Empresa", gestor.empresa, "emitente")
		self.assertEqual(self.acesso(contador, emitente)["razao_social"], "TRANSPORTADORA FICTICIA LTDA")

	def test_excluir_a_conta_encerra_os_acessos_dados_e_recebidos(self):
		outro = self.tac_cnpj()
		meu, dele = self.emitente().name, self.emitente(outro).name
		contador = self.contador_de(self.eu, outro)
		no_meu, no_dele = self.por_chave(contador, meu), self.por_chave(contador, dele)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		self.ok(self.eu, "rota.nucleo.conta.excluir", {})
		self.cpf_de_volta(pessoa)
		self.assertEqual([e["emitente"] for e in self.ok(contador, f"{CONTADOR}.meus")["emitentes"]], [dele])
		self.assertEqual(self.http(no_meu, f"{LER}.documentos", mes=self.mes).status_code, 401)
		self.ok(no_dele, f"{LER}.documentos", mes=self.mes)

		pessoa = frappe.db.get_value("Pessoa", {"cpf": contador.cpf})
		self.ok(contador, "rota.nucleo.conta.excluir", {})
		self.cpf_de_volta(pessoa)
		self.assertEqual(self.http(no_dele, f"{LER}.documentos", mes=self.mes).status_code, 401)
		self.assertEqual(self.ok(outro, f"{CONTADOR}.contadores"), [])
		self.assertEqual(frappe.get_all(ACESSO, {"cpf": contador.cpf}), [])  # o CPF e o e-mail saem com a conta

	def test_retomada_da_conta_do_contador_derruba_as_chaves_do_intruso(self):
		emitente = self.emitente().name
		contador = self.contador_de(self.eu)
		sistema = self.por_chave(contador, emitente)
		dono = SimpleNamespace(cliente=get_test_client(), ip=novo_ip(), email=f"dono-{contador.email}")
		self.emails.append(dono.email)
		pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, cpf=contador.cpf)).decode()
		self.ok(dono, "rota.nucleo.retomada.retomar", {"cpf": contador.cpf, "email": dono.email, "pfx_secret": pfx, "password": SENHA})
		self.ok(dono, "rota.nucleo.retomada.confirmar", {"cpf": contador.cpf, "codigo": self.codigo_recebido(dono.email)})
		self.assertEqual(self.http(sistema, f"{LER}.documentos", mes=self.mes).status_code, 401)
		self.ok(dono, f"{LER}.documentos", mes=self.mes, emitente=emitente)
