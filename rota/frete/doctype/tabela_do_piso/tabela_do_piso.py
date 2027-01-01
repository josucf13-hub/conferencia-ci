import frappe
from frappe import _
from frappe.model.document import Document


class TabeladoPiso(Document):
	def validate(self):
		vistos = set()
		for linha in self.coeficientes:
			if linha.ccd <= 0 or linha.cc < 0 or linha.eixos < 2:
				frappe.throw(_("Linha {0}: confira os eixos, o CCD e o CC.").format(linha.idx))
			if (linha.tipo_carga, linha.eixos) in vistos:
				frappe.throw(_("Linha {0}: {1} com {2} eixos já está na tabela.").format(linha.idx, linha.tipo_carga, linha.eixos))
			vistos.add((linha.tipo_carga, linha.eixos))

	def on_update(self):
		"""Tabela nova recalcula as Cargas abertas, pausa as que ficaram abaixo e avisa. Na fila, para uma Carga com erro não
		desfazer a tabela."""
		from rota.frete import carga

		frappe.enqueue(carga.recalcular_pisos, queue="long", enqueue_after_commit=True, now=frappe.in_test)
