"""Vários papéis na mesma conta (#122): em qual deles a pessoa está agora.

Fica no Núcleo porque o Emissor também obedece, e ele não depende do Frete (ADR 0009). O Frete pergunta por
`rota.frete.papel`, que lê daqui. A chave "Vários papéis na mesma conta" nasce desligada: sem ela, `atual` devolve None,
nenhuma recusa sai e cada módulo segue a regra de sempre, uma pessoa e um papel.

O papel escolhido fica na Pessoa, e a User Permission e o papel (Role) do Frappe seguem ele (`aplicar`): assim a API genérica
também só mostra os registros daquele papel (ADR 0004).

A tela manda o papel em que está no cabeçalho X-Rota-Papel. Se a pessoa trocou em outra aba ou no celular, `conferir` recusa
o pedido antes de qualquer ação, e nada é gravado no papel errado.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.permissions import add_user_permission, remove_user_permission

from rota.nucleo import adaptadores, auditoria, parecer
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada, logada

CABECALHO = "X-Rota-Papel"
CAMINHONEIRO, MOTORISTA = "Caminhoneiro", "Motorista"
ROLES = {"Caminhoneiro": "Caminhoneiro", "Empresa": "Equipe da Empresa"}  # {DocType da User Permission: papel do Frappe}
TROQUE = "Isto é de outro papel seu. Troque de papel no app para continuar."


class PapelMudou(frappe.ValidationError):
	"""A tela está num papel e a conta em outro. O app oferece atualizar."""

	http_status_code = 409


class Destino(str):
	"""O nome de uma Pessoa com o papel em que ela recebe o aviso (`destino` e `avisos.avisar`)."""

	papel = None


# --- o que o app faz ---


@frappe.whitelist(methods=["GET"])
def meus():
	"""O papel ativo e todos os papéis de quem está logado, com os avisos por ler em cada um."""
	pessoa = exigir_logada().name
	if not (eu := atual(pessoa)):
		return {"ativo": None, "papeis": []}
	por_ler = {"pessoa": pessoa, "no_app": 1, "lido_em": ["is", "not set"]}
	return {
		"ativo": eu.chave,
		"papeis": [{"chave": p.chave, "papel": p.papel, "nome": p.nome, "nao_lidos": frappe.db.count("Aviso", {**por_ler, "papel": p.chave})} for p in papeis(pessoa)],
	}


@frappe.whitelist(methods=["POST"])
def trocar(papel: str):
	pessoa = exigir_logada().name
	novo = ligado() and next((p for p in papeis(pessoa) if p.chave == papel), None)
	if not novo:
		frappe.throw(_("Você não tem este papel."), frappe.PermissionError)
	entrar(pessoa, papel)
	auditoria.registrar("Papel ativo trocado", {"papel": novo.papel}, documento=frappe.get_doc("Pessoa", pessoa))
	return meus()


# --- para os outros módulos ---


def ligado():
	return all(frappe.db.get_single_value(adaptadores.CONFIG, chave) for chave in ("frete_ligado", "varios_papeis_ligado")) and not parecer.falta(parecer.VARIOS_PAPEIS)


def papeis(pessoa):
	"""[{chave, papel, nome, caminhoneiro ou empresa}]. O primeiro é o que o app usava antes do #122."""
	lista = [
		frappe._dict(chave=f"caminhoneiro:{c}", papel=CAMINHONEIRO, nome=None, caminhoneiro=c)
		for c in frappe.get_all("Caminhoneiro", {"pessoa": pessoa}, pluck="name")
	]
	for m in frappe.get_all("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo"}, ["empresa", "papel"], order_by="creation asc"):
		nome = frappe.db.get_value("Empresa", m.empresa, "razao_social")
		lista.append(frappe._dict(chave=f"empresa:{m.empresa}", papel=m.papel, nome=nome, empresa=m.empresa))
	if frappe.db.exists("Motorista", {"pessoa": pessoa, "acesso": "Ativo"}):
		lista.append(frappe._dict(chave="motorista", papel=MOTORISTA, nome=None))
	for funcao in frappe.get_hooks("rota_papeis"):
		lista += frappe.get_attr(funcao)(pessoa)
	return lista


