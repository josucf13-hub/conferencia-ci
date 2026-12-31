"""Trilha do Marco Civil (#73): registros de acesso à aplicação, com IP, porta e hora, por 6 meses.

Lei 12.965/2014, art. 15: o provedor de aplicações "deverá manter os respectivos registros de acesso a
aplicações de internet, sob sigilo, em ambiente controlado e de segurança, pelo prazo de 6 (seis) meses".
Decreto 8.771/2016, art. 15-A (Decreto 12.975/2026): a guarda do IP "abrangerá a porta lógica de origem".

Quem grava é o Traefik (deploy/trilha): o app só põe em cada resposta o cabeçalho com um hash do usuário,
nunca o CPF. Daqui saem também a cópia diária para o bucket travado por 6 meses, o registro de cada consulta
feita no Grafana (Decreto 8.771, art. 13, III: "inventário detalhado dos acessos aos registros") e a limpeza do
que o app guarda com IP depois do prazo (art. 13, § 2º: excluídos "se encerrado o prazo determinado por
obrigação legal").
"""

import gzip
import hashlib
import hmac
import io
import json
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, now_datetime
from frappe.utils.password import get_encryption_key

from rota.nucleo import adaptadores, alertas, armazenamento, auditoria, papel

CABECALHO = "X-Trilha-Usuario"
# Quem consulta a trilha no Grafana. O auditor (servicos/auditor-trilha) entra com um usuário só dele.
PAPEIS = ("Encarregado de Dados", "Jurídico")
AUDITOR = "Auditor da Trilha"
MESES = 6
# Logs do Frappe com IP ou dado de acesso: Activity Log (IP do login), Access Log (quem exportou, imprimiu ou
# baixou; fora dos padrões do Frappe, nunca saía), API Request Log, Route History e Error Log (usuário e pedido).
# 180 dias cabem nos 6 meses; o padrão menor do Frappe fica (Error Log 14, os outros 90, frappe/hooks.py v16).
# O Error Log não passa dos 14: pode levar o CPF do pedido (decisão de 25/12/2026).
LOGS_DO_FRAPPE = ("Access Log", "Activity Log", "API Request Log", "Error Log", "Route History")
DIAS_DOS_LOGS = 180
DIAS_NO_MAXIMO = {"Error Log": 14}
COPIA = "Cópia diária da trilha do Marco Civil"


def hash_do_usuario(usuario):
	"""HMAC e não SHA puro: com 10^9 CPFs possíveis, um hash sem segredo se desfaz por força bruta."""
	segredo = get_encryption_key().encode()
	return hmac.new(segredo, f"trilha:{usuario}".encode(), hashlib.sha256).hexdigest()[:32]


def cabecalho(response, request):
	"""after_request: o Traefik grava este cabeçalho da resposta junto com IP, porta e hora."""
	usuario = getattr(frappe.session, "user", None)
	if usuario and usuario != "Guest":
		response.headers[CABECALHO] = hash_do_usuario(usuario)


@frappe.whitelist(methods=["POST"])
def registrar_consulta(usuario: str, consulta: str):
	"""O auditor chama antes de repassar cada consulta do Grafana ao Loki; sem resposta 200, ele recusa."""
	frappe.only_for(AUDITOR)
	if not frappe.db.get_value("User", {"name": usuario, "enabled": 1}) or not set(PAPEIS) & set(frappe.get_roles(usuario)):
		frappe.throw(_("{0} não tem papel para consultar a trilha do Marco Civil.").format(usuario), frappe.PermissionError)
	auditor = frappe.session.user
	frappe.set_user(usuario)  # nosemgrep: frappe-setuser  # o evento leva quem consultou, com os papéis dele, e não o usuário do auditor
	try:
		auditoria.registrar("Consulta à trilha do Marco Civil", mudanca={"consulta": consulta[:2000], "auditor": auditor})
	finally:
		frappe.set_user(auditor)  # nosemgrep: frappe-setuser  # volta ao usuário do auditor
	return {"permitido": True}


@frappe.whitelist(methods=["POST"])
def identificar(cpf: str | None = None, hash_usuario: str | None = None):
	"""Para cumprir uma ordem judicial (art. 15, § 3º): o hash de um CPF, ou quem está por trás de um hash."""
	frappe.only_for(PAPEIS)
	if cpf:
		usuario = frappe.db.get_value("Pessoa", {"cpf": cpf}, "usuario")
		resposta = {"hash": hash_do_usuario(usuario) if usuario else None}
	else:
		# shortcut: percorre os usuários (50 mil HMAC são instantâneos); guardar o hash no User se crescer muito.
		usuario = next((u for u in frappe.get_all("User", pluck="name") if hash_do_usuario(u) == hash_usuario), None)
		resposta = {"usuario": usuario, "cpf": usuario and frappe.db.get_value("Pessoa", {"usuario": usuario}, "cpf")}
	# Leva o hash, que já aponta a pessoa, e não o CPF; e fica no Dados do Evento, que se apaga no prazo.
	auditoria.registrar(
		"Identificação na trilha do Marco Civil",
		mudanca={"por": "CPF" if cpf else "hash", "hash": hash_usuario or resposta["hash"], "achou": bool(usuario)},
	)
	return resposta


