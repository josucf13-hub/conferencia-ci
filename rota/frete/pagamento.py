"""A pagar e a receber, com "Recebi" (#104). O dinheiro nunca passa pela plataforma (ADR 0006): aqui ficam só o valor, o
vencimento, onde pagar e o que cada lado informa.

Cada parcela do Frete tem o seu estado: A pagar, Recebido ou Não recebido. O registro (Pagamento do Frete) só nasce quando
alguém marca; antes disso "A pagar" sai do próprio Frete: o Adiantamento, o Pagamento final e a Estadia da coleta, que está
no total da Nota e vence com ele (#105). A soma das parcelas é o total da Nota. A Estadia com documento próprio (#106) e a
parcela de outro ticket entram pelo registro já criado, com valor e vencimento.

Só o Contratado marca. "Não recebi" abre a Contestacao do Pagamento: 2 dias úteis para a Empresa pagar ou enviar o
comprovante e, sem solução, a fila da equipe. A dívida confirmada impede a Empresa de publicar e contratar até pagar
(moderacao.divida). Nenhum papel do app lê estes DocTypes pela API genérica: só as ações daqui.
"""

import base64
import io
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime
from PIL import Image
from pypdf import PdfReader

from rota.emissor import por_referencia
from rota.emissor.suspensao import dias_uteis
from rota.frete import carga as cargas, contratacao, contratado, divisao, estadia, interrupcao, mesma_pessoa, moderacao, papel, repassado
from rota.frete.contratacao import _avisar, _gravar, _rota, _travado, _travar
from rota.frete.moderacao import DIVIDA, NAO_RECEBIDO, PAGAMENTO as DOCTYPE
from rota.nucleo import auditoria, avisos, formatos, jobs, papel_ativo, produtor
from rota.nucleo.doctype.emitente.emitente import no_paa
from rota.nucleo.empresa import FaltaTerminar

CONTESTACAO, CONTA = "Contestacao do Pagamento", "Conta do Contratado"
ADIANTAMENTO, FINAL = "Adiantamento", "Pagamento final"
A_PAGAR, RECEBIDO = "A pagar", "Recebido"
COM_A_EMPRESA, COM_A_EQUIPE = "Com a Empresa", "Aberta"
SEM_ATRASO, COM_ATRASO = "Sem atraso", "Com atraso"
COM_PAGAMENTO = ("Contratado", "Em execução", "Cancelamento pendente", "Concluído")
DIAS_DA_EMPRESA = 2  # úteis
MINIMO_DO_HISTORICO = 5  # Fretes: com menos, o número apontaria um Frete e quem o levou
ARQUIVO_MAXIMO = 10 * 1024 * 1024
COMPROVANTES = 5  # por contestação
PROPRIA = "A própria pessoa ou Empresa"
# Lei 11.442/2007, art. 5º-A, § 1º: conta "de titularidade do TAC, cônjuge, companheira ou parente em linha reta ou colateral
# até o segundo grau". Os graus se contam pelo Código Civil, art. 1.594: irmão é o segundo na linha colateral.
PARENTESCOS = (
	PROPRIA, "Cônjuge", "Companheiro ou companheira", "Pai ou mãe", "Filho ou filha", "Avô ou avó", "Neto ou neta", "Irmão ou irmã",
)  # fmt: skip
DADOS_DA_CONTA = ("parentesco", "titular", "pix", "banco", "agencia", "conta")
TELA = "Abra a tela Pagamentos do Frete, no app."


# --- o que o resto do Frete pergunta ---


def espera_sem_culpa(frete):
	"""Desde quando o Contratado espera o adiantamento vencido que ele marcou como não recebido; None se não espera.

	O adiantamento vence quando o caminhão sai carregado. Quem espera por ele não está atrasado: o aviso à Empresa e a
	Ocorrência leem daqui (#103, #107)."""
	return frappe.db.get_value(DOCTYPE, {"frete": frete, "parcela": ADIANTAMENTO, "situacao": NAO_RECEBIDO}, "vence_em")


def conta_de(c):
	"""A Conta que o Contratado informou, para a Nota e para a Empresa do Frete. Quem chama já conferiu a permissão."""
	return frappe.db.get_value(CONTA, contratacao._filtro(c), [*DADOS_DA_CONTA, "mudou_em"], as_dict=True)


# --- o que o app faz ---


@frappe.whitelist()
def meus(todos: cargas.Num = 0):
	"""O que a pessoa tem a pagar e a receber, parcela por parcela, e a conta dela. `todos`: também os Fretes antigos."""
	from rota.frete import lista  # ele importa este módulo

	eu = _quem()
	deles, antigos = lista.dos_fretes(["*"], todos)
	deles = list({f.name: f for f in (*deles, *_do_cadastro_antigo(eu))}.values())  # o mesmo Frete pode vir pelos dois lados
	fretes = [_visao(f, eu) for f in deles if f.situacao != "Convidado"]
	fretes = [f for f in fretes if f["parcelas"] or f["acerto"]]
	return {
		"a_pagar": [f for f in fretes if f["lado"] == "Contratante"], "a_receber": [f for f in fretes if f["lado"] == "Contratado"],
		"conta": conta_de(contratado.de(eu)), "sugestao": _do_cadastro(eu), "pode_mudar_conta": eu.papel != "Operador",
		"parentescos": PARENTESCOS, "antigos": antigos, "impedimento": moderacao.divida(eu.empresa),
	}  # fmt: skip


