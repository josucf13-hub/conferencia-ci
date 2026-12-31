import frappe
from frappe.tests import IntegrationTestCase


class TestInstalacao(IntegrationTestCase):
	def test_app_instala_com_os_tres_modulos(self):
		modulos = frappe.get_all("Module Def", filters={"app_name": "rota"}, pluck="name")
		self.assertCountEqual(modulos, ["Nucleo", "Emissor", "Frete"])
