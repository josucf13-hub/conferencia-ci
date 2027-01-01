frappe.ui.form.on("E-mail Simulado", {
	refresh(frm) {
		if (!frm.doc.html) return;
		frm.add_custom_button(__("Ver como a pessoa recebe"), () => {
			const janela = new frappe.ui.Dialog({ title: frm.doc.assunto, size: "large", fields: [{ fieldname: "corpo", fieldtype: "HTML" }] });
			// sandbox: o e-mail só é mostrado, sem script nem acesso ao Desk.
			const quadro = $('<iframe sandbox="" style="width:100%;height:70vh;border:0"></iframe>').attr({ srcdoc: frm.doc.html, title: frm.doc.assunto });
			janela.fields_dict.corpo.$wrapper.append(quadro);
			janela.show();
		});
	},
});
