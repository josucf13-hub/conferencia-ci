// A fila abre no que falta conferir, do prazo mais curto ao mais longo.
frappe.listview_settings["Validacao do Caminhoneiro"] = {
	filters: [["situacao", "=", "Em conferência"]],
	add_fields: ["situacao", "decidir_ate"],
	get_indicator(doc) {
		if (doc.situacao !== "Em conferência") {
			return [__(doc.situacao), doc.situacao === "Em ordem" ? "green" : "gray", `situacao,=,${doc.situacao}`];
		}
		return doc.decidir_ate && doc.decidir_ate < frappe.datetime.now_datetime()
			? [__("Prazo vencido"), "red", `situacao,=,Em conferência|decidir_ate,<,${frappe.datetime.now_datetime()}`]
			: [__("Em conferência"), "orange", "situacao,=,Em conferência"];
	},
};
