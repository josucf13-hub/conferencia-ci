// No Desk, as listas, os relatórios e os campos só de leitura mostram documento, telefone, CEP, placa e chave no formato do
// Brasil (o par de rota/nucleo/formatos.py). O banco e o filtro continuam com o valor cru.
(() => {
	const encaixar = (cru, molde) => {
		let i = 0;
		return molde.replace(/0/g, () => cru[i++]);
	};
	const MOLDES = [
		[/(^|_)(cpf|cnpj|documento)(_|$)|^vale_pedagio_(fornecedor|pagador)$/, { 11: "000.000.000-00", 14: "00.000.000/0000-00" }],
		[/celular|telefone/, { 10: "(00) 0000-0000", 11: "(00) 00000-0000" }],
		[/^cep(_|$)|^novo_destino$/, { 8: "00000-000" }],
		[/(^|_)chaves?$|^cte_(transportadora|complementado|substituido)$/, { 44: Array(11).fill("0000").join(" ") }],
	];
	const noBrasil = (valor, campo) => {
		if (/^\d{4}-\d\d-\d\d$/.test(valor)) return frappe.datetime.str_to_user(valor);
		if (typeof valor !== "string") return valor;
		if (/(^|_)placas?$/.test(campo)) return valor.replace(/\b([A-Z]{3})(\d{4})\b/g, "$1-$2"); // no conjunto, "ABC1234, DEF1D23"
		if (!/^[0-9A-Z]+$/.test(valor)) return valor;
		const molde = (MOLDES.find(([nome]) => nome.test(campo)) || [])[1]?.[valor.length];
		return molde ? encaixar(valor, molde) : valor;
	};
	// Telefone, CPF, CNPJ e CEP em edição também saem formatados, e voltam ao banco só com os números e as letras.
	const EM_EDICAO = /celular|telefone|(^|_)(cpf|cnpj|documento)(_|$)|^cep$/;
	const formatado = (df) => df.fieldtype === "Data" && EM_EDICAO.test(df.fieldname);
	const entrada = frappe.ui.form.ControlData.prototype;
	const { format_for_input, parse, set_input_attributes } = entrada;
	entrada.set_input_attributes = function () {
		set_input_attributes.call(this);
		// O tamanho do campo conta só os números: com a pontuação, a digitação seria cortada antes do fim.
		if (formatado(this.df)) this.$input.attr("maxlength", 20);
	};
	entrada.format_for_input = function (valor) {
		const texto = format_for_input.call(this, valor);
		return formatado(this.df) ? noBrasil(texto, this.df.fieldname) : texto;
	};
	entrada.parse = function (valor) {
		const cru = parse.call(this, valor);
		return formatado(this.df) && typeof cru === "string" ? cru.replace(/[()\s./-]/g, "") : cru;
	};

	const original = frappe.form.formatters._apply_custom_formatter;
	frappe.form.formatters._apply_custom_formatter = (valor, df) => noBrasil(original(valor, df), df?.fieldname || "");

	// O código do registro não diz nada a quem lê a lista: ele sai onde o cadastro tem título.
	const colunas = frappe.views.ListView.prototype.setup_columns;
	frappe.views.ListView.prototype.setup_columns = function (...args) {
		if (this.meta.title_field && ["Emissor", "Nucleo", "Frete"].includes(this.meta.module)) this.settings.hide_name_column = true;
		return colunas.apply(this, args);
	};

	// Quem excluiu a conta: o registro fica pela guarda legal, sem nome nem CPF, e só o código não diria isso a ninguém.
	const EXCLUIDA = {
		Pessoa: (d) => d.situacao === "Excluída",
		Caminhoneiro: (d) => !d.cpf,
		Emitente: (d) => !d.cnpj && !d.cpf,
	};
	const excluida = (doctype, d) => (!d.__islocal && EXCLUIDA[doctype]?.(d) ? __("Conta excluída") : "");

	// O campo que aponta para um cadastro mostra o título dele. Título vazio, ou o código no lugar dele para quem pode ler o cadastro, é conta excluída.
	const doLink = frappe.utils.get_link_title;
	frappe.utils.get_link_title = function (doctype, codigo) {
		const cru = doLink.call(this, doctype, codigo);
		if (cru === undefined || !EXCLUIDA[doctype]) return cru;
		return !cru || (cru === codigo && frappe.model.can_read(doctype)) ? __("Conta excluída") : noBrasil(cru, frappe.get_meta(doctype)?.title_field || "cpf");
	};

	// A coluna do título e o título do cadastro não passam pelo formatador.
	const lista = frappe.views.ListView.prototype;
	const titulo = lista.get_subject_text;
	lista.get_subject_text = function (...args) {
		return excluida(this.doctype, args[0]) || noBrasil(titulo.apply(this, args), this.columns[0].df.fieldname);
	};
	const celula = lista.get_column_html;
	lista.get_column_html = function (col, d, ...resto) {
		const { fieldname, options } = col.df || {};
		const chave = `${fieldname}_${this.link_field_title_fields?.[fieldname]}`;
		if (EXCLUIDA[options] && d[fieldname] && chave in d) d[chave] = d[chave] ? noBrasil(d[chave], chave) : __("Conta excluída");
		return celula.call(this, col, d, ...resto);
	};
	const doCadastro = frappe.model.get_doc_title;
	frappe.model.get_doc_title = function (doc) {
		return excluida(doc.doctype, doc) || noBrasil(doCadastro.call(this, doc), frappe.get_meta(doc.doctype)?.title_field || "");
	};
	const barra = frappe.ui.form.Toolbar.prototype;
	const porTitulo = barra.set_title;
	barra.set_title = function () {
		porTitulo.call(this);
		const { meta, doc } = this.frm;
		const cru = !this.frm.is_new() && doc[meta.title_field];
		const novo = excluida(doc.doctype, doc) || noBrasil(cru, meta.title_field || "");
		if (novo !== cru) this.page.set_title(novo);
	};
})();