def copiar_do_dia():
	"""Job diário: cada arquivo que o logrotate girou vai para o bucket travado por 6 meses, só com as linhas do
	app (o Traefik é o mesmo do ERP). Repetir não duplica: o mesmo conteúdo no mesmo nome vale."""
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	if not config.trilha_pasta:
		return
	arquivos = sorted(p for p in Path(config.trilha_pasta).glob("*.log-*") if p.is_file())
	try:
		if not any(now_datetime().timestamp() - p.stat().st_mtime < 26 * 3600 for p in arquivos):
			frappe.throw(_("Nenhum log girado nas últimas 26 horas em {0}.").format(config.trilha_pasta))
		for arquivo in arquivos:
			adaptadores.adaptador("trilha").guardar(
				f"trilha/{arquivo.name}.jsonl.gz", _do_app(arquivo, config.trilha_roteador), {"origem": "traefik"}
			)
	except Exception as erro:
		frappe.db.rollback()
		frappe.log_error(COPIA)
		alertas.abrir(COPIA, str(erro))
	else:
		alertas.fechar(COPIA)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o alerta fica mesmo com a falha


def _do_app(arquivo, roteador):
	# shortcut: o dia inteiro compactado em memória; passar a enviar em partes se o log passar de centenas de MB.
	saida = io.BytesIO()
	with gzip.GzipFile(fileobj=saida, mode="wb", mtime=0) as gz, arquivo.open("rb") as entrada:
		for linha in entrada:
			try:
				registro = json.loads(linha)
			except ValueError:
				continue
			if not roteador or str(registro.get("RouterName", "")).startswith(roteador):
				gz.write(linha.rstrip(b"\n") + b"\n")
	return saida.getvalue()


def limpar():
	"""Job diário: o Codigo de Acesso guarda CPF, e-mail e IP; passado o prazo do Marco Civil, sai. E o Version, que o
	Log Settings do Frappe não limpa, sai no prazo dos outros logs."""
	frappe.db.delete("Codigo de Acesso", {"creation": ["<", add_months(now_datetime(), -MESES)]})
	frappe.db.delete("Version", {"creation": ["<", add_days(now_datetime(), -DIAS_DOS_LOGS)]})
	frappe.db.commit()  # nosemgrep


def prazo_dos_logs(ajustes, method=None):
	"""Log Settings, ao salvar (no Desk, no migrate e na limpeza diária do Frappe, que salva antes de limpar):
	nenhum log de LOGS_DO_FRAPPE fica sem limpeza nem passa de DIAS_DOS_LOGS (o Error Log, de 14)."""
	padroes = frappe.get_hooks("default_log_clearing_doctypes", {})
	linhas = {linha.ref_doctype: linha for linha in ajustes.logs_to_clear}
	for doctype in LOGS_DO_FRAPPE:
		linha = linhas.get(doctype) or ajustes.append("logs_to_clear", {"ref_doctype": doctype})
		dias = cint(linha.days) or cint(padroes.get(doctype, [DIAS_DOS_LOGS])[-1])
		linha.days = min(dias, DIAS_NO_MAXIMO.get(doctype, DIAS_DOS_LOGS))


def semear():
	"""after_install e after_migrate: os papéis de quem consulta a trilha e o do auditor, sem acesso ao Desk, e o
	prazo dos logs do Frappe (prazo_dos_logs). E o país, o fuso e a data do site novo (site_do_brasil)."""
	for nome, desk in ((PAPEIS[0], 1), (PAPEIS[1], 1), (AUDITOR, 0)):
		papel.garantir(nome, desk_access=desk)
	site_do_brasil()
	frappe.get_single("Log Settings").save(ignore_permissions=True)


def site_do_brasil():
	"""O site sem país ainda não foi configurado: fica com o Brasil, o fuso de Brasília e a data dia/mês/ano e 1.234,56. O Frappe
	usaria Asia/Kolkata e 2026-12-26, e grava os dois se o assistente dele termina sem país. Com país, vale o que
	está lá, e só o fuso vazio é preenchido."""
	frappe.db.set_value("Currency", "BRL", "enabled", 1)  # desligada, o Desk escreve BRL no lugar de R$
	campos = {"country": "Brazil", "time_zone": "America/Sao_Paulo", "date_format": "dd/mm/yyyy", "number_format": "#.###,##"}
	if frappe.db.get_single_value("System Settings", "country"):
		if frappe.db.get_single_value("System Settings", "time_zone"):
			return
		campos = {"time_zone": campos["time_zone"]}
	frappe.db.set_single_value("System Settings", campos)
	for campo, valor in campos.items():
		frappe.db.set_default(campo, valor)  # o formato da data é lido daqui
	# O Frappe agenda os trabalhos dele antes de o app entrar, com a hora da Índia: eles esperariam 8h30 para rodar.
	agora = now_datetime()
	for campo in ("creation", "last_execution"):
		frappe.db.set_value("Scheduled Job Type", {campo: [">", agora]}, campo, agora, update_modified=False)


class Simulado(armazenamento.Simulado):
	nome = "Trilha do Marco Civil (bucket de 6 meses)"
	campos = ("storage_namespace", "trilha_bucket", "trilha_pasta")


class BucketDaTrilha(armazenamento.ObjectStorage):
	"""Outro bucket: o da guarda legal trava 7 anos, e a trilha não pode ficar além dos 6 meses (art. 13, § 2º)."""

	campo_bucket = "trilha_bucket"
	DIAS = (181, 186)  # 6 meses dão de 181 a 184 dias; um pouco de folga para a regra de apagar do bucket

	def _retencao_basta(self, duracao):
		return duracao.time_unit == "DAYS" and self.DIAS[0] <= duracao.time_amount <= self.DIAS[1]

	def _retencao_que_falta(self):
		return _("regra de retenção travada entre {0} e {1} dias").format(*self.DIAS)