def atual(pessoa=None):
	"""O papel ativo da `pessoa` (a logada), conferido no cadastro de agora. None com a chave desligada ou sem papel."""
	da_sessao = logada() if ligado() else None
	pessoa = pessoa or da_sessao
	if not pessoa or not ligado():
		return None
	# O papel que `conferir` aceitou vale até o fim do pedido, mesmo que outra aba troque no meio.
	chave = (pessoa == da_sessao and frappe.flags.papel_da_tela) or frappe.db.get_value("Pessoa", pessoa, "papel_ativo")
	lista = papeis(pessoa)
	return next((p for p in lista if p.chave == chave), lista[0] if lista else None)


def fora_de(papel):
	"""Com vários papéis, a pessoa logada está em outro papel que não este?"""
	return ligado() and (atual() or frappe._dict()).papel != papel


def caminhoneiro():
	"""O Caminhoneiro da pessoa logada, se é o papel ativo. Com a chave desligada, o dela."""
	if ligado():
		return (atual() or frappe._dict()).caminhoneiro
	return frappe.db.get_value("Caminhoneiro", {"pessoa": logada() or ""})


def antigo(usuario):
	"""O Caminhoneiro de quem virou Empresa: a pessoa segue lendo as Notas que ficaram no nome dele. Com vários papéis, ela troca."""
	pessoa = not ligado() and frappe.db.get_value("Pessoa", {"usuario": usuario})
	return pessoa and frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa})


def na_equipe():
	"""As Pessoas que o app lê como Empresa, mesmo com cadastro de caminhoneiro. Com vários papéis, ninguém."""
	return set() if ligado() else set(frappe.get_all("Membro da Empresa", {"situacao": "Ativo"}, pluck="pessoa"))


def so_a_empresa():
	"""Filtro do Membro da Empresa: com vários papéis, só a Empresa do papel ativo (ou nenhuma)."""
	return {"empresa": (atual() or frappe._dict()).empresa or ""} if ligado() else {}


def emitentes(pessoa, **filtros):
	"""Os Emitentes por quem a pessoa responde no papel ativo, o mais novo primeiro. Com a chave desligada, todos os dela.
	Quem ainda não é Caminhoneiro nem está numa Empresa tem o do certificado que acabou de enviar."""
	if not ligado():
		return frappe.get_all("Emitente", {"pessoa": pessoa, **filtros}, pluck="name", order_by="modified desc")
	eu = atual(pessoa) or frappe._dict()
	if eu.empresa:
		da_empresa = frappe.db.get_value("Empresa", eu.empresa, "emitente") or ""
		return frappe.get_all("Emitente", {"name": da_empresa, "pessoa": pessoa, **filtros}, pluck="name")
	if not eu.caminhoneiro and frappe.db.exists("Caminhoneiro", {"pessoa": pessoa}):
		return []
	return emitentes_do_caminhoneiro(pessoa, **filtros)


def emitentes_do_caminhoneiro(pessoa, **filtros):
	"""Os Emitentes da própria pessoa, o mais novo primeiro. O da Empresa é da Empresa e fica com ela; o do produtor rural é
	da pessoa."""
	nomes = frappe.get_all("Emitente", {"pessoa": pessoa, **filtros}, pluck="name", order_by="modified desc")
	if not nomes:
		return []
	# Sem o vazio na lista: com ele, o banco lê todas as Empresas a cada Frete de uma lista.
	da_empresa = frappe.db.get_values("Empresa", {"emitente": ["in", nomes], "cpf": ["is", "not set"]}, "emitente", pluck=True)
	return [n for n in nomes if n not in da_empresa]


def emitente_do_caminhoneiro(pessoa, **filtros):
	return next(iter(emitentes_do_caminhoneiro(pessoa, **filtros)), None)


