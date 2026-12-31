import frappe
from frappe.tests import IntegrationTestCase
from rq.timeouts import JobTimeoutException

from rota.nucleo import jobs


class TestUmAUm(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(lambda: (frappe.db.delete("Error Log", {"method": ["like", "Teste um a um%"]}), frappe.db.commit()))  # nosemgrep: frappe-manual-commit  # limpeza do teste

	def test_o_item_com_erro_nao_prende_os_outros_e_vai_uma_vez_por_dia_ao_error_log(self):
		feitos = []

		def acao(item):
			if item == "b":
				raise ValueError("quebrou")
			feitos.append(item)

		jobs.um_a_um("Teste um a um", ["a", "b", "c"], acao)
		jobs.um_a_um("Teste um a um", ["b"], acao)
		self.assertEqual(feitos, ["a", "c"])
		self.assertEqual(frappe.db.count("Error Log", {"method": "Teste um a um: b"}), 1)

	def test_o_tempo_esgotado_do_job_para_a_lista(self):
		def acao(_item):
			raise JobTimeoutException("acabou")

		with self.assertRaises(JobTimeoutException):
			jobs.um_a_um("Teste um a um", ["a"], acao)
		self.assertFalse(frappe.db.count("Error Log", {"method": "Teste um a um: a"}))
