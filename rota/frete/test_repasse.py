"""O repasse do Frete a um TAC (#114), como as três pessoas logadas: o Embarcador, a Transportadora e o TAC.

Banco e Emissor de verdade, com o autorizador, o servidor de rota e a ANTT simulados. `VALOR_PAI` e `VALOR_FILHO` são números
que não aparecem em mais nenhum lugar: achar um deles do lado errado é vazamento.
"""

import io
import json
import zipfile

import frappe

from rota.emissor import dacte, emissao, notas, subcontratacao
from rota.frete import atribuicao, avaliacao, carga, contratacao, estadia, pagamento, recebedor, repasse, reputacao, resumo, viagem
from rota.frete.test_cancelamento import ComCancelamento
from rota.frete.test_ciot import CIOT
from rota.frete.test_ciot_gerado import ComCiotDoApp
from rota.frete.test_entrega import DESTINATARIO, nfe
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import COLETA, ENTREGA
from rota.nucleo.doctype.apolice import apolice

VALOR_PAI, VALOR_FILHO = 7317.71, 4611.33
CIOT_DO_TAC = "998877665544"
NOTAS = {"pontualidade": 5, "cuidado_com_a_carga": 5, "comunicacao": 5}
SEGURO = {"seguradora": "SEGURADORA DA DONA", "seguradora_cnpj": "55666777000181", "apolice": "APOL-DONA"}


def formas(valor):
	"""O mesmo valor como o banco, a tela e o XML escrevem."""
	inteiro, centavos = f"{valor:.2f}".split(".")
	return (f"{inteiro}.{centavos}", f"{inteiro[:-3]}.{inteiro[-3:]},{centavos}", f"{inteiro},{centavos}")


class ComRepasse(ComCancelamento, ComMotorista):
	"""O Embarcador (`empresa`), a Transportadora (`dona`), com 4 caminhões e o seguro da carga, e o TAC (`eu`)."""

	def setUp(self):
		super().setUp()
		self.com_a_tabela_de_cep()
		self.dona = self.transportadora(4)
		apolice.salvar("empresa", self.dona.empresa, dict(SEGURO))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Apolice", {"empresa": ["is", "set"]})
		super().tearDown()

	def do_pai(self, **dados):
		"""O Frete da Transportadora, ainda sem quem dirija."""
		carga_ = self.imediato(valor=VALOR_PAI, **dados)
		return self.aceitar(carga_, self.dona, valor=VALOR_PAI, veiculo=self.dona.veiculo)["name"]

	def repassar(self, frete, ator=None, **dados):
		dados = {"valor": VALOR_FILHO, "forma_de_pagamento": "PIX", "prazo_dias_uteis": 5, "modalidade": "Aceite imediato", "adiantamento": 1000, **dados}
		doc = self.como(ator or self.dona, repasse.publicar, frete, **dados)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return doc

	def fechado_com_o_tac(self, documentos=True, **dados):
		"""(Frete pai, Viagem do TAC): repassado e aceito, com o CIOT e o Vale-Pedágio que a Transportadora informou."""
		pai = self.do_pai()
		filho = self.aceitar(self.repassar(pai, **dados)["name"], valor=VALOR_FILHO)["name"]
		if documentos:
			self.registrar(filho, CIOT_DO_TAC, ator=self.dona)
			self.pedagio(filho, ator=self.dona)
		self.limpar_emails()
		return pai, self.ver(filho)

	def do_embarcador(self, pai):
		return self.ver(pai, self.empresa)

	def emitir_a_dela(self, pai, **mudancas):
		v = self.ver(pai, self.dona)
		nota = self.completar(v, self.dona, **mudancas)
		self.assertEqual(nota["pendencias"], [])
		return self.sair(nota["name"], self.dona)

	def emitir_a_dele(self, v, ator=None, **mudancas):
		"""O TAC informa as NF-e e as pontas; a Transportadora já veio como Tomador."""
		nota = self.nota(v)
		tomador = {k: x for k, x in nota.participante("Tomador").as_dict().items() if k in ("papel", "documento", "ie", "nome", "logradouro", "numero", "bairro", "cod_mun", "municipio", "uf", "cep") and x}
		tomador = {"logradouro": "Rua Ficticia", "numero": "1", "bairro": "Centro", "cod_mun": "5208707", "municipio": "Goiânia", "uf": "GO", "cep": "74000000", **tomador}
		from rota.emissor.test_emissao import nota_completa

		seguro = {c: nota.get(c) for c in ("seguradora", "seguradora_cnpj", "apolice", "averbacao")}
		nota = self.completar(v, ator, participantes=[*nota_completa()["participantes"], tomador], **{**seguro, **mudancas})
		self.assertEqual(nota["pendencias"], [])
		return self.sair(nota["name"], ator or self.eu)

	def sair(self, nota, ator):
		"""Toca em Emitir, o worker fala com o autorizador simulado e os avisos chegam aos dois lados."""
		self.emitir(nota, ator)
		self.como(ator, emissao.processar, nota)
		self.entregar_avisos()
		return frappe.get_doc("Nota", nota)

	def documentos(self, frete):
		return [(d.tipo, d.situacao) for d in self.nota({"name": frappe.db.get_value("Viagem", {"frete": frete})}).documentos]

	def nota_do(self, frete):
		return self.nota({"name": frappe.db.get_value("Viagem", {"frete": frete})})


