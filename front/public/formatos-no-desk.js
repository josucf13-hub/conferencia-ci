// No Desk, as listas, os relatórios e os campos só de leitura mostram documento, telefone, CEP, placa e chave no formato do
// Brasil (o par de rota/nucleo/formatos.py). O banco, o filtro e o campo em edição continuam com o valor cru.
(() => {
	const encaixar = (cru, molde) => {
		let i = 0;
		return molde.replace(/0/g, () => cru[i++]);
	};
	const MOLDES = [
		[/(^|_)(cpf|cnpj|documento)(_|$)/, { 11: "000.000.000-00", 14: "00.000.000/0000-00" }],
		[/celular|telefone/, { 10: "(00) 0000-0000", 11: "(00) 00000-0000" }],
		[/^cep(_|$)/, { 8: "00000-000" }],
		[/(^|_)chaves?$/, { 44: Array(11).fill("0000").join(" ") }],
	];
	const noBrasil = (valor, campo) => {
		if (typeof valor !== "string" || !/^[0-9A-Z]+$/.test(valor)) return valor;
		if (/(^|_)placa$/.test(campo)) return valor.replace(/^([A-Z]{3})(\d{4})$/, "$1-$2");
		const molde = (MOLDES.find(([nome]) => nome.test(campo)) || [])[1]?.[valor.length];
		return molde ? encaixar(valor, molde) : valor;
	};
	const original = frappe.form.formatters._apply_custom_formatter;
	frappe.form.formatters._apply_custom_formatter = (valor, df) => noBrasil(original(valor, df), df?.fieldname || "");

	// O código do registro não diz nada a quem lê a lista: ele sai onde o cadastro tem título.
	const colunas = frappe.views.ListView.prototype.setup_columns;
	frappe.views.ListView.prototype.setup_columns = function (...args) {
		if (this.meta.title_field && ["Emissor", "Nucleo", "Frete"].includes(this.meta.module)) this.settings.hide_name_column = true;
		return colunas.apply(this, args);
	};

	// A coluna do título e o título do cadastro não passam pelo formatador.
	const lista = frappe.views.ListView.prototype;
	const titulo = lista.get_subject_text;
	lista.get_subject_text = function (...args) {
		return noBrasil(titulo.apply(this, args), this.columns[0].df.fieldname);
	};
	const doCadastro = frappe.model.get_doc_title;
	frappe.model.get_doc_title = function (doc) {
		return noBrasil(doCadastro.call(this, doc), frappe.get_meta(doc.doctype)?.title_field || "");
	};
	const barra = frappe.ui.form.Toolbar.prototype;
	const porTitulo = barra.set_title;
	barra.set_title = function () {
		porTitulo.call(this);
		const { meta, doc } = this.frm;
		const cru = !this.frm.is_new() && doc[meta.title_field];
		const novo = noBrasil(cru, meta.title_field || "");
		if (novo !== cru) this.page.set_title(novo);
	};
})();
