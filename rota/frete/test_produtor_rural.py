"""Produtor rural com CPF (#123), como a pessoa logada e como a equipe no Desk, com o e-CPF A1 fictício do seed.

Ligado, ele é a Empresa que contrata, com CPF no lugar do CNPJ. Desligado (como nasce), o servidor recusa entrar,
publicar, convidar e contratar; o que já foi contratado vai até o fim."""

import base64
from urllib.parse import urljoin

import frappe
from lxml import etree
from frappe.tests.test_api import make_request
from frappe.utils import get_url

from rota.emissor import dfe, emissao
from rota.emissor.test_emissao import endereco, nota_completa
from rota.frete import cadastro as cadastro_do_frete, carga, ciot, contratacao, moderacao, patrocinio, telefone
from rota.frete.test_ciot import CIOT, FORNECEDORA
from rota.frete.test_entrar_no_frete import CONFIG
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import ComViagem, onde_aparece
from rota.nucleo import cadastro, certificado, conta, empresa
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import bloqueios, pendencias
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.tests.certificados import gerar_a1

NOME = "MARIA DO MILHO FICTICIA"
PARCEIRO = "Parceiro que gera CIOT para contratante só com CPF"
ENDERECO = {
	"inscricao_estadual": "101234567", "logradouro": "Fazenda Fictícia", "numero": "SN", "bairro": "Zona Rural",
	"codigo_municipio": "5208707", "municipio": "Goiânia", "uf": "GO", "cep": "74000000",
}  # fmt: skip


