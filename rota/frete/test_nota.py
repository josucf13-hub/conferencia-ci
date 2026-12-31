"""A Nota do Frete e o "Iniciar trajeto" (#101), como as pessoas logadas dos dois lados.

MariaDB de verdade e o autorizador simulado do Emissor, pelas mesmas funções do app. O aviso do Emissor chega pela fila,
que aqui roda quando o teste manda: por isso dá para repetir, inverter e perder avisos.
"""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, getdate, now_datetime
from lxml import etree

from rota.emissor import emissao, eventos, por_referencia
from rota.frete import contratacao, contratado, nota as notas, ponto
from rota.frete.test_ciot import CIOT
from rota.frete.test_ponto import GOIANIA, SAO_PAULO, VERSAO, ceps_gz
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import ENTREGA, ComViagem, relogios
from rota.nucleo import adaptadores, aparelho, empresa


class ComNota(ComViagem):
	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Ponto do CEP")
		frappe.db.delete("Singles", {"doctype": "Fonte dos Pontos"})
		frappe.db.delete("Error Log", {"method": ["like", "Nota do Frete%"]})
		super().tearDown()

	def com_a_tabela_de_cep(self):
		ponto.carregar(ceps_gz(self, GOIANIA, SAO_PAULO), *VERSAO)

	def nota(self, v):
		return frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})

	def da_viagem(self, v, *campos):
		return frappe.db.get_value("Viagem", v["name"], campos)

	def pedir_cancelamento(self, nota):
		desafio = aparelho.desafio()["desafio"]
		return eventos.pedir_assinado(nota, "Cancelar", {"justificativa": "Carga devolvida antes de sair"}, self.eu.navegador.assinar(desafio, "Cancelar", nota))

	def avisos_de(self, ator):
		return self.avisos_por_email(ator)


