"""Seguir com outro caminhão ou transportador (#110), pelas ações públicas, com o MariaDB de verdade.

A Viagem é a de `test_ocorrencia`: João (`self.eu`) leva, Lima (`self.empresa`) contrata, e o caminhão para a 390 km da coleta,
com o CT-e e o MDF-e autorizados. O TAC tem um caminhão só no cadastro: o outro caminhão dele é outra placa.
"""

from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, flt, now_datetime
from lxml import etree

from rota.emissor import dacte, emissao, eventos, por_referencia
from rota.frete import cancelamento, carga, ciot, ciot_gerado, complementar, contratacao, nota as notas, ocorrencia, pagamento, ponto, repasse, resumo, test_ocorrencia, test_repasse, viagem
from rota.frete.pagamento import ADIANTAMENTO, FINAL
from rota.frete.test_cancelamento import A_390_KM
from rota.frete.test_carga_recusada import EM_SAO_PAULO, ComRecusa
from rota.frete.test_ciot_gerado import RECEBE, ComCiotDoApp
from rota.frete.test_externo import ComExterno
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_ocorrencia import ComOcorrencia
from rota.frete.test_periodo import ComPeriodo
from rota.frete.test_ponto import GOIANIA, SAO_PAULO, VERSAO, ceps_gz
from rota.frete.test_publicar_carga import FICTICIA, PISO
from rota.frete.test_repasse import VALOR_PAI, ComRepasse, formas
from rota.frete.test_varias_paradas import LOCAIS, ComVarias, duas_entregas, local, peso
from rota.nucleo import aparelho, cadastro as cadastro_do_nucleo

OUTRO_CIOT, PLACA = "210987654321", "TST2B22"
FALTA_EMITIR = "Falta emitir a Nota do complemento"
CATALAO = {"uf": "GO", "cod_mun": "5205109"}


ENCERRAMENTO = "o encerramento do MDF-e do caminhão que parou"
RIBEIRAO = {"cep": "14010-000", "uf": "SP", "municipio": "Ribeirão Preto", "endereco": "Armazém Fictício, 50, com a Lia"}


class ComOutroCaminhao(ComOcorrencia):
	def outro_tac(self, **dados):
		"""Com a placa dele: os caminhões de teste nascem todos com a mesma."""
		outro = super().outro_tac(**dados)
		self.outra_placa(outro, "TST5E55")
		return outro

	def outra_placa(self, ator=None, placa=PLACA, **dados):
		ator = ator or self.eu
		self.como(ator, cadastro_do_nucleo.salvar_veiculo, nome=ator.veiculo, placa=placa, **dados)

	def trocar(self, v, ator=None):
		ator = ator or self.eu
		return self.como(ator, ciot.trocar_caminhao, v["frete"], ator.veiculo)

	def retomar(self, v, ator=None):
		return self.como(ator or self.eu, ocorrencia.retomar, v["name"])

	def encerrar_o_mdfe(self, v):
		self.evento(v, "Encerrar", local=CATALAO)

	def emitir_o_mdfe_novo(self, v, ator=None):
		nota = self.nota(v).name
		self.emitir(nota, ator)
		self.como(ator or self.eu, emissao.processar, nota)
		self.entregar_avisos()

	def presa(self, frete, ator, texto):
		"""Com o MDF-e do caminhão que parou ainda aberto, quem assumiu não emite nem o CT-e, e a Nota diz o que esperar."""
		nota = frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", {"frete": frete}, "nota_referencia")})
		self.assertIn(texto, str(nota.pendencias()))
		with self.assertRaisesRegex(frappe.ValidationError, texto):
			self.emitir(nota.name, ator)
		frappe.db.rollback()
		self.assertEqual([d.tipo for d in nota.reload().documentos], [])

	def razao(self):
		return frappe.db.get_value("Empresa", self.dona.empresa, "razao_social")

	def encerrar_como(self, dono, nota):
		self.como(dono, lambda: eventos.pedir_assinado(nota, "Encerrar", {"local": CATALAO}, dono.navegador.assinar(aparelho.desafio()["desafio"], "Encerrar", nota)))
		k = next(c.kwargs for c in reversed(self.enfileirar.call_args_list) if c.args and c.args[0] is eventos.processar_evento)
		self.como(dono, eventos.processar_evento, nota=nota, acao="Encerrar", antes=k["antes"], dados=k["dados"])
		self.entregar_avisos()

	def docs(self, v):
		return [(d.tipo, d.situacao) for d in self.nota(v).documentos]

	def ciots(self, v):
		return frappe.get_all("CIOT do Frete", {"parent": v["frete"]}, ["numero", "situacao", "placas"], order_by="idx asc", as_list=True)


