"""Vários papéis na mesma conta e a mesma pessoa dos dois lados do Frete (#122), pelas ações do app e pela API de verdade.

MariaDB de verdade. João (`self.eu`) é o caminhoneiro com CNPJ de sempre, que ganha outros papéis; Lima (`self.empresa`) é a Empresa em
que ele entra, e `self.outra` é a Empresa em que ele não está.
"""

import base64
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import get_url

from rota.emissor import emissao, envio, notas as notas_da_pessoa
from rota.emissor.test_emissao import nota_completa
from rota.frete import atribuicao, avaliacao, cancelamento, carga, ciot, contratacao, entidade, localizacao, pagamento, periodo, recebedor, viagem
from rota.frete.test_externo import ComExterno
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_periodo import ComPeriodo
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_repasse import VALOR_FILHO
from rota.frete.test_reputacao import BOA, RUIM, ComReputacao
from rota.nucleo import avisos, cadastro as cadastro_do_nucleo, certificado, empresa, papel_ativo
from rota.nucleo.adaptadores import CONFIG
from rota.nucleo.test_aparelho import PIN
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.tests.certificados import gerar_a1

ACEITAR = "rota.frete.contratacao.aceitar"
OUTRO_GESTOR = "Outro Gestor precisa aprovar"


class ComPapeis(ComMotorista):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		self.configurar(varios_papeis_ligado=0)
		super().tearDown()

	def ligar(self, valor=1):
		"""A equipe liga ou desliga a chave no Desk."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		config = frappe.get_doc(CONFIG)
		config.varios_papeis_ligado = valor
		config.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def entra_na(self, gestor, ator=None, papel="Operador"):
		"""O Gestor convida quem já usa o app, e a pessoa aceita. Volta a chave do papel, que passa a ser o ativo."""
		ator = ator or self.eu
		self.como(gestor, empresa.convidar, ator.cpf, ator.email, papel)
		self.como(ator, empresa.aceitar, self.como(ator, empresa.convites)[0]["name"], self.codigo_do_convite(ator.email), ator.navegador.publica(), PIN)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return f"empresa:{gestor.empresa}"

	def empresa_do(self, ator):
		"""Quem já é Caminhoneiro cadastra a própria Empresa, com o A1 dela. Volta quem publica por ela."""
		pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, razao_social="EMPRESA DO JOAO LTDA", cpf=ator.cpf)).decode()
		self.como(ator, certificado.enviar, pfx, SENHA, ator.navegador.publica(), PIN, empresa_nova=1)
		self.como(
			ator, certificado.salvar_emitente,
			regime="1", inscricao_estadual="101234567", logradouro="Rua Fictícia", numero="10", bairro="Centro",
			codigo_municipio="5208707", municipio="Goiânia", uf="GO", cep="74000000",
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return self.como(ator, empresa.minha_empresa)

	def papeis(self, ator=None):
		return self.como(ator or self.eu, papel_ativo.meus)

	def trocar(self, papel, ator=None):
		"""`papel`: a chave, ou o começo dela."""
		ator = ator or self.eu
		chave = next(p["chave"] for p in self.papeis(ator)["papeis"] if p["chave"].startswith(papel))
		self.como(ator, papel_ativo.trocar, chave)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return chave

	def pedir(self, caminho, tela=None, **dados):
		"""O pedido do João por uma tela que está no papel `tela`: GET, ou POST com `dados`."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição lê por outra conexão
		ator = self.eu
		cabecalhos = {"X-Forwarded-For": ator.ip, **({papel_ativo.CABECALHO: tela} if tela else {})}
		url = urljoin(get_url(), caminho if caminho.startswith("/") else f"/api/method/{caminho}")
		resposta = make_request(ator.cliente.post if dados else ator.cliente.get, (url,), {"headers": cabecalhos, "json": dados or None})
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição gravou
		return resposta

	def do_usuario(self, ator=None):
		"""O que o Frappe usa para abrir cada registro: a User Permission e o papel."""
		usuario = (ator or self.eu).usuario
		return (
			set(frappe.get_all("User Permission", {"user": usuario}, ["allow", "for_value"], as_list=True)),
			set(frappe.get_all("Has Role", {"parent": usuario, "role": ["in", list(papel_ativo.ROLES.values())]}, pluck="role")),
		)

	def marcado(self, frete):
		return frappe.db.get_value("Frete", frete, "mesma_pessoa")

	def caminhoneiro(self, ator=None):
		return frappe.db.get_value("Caminhoneiro", {"cpf": (ator or self.eu).cpf})


