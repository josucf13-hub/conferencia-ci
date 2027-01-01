"""Evento de Auditoria: só inclusão, encadeado por hash, com o hash de cada dia fechado (issue #38).

Uso: `auditoria.registrar("Login bloqueado", mudanca={...})`. Quem, papel, hora do servidor, IP e
aparelho saem da sessão e da requisição; quem chama só diz a ação e o que mudou.

O evento guarda só códigos (a Pessoa e o Dados do Evento). Quem (usuário), IP, CPF, aparelho e o que mudou ficam
no Dados do Evento, fora do hash, apagado no prazo de cada tipo (docs/arquitetura.md, Segurança; docs/fluxos.md,
Trilha de auditoria). O hash leva um resumo dos dados com sal: enquanto os dados existem, adulterá-los quebra a
cadeia; apagados com o sal, o resumo não aponta mais ninguém e a cadeia continua conferível. IP e CPF têm sal e
resumo próprios, para sair antes do resto (MESES_DO_ACESSO) sem que o resto deixe de ser conferido.
"""

import hashlib
import json
import secrets

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_months, getdate, now_datetime

from rota.nucleo import armazenamento

GENESE = "0" * 64
CAMPOS_DO_HASH = (
	"momento",
	"acao",
	"pessoa",
	"papel",
	"referencia_tipo",
	"referencia_nome",
	"dados",
	"dados_hash",
	"hash_anterior",
)
PESSOAIS = ("usuario", "ip", "cpf", "aparelho", "mudanca")
# IP e CPF de todo evento que não é fiscal saem no dia seguinte aos 6 meses, e o resto do Dados do Evento fica no
# prazo do tipo (decisão de 25/12/2026; Marco Civil, art. 15). O fiscal, o que se refere a uma Nota, guarda tudo
# até o prazo fiscal.
DO_ACESSO = ("ip", "cpf")
FISCAIS = ("Nota",)
# Acessos: 6 meses (Marco Civil, art. 15). O resto (fiscal, Frete, cobrança): o prazo do XML guardado
# (armazenamento.prazo_fiscal), o mais longo dos prazos de docs/fluxos.md; o evento de 2026 vai a 31/12/2032.
# shortcut: o Frete conta 5 anos da conclusão; quando o Frete registrar eventos, contar dela e não do evento.
ACESSOS = ("Login bloqueado", "Retomada tentada", "Retomada recusada", "PIN errado", "PIN travado")
MESES_DO_ACESSO = 6


def pessoal(campo):
	"""Campo virtual do Evento de Auditoria: o valor mora no Dados do Evento e some com ele no fim do prazo."""

	def ler(evento):
		if evento.is_new():
			return evento.__dict__.get(campo)
		if "_pessoais" not in evento.__dict__:  # uma leitura só para todos; apagado, vem vazio
			dados = evento.get("dados") and frappe.db.get_value("Dados do Evento", evento.dados, PESSOAIS, as_dict=True)
			evento.__dict__["_pessoais"] = dados or {}
		return evento.__dict__["_pessoais"].get(campo)

	return property(ler, lambda evento, valor: evento.__dict__.__setitem__(campo, valor))


class SoInclusao(Document):
	"""Registro que só aceita inclusão: não muda nem se apaga pelo ORM."""

	def validate(self):
		if not self.is_new():
			frappe.throw(_("{0} só aceita inclusão.").format(_(self.doctype)))

	def on_trash(self):
		frappe.throw(_("{0} não se apaga.").format(_(self.doctype)))


def apagar(acao, documento, mudanca=None):
	"""Registra a `acao` e apaga o `documento` (Veículo, Motorista, Apólice): o evento guarda o nome dele."""
	registrar(acao, mudanca=mudanca, documento=documento)
	frappe.delete_doc(documento.doctype, documento.name, force=True, ignore_permissions=True, delete_permanently=True)


def registrar(acao, mudanca=None, documento=None, ip=None, aparelho=None, cpf=None):
	"""Inclui um Evento de Auditoria. `documento` é o Document a que o evento se refere."""
	dados = {
		"doctype": "Evento de Auditoria",
		"acao": acao,
		"mudanca": _json(mudanca) if mudanca is not None else None,
		"referencia_tipo": documento.doctype if documento else None,
		"referencia_nome": documento.name if documento else None,
		"ip": ip,
		"cpf": cpf,
		"aparelho": aparelho,
	}
	frappe.local.flags.commit = True  # um GET (baixar o ZIP, os meus dados) também grava o evento: o Frappe o desfaria
	for tentativa in range(3):
		try:
			return frappe.get_doc(dados).insert(ignore_permissions=True)
		except (frappe.UniqueValidationError, frappe.DuplicateEntryError):
			# Outro evento entrou com o mesmo hash anterior; a leitura com trava pega o novo último.
			if tentativa == 2:
				raise


