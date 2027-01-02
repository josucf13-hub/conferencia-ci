"""Nota preparada (#88): a Empresa prepara, o TAC confere e emite. No Simulado, como as pessoas logadas: MariaDB de
verdade, A1 fictício, aparelho como o WebCrypto, o link lido do e-mail que o TAC recebe e os simuladores de sempre.
"""

import re
from unittest.mock import patch

import frappe
from lxml import etree

from rota.emissor import dfe, emissao, nff, preparada, subcontratacao, test_eventos
from rota.emissor.test_empresa import ComEmpresa
from rota.emissor.test_emissao import nota_completa
from rota.emissor.test_subcontratacao import cte_da_transportadora, mdfe_da_transportadora, transportadora
from rota.nucleo import adaptadores, cadastro
from rota.tests.certificados import CONFIG


class TestNotaPreparada(ComEmpresa):
	pedir = test_eventos.TestEventos.pedir

	def setUp(self):
		super().setUp()
		self.empresa = self.gestor(caminhoes=0)

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("WhatsApp Simulado", {"numero": "61977776666"})
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	# --- o que as pessoas fazem ---

	def cnpj(self, ator):
		return self.emitente(ator).cnpj

	def preparar(self, tac=None, mdfe=None, **mudancas):
		"""A Empresa preenche o frete para o TAC (o CNPJ dele) e manda o link."""
		tac = tac or self.eu
		mudancas = {"ciot_placa": "ABC1D23", **mudancas}  # o caminhão do CIOT: o do TAC (test_emissao)
		dados = nota_completa(tac_documento=self.cnpj(tac), tac_email=tac.email, **mudancas)
		nome = self.como(self.empresa, emissao.salvar, **dados)["name"]
		if mdfe:
			self.como(self.empresa, subcontratacao.guardar_mdfe, nome, chave=mdfe)
		self.como(self.empresa, preparada.enviar, nome)
		frappe.db.commit()  # nosemgrep
		return nome

	def link(self, tac=None):
		"""O código do link, lido do último e-mail que o TAC recebeu."""
		texto = frappe.db.get_value("E-mail Simulado", {"destino": (tac or self.eu).email}, "texto", order_by="creation desc")
		return re.search(r"/emissor/preparada\?c=([\w-]+)", texto).group(1)

	def abrir(self, tac=None):
		tac = tac or self.eu
		lida = self.como(tac, preparada.abrir, self.link(tac))
		frappe.db.commit()  # nosemgrep
		return lida

	def enfileirou(self):
		return [c for c in self.enfileirar.call_args_list if c.args and c.args[0] is emissao.processar]

	def emitir_preparada(self, nota):
		self.assertEqual(self.emitir(nota)["situacao"], "Emitindo")
		self.como(self.eu, emissao.processar, nota)
		return frappe.get_doc("Nota", nota)

	# --- os três do ticket ---

	def test_o_link_nao_abre_para_outro_cpf(self):
		nota = self.preparar()
		outro = self.tac_cnpj()
		codigo = self.link()

		with self.assertRaisesRegex(frappe.PermissionError, "outro CPF ou CNPJ"):
			self.como(outro, preparada.abrir, codigo)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(outro, emissao.ler, nota)

		lida = self.abrir()
		self.assertEqual(lida["name"], nota)
		self.assertEqual(lida["preparo"], "Enviada")
		self.assertIn("não vê as suas outras Notas", lida["acompanha"])
		self.assertEqual(lida["situacao"], "Pronta para emitir")
		# O código vale uma vez: nem o outro, nem de novo.
		with self.assertRaisesRegex(frappe.ValidationError, "não vale mais"):
			self.como(outro, preparada.abrir, codigo)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(outro, emissao.ler, nota)
		self.assertEqual([n["name"] for n in self.como(self.eu, preparada.listar)], [nota])

	def test_o_link_que_foi_ao_email_errado_vai_de_novo_ao_certo(self):
		nota = self.preparar()
		velho = self.link()
		self.assertFalse(self.como(self.empresa, preparada.ler, nota)["caminhoneiro"])
		self.como(self.empresa, emissao.salvar, nota=nota, tac_email="certo@exemplo.test")
		with self.assertRaisesRegex(frappe.ValidationError, "está com o TAC"):  # o frete combinado, não
			self.como(self.empresa, emissao.salvar, nota=nota, tac_email="certo@exemplo.test", valor_frete=1)
		self.como(self.empresa, preparada.enviar, nota)
		novo = re.search(r"preparada\?c=([\w-]+)", frappe.db.get_value("E-mail Simulado", {"destino": "certo@exemplo.test"}, "texto")).group(1)
		with self.assertRaisesRegex(frappe.ValidationError, "não vale mais"):
			self.como(self.eu, preparada.abrir, velho)
		self.assertEqual(self.como(self.eu, preparada.abrir, novo)["name"], nota)
		frappe.db.commit()  # nosemgrep

		self.assertTrue(self.como(self.empresa, preparada.ler, nota)["caminhoneiro"])  # a tela deixa de oferecer
		with self.assertRaisesRegex(frappe.ValidationError, "está enviada"):  # o TAC já abriu: está nas Notas dele
			self.como(self.empresa, preparada.enviar, nota)
		with self.assertRaisesRegex(frappe.ValidationError, "está com o TAC"):
			self.como(self.empresa, emissao.salvar, nota=nota, tac_email="outro@exemplo.test")

	def test_o_tac_corrige_o_nome_no_cadastro_e_a_nota_preparada_segue_salvando(self):
		nota = self.preparar()
		self.abrir()
		self.como(self.eu, cadastro.salvar_caminhoneiro, nome="ZE DO NOME CORRIGIDO")
		frappe.db.commit()  # nosemgrep

		self.assertEqual(self.como(self.eu, emissao.salvar, nota=nota, percurso="DF")["condutor_nome"], "ZE DO NOME CORRIGIDO")

	def test_na_preparada_so_o_tac_ve_o_que_da_para_fazer(self):
		nota = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		self.assertEqual(self.emitir_preparada(nota).situacao, "Autorizada")
		self.assertTrue(self.como(self.eu, emissao.ler, nota)["acoes"]["Cancelar"]["pode"])
		self.assertEqual(self.como(self.empresa, emissao.ler, nota)["acoes"], {})

	def test_o_tac_nao_muda_o_valor_so_devolve(self):
		nota = self.preparar()
		self.abrir()

		with self.assertRaisesRegex(frappe.ValidationError, "só o veículo, o percurso e a conta"):
			self.como(self.eu, emissao.salvar, nota=nota, valor_frete=9999)
		with self.assertRaisesRegex(frappe.ValidationError, "só o veículo, o percurso e a conta"):
			self.como(self.eu, emissao.salvar, nota=nota, participantes=nota_completa()["participantes"][:1])
		frappe.db.rollback()
		self.assertEqual(self.como(self.eu, emissao.salvar, nota=nota, percurso="DF")["percurso"], "DF")  # Goiânia a Uberlândia por Brasília
		frappe.db.commit()  # nosemgrep

		devolvida = self.como(self.eu, preparada.devolver, nota, "O frete combinado foi 1800")
		self.assertEqual(devolvida["preparo"], "Devolvida")
		frappe.db.commit()  # nosemgrep
		self.assertTrue(frappe.db.exists("E-mail Simulado", {"destino": self.empresa.email, "texto": ["like", "%1800%"]}))
		lida = self.como(self.empresa, preparada.ler, nota)
		self.assertEqual((lida["preparo"], lida["preparo_motivo"]), ("Devolvida", "O frete combinado foi 1800"))
		self.assertEqual(lida["valor_frete"], 1500)
		# Com o TAC, a Empresa não mexe; devolvida, corrige e manda de novo.
		self.como(self.empresa, emissao.salvar, nota=nota, valor_frete=1800)
		self.como(self.empresa, preparada.enviar, nota)
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.ValidationError, "está com o TAC"):
			self.como(self.empresa, emissao.salvar, nota=nota, valor_frete=1500)
		frappe.db.rollback()
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep

		emitida = self.emitir_preparada(nota)
		self.assertEqual(emitida.situacao, "Autorizada")
		self.assertEqual(emitida.emitente, self.emitente().name)  # quem emite é o TAC
		self.assertEqual(emitida.valor_frete, 1800)

	def test_a_empresa_nao_le_outra_nota_do_mesmo_tac(self):
		propria = self.nova_nota()  # o frete do TAC com outro contratante
		nota = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep
		self.emitir_preparada(nota)
		self.encerrada(nota)
		self.emitir_e_processar(propria)

		self.assertEqual(self.como(self.empresa, frappe.get_list, "Nota", pluck="name"), [nota])
		self.assertEqual([n["name"] for n in self.como(self.empresa, preparada.listar)], [nota])
		for funcao, args in ((emissao.ler, ()), (emissao.baixar, ("CT-e", "xml"))):
			with self.assertRaises(frappe.DoesNotExistError):
				self.como(self.empresa, funcao, propria, *args)
		# Daquele frete, a situação e o XML com protocolo.
		self.assertEqual(self.como(self.empresa, preparada.ler, nota)["situacao"], "Autorizada")
		self.como(self.empresa, emissao.baixar, nota, "CT-e", "xml")
		self.assertIn(b"cteProc", frappe.local.response.filecontent.encode() if isinstance(
			frappe.local.response.filecontent, str) else frappe.local.response.filecontent)  # fmt: skip

	def test_a_empresa_nao_ve_a_viagem_aberta_que_o_tac_faz_para_outro(self):
		self.emitir_e_processar(self.nova_nota())  # o MDF-e do outro contratante fica aberto
		nota = self.preparar()
		self.abrir()
		do_tac = str(self.como(self.eu, emissao.ler, nota)["pendencias"])
		da_empresa = str(self.como(self.empresa, emissao.ler, nota)["pendencias"])
		self.assertIn("a viagem de Goiânia para Uberlândia", do_tac)
		self.assertIn("o TAC encerrar a viagem anterior dele", da_empresa)
		self.assertNotIn("Uberlândia", da_empresa)

	def test_a_preparada_dentro_da_cidade_salva_antes_de_o_tac_abrir_o_link(self):
		dados = nota_completa(tac_documento=self.cnpj(self.eu), tac_email=self.eu.email, toma="0")
		dados.update({f"destino_{c}": dados[f"origem_{c}"] for c in ("cod_mun", "municipio", "uf")})
		self.assertIn("o TAC abrir o link", str(self.como(self.empresa, emissao.salvar, **dados)["pendencias"]))

	def pix_do_mdfe(self, nota):
		"""O infBanc do MDF-e (infModal/rodo/infANTT/infPag/infBanc, mdfeModalRodoviario_v3.00.xsd), já no XSD oficial."""
		raiz = etree.fromstring(self.documento(nota, "MDF-e").xml.encode())
		dfe.validar(raiz, dfe.MDFE)
		ns = {"m": dfe.MDFE["ns"]}
		banco = raiz.find(".//m:rodo/m:infANTT/m:infPag/m:infBanc", ns)
		return {c.tag.split("}")[1]: c.text for c in banco}

	def aviso_da_empresa(self):
		return frappe.db.get_value(
			"E-mail Simulado", {"destino": self.empresa.email, "assunto": "O TAC trocou a conta em que recebe"}, "texto", order_by="creation desc"
		)

	def test_o_tac_corrige_o_pix_o_mdfe_sai_com_o_dele_e_a_empresa_e_avisada(self):
		nota = self.preparar()  # a Empresa pôs o PIX 33444555000181 (nota_completa)
		self.abrir()
		self.assertIsNone(self.aviso_da_empresa())

		lida = self.como(self.eu, emissao.salvar, nota=nota, pagamento_pix="tac.ficticio@exemplo.com")
		self.assertEqual(lida["pagamento_pix"], "tac.ficticio@exemplo.com")  # a tela mostra antes de Emitir
		frappe.db.commit()  # nosemgrep
		aviso = self.aviso_da_empresa()  # de qual para qual, sem o dado completo, que só aparece na tela
		self.assertIn("t***@exemplo.com", aviso)
		self.assertIn("final 0181", aviso)
		self.assertNotIn("tac.ficticio", aviso)
		self.assertNotRegex(aviso, r"33\.?444\.?555")
		self.assertEqual(preparada._conta({"pagamento_banco": "001", "pagamento_agencia": "1234"}, mascarar=True), "o banco 001, agência final 34")
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep

		emitida = self.emitir_preparada(nota)
		self.assertEqual(emitida.situacao, "Autorizada", emitida.motivo_situacao)
		self.assertEqual(self.pix_do_mdfe(emitida), {"PIX": "tac.ficticio@exemplo.com"})

	def test_o_app_usa_a_conta_cadastrada_pelo_tac_e_avisa_a_empresa(self):
		self.como(self.eu, cadastro.salvar_caminhoneiro, banco="001", agencia="1234-5")  # em Documentos, uma vez
		frappe.db.commit()  # nosemgrep
		nota = self.preparar()  # a Empresa pôs o PIX 33444555000181

		lida = self.abrir()
		self.assertEqual(
			(lida["pagamento_pix"], lida["pagamento_banco"], lida["pagamento_agencia"]), (None, "001", "1234-5")
		)  # a tela mostra antes de Emitir
		self.assertIn("banco 001, agência final 4-5", self.aviso_da_empresa())
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep

		emitida = self.emitir_preparada(nota)
		self.assertEqual(self.pix_do_mdfe(emitida), {"codBanco": "001", "codAgencia": "1234-5"})

	# --- o CIOT é ligado à placa (Portaria SUROC 6/2026, art. 6º, § 2º) ---

	def test_tac_troca_o_caminhao_de_uma_nota_com_ciot_nao_emite_e_volta_para_a_empresa(self):
		with self.assertRaisesRegex(frappe.ValidationError, "a placa do caminhão do CIOT"):
			self.preparar(ciot_placa="")  # a Empresa informa o CIOT e a placa dele
		frappe.db.rollback()
		nota = self.preparar(ciot_placa="abc-1d23")
		lida = self.abrir()
		self.assertEqual(lida["ciot_placa"], "ABC1D23")
		self.como(self.eu, preparada.aceitar, nota)
		# O TAC tem um caminhão só no cadastro (Veiculo): trocou o caminhão, trocou a placa.
		self.como(self.eu, cadastro.salvar_veiculo, nome=lida["veiculo"], placa="XYZ9K88")
		frappe.db.commit()  # nosemgrep

		with self.assertRaisesRegex(frappe.ValidationError, "voltou para a Empresa"):
			self.emitir(nota)
		self.assertEqual(self.enfileirou(), [])
		lida = self.como(self.empresa, preparada.ler, nota)
		self.assertEqual(lida["preparo"], "Devolvida")
		self.assertIn("o CIOT 123456789012 é do caminhão ABC1D23", lida["preparo_motivo"])
		self.assertTrue(frappe.db.exists(
			"E-mail Simulado", {"destino": self.empresa.email, "texto": ["like", "%XYZ9K88%"]}
		))  # fmt: skip

		# A Empresa gera outro CIOT para o caminhão novo e manda de novo: aí sai.
		self.como(self.empresa, emissao.salvar, nota=nota, ciot="210987654321", ciot_placa="XYZ9K88")
		self.como(self.empresa, preparada.enviar, nota)
		frappe.db.commit()  # nosemgrep
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.emitir_preparada(nota).situacao, "Autorizada")

	def test_tac_troca_so_o_reboque_de_uma_nota_com_ciot_e_ela_volta_para_a_empresa(self):
		self.como(
			self.eu, cadastro.salvar_veiculo,
			tipo="Reboque", placa="RBQ1A11", tara=7000, cap_kg=30000, tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		reboque = frappe.db.get_value("Veiculo", {"placa": "RBQ1A11", "tipo": "Reboque"}, order_by="creation desc")
		nota = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		self.assertEqual(frappe.db.get_value("Nota", nota, "ciot_veiculos"), "ABC1D23:0 RBQ1A11:0")
		self.como(self.eu, cadastro.salvar_veiculo, nome=reboque, placa="RBQ9Z99")  # o mesmo caminhão
		frappe.db.commit()  # nosemgrep

		with self.assertRaisesRegex(frappe.ValidationError, "voltou para a Empresa"):
			self.emitir(nota)
		self.assertEqual(self.enfileirou(), [])
		lida = self.como(self.empresa, preparada.ler, nota)
		self.assertEqual(lida["preparo"], "Devolvida")
		self.assertIn("RBQ9Z99", lida["preparo_motivo"])

	# --- quem paga o plano é a Empresa que preparou (decisão do Josué, revisão do #90) ---

	def test_no_emitir_vale_o_plano_da_empresa_e_nao_o_do_tac(self):
		config = frappe.get_doc(CONFIG)
		config.update({"cobranca_ativa": 1, "plano_preco_veiculo": 11.11, "plano_preco_fixo": 33.33})
		config.save()
		self.addCleanup(lambda: frappe.get_doc(CONFIG).update({"cobranca_ativa": 0}).save() or frappe.db.commit())  # nosemgrep: frappe-manual-commit  # limpeza do teste
		nota = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		ontem = frappe.utils.add_days(frappe.utils.getdate(), -1)
		frappe.db.set_value("Assinatura", {"emitente": self.emitente().name}, "teste_ate", ontem)  # o TAC sem plano
		da_empresa = frappe.db.get_value("Empresa", self.empresa.empresa, "emitente")
		frappe.db.commit()  # nosemgrep

		frappe.db.set_value("Assinatura", {"emitente": da_empresa}, "teste_ate", ontem)  # a Empresa sem plano
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.ValidationError, "plano da Empresa"):
			self.emitir(nota)
		self.assertEqual(self.enfileirou(), [])

		frappe.db.set_value("Assinatura", {"emitente": da_empresa}, "teste_ate", frappe.utils.add_days(ontem, 30))
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.emitir_preparada(nota).situacao, "Autorizada")  # o caminhoneiro com CNPJ emite o frete dela

	# --- nada sai sem o toque do TAC ---

	def test_nada_sai_sem_o_tac_aceitar_e_tocar_em_emitir(self):
		nota = self.preparar()
		self.assertEqual(self.enfileirou(), [])
		with self.assertRaises(frappe.DoesNotExistError):
			self.emitir(nota)  # ainda não é dele
		self.abrir()
		with self.assertRaisesRegex(frappe.ValidationError, "Aceite"):
			self.emitir(nota)
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.PermissionError, "é o TAC"):
			self.emitir(nota, ator=self.empresa)
		self.assertEqual(self.enfileirou(), [])

	def test_a_empresa_cancela_a_que_nao_foi_emitida(self):
		nota = self.preparar()
		codigo = self.link()
		self.assertEqual(self.como(self.empresa, preparada.cancelar, nota)["preparo"], "Cancelada")
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.ValidationError, "não vale mais"):
			self.como(self.eu, preparada.abrir, codigo)

		emitida = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, emitida)
		frappe.db.commit()  # nosemgrep
		self.emitir_preparada(emitida)
		with self.assertRaisesRegex(frappe.ValidationError, "Só ele pode cancelar"):
			self.como(self.empresa, preparada.cancelar, emitida)
		with self.assertRaisesRegex(frappe.ValidationError, "não volta para a Empresa"):
			self.como(self.eu, preparada.devolver, emitida, "Mudou o combinado")

	def aceita(self):
		nota = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep
		return nota

	def test_a_que_a_empresa_cancela_enquanto_o_tac_emite_nao_sai(self):
		nota = self.aceita()

		def cancelou(_doc):
			frappe.db.set_value("Nota", nota, "preparo", "Cancelada", update_modified=False)

		with patch.object(emissao.nfse, "na_cidade", cancelou), self.assertRaisesRegex(frappe.ValidationError, "acabou de mudar"):
			self.emitir(nota)
		self.assertEqual(self.enfileirou(), [])

	def test_o_tac_encerra_o_mdfe_autorizado_mesmo_com_o_preparo_cancelado(self):
		nota = self.aceita()
		self.emitir_preparada(nota)
		doc = frappe.get_doc("Nota", nota)
		doc.preparo = "Cancelada"
		self.como(self.eu, doc.exigir_tac, emitir=False)
		with self.assertRaisesRegex(frappe.ValidationError, "Aceite"):
			self.como(self.eu, doc.exigir_tac)
		frappe.db.set_value("Nota", nota, "preparo", "Cancelada")
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.pedir(nota, "Encerrar").situacao, "Encerrada")

	def test_a_empresa_nao_mexe_no_mdfe_da_nff_no_lugar_do_tac(self):
		nota = self.aceita()
		self.emitir_preparada(nota)
		for pedir, mais in ((nff.guardar_mdfe, ["1" * 44]), (nff.encerrei, [])):
			with self.assertRaisesRegex(frappe.PermissionError, "é o TAC"):
				self.como(self.empresa, pedir, nota, *mais)

	def test_rejeitada_volta_para_a_empresa_corrigir_ou_cancelar(self):
		# O erro é da Empresa (a IE de quem paga, por exemplo): o TAC devolve, ou a Empresa desiste.
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 539")
		nota = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.emitir_preparada(nota).situacao, "Rejeitada")

		devolvida = self.como(self.eu, preparada.devolver, nota, "A IE de quem paga está errada")
		self.assertEqual(devolvida["preparo"], "Devolvida")
		self.assertEqual(self.como(self.empresa, emissao.salvar, nota=nota, ind_ie_toma="9")["ind_ie_toma"], "9")
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.como(self.empresa, preparada.cancelar, nota)["preparo"], "Cancelada")

		# Com o CT-e autorizado, não volta mais.
		adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 611")
		meio = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, meio)
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.emitir_preparada(meio).situacao, "Só CT-e autorizado")
		with self.assertRaisesRegex(frappe.ValidationError, "não volta para a Empresa"):
			self.como(self.eu, preparada.devolver, meio, "Mudou o combinado")
		with self.assertRaisesRegex(frappe.ValidationError, "Só ele pode cancelar"):
			self.como(self.empresa, preparada.cancelar, meio)

	def test_sem_conta_de_caminhoneiro_o_link_leva_ao_cadastro(self):
		nota = self.preparar()
		frappe.set_user("Guest")
		try:
			self.assertEqual(preparada.abrir(self.link()), {"entrar": True})  # a tela leva a Entrar
		finally:
			frappe.set_user("Administrator")
		novo = self.logado()  # entrou com o CPF, ainda sem cadastro
		with self.assertRaisesRegex(frappe.ValidationError, "cadastro de caminhoneiro"):
			self.como(novo, preparada.abrir, self.link())
		self.assertIsNone(frappe.db.get_value("Nota", nota, "caminhoneiro"))

	def test_o_link_vai_por_whatsapp_quando_o_canal_esta_ligado(self):
		self.preparar(tac_celular="61977776666")
		self.assertFalse(frappe.db.exists("WhatsApp Simulado", {"numero": "61977776666"}))
		frappe.db.set_single_value(CONFIG, "whatsapp_ativo", 1)
		self.preparar(tac_celular="61977776666")
		texto = frappe.db.get_value("WhatsApp Simulado", {"numero": "61977776666"}, "texto")
		self.assertIn("/emissor/preparada?c=", texto)

	def test_whatsapp_fora_nao_impede_o_envio_que_vai_por_e_mail(self):
		frappe.db.set_single_value(CONFIG, "whatsapp_ativo", 1)
		adaptadores.escolher_resposta("whatsapp", "Falha no envio")
		nota = self.preparar(tac_celular="61977776666")
		self.assertEqual(frappe.db.get_value("Nota", nota, "preparo"), "Enviada")
		self.assertTrue(self.link())  # o e-mail saiu com o link
		self.assertFalse(frappe.db.exists("WhatsApp Simulado", {"numero": "61977776666"}))

	# --- a transportadora anexa o CT-e e o MDF-e dela ---

	def test_transportadora_anexa_o_cte_e_o_mdfe_e_sai_so_o_cte_do_tac(self):
		cnpj = frappe.db.get_value("Empresa", self.empresa.empresa, "cnpj")
		nota = self.preparar(
			subcontratacao=1, cte_transportadora=cte_da_transportadora(cnpj=cnpj),
			mdfe=mdfe_da_transportadora(cnpj=cnpj), valor_frete=900,
			participantes=[*nota_completa()["participantes"], transportadora(cnpj)],
		)  # fmt: skip
		lida = self.abrir()
		self.assertEqual(lida["mdfe_transportadora"], "Sim")  # a resposta já vem da Empresa
		self.assertEqual(lida["pendencias"], [])
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep

		emitida = self.emitir_preparada(nota)
		self.assertEqual(emitida.situacao, "Só CT-e autorizado")
		self.assertEqual([d.tipo for d in emitida.documentos], ["CT-e"])
		self.assertIn(cte_da_transportadora(cnpj=cnpj), self.documento(emitida, "CT-e").xml)  # docAnt
		self.assertIn("transportadora", emitida.motivo_situacao)

	def test_copiar_a_preparada_so_a_empresa_e_sem_o_que_e_do_tac(self):
		nota = self.preparar()
		self.abrir()
		self.como(self.eu, preparada.aceitar, nota)
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.PermissionError, "é a Empresa"):
			self.como(self.eu, emissao.copiar, nota)

		copia = frappe.get_doc("Nota", self.como(self.empresa, emissao.copiar, nota))
		original = frappe.get_doc("Nota", nota)
		self.assertEqual((copia.preparo, copia.tac_documento, copia.valor_frete), ("Preparada", original.tac_documento, original.valor_frete))
		self.assertTrue(original.pagamento_pix and original.veiculo)
		self.assertFalse(copia.pagamento_pix or copia.pagamento_banco or copia.veiculo or copia.reboques or copia.ciot)