class TestChaveDesligada(ComPapeis):
	def test_nasce_desligada_e_diz_por_que(self):
		campo = frappe.get_meta(CONFIG).get_field("varios_papeis_ligado")
		self.assertEqual(campo.default, "0")
		self.assertIn("varredura", campo.description)

	def test_uma_pessoa_um_papel_como_antes(self):
		# O convite sai com a regra, sem dizer ao Gestor de quem é o CPF; quem recusa é o aceite, à própria pessoa.
		self.como(self.empresa, empresa.convidar, self.eu.cpf, self.eu.email, "Operador")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertIn(empresa.OS_DOIS, frappe.get_last_doc("E-mail Simulado", {"destino": self.eu.email}).texto)
		(convite,) = self.como(self.eu, empresa.convites)
		with self.assertRaisesRegex(frappe.ValidationError, "^Você já tem cadastro de caminhoneiro"):
			self.como(self.eu, empresa.aceitar, convite["name"], self.codigo_do_convite(self.eu.email), self.eu.navegador.publica(), PIN)
		frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "Empresa"):
			self.como(self.empresa, cadastro_do_nucleo.salvar_caminhoneiro, caminho="Certificado próprio", nome="LIMA", celular="61999990000")
		frappe.db.rollback()
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, papel_ativo.trocar, f"caminhoneiro:{self.caminhoneiro()}")
		frappe.db.rollback()
		self.assertEqual(self.papeis(), {"ativo": None, "papeis": []})

	def test_a_tela_de_qualquer_versao_do_app_age_sem_dizer_o_papel(self):
		for papel in (None, "empresa:que-nao-existe"):
			resposta = self.pedir(ACEITAR, papel, carga=self.imediato(), valor=PISO)
			self.assertEqual(resposta.status_code, 200)
			self.assertNotIn(papel_ativo.CABECALHO, resposta.headers)
			self.como(self.eu, cancelamento.cancelar, resposta.json["message"]["name"], "Veículo indisponível")
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertIsNone(frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "papel_ativo"))

	def test_ligar_nao_muda_nada_para_quem_tem_um_papel_so(self):
		antes = self.do_usuario(), self.do_usuario(self.empresa)
		self.ligar()
		self.assertEqual((self.do_usuario(), self.do_usuario(self.empresa)), antes)
		self.assertEqual([p["papel"] for p in self.papeis()["papeis"]], ["Caminhoneiro"])
		resposta = self.pedir(ACEITAR, carga=self.imediato(), valor=PISO)  # um app de antes, sem o cabeçalho
		self.assertEqual(resposta.status_code, 200)
		self.assertEqual(resposta.headers[papel_ativo.CABECALHO], f"caminhoneiro:{self.caminhoneiro()}")

	def test_desligar_de_novo_volta_a_regra_de_antes(self):
		self.ligar()
		self.entra_na(self.empresa)
		self.ligar(0)
		# Como no Emissor com quem virou Empresa (01/01/2027): sem papéis para trocar, ele age pela Empresa.
		self.assertEqual(self.do_usuario(), ({("Empresa", self.empresa.empresa)}, {"Equipe da Empresa"}))


