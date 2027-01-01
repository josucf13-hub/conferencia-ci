"""O histórico do Frappe não entrega à outra parte o que o nível do campo esconde (revisão final, B1).

Rodar: bench --site rota.localhost run-tests --app rota --module rota.frete.test_historico
"""

import json
from unittest.mock import patch
from urllib.parse import urlencode

import frappe
from frappe.permissions import add_permission, reset_perms
from frappe.utils import get_test_client

from rota.frete import complementar, papel
from rota.frete.test_entidade import ComEntidade
from rota.frete.test_entrega import ComRecebedor
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_produtor_rural import ComProdutor
from rota.nucleo import contador, papel as papel_do_desk
from rota.nucleo.plano import patrocinio
from rota.nucleo.test_entrar import gerar_cpf

SEGREDO = "SEGREDO DO HISTORICO"
FORM = "frappe.desk.form"
LEITOR = "Leitor de Teste do Histórico"


class TestHistorico(ComProdutor, ComRecebedor, ComMotorista, ComEntidade):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Version", {"data": ["like", f"%{SEGREDO}%"]})
		frappe.db.delete("Comment", {"content": ["like", f"%{SEGREDO}%"]})
		frappe.db.delete("Communication", {"subject": SEGREDO})
		frappe.db.delete("Patrocinador", {"entidade": self.raiz})
		frappe.db.delete("Custom DocPerm", {"role": LEITOR})
		reset_perms("Carga")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a limpeza de cima começa desfazendo o que não foi gravado
		super().tearDown()

	def com_historico(self):
		"""{DocType: registro} de todo DocType nosso que guarda histórico e tem registro, já com o que a tela do Desk junta."""
		registros = {}
		for doctype in frappe.get_all("DocType", {"module": ["in", ["Nucleo", "Emissor", "Frete"]], "track_changes": 1, "istable": 0}, pluck="name"):
			nome = doctype if frappe.get_meta(doctype).issingle else frappe.db.get_value(doctype, {}, "name", order_by="creation desc")
			registros[doctype] = nome or "nenhum"
			if not nome:
				continue
			onde = {"reference_doctype": doctype, "reference_name": nome}
			# O Frappe não grava Version em teste; o formato é o do `Version.update_version_info`.
			frappe.get_doc({"doctype": "Version", "ref_doctype": doctype, "docname": nome, "data": json.dumps({"changed": [["owner", SEGREDO, "x"]]})}).insert()
			frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "content": SEGREDO, **onde}).insert()
			frappe.get_doc({"doctype": "Communication", "subject": SEGREDO, "content": SEGREDO, "sent_or_received": "Sent", **onde}).insert()
		return registros

	def portas(self, doctype, nome):
		"""{porta: caminho} de tudo que devolve o histórico ou o que vem junto dele."""
		do_registro = json.dumps([["docname", "=", nome]])
		versao = frappe.db.get_value("Version", {"ref_doctype": doctype, "docname": nome}, "name", order_by="creation desc")
		chamada = lambda metodo, **q: f"/api/method/{metodo}?{urlencode(q)}"  # noqa: E731
		return {
			"getdoc": chamada(f"{FORM}.load.getdoc", doctype=doctype, name=nome),
			"getdoc, v1 com sobra no caminho": f"/api/method/{FORM}.load.getdoc/x?{urlencode({'doctype': doctype, 'name': nome})}",
			"getdoc, v2": f"/api/v2/method/{FORM}.load.getdoc?{urlencode({'doctype': doctype, 'name': nome})}",
			"get_docinfo": chamada(f"{FORM}.load.get_docinfo", doctype=doctype, name=nome),
			"get_docinfo, v2": f"/api/v2/method/{FORM}.load.get_docinfo?{urlencode({'doctype': doctype, 'name': nome})}",
			"comunicações": chamada(f"{FORM}.load.get_communications", doctype=doctype, name=nome),
			"linha do tempo": chamada(f"{FORM}.activity.get_activity_timeline", doctype=doctype, name=nome),
			"Version, v1": f"/api/resource/Version?{urlencode({'fields': json.dumps(['data']), 'filters': do_registro})}",
			"Version, v2": f"/api/v2/document/Version?{urlencode({'fields': json.dumps(['data']), 'filters': do_registro})}",
			"Version pelo nome, v1": f"/api/resource/Version/{versao}",
			"Version pelo nome, v2": f"/api/v2/document/Version/{versao}",
			"Version, client.get": chamada("frappe.client.get", doctype="Version", name=versao),
			"Version, client.get_value": chamada("frappe.client.get_value", doctype="Version", fieldname="data", filters=do_registro),
			"Version, relatório": chamada("frappe.desk.reportview.get", doctype="Version", fields=json.dumps(["data"]), filters=do_registro),
			"Version, busca": chamada("frappe.utils.diff.version_query", doctype="Version", txt="", searchfield="name", start=0, page_len=20, filters=json.dumps({"docname": nome, "ref_doctype": doctype})),
			"Version, exportação": chamada("frappe.desk.reportview.export_query", doctype="Version", file_format_type="CSV", fields=json.dumps(["`tabVersion`.`data`"]), filters=do_registro, title="x"),
			"Version, exportação de dados": chamada("frappe.core.doctype.data_export.exporter.export_data", doctype="Version", with_data=1, select_columns=json.dumps({"Version": ["name", "data"]}), filters=do_registro, file_type="CSV"),
			"Version, diferença": chamada("frappe.utils.diff.get_version_diff", from_version=versao, to_version=versao, fieldname="owner"),
			"Comment, v1": f"/api/resource/Comment?{urlencode({'fields': json.dumps(['content']), 'filters': json.dumps([['reference_name', '=', nome]])})}",
			"Comment, relatório": chamada("frappe.desk.reportview.get", doctype="Comment", fields=json.dumps(["content"]), filters=json.dumps([["reference_name", "=", nome]])),
			"Communication, v1": f"/api/resource/Communication?{urlencode({'fields': json.dumps(['subject']), 'filters': json.dumps([['reference_name', '=', nome]])})}",
			"busca geral": chamada("frappe.utils.global_search.search", text=SEGREDO),
			"impressão": f"/printview?{urlencode({'doctype': doctype, 'name': nome})}",
		}  # fmt: skip

	def pessoas(self, v):
		outro = self.outro_tac()
		self.segundo_caminhao()
		motorista = self.motorista(self.eu)
		produtor = self.produtor()
		recebedor = self.recebe(v)
		patrocinio.patrocinador({"entidade": self.raiz}, self.admin.email)
		do_contador = self.logado()
		self.como(self.eu, contador.convidar, do_contador.cpf, do_contador.email)
		self.como(do_contador, contador.aceitar, self.como(do_contador, contador.meus)["convites"][0]["name"])
		pessoas = {
			"Empresa que contratou": self.empresa, "outra Empresa": self.gestor(), "Transportadora": self.transportadora(4),
			"Caminhoneiro do Frete": self.eu, "outro Caminhoneiro": outro, "Motorista": motorista, "Recebedor": recebedor,
			"Produtor rural": produtor, "admin de Entidade e Patrocinador": self.admin, "Contador convidado": do_contador,
			"quem não entrou": frappe._dict(cliente=get_test_client(), ip="203.0.113.9"),
		}  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login, a API e a fila leem por outra conexão
		return pessoas

	def test_quem_usa_so_o_app_nao_recebe_o_historico_por_porta_nenhuma(self):
		v = self.pronta()
		# A gravação de verdade: o condutor muda, como no aceite do motorista e na troca dele.
		frete, antigo = frappe.get_doc("Frete", v["frete"]), gerar_cpf()
		frete.condutor_cpf = antigo
		frete.save(ignore_permissions=True, ignore_version=False)
		registros = self.com_historico()
		for doctype in ("Frete", "Viagem", "Carga", "Registro da Parada", "Nota"):
			self.assertNotEqual(registros[doctype], "nenhum", doctype)
		pessoas = self.pessoas(v)
		self.conferir_o_preparo(v, antigo, pessoas)

		com_cpf, vazou, abertas = {}, {}, {}
		for quem, ator in pessoas.items():
			for doctype, nome in registros.items():
				portas = self.portas(doctype, nome)
				if doctype not in ("Frete", "Viagem", "Carga", "Nota"):
					portas = {p: c for p, c in portas.items() if p in ("getdoc", "get_docinfo")}
				for porta, caminho in portas.items():
					resposta = self.pela_api(ator, caminho)
					if doctype == "Frete" and (trecho := self.cpf_na_resposta(resposta.text, antigo, ator)):
						com_cpf[f"{porta}: Frete a {quem}"] = trecho
					if SEGREDO in resposta.text:
						vazou.setdefault(porta, set()).add(f"{doctype} a {quem}")
					elif porta.startswith("get") and resposta.status_code != 403:
						abertas.setdefault(porta, set()).add(f"{doctype} a {quem}")
		self.assertEqual(com_cpf, {})
		self.assertEqual(vazou, {})
		self.assertEqual(abertas, {})

	def conferir_o_preparo(self, v, antigo, pessoas):
		"""Sem isto, um preparo quebrado passaria por "não vazou": o CPF está mesmo no histórico, cada um entrou, e os dois lados leem o Frete."""
		gravadas = frappe.get_all("Version", {"ref_doctype": "Frete", "docname": v["frete"]}, pluck="data")
		self.assertTrue(any("condutor_cpf" in x and antigo in x for x in gravadas), "preparo: o CPF não foi ao histórico")
		for quem, ator in pessoas.items():
			entrou = self.pela_api(ator, "/api/method/frappe.auth.get_logged_user")
			self.assertEqual(entrou.status_code, 403 if quem == "quem não entrou" else 200, f"preparo: {quem}")
		for quem in ("Empresa que contratou", "Caminhoneiro do Frete"):
			self.assertTrue(self.le_pela_api(pessoas[quem], "Frete", v["frete"]), f"preparo: {quem} não lê o Frete")

	def cpf_na_resposta(self, texto, antigo, ator):
		"""O trecho com o CPF de quem dirigia, ou com o de quem dirige se não for a própria pessoa."""
		for cpf in (antigo, *([] if ator is self.eu else [self.eu.cpf])):
			if (i := texto.find(cpf)) >= 0:
				return texto[max(0, i - 40) : i + 11]
		return None

	def test_a_subida_de_arquivo_nao_abre_o_historico_a_quem_so_usa_o_app(self):
		"""`upload_file` chama a função do campo `method` sem passar pela troca de `hooks.py`. Hoje sem argumentos: o Frappe novo que
		os passar não pode abrir a porta calado."""
		v = self.pronta()
		frete, antigo = frappe.get_doc("Frete", v["frete"]), gerar_cpf()
		frete.condutor_cpf = antigo
		frete.save(ignore_permissions=True, ignore_version=False)
		self.com_historico()
		pessoas = {"Empresa que contratou": self.empresa, "Caminhoneiro do Frete": self.eu}
		self.conferir_o_preparo(v, antigo, pessoas)
		registro = {"doctype": "Frete", "name": v["frete"]}
		campos = {**registro, "docname": v["frete"], "doc": json.dumps(registro), "action": "Save"}
		formas = {"anexo ao Frete": campos, "anexo a registro novo": {**campos, "docname": "novo-1"}, "sem DocType": {k: x for k, x in campos.items() if k != "doctype"}}
		subir = lambda ator, metodo, dados: self.pela_api(ator, "/api/method/upload_file", {**dados, "method": metodo})  # noqa: E731
		for quem, ator in pessoas.items():
			chegou = subir(ator, "frappe.auth.get_logged_user", formas["sem DocType"])
			self.assertEqual((chegou.status_code, chegou.json["message"]), (200, ator.usuario), "preparo: o campo `method` não é mais chamado")
			for metodo in frappe.get_hooks("override_whitelisted_methods"):
				for forma, dados in formas.items():
					texto = subir(ator, metodo, dados).text
					with self.subTest(quem=quem, metodo=metodo, forma=forma):
						self.assertNotIn(SEGREDO, texto)
						self.assertIsNone(self.cpf_na_resposta(texto, antigo, ator))
						self.assertNotIn('"docinfo"', texto)

	def test_o_complemento_do_frete_nao_sai_a_quem_nao_ve_o_nivel_dele(self):
		"""O servidor relê `complementos`, de nível 1, para somar o pagamento (A1); o campo não pode ir junto na resposta."""
		v = self.pronta()
		self.segundo_caminhao()
		motorista, recebedor = self.motorista(self.eu), self.recebe(v)
		frappe.db.set_value("Viagem", v["name"], {"motorista": motorista.motorista, "condutor": frappe.db.get_value("Pessoa", {"cpf": motorista.cpf})})
		linha = {"referencia": "COMPLEMENTO-QUE-NAO-SAI/1", "original": "x", "grupos": {}, "valor": 777.77, "emitir_ate": "2031-02-03 04:05:06"}
		frappe.db.set_value("Frete", v["frete"], "complementos", json.dumps([linha]))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a API lê por outra conexão
		self.assertEqual(complementar.referencias_do_frete(frappe._dict(name=v["frete"])), [linha["referencia"]])
		chamada = lambda metodo, **q: f"/api/method/rota.frete.{metodo}?{urlencode(q)}"  # noqa: E731
		portas = {
			"viagem.abrir": chamada("viagem.abrir", frete=v["frete"]), "contratacao.meus": chamada("contratacao.meus"),
			"contratacao.da_carga": chamada("contratacao.da_carga", carga=frappe.db.get_value("Frete", v["frete"], "carga")), "ciot.abrir": chamada("ciot.abrir", frete=v["frete"]),
			"pagamento.meus": chamada("pagamento.meus"), "atribuicao.minhas": chamada("atribuicao.minhas"), "recebedor.minhas": chamada("recebedor.minhas"),
			"Frete pela API": f"/api/resource/Frete/{v['frete']}", "Fretes pela API": f"/api/resource/Frete?{urlencode({'fields': json.dumps(['*'])})}",
		}  # fmt: skip
		pessoas = {"Motorista": motorista, "Recebedor": recebedor, "Empresa": self.empresa, "Caminhoneiro": self.eu}
		abriu = set()
		for quem, ator in pessoas.items():
			for porta, caminho in portas.items():
				resposta = self.pela_api(ator, caminho, {} if porta in ("viagem.abrir", "ciot.abrir") else None)  # estas duas são POST
				if resposta.status_code == 200:
					abriu.add((quem, porta))
				with self.subTest(quem=quem, porta=porta):
					self.assertNotIn("COMPLEMENTO-QUE-NAO-SAI", resposta.text)
					self.assertNotIn("777.77", resposta.text)
		self.assertLessEqual({("Motorista", "viagem.abrir"), ("Recebedor", "recebedor.minhas"), ("Empresa", "pagamento.meus"), ("Caminhoneiro", "pagamento.meus")}, abriu)

	def test_toda_porta_do_formulario_do_desk_passa_pela_trava(self):
		"""O Frappe novo que trouxer outra porta nestes módulos tem de ser olhado aqui."""
		sem_historico = {"load.getdoctype", "document_follow.unfollow_document"}  # o desenho do DocType; deixar de seguir
		trocadas = frappe.get_hooks("override_whitelisted_methods")
		for modulo in ("load", "activity", "save", "document_follow"):
			for nome, funcao in vars(frappe.get_module(f"{FORM}.{modulo}")).items():
				if callable(funcao) and funcao in frappe.whitelisted and funcao.__module__ == f"{FORM}.{modulo}" and f"{modulo}.{nome}" not in sem_historico:
					self.assertIn(f"{FORM}.{modulo}.{nome}", trocadas)

	def test_no_desk_cada_um_ve_no_historico_so_o_que_o_nivel_dele_permite(self):
		carga = frappe.get_doc("Carga", self.publicar()["name"])
		carga.produto = "Produto que todos veem"
		carga.prioridade_ate = "2031-02-03 04:05:06"  # nível 1
		carga.paradas[0].update({"latitude": -11.111111, "endereco": "Rua que todos veem"})  # a latitude é nível 1
		carga.append("paradas", {**self.paradas()[1], "ordem": 3, "latitude": -12.222222})
		carga.flags.ignore_validate = True
		carga.save(ignore_version=False)
		visivel = ("Produto que todos veem", "Rua que todos veem")
		# o histórico grava data e número no formato do site, que pode ser um ou outro
		segredos = (("2031-02-03", "03/02/2031"), ("-11.111111", "-11,111111"), ("-12.222222", "-12,222222"))
		escondido = [forma for formas in segredos for forma in formas]

		papel_do_desk.garantir(LEITOR, desk_access=1)
		add_permission("Carga", LEITOR, 0)
		leitor = frappe.get_doc({"doctype": "User", "email": f"{frappe.generate_hash(length=8)}@exemplo.com", "first_name": "Leitor", "send_welcome_email": 0}).insert()
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.delete_doc, "User", leitor.name, force=True)
		leitor.add_roles(LEITOR)

		def historico(usuario, porta):
			frappe.set_user(usuario)
			frappe.local.response = frappe._dict(docs=[])
			try:
				resposta = frappe.call(frappe.get_attr(frappe.override_whitelisted_method(f"{FORM}.{porta}")), doctype="Carga", name=carga.name)
				return frappe.as_json([resposta, frappe.response])
			finally:
				frappe.set_user("Administrator")

		with patch.object(papel, "_da_equipe", return_value=True):
			for porta in ("load.getdoc", "load.get_docinfo", "activity.get_activity_timeline"):
				texto = historico(leitor.name, porta)
				self.assertIn(visivel[0], texto, porta)
				self.assertIn(visivel[1], texto, porta)
				for valor in escondido:
					self.assertNotIn(valor, texto, porta)
		inteiro = historico("Administrator", "load.getdoc")  # a prova continua inteira para quem tem o nível
		for formas in (*segredos, *((v,) for v in visivel)):
			self.assertTrue(any(forma in inteiro for forma in formas), formas)
