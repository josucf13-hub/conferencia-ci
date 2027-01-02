"""Tela Notas (#67): as notas de quem está logado, o XML de cada evento, o ZIP do mês e a trava legal.

Tudo passa pelas permissões do Frappe (User Permission estrita no Caminhoneiro, ADR 0004): quem não lê a Nota
não lê o XML, o PDF nem o ZIP dela. O PDF e o XML de cada documento saem por emissao.baixar.
"""

import io
import unicodedata
import zipfile

import frappe
from frappe import _
from frappe.utils import add_months, formatdate, getdate, now_datetime

from rota.emissor import acoes, emissao, guarda, nff, quem_pode
from rota.emissor.doctype.nota.nota import CONTA_DO_TAC, EDITAVEL, EMITIVEL
from rota.emissor.situacao import AUTORIZADA, AUTORIZADO, NA_NFF, Codigo
from rota.nucleo import auditoria, certificado, formatos
from rota.nucleo import empresa as frota
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.documentos import cpf_valido
from rota.nucleo.isolamento import NINGUEM
from rota.nucleo.meus_dados import fora, secao

POR_PAGINA = 30
# O filtro da lista. Emitindo e Só CT-e autorizado não são nenhuma destas: entram só em `quantas`.
SITUACOES = {
	"autorizadas": (AUTORIZADA,),
	"rascunhos": ("Rascunho", "Pronta para emitir"),
	"recusadas": ("Rejeitada",),
	"na_nff": (NA_NFF,),
	"encerradas": ("Encerrada",),
	"canceladas": ("Cancelada",),
}
# O que a tela oferece para tocar na Nota nova, no lugar de digitar de novo. A data diz de qual viagem veio.
DE_NOVO = (
	"name", "creation", "veiculo", "motorista", "origem_municipio", "origem_uf", "destino_municipio", "destino_uf", "valor_frete", "distancia_km",
	"ciot_documento", "seguradora", "seguradora_cnpj", "apolice", "seguro_responsavel", "toma", "vale_pedagio_fornecedor",
	"tac_documento", "tac_email", "tac_celular",
)  # fmt: skip
CLIENTE = ("papel", "documento", "nome", "ie", "cep", "logradouro", "numero", "complemento", "bairro", "municipio", "uf")
CABECALHO = (
	"name", "situacao", "preparo", "origem_municipio", "destino_municipio", "creation", "valor_frete", "valor_substituido", "trava_legal",
	"veiculo", "so_estadia", "valor_estadia", "motivo_codigo", "evento_pedido", "cte_complementado", "cte_substituido",
)  # fmt: skip


@frappe.whitelist(methods=["GET"])
def listar(inicio: int = 0, mes: str = "", busca: str = "", situacao: str = ""):
	"""As Notas da pessoa, da mais nova para a mais velha, de 30 em 30; com `mes` (AAAA-MM), só as criadas nele.
	`quantas`, `autorizadas` (com as encerradas), `valor_autorizado` e `por_situacao` são do mês inteiro; `achadas`, quantas
	casam com a `busca` e a `situacao` (uma chave de SITUACOES)."""
	if situacao and situacao not in SITUACOES:
		frappe.throw(_("Situação desconhecida."))
	filtros = []
	if mes:
		comeco, fim = periodo(mes)
		filtros = [["creation", ">=", comeco], ["creation", "<", fim]]
	# shortcut: lê só os cabeçalhos de todas as Notas do período; com dezenas de milhares, contar e buscar no banco.
	todas = quem_pode.notas_que_le(filtros, fields=CABECALHO, order_by="creation desc, name desc", limit_page_length=0)
	autorizadas = [n for n in todas if n.situacao in (AUTORIZADA, "Encerrada")]
	achadas = _buscar([n for n in todas if not situacao or n.situacao in SITUACOES[situacao]], busca)
	inicio = max(int(inicio), 0)
	return {
		"notas": [resumo(n) for n in _com_as_filhas(achadas[inicio : inicio + POR_PAGINA])],
		"quantas": len(todas),
		"autorizadas": len(autorizadas),
		"valor_autorizado": round(sum((_valor(n) or 0) - (n.valor_substituido or 0) for n in autorizadas), 2),
		"achadas": len(achadas),
		"por_situacao": {chave: sum(n.situacao in reais for n in todas) for chave, reais in SITUACOES.items()},
	}