class TestTrocarDePapel(ComPapeis):
	def setUp(self):
		super().setUp()
		self.ligar()
		self.na_empresa = self.entra_na(self.empresa)
		self.no_volante = f"caminhoneiro:{self.caminhoneiro()}"

	def test_ganhar_um_papel_entra_nele_e_a_pessoa_troca_quando_quer(self):
		self.assertEqual(self.papeis()["ativo"], self.na_empresa)
		self.assertEqual([p["papel"] for p in self.papeis()["papeis"]], ["Caminhoneiro", "Operador"])
		self.assertEqual(self.do_usuario(), ({("Empresa", self.empresa.empresa)}, {"Equipe da Empresa"}))
		self.trocar("caminhoneiro")
		self.assertEqual(self.do_usuario(), ({("Caminhoneiro", self.caminhoneiro())}, {"Caminhoneiro"}))

	def test_a_tela_velha_nao_grava_no_outro_papel(self):
		nome = self.imediato()
		for papel in (self.no_volante, None):  # a aba que ficou no volante, e o app de antes do seletor
			resposta = self.pedir(ACEITAR, papel, carga=nome, valor=PISO)
			self.assertEqual(resposta.status_code, 409)
			self.assertIn("Agora você está como Operador", resposta.json["_server_messages"])
		self.assertEqual(self.situacao("Carga", nome), "Publicada")

		resposta = self.pedir("rota.nucleo.papel_ativo.trocar", self.na_empresa, papel=self.no_volante)
		self.assertEqual((resposta.status_code, resposta.headers[papel_ativo.CABECALHO]), (200, self.no_volante))
		self.assertEqual(self.pedir("rota.frete.carga.minhas", self.na_empresa).status_code, 409, "a tela da Empresa não lê a lista do outro papel")
		self.assertEqual(self.pedir("rota.frete.contratacao.meus").headers[papel_ativo.CABECALHO], self.no_volante, "a tela sem papel aprende o dela")
		self.assertEqual(self.pedir(ACEITAR, self.no_volante, carga=nome, valor=PISO).status_code, 200)

	def test_ninguem_entra_em_papel_que_nao_tem(self):
		for papel in (f"empresa:{self.eu.usuario}", f"caminhoneiro:{self.empresa.empresa}", "motorista", ""):
			with self.assertRaises(frappe.PermissionError):
				self.como(self.eu, papel_ativo.trocar, papel)
			frappe.db.rollback()

	def test_quem_sai_da_empresa_volta_ao_papel_que_sobrou(self):
		membro = frappe.db.get_value("Membro da Empresa", {"cpf": self.eu.cpf})
		self.como(self.empresa, empresa.remover, membro)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(self.papeis()["ativo"], self.no_volante)
		self.assertEqual(self.do_usuario(), ({("Caminhoneiro", self.caminhoneiro())}, {"Caminhoneiro"}))
		resposta = self.pedir("rota.frete.carga.minhas", self.na_empresa)
		self.assertEqual(resposta.status_code, 409)

	def test_o_emitente_vem_do_papel_e_ninguem_escolhe(self):
		meu, dela = (self.emitente(a).name for a in (self.eu, self.empresa))
		dados = nota_completa(veiculo=self.empresa.veiculo, motorista=self.empresa.motorista)
		da_empresa = self.como(self.eu, emissao.salvar, **dados, emitente=meu)["name"]
		self.assertEqual(frappe.db.get_value("Nota", da_empresa, ["emitente", "empresa", "caminhoneiro"]), (dela, self.empresa.empresa, None))
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):  # Operador sem o A1 dela não emite por ela
			self.emitir(da_empresa)
		frappe.db.rollback()

		self.trocar("caminhoneiro")
		minha = self.como(self.eu, emissao.salvar, **nota_completa(veiculo=self.eu.veiculo), emitente=dela)["name"]
		self.assertEqual(frappe.db.get_value("Nota", minha, ["emitente", "empresa", "caminhoneiro"]), (meu, None, self.caminhoneiro()))
		self.assertEqual([n["name"] for n in self.como(self.eu, notas_da_pessoa.listar)["notas"]], [minha])
		self.trocar("empresa")
		self.assertNotIn(minha, [n["name"] for n in self.como(self.eu, notas_da_pessoa.listar)["notas"]])

	def test_a_segunda_empresa_e_dele_e_cada_uma_ve_so_o_seu(self):
		dele = self.empresa_do(self.eu)
		self.assertEqual([p["papel"] for p in self.papeis()["papeis"]], ["Caminhoneiro", "Operador", "Gestor"])
		self.assertEqual(self.papeis()["ativo"], f"empresa:{dele}")
		minha = self.publicar(self.eu)["name"]
		da_lima = self.publicar()["name"]
		self.assertEqual([c["name"] for c in self.como(self.eu, carga.minhas)], [minha])
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, contratacao.candidatos, da_lima)
		self.trocar(self.na_empresa)
		self.assertEqual([c["name"] for c in self.como(self.eu, carga.minhas)], [da_lima])

	def test_o_cnpj_do_caminhoneiro_nao_vira_empresa(self):
		self.trocar("caminhoneiro")
		with self.assertRaisesRegex(frappe.ValidationError, "cadastro de caminhoneiro"):
			self.como(self.eu, empresa.criar)


