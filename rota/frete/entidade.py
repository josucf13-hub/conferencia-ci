"""A Entidade no app (#118): rede de até 3 níveis, membros, suspensão dos benefícios e indicadores.

O admin não tem papel (Role) nem User Permission: a API genérica do Frappe não lhe mostra nada, e a única porta é este
arquivo, que a cada pedido confere o Admin da Entidade. Ele vê o cadastro dos membros da própria Entidade e números das
de baixo. Nunca vê Carga, Frete, Candidatura, Ocorrência, Denúncia nem Nota: os indicadores são contagens feitas aqui.

Filiação é dado sensível (LGPD, art. 5º, II). Só aparece para a própria pessoa e para a Entidade que ela autorizou
(art. 11, I). Os e-mails não dizem o nome da Entidade nem o do membro. Aprovar, recusar ou suspender muda só
`entidade_situacao`, que só libera benefícios: o resto do Frete não lê este campo para barrar ninguém.
"""

import frappe
from frappe import _
from frappe.utils import add_months, add_to_date, flt, get_first_day, get_url, getdate, now_datetime

from rota.frete import papel, prioridade
from rota.frete.moderacao import prazo_da_equipe
from rota.nucleo import auditoria, avisos, formatos, jobs, papel_ativo, parecer, plano, produtor
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada, logada

ADMIN, SUSPENSAO = "Admin da Entidade", "Suspensao da Entidade"
HORAS_DA_APROVACAO = 48
# Um número só aparece com pelo menos MINIMO pessoas ou Empresas diferentes atrás dele, e vai arredondado de MINIMO em
# MINIMO: assim a diferença entre dois números, ou entre dois meses, não aponta uma pessoa. Zero e poucos saem iguais.
MINIMO = 5
CONTINUA = "Você continua trabalhando normal: Frete, Candidatura e emissão não mudam."
SEM_ACESSO = "Você não administra esta Entidade."
OUTRO_EMAIL = "Este convite foi para outro e-mail. Peça um convite novo, com o e-mail que você usa para entrar."
UM_PAPEL = "Por enquanto, quem administra uma Entidade não pode ser também caminhoneiro nem da equipe de uma Empresa. Use outra pessoa."
VALENDO = ("Sem recurso", "Aberta", "Mantida")  # a suspensão ainda corta os benefícios
# Rascunho até o jurídico aprovar (rota_pendencias_de_producao). Mudou o texto, muda a versão.
TERMO_VERSAO = "2026-12-rascunho"
TERMO = (
	"A Entidade trata os dados dos membros só para cuidar dos benefícios e seguindo as instruções da plataforma (LGPD, art. 39). Não copia nem repassa a lista.",
	"A filiação é dado pessoal sensível (LGPD, art. 5º, II). A Entidade só vê quem a escolheu e autorizou, e deixa de ver quem sair.",
	"Cada pessoa escolhe a Entidade de origem e sai quando quiser. Oferecer vantagem para trocar de Entidade não vale.",
	"O repasse segue os percentuais que a primeira Entidade da rede definiu. Só recebe quem tem subconta em CNPJ próprio, com titular diferente das Entidades acima, conferida pela plataforma. Senão, a parte sobe.",
	"A Entidade pode suspender os benefícios dela, com motivo. O membro recorre em 7 dias e a plataforma decide em 5 dias. A Entidade nunca impede ninguém de trabalhar.",
)


# --- o admin ---


@frappe.whitelist(methods=["GET"])
def minhas():
	"""Os convites para a pessoa logada (pelo CPF) e as Entidades que ela administra."""
	pessoa = exigir_logada("cpf")
	if not papel.ligado():
		return {"convites": [], "entidades": []}
	convites = frappe.db.get_values(ADMIN, {"cpf": pessoa.cpf, "situacao": "Convidado"}, ["name", "entidade"], as_dict=True) if pessoa.cpf else []
	return {"convites": convites, "entidades": _administro(pessoa.name)}


def papeis(pessoa):
	"""rota_papeis: cada Entidade que a pessoa administra é um papel dela (#122)."""
	ativas = frappe.db.get_values(ADMIN, {"pessoa": pessoa, "situacao": "Ativo"}, ["name", "entidade"], order_by="creation asc")
	return [frappe._dict(chave=f"entidade:{nome}", papel="Entidade", nome=e, entidade=e) for nome, e in ativas]


