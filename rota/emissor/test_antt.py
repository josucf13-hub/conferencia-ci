"""O RNTRC e o CIOT digitado conferidos na ANTT: avisa com o que ela respondeu, não impede e guarda tudo na Nota."""

import json
from unittest.mock import patch

import frappe

from rota.emissor import antt, ciot, desk, emissao, modelos_de_email
from rota.emissor.test_emissao import Emissao, nota_completa
from rota.emissor.test_empresa import ComEmpresa
from rota.nucleo import adaptadores, cadastro, certificado


def responder(resposta):
	adaptadores.escolher_resposta("conferencia_antt", resposta)
	frappe.db.commit()  # nosemgrep


class TestConferenciaNaANTT(Emissao):
	def setUp(self):
		super().setUp()
		self.addCleanup(responder, "Confirmar")

	def conferir(self, nota, ator=None):
		self.pela_fila(ator or self.eu, antt.conferir_nota, nota)
		quadro = self.como(ator or self.eu, emissao.ler, nota)["antt"]
		return {i["campo"]: (i["situacao"], i["texto"]) for i in quadro["itens"]}, quadro["multa"]

	# --- o cadastro ---

	def test_quantidade_errada_de_numeros_nao_passa_e_nao_chega_na_antt(self):
		for errado in ("1234567", "1234567890", ""):
			with self.subTest(errado), self.assertRaisesRegex(frappe.ValidationError, "8 ou 9 números"):
				self.como(self.eu, antt.conferir_rntrc, errado)
		self.enfileirar.assert_not_called()

	def test_o_rntrc_que_a_antt_confirma_dispensa_a_pergunta_do_cnpj(self):
		meu = self.como(self.eu, cadastro.meu_cadastro)["caminhoneiro"]
		with patch.object(antt.Simulado, "situacao", autospec=True, side_effect=antt.Simulado.situacao) as perguntou:
			achado = self.pela_fila(self.eu, antt.conferir_rntrc, meu["rntrc"])
		mensagem = perguntou.call_args.args[1]
		self.assertEqual(mensagem["RNTRCTransportador"], meu["rntrc"].zfill(9))
		self.assertEqual(mensagem["CpfCnpjTransportador"], self.emitente().cnpj)
		self.assertEqual(achado["situacao"], antt.CONFIRMADO)
		self.assertRegex(achado["protocolo"], r"^\d{16}$")
		self.assertRegex(self.emitente().rntrc_na_antt, r"^Confirmado, em .+ A ANTT confirmou: .+ Protocolo \d{16}\.$")
		self.assertTrue(self.como(self.eu, cadastro.meu_cadastro)["rntrc_conferido"])
		self.como(self.eu, cadastro.salvar_caminhoneiro, rntrc="11223344")  # outro número: a resposta antiga não vale
		self.assertIsNone(self.como(self.eu, cadastro.meu_cadastro)["rntrc_conferido"])

	def test_cada_resposta_vira_a_situacao_certa(self):
		casos = (
			("RNTRC inativo", antt.PROBLEMA, "não está ativo"), ("RNTRC não bate", antt.PROBLEMA, "não é do CNPJ"),
			("Certificado recusado", antt.SEM_CONFERIR, "no seu CPF"), ("CNPJ fora do RNTRC", antt.PROBLEMA, "não está no RNTRC"), ("Sem resposta", antt.SEM_CONFERIR, "não respondeu"),
		)  # fmt: skip
		for resposta, situacao, texto in casos:
			responder(resposta)
			with self.subTest(resposta):
				achado = self.pela_fila(self.eu, antt.conferir_rntrc, "12345678")
				self.assertEqual(achado["situacao"], situacao)
				self.assertIn(texto, achado["texto"])
				self.assertIsNot(self.como(self.eu, cadastro.meu_cadastro)["rntrc_conferido"], True)

	def no_endereco(self, producao):
		def por(valor):
			frappe.db.set_single_value(adaptadores.CONFIG, "ciot_antt_url_producao", valor)
			frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como o Salvar do Desk

		self.addCleanup(por, frappe.db.get_single_value(adaptadores.CONFIG, "ciot_antt_url_producao"))
		por(producao)

	def da_antt(self, status, corpo, perguntar):
		"""O adaptador de verdade com a conexão trocada: devolve o que `perguntar` achou e o endereço que ele chamou."""
		self.no_endereco("https://appservices.antt.gov.br/pefServices/api/{servico}")
		with (
			patch.object(certificado, "ambiente_do", return_value="Homologação"), patch.object(ciot.ANTT, "_tls", return_value=None),
			patch.object(ciot.http.client, "HTTPSConnection") as conexao, patch.object(frappe, "log_error") as erros,
		):  # fmt: skip
			conexao.return_value.getresponse.return_value.configure_mock(status=status, **{"read.return_value": json.dumps(corpo).encode()})
			return perguntar(), conexao.call_args.args[0], erros

	def test_a_recusa_literal_da_antt_diz_que_o_cnpj_nao_esta_no_rntrc(self):
		# Lida da ANTT de produção em 01/01/2027, 14h31, com o A1 de um CNPJ sem RNTRC (hora, caminho e id trocados).
		corpo = {
			"error": "USUARIO_NAO_AUTORIZADO",
			"message": "Rejeição: O CPF/CNPJ do certificado digital não corresponde a nenhum transportador cadastrado no RNTRC",
			"timestamp": "2027-01-01T14:31:00", "correlationId": "id-da-antt", "path": "/",
		}  # fmt: skip
		emitente = self.emitente()
		achado, endereco, erros = self.da_antt(401, corpo, lambda: antt.perguntar_rntrc(emitente.name, "12345678"))
		self.assertEqual(endereco, "appservices.antt.gov.br")  # consulta é sempre na produção deles
		self.assertEqual((achado["situacao"], achado["texto"], achado["protocolo"]), (antt.PROBLEMA, antt.FORA_DO_RNTRC, "id-da-antt"))
		erros.assert_not_called()
		achado, _endereco, _erros = self.da_antt(401, corpo, lambda: antt._ciot(emitente, "123456789012"))
		self.assertEqual((achado["situacao"], achado["texto"]), (antt.SEM_CONFERIR, antt.FORA_DO_RNTRC))

	def test_consulta_que_sai_sem_o_certificado_e_defeito_nosso_e_vai_para_o_log(self):
		achado, _endereco, erros = self.da_antt(
			401, {"error": "CERTIFICADO_NAO_FORNECIDO", "message": "x"}, lambda: antt.perguntar_rntrc(self.emitente().name, "12345678")
		)
		self.assertEqual((achado["situacao"], achado["texto"]), (antt.SEM_CONFERIR, antt.SEM_RESPOSTA))
		self.assertIn("CERTIFICADO_NAO_FORNECIDO", erros.call_args.args[1])

	def test_certificado_de_verdade_sem_o_endereco_da_antt_nunca_e_confirmado_pelo_simulador(self):
		self.no_endereco(None)
		with (
			patch.object(certificado, "ambiente_do", return_value="Homologação"), patch.object(ciot.http.client, "HTTPSConnection") as conexao,
		):  # fmt: skip
			achado = antt.perguntar_rntrc(self.emitente().name, "12345678")
		conexao.assert_not_called()
		self.assertEqual((achado["situacao"], achado["protocolo"]), (antt.SEM_CONFERIR, None))

	# --- a Nota ---

	def test_antes_de_emitir_os_dois_sao_perguntados_de_novo_e_a_resposta_pode_mudar(self):
		nota = self.nova_nota()
		self.assertEqual({s for s, _t in self.conferir(nota)[0].values()}, {antt.CONFIRMADO})
		with patch.object(antt, "VALE_POR", antt.timedelta(0)):
			responder("RNTRC inativo")
			itens, multa = self.conferir(nota)
			self.assertEqual((itens["rntrc"][0], itens["ciot"][0]), (antt.PROBLEMA, antt.CONFIRMADO))
			self.assertIn("art. 21", multa)
			responder("CIOT não encontrado")
			itens, multa = self.conferir(nota)
			self.assertEqual((itens["rntrc"][0], itens["ciot"][0]), (antt.CONFIRMADO, antt.PROBLEMA))
			self.assertIn("168 horas", itens["ciot"][1])
			responder("CIOT de outro")
			self.assertIn("não é do CNPJ", self.conferir(nota)[0]["ciot"][1])

	def test_trocar_o_ciot_apaga_a_resposta_do_numero_antigo(self):
		nota = self.nova_nota()
		responder("CIOT não encontrado")
		self.assertTrue(self.conferir(nota)[1])
		dados = self.como(self.eu, emissao.salvar, nota=nota, ciot="999988887777")
		self.assertEqual([i["situacao"] for i in dados["antt"]["itens"] if i["campo"] == "ciot"], [antt.SEM_CONFERIR])
		self.assertIsNone(dados["antt"]["multa"])

	def test_o_aviso_nao_impede_e_a_nota_guarda_a_resposta_e_quem_seguiu(self):
		nota = self.nova_nota()
		responder("CIOT não encontrado")
		self.conferir(nota)
		doc = self.emitir_e_processar(nota)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		guardado = json.loads(doc.antt_conferencia)
		self.assertEqual((guardado["ciot"]["codigo"], guardado["seguiu"]), ("220", self.eu.usuario))
		self.assertTrue(guardado["rntrc"]["protocolo"] and guardado["seguiu_em"])
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "Nota emitida com aviso da ANTT", "referencia_nome": nota}))
		self.assertNotIn("antt_conferencia", self.como(self.eu, emissao.ler, nota))
		frappe.set_user("Administrator")
		rntrc, do_ciot, seguiu = desk.resumo(nota)["antt"]  # a equipe lê em texto: o JSON não aparece no formulário
		self.assertIn(f"Protocolo {guardado['rntrc']['protocolo']}.", rntrc["motivo"])
		self.assertEqual(do_ciot["titulo"], f"CIOT {guardado['ciot']['numero']}")
		self.assertRegex(do_ciot["motivo"], r"^Problema, em \d\d/\d\d/\d{4} \d\d:\d\d\. A ANTT não achou o CIOT")
		self.assertTrue(do_ciot["motivo"].endswith(" Código 220."), do_ciot["motivo"])  # a recusa vem sem protocolo
		self.assertIn("emitiu mesmo com o aviso", seguiu["titulo"])

	def test_antt_fora_do_ar_nao_para_a_emissao_nem_registra_que_a_pessoa_seguiu(self):
		nota = self.nova_nota()
		with patch.object(antt.Simulado, "situacao", side_effect=antt.SemResposta("ANTT")), patch.object(
			antt.Simulado, "conferir", side_effect=antt.SemResposta("ANTT")
		):
			itens, multa = self.conferir(nota)
		self.assertEqual(({s for s, _t in itens.values()}, multa), ({antt.SEM_CONFERIR}, None))
		doc = self.emitir_e_processar(nota)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.assertNotIn("seguiu", json.loads(doc.antt_conferencia))


