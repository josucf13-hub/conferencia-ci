"""Despesas da Viagem e resumo do mês (#107), como o Caminhoneiro logado e como quem não pode ver.

MariaDB de verdade. O contratante de fora, as placas e os valores são inventados.
"""

import base64
import csv
import hashlib
import io

import frappe
from frappe.utils import add_days, get_first_day, getdate, today
from pypdf import PdfReader

from rota.frete import cancelamento, contratacao, despesa, pagamento, resumo, viagem
from rota.frete.test_externo import NOME, ComExterno
from rota.frete.test_localizacao import ComTrajeto
from rota.frete.test_pagamento import FINAL
from rota.frete.test_viagem import A_1_KM, jpeg
from rota.nucleo import conta

MES = today()[:7]


class ComDespesa(ComExterno, ComTrajeto):
	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for foto in frappe.get_all("File", {"attached_to_doctype": "Despesa da Viagem"}, pluck="name"):
			frappe.delete_doc("File", foto, force=True)
		frappe.db.delete("Despesa da Viagem")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a limpeza de cima começa desfazendo o que não foi gravado
		super().tearDown()

	def lancar(self, v, ator=None, **dados):
		dados = {"tipo": "Diesel", "valor": 812.4, "data": today(), **dados}
		if imagem := dados.pop("imagem", None):
			dados.update(foto=base64.b64encode(imagem).decode(), foto_hash=hashlib.sha256(imagem).hexdigest())
		return self.como(ator or self.eu, despesa.lancar, v["name"], **dados)

	def do_mes(self, mes=MES, ator=None):
		return self.como(ator or self.eu, resumo.do_mes, mes)

	def baixar(self, formato, mes=MES):
		self.como(self.eu, resumo.baixar, mes, formato)
		return frappe.local.response


