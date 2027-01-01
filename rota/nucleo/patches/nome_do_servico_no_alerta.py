import frappe

NOVOS = {
	"Autorizador do CT-e": "SEFAZ, CT-e",
	"Autorizador do MDF-e (SVRS)": "SEFAZ, MDF-e",
	"Distribuição do MDF-e (SVRS)": "SEFAZ, busca do MDF-e",
	"Consulta de cadastro da SEFAZ (credenciamento do CT-e)": "SEFAZ, liberação para emitir CT-e",
	"Consulta de cadastro da SEFAZ": "SEFAZ, liberação para emitir CT-e",
	"Emissor Nacional da NFS-e (Sefin Nacional)": "NFS-e (Emissor Nacional)",
	"OCR da DANFE": "Leitura da foto da DANFE",
	"DFeDistPAA (SVRS)": "Vínculo do autônomo (PAA)",
	"Cifra (OCI Vault)": "Cofre das chaves (OCI Vault)",
	"Trilha do Marco Civil (bucket de 6 meses)": "Registro de acessos (Marco Civil)",
	"Guarda legal (OCI Object Storage)": "Guarda legal dos XML (OCI)",
	"Revogação do certificado (LCR)": "Certificados revogados (LCR)",
}


def execute():
	"""O Alerta aberto fecha pelo nome do serviço: com o nome antigo, ficaria aberto para sempre."""
	for antigo, novo in NOVOS.items():
		for nome in frappe.get_all("Alerta", {"alvo": antigo, "resolvido_em": ["is", "not set"]}, pluck="name"):
			frappe.db.set_value("Alerta", nome, "alvo", novo)
