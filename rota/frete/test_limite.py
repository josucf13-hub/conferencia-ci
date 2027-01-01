"""Quantos CPF e CNPJ uma Empresa pesquisa ao convidar (#127), por HTTP."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, format_datetime, getdate, now_datetime

from rota.frete import limite
from rota.frete.test_periodo import ComPeriodo
from rota.nucleo.test_entrar import gerar_cpf

PARAMETROS = "Parametros do Frete"
CONVIDAR = "/api/method/rota.frete.contratacao.convidar"


class TestLimite(ComPeriodo):
	def setUp(self):
		super().setUp()
		self.pesquisados = []
		self.carga_, self.da_outra_ = self.publicar(modalidade="Convite")["name"], self.publicar(self.outra, modalidade="Convite")["name"]
		self.teto(hora=3, dia=100)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Alerta", {"alvo": ["like", f"{limite.ALERTA}%"]})
		self.teto(hora=limite.POR_HORA, dia=limite.POR_DIA)
		super().tearDown()

	def teto(self, hora, dia):
		frappe.db.set_single_value(PARAMETROS, {"convites_por_hora": hora, "convites_por_dia": dia})
		frappe.clear_document_cache(PARAMETROS, PARAMETROS)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def pesquisar(self, ator, carga=None):
		self.pesquisados.append(gerar_cpf())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o HTTP lê de outra conexão
		r = self.pela_api(ator, CONVIDAR, {"carga": carga or self.carga_, "documento": self.pesquisados[-1]})
		frappe.db.rollback()
		return r

	def nao_achou(self, *args):
		r = self.pesquisar(*args)
		self.assertEqual(r.status_code, 417, r.text[:300])
		self.assertIn("Não achamos este CPF ou CNPJ no app", r.json["_server_messages"])

	def alertas(self):
		return frappe.get_all("Alerta", {"alvo": ["like", f"{limite.ALERTA}%"]}, ["alvo", "motivo", "resolvido_em"])

	def test_dois_logins_da_mesma_empresa_somam_e_a_outra_nao_e_afetada(self):
		operador = self.convidado(self.empresa)
		self.nao_achou(self.empresa)
		self.nao_achou(self.empresa)
		self.nao_achou(operador)
		self.assertEqual(self.alertas(), [])
		for ator in (operador, self.empresa):
			r = self.pesquisar(ator)
			self.assertEqual(r.status_code, 429, r.text[:300])
			self.assertIn("Tente de novo depois de", r.json["_server_messages"])
			self.assertNotIn("Não achamos", r.text)
		self.nao_achou(self.outra, self.da_outra_)

		(alerta,) = self.alertas()  # um só, com duas recusas
		self.assertIn(self.empresa.empresa, alerta.alvo)
		emails = frappe.get_all("E-mail Simulado", {"texto": ["like", f"%{self.empresa.empresa}%"]}, ["assunto", "texto", "html"])
		dito = str((alerta, emails))
		self.assertEqual([x for x in (*self.pesquisados, self.empresa.cpf, operador.cpf) if x in dito], [])

	def test_o_contrato_por_periodo_conta_junto(self):
		for _vez in range(3):
			with self.assertRaisesRegex(frappe.ValidationError, "Não achamos"):
				self.propor(para=gerar_cpf())
			frappe.db.rollback()
		with self.assertRaises(frappe.TooManyRequestsError):
			self.propor(para=self.eu.cpf)  # nem quem tem conta: a recusa não diz
		self.assertEqual(self.pesquisar(self.empresa).status_code, 429)

	def test_a_pessoa_soma_mesmo_trocando_de_empresa(self):
		for empresa in ("A", "B", "C"):
			self.como(self.empresa, limite.contar, f"{empresa}{self.empresa.empresa}")
		with self.assertRaises(frappe.TooManyRequestsError):
			self.como(self.empresa, limite.contar, f"D{self.empresa.empresa}")

	def test_o_teto_do_dia_e_da_empresa_e_diz_a_hora_de_voltar(self):
		self.teto(hora=100, dia=2)
		self.nao_achou(self.empresa)
		self.nao_achou(self.convidado(self.empresa))
		r = self.pesquisar(self.empresa)
		self.assertEqual(r.status_code, 429, r.text[:300])
		self.assertIn(format_datetime(add_days(now_datetime(), 1), "dd/MM/yyyy"), r.json["_server_messages"])

	def test_o_alerta_de_ontem_fecha_e_o_proximo_teto_abre_outro(self):
		limite._avisar_a_equipe(self.empresa.empresa)
		limite.fechar()
		self.assertEqual([bool(a.resolvido_em) for a in self.alertas()], [False])  # o de hoje fica
		limite._avisar_a_equipe(self.empresa.empresa)
		self.assertEqual(len(self.alertas()), 1)
		frappe.db.set_value("Alerta", {"alvo": self.alertas()[0].alvo}, "aberto_em", add_days(getdate(), -1))
		limite.fechar()
		limite._avisar_a_equipe(self.empresa.empresa)
		self.assertEqual(sorted(bool(a.resolvido_em) for a in self.alertas()), [False, True])

	def test_site_que_nao_salvou_os_parametros_usa_o_padrao_do_desk(self):
		campos = {f.fieldname: f.default for f in frappe.get_meta(PARAMETROS).fields}
		self.assertEqual((campos["convites_por_hora"], campos["convites_por_dia"]), (str(limite.POR_HORA), str(limite.POR_DIA)))
		self.teto(hora=0, dia=0)
		with patch.object(limite, "_somar", return_value=None) as somar:
			self.como(self.empresa, limite.contar, self.empresa.empresa)
		self.assertEqual([c.args[1] for c in somar.call_args_list], [60, 60, 200])
