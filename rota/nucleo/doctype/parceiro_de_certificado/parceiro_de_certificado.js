frappe.ui.form.on("Parceiro de Certificado", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Gerar credencial"), () =>
			frappe.confirm(__("A credencial anterior deixa de valer. Gerar uma nova?"), () =>
				frappe
					.call({
						method: "rota.nucleo.doctype.parceiro_de_certificado.parceiro_de_certificado.gerar_credencial",
						args: { parceiro: frm.doc.name },
					})
					.then((r) =>
						frappe.msgprint({
							title: __("Credencial do parceiro"),
							message:
								__("Passe ao parceiro por um canal seguro. O segredo não aparece de novo.") +
								`<pre>Authorization: token ${frappe.utils.escape_html(r.message.api_key)}:${frappe.utils.escape_html(r.message.api_secret)}</pre>`,
						})
					)
			)
		);
		// Cada envio, confirmação e retirada de permissão leva o nome do parceiro na mudança.
		// A mudança mora no Dados do Evento (fora do hash, #72c): acha os dados e lista os eventos deles.
		frm.add_custom_button(__("Trilha"), async () => {
			const dados = await frappe.db.get_list("Dados do Evento", {
				filters: { mudanca: ["like", `%${frm.doc.name}%`] },
				pluck: "name",
				limit: 0,
			});
			frappe.set_route("List", "Evento de Auditoria", { dados: ["in", dados.length ? dados : [""]] });
		});
	},
});
