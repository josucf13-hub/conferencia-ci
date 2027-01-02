"""O Recebedor (#102): quem confirma, pelo destinatário da NF-e, que a carga chegou. Não vê valor nem dados de quem leva.

O e-mail dele só sai do XML da NF-e, que a Empresa contratante envia: ninguém digita, e do XML ficam a chave, o
destinatário e o e-mail. Sem o XML, ou sem e-mail nele, não há convite e a entrega se prova com o canhoto.

O link é um convite: guardamos só o SHA-256 do código, serve a uma pessoa, vence, e o reenvio derruba o anterior. O
primeiro do CNPJ aprova os próximos; se o CNPJ é uma Empresa do app, quem aprova é o Gestor dela. Quem leva a carga nunca
é Recebedor dela, conferido no cadastro e de novo na confirmação.

O XML não prova quem assinou. Por isso o cadastro que nasce do link vale só para as entregas da Empresa que mandou o XML
(`contratante`), e o primeiro é o primeiro dela: um XML forjado não abre as entregas de outra. O que o Gestor do
destinatário aprova vale para todas, e fica sem `contratante`.

Confirmar só grava o comprovante (um Registro da Parada, como o canhoto). Quem conclui o Frete é o Liberado, em
`viagem.registrar`.
"""

import base64
import binascii
import hashlib
import secrets

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, get_datetime, get_url, now_datetime, validate_email_address
from lxml import etree

from rota.emissor.assinatura import c14n
from rota.emissor.autorizadores import PARSER_SEGURO
from rota.emissor.dfe import chave_valida
from rota.frete import carga as cargas, carga_recusada, contratado, divisao, nota as notas, papel, repassado
from rota.frete.contratacao import _avisar, _gravar, _travado, _travar
from rota.frete.doctype.viagem.viagem import ENCERRADAS
from rota.nucleo import auditoria, avisos, jobs, papel_ativo
from rota.nucleo.documentos import documento_valido
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada

DOCTYPE = "Recebedor"
CONVITE = "Convite do Recebedor"
REGISTRO = "Registro da Parada"
NFE = "{http://www.portalfiscal.inf.br/nfe}"
DS = "{http://www.w3.org/2000/09/xmldsig#}"
AUTORIZADA = ("100", "150")  # cStat do protocolo: autorizada, e autorizada fora do prazo
MAX_XML = 2 * 1024 * 1024
HORAS_DO_LINK = 72
MINUTOS_ENTRE_LINKS = 10
MAX_LINKS = 5  # por entrega, contando o primeiro
MAX_RESSALVA = 500
TEXTO_DO_LINK = (
	"Uma carga de {0} está a caminho de vocês. Este e-mail está na nota fiscal como o do destinatário.\n"
	"Quem recebe a carga abre este link, entra com o CPF e confirma a entrega: {1}\n"
	"O link serve para uma pessoa e vale por {2} horas. Se você não espera esta carga, ignore este e-mail."
)
LINK_INVALIDO = "Este link não vale mais. Peça outro a quem está com a carga."
QUEM_LEVA = "Quem leva a carga não confirma a entrega dela. Peça a alguém do destinatário."
SO_O_RECEBEDOR = "Só quem recebe por este destinatário faz isto."


# --- a Empresa que contratou, e quem leva ---


