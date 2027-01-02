"""O registro de outra pessoa não aparece, não muda e responde igual a um que não existe (ADR 0004).

A User Permission estrita separa quem tem uma; estas regras fecham o que ela deixa aberto: quem está no papel sem
nenhuma, o registro sem dono, a Nota criada em nome de outro, a linha de tabela de outra Nota e o aviso do socket.io.
O DocType novo com `caminhoneiro` e `empresa` (Frete) herda de `Isolado` e entra nos dois hooks de permissão."""

import frappe
from frappe import _
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.model.document import Document

from rota.nucleo import papel_ativo

# Para a lista vazia em ["in", [*nomes, NINGUEM]]: com "" no lugar, o Frappe acha todo registro com o campo vazio, que é de
# outra pessoa (o veículo da Empresa não tem caminhoneiro; o A1 que o parceiro enviou ainda não tem emitente).
NINGUEM = "-"
DONOS = {"caminhoneiro": "Caminhoneiro", "empresa": "Empresa", "contratada": "Empresa"}  # campo do registro: DocType da User Permission


class Isolado(Document):
	def check_permission(self, permtype="read", permlevel=None):
		if not (self.is_new() or self.flags.ignore_permissions or frappe.has_permission(self.doctype, "read", self)):
			if permtype == "delete":
				raise frappe.DoesNotExistError(doctype=self.doctype)  # sem mensagem, como o frappe.delete_doc
			# A mesma mensagem do Document.load_from_db: 403 aqui e 404 lá diriam que o registro existe.
			frappe.throw(_("{0} {1} not found").format(_(self.doctype), self.name), frappe.DoesNotExistError(doctype=self.doctype))
		super().check_permission(permtype, permlevel)

	def before_validate(self):
		"""O Frappe grava a linha de tabela pelo nome, sem olhar o pai: a que veio com o nome de uma linha de outro
		registro sairia dele. Ela entra como linha nova."""
		anterior = self.get_doc_before_save()
		for campo in self.meta.get_table_fields():
			minhas = {linha.name for linha in anterior.get(campo.fieldname)} if anterior else set()
			for linha in self.get(campo.fieldname):
				if linha.name not in minhas:
					linha.name = frappe.generate_hash(length=10)
					linha.set("__islocal", 1)


def _donos(user):
	permissoes = get_user_permissions(user)
	donos = {campo: {p.doc for p in permissoes.get(doctype, ())} for campo, doctype in DONOS.items()}
	if donos["empresa"] and (antigo := papel_ativo.antigo(user)):
		donos["caminhoneiro"].add(antigo)
	return donos


def _sem_limite(user):
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def pode(doc, ptype=None, user=None):
	"""has_permission: só o Caminhoneiro ou a equipe da Empresa do registro, e só cria em nome próprio."""
	user = user or frappe.session.user
	if _sem_limite(user):
		return True
	donos = _donos(user)
	if ptype == "create" and doc.empresa:
		return doc.empresa in donos["empresa"] and not (doc.caminhoneiro or doc.get("contratada"))  # quem recebe a preparada entra pelo link (#88)
	return any(doc.get(campo) in nomes for campo, nomes in donos.items())


def consulta(user=None, doctype=None):
	"""permission_query_conditions: a mesma regra do `pode`, na lista."""
	user = user or frappe.session.user
	if _sem_limite(user):
		return ""
	partes = [
		f"`tab{doctype}`.{campo} in ({', '.join(frappe.db.escape(n) for n in sorted(nomes))})"
		for campo, nomes in _donos(user).items()
		if nomes and frappe.get_meta(doctype).has_field(campo)
	]
	return f"({' or '.join(partes)})" if partes else "1=0"


@frappe.whitelist(methods=["GET"])
def pode_ouvir(doctype: str, name: str | None = None, ptype: str = "read"):
	"""No lugar de `frappe.realtime.has_permission`, que o socket.io chama antes de pôr a pessoa numa sala. A sala de um
	DocType inteiro recebe, a cada gravação de qualquer um, o nome do registro e o usuário: só a plataforma entra. Na
	de um registro entra quem o lê."""
	if name:
		frappe.get_doc(doctype, name).check_permission(ptype)
	elif not _sem_limite(frappe.session.user):
		raise frappe.PermissionError
	return True