class TestPublicar(ComRepasse):
	def test_o_piso_do_repasse_e_o_dele_mesmo_com_o_pai_menor(self):
		carga_ = self.imediato()  # o pai paga o piso de 3 eixos
		pai = self.aceitar(carga_, self.dona, veiculo=self.dona.veiculo)["name"]
		tela = self.como(self.dona, repasse.abrir, pai)
		self.assertIsNone(tela["impedimento"])
		self.assertIn("mesmo que o Embarcador ainda não tenha pago", tela["avisos"][0])
		self.recusa("piso", self.dona, repasse.publicar, pai, valor=PISO, forma_de_pagamento="PIX", prazo_dias_uteis=5, eixos=5)
		doc = self.repassar(pai, valor=6300, eixos=5)
		self.assertGreater(doc["piso"], PISO)
		self.assertGreater(doc["valor"], frappe.db.get_value("Frete", pai, "valor"))

	def test_so_a_transportadora_repassa_com_o_seguro_e_antes_de_ter_motorista(self):
		pai = self.do_pai()
		dados = {"valor": VALOR_FILHO, "forma_de_pagamento": "PIX", "prazo_dias_uteis": 5}
		for ator in (self.empresa, self.eu):
			self.recusa("", ator, repasse.publicar, pai, **dados, erro=frappe.PermissionError)
		frappe.db.delete("Apolice", {"empresa": self.dona.empresa})
		self.recusa("seguro da carga", self.dona, repasse.publicar, pai, **dados)
		apolice.salvar("empresa", self.dona.empresa, dict(SEGURO))
		self.repassar(pai)
		self.recusa("já está repassado", self.dona, repasse.publicar, pai, **dados)

	def test_com_o_repasse_no_mural_ela_nao_poe_motorista_ate_retirar(self):
		pai = self.do_pai()
		doc = self.repassar(pai)
		volante, v = self.motorista(self.dona), self.ver(pai, self.dona)
		self.recusa("retire antes o repasse", self.dona, atribuicao.atribuir, v["name"], volante.motorista, self.dona.veiculo)
		tela = self.como(self.dona, repasse.retirar, pai)
		self.assertIsNone(tela["impedimento"])
		self.assertEqual(self.situacao("Carga", doc["name"]), "Cancelada")
		self.recusa("não está mais disponível", self.eu, contratacao.aceitar, doc["name"], valor=VALOR_FILHO)

	def test_um_nivel_so_quem_leva_o_repasse_e_um_tac(self):
		doc = self.repassar(self.do_pai())
		outra = self.transportadora(1)
		self.assertNotIn(doc["name"], self.nomes_no_mural(outra))
		self.recusa("Uma Empresa não leva", outra, contratacao.aceitar, doc["name"], valor=VALOR_FILHO, veiculo=outra.veiculo)
		filho = self.aceitar(doc["name"], valor=VALOR_FILHO)["name"]
		self.recusa("", self.eu, repasse.publicar, filho, valor=VALOR_FILHO, forma_de_pagamento="PIX", prazo_dias_uteis=5, erro=frappe.PermissionError)


	def test_o_tac_vem_por_convite_ou_por_candidatura(self):
		pai = self.do_pai()
		por_convite = self.repassar(pai, modalidade="Convite")["name"]
		self.assertNotIn(por_convite, self.nomes_no_mural(self.eu))
		convite = self.como(self.dona, contratacao.convidar, por_convite, self.eu.cpf)["name"]
		self.como(self.dona, repasse.retirar, pai)  # quem estava convidado não segura mais o Frete
		self.assertEqual(self.situacao("Frete", convite), "Cancelado")
		aberto = self.repassar(pai, modalidade="Candidatura")["name"]
		self.como(self.eu, contratacao.candidatar, aberto, valor=VALOR_FILHO)
		(candidato,) = self.como(self.dona, contratacao.candidatos, aberto)
		filho = self.como(self.dona, contratacao.escolher, candidato["name"])["name"]
		self.assertEqual(frappe.db.get_value("Frete", filho, ["frete_pai", "situacao", "contratante"]), (pai, "Contratado", self.dona.empresa))


