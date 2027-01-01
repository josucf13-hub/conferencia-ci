"""Empresa (#87): cadastro pelo A1, equipe, frota e a Nota da frota própria, no Simulado, como a pessoa
logada. MariaDB de verdade, A1 fictício, aparelho como o WebCrypto e os simuladores de sempre.
"""

import base64
import random
import re
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import get_url

from rota.emissor import emissao, eventos, suspensao
from rota.emissor.test_emissao import Emissao, nota_completa, pango
from rota.emissor.test_nfse import DESISTIU, na_cidade
from rota.nucleo import aparelho, cadastro, certificado, empresa
from rota.nucleo.test_aparelho import PIN, Navegador
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.nucleo.test_entrar import gerar_cpf
from rota.tests.certificados import CONFIG, gerar_a1
from rota.tests.escritas import aparece


PLACAS = iter(random.sample(range(1000, 10000), 9000))  # sorteadas sem repetir na mesma rodada


def placa():
	return f"EMP{next(PLACAS)}"


class ComEmpresa(Emissao):
	"""A Empresa pronta, para os testes do #87 e do plano (#90)."""

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		empresas = frappe.get_all(
			"Empresa", {"emitente": ["in", frappe.get_all("Emitente", {"pessoa": ["in", frappe.get_all(
				"Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")]}, pluck="name")]}, pluck="name",
		)  # fmt: skip
		notas = frappe.get_all("Nota", {"empresa": ["in", empresas]}, pluck="name")
		chaves = frappe.get_all("Documento da Nota", {"parent": ["in", notas]}, pluck="chave")
		frappe.db.delete("Envio Simulado", {"chave": ["in", chaves]})
		for tabela in ("Documento da Nota", "Evento da Nota", "NF-e da Nota", "Participante da Nota", "Reboque da Nota", "MDF-e da Transportadora", "Entrega da Nota"):
			frappe.db.delete(tabela, {"parent": ["in", notas]})
		frappe.db.delete("Nota", {"name": ["in", notas]})
		frappe.db.delete("WhatsApp Simulado", {"numero": "61988887777"})
		for doctype in ("Veiculo", "Motorista", "Membro da Empresa", "Apolice"):
			frappe.db.delete(doctype, {"empresa": ["in", empresas]})
		frappe.db.delete("Empresa", {"name": ["in", empresas]})
		frappe.db.set_single_value(CONFIG, "whatsapp_ativo", 0)
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	# --- o que o app faz ---

	def logado(self):
		ator = self.entrar()
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição do login gravou
		ator.usuario = frappe.db.get_value("Pessoa", {"cpf": ator.cpf}, "usuario")
		ator.navegador = Navegador()
		return ator

	def gestor(self, caminhoes=1):
		"""Quem responde pelo A1 envia o certificado, cadastra a Empresa e a frota."""
		ator = self.logado()
		pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, razao_social="TRANSPORTADORA FICTICIA LTDA", cpf=ator.cpf)).decode()
		self.como(ator, certificado.enviar, pfx, SENHA, ator.navegador.publica(), PIN)
		self.como(
			ator, certificado.salvar_emitente,
			regime="1", inscricao_estadual="101234562", logradouro="Rua Fictícia", numero="10", bairro="Centro",
			codigo_municipio="5208707", municipio="Goiânia", uf="GO", cep="74000000",
		)  # fmt: skip
		self.como(ator, empresa.criar)
		self.como(
			ator, empresa.salvar,
			rntrc="87654321", seguradora="SEGURADORA DA EMPRESA", seguradora_cnpj="55666777000181", apolice="APOL-EMP",
		)  # fmt: skip
		for _ in range(caminhoes):
			minha = self.como(
				ator, empresa.salvar_veiculo,
				tipo="Tração", placa=placa(), tara=9000, eixos=3, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
			)  # fmt: skip
		ator.email_motorista = f"motorista-{frappe.generate_hash(length=8)}@exemplo.com"
		self.emails.append(ator.email_motorista)
		ator.cpf_motorista = gerar_cpf()
		minha = self.como(
			ator, empresa.salvar_motorista,
			nome="JOAO MOTORISTA", cpf=ator.cpf_motorista, celular="(61) 98888-7777", email=ator.email_motorista,
		)  # fmt: skip
		ator.empresa = minha["empresa"]["name"]
		ator.veiculo = minha["veiculos"][0]["name"] if minha["veiculos"] else None
		ator.motorista = minha["motoristas"][0]["name"]
		frappe.db.commit()  # nosemgrep
		return ator

	def codigo_do_convite(self, email):
		texto = frappe.db.get_value(
			"E-mail Simulado", {"destino": email, "assunto": ["like", "Convite%"]}, "texto", order_by="creation desc"
		)
		return re.search(r"\b(\d{6})\b", texto).group(1)

	def convidado(self, gestor, papel="Operador", pode_emitir=0):
		ator = self.logado()
		self.como(gestor, empresa.convidar, ator.cpf, ator.email, papel, pode_emitir)
		convite = self.como(ator, empresa.convites)[0]
		self.como(ator, empresa.aceitar, convite["name"], self.codigo_do_convite(ator.email), ator.navegador.publica())
		frappe.db.commit()  # nosemgrep
		ator.membro = convite["name"]
		return ator

	def nota_da_empresa(self, ator, gestor=None, **mudancas):
		gestor = gestor or ator
		dados = nota_completa(veiculo=gestor.veiculo, motorista=gestor.motorista, **mudancas)
		nome = self.como(ator, emissao.salvar, **dados)["name"]
		frappe.db.commit()  # nosemgrep
		return nome

	def processar(self, nota, ator):
		self.assertEqual(self.emitir(nota, ator=ator)["situacao"], "Emitindo")
		self.como(ator, emissao.processar, nota)
		return frappe.get_doc("Nota", nota)

	def http_ler(self, ator, nota):
		url = urljoin(get_url(), f"/api/method/rota.emissor.emissao.ler?nota={nota}")
		return make_request(ator.cliente.get, (url,), {"headers": {"X-Forwarded-For": ator.ip}})