@frappe.whitelist(methods=["POST"])
def enviar_nfe(viagem: str, parada: str, arquivo: str):
	"""A Empresa manda o XML da NF-e da entrega. Com o caminhão já a caminho, o link sai na hora."""
	eu = papel.ativo()
	v = papel.achar("Viagem", viagem)
	if not v or not eu.empresa or v.contratante != eu.empresa:
		frappe.throw(_("Só a Empresa que contratou envia o XML da NF-e."), frappe.PermissionError)
	if repassado.pai_de(v.frete):  # a Transportadora que repassou também leva (#114): trocaria quem confirma a entrega dela
		frappe.throw(_("Neste Frete, quem envia o XML da NF-e é o Embarcador."), frappe.PermissionError)
	nfe = _ler_nfe(arquivo)
	if not _da_nota(v, parada, nfe.nfe_chave):
		frappe.throw(_("Esta NF-e não é a deste Frete: a chave dela não está na Nota."))
	if _e_o_contratado(frappe.get_doc("Frete", v.frete), nfe.documento):
		frappe.throw(_("O destinatário desta NF-e é quem leva a carga, e ele não confirma a própria entrega. Use o canhoto."))
	v, parada = repassado.execucao(v, parada)  # quem confirma, confirma a Viagem de quem leva (#114)
	if _e_o_contratado(frappe.get_doc("Frete", v.frete), nfe.documento):
		frappe.throw(_("O destinatário desta NF-e é quem leva a carga, e ele não confirma a própria entrega. Use o canhoto."))
	_travado(_guardar_nfe, v.name, v.carga, parada, nfe, eu.empresa)
	avisar(v)
	return resumo(v, parada, True)


def _guardar_nfe(viagem, carga, parada, nfe, empresa):
	_travar(carga)
	v = frappe.get_doc("Viagem", viagem)
	_entrega_aberta(v, parada)
	nome = frappe.db.get_value(CONVITE, {"viagem": viagem, "parada": parada})
	doc = frappe.get_doc(CONVITE, nome) if nome else frappe.get_doc({"doctype": CONVITE, "viagem": viagem, "parada": parada})
	if (doc.documento, doc.email) != (nfe.documento, nfe.email):
		# Outro destinatário: o link que já saiu não vale para ele. A conta de envios continua.
		doc.update({"codigo": None, "vence_em": None, "usado_por": None, "enviado_em": None, "contratante": empresa})
	doc.update(nfe)
	_gravar(doc)
	auditoria.registrar("NF-e da entrega enviada", {"parada": parada, "tem_email": bool(nfe.email)}, documento=v)


@frappe.whitelist(methods=["POST"])
def reenviar(viagem: str, parada: str):
	"""Outro link para o mesmo e-mail do XML, pedido por qualquer um dos lados. O anterior deixa de valer."""
	papel.ativo()
	v = papel.abrir("Viagem", viagem)
	v, parada = repassado.execucao(v, parada)
	convite = frappe.db.get_value(CONVITE, {"viagem": v.name, "parada": parada}, ["name", "email"], as_dict=True)
	if not convite or not convite.email:
		frappe.throw(_("Não temos o e-mail do destinatário no XML da NF-e. Comprove a entrega com a foto do canhoto."))
	if not _a_caminho(v):
		frappe.throw(_("O link sai quando o caminhão sair para a entrega."))
	_mandar_link(v, convite.name)
	return {"enviado_em": str(now_datetime())}


def avisar(v, chegou=None):
	"""Quem recebe fica sabendo que a carga vem, ou que chegou na Parada `chegou`. O erro daqui não desfaz a Viagem."""
	if not _a_caminho(v):
		return

	def um(nome):
		c = frappe.db.get_value(CONVITE, nome, ["name", "parada", "documento", "contratante", "email", "enviado_em", "vence_em"], as_dict=True)
		if c.parada == chegou:
			_avisar_que_chegou(v, c)
		vencido = c.vence_em and c.vence_em < now_datetime()
		if c.email and (not c.enviado_em or (c.parada == chegou and vencido)):
			_mandar_link(v, c.name)

	jobs.um_a_um("Recebedor não avisado", frappe.db.get_values(CONVITE, {"viagem": v.name}, "name", pluck=True), um)


