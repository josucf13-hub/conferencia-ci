import frappe
from frappe.model.document import Document

from rota.emissor import ciot_da_viagem


class CIOTdaViagem(Document):
	"""Os campos têm o nome dos da Nota: `rota.emissor.ciot` monta e manda a mensagem à ANTT com um ou com a outra."""

	def on_change(self):
		"""Roda no save e no db_set. No pedido ainda não há o que contar."""
		if not self.flags.in_insert and (self.has_value_changed("ciot_situacao") or self.has_value_changed("ciot_pendente")):
			ciot_da_viagem.avisar(self)

	def reboques_da_viagem(self):
		return [frappe.get_doc("Veiculo", r.reboque) for r in self.reboques]

	def grupos(self):
		"""Um par de origem e destino, ou um por entrega, como na Nota (#115)."""
		return [frappe._dict(
			origem={"cod_mun": r["origem_cod_mun"]}, destino={"cod_mun": r["destino_cod_mun"]}, cep_carga=r["cep_carga"], cep_descarga=r["cep_descarga"],
			distancia_km=r["distancia_km"], destinatario=frappe._dict(documento=self.destinatario_documento),
		) for r in frappe.parse_json(self.rotas) or [self.as_dict()]]  # fmt: skip