@frappe.whitelist(methods=["GET"])
def recentes():
	"""As últimas 30 Notas da pessoa, só com o que se repete de uma viagem para outra. A tela oferece e a pessoa toca: frete,
	seguro e quem gerou o CIOT nunca entram sozinhos."""
	notas = quem_pode.notas_que_le({"situacao": ["!=", "Cancelada"]}, fields=DE_NOVO, order_by="creation desc, name desc", limit_page_length=POR_PAGINA)
	if not notas:
		return []
	por_nome = {n.name: n.update(participantes=[], entregas=0, eixos=0) for n in notas}
	for linha in _filhas("Participante da Nota", por_nome, ("parent", *CLIENTE), as_dict=True):
		por_nome[linha.pop("parent")].participantes.append(linha)
	for (nota,) in _filhas("Entrega da Nota", por_nome, ("parent",)):
		por_nome[nota].entregas += 1
	conjunto = [(n.name, n.veiculo) for n in notas if n.veiculo] + list(_filhas("Reboque da Nota", por_nome, ("parent", "reboque")))
	eixos = dict(frappe.db.get_values("Veiculo", {"name": ["in", [v for _nota, v in conjunto]]}, ("name", "eixos"))) if conjunto else {}
	sem_eixos = {nota for nota, veiculo in conjunto if not eixos.get(veiculo)}  # soma pela metade daria a categoria errada
	for nota, veiculo in conjunto:
		if nota not in sem_eixos:
			por_nome[nota].eixos += eixos[veiculo]
	return notas


def _buscar(notas, busca):
	"""As `notas` com o termo, sem acento e sem maiúscula, nas cidades, no remetente ou no número de um documento."""
	termo = _sem_acento(busca.strip())
	if not (termo and notas):
		return notas
	textos = {n.name: [n.origem_municipio, n.destino_municipio] for n in notas}
	for tabela, filtros, campos in (
		("Entrega da Nota", {}, ("coleta_municipio", "descarga_municipio")),
		("Participante da Nota", {"papel": "Remetente"}, ("nome",)),
		("Documento da Nota", {"chave": ["is", "set"]}, ("numero",)),
	):
		for nota, *valores in _filhas(tabela, textos, ("parent", *campos), filtros):
			textos[nota] += valores
	return [n for n in notas if termo in _sem_acento(" ".join(str(t or "") for t in textos[n.name]))]


def _sem_acento(texto):
	return "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c)).lower()


def _filhas(tabela, notas, campos, filtros=None, **opcoes):
	"""As linhas da tabela filha das `notas`, que já passaram pelas permissões em get_list."""
	return frappe.db.get_values(tabela, {"parent": ["in", list(notas)], "parenttype": "Nota", **(filtros or {})}, campos, order_by="idx asc", **opcoes)


def _com_as_filhas(notas):
	"""As linhas de get_list com as tabelas que `resumo` lê: uma consulta por tabela, não uma leitura por Nota."""
	por_nome = {n.name: n for n in notas}
	for campo, tabela, campos in (
		("participantes", "Participante da Nota", ("papel", "nome", "documento")),
		("entregas", "Entrega da Nota", ("remetente",)),
		("documentos", "Documento da Nota", ("tipo", "situacao", "chave", "grupo", "numero", "autorizado_em", "protocolo", "emissao", "xml")),
		("eventos", "Evento da Nota", ("name", "descricao", "tipo_evento", "chave", "sequencia", "registrado_em", "protocolo")),
	):
		for n in notas:
			n[campo] = []
		for linha in _filhas(tabela, por_nome, ("parent", *campos), as_dict=True) if notas else ():
			por_nome[linha.parent][campo].append(linha)
	return notas


@frappe.whitelist(methods=["GET"])
def da_nota(nota: str):
	"""Os arquivos e o prazo de guarda de uma Nota, para a tela dela."""
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("read")
	return resumo(doc)


