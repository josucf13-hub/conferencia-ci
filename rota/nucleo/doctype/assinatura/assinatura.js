// No plano que o simulador criou o Asaas não existe: o botão faz o que o webhook do pagamento faria (#90).
frappe.ui.form.on("Assinatura", {
	refresh(frm) {
		if (frm.doc.__onload?.simulado && frm.doc.asaas_assinatura) {
			frm.add_custom_button(__("Simular pagamento"), () =>
				frappe.call("rota.nucleo.plano.simular_pagamento", { assinatura: frm.doc.name }).then(() => frm.reload_doc())
			);
		}
	},
});