def entrar(pessoa, chave):
	"""A pessoa ganhou este papel ou escolheu este: ele passa a ser o ativo. Com a chave desligada, só acerta a permissão."""
	if ligado():
		frappe.db.set_value("Pessoa", pessoa, "papel_ativo", chave)
		if pessoa == logada():
			frappe.flags.papel_da_tela, frappe.flags.papel_novo = None, True
	aplicar(pessoa)


def aplicar(pessoa):
	"""User Permission e papel do Frappe só do papel ativo. Com a chave desligada, todas as Empresas da pessoa ou, sem
	nenhuma, o Caminhoneiro. Uma só regra por vez: o Frappe põe sozinho, em cada registro novo, o Caminhoneiro de quem
	tem a User Permission dele. Quem ficou sem dono perde o papel também: sem User Permission ele veria tudo."""
	usuario = pessoa and frappe.db.get_value("Pessoa", pessoa, "usuario")
	if not usuario:
		return
	eu, lista = atual(pessoa), papeis(pessoa)
	valem = [eu] if eu else [p for p in lista if p.empresa] or lista
	donos = {("Caminhoneiro", p.caminhoneiro) if p.caminhoneiro else ("Empresa", p.empresa) for p in valem if p.caminhoneiro or p.empresa}
	tem = {(x.allow, x.for_value) for x in frappe.get_all("User Permission", {"user": usuario, "allow": ["in", list(ROLES)]}, ["allow", "for_value"])}
	for allow, dono in tem - donos:
		remove_user_permission(allow, dono, usuario, ignore_permissions=True)
	for allow, dono in donos - tem:
		add_user_permission(allow, dono, usuario, ignore_permissions=True)
	quer = {ROLES[allow] for allow, _dono in donos}
	tinha = set(frappe.get_all("Has Role", {"parent": usuario, "parenttype": "User", "role": ["in", list(ROLES.values())]}, pluck="role"))
	if quer != tinha:
		doc = frappe.get_doc("User", usuario, for_update=True)
		doc.flags.ignore_permissions = True  # a pessoa não mexe nos papéis (permlevel 1 do User)
		doc.set("roles", [r for r in doc.roles if r.role not in tinha - quer])
		doc.add_roles(*(quer - tinha))
	# Outro pedido da mesma pessoa, lido antes desta gravação, pode ter posto a permissão velha de volta no cache.
	frappe.db.after_commit.add(lambda: frappe.clear_cache(user=usuario))


def ao_mudar_a_chave():
	"""A chave ligou ou desligou: acerta quem tem mais de um dono, ou tinha escolhido um papel."""
	membros = frappe.get_all("Membro da Empresa", {"situacao": "Ativo", "pessoa": ["is", "set"]}, pluck="pessoa")
	caminhoneiros = set(frappe.get_all("Caminhoneiro", {"pessoa": ["in", [*membros, ""]]}, pluck="pessoa"))
	varios = {p for p in membros if p in caminhoneiros or membros.count(p) > 1}
	for pessoa in varios | set(frappe.get_all("Pessoa", {"papel_ativo": ["is", "set"]}, pluck="name")):
		aplicar(pessoa)


def destino(pessoa, papel):
	"""A Pessoa que recebe um aviso como este papel: na tela Avisos, ele só aparece nele. Vazia continua vazia."""
	if not pessoa or not ligado():
		return pessoa
	quem = Destino(pessoa)
	quem.papel = papel
	return quem


def do_emitente(emitente):
	"""Quem responde pelo Emitente, no papel que emite por ele."""
	pessoa, empresa = frappe.db.get_value("Emitente", emitente, "pessoa"), frappe.db.get_value("Empresa", {"emitente": emitente})
	return destino(pessoa, f"empresa:{empresa}" if empresa else f"caminhoneiro:{frappe.db.get_value('Caminhoneiro', {'pessoa': pessoa})}")


def do_caminhoneiro(caminhoneiro):
	return destino(frappe.db.get_value("Caminhoneiro", caminhoneiro, "pessoa"), f"caminhoneiro:{caminhoneiro}")


def pode_ler(doc, usuario):
	"""Para o aviso em tempo real: quem saiu da Empresa não ouve mais a Nota que criou e, com vários papéis, só chega o do
	papel ativo."""
	return bool(frappe.has_permission(doc.doctype, "read", doc=doc, user=usuario))


