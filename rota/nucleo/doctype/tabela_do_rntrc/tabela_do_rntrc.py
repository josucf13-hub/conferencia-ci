"""Tabela do RNTRC da ANTT no Desk (#54, decisão do dono de 24/12/2026), a mesma para o Emissor e o Frete.

A equipe da plataforma anexa o CSV mensal de dados abertos da ANTT e toca em Atualizar. O app não baixa: em 31/12/2026 o site
da ANTT cortava a conexão de programa, do Mac e do servidor. Quem lembra a equipe do mês novo é o rota.nucleo.fontes.
A importação roda na fila long, em lote numa tabela de apoio, e só troca a tabela em uso (RENAME TABLE, atômico no
MariaDB) depois de ler e validar o arquivo inteiro. Do arquivo fica só RNTRC, CPF ou CNPJ como veio, situação, categoria
e equiparado (LGPD, art. 7º, § 3º: só o que a conferência usa); o arquivo enviado é apagado no fim, com sucesso ou não.
"""

import csv
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime
from frappe.utils.background_jobs import is_job_enqueued

from rota.nucleo import fontes, formatos
from rota.nucleo.documentos import so_digitos

# Coluna do CSV da ANTT (formato conferido em 17/12/2026) -> campo do RNTRC da ANTT.
COLUNAS = {
	"numero_rntrc": "rntrc",
	"cpfcnpjtransportador": "documento",
	"situacao_rntrc": "situacao",
	"categoria_transportador": "categoria",
	"equiparado": "equiparado",
}
TABELA = "tabRNTRC da ANTT"
NOVA, VELHA = f"{TABELA} nova", f"{TABELA} velha"
LOTE = 5000
JOB = "tabela-do-rntrc"
# O CSV de outubro de 2026 tem cerca de 1,2 milhão de linhas; um fictício do mesmo formato dá 151 MB (126 bytes por linha).
ENVIO_MB = 300


class ArquivoRecusado(Exception):
	"""Arquivo fora do formato: a tabela anterior continua valendo e o motivo aparece no Desk."""


class TabeladoRNTRC(Document):
	def validate(self):
		if self.arquivo and not self.arquivo.startswith("/private/"):
			frappe.throw(_("Anexe o CSV da ANTT como arquivo privado."))


def chave(rntrc):
	"""O RNTRC sem máscara e com 8 dígitos, como o cadastro guarda."""
	# shortcut: o número no CSV real não foi visto (só os nomes das colunas); zeros à esquerda não contam dos dois lados.
	digitos = so_digitos(rntrc)
	return digitos.lstrip("0").zfill(8) if digitos else ""


def consultar(rntrc):
	"""A linha da tabela da ANTT deste RNTRC, ou None (fora da tabela, ou nenhuma tabela carregada)."""
	if not (rntrc := chave(rntrc)):
		return None
	return frappe.db.get_value(
		"RNTRC da ANTT", {"rntrc": rntrc}, ["documento", "situacao", "categoria", "equiparado"], as_dict=True
	)


def do_cnpj(cnpj):
	"""O RNTRC ativo deste CNPJ na tabela da ANTT, para a pessoa não digitar; None sem tabela, fora dela ou com mais de um."""
	achados = frappe.get_all(
		"RNTRC da ANTT", {"documento": ["in", (cnpj, formatos.documento(cnpj))], "situacao": "ATIVO"}, pluck="rntrc", limit=2
	)
	return achados[0] if len(achados) == 1 else None


def parado(rntrc):
	"""O aviso de que a tabela da ANTT não traz este RNTRC como ativo, ou None (também sem tabela ou fora dela)."""
	linha = consultar(rntrc)
	situacao = (linha and linha.situacao or "").strip().upper()
	if situacao in ("", "ATIVO"):
		return None
	return _(
		"Pela tabela da ANTT, o RNTRC {0} está como {1}. A tabela atrasa até cerca de 40 dias: confira na ANTT antes de viajar."
	).format(rntrc, situacao)


@frappe.whitelist(methods=["POST"])
def atualizar():
	"""O botão Atualizar do Desk: põe a importação do CSV anexado na fila long."""
	frappe.only_for("System Manager")
	arquivo = frappe.db.get_single_value("Tabela do RNTRC", "arquivo")
	if not arquivo:
		frappe.throw(_("Anexe o CSV da ANTT antes de atualizar."))
	if is_job_enqueued(JOB):
		frappe.throw(_("Já há uma atualização em andamento."))
	_situacao(situacao="Na fila", andamento=None, motivo=None)
	frappe.enqueue(
		importar, queue="long", timeout=3600, job_id=JOB, enqueue_after_commit=True, now=frappe.in_test,
		arquivo=arquivo, usuario=frappe.session.user,
	)  # fmt: skip


