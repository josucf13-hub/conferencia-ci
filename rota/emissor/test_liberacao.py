"""Teste do CNPJ por estado (#83): a consulta ao cadastro da SEFAZ (no Simulado), o passo a passo das 27 UFs e a
rejeição 203. MariaDB de verdade; nenhuma chamada à SEFAZ: o retorno do cadastro é montado à mão no leiaute do
MOC da NF-e (NFeConsultaCadastro, retConsCad 2.00) e o falso é o do ambiente Simulado."""

import base64
from unittest.mock import patch

import frappe
from lxml import etree

from rota.emissor import emissao, liberacao
from rota.emissor.patches import telefone_do_ceara
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_empresa import ComEmpresa
from rota.emissor.test_nfse import na_cidade
from rota.nucleo import adaptadores, certificado, consulta
from rota.nucleo.test_certificado import SENHA
from rota.tests.certificados import gerar_a1

NS = liberacao.NS_NFE


def retorno(uf="GO", indicador=1, situacao=1, extra="", cstat="111"):
	"""retConsCad no leiaute do MOC (GR01 a GR29)."""
	cad = (
		f"<infCad><IE>101234562</IE><CNPJ>11222333000181</CNPJ><UF>{uf}</UF><cSit>{situacao}</cSit>"
		f"<indCredNFe>1</indCredNFe><indCredCTe>{indicador}</indCredCTe><xNome>FICTICIA</xNome>"
		"<ender><xLgr>RUA DA SEFAZ</xLgr><nro>7</nro><xBairro>SETOR</xBairro><cMun>5208707</cMun>"
		"<xMun>GOIANIA</xMun><CEP>74000000</CEP></ender></infCad>"
	)
	return etree.fromstring(
		f'<retConsCad xmlns="{NS}" versao="2.00"><infCons><verAplic>GO1</verAplic><cStat>{cstat}</cStat>'
		f"<xMotivo>Consulta cadastro com uma ocorrência</xMotivo><UF>{uf}</UF><CNPJ>11222333000181</CNPJ>"
		f"<dhCons>2026-12-24T10:00:00-03:00</dhCons><cUF>52</cUF>{cad}{extra}</infCons></retConsCad>"
	)


