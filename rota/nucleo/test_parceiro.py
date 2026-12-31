"""API de certificados para parceiros aprovados (#84), pela porta pública: a certificadora envia com a
credencial dela, pelo HTTP de verdade, e o titular confirma no app.

Fronteiras falsas só nos adaptadores do Simulado (cifra local e revogação), as mesmas do #82.
"""

import base64
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.model import no_value_fields
from frappe.utils import add_days, formatdate, get_test_client, get_url, getdate, now_datetime
from frappe.utils.password import check_password, update_password

from rota.nucleo import aparelho, auditoria, certificado, formatos, test_cadastro
from rota.nucleo.doctype.parceiro_de_certificado.parceiro_de_certificado import gerar_credencial
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.parceiro import apagar_nao_confirmados
from rota.nucleo.test_aparelho import PIN, Navegador
from rota.nucleo.test_auditoria import eventos_com
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.nucleo.test_entrar import Login
from rota.tests.certificados import CONFIG, gerar_a1
from rota.tests.escritas import aparece

CELULAR = "61977775555"


class TestApiDeParceiros(Login):
	entrar = test_cadastro.TestCadastro.entrar

	def setUp(self):
		super().setUp()
		self.eu = self.entrar()
		self.cnpj = gerar_cnpj()
		self.parceiros = []
		self.parceiro = self.cadastrar_parceiro()
		frappe.db.set_single_value(CONFIG, "api_parceiros_ativa", 1)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # as requisições usam outra conexão

	def tearDown(self):
		frappe.db.rollback()
		pessoas = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")
		certificados = frappe.get_all(
			"Certificado",
			{"parceiro": ["in", [p.name for p in self.parceiros]]},
			pluck="name",
		) + frappe.get_all(
			"Certificado",
			{"emitente": ["in", frappe.get_all("Emitente", {"pessoa": ["in", pessoas]}, pluck="name")]},
			pluck="name",
		)
		frappe.db.delete("__Auth", {"doctype": "Certificado", "name": ["in", certificados]})
		frappe.db.delete("Certificado", {"name": ["in", certificados]})
		frappe.db.delete("Emitente", {"pessoa": ["in", pessoas]})
		frappe.db.delete("Permissao Retirada", {"pessoa": ["in", pessoas]})
		frappe.db.delete("Aparelho", {"pessoa": ["in", pessoas]})
		caminhoneiros = frappe.get_all("Caminhoneiro", {"pessoa": ["in", pessoas]}, pluck="name")
		frappe.db.delete("User Permission", {"allow": "Caminhoneiro", "for_value": ["in", caminhoneiros]})
		frappe.db.delete("Caminhoneiro", {"name": ["in", caminhoneiros]})
		frappe.db.delete("WhatsApp Simulado", {"numero": CELULAR})
		for parceiro in self.parceiros:
			frappe.db.delete("Parceiro de Certificado", parceiro.name)
			frappe.delete_doc("User", parceiro.usuario, force=True, ignore_permissions=True)
		frappe.db.set_single_value(
			CONFIG, {"raizes_icp_brasil": None, "api_parceiros_ativa": 0, "whatsapp_ativo": 0}
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown do Login começa com rollback
		super().tearDown()

	# --- o Desk e o parceiro ---

	def cadastrar_parceiro(self, situacao="Aprovado", limite=50):
		"""O que a equipe faz no Desk: cadastra, aprova e gera a credencial."""
		frappe.set_user("Administrator")
		parceiro = frappe.get_doc(
			{
				"doctype": "Parceiro de Certificado",
				"nome": f"Certificadora {frappe.generate_hash(length=6)}",
				"email": "api@certificadora.exemplo.test",
				"limite_diario": limite,
			}
		).insert()
		parceiro.situacao = situacao
		parceiro.save()
		credencial = gerar_credencial(parceiro.name)
		parceiro.cliente = get_test_client()
		parceiro.token = f"token {credencial['api_key']}:{credencial['api_secret']}"
		self.parceiros.append(parceiro)
		return parceiro

	def como_parceiro(self, caminho, parceiro=None, **dados):
		parceiro = parceiro or self.parceiro
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão e precisa ver a raiz fictícia
		url = urljoin(get_url(), f"/api/method/{caminho}")
		opcoes = {"headers": {"Authorization": parceiro.token, "User-Agent": "Certificadora/1.0"}}
		if dados:
			resposta = make_request(parceiro.cliente.post, (url,), {"json": dados, **opcoes})
		else:
			resposta = make_request(parceiro.cliente.get, (url,), opcoes)
		frappe.db.rollback()
		return resposta

	def parceiro_envia(self, pfx=None, cpf=None, cnpj=None, parceiro=None, senha=SENHA):
		return self.como_parceiro(
			"rota.nucleo.parceiro.enviar",
			parceiro,
			cnpj=cnpj or self.cnpj,
			cpf=cpf or self.eu.cpf,
			pfx_secret=base64.b64encode(pfx or gerar_a1(self.cnpj, SENHA, cpf=cpf or self.eu.cpf)).decode(),
			password=senha,
		)

	# --- o titular ---

	def titular(self, metodo, modulo="parceiro", ator=None, **dados):
		ator = ator or self.eu
		url = urljoin(get_url(), f"/api/method/rota.nucleo.{modulo}.{metodo}")
		cabecalhos = {"X-Forwarded-For": ator.ip, "User-Agent": "Teste/1.0"}
		if dados:
			resposta = make_request(ator.cliente.post, (url,), {"json": dados, "headers": cabecalhos})
		else:
			resposta = make_request(ator.cliente.get, (url,), {"headers": cabecalhos})
		frappe.db.rollback()
		return resposta

	def erro(self, resposta, status=417):
		self.assertEqual(resposta.status_code, status, resposta.text)
		return frappe.parse_json(frappe.parse_json(resposta.json["_server_messages"])[0])["message"]

	def emitente(self):
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		return frappe.db.get_value("Emitente", {"pessoa": pessoa})

	# --- testes ---

	def test_certificado_enviado_por_parceiro_nao_emite_antes_da_confirmacao_do_titular(self):
		# O titular já emitia com o próprio A1 e o removeu; a certificadora manda o novo.
		pfx = base64.b64encode(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)).decode()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a raiz fictícia
		self.assertEqual(
			self.titular("enviar", "certificado", pfx_secret=pfx, password=SENHA).status_code, 200
		)
		self.assertEqual(self.titular("remover", "certificado", confirmar=1).status_code, 200)

		resposta = self.parceiro_envia(gerar_a1(self.cnpj, SENHA, "ZE DA ESTRADA TRANSPORTES", cpf=self.eu.cpf))
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(resposta.json["message"], {"situacao": "Aguardando o titular"})

		with self.assertRaisesRegex(frappe.ValidationError, "Envie o seu certificado A1"):
			certificado.carregar(self.emitente(), "CT-e de teste")
		meu = self.titular("meu_certificado", "certificado").json["message"]
		self.assertEqual(meu["certificado"]["situacao"], "Removido")
		aguardando = self.titular("meus_parceiros").json["message"]["aguardando"]
		self.assertEqual(aguardando["parceiro"], self.parceiro.nome)
		self.assertEqual(aguardando["cnpj"], self.cnpj)
		self.assertEqual(aguardando["titular"], "ZE DA ESTRADA TRANSPORTES")

		navegador = Navegador()  # quem confirma passa a ser o aparelho que emite (#63)
		# Com o PIN travado depois de 5 erros, confirmar o certificado destrava e troca o PIN.
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		update_password(pessoa, PIN, "Pessoa", "pin")
		frappe.db.set_value("Pessoa", pessoa, "pin_erros", aparelho.ERROS_DO_PIN)
		frappe.db.commit()  # nosemgrep
		# Só estar na conta do CPF não basta: outra pessoa pode ter registrado o CPF antes do titular.
		for senha in ({}, {"password": "outra-senha"}):
			resposta = self.titular("confirmar", chave_aparelho=navegador.publica(), **senha)
			self.assertIn("A senha do certificado não confere", self.erro(resposta))
		self.assertTrue(self.titular("meus_parceiros").json["message"]["aguardando"])
		resposta = self.titular("confirmar", password=SENHA, chave_aparelho=navegador.publica(), pin_secret="730418")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(frappe.db.get_value("Pessoa", pessoa, "pin_erros"), 0)
		check_password(pessoa, "730418", "Pessoa", "pin", delete_tracker_cache=False)
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"referencia_nome": pessoa, "acao": "PIN destravado"}))
		self.assertEqual(resposta.json["message"]["certificado"]["situacao"], "Ativo")
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		self.assertEqual(aparelho._ativo(pessoa, "chave_publica"), navegador.publica())
		chave, _cert = certificado.carregar(self.emitente(), "CT-e de teste")
		self.assertTrue(chave)
		self.assertIsNone(self.titular("meus_parceiros").json["message"]["aguardando"])

		# A trilha do parceiro no Desk: recebido e confirmado, com o nome dele.
		acoes = [e.acao for e in eventos_com(mudanca=f"%{self.parceiro.name}%")]
		self.assertEqual(
			acoes,
			[
				"Parceiro cadastrado",
				"Parceiro aprovado",
				"Credencial do parceiro gerada",
				"Certificado recebido de parceiro",
				"Certificado confirmado pelo titular",
			],
		)

	def test_parceiro_suspenso_e_recusado(self):
		self.parceiro.situacao = "Suspenso"
		self.parceiro.save()

		resposta = self.parceiro_envia()

		self.assertIn("suspenso", self.erro(resposta, 403))
		self.assertFalse(frappe.db.exists("Certificado", {"parceiro": self.parceiro.name}))
		self.assertEqual(self.recusas(), ["Parceiro suspenso pela plataforma: envios recusados."])

	def recusas(self, parceiro=None):
		"""Os motivos das recusas do parceiro na trilha (#84), na ordem."""
		eventos = eventos_com(["Envio de parceiro recusado"], mudanca=f"%{(parceiro or self.parceiro).name}%")
		return [frappe.parse_json(e.mudanca)["motivo"] for e in eventos]

	def test_parceiro_cadastrado_ainda_nao_aprovado_e_recusado(self):
		resposta = self.parceiro_envia(parceiro=self.cadastrar_parceiro(situacao="Cadastrado"))
		self.assertIn("aprovado", self.erro(resposta, 403))

	def test_parceiro_nao_le_certificado_nem_dado_de_ninguem(self):
		pfx = base64.b64encode(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)).decode()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a raiz fictícia
		self.titular("enviar", "certificado", pfx_secret=pfx, password=SENHA)
		nome = frappe.db.get_value("Emitente", self.emitente(), "certificado")
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})

		leituras = [
			("rota.nucleo.certificado.meu_certificado", {}),
			("rota.nucleo.parceiro.meus_parceiros", {}),
			("rota.nucleo.cadastro.meu_cadastro", {}),
			("frappe.client.get_list?doctype=Certificado", {}),
			("frappe.client.get_list?doctype=Pessoa", {}),
			(f"frappe.client.get?doctype=Certificado&name={nome}", {}),
			(f"frappe.client.get?doctype=Pessoa&name={pessoa}", {}),
			("frappe.client.get_password", {"doctype": "Certificado", "name": nome, "fieldname": "envelope"}),
		]
		for caminho, dados in leituras:
			with self.subTest(caminho):
				resposta = self.como_parceiro(caminho, **dados)
				self.assertEqual(resposta.status_code, 403, resposta.text)
				self.assertFalse(aparece(self.cnpj, resposta.text))
				self.assertFalse(aparece(self.eu.cpf, resposta.text))

		# Nem a resposta do próprio envio devolve dado do titular ou do certificado.
		resposta = self.parceiro_envia(cnpj=self.cnpj)
		self.assertEqual(resposta.json["message"], {"situacao": "Aguardando o titular"})

	def test_mesmas_checagens_do_envio_pelo_app(self):
		self.assertEqual(self.erro(self.parceiro_envia(senha="errada")), certificado.ARQUIVO_INVALIDO)
		self.assertEqual(self.recusas(), [certificado.ARQUIVO_INVALIDO])
		self.assertIn("vencido", self.erro(self.parceiro_envia(gerar_a1(self.cnpj, SENHA, dias=-1, cpf=self.eu.cpf))))
		self.assertIn("CNPJ", self.erro(self.parceiro_envia(cnpj=gerar_cnpj())))
		self.assertIn("CPF", self.erro(self.parceiro_envia(cpf="11111111111")))
		self.assertFalse(frappe.db.exists("Certificado", {"parceiro": self.parceiro.name}))

	def test_titular_tira_a_permissao_e_o_parceiro_nao_envia_mais(self):
		self.parceiro_envia()
		parceiros = self.titular("meus_parceiros").json["message"]["parceiros"]
		self.assertEqual(parceiros, [{"parceiro": self.parceiro.name, "nome": self.parceiro.nome}])

		resposta = self.titular("tirar_permissao", parceiro=self.parceiro.name)

		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(resposta.json["message"], {"aguardando": None, "parceiros": []})
		# O que aguardava confirmação foi descartado com a chave.
		pendente = frappe.db.get_value("Certificado", {"parceiro": self.parceiro.name}, "name")
		self.assertEqual(frappe.db.get_value("Certificado", pendente, "situacao"), "Removido")
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": pendente}))
		# Nunca confirmado: os dados pessoais saem junto com a chave (LGPD, #72).
		self.assertEqual(self.guardado(pendente), {"situacao", "parceiro", "removido_em"})
		self.assertEqual(auditoria.verificar_cadeia(), [])
		# O parceiro recebe a mesma resposta do envio aceito: a API não diz se o CPF tem conta no app.
		resposta = self.parceiro_envia()
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(resposta.json["message"], {"situacao": "Aguardando o titular"})
		self.assertIsNone(self.titular("meus_parceiros").json["message"]["aguardando"])
		self.assertEqual(self.recusas(), ["Permissão retirada pelo titular"])
		# Outro parceiro aprovado segue podendo enviar.
		self.assertEqual(self.parceiro_envia(parceiro=self.cadastrar_parceiro()).status_code, 200)

	def test_envio_novo_substitui_o_pendente_e_apaga_os_dados_pessoais_dele(self):
		self.assertEqual(self.parceiro_envia().status_code, 200)
		anterior = frappe.db.get_value("Certificado", {"parceiro": self.parceiro.name}, "name")

		self.assertEqual(self.parceiro_envia(parceiro=self.cadastrar_parceiro()).status_code, 200)

		self.assertEqual(frappe.db.get_value("Certificado", anterior, "situacao"), "Substituído")
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": anterior}))
		self.assertEqual(self.guardado(anterior), {"situacao", "parceiro", "removido_em"})
		self.assertEqual(self.titular("meus_parceiros").json["message"]["aguardando"]["cnpj"], self.cnpj)
		self.assertEqual(auditoria.verificar_cadeia(), [])

	def guardado(self, nome):
		"""Os campos com valor que ficaram no Certificado."""
		guardado = frappe.db.get_value("Certificado", nome, "*", as_dict=True)
		campos = [c.fieldname for c in frappe.get_meta("Certificado").fields if c.fieldtype not in no_value_fields]
		return {c for c in campos if guardado.get(c)}

	def test_enviar_e_confirmar_gravam_na_trilha_o_termo_do_certificado_que_a_pessoa_aceitou(self):
		with patch.object(texto_legal, "aceite_do_a1", side_effect=lambda aceito: {"termo_do_certificado": f"v1 {aceito}"}):
			pfx = base64.b64encode(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf)).decode()
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a raiz fictícia
			enviado = self.titular("enviar", "certificado", pfx_secret=pfx, password=SENHA, aceite_do_termo=1)
			self.assertEqual(enviado.status_code, 200, enviado.text)
			self.parceiro_envia(gerar_a1(self.cnpj, SENHA, cpf=self.eu.cpf))
			self.titular("confirmar", password=SENHA, aceite_do_termo=1)
		for acao in ("Certificado enviado", "Certificado confirmado pelo titular"):
			self.assertEqual(len(eventos_com([acao], mudanca=f"%{self.cnpj}%v1 1%")), 1, acao)

	def test_outra_pessoa_nao_confirma_o_certificado_enviado_para_o_meu_cpf(self):
		self.parceiro_envia()
		outro = self.entrar()

		self.assertIsNone(self.titular("meus_parceiros", ator=outro).json["message"]["aguardando"])
		self.assertIn("Não há certificado", self.erro(self.titular("confirmar", ator=outro, confirmar=1)))

	def test_limite_de_envios_por_dia(self):
		parceiro = self.cadastrar_parceiro(limite=1)
		self.assertEqual(self.parceiro_envia(parceiro=parceiro).status_code, 200)

		resposta = self.parceiro_envia(parceiro=parceiro)

		self.assertIn("limite", self.erro(resposta, 429))
		self.assertEqual(len(self.recusas(parceiro)), 1)

	def test_api_desligada_no_desk_recusa(self):
		frappe.db.set_single_value(CONFIG, "api_parceiros_ativa", 0)

		self.assertIn("desligada", self.erro(self.parceiro_envia(), 403))

	def test_api_comeca_desligada(self):
		campo = frappe.get_meta(CONFIG).get_field("api_parceiros_ativa")
		self.assertEqual(campo.default, "0")

	# --- prazo de 7 dias para confirmar ---

	def enviado_ha(self, dias):
		"""O pendente do titular como se o parceiro tivesse enviado há `dias` dias. O prazo marcado no aviso
		recua junto, como se os dias tivessem passado. Sem freeze_time: evento de auditoria com data futura
		atrapalharia a cadeia."""
		nome, criado, prazo = frappe.db.get_value(
			"Certificado",
			{"cpf_titular": self.eu.cpf, "situacao": "Aguardando o titular"},
			["name", "creation", "apagar_em"],
		)
		agora = add_days(now_datetime(), -dias)
		valores = {"creation": agora}
		if prazo:
			valores["apagar_em"] = add_days(prazo, (getdate(agora) - getdate(criado)).days)
		frappe.db.set_value("Certificado", nome, valores, update_modified=False)
		return nome

	def avisos(self):
		return frappe.get_all(
			"E-mail Simulado", {"destino": self.eu.email, "assunto": ["like", "%confirme%"]}, pluck="texto"
		)

	def test_certificado_nao_confirmado_em_7_dias_e_apagado_com_aviso_antes_e_o_parceiro_envia_de_novo(self):
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		frappe.get_doc({"doctype": "Caminhoneiro", "pessoa": pessoa, "celular": CELULAR, "whatsapp_aceito": 1}).insert(
			ignore_permissions=True
		)
		frappe.db.set_single_value(CONFIG, "whatsapp_ativo", 1)
		self.assertEqual(self.parceiro_envia().status_code, 200)

		self.enviado_ha(4)
		apagar_nao_confirmados()
		self.assertEqual(self.avisos(), [])

		# Dois dias antes do prazo, o titular é avisado por e-mail e, com o canal ligado, por WhatsApp.
		nome = self.enviado_ha(5)
		apagar_nao_confirmados()
		apagar_nao_confirmados()
		(aviso,) = self.avisos()
		self.assertIn(self.parceiro.nome, aviso)
		self.assertIn(formatos.documento(self.cnpj), aviso)
		self.assertIn("/emissor/documentos", aviso)
		self.assertIn(f"até {formatdate(add_days(getdate(), 2))}", aviso)
		whatsapp = frappe.db.get_value("WhatsApp Simulado", {"numero": CELULAR}, "texto")
		self.assertIn(self.parceiro.nome, whatsapp)
		self.assertEqual(frappe.db.get_value("Certificado", nome, "situacao"), "Aguardando o titular")
		self.assertTrue(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": nome}))

		# Sete dias sem confirmar: apagado, com a chave, a cifra e os dados de quem nunca aceitou (LGPD).
		pessoais = frappe.db.get_value(
			"Certificado", nome, ["cpf_titular", "cnpj", "titular", "numero_serie"], as_dict=True
		)
		self.enviado_ha(7)
		apagar_nao_confirmados()
		self.assertEqual(frappe.db.get_value("Certificado", nome, "situacao"), "Removido")
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": nome}))
		guardado = frappe.db.get_value("Certificado", nome, "*", as_dict=True)
		meta = frappe.get_meta("Certificado")
		campos = [c.fieldname for c in meta.fields if c.fieldtype not in no_value_fields]
		self.assertEqual(
			{c for c in campos if guardado.get(c)}, {"situacao", "parceiro", "removido_em"}, guardado
		)
		self.assertEqual(guardado.parceiro, self.parceiro.name)
		self.assertFalse(frappe.db.exists("Version", {"ref_doctype": "Certificado", "docname": nome}))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição do titular usa outra conexão
		self.assertIsNone(self.titular("meus_parceiros").json["message"]["aguardando"])
		self.assertIn("Não há certificado", self.erro(self.titular("confirmar", confirmar=1)))
		acoes = frappe.get_all(
			"Evento de Auditoria",
			{"referencia_tipo": "Certificado", "referencia_nome": nome},
			pluck="acao",
			order_by="name",
		)
		self.assertEqual(
			acoes,
			[
				"Certificado recebido de parceiro",
				"Titular avisado do certificado não confirmado",
				"Certificado não confirmado apagado",
			],
		)
		self.assertEqual(auditoria.verificar_cadeia(), [])
		eventos = frappe.get_all(
			"Evento de Auditoria", {"referencia_tipo": "Certificado", "referencia_nome": nome}, ["*"]
		)
		for valor in pessoais.values():
			self.assertNotIn(valor, frappe.as_json(eventos))

		# A certificadora envia de novo e o titular confirma.
		self.assertEqual(self.parceiro_envia().status_code, 200)
		self.assertEqual(self.titular("meus_parceiros").json["message"]["aguardando"]["cnpj"], self.cnpj)
		resposta = self.titular("confirmar", password=SENHA, chave_aparelho=Navegador().publica(), pin_secret=PIN)
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual(resposta.json["message"]["certificado"]["situacao"], "Ativo")

	def test_rotina_parada_o_aviso_da_dois_dias_e_so_apaga_na_data_avisada(self):
		# A conferência diária ficou parada até o 8º dia: o aviso não traz uma data que já passou.
		self.parceiro_envia()
		nome = self.enviado_ha(8)

		apagar_nao_confirmados()
		(aviso,) = self.avisos()
		self.assertIn(f"até {formatdate(add_days(getdate(), 2))}", aviso)

		for dias in (8, 9):
			self.enviado_ha(dias)
			apagar_nao_confirmados()
			self.assertEqual(frappe.db.get_value("Certificado", nome, "situacao"), "Aguardando o titular")

		self.enviado_ha(10)
		apagar_nao_confirmados()
		self.assertEqual(frappe.db.get_value("Certificado", nome, "situacao"), "Removido")
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": nome}))
		self.assertEqual(len(self.avisos()), 1)

	def test_credencial_errada_e_recusada(self):
		self.parceiro.token = self.parceiro.token.rsplit(":", 1)[0] + ":segredo-errado"
		self.assertEqual(self.parceiro_envia().status_code, 401)
