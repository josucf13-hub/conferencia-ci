"""Plano pago pelo Asaas (#90) visto pela Nota e pela pessoa logada, no Simulado: o Asaas é o falso do
adaptador (o mesmo do ambiente Simulado) e o webhook chega por HTTP, como o Asaas manda.
Preços só fictícios (11,11 e 33,33).
"""

import base64
import json
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import add_days, add_months, get_test_client, get_url, getdate, now_datetime

from rota.emissor import emissao, prontidao, test_eventos, test_nfse
from rota.emissor.test_emissao import pango
from rota.emissor.test_empresa import ComEmpresa, placa
from rota.nucleo import adaptadores, cadastro, certificado, chamado, conta, empresa, plano, test_asaas
from rota.nucleo.plano import asaas
from rota.nucleo.test_aparelho import PIN
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.tests.certificados import CONFIG, gerar_a1

TOKEN = "token-ficticio-do-webhook"
POR_VEICULO, FIXO = 11.11, 33.33
NFSE = {"nfse_servico_codigo": "01.07", "nfse_servico_nome": "Licenciamento de software", "nfse_impostos": '{"iss": 2}'}


class TestPlano(ComEmpresa):
	def setUp(self):
		super().setUp()
		# O seed de outro teste pode ter mudado o formato de data do site: sem isto, o processo segue com o antigo.
		frappe.local.user_date_format = None
		self.entidades = []

	pedir = test_eventos.TestEventos.pedir  # a ação da Nota como o app faz, assinada pelo aparelho (#60)

	def tearDown(self):
		frappe.db.rollback()
		config = frappe.get_doc(CONFIG)
		config.update(
			{
				"cobranca_ativa": 0, "plano_preco_veiculo": None, "plano_preco_fixo": None,
				"plano_desconto_anual": None, "plano_alerta_notas": None, "alertas_destino": None,
				"nfse_servico_codigo": None, "nfse_servico_nome": None, "nfse_impostos": None,
			}
		)  # fmt: skip
		config.save()
		frappe.db.delete("__Auth", {"doctype": CONFIG, "fieldname": "asaas_token_webhook"})
		frappe.db.delete("Evento Asaas", {"evento_id": ["like", "evt_teste_%"]})
		frappe.db.delete("E-mail Simulado", {"destino": "alertas-ficticios@exemplo.com"})
		frappe.db.delete("Entidade", {"name": ["in", self.entidades]})
		frappe.db.commit()  # nosemgrep
		super().tearDown()

	# --- apoio ---

	def ligar_cobranca(self, **mais):
		config = frappe.get_doc(CONFIG)
		config.update(
			{"cobranca_ativa": 1, "plano_preco_veiculo": POR_VEICULO, "plano_preco_fixo": FIXO, **mais}
		)
		config.save()
		frappe.db.commit()  # nosemgrep

	def assinatura(self, ator=None):
		return frappe.get_doc("Assinatura", {"emitente": self.emitente(ator).name})

	def assinar(self, ator=None, ciclo="Mensal"):
		plano_ = self.como(ator or self.eu, plano.assinar, ciclo)
		frappe.db.commit()  # nosemgrep
		return plano_

	def webhook(self, evento, token=TOKEN):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição roda em outra conexão
		cabecalhos = {"Content-Type": "application/json"}
		if token is not None:
			cabecalhos["asaas-access-token"] = token
		url = urljoin(get_url(), "/api/method/rota.nucleo.plano.webhook")
		resposta = make_request(get_test_client().post, (url,), {"data": json.dumps(evento), "headers": cabecalhos})
		frappe.db.rollback()  # nova leitura
		return resposta

	def com_token(self):
		config = frappe.get_doc(CONFIG)
		config.asaas_token_webhook = TOKEN
		config.save()
		frappe.db.commit()  # nosemgrep

	def pagamento(self, evento, status, vencimento, ator=None, id_=None, forma="UNDEFINED", cobranca=None):
		a = self.assinatura(ator)
		return {
			"id": id_ or f"evt_teste_{frappe.generate_hash(length=10)}",
			"event": evento,
			"payment": {
				"object": "payment", "id": cobranca or a.cobrancas[0].cobranca, "subscription": a.asaas_assinatura,
				"status": status, "dueDate": str(vencimento), "value": a.cobrancas[0].valor,
				"invoiceUrl": "https://exemplo.com/fatura", "billingType": forma, "deleted": False,
			},
		}  # fmt: skip

	def com_asaas_local(self, respostas):
		"""Troca o Simulado pelo adaptador real (o da Homologação e da Produção) falando com o Asaas falso
		local de rota/nucleo/test_asaas.py, que responde `respostas` além das dele."""
		for caminho, resposta in respostas.items():
			antes = test_asaas.RESPOSTAS.get(caminho)
			test_asaas.RESPOSTAS[caminho] = resposta
			if antes is None:
				self.addCleanup(test_asaas.RESPOSTAS.pop, caminho)
			else:
				self.addCleanup(test_asaas.RESPOSTAS.__setitem__, caminho, antes)
		troca = patch.object(plano.asaas, "adaptador", return_value=test_asaas.asaas_local())
		troca.start()
		self.addCleanup(troca.stop)
		return test_asaas.AsaasDeTeste

	def asaas_para_cancelar(self):
		"""O Asaas falso aceita remover a assinatura e devolver cada cobrança, como na documentação."""
		a = self.assinatura()
		respostas = {("DELETE", f"/v3/subscriptions/{a.asaas_assinatura}"): {"deleted": True, "id": a.asaas_assinatura}}
		for c in a.cobrancas:
			respostas[("POST", f"/v3/payments/{c.cobranca}/refund")] = {"id": c.cobranca, "status": "REFUND_REQUESTED"}
			respostas[("POST", f"/v3/payments/{c.cobranca}/bankSlip/refund")] = {
				"requestUrl": f"https://sandbox.asaas.com/solicitar-estorno/{c.cobranca}"
			}
		return self.com_asaas_local(respostas)

	def acabar_o_teste(self):
		self.assinatura().db_set("teste_ate", add_days(getdate(), -1))
		frappe.db.commit()  # nosemgrep

	def nova_entidade(self, **campos):
		nome = f"Entidade de teste {frappe.generate_hash(length=6)}"
		frappe.get_doc({"doctype": "Entidade", "nome": nome, "convite": frappe.generate_hash(length=12), **campos}).insert()
		self.entidades.append(nome)
		return nome

	def tac_cpf(self):
		ator = self.logado()
		pessoa = frappe.db.get_value("Pessoa", {"cpf": ator.cpf})
		frappe.get_doc(
			{"doctype": "Caminhoneiro", "pessoa": pessoa, "cpf": ator.cpf, "nome": "ZE DO PAA", "caminho": "CNTA"}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep
		return ator

	# --- teste grátis ---

	def test_posso_emitir_diz_que_falta_o_plano_so_com_a_cobranca_ligada(self):
		self.acabar_o_teste()
		self.assertNotIn("plano", self.como(self.eu, prontidao.posso_emitir)["falta"])
		self.ligar_cobranca()
		self.acabar_o_teste()  # ligar a cobrança recomeça o teste grátis
		self.assertIn("plano", self.como(self.eu, prontidao.posso_emitir)["falta"])

	def test_o_teste_de_15_dias_comeca_na_ativacao_do_primeiro_certificado_e_e_um_so_por_cnpj(self):
		meu = self.como(self.eu, plano.meu_plano)
		self.assertEqual(meu["situacao"], "Em teste")
		self.assertEqual(getdate(meu["teste_ate"]), add_days(getdate(), 14))
		self.assertEqual((meu["teste_dias"], meu["emite_ate"]), (15, None))

		# O teste acabou; outro A1 do mesmo CNPJ não começa outro.
		# Sem freeze_time: evento de auditoria com data futura atrapalharia a cadeia e os outros testes.
		cnpj = self.emitente().cnpj
		self.assinatura().db_set("teste_ate", add_days(getdate(), -1))
		pfx = base64.b64encode(gerar_a1(cnpj, SENHA, cpf=self.eu.cpf)).decode()
		self.como(self.eu, certificado.enviar, pfx, SENHA, self.eu.navegador.publica(), PIN)
		self.assertEqual(frappe.db.count("Assinatura", {"cnpj": cnpj}), 1)
		self.assertEqual(getdate(self.assinatura().teste_ate), add_days(getdate(), -1))

	def test_sem_cobranca_ligada_ninguem_e_bloqueado_nem_ve_preco(self):
		self.acabar_o_teste()
		self.assertEqual(self.emitir_e_processar(self.nova_nota()).situacao, "Autorizada")
		self.assertFalse(self.como(self.eu, plano.meu_plano)["ligada"])

	def test_ligar_a_cobranca_conta_o_teste_de_novo_desde_aquele_dia(self):
		# Decisão de 24/12/2026: o teste acaba no que vier depois entre a contagem desde a ativação e a mesma
		# contagem desde o dia em que a cobrança foi ligada no Desk. Ninguém é bloqueado de surpresa.
		self.acabar_o_teste()
		self.ligar_cobranca()
		self.assertEqual(getdate(frappe.db.get_single_value(CONFIG, "cobranca_ligada_em")), getdate())
		meu = self.como(self.eu, plano.meu_plano)
		self.assertEqual((getdate(meu["teste_ate"]), meu["bloqueio"]), (add_days(getdate(), 14), None))

		# Quem ainda tinha mais dias fica com eles; salvar de novo com a cobrança ligada não conta outra vez.
		self.assinatura().db_set("teste_ate", add_days(getdate(), 20))
		self.ligar_cobranca(plano_desconto_anual=5)
		self.assertEqual(getdate(self.assinatura().teste_ate), add_days(getdate(), 20))
		self.assinatura().db_set("teste_ate", add_days(getdate(), -1))
		self.ligar_cobranca(plano_desconto_anual=10)
		self.assertEqual(getdate(self.assinatura().teste_ate), add_days(getdate(), -1))

	def test_sem_preco_a_cobranca_nao_liga(self):
		config = frappe.get_doc(CONFIG)
		config.update({"cobranca_ativa": 1, "plano_preco_veiculo": POR_VEICULO})
		with self.assertRaisesRegex(frappe.ValidationError, "A cobrança não liga sem preço"):
			config.save()

	def test_acabado_o_teste_sem_plano_nao_cria_nota_e_assinando_volta(self):
		self.ligar_cobranca()
		self.acabar_o_teste()
		with self.assertRaisesRegex(frappe.ValidationError, "teste grátis acabou"):
			self.nova_nota()
		frappe.db.rollback()
		self.assinar()
		self.nova_nota()

	# --- atraso ---

	def test_dois_toques_em_assinar_criam_uma_assinatura_so(self):
		"""O outro pedido passa na conferência antes de este gravar: quem chega depois encontra o plano assinado."""
		self.ligar_cobranca()
		nome = self.assinatura().name

		def o_outro_assinou(*_dados):
			frappe.db.set_value("Assinatura", nome, "situacao", "Assinada")
			return "cus_simulado_1"

		with (
			patch.object(asaas.Simulado, "cliente", side_effect=o_outro_assinou),
			patch.object(asaas.Simulado, "assinar") as criar,
			self.assertRaisesRegex(frappe.ValidationError, "já está assinado"),
		):
			self.assinar()
		criar.assert_not_called()

	def test_quem_assina_segura_a_assinatura_ate_gravar(self):
		self.ligar_cobranca()
		nome = self.assinatura().name

		def outra_conexao_espera(*_dados, **_mais):
			with self.secondary_connection():
				with self.assertRaises(frappe.QueryTimeoutError):
					frappe.db.get_value("Assinatura", nome, "name", for_update=True, wait=False)
				frappe.db.rollback()
			frappe.local.db = self._primary_connection
			return {"id": "sub_simulado_1", "cobrancas": []}

		with patch.object(asaas.Simulado, "assinar", side_effect=outra_conexao_espera) as criar:
			self.assinar()
		criar.assert_called_once()

	def test_com_dois_cnpjs_o_plano_e_o_do_cnpj_que_emite(self):
		"""Quem trocou de CNPJ tem dois Emitentes; o plano mostrado é o do mesmo que a tela do certificado mostra."""
		self.ligar_cobranca()
		atual = self.emitente()
		outro = frappe.copy_doc(atual).update({"cnpj": "99888777000100"}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "Assinatura", "emitente": outro.name, "cnpj": outro.cnpj}).insert(ignore_permissions=True)
		for mais_novo in (atual.name, outro.name):
			for emitente, quando in ((atual.name, "2026-01-01"), (outro.name, "2026-01-01"), (mais_novo, "2026-02-01")):
				frappe.db.set_value("Emitente", emitente, "modified", quando, update_modified=False)
			self.assertEqual(self.como(self.eu, plano._minha).emitente, mais_novo)

	def test_8_dias_de_atraso_nao_emite_mas_encerra_e_o_pagamento_libera_na_hora(self):
		self.ligar_cobranca()
		self.com_token()
		emitida = self.emitir_e_processar(self.nova_nota())
		na_cidade = self.emitir_e_processar(self.nova_nota(**test_nfse.na_cidade()))
		pendente = self.nova_nota()
		self.assinar()

		self.assertEqual(self.webhook(self.pagamento("PAYMENT_OVERDUE", "OVERDUE", add_days(getdate(), -7))).status_code, 200)
		self.assertIsNone(self.como(self.eu, plano.meu_plano)["bloqueio"])  # 7 dias ainda é o prazo
		self.assertEqual(self.como(self.eu, plano.meu_plano)["atrasado_desde"], add_days(getdate(), -7))

		self.webhook(self.pagamento("PAYMENT_OVERDUE", "OVERDUE", add_days(getdate(), -8)))
		with self.assertRaisesRegex(frappe.ValidationError, "pagamento do plano está atrasado"):
			self.emitir(pendente)
		frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "pagamento do plano está atrasado"):
			self.nova_nota()
		frappe.db.rollback()
		# Só criar, preparar e emitir param: o MDF-e já emitido encerra e o PDF sai.
		if pango():
			self.como(self.eu, emissao.baixar, emitida.name, "CT-e")
			self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF"))
		self.assertEqual(self.pedir(emitida.name, "Encerrar").situacao, "Encerrada")
		self.assertEqual(self.pedir(na_cidade.name, "Cancelar", **test_nfse.DESISTIU).situacao, "Cancelada")

		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", add_days(getdate(), -8)))
		self.assertEqual(self.emitir_e_processar(pendente).situacao, "Autorizada")

	def test_parou_em_marco_e_voltou_em_julho_paga_uma_mensalidade_nao_cinco(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		a = self.assinatura()
		hoje, sub = getdate(), a.asaas_assinatura
		marco = add_days(hoje, -8)  # hoje é o 8º dia de atraso da de março
		self.webhook(self.pagamento("PAYMENT_OVERDUE", "OVERDUE", marco))
		abril = f"pay_teste_{frappe.generate_hash(length=8)}"  # o Asaas gera 40 dias antes do vencimento
		self.webhook(self.pagamento("PAYMENT_CREATED", "PENDING", add_months(marco, 1), cobranca=abril))
		asaas = self.com_asaas_local(
			{("PUT", f"/v3/subscriptions/{sub}"): {"object": "subscription", "id": sub},
			 ("DELETE", f"/v3/payments/{abril}"): {"deleted": True, "id": abril}}
		)  # fmt: skip

		# Bloqueada: a assinatura para no Asaas e a de abril, já gerada, sai.
		def meus():  # o job diário passa por todas as assinaturas do banco de teste
			feitos = [(r["metodo"], r["caminho"], r["corpo"]) for r in asaas.recebidos]
			return [f for f in feitos if f[1].endswith((sub, abril))]

		plano.diario()
		feitos = meus()
		self.assertEqual(
			feitos,
			[
				("PUT", f"/v3/subscriptions/{sub}", {"status": "INACTIVE"}),
				("DELETE", f"/v3/payments/{abril}", None),
			],
		)
		# O Asaas avisa a inativação: é o eco da pausa, não um cancelamento no painel.
		eco = {
			"id": f"evt_teste_{frappe.generate_hash(length=10)}", "event": "SUBSCRIPTION_INACTIVATED",
			"subscription": {"object": "subscription", "id": sub, "status": "INACTIVE"},
		}  # fmt: skip
		self.webhook(eco)
		self.assertEqual(self.assinatura().situacao, "Assinada")

		# Quatro meses parada, como se tivessem passado: nada novo no Asaas, e a de março segue a única.
		a = self.assinatura()
		a.db_set("pausada_em", add_months(hoje, -4))
		marco = add_months(marco, -4)
		frappe.db.set_value("Cobranca da Assinatura", a.cobrancas[0].name, "vencimento", marco)
		frappe.db.commit()  # nosemgrep
		asaas.recebidos.clear()
		plano.diario()
		self.assertEqual(meus(), [])
		with self.assertRaisesRegex(frappe.ValidationError, "pagamento do plano está atrasado"):
			self.nova_nota()
		frappe.db.rollback()
		cobrancas = self.como(self.eu, plano.meu_plano)["cobrancas"]
		abertas = [c for c in cobrancas if c["situacao"] in plano.ciclo.ABERTAS]
		self.assertEqual([getdate(c["vencimento"]) for c in abertas], [marco])

		# Julho: paga a de março e emite na hora, mesmo com o Asaas fora ao retomar; o job diário retoma.
		asaas.falhas.append(("PUT", f"/v3/subscriptions/{sub}"))
		pago = self.pagamento("PAYMENT_RECEIVED", "RECEIVED", marco)
		pago["payment"]["paymentDate"] = str(hoje)
		self.assertEqual(self.webhook(pago).status_code, 200)
		self.nova_nota()
		self.assertTrue(self.assinatura().pausada_em)
		asaas.recebidos.clear()
		plano.diario()
		proxima = add_months(hoje, 1)  # o plano recomeça na data do pagamento
		retomada = {"status": "ACTIVE", "nextDueDate": str(proxima)}
		self.assertEqual(meus(), [("PUT", f"/v3/subscriptions/{sub}", retomada)])
		a = self.assinatura()
		self.assertIsNone(a.pausada_em)
		self.assertEqual([c.situacao for c in a.cobrancas], ["Paga", "Removida"])
		self.assertEqual(plano.ciclo.fim_do_pago(a), add_days(proxima, -1))

	# --- webhook ---

	def test_webhook_repetido_nao_paga_duas_vezes(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		pago = self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate(), id_=f"evt_teste_{frappe.generate_hash(length=10)}")
		for _ in range(2):
			self.assertEqual(self.webhook(pago).status_code, 200)  # o Asaas só aceita 200, nem 201 nem 204
		# O Asaas também manda CONFIRMED e RECEIVED da mesma cobrança, cada um com id próprio.
		self.webhook(self.pagamento("PAYMENT_CONFIRMED", "CONFIRMED", getdate()))
		a = self.assinatura()
		self.assertEqual([c.situacao for c in a.cobrancas], ["Paga"])
		self.assertEqual(frappe.db.count("Evento Asaas", {"evento_id": pago["id"]}), 1)
		self.assertEqual(
			frappe.db.count("Evento de Auditoria", {"acao": "Pagamento do plano confirmado", "referencia_nome": a.name}), 1
		)
		# Evento atrasado não desfaz o pagamento.
		self.webhook(self.pagamento("PAYMENT_OVERDUE", "OVERDUE", getdate()))
		self.assertEqual(self.assinatura().cobrancas[0].situacao, "Paga")

	def test_webhook_sem_o_token_certo_e_recusado_e_nada_muda(self):
		self.ligar_cobranca()
		self.assinar()
		evento = self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate())
		self.assertEqual(self.webhook(evento).status_code, 401)  # sem token no Desk, nada entra
		self.com_token()
		self.assertEqual(self.webhook(evento, token="outro-token").status_code, 401)
		self.assertEqual(self.webhook(evento, token=None).status_code, 401)
		self.assertFalse(frappe.db.exists("Evento Asaas", evento["id"]))
		self.assertEqual(self.assinatura().cobrancas[0].situacao, "Pendente")

	# --- valor ---

	def test_veiculo_novo_muda_o_valor_na_cobranca_seguinte_e_o_anual_tem_desconto(self):
		self.ligar_cobranca(plano_desconto_anual=10)
		gestor = self.gestor(caminhoes=1)
		self.assertEqual(self.como(gestor, plano.meu_plano)["anual"], 119.99)  # 11,11 x 12 - 10%
		self.assertEqual(self.assinar(gestor)["valor"], POR_VEICULO)
		novo = self.como(
			gestor, empresa.salvar_veiculo,
			tipo="Tração", placa=placa(), tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)["veiculos"]  # fmt: skip
		self.como(
			gestor, empresa.salvar_veiculo,
			tipo="Reboque", placa=placa(), tara=5000, cap_kg=30000, tp_rod="00", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		a = self.assinatura(gestor)
		self.assertEqual(a.valor, 22.22)
		self.assertEqual(len(a.cobrancas), 1)  # no mensal, nada avulso: o valor novo vem na cobrança seguinte
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": "Valor do plano mudou", "referencia_nome": a.name}))
		self.como(gestor, empresa.remover_da_frota, "Veiculo", novo[-1]["name"])
		self.assertEqual(self.assinatura(gestor).valor, POR_VEICULO)

	def test_caminhao_novo_no_anual_cobra_so_o_tempo_que_falta(self):
		self.ligar_cobranca()
		self.com_token()
		gestor = self.gestor(caminhoes=1)
		self.assertEqual(self.assinar(gestor, "Anual")["valor"], 133.32)  # 11,11 x 12
		# O ano pago começou há 292 dias: faltam 73 até a renovação, um quinto do ano.
		inicio = add_days(getdate(), 73 - 365)
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", inicio, ator=gestor))
		novo = self.como(
			gestor, empresa.salvar_veiculo,
			tipo="Tração", placa=placa(), tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)["veiculos"]  # fmt: skip
		a = self.assinatura(gestor)
		self.assertEqual(a.valor, 266.64)  # a renovação já vem com os dois caminhões
		pago, avulsa = a.cobrancas
		self.assertEqual((pago.situacao, avulsa.situacao), ("Paga", "Pendente"))
		# 133,32 a mais por ano x 73/365 = 26,66, não o ano inteiro (um dia a mais se o ano tiver 29/02).
		self.assertAlmostEqual(avulsa.valor, 26.66, delta=0.3)
		self.assertEqual(getdate(avulsa.vencimento), getdate())
		# O job diário não cobra de novo o mesmo caminhão, nem com a tabela de preços mudada no Desk.
		frappe.db.set_single_value(adaptadores.CONFIG, "plano_preco_veiculo", 99)
		plano.diario()
		a = self.assinatura(gestor)
		self.assertEqual((a.valor, len(a.cobrancas)), (266.64, 2))
		self.assertEqual(self.como(gestor, plano.meu_plano)["mensal"], 22.22)

		# Caminhão que sai não devolve nada: o valor menor vale na renovação.
		self.como(gestor, empresa.remover_da_frota, "Veiculo", novo[-1]["name"])
		a = self.assinatura(gestor)
		self.assertEqual((a.valor, len(a.cobrancas)), (133.32, 2))

		# Cancelar tira também a avulsa: ela não é da assinatura, e no Asaas continuaria aberta.
		with patch.object(asaas.Simulado, "remover") as remover:
			self.como(gestor, plano.cancelar)
		remover.assert_called_once_with(avulsa.cobranca)
		self.assertNotIn("Pendente", {c.situacao for c in self.assinatura(gestor).cobrancas})

	def test_empresa_sem_caminhao_paga_o_fixo_e_so_o_gestor_assina(self):
		self.ligar_cobranca()
		gestor = self.gestor(caminhoes=0)
		operador = self.convidado(gestor)
		self.assertEqual(self.como(operador, plano.meu_plano)["mensal"], FIXO)
		with self.assertRaises(frappe.PermissionError):
			self.como(operador, plano.assinar, "Mensal")
		self.assertEqual(self.assinar(gestor)["valor"], FIXO)

	# --- Autônomo e repasse ---

	def test_tac_cpf_nunca_ve_cobranca(self):
		self.ligar_cobranca()
		paa = self.tac_cpf()
		self.assertEqual(self.como(paa, plano.meu_plano), {"mostrar": False})
		with self.assertRaisesRegex(frappe.ValidationError, "Envie primeiro o certificado A1"):
			self.como(paa, plano.assinar, "Mensal")
		self.assertFalse(frappe.db.exists("Assinatura", {"emitente": ["in", frappe.get_all(
			"Emitente", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": paa.cpf})}, pluck="name")]}))  # fmt: skip

	def test_repasse_da_cadeia_da_cnta_fica_em_zero(self):
		self.ligar_cobranca()
		cnta = self.nova_entidade(cnta=1)
		with self.assertRaisesRegex(frappe.ValidationError, "cadeia da CNTA o repasse fica em zero"):
			self.nova_entidade(entidade_pai=cnta, percentual_repasse=10, carteira_asaas="wallet-ficticia")
		with self.assertRaisesRegex(frappe.ValidationError, "cadeia da CNTA o repasse fica em zero"):
			frappe.get_doc("Entidade", cnta).update({"percentual_repasse": 5}).save()
		# Mesmo com percentual gravado antes de a cadeia ser da CNTA, o split vai vazio.
		frappe.db.set_value("Entidade", self.entidade, {"percentual_repasse": 10, "carteira_asaas": "wallet-ficticia", "entidade_pai": cnta})
		self.assinar()
		self.assertEqual(json.loads(self.assinatura().repasse), [])

	def test_repasse_vai_para_a_cadeia_da_entidade_de_origem(self):
		self.ligar_cobranca()
		mae = self.nova_entidade(percentual_repasse=2, carteira_asaas="wallet-mae-ficticia", cnpj=gerar_cnpj(), repasse_revisado=1)
		frappe.db.set_value("Entidade", self.entidade, {
			"percentual_repasse": 5, "carteira_asaas": "wallet-ficticia", "entidade_pai": mae, "repasse_revisado": 1,
			"termo_aceito_em": now_datetime(),
		})  # fmt: skip
		frappe.db.commit()  # nosemgrep
		self.assinar()
		self.assertEqual(
			json.loads(self.assinatura().repasse),
			[{"walletId": "wallet-ficticia", "percentualValue": 5.0}, {"walletId": "wallet-mae-ficticia", "percentualValue": 2.0}],
		)

		# Sem o termo, sem a conferência da equipe ou sem subconta, a parte dela sobe (#118).
		for campo in ("termo_aceito_em", "repasse_revisado", "carteira_asaas"):
			with self.subTest(campo):
				antes = frappe.db.get_value("Entidade", self.entidade, campo)
				frappe.db.set_value("Entidade", self.entidade, campo, 0 if campo == "repasse_revisado" else None)
				self.assertEqual(plano.cadeia_de_repasse(self.assinatura()), [{"walletId": "wallet-mae-ficticia", "percentualValue": 7.0}])
				frappe.db.set_value("Entidade", self.entidade, campo, antes)

	def test_a_troca_de_entidade_vale_na_proxima_cobranca_sem_mudar_o_valor(self):
		self.ligar_cobranca()
		self.assinar()
		self.assertEqual(json.loads(self.assinatura().repasse), [])
		outra = self.nova_entidade(percentual_repasse=4, carteira_asaas="wallet-outra-ficticia", cnpj=gerar_cnpj(), repasse_revisado=1)
		valor = self.assinatura().valor
		self.como(self.eu, cadastro.salvar_caminhoneiro, entidade_origem=outra, entidade_aceite=1)
		plano.atualizar_valor(self.assinatura())
		self.assertEqual(json.loads(self.assinatura().repasse), [{"walletId": "wallet-outra-ficticia", "percentualValue": 4.0}])
		self.assertEqual(self.assinatura().valor, valor)

	def test_rede_tem_ate_tres_niveis_sem_volta_e_repasse_sem_fachada(self):
		cnpj = gerar_cnpj()
		raiz = self.nova_entidade(cnpj=cnpj, carteira_asaas="wallet-raiz-ficticia", repasse_revisado=1)
		meio = self.nova_entidade(entidade_pai=raiz)
		base = self.nova_entidade(entidade_pai=meio)
		for texto, campos in (
			("no máximo 3 níveis", {"entidade_pai": base}),
			("CNPJ precisa ser diferente", {"entidade_pai": raiz, "cnpj": cnpj}),
			("já é de outra Entidade", {"carteira_asaas": "wallet-raiz-ficticia"}),
		):
			with self.subTest(texto), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.nova_entidade(**campos)
		for nome, pai, texto in ((raiz, base, "abaixo dela mesma"), (raiz, self.entidade, "no máximo 3 níveis")):
			with self.subTest(texto), self.assertRaisesRegex(frappe.ValidationError, texto):
				frappe.get_doc("Entidade", nome).update({"entidade_pai": pai}).save()
		doc = frappe.get_doc("Entidade", raiz)
		doc.update({"carteira_asaas": "wallet-nova-ficticia"}).save()
		self.assertEqual(doc.repasse_revisado, 0)  # mudou a subconta: a equipe confere de novo

	# --- cancelamento ---

	def test_excluir_a_conta_cancela_o_plano_no_asaas_na_hora(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		pessoa = frappe.db.get_value("Pessoa", {"usuario": self.eu.usuario})
		nome = self.assinatura().name

		self.como(self.eu, conta.excluir)
		frappe.db.commit()  # nosemgrep
		self.cpf_de_volta(pessoa)

		a = frappe.get_doc("Assinatura", nome)
		self.assertEqual(a.situacao, "Cancelada")
		self.assertIsNone(a.asaas_assinatura)
		self.assertEqual({c.situacao for c in a.cobrancas}, {"Removida"})

	def test_excluir_a_conta_cancela_o_plano_de_cada_cnpj_dela(self):
		self.ligar_cobranca()
		self.assinar()
		primeira = self.assinatura().name
		pessoa = frappe.db.get_value("Pessoa", {"usuario": self.eu.usuario})
		outro = frappe.get_doc(
			{"doctype": "Emitente", "pessoa": pessoa, "cnpj": gerar_cnpj(), "razao_social": "OUTRA FICTICIA LTDA"}
		).insert(ignore_permissions=True)
		segunda = frappe.get_doc(
			{
				"doctype": "Assinatura", "cnpj": outro.cnpj, "emitente": outro.name, "situacao": "Assinada",
				"teste_ate": add_days(getdate(), -30), "ciclo": "Mensal", "valor": POR_VEICULO,
				"assinada_em": add_days(now_datetime(), -20), "asaas_assinatura": "sub_simulado_segunda",
			}
		).insert(ignore_permissions=True)  # fmt: skip
		frappe.db.commit()  # nosemgrep

		self.como(self.eu, conta.excluir)
		frappe.db.commit()  # nosemgrep
		self.cpf_de_volta(pessoa)

		for nome in (primeira, segunda.name):
			self.assertEqual(frappe.db.get_value("Assinatura", nome, ["situacao", "asaas_assinatura"]), ("Cancelada", None))

	def test_cancelar_em_ate_7_dias_devolve_tudo(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate()))
		plano_ = self.como(self.eu, plano.cancelar)
		self.assertEqual(plano_["situacao"], "Cancelada")
		self.assertEqual([c["situacao"] for c in plano_["cobrancas"]], ["Devolução pedida"])
		self.webhook(self.pagamento("PAYMENT_REFUNDED", "REFUNDED", getdate()))
		self.assertEqual(self.assinatura().cobrancas[0].situacao, "Devolvida")
		# Quem lê já está na tela Plano: o texto não manda ir para ela. Fora dela, diz onde é.
		self.acabar_o_teste()
		self.assertEqual(
			self.como(self.eu, plano.meu_plano)["bloqueio"], "O plano foi cancelado. Assine de novo para voltar a emitir."
		)
		self.assertIn("Assine de novo na tela Plano", plano.bloqueio(self.assinatura()))

	def test_cancelar_depois_de_7_dias_nao_devolve_e_emite_ate_o_fim_do_periodo_pago(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		vencimento = getdate(self.assinatura().cobrancas[0].vencimento)
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", vencimento))
		self.assinatura().db_set("assinada_em", now_datetime() - timedelta(days=8))
		frappe.db.commit()  # nosemgrep
		plano_ = self.como(self.eu, plano.cancelar)
		self.assertEqual([c["situacao"] for c in plano_["cobrancas"]], ["Paga"])
		self.assertEqual(getdate(self.assinatura().emite_ate), add_days(add_months(vencimento, 1), -1))
		self.assertEqual(plano_["emite_ate"], getdate(self.assinatura().emite_ate))

	def test_mudar_a_forma_de_pagar_devolve_o_link_e_a_cobranca_diz_como_foi_paga(self):
		self.ligar_cobranca()
		self.com_token()
		with self.assertRaisesRegex(frappe.ValidationError, "Não há plano assinado"):
			self.como(self.eu, plano.mudar_forma)
		self.assinar()
		a = self.assinatura()
		caminho = f"/v3/subscriptions/{a.asaas_assinatura}"
		asaas = self.com_asaas_local({("PUT", caminho): {"id": a.asaas_assinatura}})
		plano_ = self.como(self.eu, plano.mudar_forma)
		self.assertEqual(asaas.recebidos[-1]["corpo"], {"billingType": "UNDEFINED", "updatePendingPayments": True})
		self.assertEqual((plano_["link"], plano_["cobrancas"][0]["forma"]), (a.cobrancas[0].link, ""))
		for forma, nome in (("PIX", "Pix"), ("BOLETO", "Boleto"), ("CREDIT_CARD", "Cartão")):
			self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", a.cobrancas[0].vencimento, forma=forma))
			self.assertEqual(self.como(self.eu, plano.meu_plano)["cobrancas"][0]["forma"], nome)

	def test_a_segunda_assinatura_nao_tem_devolucao_automatica(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate()))
		self.assertEqual([c["situacao"] for c in self.como(self.eu, plano.cancelar)["cobrancas"]], ["Devolução pedida"])

		# O mesmo CNPJ assina de novo e desiste no mesmo dia: o uso segue até o fim do período pago.
		meu = self.assinar()
		self.assertIsNone(meu["devolucao_ate"])
		self.assertTrue(meu["reassinatura"])
		nova = self.assinatura().cobrancas[-1]
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", nova.vencimento, cobranca=nova.cobranca))
		plano_ = self.como(self.eu, plano.cancelar)
		self.assertEqual([c["situacao"] for c in plano_["cobrancas"]], ["Devolução pedida", "Paga"])
		self.assertEqual(getdate(self.assinatura().emite_ate), add_days(add_months(getdate(nova.vencimento), 1), -1))

	def test_reassinatura_so_emite_depois_de_pagar_a_primeira_cobranca(self):
		self.ligar_cobranca()
		self.com_token()
		emitida = self.emitir_e_processar(self.nova_nota())
		self.assinar()
		self.como(self.eu, plano.cancelar)
		self.acabar_o_teste()

		meu = self.assinar()
		self.assertIn("primeira cobrança", meu["bloqueio"])
		with self.assertRaisesRegex(frappe.ValidationError, "primeira cobrança"):
			self.nova_nota()
		frappe.db.rollback()
		# Encerrar, cancelar e baixar o que já emitiu seguem livres.
		self.assertEqual(self.pedir(emitida.name, "Encerrar").situacao, "Encerrada")

		nova = self.assinatura().cobrancas[-1]
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", nova.vencimento, cobranca=nova.cobranca))
		self.assertIsNone(self.como(self.eu, plano.meu_plano)["bloqueio"])
		self.nova_nota()

	def test_reassinatura_com_periodo_pago_paga_so_depois_dele(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		vencimento = getdate(self.assinatura().cobrancas[0].vencimento)
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", vencimento))
		self.assinatura().db_set("assinada_em", now_datetime() - timedelta(days=8))
		frappe.db.commit()  # nosemgrep
		self.como(self.eu, plano.cancelar)
		fim = add_days(add_months(vencimento, 1), -1)
		self.acabar_o_teste()

		# Assina de novo dentro do período já pago: emite até o fim dele, e a primeira cobrança vence no dia seguinte.
		meu = self.assinar()
		self.assertIsNone(meu["bloqueio"])
		self.assertEqual(getdate(meu["cobrancas"][-1]["vencimento"]), add_days(fim, 1))
		self.nova_nota()

	def test_trocar_para_o_anual_e_desistir_nao_estica_o_mes_que_foi_pago(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		vencimento = getdate(self.assinatura().cobrancas[0].vencimento)
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", vencimento))
		self.assinatura().db_set("assinada_em", now_datetime() - timedelta(days=8))
		frappe.db.commit()  # nosemgrep
		self.como(self.eu, plano.cancelar)
		self.assinar(ciclo="Anual")
		self.como(self.eu, plano.cancelar)
		self.assertEqual(getdate(self.assinatura().emite_ate), add_days(add_months(vencimento, 1), -1))

	def test_boleto_devolve_pelo_link(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate(), forma="BOLETO"))
		falso = self.asaas_para_cancelar()
		id_ = self.assinatura().cobrancas[0].cobranca
		plano_ = self.como(self.eu, plano.cancelar)
		link = f"https://sandbox.asaas.com/solicitar-estorno/{id_}"
		self.assertEqual(
			[(c["situacao"], c["devolucao_link"]) for c in plano_["cobrancas"]], [("Devolução pedida", link)]
		)
		# CDC, art. 49, parágrafo único: a correção que o Asaas não paga vira um chamado para a equipe.
		(aberto,) = self.como(self.eu, chamado.meus)["chamados"]
		self.assertIn("Desistência do plano", aberto["assunto"])
		self.assertEqual(falso.recebidos[-1]["caminho"], f"/v3/payments/{id_}/bankSlip/refund")
		# E vai por e-mail: quem excluiu a conta não abre mais a tela Plano.
		self.assertTrue(frappe.db.exists("E-mail Simulado", {"destino": self.eu.email, "texto": ["like", f"%{link}%"]}))
		# O link continua na tela até o Asaas confirmar a devolução.
		self.webhook(self.pagamento("PAYMENT_REFUND_IN_PROGRESS", "REFUND_IN_PROGRESS", getdate(), forma="BOLETO"))
		self.assertEqual(self.como(self.eu, plano.meu_plano)["cobrancas"][0]["devolucao_link"], link)

	def test_cancelar_retoma_depois_de_falha(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate(), forma="PIX"))
		segunda = f"pay_teste_{frappe.generate_hash(length=10)}"
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", add_months(getdate(), 1), forma="BOLETO", cobranca=segunda))
		a = self.assinatura()
		primeira, sub = a.cobrancas[0].cobranca, a.asaas_assinatura
		falso = self.asaas_para_cancelar()
		falso.falhas.append(("POST", f"/v3/payments/{segunda}/bankSlip/refund"))

		# Removeu no Asaas e pediu a primeira devolução; a segunda falhou.
		with self.assertRaisesRegex(frappe.ValidationError, "O Asaas não respondeu"):
			self.como(self.eu, plano.cancelar)
		frappe.db.rollback()
		a = self.assinatura()
		self.assertEqual((a.situacao, a.asaas_assinatura), ("Assinada", None))
		self.assertEqual([c.situacao for c in a.cobrancas], ["Devolução pedida", "Paga"])

		# A nova tentativa chega depois dos 7 dias: vale a hora do primeiro pedido, que estava no prazo.
		a.db_set({"assinada_em": now_datetime() - timedelta(days=8), "cancelada_em": now_datetime() - timedelta(days=2)})
		frappe.db.commit()  # nosemgrep
		plano_ = self.como(self.eu, plano.cancelar)
		self.assertEqual(plano_["situacao"], "Cancelada")
		self.assertEqual([c["situacao"] for c in plano_["cobrancas"]], ["Devolução pedida", "Devolução pedida"])
		self.assertEqual(
			[(r["metodo"], r["caminho"]) for r in falso.recebidos],
			[
				("DELETE", f"/v3/subscriptions/{sub}"),
				("POST", f"/v3/payments/{primeira}/refund"),
				("POST", f"/v3/payments/{segunda}/bankSlip/refund"),  # a que falhou
				("POST", f"/v3/payments/{segunda}/bankSlip/refund"),
			],
		)
		self.assertIsNone(self.assinatura().emite_ate)
		with self.assertRaisesRegex(frappe.ValidationError, "Não há plano assinado"):
			self.como(self.eu, plano.cancelar)

	def test_removida_ou_inativada_no_painel_emite_ate_o_fim_do_periodo_pago(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		vencimento = getdate(self.assinatura().cobrancas[0].vencimento)
		self.acabar_o_teste()
		painel = {
			"id": f"evt_teste_{frappe.generate_hash(length=10)}", "event": "SUBSCRIPTION_INACTIVATED",
			"subscription": {"object": "subscription", "id": self.assinatura().asaas_assinatura, "status": "INACTIVE"},
		}  # fmt: skip
		pago = self.pagamento("PAYMENT_RECEIVED", "RECEIVED", vencimento)
		self.webhook(painel)
		a = self.assinatura()
		self.assertEqual((a.situacao, a.emite_ate), ("Cancelada", None))
		with self.assertRaisesRegex(frappe.ValidationError, "plano foi cancelado"):
			self.nova_nota()
		frappe.db.rollback()

		# Inativada, a cobrança que já existia segue no Asaas e pode ser paga: o período dela vale.
		self.webhook(pago)
		self.assertEqual(getdate(self.assinatura().emite_ate), add_days(add_months(vencimento, 1), -1))
		self.nova_nota()

	def test_removida_no_painel_depois_de_paga_segue_ate_o_fim_do_periodo(self):
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		vencimento = getdate(self.assinatura().cobrancas[0].vencimento)
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", vencimento))
		self.acabar_o_teste()
		self.webhook(
			{
				"id": f"evt_teste_{frappe.generate_hash(length=10)}", "event": "SUBSCRIPTION_DELETED",
				"subscription": {"object": "subscription", "id": self.assinatura().asaas_assinatura, "deleted": True},
			}
		)  # fmt: skip
		a = self.assinatura()
		self.assertEqual((a.situacao, getdate(a.emite_ate)), ("Cancelada", add_days(add_months(vencimento, 1), -1)))
		self.nova_nota()

	def test_assinatura_sem_cobranca_ainda_espera_o_webhook(self):
		# A conta que gera a cobrança 14 ou 7 dias antes do vencimento cria a assinatura sem cobrança.
		self.ligar_cobranca()
		self.com_token()
		sub = f"sub_teste_{frappe.generate_hash(length=10)}"
		self.com_asaas_local(
			{
				("POST", "/v3/subscriptions"): {"object": "subscription", "id": sub, "status": "ACTIVE"},
				("GET", f"/v3/subscriptions/{sub}/payments"): {"object": "list", "hasMore": False, "data": []},
			}
		)
		plano_ = self.assinar()
		self.assertEqual((plano_["situacao"], plano_["link"], plano_["cobrancas"], plano_["bloqueio"]), ("Assinada", None, [], None))
		self.webhook(
			{
				"id": f"evt_teste_{frappe.generate_hash(length=10)}", "event": "PAYMENT_CREATED",
				"payment": {
					"object": "payment", "id": f"pay_teste_{frappe.generate_hash(length=10)}", "subscription": sub,
					"status": "PENDING", "dueDate": str(add_days(getdate(), 14)), "value": POR_VEICULO,
					"invoiceUrl": "https://www.asaas.com/i/ficticio-nova", "billingType": "UNDEFINED", "deleted": False,
				},
			}
		)  # fmt: skip
		self.assertEqual(self.como(self.eu, plano.meu_plano)["link"], "https://www.asaas.com/i/ficticio-nova")

	def test_asaas_fora_do_ar_nao_assina(self):
		self.ligar_cobranca()
		adaptadores.escolher_resposta("asaas", "Asaas fora do ar")
		with self.assertRaisesRegex(frappe.ValidationError, "O Asaas não respondeu"):
			self.assinar()
		frappe.db.rollback()
		self.assertEqual(self.assinatura().situacao, "Em teste")

	def test_nfse_da_mensalidade_nao_liga_sem_os_impostos(self):
		config = frappe.get_doc(CONFIG)
		config.update({**NFSE, "nfse_impostos": None})
		with self.assertRaisesRegex(frappe.ValidationError, "impostos da NFS-e"):
			config.save()

	def test_assinar_de_novo_depois_de_falha_nao_deixa_duas_assinaturas_no_asaas(self):
		# A assinatura nasceu no Asaas, mas a leitura da cobrança falhou: a nova tentativa remove a que ficou
		# sem dono antes de criar outra, para não cobrar duas vezes.
		self.ligar_cobranca()
		asaas = self.com_asaas_local({})
		asaas.falhas.append(("GET", "/v3/subscriptions/sub_ficticio_1/payments"))
		with self.assertRaisesRegex(frappe.ValidationError, "O Asaas não respondeu"):
			self.assinar()
		frappe.db.rollback()
		self.assertEqual(self.assinatura().situacao, "Em teste")

		asaas = self.com_asaas_local(
			{("GET", "/v3/subscriptions"): {"object": "list", "data": [{"id": "sub_ficticio_1", "status": "ACTIVE"}]}}
		)
		self.assertEqual(self.assinar()["situacao"], "Assinada")
		pedidos = [(r["metodo"], r["caminho"]) for r in asaas.recebidos]
		self.assertEqual(
			pedidos[:3],
			[("GET", "/v3/subscriptions"), ("DELETE", "/v3/subscriptions/sub_ficticio_1"), ("POST", "/v3/subscriptions")],
		)
		self.assertEqual(asaas.recebidos[0]["query"], {"externalReference": [self.assinatura().name], "status": ["ACTIVE"]})

	def test_nfse_que_falha_nao_desfaz_a_assinatura_e_o_job_diario_configura(self):
		self.ligar_cobranca(**NFSE)
		asaas = self.com_asaas_local({})
		asaas.falhas.append(("POST", "/v3/subscriptions/sub_ficticio_1/invoiceSettings"))
		self.assertEqual(self.assinar()["situacao"], "Assinada")
		self.assertFalse(self.assinatura().nfse_configurada)
		# O cliente no Asaas leva o e-mail da pessoa, não o do usuário interno do app.
		cliente = next(r for r in asaas.recebidos if r["caminho"] == "/v3/customers")
		self.assertEqual(cliente["corpo"]["email"], frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "email"))
		self.assertIs(cliente["corpo"]["notificationDisabled"], True)  # quem avisa da cobrança é só o app

		plano.diario()
		plano.diario()
		self.assertTrue(self.assinatura().nfse_configurada)
		minha = "/v3/subscriptions/sub_ficticio_1/invoiceSettings"  # o job diário também passa pelas outras do site
		pedidos = [r for r in asaas.recebidos if r["caminho"] == minha]
		self.assertEqual(len(pedidos), 2)  # a que falhou e a do job diário
		self.assertEqual(pedidos[-1]["corpo"]["taxes"], {"iss": 2})

	def test_cobranca_avulsa_paga_tambem_tem_nfse(self):
		self.ligar_cobranca(**NFSE)
		self.com_token()
		asaas = self.com_asaas_local({("POST", "/v3/invoices"): {"id": "inv_ficticio_1", "status": "SCHEDULED"}})
		gestor = self.gestor(caminhoes=1)
		self.assinar(gestor, "Anual")
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", add_days(getdate(), -100), ator=gestor))
		self.como(
			gestor, empresa.salvar_veiculo,
			tipo="Tração", placa=placa(), tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		avulsa = self.assinatura(gestor).cobrancas[-1]
		self.assertEqual(avulsa.cobranca, "pay_ficticio_avulsa")
		frappe.db.set_value("Cobranca da Assinatura", avulsa.name, "situacao", "Paga")
		frappe.db.commit()  # nosemgrep

		plano.diario()
		plano.diario()
		notas = [r["corpo"] for r in asaas.recebidos if (r["metodo"], r["caminho"]) == ("POST", "/v3/invoices")]
		self.assertEqual(len(notas), 1)
		self.assertEqual(
			{c: notas[0][c] for c in ("payment", "value", "effectiveDate", "municipalServiceCode", "taxes")},
			{"payment": "pay_ficticio_avulsa", "value": avulsa.valor, "effectiveDate": str(getdate()),
			 "municipalServiceCode": "01.07", "taxes": {"iss": 2}},
		)  # fmt: skip
		self.assertEqual(frappe.db.get_value("Cobranca da Assinatura", avulsa.name, "nfse"), "inv_ficticio_1")

	def test_avisa_antes_do_teste_acabar_e_no_atraso(self):
		self.ligar_cobranca()
		self.com_token()
		email = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "email")

		def avisos(assunto):
			return frappe.db.count("E-mail Simulado", {"destino": email, "assunto": assunto})

		self.assinatura().db_set("teste_ate", add_days(getdate(), 2))
		frappe.db.commit()  # nosemgrep
		plano.diario()
		plano.diario()
		self.assertEqual(avisos(["like", "Seu teste grátis acaba em%"]), 1)

		self.assinar()
		for dias, esperado in ((1, 1), (3, 1), (7, 2), (8, 2)):
			self.webhook(self.pagamento("PAYMENT_OVERDUE", "OVERDUE", add_days(getdate(), -dias)))
			plano.diario()
			self.assertEqual(avisos("O pagamento do plano está atrasado"), esperado, dias)

	# --- os avisos da cobrança, os únicos: o Asaas não manda nenhum ---

	NOVA, RECEBIDO = "Cobrança do plano:%", "Pagamento do plano recebido:%"

	def assinado_com_token(self):
		"""Plano assinado, com o teste já acabado: a primeira cobrança vence hoje."""
		self.ligar_cobranca()
		self.com_token()
		self.acabar_o_teste()
		self.assinar()

	def avisos(self, assunto):
		email = frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}, "email")
		return frappe.get_all("E-mail Simulado", {"destino": email, "assunto": ["like", assunto]}, ["assunto", "texto"])

	def cobranca_criada(self, vencimento=None, cobranca=None):
		return self.pagamento("PAYMENT_CREATED", "PENDING", vencimento or getdate(), cobranca=cobranca)

	def test_cobranca_nova_e_pagamento_geram_um_email_de_cada_mesmo_repetidos(self):
		self.assinado_com_token()
		criada = self.cobranca_criada()
		for evento in (criada, criada, self.cobranca_criada()):
			self.assertEqual(self.webhook(evento).status_code, 200)
		self.assertEqual(len(self.avisos(self.NOVA)), 1)
		aviso = self.avisos(self.NOVA)[0]
		self.assertIn(frappe.utils.formatdate(getdate()), aviso.assunto)
		self.assertIn("/emissor/plano", aviso.texto)

		for evento, status in (("PAYMENT_CONFIRMED", "CONFIRMED"), ("PAYMENT_RECEIVED", "RECEIVED"), ("PAYMENT_RECEIVED", "RECEIVED")):
			self.webhook(self.pagamento(evento, status, getdate()))
		plano.diario()
		self.assertEqual((len(self.avisos(self.NOVA)), len(self.avisos(self.RECEBIDO))), (1, 1))
		cobre = frappe.utils.formatdate(add_days(add_months(getdate(), 1), -1))
		self.assertIn(f"Plano vale até: {cobre}", self.avisos(self.RECEBIDO)[0].texto)

	def test_pago_na_hora_por_pix_com_o_evento_de_criacao_atrasado_so_avisa_o_pagamento(self):
		self.assinado_com_token()
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate(), forma="PIX"))
		self.webhook(self.cobranca_criada())
		plano.diario()
		self.assertEqual((len(self.avisos(self.NOVA)), len(self.avisos(self.RECEBIDO))), (0, 1))
		self.assertEqual(self.assinatura().cobrancas[0].situacao, "Paga")

	def test_apagada_ou_de_plano_cancelado_nao_avisa(self):
		self.assinado_com_token()
		self.webhook(self.pagamento("PAYMENT_DELETED", "PENDING", getdate()))
		self.webhook(self.cobranca_criada())  # chegou depois da remoção: a cobrança não volta
		self.assertEqual(self.assinatura().cobrancas[0].situacao, "Removida")
		outra = self.cobranca_criada(cobranca="pay_ficticio_cancelada")
		self.como(self.eu, plano.cancelar)
		self.webhook(outra)
		self.assertEqual(self.avisos(self.NOVA), [])

	def test_cobranca_criada_40_dias_antes_avisa_quando_faltam_10(self):
		self.assinado_com_token()
		cobranca = "pay_ficticio_cedo"
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate()))
		self.webhook(self.cobranca_criada(add_days(getdate(), 40), cobranca))
		plano.diario()
		self.assertEqual(self.avisos(self.NOVA), [])
		linha = next(c for c in self.assinatura().cobrancas if c.cobranca == cobranca)
		linha.db_set("vencimento", add_days(getdate(), 10))
		frappe.db.commit()  # nosemgrep
		plano.diario()
		plano.diario()
		self.assertEqual(len(self.avisos(self.NOVA)), 1)

	def test_email_que_falha_registra_o_erro_e_o_webhook_responde(self):
		self.assinado_com_token()
		erros = frappe.db.count("Error Log", {"method": ["like", "Plano: aviso da cobrança%"]})
		adaptadores.escolher_resposta("email", "Falha no envio")
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.webhook(self.cobranca_criada()).status_code, 200)
		self.assertEqual(self.avisos(self.NOVA), [])
		self.assertEqual(self.assinatura().cobrancas[0].situacao, "Pendente")
		self.assertEqual(frappe.db.count("Error Log", {"method": ["like", "Plano: aviso da cobrança%"]}), erros + 1)
		plano.diario()  # a próxima tentativa sai
		self.assertEqual(len(self.avisos(self.NOVA)), 1)

	def test_pagamento_recebido_que_falhou_e_tentado_por_poucos_dias_e_sai_uma_vez(self):
		self.assinado_com_token()
		adaptadores.escolher_resposta("email", "Falha no envio")
		frappe.db.commit()  # nosemgrep
		pago = self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate())
		pago["payment"]["paymentDate"] = str(add_days(getdate(), -2))
		self.webhook(pago)
		self.assertEqual(self.avisos(self.RECEBIDO), [])

		linha = self.assinatura().cobrancas[0]
		linha.db_set("paga_em", add_days(getdate(), -8))  # tarde demais: não avisa mais
		frappe.db.commit()  # nosemgrep
		plano.diario()
		self.assertEqual(self.avisos(self.RECEBIDO), [])

		linha.db_set("paga_em", add_days(getdate(), -2))
		frappe.db.commit()  # nosemgrep
		plano.diario()
		plano.diario()
		self.assertEqual(len(self.avisos(self.RECEBIDO)), 1)
		self.assertIn(f"Pago em: {frappe.utils.formatdate(add_days(getdate(), -2))}", self.avisos(self.RECEBIDO)[0].texto)

	# --- uso ---

	def test_uso_acima_do_normal_avisa_a_equipe_uma_vez(self):
		self.ligar_cobranca(plano_alerta_notas=1, alertas_destino="alertas-ficticios@exemplo.com")
		for _ in range(2):
			self.encerrada(self.emitir_e_processar(self.nova_nota()).name)
		frappe.db.commit()  # nosemgrep
		plano.diario()
		plano.diario()
		self.assertEqual(frappe.db.count("E-mail Simulado", {"destino": "alertas-ficticios@exemplo.com"}), 1)

	def test_webhook_de_evento_ou_cobranca_que_nao_e_daqui_tambem_responde_200(self):
		"""15 respostas seguidas diferentes de 200 param a fila do Asaas (docs.asaas.com/docs/fila-pausada)."""
		self.ligar_cobranca()
		self.com_token()
		self.assinar()
		de_fora = self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate(), cobranca="pay_de_outro_sistema")
		de_fora["payment"]["subscription"] = "sub_de_outro_sistema"
		novo = {"id": f"evt_teste_{frappe.generate_hash(length=10)}", "event": "EVENTO_NOVO", "campo_novo": 1}
		for evento in (de_fora, novo):
			self.assertEqual(self.webhook(evento).status_code, 200)

	def test_no_simulado_com_a_chave_de_testes_assina_e_paga_no_asaas_de_testes(self):
		"""O cliente e o plano feitos antes pelo simulador não vão para o Asaas de verdade."""
		self.ligar_cobranca()
		self.assinar()
		self.como(self.eu, plano.cancelar)
		self.assertIn("_simulado_", self.assinatura().asaas_cliente)
		local = test_asaas.asaas_local()
		config = frappe.get_doc(CONFIG)
		config.asaas_chave = test_asaas.CHAVE_DE_TESTES
		config.save()
		frappe.db.commit()  # nosemgrep
		self.addCleanup(self.sem_chave)
		with patch.object(plano.asaas.AsaasDeTestes, "URL", local.url):
			self.assertEqual(self.assinar()["link"], "https://www.asaas.com/i/ficticio")
			a = self.assinatura()
			self.assertEqual((a.asaas_cliente, a.asaas_assinatura), ("cus_ficticio_1", "sub_ficticio_1"))
			a.run_method("onload")
			self.assertFalse(a.get_onload("simulado"))  # sem o botão Simular pagamento
			with self.assertRaisesRegex(frappe.ValidationError, "quem confirma o pagamento é o Asaas"):
				plano.simular_pagamento(a.name)

	def test_ao_entrar_em_producao_o_plano_de_teste_recomeca_e_o_de_verdade_fica(self):
		"""O plano do simulador ou do Asaas de testes não pode deixar emitir de graça, nem ir para o Asaas de produção."""
		self.ligar_cobranca()
		gestor = self.gestor()
		self.assinar(gestor)
		self.assinar()
		plano.simular_pagamento(self.assinatura().name)
		self.assinatura(gestor).db_set("cobrada_de_verdade", 1)
		self.assinatura().db_set("teste_ate", add_days(getdate(), -30))

		plano.ao_entrar_em_producao()

		a = self.assinatura()
		self.assertEqual((a.situacao, a.asaas_cliente, a.asaas_assinatura, a.cobrancas), ("Em teste", None, None, []))
		self.assertEqual(getdate(a.teste_ate), getdate(add_days(getdate(), 14)))
		self.assertFalse(a.assinada_em or a.reassinatura or a.emite_ate)  # a primeira de verdade tem os 7 dias de devolução
		self.assertEqual(self.assinatura(gestor).situacao, "Assinada")

	def test_mensalidade_paga_do_plano_anterior_nao_pede_nfse_de_novo(self):
		self.ligar_cobranca(**NFSE)
		self.com_token()
		asaas = self.com_asaas_local({("POST", "/v3/invoices"): {"id": "inv_ficticio_1", "status": "SCHEDULED"}})
		self.assinar()
		self.webhook(self.pagamento("PAYMENT_RECEIVED", "RECEIVED", getdate()))
		self.assinatura().db_set("asaas_assinatura", "sub_da_reassinatura")
		plano.conferir_nfse(self.assinatura(), frappe.get_doc(CONFIG))
		self.assertEqual([r for r in asaas.recebidos if r["caminho"] == "/v3/invoices"], [])

	def sem_chave(self):
		frappe.db.rollback()
		config = frappe.get_doc(CONFIG)
		config.asaas_chave = None
		config.save()
		frappe.db.commit()  # nosemgrep

	def test_no_simulado_o_desk_simula_o_pagamento_pelo_mesmo_caminho_do_webhook(self):
		self.ligar_cobranca()
		self.assinar()
		plano.simular_pagamento(self.assinatura().name)
		self.assertEqual(self.assinatura().cobrancas[0].situacao, "Paga")
		with self.assertRaisesRegex(frappe.ValidationError, "Não há cobrança em aberto"):
			plano.simular_pagamento(self.assinatura().name)
