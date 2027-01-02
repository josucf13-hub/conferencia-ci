"""Vínculo PAA e espelho do DFeDistPAA (#62): o que o autônomo vê e faz, pelo HTTP de verdade, o job que
lê o feed e o que quem assina recebe.

Fronteiras falsas só nos adaptadores do Simulado (DFeDistPAA, cifra com a chave local e e-mail), as
mesmas do app. O formato do arquivo de chaves e o do feed são suposições (ver rota/nucleo/vinculo_paa.py).
"""

import base64
import json
from types import SimpleNamespace
from urllib.parse import urljoin

import frappe
from cryptography.hazmat.primitives.asymmetric import rsa
from frappe.tests.test_api import make_request
from frappe.utils import add_to_date, get_datetime, get_test_client, get_url, now_datetime

from frappe.utils.password import check_password

from rota.nucleo import adaptadores, aparelho, auditoria, test_cadastro, vinculo_paa
from rota.nucleo.test_aparelho import PIN, Navegador
from rota.nucleo.test_certificado import capturar_logs
from rota.nucleo.test_entrar import Login, gerar_cpf

CONFIG = adaptadores.CONFIG
PES = vinculo_paa.Simulado


def gerar_chaves():
	return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def arquivo_de_chaves(chave):
	"""O arquivo do PES, como o RSA.ToXmlString(true) do .NET (suposição do formato), em base64."""
	n = chave.private_numbers()
	partes = {
		"Modulus": n.public_numbers.n, "Exponent": n.public_numbers.e, "P": n.p, "Q": n.q,
		"DP": n.dmp1, "DQ": n.dmq1, "InverseQ": n.iqmp, "D": n.d,
	}  # fmt: skip
	b64 = {k: base64.b64encode(v.to_bytes((v.bit_length() + 7) // 8)).decode() for k, v in partes.items()}
	xml = "<RSAKeyValue>" + "".join(f"<{k}>{v}</{k}>" for k, v in b64.items()) + "</RSAKeyValue>"
	return base64.b64encode(xml.encode()).decode(), b64["D"]


class TestVinculoPAA(Login):
	entrar = test_cadastro.TestCadastro.entrar

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(CONFIG, "paa_ativo", 1)
		self.zerar_feed()
		self.eu = self.entrar()
		self.eu.navegador = Navegador()
		self.tac_cpf(self.eu)
		self.chave = gerar_chaves()

	def tearDown(self):
		frappe.db.rollback()
		pessoas = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")
		vinculos = frappe.get_all("Vinculo PAA", {"cpf": ["in", self.cpfs]}, pluck="name")
		frappe.db.delete("__Auth", {"doctype": "Vinculo PAA", "name": ["in", vinculos]})
		frappe.db.delete("Vinculo PAA", {"name": ["in", vinculos]})
		frappe.db.delete("Emitente", {"pessoa": ["in", pessoas]})
		frappe.db.delete("Aparelho", {"pessoa": ["in", pessoas]})
		frappe.db.delete("Caminhoneiro", {"pessoa": ["in", pessoas]})
		self.zerar_feed()
		frappe.db.set_single_value(CONFIG, "paa_ativo", 0)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown do Login começa com rollback
		super().tearDown()

	def zerar_feed(self):
		frappe.db.delete("Vinculo Simulado")
		frappe.db.delete("Espelho PAA")
		frappe.db.set_single_value(vinculo_paa.CURSOR, {"ult_nsu": "0", "max_nsu": None, "proxima_leitura": None})
		frappe.db.commit()  # nosemgrep

	def tac_cpf(self, ator):
		frappe.db.rollback()  # ver a Pessoa que o login gravou
		pessoa = frappe.db.get_value("Pessoa", {"cpf": ator.cpf})
		frappe.get_doc(
			{"doctype": "Caminhoneiro", "pessoa": pessoa, "cpf": ator.cpf, "nome": "Zé do PAA", "caminho": "CNTA"}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep

	# --- o que o app faz ---

	def api(self, ator, metodo, **dados):
		caminho = metodo if "." in metodo else f"rota.nucleo.vinculo_paa.{metodo}"
		url = urljoin(get_url(), f"/api/method/{caminho}")
		cabecalhos = {"X-Forwarded-For": ator.ip, "User-Agent": "Teste/1.0"}
		if dados:
			resposta = make_request(ator.cliente.post, (url,), {"json": dados, "headers": cabecalhos})
		else:
			resposta = make_request(ator.cliente.get, (url,), {"headers": cabecalhos})
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição gravou
		return resposta

	def enviar(self, chave=None, ator=None, pin=PIN):
		ator = ator or self.eu
		arquivo, _ = arquivo_de_chaves(chave or self.chave)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão
		return self.api(ator, "enviar", arquivo_secret=arquivo, chave_aparelho=ator.navegador.publica(), pin_secret=pin)

	def meu(self, ator=None):
		return self.api(ator or self.eu, "meu_vinculo").json["message"]

	def erro(self, resposta):
		self.assertEqual(resposta.status_code, 417, resposta.text)
		return frappe.parse_json(json.loads(resposta.json["_server_messages"])[0])["message"]

	# --- o que a SVRS faz ---

	def pes_vincula(self, chave=None, cpf=None, cod_sit="1"):
		PES.vincular(cpf or self.eu.cpf, (chave or self.chave).public_key(), cod_sit=cod_sit)
		frappe.db.commit()  # nosemgrep

	def ler_feed(self):
		frappe.db.set_single_value(vinculo_paa.CURSOR, "proxima_leitura", None)  # o minuto do agendador
		vinculo_paa.ler_dfedistpaa()
		frappe.db.rollback()

	def emitente(self, ator=None):
		return frappe.db.get_value("Emitente", {"cpf": (ator or self.eu).cpf})

	def assuntos(self, ator=None):
		return frappe.get_all("E-mail Simulado", {"destino": (ator or self.eu).email}, pluck="assunto")

	# --- testes ---

	def test_arquivo_de_chaves_diferente_do_espelho_nao_libera_a_emissao(self):
		self.pes_vincula(gerar_chaves())  # a SVRS tem outra chave para este CPF
		self.ler_feed()

		resposta = self.enviar()

		self.assertIn("não é o que a SVRS tem para o seu CPF", self.erro(resposta))
		self.assertEqual(self.meu()["situacao"], "Sem vínculo")
		self.assertFalse(frappe.db.exists("Aparelho", {"chave_publica": self.eu.navegador.publica()}))

	def test_o_espelho_de_outro_cpf_responde_igual_ao_de_um_cpf_que_nao_esta_la(self):
		"""403 em um e 404 no outro diriam quem é vinculado à CNTA."""
		outro, fora = gerar_cpf(), gerar_cpf()
		frappe.get_doc({"doctype": "Espelho PAA", "cpf": outro, "situacao": "Ativo"}).insert(ignore_permissions=True)
		respostas = []
		frappe.set_user(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "usuario"))
		self.addCleanup(frappe.set_user, "Administrator")
		for cpf in (outro, fora):
			with self.assertRaises(Exception) as erro:
				frappe.client.get("Espelho PAA", cpf)
			respostas.append((type(erro.exception), str(erro.exception).replace(cpf, "")))
		self.assertEqual(*respostas)

	def test_arquivo_enviado_antes_do_feed_e_diferente_fica_nao_confere_e_nao_emite(self):
		self.assertEqual(self.enviar().status_code, 200)
		self.assertEqual(self.meu()["situacao"], "Chaves enviadas")

		self.pes_vincula(gerar_chaves())
		self.ler_feed()

		meu = self.meu()
		self.assertEqual(meu["situacao"], "Não confere")
		self.assertIn("não é o que a SVRS tem", meu["mensagem"])
		self.assertIn("O arquivo de chaves não conferiu", self.assuntos())
		with self.assertRaisesRegex(frappe.ValidationError, "não é o que a SVRS tem"):
			vinculo_paa.carregar(self.emitente(), "CT-e de teste")

	def test_cpf_ainda_nao_visto_fica_conferindo_e_ativa_na_proxima_leitura_sem_reenviar(self):
		self.ler_feed()  # feed vazio: 117
		resposta = self.enviar()
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(resposta.json["message"]["situacao"], "Chaves enviadas")
		self.assertEqual(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "situacao"), "Não verificada")
		self.assertTrue(frappe.db.exists("Aparelho", {"chave_publica": self.eu.navegador.publica(), "situacao": "Ativo"}))
		with self.assertRaisesRegex(frappe.ValidationError, "conferindo"):
			vinculo_paa.carregar(self.emitente(), "CT-e de teste")

		self.pes_vincula()
		self.ler_feed()

		meu = self.meu()
		self.assertEqual((meu["situacao"], meu["serie"]), ("Ativo", 970))
		self.assertIn("O seu vínculo com a CNTA está ativo", self.assuntos())
		self.assertEqual(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "situacao"), "Verificada")
		chave = vinculo_paa.carregar(self.emitente(), "CT-e de teste")
		self.assertEqual(chave.private_numbers(), self.chave.private_numbers())

	def test_com_o_espelho_ativo_o_envio_ja_libera_e_reenviar_de_outro_aparelho_troca_o_aparelho(self):
		self.pes_vincula()
		self.ler_feed()

		self.assertEqual(self.enviar().json["message"]["situacao"], "Ativo")
		vinculo = frappe.db.get_value("Emitente", self.emitente(), "vinculo_paa")
		anterior = self.eu.navegador.publica()
		self.eu.navegador = Navegador()
		self.assertEqual(self.enviar().json["message"]["situacao"], "Ativo")

		self.assertEqual(frappe.db.get_value("Emitente", self.emitente(), "vinculo_paa"), vinculo)
		self.assertEqual(frappe.db.get_value("Aparelho", {"chave_publica": anterior}, "situacao"), "Desconectado")
		self.assertEqual(frappe.db.get_value("Aparelho", {"chave_publica": self.eu.navegador.publica()}, "situacao"), "Ativo")
		aviso = frappe.get_last_doc("E-mail Simulado", {"destino": self.eu.email, "assunto": "Sua conta passou para outro aparelho"})
		self.assertIn("arquivo de chaves do PES foi enviado de outro aparelho", aviso.texto)
		self.assertNotIn("certificado", aviso.texto)

	def test_tac_cpf_informa_o_endereco_do_emitente_pela_tela_documentos(self):
		self.pes_vincula()
		self.ler_feed()
		self.enviar()
		endereco = {
			"logradouro": "Rua Fictícia", "numero": "20", "complemento": "Galpão 2", "bairro": "Centro",
			"codigo_municipio": "5208707", "municipio": "Goiânia", "uf": "GO",
		}  # fmt: skip

		def certificado(metodo, **dados):  # a mesma porta do caminhoneiro com CNPJ
			return self.api(self.eu, f"rota.nucleo.certificado.{metodo}", **dados)

		# Regime e série não vêm da tela no PAA (CRT 4 e a série do vínculo): o servidor ignora.
		resposta = certificado(
			"salvar_emitente", **{**endereco, "uf": "go"}, cep="74000-000", regime="1", serie_cte=5
		)
		self.assertEqual(resposta.status_code, 200, resposta.text)
		emitente = frappe.get_doc("Emitente", self.emitente())
		self.assertEqual({c: emitente.get(c) for c in endereco}, endereco)
		self.assertEqual((emitente.cep, emitente.regime or None, emitente.serie_cte), ("74000000", None, 970))
		self.assertEqual(certificado("meu_certificado").json["message"]["emitente"]["cep"], "74000000")

		self.assertIn("CEP", self.erro(certificado("salvar_emitente", cep="7400")))
		# O código IBGE sai da cidade e da UF (rota/nucleo/municipios.py); cidade fora da UF é recusada.
		self.assertIn("Não achamos Goiânia em MG", self.erro(certificado("salvar_emitente", uf="MG")))
		self.assertEqual(frappe.db.get_value("Emitente", self.emitente(), "cep"), "74000000")

	def test_reenviar_o_arquivo_de_chaves_destrava_e_troca_o_pin(self):
		self.pes_vincula()
		self.ler_feed()
		self.assertEqual(self.enviar().status_code, 200)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		frappe.db.set_value("Pessoa", pessoa, "pin_erros", aparelho.ERROS_DO_PIN)  # travado depois de 5 erros
		frappe.db.commit()  # nosemgrep

		self.eu.navegador = Navegador()
		self.assertEqual(self.enviar(pin="730418").status_code, 200)
		self.assertEqual(frappe.db.get_value("Pessoa", pessoa, "pin_erros"), 0)
		check_password(pessoa, "730418", "Pessoa", "pin", delete_tracker_cache=False)
		acoes = frappe.get_all("Evento de Auditoria", {"referencia_nome": pessoa, "acao": ["like", "PIN%"]}, pluck="acao", order_by="creation")
		self.assertEqual(acoes, ["PIN criado", "PIN destravado", "PIN trocado"])

	def test_vinculo_novo_substitui_o_anterior_que_fica_guardado_sem_a_chave(self):
		self.pes_vincula()
		self.ler_feed()
		self.enviar()
		anterior = frappe.db.get_value("Emitente", self.emitente(), "vinculo_paa")
		nova = gerar_chaves()
		self.pes_vincula(nova)  # refez o vínculo no PES
		self.ler_feed()

		self.assertEqual(self.enviar(nova).json["message"]["situacao"], "Ativo")

		self.assertEqual(frappe.db.get_value("Vinculo PAA", anterior, "situacao"), "Substituído")
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Vinculo PAA", "name": anterior}))
		self.assertEqual(frappe.db.count("Vinculo PAA", {"cpf": self.eu.cpf}), 2)

	def test_vinculo_desfeito_na_svrs_avisa_e_bloqueia_a_emissao(self):
		self.pes_vincula()
		self.ler_feed()
		self.enviar()

		self.pes_vincula(cod_sit="2")  # desfeito pelo caminhoneiro, pela CNTA ou pelo Fisco
		self.ler_feed()

		self.assertEqual(self.meu()["situacao"], "Desfeito")
		self.assertIn("O seu vínculo com a CNTA foi desfeito", self.assuntos())
		with self.assertRaisesRegex(frappe.ValidationError, "desfeito"):
			vinculo_paa.carregar(self.emitente(), "CT-e de teste")
		self.assertIn("desfeito", self.erro(self.enviar()))  # o arquivo antigo não volta

	def test_excluir_a_conta_desfaz_o_vinculo_na_svrs_e_apaga_as_chaves_na_hora(self):
		self.pes_vincula()
		self.ler_feed()
		self.enviar()
		vinculo = frappe.db.get_value("Emitente", self.emitente(), "vinculo_paa")
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		frappe.db.commit()  # nosemgrep

		url = urljoin(get_url(), "/api/method/rota.nucleo.conta.excluir")
		resposta = make_request(self.eu.cliente.post, (url,), {"json": {}, "headers": {"X-Forwarded-For": self.eu.ip}})
		self.assertEqual(resposta.status_code, 200, resposta.text)
		frappe.db.rollback()
		self.cpf_de_volta(pessoa)

		v = frappe.db.get_value("Vinculo PAA", vinculo, ["situacao", "chaves_apagadas_em", "cpf"], as_dict=True)
		self.assertEqual(v.situacao, "Desfeito")
		self.assertTrue(v.chaves_apagadas_em)
		self.assertEqual(v.cpf, self.eu.cpf)  # o registro fica pelo prazo legal, só sem as chaves
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Vinculo PAA", "name": vinculo}))
		# A SVRS recebeu o desvínculo: o feed traz o CPF desfeito.
		self.ler_feed()
		self.assertEqual(frappe.db.get_value("Espelho PAA", self.eu.cpf, "situacao"), "Desfeito")
		self.assertEqual(auditoria.verificar_cadeia(), [])

		# Quem volta com o mesmo CPF começa uma conta nova: não herda o Emitente da conta excluída.
		antigo = frappe.db.get_value("Vinculo PAA", vinculo, "emitente")
		self.assertEqual(frappe.db.get_value("Emitente", antigo, ["cpf", "razao_social"]), (None, None))
		novo = SimpleNamespace(
			cliente=get_test_client(), cpf=self.eu.cpf, email=f"teste-{frappe.generate_hash(length=8)}@exemplo.com",
			ip=self.eu.ip, navegador=Navegador(),
		)  # fmt: skip
		self.emails.append(novo.email)
		self.cliente = novo.cliente
		self.chamar("pedir_codigo", cpf=novo.cpf, email=novo.email)
		self.assertEqual(self.chamar("entrar", cpf=novo.cpf, codigo=self.codigo_recebido(novo.email)).status_code, 200)
		self.tac_cpf(novo)
		self.assertEqual(self.meu(novo)["situacao"], "Sem vínculo")
		self.pes_vincula()
		self.ler_feed()
		self.assertEqual(self.enviar(ator=novo).json["message"]["situacao"], "Ativo")
		emitente = frappe.db.get_value("Emitente", self.emitente(novo), ["name", "pessoa"], as_dict=True)
		self.assertNotEqual(emitente.name, antigo)
		self.assertEqual(emitente.pessoa, frappe.db.get_value("Pessoa", {"cpf": novo.cpf}))

	def test_le_o_feed_por_nsu_em_lotes_e_espera_3_minutos_depois_do_117(self):
		publica = gerar_chaves().public_key()
		cpfs = [f"9{i:010d}" for i in range(PES.lote + 5)]
		for cpf in cpfs:
			PES.vincular(cpf, publica)
		frappe.db.commit()  # nosemgrep

		self.ler_feed()

		cursor = frappe.get_doc(vinculo_paa.CURSOR)
		self.assertEqual(frappe.db.count("Espelho PAA", {"cpf": ["in", cpfs]}), len(cpfs))
		self.assertEqual(cursor.ult_nsu, cursor.max_nsu)
		self.assertEqual(cursor.ultimo_cstat, "117")
		espera = (get_datetime(cursor.proxima_leitura) - now_datetime()).total_seconds()
		self.assertTrue(170 < espera <= 180, espera)

		PES.vincular("98888888888", publica)
		frappe.db.commit()  # nosemgrep
		vinculo_paa.ler_dfedistpaa()  # antes dos 3 minutos: não lê
		self.assertFalse(frappe.db.exists("Espelho PAA", "98888888888"))
		frappe.db.set_single_value(vinculo_paa.CURSOR, "proxima_leitura", add_to_date(now_datetime(), seconds=-1))
		vinculo_paa.ler_dfedistpaa()
		self.assertTrue(frappe.db.exists("Espelho PAA", "98888888888"))

	def test_rejeicao_495_nao_anda_o_cursor_e_fica_no_error_log(self):
		self.pes_vincula()
		adaptadores.escolher_resposta("dfedistpaa", "Rejeição 495")
		frappe.db.commit()  # nosemgrep

		self.ler_feed()

		self.assertEqual(frappe.db.get_single_value(vinculo_paa.CURSOR, "ult_nsu"), "0")
		self.assertFalse(frappe.db.exists("Espelho PAA", self.eu.cpf))
		self.assertTrue(frappe.db.exists("Error Log", {"error": ["like", "%cStat 495%"]}))

	def test_a_chave_privada_nunca_aparece_em_log_ou_retorno(self):
		self.pes_vincula()
		self.ler_feed()
		arquivo, privado = arquivo_de_chaves(self.chave)
		frappe.db.commit()  # nosemgrep
		frappe.cache.delete_value("insert_queue_for_Error Log")  # os 403 dos outros testes: o save_to_db para em 10 mil, e este não chegaria
		inicio, arquivos = now_datetime(), frappe.db.count("File")
		with capturar_logs() as registrado:
			errado = self.api(self.eu, "enviar", arquivo_secret=arquivo[:-40], chave_aparelho=self.eu.navegador.publica(), pin_secret=PIN)
			resposta = self.api(
				self.eu, "enviar", arquivo_secret=arquivo, chave_aparelho=self.eu.navegador.publica(), pin_secret=PIN
			)
		frappe.db.rollback()
		frappe.deferred_insert.save_to_db()  # o Error Log das requisições entra por inserção adiada
		self.assertEqual((errado.status_code, resposta.status_code), (417, 200))
		erros = frappe.get_all("Error Log", {"creation": [">=", inicio]}, pluck="error")
		pedacos = (privado, arquivo[100:160], "PRIVATE KEY")
		for texto in (*registrado, *erros, errado.text, resposta.text):
			for pedaco in pedacos:
				self.assertNotIn(pedaco, texto or "")
		self.assertEqual(frappe.db.count("File"), arquivos)  # o arquivo de chaves nunca vira File
		nome = frappe.db.get_value("Emitente", self.emitente(), "vinculo_paa")

		self.assertNotIn(privado, resposta.text)
		self.assertNotIn(privado, json.dumps(self.meu()))
		self.assertNotIn(privado, frappe.get_doc("Vinculo PAA", nome).as_json())
		eventos = [frappe.get_doc("Evento de Auditoria", e).mudanca for e in frappe.get_all("Evento de Auditoria", {"referencia_nome": nome}, pluck="name")]
		self.assertNotIn(privado, json.dumps(eventos))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc("Vinculo PAA", nome).get_password("envelope")
		self.assertIn("não é o arquivo de chaves", self.erro(self.api(self.eu, "enviar", arquivo_secret="bGl4bw==")))

	def test_com_o_paa_desligado_nao_recebe_arquivo_nem_le_o_feed(self):
		frappe.db.set_single_value(CONFIG, "paa_ativo", 0)
		self.pes_vincula()

		self.assertIn("Nota Fiscal Fácil", self.erro(self.enviar()))
		self.ler_feed()
		self.assertFalse(frappe.db.exists("Espelho PAA", self.eu.cpf))

	def test_sair_do_simulado_apaga_o_espelho_e_volta_os_ativos_para_conferencia(self):
		self.pes_vincula()
		self.ler_feed()
		self.enviar()

		vinculo_paa.ao_sair_do_simulado()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão

		self.assertFalse(frappe.db.exists("Espelho PAA", self.eu.cpf))
		self.assertEqual(frappe.db.get_single_value(vinculo_paa.CURSOR, "ult_nsu"), "0")
		self.assertEqual(self.meu()["situacao"], "Chaves enviadas")