def preencher(evento):
	"""Chamado pelo before_insert do Evento de Auditoria: o servidor decide hora, quem e o encadeamento."""
	evento.momento = now_datetime()
	evento.usuario = frappe.session.user
	evento.pessoa = frappe.db.get_value("Pessoa", {"usuario": evento.usuario}) if evento.usuario != "Guest" else None
	evento.owner = evento.modified_by = "Administrator"  # quem foi fica no Dados do Evento, que se apaga
	evento.papel = (
		", ".join(sorted(set(frappe.get_roles()) - {"All", "Guest"}))
		or ("Convidado" if frappe.session.user == "Guest" else "Pessoa")
	)
	evento.ip = evento.ip or getattr(frappe.local, "request_ip", None)
	if not evento.aparelho and getattr(frappe.local, "request", None):
		evento.aparelho = (frappe.get_request_header("User-Agent") or "")[:500]
	if evento.mudanca is not None and not isinstance(evento.mudanca, str):
		evento.mudanca = _json(evento.mudanca)
	dados = frappe.get_doc(
		{
			"doctype": "Dados do Evento",
			"sal": secrets.token_hex(16),
			"sal_do_acesso": secrets.token_hex(16),
			"apagar_em": _apagar_em(evento.acao, evento.momento),
			"apagar_acesso_em": None
			if evento.referencia_tipo in FISCAIS
			else getdate(add_months(evento.momento, MESES_DO_ACESSO)),
			**{c: getattr(evento, c) for c in PESSOAIS},
		}
	)
	dados.resumo_do_acesso = _resumo_do_acesso(dados)
	dados.insert(ignore_permissions=True)
	evento.dados, evento.dados_hash = dados.name, _hash_dos_dados(dados)
	# A trava fixa vem antes da leitura: só com a do último evento, duas gravações ao mesmo tempo travam uma à outra (1213).
	# Um 1213 vindo de outra tabela sobe: o banco já desfez a transação inteira, e repetir só aqui perderia o resto dela.
	frappe.db.sql("select name from `tabDocType` where name = 'Evento de Auditoria' for update")
	ultimo = frappe.db.sql(
		"select `hash` from `tabEvento de Auditoria` order by `name` desc limit 1 for update"
	)
	evento.hash_anterior = ultimo[0][0] if ultimo else GENESE
	evento.hash = _hash(evento)


def contar(acoes, desde, campo, padrao):
	"""Eventos destas ações depois de `desde` cujo dado pessoal `campo` casa com `padrao` (like). Conta enquanto
	os dados existem, o que basta para janelas curtas como a das tentativas."""
	if campo not in PESSOAIS:
		raise ValueError(campo)
	return frappe.db.sql(  # nosemgrep: frappe-sql-format-injection  # campo conferido em PESSOAIS acima
		f"""select count(*) from `tabEvento de Auditoria` e join `tabDados do Evento` d on d.name = e.dados
		where e.creation > %(desde)s and e.acao in %(acoes)s and e.momento > %(desde)s and d.`{campo}` like %(padrao)s""",
		{"acoes": acoes, "desde": desde, "padrao": padrao},
	)[0][0]


def _apagar_em(acao, momento):
	if acao in ACESSOS:
		return getdate(add_months(momento, MESES_DO_ACESSO))
	return armazenamento.prazo_fiscal(momento)


def apagar_dados_vencidos():
	"""Job diário: o Dados do Evento que passou do prazo sai; o evento fica, com os códigos. Processo em andamento
	(marcado no Desk) suspende o prazo. IP e CPF saem antes, no apagar_acesso_em, com o sal deles."""
	frappe.db.delete("Dados do Evento", {"apagar_em": ["<", getdate()], "suspenso": 0})
	frappe.db.set_value(
		"Dados do Evento",
		{"apagar_acesso_em": ["<", getdate()], "suspenso": 0, "sal_do_acesso": ["is", "set"]},
		{"ip": None, "cpf": None, "sal_do_acesso": None},
		update_modified=False,
	)
	frappe.db.commit()  # nosemgrep


