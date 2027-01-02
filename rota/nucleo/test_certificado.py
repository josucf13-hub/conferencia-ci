"""Certificado A1 do emitente (#82): o que o caminhoneiro com CNPJ vê e faz, pelo HTTP de verdade, e o que quem assina recebe.

Fronteiras falsas só nos adaptadores do Simulado (cifra com a chave local e revogação), as mesmas do app.
"""

import base64
import datetime
import json
import logging
import random
import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
import frappe.client
import frappe.deferred_insert
import frappe.tests
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, pkcs12
from frappe.tests.test_api import make_request
from frappe.utils import add_days, get_url, getdate, now_datetime

from rota.nucleo import adaptadores, certificado, formatos, isolado, revogacao, test_cadastro
from rota.nucleo.documentos import completar_cnpj
from rota.nucleo.test_auditoria import eventos_com
from rota.nucleo.test_entrar import Login
from rota.tests.certificados import (
	CONFIG,
	POLITICA_A3,
	_ac,
	_explicita,
	cadeia_brainpool,
	cadeia_ed521,
	confiar_na_raiz,
	gerar_a1,
)

SENHA = "senha-ficticia-do-a1"


def gerar_cnpj():
	"""CNPJ válido e aleatório, para cada teste ter o seu."""
	return completar_cnpj("".join(str(random.randint(0, 9)) for _ in range(8)) + "0001")


def um_mdfe_aberto(emitente):
	return 1


