"""Os papéis (Role) e os Module Profile que o app acerta no install e no migrate."""

import frappe
from frappe.utils.modules import get_blockable_module_names


def garantir(nome, **campos):
	"""Cria o Role `nome` se faltar e deixa os `campos` (desk_access, two_factor_auth) como pedidos."""
	if frappe.db.exists("Role", nome):
		frappe.db.set_value("Role", nome, campos)
	else:
		frappe.get_doc({"doctype": "Role", "role_name": nome, **campos}).insert(ignore_permissions=True)


def so_o_modulo(nome, modulo):
	"""O Module Profile `nome` esconde do Desk todo módulo menos o `modulo` (o que o Frappe abre a todo usuário
	do Desk: ToDo, File, Contact...)."""
	perfil = frappe.db.exists("Module Profile", nome) and frappe.get_doc("Module Profile", nome)
	perfil = perfil or frappe.get_doc({"doctype": "Module Profile", "module_profile_name": nome})
	bloquear = [m for m in get_blockable_module_names() if m != modulo]
	if perfil.is_new() or sorted(d.module for d in perfil.block_modules) != bloquear:
		perfil.set("block_modules", [{"module": m} for m in bloquear])
		perfil.save()  # o Frappe repassa a todo usuário do perfil