class TestVazamentoEntrePapeis(ComPapeis):
	"""João leva um Frete de `self.outra` como Caminhoneiro e é Operador da Lima, que tem o Frete dela com outro TAC."""

	def setUp(self):
		super().setUp()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login é uma requisição de verdade
		self.outra = self.gestor()
		self.jose = self.outro_tac()
		self.ligar()
		self.meu = self.aceitar(self.publicar(self.outra, modalidade="Aceite imediato")["name"])["name"]
		self.registrar(self.meu, ator=self.outra)
		self.pedagio(self.meu, ator=self.outra)
		self.dela = self.aceitar(self.imediato(), self.jose)["name"]
		self.minha_viagem, self.viagem_dela = self.ver(self.meu), self.ver(self.dela, self.jose)
		self.na_empresa = self.entra_na(self.empresa)

	def metodos(self, frete, v):
		"""O que abre um Frete ou uma Viagem pelo nome, no Frete."""
		return [
			(viagem.abrir, frete), (ciot.abrir, frete), (cancelamento.abrir, frete), (localizacao.ver, v),
		]  # fmt: skip

	def test_cada_papel_so_abre_o_que_e_dele(self):
		casos = (("empresa", self.dela, self.viagem_dela, self.meu, self.minha_viagem), ("caminhoneiro", self.meu, self.minha_viagem, self.dela, self.viagem_dela))
		for papel, frete, v, alheio, v_alheia in casos:
			self.trocar(papel)
			with self.subTest(papel=papel):
				self.assertEqual([f["name"] for f in self.como(self.eu, contratacao.meus)["fretes"]], [frete])
				self.assertEqual(self.como(self.eu, viagem.abrir, frete)["viagem"]["name"], v["name"])
				for funcao, *dados in self.metodos(alheio, v_alheia["name"]):
					with self.assertRaises((frappe.PermissionError, frappe.DoesNotExistError), msg=funcao.__module__ + "." + funcao.__name__):
						self.como(self.eu, funcao, *dados)
					frappe.db.rollback()
				self.assertEqual(self.como(self.eu, contratacao.da_carga, frappe.db.get_value("Frete", alheio, "carga")), [])
				for doctype, nome, do_outro in (("Frete", frete, alheio), ("Viagem", v["name"], v_alheia["name"])):
					self.assertIn(self.pedir(f"/api/resource/{doctype}/{do_outro}").status_code, (403, 404))
					lista = self.pedir(f"/api/resource/{doctype}")
					self.assertNotIn(do_outro, [x["name"] for x in (lista.json.get("data") or [])])

	def test_o_dinheiro_e_as_listas_sao_do_papel(self):
		self.trocar("empresa")
		tela = self.como(self.eu, pagamento.meus)
		self.assertEqual({f["frete"] for f in [*tela.get("a_receber", []), *tela.get("a_pagar", [])]}, {self.dela})
		for funcao, *dados in ((avaliacao.minha,), (atribuicao.opcoes, self.minha_viagem["name"])):  # o Operador não avalia pela Empresa
			with self.assertRaises(frappe.PermissionError):
				self.como(self.eu, funcao, *dados)
			frappe.db.rollback()
		self.trocar("caminhoneiro")
		tela = self.como(self.eu, pagamento.meus)
		self.assertEqual({f["frete"] for f in [*tela.get("a_receber", []), *tela.get("a_pagar", [])]}, {self.meu})
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, carga.minhas)

	def test_a_foto_que_ele_mesmo_anexou_so_abre_no_papel_dela(self):
		self.trocar("caminhoneiro")
		self.enviar(self.minha_viagem)
		[registro] = self.registros(self.minha_viagem)
		metodo = f"/api/method/rota.frete.viagem.foto?registro={registro.name}"
		for url in (registro.foto, metodo):
			self.assertEqual(self.pedir(url).status_code, 200)
		self.trocar("empresa")
		for url in (registro.foto, metodo, f"/api/resource/Registro da Parada/{registro.name}"):
			self.assertIn(self.pedir(url).status_code, (403, 404), url)

	def test_o_aviso_aparece_so_no_papel_que_ele_diz_respeito(self):
		textos = lambda: " ".join(a["texto"] for a in self.como(self.eu, avisos.meus)["avisos"])  # noqa: E731
		self.trocar("caminhoneiro")
		self.como(self.outra, cancelamento.cancelar, self.meu, "Carga cancelada")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.trocar("empresa")
		self.assertNotIn("cancel", textos())
		por_ler = {p["chave"]: p["nao_lidos"] for p in self.papeis()["papeis"]}
		self.assertGreater(por_ler[f"caminhoneiro:{self.caminhoneiro()}"], 0, "o seletor conta que há aviso no outro papel")
		self.trocar("caminhoneiro")
		self.assertIn("cancel", textos())

	def test_o_tempo_real_so_chega_no_papel_da_nota(self):
		self.trocar("caminhoneiro")
		nota = self.como(self.eu, emissao.salvar, **nota_completa(veiculo=self.eu.veiculo))["name"]
		for papel, chega in (("caminhoneiro", True), ("empresa", False)):
			self.trocar(papel)
			with patch.object(frappe, "publish_realtime") as publicar:
				envio.mudar_situacao(frappe.get_doc("Nota", nota), "Rascunho")
				self.assertEqual(self.eu.usuario in [c.kwargs.get("user") for c in publicar.call_args_list if c.args[:1] == ("nota",)], chega)