class TestMontar(ComNota):
	def test_no_liberado_da_coleta_a_nota_aparece_com_o_que_foi_contratado(self):
		self.com_a_tabela_de_cep()
		v = self.enviar(self.iniciar())
		self.assertIsNone(v["nota"])
		v = self.enviar(v, tipo="Saída")
		n = self.nota(v)
		self.assertEqual((n.referencia, n.plano_liberado, n.situacao), (f"{v['frete']}/1", 1, "Rascunho"))
		self.assertEqual((n.origem_cod_mun, n.destino_cod_mun, n.cep_carga, n.cep_descarga), ("5208707", "3550308", "74000000", "01000000"))
		self.assertEqual((n.produto, n.ncm, n.peso, n.tipo_carga, n.distancia_km), ("Arroz em sacas", "10063021", 25000, "05", 780))
		cnpj = frappe.db.get_value("Empresa", self.empresa.empresa, "cnpj")
		self.assertEqual((n.valor_frete, n.toma, n.ind_ie_toma, n.pagamento_documento, n.participante("Remetente").documento), (PISO, "0", "1", cnpj, cnpj))
		self.assertEqual((n.pagamento_forma, n.pagamento_prazo, n.pagamento_adiantamento), ("PIX", 10, 1800))
		self.assertEqual((n.ciot, n.ciot_documento, n.ciot_digitado), (CIOT, cnpj, 1))
		self.assertEqual((n.vale_pedagio_comprovante, n.vale_pedagio_valor, n.vale_pedagio_pagador), ("555444333", 210.5, cnpj))
		self.assertEqual((n.veiculo, n.condutor_cpf), (self.eu.veiculo, self.eu.cpf))
		self.assertEqual((v["nota"]["nome"], v["nota"]["situacao"], v["nota"]["autorizada"]), (n.name, "Rascunho", False))
		self.assertFalse([p for p in n.pendencias() if "origem" in p or "destino" in p or "CIOT" in p or "remetente" in p])

	def test_a_empresa_ve_a_situacao_da_nota_e_nao_a_abre(self):
		v = self.carregar()
		visto = self.ver(v["frete"], self.empresa)["nota"]
		self.assertEqual(visto, {"situacao": "Rascunho", "autorizada": False})
		with self.assertRaises(frappe.DoesNotExistError):  # como a que não existe
			self.como(self.empresa, emissao.ler, self.nota(v).name)

	def test_nada_sai_sozinho_a_nota_espera_o_toque_de_quem_emite(self):
		v = self.carregar()
		self.completar(v)
		notas.conferir()
		self.assertEqual((self.nota(v).situacao, self.nota(v).documentos), ("Pronta para emitir", []))
		self.assertFalse([c for c in self.enfileirar.call_args_list if c.args and c.args[0] is emissao.processar])

	def test_dois_pedidos_ao_mesmo_tempo_criam_uma_nota_so(self):
		with patch.object(por_referencia, "criar", side_effect=RuntimeError("fora do ar")):
			v = self.carregar()
		self.assertIsNone(v["nota"])  # a falha não desfaz o Liberado
		self.assertEqual((v["situacao"], len(self.registros(v))), ("Carregado", 2))
		pedido = (self.eu, "rota.frete.nota.montar", {"viagem": v["name"]})
		respostas = self.ao_mesmo_tempo([pedido, pedido], [("Carga", v["carga"])])
		self.assertEqual([r.status_code for r in respostas], [200, 200])
		self.assertEqual(frappe.db.count("Nota", {"referencia": ["like", f"{v['frete']}/%"]}), 1)

	def test_a_nota_que_nao_saiu_no_liberado_sai_no_job(self):
		with patch.object(por_referencia, "criar", side_effect=RuntimeError("fora do ar")):
			v = self.carregar()
			notas.conferir()  # tenta de novo e só anota o erro uma vez por dia
		self.assertEqual(frappe.db.count("Error Log", {"method": f"{notas.NAO_MONTOU}: {v['frete']}"}), 1)
		notas.conferir()
		self.assertEqual(self.nota(v).referencia, f"{v['frete']}/1")

	def test_sem_o_vale_pedagio_a_nota_espera_a_empresa_informar(self):
		v = self.carregar(self.iniciar(pedagio=False))
		self.assertIsNone(v["nota"])
		with self.assertRaisesRegex(frappe.ValidationError, "Vale-Pedágio"):
			self.como(self.eu, notas.montar, v["name"])
		self.pedagio(v["frete"])
		self.assertEqual(self.nota(v).vale_pedagio_comprovante, "555444333")
		with self.assertRaisesRegex(frappe.ValidationError, "já está montada"):  # a Nota e o Frete não divergem
			self.pedagio(v["frete"], comprovante="999")

	def test_quem_paga_como_recebedor_entra_como_tomador(self):
		v = self.carregar(self.iniciar(carga=self.imediato(quem_paga="Recebedor")))
		n = self.nota(v)
		self.assertEqual((n.toma, n.participante("Tomador").documento), ("4", n.pagamento_documento))

	def test_cancelada_a_nota_quem_dirige_monta_outra(self):
		v = self.autorizar(self.carregar())
		primeira = self.nota(v)
		with self.assertRaises(frappe.PermissionError):
			self.como(self.empresa, notas.montar, v["name"])
		self.cancelar(primeira.name)
		self.entregar_avisos()
		v = self.ver(v["frete"])
		self.assertEqual((v["nota"]["situacao"], v["nota"]["autorizada"]), ("Cancelada", False))
		with self.assertRaisesRegex(frappe.ValidationError, "autorizados"):
			self.seguir(v)
		frappe.db.rollback()
		notas.conferir()  # o job não monta outra sozinho
		self.assertEqual(self.nota(v).name, primeira.name)
		for _vez in range(2):
			self.como(self.eu, notas.montar, v["name"])
		self.assertEqual(self.nota(v).referencia, f"{v['frete']}/2")

	def cancelar(self, nota):
		self.como(self.eu, self.pedir_cancelamento, nota)
		k = next(c.kwargs for c in reversed(self.enfileirar.call_args_list) if c.args and c.args[0] is eventos.processar_evento)
		self.como(self.eu, eventos.processar_evento, nota=nota, acao="Cancelar", antes=k["antes"], dados=k["dados"])