def fechar_dias():
	"""Grava o Hash do Dia de cada dia já terminado que ainda não tem e copia cada um para o Object Storage com
	bloqueio de apagar (#67). Roda todo dia pelo scheduler; a cópia que falhar sai na próxima rodada."""
	dias = frappe.db.sql(
		"""select date(momento) as dia, max(name) as ultimo, count(*) as quantidade
		from `tabEvento de Auditoria` where momento < %s group by date(momento)""",
		getdate(),
		as_dict=True,
	)
	for dia in dias:
		if frappe.db.exists("Hash do Dia", str(dia.dia)):
			continue
		frappe.get_doc(
			{
				"doctype": "Hash do Dia",
				"data": dia.dia,
				"ultimo_evento": dia.ultimo,
				"quantidade": dia.quantidade,
				"hash": frappe.db.get_value("Evento de Auditoria", dia.ultimo, "hash"),
			}
		).insert(ignore_permissions=True)
	copiar_dias()


def copiar_dias():
	for dia in frappe.db.sql(
		"select data, ultimo_evento, quantidade, hash from `tabHash do Dia` where copiado_em is null order by data",
		as_dict=True,
	):
		conteudo = {"data": str(dia.data), "ultimo_evento": str(dia.ultimo_evento), "quantidade": dia.quantidade, "hash": dia.hash}
		try:
			armazenamento.guardar(f"auditoria/hash-do-dia/{dia.data}.json", _json(conteudo).encode(), {"data": str(dia.data)})
		except Exception:
			frappe.log_error(f"Cópia do Hash do Dia {dia.data} no Object Storage")
			return  # os dias seguintes esperam, na ordem
		# copiado_em fica fora do hash: o set_value não passa pelo SoInclusao, de propósito.
		frappe.db.set_value("Hash do Dia", str(dia.data), "copiado_em", now_datetime(), update_modified=False)


def verificar_cadeia():
	"""Refaz a cadeia inteira e confere cada Hash do Dia. Devolve a lista de problemas (vazia se íntegra)."""
	# shortcut: lê a tabela toda; quando crescer, conferir a partir do último dia fechado e já conferido.
	problemas = []
	anterior = GENESE
	hashes = {}
	campos = ", ".join(f"e.`{c}`" for c in ("name", "hash", *CAMPOS_DO_HASH))
	for evento in frappe.db.sql(  # nosemgrep: frappe-sql-format-injection  # só nomes de coluna fixos no código
		f"""select {campos}, d.name as existe, d.sal, d.sal_do_acesso, d.resumo_do_acesso,
		{", ".join(f"d.`{c}`" for c in PESSOAIS)}
		from `tabEvento de Auditoria` e left join `tabDados do Evento` d on d.name = e.dados order by e.`name`""",
		as_dict=True,
	):
		if evento.hash_anterior != anterior:
			problemas.append(f"Evento {evento.name}: não segue o evento anterior")
		if _hash(evento) != evento.hash or (evento.existe and not _dados_conferem(evento)):
			problemas.append(f"Evento {evento.name}: o conteúdo não bate com o hash")
		anterior = evento.hash
		hashes[str(evento.name)] = evento.hash
	for dia in frappe.db.sql("select data, ultimo_evento, hash from `tabHash do Dia`", as_dict=True):
		if hashes.get(str(dia.ultimo_evento)) != dia.hash:
			problemas.append(f"Dia {dia.data}: o hash do dia não bate com a cadeia")
	return problemas


def _hash(evento):
	conteudo = {campo: str(evento.get(campo) or "") for campo in CAMPOS_DO_HASH}
	return hashlib.sha256(_json(conteudo).encode()).hexdigest()


def _hash_dos_dados(dados):
	conteudo = {campo: str(dados.get(campo) or "") for campo in PESSOAIS if campo not in DO_ACESSO}
	conteudo["acesso"] = dados.resumo_do_acesso
	return hashlib.sha256((dados.sal + _json(conteudo)).encode()).hexdigest()


def _resumo_do_acesso(dados):
	conteudo = {campo: str(dados.get(campo) or "") for campo in DO_ACESSO}
	return hashlib.sha256((dados.sal_do_acesso + _json(conteudo)).encode()).hexdigest()


def _dados_conferem(dados):
	"""Sem o sal do acesso, IP e CPF já saíram e não podem ter voltado."""
	if dados.sal_do_acesso:
		acesso = _resumo_do_acesso(dados) == dados.resumo_do_acesso
	else:
		acesso = not any(dados.get(campo) for campo in DO_ACESSO)
	return acesso and _hash_dos_dados(dados) == dados.dados_hash


def _json(valor):
	return json.dumps(valor, sort_keys=True, ensure_ascii=False, default=str)