def _avisar_que_chegou(v, c):
	f = frappe.get_doc("Frete", v.frete)
	pessoas = {r.pessoa for r in _ativos(c)}
	recebem = [p.name for p in (frappe.db.get_value("Pessoa", p, ["name", "cpf"], as_dict=True) for p in pessoas) if not _leva(f, p, c.documento)]
	_avisar(recebem, "entrega", f"chegou:{c.name}", _("A carga chegou, confirme a entrega"), _("O caminhão da carga de {0} chegou para a entrega. Confira a carga e confirme no app: {1}").format(
		divisao.rota_da_entrega(frappe.get_doc(cargas.DOCTYPE, v.carga), c.parada), get_url("/emissor/frete/entrega")
	), tela="frete/entrega")  # fmt: skip


def _mandar_link(v, convite):
	codigo, email = _travado(_novo_link, v.name, v.carga, convite)
	rota = divisao.rota_da_entrega(frappe.get_doc(cargas.DOCTYPE, v.carga), frappe.db.get_value(CONVITE, convite, "parada"))
	texto = _(TEXTO_DO_LINK).format(rota, get_url(f"/emissor/frete/entrega?c={codigo}"), HORAS_DO_LINK)
	_travado(avisos.avisar_por_email, email, f"link:{convite}:{_hash(codigo)}", _("Confirme o recebimento da carga"), texto, f"frete/entrega?c={codigo}")


def _novo_link(viagem, carga, convite):
	_travar(carga)
	c, agora = frappe.get_doc(CONVITE, convite), now_datetime()
	v = frappe.get_doc("Viagem", viagem)
	_entrega_aberta(v, c.parada)
	if not _da_nota(v, c.parada, c.nfe_chave):
		frappe.throw(_("A NF-e enviada não é a deste Frete: a chave dela não está na Nota."))
	if cint(c.envios) >= MAX_LINKS:
		frappe.throw(_("O link já foi enviado {0} vezes. Comprove a entrega com a foto do canhoto.").format(MAX_LINKS))
	if c.enviado_em and get_datetime(c.enviado_em) > add_to_date(agora, minutes=-MINUTOS_ENTRE_LINKS):
		frappe.throw(_("O link acabou de sair. Espere {0} minutos para enviar outro.").format(MINUTOS_ENTRE_LINKS))
	codigo = secrets.token_urlsafe(24)
	c.update({
		"codigo": _hash(codigo), "envios": cint(c.envios) + 1, "enviado_em": agora, "vence_em": add_to_date(agora, hours=HORAS_DO_LINK), "usado_por": None,
	})  # fmt: skip
	_gravar(c)
	auditoria.registrar("Link do Recebedor enviado", {"parada": c.parada, "envio": c.envios}, documento=v)
	return codigo, c.email


def resumo(v, parada, contratante):
	"""O convite na tela da Viagem, para os dois lados. O e-mail, que é de outra empresa, só para quem mandou o XML."""
	c = frappe.db.get_value(CONVITE, {"viagem": v.name, "parada": parada}, ["razao_social", "email", "enviado_em", "envios", "usado_por"], as_dict=True)
	if not c:
		return None
	visto = {
		"razao_social": c.razao_social, "tem_email": bool(c.email), "enviado_em": c.enviado_em, "usado": bool(c.usado_por),
		"pode_reenviar": bool(c.email and _a_caminho(v) and cint(c.envios) < MAX_LINKS),
	}  # fmt: skip
	mandou = contratante and not repassado.pai_de(v.frete)  # no repasse (#114) o XML é do Embarcador, e a Transportadora contrata
	return {**visto, "email": c.email} if mandou else visto