class ComProdutor(ComViagem):
	"""O Frete e o produtor rural ligados."""

	def setUp(self):
		super().setUp()
		self.configurar(produtor_rural_ligado=1)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		self.configurar(produtor_rural_ligado=0, produtor_rural_parceiro=None)
		super().tearDown()

	def enviar_ecpf(self, ator, cpf=None, **dados):
		pfx = gerar_a1(None, SENHA, NOME, cpf=cpf or ator.cpf, **dados)
		return self.como(ator, certificado.enviar, base64.b64encode(pfx).decode(), SENHA)

	def produtor(self):
		"""Entra com o e-CPF e informa o endereço da fazenda."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login é uma requisição de verdade, e esperaria esta transação
		ator = self.logado()
		self.enviar_ecpf(ator)
		self.como(ator, certificado.salvar_emitente, **ENDERECO)
		ator.empresa = self.como(ator, empresa.minha)["empresa"]["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return ator


class TestChaveDoProdutorRural(ComProdutor):
	def test_nasce_desligado_e_a_mudanca_fica_na_auditoria(self):
		self.assertEqual(frappe.get_meta(CONFIG).get_field("produtor_rural_ligado").default, "0")
		self.configurar(produtor_rural_ligado=0)
		config = frappe.get_doc(CONFIG)
		config.produtor_rural_ligado = 1
		config.save()
		evento = frappe.get_last_doc("Evento de Auditoria", {"referencia_tipo": CONFIG}, order_by="name desc")
		self.assertIn("produtor_rural_ligado", evento.mudanca)
		self.assertEqual(evento.usuario, "Administrator")

	def test_o_parceiro_fica_na_lista_do_que_falta_e_so_trava_com_a_chave_ligada(self):
		config = frappe.get_doc(CONFIG)
		itens = lambda lista: [p["item"] for p in lista]  # noqa: E731
		self.assertIn(PARCEIRO, itens(pendencias(config, "Produção")))
		self.assertIn(PARCEIRO, itens(bloqueios(config, "Produção")))
		config.produtor_rural_ligado = 0
		self.assertIn(PARCEIRO, itens(pendencias(config, "Produção")))
		self.assertNotIn(PARCEIRO, itens(bloqueios(config, "Produção")))
		config.produtor_rural_parceiro = "Parceiro Fictício"
		self.assertNotIn(PARCEIRO, itens(pendencias(config, "Produção")))


class TestEntrarComECPF(ComProdutor):
	def test_o_ecpf_prova_a_identidade_e_cadastra_o_produtor_sem_cnpj(self):
		ator = self.produtor()
		meu = self.como(ator, certificado.meu_certificado)
		self.assertEqual((meu["emitente"]["cnpj"], meu["emitente"]["razao_social"]), (None, NOME))
		self.assertEqual((meu["certificado"]["situacao"], meu["certificado"]["tipo"]), ("Ativo", "A1"))
		minha = self.como(ator, empresa.minha)["empresa"]
		self.assertEqual((minha["cpf"], minha["cnpj"], minha["razao_social"]), (ator.cpf, None, NOME))
		self.assertEqual(frappe.db.get_value("Pessoa", {"cpf": ator.cpf}, "situacao"), "Verificada")

	def test_quem_exclui_a_conta_leva_o_telefone_do_cadastro(self):
		ator = self.produtor()
		self.como(ator, telefone.informar, "(62) 3333-0000")
		nome = self.como(ator, empresa.minha)["empresa"]["name"]
		self.assertEqual(frappe.db.get_value("Empresa", nome, ["cpf", "telefone"]), (ator.cpf, "6233330000"))
		self.como(ator, conta.excluir)
		self.assertEqual(frappe.db.get_value("Empresa", nome, ["cpf", "telefone"]), (None, None))

	def test_desligado_o_servidor_recusa_o_ecpf(self):
		for chaves in ({"produtor_rural_ligado": 0}, {"produtor_rural_ligado": 1, "frete_ligado": 0}):
			with self.subTest(chaves):
				self.configurar(**chaves)
				ator = self.logado()
				with self.assertRaisesRegex(frappe.ValidationError, "certificado de CPF"):
					self.enviar_ecpf(ator)
				self.assertFalse(frappe.db.exists("Empresa", {"cpf": ator.cpf}))

	def test_ecpf_de_outra_pessoa_vencido_ou_fora_da_icp_brasil_nao_entra(self):
		ator = self.logado()
		for dados, texto in (
			({"cpf": self.eu.cpf}, "de outra pessoa"), ({"dias": -3}, "vencido"), ({"icp": False}, "ICP-Brasil"),
		):  # fmt: skip
			with self.subTest(texto), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.enviar_ecpf(ator, **dados)
		self.assertFalse(frappe.db.exists("Empresa", {"cpf": ator.cpf}))

	def test_a_renovacao_troca_o_certificado_mesmo_com_a_chave_desligada(self):
		ator = self.produtor()
		emitente = frappe.db.get_value("Empresa", ator.empresa, "emitente")
		antigo = frappe.db.get_value("Emitente", emitente, "certificado")
		self.configurar(produtor_rural_ligado=0)
		self.enviar_ecpf(ator, dias=90)
		self.assertNotEqual(frappe.db.get_value("Emitente", emitente, "certificado"), antigo)
		self.assertEqual(frappe.db.get_value("Certificado", antigo, "situacao"), "Substituído")
		self.assertEqual(frappe.db.count("Empresa", {"cpf": ator.cpf}), 1)

	def test_o_cpf_e_o_certificado_nao_vao_para_a_mudanca_da_auditoria_nem_para_o_error_log(self):
		erros = frappe.db.count("Error Log")
		ator = self.produtor()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": ator.cpf})
		eventos = [frappe.get_doc("Evento de Auditoria", n) for n in frappe.get_all("Evento de Auditoria", {"pessoa": pessoa}, pluck="name")]
		cpfs = {e.acao: e.cpf for e in eventos}
		self.assertEqual((cpfs["Certificado enviado"], cpfs["Empresa cadastrada"]), (ator.cpf, ator.cpf))
		for r in eventos:
			self.assertNotIn(ator.cpf, r.mudanca or "")
			self.assertNotIn(SENHA, r.mudanca or "")
		self.assertEqual(frappe.db.count("Error Log"), erros)


class TestPapeis(ComProdutor):
	def test_quem_ja_tem_outro_papel_nao_entra_como_produtor(self):
		for ator, texto in ((self.eu, "cadastro de caminhoneiro"), (self.empresa, "equipe de uma Empresa")):
			with self.subTest(texto), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.enviar_ecpf(ator)
			self.assertFalse(frappe.db.exists("Empresa", {"cpf": ator.cpf}))

	def test_o_produtor_nao_vira_caminhoneiro_nem_empresa_nem_equipe_de_outra(self):
		ator = self.produtor()
		self.como(self.empresa, empresa.convidar, cpf=ator.cpf, email=ator.email)
		convite = self.como(ator, empresa.convites)[0]["name"]
		pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, cpf=ator.cpf)).decode()
		for acao, dados in (
			(cadastro.salvar_caminhoneiro, {"caminho": "Certificado próprio", "nome": NOME}),
			(empresa.aceitar, {"membro": convite, "codigo": "000000", "chave_aparelho": ator.navegador.publica(), "pin_secret": "135791"}),
			(certificado.enviar, {"pfx_secret": pfx, "password": SENHA}),
		):  # fmt: skip
			with self.subTest(acao.__name__), self.assertRaisesRegex(frappe.ValidationError, "produtor rural"):
				self.como(ator, acao, **dados)

	def test_sem_equipe_frota_nem_emissao(self):
		ator = self.produtor()
		self.assertEqual(self.como(ator, empresa.criar)["empresa"]["cpf"], ator.cpf)  # cadastrar de novo não muda nada
		for acao, dados in (
			(empresa.convidar, {"cpf": self.eu.cpf, "email": "x@exemplo.com"}), (empresa.salvar, {"rntrc": "12345678"}),
			(empresa.salvar_veiculo, {"placa": "TST1A11"}), (empresa.salvar_motorista, {"nome": "X"}),
		):  # fmt: skip
			with self.subTest(acao.__name__), self.assertRaisesRegex(frappe.ValidationError, "contrata com o CPF"):
				self.como(ator, acao, **dados)

	def test_nao_paga_o_plano_de_outras_pessoas(self):
		ator = self.produtor()
		self.assertTrue(self.como(ator, cadastro_do_frete.entrar)["produtor"])  # a tela esconde o link do patrocínio
		for acao, dados in ((patrocinio.painel, {}), (patrocinio.convidar, {"cnpj": gerar_cnpj()})):
			with self.subTest(acao.__name__), self.assertRaisesRegex(frappe.ValidationError, "O patrocínio é pago por CNPJ"):
				self.como(ator, acao, **dados)


class ComoContratante(ComProdutor):
	"""O produtor rural no lugar da Empresa: as ações e as ajudas dos outros testes do Frete são as mesmas."""

	def setUp(self):
		super().setUp()
		self.de_cnpj, self.empresa = self.empresa, self.produtor()

	def desligar(self):
		self.configurar(produtor_rural_ligado=0)


class TestMesmasObrigacoes(ComoContratante):
	def test_o_piso_vale_e_o_frete_sai_igual_ao_de_uma_empresa_com_cnpj(self):
		with self.assertRaisesRegex(frappe.ValidationError, "piso"):
			self.publicar(valor=PISO - 1)
		campos = [
			"valor", "piso", "eixos", "prazo_dias_uteis", "adiantamento", "forma_de_pagamento", "quem_paga", "ciot_quem_gera",
			"situacao", "modalidade", "distancia_km",
		]  # fmt: skip
		do_produtor = frappe.get_doc("Frete", self.aceitar(self.imediato())["name"])
		self.assertEqual((do_produtor.contratante, do_produtor.prazo_dias_uteis, do_produtor.ciot_quem_gera), (self.empresa.empresa, 10, "Contratante"))
		do_cnpj = self.publicar(self.de_cnpj, modalidade="Aceite imediato", paradas=self.noutra_semana())["name"]
		da_empresa = frappe.get_doc("Frete", self.aceitar(do_cnpj)["name"])
		self.assertEqual({c: do_produtor.get(c) for c in campos}, {c: da_empresa.get(c) for c in campos})

	def test_ele_gera_o_ciot_e_paga_o_vale_pedagio_com_o_cpf(self):
		frete = self.aceitar(self.imediato())["name"]
		tela = self.como(self.empresa, ciot.abrir, frete)
		self.assertEqual((tela["quem_gera"], tela["sou_eu"], tela["faltam"], tela["documento"]), ("Contratante", True, ["CIOT", "Vale-Pedágio"], self.empresa.cpf))
		self.registrar(frete)
		self.pedagio(frete)
		doc = frappe.get_doc("Frete", frete)
		self.assertEqual((doc.ciots[0].numero, doc.ciots[0].documento), (CIOT, self.empresa.cpf))
		self.assertEqual((doc.vale_pedagio_pagador, doc.vale_pedagio_fornecedor), (self.empresa.cpf, FORNECEDORA))
		self.assertEqual(contratacao.faltam(doc), [])

	def test_o_contratado_nao_ve_o_cpf_inteiro_nas_telas_do_frete(self):
		nome = self.imediato()
		no_mural = self.no_mural()
		frete = self.aceitar(nome)
		self.registrar(frete["name"])
		self.pedagio(frete["name"])
		tela = self.como(self.eu, ciot.abrir, frete["name"])
		self.assertEqual(tela["ciot"]["documento"], f"***.{self.empresa.cpf[3:6]}.{self.empresa.cpf[6:9]}-**")
		for resposta in (no_mural, frete, tela, self.ver(frete["name"]), self.como(self.eu, carga.ler, nome), self.como(self.eu, contratacao.meus)):
			self.assertNotIn(self.empresa.cpf, frappe.as_json(resposta))

	def test_o_bloqueio_do_cpf_tira_a_carga_do_mural_e_impede_publicar(self):
		nome = self.imediato()
		frappe.get_doc({"doctype": moderacao.BLOQUEIO, "documento": self.empresa.cpf, "motivo": "Fraude", "descricao": "Fato fictício."}).insert()
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.delete, moderacao.BLOQUEIO)
		self.assertEqual(self.no_mural(), [])
		with self.assertRaisesRegex(frappe.ValidationError, "não pode fechar Frete novo"):
			self.aceitar(nome)
		with self.assertRaisesRegex(frappe.ValidationError, "bloqueou"):
			self.imediato()

	def test_ninguem_contrata_a_si_mesmo_e_o_produtor_nao_leva_carga(self):
		do_cnpj = self.publicar(self.de_cnpj)["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "contrata com o CPF"):
			self.como(self.empresa, contratacao.candidatar, do_cnpj, valor=PISO)
		nome = self.imediato()
		# O app não deixa a pessoa ter os dois papéis; o banco diz que tem, para a trava da contratação responder.
		frappe.db.set_value("Empresa", self.empresa.empresa, "cpf", self.eu.cpf)
		with self.assertRaisesRegex(frappe.ValidationError, "Ninguém contrata a si mesmo"):
			self.aceitar(nome)


class TestDocumentos(ComoContratante):
	def test_o_cpf_sai_como_tomador_contratante_e_pagador_nos_xsd_oficiais(self):
		cpf = self.empresa.cpf
		for ie, indicador in (("101234567", "1"), (None, "9")):  # sem inscrição estadual, ele é não contribuinte
			with self.subTest(indicador):
				tomador = {"papel": "Tomador", "documento": cpf, "nome": NOME, "ie": ie, **endereco()}
				nota = self.emitir_e_processar(self.nova_nota(
					toma="4", ind_ie_toma=indicador, participantes=[*nota_completa()["participantes"], tomador],
					ciot_documento=cpf, pagamento_nome=NOME, pagamento_documento=cpf,
					vale_pedagio_fornecedor=FORNECEDORA, vale_pedagio_pagador=cpf, vale_pedagio_comprovante="555444333",
					vale_pedagio_valor=210.5, vale_pedagio_categoria="06",
				))  # fmt: skip
				self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
				self.encerrada(nota.name)
				cte, mdfe = (etree.fromstring(self.documento(nota, tipo).xml.encode()) for tipo in ("CT-e", "MDF-e"))
				dfe.validar(cte, dfe.CTE)
				dfe.validar(mdfe, dfe.MDFE)
				ns = {"c": dfe.NS_CTE, "m": dfe.NS_MDFE}
				self.assertEqual(cte.xpath("//c:toma4/c:CPF/text()", namespaces=ns), [cpf])
				self.assertEqual(cte.xpath("//c:toma4/c:CNPJ", namespaces=ns), [])
				for grupo, tag in (("infCIOT", "CPF"), ("infPag", "CPF"), ("disp", "CPFPg")):
					self.assertEqual(mdfe.xpath(f"//m:{grupo}/m:{tag}/text()", namespaces=ns), [cpf], grupo)

	def test_a_nota_do_frete_sai_com_o_cpf_e_sem_inscricao_como_nao_contribuinte(self):
		emitente = frappe.db.get_value("Empresa", self.empresa.empresa, "emitente")
		frappe.db.set_value("Emitente", emitente, "inscricao_estadual", None)
		v = self.carregar()
		nota = frappe.get_doc("Nota", {"referencia": f"{v['frete']}/1"})
		documentos = (nota.pagamento_documento, nota.ciot_documento, nota.participante("Remetente").documento)
		self.assertEqual((documentos, nota.ind_ie_toma), ((self.empresa.cpf,) * 3, "9"))
		self.autorizar(v)
		self.assertTrue(self.ver(v["frete"])["nota"]["autorizada"])

	def test_o_produtor_contrata_mas_nao_emite(self):
		for dados in ({}, {"tac_documento": self.cnpj()}):  # a dele e a preparada para o TAC
			with self.subTest(dados), self.assertRaisesRegex(frappe.ValidationError, "contrata com o CPF"):
				self.como(self.empresa, emissao.salvar, **nota_completa(**dados))


class TestDesligarDepois(ComoContratante):
	def test_a_carga_aberta_sai_do_mural_e_volta_quando_a_equipe_liga_de_novo(self):
		nome = self.imediato()
		self.desligar()
		self.assertEqual(self.no_mural(), [])
		with self.assertRaisesRegex(frappe.ValidationError, "não pode fechar Frete novo"):
			self.aceitar(nome)
		self.assertEqual(self.situacao("Carga", nome), "Publicada")
		self.assertEqual([c["name"] for c in self.como(self.empresa, carga.minhas)], [nome])
		self.assertIn("desligado", self.como(self.empresa, cadastro_do_frete.entrar)["aviso"])
		self.configurar(produtor_rural_ligado=1)
		self.assertEqual(self.nomes_no_mural(), [nome])
		self.assertEqual(self.aceitar(nome)["situacao"], "Contratado")

	def test_desligado_ele_nao_publica_nao_muda_o_valor_nao_convida_nem_escolhe(self):
		convite, aberta = self.publicar(modalidade="Convite")["name"], self.publicar()["name"]
		self.como(self.eu, contratacao.candidatar, aberta, valor=PISO)
		candidatura = self.como(self.empresa, contratacao.candidatos, aberta)[0]["name"]
		self.desligar()
		for acao, dados in (
			(carga.publicar, self.dados()), (carga.mudar_valor, {"carga": aberta, "valor": PISO + 100}),
			(contratacao.convidar, {"carga": convite, "documento": self.cnpj()}), (contratacao.escolher, {"candidatura": candidatura}),
		):  # fmt: skip
			with self.subTest(acao.__name__), self.assertRaisesRegex(frappe.ValidationError, "está desligado"):
				self.como(self.empresa, acao, **dados)
		self.assertEqual(frappe.db.count("Frete"), 0)
		self.assertEqual(self.publicar(self.de_cnpj)["situacao"], "Publicada")  # a Empresa com CNPJ segue igual

	def test_o_convite_ja_feito_nao_vira_frete_e_pode_ser_recusado(self):
		nome = self.publicar(modalidade="Convite")["name"]
		self.como(self.empresa, contratacao.convidar, nome, self.cnpj())
		frete = frappe.db.get_value("Frete", {"carga": nome})
		self.desligar()
		with self.assertRaisesRegex(frappe.ValidationError, "não pode fechar Frete novo"):
			self.como(self.eu, contratacao.responder, frete, aceita=1, valor=PISO)
		self.como(self.eu, contratacao.responder, frete, aceita=0)
		self.assertEqual(self.situacao("Frete", frete), "Cancelado")

	def test_o_frete_contratado_vai_ate_a_entrega_com_a_chave_desligada(self):
		frete = self.aceitar(self.imediato())["name"]
		self.desligar()
		self.registrar(frete)
		self.pedagio(frete)
		self.assertEqual(self.ate_o_fim(self.ver(frete))["situacao"], "Entregue")


class TestConta(ComoContratante):
	def test_a_retomada_da_conta_aceita_o_ecpf_mesmo_desligado_e_so_o_dele(self):
		self.desligar()
		a1 = lambda cpf: base64.b64encode(gerar_a1(None, SENHA, NOME, cpf=cpf)).decode()  # noqa: E731
		for de_quem, status in ((self.eu.cpf, 400), (self.empresa.cpf, 200)):
			corpo = {"cpf": self.empresa.cpf, "email": self.empresa.email, "pfx_secret": a1(de_quem), "password": SENHA}
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			url = urljoin(get_url(), "/api/method/rota.nucleo.retomada.retomar")
			resposta = make_request(self.empresa.cliente.post, (url,), {"json": corpo, "headers": {"X-Forwarded-For": self.empresa.ip}})
			self.assertEqual(resposta.status_code, status, resposta.text)
			self.assertNotIn(SENHA, resposta.text)
		frappe.db.rollback()

	def test_exclui_a_conta_depois_do_frete_e_o_cpf_sai_da_empresa(self):
		aberta = self.publicar(paradas=self.noutra_semana())["name"]
		frete = self.aceitar(self.imediato())["name"]
		self.registrar(frete)
		self.pedagio(frete)
		with self.assertRaisesRegex(frappe.ValidationError, "1 Frete em aberto"):
			self.como(self.empresa, conta.excluir)
		frappe.db.rollback()
		frappe.db.set_value("Frete", frete, "situacao", "Concluído")
		devido = frappe.get_doc({"doctype": "Pagamento do Frete", "frete": frete, "parcela": "Pagamento final", "contratante": self.empresa.empresa, "situacao": "Não recebido"}).insert()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		with self.assertRaisesRegex(frappe.ValidationError, "1 pagamento de Frete marcado como não recebido"):  # #104
			self.como(self.empresa, conta.excluir)
		frappe.db.rollback()
		frappe.db.delete("Pagamento do Frete", {"name": devido.name})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.como(self.empresa, conta.excluir)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		doc = frappe.get_doc("Empresa", self.empresa.empresa)
		emitente = frappe.get_doc("Emitente", doc.emitente)
		self.assertEqual((doc.cpf, doc.razao_social, emitente.razao_social, emitente.inscricao_estadual, emitente.cep), (None,) * 5)
		self.assertEqual(frappe.db.get_value("Certificado", emitente.certificado, ["situacao", "cpf_titular"]), ("Removido", None))
		self.assertEqual(self.situacao("Carga", aberta), "Cancelada")
		# Do CIOT, do Vale-Pedágio e da Carga que não virou Frete também (#124).
		self.assertEqual(onde_aparece(self.empresa.cpf, self.empresa.email), set())
		self.assertEqual(set(frappe.get_all("Parada da Carga", {"parent": aberta}, ["endereco", "latitude", "longitude"], as_list=True)), {(None, 0, 0)})