def importar(arquivo, usuario):
	_situacao(situacao="Importando", andamento=_("Lendo o arquivo"), commit=True)
	try:
		linhas = _carregar(frappe.get_doc("File", {"file_url": arquivo}).get_full_path(), usuario)
		frappe.db.sql_ddl(f"rename table `{TABELA}` to `{VELHA}`, `{NOVA}` to `{TABELA}`")
		frappe.db.sql_ddl(f"drop table `{VELHA}`")
		mes = re.search(r"_(\d{2})_(\d{4})", arquivo)
		_situacao(
			situacao="Carregada", andamento=None, motivo=None, mes="/".join(mes.groups()) if mes else None,
			linhas=linhas, enviado_por=usuario, carregada_em=now_datetime(),
		)  # fmt: skip
	except Exception as erro:
		frappe.db.rollback()
		frappe.db.sql_ddl(f"drop table if exists `{NOVA}`")
		if not isinstance(erro, ArquivoRecusado):
			frappe.log_error("Tabela do RNTRC")
		motivo = str(erro) if isinstance(erro, ArquivoRecusado) else _("Erro inesperado na importação: veja o Error Log.")
		_situacao(situacao="Falhou", andamento=None, motivo=motivo)
	finally:
		# O arquivo traz nome, CEP e endereço, que o app não guarda: sai sempre.
		for nome in frappe.get_all("File", {"file_url": arquivo}, pluck="name"):
			frappe.delete_doc("File", nome, ignore_permissions=True)
		_situacao(arquivo=None, commit=True)
	fontes.conferir_uma(FONTES[0].nome)  # carregada, o lembrete do mês sai


def _carregar(caminho, usuario):
	"""Lê o CSV inteiro para a tabela de apoio, em lotes; devolve quantas linhas entraram."""
	frappe.db.sql_ddl(f"drop table if exists `{NOVA}`")
	frappe.db.sql_ddl(f"drop table if exists `{VELHA}`")  # sobra de uma troca interrompida
	frappe.db.sql_ddl(f"create table `{NOVA}` like `{TABELA}`")
	agora = now_datetime()
	campos = ("name", "creation", "modified", "owner", "modified_by", *COLUNAS.values())
	inserir = f"insert into `{NOVA}` ({', '.join(f'`{c}`' for c in campos)}) values "
	uma = "(" + ", ".join(["%s"] * len(campos)) + ")"

	def gravar(lote):
		frappe.db.sql(inserir + ", ".join([uma] * (len(lote) // len(campos))), lote)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a tabela de apoio não é lida por ninguém até a troca

	with open(caminho, encoding="latin-1", newline="") as arquivo:  # nosemgrep: frappe-security-file-traversal  # caminho do File.get_full_path, que barra o que sai da pasta de arquivos
		leitor = csv.reader(arquivo, delimiter=";")
		cabecalho = [c.strip().lower() for c in next(leitor, [])]
		if not cabecalho:
			raise ArquivoRecusado(_("O arquivo está vazio."))
		if faltam := [c for c in COLUNAS if c not in cabecalho]:
			raise ArquivoRecusado(_("Faltam colunas no arquivo: {0}.").format(", ".join(faltam)))
		posicoes = [cabecalho.index(c) for c in COLUNAS]
		lote, total = [], 0
		for numero, valores in enumerate(leitor, start=2):
			if not valores:
				continue
			if len(valores) != len(cabecalho):
				raise ArquivoRecusado(
					_("A linha {0} tem {1} colunas, e o cabeçalho tem {2}.").format(numero, len(valores), len(cabecalho))
				)
			rntrc = chave(valores[posicoes[0]])
			if not rntrc:
				raise ArquivoRecusado(_("A linha {0} está sem RNTRC.").format(numero))
			total += 1
			lote.extend((total, agora, agora, usuario, usuario, rntrc, *(valores[p].strip() for p in posicoes[1:])))
			if total % LOTE == 0:
				gravar(lote)
				lote = []
				_situacao(andamento=_("{0} linhas lidas").format(f"{total:,}".replace(",", ".")), commit=True)
		if lote:
			gravar(lote)
	if not total:
		raise ArquivoRecusado(_("O arquivo não tem nenhuma linha de transportador."))
	return total


def _situacao(commit=False, **valores):
	frappe.db.set_single_value("Tabela do RNTRC", valores)
	if commit:
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o andamento aparece no Desk enquanto o job roda


@frappe.whitelist(methods=["POST"])
def anexar():
	"""O anexo do CSV da ANTT pelo Desk: o upload_file junta as partes de 20 MB (tabela_do_rntrc.js) e chama este método.

	Os 25 MB do Frappe continuam para os outros envios; só a equipe passa deles, até 300 MB, e o arquivo é sempre
	privado (pendência 54c).
	"""
	frappe.only_for("System Manager")
	conteudo = frappe.local.uploaded_file
	if not conteudo:
		frappe.throw(_("Envie o CSV da ANTT."))
	if len(conteudo) > ENVIO_MB * 1024 * 1024:
		frappe.throw(_("O arquivo passa de {0} MB.").format(ENVIO_MB))
	arquivo = frappe.get_doc({
		"doctype": "File", "file_name": frappe.local.uploaded_filename, "content": conteudo, "is_private": 1,
		"attached_to_doctype": "Tabela do RNTRC", "attached_to_name": "Tabela do RNTRC", "attached_to_field": "arquivo",
	})  # fmt: skip
	arquivo.flags.skip_file_size_check = True
	return arquivo.insert()


def _recebida():
	return frappe.db.get_value("Tabela do RNTRC", None, ["carregada_em", "linhas"])


FONTES = [
	fontes.Fonte(
		"RNTRC da ANTT", "https://dados.antt.gov.br/dataset/rntrc", fontes.SOZINHO, 31, "A ANTT publica um arquivo por mês.",
		pedido="baixe o CSV do mês no site da ANTT e envie em Tabela do RNTRC: o site não deixa o app baixar",
		recebida=_recebida,
	),
]  # fmt: skip