class TestConferenciaDaEmpresa(ComEmpresa):
	def test_na_empresa_vale_o_rntrc_e_o_a1_dela_e_os_gestores_recebem_o_aviso(self):
		gestor = self.gestor()
		nota = self.como(gestor, emissao.salvar, **nota_completa(veiculo=gestor.veiculo, motorista=gestor.motorista))["name"]
		with patch.object(antt.Simulado, "situacao", return_value=ciot.Resposta("207", "Não bate")) as perguntou:
			self.pela_fila(gestor, antt.conferir_nota, nota)
		mensagem, emitente = perguntou.call_args.args
		self.assertEqual(mensagem["RNTRCTransportador"], "087654321")
		self.assertEqual(emitente, frappe.db.get_value("Empresa", gestor.empresa, "emitente"))
		doc = frappe.get_doc("Nota", nota)
		antt.seguiu(doc, None)
		pedido = next(c for c in self.enfileirar.call_args_list if c.args[0] is antt.avisar_gestores)
		with patch.object(antt.correio, "enviar") as enviar:
			antt.avisar_gestores(nota, pedido.kwargs["textos"])
		self.assertEqual(enviar.call_args.args[:2], (gestor.email, modelos_de_email.AVISO_DA_ANTT))
		self.assertIn("não é do CNPJ", enviar.call_args.args[2]["avisos"][0])