@frappe.whitelist(methods=["POST"])
def marcar(frete: str, parcela: str, recebi: cargas.Num, no_prazo: cargas.Num = 0, id_local: str | None = None, relogios: dict | str | None = None, valor: cargas.Num | None = None):
	"""Recebi ou Não recebi, só do Contratado. Pode chegar mais de uma vez e horas depois, do que ficou sem sinal (`id_local` e
	`relogios` vêm junto e não mudam nada): repetido, devolve o que já está, e Não recebi não desfaz um Recebi.

	`no_prazo`: ele tinha marcado Não recebi por engano, e o dinheiro já tinha caído no prazo. `valor`: o que a tela mostrou.
	Se mudou até a marca chegar, o Recebi não vale: ninguém confirma um valor que não viu. Sem ele, é marca de um app antigo."""
	eu = _quem()
	f = papel.achar("Frete", frete)
	if not f or not (contratacao._e_dele(f, contratado.de(eu)) or _e_do_antigo(f, eu)):
		frappe.throw(_("Só quem recebe este Frete marca o pagamento."), frappe.PermissionError)
	contestada = _travado(_marcar, f.name, cargas.chave(f), parcela, bool(cint(recebi)), bool(cint(no_prazo)), valor)
	if contestada:
		_avisar(_da_empresa(f), "pagamento", f"nao-recebido:{contestada.name}:{contestada.pedida_em}", _("Pagamento não recebido"), _(
			"O Contratado marcou que não recebeu {0} do Frete de {1}. Pague ou envie o comprovante até {2}. Sem solução, a "
			"plataforma decide."
		).format(_nome_da_parcela(parcela), _da_rota(f), formatos.data_hora(contestada.responder_ate)), tela="frete/pagamentos")  # fmt: skip
	return _visao(f, eu)


def _marcar(frete, carga, parcela, recebi, no_prazo, visto):
	"""Devolve a Contestacao que se abriu agora, ou None."""
	_travar(carga)
	f = frappe.get_doc("Frete", frete)
	atual = next((p for p in _parcelas(f) if p.parcela == parcela), None)
	if not atual:
		frappe.throw(_("Esta parcela não existe neste Frete."))
	if atual.situacao == RECEBIDO or (atual.situacao == NAO_RECEBIDO and not recebi):
		return None
	if recebi and not atual.pode_recebi:
		frappe.throw(_("Este pagamento só se marca depois da entrega."))
	if recebi and visto is not None and flt(visto, 2) != flt(atual.valor, 2):
		frappe.throw(_("O valor deste pagamento mudou para {0}. Confira na sua conta e marque de novo.").format(formatos.reais(atual.valor)))
	if not recebi and not f.carga:
		frappe.throw(_("No Frete externo você só marca quando receber: quem contratou não usa o app."))
	if not recebi and not atual.pode_nao_recebi:
		quando = _("Este pagamento vence em {0}.").format(formatos.data_hora(atual.vence_em)) if atual.vence_em else _(
			"O adiantamento vence quando o caminhão sai carregado, e o pagamento final, no prazo contado da entrega."
		)  # fmt: skip
		frappe.throw(_("Você só pode marcar Não recebi depois do vencimento. {0}").format(quando))
	p = frappe.get_doc(DOCTYPE, atual.name) if atual.name else frappe.new_doc(DOCTYPE)
	atrasou = atual.situacao == NAO_RECEBIDO and not no_prazo
	p.update({
		"frete": f.name, "carga": f.carga, "parcela": parcela, "contratante": f.contratante, "caminhoneiro": f.caminhoneiro,
		"transportadora": f.transportadora, "valor": atual.valor, "vence_em": atual.vence_em, "marcado_em": now_datetime(),
		"informado_por": "Contratado", "situacao": RECEBIDO if recebi else NAO_RECEBIDO,
		"resultado": sem_apagar_a_divida(p, (COM_ATRASO if atrasou else SEM_ATRASO) if recebi else None) if f.carga else None,
	})  # fmt: skip
	_gravar_do_app(p)
	auditoria.registrar("Pagamento recebido" if recebi else "Pagamento não recebido", {"valor": p.valor, "vence_em": str(p.vence_em)}, documento=p)
	contestacao = _contestacao(p.name)
	if not recebi:
		return _contestar(f, p, contestacao)
	if contestacao and contestacao.situacao != RECEBIDO:
		contestacao.situacao = RECEBIDO
		_gravar_do_app(contestacao)
	return None


def _contestar(f, p, doc):
	"""A Contestacao, de novo aberta se a equipe tinha corrigido um Recebi por engano."""
	doc = doc or frappe.get_doc({"doctype": CONTESTACAO, "pagamento": p.name})
	doc.update({c: p.get(c) for c in ("frete", "carga", "parcela", "contratante", "valor", "vence_em")})
	doc.update({
		"situacao": COM_A_EMPRESA, "pedida_em": now_datetime(), "responder_ate": _ate(DIAS_DA_EMPRESA), "decidir_ate": None,
		"resposta": None, "decidido_em": None, "decidido_por": None,
	})  # fmt: skip
	_gravar_do_app(doc)
	conta = conta_de(f)
	# Fora do histórico de versões: ao excluir a conta, este texto sai de vez.
	doc.db_set("conta", conta and f"{conta.titular} ({conta.parentesco}): {_final_da_conta(conta)}", update_modified=False)
	return doc


@frappe.whitelist(methods=["POST"])
def comprovar(frete: str, parcela: str, arquivo: str):
	"""A Empresa envia o comprovante, em PDF ou imagem (base64). O anterior fica guardado."""
	eu = _quem()
	f = papel.achar("Frete", frete)
	if not f or not eu.empresa or f.contratante != eu.empresa:
		frappe.throw(_("Só a Empresa que contratou envia o comprovante."), frappe.PermissionError)
	conteudo, extensao = _pdf_ou_imagem(arquivo)
	quando = _travado(_comprovar, f.name, cargas.chave(f), parcela, conteudo, extensao)
	_avisar(contratado.pessoas(f), "pagamento", f"comprovante:{f.name}:{parcela}:{quando}", _("A Empresa enviou o comprovante"), _(
		"A Empresa enviou o comprovante de pagamento do Frete de {1}, para {0}. Confira a sua conta. Se o dinheiro caiu, marque Recebi. {2}"
	).format(_nome_da_parcela(parcela), _da_rota(f), _(TELA)), tela="frete/pagamentos")  # fmt: skip
	return _visao(f, eu)


