"""Ocorrência sem movimento (#127): a fila da equipe, os avisos, a resposta, o encerramento, a reabertura e a guarda.

Pelas ações públicas, pelo job e pelo formulário do Desk, com o MariaDB de verdade.
"""

import frappe
from frappe.utils import add_days, add_years, formatdate, getdate, now_datetime

from rota.frete import filas, guarda, ocorrencia, reputacao, sem_movimento
from rota.frete.test_ocorrencia import ComOcorrencia
from rota.frete.test_viagem import ENTREGA

PARAMETROS = "Parametros do Frete"
FILA, OCORRENCIA = "Ocorrencia sem Movimento", "Ocorrencia"
SEM_SOLUCAO = "Sem solução registrada"
PARADA, ENCERRADA = "Ocorrência sem movimento", "Ocorrência encerrada sem solução registrada"


class ComFila(ComOcorrencia):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete(FILA)
		frappe.db.delete("Alerta", {"alvo": "Ocorrências sem movimento"})
		frappe.db.delete("Singles", {"doctype": PARAMETROS})
		frappe.clear_document_cache(PARAMETROS, PARAMETROS)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		super().tearDown()

	def com_ocorrencia(self, tipo="Atraso"):
		"""A Viagem na estrada com uma Ocorrência que não a parou, e o começo da contagem."""
		v = self.em_transito(self.contratado())
		nome = self.ocorrer(v, tipo)["ocorrencias"][0]["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.limpar_emails()
		return v, nome, now_datetime()

	def job(self, inicio, dias):
		"""O job diário, `dias` depois."""
		with self.freeze_time(add_days(inicio, dias)):
			sem_movimento.procurar()

	def caso(self, nome):
		return frappe.get_last_doc(FILA, {"ocorrencia": nome})

	def na_fila(self, **dados):
		v, nome, inicio = self.com_ocorrencia(**dados)
		self.job(inicio, 91)
		return v, nome, inicio

	def encerrar_no_desk(self, nome, inicio, dias=122, situacao=SEM_SOLUCAO, resposta="Sem resposta de ninguém."):
		"""A pessoa da equipe, no formulário do Desk."""
		frappe.set_user("Administrator")
		with self.freeze_time(add_days(inicio, dias)):
			self.caso(nome).update({"situacao": situacao, "resposta": resposta}).save()
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def encerrada(self, **dados):
		v, nome, inicio = self.na_fila(**dados)
		self.encerrar_no_desk(nome, inicio)
		return v, nome, inicio

	def na_tela(self, v, ator=None):
		return self.ver_ocorrencias(v, ator)["ocorrencias"][0]

	def situacao_da(self, nome):
		return frappe.db.get_value(OCORRENCIA, nome, "situacao")

	def retrato(self, v):
		"""Tudo o que o banco guarda do Frete e do que é ligado a ele."""
		linhas = {("Frete", v["frete"]): frappe.db.get_value("Frete", v["frete"], "*", as_dict=True)}
		for doctype in frappe.get_all("DocType", {"module": "Frete", "issingle": 0, "istable": 0}, pluck="name"):
			for campo in ("frete", "viagem"):
				if frappe.get_meta(doctype).has_field(campo):
					for x in frappe.db.get_values(doctype, {campo: v["frete" if campo == "frete" else "name"]}, "*", as_dict=True):
						linhas[doctype, x.name] = x
		return linhas

	def mudou(self, antes, depois):
		self.assertEqual(set(antes), set(depois))
		return {(doctype, campo) for (doctype, nome), linha in antes.items() for campo in linha if linha[campo] != depois[doctype, nome][campo] and campo not in ("modified", "modified_by")}


class TestFila(ComFila):
	def test_depois_de_90_dias_entra_na_fila_uma_vez_e_as_duas_partes_sao_avisadas(self):
		v, nome, inicio = self.com_ocorrencia()
		self.job(inicio, 89)
		self.assertFalse(frappe.db.exists(FILA, {"ocorrencia": nome}))
		self.job(inicio, 91)
		self.job(inicio, 92)
		self.assertEqual(frappe.db.count(FILA, {"ocorrencia": nome}), 1)
		caso, ate = self.caso(nome), getdate(add_days(inicio, 121))
		self.assertEqual((caso.situacao, caso.frete, getdate(caso.decidir_ate)), ("Aberta", v["frete"], ate))
		for ator in (self.empresa, self.eu):
			(aviso,) = self.avisos_do_frete(ator)
			self.assertEqual(aviso["assunto"], PARADA)
			for trecho in ("há 91 dias sem movimento", f"até {formatdate(ate)}", "encerrá-la como sem solução registrada", "não diz quem tem razão", "toque em Ainda não foi resolvida"):
				self.assertIn(trecho, aviso["texto"])
			self.assertEqual(getdate(self.na_tela(v, ator)["responder_ate"]), ate)

	def test_os_prazos_sao_os_dos_parametros_com_limites(self):
		for campo, valor in (("dias_sem_movimento", 29), ("dias_sem_movimento", 366), ("dias_para_responder", 14), ("dias_para_responder", 91)):
			with self.assertRaises(frappe.ValidationError, msg=campo):
				frappe.get_doc(PARAMETROS).update({campo: valor}).save()
		v, nome, inicio = self.com_ocorrencia()
		frappe.get_doc(PARAMETROS).update({"dias_sem_movimento": 40, "dias_para_responder": 20}).save()
		self.job(inicio, 41)
		self.assertEqual(getdate(self.caso(nome).decidir_ate), getdate(add_days(inicio, 61)))

	def test_a_resposta_de_qualquer_parte_tira_da_fila_e_recomeca_a_contagem(self):
		v, nome, inicio = self.na_fila()
		for ator, outro, dia in ((self.eu, self.empresa, 100), (self.empresa, self.eu, 195)):
			if dia == 195:
				self.job(inicio, 189)  # 89 dias depois da resposta
				self.assertEqual(frappe.db.count(FILA, {"ocorrencia": nome, "situacao": "Aberta"}), 0)
				self.job(inicio, 191)
			self.limpar_emails()
			with self.freeze_time(add_days(inicio, dia)):
				self.como(ator, ocorrencia.ainda_aberta, nome)
			self.assertEqual(frappe.db.count(FILA, {"ocorrencia": nome, "situacao": "Aberta"}), 0)
			self.assertEqual((self.caso(nome).situacao, self.situacao_da(nome)), ("Respondida", "Aberta"))
			self.assertIn("Ocorrência ainda não resolvida", self.avisos_por_email(outro))
			self.assertIsNone(self.na_tela(v)["responder_ate"])
		self.assertEqual(frappe.db.count(FILA, {"ocorrencia": nome}), 2)

	def test_resolver_no_app_tambem_tira_da_fila(self):
		_v, nome, _inicio = self.na_fila()
		self.como(self.empresa, ocorrencia.encerrar, nome, "Combinado por telefone.")
		self.assertEqual((self.caso(nome).situacao, self.situacao_da(nome)), ("Respondida", "Encerrada"))
		self.assertFalse(frappe.db.get_value(OCORRENCIA, nome, "sem_solucao"))

	def test_quem_nao_e_parte_nao_responde_nem_reabre(self):
		_v, nome, _inicio = self.na_fila()
		estranho = self.outro_tac()
		for acao in (ocorrencia.ainda_aberta, ocorrencia.reabrir):
			self.recusa("", estranho, acao, nome, erro=frappe.PermissionError)
		self.assertEqual(self.caso(nome).situacao, "Aberta")


class TestEncerrar(ComFila):
	def test_nenhum_job_encerra(self):
		_v, nome, inicio = self.na_fila()
		for dias in (122, 200, 400):
			with self.freeze_time(add_days(inicio, dias)):
				jobs = frappe.get_hooks("scheduler_events")
				for metodo in [*jobs["daily"], *jobs["daily_long"]]:
					if metodo.startswith("rota.frete."):
						frappe.get_attr(metodo)()
				filas.conferir()
		self.assertEqual((self.situacao_da(nome), self.caso(nome).situacao), ("Aberta", "Aberta"))
		self.assertTrue(frappe.db.exists("Alerta", {"alvo": "Ocorrências sem movimento"}))  # a equipe é lembrada

	def test_so_a_equipe_encerra_depois_da_data_com_o_que_conferiu_e_fica_na_trilha(self):
		v, nome, inicio = self.na_fila()
		for dados, texto in (({"dias": 120}, "As partes podem responder até"), ({"dias": 121}, "As partes podem responder até"), ({"situacao": "Respondida"}, "só encerra como"), ({"resposta": ""}, "")):
			with self.assertRaisesRegex(frappe.ValidationError, texto):
				self.encerrar_no_desk(nome, inicio, **dados)
			frappe.db.rollback()
		self.assertEqual(self.situacao_da(nome), "Aberta")
		self.assertEqual({p.role for p in frappe.get_meta(FILA).permissions}, {"System Manager"})
		self.recusa("", self.empresa, self.caso(nome).update({"situacao": SEM_SOLUCAO, "resposta": "x"}).save, erro=frappe.PermissionError)
		self.limpar_emails()
		self.encerrar_no_desk(nome, inicio)
		caso, o = self.caso(nome), frappe.get_doc(OCORRENCIA, nome)
		self.assertEqual((caso.situacao, caso.decidido_por, o.situacao, o.sem_solucao), (SEM_SOLUCAO, "Administrator", "Encerrada", 1))
		self.assertIn("não diz quem tem razão", o.resolucao)
		evento = frappe.db.get_value("Evento de Auditoria", {"acao": "Ocorrência encerrada sem solução registrada", "referencia_nome": nome})
		self.assertTrue(evento)
		for ator in (self.empresa, self.eu):
			(aviso,) = self.avisos_do_frete(ator)
			self.assertEqual(aviso["assunto"], ENCERRADA)
			self.assertIn("toque em Reabrir a Ocorrência", aviso["texto"])
		with self.assertRaisesRegex(frappe.ValidationError, "já saiu da fila"):
			self.encerrar_no_desk(nome, inicio, situacao="Aberta")

	def test_nao_decide_quem_tem_razao(self):
		v, nome, inicio = self.na_fila(tipo="Avaria")
		antes = self.retrato(v)
		self.encerrar_no_desk(nome, inicio)
		mudou = self.mudou(antes, self.retrato(v))
		self.assertEqual({campo for doctype, campo in mudou if doctype == OCORRENCIA}, {"situacao", "sem_solucao", "resolucao", "encerrada_em"})
		self.assertEqual({x for x in mudou if x[0] == "Frete"}, set())  # nem a situação, nem a culpa
		for lado in (self.empresa, self.eu):
			self.assertIn("Isto não diz quem tem razão", self.na_tela(v, lado)["resolucao"])

	def test_nao_mexe_em_dinheiro(self):
		"""Nem no acordo da avaria que ficou sem resposta."""
		v, nome, inicio = self.com_ocorrencia("Avaria")
		self.como(self.empresa, ocorrencia.propor, nome, 400)
		self.job(inicio, 91)
		antes, telas = self.retrato(v), [self.dinheiro(x) for x in (self.eu, self.empresa)]
		self.encerrar_no_desk(nome, inicio)
		self.assertEqual({doctype for doctype, _campo in self.mudou(antes, self.retrato(v))}, {OCORRENCIA, FILA, "Viagem"})  # na Viagem, só solta os pontos
		self.assertEqual({campo for doctype, campo in self.mudou(antes, self.retrato(v)) if doctype == "Viagem"}, {"guardar_pontos"})
		self.assertEqual(frappe.db.get_value(OCORRENCIA, nome, ["acordo", "valor_do_acordo", "acordado_em"]), ("Proposto", 400, None))
		self.assertEqual([self.dinheiro(x) for x in (self.eu, self.empresa)], telas)

	def test_nao_mexe_em_reputacao(self):
		v, nome, inicio = self.na_fila()
		f = frappe.get_doc("Frete", v["frete"])
		donos = ({"caminhoneiro": f.caminhoneiro}, {"contratante": f.contratante})
		antes = [(reputacao.de(**dono), reputacao.culpas(**dono)) for dono in donos]
		self.encerrar_no_desk(nome, inicio)
		self.assertEqual([(reputacao.de(**dono), reputacao.culpas(**dono)) for dono in donos], antes)


class TestReabrir(ComFila):
	def test_qualquer_parte_reabre_e_a_contagem_recomeca(self):
		for ator, outro in ((self.eu, self.empresa), (self.empresa, self.eu)):
			if ator is self.empresa:
				self.limpar_emails()
				self.job(inicio, 125 + 91)
				self.encerrar_no_desk(nome, inicio, 125 + 91 + 31)
			else:
				v, nome, inicio = self.encerrada()
			self.assertTrue(self.na_tela(v, ator)["pode_reabrir"])
			self.limpar_emails()
			dia = 125 if ator is self.eu else 250
			with self.freeze_time(add_days(inicio, dia)):
				self.como(ator, ocorrencia.reabrir, nome)
			o = frappe.get_doc(OCORRENCIA, nome)
			self.assertEqual((o.situacao, o.sem_solucao, o.encerrada_em, o.resolucao), ("Aberta", 0, None, None))
			self.assertIn("Ocorrência reaberta", self.avisos_por_email(outro))
			self.assertFalse(self.na_tela(v, ator)["pode_reabrir"])
			self.job(inicio, dia + 89)
			self.assertEqual(frappe.db.count(FILA, {"ocorrencia": nome, "situacao": "Aberta"}), 0)
		self.assertEqual(frappe.db.count("Evento de Auditoria", {"acao": "Ocorrência reaberta", "referencia_nome": nome}), 2)

	def test_a_que_a_empresa_encerrou_nao_se_reabre(self):
		v, nome, _inicio = self.com_ocorrencia()
		self.como(self.empresa, ocorrencia.encerrar, nome, "Resolvida.")
		self.assertFalse(self.na_tela(v)["pode_reabrir"])
		self.recusa("Só se reabre", self.eu, ocorrencia.reabrir, nome)


class TestGuarda(ComFila):
	def entregue(self):
		"""O Frete concluído com a avaria ainda aberta."""
		v, nome, inicio = self.com_ocorrencia("Avaria")
		v = self.canhoto(self.enviar(self.ver(v["frete"]), 1, posicao=ENTREGA))
		self.enviar(v, 1, "Saída", posicao=ENTREGA)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(self.do_frete(v)[0], "Concluído")
		return v, nome, inicio

	def existe_depois(self, v, quando):
		with self.freeze_time(f"{quando} 03:00:00"):
			guarda.diario()
		return bool(frappe.db.exists("Frete", v["frete"]))

	def encerrar_na_fila(self, nome, inicio):
		self.job(inicio, 91)
		self.encerrar_no_desk(nome, inicio)
		return getdate(frappe.db.get_value(OCORRENCIA, nome, "encerrada_em"))

	def test_conta_do_encerramento_para_ao_reabrir_e_volta_a_contar(self):
		v, nome, inicio = self.entregue()
		self.assertTrue(self.existe_depois(v, add_years(getdate(inicio), 8)))  # aberta, o prazo não corre
		fim = self.encerrar_na_fila(nome, inicio)
		self.assertTrue(self.existe_depois(v, add_days(add_years(getdate(inicio), 5), 5)))  # 5 anos da entrega
		self.assertTrue(self.existe_depois(v, add_years(fim, 5)))
		with self.freeze_time(add_days(inicio, 130)):
			self.como(self.eu, ocorrencia.reabrir, nome)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertTrue(self.existe_depois(v, add_years(fim, 8)))
		self.job(inicio, 130 + 91)
		self.encerrar_no_desk(nome, inicio, 130 + 91 + 31)
		fim = getdate(frappe.db.get_value(OCORRENCIA, nome, "encerrada_em"))
		self.assertTrue(self.existe_depois(v, add_years(fim, 5)))
		self.assertFalse(self.existe_depois(v, add_days(add_years(fim, 5), 1)))
		self.assertFalse(frappe.db.exists(OCORRENCIA, nome))
		self.assertFalse(frappe.db.exists(FILA, {"ocorrencia": nome}))

	def test_o_processo_em_andamento_suspende(self):
		v, nome, inicio = self.entregue()
		fim = self.encerrar_na_fila(nome, inicio)
		frappe.set_user("Administrator")
		frappe.get_doc("Frete", v["frete"]).update({"processo_em_andamento": 1}).save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertTrue(self.existe_depois(v, add_years(fim, 7)))
		frappe.get_doc("Frete", v["frete"]).update({"processo_em_andamento": 0}).save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertFalse(self.existe_depois(v, add_days(add_years(fim, 5), 1)))
