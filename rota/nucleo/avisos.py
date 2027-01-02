"""Central de avisos (#121): cada pessoa vê os avisos num lugar só e escolhe por onde recebe cada tipo.

Quem avisa chama `avisar` na mesma transação do fato, ou logo depois de gravar. O Aviso é uma linha do banco, então só
existe se o fato foi gravado, e sai pelos canais num job, depois do commit: a falha de um canal não desfaz nada. O nome
da linha é o resumo da pessoa com a `ocasiao`, e o banco recusa a segunda: a mesma ocasião não chega duas vezes. Cada
Aviso sai uma vez só; o que parou no meio vira Falhou, nunca um segundo envio.

`fora` é o texto do celular, do e-mail e do WhatsApp quando o do app tem dado pessoal: nome, CPF, contato, placa,
endereço, de qual Entidade a pessoa é, agenda ou texto livre que alguém escreveu. O assunto vai para fora, e nunca leva
nada disso.

`tela` é a que o botão do e-mail abre, e com ela o e-mail sai pelo modelo do tipo (MODELO). O do Emissor, que tem modelo
próprio, passa `modelo` e `dados`.

A notificação do celular é só do app do Frete: é o único que registra o endereço do celular (`registrar_celular`).
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, now_datetime

from rota.nucleo import alertas, app_nativo, celular, correio, jobs, modelos_de_email, papel_ativo, whatsapp
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada

DOCTYPE, CELULAR = "Aviso", "Celular do Aviso"
# tipo: como aparece na tela. Tipo novo entra aqui.
TIPOS = {
	"convite": "Convites para levar Carga",
	"candidatura": "Candidaturas e Cargas aceitas",
	"frete": "Mudanças no Frete: caminhão, valor e piso",
	"documento": "CIOT, Vale-Pedágio e Nota a preparar",
	"viagem": "Chegadas, saídas e atraso",
	"entrega": "Entrega e recebimento da carga",
	"entidade": "Entidade: pedidos e benefícios",
	"pagamento": "Pagamento do Frete e Estadia",
	"plano": "Plano e patrocínio",
	"vencimento": "Certificado ou CNH vencendo",
	"cancelamento": "Cancelamento, troca de motorista e caminhão esperando para carregar",
	"ocorrencia": "Ocorrência na Viagem",
	"nota_rejeitada": "Nota rejeitada",
	"plataforma": "Decisões da plataforma: bloqueio, recurso, denúncia, pagamento, Estadia e revisão",
	"conta": "Mudança na conta para receber",
}
# Os três primeiros são da spec #91. As decisões da plataforma têm prazo de recurso, e a denúncia tem resposta por lei
# (Decreto 8.771/2016, art. 16-E). A mudança de conta é o aviso que denuncia o golpe.
FIXOS = ("cancelamento", "ocorrencia", "nota_rejeitada", "plataforma", "conta")
# O modelo do e-mail de cada tipo. Os do Emissor passam o deles em `modelo`.
MODELO = {
	"convite": modelos_de_email.TAREFA,
	"candidatura": modelos_de_email.TAREFA,
	"frete": modelos_de_email.ANDAMENTO,
	"documento": modelos_de_email.TAREFA,
	"viagem": modelos_de_email.ANDAMENTO,
	"entrega": modelos_de_email.TAREFA,
	"entidade": modelos_de_email.TAREFA,
	"pagamento": modelos_de_email.DINHEIRO,
	"plano": modelos_de_email.DINHEIRO,
	"vencimento": modelos_de_email.TAREFA,
	"cancelamento": modelos_de_email.TAREFA,
	"ocorrencia": modelos_de_email.ANDAMENTO,
	"nota_rejeitada": modelos_de_email.TAREFA,
	"plataforma": modelos_de_email.DECISAO,
	"conta": modelos_de_email.SEGURANCA,
}
# As telas do app (front/src/app) que o botão do e-mail abre, e o que ele diz. Tela nova entra aqui.
TELAS = {
	"chamados": "Abrir um chamado",
	"entidade": "Abrir a Entidade",
	"entrar": "Entrar no app",
	"plano": "Abrir o Plano",
	"frete": "Abrir o Frete",
	"frete/avisos": "Ler no app, em Avisos",
	"frete/cancelar": "Ver o cancelamento",
	"frete/carga": "Abrir a Carga",
	"frete/contratos": "Abrir Contratos por período",
	"frete/entrega": "Abrir Entregas para receber",
	"frete/fretes": "Abrir Meus Fretes",
	"frete/minhas": "Abrir Minhas Cargas",
	"frete/motorista": "Abrir a tela Motorista",
	"frete/mural": "Abrir o Mural de Cargas",
	"frete/ocorrencia": "Abrir a Ocorrência",
	"frete/pagamentos": "Abrir Pagamentos",
	"frete/patrocinio": "Abrir a tela Patrocínio",
	"frete/publicar": "Publicar uma Carga",
	"frete/reputacao": "Abrir a Reputação",
	"frete/viagem": "Abrir a Viagem",
}
CANAIS = ("app", "celular", "email", "whatsapp")
PADRAO = ("app", "celular", "email")  # o WhatsApp é cobrado por mensagem e só vai para quem pede
A_ENVIAR, ENVIANDO, ENVIADO, FALHOU, NADA = "A enviar", "Enviando", "Enviado", "Falhou", "Nada a enviar"
ALERTA = "Envio de avisos"
POR_PAGINA = 50
DIAS = 90  # a guarda do Aviso e do celular que não abre mais o app


# --- para quem avisa ---


def avisar(pessoas, tipo, ocasiao, assunto, texto, fora=None, modelo=None, dados=None, email=None, tela=None):
	"""`pessoas`: nomes de Pessoa; vazio e repetido não contam. `ocasiao`: o que aconteceu, com o nome do registro
	("convite:FRETE-1"); de novo, para a mesma pessoa, não chega. Quem está dos dois lados (#122) tem um aviso em cada
	papel, e só o primeiro sai do app. `tela`: a que o botão do e-mail abre, uma de TELAS, com os parâmetros dela
	("frete/viagem?f=FRETE-1"); com ela, `modelo` só vai se o do tipo não serve. Sem ela, `modelo` e `dados`: o e-mail sai
	por esse Email Template (rota.nucleo.correio), que também não leva o que `fora` não leva. `email`: outro endereço que
	a pessoa deu para este aviso."""
	TIPOS[tipo]  # tipo errado é erro de quem chama, não falha de envio
	if tela:
		modelo, dados = modelo or MODELO[tipo], do_botao(tela, fixo=tipo in FIXOS, marca="nota" if tipo == "plano" else "frete")
	avisadas = set()
	for pessoa, papel in dict.fromkeys((p, getattr(p, "papel", None)) for p in pessoas if p):
		dono = frappe.db.get_value("Pessoa", pessoa, ["name", "situacao", "email", "avisos"], as_dict=True)
		if not dono or dono.situacao == "Excluída":
			continue
		escolhidos = _escolhidos(dono.avisos, tipo)
		tem = {
			"celular": lambda: frappe.db.exists(CELULAR, {"pessoa": pessoa}), "email": lambda: dono.email,
			"whatsapp": lambda: whatsapp.celular_aceito(pessoa),
		}  # fmt: skip
		canais = [c for c in escolhidos if c in tem and pessoa not in avisadas and tem[c]()]
		avisadas.add(pessoa)
		if papel and frappe.db.exists(DOCTYPE, _nome(pessoa, ocasiao)):  # já avisada antes de a chave ligar
			continue
		_guardar(pessoa, f"{ocasiao}|{papel}" if papel else ocasiao, canais, papel=papel, tipo=tipo, assunto=assunto, texto=texto, texto_fora=fora, pessoa=pessoa, no_app=int("app" in escolhidos), modelo=modelo, dados=dados and json.dumps(dados), email=email)


def avisar_por_email(email, ocasiao, assunto, texto, tela):
	"""Quem ainda não tem conta (o link do Recebedor, o convite de admin). O texto e o link somem da central depois do envio."""
	dados = json.dumps(do_botao(tela, convidado=True))
	_guardar(email, ocasiao, ["email"], assunto=assunto, texto=texto, email=email, modelo=modelos_de_email.TAREFA, dados=dados)


def do_botao(tela, marca="frete", **dados):
	"""O plano é do Nota Fácil Caminhoneiro, também quando outro paga; o resto destes avisos é do Fechou Frete."""
	return {"tela": tela, "botao": TELAS[tela.partition("?")[0]], "marca": marca, **dados}


def _nome(quem, ocasiao):
	return hashlib.sha256(f"{quem}|{ocasiao}".encode()).hexdigest()[:40]


def _guardar(quem, ocasiao, canais, **campos):
	nome = _nome(quem, ocasiao)
	frappe.db.savepoint("aviso")
	try:
		frappe.get_doc(
			{"doctype": DOCTYPE, "canais": " ".join(canais), "situacao": A_ENVIAR if canais else NADA, **campos}
		).insert(ignore_permissions=True, ignore_if_duplicate=True, set_name=nome)
		_mandar(nome)
	except frappe.QueryDeadlockError:  # o banco já desfez a transação inteira: quem chama repete
		raise
	except Exception:
		frappe.db.rollback(save_point="aviso")
		_anotar_a_falha(campos["assunto"])


def _mandar(nome):
	if frappe.in_test:  # sem worker no teste
		enviar(nome)
	else:
		frappe.enqueue(enviar, queue="short", aviso=nome, enqueue_after_commit=True)


# --- o envio ---


def enviar(aviso):
	"""Job. Marca a linha e grava antes de sair: outra execução, junta ou depois, não acha o que enviar."""
	_gravar()  # começa outra transação: o MariaDB recusa travar o que mudou depois da primeira leitura
	a = frappe.db.get_value(
		DOCTYPE, {"name": aviso, "situacao": A_ENVIAR}, ["name", "pessoa", "email", "assunto", "texto", "texto_fora", "canais", "modelo", "dados"],
		as_dict=True, for_update=True, skip_locked=True,
	)  # fmt: skip
	if not a:
		return
	frappe.db.set_value(DOCTYPE, a.name, "situacao", ENVIANDO)
	_gravar()
	falhas = []
	for canal in a.canais.split():
		try:
			ENVIO[canal](a, a.texto_fora or a.texto)
		except Exception:
			_anotar_a_falha(a.assunto)
			falhas.append(canal)
	fim = {"situacao": FALHOU if falhas else ENVIADO, "falhas": " ".join(falhas)}
	if not a.pessoa:
		fim.update(email=None, texto=None, dados=None)
	frappe.db.set_value(DOCTYPE, a.name, fim)
	_gravar()


def _gravar():
	if not frappe.in_test:  # no teste o envio roda dentro da transação de quem avisa
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o que já saiu não pode sair de novo


def _por_celular(a, texto):
	falhou = None
	for c in _celulares(a.pessoa):
		try:
			if not celular.enviar(c.token, c.sistema, a.assunto, texto):
				frappe.db.delete(CELULAR, {"name": c.name})
		except Exception as erro:  # um celular com problema não cala os outros
			falhou = erro
	if falhou:
		raise falhou


def _por_email(a, texto):
	if email := a.email or frappe.db.get_value("Pessoa", a.pessoa, "email"):
		if a.modelo:
			correio.enviar(email, a.modelo, {"assunto": a.assunto, "texto": texto, **json.loads(a.dados or "{}")})
		else:
			correio.enviar(email, modelos_de_email.AVISO, {"assunto": a.assunto, "texto": texto})


def _por_whatsapp(a, texto):
	if numero := whatsapp.celular_aceito(a.pessoa):
		whatsapp.enviar(numero, " ".join(texto.split()))  # vai numa variável do modelo aprovado: uma linha só


ENVIO = {"celular": _por_celular, "email": _por_email, "whatsapp": _por_whatsapp}


def _anotar_a_falha(assunto):
	frappe.clear_last_message()
	frappe.log_error(f"Aviso não enviado: {assunto}")


def conferir():
	"""Job a cada 5 minutos: manda o que a fila perdeu, dá por falho o que parou no meio e avisa a plataforma."""
	agora = now_datetime()
	jobs.um_a_um("Aviso não enviado", frappe.get_all(DOCTYPE, {"situacao": A_ENVIAR, "creation": ["<", add_to_date(agora, minutes=-5)]}, pluck="name"), enviar)
	parados = {"situacao": ENVIANDO, "modified": ["<", add_to_date(agora, minutes=-30)]}
	for a in frappe.get_all(DOCTYPE, parados, ["name", "canais"]):
		frappe.db.set_value(DOCTYPE, a.name, {"situacao": FALHOU, "falhas": a.canais})
	falhas = frappe.db.count(DOCTYPE, {"situacao": FALHOU, "modified": [">", add_to_date(agora, hours=-1)]})
	try:
		if falhas:
			alertas.abrir(ALERTA, _("{0} aviso(s) não saíram na última hora. Veja quais em Avisos, no Desk, com a situação Falhou.").format(falhas))
		else:
			alertas.fechar(ALERTA)
	except Exception:  # o e-mail do Alerta também não saiu: o Alerta fica aberto no Desk
		_anotar_a_falha(ALERTA)


# --- o celular ---


@frappe.whitelist(methods=["POST"])
def registrar_celular(token: str, sistema: str):
	"""O app do Frete diz em que endereço este celular recebe notificação. Vale para quem está logado agora e enquanto
	esta sessão durar; quem estava antes no mesmo celular deixa de receber nele."""
	pessoa = exigir_logada().name
	if app_nativo.app() != app_nativo.FRETE:
		frappe.throw(_("A notificação do celular é do app do Frete."), frappe.PermissionError)
	if sistema not in ("android", "ios") or not 0 < len(token) <= 4096:
		frappe.throw(_("Endereço de notificação inválido."))
	nome, sessao = hashlib.sha256(token.encode()).hexdigest()[:40], app_nativo.sessao()
	frappe.db.delete(CELULAR, {"sessao": sessao, "name": ["!=", nome]})  # o sistema trocou o endereço
	campos = {"pessoa": pessoa, "sistema": sistema, "token": token, "sessao": sessao}
	if frappe.db.exists(CELULAR, nome):
		frappe.db.set_value(CELULAR, nome, campos)
	else:
		frappe.get_doc({"doctype": CELULAR, **campos}).insert(ignore_permissions=True, ignore_if_duplicate=True, set_name=nome)
	return {"registrado": True}


def _celulares(pessoa):
	"""Só os de sessão aberta: sair, bloquear e trocar de aparelho encerram a sessão, e o endereço vai junto."""
	return [c for c in frappe.get_all(CELULAR, {"pessoa": pessoa}, ["name", "token", "sistema", "sessao"]) if app_nativo.aberta(c.sessao)]


def renovou(doc, _evento=None):
	"""doc_events do OAuth Bearer Token: a sessão renovada continua a mesma para o celular."""
	for antiga in app_nativo.renovadas():
		if antiga:
			frappe.db.set_value(CELULAR, {"sessao": antiga}, "sessao", doc.name)


# --- a tela Avisos ---


@frappe.whitelist(methods=["GET"])
def meus(inicio: int = 0):
	"""Os avisos de quem está logado, do mais novo ao mais velho, e quantos faltam ler."""
	filtros = _os_meus()
	linhas = frappe.get_all(
		DOCTYPE, filtros, ["name", "assunto", "texto", "creation as quando", "lido_em"], order_by="creation desc, name",
		limit_start=cint(inicio), limit=POR_PAGINA + 1,
	)  # fmt: skip
	avisos = [{"name": a.name, "assunto": a.assunto, "texto": a.texto, "quando": str(a.quando), "lido": bool(a.lido_em)} for a in linhas[:POR_PAGINA]]
	return {"avisos": avisos, "tem_mais": len(linhas) > POR_PAGINA, "nao_lidos": nao_lidos(filtros["pessoa"])}


def nao_lidos(pessoa):
	return frappe.db.count(DOCTYPE, {"pessoa": pessoa, "no_app": 1, "lido_em": ["is", "not set"], **_do_papel(pessoa)})


def _do_papel(pessoa):
	"""Com vários papéis (#122): os avisos do papel ativo e os da conta."""
	eu = papel_ativo.atual(pessoa)
	return {"papel": ["in", ("", None, eu.chave)]} if eu else {}


@frappe.whitelist(methods=["POST"])
def lidos(ate: str):
	"""Lidos até `ate`, a hora do mais novo que a tela mostrou: o que chegou depois continua por ler."""
	frappe.db.set_value(
		DOCTYPE, {**_os_meus(), "lido_em": ["is", "not set"], "creation": ["<=", ate]}, "lido_em", now_datetime(), update_modified=False
	)
	return {"nao_lidos": nao_lidos(exigir_logada().name)}


@frappe.whitelist(methods=["GET"])
def preferencias():
	pessoa = exigir_logada("avisos")
	return {
		"tipos": [
			{"tipo": t, "rotulo": _(rotulo), "fixo": t in FIXOS, "canais": _escolhidos(pessoa.avisos, t)} for t, rotulo in TIPOS.items()
		],
		"whatsapp": bool(whatsapp.celular_aceito(pessoa.name)),
	}  # fmt: skip


@frappe.whitelist(methods=["POST"])
def escolher(tipo: str, canal: str, ligado: bool):
	"""Liga ou desliga um canal de um tipo de aviso, para quem está logado."""
	if tipo not in TIPOS or canal not in CANAIS:
		frappe.throw(_("Aviso inválido."))
	if tipo in FIXOS and canal in PADRAO:
		frappe.throw(_("Este aviso não se desliga."))
	pessoa = exigir_logada().name
	guardados = frappe.db.get_value("Pessoa", pessoa, "avisos", for_update=True)
	escolhidos = [c for c in CANAIS if (ligado if c == canal else c in _escolhidos(guardados, tipo))]
	frappe.db.set_value("Pessoa", pessoa, "avisos", frappe.as_json({**(frappe.parse_json(guardados) or {}), tipo: escolhidos}))
	return preferencias()


def _escolhidos(guardados, tipo):
	escolhidos = (frappe.parse_json(guardados) or {}).get(tipo, PADRAO)
	return [c for c in CANAIS if c in escolhidos or (tipo in FIXOS and c in PADRAO)]


def _os_meus():
	pessoa = exigir_logada().name
	return {"pessoa": pessoa, "no_app": 1, **_do_papel(pessoa)}


# --- guarda e exclusão ---


def limpar():
	"""Job diário: o Aviso e o celular sem uso há 90 dias, e o celular cuja sessão acabou."""
	limite = add_days(now_datetime(), -DIAS)
	frappe.db.delete(DOCTYPE, {"creation": ["<", limite]})
	for c in frappe.get_all(CELULAR, fields=["name", "sessao", "modified"]):
		if c.modified < limite or not app_nativo.aberta(c.sessao):
			frappe.db.delete(CELULAR, {"name": c.name})


def ao_excluir_conta(pessoa):
	"""Os avisos e os celulares da pessoa. As escolhas estão na Pessoa e saem com ela."""
	tokens = frappe.get_all(CELULAR, {"pessoa": pessoa}, pluck="token")
	if tokens:
		frappe.db.delete("Notificacao Simulada", {"token": ["in", tokens]})
	frappe.db.delete(CELULAR, {"pessoa": pessoa})
	frappe.db.delete(DOCTYPE, {"pessoa": pessoa})
