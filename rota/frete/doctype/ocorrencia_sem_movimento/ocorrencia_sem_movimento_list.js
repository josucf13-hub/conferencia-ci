// A fila abre nos casos que esperam, do que a equipe pode encerrar primeiro ao último (#127). Até a data, a vez é das partes.
frappe.listview_settings["Ocorrencia sem Movimento"] = {
	filters: [["situacao", "=", "Aberta"]],
	add_fields: ["situacao", "decidir_ate"],
	get_indicator(doc) {
		if (doc.situacao !== "Aberta") {
			return [__(doc.situacao), "green", `situacao,=,${doc.situacao}`];
		}
		return doc.decidir_ate < frappe.datetime.now_datetime()
			? [__("Já pode encerrar"), "red", `situacao,=,Aberta|decidir_ate,<,${frappe.datetime.now_datetime()}`]
			: [__("Esperando as partes"), "orange", "situacao,=,Aberta"];
	},
};
