frappe.ui.form.on("Tabela do RNTRC", {
	refresh(frm) {
		// O CSV da ANTT passa dos 25 MB do Frappe: vai ao `anexar`, que aceita até 300 MB só da equipe (pendência 54c).
		frm.set_df_property("arquivo", "options", {
			method: "rota.nucleo.doctype.tabela_do_rntrc.tabela_do_rntrc.anexar",
			restrictions: { max_file_size: 300 * 1024 * 1024 },
		});
		// shortcut: a parte cheia de 25 MB passa do limite do upload_file (413); 20 MB vale para a aba toda, sem efeito nos outros envios.
		frappe.boot.file_chunk_size = 20 * 1024 * 1024;
		const rodando = ["Na fila", "Importando"].includes(frm.doc.situacao);
		if (frm.doc.arquivo && !rodando) {
			frm.add_custom_button(__("Atualizar"), () =>
				frm
					.save()
					.then(() => frappe.call("rota.nucleo.doctype.tabela_do_rntrc.tabela_do_rntrc.atualizar"))
					.then(() => frm.reload_doc())
			);
		}
		// O andamento vem do job na fila long: relê o formulário enquanto ele roda.
		if (rodando) setTimeout(() => frm.reload_doc(), 3000);
	},
});
