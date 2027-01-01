// Fonte que o app ainda não abriu não tem situação gravada: a lista diz isso, em vez de ficar em branco.
const COR_DA_FONTE = { "Em dia": "green", "Lendo de novo": "blue", "Mudou: veja": "orange", "Esperando o arquivo": "orange" };
frappe.listview_settings["Fonte Oficial"] = {
	add_fields: ["situacao"],
	get_indicator: (doc) =>
		doc.situacao
			? [__(doc.situacao), COR_DA_FONTE[doc.situacao] || "red", `situacao,=,${doc.situacao}`]
			: [__("Ainda não conferida"), "gray", "situacao,is,not set"],
};
