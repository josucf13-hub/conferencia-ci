// O resumo da Nota para quem atende: o que é, o que fazer e os documentos. XML e hash ficam atrás de botões (rota/emissor/desk.py).
const NOTA = "rota.emissor.desk.";
const esc = (texto) => frappe.utils.escape_html(texto || "");

frappe.ui.form.on("Nota", {
	refresh(frm) {
		if (frm.is_new()) return;
		esconder_vazios(frm);
		frappe.call({ method: NOTA + "resumo", type: "GET", args: { nota: frm.doc.name } }).then((r) => mostrar(frm, r.message));
	},
});

function esconder_vazios(frm) {
	const vazio = (df) => {
		const valor = frm.doc[df.fieldname];
		return Array.isArray(valor) ? !valor.length : !valor;
	};
	const de_dado = (df) => !["Section Break", "Column Break", "Tab Break", "HTML"].includes(df.fieldtype) && !df.hidden;
	const vazios = frm.meta.fields.filter((df) => de_dado(df) && vazio(df) && df.fieldname !== "trava_legal");
	vazios.forEach((df) => frm.toggle_display(df.fieldname, Boolean(frm.mostrar_vazios)));
	frm.add_custom_button(frm.mostrar_vazios ? __("Esconder campos vazios") : __("Mostrar campos vazios"), () => {
		frm.mostrar_vazios = !frm.mostrar_vazios;
		frm.refresh();
	});
}

function mostrar(frm, r) {
	const linha = (rotulo, valor) => (valor ? `<div class="col-sm-6 mb-3"><div class="text-muted small">${rotulo}</div><div>${esc(valor)}</div></div>` : "");
	const botao = (acao, d, texto) => `<button type="button" class="btn btn-xs btn-default mr-1" data-acao="${acao}" data-linha="${esc(d.linha)}">${texto}</button>`;
	const item = (d) => `<div class="py-3 border-top">
		<div><b>${esc(d.titulo)}</b>${d.situacao ? ` <span class="text-muted">${esc(d.situacao)}</span>` : ""}</div>
		${d.motivo ? `<div class="text-muted">${esc(d.motivo)}</div>` : ""}
		<div class="mt-2">${d.tem_pdf ? botao("pdf", d, __("Ver em PDF")) : ""}${d.tem_xml ? botao("xml", d, __("Baixar XML")) : ""}${
			d.guardado ? botao("conferir", d, __("Conferir integridade")) : ""}</div></div>`;
	const caixa = frm.get_field("resumo_html").$wrapper;
	caixa.html(`<div class="mb-4"><h4 class="mb-1">${esc(r.situacao)}</h4>
		${r.motivo ? `<p>${esc(r.motivo)}</p>` : ""}<p><b>${__("O que fazer:")}</b> ${esc(r.fazer)}</p></div>
		<div class="row">${linha(__("Cliente"), r.cliente)}${linha(__("Trajeto"), r.trajeto)}${linha(__("Frete"), r.frete)}${linha(__("Carga"), r.carga)}</div>
		<h5 class="mt-3">${__("Documentos")}</h5>
		${r.documentos.map(item).join("") || `<p class="text-muted">${__("Nenhum documento emitido ainda.")}</p>`}
		${r.eventos.length ? `<h5 class="mt-4">${__("Eventos")}</h5>${r.eventos.map(item).join("")}` : ""}
		${r.antt.length ? `<h5 class="mt-4">${__("Conferência na ANTT")}</h5>${r.antt.map(item).join("")}` : ""}`);

	const nota = frm.doc.name;
	const abrir = (metodo, args) => window.open(`/api/method/${metodo}?${new URLSearchParams({ nota, ...args })}`);
	const acoes = {
		pdf: (d) => abrir("rota.emissor.emissao.baixar", { tipo: d.tipo, chave: d.chave }),
		xml: (d) => abrir(NOTA + "baixar_xml", { linha: d.linha }),
		conferir: (d) => frappe.call({ method: NOTA + "conferir_xml", type: "GET", args: { nota, linha: d.linha }, freeze: true }).then(({ message }) =>
			frappe.msgprint(message.integro
				? { title: __("Íntegro"), indicator: "green", message: __("O XML é o mesmo que foi para a guarda legal.") }
				: { title: __("Alterado"), indicator: "red", message: __("O XML de hoje não é o que foi para a guarda legal. Avise a equipe técnica.") })
		),
	};
	caixa.off("click").on("click", "[data-acao]", (ev) => {
		const { acao, linha: nome } = ev.currentTarget.dataset;
		acoes[acao]([...r.documentos, ...r.eventos].find((d) => d.linha === nome));
	});
}