def _comprovar(frete, carga, parcela, conteudo, extensao):
	_travar(carga)
	doc = _contestacao(_nome(frete, parcela))
	if not doc or doc.situacao not in (COM_A_EMPRESA, COM_A_EQUIPE, DIVIDA):
		frappe.throw(_("Este pagamento não espera comprovante."))
	if frappe.db.count("File", {"attached_to_doctype": CONTESTACAO, "attached_to_name": doc.name}) >= COMPROVANTES:
		frappe.throw(_("Você já enviou {0} comprovantes. Se faltar algo, abra um chamado em Ajuda.").format(COMPROVANTES))
	arquivo = frappe.get_doc({
		"doctype": "File", "file_name": f"comprovante-{frete}-{frappe.generate_hash(length=6)}.{extensao}", "content": conteudo, "is_private": 1,
		"attached_to_doctype": CONTESTACAO, "attached_to_name": doc.name, "attached_to_field": "comprovante",
	})  # fmt: skip
	_gravar(arquivo)
	doc.update({"comprovante": arquivo.file_url, "comprovante_em": now_datetime()})
	if doc.situacao == DIVIDA:  # volta à equipe; a Empresa continua sem publicar até a decisão ou o Recebi
		doc.update({"situacao": COM_A_EQUIPE, "decidir_ate": moderacao.prazo_da_equipe()})
	_gravar_do_app(doc)
	auditoria.registrar("Comprovante de pagamento enviado", {"parcela": parcela}, documento=doc)
	return doc.comprovante_em


@frappe.whitelist(methods=["GET"])
def comprovante(frete: str, parcela: str):
	"""O último comprovante, só para os dois lados do Frete. Sempre baixado, nunca aberto na página do app."""
	eu, f = _quem(), papel.achar("Frete", frete)
	if not f or not _e_do_antigo(f, eu):
		papel.abrir("Frete", frete)
	doc = _contestacao(_nome(frete, parcela))
	if not doc or not doc.comprovante:
		frappe.throw(_("Não há comprovante neste pagamento."), frappe.DoesNotExistError)
	arquivo = frappe.get_doc("File", {"file_url": doc.comprovante, "attached_to_doctype": CONTESTACAO, "attached_to_name": doc.name})
	frappe.local.response.update({"type": "download", "filename": arquivo.file_name, "filecontent": arquivo.get_content()})


@frappe.whitelist(methods=["POST"])
def salvar_conta(parentesco: str, titular: str | None = None, pix: str | None = None, banco: str | None = None, agencia: str | None = None, conta: str | None = None):
	"""Onde o Contratado recebe. Só ele muda; na Transportadora, só o Gestor. A titularidade é o que ele declara."""
	eu = _quem()
	if eu.papel == "Operador":
		frappe.throw(_("Só o Gestor muda a conta da Empresa."), frappe.PermissionError)
	c = contratado.de(eu)
	dados = _conferir_conta(c, parentesco, titular, pix, banco, agencia, conta)
	mudou, trocou = _travado(_salvar_conta, c, dados)
	if mudou:
		_avisar(contratado.pessoas(c), "conta", f"conta:{mudou}", _("A sua conta para receber mudou"), _(
			"A conta em que você recebe os Fretes foi mudada no app. Se não foi você, troque a senha do seu e-mail e abra um chamado em Ajuda."
		), tela="chamados")  # fmt: skip
	if trocou:
		_avisar_a_troca(c, mudou)
	return meus()


def _salvar_conta(c, dados):
	"""(quando gravou algo novo, ou None; havia outra conta antes)."""
	nome = frappe.db.get_value(CONTA, contratacao._filtro(c))
	antes = conta_de(c)
	if antes and all((antes[campo] or None) == valor for campo, valor in dados.items()):
		return None, False
	doc = frappe.get_doc(CONTA, nome) if nome else frappe.get_doc({"doctype": CONTA, **contratado.campos(c)})
	doc.update({**dados, **({"mudou_em": now_datetime()} if antes else {})})
	_gravar(doc)
	trilha = {"de": antes and _final_da_conta(antes), "para": _final_da_conta(dados), "parentesco": dados["parentesco"]}
	auditoria.registrar("Conta para receber mudou" if antes else "Conta para receber informada", trilha, documento=doc)
	return doc.modified, bool(antes)


@frappe.whitelist()
def historico(carga: str):
	"""Como a Empresa desta Carga pagou os Fretes, para quem pensa em aceitar. Só números, e só a partir de
	MINIMO_DO_HISTORICO Fretes. Conta o que o Contratado informou e o que a equipe decidiu, pela pior parcela."""
	papel.ativo()
	existe = frappe.db.exists(cargas.DOCTYPE, carga) or frappe.db.exists("Frete", {"name": carga, "carga": ["is", "not set"]})
	doc = existe and cargas.do_frete(carga)
	if not doc or not frappe.has_permission(cargas.DOCTYPE, "read", doc):
		papel.recusar()
	ordem, por_frete = (SEM_ATRASO, COM_ATRASO, DIVIDA), {}
	pagos = frappe.db.get_values(DOCTYPE, {"contratante": doc.empresa, "resultado": ["in", ordem]}, ["frete", "resultado"])
	da_mesma_pessoa = mesma_pessoa.marcados({frete for frete, _resultado in pagos})
	for frete, resultado in pagos:
		if frete not in da_mesma_pessoa:
			por_frete[frete] = max(por_frete.get(frete, 0), ordem.index(resultado))
	saida = {"minimo": MINIMO_DO_HISTORICO, "suficiente": len(por_frete) >= MINIMO_DO_HISTORICO}
	if not saida["suficiente"]:
		return saida
	piores = list(por_frete.values())
	return {**saida, "fretes": len(piores), **{k: piores.count(i) for i, k in enumerate(("sem_atraso", "com_atraso", "divida"))}}


