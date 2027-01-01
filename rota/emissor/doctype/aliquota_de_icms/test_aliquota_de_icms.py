"""Tabela de ICMS do contador (#58): 27 UFs já criadas, papel Contador que só vê as tabelas de tributos, trilha e pendência."""

import frappe
from frappe.tests import IntegrationTestCase

from rota.emissor.doctype.aliquota_de_icms.aliquota_de_icms import PAPEL, papel_e_ufs, ufs
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import pendencias

CONTADOR = "contador-teste-58@example.com"
FONTE = "https://teste-58.invalid/ricms"
DOCTYPE = "Aliquota de ICMS"
DO_CONTADOR = {DOCTYPE, "ICMS do Autonomo", "Descontos do Autonomo"}


def contador():
	if not frappe.db.exists("User", CONTADOR):
		usuario = frappe.get_doc(
			{"doctype": "User", "email": CONTADOR, "first_name": "Contador", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		usuario.add_roles(PAPEL)
	return CONTADOR


def falta_icms(tipo="a preencher"):
	"""Item do que falta: "a preencher" é a linha normal; "de subcontratação", a do subcontratado (#86)."""
	itens = [p["item"] for p in pendencias(frappe.get_doc("Configuracao do Emissor"), "Produção")]
	return next((i for i in itens if i.startswith(f"Alíquota de ICMS {tipo}")), "")


class TestTabelaDoContador(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_as_27_ufs_ja_vem_criadas_para_completar_e_nao_duplicam_no_migrate(self):
		papel_e_ufs()
		papel_e_ufs()
		self.assertEqual(len(ufs()), 27)
		for tipo in ("Normal", "Subcontratação"):  # o contador preenche a subcontratação por estado (#86)
			with self.subTest(tipo=tipo):
				vazias = frappe.get_all(
					DOCTYPE, filters={"cst": ("is", "not set"), "tipo_servico": tipo}, pluck="uf_inicio"
				)
				self.assertEqual(sorted(vazias), sorted(ufs()))

	def test_a_aliquota_vem_sugerida_com_a_fonte_e_nao_mexe_no_que_o_contador_pos(self):
		de = lambda uf: frappe.get_doc(DOCTYPE, {"tipo_servico": "Normal", "uf_inicio": uf, "uf_fim": ("is", "not set")})  # noqa: E731
		de("SP").db_set({"aliquota": 0, "fonte": None, "cst": None})
		de("GO").db_set({"aliquota": 7, "fonte": FONTE, "cst": None})
		papel_e_ufs()
		sp, go = de("SP"), de("GO")
		self.assertEqual((sp.aliquota, sp.cst or ""), (12, ""))  # sem CST: continua sem emitir
		self.assertIn("art. 54, I", sp.fonte)
		self.assertEqual((go.aliquota, go.fonte), (7, FONTE))

	def test_contador_edita_a_tabela_e_nao_le_nenhum_outro_doctype(self):
		usuario = contador()
		self.assertTrue(frappe.db.get_value("Role", PAPEL, "desk_access"))
		for tabela in DO_CONTADOR:
			for ptype in ("read", "write", "create"):
				self.assertTrue(frappe.has_permission(tabela, ptype, user=usuario), (tabela, ptype))
			self.assertFalse(frappe.has_permission(tabela, "delete", user=usuario))  # termina pela vigência

		outros = frappe.get_all(
			"DocType", filters={"module": ("in", ["Nucleo", "Emissor", "Frete"]), "istable": 0}, pluck="name"
		) + ["Role", "System Settings", "Version", "Evento de Auditoria"]
		for doctype in set(outros) - DO_CONTADOR:
			with self.subTest(doctype=doctype):
				self.assertFalse(frappe.has_permission(doctype, "read", user=usuario))
		# User: todo usuário lê o próprio cadastro (Frappe); o de outro, não.
		self.assertFalse(frappe.has_permission("User", "read", doc="Administrator", user=usuario))

	def test_no_desk_o_contador_so_ve_o_modulo_emissor_e_nele_so_a_tabela(self):
		usuario = contador()
		self.assertEqual(frappe.db.get_value("User", usuario, "module_profile"), PAPEL)
		frappe.set_user(usuario)
		from frappe.boot import get_bootinfo

		def visiveis(itens):
			# O servidor manda o título de uma seção sem links; o Desk o esconde (#70).
			return [
				i.get("label") for k, i in enumerate(itens)
				if i.get("type") != "Section Break" or (k + 1 < len(itens) and itens[k + 1].get("child"))
			]  # fmt: skip

		barras = {
			modulo: visiveis(barra.get("items") or [])
			for modulo, barra in (get_bootinfo().get("module_sidebars") or {}).items()
		}
		self.assertEqual(barras, {"Emissor": ["Tributos", "Alíquotas de ICMS", "Descontos do autônomo"]})  # o ICMS do autônomo só com a CNTA ligada

	def test_cada_mudanca_do_contador_fica_na_trilha(self):
		frappe.set_user(contador())
		linha = frappe.get_doc(DOCTYPE, {"uf_inicio": "AC", "cst": ("is", "not set")})
		linha.update({"cst": "00", "aliquota": 12, "inicio_vigencia": "2026-01-01", "fonte": FONTE})
		linha.save(ignore_version=False)  # o Frappe não grava Version nos testes sem pedir
		frappe.set_user("Administrator")

		versao = frappe.get_last_doc("Version", filters={"ref_doctype": DOCTYPE, "docname": linha.name})
		self.assertEqual(versao.owner, CONTADOR)
		mudou = {campo: (de, para) for campo, de, para in frappe.parse_json(versao.data)["changed"]}
		self.assertEqual(mudou["cst"], ("", "00"))
		self.assertEqual(mudou["aliquota"], (0.0, "12"))  # o Frappe grava o novo valor já formatado

	def test_uf_vazia_aparece_no_que_falta_para_producao_e_some_quando_preenchida(self):
		self.assertIn("todos os estados", falta_icms())
		frappe.get_doc(DOCTYPE, {"uf_inicio": "AC", "cst": ("is", "not set"), "tipo_servico": "Normal"}).update(
			{"cst": "00", "aliquota": 12, "inicio_vigencia": "2026-01-01", "fonte": FONTE}
		).save()
		self.assertNotIn("AC", falta_icms().split(": ", 1)[1])
		self.assertIn("SP", falta_icms())

	def test_subcontratacao_vazia_aparece_a_parte_no_que_falta_para_producao(self):
		frappe.get_doc(DOCTYPE, {"uf_inicio": "AC", "cst": ("is", "not set"), "tipo_servico": "Normal"}).update(
			{"cst": "00", "aliquota": 12, "inicio_vigencia": "2026-01-01", "fonte": FONTE}
		).save()
		self.assertIn("todos os estados", falta_icms("de subcontratação"))
		frappe.get_doc(DOCTYPE, {"uf_inicio": "AC", "cst": ("is", "not set"), "tipo_servico": "Subcontratação"}).update(
			{"cst": "41", "inicio_vigencia": "2026-01-01", "fonte": FONTE}
		).save()
		self.assertNotIn("AC", falta_icms("de subcontratação").split(": ", 1)[1])

	def test_so_a_linha_interna_tira_a_uf_do_que_falta(self):
		# Entre UFs o CST vem da linha interna (tributos.grupo_do_icms): sem ela, a UF ainda falta.
		frappe.get_doc(
			{"doctype": DOCTYPE, "uf_inicio": "AC", "uf_fim": "SP", "cst": "00", "aliquota": 12,
			"inicio_vigencia": "2026-01-01", "fonte": FONTE}
		).insert()  # fmt: skip
		self.assertIn("todos os estados", falta_icms())
		frappe.get_doc(
			{"doctype": DOCTYPE, "uf_inicio": "AC", "uf_fim": "AC", "cst": "00", "aliquota": 19,
			"inicio_vigencia": "2026-01-01", "fonte": FONTE}
		).insert()  # fmt: skip
		self.assertNotIn("AC", falta_icms().split(": ", 1)[1])

	def test_linha_com_cst_pede_vigencia_e_fonte(self):
		linha = frappe.get_doc({"doctype": DOCTYPE, "uf_inicio": "GO", "cst": "00", "aliquota": 12})
		with self.assertRaises(frappe.ValidationError):
			linha.insert()