# --- quem recebe ---


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method  # sem login só devolve entrar; o link tem 24 bytes aleatórios
@rate_limit(limit=30, seconds=600)
def abrir(codigo: str, nome: str | None = None):
	"""O link do e-mail, depois do login. Na primeira vez pede o nome, que fica no comprovante."""
	if frappe.session.user == "Guest":
		return {"entrar": True}
	eu = _eu()
	c = frappe.db.get_value(CONVITE, {"codigo": _hash(codigo or "")}, ["name", "viagem", "documento", "contratante", "razao_social", "usado_por", "vence_em"], as_dict=True)
	if c and c.usado_por == eu.name:
		return minhas()
	if not _vale(c):
		frappe.throw(_(LINK_INVALIDO))
	_exigir_que_nao_leva(frappe.get_doc("Frete", frappe.db.get_value("Viagem", c.viagem, "frete")), eu, c.documento)
	if _ativo(eu, c):
		return minhas()  # já recebe por este destinatário: o link continua servindo a um colega
	nome = " ".join((nome or "").split())
	if len(nome) < 3:
		return {"precisa_nome": True, "destinatario": c.razao_social}
	doc = _travado(_cadastrar, c.name, c.documento, eu.name, nome[:140])
	if doc.situacao == "Pendente":
		endereco = get_url("/emissor/frete/entrega")
		_avisar(
			_quem_aprova(doc), "entrega", f"aprovar:{doc.name}:{doc.modified}", _("Aprove quem recebe"),
			_("{0} pediu para confirmar entregas de {1}. Se é da sua equipe, aprove no app: {2}").format(doc.nome, doc.razao_social, endereco),
			_("Uma pessoa pediu para confirmar as entregas que você aprova. Se é da sua equipe, aprove no app: {0}").format(endereco), tela="frete/entrega",
		)  # fmt: skip
	return minhas()


def _cadastrar(convite, documento, pessoa, nome):
	# Trava os convites do destinatário: dois links dele abertos juntos não fazem dois "primeiros".
	frappe.db.sql("select name from `tabConvite do Recebedor` where documento = %s order by name for update", documento)
	c = frappe.get_doc(CONVITE, convite)
	if not _vale(c):
		frappe.throw(_(LINK_INVALIDO))
	c.usado_por = pessoa
	_gravar(c)
	empresa = _empresa(documento)
	if empresa:
		ativo = bool(frappe.db.exists("Membro da Empresa", {"empresa": empresa, "pessoa": pessoa, "situacao": "Ativo", "papel": "Gestor"}))
	else:
		ativo = not _ativos(c)
	contratante = None if empresa else c.contratante
	atual = frappe.db.get_value(DOCTYPE, {"documento": documento, "pessoa": pessoa, "contratante": contratante or ["is", "not set"]})
	doc = frappe.get_doc(DOCTYPE, atual) if atual else frappe.get_doc({"doctype": DOCTYPE, "documento": documento, "pessoa": pessoa, "contratante": contratante})
	doc.update({
		"nome": nome, "razao_social": c.razao_social, "situacao": "Ativo" if ativo else "Pendente", "aprova": int(ativo and not empresa),
		"decidido_por": None, "decidido_em": None,
	})  # fmt: skip
	_gravar(doc)
	auditoria.registrar("Recebedor cadastrado pelo link", {"situacao": doc.situacao, "convite": convite}, documento=doc)
	return doc


@frappe.whitelist(methods=["GET"])
def minhas():
	"""{cadastros, entregas, equipe}: por quem recebo, o que está para chegar e quem eu aprovo."""
	return _minhas(_eu())


@frappe.whitelist(methods=["POST"])
def confirmar(entrega: str, ressalva: str | None = None):
	"""A carga chegou, com ou sem ressalva. De novo, ou por dois Recebedores, vale a primeira."""
	eu = _eu()
	c = frappe.db.get_value(CONVITE, entrega, ["name", "viagem", "parada", "documento", "contratante"], as_dict=True)
	if not c or not _ativo(eu, c):
		frappe.throw(_(SO_O_RECEBEDOR), frappe.PermissionError)
	ressalva = (ressalva or "").strip() or None
	if ressalva and not 3 <= len(ressalva) <= MAX_RESSALVA:
		frappe.throw(_("Escreva a ressalva em até {0} letras.").format(MAX_RESSALVA))
	v = frappe.get_doc("Viagem", c.viagem)
	if _travado(_confirmar, v.name, v.carga, c, eu, ressalva):
		texto = _("O destinatário confirmou a entrega do Frete de {0}. Abra a Viagem e toque em Liberado quando sair.")
		_avisar(contratado.pessoas(frappe.get_doc("Frete", v.frete)), "viagem", f"confirmada:{v.name}:{c.parada}", _("A entrega foi confirmada"), texto.format(divisao.rota_da_entrega(frappe.get_doc(cargas.DOCTYPE, v.carga), c.parada)), tela=f"frete/viagem?f={v.frete}")
	return _minhas(eu)


