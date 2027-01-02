// Linha sem CST não emite: a lista diz o que falta, em vez de mostrar 0%. Abre nas do tipo Normal, as mais usadas.
frappe.listview_settings["Aliquota de ICMS"] = {
	hide_name_column: true,
	filters: [["tipo_servico", "=", "Normal"]],
	add_fields: ["cst", "tipo_servico", "uf_inicio", "uf_fim"],
	get_indicator(doc) {
		if (doc.cst) return [__("Pronta"), "green", "cst,is,set"];
		return [__("Falta o contador"), "orange", "cst,is,not set"];
	},
	formatters: {
		aliquota: (valor, df, doc) => (doc.cst || valor ? `${format_number(valor, null, 2)}%` : ""),
	},
};