class TestEmpresa(ComEmpresa):
	# --- cadastro ---

	def test_a_empresa_entra_com_o_a1_e_o_cnpj_vem_do_certificado(self):
		sem_a1 = self.logado()
		with self.assertRaisesRegex(frappe.ValidationError, "Envie primeiro o certificado A1 da Empresa"):
			self.como(sem_a1, empresa.criar)

		# O sócio com outro CPF não usa o A1 do responsável: entra pela equipe, convidado.
		pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, cpf=gerar_cpf())).decode()
		with self.assertRaises(frappe.ValidationError):
			self.como(sem_a1, certificado.enviar, pfx, SENHA, Navegador().publica(), PIN)
		frappe.db.rollback()  # como a API faz no erro; solta o que a tentativa travou
		with self.assertRaisesRegex(frappe.ValidationError, "Envie primeiro o certificado A1 da Empresa"):
			self.como(sem_a1, empresa.criar)

		gestor = self.gestor()
		minha = self.como(gestor, empresa.minha)
		emitente = self.emitente(gestor)
		self.assertEqual(minha["empresa"]["cnpj"], emitente.cnpj)
		self.assertEqual(minha["empresa"]["razao_social"], "TRANSPORTADORA FICTICIA LTDA")
		self.assertEqual((minha["eu"]["papel"], minha["eu"]["pode_emitir"]), ("Gestor", 1))
		self.assertTrue(minha["certificado_validade"])
		self.assertEqual(minha["empresa"]["regime"], "1")
		self.assertEqual(minha["empresa"]["rntrc"], "87654321")
		self.assertEqual(minha["motoristas"][0]["cpf"], gestor.cpf_motorista)
		self.assertEqual(minha["motoristas"][0]["celular"], "61988887777")

	def test_com_o_pin_travado_o_aceite_do_convite_nem_confere_o_pin(self):
		"""Conferir diria qual é o certo, depois das tentativas esgotadas."""
		gestor, convidada = self.gestor(), self.logado()
		self.como(gestor, empresa.convidar, convidada.cpf, convidada.email)
		pessoa = frappe.get_doc("Pessoa", {"cpf": convidada.cpf})
		aparelho._gravar_pin(pessoa, PIN)
		frappe.db.set_value("Pessoa", pessoa.name, "pin_erros", aparelho.ERROS_DO_PIN)
		convite = self.como(convidada, empresa.convites)[0]["name"]
		for pin in (PIN, "000000"):
			with self.assertRaisesRegex(frappe.ValidationError, "(?i)trav"):
				self.como(convidada, empresa.aceitar, convite, "000000", Navegador().publica(), pin)

	def test_caminhoneiro_nao_entra_na_equipe_e_quem_esta_na_equipe_nao_vira_caminhoneiro(self):
		# A recusa explica a regra a quem a vê, sem falar de um cadastro que a pessoa não tem.
		gestor = self.gestor()
		# O Gestor convida o CPF de um caminhoneiro como qualquer outro; só a própria pessoa lê o motivo.
		equipe = self.como(gestor, empresa.convidar, self.eu.cpf, self.eu.email)["equipe"]
		self.assertEqual([m["situacao"] for m in equipe if m["cpf"] == self.eu.cpf], ["Convidado"])
		frappe.db.commit()  # nosemgrep
		convite = self.como(self.eu, empresa.convites)[0]["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "^Você já tem cadastro de caminhoneiro"):
			self.como(self.eu, empresa.aceitar, convite, "000000", self.eu.navegador.publica(), PIN)
		with self.assertRaisesRegex(frappe.ValidationError, "^Você está na equipe de uma Empresa.*Gestor"):
			self.como(
				gestor, cadastro.salvar_caminhoneiro,
				caminho="Certificado próprio", nome="GESTOR", celular="61999990000", rntrc="12345678", entidade_origem=self.entidade,
			)  # fmt: skip
		with self.assertRaisesRegex(frappe.ValidationError, "^Você já tem cadastro de caminhoneiro"):
			self.como(self.eu, empresa.criar)

	# --- emissão pela frota própria ---

	def test_nota_da_empresa_sai_com_o_veiculo_e_o_motorista_escolhidos(self):
		gestor = self.gestor()
		nota = self.processar(self.nota_da_empresa(gestor, seguro_responsavel="1", seguradora=None, seguradora_cnpj=None, apolice=None), gestor)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual((nota.condutor_nome, nota.condutor_cpf), ("JOAO MOTORISTA", gestor.cpf_motorista))
		self.assertEqual(nota.apolice, "APOL-EMP")  # a apólice da Empresa, sem digitar
		cnpj = self.emitente(gestor).cnpj
		placa_ = frappe.db.get_value("Veiculo", gestor.veiculo, "placa")
		for documento in nota.documentos:
			self.assertIn(f"<CNPJ>{cnpj}</CNPJ>", documento.xml)
		mdfe = next(d for d in nota.documentos if d.tipo == "MDF-e").xml
		self.assertIn(f"<CPF>{gestor.cpf_motorista}</CPF>", mdfe)
		self.assertIn(f"<placa>{placa_}</placa>", mdfe)
		self.assertIn("<RNTRC>87654321</RNTRC>", mdfe)

	def test_apolice_dos_campos_antigos_da_empresa_vai_para_a_apolice_no_migrate(self):
		from rota.nucleo.patches import apolice_da_empresa

		# Site criado depois do #85 nunca teve os campos do #87: cria as colunas como um site antigo as teria.
		antigas = [c for c in ("seguradora", "seguradora_cnpj", "apolice") if not frappe.db.has_column("Empresa", c)]
		if antigas:
			frappe.db.sql_ddl("alter table `tabEmpresa` " + ", ".join(f"add column `{c}` varchar(140)" for c in antigas))
			frappe.client_cache.delete_value("table_columns::tabEmpresa")
			# Depois do tearDown, o banco volta a ser o de um site novo (addCleanup roda na ordem inversa).
			self.addCleanup(frappe.client_cache.delete_value, "table_columns::tabEmpresa")
			self.addCleanup(
				frappe.db.sql_ddl, "alter table `tabEmpresa` " + ", ".join(f"drop column `{c}`" for c in antigas)
			)
		gestor = self.gestor()
		nome = gestor.empresa
		frappe.db.delete("Apolice", {"empresa": nome})
		# Fora dos tamanhos do MDF-e não é copiada, e o Error Log não leva a apólice (revisão de padrões C).
		frappe.db.sql(
			"update `tabEmpresa` set seguradora=%s, seguradora_cnpj=%s, apolice=%s where name=%s",
			("SEGURADORA ANTIGA", "55666777000181", "APOL-LONGA-DEMAIS-PARA-O-MDFE", nome),
		)
		apolice_da_empresa.execute()
		self.assertFalse(frappe.db.exists("Apolice", {"empresa": nome}))
		erro = frappe.get_last_doc("Error Log")
		self.assertEqual(erro.method, f"Apólice da Empresa {nome} não copiada")
		self.assertFalse(aparece("55666777000181", erro.error))
		self.assertNotIn("APOL-LONGA", erro.error)
		# Como o #87 guardava: na própria Empresa (a coluna fica no banco depois que o campo sai do DocType).
		frappe.db.sql(
			"update `tabEmpresa` set seguradora=%s, seguradora_cnpj=%s, apolice=%s where name=%s",
			("SEGURADORA ANTIGA", "55666777000181", "APOL-ANTIGA", nome),
		)
		apolice_da_empresa.execute()
		apolice_da_empresa.execute()  # rodar de novo não duplica
		self.assertEqual(
			frappe.get_all("Apolice", {"empresa": nome}, ["seguradora", "apolice"]),
			[{"seguradora": "SEGURADORA ANTIGA", "apolice": "APOL-ANTIGA"}],
		)
		self.assertEqual(self.como(gestor, empresa.minha)["empresa"]["apolice"], "APOL-ANTIGA")

	def test_nota_da_empresa_pede_motorista_e_veiculo_da_frota(self):
		gestor = self.gestor()
		nota = self.como(gestor, emissao.salvar, **nota_completa())
		self.assertIn("o veículo de tração da frota", nota["pendencias"])
		self.assertIn("o motorista", nota["pendencias"])
		with self.assertRaisesRegex(frappe.ValidationError, "veículo de tração da frota da Empresa"):
			self.como(gestor, emissao.salvar, nota=nota["name"], veiculo=frappe.db.get_value(
				"Veiculo", {"caminhoneiro": ["is", "set"]}))  # fmt: skip

	def test_a_conta_da_ultima_nota_que_saiu_entra_na_proxima_da_mesma_empresa(self):
		gestor, outro = self.gestor(), self.gestor()
		self.nota_da_empresa(gestor, pagamento_pix="rascunho@exemplo.com")
		nova = lambda ator: frappe.db.get_value("Nota", self.nota_da_empresa(ator, pagamento_pix=None), "pagamento_pix")
		self.assertIsNone(nova(gestor))  # rascunho não conta
		self.processar(self.nota_da_empresa(gestor, pagamento_pix="frota@exemplo.com"), gestor)
		self.assertEqual(nova(gestor), "frota@exemplo.com")
		self.assertIsNone(nova(outro))  # a de uma Empresa não entra na outra

	def test_com_ate_3_caminhoes_o_ciot_e_digitado(self):
		gestor = self.gestor(caminhoes=3)
		nota = self.como(gestor, emissao.salvar, **nota_completa(veiculo=gestor.veiculo, motorista=gestor.motorista, ciot=""))
		self.assertIn("o CIOT (12 números) e o CPF ou CNPJ de quem o gerou", nota["pendencias"])
		nota = self.como(gestor, emissao.salvar, nota=nota["name"], ciot="123456789012")
		self.assertEqual(nota["situacao"], "Pronta para emitir")

	def test_operador_sem_permissao_nao_emite(self):
		gestor = self.gestor()
		operador = self.convidado(gestor)
		nota = self.nota_da_empresa(operador, gestor)  # prepara a Nota, mas não emite
		with self.assertRaisesRegex(frappe.PermissionError, "não tem permissão para emitir"):
			self.emitir(nota, ator=operador)
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Pronta para emitir")

		self.como(gestor, empresa.mudar, operador.membro, pode_emitir=1)
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.processar(nota, operador).situacao, "Autorizada")

	def test_operador_sem_permissao_de_emitir_nao_cancela_a_nfse(self):
		gestor = self.gestor()
		operador = self.convidado(gestor)
		nota = self.processar(self.nota_da_empresa(gestor, **na_cidade()), gestor)
		self.assertEqual([d.situacao for d in nota.documentos], ["Autorizado"], nota.motivo_situacao)
		self.enfileirar.reset_mock()
		with self.assertRaisesRegex(frappe.PermissionError, "não tem permissão para emitir"):
			self.como(operador, eventos.cancelar, nota.name, DESISTIU["justificativa"], 0, DESISTIU["codigo"])
		self.enfileirar.assert_not_called()

	def test_pessoa_removida_perde_o_acesso_na_hora(self):
		gestor = self.gestor()
		operador = self.convidado(gestor, pode_emitir=1)
		nota = self.nota_da_empresa(gestor)
		self.assertEqual(self.http_ler(operador, nota).status_code, 200)

		self.como(gestor, empresa.remover, operador.membro)
		frappe.db.commit()  # nosemgrep

		# A mesma sessão, já sem papel nenhum: 403 com o mesmo texto para a Nota que existe e para a que não existe.
		existe, nao_existe = (self.http_ler(operador, nome) for nome in (nota, "zzzzzzzzzz"))
		self.assertEqual((existe.status_code, existe.text), (403, nao_existe.text))
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(operador, emissao.ler, nota)
		with self.assertRaises(frappe.DoesNotExistError):
			self.emitir(nota, ator=operador)
		with self.assertRaises(frappe.PermissionError):  # sem o papel da equipe, nem lista
			self.como(operador, frappe.get_list, "Nota", pluck="name")
		self.assertIsNone(self.como(operador, empresa.minha)["empresa"])
		self.assertNotIn(empresa.PAPEL, frappe.get_roles(operador.usuario))

	# --- equipe ---

	def test_outro_gestor_poe_o_a1_dele_no_lugar_quando_quem_enviou_saiu(self):
		dono = self.gestor()
		emitente = self.emitente(dono)
		sucessor, operador = self.convidado(dono, "Gestor", 1), self.convidado(dono, "Operador", 1)
		novo = lambda ator: base64.b64encode(gerar_a1(emitente.cnpj, SENHA, razao_social="TRANSPORTADORA FICTICIA LTDA", cpf=ator.cpf)).decode()
		# Quem não é Gestor não troca o certificado de ninguém, nem com um que responde pelo CNPJ.
		with self.assertRaisesRegex(frappe.ValidationError, "certificado ativo em outra conta"):
			self.como(operador, certificado.enviar, novo(operador), SENHA, operador.navegador.publica())
		frappe.db.rollback()

		membro = next(m["name"] for m in self.como(sucessor, empresa.minha)["equipe"] if m["cpf"] == dono.cpf)
		self.como(sucessor, empresa.remover, membro)
		self.como(sucessor, certificado.enviar, novo(sucessor), SENHA, sucessor.navegador.publica())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.como(sucessor, empresa.minha)["empresa"]["name"], dono.empresa)
		trocado = frappe.get_doc("Emitente", emitente.name)
		self.assertNotEqual(trocado.certificado, emitente.certificado)
		self.assertEqual(frappe.db.get_value("Certificado", trocado.certificado, "situacao"), "Ativo")
		# Quem já emitia continua emitindo, agora com o certificado novo.
		nota = self.processar(self.nota_da_empresa(operador, dono), operador)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)

	def test_gestor_removido_nao_volta_com_o_a1_que_tinha_enviado_antes(self):
		dono = self.gestor()
		emitente = self.emitente(dono)
		sucessor = self.convidado(dono, "Gestor", 1)
		membro = next(m["name"] for m in self.como(sucessor, empresa.minha)["equipe"] if m["cpf"] == dono.cpf)
		self.como(sucessor, empresa.remover, membro)
		with self.assertRaisesRegex(frappe.ValidationError, "Envie primeiro o certificado A1"):
			self.como(dono, empresa.criar)
		self.assertIsNone(self.como(dono, empresa.minha)["empresa"])
		# Com um A1 enviado agora, ele prova de novo que responde pelo CNPJ.
		novo = base64.b64encode(gerar_a1(emitente.cnpj, SENHA, razao_social="TRANSPORTADORA FICTICIA LTDA", cpf=dono.cpf)).decode()
		self.como(dono, certificado.enviar, novo, SENHA, dono.navegador.publica())
		self.assertEqual(self.como(dono, empresa.criar)["eu"]["papel"], "Gestor")

	def test_quem_enviou_o_a1_e_saiu_da_gestao_nao_mexe_mais_no_cnpj_da_empresa(self):
		for saida in ("remover", "Operador"):
			dono = self.gestor()
			emitente = self.emitente(dono)
			outro = self.convidado(dono, "Gestor", 1)
			membro = next(m["name"] for m in self.como(outro, empresa.minha)["equipe"] if m["cpf"] == dono.cpf)
			self.como(outro, empresa.remover, membro) if saida == "remover" else self.como(outro, empresa.mudar, membro, saida, 1)
			with self.subTest(saida):
				self.assertIsNone(self.como(dono, certificado.meu_certificado)["emitente"])
				with self.assertRaises(frappe.ValidationError):
					self.como(dono, certificado.salvar_emitente, numero="1")
				with self.assertRaisesRegex(frappe.ValidationError, "Não há certificado"):
					self.como(dono, certificado.remover, 1)
				visto = self.como(outro, certificado.meu_certificado)
				self.assertEqual((visto["emitente"]["cnpj"], visto["certificado"]["situacao"]), (emitente.cnpj, "Ativo"))

	def test_documentos_salva_no_cnpj_que_mostra_mesmo_para_o_gestor_de_outra_empresa(self):
		dono = self.gestor()
		outro = self.convidado(dono, "Gestor", 1)
		proprio = gerar_cnpj()
		a1 = base64.b64encode(gerar_a1(proprio, SENHA, razao_social="OUTRA FICTICIA LTDA", cpf=outro.cpf)).decode()
		self.como(outro, certificado.enviar, a1, SENHA, outro.navegador.publica())
		salvo = self.como(outro, certificado.salvar_emitente, numero="99")["emitente"]
		self.assertEqual((salvo["cnpj"], salvo["numero"]), (proprio, "99"))
		self.assertNotEqual(self.como(dono, empresa.minha)["empresa"]["numero"], "99")

	def test_qualquer_gestor_salva_o_regime_a_inscricao_e_o_endereco_da_empresa(self):
		dono = self.gestor()
		outro, operador = self.convidado(dono, "Gestor", 1), self.convidado(dono, "Operador", 1)
		novo = {"regime": "3", "logradouro": "Rua do Galpão Fictício", "numero": "77"}
		self.como(outro, certificado.salvar_emitente, da_empresa=1, **novo)
		visto = self.como(dono, empresa.minha)["empresa"]
		self.assertEqual({c: visto[c] for c in novo}, novo)
		with self.assertRaisesRegex(frappe.PermissionError, "Só o Gestor"):
			self.como(operador, certificado.salvar_emitente, da_empresa=1, numero="1")

	def test_a_empresa_ve_que_o_rntrc_dela_esta_parado_na_antt(self):
		gestor = self.gestor()
		rntrc = frappe.db.get_value("Empresa", gestor.empresa, "rntrc")
		linha = frappe.get_doc({"doctype": "RNTRC da ANTT", "rntrc": rntrc, "documento": "1", "situacao": "VENCIDO"}).insert()
		self.addCleanup(frappe.db.delete, "RNTRC da ANTT", {"name": linha.name})
		self.assertIn(f"o RNTRC {rntrc} está como VENCIDO", self.como(gestor, empresa.minha)["aviso_rntrc"])

	def test_a_equipe_da_empresa_suspensa_ve_o_motivo_e_qualquer_gestor_recorre(self):
		dono = self.gestor()
		outro, operador = self.convidado(dono, "Gestor", 1), self.convidado(dono, "Operador", 1)
		emitente = self.emitente(dono)
		self.addCleanup(frappe.db.delete, "Suspensao do Emitente", {"emitente": emitente.name})
		frappe.set_user("Administrator")
		frappe.get_doc({"doctype": "Suspensao do Emitente", "documento": emitente.cnpj, "motivo": suspensao.FRAUDE, "descricao": "Teste"}).insert()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		ve = lambda ator: self.como(ator, suspensao.minha_suspensao)["suspensao"]
		self.assertEqual((ve(operador)["motivo"], ve(operador)["pode_recorrer"]), (suspensao.FRAUDE, False))
		with self.assertRaisesRegex(frappe.PermissionError, "Só o Gestor"):
			self.como(operador, suspensao.recorrer, "Não fomos nós.")
		self.assertTrue(ve(outro)["pode_recorrer"])
		self.assertEqual(self.como(outro, suspensao.recorrer, "Não fomos nós.")["suspensao"]["situacao"], "Em recurso")

	def test_gestor_convida_marca_quem_emite_e_ve_e_remove_aparelhos(self):
		gestor = self.gestor()
		convidada = self.logado()
		digitado = f"{frappe.generate_hash(length=10)}@exemplo.com"
		self.como(gestor, empresa.convidar, convidada.cpf, digitado, "Operador", 1)
		frappe.db.commit()  # nosemgrep
		# O convite vai ao e-mail que o Gestor digitou, nunca ao da conta: ela pode ser de quem registrou o CPF antes do dono.
		self.assertTrue(frappe.db.exists("E-mail Simulado", {"destino": digitado, "assunto": ["like", "Convite%"]}))
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": convidada.email, "assunto": ["like", "Convite%"]}))
		# E o Gestor vê só o e-mail que digitou: convidar um CPF não revela o e-mail da conta dele.
		vista = self.como(gestor, empresa.minha)["equipe"]
		self.assertEqual([m["email"] for m in vista if m["cpf"] == convidada.cpf], [digitado])
		with self.assertRaisesRegex(frappe.ValidationError, "Informe o e-mail"):
			self.como(gestor, empresa.convidar, self.logado().cpf)
		frappe.db.rollback()
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(self.eu, empresa.aceitar, self.como(convidada, empresa.convites)[0]["name"], "000000", Navegador().publica(), PIN)
		with self.assertRaisesRegex(frappe.PermissionError, "Entre com o seu CPF"):
			self.como(frappe._dict(usuario="Guest"), empresa.convites)

		convite = self.como(convidada, empresa.convites)[0]
		self.assertEqual(convite["empresa"], "TRANSPORTADORA FICTICIA LTDA")
		frappe.set_user(convidada.usuario)  # sessão sem entrada recente: uma sessão roubada não vira aparelho da equipe
		with self.assertRaisesRegex(frappe.PermissionError, "entre de novo"):
			empresa.aceitar(convite["name"], self.codigo_do_convite(digitado), convidada.navegador.publica())
		frappe.set_user("Administrator")
		frappe.db.rollback()
		# Só o CPF não basta: sem o código do convite, ninguém entra na equipe, e cinco erros gastam o código.
		codigo = self.codigo_do_convite(digitado)
		errado = f"{(int(codigo) + 1) % 10**6:06d}"
		recusa = self.como(convidada, empresa.aceitar, convite["name"], errado, convidada.navegador.publica())
		self.assertEqual(recusa, {"erro": "Código errado."})
		self.assertEqual(self.como(convidada, empresa.minha)["empresa"], None)
		self.assertFalse(frappe.db.exists("Aparelho", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": convidada.cpf})}))
		self.como(convidada, empresa.aceitar, convite["name"], codigo, convidada.navegador.publica())
		aviso = frappe.get_last_doc("E-mail Simulado", {"destino": convidada.email})
		self.assertEqual(aviso.assunto, "Um aparelho passou a emitir pela sua conta")
		frappe.db.commit()  # nosemgrep

		minha = self.como(gestor, empresa.minha)
		self.assertEqual(
			sorted((m["cpf"], m["papel"], m["pode_emitir"], m["situacao"]) for m in minha["equipe"]),
			sorted([(gestor.cpf, "Gestor", 1, "Ativo"), (convidada.cpf, "Operador", 1, "Ativo")]),
		)
		dela = next(a for a in minha["aparelhos"] if a["cpf"] == convidada.cpf)
		with self.assertRaisesRegex(frappe.PermissionError, "Só o Gestor"):
			self.como(convidada, empresa.convidar, gerar_cpf(), "x@exemplo.com")
		with self.assertRaisesRegex(frappe.PermissionError, "Só o Gestor"):
			self.como(convidada, empresa.remover_aparelho, dela["name"])

		self.como(gestor, empresa.remover_aparelho, dela["name"])
		frappe.db.commit()  # nosemgrep
		nota = self.nota_da_empresa(convidada, gestor)
		with self.assertRaisesRegex(frappe.PermissionError, "Este aparelho só lê"):
			self.emitir(nota, ator=convidada)

	# --- isolamento ---

	def test_duas_empresas_e_um_caminhoneiro_nenhum_le_dados_do_outro(self):
		a, b = self.gestor(), self.gestor()
		notas = {"a": self.nota_da_empresa(a), "b": self.nota_da_empresa(b), "tac": self.nova_nota()}
		atores = {"a": a, "b": b, "tac": self.eu}
		for quem, ator in atores.items():
			self.assertEqual(self.como(ator, frappe.get_list, "Nota", pluck="name"), [notas[quem]])
			for outro, nota in notas.items():
				if outro != quem:
					with self.assertRaises(frappe.DoesNotExistError):
						self.como(ator, emissao.ler, nota)
					with self.assertRaises(frappe.DoesNotExistError):
						self.como(ator, emissao.salvar, nota=nota, produto="Milho")
		self.assertEqual(self.como(self.eu, empresa.minha)["empresa"], None)
		self.assertEqual([v["name"] for v in self.como(b, empresa.minha)["veiculos"]], [b.veiculo])
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(b, empresa.remover_da_frota, "Veiculo", a.veiculo)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(b, empresa.salvar_motorista, motorista=a.motorista, nome="TROCADO")
		with self.assertRaisesRegex(frappe.ValidationError, "motorista da Empresa"):
			self.como(b, emissao.salvar, nota=notas["b"], motorista=a.motorista)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(b, empresa.remover, frappe.db.get_value("Membro da Empresa", {"empresa": a.empresa}))
		self.assertEqual(frappe.db.get_value("Nota", notas["a"], "produto"), "Soja em grãos")

	# --- PDFs para o motorista ---

	def test_pdfs_vao_ao_motorista_por_email_ou_whatsapp(self):
		if not pango():
			self.skipTest("WeasyPrint sem o Pango neste sistema")
		gestor = self.gestor()
		operador = self.convidado(gestor)
		nota = self.processar(self.nota_da_empresa(gestor), gestor).name

		self.como(operador, emissao.enviar_ao_motorista, nota, "E-mail")
		anexos = frappe.db.get_value("E-mail Simulado", {"destino": gestor.email_motorista}, "anexos").split("\n")
		self.assertEqual([n.split("-")[0] for n in anexos], ["DACTE", "DAMDFE"])

		with self.assertRaisesRegex(frappe.ValidationError, "WhatsApp não está ligado"):
			self.como(operador, emissao.enviar_ao_motorista, nota, "WhatsApp")
		frappe.db.set_single_value(CONFIG, "whatsapp_ativo", 1)
		self.como(operador, emissao.enviar_ao_motorista, nota, "WhatsApp")
		self.assertEqual(
			frappe.db.get_value("WhatsApp Simulado", {"numero": "61988887777"}, "anexos").split("\n"), anexos
		)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(self.eu, emissao.enviar_ao_motorista, nota, "E-mail")

	def test_quem_ja_esta_numa_empresa_nao_entra_em_outra(self):
		"""O app não pergunta por qual Empresa é a Nota: nas duas, ela não emitiria nem abriria o Plano."""
		primeira, segunda = self.gestor(), self.gestor()
		convidado = self.convidado(primeira, pode_emitir=1)
		self.como(segunda, empresa.convidar, convidado.cpf, convidado.email)
		frappe.db.commit()  # nosemgrep
		convite = self.como(convidado, empresa.convites)[0]["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "já está na equipe de outra Empresa"):
			self.como(convidado, empresa.aceitar, convite, "000000", convidado.navegador.publica())
		self.assertEqual(self.como(convidado, empresa.minha)["empresa"]["name"], primeira.empresa)
		self.nota_da_empresa(convidado, primeira)

	def test_o_que_sai_da_frota_sai_das_notas_abertas_e_se_escolhe_outro(self):
		gestor = self.gestor(caminhoes=2)
		nota = self.nota_da_empresa(gestor)
		for doctype, campo in (("Motorista", "motorista"), ("Veiculo", "veiculo")):
			self.como(gestor, empresa.remover_da_frota, doctype, getattr(gestor, campo))
			lida = self.como(gestor, emissao.ler, nota)
			self.assertEqual((lida["situacao"], lida[campo]), ("Rascunho", None))
			self.assertIn("motorista" if campo == "motorista" else "veículo", " ".join(lida["pendencias"]))
		self.como(gestor, emissao.salvar, nota=nota, produto="Milho")

	def test_copiar_a_nota_da_empresa_cria_outra_dela_sem_o_motorista_que_saiu(self):
		gestor = self.gestor()
		nota = self.nota_da_empresa(gestor)
		operador = self.convidado(gestor)
		copia = frappe.get_doc("Nota", self.como(operador, emissao.copiar, nota))
		self.assertEqual((copia.empresa, copia.veiculo, copia.motorista), (gestor.empresa, gestor.veiculo, gestor.motorista))

		self.como(gestor, empresa.remover_da_frota, "Motorista", gestor.motorista)
		copia = frappe.get_doc("Nota", self.como(gestor, emissao.copiar, nota))
		self.assertEqual((copia.veiculo, copia.motorista, copia.condutor_cpf), (gestor.veiculo, None, None))
		with self.assertRaises(frappe.DoesNotExistError):  # a de outra Empresa responde como a que não existe
			self.como(self.gestor(), emissao.copiar, nota)
