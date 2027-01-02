// A fila abre nas contestadas, do prazo mais curto ao mais longo (#105). Mesma lista em toda fila do Frete.
frappe.listview_settings["Estadia"] = {
	filters: [["situacao", "=", "Contestada"]],
	add_fields: ["situacao", "decidir_ate"],
	get_indicator(doc) {
		if (doc.situacao !== "Contestada") {
			return [__(doc.situacao), { Negada: "red", "A acertar": "orange" }[doc.situacao] || "green", `situacao,=,${doc.situacao}`];
		}
		return doc.decidir_ate < frappe.datetime.now_datetime()
			? [__("Prazo vencido"), "red", `situacao,=,Contestada|decidir_ate,<,${frappe.datetime.now_datetime()}`]
			: [__("Contestada"), "orange", "situacao,=,Contestada"];
	},
};
