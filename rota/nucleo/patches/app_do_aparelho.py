"""Uma chave de emissão por app (#126): os aparelhos de antes ganham o app em que foram registrados. O app instalado
que já existia é o do Frete e se apresenta como "Bom Trecho 1.0.0 (android 34)"; o resto é navegador, do lugar da nota."""

import frappe


def execute():
	sem_app = {"app": ["is", "not set"]}
	frappe.db.set_value("Aparelho", {**sem_app, "descricao": ["like", "Bom Trecho %"]}, "app", "frete", update_modified=False)
	frappe.db.set_value("Aparelho", sem_app, "app", "nota", update_modified=False)
