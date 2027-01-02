// "Atrasada" sai da cobrança vencida, com a regra da Visão geral: a situação gravada continua "Assinada".
const ATRASADAS = new Set();
const CORES = { "Em teste": "blue", Assinada: "green", Cancelada: "gray" };

frappe.listview_settings["Assinatura"] = {
	add_fields: ["situacao"],
	get_indicator(doc) {
		if (doc.__onload ? doc.__onload.atrasada : ATRASADAS.has(doc.name)) return [__("Atrasada"), "red", "situacao,=,Assinada"];
		return [__(doc.situacao), CORES[doc.situacao], `situacao,=,${doc.situacao}`];
	},
	refresh(lista) {
		frappe.call({ method: "rota.nucleo.doctype.assinatura.assinatura.atrasadas", type: "GET" }).then(({ message }) => {
			if (message.length === ATRASADAS.size && message.every((nome) => ATRASADAS.has(nome))) return;
			ATRASADAS.clear();
			message.forEach((nome) => ATRASADAS.add(nome));
			lista.render_list();
		});
	},
};