@frappe.whitelist(methods=["GET"])
def baixar_evento(nota: str, evento: str):
	"""procEventoCTe ou procEventoMDFe: o evento assinado e o retEvento do autorizador."""
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("read")
	linha = next((e for e in doc.eventos if e.name == evento and e.protocolo), None)
	if not linha:
		frappe.throw(_("Este evento não foi registrado na SEFAZ."))
	frappe.local.response.filename = f"{_nome_evento(linha)}.xml"
	frappe.local.response.filecontent = guarda.proc_evento(doc, linha)
	frappe.local.response.type = "download"


@frappe.whitelist(methods=["GET"])
def zip_do_mes(mes: str):
	"""Os XML (com protocolo) dos documentos autorizados e dos eventos registrados no mês AAAA-MM, para o contador."""
	inicio, fim = periodo(mes)
	notas = quem_pode.notas_que_le(
		[["Documento da Nota", "autorizado_em", ">=", inicio], ["Documento da Nota", "autorizado_em", "<", fim]],
		pluck="name", distinct=True, limit_page_length=0,
	)  # fmt: skip
	conteudo, quantos = compactar(notas, lambda momento: momento and inicio <= getdate(momento) < fim)
	if not quantos:
		frappe.throw(_("Nenhum documento autorizado em {0}.").format(formatdate(inicio, "MM/yyyy")))
	entregar(f"notas-{mes}.zip", conteudo)


@frappe.whitelist(methods=["GET"])
def zip_da_conta():
	"""Antes de excluir a conta (#72): os XML com protocolo de tudo o que a pessoa emitiu, com o DACTE e o DAMDFE."""
	notas = quem_pode.notas_que_le([["Documento da Nota", "protocolo", "is", "set"]], pluck="name", distinct=True, limit_page_length=0)
	conteudo, quantos = compactar(notas, bool, pdf=True)
	if not quantos:
		frappe.throw(_("Você ainda não tem documento autorizado."))
	pessoa = logada()
	auditoria.registrar("ZIP da conta entregue", mudanca={"arquivos": quantos}, documento=frappe.get_doc("Pessoa", pessoa))
	entregar("minhas-notas.zip", conteudo)


def meus_dados(caminhoneiros, emitentes):
	"""Hook `rota_meus_dados`: as Notas da pessoa em resumo, sem as partes, e a suspensão do Emitente dela."""
	notas = frappe.get_list("Nota", {"caminhoneiro": ["in", caminhoneiros]}, pluck="name", limit_page_length=0) if caminhoneiros else []
	return [
		secao(
			_("Notas"), "Nota", {"name": ["in", [*notas, NINGUEM]]},
			("creation", "situacao", "origem_municipio", "origem_uf", "destino_municipio", "destino_uf", "produto", "peso", "valor_frete"),
		),
		secao(
			_("Documentos das Notas"), "Documento da Nota", {"parent": ["in", [*notas, NINGUEM]], "protocolo": ["is", "set"]},
			("tipo", "serie", "numero", "situacao", "protocolo", "autorizado_em", "guardar_ate"),
		),
		secao(
			_("Suspensões"), "Suspensao do Emitente", {"emitente": ["in", [*emitentes, NINGUEM]]},
			("motivo", "situacao", "descricao", "suspenso_em", "recurso_ate", "recurso", "recorrido_em", "decidir_ate", "decisao", "decidido_em", "reativado_em"),
		),
		fora(
			_("O conteúdo inteiro das Notas"),
			_("Traz dados de outras pessoas, como remetente e destinatário. O XML, o PDF e o que você digitou estão na tela Notas."),
			"Entrega da Nota", "Contratante da Nota", "Participante da Nota", "NF-e da Nota", "Parcela da Nota", "Reboque da Nota", "Evento da Nota", "CIOT da Viagem",
			"MDF-e da Transportadora",
		),
		fora(_("A foto da DANFE"), _("Tem dados de outras pessoas e sai do app quando você confirma a Nota, ou em 24 horas."), "Foto da DANFE"),
	]  # fmt: skip


