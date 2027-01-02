// A fila abre nos pedidos que faltam decidir, do prazo mais curto ao mais longo (#120). Mesma lista em toda fila do Frete.
frappe.listview_settings["Contestacao da Reputacao"] = {
	filters: [["situacao", "=", "Aberta"]],
	add_fields: ["situacao", "decidir_ate"],
	get_indicator(doc) {
		if (doc.situacao !== "Aberta") {
			return [__(doc.situacao), doc.situacao === "Retirada" ? "green" : "gray", `situacao,=,${doc.situacao}`];
		}
		return doc.decidir_ate < frappe.datetime.now_datetime()
			? [__("Prazo vencido"), "red", `situacao,=,Aberta|decidir_ate,<,${frappe.datetime.now_datetime()}`]
			: [__("Aberta"), "orange", "situacao,=,Aberta"];
	},
};