@frappe.whitelist(methods=["POST"])
def aceitar(convite: str):
	_exigir_ligado()
	pessoa = exigir_logada("cpf", "email")
	if not pessoa.cpf or not frappe.db.exists(ADMIN, {"name": convite, "cpf": pessoa.cpf, "situacao": "Convidado"}):
		frappe.throw(_("Convite não encontrado."), frappe.DoesNotExistError)
	doc = frappe.get_doc(ADMIN, convite)
	if doc.email != (pessoa.email or "").lower():  # um CPF cadastrado por outra pessoa não basta
		frappe.throw(_(OUTRO_EMAIL))
	com_papel = frappe.db.exists("Caminhoneiro", {"pessoa": pessoa.name}) or frappe.db.exists("Membro da Empresa", {"pessoa": pessoa.name, "situacao": "Ativo"})
	if com_papel and (not papel_ativo.ligado() or produtor.empresa_do_cpf(pessoa.cpf)):  # o produtor rural segue com um papel só
		frappe.throw(_(UM_PAPEL))
	doc.flags.aceite = True
	_gravar(doc, pessoa=pessoa.name, situacao="Ativo", aceito_em=now_datetime())
	auditoria.registrar("Admin de Entidade aceitou o convite", documento=doc)
	papel_ativo.entrar(pessoa.name, f"entidade:{doc.name}")
	return minhas()


@frappe.whitelist(methods=["GET"])
def painel(entidade: str):
	"""Tudo que o admin vê. Abaixo da primeira Entidade e sem o termo da rede, só o termo."""
	e = _administrada(entidade)
	if _falta_o_termo(e):
		return {"entidade": e.name, "termo": {"versao": TERMO_VERSAO, "itens": [_(t) for t in TERMO]}}
	raiz, na_cnta = not e.entidade_pai, any(x.cnta for x in plano.cadeia(e.name)) and not parecer.registrado(parecer.CADEIA_DA_CNTA)
	return {
		"entidade": e.name,
		"raiz": raiz,
		"cnta": na_cnta,
		"link": get_url(f"/emissor/entrar?entidade={e.convite}"),
		"percentual": flt(e.percentual_repasse),
		"teto": flt(e.teto_da_rede) if raiz and not na_cnta else None,
		"recebe": plano.recebe(e) and not na_cnta,
		"cria_abaixo": len(plano.cadeia(e.name)) < 3,
		"rede": _rede(e.name),
		"membros": _membros(e.name),
		"empresas": frappe.db.get_values("Empresa", {"entidade_origem": e.name}, ["razao_social", "cnpj"], as_dict=True, order_by="razao_social asc"),
		"indicadores": _indicadores(e.name),
		"motivos": frappe.get_meta(SUSPENSAO).get_options("motivo").split("\n"),
	}


@frappe.whitelist(methods=["POST"])
def aceitar_termo(entidade: str, versao: str):
	e = _administrada(entidade)
	if versao != TERMO_VERSAO:
		frappe.throw(_("O termo mudou. Abra a tela de novo e leia o texto atual."))
	if parecer.falta(parecer.TERMO_DA_REDE):
		frappe.throw(_("O termo da rede ainda espera a aprovação do jurídico. Por enquanto, não dá para administrar esta Entidade no app."))
	doc = frappe.get_doc("Entidade", e.name)
	_gravar(doc, termo_versao=versao, termo_aceito_em=now_datetime(), termo_aceito_por=logada())
	auditoria.registrar("Termo da rede aceito", {"versao": versao}, documento=doc)
	return painel(e.name)


@frappe.whitelist(methods=["POST"])
def criar_abaixo(entidade: str, nome: str, cnpj: str, cpf: str, email: str):
	"""Cria uma Entidade logo abaixo e convida quem vai administrá-la. O repasse espera a conferência da equipe."""
	e = _com_termo(entidade)
	nome = (nome or "").strip()
	if not nome:
		frappe.throw(_("Escreva o nome da Entidade."))
	if frappe.db.exists("Entidade", nome):
		frappe.throw(_("Já existe uma Entidade com este nome."))
	nova = frappe.new_doc("Entidade")
	_gravar(nova, nome=nome, cnpj=cnpj, entidade_pai=e.name)
	_gravar(frappe.new_doc(ADMIN), entidade=nova.name, cpf=cpf, email=email)
	auditoria.registrar("Entidade criada na rede", documento=nova)
	return painel(e.name)


