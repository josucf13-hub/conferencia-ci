// Abre no que ainda pede ação; tirar o filtro mostra os resolvidos.
frappe.listview_settings["Alerta"] = { filters: [["resolvido_em", "is", "not set"]] };
