"""Rejeições em linguagem simples (#59), no Simulado: o caminhoneiro lê o motivo, corrige e reenvia com o mesmo
número; com o autorizador fora, a Nota fica pendente e o app tenta de novo sozinho, sem desvio."""

from datetime import timedelta

import frappe
from frappe.utils import add_to_date, now_datetime

from rota.emissor import autorizadores, emissao, liberacao, nfse, rejeicoes
from rota.emissor.test_emissao import Emissao
from rota.nucleo import adaptadores, alertas, certificado

TRAVESSAO = "\u2014"


class TestTabela(Emissao):
	def test_cada_codigo_tem_o_texto_do_moc_e_uma_explicacao_simples(self):
		self.assertTrue(rejeicoes.VERSAO)
		for tipo, codigos in rejeicoes.TABELA.items():
			for cstat, (regra, moc, simples) in codigos.items():
				self.assertTrue(regra, cstat)
				if tipo == "NFS-e":  # o Emissor Nacional usa os códigos da Receita, como E0718
					self.assertRegex(cstat, r"^E\d{4}$")
				else:
					self.assertRegex(cstat, r"^\d{3}$")
					self.assertTrue(moc.startswith("Rejeição: "), (tipo, cstat))
				self.assertNotIn(TRAVESSAO, simples)
				self.assertNotEqual(simples, moc)

	def test_nenhuma_explicacao_cita_o_caminho_fechado(self):
		for tipo, codigos in rejeicoes.TABELA.items():
			for cstat, (_regra, _moc, simples) in codigos.items():
				if cstat == "916":  # manda refazer o vínculo: só sai para quem emite pelo caminho da CNTA aberto
					continue
				self.assertNotRegex(str(simples), r"CNTA|PAA|\bPES\b|[Vv]ínculo|vinculad", (tipo, cstat))

	def test_o_falso_dos_autorizadores_simula_as_rejeicoes_da_spec(self):
		# Lista da spec #51; 204 é absorvido pelo adaptador (consulta), 457 foi revogado no MOC do MDF-e e o
		# 992 não está no MOC: ver o comentário no ticket.
		do_cte = {"203", "521", "539", "746", "912", "916"}
		do_mdfe = {"203", "233", "234", "301", "302", "303", "521", "539", "663", "684", "698", "699", "746", "912", "916"}
		for simulador, codigos in ((autorizadores.SimuladoCTe, do_cte), (autorizadores.SimuladoMDFe, do_mdfe)):
			for cstat in codigos:
				self.assertIn(f"Rejeição {cstat}", simulador.respostas)
		self.assertIn(rejeicoes.FORA_DO_AR, autorizadores.SimuladoCTe.respostas)
		self.assertIn(rejeicoes.FORA_DO_AR, autorizadores.SimuladoMDFe.respostas)
		self.assertIn(rejeicoes.FORA_DO_AR, nfse.Simulado.respostas)
		self.assertIn(f"Rejeição {nfse.SEM_PROCURACAO}", nfse.Simulado.respostas)

	def test_o_mesmo_codigo_explica_conforme_o_documento(self):
		self.assertIn("seguro", rejeicoes.explicar("MDF-e", "699", "x"))
		self.assertNotIn("seguro", rejeicoes.explicar("CT-e", "699", "x"))
		self.assertEqual(rejeicoes.explicar("CT-e", "998", "Rejeição: algo novo"), "998: Rejeição: algo novo")