class TestDoTicket(ComRepasse):
	def test_a_transportadora_emite_o_tac_emite_sai_o_mdfe_e_o_trajeto_libera(self):
		pai, v = self.fechado_com_o_tac()
		self.assertEqual(self.situacao("Viagem", frappe.db.get_value("Viagem", {"frete": pai})), "Subcontratada")
		v = self.carregar(v)
		self.assertEqual((v["nota"]["vez"], v["nota"]["falta"]), ("Aguardando a Transportadora", "CT-e"))
		dela = self.ver(pai, self.dona)
		self.assertEqual((dela["situacao"], dela["nota"]["vez"]), ("Carregado", "Sua vez"))

		a_dela = self.nota_do(pai)
		self.assertEqual((a_dela.valor_frete, a_dela.veiculo, a_dela.condutor_cpf, a_dela.ciot), (VALOR_PAI, self.eu.veiculo, self.eu.cpf, CIOT_DO_TAC))
		self.assertEqual(self.emitir_a_dela(pai).situacao, "Só CT-e autorizado")
		self.assertEqual(self.ver(pai, self.dona)["nota"]["vez"], "Aguardando quem leva")
		v = self.ver(v["frete"])
		self.assertEqual((v["nota"]["vez"], v["nota"]["autorizada"]), ("Sua vez", False))

		chave = next(d.chave for d in self.nota_do(pai).documentos if d.tipo == "CT-e")
		self.assertEqual(self.nota_do(v["frete"]).cte_transportadora, chave)
		self.emitir_a_dele(v)
		self.assertEqual(self.documentos(v["frete"]), [("CT-e", "Autorizado")])
		self.recusa("CT-e e o MDF-e autorizados", self.eu, viagem.iniciar_trajeto, v["name"])
		self.assertEqual((self.ver(pai, self.dona)["nota"]["vez"], self.ver(v["frete"])["nota"]["vez"]), ("Sua vez", "Aguardando a Transportadora"))

		self.sair(a_dela.name, self.dona)
		self.assertEqual(self.documentos(pai), [("CT-e", "Autorizado"), ("MDF-e", "Autorizado")])
		mdfe = next(d for d in self.nota_do(pai).documentos if d.tipo == "MDF-e")
		self.assertEqual([m.chave for m in self.nota_do(v["frete"]).mdfes_da_transportadora], [mdfe.chave])
		self.assertIn(CIOT_DO_TAC, mdfe.xml)
		v = self.seguir(self.ver(v["frete"]))
		self.assertEqual((v["situacao"], self.do_embarcador(pai)["situacao"]), ("Em trânsito", "Em trânsito"))

		v = self.canhoto(self.enviar(v, 1, posicao=ENTREGA))
		self.enviar(v, 1, "Saída", posicao=ENTREGA)
		self.assertEqual((self.situacao("Frete", v["frete"]), self.situacao("Frete", pai)), ("Concluído", "Concluído"))
		comprovante = self.do_embarcador(pai)["paradas"][1]["canhoto"]
		self.assertEqual(comprovante["recebedor_nome"], "Maria da Doca")
		self.como(self.empresa, viagem.foto, comprovante["name"])
		self.assertTrue(frappe.local.response.filecontent)

		# A Reputação (#120): cada um avalia só quem contratou ou quem o contratou, e ela, os dois.
		a_avaliar = [[x["frete"] for x in self.como(ator, avaliacao.minha)["a_avaliar"]] for ator in (self.empresa, self.dona)]
		self.assertEqual(a_avaliar, [[pai], [v["frete"]]])  # o pai, ela avalia depois de receber
		self.recusa("", self.empresa, avaliacao.avaliar, v["frete"], NOTAS, erro=frappe.PermissionError)
		self.recusa("", self.eu, avaliacao.avaliar, pai, NOTAS, erro=frappe.PermissionError)

	def test_ela_deixa_o_mdfe_com_o_tac_e_o_seguro_vai_o_dela(self):
		pai, v = self.fechado_com_o_tac(mdfe_de_quem_leva=1)
		v = self.carregar(v)
		self.emitir_a_dela(pai)
		nota = self.emitir_a_dele(self.ver(v["frete"]))
		if [d.tipo for d in nota.documentos] == ["CT-e"]:
			nota = self.sair(nota.name, self.eu)
		mdfe = next(d for d in nota.documentos if d.tipo == "MDF-e")
		self.assertIn(frappe.db.get_value("Empresa", self.dona.empresa, "cnpj"), mdfe.xml)
		self.assertEqual(self.documentos(pai), [("CT-e", "Autorizado")])
		self.assertTrue(self.ver(v["frete"])["nota"]["autorizada"])
		self.assertEqual(self.seguir(self.ver(v["frete"]))["situacao"], "Em trânsito")

	def test_o_ciot_e_so_do_filho_e_o_dela_que_ja_saiu_e_cancelado(self):
		pai = self.do_pai()
		tela = self.abrir(pai, self.dona)
		lado = self.dona if tela["sou_eu"] else self.empresa
		self.registrar(pai, CIOT, ator=lado)
		filho = self.aceitar(self.repassar(pai)["name"], valor=VALOR_FILHO)["name"]
		self.assertEqual([(x.numero, x.situacao) for x in frappe.get_doc("Frete", pai).ciots], [(CIOT, "A cancelar")])
		self.recusa("os do Frete dele", lado, self._registrar_no_pai, pai)
		self.assertEqual((self.abrir(pai, self.dona)["faltam"], self.abrir(filho, self.dona)["quem_gera"]), ([], "Contratante"))

	def _registrar_no_pai(self, pai):
		from rota.frete import ciot

		return ciot.registrar(pai, "111122223333", frappe.db.get_value("Frete", pai, "placas"))

	def test_o_embarcador_acompanha_quem_leva_e_a_posicao(self):
		pai, v = self.fechado_com_o_tac()
		self.enviar(v)
		visto = self.do_embarcador(pai)
		placas = frappe.db.get_value("Frete", v["frete"], "placas")
		self.assertEqual((visto["placas"], visto["repasse"]["placas"], visto["situacao"]), (placas, placas, "Na coleta"))
		self.assertTrue(visto["condutor"] and visto["paradas"][0]["chegada"] and visto["repasse"]["quem_leva"])
		self.assertIn("O caminhão chegou à coleta", self.avisos_por_email(self.empresa))
		self.assertIn("O caminhão chegou à coleta", self.avisos_por_email(self.dona))
		self.enviar(self.ver(v["frete"]), tipo="Saída")
		self.mandar(v, self.ponto())
		self.assertTrue(self.posicao({"name": visto["name"]}))
		self.assertTrue(self.posicao(v, self.dona))

	def test_um_check_in_mede_a_estadia_dos_dois_e_ela_paga_sem_esperar(self):
		pai, v = self.fechado_com_o_tac(estadia_tonelada_hora=3)
		v = self.enviar(v)
		with self.daqui_a(hours=9):
			self.enviar(v, tipo="Saída")
		linhas = {e.frete: e for e in frappe.get_all("Estadia", fields=["*"])}
		self.assertEqual(set(linhas), {pai, v["frete"]})
		self.assertEqual((linhas[pai].chegou_em, linhas[pai].saiu_em), (linhas[v["frete"]].chegou_em, linhas[v["frete"]].saiu_em))
		self.assertEqual((linhas[pai].contratante, linhas[v["frete"]].contratante), (self.empresa.empresa, self.dona.empresa))
		self.assertEqual(linhas[pai].capacidade_kg, linhas[v["frete"]].capacidade_kg)
		self.assertNotEqual(linhas[pai].valor, linhas[v["frete"]].valor)
		textos = " ".join(a.texto for a in self.avisos_do_frete(self.dona))
		self.assertIn("sem esperar o Embarcador", textos)

	def test_o_embarcador_contesta_a_capacidade_do_caminhao_do_tac_e_a_estadia_do_tac_segue(self):
		frappe.db.set_value("Veiculo", self.eu.veiculo, "cap_kg", 25000)
		pai, v = self.fechado_com_o_tac()
		capacidade = self.do_embarcador(pai)["paradas"][0]["capacidade"]
		self.assertEqual((capacidade["capacidade_kg"], capacidade["pode_contestar"]), (25000, True))
		v = self.enviar(v)
		d = self.do_embarcador(pai)
		self.como(self.empresa, estadia.contestar_capacidade, d["name"], d["paradas"][0]["parada"], "O caminhão é menor.")
		with self.daqui_a(hours=9):
			self.enviar(v, tipo="Saída")
		da_dona, do_tac = (frappe.get_doc("Estadia", {"frete": f}) for f in (pai, v["frete"]))
		self.assertEqual((da_dona.situacao, do_tac.situacao), ("Contestada", "No documento"))
		frappe.set_user("Administrator")
		da_dona.update({"situacao": "Valendo", "resposta": "O documento diz 20 t.", "capacidade_decidida_kg": 20000})
		da_dona.save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual((da_dona.capacidade_kg, frappe.db.get_value("Estadia", do_tac.name, "capacidade_kg")), (20000, 25000))
		self.assertEqual(self.do_embarcador(pai)["paradas"][1]["capacidade"]["capacidade_kg"], 20000)  # a Parada que ainda vem

	def test_no_repasse_so_o_embarcador_manda_o_xml(self):
		"""A Transportadora também leva a carga: trocar o XML dele pelo dela seria confirmar a própria entrega por outra pessoa."""
		pai, v = self.fechado_com_o_tac()
		do_pai, destino = self.do_embarcador(pai), v["paradas"][1]["parada"]
		with self.assertRaisesRegex(frappe.PermissionError, "Embarcador"):
			self.como(self.dona, recebedor.enviar_nfe, v["name"], destino, nfe(email="antes@exemplo.com"))
		frappe.db.rollback()
		self.como(self.empresa, recebedor.enviar_nfe, do_pai["name"], do_pai["paradas"][1]["parada"], nfe())
		with self.assertRaisesRegex(frappe.PermissionError, "Embarcador"):
			self.como(self.dona, recebedor.enviar_nfe, v["name"], destino, nfe(email="outro@exemplo.com"))
		frappe.db.rollback()
		convite = frappe.db.get_value("Convite do Recebedor", {"viagem": v["name"]}, ["email", "contratante"])
		self.assertEqual(convite, ("recebimento@exemplo.com", self.empresa.empresa))

	def test_o_convite_de_quem_recebe_segue_a_viagem_do_tac(self):
		pai, v = self.fechado_com_o_tac()
		do_pai = self.do_embarcador(pai)
		self.como(self.empresa, recebedor.enviar_nfe, do_pai["name"], do_pai["paradas"][1]["parada"], nfe())
		linha = frappe.db.get_value("Convite do Recebedor", {"documento": DESTINATARIO}, ["viagem", "parada"])
		self.assertEqual(linha, (v["name"], v["paradas"][1]["parada"]))
		self.assertTrue(self.do_embarcador(pai)["paradas"][1]["recebedor"]["tem_email"])
		self.assertNotIn("email", self.ver(v["frete"], self.dona)["paradas"][1]["recebedor"])  # quem mandou foi o Embarcador
		self.cancelar(v, "Dados da carga errados", ator=self.dona)
		self.assertEqual(frappe.db.get_value("Convite do Recebedor", {"documento": DESTINATARIO}, "viagem"), do_pai["name"])

	def test_o_adiantamento_do_pai_vence_com_a_saida_do_caminhao_do_tac(self):
		pai, v = self.fechado_com_o_tac()
		self.enviar(self.enviar(v), tipo="Saída")
		f = frappe.get_doc("Frete", pai)
		self.assertTrue(pagamento._adiantamento(f)["vence_em"])