class TestDespesa(ComDespesa):
	def test_lanca_com_foto_ou_sem_e_apaga_a_que_errou(self):
		v = self.em_viagem()
		self.lancar(v, descricao="Posto da BR-060", imagem=jpeg())
		tela = self.lancar(v, tipo="Pedágio", valor=38.1)
		self.assertEqual([(d["tipo"], d["valor"], d["foto"]) for d in tela["despesas"]], [("Pedágio", 38.1, False), ("Diesel", 812.4, True)])
		self.assertEqual(tela["total"], 850.5)
		tela = self.como(self.eu, despesa.apagar, tela["despesas"][1]["name"])
		self.assertEqual((len(tela["despesas"]), tela["total"]), (1, 38.1))
		self.assertEqual(frappe.db.count("File", {"attached_to_doctype": "Despesa da Viagem"}), 0)

	def test_o_que_nao_entra(self):
		v = self.em_viagem()
		for mudanca, texto in (({"valor": 0}, "valor"), ({"tipo": "Multa"}, "tipo"), ({"data": add_days(today(), 1)}, "data"), ({"data": "ontem"}, "data"), ({"foto": "eHl6", "foto_hash": "x"}, "foto")):
			with self.subTest(mudanca), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.lancar(v, **mudanca)
			frappe.db.rollback()

	def test_lancar_tem_limite_por_pessoa(self):
		v = self.em_viagem()
		antes = getattr(frappe.local, "request", None)
		self.addCleanup(setattr, frappe.local, "request", antes)
		frappe.local.request = frappe._dict(method="POST", headers={})
		for _vez in range(despesa.POR_HORA):
			with self.assertRaisesRegex(frappe.ValidationError, "valor da despesa"):
				self.lancar(v, valor=0)
		with self.assertRaises(frappe.RateLimitExceededError):
			self.lancar(v)

	def test_so_quem_lancou_ve_a_despesa_e_a_foto(self):
		v = self.em_viagem()
		d = self.lancar(v, imagem=jpeg())["despesas"][0]["name"]
		arquivo = frappe.db.get_value("File", {"attached_to_name": d}, "file_url")
		outro = self.outro_tac()
		for ator in (outro, self.empresa):
			for metodo in (f"despesa.foto?despesa={d}", f"despesa.da_viagem?viagem={v['name']}"):
				self.assertEqual(self.pela_api(ator, f"/api/method/rota.frete.{metodo}").status_code, 403, metodo)
			self.assertEqual(self.pela_api(ator, "/api/method/rota.frete.despesa.apagar", {"despesa": d}).status_code, 403)
			self.assertEqual(self.pela_api(ator, f"/api/resource/Despesa da Viagem/{d}").status_code, 403)
			self.assertEqual(self.pela_api(ator, arquivo).status_code, 403)
		foto = self.pela_api(self.eu, f"/api/method/rota.frete.despesa.foto?despesa={d}")
		self.assertEqual((foto.status_code, foto.data[:2]), (200, b"\xff\xd8"))

	def test_no_frete_do_app_a_empresa_nao_ve_a_despesa_e_o_motorista_nao_lanca(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		v = self.assumir(self.fechado(veiculo=self.eu.segundo), ator)
		d = self.lancar(v)["despesas"][0]["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for quem in (ator, self.empresa):
			for metodo, dados in (("despesa.lancar", {"viagem": v["name"], "tipo": "Diesel", "valor": 10, "data": today()}), ("despesa.apagar", {"despesa": d})):
				self.assertEqual(self.pela_api(quem, f"/api/method/rota.frete.{metodo}", dados).status_code, 403, metodo)
			for metodo in (f"despesa.da_viagem?viagem={v['name']}", f"resumo.do_mes?mes={MES}"):
				self.assertEqual(self.pela_api(quem, f"/api/method/rota.frete.{metodo}").status_code, 403, metodo)

	def test_cancelado_depois_de_sair_meus_fretes_ainda_leva_as_despesas(self):
		v = self.iniciar()
		dele = lambda ator: {f["name"]: f["despesas_de"] for f in self.como(ator, contratacao.meus)["fretes"]}[v["frete"]]  # noqa: E731
		self.como(self.eu, viagem.sair, v["name"])
		self.assertIsNone(dele(self.eu))  # em curso, o caminho é a Viagem
		self.como(self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada")
		self.assertEqual((dele(self.eu), dele(self.empresa)), (v["name"], None))
		self.assertEqual(self.lancar(v)["total"], 812.4)


class TestResumo(ComDespesa):
	def linhas(self, r, grupo):
		return [(x["o_que"], x["valor"], x["origem"]) for x in r["linhas"] if x["grupo"] == grupo]

	def test_recebido_a_receber_estadias_e_despesas_do_mes_com_a_origem_de_cada_valor(self):
		pago = self.externo(paradas=self.noutra_semana())["frete"]["name"]
		self.como(self.eu, pagamento.marcar, pago, FINAL, 1)
		v = self.esperar(9, self.em_viagem(valor=6000.1))
		self.lancar(v, valor=0.1)
		self.lancar(v, valor=0.2, tipo="Pernoite")
		r = self.do_mes()
		self.assertEqual(self.linhas(r, "Recebido"), [("Pagamento final", 5000, "Você marcou Recebi")])
		self.assertEqual(self.linhas(r, "A receber"), [
			("Pagamento final", 6000.1, "Combinado, como você registrou"), ("Estadia da coleta", 300, "Calculada pelo app, da chegada até a saída"),
		])  # fmt: skip
		self.assertEqual(self.linhas(r, "Estadias"), [("Estadia da coleta", 300, "Calculada pelo app, da chegada até a saída")])
		self.assertEqual(self.linhas(r, "Despesas"), [("Diesel", 0.1, "Lançada por você"), ("Pernoite", 0.2, "Lançada por você")])
		self.assertEqual(r["totais"], {"Recebido": 5000, "A receber": 6300.1, "Estadias": 300, "Despesas": 0.3})
		self.assertEqual({x["contratante"] for x in r["linhas"]}, {NOME})
		self.assertNotIn("imposto", frappe.as_json(r["linhas"]).lower())

	def test_junta_os_fretes_do_app_e_quem_nao_dirige_para_si_nao_ve(self):
		self.fechado()
		r = self.do_mes()
		self.assertEqual(self.linhas(r, "A receber"), [("Adiantamento", 1800, "Combinado no Frete"), ("Pagamento final", 2600, "Combinado no Frete")])
		self.assertEqual([x["externo"] for x in r["linhas"]], [False, False])
		self.assertEqual(self.do_mes(ator=self.outro_tac())["linhas"], [])
		self.recusa(self.empresa, resumo.do_mes, MES, erro=frappe.PermissionError)

	def test_a_virada_do_mes_e_a_do_fuso_do_site(self):
		"""31/12 às 23h30 em Brasília já é 1º de janeiro em UTC, e o dinheiro é de dezembro."""
		frete, outro = (self.externo(paradas=self.noutra_semana(n))["frete"]["name"] for n in (0, 1))
		with self.freeze_time("2027-01-01 02:30:00", is_utc=True):
			self.como(self.eu, pagamento.marcar, frete, FINAL, 1)
		with self.freeze_time("2027-01-01 03:30:00", is_utc=True):
			self.como(self.eu, pagamento.marcar, outro, FINAL, 1)
			self.assertEqual(self.do_mes(mes=None)["mes"], "2027-01")
		for mes, quem in (("2026-12", frete), ("2027-01", outro)):
			self.assertEqual([x["frete"] for x in self.do_mes(mes)["linhas"] if x["grupo"] == "Recebido"], [quem], mes)

	def test_a_parcela_aberta_aparece_num_mes_so(self):
		self.externo()
		seguinte = str(add_days(get_first_day(getdate()), 40))[:7]
		self.assertEqual([len(self.linhas(self.do_mes(m), "A receber")) for m in (MES, seguinte)], [1, 0])
		with self.freeze_time(f"{seguinte}-15 12:00:00"):
			self.assertEqual([len(self.linhas(self.do_mes(m), "A receber")) for m in (MES, seguinte)], [0, 1])

	def test_o_frete_cancelado_nao_fica_a_receber(self):
		self.cancelar(self.externo()["frete"]["name"])
		self.assertEqual(self.do_mes()["linhas"], [])

	def test_o_cancelado_do_app_mostra_a_espera_e_nao_o_adiantamento_que_nao_veio(self):
		v = self.enviar(self.fechado(), posicao=A_1_KM)
		with self.daqui_a(hours=9):
			self.cancelar(v["frete"], "Carga cancelada", self.empresa)
			linhas = self.do_mes(today()[:7])["linhas"]
		self.assertGreater(frappe.db.get_value("Frete", v["frete"], "adiantamento"), 0)
		self.assertEqual([(x["grupo"], x["nota"]) for x in linhas], [("Estadias", "Sem documento: acerte com quem contratou")])

	def test_o_csv_abre_no_excel_em_portugues_e_nao_leva_formula(self):
		v = self.em_viagem(nome="=HYPERLINK(\"http://exemplo.invalid\")", valor=1234.5)
		self.lancar(v, descricao="+55; \"posto\"\n-1")
		r = self.baixar("csv")
		self.assertEqual((r.filename, r.filecontent[:3]), (f"resumo-{MES}.csv", b"\xef\xbb\xbf"))
		cabeca, frete, gasto = csv.reader(io.StringIO(r.filecontent.decode("utf-8-sig"), newline=""), delimiter=";")
		self.assertEqual(cabeca, ["Grupo", "Data", "O que é", "Frete", "Quem contratou", "Valor", "Origem", "Observação"])
		self.assertEqual((frete[0], frete[3], frete[4], frete[5]), ("A receber", "Goiânia/GO para São Paulo/SP (externo)", "'=HYPERLINK(\"http://exemplo.invalid\")", "1234,50"))
		self.assertEqual((gasto[1], gasto[5]), (getdate().strftime("%d/%m/%Y"), "812,40"))
		self.assertTrue(gasto[7].startswith("'+55"))

	def test_o_pdf_tem_os_totais_e_diz_que_nao_calcula_imposto(self):
		v = self.em_viagem(nome="Silva & Filhos", valor=1234.5)
		self.lancar(v, descricao="<b>Posto</b>")
		r = self.baixar("pdf")
		self.assertEqual((r.filename, r.filecontent[:5]), (f"resumo-{MES}.pdf", b"%PDF-"))
		texto = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(r.filecontent)).pages).split())
		for trecho in ("A receber: R$ 1.234,50", "Despesas: R$ 812,40", "Silva & Filhos", "<b>Posto</b>", "não calcula imposto"):
			self.assertIn(trecho, texto)

	def test_mes_ou_formato_errado(self):
		for mes, formato, texto in (("2026-13", "csv", "AAAA-MM"), (MES, "xls", "PDF ou CSV")):
			self.recusa(self.eu, resumo.baixar, mes, formato, texto=texto)


class TestExclusao(ComDespesa):
	def test_excluir_a_conta_apaga_o_frete_externo_e_as_despesas_e_deixa_o_frete_do_app(self):
		do_app, v = self.fechado(), self.em_viagem(paradas=self.noutra_semana())
		self.lancar(v, imagem=jpeg())
		self.lancar(do_app)
		self.cancelar(v["frete"])
		with self.assertRaisesRegex(frappe.ValidationError, "1 Frete em aberto"):  # o do app (#124)
			self.como(self.eu, conta.excluir)
		frappe.db.set_value("Frete", do_app["frete"], "situacao", "Cancelado")
		self.como(self.eu, conta.excluir)
		self.assertEqual([frappe.db.exists(d, n) for d, n in (("Frete", v["frete"]), ("Viagem", v["name"]), ("Viagem", do_app["name"]))], [None, None, do_app["name"]])
		for doctype, filtros in (("Despesa da Viagem", {}), ("Parada da Carga", {"parent": v["frete"]}), ("File", {"attached_to_doctype": "Despesa da Viagem"}), ("Deleted Document", {"deleted_doctype": ["in", ["Frete", "Despesa da Viagem"]]})):
			self.assertEqual(frappe.db.count(doctype, filtros), 0, doctype)