class TestLiberacao(Emissao):
	def escolher(self, integracao, resposta):
		adaptadores.escolher_resposta(integracao, resposta)
		frappe.db.commit()  # nosemgrep

	def consulta(self, uf=None):
		return self.pela_fila(self.eu, liberacao.testar_cnpj, uf)

	def test_uf_sem_consulta_pede_confirmacao(self):
		with patch.object(liberacao.SimuladoCadastro, "consultar") as consultar:
			estado = self.consulta("RJ")  # o Rio de Janeiro não oferece NfeConsultaCadastro

		consultar.assert_not_called()
		self.assertEqual((estado["situacao"], estado["uf"]), ("Sem informação", "RJ"))
		self.assertTrue(estado["pede_confirmacao"])
		self.assertIn("primeiro CT-e", estado["aviso"])
		passo = estado["passo_a_passo"]
		self.assertEqual(passo["uf"], "RJ")
		self.assertTrue(passo["link"].startswith("http"))
		self.assertEqual(passo["fonte_em"], liberacao.FONTE_CONFERIDA_EM)  # RJ conferida no manual da SEFAZ

		confirmado = self.como(self.eu, liberacao.confirmar)
		self.assertEqual(confirmado["situacao"], "Confirmado pela pessoa")
		self.assertIsNone(confirmado["passo_a_passo"])
		acoes = frappe.get_all("Evento de Auditoria", {"referencia_nome": self.emitente().name}, pluck="acao")
		self.assertIn("Teste do CNPJ por estado", acoes)
		self.assertIn("Liberação do CT-e confirmada pela pessoa", acoes)

	def test_credenciado_libera_e_completa_so_o_que_faltava(self):
		self.como(self.eu, certificado.salvar_emitente, bairro="")
		frappe.db.commit()  # nosemgrep

		estado = self.consulta()  # a UF vem do cadastro do emitente (GO)

		self.assertEqual((estado["situacao"], estado["passo_a_passo"], estado["pede_confirmacao"]), ("Liberado", None, False))
		emitente = self.emitente()
		self.assertEqual(estado["testada_em"], emitente.liberacao_testada_em)
		self.assertEqual(self.como(self.eu, liberacao.minha)["testada_em"], emitente.liberacao_testada_em)
		self.assertEqual(emitente.bairro, "CENTRO")  # veio do cadastro da SEFAZ
		self.assertEqual((emitente.logradouro, emitente.inscricao_estadual), ("Rua Fictícia", "101234562"))  # o digitado fica

	def test_nao_credenciado_mostra_o_passo_a_passo_e_nao_se_confirma(self):
		self.escolher("consulta_cadastro", "Não credenciado")

		estado = self.consulta()

		self.assertEqual(estado["situacao"], "Não liberado")
		self.assertEqual(estado["passo_a_passo"]["uf"], "GO")
		self.assertFalse(estado["pede_confirmacao"])
		with self.assertRaises(frappe.ValidationError):
			self.como(self.eu, liberacao.confirmar)  # o 0 da SEFAZ refaz o teste, não se confirma
		self.assertEqual(self.consulta()["situacao"], "Liberado")  # depois do credenciamento, testa de novo

	def test_quatro_e_erro_da_sefaz_pedem_confirmacao(self):
		for resposta in ("SEFAZ não informa (4)", "Sem resposta", "Rejeição 257"):
			self.escolher("consulta_cadastro", resposta)
			estado = self.consulta()
			self.assertEqual(estado["situacao"], "Sem informação", resposta)
			self.assertTrue(estado["pede_confirmacao"] and estado["passo_a_passo"], resposta)

	def test_203_leva_ao_passo_a_passo_sem_perder_a_nota(self):
		self.assertEqual(self.consulta()["situacao"], "Liberado")
		self.escolher("autorizador_cte", "Rejeição 203")

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Rejeitada")
		self.assertTrue(nota.motivo_situacao.startswith("203: "))
		numero = self.documento(nota, "CT-e").numero
		lida = self.como(self.eu, emissao.ler, nota.name)
		self.assertEqual(lida["passo_a_passo_uf"]["passo_a_passo"]["uf"], "GO")
		self.assertTrue(lida["passo_a_passo_uf"]["de_novo"])
		self.assertEqual(lida["valor_frete"], 1500)  # a Nota segue inteira, com as NF-e e os participantes
		self.assertEqual((len(lida["participantes"]), len(lida["nfes"])), (2, 1))
		self.assertEqual(self.emitente().liberacao_cte, "Recusado (203)")

		self.como(self.eu, liberacao.confirmar)  # a pessoa pediu o credenciamento e confirma
		nota = self.emitir_e_processar(nota.name)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.documento(nota, "CT-e").numero, numero)  # o mesmo número, a mesma Nota
		self.assertIsNone(self.como(self.eu, emissao.ler, nota.name)["passo_a_passo_uf"])

	def test_o_cte_autorizado_depois_da_recusa_prova_a_liberacao(self):
		self.consulta()
		self.escolher("autorizador_cte", "Rejeição 203")
		recusada = self.emitir_e_processar(self.nova_nota()).name
		em_branco = self.nova_nota()

		def bloco(nome):
			return self.como(self.eu, emissao.ler, nome)["passo_a_passo_uf"]

		self.assertTrue(bloco(recusada) and bloco(em_branco))  # a recusada e a que ainda vai emitir

		self.escolher("autorizador_mdfe", "Rejeição 611")
		saiu = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(saiu.situacao, "Só CT-e autorizado")
		self.assertEqual(self.emitente().liberacao_cte, "Liberado")
		for nome in (saiu.name, recusada, em_branco):
			self.assertIsNone(bloco(nome))

	def test_a_nota_que_ja_foi_nao_mostra_o_passo_a_passo_de_outra(self):
		self.consulta()
		saiu = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(saiu.situacao, "Autorizada", saiu.motivo_situacao)
		self.encerrada(saiu.name)
		self.escolher("autorizador_cte", "Rejeição 203")
		self.emitir_e_processar(self.nova_nota())
		self.assertEqual(self.emitente().liberacao_cte, "Recusado (203)")
		for situacao in ("Autorizada", "Só CT-e autorizado", "Emitindo", "Encerrada"):
			frappe.db.set_value("Nota", saiu.name, "situacao", situacao)
			self.assertIsNone(self.como(self.eu, emissao.ler, saiu.name)["passo_a_passo_uf"], situacao)

	def test_a_nfse_do_frete_na_cidade_nao_espera_a_liberacao(self):
		self.escolher("consulta_cadastro", "Não credenciado")
		self.assertEqual(self.consulta()["situacao"], "Não liberado")

		nota = self.emitir_e_processar(self.nova_nota(**na_cidade()))

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.tipo for d in nota.documentos], ["NFS-e"])
		self.assertIsNone(self.como(self.eu, emissao.ler, nota.name)["passo_a_passo_uf"])