def limpar_conta_de_receber(pessoa):
	"""Hook `rota_ao_retomar_conta` do Núcleo: a Nota ainda não emitida pode ter o PIX de quem tomou a conta. A correção de
	estadia fica: não leva a conta e não se edita."""
	caminhoneiros = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	dele = frappe.db.get_values("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo"}, "empresa", pluck=True)
	for dono in (
		{"caminhoneiro": ["in", [*caminhoneiros, NINGUEM]]},
		{"empresa": ["in", [*dele, NINGUEM]], "tac_documento": ["is", "not set"]},  # da frota: a preparada leva a conta do TAC
		{"contratada": ["in", [*dele, NINGUEM]]},
	):
		filtros = {**dono, "situacao": ["in", EDITAVEL], "so_estadia": 0}
		frappe.db.set_value("Nota", filtros, dict.fromkeys(CONTA_DO_TAC))
		# Com o CT-e autorizado e o MDF-e por sair, a conta ainda vai no MDF-e. Com o CIOT gerado fica: é a que foi declarada à ANTT.
		for nome in frappe.db.get_values("Nota", {**filtros, "situacao": emissao.SO_CTE, "ciot_gerado": 0}, "name", pluck=True):
			nota = frappe.get_doc("Nota", nome)
			if not nota.mdfe_saiu():
				nota.db_set(dict.fromkeys(CONTA_DO_TAC))


def apagar_nao_autorizadas(pessoa, emitentes):
	"""Hook `rota_ao_excluir_conta` do Núcleo (#72): a Nota da pessoa que nunca teve documento autorizado não tem
	guarda fiscal e leva dados de terceiros; sai inteira, sem Deleted Document. A preparada é da Empresa e fica."""
	caminhoneiros = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	filtros = {"caminhoneiro": ["in", [*caminhoneiros, NINGUEM]], "empresa": ["is", "not set"], "situacao": ["!=", "Emitindo"]}
	notas = [
		nome for nome in frappe.db.get_values("Nota", filtros, "name", pluck=True)
		if not frappe.db.exists("Documento da Nota", {"parent": nome, "protocolo": ["is", "set"]})
	]  # fmt: skip
	if not notas:
		return
	# O Caminhoneiro não tem o apagar da Nota: sai direto do banco, como na demonstração; o anexo é dele.
	anexos = {"attached_to_doctype": "Nota", "attached_to_name": ["in", notas]}
	for arquivo in frappe.db.get_values("File", anexos, "name", pluck=True):
		frappe.delete_doc("File", arquivo, delete_permanently=True)
	for tabela in {campo.options for campo in frappe.get_meta("Nota").get_table_fields()}:
		frappe.db.delete(tabela, {"parent": ["in", notas], "parenttype": "Nota"})
	frappe.db.delete("Comment", {"reference_doctype": "Nota", "reference_name": ["in", notas]})
	frappe.db.delete("Nota", {"name": ["in", notas]})


def saiu_da_frota(doc, _metodo=None):
	"""doc_events do Veículo e do Motorista removidos: a Nota aberta fica sem ele e pede outro. No meio da viagem, não sai."""
	usam = list(frappe.db.get_values("Nota", {"motorista" if doc.doctype == "Motorista" else "veiculo": doc.name}, "name", pluck=True))
	usam += frappe.db.get_values("Reboque da Nota", {"reboque": doc.name, "parenttype": "Nota"}, "parent", pluck=True)
	for nota in (frappe.get_doc("Nota", nome) for nome in set(usam)):
		aberta = nota.autorizados("MDF-e") or (nota.situacao in EMITIVEL and nota.mdfe_saiu())
		if nota.situacao == "Emitindo" or aberta or emissao.falta_coletar(nota):
			frappe.throw(_("{0} está em uma viagem que não terminou. Termine a viagem e toque em Descarreguei na Nota dela antes de remover.").format(
				doc.nome if doc.doctype == "Motorista" else formatos.placa(doc.placa)
			))  # fmt: skip
		if nota.situacao in EMITIVEL:
			nota.largar(doc.name)


def entrou_no_cadastro(veiculo, _metodo=None):
	"""doc_events do Veículo novo do Caminhoneiro: as Notas abertas passam a ir com ele, como ao salvar."""
	abertas = {"caminhoneiro": veiculo.caminhoneiro, "situacao": ["in", EMITIVEL]}
	for nota in frappe.db.get_values("Nota", abertas, "name", pluck=True) if veiculo.caminhoneiro else ():
		if not (doc := frappe.get_doc("Nota", nota)).mdfe_saiu():
			doc.frota_do_cadastro()


