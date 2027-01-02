"""Suspensão do Emitente e comprometimento em massa (#71, spec #51): MariaDB de verdade, XML nos XSD oficiais,
assinatura com o A1 fictício e a chave do vínculo; falsos só nos simuladores do Simulado (autorizadores,
DFeDistPAA e DFeManSitPAA, e-mail), os mesmos do app.
"""

import base64
import json
from unittest.mock import patch

import frappe
from cryptography.hazmat.primitives.asymmetric import rsa
from frappe.utils import add_days, getdate
from frappe.utils.password import get_decrypted_password, set_encrypted_password

from rota.emissor import liberacao, suspensao, test_paa
from rota.emissor.test_dois_apps import NosDoisApps
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_painel import ComAdmin
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores, certificado, cifra, conta, vinculo_paa
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import enviar_a1
from rota.nucleo.test_certificado import SENHA as SENHA_A1
from rota.nucleo.test_certificado import gerar_cnpj
from rota.nucleo.test_cifra_e_revogacao import Cofre
from rota.nucleo.test_configuracao import CNPJ_CNTA
from rota.tests.certificados import CONFIG, gerar_a1
from rota.tests.escritas import aparece

DOCTYPE = "Suspensao do Emitente"


class TestSuspensao(NosDoisApps, ComAdmin, Emissao):
	"""Um caminhoneiro com CNPJ (A1), um autônomo no PAA e um admin da CNTA, tudo no Simulado."""

	zerar_feed = test_paa.TestPAA.zerar_feed
	svrs_vincula = test_paa.TestPAA.svrs_vincula
	tac_cpf = test_paa.TestPAA.tac_cpf
	restaurar = test_paa.TestPAA.restaurar
	autorizada = test_paa.TestPAA.autorizada
	pedir = test_paa.TestPAA.pedir
	conferir_paa = test_paa.TestPAA.conferir_paa
	cnta = test_paa.TestPAA.cnta

	def setUp(self):
		super().setUp()
		antes = frappe.db.get_singles_dict(CONFIG)
		antes = {c: antes.get(c) for c in test_paa.CAMPOS_CNTA}
		self.addCleanup(self.restaurar, antes)
		frappe.db.set_single_value(CONFIG, {"paa_ativo": 1, "cnta_cnpj": CNPJ_CNTA, "cnta_razao_social": "CNTA FICTICIA"})
		pfx = gerar_a1(CNPJ_CNTA, SENHA_A1, "CNTA FICTICIA", cpf=test_paa.CPF_RESPONSAVEL_CNTA)
		enviar_a1("cnta", base64.b64encode(pfx).decode(), SENHA_A1)
		frappe.db.commit()  # nosemgrep
		self.zerar_feed()
		self.chave = rsa.generate_private_key(public_exponent=65537, key_size=1024)
		self.tac = self.tac_cpf()
		for integracao in ("autorizador_cte", "autorizador_mdfe", "emissor_nacional", "dfedistpaa", "email"):
			self.addCleanup(adaptadores.escolher_resposta, integracao, adaptadores.simulador(integracao).respostas[0])

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		emitentes = frappe.get_all("Emitente", {"cpf": ["in", self.cpfs]}, pluck="name")
		emitentes += frappe.get_all("Emitente", {"pessoa": ["in", frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")]}, pluck="name")
		frappe.db.delete(DOCTYPE, {"emitente": ["in", emitentes]})
		vinculos = frappe.get_all("Vinculo PAA", {"cpf": ["in", self.cpfs]}, pluck="name")
		frappe.db.delete("__Auth", {"doctype": "Vinculo PAA", "name": ["in", vinculos]})
		frappe.db.delete("Vinculo PAA", {"name": ["in", vinculos]})
		frappe.db.delete("E-mail Simulado", {"destino": ["in", self.emails + self.usuarios]})
		self.zerar_feed()
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	# --- quem suspende ---

	def como_usuario(self, usuario, funcao, *args, **kwargs):
		frappe.set_user(usuario)
		try:
			return funcao(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def suspender(self, documento, motivo, usuario=None, **mudancas):
		dados = {"doctype": DOCTYPE, "documento": documento, "motivo": motivo, "descricao": "Fato fictício do teste", **mudancas}
		doc = self.como_usuario(usuario or self.admin, lambda: frappe.get_doc(dados).insert())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return doc

	def avisos(self, ator):
		return frappe.get_all("E-mail Simulado", {"destino": ator.email}, ["assunto", "texto"], order_by="creation")

	# --- o que a suspensão bloqueia e o que não ---

	def test_suspenso_encerra_mdfe_mas_nao_cria_nota(self):
		nota = self.autorizada()

		self.suspender(self.tac.cpf, "Uso em desacordo com o termo do PAA")

		with self.assertRaisesRegex(frappe.ValidationError, "suspensa"):
			self.nova_nota(self.tac)
		lida, doc = self.pedir(nota.name, "Encerrar")
		self.assertEqual(doc.situacao, "Encerrada", doc.motivo_situacao)
		self.conferir_paa(doc.eventos[0].xml)
		validar_xml(doc.eventos[0].xml, "mdfe-300b-nt2025001-1.04/eventoMDFe_v3.00.xsd")

	def test_aviso_com_motivo_e_prazo_e_a_emissao_volta_quando_a_cnta_reativa(self):
		pronta = self.nova_nota(self.tac)

		doc = self.suspender(self.tac.cpf, "Uso em desacordo com o termo do PAA")

		aviso = self.avisos(self.tac)[-1]
		self.assertIn("suspendeu a emissão", aviso.texto)
		self.assertIn("uso em desacordo com o termo do paa", aviso.texto)
		self.assertIn(frappe.utils.formatdate(add_days(getdate(), 7)), aviso.texto)
		self.assertIn("Encerrar MDF-e, cancelar, fazer carta de correção e incluir condutor continuam liberados", aviso.texto)
		with self.assertRaisesRegex(frappe.ValidationError, "suspensa"):
			self.emitir(pronta, self.tac)
		self.assertEqual(self.como(self.tac, vinculo_paa.meu_vinculo)["situacao"], "Suspenso")

		doc.situacao = "Reativado"
		self.como_usuario(self.admin, doc.save)
		frappe.db.commit()  # nosemgrep

		self.assertIn("liberada de novo", self.avisos(self.tac)[-1].texto)
		self.assertEqual(self.emitir(pronta, self.tac)["situacao"], "Emitindo")
		acoes = frappe.get_all("Evento de Auditoria", {"referencia_nome": doc.name}, pluck="acao", order_by="creation")
		self.assertEqual(acoes, ["Emitente suspenso", "Emitente reativado"])

	def test_recurso_pelo_app_em_7_dias_e_decisao_da_plataforma_em_5_dias_corridos(self):
		doc = self.suspender(self.tac.cpf, "Uso em desacordo com o termo do PAA")
		self.assertTrue(self.como(self.tac, suspensao.minha_suspensao)["suspensao"]["pode_recorrer"])

		lida = self.como(self.tac, suspensao.recorrer, "Fui eu mesmo que emiti, tenho os contratos.")["suspensao"]
		frappe.db.commit()  # nosemgrep

		self.assertEqual(lida["situacao"], "Em recurso")
		self.assertEqual(getdate(lida["decidir_ate"]), getdate(add_days(getdate(), 5)))
		self.assertTrue(frappe.db.exists("Alerta", {"alvo": f"Recurso da suspensão {doc.name}", "resolvido_em": ["is", "not set"]}))
		doc.reload()
		doc.situacao = "Reativado"
		with self.assertRaises(frappe.PermissionError):  # o recurso é da plataforma, não da CNTA
			self.como_usuario(self.admin, doc.save)
		doc.reload()
		doc.situacao = "Mantida"
		with self.assertRaisesRegex(frappe.ValidationError, "fundamento"):
			doc.save()
		doc.reload()
		doc.situacao, doc.decisao = "Mantida", "Os contratos não batem com as Notas emitidas."
		doc.save()
		frappe.db.commit()  # nosemgrep

		self.assertIn("Os contratos não batem", self.avisos(self.tac)[-1].texto)
		self.assertTrue(frappe.db.get_value("Alerta", {"alvo": f"Recurso da suspensão {doc.name}"}, "resolvido_em"))
		with self.assertRaisesRegex(frappe.ValidationError, "suspensa"):
			self.nova_nota(self.tac)

	def test_recurso_depois_de_7_dias_e_recusado(self):
		doc = self.suspender(self.tac.cpf, "Uso em desacordo com o termo do PAA")
		frappe.db.set_value(DOCTYPE, doc.name, "recurso_ate", add_days(getdate(), -1))
		frappe.db.commit()  # nosemgrep

		self.assertFalse(self.como(self.tac, suspensao.minha_suspensao)["suspensao"]["pode_recorrer"])
		with self.assertRaisesRegex(frappe.ValidationError, "prazo do recurso acabou"):
			self.como(self.tac, suspensao.recorrer, "Tarde demais")

	def test_dias_uteis_pulam_o_fim_de_semana_e_os_feriados_nacionais(self):
		sexta = getdate("2026-12-25")
		self.assertEqual(suspensao.dias_uteis(sexta, 5), getdate("2027-01-04"))  # 1º de janeiro não conta
		self.assertEqual(suspensao.dias_uteis(getdate("2026-12-21"), 5), getdate("2026-12-29"))  # nem o Natal
		self.assertEqual(suspensao.dias_uteis(getdate("2026-11-19"), 1), getdate("2026-11-23"))  # 20/11, Lei 14.759

	# --- SVRS e Fisco ---

	def espelho(self):
		frappe.db.set_single_value(vinculo_paa.CURSOR, "proxima_leitura", None)
		frappe.db.commit()  # nosemgrep
		vinculo_paa.ler_dfedistpaa()
		frappe.db.rollback()
		return frappe.db.get_value("Espelho PAA", self.tac.cpf, "situacao")

	def test_suspensao_sem_fraude_nem_chave_comprometida_nao_desfaz_o_vinculo(self):
		for motivo, fisco in (("Uso em desacordo com o termo do PAA", False), ("Suspeita de uso indevido, perda ou roubo da chave", True)):
			doc = self.suspender(self.tac.cpf, motivo)

			self.assertEqual(self.espelho(), "Ativo", motivo)
			self.assertFalse(doc.desvinculado_em)
			self.assertEqual(bool(doc.aviso_fisco_em), fisco, motivo)
			doc.situacao = "Reativado"
			self.como_usuario(self.admin, doc.save)
			frappe.db.commit()  # nosemgrep

	def test_a_suspensao_por_perda_ou_roubo_derruba_os_dois_apps_e_as_outras_nao(self):
		apps = self.nos_dois(self.tac)
		doc = self.suspender(self.tac.cpf, "Uso em desacordo com o termo do PAA")
		self.assertEqual(len(self.ativas(self.tac)), 2)
		doc.situacao = "Reativado"
		self.como_usuario(self.admin, doc.save)

		self.suspender(self.tac.cpf, "Suspeita de uso indevido, perda ou roubo da chave")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		self.assertFora(self.tac, apps)

	def test_fraude_desfaz_o_vinculo_na_svrs_avisa_o_fisco_e_o_mdfe_ainda_encerra(self):
		nota = self.autorizada()

		doc = self.suspender(self.tac.cpf, "Fraude")

		self.assertTrue(doc.aviso_fisco_em and doc.desvinculado_em)
		self.assertEqual(self.espelho(), "Desfeito")
		self.assertIn("desfeito na SVRS", self.avisos(self.tac)[-1].texto)
		acoes = frappe.get_all("Evento de Auditoria", {"referencia_nome": ["in", (doc.name, doc.emitente)]}, pluck="acao")
		self.assertIn("Aviso ao Fisco registrado", acoes)
		self.assertIn("Vínculo PAA desfeito na SVRS", acoes)
		_lida, encerrada = self.pedir(nota.name, "Encerrar")
		self.assertEqual(encerrada.situacao, "Encerrada", encerrada.motivo_situacao)

	def test_svrs_sem_resposta_a_suspensao_vale_e_salvar_de_novo_desfaz(self):
		adaptadores.escolher_resposta("dfedistpaa", "Sem resposta")
		frappe.db.commit()  # nosemgrep

		doc = self.suspender(self.tac.cpf, "Chave ou certificado comprometido")

		self.assertFalse(doc.desvinculado_em)
		with self.assertRaisesRegex(frappe.ValidationError, "suspensa"):
			self.nova_nota(self.tac)
		adaptadores.escolher_resposta("dfedistpaa", "Responder")
		doc.reload()
		self.como_usuario(self.admin, doc.save)
		frappe.db.commit()  # nosemgrep
		self.assertTrue(frappe.db.get_value(DOCTYPE, doc.name, "desvinculado_em"))
		self.assertEqual(self.espelho(), "Desfeito")

	# --- caminho A1 e quem vê o quê ---

	def test_o_que_a_sefaz_ou_a_equipe_decide_do_cnpj_antigo_nao_o_traz_de_volta(self):
		"""Quem trocou de CNPJ emite pelo último que escolheu: a resposta que chega para o antigo não muda a escolha."""
		antigo = self.emitente().name
		pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA_A1, cpf=self.eu.cpf)).decode()
		self.como(self.eu, certificado.enviar, pfx, SENHA_A1)
		novo = self.como(self.eu, certificado.meu_emitente).name
		self.assertNotEqual(novo, antigo)
		cnpj = frappe.db.get_value("Emitente", antigo, "cnpj")
		respostas = {
			"recusado": lambda: liberacao.recusado(antigo),
			"autorizado": lambda: liberacao.cte_autorizado(antigo),
			"suspenso": lambda: self.suspender(cnpj, "Fraude", usuario="Administrator"),
		}
		for nome, responder in respostas.items():
			with self.subTest(nome):
				frappe.db.set_value("Emitente", antigo, "modified", "2026-01-01", update_modified=False)
				responder()
				self.assertEqual(self.como(self.eu, certificado.meu_emitente).name, novo)

	def test_a1_so_a_plataforma_suspende_e_so_por_fraude_ou_certificado_comprometido(self):
		cnpj = self.emitente().cnpj
		with self.assertRaises(frappe.PermissionError):
			self.suspender(cnpj, "Fraude")
		with self.assertRaisesRegex(frappe.ValidationError, "só por fraude ou certificado comprometido"):
			self.suspender(cnpj, "Suspeita de uso indevido, perda ou roubo da chave", usuario="Administrator")

		doc = self.suspender(cnpj, "Chave ou certificado comprometido", usuario="Administrator")

		self.assertEqual((doc.caminho, doc.aviso_fisco_em, doc.desvinculado_em), ("A1", None, None))
		self.assertIn("A plataforma suspendeu", self.avisos(self.eu)[-1].texto)
		with self.assertRaisesRegex(frappe.ValidationError, "suspensa"):
			self.nova_nota()
		# O admin da CNTA não vê a suspensão do A1, nem na lista nem aberta.
		frappe.set_user(self.admin)
		try:
			self.assertEqual(frappe.get_list(DOCTYPE, {"name": doc.name}), [])
			self.assertFalse(frappe.has_permission(DOCTYPE, "read", doc=doc))
		finally:
			frappe.set_user("Administrator")

	def test_o_mesmo_emitente_nao_tem_duas_suspensoes_abertas(self):
		self.suspender(self.tac.cpf, "Uso em desacordo com o termo do PAA")
		with self.assertRaisesRegex(frappe.ValidationError, "já está suspenso"):
			self.suspender(self.tac.cpf, "Fraude")

	# --- comprometimento em massa ---

	def em_massa(self, descricao="Vazamento fictício do Vault, só deste teste"):
		def desfazer():
			frappe.db.rollback()
			for nome, emitente in frappe.db.get_values(DOCTYPE, {"em_massa": 1}, ["name", "emitente"]):
				frappe.db.set_value("Emitente", emitente, {"suspenso": 0, "motivo_suspensao": None})
				frappe.db.delete(DOCTYPE, nome)
			frappe.db.commit()  # nosemgrep

		self.addCleanup(desfazer)
		return suspensao.comprometimento_em_massa(descricao)

	def test_comprometimento_em_massa_suspende_desvincula_apaga_os_a1_rotaciona_e_prepara_a_anpd(self):
		nota = self.autorizada()
		vinculo = frappe.db.get_value("Emitente", {"cpf": self.tac.cpf}, "vinculo_paa")
		antes = get_decrypted_password("Vinculo PAA", vinculo, "envelope")
		a1 = self.emitente().certificado

		r = self.em_massa()

		self.assertEqual(r["falhas"], [])
		paa = frappe.get_doc(DOCTYPE, {"documento": self.tac.cpf, "em_massa": 1})
		self.assertTrue(paa.desvinculado_em and paa.aviso_fisco_em)
		self.assertEqual(self.espelho(), "Desfeito")
		self.assertIn("desfeito na SVRS", self.avisos(self.tac)[-1].texto)
		# A1: a chave cifrada sai, o titular revoga na certificadora e envia de novo.
		self.assertEqual(frappe.db.get_value("Certificado", a1, "situacao"), "Removido")
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": a1}))
		self.assertIn("Revogue esse certificado na certificadora", self.avisos(self.eu)[-1].texto)
		for ator in (self.tac, self.eu):
			with self.assertRaisesRegex(frappe.ValidationError, "suspensa"):
				self.nova_nota(ator)
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "Aviso à SVRS do comprometimento em massa registrado"}))
		# A CNTA, controladora, recebe o rascunho com o mínimo do art. 48, § 1º, da LGPD.
		anpd = frappe.get_all("E-mail Simulado", {"destino": self.admin}, ["assunto", "texto"])
		self.assertEqual(len(anpd), 1)
		for item in ("art. 48", "I. Natureza", "II. Titulares", "III. Medidas", "IV. Riscos", "V. Motivos", "VI. Medidas", "Vazamento fictício"):
			self.assertIn(item, anpd[0].texto)
		self.assertFalse(aparece(self.tac.cpf, anpd[0].texto))
		# Chave mestra rotacionada: o envelope muda, a chave do vínculo é a mesma e o MDF-e ainda encerra com ela.
		depois = get_decrypted_password("Vinculo PAA", vinculo, "envelope")
		self.assertNotEqual(depois, antes)
		self.assertGreaterEqual(r["envelopes_reembrulhados"], 2)  # o vínculo e o A1 da CNTA
		_lida, encerrada = self.pedir(nota.name, "Encerrar")
		self.assertEqual(encerrada.situacao, "Encerrada", encerrada.motivo_situacao)
		self.conferir_paa(encerrada.eventos[0].xml)  # assinado com a chave do vínculo de antes

	def test_em_massa_com_uma_conta_excluida_no_meio_suspende_todos_os_outros(self):
		excluido = frappe.db.get_value("Emitente", {"cpf": self.tac.cpf}, "name")
		self.addCleanup(self.apagar_emitente, excluido)
		self.como(self.tac, conta.excluir)
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.envelopes("Vinculo PAA", {"emitente": excluido}), [])  # nada cifrado ficou para trás

		r = self.em_massa()

		self.assertEqual(r["falhas"], [])
		self.assertTrue(frappe.db.get_value("Emitente", self.emitente().name, "suspenso"))
		self.assertFalse(frappe.db.exists(DOCTYPE, {"emitente": excluido}))

	def apagar_emitente(self, nome):
		"""O tearDown acha os emitentes pelo CPF, que a exclusão da conta apagou."""
		for doctype in ("Vinculo PAA", "Certificado"):
			frappe.db.delete(doctype, {"emitente": nome})
		frappe.db.delete("Emitente", nome)
		frappe.db.commit()  # nosemgrep

	def suspensoes_avisadas(self, ator):
		return len([a for a in self.avisos(ator) if "Vazamento fictício" in a.texto])

	def envelopes(self, doctype, filtros):
		nomes = frappe.get_all(doctype, filtros, pluck="name")
		return [n for n in nomes if frappe.db.exists("__Auth", {"doctype": doctype, "name": n, "fieldname": "envelope"})]

	def test_conta_do_a1_excluida_nao_deixa_certificado_cifrado(self):
		emitente = self.emitente().name
		self.assertTrue(self.envelopes("Certificado", {"emitente": emitente}))
		self.addCleanup(self.apagar_emitente, emitente)
		self.como(self.eu, conta.excluir)
		self.assertEqual(self.envelopes("Certificado", {"emitente": emitente}), [])

	def test_em_massa_com_erro_em_uma_pessoa_suspende_as_outras_e_rodar_de_novo_refaz_so_o_que_faltou(self):
		a1 = self.emitente()
		outro = self.tac_cpf()
		do_tac = frappe.db.get_value("Emitente", {"cpf": self.tac.cpf}, "name")
		apagar, preparar = certificado.apagar_chave, suspensao.preparar

		def quebra_no_tac(doc):
			if doc.documento == self.tac.cpf:
				raise TypeError("erro forçado, só deste teste")
			preparar(doc)

		def quebra_no_a1(nome, situacao):
			if nome == a1.certificado:
				raise OSError("erro forçado, só deste teste")
			apagar(nome, situacao)

		with patch.object(suspensao, "preparar", quebra_no_tac), patch.object(certificado, "apagar_chave", quebra_no_a1):
			r = self.em_massa()

		self.assertCountEqual(
			r["falhas"], [{"quem": "ZE DO PAA", "passo": "suspender"}, {"quem": a1.razao_social, "passo": "apagar o A1"}]
		)
		self.assertFalse(frappe.db.get_value("Emitente", do_tac, "suspenso"))
		# O A1 que não apagou: suspenso e avisado do mesmo jeito.
		self.assertTrue(frappe.db.get_value("Emitente", a1.name, "suspenso"))
		self.assertEqual(self.suspensoes_avisadas(self.eu), 1)
		# Quem não falhou: tudo feito, mesmo vindo depois.
		do_outro = frappe.get_doc(DOCTYPE, {"documento": outro.cpf, "em_massa": 1})
		self.assertTrue(do_outro.desvinculado_em and do_outro.aviso_fisco_em and do_outro.avisado_em)
		self.assertGreaterEqual(r["envelopes_reembrulhados"], 1)
		self.assertIn("Passos que falharam e serão refeitos: 2", r["comunicacao_anpd"])
		avisos = len(self.avisos(self.eu)), len(self.avisos(outro))

		r = self.em_massa()

		self.assertEqual(r["falhas"], [])
		self.assertTrue(frappe.db.get_value("Emitente", do_tac, "suspenso"))
		self.assertEqual(self.envelopes("Certificado", {"emitente": a1.name}), [])
		self.assertEqual((len(self.avisos(self.eu)), len(self.avisos(outro))), avisos)  # sem aviso repetido

	def test_em_massa_o_email_que_falha_nao_desfaz_a_suspensao_e_sai_na_rodada_seguinte(self):
		adaptadores.escolher_resposta("email", "Falha no envio")
		frappe.db.commit()  # nosemgrep
		r = self.em_massa()
		self.assertIn({"quem": "ZE DO PAA", "passo": "avisar o emitente"}, r["falhas"])
		self.assertTrue(frappe.db.get_value("Emitente", {"cpf": self.tac.cpf}, "suspenso"))
		self.assertEqual(self.suspensoes_avisadas(self.tac), 0)

		adaptadores.escolher_resposta("email", adaptadores.simulador("email").respostas[0])
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.em_massa()["falhas"], [])
		self.assertEqual(self.suspensoes_avisadas(self.tac), 1)

	def test_em_massa_conta_o_envelope_que_nao_abre_sem_mostrar_o_conteudo(self):
		vinculo = frappe.db.get_value("Emitente", {"cpf": self.tac.cpf}, "vinculo_paa")
		set_encrypted_password("Vinculo PAA", vinculo, '{"cifra": "local", "chave": "x", "dados": "SEGREDO"}', "envelope")
		frappe.db.commit()  # nosemgrep

		r = self.em_massa()

		self.assertEqual(r["envelopes_que_nao_abriram"], [f"Vinculo PAA {vinculo} envelope"])
		self.assertGreaterEqual(r["envelopes_reembrulhados"], 1)  # o A1 da CNTA
		self.assertNotIn("SEGREDO", str(r) + str(frappe.get_all("Error Log", {"error": ["like", f"%{vinculo}%"]}, pluck="error")))

	def test_em_massa_apaga_o_a1_que_esperava_o_titular(self):
		nome = frappe.get_doc({"doctype": "Certificado", "situacao": "Aguardando o titular"}).insert(ignore_permissions=True, ignore_mandatory=True).name
		self.addCleanup(lambda: (frappe.db.delete("Certificado", nome), frappe.db.delete("__Auth", {"name": nome}), frappe.db.commit()))  # nosemgrep
		set_encrypted_password("Certificado", nome, "envelope fictício", "envelope")
		frappe.db.commit()  # nosemgrep

		self.assertEqual(self.em_massa()["falhas"], [])

		self.assertEqual(frappe.db.get_value("Certificado", nome, "situacao"), "Removido")
		self.assertEqual(self.envelopes("Certificado", {"name": nome}), [])

	def test_em_massa_com_a_svrs_fora_rodar_de_novo_desfaz_so_o_que_faltou(self):
		adaptadores.escolher_resposta("dfedistpaa", "Sem resposta")
		frappe.db.commit()  # nosemgrep

		primeira = self.em_massa()

		self.assertEqual(primeira["falhas"], [{"quem": "ZE DO PAA", "passo": "desfazer o vínculo na SVRS"}])
		with self.assertRaisesRegex(frappe.ValidationError, "suspensa"):
			self.nova_nota(self.tac)
		adaptadores.escolher_resposta("dfedistpaa", "Responder")
		frappe.db.commit()  # nosemgrep
		avisos = len(self.avisos(self.tac))

		segunda = self.em_massa()

		self.assertEqual(segunda["falhas"], [])
		self.assertEqual(self.espelho(), "Desfeito")
		self.assertEqual(len(self.avisos(self.tac)), avisos)  # sem aviso repetido
		self.assertEqual(frappe.db.count(DOCTYPE, {"documento": self.tac.cpf}), 1)

	def test_em_massa_pula_a_conta_excluida_que_ficou_sem_cpf_nem_cnpj(self):
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.tac.cpf})
		excluida = frappe.get_doc({"doctype": "Emitente", "pessoa": pessoa}).insert(ignore_permissions=True).name
		self.addCleanup(frappe.db.delete, "Emitente", {"name": excluida})
		frappe.db.set_value("Emitente", excluida, "certificado", self.emitente().certificado)

		self.em_massa()

		self.assertFalse(frappe.db.exists(DOCTYPE, {"emitente": excluida}))
		self.assertEqual(self.espelho(), "Desfeito")

	def test_em_massa_rodar_de_novo_nao_suspende_quem_ja_foi_reativado_neste_incidente(self):
		self.em_massa()
		doc = frappe.get_doc(DOCTYPE, {"documento": self.tac.cpf})
		doc.situacao = "Reativado"
		self.como_usuario(self.admin, doc.save)
		frappe.db.commit()  # nosemgrep

		self.em_massa()

		self.assertEqual(frappe.get_all(DOCTYPE, {"documento": self.tac.cpf}, pluck="situacao"), ["Reativado"])

	def test_em_massa_tambem_desvincula_quem_ja_estava_suspenso_por_outro_motivo(self):
		antes = self.suspender(self.tac.cpf, "Uso em desacordo com o termo do PAA")

		self.em_massa()

		antes.reload()
		self.assertTrue(antes.em_massa and antes.desvinculado_em)
		self.assertEqual(self.espelho(), "Desfeito")
		self.assertIn("Vazamento fictício", self.avisos(self.tac)[-1].texto)

		antes.situacao = "Reativado"
		self.como_usuario(self.admin, antes.save)
		frappe.db.commit()  # nosemgrep
		self.em_massa()
		self.assertEqual(frappe.get_all(DOCTYPE, {"documento": self.tac.cpf}, pluck="situacao"), ["Reativado"])

	def test_so_a_plataforma_roda_o_comprometimento_em_massa(self):
		with self.assertRaises(frappe.PermissionError):
			self.como_usuario(self.admin, suspensao.comprometimento_em_massa, "teste")


class TestRotacaoParaOCofre(Cofre):
	def test_a_rotacao_leva_ao_cofre_o_que_estava_com_a_chave_do_site(self):
		local = cifra.cifrar(b"ficticia")
		self.com_cofre()
		no_cofre = cifra.cifrar(b"outra")
		frappe.db.delete("__Auth", {"fieldname": ["like", "%envelope"]})  # só os dois deste teste
		for nome, envelope in (("local", local), ("cofre", no_cofre)):
			set_encrypted_password("Certificado", nome, envelope, "envelope")
		with patch.object(frappe.db, "commit"):
			self.assertEqual(suspensao.rotacionar(), (2, []))
		for nome, antes, segredo in (("local", local, b"ficticia"), ("cofre", no_cofre, b"outra")):
			depois = get_decrypted_password("Certificado", nome, "envelope")
			self.assertNotEqual(depois, antes)
			self.assertEqual(json.loads(depois)["cifra"], "vault")
			self.assertEqual(cifra.decifrar(depois), segredo)