class TestPosicao(ComPapeis):
	def test_a_posicao_sai_em_qualquer_papel_e_so_aparece_no_dela(self):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login é uma requisição de verdade
		self.outra = self.gestor()
		self.ligar()
		self.como(self.eu, localizacao.escolher, True, localizacao.TEXTO)
		v = self.carregar(self.iniciar())
		self.entra_na(self.outra)
		self.assertEqual(self.pedir("rota.frete.localizacao.tela").status_code, 403)
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, localizacao.ver, v["name"])
		frappe.db.rollback()
		# O celular manda em segundo plano, sem saber que a pessoa trocou de papel: a posição é da mesma pessoa e da mesma Viagem.
		resposta = self.pedir("rota.frete.localizacao.enviar", f"caminhoneiro:{self.caminhoneiro()}", viagem=v["name"], pontos=[], envio={"parede": 1, "monotonico": 1, "boot": "x"})
		self.assertNotEqual(resposta.status_code, 409)


class TestMotoristaEEntidade(ComPapeis):
	def test_quem_dirige_para_um_e_trabalha_em_outro_ve_um_de_cada_vez(self):
		self.ligar()
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		v = self.assumir(self.fechado(veiculo=self.eu.segundo), ator)
		self.entra_na(self.empresa, ator)
		self.assertEqual([p["papel"] for p in self.papeis(ator)["papeis"]], ["Operador", "Motorista"])
		self.assertEqual(self.como(ator, atribuicao.minhas).get("viagens", []), [])
		self.trocar("motorista", ator)
		self.assertEqual(self.do_usuario(ator), (set(), set()), "o Motorista não tem dono: nada pela API genérica")
		self.assertEqual(self.ver(v["frete"], ator)["name"], v["name"])
		with self.assertRaises(frappe.PermissionError):
			self.como(ator, carga.minhas)

	def test_o_motivo_de_nao_poder_ir_so_aparece_no_papel_de_motorista(self):
		self.ligar()
		gestor, ator = self.transportadora(1), self.logado()
		self.motorista(gestor, ator, empregado=1)
		v = self.fechado(gestor, veiculo=gestor.veiculo)
		self.atribuir(v, ator, gestor)
		self.como(ator, atribuicao.responder, v["name"], 0, "Saúde")
		self.assertEqual([r["motivo"] for r in self.como(ator, atribuicao.minhas)["recusas"]], ["Saúde"])
		self.entra_na(self.empresa, ator)
		self.assertEqual(self.como(ator, atribuicao.minhas)["recusas"], [])

	def test_quem_recebe_pela_empresa_so_e_aprovado_no_papel_dela(self):
		self.ligar()
		self.entra_na(self.empresa, papel="Gestor")
		cnpj, razao = frappe.db.get_value("Empresa", self.empresa.empresa, ["cnpj", "razao_social"])
		pedido = frappe.get_doc({
			"doctype": recebedor.DOCTYPE, "documento": cnpj, "razao_social": razao, "nome": "ANA DO PORTAO", "situacao": "Pendente",
			"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.outro_tac().cpf}),
		}).insert(ignore_permissions=True).name  # fmt: skip
		self.assertEqual([r["recebedor"] for r in self.como(self.eu, recebedor.minhas)["equipe"]], [pedido])
		self.trocar("caminhoneiro")
		self.assertEqual(self.como(self.eu, recebedor.minhas)["equipe"], [])
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, recebedor.aprovar, pedido)
		self.trocar("empresa")
		self.assertTrue(self.como(self.eu, recebedor.aprovar, pedido))

	def test_o_admin_da_entidade_so_ve_a_entidade_no_papel_dela(self):
		self.addCleanup(frappe.db.delete, "Admin da Entidade", {"cpf": self.eu.cpf})
		self.ligar()
		frappe.get_doc({"doctype": "Admin da Entidade", "entidade": self.entidade, "cpf": self.eu.cpf, "email": self.eu.email}).insert()
		[convite] = self.como(self.eu, entidade.minhas)["convites"]
		self.como(self.eu, entidade.aceitar, convite["name"])
		self.assertIn("Entidade", [p["papel"] for p in self.papeis()["papeis"]])
		self.assertTrue(self.papeis()["ativo"].startswith("entidade:"))
		self.assertTrue(self.como(self.eu, entidade.painel, self.entidade))
		self.assertEqual(self.do_usuario(), (set(), set()))
		self.trocar("caminhoneiro")
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, entidade.painel, self.entidade)


