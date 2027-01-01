const METODO = "rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor.";

frappe.ui.form.on("Configuracao do Emissor", {
	refresh(frm) {
		const onload = frm.doc.__onload || {};
		quem_preenche(frm, onload.quem_preenche || {});
		frm.add_custom_button(__("O que falta"), () => frappe.set_route("visao-geral"));
		frm.set_df_property("respostas_simulador", "description", frappe.utils.escape_html(onload.quem_atende || ""));
		opcoes_das_respostas(frm, onload.respostas || {});
		for (const [integracao, nome] of Object.entries(onload.integracoes || {})) {
			frm.add_custom_button(
				nome,
				() =>
					frappe
						.call({ method: METODO + "testar_conexao", args: { integracao } })
						.then((r) => frappe.msgprint({ title: __("Testar conexão: {0}", [nome]), message: r.message })),
				__("Testar conexão")
			);
		}
		for (const [qual, rotulo] of [
			["plataforma", __("A1 do Emitente de teste")],
			["cnta", __("e-CNPJ A1 da CNTA")],
			["operadora", __("e-CNPJ A1 da operadora")],
		]) {
			frm.add_custom_button(rotulo, () => enviar_a1(frm, qual, rotulo), __("Enviar A1"));
		}
		if (frm.doc.asaas_chave) {
			frm.add_custom_button(__("Criar webhook do Asaas"), () =>
				frappe
					.call({ method: "rota.nucleo.plano.criar_webhook", freeze: true })
					.then((r) => frappe.msgprint({ title: __("Webhook do Asaas"), message: r.message }))
					.then(() => frm.reload_doc())
			);
		}
		if (frm.doc.ambiente === "Simulado") {
			frm.add_custom_button(__("E-mails e códigos simulados"), () => frappe.set_route("List", "E-mail Simulado"));
		}
	},
});

// Cada campo vazio diz quem preenche: a lista do que falta fica na Visão geral.
function quem_preenche(frm, quem) {
	for (const [campo, pessoa] of Object.entries(quem)) {
		const df = frm.get_field(campo).df;
		df.descricao ??= df.description || "";
		frm.set_df_property(campo, "description", frm.doc[campo] ? df.descricao : `<b>${__("Vazio. Quem preenche: {0}.", [pessoa])}</b> ${df.descricao}`);
	}
}

function opcoes_das_respostas(frm, respostas) {
	for (const linha of frm.doc.respostas_simulador || []) {
		const campo = frappe.meta.get_docfield("Resposta do Simulador", "resposta", linha.name);
		campo.options = (respostas[linha.integracao] || []).join("\n");
	}
	frm.refresh_field("respostas_simulador");
}

// O arquivo vai em base64 direto para a ação: um campo Attach criaria um File, e o A1 não pode virar File.
function enviar_a1(frm, qual, rotulo) {
	const dialogo = new frappe.ui.Dialog({
		title: __("Enviar {0}", [rotulo]),
		fields: [
			{ fieldname: "arquivo", fieldtype: "HTML", options: '<input type="file" accept=".pfx,.p12">' },
			{ fieldname: "senha", fieldtype: "Password", label: __("Senha do certificado"), reqd: 1 },
		],
		primary_action_label: __("Enviar"),
		primary_action({ senha }) {
			const arquivo = dialogo.fields_dict.arquivo.$wrapper.find("input")[0].files[0];
			if (!arquivo) return frappe.msgprint(__("Escolha o arquivo .pfx."));
			const leitor = new FileReader();
			leitor.onload = () =>
				frappe
					.call({
						method: METODO + "enviar_a1",
						args: { qual, pfx_secret: leitor.result.split(",")[1], password: senha },
						freeze: true,
					})
					.then((r) => {
						dialogo.hide();
						frappe.show_alert({ message: __("Certificado de {0} guardado.", [r.message.titular]), indicator: "green" });
						frm.reload_doc();
					});
			leitor.readAsDataURL(arquivo);
		},
	});
	dialogo.show();
}