def emitente_mudou(emitente):
	"""Hook `rota_emitente_mudou` do Núcleo: quem passou a emitir por outro CNPJ leva junto as Notas que ainda não foram à SEFAZ."""
	pessoa = frappe.db.get_value("Emitente", emitente, "pessoa")
	caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa})
	if not caminhoneiro or certificado.emitente_do(frappe.get_doc("Caminhoneiro", caminhoneiro)) != emitente:
		return
	abertas = {"caminhoneiro": caminhoneiro, "situacao": ["in", EDITAVEL], "emitente": ["!=", emitente], "so_estadia": 0}
	for nota in frappe.db.get_values("Nota", abertas, "name", pluck=True):
		frappe.get_doc("Nota", nota).frota_do_cadastro()


def virou_empresa(caminhoneiro, empresa, motorista):
	"""Hook `rota_virou_empresa` do Núcleo: as Notas do CNPJ da Empresa passam a ser dela, com a viagem aberta e tudo, e as que
	ainda não foram à SEFAZ também. A que outra Empresa preparou vai como contratada. Ficam com ele as do CPF e as de outro CNPJ."""
	emitente = frappe.db.get_value("Empresa", empresa, "emitente")
	campos = ["name", "empresa", "emitente", "situacao", "condutor_cpf", "condutor_nome", "motorista"]
	# Com trava: a Nota não começa a ser emitida enquanto muda de dono.
	dele = frappe.db.get_values("Nota", {"caminhoneiro": caminhoneiro}, campos, as_dict=True, for_update=True)
	if any(n.situacao == "Emitindo" for n in dele):
		frappe.throw(_("Uma nota sua ainda espera a resposta da SEFAZ. Aguarde alguns minutos e tente de novo."))
	levar = [n for n in dele if n.emitente == emitente or n.situacao in EDITAVEL]
	ficam = {n.name for n in dele} - {n.name for n in levar}
	if any(n.name in ficam and (n.situacao in EMITIVEL or frappe.get_doc("Nota", n.name).autorizados("MDF-e")) for n in dele):
		frappe.throw(_(
			"Você tem uma viagem que não terminou em uma Nota de outro CPF ou CNPJ. Termine essa Nota antes."
		))  # fmt: skip
	cpf = frappe.db.get_value("Motorista", motorista, "cpf")
	for n in levar:
		dirige = motorista if n.condutor_cpf == cpf else n.motorista and frappe.db.get_value("Motorista", {"name": n.motorista, "empresa": empresa})
		if not dirige and n.situacao in EMITIVEL and n.condutor_nome and cpf_valido(n.condutor_cpf or ""):
			dirige = frota.na_frota(empresa, n.condutor_cpf, n.condutor_nome)  # quem ele já tinha posto para dirigir, sem digitar de novo
		frappe.db.set_value("Nota", n.name, {"contratada" if n.empresa else "empresa": empresa, "caminhoneiro": None, "motorista": dirige})
		if n.situacao in EDITAVEL:
			frappe.db.set_value("Nota", n.name, "emitente", emitente)
			nota = frappe.get_doc("Nota", n.name)
			veiculos = [v for v in (nota.veiculo, *(r.reboque for r in nota.reboques)) if v]
			nota.largar(*(v for v in veiculos if frappe.db.get_value("Veiculo", v, "empresa") != empresa))