class ComMesmaPessoa(ComReputacao, ComPeriodo, ComPapeis):
	"""João é Caminhoneiro e Gestor da Lima, que tem outro Gestor (`self.empresa`)."""

	def setUp(self):
		super().setUp()
		self.ligar()
		self.entra_na(self.empresa, papel="Gestor")
		self.trocar("caminhoneiro")

	def recusado(self, *args, **dados):
		with self.assertRaisesRegex(frappe.ValidationError, OUTRO_GESTOR):
			self.como(*args, **dados)
		frappe.db.rollback()

	def candidato(self, nome):
		return frappe.db.get_value("Candidatura", {"carga": nome, "situacao": "Enviada"})


class TestQuemAprova(ComMesmaPessoa):
	def test_o_aceite_imediato_espera_o_outro_gestor(self):
		nome = self.imediato()
		self.assertIn("Outro Gestor dela precisa aprovar", self.como(self.eu, contratacao.condicoes, nome)["mesma_pessoa"])
		self.assertTrue(self.aceitar(nome)["aprovacao"])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertFalse(frappe.db.exists("Frete", {"carga": nome}))
		self.trocar("empresa")
		self.recusado(self.eu, contratacao.escolher, self.candidato(nome))
		[c] = self.como(self.empresa, contratacao.candidatos, nome)
		self.assertTrue(c["mesma_pessoa"], "quem aprova sabe o que está aprovando")
		frete = self.como(self.empresa, contratacao.escolher, c["name"])
		self.assertTrue(frete["mesma_pessoa"])
		self.assertTrue(self.marcado(frete["name"]))

	def test_a_candidatura(self):
		nome = self.publicar()["name"]
		self.como(self.eu, contratacao.candidatar, nome, valor=PISO)
		self.trocar("empresa")
		self.recusado(self.eu, contratacao.escolher, self.candidato(nome))
		self.assertTrue(self.como(self.empresa, contratacao.escolher, self.candidato(nome))["mesma_pessoa"])

	def test_o_convite(self):
		nome = self.publicar(modalidade="Convite")["name"]
		self.trocar("empresa")
		self.recusado(self.eu, contratacao.convidar, nome, self.eu.cpf)
		frete = self.como(self.empresa, contratacao.convidar, nome, self.eu.cpf)["name"]
		self.trocar("caminhoneiro")
		self.assertTrue(self.como(self.eu, contratacao.responder, frete, 1, valor=PISO)["mesma_pessoa"])

	def test_o_contrato_por_periodo(self):
		self.trocar("empresa")
		self.recusado(self.eu, periodo.propor, documento=self.eu.cpf, inicio="2027-01-01", fim="2027-01-20", eixos=3, veiculo_exigido="Truck 3 eixos", preco_por="Km", valor_km=6, forma_de_pagamento="PIX", prazo_dias_uteis=5)
		proposta = self.propor()["name"]  # o outro Gestor
		self.trocar("caminhoneiro")
		x = self.como(self.eu, periodo.aceitar, proposta)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.trocar("empresa")
		saida = self.no_contrato(x, self.eu, paradas=self.curta())  # o contrato já foi aprovado pelo outro Gestor
		self.assertTrue(self.marcado(saida["frete"]))

	def test_o_repasse(self):
		pai = self.do_pai()
		self.entra_na(self.dona, papel="Gestor")
		self.trocar("caminhoneiro")
		filha = self.repassar(pai)["name"]
		self.assertTrue(self.aceitar(filha, valor=VALOR_FILHO)["aprovacao"])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		filho = self.como(self.dona, contratacao.escolher, self.candidato(filha))["name"]
		self.assertTrue(self.marcado(filho))
		self.assertFalse(self.marcado(pai), "do Embarcador para a Transportadora ninguém está dos dois lados")

	def test_duas_empresas_com_alguem_em_comum(self):
		self.entra_na(self.dona, papel="Operador")
		nome = self.imediato()
		self.assertTrue(self.aceitar(nome, self.dona, veiculo=self.dona.veiculo)["aprovacao"])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertTrue(self.como(self.empresa, contratacao.escolher, self.candidato(nome))["mesma_pessoa"])

	def test_o_certificado_da_empresa_nao_tira_o_do_caminhoneiro(self):
		"""São dois papéis, e não uma troca de CNPJ: cada um segue emitindo com o certificado dele."""
		meu = self.emitente(self.eu)
		nova = self.empresa_do(self.eu)
		self.assertEqual(frappe.db.get_value("Certificado", meu.certificado, "situacao"), "Ativo")
		da_empresa = frappe.db.get_value("Empresa", nova, "emitente")
		dela = frappe.db.get_value("Certificado", frappe.db.get_value("Emitente", da_empresa, "certificado"), ["name", "cnpj"], as_dict=True)
		renovado = base64.b64encode(gerar_a1(dela.cnpj, SENHA, razao_social="EMPRESA DO JOAO LTDA", cpf=self.eu.cpf)).decode()
		resposta = self.como(self.eu, certificado.enviar, renovado, SENHA, self.eu.navegador.publica(), PIN)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual([frappe.db.get_value("Certificado", c, "situacao") for c in (meu.certificado, dela.name)], ["Ativo", "Substituído"])
		self.assertIsNone(resposta["aviso"])
		self.trocar("caminhoneiro")
		self.assertIsNone(self.como(self.eu, certificado.meu_certificado)["aviso"])

	def test_sem_outro_gestor_ele_fecha_sozinho_e_o_frete_fica_marcado(self):
		self.empresa_do(self.eu)
		nome = self.publicar(self.eu, modalidade="Aceite imediato")["name"]
		self.trocar("caminhoneiro")
		frete = self.aceitar(nome)
		self.assertEqual((frete["situacao"], frete["mesma_pessoa"]), ("Contratado", 1))

	def test_duas_contas_da_mesma_pessoa_pelo_cpf(self):
		"""A conta que está na equipe é outra, mas o CPF do Membro é o do Caminhoneiro."""
		self.jose = self.outro_tac()
		membro = self.convidado(self.outra, "Gestor").membro
		frappe.db.set_value("Membro da Empresa", membro, "cpf", self.jose.cpf)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertTrue(self.aceitar(self.da_outra(), self.jose)["aprovacao"])

	def test_quem_nao_tem_ninguem_em_comum_fecha_como_sempre(self):
		frete = self.aceitar(self.da_outra())
		self.assertEqual((frete["situacao"], frete["mesma_pessoa"]), ("Contratado", 0))

	def test_com_a_chave_desligada_nada_disso_acontece(self):
		self.ligar(0)
		with self.assertRaisesRegex(frappe.ValidationError, "da sua própria Empresa"):  # sem papéis para trocar, ele é a Empresa
			self.aceitar(self.imediato())
		frete = self.aceitar(self.imediato(), self.outro_tac())
		self.assertEqual((frete["situacao"], frete["mesma_pessoa"]), ("Contratado", 0))


