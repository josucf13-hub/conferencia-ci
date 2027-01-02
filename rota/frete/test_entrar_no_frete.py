"""Entrar no Frete (#92): chave "Frete ligado", RNTRC, CNH, veículo e Entidade, como a pessoa logada e como a equipe
no Desk. MariaDB de verdade, a Tabela do RNTRC pelo CSV fictício e o simulador do Datavalid.
"""

import re
from html import unescape
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import add_days, get_url, getdate, now_datetime
from frappe.utils.jinja import get_email_from_template

from rota.emissor.test_empresa import ComEmpresa
from rota.frete import cadastro, filas
from rota.nucleo import adaptadores, cadastro as cadastro_do_nucleo, certificado, conta, correio
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import pendencias
from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc
from rota.nucleo.test_tabela_do_rntrc import csv, linha

CONFIG = adaptadores.CONFIG
DOCTYPE = "Validacao do Caminhoneiro"
CNH = {"numero": "012.345.678-90", "categoria": "AE", "validade": "2030-05-10"}
DO_FRETE = {"html": ["like", "%<div>Fechou Frete</div>%"]}  # filtro do E-mail Simulado: os da marca
# O que identifica alguém no cenário de qualquer teste, além de todo texto livre dos DocTypes do Frete (#127).
PESSOAIS = {
	"Pessoa": ("cpf", "email"), "Caminhoneiro": ("nome", "cpf", "celular", "pix"), "Motorista": ("nome", "cpf", "celular", "email"),
	"Empresa": ("razao_social", "cnpj", "cpf"), "Emitente": ("razao_social", "cnpj", "cpf", "logradouro"), "Entidade": ("nome", "cnpj"),
	"Veiculo": ("placa", "proprietario_nome", "proprietario_documento"), "Parada da Carga": ("endereco",),
	"Recebedor": ("nome", "documento", "razao_social"), "Convite do Recebedor": ("documento", "razao_social", "email"),
	"Conta do Contratado": ("titular", "pix", "conta"), "Admin da Entidade": ("cpf", "email"), "Frete": ("placas",),
}  # fmt: skip


def dados_pessoais():
	"""Todos os valores de agora no banco, com o DocType e o campo de cada um. Fora: os que só o app escreve."""
	campos = dict(PESSOAIS)
	for f in frappe.get_all("DocField", {"fieldtype": ["in", ("Small Text", "Text", "Long Text")], "fieldname": ["not in", ("motivos", "motivo_da_pausa")], "parent": ["in", frappe.get_all("DocType", {"module": "Frete", "issingle": 0}, pluck="name")]}, ["parent", "fieldname"]):
		campos[f.parent] = (*campos.get(f.parent, ()), f.fieldname)
	for doctype, nomes in campos.items():
		for doc in frappe.get_all(doctype, fields=list(nomes)):
			yield from ((f"{doctype}.{nome}", str(doc[nome]).strip()) for nome in nomes if len(str(doc[nome] or "").strip()) > 3)


def vazou(texto):
	"""Os campos cujo valor aparece no texto. O número vale com ou sem a pontuação."""
	texto, achados = unescape(texto), set()
	for campo, valor in dados_pessoais():
		numero = re.sub(r"\D", "", valor)
		padrao = r"[.\-/() ]*".join(numero) if len(numero) >= 6 and not re.search("[A-Za-z]", valor) else re.escape(valor)
		if re.search(rf"(?<![0-9A-Za-z]){padrao}(?![0-9A-Za-z])", texto):
			achados.add(f"{campo}: {valor}")
	return achados