# --- o que a equipe decide no Desk ---


def aplicar_a_decisao(doc):
	"""No on_update da Contestacao, com a decisão já conferida."""
	p = frappe.get_doc(DOCTYPE, doc.pagamento)
	if doc.situacao == DIVIDA:
		p.update({"situacao": NAO_RECEBIDO, "resultado": DIVIDA})
	else:
		no_prazo = doc.situacao == "Pago no prazo"  # aqui a dívida confirmada, se houve, era engano
		p.update({
			"situacao": RECEBIDO, "informado_por": "Plataforma", "marcado_em": now_datetime(),
			"resultado": SEM_ATRASO if no_prazo else sem_apagar_a_divida(p, COM_ATRASO),
		})  # fmt: skip
	_gravar_do_app(p)
	auditoria.registrar("Pagamento contestado decidido", {"situacao": doc.situacao}, documento=doc)
	f = frappe.get_doc("Frete", doc.frete)
	texto = _("A plataforma decidiu sobre {0} do Frete de {1}: {2}. {3}")
	texto = texto.format(_nome_da_parcela(doc.parcela), _da_rota(f), _(doc.situacao).lower(), _(TELA))
	da_empresa = "\n\n" + moderacao.divida(f.contratante) if moderacao.divida(f.contratante) else ""
	assunto, ocasiao = _("Decisão sobre o pagamento"), f"{doc.name}:{doc.decidido_em}"
	avisos.avisar(contratado.pessoas(f), "plataforma", f"decisao:{ocasiao}", assunto, texto, tela="frete/pagamentos")
	avisos.avisar(_da_empresa(f), "plataforma", f"decisao-empresa:{ocasiao}", assunto, texto + da_empresa, tela="frete/pagamentos")


def avisar_a_correcao(p):
	"""O Recebi do toque errado, desfeito pela equipe."""
	auditoria.registrar("Recebido corrigido pela equipe", {"motivo": p.correcao}, documento=p)
	f = frappe.get_doc("Frete", p.frete)
	texto = _("Voltou para A pagar {0} do Frete de {1}: quem recebe tinha marcado Recebi por engano. {2}").format(_nome_da_parcela(p.parcela), _da_rota(f), _(TELA))
	avisos.avisar([*contratado.pessoas(f), *_da_empresa(f)], "plataforma", f"corrigido:{p.name}:{p.modified}", _("Pagamento corrigido"), texto, tela="frete/pagamentos")


def sem_apagar_a_divida(p, resultado):
	"""A dívida que a equipe confirmou fica no histórico, mesmo depois de paga."""
	return DIVIDA if p.resultado == DIVIDA else resultado


def levar_a_equipe():
	"""Job a cada 5 minutos: passou o prazo da Empresa e quem recebe não marcou Recebi, a equipe decide."""
	if not papel.ligado():
		return
	filtros = {"situacao": COM_A_EMPRESA, "responder_ate": ["<", now_datetime()]}
	jobs.um_a_um("Contestação não foi para a equipe", frappe.db.get_values(CONTESTACAO, filtros, ["name", "carga"]), lambda x: _travado(_levar, *x))


def _levar(nome, carga):
	_travar(carga)
	doc = frappe.get_doc(CONTESTACAO, nome)
	if doc.situacao == COM_A_EMPRESA:
		doc.update({"situacao": COM_A_EQUIPE, "decidir_ate": moderacao.prazo_da_equipe()})
		_gravar_do_app(doc)


# --- exclusão de conta (hooks.py) ---


def pendencias_da_exclusao(pessoa, emitentes):
	"""rota_pendencias_da_exclusao: quem recebe marca antes o que falta (#124), e o produtor rural (#123) resolve o que marcaram
	como não recebido dele e espera o que ainda vai vencer. A dívida confirmada não segura quem tem a receber: não há mais
	nada a fazer no app."""
	# shortcut: abre cada Frete concluído; guardar no Frete o que falta receber quando alguém passar de centenas deles.
	pendencias, seus = [], contratacao._da_pessoa(emitentes)
	caminhoneiros = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	if a_receber := sum(any(_falta_receber(p) for p in x) for x in _dos_concluidos("caminhoneiro", caminhoneiros)):
		pendencias.append(_(
			"Falta resolver o pagamento de {0} Frete seu. Na tela Pagamentos, marque Recebi, ou Não recebi se já venceu, e espere a "
			"resposta. Depois disso você pode excluir a conta."
		).format(a_receber))  # fmt: skip
	if devidos := sum(frappe.db.count(DOCTYPE, {"contratante": e, "situacao": NAO_RECEBIDO}) for e in seus):
		pendencias.append(_("Você tem {0} pagamento de Frete marcado como não recebido. Resolva na tela Pagamentos antes de excluir a conta.").format(devidos))
	agora = now_datetime()
	if a_pagar := sum(any(p.situacao == A_PAGAR and p.valor and p.vence_em and agora <= get_datetime(p.vence_em) for p in x) for x in _dos_concluidos("contratante", seus)):
		pendencias.append(_("Você tem {0} Frete concluído com pagamento a vencer. Pague e peça a quem levou a Carga para marcar Recebi antes de excluir a conta.").format(a_pagar))
	return pendencias