# --- ganchos (hooks.py) ---


def conferir():
	"""auth_hooks: recusa a ação de uma tela que ficou em outro papel. Quem tem mais de um precisa dizer em qual está."""
	frappe.flags.papel_da_tela = frappe.flags.papel_novo = None
	if not _confere() or not (pessoa := logada()):
		return
	eu, tela = atual(pessoa), frappe.get_request_header(CABECALHO)
	if tela and eu and tela == eu.chave:
		frappe.flags.papel_da_tela = tela
	elif tela or (frappe.request.method == "POST" and len(papeis(pessoa)) > 1):
		texto = _("Esta tela ficou em outro papel. Agora você está como {0}. Atualize a tela para continuar.") if eu else _("Os seus papéis mudaram. Atualize a tela para continuar.")
		frappe.throw(texto.format(por_extenso(eu)), PapelMudou)


def cabecalho(response, request):
	"""after_request: diz à tela em que papel ela está. O pedido de tela velha não chega aqui com sucesso, então só muda
	quem trocou, ganhou ou perdeu o papel neste pedido."""
	if response.status_code < 400 and (frappe.flags.papel_novo or _confere()) and (eu := atual()):
		response.headers[CABECALHO] = eu.chave


def _confere():
	"""O pedido é de um método do app que obedece ao papel ativo?"""
	metodo = frappe.form_dict.cmd or frappe.request.path.rsplit("/", 1)[-1]
	return (
		getattr(frappe.session, "user", "Guest") not in ("Guest", "Administrator") and metodo.startswith("rota.")
		and not metodo.startswith(tuple(frappe.get_hooks("rota_sem_papel"))) and ligado()
	)  # fmt: skip


def por_extenso(p):
	return p and (f"{p.papel}: {p.nome}" if p.nome else p.papel)


def pode_o_arquivo(doc, ptype=None, user=None):
	"""has_permission do File: o do Frappe abre a quem anexou, e a mesma pessoa pode ter anexado em outro papel."""
	usuario = user or frappe.session.user
	if usuario in ("Guest", "Administrator") or not doc.is_private or not doc.attached_to_doctype or not doc.attached_to_name or not ligado():
		return True
	if doc.owner != usuario or "System Manager" in frappe.get_roles(usuario):
		return True
	pessoa = frappe.db.get_value("Pessoa", {"usuario": usuario})
	if not pessoa or len(papeis(pessoa)) < 2:
		return True
	return bool(frappe.db.exists(doc.attached_to_doctype, doc.attached_to_name)) and frappe.has_permission(
		doc.attached_to_doctype, "read", doc=doc.attached_to_name, user=usuario
	)


class Arquivo(Document):
	"""extend_doctype_class do File: baixar pela URL (/private/files) não passa pelo has_permission dos ganchos."""

	def is_downloadable(self):
		return super().is_downloadable() and pode_o_arquivo(self)

	def save_file(self, content=None, decode=False, ignore_existing_file_check=False, overwrite=False):
		"""Cada registro com o seu arquivo. O Frappe daria à foto igual o endereço da primeira, que tem o nome do registro de
		outra pessoa; e, como compara sem o EXIF, regravar a segunda trocaria os bytes que provam a primeira. O anexo que já
		chega com o endereço, sem conteúdo novo, continua nele."""
		return super().save_file(content, decode, ignore_existing_file_check or not self.file_url, overwrite)

	def validate_duplicate_entry(self):
		"""O Frappe trocaria aqui, depois de gravar, o endereço pelo de outro igual: o arquivo deste sobraria no disco."""
		self.generate_content_hash()

	def _delete_file_on_disk(self):
		"""O Frappe guarda o arquivo se outro tem conteúdo igual. Com um para cada registro, só conta quem usa o mesmo endereço."""
		self.delete_file_data_content(only_thumbnail=bool(frappe.db.exists("File", {"file_url": self.file_url, "name": ["!=", self.name]})))