def _confirmar(viagem, carga, c, eu, ressalva):
	"""True se este é o comprovante novo; False se a Parada já tinha confirmação ou já terminou."""
	_travar(carga)
	v = frappe.get_doc("Viagem", viagem)
	_exigir_que_nao_leva(frappe.get_doc("Frete", v.frete), eu, c.documento)
	recebedor = _ativo(eu, c)  # relido depois da trava: pode ter sido removido agora
	if not recebedor:
		frappe.throw(_(SO_O_RECEBEDOR), frappe.PermissionError)
	linha = next(p for p in v.paradas if p.parada == c.parada)
	if linha.saiu_em or frappe.db.exists(REGISTRO, {"viagem": viagem, "parada": c.parada, "tipo": "Confirmação"}):
		return False
	# "Em trânsito" também: o caminhão está no portão, e o registro da chegada dele espera o sinal.
	if v.situacao not in ("Em trânsito", "Na entrega") or not _a_caminho(v):
		frappe.throw(_("Esta carga ainda não está em entrega."))
	carga_recusada.conferir_a_parada(v, linha, "Confirmação")
	agora = now_datetime()
	r = frappe.get_doc({
		"doctype": REGISTRO, "viagem": viagem, "parada": c.parada, "tipo": "Confirmação", "contratante": v.contratante, "caminhoneiro": v.caminhoneiro,
		"transportadora": v.transportadora, "hora": agora, "recebido_em": agora, "id_local": f"confirmacao-{viagem}-{c.parada}",
		"recebedor": recebedor.name, "recebedor_nome": recebedor.nome, "ressalva": ressalva,
	})  # fmt: skip
	_gravar(r)
	auditoria.registrar("Entrega confirmada pelo Recebedor", {"ressalva": bool(ressalva)}, documento=r)
	return True


@frappe.whitelist(methods=["POST"])
def aprovar(recebedor: str):
	eu = _eu()
	doc, endereco = _decidir(eu, recebedor, "Ativo"), get_url("/emissor/frete/entrega")
	_avisar(
		[doc.pessoa], "entrega", f"aprovado:{doc.name}:{doc.modified}", _("Você já pode confirmar entregas"),
		_("Você foi aprovado para confirmar as entregas de {0}: {1}").format(doc.razao_social, endereco),
		_("Você foi aprovado para confirmar entregas: {0}").format(endereco), tela="frete/entrega",  # o destinatário pode ser uma pessoa física
	)  # fmt: skip
	return _minhas(eu)


@frappe.whitelist(methods=["POST"])
def remover(recebedor: str):
	"""Recusa quem pediu ou tira quem saiu da equipe. Para voltar, só com outro link."""
	eu = _eu()
	_decidir(eu, recebedor, "Removido")
	return _minhas(eu)


