// Linha sem CST não emite: a lista diz quem ela barra, em vez de mostrar 0%.
frappe.listview_settings["Aliquota de ICMS"] = {
	hide_name_column: true,
	add_fields: ["cst", "tipo_servico", "uf_inicio", "uf_fim"],
	get_indicator(doc) {
		if (doc.cst) return [__("Pronta"), "green", "cst,is,set"];
		const quem = doc.tipo_servico === "Subcontratação" ? __("subcontratado") : __("frete");
		return [__("A preencher pelo contador: barra {0} que começa em {1}", [quem, doc.uf_inicio]), "orange", "cst,is,not set"];
	},
	formatters: {
		aliquota: (valor, df, doc) => (doc.cst || valor ? `${format_number(valor, null, 2)}%` : ""),
	},
};
