"""Guarda legal do XML (#67): o cteProc ou mdfeProc de cada documento autorizado e o procEvento de cada evento
registrado vão, compactados, para o Object Storage com bloqueio de apagar (rota.nucleo.armazenamento), no dia.

Prazo: o transportador mantém o CT-e "pelo prazo estabelecido na legislação tributária para a guarda dos
documentos fiscais" (Ajuste SINIEF 09/07, cl. 12ª); os comprovantes ficam "até que ocorra a prescrição dos
créditos tributários" (CTN, art. 195, parágrafo único), e o lançamento decai em 5 anos "do primeiro dia do
exercício seguinte àquele em que o lançamento poderia ter sido efetuado" (CTN, art. 173, I). O pior caso é o
documento de dezembro, apurado no ano seguinte: 31/12 do 6º ano depois do ano da emissão. Processo pendente
(prescrição do art. 174 interrompida, fiscalização) é a trava legal da Nota, marcada à mão.
"""

import gzip
from datetime import date

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime
from lxml import etree

from rota.emissor import dfe, emissao
from rota.emissor.autorizadores import PARSER_SEGURO
from rota.nucleo import alertas, armazenamento, jobs


def prazo(nota) -> date | None:
	"""Até quando os XML da Nota ficam guardados. None: trava legal, sem data até ela sair."""
	return None if nota.trava_legal else prazo_sem_trava(nota)


def prazo_sem_trava(nota) -> date | None:
	datas = [armazenamento.prazo_fiscal(d.emissao) for d in nota.documentos if d.protocolo and d.emissao]
	datas += [armazenamento.prazo_fiscal(e.registrado_em) for e in nota.eventos if e.protocolo and e.registrado_em]
	return max(datas, default=None)


def guardar_pendentes():
	"""Job a cada 5 minutos: guarda o que foi autorizado e ainda não foi guardado. Falha fica para a próxima."""
	pendentes = frappe.db.sql(
		"""select 'Documento da Nota' as tabela, name, parent from `tabDocumento da Nota`
			where parenttype = 'Nota' and ifnull(protocolo, '') != '' and guardado_em is null
		union all
		select 'Evento da Nota', name, parent from `tabEvento da Nota`
			where parenttype = 'Nota' and ifnull(protocolo, '') != '' and guardado_em is null""",
		as_dict=True,
	)
	jobs.um_a_um("Guarda legal", [(p.name, p.tabela, p.parent) for p in pendentes], _guardar_pendente)


def _guardar_pendente(item):
	linha, tabela, nota = item
	titulo = alvo(tabela, linha)
	try:
		guardar(frappe.get_doc("Nota", nota), tabela, linha)
	except XMLEstragado as erro:
		# O bloqueio de apagar guardaria o estrago por anos: fica fora, e a equipe sabe na hora.
		if not frappe.db.exists("Error Log", {"method": titulo}):  # o job volta a cada 5 minutos
			frappe.log_error(titulo)
		alertas.abrir(titulo, _("O XML da Nota {0} não foi guardado: {1}").format(nota, erro))
	else:
		alertas.fechar(titulo)


class XMLEstragado(frappe.ValidationError):
	pass


def alvo(tabela, linha):
	"""O nome do erro e do Alerta da linha que não pôde ser guardada."""
	return f"Guarda legal: {tabela} {linha}"


def guardar(nota, tabela, linha):
	if tabela == "Documento da Nota":
		documento = next(d for d in nota.documentos if d.name == linha)
		if not documento.protocolo_xml:
			emissao.buscar_protocolo(documento)
		xml = conferido(lambda: emissao.proc(documento), documento)
		momento, nome = documento.emissao, documento.chave
	else:
		evento = next(e for e in nota.eventos if e.name == linha)
		documento = next(d for d in nota.documentos if d.chave == evento.chave)
		xml = conferido(lambda: proc_evento(nota, evento), documento, evento)
		momento, nome = evento.registrado_em, f"{evento.chave}-{evento.tipo_evento}-{evento.sequencia}"
	conteudo = xml.encode()
	ate = armazenamento.prazo_fiscal(momento)
	sha = armazenamento.sha256(conteudo)
	quando = getdate(momento)
	armazenamento.guardar(
		f"dfe/{quando.year}/{quando.month:02}/{nome}.xml.gz",
		gzip.compress(conteudo, mtime=0),  # mtime fixo: o mesmo XML dá o mesmo arquivo e o job pode repetir
		{"sha256-xml": sha, "guardar-ate": str(ate), "nota": nota.name},
	)
	frappe.db.set_value(
		tabela,
		linha,
		{"guardado_em": now_datetime(), "sha256": sha, "guardar_ate": ate},
		update_modified=False,
	)


def conferido(montar, documento, evento=None):
	"""O XML de `montar()`, se ele abre e a chave de dentro é a do documento; senão, XMLEstragado."""
	nfse = documento.tipo == "NFS-e"
	chave = documento.protocolo if nfse else documento.chave  # a NFS-e guarda no protocolo a chave de acesso
	try:
		xml = montar()
		raiz = etree.fromstring(xml.encode(), PARSER_SEGURO)
	except (etree.LxmlError, AttributeError, ValueError) as erro:  # XMLInvalido, do XSD, é ValueError
		raise XMLEstragado(_("o arquivo não abre ou não segue o leiaute oficial.")) from erro
	if evento:  # no pedido e na resposta
		chaves = raiz.xpath("//*[local-name()='chCTe' or local-name()='chMDFe' or local-name()='chNFSe']/text()")
	elif nfse:
		chaves = [i.removeprefix("NFS") for i in raiz.xpath("/*/*[local-name()='infNFSe']/@Id")]
	else:  # no documento assinado e no protocolo
		chaves = [i[-44:] for i in raiz.xpath("/*/*/*[local-name()='infCte' or local-name()='infMDFe']/@Id")]
		chaves += raiz.xpath("//*[local-name()='infProt']/*[local-name()='chCTe' or local-name()='chMDFe']/text()")
	if set(chaves) != {chave}:
		raise XMLEstragado(_("a chave de dentro do arquivo não é a do documento."))
	return xml


def proc_evento(nota, evento):
	"""procEventoCTe ou procEventoMDFe: o evento assinado e o retEvento do autorizador. O da NFS-e já vem da Sefin
	Nacional com o pedido assinado dentro."""
	documento = next(d for d in nota.documentos if d.chave == evento.chave)
	if documento.tipo == "NFS-e":
		return evento.retorno
	return dfe.proc_evento(emissao.TIPOS[documento.tipo], evento.xml, evento.retorno)
