// Quem excluiu a conta fica fora; tirar o filtro mostra essas linhas como "Conta excluída".
frappe.listview_settings["Pessoa"] = { filters: [["situacao", "!=", "Excluída"]] };