class TestCiotDoApp(ComCiotDoApp):
	repassar = ComRepasse.repassar

	def test_o_ciot_que_o_app_gerou_para_ela_e_cancelado_na_antt_quando_o_tac_fecha(self):
		dono, v, numero = self.com_ciot()
		self.responder(v, dono.dirige, aceita=0)  # o motorista recusou, e a Viagem voltou para "A atribuir" com o CIOT feito
		apolice.salvar("empresa", dono.empresa, dict(SEGURO))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		cancelar = self.espiar("cancelar")
		filho = self.aceitar(self.repassar(v["frete"], dono)["name"], valor=VALOR_FILHO)["name"]
		self.assertEqual(self.linhas(v)[0][0], "A cancelar")
		self.rodar()
		self.assertEqual(self.linhas(v), [("Cancelado", numero, v["placas"])])
		cancelar.assert_called_once()
		self.assertEqual(frappe.get_doc("Frete", filho).ciots, [])
		frappe.db.delete("Apolice", {"empresa": dono.empresa})


class TestCancelar(ComRepasse):
	def test_cancelar_o_pai_com_o_filho_em_execucao_derruba_os_dois(self):
		pai, v = self.fechado_com_o_tac()
		self.enviar(v)
		self.cancelar({"frete": pai})
		self.assertEqual((self.situacao("Frete", pai), self.situacao("Frete", v["frete"])), ("Cancelado", "Cancelado"))
		c = frappe.get_doc("Cancelamento do Frete", {"frete": v["frete"]})
		self.assertEqual((c.motivo, c.culpa, c.lado), ("Carga da Transportadora cancelada", "Ninguém", "Contratante"))
		self.assertIn("Frete cancelado", self.avisos_por_email(self.eu))
		self.assertEqual([x.situacao for x in frappe.get_doc("Frete", v["frete"]).ciots], ["A cancelar"])

	def test_a_culpa_no_frete_do_tac_so_e_dela_quando_foi_ela_que_desistiu(self):
		"""A que o Embarcador põe nela conta uma vez só, no Frete deles, onde ela contesta (#120)."""
		for ator, esperada in ((self.dona, "Publicador"), (self.empresa, "Ninguém")):
			with self.subTest(esperada):
				pai, v = self.fechado_com_o_tac(documentos=False)
				self.cancelar({"frete": pai}, "Veículo indisponível", ator=ator)
				self.assertEqual(frappe.db.get_value("Cancelamento do Frete", {"frete": v["frete"]}, "culpa"), esperada)
				self.assertNotIn(v["frete"], [c.frete for c in reputacao.culpas(caminhoneiro=frappe.db.get_value("Frete", v["frete"], "caminhoneiro"))])

	def test_o_filho_cai_e_o_pai_volta_a_atribuir_e_pode_ser_repassado_de_novo(self):
		pai, v = self.fechado_com_o_tac()
		self.enviar(v)
		self.assertEqual(self.situacao("Frete", pai), "Em execução")
		self.cancelar(v, "Dados da carga errados", ator=self.dona)
		da_dona = self.ver(pai, self.dona)
		self.assertEqual((da_dona["situacao"], self.situacao("Frete", pai), da_dona["paradas"][0]["chegada"]), ("A atribuir", "Contratado", None))
		self.assertIn("Muda quem leva a sua Carga", self.avisos_por_email(self.empresa))
		outro = self.outro_tac()
		novo = self.aceitar(self.repassar(pai)["name"], outro, valor=VALOR_FILHO)["name"]
		self.assertEqual(frappe.db.get_value("Frete", novo, "frete_pai"), pai)
		self.assertEqual(self.ver(pai, self.dona)["situacao"], "Subcontratada")

	def test_cancelar_o_pai_com_o_repasse_no_mural_tira_o_anuncio(self):
		pai = self.do_pai()
		doc = self.repassar(pai)
		self.cancelar({"frete": pai})
		self.assertEqual(self.situacao("Carga", doc["name"]), "Cancelada")

	def test_depois_do_ct_e_dela_outro_tac_usa_a_mesma_nota(self):
		pai, v = self.fechado_com_o_tac()
		self.carregar(v)
		self.emitir_a_dela(pai)
		referencia = self.nota_do(pai).referencia
		self.cancelar(v, "Dados da carga errados", ator=self.dona)
		outro = self.outro_tac()
		novo = self.aceitar(self.repassar(pai)["name"], outro, valor=VALOR_FILHO)["name"]
		self.registrar(novo, "123123123123", ator=self.dona)
		self.pedagio(novo, ator=self.dona)
		v = self.enviar(self.ver(novo, outro), ator=outro)
		self.enviar(v, tipo="Saída", ator=outro)
		dela = self.nota_do(pai)
		self.assertEqual((dela.referencia, dela.veiculo, dela.condutor_cpf, dela.ciot), (referencia, outro.veiculo, outro.cpf, "123123123123"))
		self.assertTrue(self.nota_do(novo).cte_transportadora)

	def test_a_carga_que_volta_ao_caminhao_dela_usa_a_mesma_nota_sem_o_tac(self):
		pai, v = self.fechado_com_o_tac()
		self.carregar(v)
		self.emitir_a_dela(pai)
		self.cancelar(v, "Dados da carga errados", ator=self.dona)
		self.assertEqual(self.ver(pai, self.dona)["situacao"], "A atribuir")
		volante = self.motorista(self.dona)
		dela = self.ver(pai, self.dona)
		self.atribuir(dela, volante, self.dona)
		if self.do_banco(dela)[0] == "Aguardando Motorista":
			self.responder(dela, volante)
		tela = self.abrir(pai, self.dona)
		self.registrar(pai, CIOT, ator=self.dona if tela["sou_eu"] else self.empresa)
		self.pedagio(pai)
		x = self.enviar(self.ver(pai, volante), ator=volante)
		self.enviar(x, tipo="Saída", ator=volante)
		n = self.nota_do(pai)
		self.assertEqual((n.ligada, n.veiculo, n.condutor_cpf, n.ciot), (0, self.dona.veiculo, volante.cpf, CIOT))


