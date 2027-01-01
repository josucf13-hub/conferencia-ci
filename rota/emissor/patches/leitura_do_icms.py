import json
from pathlib import Path

import frappe

from rota.emissor.doctype.aliquota_de_icms import aliquota_de_icms


def execute():
	"""A data da leitura da norma nas linhas que o app sugeriu (carga.json) e ninguém trocou a fonte."""
	carga = json.loads(Path(aliquota_de_icms.__file__).with_name("carga.json").read_text(encoding="utf-8"))
	for uf, dados in carga.items():
		frappe.db.set_value(
			"Aliquota de ICMS", {"uf_inicio": uf, "fonte": dados["fonte"], "conferida_em": ["is", "not set"]}, "conferida_em", aliquota_de_icms.LIDA_EM
		)
