// A fila abre nos pedidos que faltam decidir, do prazo mais curto ao mais longo (#111). Mesma lista em toda fila do Frete.
frappe.listview_settings["Carga Recusada"] = {
	filters: [["situacao", "=", "Com a plataforma"]],
	add_fields: ["situacao", "decidir_ate"],
	get_indicator(doc) {
		if (doc.situacao !== "Com a plataforma") {
			return [__(doc.situacao), { "Com a Empresa": "blue", "Oferta feita": "blue", Cancelada: "red" }[doc.situacao] || "green", `situacao,=,${doc.situacao}`];
		}
		return doc.decidir_ate < frappe.datetime.now_datetime()
			? [__("Prazo vencido"), "red", `situacao,=,Com a plataforma|decidir_ate,<,${frappe.datetime.now_datetime()}`]
			: [__("Com a plataforma"), "orange", "situacao,=,Com a plataforma"];
	},
};