class TestSemReputacao(ComMesmaPessoa):
	def concluido_dos_dois_lados(self):
		nome = self.publicar()["name"]
		self.como(self.eu, contratacao.candidatar, nome, valor=PISO)
		frete = self.como(self.empresa, contratacao.escolher, self.candidato(nome))["name"]
		self.registrar(frete)
		self.pedagio(frete)
		v = self.ate_o_fim(self.ver(frete))
		self.marcar(v)
		return v

	def test_mesma_pessoa_dos_dois_lados_nao_gera_avaliacao(self):
		v = self.concluido_dos_dois_lados()
		self.assertEqual(self.situacao("Frete", v["frete"]), "Concluído")
		for ator, notas in ((self.eu, BOA), (self.empresa, RUIM)):
			tela = self.minha(ator)
			self.assertEqual((tela["a_avaliar"], tela["reputacoes"][0]["concluidos"]), ([], 0))
			with self.assertRaisesRegex(frappe.ValidationError, "a mesma pessoa está dos dois lados"):
				self.avaliar(v, notas, ator)
			frappe.db.rollback()
		with patch.object(pagamento, "MINIMO_DO_HISTORICO", 1):
			self.assertFalse(self.como(self.eu, pagamento.historico, self.imediato())["suficiente"], "nem o pagamento em dia conta")

	def test_quem_entra_na_empresa_depois_de_fechar_tambem_nao_avalia(self):
		self.como(self.empresa, empresa.remover, frappe.db.get_value("Membro da Empresa", {"cpf": self.eu.cpf}))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		v = self.entregue()
		self.marcar(v)
		self.assertFalse(self.marcado(v["frete"]))
		self.assertEqual(len(self.minha()["a_avaliar"]), 1)
		self.entra_na(self.empresa)
		self.trocar("caminhoneiro")
		self.assertEqual(self.minha()["a_avaliar"], [])

	def test_o_cancelamento_com_culpa_nao_conta(self):
		nome = self.publicar()["name"]
		self.como(self.eu, contratacao.candidatar, nome, valor=PISO)
		frete = self.como(self.empresa, contratacao.escolher, self.candidato(nome))["name"]
		self.como(self.eu, cancelamento.cancelar, frete, "Veículo indisponível")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(self.culpas_de(self.eu, horas=72), 0)


class TestNoExterno(ComPapeis, ComExterno):
	def test_fica_a_marca_se_quem_contratou_e_a_empresa_em_que_ele_esta(self):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login é uma requisição de verdade
		outra = self.gestor()
		self.ligar()
		self.entra_na(self.empresa)
		self.trocar("caminhoneiro")
		for ator, marca in ((self.empresa, 1), (outra, 0)):
			frete = self.externo(documento=frappe.db.get_value("Empresa", ator.empresa, "cnpj"))["frete"]["name"]
			self.assertEqual(self.marcado(frete), marca)
			self.cancelar(frete)