class TestMesmoContratado(ComOutroCaminhao):
	def test_quebrou_e_seguiu_com_outro_caminhao_dele_mesmo_cte_mdfe_e_ciot_novos_e_nao_retoma_sem_eles(self):
		v, nome = self.interrompida()
		cte = next(d.chave for d in self.nota(v).documentos if d.tipo == "CT-e")
		self.assertTrue(self.ver_ocorrencias(v, self.eu)["pode_trocar"])
		self.assertFalse(self.ver_ocorrencias(v)["pode_trocar"])
		self.outra_placa()
		tela = self.trocar(v)
		self.assertEqual((tela["placas"], tela["ciot"], tela["faltam"], tela["situacao"]), (PLACA, None, ["CIOT", "Vale-Pedágio"], "Em execução"))
		self.assertEqual([c[1:] for c in self.ciots(v)], [("A encerrar", v["placas"])])
		self.assertCountEqual(self.avisos_por_email(self.empresa), ["O caminhão mudou", "Encerre o CIOT"])

		self.recusa("Falta o CIOT do caminhão novo.*Falta o Vale-Pedágio.*encerra o MDF-e do caminhão que parou", self.eu, ocorrencia.retomar, v["name"])
		self.registrar(v["frete"], OUTRO_CIOT)
		self.pedagio(v["frete"], comprovante="999888777")
		self.recusa("só volta a andar.*encerra o MDF-e do caminhão que parou", self.eu, ocorrencia.retomar, v["name"])
		self.assertEqual(self.docs(v), [("CT-e", "Autorizado"), ("MDF-e", "Autorizado")])  # quem encerra é o Emitente
		self.limpar_emails()
		self.encerrar_o_mdfe(v)
		self.assertEqual((self.nota(v).situacao, self.nota(v).ciot), ("Só CT-e autorizado", OUTRO_CIOT))
		self.assertIn("Emita o MDF-e do caminhão novo", self.avisos_por_email(self.eu))
		self.recusa("toca em Emitir", self.eu, ocorrencia.retomar, v["name"])

		self.limpar_emails()
		self.emitir_o_mdfe_novo(v)
		self.assertEqual(self.docs(v), [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		novo = self.nota(v).documentos[-1].xml
		for dentro in (cte, PLACA, OUTRO_CIOT, "999888777"):
			self.assertIn(dentro, novo)
		self.assertIn("Documentos autorizados", self.avisos_por_email(self.eu))
		self.assertIn("já pode tocar", self.ver_ocorrencias(v, self.eu)["o_que_fazer"][0])
		self.assertEqual(self.retomar(v)["situacao"], "Em trânsito")
		self.assertEqual(self.do_frete(v, "situacao", "placas"), ("Em execução", PLACA))
		self.assertEqual([c[0::2] for c in self.ciots(v)][1], (OUTRO_CIOT, PLACA))
		self.assertFalse(self.ver_ocorrencias(v, self.eu)["troca"])

	def test_o_caminhao_novo_refaz_o_piso_e_o_ciot_so_sai_com_o_valor_que_cobre(self):
		v, _nome = self.interrompida(valor=4400)
		self.outra_placa(eixos=4)
		tela = self.trocar(v)
		self.assertGreaterEqual(tela["piso"], 4400)
		self.assertEqual(tela["pode_desistir"], False)
		self.tabela_ficticia(aumento=1)
		self.recusa("O CIOT só sai com o complemento", self.empresa, ciot.registrar, v["frete"], OUTRO_CIOT, PLACA)
		piso = self.abrir(v["frete"])["piso"]
		self.como(self.empresa, ciot.completar, v["frete"], piso)
		self.assertEqual(self.registrar(v["frete"], OUTRO_CIOT)["ciot"]["numero"], OUTRO_CIOT)

	def test_na_estrada_sem_o_complemento_da_tabela_nova_quem_leva_sai_sem_culpa(self):
		v, _nome = self.interrompida(valor=4400)
		self.outra_placa()  # os mesmos eixos: a troca não muda o piso
		self.trocar(v)
		self.recusa("só o Gestor", self.eu, cancelamento.cancelar, v["frete"], ciot.ABAIXO_DO_PISO, erro=frappe.PermissionError)
		self.tabela_ficticia(aumento=1)  # de R$ 4.400,00 a R$ 5.180,00
		tela = self.abrir(v["frete"], self.eu)
		self.assertEqual((tela["falta_para_o_piso"], tela["pode_desistir"]), (780, True))
		self.assertEqual(self.como(self.eu, cancelamento.abrir, v["frete"])["motivos"], {ciot.ABAIXO_DO_PISO: "Ninguém"})
		self.assertNotIn(ciot.ABAIXO_DO_PISO, self.como(self.empresa, cancelamento.abrir, v["frete"])["motivos"])
		c = self.como(self.eu, cancelamento.cancelar, v["frete"], ciot.ABAIXO_DO_PISO)["cancelamento"]
		self.assertEqual((c["motivo"], c["culpa"], c["lado"], c["espera_devolucao"]), (ciot.ABAIXO_DO_PISO, "Ninguém", "Contratado", 1))
		self.assertEqual(c["conta"]["estado"], "Feita")  # o trecho que ele rodou tem valor

	def test_a_falta_que_veio_da_troca_nao_abre_a_saida_sem_culpa(self):
		with patch("rota.frete.test_publicar_carga.FICTICIA", [*FICTICIA, ("Carga Geral", 4, 6.0, 600.0)]):
			self.tabela_ficticia()
		v, _nome = self.interrompida(valor=4400)
		self.outra_placa(eixos=4)  # R$ 5.280,00 com 4 eixos
		self.trocar(v)
		self.recusa("só o Gestor", self.eu, cancelamento.cancelar, v["frete"], ciot.ABAIXO_DO_PISO, erro=frappe.PermissionError)

	def test_andando_ou_com_caminhao_que_esta_noutra_viagem_nao_troca(self):
		v = self.em_390_km()
		self.outra_placa()
		self.recusa("antes de o caminhão sair", self.eu, ciot.trocar_caminhao, v["frete"], self.eu.veiculo)
		self.ocorrer(v)
		self.recusa("Só quem leva", self.empresa, ciot.trocar_caminhao, v["frete"], self.eu.veiculo, erro=frappe.PermissionError)
		self.trocar(v)
		self.recusa("Este já é o caminhão", self.eu, ciot.trocar_caminhao, v["frete"], self.eu.veiculo)

	def test_quebrou_de_novo_antes_do_mdf_e_novo_troca_outra_vez_e_so_um_mdf_e_sai(self):
		v, _nome = self.interrompida()
		self.encerrar_o_mdfe(v)
		self.outra_placa()
		self.trocar(v)
		self.registrar(v["frete"], OUTRO_CIOT)
		self.pedagio(v["frete"])
		self.assertEqual(self.nota(v).situacao, "Só CT-e autorizado")  # encerrado antes ou depois da troca, dá no mesmo
		self.recusa("A Nota já recebeu este CIOT", self.empresa, ciot.registrar, v["frete"], "111122223333", PLACA)
		self.outra_placa(placa="TST3C33")
		self.trocar(v)
		self.registrar(v["frete"], "333322221111")
		self.pedagio(v["frete"])
		self.emitir_o_mdfe_novo(v)
		self.assertEqual(self.docs(v), [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		self.assertIn("TST3C33", self.nota(v).documentos[-1].xml)
		self.assertEqual([c[1] for c in self.ciots(v)], ["A encerrar", "A encerrar", "Registrado"])
		self.assertEqual(self.retomar(v)["situacao"], "Em trânsito")

	def test_consertado_depois_de_encerrar_o_mdf_e_pede_outro_com_o_mesmo_caminhao_e_o_mesmo_ciot(self):
		v, _nome = self.interrompida()
		for ator in (self.eu, self.empresa):
			self.assertIn("MDF-e também continua aberto", str(self.ver_ocorrencias(v, ator)["o_que_fazer"]))
		self.encerrar_o_mdfe(v)
		for ator in (self.eu, self.empresa):  # antes do toque, a tela já diz que falta outro MDF-e (#110)
			dica = str(self.ver_ocorrencias(v, ator)["o_que_fazer"])
			self.assertNotIn("continua aberto. Quem emitiu", dica)
			self.assertIn("O MDF-e desta Viagem foi encerrado.", dica)
			self.assertRegex(dica, "quem dirige toca em O caminhão seguiu viagem.+continua parada.+quem emite.+toca em Emitir.+quem dirige toca de novo")
		self.recusa("toca em Emitir", self.eu, ocorrencia.retomar, v["name"])  # o primeiro toque só prepara a Nota
		self.assertIn("toca em Emitir", str(self.ver_ocorrencias(v)["o_que_fazer"]))
		self.emitir_o_mdfe_novo(v)
		self.assertIn("já pode tocar em O caminhão seguiu viagem", str(self.ver_ocorrencias(v)["o_que_fazer"]))
		self.assertEqual(self.retomar(v)["situacao"], "Em trânsito")
		self.assertEqual([c[1] for c in self.ciots(v)], ["Registrado"])

	def test_depois_da_troca_entrega_e_conclui_e_a_empresa_ainda_pode_encerrar_no_caminho(self):
		v, nome = self.interrompida()
		self.outra_placa()
		self.trocar(v)
		self.assertEqual(self.concluir(nome)["situacao_do_frete"], "Concluído")
		self.assertEqual([c[1] for c in self.ciots(v)], ["A encerrar"])


class ComValorNovo(ComOutroCaminhao):
	"""O caminhão novo subiu o piso, e a Empresa completou o valor (revisão final, A1)."""

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.delete("Error Log", {"method": ["like", "Nota da Estadia%"]})  # outros testes contam estes erros no site todo
		super().tearDown()

	def completada(self, v, aumento=1):
		self.outra_placa(eixos=4)
		self.trocar(v)
		self.tabela_ficticia(aumento=aumento)
		valor = self.abrir(v["frete"])["piso"]
		self.como(self.empresa, ciot.completar, v["frete"], valor)
		self.registrar(v["frete"], OUTRO_CIOT)
		self.pedagio(v["frete"])
		return valor

	def complementos(self, v):
		return [frappe.get_doc("Nota", n) for n in frappe.get_all("Nota", {"referencia": ["like", f"{v['frete']}/c%"]}, pluck="name", order_by="referencia asc")]

	def sem_erro_no_job(self, v):
		"""O job não derruba os outros Fretes: a falha dele só aparece no Error Log."""
		self.assertEqual(frappe.get_all("Error Log", {"method": ["like", f"%{v['frete']}%"]}, pluck="error"), [])

	def no_xml(self, documento, *campos):
		raiz = etree.fromstring(documento.xml.encode())
		return [e.text for c in campos for e in raiz.iterfind(f".//{{*}}{c}")]

	def cte(self, nota):
		return [d for d in nota.documentos if d.tipo == "CT-e"]


class TestValorNovo(ComValorNovo):
	def test_com_o_cte_autorizado_o_valor_novo_vai_ao_mdf_e_ao_pagamento_e_a_diferenca_ao_cte_complementar(self):
		v, _nome = self.interrompida(valor=4400)
		self.marcar(v, ADIANTAMENTO)
		(cte,) = self.cte(self.nota(v))
		self.limpar_emails()

		self.assertEqual(self.completada(v), 5180)
		self.assertEqual(self.do_frete(v, "valor", "adiantamento"), (5180, 1800))
		self.assertEqual((self.parcela(v, ADIANTAMENTO)["situacao"], self.parcela(v, ADIANTAMENTO)["valor"]), ("Recebido", 1800))
		self.assertEqual([self.parcela(v, FINAL, a)["valor"] for a in (self.eu, self.empresa)], [3380, 3380])

		self.encerrar_o_mdfe(v)
		self.emitir_o_mdfe_novo(v)
		original = self.nota(v)
		self.assertEqual((self.cte(original)[0].chave, self.no_xml(self.cte(original)[0], "vTPrest")), (cte.chave, ["4400.00"]))
		self.assertEqual(self.no_xml(original.documentos[-1], "vContrato", "vAdiant", "vParcela"), ["5180.00", "1800.00", "3380.00"])

		(complemento,) = self.complementos(v)
		self.assertEqual(complemento.situacao, "Pronta para emitir")
		self.assertIn("A Nota do complemento está pronta", self.avisos_por_email(self.eu))
		self.assertNotIn("A Nota do complemento está pronta", self.avisos_por_email(self.empresa))
		(a_emitir,) = self.a_emitir(v)
		self.assertEqual((a_emitir["tipo"], a_emitir["valor"], a_emitir["nota"]), ("Frete", 780, complemento.name))
		complementar.conferir()  # o job de novo não faz outra
		self.assertEqual(len(self.complementos(v)), 1)
		self.emitir_a(complemento)
		(complemento,) = self.complementos(v)
		self.assertEqual(self.no_xml(self.cte(complemento)[0], "tpCTe", "chCTe", "vTPrest"), ["1", cte.chave, "780.00"])
		self.assertEqual([d.tipo for d in complemento.documentos], ["CT-e"])
		self.assertEqual(self.a_emitir(v), [])
		self.assertEqual([self.parcela(v, FINAL, a)["valor"] for a in (self.eu, self.empresa)], [3380, 3380])

	def a_emitir(self, v):
		(f,) = [f for f in self.como(self.eu, contratacao.meus)["fretes"] if f["name"] == v["frete"]]
		return f["estadias_a_emitir"]

	def emitir_a(self, nota):
		self.emitir(nota.name)
		self.como(self.eu, emissao.processar, nota.name)
		self.entregar_avisos()

	def test_antes_do_cte_o_valor_novo_ja_sai_nele_e_nao_ha_complementar(self):
		v = self.contratado(valor=4400)
		self.assertEqual(self.completada(v), 5180)
		v = self.autorizar(self.carregar(self.ver(v["frete"])))
		nota = self.nota(v)
		self.assertEqual(self.no_xml(self.cte(nota)[0], "vTPrest"), ["5180.00"])
		self.assertEqual(self.no_xml(nota.documentos[-1], "vContrato", "vAdiant", "vParcela"), ["5180.00", "1800.00", "3380.00"])
		self.assertEqual(self.complementos(v), [])
		self.assertEqual([self.parcela(v, FINAL, a)["valor"] for a in (self.eu, self.empresa)], [3380, 3380])

	def test_o_complemento_cancelado_volta_a_esperar_outro_e_o_cancelado_nao_conta(self):
		v, _nome = self.interrompida(valor=4400)
		self.completada(v)
		(complemento,) = self.complementos(v)
		frappe.db.set_value("Nota", complemento.name, "situacao", "Cancelada")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		complementar.conferir()
		outra = self.complementos(v)[-1]
		self.assertEqual((outra.situacao, outra.valor_frete), ("Pronta para emitir", 780))
		self.assertEqual([x["nota"] for x in self.a_emitir(v)], [outra.name])
		self.sem_erro_no_job(v)

	def test_um_dia_antes_do_prazo_o_app_lembra_da_nota_do_complemento(self):
		v, _nome = self.interrompida(valor=4400)
		self.completada(v)
		self.limpar_emails()
		complementar.conferir()
		self.entregar_avisos()
		self.assertNotIn(FALTA_EMITIR, self.avisos_por_email(self.eu))
		with self.freeze_time(add_to_date(now_datetime(), days=2, hours=1)):
			complementar.conferir()
			self.entregar_avisos()
		self.assertIn(FALTA_EMITIR, self.avisos_por_email(self.eu))
		self.assertNotIn(FALTA_EMITIR, self.avisos_por_email(self.empresa))
		self.sem_erro_no_job(v)


class TestValorNovoDividido(ComValorNovo, ComVarias):
	def test_com_duas_entregas_cada_cte_tem_o_seu_complementar_e_a_soma_fecha(self):
		v = self.na_parada(self.contratada(**duas_entregas()), 0)
		original = self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		self.assertEqual(original.situacao, "Autorizada", original.motivo_situacao)
		v = self.seguir(self.ver(v["frete"]))
		self.ocorrer(v)
		valor = self.completada(v, aumento=4)
		self.assertGreater(valor, 6000)
		(complemento,) = self.complementos(v)
		self.assertEqual(flt(sum(e.valor_frete for e in complemento.entregas), 2), flt(valor - 6000, 2))
		self.assertEqual({e.cte_complementado for e in complemento.entregas}, {d.chave for d in self.cte(original)})
		complemento = self.sair(complemento.name, self.eu)
		self.assertEqual(complemento.situacao, "Autorizada", complemento.motivo_situacao)
		pago = sum(flt(x) for nota in (original, complemento) for d in self.cte(nota) for x in self.no_xml(d, "vTPrest"))
		self.assertEqual(flt(pago, 2), valor)
		self.assertEqual(self.parcela(v, FINAL)["valor"], flt(valor - self.do_frete(v, "adiantamento"), 2))


class TestValorDoContratoPorPeriodo(ComValorNovo, ComPeriodo):
	def test_na_estrada_o_valor_do_contrato_nao_desce_abaixo_do_que_esta_no_cte(self):
		frete = self.no_contrato(self.ativo())["frete"]
		self.registrar(frete)
		self.pedagio(frete)
		v = self.seguir(self.autorizar(self.carregar(self.ver(frete))))
		antes = self.do_frete(v, "valor", "adiantamento")
		self.ocorrer(v)
		# O contrato acabou, e com ele a obrigação de levar com o caminhão de lá.
		frappe.db.set_value("Contrato por Periodo", frappe.db.get_value("Frete", frete, "contrato"), {"valor_km": 1, "situacao": "Encerrado"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.outra_placa(eixos=2)
		self.trocar(v)
		self.abrir(frete)
		self.assertEqual(self.do_frete(v, "valor", "adiantamento"), antes)
		self.assertEqual(self.complementos(v), [])


class TestDaTransportadora(ComOutroCaminhao, ComCiotDoApp):
	def entregar_avisos(self):
		pedidos = [c for c in self.enfileirar.call_args_list if c.args and c.args[0] is ciot_gerado.reler]
		super().entregar_avisos()
		for c in pedidos:
			ciot_gerado.reler(c.kwargs["referencia"])

	"""A frota com motorista e o CIOT que o app gera (#113)."""

	def na_estrada(self):
		dono, v, _numero = self.com_ciot()
		quem = dono.dirige
		self.responder(v, quem)
		dele = self.enviar(self.enviar(self.ver(v["frete"], quem), ator=quem), tipo="Saída", ator=quem)
		self.autorizar(v, dono)
		return dono, v, self.seguir(dele, quem)

	def test_o_app_gera_o_ciot_do_caminhao_novo_e_quem_so_dirige_retoma_sem_ver_o_caminho_da_troca(self):
		dono, v, dele = self.na_estrada()
		quem = dono.dirige
		self.ocorrer(dele, ator=quem)
		self.assertFalse(self.ver_ocorrencias(v, quem)["pode_trocar"])
		self.recusa("", quem, ciot.trocar_caminhao, v["frete"], dono.outro, erro=frappe.PermissionError)
		tela = self.como(dono, ciot.trocar_caminhao, v["frete"], dono.outro)
		self.rodar()
		self.pedagio(v["frete"])
		velho, novo = self.linhas(v)
		self.assertEqual((velho[0], novo[0], novo[2]), ("A encerrar", "Registrado", tela["placas"]))
		self.assertNotEqual(velho[1], novo[1])
		self.recusa("só volta a andar", quem, ocorrencia.retomar, v["name"])

		encerrar = self.espiar("encerrar")
		nota = self.nota(v).name
		self.encerrar_como(dono, nota)
		self.rodar()
		encerrar.assert_called_once()  # o do caminhão antigo, com o MDF-e dele
		self.assertEqual([x[0] for x in self.linhas(v)], ["Encerrado", "Registrado"])
		self.emitir_o_mdfe_novo(v, dono)
		self.assertIn(novo[1], self.nota(v).documentos[-1].xml)
		self.assertEqual(self.retomar(v, quem)["situacao"], "Em trânsito")

	def test_caminhao_que_esta_noutra_viagem_nao_assume(self):
		dono, v, dele = self.na_estrada()
		self.a_caminho_com_o_outro(dono)
		self.ocorrer(dele, ator=dono.dirige)
		self.recusa("está em outra Viagem agora", dono, ciot.trocar_caminhao, v["frete"], dono.outro)
		self.assertEqual(frappe.db.get_value("Frete", v["frete"], "placas"), v["placas"])

	def a_caminho_com_o_outro(self, dono):
		"""Outro Frete, com o outro caminhão e outro motorista, já a caminho da coleta."""
		frete = self.aceitar(self.imediato(), dono, veiculo=dono.outro)["name"]
		self.pedagio(frete)
		v, outro = self.ver(frete, dono), self.motorista(dono)
		self.atribuir(v, outro, dono, destinatario=RECEBE)
		self.rodar()
		self.responder(v, outro)
		self.enviar(self.ver(frete, outro), ator=outro)


class TestNoRepasse(ComOutroCaminhao, ComRepasse):
	parado_no_repasse = test_ocorrencia.TestRepasse.parado_no_repasse

	def test_o_tac_troca_de_caminhao_e_o_mdf_e_novo_sai_na_nota_da_transportadora(self):
		pai, v, _nome = self.parado_no_repasse()
		self.outra_placa()
		self.trocar(v)
		self.registrar(v["frete"], OUTRO_CIOT, ator=self.dona)
		self.pedagio(v["frete"], ator=self.dona)
		self.assertNotIn("CIOT", frappe.as_json(self.ver_ocorrencias({"frete": pai})["o_que_fazer"]))
		do_pai = {"name": frappe.db.get_value("Viagem", {"frete": pai})}
		self.recusa("encerra o MDF-e", self.eu, ocorrencia.retomar, v["name"])
		self.encerrar_como(self.dona, self.nota(do_pai).name)
		self.assertEqual(self.nota(do_pai).situacao, "Só CT-e autorizado")
		self.recusa("toca em Emitir", self.eu, ocorrencia.retomar, v["name"])
		self.sair(self.nota(do_pai).name, self.dona)
		self.assertEqual(self.documentos(pai), [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		novo = self.nota(do_pai).documentos[-1]
		self.assertIn(PLACA, novo.xml)
		self.assertIn(OUTRO_CIOT, novo.xml)
		self.assertEqual([m.chave for m in self.nota(v).mdfes_da_transportadora], [novo.chave])  # o TAC baixa o que vale
		self.assertEqual(self.retomar(v)["situacao"], "Em trânsito")
		self.assertEqual(self.do_embarcador(pai)["situacao"], "Em trânsito")

	def terminado_no_caminho(self, **dados):
		pai, v, nome = self.parado_no_repasse(**dados)
		self.recusa("Este Frete é um repasse", self.dona, ocorrencia.transbordar, nome, None)
		self.como(self.dona, ocorrencia.concluir_parcial, nome)
		return pai, v, nome

	def test_terminado_no_caminho_paga_o_tac_sem_a_volta_e_a_viagem_dela_volta_a_atribuir(self):
		pai, v, nome = self.terminado_no_caminho()
		(o,) = self.ver_ocorrencias(v, self.dona)["ocorrencias"]
		self.assertEqual((o["caminho"], o["conta"]["km"], o["conta"]["valor_devido"]), ("Conclusão parcial", 390, 2450))
		self.assertFalse(o["conta"].get("km_da_volta"))
		self.assertEqual((self.do_frete(v, "situacao"), frappe.db.get_value("Frete", pai, "situacao")), ("Concluído", "Contratado"))
		self.assertEqual((self.do_embarcador(pai)["situacao"], self.do_embarcador(pai)["ocorrencias"]), ("A atribuir", []))
		self.assertIn("O TAC saiu", self.avisos_por_email(self.dona))
		self.assertIn("Muda quem leva a sua Carga", self.avisos_por_email(self.empresa))

	def test_sem_a_posicao_a_conta_do_tac_espera_a_transportadora_encerrar_o_mdf_e(self):
		ponto.carregar(ceps_gz(self, GOIANIA, SAO_PAULO, "75700000,-18.170000,-47.940000,500,40,CATALAO,GO,5205109"), *VERSAO)
		pai, v, _nome = self.terminado_no_caminho(posicao=None)
		conta = lambda: self.ver_ocorrencias(v, self.dona)["ocorrencias"][0]["conta"]  # noqa: E731
		ocorrencia.acompanhar()
		self.assertEqual(conta(), {"estado": "A fazer"})
		self.encerrar_como(self.dona, self.nota({"name": frappe.db.get_value("Viagem", {"frete": pai})}).name)
		ocorrencia.acompanhar()
		self.assertEqual((conta()["estado"], conta()["ate_onde"]), ("Feita", "CATALAO/GO, onde o MDF-e foi encerrado"))

	def test_um_caminhao_dela_leva_o_restante_e_o_mdf_e_novo_so_vem_com_o_do_tac_encerrado(self):
		pai, v, _nome = self.terminado_no_caminho()
		volante, dela = self.motorista(self.dona), self.ver(pai, self.dona)
		self.atribuir(dela, volante, self.dona)
		if self.do_banco(dela)[0] == "Aguardando Motorista":
			self.responder(dela, volante)
		self.registrar(pai, OUTRO_CIOT, ator=self.dona if self.abrir(pai, self.dona)["sou_eu"] else self.empresa)
		self.pedagio(pai)
		self.enviar(self.enviar(self.ver(pai, volante), ator=volante), tipo="Saída", ator=volante)
		n = self.nota_do(pai)
		self.assertEqual((n.situacao, n.ligada), ("Autorizada", 1))  # o MDF-e aberto ainda é o do caminhão do TAC
		self.encerrar_como(self.dona, n.name)
		n = self.nota_do(pai)
		self.assertEqual((n.situacao, n.ligada, n.veiculo, n.condutor_cpf, n.ciot), ("Só CT-e autorizado", 0, self.dona.veiculo, volante.cpf, OUTRO_CIOT))
		self.sair(n.name, self.dona)
		notas.reler(self.nota(v).referencia)  # um aviso atrasado da Nota do TAC que saiu não mexe na Viagem dela
		self.assertEqual(self.documentos(pai), [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		self.seguir(self.ver(pai, volante), ator=volante)
		self.assertEqual(self.do_embarcador(pai)["situacao"], "Em trânsito")

	def com_outro_tac(self, outro=None):
		"""O repasse de novo, com a coleta onde o primeiro TAC parou, já fechado com outro."""
		pai, _v, _nome = self.terminado_no_caminho()
		self.recusa("onde o caminhão parou", self.dona, repasse.publicar, pai, 2000, "PIX", 5)
		coleta, entrega = self.paradas()
		coleta.update({"cep": "38400000", "municipio": "Uberlândia", "uf": "MG", "endereco": "Posto da BR-050, km 60", **A_390_KM})
		nova = self.repassar(pai, valor=PISO, paradas=[coleta, entrega])
		self.assertEqual(frappe.db.get_value("Parada da Carga", {"parent": nova["name"], "tipo": "Coleta"}, "endereco"), "Posto da BR-050, km 60")
		outro = outro or self.outro_tac()
		filho = self.aceitar(nova["name"], outro)["name"]
		self.registrar(filho, OUTRO_CIOT, ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		return pai, outro, filho

	def test_outro_tac_leva_o_restante_com_o_mesmo_cte_dela_e_o_mdf_e_do_caminhao_dele(self):
		pai, outro, filho = self.com_outro_tac()
		do_pai = {"name": frappe.db.get_value("Viagem", {"frete": pai})}
		cte = next(d.chave for d in self.nota(do_pai).documentos if d.tipo == "CT-e")
		self.assertEqual(self.do_embarcador(pai)["situacao"], "Subcontratada")
		self.encerrar_como(self.dona, self.nota(do_pai).name)
		self.assertEqual(self.nota(do_pai).situacao, "Encerrada")  # espera a Nota de quem assumiu
		onde = {**A_390_KM, "precisao": 12, "simulada": False}
		self.enviar(self.enviar(self.ver(filho, outro), ator=outro, posicao=onde), tipo="Saída", ator=outro, posicao=onde)
		self.assertEqual(self.nota(do_pai).situacao, "Só CT-e autorizado")
		self.assertEqual(self.nota(do_pai).veiculo, self.do_frete({"frete": filho}, "veiculo"))
		self.emitir_a_dele(self.ver(filho, outro), ator=outro)
		self.sair(self.nota(do_pai).name, self.dona)
		self.assertEqual(self.documentos(pai), [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		novo = self.nota(do_pai).documentos[-1]
		self.assertIn(cte, novo.xml)
		self.assertIn(OUTRO_CIOT, novo.xml)
		self.assertEqual([m.chave for m in self.nota(self.ver(filho, outro)).mdfes_da_transportadora], [novo.chave])
		self.seguir(self.ver(filho, outro), ator=outro)
		self.assertEqual(self.do_embarcador(pai)["situacao"], "Em trânsito")

	def test_com_uma_entrega_o_mesmo_caminhao_tambem_espera_o_mdf_e_velho_ser_encerrado(self):
		pai, _outro, filho = self.com_outro_tac(self.eu)
		onde = {**A_390_KM, "precisao": 12, "simulada": False}
		self.enviar(self.enviar(self.ver(filho), posicao=onde), tipo="Saída", posicao=onde)
		self.assertEqual(self.ver(filho)["nota"]["falta"], ENCERRAMENTO)
		self.presa(filho, self.eu, f"{self.razao()} encerrar a viagem que parou na estrada: espere")
		self.recusa("encerrar o MDF-e", self.eu, viagem.iniciar_trajeto, self.ver(filho)["name"])
		self.encerrar_como(self.dona, self.nota_do(pai).name)
		self.emitir_a_dele(self.ver(filho))
		self.sair(self.nota_do(pai).name, self.dona)
		self.assertEqual(self.documentos(pai), [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("MDF-e", "Autorizado")])
		self.assertIn(OUTRO_CIOT, self.nota_do(pai).documentos[-1].xml)
		self.seguir(self.ver(filho))

	def test_a_espera_onde_o_caminhao_parou_ela_paga_ao_tac_e_nao_cobra_do_embarcador(self):
		pai, outro, filho = self.com_outro_tac()
		onde = {**A_390_KM, "precisao": 12, "simulada": False}
		v = self.enviar(self.ver(filho, outro), ator=outro, posicao=onde)
		with self.daqui_a(hours=9):
			self.enviar(v, tipo="Saída", ator=outro, posicao=onde)
		self.assertEqual([frappe.db.count("Estadia", {"frete": f}) for f in (filho, pai)], [1, 0])


class ComVariasNoRepasse(ComOutroCaminhao, ComVarias):
	"""A carga de várias entregas que parou com um TAC e segue com outro. Goiânia para Uberlândia (10 t), São Paulo (8 t) e Campinas
	(7 t): a de Uberlândia já foi feita, e o caminhão parou em Cristalina."""

	VALOR_DO_PRIMEIRO, VALOR_DO_OUTRO = 5600, 5813.57
	nao_ve, _arquivos, _pela_api_generica = (getattr(test_repasse.TestVazamento, x) for x in ("nao_ve", "_arquivos", "_pela_api_generica"))

	def tres_entregas(self):
		return {
			"paradas": [local("Coleta", "Goiânia", 1, 2), local("Entrega", "Uberlândia", 2, 4), local("Entrega", "São Paulo", 3, 6), local("Entrega", "Campinas", 3, 7)],
			"divisao": [peso(1, 2, 10000), peso(1, 3, 8000), peso(1, 4, 7000)], "valor": VALOR_PAI, "peso_kg": 0,
		}  # fmt: skip

	def repassado_a_caminho(self, dados, mdfe=0, coletas=None):
		"""(Frete da Transportadora, Viagem do primeiro TAC já em trânsito), com os documentos dos dois."""
		pai = self.aceitar(self.publicar(modalidade="Aceite imediato", **dados)["name"], self.dona, valor=VALOR_PAI, veiculo=self.dona.veiculo)["name"]
		filho = self.aceitar(self.repassar(pai, valor=self.VALOR_DO_PRIMEIRO, mdfe_de_quem_leva=mdfe)["name"], valor=self.VALOR_DO_PRIMEIRO)["name"]
		self.registrar(filho, "998877665544", ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		for i in range(coletas or sum(p["tipo"] == "Coleta" for p in dados["paradas"])):
			self.na_parada(self.ver(filho), i)
			dela, dele = (self.notas_da(f)[-1] for f in (pai, filho))
			percurso = "GO" if dados["paradas"][i]["municipio"] == "Brasília" else "MG"
			self.emitir_a(dela, self.dona, percurso=percurso)
			self.emitir_a(frappe.get_doc("Nota", dele.name), percurso=percurso)
			feita = frappe.get_doc("Nota", dele.name) if mdfe else self.sair(dela.name, self.dona)
			self.assertIn("MDF-e", [d.tipo for d in feita.documentos], feita.motivo_situacao)
			v = self.seguir(self.ver(filho))
		return pai, v

	def parar(self, v):
		nome = self.ocorrer(v, posicao=self.onde())["ocorrencias"][0]["name"]
		self.como(self.dona, ocorrencia.concluir_parcial, nome)

	def onde(self, municipio="Cristalina"):
		return {**dict(zip(("latitude", "longitude"), LOCAIS[municipio][3:])), "precisao": 12, "simulada": False}

	def parado(self, feitas=1, mdfe=0):
		pai, v = self.repassado_a_caminho(self.tres_entregas(), mdfe)
		for i in range(1, feitas + 1):
			v = self.entregar(v, i)
		self.parar(v)
		return pai, v

	def do_lugar(self, *entregas, parou="Cristalina"):
		return [local("Coleta", parou, 1, 3), *(local("Entrega", m, 3, 7) for m in entregas)]

	def com_outro_tac(self, pai, *entregas, mdfe=0):
		nova = self.repassar(pai, valor=self.VALOR_DO_OUTRO, paradas=self.do_lugar(*entregas), mdfe_de_quem_leva=mdfe)
		outro = self.outro_tac()
		filho = self.aceitar(nova["name"], outro, valor=self.VALOR_DO_OUTRO)["name"]
		self.registrar(filho, OUTRO_CIOT, ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		return nova, outro, filho

	def valem(self, nota, tipo="MDF-e"):
		"""Os XML que valem agora: o MDF-e encerrado onde o caminhão parou não entra."""
		return self.xmls(frappe.get_doc("Nota", nota.name), tipo)

	def chaves(self, pai):
		"""As chaves dos CT-e da Transportadora, na ordem das entregas, lidas do XML."""
		return [c.find(".//{*}infCte").get("Id")[3:] for n in self.notas_da(pai) for c in self.xmls(n, "CT-e")]

	def os_dois_emitem(self, pai, outro, filho):
		"""O TAC carrega onde o outro parou; ele emite os CT-e dele, e ela, o MDF-e novo."""
		self.na_parada(self.ver(filho, outro), 0, outro)
		(dele,) = self.notas_da(filho)
		if dele.entregas:
			self.emitir_a(dele, outro, percurso="MG")
		else:
			self.emitir_a_dele(self.ver(filho, outro), outro, origem_cod_mun="5206206", destino_cod_mun="3509502")
		return self.sair(self.notas_da(pai)[0].name, self.dona), frappe.get_doc("Nota", dele.name)


class TestVariasNoRepasse(ComVariasNoRepasse):
	def test_o_outro_tac_leva_as_duas_que_faltam_e_os_dois_fretes_chegam_ao_pagamento(self):
		pai, v = self.parado()
		do_pai = self.do_embarcador(pai)
		self.assertEqual([p["situacao"] for p in do_pai["paradas"]], ["Pendente", "Concluída", "Pendente", "Pendente"])
		tela = self.como(self.dona, repasse.abrir, pai)
		self.assertEqual((tela["impedimento"], tela["peso_kg"], [p["municipio"] for p in tela["entregas"]], [p["municipio"] for p in tela["feitas"]]), (None, 15000, ["São Paulo", "Campinas"], ["Uberlândia"]))
		chaves = self.chaves(pai)
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		self.recusa("mesmas entregas que faltam", self.dona, repasse.publicar, pai, self.VALOR_DO_OUTRO, "PIX", 5, paradas=self.do_lugar("Campinas", "São Paulo"))
		self.recusa("mesmas entregas que faltam", self.dona, repasse.publicar, pai, self.VALOR_DO_OUTRO, "PIX", 5, paradas=self.do_lugar("Uberlândia", "São Paulo", "Campinas"))
		self.recusa("na cidade de uma entrega", self.dona, repasse.publicar, pai, self.VALOR_DO_OUTRO, "PIX", 5, paradas=self.do_lugar("São Paulo", "Campinas", parou="Campinas"))

		nova, outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas")
		# Cristalina a São Paulo, 778,5 km; São Paulo a Campinas, 170,1 km.
		self.assertEqual((nova["peso_kg"], nova["distancia_km"]), (15000, 948.6))
		self.assertEqual([(x["coleta"], x["entrega"], x["peso_kg"]) for x in nova["divisao"]], [(1, 2, 8000), (1, 3, 7000)])
		self.assertEqual(flt(sum(x["valor"] for x in nova["divisao"]), 2), self.VALOR_DO_OUTRO)
		self.assertEqual([(p["ordem"], p["municipio"], p["endereco"]) for p in self.ver(filho, outro)["paradas"]], [(1, "Cristalina", "Rua de Cristalina, 1"), (2, "São Paulo", "Rua de São Paulo, 1"), (3, "Campinas", "Rua de Campinas, 1")])

		dela, dele = self.os_dois_emitem(pai, outro, filho)
		ctes = self.valem(dele, "CT-e")
		self.assertEqual([(c.findtext(".//{*}cMunFim"), c.findtext(".//{*}docAnt//{*}chCTe")) for c in ctes], [("3550308", chaves[1]), ("3509502", chaves[2])])
		self.assertEqual([c.findtext(".//{*}cMunFim") for c in self.valem(dela, "CT-e")], ["3170206", "3550308", "3509502"])
		self.assertEqual([float(c.findtext(".//{*}vTPrest")) for c in ctes], [x["valor"] for x in nova["divisao"]])
		(mdfe,) = self.valem(dela)
		self.assertEqual([x.text for x in mdfe.iterfind(".//{*}chCTe")], chaves[1:])  # o já entregue não roda de novo
		self.assertIn(OUTRO_CIOT, etree.tostring(mdfe).decode())
		self.assertEqual([m.chave for m in dele.mdfes_da_transportadora], [mdfe.find(".//{*}infMDFe").get("Id")[4:]])

		volta = self.seguir(self.ver(filho, outro), ator=outro)
		self.assertEqual(self.do_embarcador(pai)["situacao"], "Em trânsito")
		volta = self.entregar(volta, 1, outro)
		self.assertEqual([p["situacao"] for p in self.do_embarcador(pai)["paradas"]], ["Concluída", "Concluída", "Concluída", "Pendente"])
		volta = self.entregar(volta, 2, outro)
		self.assertEqual(volta["situacao"], "Entregue")
		self.assertEqual([frappe.db.get_value("Frete", x, "situacao") for x in (pai, v["frete"], filho)], ["Concluído"] * 3)

		# O canhoto de cada entrega, o do primeiro TAC também, está no Frete do Embarcador, com a foto.
		visto = self.do_embarcador(pai)
		self.assertEqual((visto["situacao"], [bool(p["canhoto"]) for p in visto["paradas"]]), ("Entregue", [False, True, True, True]))
		for p in visto["paradas"][1:]:
			self.como(self.empresa, viagem.foto, p["canhoto"]["name"])
			self.assertTrue(frappe.response.filecontent)
		coleta = frappe.db.get_value("Registro da Parada", {"viagem": v["name"], "parada": v["paradas"][0]["parada"], "tipo": "Chegada"})
		self.recusa("", self.empresa, viagem.foto, coleta, erro=frappe.PermissionError)  # a coleta de quem saiu continua fora

		for frete, recebe, paga, nota in ((pai, self.dona, self.empresa, dela), (filho, outro, self.dona, dele)):
			total = por_referencia.total(nota.referencia)["total"]
			adiantamento = frappe.db.get_value("Frete", frete, "adiantamento")
			for ator in (recebe, paga):
				self.assertEqual(self.parcela({"frete": frete}, FINAL, ator)["valor"], flt(total - adiantamento, 2))
			self.marcar({"frete": frete}, ator=recebe)
			self.assertEqual(frappe.db.get_value("Pagamento do Frete", {"frete": frete, "parcela": FINAL}, "situacao"), "Recebido")

	def test_o_outro_tac_nao_ve_o_valor_da_transportadora_em_lugar_nenhum(self):
		pai, _v = self.parado()
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		nova, outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas")
		dela, dele = self.os_dois_emitem(pai, outro, filho)
		segredos = (*(f for v in (VALOR_PAI, *(e.valor_frete for e in dela.entregas)) for f in formas(v)), pai)
		self.assertIn(formas(dela.entregas[1].valor_frete)[0], frappe.as_json([d.xml for d in dela.documentos]))  # a busca acha o que existe
		self.seguir(self.ver(filho, outro), ator=outro)
		for nome, resposta in {
			"Viagem": self.ver(filho, outro), "Frete": self.como(outro, contratacao.da_carga, nova["name"]), "Carga": self.como(outro, carga.ler, nova["name"]), "CIOT": self.abrir(filho, outro),
			"pagamento": self.como(outro, pagamento.meus), "cancelamento": self.tela({"frete": filho}, outro), "Nota": self.como(outro, emissao.ler, dele.name),
			"Fretes": self.como(outro, contratacao.meus), "Ocorrências": self.ver_ocorrencias({"frete": filho}, outro), "resumo": self.como(outro, resumo.do_mes),
			"avisos": [a.texto for a in self.avisos_do_frete(outro)],
		}.items():  # fmt: skip
			self.nao_ve(resposta, segredos, nome)
		for d in dele.documentos:
			self.nao_ve(d.xml, segredos, "XML")
			self.nao_ve(dacte.html(dele, d), segredos, "DACTE")
		self._pela_api_generica(outro, segredos, {"Frete": pai, "Viagem": frappe.db.get_value("Viagem", {"frete": pai}), "Nota": dela.name}, filho)
		self._arquivos(outro, segredos, dela.name)

	def test_sem_entrega_feita_vai_tudo_e_a_espera_na_entrega_conta_dos_dois_lados(self):
		pai, _v = self.parado(feitas=0)
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		chaves = self.chaves(pai)
		self.assertEqual(self.como(self.dona, repasse.abrir, pai)["feitas"], [])
		nova, outro, filho = self.com_outro_tac(pai, "Uberlândia", "São Paulo", "Campinas")
		self.assertEqual((nova["peso_kg"], len(nova["divisao"])), (25000, 3))
		dela, dele = self.os_dois_emitem(pai, outro, filho)
		self.assertEqual([c.findtext(".//{*}docAnt//{*}chCTe") for c in self.valem(dele, "CT-e")], chaves)
		self.assertEqual(sorted(x.text for m in self.valem(dela) for x in m.iterfind(".//{*}chCTe")), sorted(chaves))
		v = self.na_parada(self.seguir(self.ver(filho, outro), ator=outro), 1, outro, ("Chegada", "Canhoto"))
		with self.daqui_a(hours=9):
			self.na_parada(v, 1, outro, ("Saída",))
		da_entrega = {e.frete: e.parada for e in frappe.get_all("Estadia", {"tipo": "Entrega"}, ["frete", "parada"])}
		self.assertEqual(da_entrega, {pai: self.do_embarcador(pai)["paradas"][1]["parada"], filho: v["paradas"][1]["parada"]})
		self.assertEqual(frappe.db.count("Estadia", {"frete": pai, "tipo": "Coleta"}), 0)

	def test_cancelado_o_repasse_a_entrega_feita_continua_feita_e_outro_tac_pode_levar(self):
		pai, _v = self.parado()
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		feito = [self.do_embarcador(pai)["paradas"][i][c] for i, c in ((1, "situacao"), (1, "canhoto"))]
		self.assertTrue(feito[1])
		_nova, _outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas")
		self.assertEqual(self.do_embarcador(pai)["situacao"], "Subcontratada")
		self.cancelar({"frete": filho}, "Dados da carga errados", ator=self.dona)
		visto = self.do_embarcador(pai)
		self.assertEqual((visto["situacao"], [visto["paradas"][1][c] for c in ("situacao", "canhoto")]), ("A atribuir", feito))
		self.assertEqual([p["situacao"] for p in visto["paradas"]], ["Pendente", "Concluída", "Pendente", "Pendente"])
		tela = self.como(self.dona, repasse.abrir, pai)
		self.assertEqual((tela["impedimento"], [p["municipio"] for p in tela["entregas"]]), (None, ["São Paulo", "Campinas"]))
		self.repassar(pai, valor=self.VALOR_DO_OUTRO, paradas=self.do_lugar("São Paulo", "Campinas"))

	def test_o_embarcador_cancela_e_cada_frete_tem_a_conta_dele(self):
		pai, _v = self.parado()
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		_nova, outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas")
		self.os_dois_emitem(pai, outro, filho)
		v = self.entregar(self.seguir(self.ver(filho, outro), ator=outro), 1, outro)
		self.ocorrer(v, ator=outro, posicao=self.onde("Uberlândia"))
		self.cancelar({"frete": pai})
		contas = {f: frappe.db.get_value("Cancelamento do Frete", {"frete": f}, ["conta", "valor_devido"], as_dict=True) for f in (pai, filho)}
		linhas = {f: [x.valor for x in frappe.get_doc("Frete", f).divisao] for f in (pai, filho)}
		self.assertEqual([c.conta for c in contas.values()], ["Feita", "Feita"])
		self.assertGreaterEqual(contas[pai].valor_devido, flt(sum(linhas[pai][:2]), 2))  # as duas entregas feitas valem inteiras
		self.assertGreaterEqual(contas[filho].valor_devido, linhas[filho][0])
		self.assertLessEqual(contas[pai].valor_devido, VALOR_PAI)

	def test_o_segundo_tac_tambem_para_e_o_terceiro_leva_so_a_ultima(self):
		pai, _v = self.parado()
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		chaves = self.chaves(pai)
		_nova, outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas")
		self.os_dois_emitem(pai, outro, filho)
		v = self.entregar(self.seguir(self.ver(filho, outro), ator=outro), 1, outro)
		nome = self.ocorrer(v, ator=outro, posicao=self.onde())["ocorrencias"][0]["name"]
		self.como(self.dona, ocorrencia.concluir_parcial, nome)
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		nova = self.repassar(pai, valor=self.VALOR_DO_OUTRO, paradas=self.do_lugar("Campinas"))
		self.assertEqual((nova["peso_kg"], nova["divisao"]), (7000, []))
		volta = self.aceitar(nova["name"], self.eu, valor=self.VALOR_DO_OUTRO)["name"]  # o primeiro, com o caminhão consertado
		self.registrar(volta, "555566667777", ator=self.dona)
		self.pedagio(volta, ator=self.dona)
		self.na_parada(self.ver(volta), 0)
		self.assertEqual([n.cte_transportadora for n in self.notas_da(volta)], [chaves[2]])
		visto = self.do_embarcador(pai)
		self.assertEqual([bool(p["canhoto"]) for p in visto["paradas"]], [False, True, True, False])

	def test_um_caminhao_dela_leva_o_resto_e_o_mdf_e_novo_nao_tem_o_ja_entregue(self):
		pai, _v = self.parado()
		chaves = self.chaves(pai)
		volante = self.motorista(self.dona)
		self.atribuir(self.ver(pai, self.dona), volante, self.dona)
		if self.do_banco(self.ver(pai, self.dona))[0] == "Aguardando Motorista":
			self.responder(self.ver(pai, self.dona), volante)
		self.registrar(pai, OUTRO_CIOT, ator=self.dona if self.abrir(pai, self.dona)["sou_eu"] else self.empresa)
		self.pedagio(pai)
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		self.na_parada(self.ver(pai, volante), 0, volante)
		dela = self.sair(self.notas_da(pai)[0].name, self.dona)
		(mdfe,) = self.valem(dela)
		self.assertEqual([x.text for x in mdfe.iterfind(".//{*}chCTe")], chaves[1:])
		self.assertEqual(self.seguir(self.ver(pai, volante), ator=volante)["situacao"], "Em trânsito")

	def test_o_mdf_e_que_era_do_tac_passa_a_ser_dela_sem_o_ja_entregue(self):
		pai, _v = self.parado(mdfe=1)
		chaves = self.chaves(pai)
		_nova, outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas")
		dela, _dele = self.os_dois_emitem(pai, outro, filho)
		(mdfe,) = self.valem(dela)
		self.assertEqual([x.text for x in mdfe.iterfind(".//{*}chCTe")], chaves[1:])
		self.assertEqual(self.seguir(self.ver(filho, outro), ator=outro)["situacao"], "Em trânsito")

	def test_com_o_mdf_e_do_outro_tac_ele_leva_so_os_ct_e_dele(self):
		pai, _v = self.parado()
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		_nova, outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas", mdfe=1)
		dela, dele = self.os_dois_emitem(pai, outro, filho)
		self.assertEqual(self.valem(dela), [])
		(mdfe,) = self.valem(dele)
		self.assertEqual([x.text for x in mdfe.iterfind(".//{*}chCTe")], [d.chave for d in dele.documentos if d.tipo == "CT-e"])
		self.assertEqual(self.seguir(self.ver(filho, outro), ator=outro)["situacao"], "Em trânsito")

	def test_com_o_mdf_e_do_caminhao_que_parou_ainda_aberto_o_outro_tac_nao_sai(self):
		pai, _v = self.parado()
		_nova, outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas")
		self.na_parada(self.ver(filho, outro), 0, outro)
		self.presa(filho, outro, f"{self.razao()} encerrar a viagem que parou na estrada: espere")
		visto = self.ver(filho, outro)
		self.assertEqual((visto["nota"]["autorizada"], visto["nota"]["falta"]), (False, ENCERRAMENTO))
		self.recusa("encerrar o MDF-e", outro, viagem.iniciar_trajeto, visto["name"])
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		self.emitir_a(self.notas_da(filho)[0], outro, percurso="MG")
		self.sair(self.notas_da(pai)[0].name, self.dona)
		self.assertEqual(self.seguir(self.ver(filho, outro), ator=outro)["situacao"], "Em trânsito")

	def test_o_mesmo_tac_com_o_mesmo_caminhao_leva_o_resto_com_o_mdf_e_novo(self):
		self.de_novo_com_o_mesmo(mdfe=0)

	def test_o_mesmo_tac_que_emitia_o_mdf_e_volta_com_o_dela(self):
		"""Com o MDF-e dele ainda aberto a SEFAZ recusaria o dela: 611, mesma placa, tipo de emitente e UF de descarga. Ele encerra antes."""
		self.de_novo_com_o_mesmo(mdfe=1)

	def outra_vez(self, pai, mdfe=0):
		"""O mesmo TAC, com o mesmo caminhão, assume o que falta e carrega."""
		nova = self.repassar(pai, valor=self.VALOR_DO_OUTRO, paradas=self.do_lugar("São Paulo", "Campinas"), mdfe_de_quem_leva=mdfe)
		filho = self.aceitar(nova["name"], self.eu, valor=self.VALOR_DO_OUTRO)["name"]
		self.registrar(filho, OUTRO_CIOT, ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		self.na_parada(self.ver(filho), 0)
		return filho

	def test_o_mesmo_caminhao_nao_sai_com_o_mdf_e_velho_dela_ainda_aberto(self):
		"""O velho tem o CIOT antigo e a entrega já feita."""
		pai, _v = self.parado()
		chaves, (velho, *_outros) = self.chaves(pai), self.valem(self.notas_da(pai)[0])
		filho = self.outra_vez(pai)
		do_tac, da_dona = self.ver(filho)["nota"], self.ver(pai, self.dona)["nota"]
		self.assertEqual([(n["vez"], n["falta"], n["autorizada"]) for n in (do_tac, da_dona)], [("Aguardando a Transportadora", ENCERRAMENTO, False), ("Sua vez", ENCERRAMENTO, False)])
		self.assertIn("encerre no município onde ele parou", da_dona["motivo"])
		self.assertIn(f"Espere {self.razao()} encerrar", do_tac["motivo"])
		self.presa(filho, self.eu, f"{self.razao()} encerrar a viagem que parou na estrada: espere")
		self.recusa("encerrar o MDF-e", self.eu, viagem.iniciar_trajeto, self.ver(filho)["name"])
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		self.emitir_a(self.notas_da(filho)[0], percurso="MG")
		self.sair(self.notas_da(pai)[0].name, self.dona)
		(novo,) = self.valem(self.notas_da(pai)[0])
		self.assertNotEqual(novo.find(".//{*}infMDFe").get("Id"), velho.find(".//{*}infMDFe").get("Id"))
		self.assertEqual([x.text for x in novo.iterfind(".//{*}chCTe")], chaves[1:])
		self.assertIn(OUTRO_CIOT, etree.tostring(novo).decode())
		self.assertEqual(self.seguir(self.ver(filho))["situacao"], "Em trânsito")

	def test_com_a_mesma_placa_o_mdf_e_aberto_do_tac_que_parou_segura_o_dela(self):
		self.preso_ao_aberto_dele(mdfe=0)

	def test_com_a_mesma_placa_o_mdf_e_aberto_do_tac_que_parou_segura_o_outro_dele(self):
		self.preso_ao_aberto_dele(mdfe=1)

	def preso_ao_aberto_dele(self, mdfe):
		pai, antigo = self.parado(mdfe=1)
		filho = self.outra_vez(pai, mdfe)
		visto = self.ver(filho)["nota"]
		self.assertEqual((visto["vez"], visto["falta"], visto["autorizada"]), ("Sua vez", ENCERRAMENTO, False))
		self.assertIn("mesma placa", visto["motivo"])
		da_dona = self.ver(pai, self.dona)["nota"]
		self.assertEqual(da_dona["vez"], "Aguardando quem parou na estrada")
		self.assertIn("Espere ZE DA ESTRADA encerrar", da_dona["motivo"])
		self.presa(filho, self.eu, "encerrar a viagem que parou na estrada: abra a Nota dela")
		(dela,) = self.notas_da(pai)
		self.assertEqual((self.valem(dela), self.valem(self.notas_da(filho)[0])), ([], []))
		self.recusa("encerrar o MDF-e", self.eu, viagem.iniciar_trajeto, self.ver(filho)["name"])
		self.encerrar_como(self.eu, self.notas_da(antigo["frete"])[0].name)
		self.emitir_a(self.notas_da(filho)[0], percurso="MG", **({"averbacao": ""} if mdfe else {}))  # o número é do seguro dela, e chega pelo app
		quem, nota = (self.eu, self.notas_da(filho)[0]) if mdfe else (self.dona, dela)
		feita = self.sair(nota.name, quem)
		self.assertEqual(len(self.valem(feita)), 1, feita.motivo_situacao)
		self.assertEqual(self.seguir(self.ver(filho))["situacao"], "Em trânsito")

	def test_o_caminhao_dela_nao_sai_com_o_mdf_e_do_tac_ainda_aberto(self):
		pai, _v = self.parado()
		volante = self.motorista(self.dona)
		self.atribuir(self.ver(pai, self.dona), volante, self.dona)
		if self.do_banco(self.ver(pai, self.dona))[0] == "Aguardando Motorista":
			self.responder(self.ver(pai, self.dona), volante)
		self.registrar(pai, OUTRO_CIOT, ator=self.dona if self.abrir(pai, self.dona)["sou_eu"] else self.empresa)
		self.pedagio(pai)
		self.na_parada(self.ver(pai, volante), 0, volante)
		visto = self.ver(pai, self.dona)["nota"]
		self.assertEqual((visto["autorizada"], visto["vez"], visto["falta"]), (False, "Sua vez", ENCERRAMENTO))
		self.recusa("encerrar o MDF-e", volante, viagem.iniciar_trajeto, self.ver(pai, volante)["name"])
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		self.sair(self.notas_da(pai)[0].name, self.dona)
		self.assertEqual(self.seguir(self.ver(pai, volante), ator=volante)["situacao"], "Em trânsito")

	def de_novo_com_o_mesmo(self, mdfe):
		pai, v = self.parado(mdfe=mdfe)
		self.encerrar_como(*((self.eu, self.notas_da(v["frete"])[0].name) if mdfe else (self.dona, self.notas_da(pai)[0].name)))
		chaves, filho = self.chaves(pai), self.outra_vez(pai)
		self.emitir_a(self.notas_da(filho)[0], percurso="MG")
		dela = self.sair(self.notas_da(pai)[0].name, self.dona)
		(novo,) = self.valem(dela)
		self.assertEqual([x.text for x in novo.iterfind(".//{*}chCTe")], chaves[1:])
		self.assertIn(OUTRO_CIOT, etree.tostring(novo).decode())
		self.seguir(self.ver(filho))

	def test_de_duas_coletas_a_nota_ja_entregue_nao_segura_o_caminhao(self):
		"""Goiânia para Campinas e Brasília para Uberlândia: duas Notas dela, e só a de Goiânia segue com o outro TAC."""
		pai, v = self.repassado_a_caminho({
			"paradas": [local("Coleta", "Goiânia", 1, 2), local("Coleta", "Brasília", 1, 3), local("Entrega", "Uberlândia", 2, 5), local("Entrega", "Campinas", 3, 7)],
			"divisao": [peso(1, 4, 10000), peso(2, 3, 15000)], "valor": VALOR_PAI, "peso_kg": 0,
		})  # fmt: skip
		self.parar(self.entregar(v, 2))
		for n in self.notas_da(pai):
			self.encerrar_como(self.dona, n.name)
		_nova, outro, filho = self.com_outro_tac(pai, "Campinas")
		_dela, dele = self.os_dois_emitem(pai, outro, filho)
		(de_goiania, _de_brasilia) = self.notas_da(pai)
		(cte,) = self.valem(dele, "CT-e")
		self.assertEqual(cte.findtext(".//{*}docAnt//{*}chCTe"), next(d.chave for d in de_goiania.documentos if d.tipo == "CT-e"))
		volta = self.entregar(self.seguir(self.ver(filho, outro), ator=outro), 1, outro)
		self.assertEqual((volta["situacao"], frappe.db.get_value("Frete", pai, "situacao")), ("Entregue", "Concluído"))

	def test_com_coleta_por_fazer_a_carga_segue_no_caminhao_dela(self):
		self.recusado(1, "Ainda há coleta por fazer")

	def test_a_entrega_de_duas_coletas_segue_no_caminhao_dela(self):
		self.recusado(2, "mais de uma coleta")

	def recusado(self, coletas, motivo):
		"""Goiânia e Anápolis para Campinas, com o caminhão parado depois de `coletas`."""
		pai, v = self.repassado_a_caminho({
			"paradas": [local("Coleta", "Goiânia", 1, 2), local("Coleta", "Anápolis", 1, 3), local("Entrega", "Campinas", 3, 6)],
			"divisao": [peso(1, 3, 10000), peso(2, 3, 15000)], "valor": VALOR_PAI, "peso_kg": 0,
		}, coletas=coletas)  # fmt: skip
		self.parar(v)
		tela = self.como(self.dona, repasse.abrir, pai)
		self.assertIn(motivo, tela["impedimento"])
		self.assertIn("segue num caminhão da Transportadora", tela["impedimento"])
		self.recusa(motivo, self.dona, repasse.publicar, pai, self.VALOR_DO_OUTRO, "PIX", 5, paradas=self.do_lugar("Campinas"))


class TestRecusaNoRepasse(ComVariasNoRepasse, ComRecusa):
	def test_a_carga_recusada_vai_no_mdf_e_dela_para_o_destino_novo(self):
		"""São Paulo é a segunda Parada do TAC e a terceira da Transportadora, que emite o MDF-e."""
		pai, _v = self.parado()
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		_nova, outro, filho = self.com_outro_tac(pai, "São Paulo", "Campinas")
		self.os_dois_emitem(pai, outro, filho)
		chaves = self.chaves(pai)
		v = self.na_parada(self.seguir(self.ver(filho, outro), ator=outro), 1, outro, ("Chegada",))
		self.onde_deixar(self.recusar(v, ator=outro), RIBEIRAO, ator=self.dona)
		self.limpar_emails()
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		self.assertIn("Emita o MDF-e do novo destino", self.avisos_por_email(self.dona))
		(mdfe,) = self.valem(self.sair(self.notas_da(pai)[0].name, self.dona))
		self.assertEqual({d.findtext("{*}cMunDescarga"): [x.text for x in d.iterfind(".//{*}chCTe")] for d in mdfe.iterfind(".//{*}infMunDescarga")}, {"3543402": [chaves[1]], "3509502": [chaves[2]]})
		v = self.na_parada(self.ver(filho, outro), 1, outro, ("Saída",))
		self.assertEqual((v["paradas"][1]["situacao"], v["situacao"]), ("Recusada", "Em trânsito"))
		self.assertEqual(self.entregar(v, 2, outro)["situacao"], "Entregue")


class TestSimplificadoNaEstrada(ComValorNovo, ComVariasNoRepasse):
	"""Um CT-e só para as entregas dentro de Goiás: Anápolis (10 t) e Cristalina (15 t)."""

	def dentro_de_goias(self, **mudancas):
		return {**duas_entregas(), "paradas": [local("Coleta", "Goiânia", 1, 2), local("Entrega", "Anápolis", 2, 4), local("Entrega", "Cristalina", 3, 6)], **mudancas}

	def com_o_unico(self):
		v = self.na_parada(self.contratada(**self.dentro_de_goias()), 0)
		feita = self.emitir_a(self.notas_da(v["frete"])[0], simplificado=1)
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		return self.seguir(self.ver(v["frete"])), feita

	def nfes(self, mdfe):
		return [x.text for x in mdfe.iterfind(".//{*}infMDFe//{*}chNFe")]

	def test_o_frete_que_subiu_nao_grava_de_novo_a_cada_rodada_do_job(self):
		v, _feita = self.com_o_unico()
		self.ocorrer(v)
		valor = self.completada(v, aumento=90)
		self.assertGreater(valor, 6000)
		self.assertEqual(self.complementos(v), [])
		antes = frappe.db.get_value("Frete", v["frete"], ["modified", "complementos"])
		self.assertTrue(frappe.parse_json(antes[1]))
		with patch.object(complementar, "_travar", side_effect=AssertionError("travou o Frete sem ter o que preparar")):
			for _vez in range(2):
				complementar.acompanhar_o_frete(v["frete"])
				frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como o job
		self.assertEqual(frappe.db.get_value("Frete", v["frete"], ["modified", "complementos"]), antes)
		self.assertEqual(self.parcela(v, FINAL)["valor"], flt(valor - self.do_frete(v, "adiantamento"), 2))

	def test_a_nota_que_sumiu_nao_derruba_o_acompanhamento(self):
		v, _feita = self.com_o_unico()
		linha = {"referencia": f"{v['frete']}/c1/1", "original": "outra/1", "grupos": {}, "valor": 1, "emitir_ate": str(now_datetime())}
		frappe.db.set_value("Frete", v["frete"], "complementos", frappe.as_json([linha]))
		complementar.acompanhar_o_frete(v["frete"])
		self.assertEqual(self.complementos(v), [])

	def test_no_repasse_o_cte_do_tac_aponta_o_unico_dela(self):
		pai, filho = self.repassada_com_o_unico()
		(dela,), (dele,) = self.notas_da(pai), self.notas_da(filho)
		(unico,) = self.chaves(pai)
		self.assertEqual({c.findtext(".//{*}docAnt//{*}chCTe") for c in self.valem(dele, "CT-e")}, {unico})
		(mdfe,) = self.valem(dela)
		self.assertEqual({x.text for x in mdfe.iterfind(".//{*}chCTe")}, {unico})
		v = self.seguir(self.ver(filho))
		for i in (1, 2):
			v = self.entregar(v, i)
		self.assertEqual([frappe.db.get_value("Frete", f, "situacao") for f in (pai, filho)], ["Concluído"] * 2)
		self.assertEqual(self.parcela({"frete": pai}, FINAL, self.dona)["valor"], flt(VALOR_PAI - frappe.db.get_value("Frete", pai, "adiantamento"), 2))

	def repassada_com_o_unico(self):
		pai = self.aceitar(self.publicar(modalidade="Aceite imediato", **self.dentro_de_goias(valor=VALOR_PAI))["name"], self.dona, valor=VALOR_PAI, veiculo=self.dona.veiculo)["name"]
		filho = self.aceitar(self.repassar(pai, valor=self.VALOR_DO_PRIMEIRO)["name"], valor=self.VALOR_DO_PRIMEIRO)["name"]
		self.registrar(filho, "998877665544", ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		self.na_parada(self.ver(filho), 0)
		self.emitir_a(self.notas_da(pai)[0], self.dona, simplificado=1)
		self.emitir_a(self.notas_da(filho)[0])
		self.sair(self.notas_da(pai)[0].name, self.dona)
		return pai, filho

	def test_parou_com_o_unico_dela_e_o_outro_tac_leva_so_o_que_falta(self):
		pai, filho = self.repassada_com_o_unico()
		(unico,) = self.chaves(pai)
		antes = self.nfes(self.valem(self.notas_da(pai)[0])[0])
		self.parar(self.entregar(self.seguir(self.ver(filho)), 1))
		self.encerrar_como(self.dona, self.notas_da(pai)[0].name)
		nova = self.repassar(pai, valor=self.VALOR_DO_OUTRO, paradas=self.do_lugar("Cristalina", parou="Brasília"))
		outro = self.outro_tac()
		novo = self.aceitar(nova["name"], outro, valor=self.VALOR_DO_OUTRO)["name"]
		self.registrar(novo, OUTRO_CIOT, ator=self.dona)
		self.pedagio(novo, ator=self.dona)
		self.na_parada(self.ver(novo, outro), 0, outro)
		self.assertEqual([n.cte_transportadora for n in self.notas_da(novo)], [unico])
		dele = self.emitir_a_dele(self.ver(novo, outro), outro, origem_cod_mun="5300108", destino_cod_mun="5206206", percurso="")
		self.assertEqual(self.valem(dele, "CT-e")[0].findtext(".//{*}docAnt//{*}chCTe"), unico)
		(mdfe,) = self.valem(self.sair(self.notas_da(pai)[0].name, self.dona))
		self.assertEqual((len(antes), self.nfes(mdfe)), (2, antes[1:]))
		volta = self.entregar(self.seguir(self.ver(novo, outro), ator=outro), 1, outro)
		self.assertEqual((volta["situacao"], frappe.db.get_value("Frete", pai, "situacao")), ("Entregue", "Concluído"))

	def test_trocou_de_caminhao_com_uma_entregue_e_o_mdf_e_novo_leva_so_as_nfe_que_faltam(self):
		v, feita = self.com_o_unico()
		antes = self.nfes(self.valem(feita)[0])
		v = self.entregar(v, 1)
		self.ocorrer(v, posicao=self.onde("Brasília"))
		self.outra_placa()
		self.trocar(v)
		self.registrar(v["frete"], OUTRO_CIOT)
		self.pedagio(v["frete"])
		self.encerrar_como(self.eu, feita.name)
		feita = self.sair(feita.name, self.eu)
		(mdfe,) = self.valem(feita)
		self.assertEqual((len(antes), self.nfes(mdfe)), (2, antes[1:]))
		self.assertEqual({x.text for x in mdfe.iterfind(".//{*}cMunDescarga")}, {"5206206"})
		self.assertIn(PLACA, etree.tostring(mdfe).decode())
		self.assertEqual([len(self.valem(feita, "CT-e")), self.retomar(v)["situacao"]], [1, "Em trânsito"])
		self.assertEqual(self.entregar(self.ver(v["frete"]), 2)["situacao"], "Entregue")

	def test_cancelado_antes_de_sair_o_cte_unico_e_cancelado_e_nada_fica_a_pagar(self):
		v = self.na_parada(self.contratada(**self.dentro_de_goias()), 0)
		self.emitir_a(self.notas_da(v["frete"])[0], simplificado=1)
		self.cancelar(v)
		(nota,) = self.notas_da(v["frete"])
		self.assertEqual(self.do_frete(v, "situacao"), "Cancelamento pendente")
		self.cancelar_documentos(v)
		self.assertEqual({d.situacao for d in frappe.get_doc("Nota", nota.name).documentos}, {"Cancelado"})
		self.assertEqual(self.do_frete(v, "situacao"), "Cancelado")

	def test_cancelado_com_uma_entregue_a_conta_paga_a_parte_dela_no_cte_unico(self):
		v, _feita = self.com_o_unico()
		v = self.entregar(v, 1)
		self.ocorrer(v, posicao=self.onde("Anápolis"))
		self.cancelar(v)
		conta = frappe.db.get_value("Cancelamento do Frete", {"frete": v["frete"]}, ["conta", "valor_devido"], as_dict=True)
		self.assertEqual(conta.conta, "Feita")
		partes = [x.valor for x in frappe.get_doc("Frete", v["frete"]).divisao]
		self.assertGreaterEqual(conta.valor_devido, partes[0])
		self.assertLessEqual(conta.valor_devido, sum(partes))


class TestTransbordo(ComOutroCaminhao, ComMotorista):
	def restante(self, nome, ator=None):
		return self.como(ator or self.empresa, ocorrencia.restante, nome)

	def do_lugar(self):
		"""A coleta onde o caminhão parou, e a mesma entrega."""
		return self.paradas(
			cep="38400-000", municipio="Uberlândia", uf="MG", endereco="BR-050, km 70, posto", latitude=A_390_KM["latitude"], longitude=A_390_KM["longitude"],
		)  # fmt: skip

	def transbordar(self, nome, ator=None, **dados):
		return self.publicar(ator, **{"transbordo": nome, "paradas": self.do_lugar(), "modalidade": "Aceite imediato", **dados})

	def test_transbordo_cria_frete_novo_e_paga_o_trecho_feito(self):
		v, nome = self.interrompida()
		self.assertTrue(self.ver_ocorrencias(v)["ocorrencias"][0]["pode_transbordar"])
		tela = self.restante(nome)
		self.assertEqual((tela["produto"], tela["peso_kg"], tela["entrega"]["municipio"], tela["impedimento"]), ("Arroz em sacas", 25000, "São Paulo", None))
		nova = self.transbordar(nome)
		self.assertEqual((nova["situacao"], nova["municipio_origem"], nova["municipio_destino"], nova["transbordo"]), ("Publicada", "Uberlândia", "São Paulo", True))
		self.assertEqual(self.do_frete(v, "situacao"), "Concluído")
		(o,) = self.ver_ocorrencias(v)["ocorrencias"]
		self.assertEqual((o["caminho"], o["transbordo"], o["pode_transbordar"], o["conta"]["km"]), ("Conclusão parcial", nova["name"], False, 390))
		self.assertEqual(o["conta"]["valor_devido"], 3000)  # metade de R$ 6.000,00, como na conclusão parcial
		self.assertEqual([c[1] for c in self.ciots(v)], ["A encerrar"])
		self.assertIn("A Viagem terminou no caminho", self.avisos_por_email(self.eu))
		self.assertIn("encerra o MDF-e no município", " ".join(self.ver_ocorrencias(v, self.eu)["o_que_fazer"]))

		dono = self.transportadora(1)
		quem = self.motorista(dono)
		frete = self.aceitar(nova["name"], dono, veiculo=dono.veiculo)["name"]
		self.registrar(frete, OUTRO_CIOT)
		self.pedagio(frete)
		segunda = self.assumir(self.ver(frete, dono), quem, dono)
		onde = {**A_390_KM, "precisao": 12, "simulada": False}
		segunda = self.enviar(self.enviar(segunda, ator=quem, posicao=onde), tipo="Saída", ator=quem, posicao=onde)
		self.assertIn("redespacho", frappe.get_all("E-mail Simulado", {"destino": dono.email, "assunto": "A Nota está pronta para conferir"}, pluck="texto")[0])
		with self.assertRaisesRegex(frappe.ValidationError, "autorizados"):  # a carga só anda com os documentos novos
			self.seguir(segunda, quem)
		frappe.db.rollback()
		self.autorizar(segunda, dono, origem_cod_mun="3170206", origem_municipio="Uberlândia", origem_uf="MG", percurso="")
		self.assertEqual(self.docs(segunda), [("CT-e", "Autorizado"), ("MDF-e", "Autorizado")])
		self.assertNotEqual(self.nota(segunda).documentos[0].chave, self.nota(v).documentos[0].chave)
		self.assertEqual(self.seguir(segunda, quem)["situacao"], "Em trânsito")

	def test_depois_da_conclusao_parcial_ainda_da_para_passar_o_restante_uma_vez_so(self):
		v, nome = self.interrompida()
		self.concluir(nome)
		self.assertTrue(self.ver_ocorrencias(v)["ocorrencias"][0]["pode_transbordar"])
		self.transbordar(nome)
		self.recusa("já foi publicado", self.empresa, *self.pedido(nome))
		self.assertEqual(frappe.db.count("Carga", {"transbordo_de": v["frete"]}), 1)

	def pedido(self, nome, **dados):
		return (lambda: carga.publicar(**self.dados(**{"transbordo": nome, "paradas": self.do_lugar(), **dados})),)

	def test_o_que_nao_e_o_restante_da_carga_nao_passa_e_a_viagem_continua_parada(self):
		v, nome = self.interrompida()
		for dados in ({"ncm": "2523.29.10"}, {"peso_kg": 26000}, {"paradas": [self.do_lugar()[0], {**self.do_lugar()[1], "cep": "13010-000", "municipio": "Campinas"}]}):
			self.recusa("mesma carga à mesma entrega", self.empresa, *self.pedido(nome, **dados))
		self.recusa("piso", self.empresa, *self.pedido(nome, valor=2000))
		self.recusa("Só uma Empresa publica", self.eu, *self.pedido(nome), erro=frappe.PermissionError)
		self.recusa("Só o Gestor", self.eu, ocorrencia.restante, nome, erro=frappe.PermissionError)
		self.assertEqual((self.do_frete(v, "situacao"), self.do_banco(v, "situacao")), ("Em execução", "Interrompida"))
		self.assertEqual(frappe.db.count("Carga", {"transbordo_de": v["frete"]}), 0)

	def test_levaram_a_carga_ou_o_caminhao_seguiu_nao_ha_o_que_passar(self):
		v, nome = self.interrompida(tipo="Roubo ou furto")
		self.assertFalse(self.ver_ocorrencias(v)["ocorrencias"][0]["pode_transbordar"])
		self.recusa("Levaram a carga", self.empresa, *self.pedido(nome))
		v, nome = self.interrompida_de_novo(v)
		self.recusa("não está mais parada", self.empresa, *self.pedido(nome))

	def interrompida_de_novo(self, v):
		self.retomar(v)
		tela = self.ocorrer(v, tipo="Pane")
		nome = next(o["name"] for o in tela["ocorrencias"] if o["tipo"] == "Pane")
		self.retomar(v)
		return v, nome


class TestExterno(ComOutroCaminhao, ComExterno):
	def test_no_externo_a_troca_na_estrada_so_lembra_e_nao_prende(self):
		v = self.seguir(self.carregar(self.em_viagem()))
		nome = self.ocorrer(v)["ocorrencias"][0]["name"]
		self.assertIn("não tem Transbordo", self.como(self.eu, ocorrencia.restante, nome)["impedimento"])
		self.segundo_caminhao()
		tela = self.como(self.eu, ciot.trocar_caminhao, v["frete"], self.eu.segundo)
		self.assertEqual((tela["placas"], tela["faltam"]), (PLACA, ["CIOT"]))
		self.assertEqual(self.retomar(v)["situacao"], "Em trânsito")


class TestVariasNoExterno(ComVariasNoRepasse):
	do_externo, externo, em_viagem = ComExterno.do_externo, ComExterno.externo, ComExterno.em_viagem

	def test_trocou_de_caminhao_com_uma_entregue_e_o_mdf_e_novo_leva_so_o_cte_que_falta(self):
		dados = duas_entregas()
		dados["paradas"][1] = local("Entrega", "São Paulo", 2, 4)
		v = self.na_parada(self.em_viagem(**dados), 0)
		feita = self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		ctes = [d.chave for d in feita.documentos if d.tipo == "CT-e"]
		v = self.entregar(self.seguir(self.ver(v["frete"])), 1)
		self.ocorrer(v, posicao=self.onde("São Paulo"))
		self.outra_placa()
		self.assertEqual(self.trocar(v)["faltam"], ["CIOT"])
		self.assertEqual(self.retomar(v)["situacao"], "Em trânsito")  # no externo o app só lembra, e a Nota segue esperando
		self.registrar(v["frete"], OUTRO_CIOT, self.eu)
		self.evento(v, "Encerrar", local=EM_SAO_PAULO)
		feita = self.sair(feita.name, self.eu)
		(mdfe,) = self.valem(feita)
		self.assertEqual([x.text for x in mdfe.iterfind(".//{*}chCTe")], ctes[1:])
		self.assertEqual((mdfe.findtext(".//{*}veicTracao/{*}placa"), mdfe.findtext(".//{*}CIOT"), mdfe.findtext(".//{*}cMunDescarga")), (PLACA, OUTRO_CIOT, "3509502"))
		self.assertEqual([d.chave for d in feita.documentos if (d.tipo, d.situacao) == ("CT-e", "Autorizado")], ctes)  # os CT-e continuam os mesmos
		self.assertEqual((self.entregar(self.ver(v["frete"]), 2)["situacao"], self.situacao("Frete", v["frete"])), ("Entregue", "Concluído"))