class TestLiberacaoSemBotao(Emissao):
	def na_fila(self):
		"""Os Emitentes que foram para a fila do teste do CNPJ desde a última olhada."""
		nomes = [c.kwargs["emitente"] for c in self.enfileirar.call_args_list if c.args[:1] == (liberacao.testar_na_fila,)]
		self.enfileirar.reset_mock()
		return nomes

	def test_o_cnpj_e_testado_na_fila_quando_o_certificado_e_a_uf_chegam(self):
		emitente = self.emitente()
		# Mudou a UF no cadastro: o teste vai para a fila, sem a pessoa tocar no botão.
		self.como(self.eu, certificado.salvar_emitente, uf="MT", municipio="Cuiabá")
		self.assertEqual(self.na_fila(), [emitente.name])
		self.como(self.eu, liberacao.testar_na_fila, emitente=emitente.name)  # o que o worker roda
		self.assertEqual(frappe.db.get_value("Emitente", emitente.name, ["liberacao_cte", "liberacao_uf"]), ("Liberado", "MT"))
		# Já testado para esta UF: salvar de novo não repete.
		self.como(self.eu, certificado.salvar_emitente, bairro="Centro Novo")
		self.assertEqual(self.na_fila(), [])
		# O certificado ativado (envio ou renovação) testa o que ainda não foi testado.
		frappe.db.set_value("Emitente", emitente.name, "liberacao_testada_em", None)
		frappe.db.commit()  # nosemgrep
		pfx = base64.b64encode(gerar_a1(emitente.cnpj, SENHA, cpf=self.eu.cpf)).decode()
		self.como(self.eu, certificado.enviar, pfx, SENHA)
		self.assertEqual(self.na_fila(), [emitente.name])


class TestLiberacaoDaEmpresa(ComEmpresa):
	def test_operador_testa_e_confirma_pela_nota_e_a_uf_do_cadastro_fica(self):
		gestor = self.gestor()
		operador = self.convidado(gestor)
		nota = self.nota_da_empresa(gestor)
		emitente = frappe.db.get_value("Empresa", gestor.empresa, "emitente")

		estado = self.pela_fila(operador, liberacao.testar_cnpj, "RJ", nota)
		self.assertEqual((estado["situacao"], estado["uf"]), ("Sem informação", "RJ"))
		self.assertEqual(frappe.db.get_value("Emitente", emitente, "uf"), "GO")  # só o salvar_emitente muda a UF
		self.assertEqual(self.como(operador, liberacao.confirmar, nota)["situacao"], "Confirmado pela pessoa")
		# Sem a Nota, o Operador não tem Emitente próprio.
		with self.assertRaisesRegex(frappe.ValidationError, "Envie primeiro"):
			self.como(operador, liberacao.minha)
		with self.assertRaises(frappe.DoesNotExistError):  # a Nota de outra Empresa não serve
			self.como(self.convidado(self.gestor()), liberacao.confirmar, nota)

	def test_outro_gestor_ve_a_liberacao_da_empresa_na_tela_empresa(self):
		"""A tela Empresa chama sem Nota: o Gestor que não enviou o A1 vê e testa o CNPJ da Empresa."""
		gestor = self.gestor()
		outro = self.convidado(gestor, papel="Gestor")
		emitente = frappe.db.get_value("Empresa", gestor.empresa, "emitente")

		self.como(outro, liberacao.minha)
		self.assertEqual(self.pela_fila(outro, liberacao.testar_cnpj, "RJ")["uf"], "RJ")
		self.assertEqual(frappe.db.get_value("Emitente", emitente, "liberacao_uf"), "RJ")
		with self.assertRaisesRegex(frappe.ValidationError, "Envie primeiro"):  # o Operador segue pela Nota
			self.como(self.convidado(gestor), liberacao.minha)


