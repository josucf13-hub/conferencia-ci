frappe.ui.form.on("Fonte Oficial", {
	refresh(frm) {
		const chamar = (metodo, mais) =>
			frappe.call(`rota.nucleo.fontes.${metodo}`, { nome: frm.doc.name, ...mais }).then(() => {
				frappe.show_alert(__("Pedido feito"));
				setTimeout(() => frm.reload_doc(), 3000);
			});
		frm.add_custom_button(__("Conferir agora"), () => chamar("conferir_agora"));
		const aprova = frm.doc.modo === "Espera uma pessoa" && frm.doc.situacao === "Mudou: veja";
		if (aprova) {
			frm.add_custom_button(__("Aprovar"), () =>
				frappe.prompt(
					{ fieldname: "inicio", fieldtype: "Date", label: __("Vale a partir de"), reqd: 1, description: frappe.utils.escape_html(frm.doc.resumo) },
					({ inicio }) => chamar("aprovar", { inicio }),
					__("Aprovar a mudança"),
					__("Aprovar")
				)
			).addClass("btn-primary");
		}
		// A que espera arquivo só fica em dia com o arquivo; a página que só gente abre, com o Já vi.
		if (frm.doc.situacao === "Mudou: veja" || (frm.doc.situacao === "Esperando o arquivo" && frm.doc.modo === "Só avisa"))
			frm.add_custom_button(aprova ? __("Não muda nada") : __("Já vi"), () => chamar("ja_vi"));
	},
});