class TestIniciarTrajeto(ComNota):
	def test_as_releituras_do_frete_nao_passam_na_frente_do_envio_a_sefaz(self):
		v = self.carregar()
		nota = self.completar(v)["name"]
		self.enfileirar.reset_mock()
		self.emitir(nota)
		self.como(self.eu, emissao.processar, nota)
		filas = {c.args[0]: c.kwargs["queue"] for c in self.enfileirar.call_args_list if c.args and c.args[0] in (emissao.processar, notas.reler)}
		self.assertEqual(filas, {emissao.processar: "short", notas.reler: "default"})

	def test_sem_documento_autorizado_o_trajeto_nao_inicia(self):
		v = self.carregar()
		tentativas = (
			("Nota por completar", lambda: None), ("Nota pronta", lambda: self.completar(v)),
			("só o CT-e, à espera da averbação", lambda: self.emitir_sem_averbacao(v)),
		)  # fmt: skip
		for caso, fazer in tentativas:
			fazer()
			with self.subTest(caso):
				with self.assertRaisesRegex(frappe.ValidationError, "autorizados"):
					self.seguir(v)
				frappe.db.rollback()
				with self.assertRaisesRegex(frappe.ValidationError, "Iniciar trajeto"):
					self.enviar(v, 1, posicao=ENTREGA)
				frappe.db.rollback()
		self.assertEqual(self.da_viagem(v, "situacao", "trajeto_em"), ("Carregado", None))

	def emitir_sem_averbacao(self, v):
		nota = self.completar(v, averbacao="")["name"]
		self.emitir(nota)
		self.como(self.eu, emissao.processar, nota)
		self.entregar_avisos()
		self.assertEqual(self.nota(v).situacao, "Só CT-e autorizado")

	def test_com_cte_e_mdfe_autorizados_o_trajeto_inicia_uma_vez_e_a_nota_nao_se_cancela_mais(self):
		v = self.autorizar(self.carregar())
		self.assertTrue(v["nota"]["autorizada"])
		v = self.seguir(v)
		quando = self.da_viagem(v, "trajeto_em")
		self.assertEqual(self.seguir(v)["situacao"], "Em trânsito")
		self.assertEqual(self.da_viagem(v, "trajeto_em"), quando)
		self.assertEqual(frappe.db.count("Evento de Auditoria", {"acao": "Trajeto iniciado", "referencia_nome": v["name"]}), 1)
		with self.assertRaisesRegex(frappe.ValidationError, "viagem"):
			self.como(self.eu, self.pedir_cancelamento, self.nota(v).name)

	def test_sefaz_fora_do_ar_o_caminhao_espera(self):
		v = self.carregar()
		nota = self.completar(v)["name"]
		self.addCleanup(adaptadores.escolher_resposta, "autorizador_cte", "Autorizar")
		adaptadores.escolher_resposta("autorizador_cte", "Fora do ar")
		self.emitir(nota)
		self.como(self.eu, emissao.processar, nota)
		self.entregar_avisos()
		self.assertEqual(self.ver(v["frete"])["nota"]["situacao"], "Emitindo")
		with self.assertRaisesRegex(frappe.ValidationError, "SEFAZ"):
			self.seguir(v)

	def test_nota_rejeitada_avisa_quem_emite_uma_vez_por_recusa(self):
		v = self.carregar()
		nota = self.completar(v)["name"]
		self.addCleanup(adaptadores.escolher_resposta, "autorizador_cte", "Autorizar")
		self.limpar_emails()
		for vez in (1, 2):  # rejeitada, corrigida e rejeitada de novo
			adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
			self.emitir(nota)
			self.como(self.eu, emissao.processar, nota)
			self.entregar_avisos()
			notas.conferir()  # o job relê a mesma recusa
			self.assertEqual(self.nota(v).situacao, "Rejeitada")
			self.assertEqual(self.avisos_de(self.eu), ["A Nota foi rejeitada"] * vez)
		self.assertEqual(self.avisos_de(self.empresa), [])
		motivo = self.nota(v).motivo_situacao
		[aviso, _outro] = frappe.get_all("Aviso", {"tipo": "nota_rejeitada", "pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})}, ["texto", "texto_fora"], order_by="creation desc", limit=2)
		self.assertIn(motivo, aviso.texto)
		self.assertNotIn(motivo, aviso.texto_fora)

	def test_dentro_da_cidade_a_nfse_libera_mas_so_se_as_paradas_sao_da_mesma_cidade(self):
		v = self.carregar()
		self.autorizar_nfse(v)
		self.assertFalse(self.ver(v["frete"])["nota"]["autorizada"])  # Goiânia a São Paulo pede CT-e e MDF-e
		with self.assertRaisesRegex(frappe.ValidationError, "autorizados"):
			self.seguir(v)
		frappe.db.rollback()
		coleta, entrega = self.paradas()
		frappe.db.set_value("Parada da Carga", v["paradas"][1]["parada"], {"municipio": coleta["municipio"], "uf": "GO", "cep": "74000001", "cod_mun": "5208707"})
		self.assertEqual(self.seguir(v)["situacao"], "Em trânsito")

	def autorizar_nfse(self, v):
		from rota.emissor.test_emissao import nota_completa

		remetente, destinatario = nota_completa()["participantes"]
		remetente["documento"] = frappe.db.get_value("Empresa", self.empresa.empresa, "cnpj")
		return self.autorizar(
			v, participantes=[remetente, {**destinatario, "cod_mun": "5208707", "municipio": "Goiânia", "uf": "GO"}], percurso="",
			destino_cod_mun="5208707", destino_municipio="Goiânia", destino_uf="GO",
		)  # fmt: skip

	def test_feito_sem_sinal_vale_a_hora_do_aparelho_e_vem_antes_da_chegada(self):
		v = self.autorizar(self.carregar())
		atras = add_to_date(now_datetime(), minutes=-180)
		frappe.db.set_value("Parada da Viagem", {"parent": v["name"], "idx": 1}, "saiu_em", atras)
		v = self.seguir(v, relogios=relogios(120), id_local="celular-9")
		self.assertAlmostEqual((now_datetime() - self.da_viagem(v, "trajeto_em")).total_seconds(), 7200, delta=60)
		self.assertEqual(self.enviar(v, 1, posicao=ENTREGA, atras=30)["situacao"], "Na entrega")

	def test_so_quem_dirige_inicia(self):
		v = self.autorizar(self.carregar())
		for ator in (self.empresa, self.gestor()):
			with self.assertRaises(frappe.PermissionError):
				self.seguir(v, ator)
			frappe.db.rollback()


class TestAvisosDoEmissor(ComNota):
	def test_aviso_do_emissor_repetido_ou_fora_de_ordem_nao_muda_o_resultado(self):
		v = self.carregar()
		self.limpar_emails()
		nota = self.completar(v)["name"]
		self.emitir(nota)
		self.como(self.eu, emissao.processar, nota)
		avisos = [c.kwargs for c in self.enfileirar.call_args_list if c.args and c.args[0] is notas.reler]
		self.assertGreater(len(avisos), 4)
		for aviso in [*reversed(avisos), *avisos]:
			notas.reler(aviso["referencia"])
			self.assertEqual(self.da_viagem(v, "nota_situacao", "documentos_autorizados"), ("Autorizada", 1))
		velho = {"referencia": self.nota(v).referencia, "situacao": "Emitindo", "motivo": None, "documentos": []}
		self.enfileirar.reset_mock()
		notas.mudou(aviso=velho)  # um aviso atrasado, com o retrato de antes
		self.entregar_avisos()
		self.assertEqual(self.da_viagem(v, "nota_situacao", "documentos_autorizados"), ("Autorizada", 1))
		for ator in (self.eu, self.empresa):  # um e-mail só para cada lado
			self.assertEqual(self.avisos_de(ator).count("Documentos autorizados"), 1)

	def test_o_aviso_perdido_e_corrigido_na_releitura(self):
		v = self.carregar()
		nota = self.completar(v)["name"]
		self.emitir(nota)
		self.como(self.eu, emissao.processar, nota)
		self.enfileirar.reset_mock()  # a fila caiu e levou todos os avisos
		self.assertEqual(self.da_viagem(v, "documentos_autorizados"), 0)
		notas.conferir()
		self.assertEqual(self.da_viagem(v, "nota_situacao", "documentos_autorizados"), ("Autorizada", 1))
		notas.conferir()
		self.assertEqual(self.avisos_de(self.empresa).count("Documentos autorizados"), 1)

	def test_aviso_de_nota_que_nao_e_a_da_viagem_nao_muda_nada(self):
		v = self.carregar()
		notas.reler(f"{v['frete']}/7")
		notas.reler("outra coisa")
		self.assertEqual(self.da_viagem(v, "nota_situacao"), "Rascunho")


class TestQuemEAvisado(ComNota):
	def test_quem_averba_sabe_antes_de_o_caminhao_sair_e_quem_emite_sabe_na_chegada(self):
		v = self.iniciar(ciot=False)
		self.registrar(v["frete"])
		self.assertEqual(self.avisos_de(self.eu), ["Prepare a averbação do seguro"])
		self.registrar(v["frete"], "111122223333")  # corrigir o número não avisa de novo
		self.assertEqual(len(self.avisos_de(self.eu)), 1)
		self.limpar_emails()
		v = self.enviar(self.ver(v["frete"]))
		self.assertEqual(self.avisos_de(self.eu), ["O caminhão chegou à coleta, prepare a Nota"])
		self.enviar(v, tipo="Saída")
		self.assertIn("A Nota está pronta para conferir", self.avisos_de(self.eu))

	def test_na_transportadora_o_aviso_vai_so_para_quem_pode_emitir(self):
		gestor = self.transportadora(1)
		emite, so_ve = self.convidado(gestor, pode_emitir=1), self.convidado(gestor, pode_emitir=0)
		pessoas = contratado.pessoas_que_emitem(frappe._dict(transportadora=gestor.empresa))
		nomes = [frappe.db.get_value("Pessoa", {"cpf": ator.cpf}) for ator in (emite, so_ve)]
		self.assertEqual([nome in pessoas for nome in nomes], [True, False])


class TestPlanoBloqueado(ComNota):
	def test_plano_bloqueado_termina_o_frete_ja_fechado_e_nao_aceita_outro(self):
		v = self.iniciar()
		outra = self.imediato(paradas=self.noutra_semana())
		cobrar = {"cobranca_ativa": 1, "plano_preco_veiculo": 11.11, "plano_preco_fixo": 33.33}
		frappe.db.set_single_value(adaptadores.CONFIG, cobrar)
		self.addCleanup(lambda: (frappe.db.set_single_value(adaptadores.CONFIG, {**dict.fromkeys(cobrar), "cobranca_ativa": 0}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit
		frappe.db.set_value("Assinatura", {"emitente": self.emitente().name}, "teste_ate", add_days(getdate(), -1))
		v = self.ate_o_fim(v)
		with self.assertRaisesRegex(frappe.ValidationError, "teste grátis acabou"):
			self.aceitar(outra)
		self.assertEqual((v["situacao"], self.nota(v).situacao), ("Entregue", "Autorizada"))


class TestConjunto(ComNota):
	def placas_do_mdfe(self, n):
		raiz = etree.fromstring(self.documento(n, "MDF-e").xml.encode())
		ns = {"m": "http://www.portalfiscal.inf.br/mdfe"}
		return [raiz.findtext(".//m:veicTracao/m:placa", namespaces=ns), *(r.findtext("m:placa", namespaces=ns) for r in raiz.findall(".//m:veicReboque", ns))]

	def test_dois_cavalos_e_dois_reboques_o_mdfe_sai_com_o_conjunto_escolhido_igual_ao_do_ciot(self):
		transportadora = self.transportadora(0)
		comuns = {"tara": 9000, "uf": "GO", "tp_car": "00", "proprietario_sou_eu": 1}
		for placa in ("TST1A11", "TST2B22"):
			self.como(transportadora, empresa.salvar_veiculo, tipo="Tração", placa=placa, eixos=3, tp_rod="03", **comuns)
		for placa in ("TST3C33", "TST4D44"):
			self.como(transportadora, empresa.salvar_veiculo, tipo="Reboque", placa=placa, eixos=2, cap_kg=30000, **{**comuns, "tp_car": "02"})
		nome = lambda placa: frappe.db.get_value("Veiculo", {"placa": placa, "empresa": transportadora.empresa})  # noqa: E731
		frete = self.aceitar(self.imediato(eixos=5, valor=6160), transportadora, valor=6160, veiculo=nome("TST2B22"), reboques=[nome("TST4D44")])["name"]
		self.registrar(frete)
		self.pedagio(frete)
		# A atribuição e o aceite do Motorista estão em test_motorista: aqui a Viagem já vem carregada por ele.
		frappe.db.set_value("Viagem", {"frete": frete}, {"situacao": "Carregado", "motorista": transportadora.motorista})
		frappe.db.set_value("Parada da Viagem", {"parent": frappe.db.get_value("Viagem", {"frete": frete}), "tipo": "Coleta"}, {"situacao": "Concluída", "chegou_em": now_datetime(), "saiu_em": now_datetime()})
		notas.montar_se_der(frete)
		v = self.ver(frete, transportadora)
		self.assertIn("A Nota está pronta para conferir", self.avisos_de(transportadora))
		self.autorizar(v, transportadora)
		self.assertEqual(self.nota(v).condutor_cpf, transportadora.cpf_motorista)
		do_ciot = contratacao.ciots(frete, "Registrado")[0].placas.split(", ")
		self.assertEqual((self.placas_do_mdfe(self.nota(v)), do_ciot), (["TST2B22", "TST4D44"], ["TST2B22", "TST4D44"]))

	def test_sem_reboque_no_frete_o_mdfe_sai_sem_o_do_cadastro(self):
		self.reboque()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		v = self.autorizar(self.carregar())
		self.assertEqual(self.placas_do_mdfe(self.nota(v)), ["ABC1D23"])


class TestCodigoDoMunicipio(ComNota):
	def test_a_parada_guarda_o_codigo_quando_o_cep_ou_o_nome_batem_com_o_digitado(self):
		ponto.carregar(ceps_gz(
			self, GOIANIA, SAO_PAULO, "13450000,-22.750000,-47.410000,500,10,SANTA BARBARA DOESTE,SP,3545803",
		), *VERSAO)  # fmt: skip
		for cep, municipio, uf, codigo in (
			("74000000", "goiânia", "GO", "5208707"), ("13450000", "Santa Bárbara d'Oeste", "SP", "3545803"),
			("74000000", "São Paulo", "SP", "3550308"),  # o CEP é de outro município: vale o digitado
			("99999999", "Goiania", "GO", "5208707"), ("74000000", "Goiânia", "SP", None), ("74000000", "Aparecida", "GO", None),
		):  # fmt: skip
			with self.subTest((cep, municipio, uf)):
				self.assertEqual(ponto.cod_mun(cep, municipio, uf), codigo)
		nome = self.imediato()
		self.assertEqual(frappe.db.get_values("Parada da Carga", {"parent": nome}, "cod_mun", order_by="idx asc", pluck=True), ["5208707", "3550308"])

	def test_o_total_com_imposto_usa_o_municipio_da_entrega_e_a_capital_so_na_falta(self):
		vistos = []

		def do_cte(no_cte, *_a):
			vistos.append(str(no_cte.destino_cod_mun))
			return {"ibscbs": None}

		frappe.db.set_value("Emitente", self.emitente().name, "regime", "3")
		with patch.object(contratado.tributos, "do_cte", do_cte):
			for municipio in ("Campinaz", "Campinas"):  # sem a tabela de CEP, o nome certo sai da lista do IBGE
				self.condicoes_de(self.imediato(paradas=[self.paradas()[0], {**self.paradas()[1], "municipio": municipio, "cep": "13000000"}]))
		self.assertEqual(vistos, ["3550308", "3509502"])

	def condicoes_de(self, nome):
		return self.como(self.eu, contratacao.condicoes, nome)