class NoFrete(ComEmpresa):
	"""O Emissor pronto (um caminhoneiro com CNPJ, A1 e caminhão) e o Frete ligado; os próximos tickets usam também."""

	def nao_vaza(self, segredo, texto):
		"""Número curto só conta solto: colado noutro texto é a hora com microssegundos ou o nome de um registro."""
		if segredo.isdigit() and len(segredo) < 6:
			return self.assertNotRegex(texto, rf"(?<![0-9A-Za-z.]){segredo}(?![0-9A-Za-z])")
		self.assertNotIn(segredo, texto)

	def sem_termos(self):
		"""No Frete os Termos de uso valem: cada pessoa aceita ao entrar, como no app (`entrar`), e o do A1 ao enviar (`como`)."""

	def entrar(self):
		ator = super().entrar()
		texto = "/api/method/rota.nucleo.doctype.texto_legal.texto_legal."
		falta = make_request(ator.cliente.get, (urljoin(get_url(), f"{texto}pendente"),)).json["message"]["falta"]
		if falta:  # com o `Cenario` do Emissor montado antes (test_vazamento.py), os Termos já estão desligados
			resposta = make_request(ator.cliente.post, (urljoin(get_url(), f"{texto}aceitar"),), {"json": {"versao": falta["versao"]}})
			self.assertEqual((resposta.status_code, resposta.json["message"]["falta"]), (200, None))
		return ator

	def como(self, ator, funcao, *args, **kwargs):
		if funcao is certificado.enviar:
			kwargs.setdefault("aceite_do_termo", 1)
		return super().como(ator, funcao, *args, **kwargs)

	def setUp(self):
		super().setUp()
		self.limpar_tabela()
		self.configurar(frete_ligado=1)
		self.guardar_os_emails()

	def guardar_os_emails(self):
		"""Nenhum aviso do Frete que um teste provoque leva dado pessoal por e-mail, seja qual for o aviso (#127)."""
		montar, vazados = correio.montar, []

		def conferido(modelo, dados):
			assunto, email = montar(modelo, dados)
			if modelo.startswith("Aviso do Frete"):
				tudo = " ".join((assunto, email["texto_puro"], get_email_from_template(correio.MOLDURA, email)[0]))
				vazados.extend((assunto, x) for x in vazou(tudo))
			return assunto, email

		troca = patch.object(correio, "montar", conferido)
		troca.start()
		self.addCleanup(lambda: self.assertEqual(vazados, []))
		self.addCleanup(troca.stop)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete(DOCTYPE)
		frappe.db.delete("Alerta", {"alvo": cadastro.TABELA_VELHA})
		self.limpar_tabela()
		self.configurar(frete_ligado=0, paa_ativo=0)
		adaptadores.escolher_resposta("cnh", "Tudo confere")
		super().tearDown()

	def configurar(self, **campos):
		frappe.db.set_single_value(CONFIG, campos)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def limpar_tabela(self):
		frappe.db.delete("RNTRC da ANTT")
		frappe.db.delete("File", {"attached_to_doctype": "Tabela do RNTRC"})
		frappe.db.delete("Singles", {"doctype": "Tabela do RNTRC"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def tabela(self, *linhas):
		"""A equipe anexa o CSV; o importar é o que o botão Atualizar roda na fila."""
		arquivo = frappe.get_doc({
			"doctype": "File", "file_name": "transportadores_rntrc_10_2026.csv", "content": csv(linhas), "is_private": 1,
			"attached_to_doctype": "Tabela do RNTRC", "attached_to_name": "Tabela do RNTRC",
		}).insert()  # fmt: skip
		tabela_do_rntrc.importar(arquivo.file_url, "Administrator")
		self.assertEqual(frappe.db.get_single_value("Tabela do RNTRC", "situacao"), "Carregada")

	def cnpj(self, ator=None):
		return self.emitente(ator).cnpj

	def entrar_no_frete(self, ator=None):
		"""{validação: situação} e o resto da resposta."""
		tela = self.como(ator or self.eu, cadastro.entrar)
		return frappe._dict(tela, por_nome={v["nome"]: v["situacao"] for v in tela["validacoes"]})

	def apto(self, ator=None):
		"""RNTRC na tabela, CNH no Datavalid e caminhão: o Caminhoneiro que pode trabalhar."""
		self.tabela(linha("12345678", self.cnpj(ator)))
		tela = self.como(ator or self.eu, cadastro.salvar_cnh, **CNH)
		# As requisições de verdade que vêm depois esperariam esta transação.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return tela

	def fila(self, ator=None, **filtros):
		caminhoneiro = frappe.db.get_value("Caminhoneiro", {"cpf": (ator or self.eu).cpf})
		return frappe.get_list(DOCTYPE, {"situacao": "Em conferência", "caminhoneiro": caminhoneiro, **filtros}, pluck="name")

	def decidir(self, nome, situacao, resposta=None):
		"""A pessoa da equipe, no formulário do Desk."""
		doc = frappe.get_doc(DOCTYPE, nome)
		doc.update({"situacao": situacao, "resposta": resposta})
		doc.save()

	def pela_api(self, ator, caminho, dados=None):
		"""GET, ou POST com `dados`. Em outra thread: o fim da requisição desfaz o contexto do Frappe de quem chamou."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return make_request(ator.cliente.get if dados is None else ator.cliente.post, (urljoin(get_url(), caminho),), {"headers": {"X-Forwarded-For": ator.ip}, "json": dados})


class TestChaveDoFrete(NoFrete):
	def test_nasce_desligado(self):
		self.assertEqual(frappe.get_meta(CONFIG).get_field("frete_ligado").default, "0")

	def test_desligado_nenhuma_acao_responde_nem_a_leitura_pela_api(self):
		self.apto()
		registros = f"/api/resource/{DOCTYPE}"
		self.assertEqual(len(self.pela_api(self.eu, registros).json["data"]), 2)

		self.configurar(frete_ligado=0)

		for acao, dados in ((cadastro.entrar, {}), (cadastro.salvar_cnh, CNH)):
			with self.assertRaisesRegex(frappe.PermissionError, "ainda não está aberto"):
				self.como(self.eu, acao, **dados)
		self.assertEqual(self.pela_api(self.eu, registros).json["data"], [])
		nome = frappe.db.get_value(DOCTYPE, {"tipo": "CNH"})
		self.assertEqual(self.pela_api(self.eu, f"{registros}/{nome}").status_code, 403)

	def test_sem_a_tabela_do_rntrc_a_lista_do_desk_cobra_o_arquivo(self):
		cobra = lambda: [p for p in pendencias(frappe.get_single(CONFIG), "Produção") if p["item"].startswith("Tabela do RNTRC")]
		self.assertEqual([p["trava"] for p in cobra()], ["Frete"])
		self.tabela(linha("12345678", self.cnpj()))
		self.assertEqual(cobra(), [])

	def test_quem_nao_tem_cadastro_e_mandado_fazer(self):
		with self.assertRaisesRegex(frappe.PermissionError, "Faça primeiro o seu cadastro"):
			self.como(self.logado(), cadastro.entrar)


class TestValidacoes(NoFrete):
	def test_mesma_conta_mostra_o_que_falta_e_com_tudo_em_ordem_pode_trabalhar(self):
		self.tabela(linha("12345678", self.cnpj()))
		tela = self.entrar_no_frete()
		self.assertEqual(tela.por_nome, {"RNTRC": "Em ordem", "CNH": "Falta", "Veículo": "Em ordem"})
		self.assertFalse(tela.apto)

		tela = self.como(self.eu, cadastro.salvar_cnh, **CNH)

		self.assertTrue(tela["apto"], tela)
		self.assertEqual(self.fila(), [])

	def test_sem_caminhao_ou_sem_rntrc_falta(self):
		self.apto()
		caminhoneiro = frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		self.como(self.eu, cadastro_do_nucleo.remover_veiculo, frappe.db.get_value("Veiculo", {"caminhoneiro": caminhoneiro}))
		frappe.db.set_value("Caminhoneiro", caminhoneiro, "rntrc", None)

		tela = self.entrar_no_frete()

		self.assertEqual(tela.por_nome, {"RNTRC": "Falta", "CNH": "Em ordem", "Veículo": "Falta"})
		self.assertFalse(tela.apto)

	# --- RNTRC ---

	def test_rntrc_na_duvida_vai_para_uma_pessoa_sem_recusa(self):
		self.assertEqual(self.entrar_no_frete().por_nome["RNTRC"], "Em conferência")
		(nome,) = self.fila()
		motivo = lambda: frappe.db.get_value(DOCTYPE, nome, "motivo")
		self.assertIn("Nenhuma tabela", motivo())
		for linha_da_antt, esperado in (
			(linha("99999999", "11.222.333/0001-81"), "fora da tabela"),
			(linha("12345678", "11.222.333/0001-81"), "outro documento"),
			(linha("12345678", self.cnpj(), situacao="PENDENTE"), "PENDENTE"),
		):
			self.tabela(linha_da_antt)
			self.assertEqual(self.entrar_no_frete().por_nome["RNTRC"], "Em conferência", esperado)
			self.assertEqual(self.fila(), [nome])
			self.assertIn(esperado, motivo())

		self.tabela(linha("12345678", self.cnpj()))
		self.assertEqual(self.entrar_no_frete().por_nome["RNTRC"], "Em ordem")
		self.assertEqual(self.fila(), [])

	def test_tac_cpf_e_conferido_pelos_digitos_que_aparecem(self):
		self.configurar(paa_ativo=1)
		ator = self.logado()
		self.como(
			ator, cadastro_do_nucleo.salvar_caminhoneiro,
			caminho="CNTA", nome="MARIA DA ESTRADA", celular="61999990000", rntrc="87654321",
		)  # fmt: skip
		mascarado = lambda inicio: linha("87654321", f"{inicio}.***.***-{ator.cpf[-2:]}", categoria="TAC")

		self.tabela(mascarado(ator.cpf[:3]))
		self.assertEqual(self.entrar_no_frete(ator).por_nome["RNTRC"], "Em ordem")

		outro = str((int(ator.cpf[:3]) + 1) % 1000).zfill(3)
		self.tabela(mascarado(outro))
		self.assertEqual(self.entrar_no_frete(ator).por_nome["RNTRC"], "Em conferência")
		self.assertEqual(len(self.fila(ator, tipo="RNTRC")), 1)

	def test_o_pedido_tem_prazo_na_fila_e_a_pessoa_e_avisada_da_decisao(self):
		avisos = lambda: frappe.get_all("Aviso", {"assunto": "Conferência do seu cadastro"}, pluck="texto", order_by="creation asc")
		antes = len(avisos())
		self.entrar_no_frete()
		(nome,) = self.fila()
		ate = frappe.db.get_value(DOCTYPE, nome, "decidir_ate")
		self.assertGreater(ate, now_datetime())
		vencido = add_days(now_datetime(), -1).replace(microsecond=0)
		frappe.db.set_value(DOCTYPE, nome, "decidir_ate", vencido)
		self.entrar_no_frete()  # abrir o app de novo não dá prazo novo
		self.assertEqual(frappe.db.get_value(DOCTYPE, nome, "decidir_ate"), vencido)
		alerta = {"alvo": "CNH e RNTRC em conferência", "resolvido_em": ["is", "not set"]}
		filas.conferir()
		self.assertTrue(frappe.db.exists("Alerta", alerta))
		self.assertEqual(filas.cartao({"fila": DOCTYPE, "vencidos": 1})["value"], 1)

		self.decidir(nome, "Recusada", "O RNTRC está suspenso na ANTT.")
		self.assertIsNone(frappe.db.get_value(DOCTYPE, nome, "decidir_ate"))
		filas.conferir()
		self.assertFalse(frappe.db.exists("Alerta", alerta))
		self.assertEqual(len(avisos()), antes + 1)
		self.assertIn("suspenso na ANTT", avisos()[-1])
		self.decidir(nome, "Em ordem")
		self.assertIn("RNTRC em ordem", avisos()[-1])

	def test_a_decisao_da_pessoa_vale_ate_o_rntrc_ou_a_tabela_mudar(self):
		self.entrar_no_frete()
		(nome,) = self.fila()
		self.decidir(nome, "Em ordem")
		self.assertEqual(self.entrar_no_frete().por_nome["RNTRC"], "Em ordem")
		doc = frappe.get_doc(DOCTYPE, nome)
		self.assertEqual((doc.fonte, doc.conferido_por), ("Equipe da plataforma", "Administrator"))

		self.tabela(linha("99999999", "11.222.333/0001-81"))  # continua fora da tabela
		self.assertEqual(self.entrar_no_frete().por_nome["RNTRC"], "Em ordem")
		self.tabela(linha("12345678", self.cnpj(), situacao="PENDENTE"))
		self.assertEqual(self.entrar_no_frete().por_nome["RNTRC"], "Em conferência")

		self.decidir(nome, "Em ordem")
		self.como(self.eu, cadastro_do_nucleo.salvar_caminhoneiro, rntrc="87654321")
		self.assertEqual(self.entrar_no_frete().por_nome["RNTRC"], "Em conferência")

	def test_recusa_da_pessoa_exige_resposta_e_o_caminhoneiro_le(self):
		self.entrar_no_frete()
		(nome,) = self.fila()
		with self.assertRaisesRegex(frappe.ValidationError, "Resposta ao caminhoneiro"):
			self.decidir(nome, "Recusada")
		self.decidir(nome, "Recusada", "O RNTRC está suspenso na ANTT.")

		tela = self.como(self.eu, cadastro.entrar)
		self.assertEqual(tela["validacoes"][0]["situacao"], "Recusada")
		self.assertIn("O RNTRC está suspenso na ANTT.", tela["validacoes"][0]["texto"])

	def test_tac_cnpj_e_avisado_do_rntrc_e_do_caminhao_fora_do_cnpj(self):
		self.tabela(linha("12345678", "515.***.***-72", categoria="TAC"))
		veiculo = frappe.get_doc("Veiculo", {"caminhoneiro": frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})})
		self.como(
			self.eu, cadastro_do_nucleo.salvar_veiculo, veiculo.name,
			proprietario_sou_eu=0, proprietario_nome="ZE DA ESTRADA", proprietario_documento=self.eu.cpf,
		)  # fmt: skip

		aviso = self.entrar_no_frete().aviso

		self.assertIn("não é o do seu CNPJ", aviso)
		self.assertIn("ABC1D23 está no seu CPF", aviso)

	def test_tac_cnpj_sem_o_a1_e_mandado_enviar(self):
		ator = self.tac_cnpj(com_certificado=False)
		self.tabela(linha("12345678", "11.222.333/0001-81"))
		tela = self.como(ator, cadastro.entrar)
		self.assertEqual(tela["validacoes"][0]["situacao"], "Falta")
		self.assertIn("certificado A1", tela["validacoes"][0]["texto"])

	# --- CNH ---

	def test_cnh_que_nao_confere_ou_datavalid_fora_do_ar_vai_para_uma_pessoa(self):
		for resposta, motivo in (("Dados não conferem", "número de registro"), ("Datavalid fora do ar", "não respondeu")):
			adaptadores.escolher_resposta("cnh", resposta)
			numero = "11111111111" if "fora" in resposta else CNH["numero"]
			tela = self.como(self.eu, cadastro.salvar_cnh, **{**CNH, "numero": numero})
			self.assertEqual(tela["validacoes"][1]["situacao"], "Em conferência", resposta)
			(nome,) = self.fila(tipo="CNH")
			self.assertIn(motivo, frappe.db.get_value(DOCTYPE, nome, "motivo"))

		self.decidir(nome, "Em ordem")
		self.assertEqual(self.entrar_no_frete().por_nome["CNH"], "Em ordem")

	def test_ambiente_sem_o_adaptador_do_datavalid_tambem_cai_na_pessoa(self):
		frappe.db.set_single_value(CONFIG, "ambiente", "Homologação")
		try:
			tela = self.como(self.eu, cadastro.salvar_cnh, **CNH)
		finally:
			frappe.db.set_single_value(CONFIG, "ambiente", "Simulado")
		self.assertEqual(tela["validacoes"][1]["situacao"], "Em conferência")

	def test_cnh_igual_nao_gasta_outra_consulta(self):
		self.como(self.eu, cadastro.salvar_cnh, **CNH)
		adaptadores.escolher_resposta("cnh", "Dados não conferem")
		tela = self.como(self.eu, cadastro.salvar_cnh, **CNH)
		self.assertEqual(tela["validacoes"][1]["situacao"], "Em ordem")

	def test_cnh_com_dado_errado_e_recusada_na_hora(self):
		vencida = str(add_days(getdate(), -1))
		for errado, texto in (({"numero": "123"}, "11 números"), ({"categoria": "Z"}, "categoria"), ({"validade": vencida}, "vencida"), ({"validade": "2030-99-99"}, "Validade"), ({"validade": ""}, "Validade")):
			with self.assertRaisesRegex(frappe.ValidationError, texto):
				self.como(self.eu, cadastro.salvar_cnh, **{**CNH, **errado})

	def test_cnh_que_vence_volta_a_faltar(self):
		self.apto()
		with self.freeze_time("2030-05-11 09:00:00"):
			tela = self.como(self.eu, cadastro.entrar)
		self.assertFalse(tela["apto"])
		self.assertIn("venceu em 10/05/2030", tela["validacoes"][1]["texto"])

	# --- Entidade ---

	def test_sem_entidade_trabalha(self):
		self.apto()
		self.como(self.eu, cadastro_do_nucleo.salvar_caminhoneiro, entidade_origem="")
		tela = self.entrar_no_frete()
		self.assertFalse(tela.entidade)
		self.assertTrue(tela.apto)

	def test_recusado_pela_entidade_continua_trabalhando(self):
		self.apto()
		caminhoneiro = frappe.get_doc("Caminhoneiro", {"cpf": self.eu.cpf})
		caminhoneiro.entidade_situacao = "Recusado"
		caminhoneiro.save()

		tela = self.entrar_no_frete()

		self.assertEqual((tela.entidade, tela.entidade_situacao), (self.entidade, "Recusado"))
		self.assertTrue(tela.apto)
		self.assertTrue(self.nova_nota())

		# Trocou de Entidade (ou saiu): a recusa era da outra.
		self.como(self.eu, cadastro_do_nucleo.salvar_caminhoneiro, entidade_origem="")
		self.assertFalse(self.entrar_no_frete().entidade_situacao)

	# --- a tabela com mais de 60 dias ---

	def test_o_desk_avisa_quando_a_tabela_tem_mais_de_60_dias(self):
		aberto = lambda: frappe.db.exists("Alerta", {"alvo": cadastro.TABELA_VELHA, "resolvido_em": ["is", "not set"]})
		carregada_ha = lambda dias: frappe.db.set_single_value("Tabela do RNTRC", "carregada_em", add_days(now_datetime(), -dias))
		carregada_ha(60)
		cadastro.avisar_tabela_velha()
		self.assertFalse(aberto())
		carregada_ha(61)
		cadastro.avisar_tabela_velha()
		self.assertTrue(aberto())
		self.tabela(linha("12345678", self.cnpj()))
		cadastro.avisar_tabela_velha()
		self.assertFalse(aberto())

	def test_excluir_a_conta_apaga_as_validacoes(self):
		self.apto()
		self.como(self.eu, conta.excluir)
		self.assertEqual(frappe.db.count(DOCTYPE), 0)


class TestEmpresaNoFrete(NoFrete):
	def test_empresa_com_o_a1_entra_liberada_e_a_equipe_dela_tambem(self):
		gestor = self.gestor(caminhoes=0)
		self.assertEqual(self.como(gestor, cadastro.entrar), {"papel": "Gestor", "apto": True, "validacoes": [], "nao_lidos": 0})
		self.assertEqual(self.como(self.convidado(gestor), cadastro.entrar)["papel"], "Operador")

	def test_empresa_nao_informa_cnh(self):
		with self.assertRaises(frappe.PermissionError):
			self.como(self.gestor(caminhoes=0), cadastro.salvar_cnh, **CNH)


class TestVazamento(NoFrete):
	def test_cada_um_so_le_a_propria_validacao_e_ninguem_se_aprova(self):
		self.apto()
		outro = self.tac_cnpj()
		gestor = self.gestor(caminhoes=0)
		self.como(outro, cadastro.entrar)
		meus = set(frappe.get_all(DOCTYPE, {"caminhoneiro": frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})}, pluck="name"))
		registros = f"/api/resource/{DOCTYPE}"

		self.assertEqual({r["name"] for r in self.pela_api(self.eu, registros).json["data"]}, meus)
		(dele,) = self.pela_api(outro, registros).json["data"]
		lido = self.pela_api(outro, f"{registros}/{dele['name']}").json["data"]
		self.assertEqual(lido["situacao"], "Em conferência")
		self.assertNotIn("motivo", lido)  # a dúvida é da equipe: pode citar o documento de outro
		for ator in (outro, gestor):
			for nome in meus:
				self.assertEqual(self.pela_api(ator, f"{registros}/{nome}").status_code, 403)
		doc = frappe.get_doc(DOCTYPE, self.fila(outro)[0])
		doc.situacao = "Em ordem"
		with self.assertRaises(frappe.PermissionError):
			self.como(outro, doc.save)