class TestPassoAPasso(Emissao):
	def test_as_27_ufs_estao_em_cadastro_no_desk_com_link_e_data_da_fonte(self):
		linhas = frappe.get_all("Passo a Passo da UF", ["name", "link", "fonte", "fonte_em", "passos"])
		self.assertEqual(sorted(l.name for l in linhas), sorted(liberacao.UFS))
		self.assertEqual(len(linhas), 27)
		for l in linhas:
			self.assertRegex(l.link, r"^https?://", l.name)
			self.assertTrue(l.fonte and l.fonte_em and l.passos, l.name)
			self.assertNotIn("\u2014", l.passos)

	def test_as_ufs_conferidas_nascem_com_fonte_e_data_e_as_outras_ficam_a_conferir(self):
		linhas = {l.name: l for l in frappe.get_all(
			"Passo a Passo da UF", ["name", "link", "fonte", "fonte_em", "conferido_na_uf", "passos"])}
		self.assertEqual({u for u, l in linhas.items() if l.conferido_na_uf}, set(liberacao.CONFERIDAS))
		for uf in liberacao.CONFERIDAS:
			l = linhas[uf]
			self.assertEqual(str(l.fonte_em), liberacao.LIDAS_DEPOIS.get(uf, "2026-12-25"), uf)
			self.assertRegex(l.fonte, r"^https://", uf)
			self.assertEqual(l.fonte, l.link, uf)
			self.assertIn(l.link, liberacao.CONFERIDAS[uf][0], uf)
		faltam = frappe.get_list("Passo a Passo da UF", {"conferido_na_uf": 0}, pluck="name")
		self.assertEqual(sorted(faltam), sorted(set(liberacao.UFS) - set(liberacao.CONFERIDAS)))

	def test_site_antigo_com_texto_geral_passa_para_o_conferido(self):
		self.addCleanup(frappe.db.rollback)
		frappe.db.set_value("Passo a Passo da UF", "SP", {
			"fonte": liberacao.FONTE_PASSOS, "conferido_na_uf": 0, "fonte_em": liberacao.FONTE_DATA})
		liberacao.semear()
		self.assertEqual(frappe.db.get_value("Passo a Passo da UF", "SP", "conferido_na_uf"), 1)

	def test_site_que_ja_tem_o_telefone_antigo_do_ceara_recebe_o_novo_e_o_resto_do_texto_fica(self):
		self.addCleanup(frappe.db.rollback)
		antigo = "Passo escrito no Desk.\nDúvidas: SEFAZ do Ceará, (85) 3209-2200."
		frappe.db.set_value("Passo a Passo da UF", "CE", "passos", antigo)
		telefone_do_ceara.execute()
		novo = frappe.db.get_value("Passo a Passo da UF", "CE", "passos")
		self.assertEqual(novo, "Passo escrito no Desk.\nDúvidas: SEFAZ do Ceará, (85) 3108-2200.")
		self.assertIn("(85) 3108-2200", liberacao.CONFERIDAS["CE"][1][-1])

	def test_as_15_ufs_com_consulta_sao_as_da_spec(self):
		self.assertEqual(
			sorted(liberacao.ENDERECOS), sorted("AC AM BA ES GO MG MS MT PB PE PR RN RS SC SP".split())
		)
		for uf, url in liberacao.ENDERECOS.items():
			self.assertTrue(url.startswith("https://"), uf)
			self.assertIn("cadconsultacadastro4", url.lower(), uf)

	def test_o_texto_geral_entra_nas_pendencias_de_producao_ate_ser_conferido(self):
		self.assertEqual(len(liberacao.ufs_sem_passo_conferido()), 1)
		frappe.db.set_value("Passo a Passo da UF", {"conferido_na_uf": 0}, "conferido_na_uf", 1)
		self.addCleanup(frappe.db.rollback)
		self.assertEqual(liberacao.ufs_sem_passo_conferido(), [])