@frappe.whitelist(methods=["POST"])
def definir_percentual(entidade: str, percentual: float | str):
	"""Só o admin da primeira Entidade da rede divide o repasse, até o teto do contrato. Vale na próxima cobrança."""
	raiz = _com_termo(cadeia[-1].name if (cadeia := plano.cadeia(entidade)) else entidade)
	doc = frappe.get_doc("Entidade", entidade)
	antes, novo = flt(doc.percentual_repasse), flt(percentual, 2)
	if novo < 0:
		frappe.throw(_("O percentual não pode ser negativo."))
	_gravar(doc, percentual_repasse=novo)
	if _maior_soma(raiz.name) > flt(raiz.teto_da_rede):
		frappe.throw(_("A soma dos níveis passaria do teto da rede, que é {0}%.").format(flt(raiz.teto_da_rede)))
	auditoria.registrar("Percentual de repasse mudou", {"de": antes, "para": novo}, documento=doc)
	return painel(raiz.name)


@frappe.whitelist(methods=["POST"])
def responder(entidade: str, membro: str, aprovar: int | str):
	"""Aprova ou recusa os benefícios de quem espera resposta. Muda só isso. O aprovado só sai por suspensão, com motivo e recurso."""
	e = _com_termo(entidade)
	c = _membro(e.name, membro)
	if c.entidade_situacao == "Suspenso":
		frappe.throw(_("Este membro está suspenso. Retire a suspensão primeiro."))
	if c.entidade_situacao == "Aprovado" and not int(aprovar):
		frappe.throw(_("Este membro já está aprovado. Para tirar os benefícios, suspenda e conte o motivo: a pessoa pode recorrer."))
	_situacao(c.name, "Aprovado" if int(aprovar) else "Recusado")
	return painel(e.name)


@frappe.whitelist(methods=["POST"])
def suspender(entidade: str, membro: str, motivo: str, descricao: str):
	"""Corta os benefícios desta Entidade na hora, com aviso e recurso. Bloqueio de Frete é outra coisa (moderacao.py)."""
	e = _com_termo(entidade)
	c = _membro(e.name, membro)
	if c.entidade_situacao != "Aprovado":
		frappe.throw(_("Só dá para suspender um membro aprovado."))
	if not (descricao or "").strip():
		frappe.throw(_("Conte o que aconteceu: a pessoa lê este texto."))
	_gravar(frappe.new_doc(SUSPENSAO), entidade=e.name, caminhoneiro=c.name, motivo=motivo, descricao=descricao.strip())
	return painel(e.name)


@frappe.whitelist(methods=["POST"])
def retirar_suspensao(entidade: str, membro: str):
	e = _com_termo(entidade)
	c = _membro(e.name, membro)
	if not (valendo := _suspensao(c.name, e.name)):
		frappe.throw(_("Este membro não está suspenso."))
	doc = frappe.get_doc(SUSPENSAO, valendo)
	doc.flags.do_app = True
	_gravar(doc, situacao="Retirada")
	return painel(e.name)


# --- o membro ---


@frappe.whitelist(methods=["GET"])
def minha():
	"""O que o Caminhoneiro vê da própria Entidade: a situação e a última suspensão, com o recurso."""
	c = _eu()
	if not c or not c.entidade_origem:
		return {"entidade": None}
	campos = ["name", "motivo", "descricao", "situacao", "recurso_ate", "pedido", "decidir_ate", "resposta"]
	ultima = frappe.db.get_value(SUSPENSAO, {"caminhoneiro": c.name, "entidade": c.entidade_origem}, campos, as_dict=True, order_by="creation desc")
	if ultima:
		ultima.pode_recorrer = ultima.situacao == "Sem recurso" and getdate() <= ultima.recurso_ate
	return {"entidade": c.entidade_origem, "situacao": c.entidade_situacao, "suspensao": ultima, "continua": _(CONTINUA)}