class TestAoMesmoTempo(ComRepasse):
	def test_dois_tac_aceitam_juntos_e_so_um_leva(self):
		outro = self.outro_tac()
		pai = self.do_pai()
		nome = self.repassar(pai)["name"]
		respostas = self.ao_mesmo_tempo([(a, "aceitar", {"carga": nome, "valor": VALOR_FILHO}) for a in (self.eu, outro)], [("Carga", nome)])
		self.assertEqual(sorted(r.status_code == 200 for r in respostas), [False, True])
		frappe.db.rollback()
		self.assertEqual(frappe.db.count("Frete", {"frete_pai": pai}), 1)

	def test_cancelar_o_pai_enquanto_o_tac_faz_o_check_in(self):
		import base64
		import hashlib

		from rota.frete.test_viagem import jpeg, relogios

		pai, v = self.fechado_com_o_tac()
		foto = jpeg()
		chegada = {
			"viagem": v["name"], "parada": v["paradas"][0]["parada"], "tipo": "Chegada", "posicao": COLETA, "relogios": relogios(),
			"foto": base64.b64encode(foto).decode(), "foto_hash": hashlib.sha256(foto).hexdigest(), "id_local": frappe.generate_hash(),
		}  # fmt: skip
		da_carga = frappe.db.get_value("Frete", v["frete"], "carga")
		respostas = self.ao_mesmo_tempo(
			[(self.empresa, "rota.frete.cancelamento.cancelar", {"frete": pai, "motivo": "Carga cancelada"}), (self.eu, "rota.frete.viagem.registrar", chegada)],
			[("Carga", da_carga)],
		)  # fmt: skip
		self.assertEqual(respostas[0].status_code, 200, respostas[0].text[:600])
		frappe.db.rollback()
		self.assertEqual((self.situacao("Frete", pai), self.situacao("Frete", v["frete"])), ("Cancelado", "Cancelado"))
		self.assertEqual({x.situacao for x in frappe.get_all("Viagem", {"frete": ["in", (pai, v["frete"])]}, ["situacao"])}, {"Cancelada"})