def virou_empresa(caminhoneiro, empresa, motorista):
	"""rota_virou_empresa: o Frete e o pagamento ficam no cadastro de caminhoneiro, que ele deixa de usar. Por isso a mudança
	espera o que está em aberto: uma candidatura, um convite, um Frete, um contrato ou um valor a receber. A dívida confirmada
	não segura, porque pode nunca ser paga: na Empresa ele ainda a vê em Pagamentos (`_do_cadastro_antigo`)."""
	pessoa = frappe.db.get_value("Caminhoneiro", caminhoneiro, "pessoa")
	dele = {"caminhoneiro": caminhoneiro}
	if (
		frappe.db.exists("Candidatura", {**dele, "situacao": "Enviada"})
		or frappe.db.exists("Contrato por Periodo", {**dele, "situacao": ["in", ("Proposto", "Ativo")]})
		or _tem_convite(dele)
		or contratacao.pendencias_da_exclusao(pessoa, [])
		or pendencias_da_exclusao(pessoa, [])
		or _falta_no_cancelado_ou_externo(caminhoneiro)
	):
		frappe.throw(_("Você tem Frete, candidatura, contrato ou pagamento em aberto como caminhoneiro. Termine antes de passar a conta para a Empresa."), FaltaTerminar)


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: os dados bancários saem de vez. O estado dos pagamentos, as decisões e os comprovantes ficam:
	são a prova do outro lado."""
	caminhoneiros = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	for campo, donos in (("caminhoneiro", caminhoneiros), ("transportadora", contratacao._da_pessoa(emitentes))):
		if not donos:
			continue
		frappe.db.delete(CONTA, {campo: ["in", donos]})
		if pagamentos := frappe.db.get_values(DOCTYPE, {campo: ["in", donos]}, "name", pluck=True):
			frappe.db.set_value(CONTESTACAO, {"pagamento": ["in", pagamentos]}, "conta", None, update_modified=False)


# --- por dentro ---


def _dos_concluidos(campo, donos):
	"""As parcelas de cada Frete concluído deste lado. No externo não há a quem cobrar pelo app."""
	filtros = {campo: ["in", donos], "situacao": "Concluído", "carga": ["is", "set"]}
	return [_parcelas(frappe.get_doc(contratacao.DOCTYPE, f)) for f in donos and frappe.db.get_values(contratacao.DOCTYPE, filtros, "name", pluck=True)]


def _tem_convite(dele):
	"""O da Empresa de teste não conta: o robô manda outro assim que um vence, e a mudança nunca chegaria."""
	cargas_ = frappe.db.get_values(contratacao.DOCTYPE, {**dele, "situacao": "Convidado"}, "carga", pluck=True)
	return bool(cargas_ and frappe.db.exists(cargas.DOCTYPE, {"name": ["in", cargas_], "so_para": ["is", "not set"]}))


def _falta_no_cancelado_ou_externo(caminhoneiro):
	"""O que a exclusão de conta não olha: a contestação de um Frete cancelado e o externo concluído que ele não marcou."""
	dele = {"caminhoneiro": caminhoneiro}
	nao_recebidos = frappe.db.get_values(DOCTYPE, {**dele, "situacao": NAO_RECEBIDO}, "name", pluck=True)
	if nao_recebidos and frappe.db.exists(CONTESTACAO, {"pagamento": ["in", nao_recebidos], "situacao": ["in", (COM_A_EMPRESA, COM_A_EQUIPE)]}):
		return True
	externos = frappe.db.get_values(contratacao.DOCTYPE, {**dele, "situacao": "Concluído", "carga": ["is", "not set"]}, "name", pluck=True)
	return any(_falta_receber(p) for f in externos for p in _parcelas(frappe.get_doc(contratacao.DOCTYPE, f)))


def _antigo(eu):
	"""O cadastro de caminhoneiro de quem agora é lido como Empresa, ou None."""
	return (eu.empresa and papel_ativo.antigo(frappe.session.user)) or None


def _e_do_antigo(f, eu):
	return bool(f.caminhoneiro) and f.caminhoneiro == _antigo(eu)


def _do_cadastro_antigo(eu):
	"""Os Fretes do cadastro antigo com pagamento contestado: a dívida confirmada não impediu a mudança, e ele ainda recebe."""
	antigo = _antigo(eu)
	pagamentos = antigo and frappe.db.get_values(DOCTYPE, {"caminhoneiro": antigo}, ["name", "frete"])
	contestados = pagamentos and frappe.db.get_values(CONTESTACAO, {"pagamento": ["in", [p[0] for p in pagamentos]]}, "pagamento", pluck=True)
	fretes = {frete for nome, frete in pagamentos or () if nome in (contestados or ())}
	return [frappe.get_doc(contratacao.DOCTYPE, f) for f in sorted(fretes, reverse=True)]


def _falta_receber(p):
	if p.situacao == A_PAGAR:
		return bool(p.valor)
	return p.situacao == NAO_RECEBIDO and frappe.db.get_value(CONTESTACAO, p.name, "situacao") in (COM_A_EMPRESA, COM_A_EQUIPE)


def _quem():
	"""O papel ativo, só de quem lida com o dinheiro: o Motorista da Transportadora não vê valor nem conta (#112)."""
	eu = papel.ativo()
	if eu.papel not in ("Caminhoneiro", "Gestor", "Operador"):
		frappe.throw(_("Quem vê os pagamentos é quem contrata e quem recebe o Frete."), frappe.PermissionError)
	return eu


def e_estadia(parcela):
	"""A parcela é a Estadia de uma Parada (`estadia.parcela`)."""
	return parcela.startswith(estadia.PARCELA)


def _nome(frete, parcela):
	return f"{frete}-{parcela}"


def _nome_da_parcela(parcela):
	return _("a {0}").format(parcela) if e_estadia(parcela) else _("o {0}").format(parcela.lower())


def _contestacao(pagamento):
	return frappe.get_doc(CONTESTACAO, pagamento) if frappe.db.exists(CONTESTACAO, pagamento) else None


def _gravar_do_app(doc):
	doc.flags.do_app = True
	_gravar(doc)


def _parcelas(f):
	"""As parcelas deste Frete, com o valor e o vencimento de agora. A que já foi marcada fica como estava na hora."""
	campos = ["name", "parcela", "situacao", "valor", "vence_em", "informado_por", "marcado_em", "resultado"]
	linhas = {p.parcela: p for p in frappe.db.get_values(DOCTYPE, {"frete": f.name}, campos, as_dict=True, order_by="creation asc")}
	das_estadias = estadia.na_nota(f.name)
	do_frete = [*([ADIANTAMENTO] if flt(f.adiantamento) else []), FINAL, *das_estadias] if f.situacao in COM_PAGAMENTO else []
	if f.situacao == "Cancelado" and f.contratado_em and flt(f.adiantamento):  # quem já tinha recebido ainda marca (#108)
		do_frete = [ADIANTAMENTO]
	parcial = f.situacao == "Concluído" and interrupcao.parcial(f.name)
	final, adiantamento = _final(f, sum(das_estadias.values()), parcial), _adiantamento(f)
	if parcial and parcial.conta == "Feita":  # não se paga de adiantamento mais que o trecho feito (#109)
		adiantamento["valor"] = min(adiantamento["valor"], flt(parcial.valor_devido, 2))
	calcular = {ADIANTAMENTO: adiantamento, FINAL: final, **{p: {"valor": v, "vence_em": final["vence_em"]} for p, v in das_estadias.items()}}  # sem ela, a parcela é a do documento próprio (#106)
	saida, agora = [], now_datetime()
	for parcela in [*do_frete, *(x for x in linhas if x not in do_frete)]:
		p = linhas.get(parcela) or frappe._dict(parcela=parcela, situacao=A_PAGAR)
		if p.situacao == A_PAGAR and parcela in calcular:
			p.update(calcular[parcela])
		elif parcela == ADIANTAMENTO and p.situacao == NAO_RECEBIDO:
			p.valor = min(flt(p.valor), adiantamento["valor"])
		# No externo (#107) quem contratou não tem conta: não há a quem cobrar pelo app, e ele pode pagar a qualquer hora.
		p.pode_recebi = p.situacao != RECEBIDO and (parcela == ADIANTAMENTO or bool(p.vence_em) or not f.carga)
		p.pode_nao_recebi = bool(f.carga) and p.situacao == A_PAGAR and f.situacao != "Cancelado" and bool(p.vence_em) and agora > get_datetime(p.vence_em)
		if p.situacao == A_PAGAR and not p.valor:  # a conta do trecho ainda não saiu, ou o adiantamento já cobriu tudo
			p.pode_recebi = p.pode_nao_recebi = False
		saida.append(p)
	return saida


def _acerto(f, parcelas):
	"""O Frete cancelado (#108): o trecho feito mais a Estadia, menos o que já foi recebido. O app só mostra: sem multa e sem
	estorno. `devido` vem vazio enquanto não há a conta do trecho; a Estadia contestada fica fora da soma até a decisão.
	None sem nada a acertar."""
	if f.situacao == "Concluído" and (parcial := interrupcao.parcial(f.name)):
		return _acerto_da_parcial(f, parcelas, parcial)
	if f.situacao != "Cancelado":
		return None
	c = frappe.db.get_value("Cancelamento do Frete", {"frete": f.name, "situacao": ["!=", "Desfeito"]}, ["conta", "valor_devido", "valor_da_volta"], as_dict=True, order_by="creation desc")
	recebido = sum(flt(p.valor) for p in parcelas if p.situacao == RECEBIDO)
	estadias, do_documento = estadia.do_cancelado(f.name), {p.parcela: p.valor for p in parcelas}
	for e in estadias:
		e.valor = do_documento.get(e.parcela, e.valor)  # com documento próprio, o total dele (#106)
	if not recebido and not estadias and not (c and c.conta):
		return None
	acerto = {"trecho": flt(c and c.valor_devido), "volta": flt(c and c.valor_da_volta), "estadias": estadias, "recebido": recebido, "devido": None, "diferenca": None, "quem_paga": None}
	if c and c.conta and c.conta != "Feita":
		return {**acerto, "trecho": None}
	devido = flt(acerto["trecho"] + acerto["volta"] + sum(flt(e.valor) for e in estadias if e.situacao != estadia.CONTESTADA), 2)
	falta = flt(devido - recebido, 2)
	return {**acerto, "devido": devido, "diferenca": abs(falta), "quem_paga": ("Contratante" if falta > 0 else "Contratado") if falta else None}


def _acerto_da_parcial(f, parcelas, parcial):
	"""A Viagem que terminou no caminho (#109): o que se deve pelo trecho e pela espera sem documento, menos o que as parcelas já
	trazem. Sobra o adiantamento maior que o devido, ou o que mudou depois de tudo pago. None quando as parcelas bastam."""
	do_trecho = [p for p in parcelas if p.parcela in (ADIANTAMENTO, FINAL)]
	recebido = sum(flt(p.valor) for p in do_trecho if p.situacao == RECEBIDO)
	estadias = [e for e in estadia.do_cancelado(f.name) if e.situacao == estadia.A_ACERTAR]
	acerto = {"trecho": None, "volta": 0, "estadias": estadias, "recebido": recebido, "devido": None, "diferenca": None, "quem_paga": None}
	if parcial.conta != "Feita":
		return acerto
	devido = flt(flt(parcial.valor_devido) + sum(flt(e.valor) for e in estadias), 2)
	a_pagar = sum(flt(p.valor) for p in do_trecho if p.situacao != RECEBIDO)
	falta = flt(devido - recebido - a_pagar, 2)
	if not falta:
		return None
	return {**acerto, "trecho": flt(parcial.valor_devido, 2), "devido": devido, "a_pagar": a_pagar, "diferenca": abs(falta), "quem_paga": "Contratante" if falta > 0 else "Contratado"}


def _adiantamento(f):
	"""Vence quando o caminhão sai carregado da última coleta, pela hora em que o servidor soube."""
	viagem = frappe.db.get_value(contratacao.VIAGEM, {"frete": repassado.filho_de(f.name) or f.name})  # onde se registra (#114)
	paradas = frappe.db.get_values("Parada da Viagem", {"parent": viagem, "tipo": "Coleta"}, ["parada", "saiu_em"]) if viagem else []
	saiu = paradas and all(saiu_em for _parada, saiu_em in paradas)
	filtros = {"viagem": viagem, "tipo": "Saída", "parada": ["in", [parada for parada, _saiu in paradas]]}
	return {"valor": flt(f.adiantamento, 2), "vence_em": saiu and frappe.db.get_value("Registro da Parada", filtros, "recebido_em", order_by="recebido_em desc") or None}


def _final(f, das_estadias, parcial=None):
	"""O total da Nota, com IBS e CBS, menos o adiantamento e a Estadia da coleta, que é parcela à parte (#105); sem a Nota autorizada, o combinado. O prazo conta da conclusão
	pela hora do servidor e não passa de 30 dias úteis da emissão (Lei 13.703/2018, art. 7º, § 12)."""
	nota = _das_notas(f)
	vence = None
	if f.situacao == "Concluído" and f.concluido_em:
		vence = dias_uteis(getdate(f.concluido_em), cint(f.prazo_dias_uteis))
		if nota:
			vence = min(vence, dias_uteis(getdate(nota["emitida_em"]), cargas.PRAZO_MAXIMO))
	# Na Carga dividida (#117) o pedágio rateado entra no que a Empresa paga; na Nota ele já está no CT-e.
	nota = nota if nota and nota["completa"] else None  # com o complementar da diferença por sair, vale o combinado
	total = nota["total"] - das_estadias if nota else (flt(f.total) or flt(f.valor)) + flt(f.pedagio)
	if parcial:  # o que se deve é o trecho feito (#109); sem a conta, ainda não há valor
		total, nota = max(flt(parcial.valor_devido), flt(f.adiantamento)) if parcial.conta == "Feita" else flt(f.adiantamento), None
	return {"valor": flt(total - flt(f.adiantamento), 2), "da_nota": bool(nota), "vence_em": vence and _fim_do_dia(vence)}


def _das_notas(f):
	"""`por_referencia.total` das Notas da Viagem somadas (#115), com as da diferença do frete que subiu; None enquanto falta
	documento de alguma entrega."""
	v = frappe.db.get_value(contratacao.VIAGEM, {"frete": f.name}, ["name", "nota_referencia"], as_dict=True)
	refs = [r for r in divisao.referencias(v) if r] if v else []
	if not refs:
		return None
	# Contadas no banco: o Frete que vem da lista não traz a tabela, e o documento da primeira coleta passava por todos.
	linhas = frappe.db.count("Entrega da Carga", {"parent": f.name, "parenttype": "Frete", "parentfield": "divisao"})
	if linhas and sum(len(divisao.grupos(v, nota)) for nota in divisao.lidas(v)) < linhas:
		return None
	totais = [por_referencia.total(r, produtor.documento(f.contratante) if f.carga else None) for r in refs]
	if not all(totais):
		return None
	from rota.frete import complementar  # importa este módulo

	do_complemento = [por_referencia.total(r) for r in complementar.referencias_do_frete(f)]
	return {
		"total": flt(sum(t["total"] for t in (*totais, *(t for t in do_complemento if t))), 2), "emitida_em": min(t["emitida_em"] for t in totais),
		"completa": all(do_complemento),
	}  # fmt: skip


def _visao(f, eu):
	da_empresa = bool(eu.empresa) and f.contratante == eu.empresa
	parcelas, na_nota = _parcelas(f), estadia.na_nota(f.name)
	acerto = _acerto(f, parcelas)
	if da_empresa and f.situacao == "Cancelado":  # o adiantamento do Frete cancelado não é mais a pagar
		parcelas = [p for p in parcelas if p.situacao != A_PAGAR]
	for p in parcelas:
		p.update({
			"da_nota": p.get("da_nota"), "divida": p.situacao == NAO_RECEBIDO and p.resultado == DIVIDA,
			"na_nota": p.parcela in na_nota, "espera_sem_culpa": p.parcela == ADIANTAMENTO and p.situacao == NAO_RECEBIDO,
		})  # fmt: skip
		campos = ["situacao as contestacao", "responder_ate", "decidir_ate", "resposta", "comprovante"]
		p.update((p.name and frappe.db.get_value(CONTESTACAO, p.name, campos, as_dict=True)) or {})
		if p.get("comprovante"):  # a tela só precisa do nome para baixar por `comprovante`
			p.comprovante = p.comprovante.rsplit("/", 1)[-1]
		p.pop("name", None)
		p.pop("resultado", None)
	outro = contratacao.contratante_nome(f) if not da_empresa else contratado.nome(f)
	return {
		"frete": f.name, "carga": f.carga, "lado": "Contratante" if da_empresa else "Contratado", "outro_lado": outro, "situacao": f.situacao,
		"rota": _da_rota(f), "forma_de_pagamento": f.forma_de_pagamento, "prazo_dias_uteis": f.prazo_dias_uteis, "parcelas": parcelas, "estadia_na_nota": bool(na_nota), "piso_da_volta": f.piso_da_volta, "retem_inss": _retem_inss(f), "acerto": acerto, "avarias": interrupcao.acordos(f.name),
		"conta": _conta_para_a_empresa(f) if da_empresa and any(p.situacao != RECEBIDO for p in parcelas) else None,
	}  # fmt: skip


def _retem_inss(f):
	"""Quem paga é pessoa jurídica e quem leva é autônomo sem CNPJ: ela desconta INSS (Lei 10.666/2003, art. 4º) e SEST/SENAT
	(Lei 8.706/1993, art. 7º, II). O produtor rural pessoa física não desconta (Lei 10.666/2003, art. 4º, § 3º)."""
	quem_paga = f.contratante and frappe.db.get_value("Empresa", f.contratante, "cnpj")
	emitente = quem_paga and contratado.emitente(f)
	return bool(emitente and no_paa(emitente))


def _da_rota(f):
	return _rota(cargas.do_frete(cargas.chave(f)))


def _conta_para_a_empresa(f):
	"""A conta, só enquanto há o que pagar. `mudou_em` só quando mudou depois de fechado este Frete: é o sinal do golpe."""
	conta = conta_de(f)
	if conta and not (conta.mudou_em and f.contratado_em and get_datetime(conta.mudou_em) > get_datetime(f.contratado_em)):
		conta.mudou_em = None
	return conta


def _do_cadastro(eu):
	"""O que o Caminhoneiro já pôs na tela Documentos, para não digitar de novo."""
	return frappe.db.get_value("Caminhoneiro", eu.caminhoneiro, ["pix", "banco", "agencia"], as_dict=True) if eu.caminhoneiro else None


def _conferir_conta(c, parentesco, titular, pix, banco, agencia, conta):
	limpo = lambda texto, tamanho: " ".join(str(texto or "").split())[:tamanho] or None  # noqa: E731
	if parentesco not in PARENTESCOS:
		frappe.throw(_("A conta precisa ser sua, do cônjuge, do companheiro ou companheira, ou de parente até o segundo grau."))
	if parentesco == PROPRIA:
		dono = ("Empresa", c.transportadora, "razao_social") if c.transportadora else ("Caminhoneiro", c.caminhoneiro, "nome")
		titular = frappe.db.get_value(*dono)
	titular = limpo(titular, 140)
	if not titular:
		frappe.throw(_("Escreva o nome do titular da conta."))
	pix, banco, agencia, conta = limpo(pix, 140), limpo(banco, 20), limpo(agencia, 20), limpo(conta, 30)
	if not pix and not (banco and agencia and conta):
		frappe.throw(_("Informe a chave Pix, ou o banco, a agência e a conta."))
	if pix and not 2 <= len(pix) <= 60:  # os limites do MDF-e, para onde a chave vai
		frappe.throw(_("A chave Pix tem de 2 a 60 letras, números ou sinais. Confira."))
	if (banco or agencia or conta) and not (re.fullmatch(r"\d{3,5}", banco or "") and re.fullmatch(r"[\dA-Za-z-]{1,10}", agencia or "") and conta):
		frappe.throw(_("Banco é o número dele (por exemplo, 001). Informe também a agência e a conta."))
	return {"parentesco": parentesco, "titular": titular, "pix": pix, "banco": banco, "agencia": agencia, "conta": conta}


def _final_da_conta(conta):
	"""O bastante para comparar com um comprovante, sem guardar a conta inteira. A chave Pix pode ser um CPF."""
	partes = []
	if conta["pix"]:
		partes.append(_("Pix com final {0}").format(conta["pix"][-3:]))
	if conta["conta"]:
		partes.append(_("banco {0}, conta com final {1}").format(conta["banco"], conta["conta"][-3:]))
	return "; ".join(partes)


def _avisar_a_troca(c, mudou):
	"""Um aviso para cada Empresa que ainda tem o que pagar a ele."""
	fretes = frappe.db.get_values("Frete", {**contratacao._filtro(c), "situacao": ["in", COM_PAGAMENTO]}, "*", as_dict=True)
	avisadas = set()
	for f in fretes:
		if f.contratante not in avisadas and any(p.situacao != RECEBIDO for p in _parcelas(f)):
			avisadas.add(f.contratante)
			_avisar(_da_empresa(f), "conta", f"conta-de-quem-recebe:{f.name}:{mudou}", _("A conta de quem recebe mudou"), _(
				"Quem recebe o Frete de {0} mudou a conta dele no app. Antes de pagar, confirme com ele por telefone, no número que "
				"você já tinha. A conta nova está na tela Pagamentos do Frete."
			).format(_da_rota(f)), tela="frete/pagamentos")  # fmt: skip


def _da_empresa(f):
	return contratado.pessoas_da_empresa(f.contratante, f.carga and frappe.db.get_value(cargas.DOCTYPE, f.carga, "publicado_por"))


def _pdf_ou_imagem(arquivo):
	"""(bytes, extensão), pelo conteúdo e não pelo nome."""
	try:
		conteudo = base64.b64decode((arquivo or "").split(",")[-1], validate=True)
	except ValueError:  # o erro do base64 é ValueError
		conteudo = b""
	if len(conteudo) > ARQUIVO_MAXIMO:
		frappe.throw(_("O arquivo passa de 10 MB."))
	if conteudo.startswith(b"%PDF-"):
		try:
			PdfReader(io.BytesIO(conteudo))
		except Exception:  # o pypdf levanta vários tipos para PDF quebrado
			frappe.throw(_("Não conseguimos abrir este PDF. Envie o arquivo de novo."))
		return conteudo, "pdf"
	try:
		formato = Image.open(io.BytesIO(conteudo), formats=("PNG", "JPEG")).format
	except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
		frappe.throw(_("Envie o comprovante em PDF, JPG ou PNG."))
	return conteudo, {"PNG": "png", "JPEG": "jpg"}[formato]


def _ate(uteis):
	return _fim_do_dia(dias_uteis(getdate(), uteis))


def _fim_do_dia(dia):
	return get_datetime(f"{dia} 23:59:59")