@frappe.whitelist(methods=["POST"])
def recorrer(suspensao: str, texto: str):
	"""Um recurso por suspensão, em até 7 dias. Quem decide é a plataforma, em 5 dias, na fila do Desk (#98)."""
	c = _eu()
	if not c or frappe.db.get_value(SUSPENSAO, suspensao, "caminhoneiro") != c.name:
		frappe.throw(_("Suspensão não encontrada."), frappe.DoesNotExistError)
	doc = frappe.get_doc(SUSPENSAO, suspensao)
	if doc.situacao != "Sem recurso":
		frappe.throw(_("Você já recorreu desta suspensão, ou ela já acabou."))
	if getdate() > doc.recurso_ate:
		frappe.throw(_("O prazo do recurso acabou em {0}.").format(formatos.data(doc.recurso_ate)))
	if not (texto or "").strip():
		frappe.throw(_("Escreva o seu recurso: por que a suspensão está errada."))
	doc.flags.do_app = True
	_gravar(doc, situacao="Aberta", pedido=texto.strip(), pedido_em=now_datetime(), decidir_ate=prazo_da_equipe())
	return minha()


# --- hooks ---


def ao_mudar_caminhoneiro(doc, method=None):
	"""doc_events: quem volta para a Entidade que o suspendeu volta suspenso, e o admin não vira caminhoneiro."""
	recusar_admin(doc)
	if doc.entidade_origem and not doc.is_new() and doc.has_value_changed("entidade_origem") and _suspensao(doc.name, doc.entidade_origem):
		doc.entidade_situacao = "Suspenso"


def conferir_patrocinio(caminhoneiro):
	"""O plano que a Entidade paga vai junto com os benefícios dela: suspenso, recusado ou de saída, vale até o fim do que está pago (#119)."""
	plano.patrocinio.perdeu_o_beneficio(caminhoneiro, prioridade.beneficio(caminhoneiro))


def ao_salvar_caminhoneiro(doc, method=None):
	"""doc_events: avisa os admins do pedido de entrada, sem dizer de quem nem de qual Entidade."""
	conferir_patrocinio(doc.name)
	if doc.entidade_origem and doc.has_value_changed("entidade_origem") and not doc.entidade_situacao and papel.ligado():
		avisos.avisar(
			admins(doc.entidade_origem), "entidade", f"pedido:{doc.name}:{doc.entidade_origem}:{doc.modified}", _("Pedido de entrada na sua Entidade"),
			_("Há um pedido de entrada para conferir. Abra a tela Entidade no app. Sem resposta em {0} horas, ele é aprovado sozinho.").format(HORAS_DA_APROVACAO), tela="entidade",
		)  # fmt: skip


def admins(entidade):
	"""rota_admins_da_entidade: quem administra a Entidade agora, cada um no papel de admin dela."""
	ativos = frappe.db.get_values(ADMIN, {"entidade": entidade, "situacao": "Ativo"}, ["name", "pessoa"])
	return [papel_ativo.destino(pessoa, f"entidade:{nome}") for nome, pessoa in ativos]


def recusar_admin(doc, method=None):
	"""doc_events do Caminhoneiro e do Membro da Empresa: sem a chave dos vários papéis (#122), cada pessoa tem um só. O
	produtor rural tem um só sempre."""
	if papel_ativo.ligado() and not (doc.get("empresa") and frappe.db.get_value("Empresa", doc.empresa, "cpf")):
		return
	if doc.get("pessoa") and (doc.is_new() or doc.has_value_changed("pessoa")) and frappe.db.exists(ADMIN, {"pessoa": doc.pessoa, "situacao": "Ativo"}):
		frappe.throw(_("Você administra uma Entidade. Por enquanto, use outra conta para trabalhar no Frete."))