class TestRejeicao(Emissao):
	def escolher(self, integracao, resposta):
		adaptadores.escolher_resposta(integracao, resposta)
		frappe.db.commit()  # nosemgrep
		if resposta == rejeicoes.FORA_DO_AR:  # não volta sozinha para a padrão
			padrao = adaptadores.simulador(integracao).respostas[0]
			self.addCleanup(lambda: (adaptadores.escolher_resposta(integracao, padrao), frappe.db.commit()))  # nosemgrep: frappe-manual-commit  # limpeza do teste

	def test_cada_resposta_do_autorizador_conta_na_taxa_de_rejeicao_dos_alertas(self):
		frappe.cache.delete_keys(alertas._CHAVE)
		self.escolher("autorizador_cte", "Rejeição 746")
		self.emitir_e_processar(self.nova_nota())
		self.assertEqual(alertas.contagem(), (1, 1))  # o CT-e rejeitado; o MDF-e nem saiu

		self.emitir_e_processar(self.nova_nota())
		self.assertEqual(alertas.contagem(), (3, 1))  # CT-e e MDF-e autorizados

	def test_rejeicao_reenvia_o_mesmo_numero(self):
		self.escolher("autorizador_cte", "Rejeição 746")

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Rejeitada")
		self.assertTrue(nota.motivo_situacao.startswith("746: "))
		self.assertIn("Quem paga o frete", nota.motivo_situacao)  # aponta o campo, sem o texto da SEFAZ
		self.assertNotIn("Rejeição:", nota.motivo_situacao)
		erros = self.como(self.eu, emissao.ler, nota.name)["campos_com_erro"]
		self.assertEqual(erros, [{"campo": "toma", "texto": rejeicoes.TABELA["CT-e"]["746"][2]}])
		cte = self.documento(nota, "CT-e")
		numero, chave = cte.numero, cte.chave
		self.assertEqual(cte.situacao, "Rejeitado")
		auditado = frappe.get_last_doc("Evento de Auditoria", {"acao": "Documento rejeitado", "referencia_nome": nota.name})
		self.assertIn(rejeicoes.VERSAO, auditado.mudanca)

		self.como(self.eu, emissao.salvar, nota=nota.name, valor_frete=1600)  # a Nota volta para edição
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(nota.name)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		cte = self.documento(nota, "CT-e")
		self.assertEqual((cte.numero, cte.chave, cte.situacao), (numero, chave, "Autorizado"))
		self.assertIn("<vTPrest>1600.00</vTPrest>", cte.xml)  # o XML novo, com a correção
		self.assertEqual(frappe.db.get_value("Envio Simulado", chave, "envios"), 2)
		self.assertEqual(self.emitente().ultimo_numero_cte, numero)

	def saida(self, nota):
		return self.como(self.eu, emissao.ler, nota.name)["o_que_resolve"]

	def test_a_recusa_diz_o_que_resolve_quando_nao_e_dado_da_nota(self):
		for tipo, codigos in rejeicoes.O_QUE_RESOLVE.items():
			self.assertLessEqual(set(codigos), set(rejeicoes.TABELA[tipo]))
			self.assertFalse(set(codigos) & set(rejeicoes.CAMPOS.get(tipo, {})))  # ou é dado da Nota, ou não é
		for cstat, resolve in (("203", {"tipo": "liberacao"}), ("539", {"tipo": "emitir"}), ("746", None)):
			with self.subTest(cstat=cstat):
				self.escolher("autorizador_cte", f"Rejeição {cstat}")
				nota = self.emitir_e_processar(self.nova_nota())
				self.assertEqual(nota.situacao, "Rejeitada")
				self.assertEqual(self.saida(nota), resolve)
				if cstat == "203":  # confirmada a liberação, falta só emitir de novo
					self.como(self.eu, liberacao.confirmar, nota.name)
					self.assertEqual(self.saida(nota), {"tipo": "emitir"})

	def test_a_recusa_do_cadastro_da_sefaz_leva_a_quem_corrige(self):
		"""Só a SEFAZ sabe do cadastro: a inscrição do emitente se corrige no cadastro dele, e a do cliente, no campo dela."""
		for cstat, resolve, campo in (
			("230", {"tipo": "emitente"}, None), ("421", None, "remetente.ie"), ("232", None, "destinatario.ie"), ("999", {"tipo": "emitir"}, None),
		):  # fmt: skip
			with self.subTest(cstat=cstat):
				self.escolher("autorizador_cte", f"Rejeição {cstat}")
				nota = self.emitir_e_processar(self.nova_nota())
				self.assertEqual(nota.situacao, "Rejeitada")
				lida = self.como(self.eu, emissao.ler, nota.name)
				self.assertEqual((lida["o_que_resolve"], [e["campo"] for e in lida["campos_com_erro"]]), (resolve, [campo] if campo else []))

	def test_com_mdfe_aberto_o_que_resolve_e_a_viagem_aberta(self):
		self.escolher("autorizador_mdfe", "Rejeição 611")
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertEqual(self.saida(nota), {"tipo": "emitir"})  # a viagem aberta é de outro sistema

		aberta = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(aberta.situacao, "Autorizada", aberta.motivo_situacao)
		self.assertEqual(self.saida(nota), {"tipo": "viagem", "nota": aberta.name})
		self.assertIsNone(self.saida(aberta))
		self.encerrada(aberta.name)
		self.assertEqual(self.saida(nota), {"tipo": "emitir"})

	def test_mdfe_rejeitado_explica_o_campo_e_reenvia_o_mesmo_numero(self):
		self.escolher("autorizador_mdfe", "Rejeição 663")

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertIn("Percurso", nota.motivo_situacao)
		self.assertEqual([e["campo"] for e in self.como(self.eu, emissao.ler, nota.name)["campos_com_erro"]], ["percurso"])
		numero = self.documento(nota, "MDF-e").numero
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.numero for d in nota.documentos if d.tipo == "MDF-e"], [numero])

	def test_numero_ja_usado_em_outro_cte_passa_ao_proximo(self):
		self.como(self.eu, certificado.salvar_emitente, serie_cte=3, ultimo_numero_cte=41)
		self.escolher("autorizador_cte", "Rejeição 539")

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Rejeitada")
		self.assertIn("próximo número", nota.motivo_situacao)
		self.assertEqual(self.documento(nota, "CT-e").numero, 42)
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		ctes = [(d.numero, d.situacao) for d in nota.documentos if d.tipo == "CT-e"]
		self.assertEqual(ctes, [(42, "Rejeitado"), (43, "Autorizado")])
		self.assertEqual(self.emitente().ultimo_numero_cte, 43)
		na_tela = [d["numero"] for d in self.como(self.eu, emissao.ler, nota.name)["documentos"] if d["tipo"] == "CT-e"]
		self.assertEqual(na_tela, [43])  # com o recusado junto, o cartão do CT-e autorizado dizia Recusado

	def test_autorizador_fora_nota_pendente_com_reenvio_exponencial_sem_desvio(self):
		self.escolher("autorizador_cte", rejeicoes.FORA_DO_AR)
		inicio = now_datetime()

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Emitindo")
		self.assertIn("tenta de novo sozinho", nota.motivo_situacao)
		cte = self.documento(nota, "CT-e")
		chave, numero = cte.chave, cte.numero
		self.assertEqual(cte.situacao, "Enviado")
		self.assertFalse([d for d in nota.documentos if d.tipo == "MDF-e"])
		esperas = [self.espera(nota, inicio)]

		for _rodada in range(2):
			self.enfileirar.reset_mock()
			emissao.reenviar_pendentes()
			self.enfileirar.assert_not_called()  # ainda não chegou a hora
			frappe.db.set_value("Nota", nota.name, "reenviar_em", add_to_date(now_datetime(), minutes=-1))
			frappe.db.commit()  # nosemgrep
			emissao.reenviar_pendentes()
			self.enfileirar.assert_called_with(
				emissao.processar, queue="short", nota=nota.name, job_id=f"nota-{nota.name}", deduplicate=True,
			)  # fmt: skip
			inicio = now_datetime()
			emissao.processar(nota.name)
			nota = frappe.get_doc("Nota", nota.name)
			self.assertEqual(nota.situacao, "Emitindo")
			esperas.append(self.espera(nota, inicio))
		self.assertEqual(esperas, [2, 4, 8])  # o intervalo dobra a cada rodada sem resposta

		self.escolher("autorizador_cte", "Autorizar")  # o autorizador voltou
		frappe.db.set_value("Nota", nota.name, "reenviar_em", add_to_date(now_datetime(), minutes=-1))
		emissao.processar(nota.name)
		nota = frappe.get_doc("Nota", nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertIsNone(nota.reenviar_em)
		cte = self.documento(nota, "CT-e")
		self.assertEqual((cte.chave, cte.numero, len(nota.documentos)), (chave, numero, 2))  # o mesmo CT-e

	def test_emissor_nacional_fora_deixa_a_nfse_pendente(self):
		self.escolher("emissor_nacional", rejeicoes.FORA_DO_AR)
		with self.subTest("o simulador não responde nem à consulta"):
			simulador = nfse.Simulado("emissor_nacional")
			with self.assertRaises(autorizadores.SemResposta):
				simulador.autorizar("chave", "<xml/>")
			with self.assertRaises(autorizadores.SemResposta):
				simulador.consultar("chave")

	def test_nfe_que_a_sefaz_nao_acha_ou_cancelada_volta_para_o_campo_da_chave_com_a_nota_guardada(self):
		for cstat, texto in (("661", "não achou esta NF-e"), ("662", "outra chave"), ("652", "cancelada")):
			with self.subTest(cstat=cstat):
				self.escolher("autorizador_cte", f"Rejeição {cstat}")
				nota = self.emitir_e_processar(self.nova_nota())
				self.assertEqual(nota.situacao, "Rejeitada")
				self.assertIn(texto, nota.motivo_situacao)
				self.assertTrue(nota.nfes and nota.valor_frete)
				[erro] = self.como(self.eu, emissao.ler, nota.name)["campos_com_erro"]
				self.assertEqual((erro["campo"], texto in erro["texto"]), ("nfes", True))
		motivo = f"Rejeição: NFe inexistente na base de dados da SEFAZ [chNFe:{'3' * 25}000001234{'3' * 10}] [nItem:1]"
		self.assertTrue(rejeicoes.explicar("CT-e", "661", motivo).endswith("É a NF-e número 1234."))

	def espera(self, nota, inicio):
		minutos = (nota.reenviar_em - inicio) / timedelta(minutes=1)
		return round(minutos)

	def test_rejeicao_sem_campo_conhecido_fica_fora_dos_campos_com_erro(self):
		nota = self.nova_nota()
		doc = frappe.get_doc("Nota", nota)
		doc.motivo_situacao = "998: motivo"
		doc.append("documentos", {"tipo": "CT-e", "situacao": "Rejeitado", "cstat": "998"})
		self.assertEqual(emissao._campos_com_erro(doc, []), [])
		for tipo, campos in rejeicoes.CAMPOS.items():  # todo cStat com campo tem explicação, e o campo existe na Nota
			self.assertLessEqual(campos.keys(), rejeicoes.TABELA[tipo].keys())
			self.assertTrue(all(frappe.get_meta("Nota").has_field(c) or c in ("remetente.ie", "destinatario.ie") for c in campos.values()), tipo)