class TestCertificado(Login):
	entrar = test_cadastro.TestCadastro.entrar

	def setUp(self):
		super().setUp()
		self.eu = self.entrar()
		self.cnpj = gerar_cnpj()

	def tearDown(self):
		frappe.db.rollback()
		pessoas = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")
		emitentes = frappe.get_all("Emitente", {"pessoa": ["in", pessoas]}, pluck="name")
		certificados = frappe.get_all("Certificado", {"emitente": ["in", emitentes]}, pluck="name")
		frappe.db.delete("__Auth", {"doctype": "Certificado", "name": ["in", certificados]})
		frappe.db.delete("Certificado", {"name": ["in", certificados]})
		frappe.db.delete("Emitente", {"name": ["in", emitentes]})
		frappe.db.set_single_value(CONFIG, {"raizes_icp_brasil": None, "link_certificadora_ativo": 0})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown do Login começa com rollback
		super().tearDown()

	def api(self, ator, metodo, **dados):
		url = urljoin(get_url(), f"/api/method/rota.nucleo.certificado.{metodo}")
		cabecalhos = {"X-Forwarded-For": ator.ip, "User-Agent": "Teste/1.0"}
		if dados:
			return make_request(ator.cliente.post, (url,), {"json": dados, "headers": cabecalhos})
		return make_request(ator.cliente.get, (url,), {"headers": cabecalhos})

	def enviar(self, pfx, ator=None, senha=SENHA):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão e precisa ver a raiz fictícia
		resposta = self.api(
			ator or self.eu, "enviar", pfx_secret=base64.b64encode(pfx).decode(), password=senha
		)
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição gravou
		return resposta

	def erro(self, resposta):
		self.assertEqual(resposta.status_code, 417, resposta.text)
		return frappe.parse_json(json.loads(resposta.json["_server_messages"])[0])["message"]

	def meu(self, ator=None):
		return self.api(ator or self.eu, "meu_certificado").json["message"]

	def emitente(self, ator=None):
		frappe.db.rollback()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": (ator or self.eu).cpf})
		return frappe.db.get_value("Emitente", {"pessoa": pessoa})

	# --- envio ---

	def test_no_teste_o_certificado_de_verdade_pede_o_aceite_que_fica_na_auditoria_e_o_fim_apaga_a_chave(self):
		self.assertIsNone(self.meu()["teste"])
		frappe.db.set_single_value(CONFIG, "cnpjs_de_verdade", self.cnpj)
		self.addCleanup(frappe.db.commit)  # nosemgrep: frappe-manual-commit
		self.addCleanup(frappe.db.set_single_value, CONFIG, "cnpjs_de_verdade", None)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertIn("No fim do teste ela é apagada", self.meu()["teste"])

		frappe.set_user(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "usuario"))
		self.addCleanup(frappe.set_user, "Administrator")
		pfx = base64.b64encode(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)).decode()
		# O certificado de verdade consulta a lista de revogação da certificadora: aqui, sem sair para a rede.
		with (
			patch.object(certificado, "_ficticia", return_value=False), patch.object(certificado, "_exigir_cofre"),
			patch.object(revogacao.LCR, "revogado", return_value=False) as consulta,
		):  # fmt: skip
			with self.assertRaisesRegex(frappe.ValidationError, "leia e aceite o texto do teste"):
				certificado.enviar(pfx, SENHA)
			certificado.enviar(pfx, SENHA, aceite_do_teste=1)
		consulta.assert_called()
		frappe.set_user("Administrator")
		nome = frappe.db.get_value("Certificado", {"cnpj": self.cnpj, "situacao": "Ativo"})
		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Certificado enviado", "referencia_nome": nome})
		self.assertIn("No fim do teste ela é apagada", str(evento.as_dict()))
		self.assertGreaterEqual(certificado.apagar_todos_do_teste()["apagados"], 1)
		self.assertEqual(frappe.db.get_value("Certificado", nome, "situacao"), "Removido")
		self.assertFalse(certificado._com_envelope())
		frappe.db.rollback()

	def test_inscricao_que_nao_fecha_com_a_regra_do_estado_ja_avisa_no_cadastro(self):
		def aviso(uf, ie):
			return self.api(self.eu, f"conferir_inscricao?uf={uf}&ie={ie}").json["message"]["aviso"]

		self.assertIn("102233445 não fecha com a regra do estado (GO)", aviso("GO", "102233445"))
		for uf, ie in (("GO", "10.987.654-7"), ("GO", ""), ("", "102233445"), ("RJ", "12345678")):
			with self.subTest(uf=uf, ie=ie):
				self.assertIsNone(aviso(uf, ie))

	def test_cnpj_e_razao_social_vem_do_certificado_e_a_conta_fica_verificada(self):
		resposta = self.enviar(gerar_a1(self.cnpj, SENHA, "ZE DA ESTRADA TRANSPORTES", cpf=self.eu.cpf))
		self.assertEqual(resposta.status_code, 200, resposta.text)
		meu = resposta.json["message"]
		self.assertEqual(
			(meu["emitente"]["cnpj"], meu["emitente"]["razao_social"]),
			(self.cnpj, "ZE DA ESTRADA TRANSPORTES"),
		)
		self.assertEqual((meu["certificado"]["situacao"], meu["certificado"]["tipo"]), ("Ativo", "A1"))
		self.assertEqual(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "situacao"), "Verificada")
		self.assertEqual(frappe.db.count("File", {"attached_to_doctype": "Certificado"}), 0)

	def test_a_tela_mostra_quando_foi_enviado_e_so_o_nome_do_arquivo(self):
		pfx = base64.b64encode(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)).decode()
		frappe.db.commit()  # nosemgrep
		pasta = "C:\\Users\\ze\\"
		resposta = self.api(self.eu, "enviar", pfx_secret=pfx, password=SENHA, arquivo=f"{pasta}ZE TRANSPORTES senha 98765.pfx")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		meu = self.meu()["certificado"]
		self.assertEqual(meu["arquivo"], "ZE TRANSPORTES.pfx")
		self.assertTrue(meu["enviado_em"])
		frappe.db.rollback()
		meta = frappe.get_meta("Certificado")  # a equipe da CNTA não vê no Desk: nenhum papel tem o permlevel 1
		self.assertEqual((meta.get_field("arquivo").permlevel, [p.role for p in meta.permissions if p.permlevel]), (1, []))

		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))  # sem o nome (o app de antes)
		self.assertIsNone(self.meu()["certificado"]["arquivo"])

	def test_nome_do_arquivo_limpo(self):
		for veio, fica in (
			("/home/ze/a1.p12", "a1.p12"), ("a1\n\x00<b>.pfx", "a1b.pfx"), ("x" * 300 + ".pfx", "x" * 80 + ".pfx"),
			("Senha123.pfx", None), ("sem extensao", "sem extensao"), ("", None), (None, None), ("..\\", None),
		):  # fmt: skip
			self.assertEqual(certificado.nome_do_arquivo(veio), fica, veio)

	def test_certificado_vencido_nao_ativa(self):
		resposta = self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf, dias=-3))
		self.assertIn("vencido", self.erro(resposta))
		self.assertIsNone(self.emitente())
		self.assertEqual(frappe.db.count("Certificado", {"cnpj": self.cnpj}), 0)
		self.assertEqual(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "situacao"), "Não verificada")

	def test_mensagem_clara_para_senha_errada_revogado_nao_a1_e_fora_da_icp_brasil(self):
		self.assertIn("Senha errada", self.erro(self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf), senha="outra")))
		self.assertIn("não é A1", self.erro(self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf, politica=POLITICA_A3))))
		self.assertIn("ICP-Brasil", self.erro(self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf, icp=False))))
		so_email = gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf, usos=(ExtendedKeyUsageOID.EMAIL_PROTECTION,))
		self.assertIn("não serve para falar com a SEFAZ", self.erro(self.enviar(so_email)))
		adaptadores.escolher_resposta("revogacao", "Revogado")
		self.assertIn("revogado", self.erro(self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))))
		self.assertIsNone(self.emitente())

	def test_um_cnpj_nao_fica_ativo_em_duas_contas(self):
		self.assertEqual(self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)).status_code, 200)
		outro = self.entrar()
		self.assertIn("outra conta", self.erro(self.enviar(gerar_a1(self.cnpj, SENHA, cpf=outro.cpf), ator=outro)))
		self.assertIsNone(self.emitente(outro))

	def test_renovar_troca_o_certificado_e_apaga_a_chave_do_anterior(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf, dias=20))
		self.assertTrue(self.meu()["certificado"]["renovar"])
		anterior = frappe.db.get_value("Emitente", self.emitente(), "certificado")
		resposta = self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf, dias=365))
		self.assertEqual(resposta.status_code, 200, resposta.text)
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Certificado", anterior, "situacao"), "Substituído")
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": anterior}))
		self.assertTrue(
			frappe.db.exists(
				"Evento de Auditoria", {"acao": "Certificado renovado", "referencia_tipo": "Certificado"}
			)
		)

	# --- dados do emitente e link da certificadora ---

	def test_titular_informa_regime_ie_serie_e_ultimo_numero(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
		dados = {
			"regime": "4",
			"inscricao_estadual": "0734567800120",
			"serie_cte": 2,
			"ultimo_numero_cte": 154,
		}
		resposta = self.api(self.eu, "salvar_emitente", **dados, serie_mdfe=1, ultimo_numero_mdfe=37)
		self.assertEqual(resposta.status_code, 200, resposta.text)
		emitente = resposta.json["message"]["emitente"]
		self.assertEqual({c: emitente[c] for c in dados}, dados)
		self.assertIn(
			"inscrição estadual", self.erro(self.api(self.eu, "salvar_emitente", inscricao_estadual="ISENTO"))
		)
		self.assertIn("série", self.erro(self.api(self.eu, "salvar_emitente", serie_cte=1000)))
		self.assertIn("890 a 899", self.erro(self.api(self.eu, "salvar_emitente", serie_cte=895)))  # MOC do CT-e, G006
		self.assertIn("920 a 969", self.erro(self.api(self.eu, "salvar_emitente", serie_mdfe=925)))  # MOC do MDF-e, F69
		self.assertIn("inscrição estadual", self.erro(self.api(self.eu, "salvar_emitente", inscricao_estadual="00000000")))  # F72

	def test_sem_certificado_mostra_o_link_da_certificadora_com_a_instrucao_de_volta(self):
		self.assertIsNone(self.meu()["certificadora"])
		frappe.db.set_single_value(
			CONFIG,
			{
				"link_certificadora_ativo": 1,
				"link_certificadora_url": "https://certificadora.exemplo.test/a1",
			},
		)
		frappe.db.commit()  # nosemgrep
		certificadora = self.meu()["certificadora"]
		self.assertEqual(certificadora["url"], "https://certificadora.exemplo.test/a1")
		self.assertIn("volte", certificadora["instrucao"].lower())

	# --- remover ---

	def test_remover_apaga_a_chave_na_hora_e_quem_assina_nao_recebe_mais(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
		emitente = self.emitente()
		nome = frappe.db.get_value("Emitente", emitente, "certificado")
		self.assertEqual(self.api(self.eu, "remover", confirmar=0).status_code, 200)
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": nome}))
		self.assertEqual(frappe.db.get_value("Certificado", nome, "situacao"), "Removido")
		with self.assertRaisesRegex(frappe.ValidationError, "Envie"):
			certificado.carregar(emitente, "teste")

	def test_remover_com_mdfe_aberto_pede_confirmacao(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
		with self.patch_hooks({"rota_mdfe_abertos": ["rota.nucleo.test_certificado.um_mdfe_aberto"]}):
			pergunta = self.api(self.eu, "remover", confirmar=0).json["message"]
			self.assertIn("MDF-e aberto", pergunta["confirmar"])
			self.assertEqual(self.meu()["certificado"]["situacao"], "Ativo")
			self.assertEqual(self.api(self.eu, "remover", confirmar=1).status_code, 200)
		self.assertEqual(self.meu()["certificado"]["situacao"], "Removido")

	def dois_cnpjs(self):
		"""Envia o A1 de um CNPJ e depois o de outro, na mesma conta. Devolve (o nome do primeiro certificado, a resposta do segundo)."""
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
		primeiro = frappe.db.get_value("Emitente", self.emitente(), "certificado")
		resposta = self.enviar(gerar_a1(gerar_cnpj(), SENHA, cpf=self.eu.cpf))
		self.assertEqual(resposta.status_code, 200, resposta.text)
		return primeiro, resposta.json["message"]

	def guardada(self, nome):
		return bool(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": nome}))

	def test_a_validade_e_o_dia_de_brasilia(self):
		"""01:00 em UTC ainda são 22:00 do dia anterior em Brasília."""
		agora = datetime.datetime.now(datetime.UTC)
		fim = (agora + datetime.timedelta(days=40)).replace(hour=1, minute=0, second=0, microsecond=0)
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf, dias=(fim - agora) / datetime.timedelta(days=1)))
		self.assertEqual(getdate(self.meu()["certificado"]["validade"]), fim.date() - datetime.timedelta(days=1))

	def test_enviar_o_de_outro_cnpj_apaga_a_chave_do_anterior(self):
		primeiro, resposta = self.dois_cnpjs()
		self.assertEqual((self.guardada(primeiro), frappe.db.get_value("Certificado", primeiro, "situacao")), (False, "Substituído"))
		self.assertIsNone(resposta["aviso"])

	def test_com_mdfe_aberto_no_outro_cnpj_a_chave_fica_e_a_tela_avisa(self):
		with self.patch_hooks({"rota_mdfe_abertos": ["rota.nucleo.test_certificado.um_mdfe_aberto"]}):
			primeiro, resposta = self.dois_cnpjs()
		self.assertEqual((self.guardada(primeiro), frappe.db.get_value("Certificado", primeiro, "situacao")), (True, "Ativo"))
		self.assertIn(formatos.documento(self.cnpj), resposta["aviso"])

		# Remover alcança os dois, e diz quais são antes.
		segundo = frappe.db.get_value("Certificado", {"cnpj": resposta["emitente"]["cnpj"]})
		pergunta = self.api(self.eu, "remover", confirmar=0).json["message"]["confirmar"]
		self.assertIn(formatos.documento(self.cnpj), pergunta)
		self.assertEqual(self.api(self.eu, "remover", confirmar=1).status_code, 200)
		frappe.db.rollback()
		self.assertEqual([self.guardada(primeiro), self.guardada(segundo)], [False, False])

	def test_o_certificado_da_empresa_nao_sai_quando_o_gestor_envia_outro_cnpj(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
		frappe.get_doc({"doctype": "Empresa", "emitente": self.emitente(), "cnpj": self.cnpj, "razao_social": "TRANSPORTES FICTICIOS"}).insert(ignore_permissions=True)
		primeiro, _resposta = self.dois_cnpjs()
		self.assertTrue(self.guardada(primeiro))

	# --- quem assina ---

	def test_quem_assina_recebe_a_chave_em_memoria_e_o_uso_vira_evento(self):
		pfx = gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)
		self.enviar(pfx)
		emitente = self.emitente()
		nome = frappe.db.get_value("Emitente", emitente, "certificado")
		chave, cert = certificado.carregar(emitente, "CT-e de teste")
		_chave, original, _cadeia = pkcs12.load_key_and_certificates(pfx, SENHA.encode())
		self.assertEqual(cert, original)
		self.assertEqual(chave.public_key().public_numbers(), original.public_key().public_numbers())
		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Certificado usado", "referencia_nome": nome})
		self.assertIn("CT-e de teste", evento.mudanca)

	def test_nem_o_system_manager_baixa_o_envelope(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
		nome = frappe.db.get_value("Emitente", self.emitente(), "certificado")
		self.assertEqual(frappe.session.user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get_password("Certificado", nome, "envelope")
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get_password(CONFIG, CONFIG, "plataforma_a1_envelope")

	def test_envelope_de_outro_ambiente_nao_decifra(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
		emitente = self.emitente()
		nome = frappe.db.get_value("Emitente", emitente, "certificado")
		frappe.db.sql(
			"update `__Auth` set `password`=%s where doctype='Certificado' and name=%s",
			(frappe.utils.password.encrypt(json.dumps({"cifra": "vault", "chave": "x"})), nome),
		)
		with self.assertRaisesRegex(frappe.ValidationError, "outro ambiente"):
			certificado.carregar(emitente, "teste")

	# --- conferência diária ---

	def test_avisos_30_15_e_7_dias_antes_e_vencido_bloqueia_a_emissao(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf, dias=40))
		emitente = self.emitente()
		validade = getdate(frappe.db.get_value("Certificado", {"emitente": emitente}, "validade"))
		for faltam in (31, 30, 29, 15, 7, 7):
			with self.freeze_time(add_days(validade, -faltam)):
				certificado.conferir_certificados()
		assuntos = frappe.get_all(
			"E-mail Simulado", {"destino": self.eu.email, "assunto": ["like", "%vence%"]}, pluck="assunto"
		)
		self.assertEqual(
			sorted(assuntos), sorted(f"Seu certificado A1 vence em {d} dias" for d in (30, 15, 7))
		)
		textos = frappe.get_all("E-mail Simulado", {"destino": self.eu.email, "assunto": ["like", "%vence%"]}, pluck="texto")
		self.assertNotIn(self.cnpj, " ".join(textos))  # o CNPJ do TAC só aparece no app (#121)

		with self.freeze_time(add_days(validade, 1)):
			certificado.conferir_certificados()
			with self.assertRaisesRegex(frappe.ValidationError, "venceu"):
				certificado.carregar(emitente, "teste")
		self.assertEqual(frappe.db.get_value("Certificado", {"emitente": emitente}, "situacao"), "Vencido")

	def test_revogado_na_conferencia_diaria_bloqueia_a_emissao_e_avisa(self):
		self.enviar(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
		emitente = self.emitente()
		adaptadores.escolher_resposta("revogacao", "Revogado")
		certificado.conferir_certificados()
		with self.assertRaisesRegex(frappe.ValidationError, "revogado"):
			certificado.carregar(emitente, "teste")
		self.assertTrue(
			frappe.db.exists("E-mail Simulado", {"destino": self.eu.email, "assunto": ["like", "%revogado%"]})
		)

	# --- segredos ---

	def test_a_chave_privada_nunca_aparece_em_log_ou_retorno(self):
		pfx = gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)
		chave, _cert, _cadeia = pkcs12.load_key_and_certificates(pfx, SENHA.encode())
		pem = chave.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
		segredos = (
			pem.splitlines()[10],
			str(chave.private_numbers().d),
			SENHA,
			base64.b64encode(pfx).decode()[100:160],
		)

		frappe.cache.delete_value("insert_queue_for_Error Log")  # os 403 dos outros testes: o save_to_db para em 10 mil, e este não chegaria
		inicio = now_datetime()
		with capturar_logs() as registrado:
			respostas = [
				self.enviar(pfx, senha="errada"),
				self.enviar(pfx),
				self.api(self.eu, "meu_certificado"),
				self.api(self.eu, "salvar_emitente", regime="1"),
			]
			emitente = self.emitente()
			certificado.carregar(emitente, "teste")
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o evento de uso trava a cadeia da auditoria até o commit
			respostas.append(self.api(self.eu, "remover", confirmar=1))

		frappe.db.rollback()
		frappe.deferred_insert.save_to_db()  # o Error Log das requisições entra por inserção adiada
		self.assertEqual([r.status_code for r in respostas], [417, 200, 200, 200, 200])
		textos = [r.text for r in respostas] + registrado
		# Sem mudança não há o que vazar; e os 20 últimos podem ser de outro módulo de teste.
		textos += [e.mudanca for e in eventos_com(mudanca="_%")[-20:]]
		textos += [
			json.dumps(e) for e in frappe.get_all("Error Log", {"creation": [">=", inicio]}, ["error"])
		]
		if frappe.conf.developer_mode:  # só aí o Frappe grava o 417 com as variáveis de cada frame
			erro = any("certificado.enviar" in (t or "") for t in textos)  # há eventos sem `mudanca`
			self.assertTrue(erro, "o erro de senha virou Error Log")
		textos += [frappe.as_json(frappe.get_doc("Emitente", emitente).as_dict())]
		textos += [frappe.as_json(c) for c in frappe.get_all("Certificado", {"emitente": emitente}, ["*"])]
		for texto in textos:
			for segredo in (*segredos, "PRIVATE KEY"):
				self.assertNotIn(segredo, texto or "")


@contextmanager
def capturar_logs():
	"""O que qualquer logger registrar e o Error Log das requisições, como texto. O Error Log se lê ao entrar na fila: no Redis
	do bench, outra sessão pode esvaziá-la antes de o teste olhar."""
	captura = Captura()
	guardar = frappe.deferred_insert.deferred_insert

	def ler_e_guardar(doctype, records):
		captura.textos.append(str(records))
		return guardar(doctype, records)

	loggers = [logging.getLogger(), *(logging.getLogger(n) for n in list(logging.Logger.manager.loggerDict))]
	for logger in loggers:
		logger.addHandler(captura)
	try:
		with patch.object(frappe.deferred_insert, "deferred_insert", ler_e_guardar):
			yield captura.textos
	finally:
		for logger in loggers:
			logger.removeHandler(captura)


class Captura(logging.Handler):
	def __init__(self):
		super().__init__(logging.DEBUG)
		self.textos = []

	def emit(self, registro):
		self.textos.append(registro.getMessage() + (self.format(registro) if registro.exc_info else ""))


class TestAlgoritmosDaICPBrasil(frappe.tests.IntegrationTestCase):
	"""A1 cuja cadeia sobe à brainpoolP512r1 por extenso (Raiz v4 e v13) ou ao E-521 (Raiz v7). Cadeias fictícias."""

	CNPJ = "11222333000181"

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache(CONFIG, CONFIG)

	def ler(self, pfx):
		return certificado.ler_a1(base64.b64encode(pfx).decode(), SENHA)

	def test_certificado_que_ainda_nao_vale_ou_sem_cnpj_certo_nao_entra(self):
		# MOC, regras A02, A07, D02 e D03
		pfx, antes = gerar_a1(self.CNPJ, SENHA), datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=4000)
		relogio = SimpleNamespace(UTC=datetime.UTC, datetime=SimpleNamespace(now=lambda _fuso: antes))
		with patch.object(certificado, "datetime", relogio), self.assertRaisesRegex(frappe.ValidationError, "só vale a partir de"):
			self.ler(pfx)
		with self.assertRaisesRegex(frappe.ValidationError, "falta o CNPJ"):
			self.ler(gerar_a1("11222333000182", SENHA))

	def test_a1_rsa_na_cadeia_brainpool_vale_e_o_emissor_e_a_ac_dela(self):
		a1 = self.ler(gerar_a1(self.CNPJ, SENHA, emissao=cadeia_brainpool()))
		self.assertEqual(a1.emissor.subject, cadeia_brainpool()[1].subject)
		self.assertEqual(a1.cnpj, self.CNPJ)

	def test_cadeia_brainpool_adulterada_de_raiz_desconhecida_ou_vencida_nao_vale(self):
		raiz, ac, chave_ac = cadeia_brainpool()
		outra = ec.generate_private_key(ec.BrainpoolP512R1())
		with self.assertRaisesRegex(frappe.ValidationError, "não é da ICP-Brasil"):
			self.ler(gerar_a1(self.CNPJ, SENHA, emissao=(raiz, ac, outra)))  # o A1 não foi assinado pela AC
		ac_falsa = _explicita(_ac("AC FICTICIA BRAINPOOL", chave_ac, raiz.subject, outra), outra)
		with self.assertRaisesRegex(frappe.ValidationError, "não é da ICP-Brasil"):
			self.ler(gerar_a1(self.CNPJ, SENHA, emissao=(raiz, ac_falsa, chave_ac)))  # a AC não foi assinada pela raiz
		pfx = gerar_a1(self.CNPJ, SENHA, emissao=cadeia_brainpool())
		confiar_na_raiz()  # a Configuração só confia na raiz RSA fictícia
		with self.assertRaisesRegex(frappe.ValidationError, "não é da ICP-Brasil.*Confira se escolheu o arquivo certo"):
			self.ler(pfx)
		with self.assertRaisesRegex(frappe.ValidationError, "vencido"):
			self.ler(gerar_a1(self.CNPJ, SENHA, dias=-1, emissao=cadeia_brainpool()))

	def test_a1_com_chave_que_nao_e_rsa_e_recusado_com_o_motivo(self):
		for chave, nome in ((ec.generate_private_key(ec.BrainpoolP256R1()), "brainpoolP256r1"), (ed25519.Ed25519PrivateKey.generate(), "Ed25519")):
			with self.assertRaisesRegex(frappe.ValidationError, f"chave {nome}.*RSA"):
				self.ler(gerar_a1(self.CNPJ, SENHA, emissao=cadeia_brainpool(), chave=chave))

	def test_cadeia_e521_e_recusada_com_o_motivo_e_nao_como_fora_da_icp_brasil(self):
		with self.assertRaisesRegex(frappe.ValidationError, "E-521"):
			self.ler(gerar_a1(self.CNPJ, SENHA, emissao=cadeia_ed521()))


class TestRaizesICPBrasil(frappe.tests.IntegrationTestCase):
	"""As raízes da ICP-Brasil (ITI) entram sozinhas num site novo, sem apagar as que a equipe pôs."""

	ESPERADAS = {"v4", "v5", "v6", "v7", "v10", "v12", "v13"}  # as válidas e não revogadas do repositório do ITI

	def tearDown(self):
		frappe.db.rollback()

	def test_site_novo_confia_nas_raizes_da_icp_brasil(self):
		frappe.db.set_single_value(CONFIG, "raizes_icp_brasil", None)
		certificado.raizes_padrao()
		texto = frappe.db.get_single_value(CONFIG, "raizes_icp_brasil")
		raizes = x509.load_pem_x509_certificates(texto.encode())
		nomes = {r.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value.rsplit(" ", 1)[1] for r in raizes}
		self.assertEqual(nomes, self.ESPERADAS)
		for raiz in raizes:
			self.assertEqual(raiz.issuer, raiz.subject)  # autoassinada
			if raiz.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value.endswith(" v7"):  # E-521: nenhuma biblioteca daqui confere
				with self.assertRaises(UnsupportedAlgorithm):
					certificado._conferir_assinatura(raiz, raiz)
			else:  # a v4 e a v13 (brainpoolP512r1 por extenso) também
				certificado._conferir_assinatura(raiz, raiz)
			self.assertGreater(raiz.not_valid_after_utc.date(), getdate("2026-12-25"))

	def test_nao_troca_as_raizes_que_a_equipe_pos(self):
		frappe.db.set_single_value(CONFIG, "raizes_icp_brasil", "raiz da equipe")
		certificado.raizes_padrao()
		self.assertEqual(frappe.db.get_single_value(CONFIG, "raizes_icp_brasil"), "raiz da equipe")


class TestAbrirArquivoDaPessoa(frappe.tests.IntegrationTestCase):
	"""O arquivo que a pessoa manda abre num processo à parte, com teto: ele não prende nem derruba o servidor."""

	def recusa(self, conteudo, mensagem):
		"""A recusa, sem o servidor gastar o processador dele: `process_time` não conta o processo filho."""
		antes = time.process_time()
		with self.assertRaisesRegex(frappe.ValidationError, mensagem):
			certificado.ler_a1(base64.b64encode(conteudo).decode(), SENHA)
		self.assertLess(time.process_time() - antes, 1)

	def test_pfx_com_milhoes_de_iteracoes_ou_grande_demais_e_recusado(self):
		self.recusa(b"0" * (100 * 1024 + 10), "grande demais")
		# As iterações do MAC, o último INTEGER do arquivo, de 2.048 para 67 milhões; os tamanhos em volta crescem 2 bytes.
		pfx = gerar_a1("11222333000181", SENHA)
		self.assertTrue(pfx.startswith(b"\x30\x82") and pfx.endswith(b"\x02\x02\x08\x00"))
		mac = next(i for i in range(len(pfx) - 4, 0, -1) if pfx[i] == pfx[i + 2] == 0x30 and pfx[i + 1] == len(pfx) - i - 2)
		tamanho = (int.from_bytes(pfx[2:4]) + 2).to_bytes(2)
		pesado = pfx[:2] + tamanho + pfx[4 : mac + 1] + bytes([pfx[mac + 1] + 2]) + pfx[mac + 2 : -4] + b"\x02\x04\x03\xff\xff\xff"
		self.recusa(pesado, "certificado|senha")

	def test_pfx_de_certificadora_continua_abrindo(self):
		for cifra, iteracoes in (
			(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC, 2048),
			(pkcs12.PBES.PBESv2SHA256AndAES256CBC, 2048),
			(pkcs12.PBES.PBESv2SHA256AndAES256CBC, 600_000),
		):
			with self.subTest(cifra=cifra, iteracoes=iteracoes):
				lido = isolado.abrir("a1", self.com_cifra(cifra, iteracoes), SENHA)
				self.assertEqual(base64.b64decode(lido["private_key"]), self.der(self.original[0]))
				self.assertEqual(len(lido["certificados"]), 1 + len(self.original[2]))
				self.assertIsNone(isolado.abrir("a1", self.com_cifra(cifra, iteracoes), "outra"))

	def der(self, chave):
		return chave.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())

	def com_cifra(self, cifra, iteracoes):
		self.original = chave, titular, cadeia = pkcs12.load_key_and_certificates(gerar_a1("11222333000181", SENHA), SENHA.encode())
		proteger = PrivateFormat.PKCS12.encryption_builder().kdf_rounds(iteracoes).key_cert_algorithm(cifra)
		return pkcs12.serialize_key_and_certificates(b"a1", chave, titular, cadeia, proteger.build(SENHA.encode()))
