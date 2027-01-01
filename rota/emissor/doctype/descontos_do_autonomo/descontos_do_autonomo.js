frappe.ui.form.on("Descontos do Autonomo", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.atualizado_pelo_app_em) return;
		const voltar = !frm.doc.desativada;
		frm.add_custom_button(voltar ? __("Voltar à anterior") : __("Usar esta de novo"), () =>
			frm.set_value("desativada", voltar ? 1 : 0).then(() => frm.save())
		);
	},
});
