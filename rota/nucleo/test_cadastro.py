from types import SimpleNamespace
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import get_test_client, get_url

from rota.nucleo import cadastro
from rota.nucleo.patches import caminho_com_o_nome_da_lei
from rota.nucleo.test_auditoria import eventos_com
from rota.nucleo.test_entrar import Login, gerar_cpf, novo_ip
from rota.tests.escritas import aparece

TRACAO = {"tipo": "Tração", "placa": "ABC1D23", "tara": 9000, "tp_rod": "03", "tp_car": "00", "uf": "DF"}


def reboque(placa):
	return {"tipo": "Reboque", "placa": placa, "tara": 6000, "cap_kg": 30000, "tp_car": "02", "uf": "GO"}


class TestCadastro(Login):
	"""O que o Caminhoneiro vê e faz no cadastro, pela API e pelo HTTP de verdade."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.commit)  # roda por último: grava o que as outras limpezas apagaram
		self.entidade = f"Entidade de teste {frappe.generate_hash(length=6)}"
		self.convite = frappe.generate_hash(length=12)
		frappe.get_doc({"doctype": "Entidade", "nome": self.entidade, "convite": self.convite}).insert()
		frappe.db.commit()  # nosemgrep
		self.eu = self.entrar()

	def tearDown(self):
		frappe.db.rollback()
		pessoas = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")
		for nome in frappe.get_all("Caminhoneiro", {"pessoa": ["in", pessoas]}, pluck="name"):
			frappe.db.delete("Veiculo", {"caminhoneiro": nome})
			frappe.db.delete("Caminhoneiro", {"name": nome})
		frappe.db.delete("Entidade", {"name": self.entidade})
		frappe.db.commit()  # nosemgrep  # o tearDown do Login começa com rollback
		super().tearDown()

	def entrar(self):
		"""Um Caminhoneiro novo, logado no próprio cliente HTTP."""
		ator = SimpleNamespace(
			cliente=get_test_client(),
			cpf=gerar_cpf(),
			email=f"teste-{frappe.generate_hash(length=8)}@exemplo.com",
			ip=novo_ip(),
		)
		self.cpfs.append(ator.cpf)
		self.emails.append(ator.email)
		self.cliente, self.ip = ator.cliente, ator.ip  # o `chamar` do login usa estes
		self.chamar("pedir_codigo", cpf=ator.cpf, email=ator.email)
		self.assertEqual(self.chamar("entrar", cpf=ator.cpf, codigo=self.codigo_recebido(ator.email)).status_code, 200)
		return ator

	def api(self, ator, metodo, **dados):
		"""POST (ou GET, sem dados) numa ação do cadastro, como o `ator`."""
		url = urljoin(get_url(), f"/api/method/rota.nucleo.cadastro.{metodo}")
		cabecalhos = {"X-Forwarded-For": ator.ip, "User-Agent": "Teste/1.0"}
		if dados:
			return make_request(ator.cliente.post, (url,), {"json": dados, "headers": cabecalhos})
		return make_request(ator.cliente.get, (url,), {"headers": cabecalhos})

	def cadastrar_cnpj(self, ator=None, **mudancas):
		dados = {
			"caminho": "Certificado próprio",
			"nome": "Zé da Estrada",
			"celular": "(61) 99999-0000",
			"rntrc": "12345678",
			"entidade_origem": self.entidade,
			"entidade_aceite": 1,
		}
		return self.api(ator or self.eu, "salvar_caminhoneiro", **{**dados, **mudancas})

	# --- caminhoneiro ---

	def test_informa_uma_vez_e_o_app_devolve_o_cadastro(self):
		resposta = self.cadastrar_cnpj()
		self.assertEqual(resposta.status_code, 200)

		meu = self.api(self.eu, "meu_cadastro").json["message"]["caminhoneiro"]
		self.assertEqual(
			(meu["cpf"], meu["nome"], meu["celular"], meu["rntrc"], meu["caminho"], meu["entidade_origem"]),
			(self.eu.cpf, "Zé da Estrada", "61999990000", "12345678", "Certificado próprio", self.entidade),
		)

	def test_o_que_falta_sai_como_se_fala(self):
		dados = {"caminho": "Certificado próprio"}
		self.assertIn("Informe o nome, o celular e o RNTRC.", self.api(self.eu, "salvar_caminhoneiro", **dados).text)
		dados |= {"nome": "Zé", "celular": "61988887777"}
		self.assertIn("Informe o RNTRC.", self.api(self.eu, "salvar_caminhoneiro", **dados).text)

	def test_salvar_de_novo_muda_o_mesmo_cadastro_e_nao_cria_outro(self):
		self.cadastrar_cnpj()
		self.cadastrar_cnpj(nome="José da Estrada")

		frappe.db.rollback()
		cadastros = frappe.get_all("Caminhoneiro", {"cpf": self.eu.cpf}, pluck="nome")
		self.assertEqual(cadastros, ["José da Estrada"])

	def test_cpf_e_unico_no_cadastro(self):
		self.cadastrar_cnpj()
		frappe.db.rollback()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		with self.assertRaises(frappe.UniqueValidationError):
			frappe.get_doc({"doctype": "Caminhoneiro", "pessoa": pessoa, "cpf": self.eu.cpf}).insert()

	def test_rntrc_so_tem_o_formato_conferido(self):
		for invalido in ("1234567", "123456789", "ABCDEFGH"):
			resposta = self.cadastrar_cnpj(rntrc=invalido)
			self.assertEqual(resposta.status_code, 417, invalido)
			self.assertIn("RNTRC inválido", resposta.text)

		# Sem consulta à ANTT: qualquer número no formato passa, com a máscara que vier.
		resposta = self.cadastrar_cnpj(rntrc="00.000.001")
		self.assertEqual(resposta.json["message"]["caminhoneiro"]["rntrc"], "00000001")

	def test_tac_cnpj_responde_se_o_rntrc_e_o_do_cnpj_e_ve_o_aviso(self):
		# Sem resposta, o app pede a confirmação; com "Não", explica o RNTRC da empresa (#54, revisão de 24/12/2026).
		meu = self.cadastrar_cnpj().json["message"]
		self.assertIn("é o do seu CNPJ", meu["aviso_rntrc"])

		meu = self.cadastrar_cnpj(rntrc_do_cnpj="Não").json["message"]
		self.assertEqual(meu["caminhoneiro"]["rntrc_do_cnpj"], "Não")
		self.assertIn("RNTRC da sua empresa", meu["aviso_rntrc"])

		self.assertIsNone(self.cadastrar_cnpj(rntrc_do_cnpj="Sim").json["message"]["aviso_rntrc"])
		self.assertEqual(self.cadastrar_cnpj(rntrc_do_cnpj="Talvez").status_code, 417)

	def na_tabela_da_antt(self, rntrc, documento):
		"""Uma linha do CSV da ANTT já carregada (a carga está em test_tabela_do_rntrc)."""
		linha = frappe.get_doc({"doctype": "RNTRC da ANTT", "rntrc": rntrc, "documento": documento, "situacao": "ATIVO"}).insert()
		self.addCleanup(frappe.db.delete, "RNTRC da ANTT", {"name": linha.name})

	def com_cnpj(self, cnpj):
		"""O Emitente do certificado A1 do caminhoneiro com CNPJ logado."""
		frappe.db.rollback()  # o cadastro veio por HTTP, noutra conexão
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})
		emitente = frappe.get_doc({"doctype": "Emitente", "pessoa": pessoa, "cnpj": cnpj}).insert()
		self.addCleanup(frappe.db.delete, "Emitente", {"name": emitente.name})

	def test_com_o_rntrc_na_tabela_da_antt_o_app_confere_o_cnpj_e_nao_pergunta(self):
		# #54, decisão de 24/12/2026: com a tabela carregada e o RNTRC nela, o app compara o CNPJ sozinho.
		self.cadastrar_cnpj()
		self.com_cnpj("11222333000181")
		self.na_tabela_da_antt("12345678", "11.222.333/0001-81")
		frappe.db.commit()  # nosemgrep

		meu = self.api(self.eu, "meu_cadastro").json["message"]
		self.assertIs(meu["rntrc_conferido"], True)
		self.assertIsNone(meu["aviso_rntrc"])  # sem resposta e sem pergunta

	def test_rntrc_parado_na_antt_avisa_e_nao_trava(self):
		self.cadastrar_cnpj()
		self.com_cnpj("11222333000181")
		self.na_tabela_da_antt("12345678", "11.222.333/0001-81")
		frappe.db.set_value("RNTRC da ANTT", {"rntrc": "12345678"}, "situacao", "SUSPENSO")
		frappe.db.commit()  # nosemgrep
		aviso = self.api(self.eu, "meu_cadastro").json["message"]["aviso_rntrc"]
		self.assertIn("o RNTRC 12345678 está como SUSPENSO", aviso)
		self.assertIn("confira na ANTT", aviso)

	def test_tabela_da_antt_com_o_rntrc_de_um_cpf_avisa_mesmo_com_sim(self):
		self.cadastrar_cnpj(rntrc_do_cnpj="Sim")
		self.com_cnpj("11222333000181")
		self.na_tabela_da_antt("12345678", "515.***.***-72")  # o CPF vem mascarado no arquivo
		frappe.db.commit()  # nosemgrep

		meu = self.api(self.eu, "meu_cadastro").json["message"]
		self.assertIs(meu["rntrc_conferido"], False)
		self.assertIn("Pela tabela da ANTT, o RNTRC 12345678 não é o do seu CNPJ", meu["aviso_rntrc"])
		self.assertIn("RNTRC da sua empresa", meu["aviso_rntrc"])

	def test_ao_mei_o_aviso_manda_confirmar_a_categoria_e_nao_diz_que_ele_e_empresa(self):
		self.assertIn("Se você é MEI", self.cadastrar_cnpj().json["message"]["aviso_rntrc"])  # regime ainda desconhecido
		self.com_cnpj("11222333000181")
		frappe.db.set_value("Emitente", {"cnpj": "11222333000181"}, "regime", "4")
		self.na_tabela_da_antt("12345678", "515.***.***-72")
		frappe.db.commit()  # nosemgrep

		aviso = self.api(self.eu, "meu_cadastro").json["message"]["aviso_rntrc"]
		self.assertIn("não é o do seu CNPJ", aviso)
		self.assertIn("confirme na ANTT a categoria do seu registro", aviso)
		self.assertNotIn("RNTRC da sua empresa", aviso)

	def test_o_caminho_ja_gravado_troca_para_o_nome_da_lei_sem_mudar_quem_ja_trocou(self):
		self.cadastrar_cnpj()
		frappe.db.commit()  # nosemgrep
		for gravado, novo in (("TAC CNPJ", "Certificado próprio"), ("TAC CPF", "CNTA"), ("CNTA", "CNTA")):
			frappe.db.set_value("Caminhoneiro", {"cpf": self.eu.cpf}, "caminho", gravado)
			caminho_com_o_nome_da_lei.execute()
			self.assertEqual(frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}, "caminho"), novo)

	def test_fora_da_tabela_ou_sem_tabela_o_app_pergunta_e_diz_que_nao_conferiu(self):
		self.na_tabela_da_antt("87654321", "11.222.333/0001-81")  # há tabela, mas sem este RNTRC
		frappe.db.commit()  # nosemgrep

		meu = self.cadastrar_cnpj().json["message"]
		self.assertIsNone(meu["rntrc_conferido"])
		self.assertIn("é o do seu CNPJ", meu["aviso_rntrc"])
		self.assertIn("Não conseguimos conferir na tabela da ANTT, que atrasa até cerca de 40 dias", meu["aviso_rntrc"])

	def test_tac_cpf_tem_o_rntrc_conferido_pela_tabela_da_antt(self):
		# #54: o CSV traz o CPF do TAC mascarado ("515.***.***-72"); o app confere os dígitos que aparecem.
		frappe.db.set_single_value("Configuracao do Emissor", "paa_ativo", 1)
		self.addCleanup(lambda: (frappe.db.set_single_value("Configuracao do Emissor", "paa_ativo", 0), frappe.db.commit()))  # nosemgrep
		self.na_tabela_da_antt("12345678", f"{self.eu.cpf[:3]}.***.***-{self.eu.cpf[-2:]}")
		self.na_tabela_da_antt("87654321", "11.222.333/0001-81")
		frappe.db.commit()  # nosemgrep
		dados = {"caminho": "CNTA", "nome": "Zé da Estrada", "celular": "(61) 99999-0000", "entidade_origem": self.entidade, "entidade_aceite": 1}

		meu = self.api(self.eu, "salvar_caminhoneiro", rntrc="12345678", **dados).json["message"]
		self.assertEqual((meu["rntrc_conferido"], meu["aviso_rntrc"]), (True, None))

		meu = self.api(self.eu, "salvar_caminhoneiro", rntrc="87654321", **dados).json["message"]
		self.assertIs(meu["rntrc_conferido"], False)
		self.assertIn("Pela tabela da ANTT, o RNTRC 87654321 não é o do seu CPF", meu["aviso_rntrc"])

	def test_conta_onde_recebe_e_pix_ou_banco_com_agencia(self):
		for invalido in ({"banco": "001"}, {"banco": "1", "agencia": "1234"}, {"banco": "999", "agencia": "1234"}, {"pix": "x"}):
			resposta = self.cadastrar_cnpj(**invalido)
			self.assertEqual(resposta.status_code, 417, invalido)
		resposta = self.cadastrar_cnpj(pix=" +5561999990000 ")
		self.assertEqual(resposta.json["message"]["caminhoneiro"]["pix"], "+5561999990000")

	def test_tac_cnpj_exige_nome_celular_e_rntrc(self):
		resposta = self.api(self.eu, "salvar_caminhoneiro", caminho="Certificado próprio", nome="Zé")

		self.assertEqual(resposta.status_code, 417)
		for faltou in ("o celular", "o RNTRC"):
			self.assertIn(faltou, resposta.text)

	def test_quem_veio_sozinho_salva_sem_entidade(self):
		resposta = self.cadastrar_cnpj(entidade_origem="")
		self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertFalse(resposta.json["message"]["caminhoneiro"]["entidade_origem"])

	def test_sem_escolher_o_caminho_nao_salva(self):
		resposta = self.api(self.eu, "salvar_caminhoneiro", nome="Zé")
		self.assertEqual(resposta.status_code, 417)
		self.assertIn("Escolha entre Tenho CNPJ e Só tenho CPF", resposta.text)

	def test_entidade_de_origem_pelo_link_de_convite(self):
		resposta = self.cadastrar_cnpj(entidade_origem=None, convite=self.convite)
		self.assertEqual(resposta.json["message"]["caminhoneiro"]["entidade_origem"], self.entidade)

		self.assertEqual(self.cadastrar_cnpj(convite="nao-existe").status_code, 417)

	def test_lista_de_entidades_para_escolher(self):
		self.assertIn(self.entidade, self.api(self.eu, "listar_entidades").json["message"])

	def test_com_o_caminho_fechado_a_lista_nao_traz_a_cnta(self):
		cnta = frappe.get_doc({"doctype": "Entidade", "nome": f"CNTA {frappe.generate_hash(length=8)}", "convite": frappe.generate_hash(length=12), "cnta": 1}).insert()
		frappe.db.commit()  # nosemgrep
		self.addCleanup(lambda: (frappe.db.delete("Entidade", {"name": cnta.name}), frappe.db.commit()))  # nosemgrep
		self.assertNotIn(cnta.name, self.api(self.eu, "listar_entidades").json["message"])

	# --- escolha do caminho ---

	def test_os_dois_caminhos_vem_com_explicacao_e_custo_e_o_tac_cpf_ainda_fechado(self):
		caminhos = {c["caminho"]: c for c in self.api(self.eu, "caminhos").json["message"]}

		self.assertIn("15 dias grátis", caminhos["Certificado próprio"]["explicacao"])
		self.assertIn("também para quem é MEI", caminhos["Certificado próprio"]["explicacao"])
		self.assertTrue(caminhos["Certificado próprio"]["aberto"])
		self.assertIn("Nota Fiscal Fácil", caminhos["CNTA"]["explicacao"])
		self.assertNotRegex(caminhos["CNTA"]["explicacao"], "graça|grátis|gratuit")  # o preço deste caminho não foi decidido
		self.assertFalse(caminhos["CNTA"]["aberto"])
		for c in caminhos.values():  # com o caminho fechado, a tela não cita a CNTA nem promete aviso
			self.assertNotRegex(c["titulo"] + c["explicacao"], "CNTA|PAA|PES|avisamos|não abriu")

		frappe.db.set_single_value("Configuracao do Emissor", "paa_ativo", 1)
		self.addCleanup(lambda: (frappe.db.set_single_value("Configuracao do Emissor", "paa_ativo", 0), frappe.db.commit()))  # nosemgrep
		frappe.db.commit()  # nosemgrep
		aberta = {c["caminho"]: c for c in self.api(self.eu, "caminhos").json["message"]}["CNTA"]
		self.assertTrue(aberta["aberto"])
		self.assertNotIn("não abriu", aberta["explicacao"])

	def pediu_aviso(self):
		"""Quem deixou o contato quando o app ainda prometia o aviso."""
		self.api(self.eu, "salvar_caminhoneiro", caminho="CNTA", celular="61988887777")
		frappe.db.rollback()
		frappe.db.set_value("Caminhoneiro", {"cpf": self.eu.cpf}, "aviso_cnta", 1)
		frappe.db.commit()  # nosemgrep

	def test_so_com_cpf_e_a_cnta_fechada_salva_sem_celular_e_sem_pedir_aviso(self):
		meu = self.api(self.eu, "salvar_caminhoneiro", caminho="CNTA").json["message"]["caminhoneiro"]
		self.assertEqual((meu["aviso_cnta"], meu["rntrc"]), (0, None))

	def test_quem_pediu_o_aviso_da_cnta_e_avisado_uma_vez_quando_abrir(self):
		self.pediu_aviso()
		cadastro.avisar_abertura()
		cadastro.avisar_abertura()  # a segunda vez não repete o aviso
		frappe.db.commit()  # nosemgrep
		avisos = frappe.get_all("E-mail Simulado", {"destino": self.eu.email}, pluck="assunto")
		self.assertEqual([a for a in avisos if "CNTA abriu" in a], ["O caminho da CNTA abriu"])
		na_tela = frappe.get_all("Aviso", {"pessoa": frappe.db.get_value("Pessoa", {"email": self.eu.email}), "no_app": 1}, pluck="assunto")
		self.assertEqual(na_tela, ["O caminho da CNTA abriu"])  # também na tela Avisos
		self.assertTrue(self.api(self.eu, "meu_cadastro").json["message"]["caminhoneiro"]["avisado_em"])

	def test_o_aviso_de_abertura_vai_ao_outro_email_que_a_pessoa_deu(self):
		self.assertEqual(self.api(self.eu, "meu_cadastro").json["message"]["aviso_email"], self.eu.email)  # o do login
		resposta = self.api(self.eu, "mudar_aviso_email", email="outro@exemplo.com")
		self.assertIn("Faça o seu cadastro antes", resposta.text)
		self.pediu_aviso()
		for ruim in ("sem-arroba", "a@exemplo.com, b@exemplo.com", "Zé <a@exemplo.com>"):
			self.assertEqual(self.api(self.eu, "mudar_aviso_email", email=ruim).status_code, 417, ruim)

		outro = f"aviso-{frappe.generate_hash(length=8)}@exemplo.com"
		self.assertEqual(self.api(self.eu, "mudar_aviso_email", email=f" {outro.upper()} ").json["message"]["aviso_email"], outro)
		frappe.db.rollback()
		# A tela da CNTA (System Manager) não vê: o campo é do permlevel 1, que o papel não tem.
		meta = frappe.get_meta("Caminhoneiro")
		self.assertEqual((meta.get_field("aviso_email").permlevel, [p.role for p in meta.permissions if p.permlevel]), (1, []))
		cadastro.avisar_abertura()
		frappe.db.commit()  # nosemgrep
		self.addCleanup(frappe.db.delete, "E-mail Simulado", {"destino": outro})
		self.assertEqual(frappe.db.count("E-mail Simulado", {"destino": outro}), 1)
		self.assertFalse([a for a in frappe.get_all("E-mail Simulado", {"destino": self.eu.email}, pluck="assunto") if "CNTA abriu" in a])

		self.assertEqual(self.api(self.eu, "mudar_aviso_email", email="").json["message"]["aviso_email"], self.eu.email)

	def test_ligar_o_paa_no_desk_abre_o_tac_cpf_e_avisa_quem_deixou_o_contato(self):
		self.pediu_aviso()
		config = frappe.get_doc("Configuracao do Emissor")
		config.paa_ativo = 1
		config.save()
		frappe.db.commit()  # nosemgrep
		try:
			avisos = frappe.get_all("E-mail Simulado", {"destino": self.eu.email}, pluck="assunto")
			self.assertIn("O caminho da CNTA abriu", avisos)
			caminhos = {c["caminho"]: c for c in self.api(self.eu, "caminhos").json["message"]}
			self.assertTrue(caminhos["CNTA"]["aberto"])
		finally:
			frappe.db.set_single_value("Configuracao do Emissor", "paa_ativo", 0)
			frappe.db.commit()  # nosemgrep

	def test_tac_cpf_com_a_cnta_fechada_cadastra_o_caminhao(self):
		self.api(self.eu, "salvar_caminhoneiro", caminho="CNTA", celular="61988887777")

		resposta = self.api(self.eu, "salvar_veiculo", **TRACAO)
		self.assertEqual(resposta.status_code, 200)  # a placa vai nos dados para a Nota Fiscal Fácil

	# --- veículo ---

	def test_cadastra_tracao_e_ate_tres_reboques(self):
		self.cadastrar_cnpj()
		self.api(self.eu, "salvar_veiculo", **TRACAO)
		for placa in ("AAA1111", "BBB2222", "CCC3C33"):
			self.assertEqual(self.api(self.eu, "salvar_veiculo", **reboque(placa)).status_code, 200)

		veiculos = self.api(self.eu, "meu_cadastro").json["message"]["veiculos"]
		self.assertEqual([v["tipo"] for v in veiculos], ["Tração", "Reboque", "Reboque", "Reboque"])

		quarto = self.api(self.eu, "salvar_veiculo", **reboque("DDD4444"))
		self.assertEqual(quarto.status_code, 417)
		self.assertIn("Só cabem 3 reboques", quarto.text)

	def frete(self, ligado):
		frappe.db.set_single_value("Configuracao do Emissor", "frete_ligado", ligado)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a tela lê em outra conexão

	def test_com_o_frete_desligado_so_um_veiculo_de_tracao_e_a_placa_nao_repete(self):
		self.frete(0)
		self.cadastrar_cnpj()
		self.api(self.eu, "salvar_veiculo", **TRACAO)

		outra_tracao = self.api(self.eu, "salvar_veiculo", **{**TRACAO, "placa": "ZZZ9999"})
		self.assertIn("Só cabe 1 veículo de tração", outra_tracao.text)
		repetida = self.api(self.eu, "salvar_veiculo", **reboque("abc-1d23"))
		self.assertIn("já está no seu cadastro", repetida.text)

	def test_com_o_frete_ate_3_caminhoes_e_ao_desligar_quem_tem_fica_com_eles(self):
		self.frete(1)
		self.addCleanup(self.frete, 0)
		self.cadastrar_cnpj()
		for placa in (TRACAO["placa"], "ZZZ9998", "ZZZ9997"):  # com 2 ou 3, ele pode ter motorista (#112)
			self.assertEqual(self.api(self.eu, "salvar_veiculo", **{**TRACAO, "placa": placa}).status_code, 200)
		quarto = self.api(self.eu, "salvar_veiculo", **{**TRACAO, "placa": "ZZZ9999"})
		self.assertIn("Só cabem 3 veículos de tração", quarto.text)

		self.frete(0)
		veiculos = self.api(self.eu, "meu_cadastro").json["message"]["veiculos"]
		self.assertEqual(len(veiculos), 3)
		editado = self.api(self.eu, "salvar_veiculo", **{**TRACAO, "placa": "ZZZ9998", "nome": veiculos[1]["name"], "tara": 9100})
		self.assertEqual(editado.status_code, 200, editado.text)
		quarto = self.api(self.eu, "salvar_veiculo", **{**TRACAO, "placa": "ZZZ9999"})
		self.assertIn("Só cabe 1 veículo de tração", quarto.text)

	def test_veiculo_so_aceita_dados_validos(self):
		self.cadastrar_cnpj()
		casos = {
			"Placa inválida": {**TRACAO, "placa": "12"},
			"tara": {**TRACAO, "tara": 0},
			"tipo do caminhão": {**TRACAO, "tp_rod": ""},
			"proprietário": {**TRACAO, "proprietario_sou_eu": 0},
			"CPF ou CNPJ do proprietário": {
				**TRACAO, "proprietario_sou_eu": 0, "proprietario_nome": "Maria", "proprietario_documento": "11122233344",
			},
			"RNTRC do proprietário": {
				**TRACAO, "proprietario_sou_eu": 0, "proprietario_nome": "Maria",
				"proprietario_documento": "11122233396", "proprietario_rntrc": "123",
			},
		}  # fmt: skip
		for trecho, dados in casos.items():
			resposta = self.api(self.eu, "salvar_veiculo", **dados)
			self.assertEqual(resposta.status_code, 417, trecho)
			self.assertIn(trecho, resposta.text)

	def test_proprietario_quando_nao_e_o_caminhoneiro(self):
		self.cadastrar_cnpj()
		resposta = self.api(
			self.eu, "salvar_veiculo", **{**TRACAO, "placa": "abc-1d23", "proprietario_sou_eu": 0,
				"proprietario_nome": "Maria da Silva", "proprietario_documento": "111.222.333-96"},
		)  # fmt: skip
		veiculo = resposta.json["message"]["veiculos"][0]
		self.assertEqual(
			(veiculo["placa"], veiculo["proprietario_nome"], veiculo["proprietario_documento"]),
			("ABC1D23", "Maria da Silva", "11122233396"),
		)

	def test_muda_e_remove_o_proprio_veiculo(self):
		self.cadastrar_cnpj()
		nome = self.api(self.eu, "salvar_veiculo", **TRACAO).json["message"]["veiculos"][0]["name"]

		mudado = self.api(self.eu, "salvar_veiculo", nome=nome, **{**TRACAO, "tara": 9500, "eixos": "3"})  # da foto, os eixos vêm como texto
		mudado = mudado.json["message"]["veiculos"][0]
		self.assertEqual((mudado["tara"], mudado["eixos"]), (9500, 3))
		removido = self.api(self.eu, "remover_veiculo", nome=nome)
		self.assertEqual(removido.json.get("message", {}).get("veiculos"), [], removido.text)
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": "Veiculo", "deleted_name": nome}))

	# --- isolamento ---

	def test_dois_caminhoneiros_nenhum_le_nem_mexe_no_cadastro_do_outro(self):
		outro = self.entrar()
		self.cadastrar_cnpj(self.eu, nome="Primeiro")
		self.cadastrar_cnpj(outro, nome="Segundo", rntrc="87654321")
		meu_veiculo = self.api(self.eu, "salvar_veiculo", **TRACAO).json["message"]["veiculos"][0]["name"]
		self.api(outro, "salvar_veiculo", **{**TRACAO, "placa": "XYZ9X99"})
		nome_do_primeiro = self.api(self.eu, "meu_cadastro").json["message"]["caminhoneiro"]["name"]

		# Pela API do cadastro: cada um só vê o próprio.
		visto = self.api(outro, "meu_cadastro").json["message"]
		self.assertEqual(visto["caminhoneiro"]["nome"], "Segundo")
		self.assertEqual([v["placa"] for v in visto["veiculos"]], ["XYZ9X99"])
		self.assertFalse(aparece(self.eu.cpf, str(visto)))
		# O veículo do outro responde como inexistente, para ler, mudar ou remover.
		for resposta in (
			self.api(outro, "remover_veiculo", nome=meu_veiculo),
			self.api(outro, "salvar_veiculo", nome=meu_veiculo, **{**TRACAO, "tara": 1}),
		):
			self.assertEqual(resposta.status_code, 404)
		# Pelo REST do Frappe, que não é a porta do app: fechado.
		for caminho in (f"Caminhoneiro/{nome_do_primeiro}", "Caminhoneiro", f"Veiculo/{meu_veiculo}", "Veiculo"):
			resposta = make_request(outro.cliente.get, (urljoin(get_url(), f"/api/resource/{caminho}"),), {})
			self.assertEqual(resposta.status_code, 403, caminho)
		# Nada do primeiro mudou.
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Veiculo", meu_veiculo, "tara"), 9000)
		self.assertEqual(frappe.db.get_value("Caminhoneiro", nome_do_primeiro, "nome"), "Primeiro")

	def test_quem_nao_entrou_nao_acessa_o_cadastro(self):
		anonimo = SimpleNamespace(cliente=get_test_client(), ip="203.0.113.7")
		self.assertEqual(self.api(anonimo, "meu_cadastro").status_code, 403)
		self.assertEqual(self.api(anonimo, "salvar_caminhoneiro", caminho="Certificado próprio").status_code, 403)

	def test_cada_mudanca_vira_evento_de_auditoria_sem_o_valor_dos_dados(self):
		self.cadastrar_cnpj()
		self.api(self.eu, "salvar_veiculo", **TRACAO)

		frappe.db.rollback()
		eventos = eventos_com(
			["Cadastro do caminhoneiro salvo", "Veículo salvo"], usuario=frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "usuario")
		)  # fmt: skip
		self.assertEqual({e.acao for e in eventos}, {"Cadastro do caminhoneiro salvo", "Veículo salvo"})
		for e in eventos:
			self.assertNotIn("12345678", e.mudanca)
			self.assertNotIn("99999", e.mudanca)