class TestConsultaReal(Emissao):
	"""O adaptador real, sem rede: o pedido e a leitura do retorno no leiaute do MOC, e a rota por UF."""

	def test_pedido_no_leiaute_do_moc(self):
		raiz = etree.fromstring(liberacao.pedido("GO", "11222333000181"))
		ns = {"n": NS}
		self.assertEqual((raiz.tag, raiz.get("versao")), (f"{{{NS}}}ConsCad", "2.00"))
		self.assertEqual(
			[(e.tag.split("}")[1], e.text) for e in raiz.find("n:infCons", ns)],
			[("xServ", "CONS-CAD"), ("UF", "GO"), ("CNPJ", "11222333000181")],
		)

	def test_le_o_indicador_do_cte_o_ie_e_o_endereco(self):
		cadastro = liberacao.ler_retorno(retorno("GO", indicador=3), "GO")
		self.assertEqual((cadastro.cstat, cadastro.ind_cred_cte, cadastro.ie), ("111", 3, "101234562"))
		self.assertEqual(cadastro.endereco["bairro"], "SETOR")
		self.assertEqual(cadastro.endereco["codigo_municipio"], "5208707")

	def test_rejeicao_da_consulta_nao_traz_indicador(self):
		ret = etree.fromstring(
			f'<retConsCad xmlns="{NS}" versao="2.00"><infCons><verAplic>X</verAplic><cStat>257</cStat>'
			"<xMotivo>Rejeição: Solicitante não habilitado para emissão da NF-e</xMotivo></infCons></retConsCad>"
		)
		cadastro = liberacao.ler_retorno(ret, "GO")
		self.assertEqual((cadastro.cstat, cadastro.ind_cred_cte), ("257", None))

	def test_varias_ocorrencias_vale_a_ativa_da_uf_consultada(self):
		outra = (
			"<infCad><IE>999</IE><UF>GO</UF><cSit>0</cSit><indCredNFe>1</indCredNFe><indCredCTe>0</indCredCTe>"
			"<xNome>X</xNome></infCad>"
		)
		ret = retorno("GO", indicador=1, extra=outra, cstat="112")
		ret.find(f"{{{NS}}}infCons").insert(6, ret.find(f".//{{{NS}}}infCad[last()]"))  # a inativa vem primeiro
		self.assertEqual(liberacao.ler_retorno(ret, "GO").ind_cred_cte, 1)

	def test_a_consulta_real_vai_ao_autorizador_da_uf_e_ao_svrs_nas_cinco_sem_servico_proprio(self):
		real = liberacao.ConsultaCadastro("consulta_cadastro")
		for uf, sigla in (("GO", "GO"), ("SC", "SVRS"), ("AC", "SVRS"), ("SP", "SP")):
			with (
				patch.object(real, "_enviar", return_value=retorno(uf)) as enviar,
				patch.object(liberacao.caminho, "do") as do,
				patch.object(liberacao, "carregar_a1") as da_plataforma,
			):
				do.return_value.abrir.return_value = ("chave", "cert")
				cadastro = real.consultar("11222333000181", uf, "EMI-1")
			do.assert_called_once_with("EMI-1")  # o certificado da própria pessoa
			da_plataforma.assert_not_called()
			self.assertEqual(enviar.call_args.args[3], ("chave", "cert"))
			self.assertEqual(enviar.call_args.args[0], sigla)
			self.assertEqual(enviar.call_args.args[1], "consultar")
			self.assertEqual(cadastro.ind_cred_cte, 1)
		self.assertEqual(real._url("SVRS", "CadConsultaCadastro4"), liberacao.ENDERECOS["RS"])

	def test_so_a_rejeicao_257_usa_o_a1_da_plataforma_e_so_se_ele_existe(self):
		recusa = etree.fromstring(
			f'<retConsCad xmlns="{NS}" versao="2.00"><infCons><cStat>257</cStat><xMotivo>Rejeição</xMotivo></infCons></retConsCad>'
		)
		for cnpj, esperado in (("11222333000181", 1), (None, None)):
			real = liberacao.ConsultaCadastro("consulta_cadastro")
			with (
				patch.object(real, "_enviar", side_effect=[recusa, retorno("GO")]) as enviar,
				patch.object(liberacao.caminho, "do"),
				patch.object(liberacao, "carregar_a1", return_value="plataforma"),
				patch.object(liberacao.frappe.db, "get_single_value", return_value=cnpj),
			):
				self.assertEqual(real.consultar("11222333000181", "GO", "EMI-1").ind_cred_cte, esperado)
			self.assertEqual(enviar.call_count, 2 if cnpj else 1)