class TestVazamento(ComRepasse):
	def nao_ve(self, texto, valores, onde):
		texto = texto if isinstance(texto, str) else json.dumps(texto, default=str, ensure_ascii=False)
		for proibido in valores:
			self.assertNotIn(proibido, texto, onde)

	def test_o_embarcador_nunca_ve_o_valor_nem_o_ciot_do_filho(self):
		segredos = (*formas(VALOR_FILHO), CIOT_DO_TAC)
		pai = self.do_pai()
		doc = self.repassar(pai)
		self.nao_ve(self.no_mural(self.empresa), (*segredos, doc["name"]), "Mural")
		self.recusa("", self.empresa, carga.ler, doc["name"], erro=frappe.PermissionError)
		filho = self.aceitar(doc["name"], valor=VALOR_FILHO)["name"]
		self.registrar(filho, CIOT_DO_TAC, ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		v = self.carregar(self.ver(filho))
		self.emitir_a_dela(pai)
		self.emitir_a_dele(self.ver(filho))
		self.sair(self.nota_do(pai).name, self.dona)
		segredos = (*segredos, filho)
		self.assertIn(formas(VALOR_FILHO)[0], json.dumps(self.como(self.dona, contratacao.meus), default=str))  # a busca acha o que existe
		for nome, resposta in {
			"Viagem": self.do_embarcador(pai), "Frete": self.como(self.empresa, contratacao.da_carga, frappe.db.get_value("Frete", pai, "carga")), "CIOT": self.abrir(pai),
			"pagamento": self.como(self.empresa, pagamento.meus), "cancelamento": self.tela({"frete": pai}),
			"minhas": self.como(self.empresa, carga.minhas), "Fretes": self.como(self.empresa, contratacao.meus),
		}.items():  # fmt: skip
			self.nao_ve(resposta, segredos, nome)
		self.nao_ve([a.texto for a in self.avisos_do_frete()], segredos, "avisos")
		self._pela_api_generica(self.empresa, segredos, {"Frete": filho, "Viagem": v["name"], "Carga": doc["name"], "Nota": self.nota_do(filho).name}, pai)
		self._arquivos(self.empresa, segredos, self.nota_do(filho).name, tem_notas=False)
		self._arquivos(self.empresa, segredos, self.nota_do(pai).name, tem_notas=False)

	def test_o_tac_nunca_ve_o_valor_do_pai_nem_nos_arquivos(self):
		pai, v = self.fechado_com_o_tac()
		filho, segredos = v["frete"], formas(VALOR_PAI)
		self.carregar(v)
		self.emitir_a_dela(pai)
		self.emitir_a_dele(self.ver(filho))
		self.sair(self.nota_do(pai).name, self.dona)
		segredos = (*segredos, pai)
		self.assertIn(formas(VALOR_PAI)[0], next(d.xml for d in self.nota_do(pai).documentos if d.tipo == "CT-e"))  # a busca acha o que existe
		n = self.nota_do(filho)
		for nome, resposta in {
			"Viagem": self.ver(filho), "Frete": self.como(self.eu, contratacao.da_carga, frappe.db.get_value("Frete", filho, "carga")), "CIOT": self.abrir(filho, self.eu),
			"pagamento": self.como(self.eu, pagamento.meus), "cancelamento": self.tela(v, self.eu), "Nota": self.como(self.eu, emissao.ler, n.name),
			"Fretes": self.como(self.eu, contratacao.meus),
		}.items():  # fmt: skip
			self.nao_ve(resposta, segredos, nome)
		self.nao_ve([a.texto for a in self.avisos_do_frete(self.eu)], segredos, "avisos")
		for d in n.documentos:
			self.nao_ve(d.xml, (*segredos, *(["vContrato>7317"])), f"XML {d.tipo}")
			self.nao_ve(dacte.html(n, d), segredos, f"PDF {d.tipo}")
		dela = self.nota_do(pai)
		mdfe = next(d for d in dela.documentos if d.tipo == "MDF-e")
		self.nao_ve(dacte.html(dela, mdfe), formas(VALOR_PAI), "DAMDFE dela, que ele mostra na estrada")
		self.assertFalse(any(m.xml or m.pdf for m in n.mdfes_da_transportadora))
		self._pela_api_generica(self.eu, segredos, {"Frete": pai, "Viagem": frappe.db.get_value("Viagem", {"frete": pai}), "Nota": dela.name}, filho)
		self._arquivos(self.eu, segredos, dela.name)
		self.nao_ve(self.como(self.eu, resumo.do_mes), segredos, "resumo do mês")
		self.como(self.eu, subcontratacao.baixar_mdfe, n.name)
		self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF"))

	def _arquivos(self, ator, segredos, do_outro, tem_notas=True):
		"""O ZIP e o resumo do mês, e todo e-mail; e a Nota do outro lado, que não se baixa em formato nenhum."""
		mes = frappe.utils.nowdate()[:7]
		if tem_notas:
			self.como(ator, notas.zip_do_mes, mes)
			with zipfile.ZipFile(io.BytesIO(frappe.local.response.filecontent)) as pacote:
				self.assertTrue(pacote.namelist())
				for nome in pacote.namelist():
					self.nao_ve(pacote.read(nome).decode(errors="ignore"), segredos, f"ZIP do mês, {nome}")
		else:
			self.recusa("", ator, notas.zip_do_mes, mes, erro=frappe.ValidationError)
		self.nao_ve(frappe.get_all("E-mail Simulado", {"destino": ator.email}, ["*"]), segredos, "e-mails")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for tipo in ("CT-e", "MDF-e"):
			for formato in ("pdf", "xml"):
				r = self.pela_api(ator, f"/api/method/rota.emissor.emissao.baixar?nota={do_outro}&tipo={tipo}&formato={formato}")
				self.assertEqual(r.status_code, 404, f"{tipo} {formato}")  # como a Nota que não existe

	def _pela_api_generica(self, ator, segredos, do_outro, meu):
		"""Cada documento do outro lado é recusado (403, e a Nota com 404, como a que não existe), e as listas e os meus não trazem os segredos."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for doctype, nome in do_outro.items():
			self.assertEqual(self.pela_api(ator, f"/api/resource/{doctype}/{nome}").status_code, 404 if doctype == "Nota" else 403, f"{ator.email} leu {doctype}")
		for doctype in ("Frete", "Viagem", "Carga", "Estadia", "Registro da Parada", "Candidatura", "Cancelamento do Frete", "Evento de Auditoria", "Error Log", "Aviso", "CIOT do Frete"):
			r = self.pela_api(ator, f'/api/resource/{doctype}?fields=["*"]&limit_page_length=0')
			self.nao_ve(r.text, segredos, f"lista {doctype}")
		self.nao_ve(self.pela_api(ator, f"/api/resource/Frete/{meu}").text, segredos, "o meu Frete")

	def test_o_mural_nao_diz_o_embarcador_nem_o_endereco_ate_fechar(self):
		frappe.db.set_value("Empresa", self.empresa.empresa, "razao_social", "EMBARCADORA SECRETA LTDA")
		pai = self.do_pai()
		doc = self.repassar(pai)
		embarcador = frappe.db.get_value("Empresa", self.empresa.empresa, ["name", "cnpj", "razao_social"])
		segredos = (*formas(VALOR_PAI), pai, frappe.db.get_value("Frete", pai, "carga"), "Rua Fictícia, 10", "Av. Fictícia, 20", *embarcador)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for nome, resposta in {
			"Mural": self.no_mural(), "Carga": self.como(self.eu, carga.ler, doc["name"]), "condições": self.como(self.eu, contratacao.condicoes, doc["name"]),
			"API": self.pela_api(self.eu, f"/api/resource/Carga/{doc['name']}").text,
		}.items():  # fmt: skip
			self.nao_ve(resposta, segredos, nome)
		filho = self.aceitar(doc["name"], valor=VALOR_FILHO)["name"]
		self.assertEqual(self.ver(filho)["paradas"][0]["endereco"], "Rua Fictícia, 10")
		self.nao_ve(self.como(self.outro_tac(), carga.mural), segredos, "Mural depois")