def _decidir(eu, recebedor, situacao):
	doc = frappe.db.exists(DOCTYPE, recebedor) and frappe.get_doc(DOCTYPE, recebedor)
	if not doc or not any(all(doc.get(k) == v for k, v in x.items()) for x in _aprovo(eu)):
		frappe.throw(_(SO_O_RECEBEDOR), frappe.PermissionError)
	if doc.pessoa == eu.name and doc.aprova:
		frappe.throw(_("Você é quem aprova os outros e não pode sair. Fale com o suporte."))
	doc.update({"situacao": situacao, "decidido_por": eu.name, "decidido_em": now_datetime()})
	_gravar(doc)
	auditoria.registrar("Recebedor aprovado" if situacao == "Ativo" else "Recebedor removido", documento=doc)
	return doc


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: deixa de receber e o nome sai; se aprovava os outros, passa ao Ativo mais antigo."""
	for nome in frappe.db.get_values(DOCTYPE, {"pessoa": pessoa}, "name", pluck=True):
		doc = frappe.get_doc(DOCTYPE, nome)
		aprovava = doc.aprova
		doc.update({"situacao": "Removido", "nome": None, "aprova": 0})
		_gravar(doc)
		if aprovava and (proximo := frappe.db.get_value(DOCTYPE, {"documento": doc.documento, "contratante": doc.contratante or ["is", "not set"], "situacao": "Ativo"}, order_by="creation asc")):
			seguinte = frappe.get_doc(DOCTYPE, proximo)
			seguinte.aprova = 1
			_gravar(seguinte)


# --- por dentro ---


def _eu():
	if not papel.ligado():
		frappe.throw(_(papel.DESLIGADO), frappe.PermissionError)
	return exigir_logada("cpf", "email")


def _hash(codigo):
	return hashlib.sha256(codigo.encode()).hexdigest()


def _vale(convite):
	return bool(convite and not convite.usado_por and get_datetime(convite.vence_em) > now_datetime())


def _entrega_aberta(v, parada):
	linha = next((p for p in v.paradas if p.parada == parada and p.tipo == "Entrega"), None)
	if not linha:
		frappe.throw(_("Esta entrega não é desta Viagem."))
	if linha.saiu_em or v.situacao in ENCERRADAS:
		frappe.throw(_("Esta entrega já terminou."))


def _da_nota(v, parada, chave):
	"""A chave está no CT-e desta entrega. Antes de a Nota ter NF-e não dá para saber, e o link confere de novo."""
	nfes = [c for nota, grupos in notas.grupos_da(v, parada) for g in grupos for c in (nota["nfes_da_entrega"].get(g, ()) if g else nota["nfes"])]
	return not nfes or chave in nfes


def _a_caminho(v):
	"""O caminhão saiu para as entregas; com coleta por fazer, ele ainda não vai (#115)."""
	return bool(v.trajeto_em) and not any(p.tipo == "Coleta" and p.situacao == "Pendente" for p in v.paradas)


def _empresa(documento):
	return frappe.db.get_value("Empresa", {"cnpj" if len(documento) == 14 else "cpf": documento})


def _ativos(convite, **filtros):
	"""Quem recebe a entrega deste convite: o cadastro da Empresa que mandou o XML, ou o que o Gestor do destinatário aprovou."""
	linhas = frappe.db.get_values(DOCTYPE, {"documento": convite.documento, "situacao": "Ativo", **filtros}, ["name", "nome", "pessoa", "contratante"], as_dict=True)
	return [r for r in linhas if not r.contratante or r.contratante == convite.contratante]


def _ativo(eu, convite):
	return next(iter(_ativos(convite, pessoa=eu.name)), None)


def _aprovo(eu):
	"""Os filtros dos cadastros que esta pessoa aprova: os do destinatário com a mesma Empresa, ou todos os da Empresa dela."""
	meus = frappe.db.get_values(DOCTYPE, {"pessoa": eu.name, "situacao": "Ativo", "aprova": 1}, ["documento", "contratante"], as_dict=True)
	filtros = [{"documento": r.documento, "contratante": r.contratante} for r in meus if r.contratante and not _empresa(r.documento)]
	for empresa in frappe.db.get_values("Membro da Empresa", {"pessoa": eu.name, "situacao": "Ativo", "papel": "Gestor", **papel_ativo.so_a_empresa()}, "empresa", pluck=True):
		filtros += [{"documento": d} for d in frappe.db.get_value("Empresa", empresa, ["cnpj", "cpf"]) if d]
	return filtros


def _quem_aprova(doc):
	if empresa := _empresa(doc.documento):
		return contratado.pessoas_da_empresa(empresa)
	return [r.pessoa for r in _ativos(doc, aprova=1)]


def _e_o_contratado(f, documento):
	c = contratado.por_documento(documento)
	return bool(c and ((c.transportadora and c.transportadora == f.transportadora) or (c.caminhoneiro and c.caminhoneiro == f.caminhoneiro)))


def _leva(f, pessoa, documento):
	"""Quem dirige, o Caminhoneiro contratado, e a Transportadora com a equipe e os motoristas dela."""
	if pessoa.cpf == f.condutor_cpf or _e_o_contratado(f, documento):
		return True
	if (pai := repassado.pai_de(f.name)) and _leva(frappe.get_doc("Frete", pai), pessoa, documento):
		return True  # a Transportadora que passou o frete também leva: responde pela carga (#114)
	if f.caminhoneiro and frappe.db.get_value("Caminhoneiro", f.caminhoneiro, "pessoa") == pessoa.name:
		return True
	dono = {"empresa": f.transportadora} if f.transportadora else {"caminhoneiro": f.caminhoneiro}  # os motoristas dos dois (#112)
	if frappe.db.exists("Motorista", {**dono, "cpf": pessoa.cpf}):
		return True
	return bool(f.transportadora and frappe.db.exists("Membro da Empresa", {"empresa": f.transportadora, "pessoa": pessoa.name, "situacao": "Ativo"}))


def _exigir_que_nao_leva(f, pessoa, documento):
	if _leva(f, pessoa, documento):
		frappe.throw(_(QUEM_LEVA), frappe.PermissionError)


def so_recebe(pessoa):
	"""Gancho `rota_nao_emite`: chamado só para quem não tem nenhum papel no app."""
	return bool(frappe.db.exists(DOCTYPE, {"pessoa": pessoa, "situacao": ["!=", "Removido"]}))


def _minhas(eu):
	campos = ["name as recebedor", "documento", "contratante", "razao_social", "nome", "situacao", "pessoa", "creation"]
	cadastros = frappe.db.get_values(DOCTYPE, {"pessoa": eu.name, "situacao": ["!=", "Removido"]}, campos, as_dict=True)
	ativos = [c for c in cadastros if c.situacao == "Ativo"]
	equipe = {}
	for x in _aprovo(eu):
		# quem olha se vê uma vez por destinatário, e não uma por Empresa que manda carga
		equipe.update({(r.documento, r.situacao) if r.pessoa == eu.name else r.recebedor: r for r in frappe.db.get_values(DOCTYPE, {**x, "situacao": ["!=", "Removido"]}, campos, as_dict=True)})
	equipe = sorted(equipe.values(), key=lambda r: r.creation)
	return {
		"cadastros": [{"razao_social": r, "situacao": s} for r, s in dict.fromkeys((c.razao_social, c.situacao) for c in cadastros)],  # um por destinatário, não por Empresa
		"entregas": _entregas(eu, ativos) if ativos else [],
		"equipe": [{**{k: r[k] for k in ("recebedor", "razao_social", "nome", "situacao")}, "sou_eu": r.pessoa == eu.name} for r in equipe],
	}


def _entregas(eu, ativos):
	"""As que estão a caminho ou no portão, e as confirmadas. shortcut: só as 50 últimas, paginar quando um destinatário passar disso."""
	campos, convites, vistas = ["name", "viagem", "parada", "documento", "nfe_chave", "razao_social", "creation"], {}, []
	for a in ativos:
		dela = {"documento": a.documento, **({"contratante": a.contratante} if a.contratante else {})}
		convites.update({c.name: c for c in frappe.db.get_values(CONVITE, dela, campos, as_dict=True, order_by="creation desc", limit=50)})
	for c in sorted(convites.values(), key=lambda c: c.creation, reverse=True)[:50]:
		v = frappe.get_doc("Viagem", c.viagem)
		f = frappe.get_doc("Frete", v.frete)
		linha = next(p for p in v.paradas if p.parada == c.parada)
		r = frappe.db.get_value(REGISTRO, {"viagem": v.name, "parada": c.parada, "tipo": "Confirmação"}, ["hora", "ressalva"], as_dict=True)
		if not _a_caminho(v) or v.situacao == "Cancelada" or (linha.saiu_em and not r) or _leva(f, eu, c.documento):
			continue
		doc = frappe.get_doc(cargas.DOCTYPE, v.carga)
		local = next(p for p in doc.paradas if p.name == c.parada)
		vistas.append({
			"entrega": c.name, "destinatario": c.razao_social, "nfe": cint(c.nfe_chave[25:34]), "rota": divisao.rota_da_entrega(doc, c.parada), "produto": doc.produto, "placas": f.placas,
			"endereco": local.endereco, "municipio": local.municipio, "uf": local.uf, "janela_inicio": local.janela_inicio, "janela_fim": local.janela_fim,
			"chegou_em": linha.chegou_em, "situacao": "Confirmada" if r else "Chegou" if linha.chegou_em else "A caminho",
			"confirmada_em": r and r.hora, "ressalva": r and r.ressalva,
		})  # fmt: skip
	return vistas


def _ler_nfe(arquivo):
	"""{nfe_chave, documento, razao_social, email} da NF-e autorizada. O resto do XML, com os valores, não fica.

	shortcut: confere o resumo da nota e o do protocolo, não o certificado de quem assinou; conferir a cadeia da
	ICP-Brasil se aparecer XML forjado (quem envia é a Empresa que paga o frete).
	"""
	try:
		conteudo = base64.b64decode((arquivo or "").split(",")[-1], validate=True)
		raiz = etree.fromstring(conteudo, PARSER_SEGURO) if 0 < len(conteudo) <= MAX_XML else None
	except (binascii.Error, ValueError, etree.XMLSyntaxError):
		raiz = None
	nota = raiz if raiz is None else raiz.find(f"{NFE}NFe/{NFE}infNFe")
	if nota is None:
		frappe.throw(_("Este arquivo não é o XML da NF-e. Envie o XML que o emissor da nota gerou, não o PDF."))
	chave = (nota.get("Id") or "").removeprefix("NFe")
	protocolo = raiz.find(f"{NFE}protNFe/{NFE}infProt")
	autorizada = protocolo is not None and protocolo.findtext(f"{NFE}cStat") in AUTORIZADA and protocolo.findtext(f"{NFE}chNFe") == chave
	if not autorizada or not chave_valida(chave, "55"):
		frappe.throw(_("Este XML não é de uma NF-e autorizada. Envie o XML com o protocolo da SEFAZ."))
	resumo_ = base64.b64encode(hashlib.sha1(c14n(nota)).digest()).decode()  # noqa: S324 (o leiaute exige SHA-1)
	if any(d is not None and d.strip() != resumo_ for d in (raiz.findtext(f".//{DS}DigestValue"), protocolo.findtext(f"{NFE}digVal"))):
		frappe.throw(_("Este XML foi mudado depois de autorizado. Envie o original."))
	dest = nota.find(f"{NFE}dest")
	documento = dest is not None and (dest.findtext(f"{NFE}CNPJ") or dest.findtext(f"{NFE}CPF"))
	if not documento or not documento_valido(documento):
		frappe.throw(_("Esta NF-e não tem um destinatário no Brasil. Comprove a entrega com a foto do canhoto."))
	emails = (dest.findtext(f"{NFE}email") or "").replace(",", ";").split(";")
	return frappe._dict(
		nfe_chave=chave, documento=documento, razao_social=(dest.findtext(f"{NFE}xNome") or "")[:140],
		email=next((e.strip().lower() for e in emails if validate_email_address(e.strip())), None),
	)  # fmt: skip