def pendencias_da_exclusao(pessoa, emitentes):
	"""Hook `rota_pendencias_da_exclusao` do Núcleo (#72): o que impede excluir a conta, em texto para a tela."""
	pendencias = []
	# Com trava: a exclusão confere de novo antes de apagar o certificado, e a Nota não começa a ser emitida no meio.
	if frappe.db.sql(
		"""select n.name from `tabNota` n left join `tabDocumento da Nota` d on d.parent = n.name
		where n.emitente in %(emitentes)s and (n.situacao = 'Emitindo' or d.situacao = 'Enviado') for update""",
		{"emitentes": [*emitentes, NINGUEM]},
	):
		pendencias.append(_("Uma nota sua ainda espera a resposta da SEFAZ. Espere a resposta na tela Notas antes de excluir a conta."))
	if abertos := sum(emissao.mdfe_abertos(e) for e in emitentes):
		pendencias.append(_("Você tem {0} MDF-e aberto. Encerre na tela Notas antes de excluir a conta.").format(abertos))
	if na_nff := nff.abertos(emitentes):  # #65: o app não sabe se o da NFF foi encerrado
		pendencias.append(_(nff.ABERTOS).format(na_nff))
	cancelaveis = _ctes_cancelaveis(emitentes)
	if cancelaveis:
		ate = max(cancelaveis)
		pendencias.append(
			_(
				"Você tem {0} CT-e que ainda pode ser cancelado. Cancele o que precisar ou espere o prazo de cancelar "
				"acabar, em {1}, para excluir a conta: depois dela o app não tem mais o certificado para cancelar."
			).format(len(cancelaveis), formatos.data_hora(ate))
		)
	# O ZIP precisa ser mais novo que a última mudança nas Notas emitidas, ou falta coisa nele.
	ultima = frappe.db.sql(
		"""select max(n.modified) from `tabNota` n where n.emitente in %(emitentes)s
		and exists (select 1 from `tabDocumento da Nota` d where d.parent = n.name and ifnull(d.protocolo, '') != '')""",
		{"emitentes": [*emitentes, NINGUEM]},
	)[0][0]
	entregue = frappe.db.sql(
		"""select max(momento) from `tabEvento de Auditoria`
		where referencia_tipo = 'Pessoa' and referencia_nome = %s and acao = 'ZIP da conta entregue'""",
		pessoa,
	)[0][0]
	if ultima and not (entregue and entregue >= ultima):
		pendencias.append(_("Baixe o ZIP com os XML e PDF das suas notas antes de excluir a conta: depois ele não sai mais pelo app."))
	return pendencias


def _ctes_cancelaveis(emitentes):
	"""Até quando cancela cada CT-e autorizado dos `emitentes` que ainda cancela (acoes.prazo_final)."""
	notas = frappe.db.get_values(
		"Documento da Nota",
		{"emitente": ["in", [*emitentes, NINGUEM]], "tipo": "CT-e", "situacao": AUTORIZADO,
		 "autorizado_em": [">", now_datetime() - acoes.PRAZO_CANCELAR_CTE]},
		"parent", distinct=True, pluck=True,
	)  # fmt: skip
	docs = [frappe.get_doc("Nota", nome) for nome in notas]
	return [prazo for doc in docs if (prazo := acoes.prazo_final(doc)) for _cte in doc.autorizados("CT-e")]


def periodo(mes):
	"""(primeiro dia do mês AAAA-MM, primeiro dia do seguinte)."""
	try:
		inicio = getdate(f"{mes}-01")
	except Exception:
		frappe.throw(_("Escolha o mês no formato AAAA-MM."))
	return inicio, add_months(inicio, 1)


def compactar(notas, no_periodo, pdf=False, emitente=None):
	"""(bytes do ZIP, quantos arquivos): os XML com protocolo dos documentos e eventos das `notas` cujo momento cai
	em `no_periodo` e, com `pdf`, o DACTE, o DAMDFE ou a DANFSe de cada um. Com `emitente`, só o que é dele, e quem
	chama já conferiu o acesso (o contador convidado não tem permissão na Nota, #125)."""
	pango = pdf and _pango()
	arquivo = io.BytesIO()
	quantos = 0
	with zipfile.ZipFile(arquivo, "w", zipfile.ZIP_DEFLATED) as pacote:
		for nome in notas:
			doc = frappe.get_doc("Nota", nome)
			if not emitente:
				doc.check_permission("read")
			documentos = [d for d in doc.documentos if not emitente or d.emitente == emitente]
			chaves = {d.chave for d in documentos}
			for d in documentos:
				if d.protocolo and no_periodo(d.autorizado_em):
					pacote.writestr(f"{d.tipo.replace('-', '')}-{d.chave}.xml", emissao.proc(d))
					quantos += 1
					if pdf and pango:
						pacote.writestr(*emissao.pdf(doc, d))
						quantos += 1
			for e in doc.eventos:
				if e.chave in chaves and e.protocolo and no_periodo(e.registrado_em):
					pacote.writestr(f"{_nome_evento(e)}.xml", guarda.proc_evento(doc, e))
					quantos += 1
	return arquivo.getvalue(), quantos


