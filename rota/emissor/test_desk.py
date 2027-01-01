"""O Desk da equipe: nada de conteúdo de máquina nos formulários, o menu conforme o que está ligado e os botões da Nota."""

import re
from unittest.mock import patch

import frappe
from frappe import _
from frappe.tests import IntegrationTestCase

from rota.emissor import desk
from rota.emissor.situacao import Codigo
from rota.emissor.test_emissao import Emissao
from rota.nucleo import adaptadores, trilha

MAQUINA = ("Code", "Long Text", "JSON")
NOME_DE_MAQUINA = re.compile(r"(^|_)(hash|sha256|pem|sal|envelope|hmac|metadados|etag)(_|$)|chave_publica|_xml$|^xml$|^objeto$")
# (DocType, campo): por que a equipe precisa ver.
EXCECOES = {
	("Configuracao do Emissor", "raizes_icp_brasil"): "é colado à mão: sem o campo ninguém troca as raízes",
	("Configuracao do Emissor", "nfse_impostos"): "é preenchido à mão pelo contador",
}


class TestFormularios(IntegrationTestCase):
	def test_conteudo_de_maquina_nao_aparece_em_formulario(self):
		visiveis = set()
		for doctype in frappe.get_all("DocType", {"module": ["in", frappe.get_module_list("rota")]}, pluck="name"):
			for campo in frappe.get_meta(doctype).fields:
				if not campo.hidden and (campo.fieldtype in MAQUINA or NOME_DE_MAQUINA.search(campo.fieldname)):
					visiveis.add((doctype, campo.fieldname))
		self.assertEqual(visiveis, set(EXCECOES), "esconda o campo e ponha um botão, ou justifique em EXCECOES")

	def test_a_ajuda_do_campo_nao_manda_procurar_em_manual_nem_cita_numero_de_tarefa(self):
		citam = set()
		for doctype in frappe.get_all("DocType", {"module": ["in", frappe.get_module_list("rota")]}, pluck="name"):
			for campo in frappe.get_meta(doctype).fields:
				if re.search(r"(?i)swagger|plantão fiscal|manuais|FAQ|MOPAA|#\d|__Auth|\bADR\b|Traefik|logrotate|\bworker\b|adaptador|DFeDist|veicReboque|infBanc|SubjectPublicKey|DCS PEF", campo.description or ""):
					citam.add((doctype, campo.fieldname))
		self.assertEqual(citam, set())

	def test_nome_e_moeda_aparecem_em_portugues(self):
		trilha.site_do_brasil()
		self.assertTrue(frappe.db.get_value("Currency", "BRL", "enabled"))
		self.assertEqual(_("Configuracao do Emissor", "pt-BR"), "Configuração do Emissor")
		self.assertEqual(_("Last Edited By {0}", "pt-BR"), "Editado por {0}")


class TestMenu(IntegrationTestCase):
	def grupos(self, papeis, paa=0, ambiente="Homologação"):
		itens = [{"type": "Section Break", "label": g} for g in ("Clientes", desk.PAA, desk.SIMULADOR, desk.PRIVACIDADE)]
		itens = [i for g in itens for i in (g, {"type": "Link", "label": f"de {g['label']}"})]
		boot = frappe._dict(module_sidebars={"Emissor": {"items": itens}})
		with (
			patch.object(frappe.db, "get_single_value", return_value=paa),
			patch.object(adaptadores, "ambiente", return_value=ambiente),
			patch.object(frappe, "get_roles", return_value=papeis),
		):
			desk.menu(boot)
		itens = boot.module_sidebars["Emissor"]["items"]
		self.assertEqual(len(itens) % 2, 0)  # o grupo sai com os links dele
		return {i["label"] for i in itens if i["type"] == "Section Break"}

	def test_grupo_que_nao_serve_agora_some(self):
		self.assertEqual(self.grupos(["System Manager"]), {"Clientes"})
		self.assertEqual(self.grupos(["System Manager"], paa=1, ambiente="Simulado"), {"Clientes", desk.PAA, desk.SIMULADOR})
		self.assertEqual(self.grupos([trilha.PAPEIS[0]]), {"Clientes", desk.PRIVACIDADE})

	def test_quem_nao_tem_o_menu_entra_do_mesmo_jeito(self):
		desk.menu(frappe._dict())


class TestNota(Emissao):
	def emitida(self):
		nome = self.nova_nota()
		self.emitir_e_processar(nome)
		return nome

	def test_resumo_diz_o_que_e_e_o_que_fazer(self):
		nome = self.emitida()
		frappe.set_user("Administrator")
		r = desk.resumo(nome)
		doc = frappe.get_doc("Nota", nome)
		self.assertEqual(r["trajeto"], f"{doc.origem_municipio} a {doc.destino_municipio}")
		self.assertEqual(doc.get_title(), r["trajeto"])
		cte = r["documentos"][0]
		self.assertEqual(cte["titulo"], f"CT-e {doc.documentos[0].numero}, {r['trajeto']}")
		self.assertTrue(cte["tem_xml"] and cte["tem_pdf"])
		self.assertIn("Descarreguei", r["fazer"])
		situacoes = frappe.get_meta("Nota").get_field("situacao").options.split("\n")
		self.assertEqual(set(desk.FAZER), set(situacoes))

	def test_o_que_fazer_nunca_diz_nada_quando_o_motivo_pede_algo(self):
		nome = self.emitida()
		frappe.set_user("Administrator")
		so_informam = {Codigo.REGISTRADO, Codigo.SEM_VINCULO}
		for codigo in Codigo:
			for situacao in ("Autorizada", "Só CT-e autorizado"):
				if (codigo, situacao) == (Codigo.MDFE_DA_TRANSPORTADORA, "Autorizada"):
					continue  # o MDF-e é o dela: a Nota para em Só CT-e autorizado
				with self.subTest(codigo=codigo, situacao=situacao):
					frappe.db.set_value("Nota", nome, {"situacao": situacao, "motivo_codigo": str(codigo), "motivo_situacao": "Um motivo."})
					self.assertTrue(codigo in so_informam or not desk.resumo(nome)["fazer"].startswith("Nada"))
		frappe.db.set_value("Nota", nome, {"situacao": "Autorizada", "motivo_codigo": str(Codigo.FALTA_COLETA)})
		self.assertIn("Coletei", desk.resumo(nome)["fazer"])
		frappe.db.set_value("Nota", nome, {"motivo_codigo": None, "motivo_situacao": None})
		self.assertTrue(desk.resumo(nome)["fazer"].startswith("Nada"))

	def test_xml_baixa_e_a_conferencia_acusa_o_que_mudou(self):
		from rota.emissor import guarda

		nome = self.emitida()
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Nota", nome)
		linha = doc.documentos[0].name
		desk.baixar_xml(nome, linha)
		self.assertIn("cteProc", frappe.local.response.filecontent)
		self.assertRaisesRegex(frappe.ValidationError, "ainda não foi para a guarda", desk.conferir_xml, nome, linha)
		guarda.guardar(doc, "Documento da Nota", linha)
		self.assertTrue(desk.conferir_xml(nome, linha)["integro"])
		frappe.db.set_value("Documento da Nota", linha, "sha256", "0" * 64)
		self.assertFalse(desk.conferir_xml(nome, linha)["integro"])
		self.assertRaises(frappe.DoesNotExistError, desk.baixar_xml, nome, "de-outra-nota")
