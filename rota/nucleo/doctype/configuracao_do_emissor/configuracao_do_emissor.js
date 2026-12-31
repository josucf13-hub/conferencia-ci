const METODO = "rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor.";

frappe.ui.form.on("Configuracao do Emissor", {
	refresh(frm) {
		const onload = frm.doc.__onload || {};
		mostrar_pendencias(frm, onload.pendencias || []);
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
		if (frm.doc.ambiente === "Simulado") {
			frm.add_custom_button(__("E-mails e códigos simulados"), () => frappe.set_route("List", "E-mail Simulado"));
		}
	},
});

function mostrar_pendencias(frm, pendencias) {
	const grupo = (trava, titulo) => {
		const itens = pendencias.filter((p) => p.trava === trava);
		if (!itens.length) return `<p><b>${titulo}</b>: ${__("nada pendente")}</p>`;
		return `<p><b>${titulo}</b></p><ul>${itens
			.map((p) => `<li>${frappe.utils.escape_html(p.item)}</li>`)
			.join("")}</ul>`;
	};
	frm.get_field("pendencias_html").$wrapper.html(
		grupo("Certificado próprio", __("Trava o certificado próprio (e tudo)")) +
			grupo("CNTA", __("Trava só a CNTA (conta com o PAA ligado)")) +
			grupo("Frete", __("Trava só o Frete (conta com o Frete ligado)")) +
			grupo("Produtor rural", __("Trava só o produtor rural com CPF (conta com a chave dele ligada)")) +
			grupo("Função sem parecer", __("Trava a Produção até registrar o parecer ou desligar a função")) +
			grupo("App instalado", __("Trava só o app do Frete no Android e no iPhone; no navegador, o Frete funciona")) +
			grupo("", __("Não trava, mas espera uma decisão"))
	);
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