def aprovar_sozinho():
	"""Job de hora em hora: sem resposta da Entidade em 48 horas, os benefícios são liberados."""
	if not papel.ligado():
		return
	limite = add_to_date(now_datetime(), hours=-HORAS_DA_APROVACAO)
	filtros = {"entidade_origem": ["is", "set"], "entidade_situacao": ["in", ("", None)], "entidade_aceite_em": ["is", "set"], "entidade_desde": ["<=", limite]}
	jobs.um_a_um("Pedido de entrada não aprovado", frappe.db.get_values("Caminhoneiro", filtros, "name", pluck=True), lambda nome: _situacao(nome, "Aprovado"))


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: a filiação, as suspensões e o acesso de admin saem com o cadastro (#72)."""
	caminhoneiros = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	filtros = [(SUSPENSAO, {"caminhoneiro": ["in", caminhoneiros]})] if caminhoneiros else []
	for doctype, filtro in [*filtros, (ADMIN, {"pessoa": pessoa})]:
		if nomes := frappe.db.get_values(doctype, filtro, "name", pluck=True):
			frappe.db.delete("Version", {"ref_doctype": doctype, "docname": ["in", nomes]})
			frappe.db.delete(doctype, {"name": ["in", nomes]})


def pendencias():
	"""rota_pendencias_de_producao: as três decisões que esperam o jurídico, até o Parecer de cada uma (#127)."""
	itens = {
		parecer.CADEIA_DA_CNTA: _("Repasse na cadeia da CNTA: fica em zero até o parecer jurídico sobre o split"),
		parecer.TERMO_DA_REDE: _("Termo da rede de Entidades: o texto é um rascunho e espera a aprovação do jurídico"),
	}
	if not frappe.db.get_single_value("Configuracao do Emissor", "prioridade_ligada"):
		itens[parecer.PRIORIDADE] = _("Janela de prioridade de Entidade: desligada até o jurídico liberar")
	return [{"item": item, "trava": "", "quem": "o advogado", "link": "/desk/parecer"} for funcao, item in itens.items() if not parecer.registrado(funcao)]


# --- por dentro ---


def _exigir_ligado():
	if not papel.ligado():
		frappe.throw(_(papel.DESLIGADO), frappe.PermissionError)


def _administrada(entidade):
	"""A Entidade que a pessoa logada administra agora, ou PermissionError, igual para a que não existe."""
	_exigir_ligado()
	if entidade not in _administro(exigir_logada().name):
		frappe.throw(_(SEM_ACESSO), frappe.PermissionError)
	return frappe.get_cached_doc("Entidade", entidade)


def _administro(pessoa):
	"""As Entidades que a pessoa logada administra; com vários papéis, só a do papel ativo (#122)."""
	eu = papel_ativo.atual(pessoa) or frappe._dict()
	return [p.entidade for p in papeis(pessoa) if not papel_ativo.ligado() or p.chave == eu.chave]


def _falta_o_termo(e):
	return bool(e.entidade_pai) and (e.termo_versao != TERMO_VERSAO or parecer.falta(parecer.TERMO_DA_REDE))


def _com_termo(entidade):
	e = _administrada(entidade)
	if _falta_o_termo(e):
		frappe.throw(_("Aceite primeiro o termo da rede."), frappe.PermissionError)
	return e


def _eu():
	"""O Caminhoneiro da pessoa logada, ou None."""
	campos = ["name", "entidade_origem", "entidade_situacao"]
	exigir_logada()
	return frappe.db.get_value("Caminhoneiro", papel_ativo.caminhoneiro() or "-", campos, as_dict=True) if papel.ligado() else None


def _membro(entidade, nome):
	c = frappe.db.get_value("Caminhoneiro", {"name": nome, **_filiados(entidade)}, ["name", "entidade_situacao"], as_dict=True)
	if not c:
		frappe.throw(_("Membro não encontrado."), frappe.DoesNotExistError)
	return c


def _filiados(entidade):
	"""Só quem autorizou o uso da filiação (LGPD, art. 11, I)."""
	return {"entidade_origem": entidade, "entidade_aceite_em": ["is", "set"]}


def _membros(entidade):
	membros = frappe.db.get_values(
		"Caminhoneiro", _filiados(entidade), ["name", "nome", "cpf", "caminho", "entidade_situacao as situacao", "entidade_desde as desde"],
		as_dict=True, order_by="nome asc",
	)  # fmt: skip
	for m in membros:
		m.cpf = f"***.{m.cpf[3:6]}.{m.cpf[6:9]}-**" if m.cpf else ""
	return membros


def _situacao(caminhoneiro, situacao):
	frappe.db.set_value("Caminhoneiro", caminhoneiro, "entidade_situacao", situacao)
	conferir_patrocinio(caminhoneiro)
	auditoria.registrar("Benefícios da Entidade: resposta", {"situacao": situacao}, documento=frappe._dict(doctype="Caminhoneiro", name=caminhoneiro))


def _suspensao(caminhoneiro, entidade):
	return frappe.db.get_value(SUSPENSAO, {"caminhoneiro": caminhoneiro, "entidade": entidade, "situacao": ["in", VALENDO]}, "name")


def _filhas(nome):
	return frappe.db.get_values("Entidade", {"entidade_pai": nome}, "name", pluck=True, order_by="name asc")


def _abaixo(nome):
	return [x for filha in _filhas(nome) for x in (filha, *_abaixo(filha))]


def _maior_soma(nome):
	"""O maior repasse que um membro da rede geraria, somando os níveis."""
	return flt(frappe.db.get_value("Entidade", nome, "percentual_repasse")) + max((_maior_soma(f) for f in _filhas(nome)), default=0)


def _rede(nome, nivel=1):
	linhas = []
	for filha in _filhas(nome):
		e = frappe.get_cached_doc("Entidade", filha)
		linhas.append({
			"entidade": e.name, "nivel": nivel, "percentual": flt(e.percentual_repasse), "recebe": plano.recebe(e),
			"termo": bool(e.termo_aceito_em), "admin": bool(frappe.db.exists(ADMIN, {"entidade": e.name, "situacao": "Ativo"})),
			"membros": numero(frappe.db.count("Caminhoneiro", _filiados(e.name))),
		})  # fmt: skip
		linhas += _rede(filha, nivel + 1)
	return linhas


def numero(quantos, valor=None):
	"""O valor (ou a própria contagem) arredondado, se houver `quantos` pessoas ou Empresas suficientes atrás; senão None."""
	if quantos < MINIMO:
		return None
	return MINIMO * int(flt(quantos if valor is None else valor) / MINIMO + 0.5)


def _indicadores(nome):
	"""O último mês fechado, em dois grupos sem gente em comum: esta Entidade e as de baixo."""
	fim = get_first_day(getdate())
	inicio = get_first_day(add_months(fim, -1))
	abaixo = _abaixo(nome)
	return {
		"mes": f"{inicio:%m/%Y}",
		"minimo": MINIMO,
		"entidade": _contar([nome], inicio, fim),
		"abaixo": _contar(abaixo, inicio, fim) if abaixo else None,
	}


def _contar(entidades, inicio, fim):
	# shortcut: conta por quem é membro hoje; quem sai leva junto os números do mês. Guardar o mês fechado se virar relatório oficial.
	mes = {"entidades": entidades, "inicio": inicio, "fim": fim}
	(caminhoneiros,), (empresas,) = (
		frappe.db.sql("select count(*) from `tabCaminhoneiro` where entidade_origem in %(entidades)s and entidade_aceite_em is not null", mes)[0],
		frappe.db.sql("select count(*) from `tabEmpresa` where entidade_origem in %(entidades)s", mes)[0],
	)
	cargas = frappe.db.sql(
		"""select count(*), count(distinct c.empresa) from `tabCarga` c join `tabEmpresa` e on e.name = c.empresa
		where e.entidade_origem in %(entidades)s and c.publicada_em >= %(inicio)s and c.publicada_em < %(fim)s""", mes,
	)[0]  # fmt: skip
	fretes = frappe.db.sql(
		"""select count(*), count(distinct f.caminhoneiro) from `tabFrete` f join `tabCaminhoneiro` c on c.name = f.caminhoneiro
		where c.entidade_origem in %(entidades)s and c.entidade_aceite_em is not null
		and ifnull(f.carga, '') != '' and f.contratado_em >= %(inicio)s and f.contratado_em < %(fim)s""", mes,
	)[0]  # fmt: skip
	return {
		"caminhoneiros": numero(caminhoneiros),
		"empresas": numero(empresas),
		"cargas": numero(cargas[1], cargas[0]),
		"fretes": numero(fretes[1], fretes[0]),
	}


def _gravar(doc, **campos):
	doc.update(campos)
	doc.save(ignore_permissions=True)
	return doc