def _pango():
	# shortcut: sem o Pango (só fora do CI e da imagem) o ZIP sai só com os XML; o PDF segue no botão de cada Nota.
	try:
		import weasyprint  # noqa: F401
	except OSError:
		return False
	return True


def entregar(nome, conteudo):
	frappe.local.response.filename = nome
	frappe.local.response.filecontent = conteudo
	frappe.local.response.type = "download"


@frappe.whitelist(methods=["POST"])
def trava_legal(nota: str, marcar: int, motivo: str = ""):
	"""Processo pendente (fiscalização, processo administrativo ou judicial): os XML da Nota ficam guardados
	até a trava sair, mesmo depois de 31/12 do 6º ano."""
	doc = frappe.get_doc("Nota", nota)
	doc.check_permission("write")
	marcar = int(marcar)
	if marcar and len((motivo or "").strip()) < 5:
		frappe.throw(_("Diga qual é o processo (número ou órgão)."))
	doc.db_set({"trava_legal": marcar, "trava_legal_motivo": motivo.strip() if marcar else None})
	auditoria.registrar(
		"Trava legal marcada" if marcar else "Trava legal retirada",
		mudanca={"motivo": motivo or None},
		documento=doc,
	)
	return resumo(doc)


def _valor(doc):
	"""A Nota só da Estadia repete o frete da original: conta a Estadia (#106). O complementar e o substituto contam o deles."""
	return (doc.valor_estadia or doc.valor_frete) if doc.so_estadia else doc.valor_frete


def resumo(doc):
	# Uma leitura inteira só para as que param no CT-e ou têm recusado, que são poucas numa página.
	inteira = frappe.get_doc("Nota", doc.name) if doc.situacao == emissao.SO_CTE or any(d.situacao in ("Reservado", "Rejeitado") for d in doc.documentos) else None
	da_origem = doc.entregas[0].remetente if doc.entregas else None  # a origem da Nota é a da primeira entrega
	return {
		"name": doc.name,
		"situacao": doc.situacao,
		"evento_pedido": doc.evento_pedido,
		"mdfe_dela": emissao.mdfe_dela(inteira) if doc.situacao == emissao.SO_CTE else None,
		"falta_cte": doc.situacao == "Rejeitada" and doc.motivo_codigo == Codigo.NAO_SAIU,  # o CT-e de uma entrega nem foi à SEFAZ
		"preparo": doc.preparo,  # Nota preparada (#88): antes de emitir, abre na tela dela
		"origem_municipio": doc.origem_municipio,
		"destino_municipio": doc.destino_municipio,
		"criada": doc.creation,
		"valor_frete": _valor(doc),
		"so_estadia": doc.so_estadia,
		"correcao": "Substituto" if doc.cte_substituido else "Complementar" if doc.cte_complementado else None,
		"remetente": next((p.nome for p in doc.participantes if p.papel == "Remetente" and da_origem in (None, p.documento)), None),
		"placa": emissao.placa(doc),
		"trava_legal": doc.trava_legal,
		"guardar_ate": guarda.prazo(doc),
		"processo": doc.trava_legal_motivo,
		"guardar_ate_sem_trava": guarda.prazo_sem_trava(doc),  # a tela diz a data antes de a pessoa tirar a trava
		"documentos": [
			{
				"tipo": d.tipo,
				"situacao": d.situacao,
				"chave": d.chave,
				"grupo": d.grupo,  # no CT-e, o número da entrega
				"numero": d.numero,
				"autorizado_em": d.autorizado_em,
			}
			for d in (emissao.vigentes(inteira) if inteira else doc.documentos)
			if d.chave
		],
		"eventos": [
			{
				"name": e.name,
				"descricao": e.descricao,
				"tipo_evento": e.tipo_evento,
				"chave": e.chave,
				"sequencia": e.sequencia,
				"registrado_em": e.registrado_em,
			}
			for e in doc.eventos
			if e.protocolo
		],
	}


def _nome_evento(evento):
	return f"procEvento-{evento.tipo_evento}-{evento.chave}-{evento.sequencia}"
