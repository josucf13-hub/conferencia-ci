frappe.ui.form.on("Evento de Auditoria", {
	refresh(frm) {
		const esc = (v) => frappe.utils.escape_html(v === null || v === undefined || v === "" ? __("vazio") : typeof v === "object" ? JSON.stringify(v) : String(v));
		let mudanca = frm.doc.mudanca;
		try {
			mudanca = JSON.parse(mudanca || "{}");
		} catch (e) {
			mudanca = { [__("Detalhe")]: mudanca };
		}
		// O que não é campo do registro também sai com nome de gente.
		const NOMES = { tac: __("CPF ou CNPJ do caminhoneiro") };
		const nome = (campo) => {
			const rotulo = NOMES[campo] || frappe.meta.get_label(frm.doc.referencia_tipo, campo);
			return rotulo && rotulo !== campo ? rotulo : campo.charAt(0).toUpperCase() + campo.slice(1).replace(/_/g, " ");
		};
		const tabela = () => {
			const linhas = Object.entries(mudanca || {}).map(([campo, v]) => {
				const de_para = v && typeof v === "object" && "para" in v;
				return `<tr><td>${esc(nome(campo))}</td><td>${de_para ? `${esc(v.de)} &rarr; ${esc(v.para)}` : esc(v)}</td></tr>`;
			});
			return linhas.length
				? `<div class="control-label">${__("O que mudou")}</div><table class="table table-bordered"><tbody>${linhas.join("")}</tbody></table>`
				: "";
		};
		// o nome do campo como a tela mostra só existe com o formulário dele carregado
		const mostrar = () => frm.get_field("mudanca_html").$wrapper.html(tabela());
		frm.doc.referencia_tipo ? frappe.model.with_doctype(frm.doc.referencia_tipo, mostrar) : mostrar();
		frm.add_custom_button(__("Conferir integridade"), () =>
			frappe.call({ method: "rota.emissor.desk.conferir_auditoria", type: "GET", freeze: true }).then(({ message }) =>
				frappe.msgprint(message.integro
					? { title: __("Íntegro"), indicator: "green", message: __("Nenhum registro de auditoria foi alterado ou apagado.") }
					: { title: __("Alterado"), indicator: "red", message: message.problemas.map(frappe.utils.escape_html).join("<br>") })
			)
		);
	},
});