class TestCadastroSozinho(Emissao):
	"""Depois do certificado o app busca o endereço, o regime e a inscrição estadual, sem a pessoa digitar."""

	def setUp(self):
		super().setUp()
		self.nome = self.emitente().name
		self.vazio()

	def vazio(self, **campos):
		limpo = dict.fromkeys(("regime", "inscricao_estadual", "liberacao_testada_em", "inscricao_buscada_em", "inscricoes_achadas", *certificado.ENDERECO))
		frappe.db.set_value("Emitente", self.nome, {**limpo, **campos})
		frappe.db.commit()  # nosemgrep

	def buscar(self):
		self.como(self.eu, liberacao.testar_na_fila, emitente=self.nome)
		return frappe.get_doc("Emitente", self.nome)

	def test_o_certificado_basta_para_o_cadastro_ficar_completo(self):
		antes = self.emitente().modified
		self.assertTrue(self.como(self.eu, certificado.meu_certificado)["buscando"])

		e = self.buscar()

		self.assertEqual((e.regime, e.inscricao_estadual, e.municipio, e.uf, e.codigo_municipio), ("4", "101234562", "Goiânia", "GO", "5208707"))
		self.assertTrue(all(e.get(c) for c in certificado.ENDERECO if c != "complemento"))
		self.assertEqual(e.liberacao_cte, "Liberado")
		self.assertEqual(e.modified, antes)  # não foi escolha da pessoa: não muda qual Emitente é o da conta
		meu = self.como(self.eu, certificado.meu_certificado)
		self.assertEqual((meu["buscando"], meu["responsavel"]), (False, "PESSOA FICTICIA DA SILVA"))

	def test_o_que_a_pessoa_salvou_antes_da_resposta_fica(self):
		self.vazio(inscricao_estadual="109876547", bairro="Setor Oeste")
		e = self.buscar()
		self.assertEqual((e.inscricao_estadual, e.bairro), ("109876547", "Setor Oeste"))

	def test_estado_sem_consulta_na_sefaz_acha_no_cnpj_ws(self):
		casos = (([["CE", "069108595"], ["GO", "101234562"]], "069108595", []), ([["GO", "101234562"]], None, []), ([["CE", "1"], ["CE", "2"]], None, ["1", "2"]))
		for achadas, ie, escolher in casos:
			self.vazio(uf="CE", municipio="Fortaleza", codigo_municipio="2304400", regime="4")
			with (
				self.subTest(achadas=achadas),
				patch.object(consulta.Simulado, "cnpjws", return_value={"empresa": {}, "inscricoes": achadas}),
				patch.object(liberacao.SimuladoCadastro, "consultar") as sefaz,
			):
				self.assertEqual(self.buscar().inscricao_estadual, ie)
				sefaz.assert_not_called()
				self.assertEqual(self.como(self.eu, certificado.meu_certificado)["inscricoes"] if escolher else [], escolher)

	def test_com_tudo_fora_do_ar_o_campo_fica_vazio_e_o_app_tenta_de_novo_sozinho(self):
		self.vazio(uf="GO", municipio="Goiânia", codigo_municipio="5208707")
		with (
			patch.object(consulta.Simulado, "cnpj", side_effect=OSError), patch.object(consulta.Simulado, "cnpjws", return_value=None),
			patch.object(liberacao.SimuladoCadastro, "consultar", side_effect=liberacao.SemResposta("GO")),
		):  # fmt: skip
			e = self.buscar()
		self.assertEqual((e.inscricao_estadual, e.regime, e.inscricao_buscada_em), (None, None, None))
		with patch.object(liberacao, "buscar_inscricao") as de_novo:
			liberacao.inscricoes_que_faltam()
		de_novo.assert_called_once()
		liberacao.buscar_inscricao(e)
		self.assertEqual(frappe.db.get_value("Emitente", self.nome, "inscricao_estadual"), "101234562")
