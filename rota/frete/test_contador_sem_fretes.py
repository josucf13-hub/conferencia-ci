"""O contador convidado (#125) com o Frete ligado: baixa os documentos da Empresa e não vê Carga nem Frete, pelas
ações do Frete, pela API genérica do Frappe."""

import frappe

from rota.emissor.test_contador import LER, ComContador
from rota.frete.test_publicar_carga import ComCarga


class TestContadorSemFretes(ComCarga, ComContador):
	def test_contador_le_os_documentos_da_empresa_e_nenhum_frete(self):
		carga = self.publicar()["name"]
		emitente = frappe.db.get_value("Empresa", self.empresa.empresa, "emitente")
		nota = self.processar(self.nota_da_empresa(self.empresa), self.empresa)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		contador = self.contador_de(self.empresa)
		sistema = self.por_chave(contador, emitente)
		self.assertEqual(self.http(self.empresa, "rota.frete.carga.ler", carga=carga).status_code, 200)

		do_frete = frappe.get_all("DocType", {"module": "Frete", "issingle": 0}, pluck="name")
		self.assertIn("Carga", do_frete)
		for quem in (contador, sistema):
			lista = self.ok(quem, f"{LER}.documentos", emitente=emitente, mes=self.mes)
			self.assertEqual(
				set(lista[0]),
				{"tipo", "numero", "serie", "chave", "situacao", "autorizado_em", "origem_municipio", "origem_uf",
				 "destino_municipio", "destino_uf"},
			)  # fmt: skip
			for metodo, dados in (("mural", {}), ("minhas", {}), ("ler", {"carga": carga})):
				self.assertIn(self.http(quem, f"rota.frete.carga.{metodo}", **dados).status_code, (401, 403), metodo)
			for doctype in do_frete:
				self.assertIn(self.http(quem, f"../resource/{doctype}").status_code, (401, 403), doctype)
			self.assertIn(self.http(quem, f"../resource/Carga/{carga}").status_code, (401, 403))
			parada = self.http(quem, "frappe.client.get_list", doctype="Parada da Carga", parent="Carga")
			self.assertIn(parada.status_code, (401, 403))
