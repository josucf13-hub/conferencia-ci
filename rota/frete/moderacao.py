"""Moderação da plataforma (#98): denúncia de anúncio, bloqueio de Frete novo e recurso.

O bloqueio impede só pegar ou publicar Frete novo (`impedimento`). Viagem em curso, emissão e Frete externo não passam por
aqui. Ele é do CPF ou do CNPJ, e não do cadastro: refazer o cadastro não o tira. Fraude, documento falso e ordem judicial
valem na hora; os outros motivos, só quando o prazo do recurso passa ou quando a equipe nega o recurso.

A equipe decide pelos formulários do Desk (Denuncia, Bloqueio do Frete e Recurso do Bloqueio). O app só usa as ações daqui:
nenhum papel do app lê esses DocTypes, então a Empresa não descobre quem denunciou.
"""

import frappe
from frappe import _
from frappe.utils import add_days, get_datetime, getdate, now_datetime, today

from rota.frete import papel
from rota.nucleo import auditoria, formatos, produtor
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.doctype.texto_legal import texto_legal

DENUNCIA, BLOQUEIO, RECURSO = "Denuncia", "Bloqueio do Frete", "Recurso do Bloqueio"
PAGAMENTO, NAO_RECEBIDO, DIVIDA = "Pagamento do Frete", "Não recebido", "Dívida confirmada"  # a dívida (#104)
HORAS_DA_DENUNCIA = 24
DIAS_DO_RECURSO = 7
DIAS_DA_DECISAO = 5  # corridos: o Decreto 7.962/2013, art. 4º, parágrafo único, dá cinco dias, sem dizer úteis
ACEITE = "Leia e aceite os Termos de uso antes de publicar, se candidatar ou fechar um Frete."
NA_HORA = ("Fraude", "Documento falso", "Ordem judicial")
CONTINUAM = "Viagem em curso, emissão e Frete externo continuam."
CONTESTAR = "Se discordar, abra um chamado em Ajuda, no app."


# --- o que o resto do Frete pergunta ---


def impedimento(pessoa=None, empresa=None):
	"""Por que esta pessoa ou esta Empresa não pega nem publica Frete novo agora, em palavras para ela mesma; None se pode."""
	if empresa and (desligado := produtor.impedimento(empresa)):
		return desligado
	documento = frappe.db.get_value("Pessoa", pessoa, "cpf") if pessoa else produtor.documento(empresa)
	valendo = documento and next((b for b in _bloqueios(documento) if b.em_vigor), None)
	if not valendo:
		return None
	return _("A plataforma bloqueou Frete novo para {0}. Motivo: {1}. {2} O aviso e o recurso estão na tela Frete.").format(
		_("a sua Empresa") if empresa else _("você"), _(valendo.motivo), _(CONTINUAM)
	)


def divida(empresa):
	"""A Empresa deve um Frete, confirmado pela equipe, e não publica nem contrata até pagar (#104); None se não deve. Como
	Contratado, a Transportadora com dívida segue pegando Frete: é com ele que ela paga."""
	if not empresa or not frappe.db.exists(PAGAMENTO, {"contratante": empresa, "situacao": NAO_RECEBIDO, "resultado": DIVIDA}):
		return None
	return _(
		"A sua Empresa tem uma dívida confirmada de Frete e não pode publicar nem contratar. Pague, e quem recebe marca Recebi, "
		"ou envie o comprovante na tela Pagamentos. {0}"
	).format(_(CONTINUAM))  # fmt: skip


def exigir_quem_age(empresa=None):
	"""Recusa quem não aceitou os Termos de uso em vigor e a pessoa logada bloqueada, mesmo que aja por uma Empresa liberada, e a `empresa` por quem ela age, também por dívida."""
	texto_legal.exigir(ACEITE)
	if motivo := impedimento(pessoa=logada()) or (empresa and impedimento(empresa=empresa)) or divida(empresa):
		frappe.throw(motivo)


def empresas_bloqueadas():
	"""As Empresas que não podem publicar agora: os anúncios delas saem do Mural e voltam quando o bloqueio acaba, a
	dívida é paga (#104) ou a equipe liga de novo o produtor rural (#123)."""
	documentos = [b.documento for b in _bloqueios() if b.em_vigor]
	filtros = [{campo: ["in", documentos]} for campo in ("cnpj", "cpf") if documentos]
	if not produtor.ligado():
		filtros.append({"cpf": ["is", "set"]})
	com_divida = frappe.db.get_values(PAGAMENTO, {"situacao": NAO_RECEBIDO, "resultado": DIVIDA}, "contratante", pluck=True)
	return list({*com_divida, *(nome for f in filtros for nome in frappe.db.get_values("Empresa", f, "name", pluck=True))})


def retirada(carga):
	"""O anúncio saiu do Mural por uma denúncia que a equipe aceitou."""
	return bool(frappe.db.exists(DENUNCIA, {"carga": carga, "situacao": "Procedente"}))


def prazo_da_equipe():
	"""Até quando a equipe decide: o fim do 5º dia corrido."""
	return get_datetime(f"{add_days(today(), DIAS_DA_DECISAO)} 23:59:59")


# --- o que o app faz ---


@frappe.whitelist(methods=["POST"])
def denunciar(carga: str, motivo: str, relato: str):
	"""Qualquer pessoa denuncia o anúncio que pode ver. Uma denúncia aberta por pessoa e anúncio."""
	papel.ativo()
	papel.abrir("Carga", carga)
	pessoa, relato = logada(), (relato or "").strip()
	if not relato:
		frappe.throw(_("Conte o que está errado neste anúncio."))
	if frappe.db.exists(DENUNCIA, {"carga": carga, "denunciante": pessoa, "situacao": "Aberta"}):
		frappe.throw(_("Você já denunciou este anúncio. O resultado aparece na tela Frete."))
	_gravar(frappe.get_doc({"doctype": DENUNCIA, "origem": "App", "carga": carga, "motivo": motivo, "relato": relato, "denunciante": pessoa}))
	return minhas_denuncias()


@frappe.whitelist()
def minhas_denuncias():
	"""As denúncias de quem está logado, com o resultado."""
	papel.ativo()
	campos = ["name", "carga", "motivo", "situacao", "recebida_em", "decidir_ate", "resposta"]
	denuncias = frappe.db.get_values(DENUNCIA, {"denunciante": logada()}, campos, as_dict=True, order_by="recebida_em desc")
	lugares = ["municipio_origem", "uf_origem", "municipio_destino", "uf_destino"]
	for d in denuncias:
		d.rota = _("{0}/{1} para {2}/{3}").format(*frappe.db.get_value("Carga", d.carga, lugares))
	return denuncias


@frappe.whitelist()
def meus_bloqueios():
	"""Os bloqueios da pessoa logada e da Empresa por quem ela age, com o recurso."""
	eu = papel.ativo()
	cnpj = eu.empresa and frappe.db.get_value("Empresa", eu.empresa, "cnpj")
	resposta = []
	for b in _bloqueios(logada("cpf").cpf, cnpj):
		recurso = frappe.db.get_value(RECURSO, b.name, ["situacao", "pedido", "decidir_ate", "resposta"], as_dict=True)
		da_empresa = b.documento == cnpj
		resposta.append({
			**{k: b[k] for k in ("name", "motivo", "descricao", "vale_em", "recurso_ate", "em_vigor")}, "da_empresa": da_empresa, "recurso": recurso,
			"pode_recorrer": not recurso and getdate() <= b.recurso_ate and (not da_empresa or eu.papel == "Gestor"),
		})  # fmt: skip
	return resposta


@frappe.whitelist(methods=["POST"])
def recorrer(bloqueio: str, texto: str):
	"""O recurso, em até 7 dias. Fora dos motivos que valem na hora, o bloqueio espera a decisão."""
	b = next((b for b in meus_bloqueios() if b["name"] == bloqueio), None)
	if not b:
		frappe.throw(_("Este bloqueio não é seu."), frappe.PermissionError)
	if b["recurso"]:
		frappe.throw(_("Você já recorreu deste bloqueio."))
	if getdate() > b["recurso_ate"]:
		frappe.throw(_("O prazo do recurso acabou em {0}.").format(formatos.data(b["recurso_ate"])))
	if not b["pode_recorrer"]:
		frappe.throw(_("Só o Gestor recorre pela Empresa."), frappe.PermissionError)
	texto = (texto or "").strip()
	if not texto:
		frappe.throw(_("Escreva o seu recurso: o que aconteceu e por que o bloqueio deve acabar."))
	recurso = frappe.get_doc({
		"doctype": RECURSO, "bloqueio": bloqueio, "situacao": "Aberta", "pedido": texto, "pedido_em": now_datetime(),
		"decidir_ate": prazo_da_equipe(),
	})  # fmt: skip
	_gravar(recurso)
	if b["motivo"] not in NA_HORA:
		doc = frappe.get_doc(BLOQUEIO, bloqueio)
		doc.vale_em = None
		_gravar(doc)
	auditoria.registrar("Recurso do bloqueio recebido", documento=recurso)
	return meus_bloqueios()


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta: a denúncia fica para a equipe, sem quem denunciou."""
	frappe.db.set_value(DENUNCIA, {"denunciante": pessoa}, "denunciante", None)


# --- por dentro ---


def _bloqueios(*documentos):
	"""Os bloqueios que não acabaram, destes CPF e CNPJ ou de todos, com `em_vigor`."""
	filtros = {"situacao": "Bloqueado", **({"documento": ["in", documentos]} if documentos else {})}
	campos = ["name", "documento", "motivo", "descricao", "vale_em", "recurso_ate"]
	bloqueios = frappe.db.get_values(BLOQUEIO, filtros, campos, as_dict=True)
	for b in bloqueios:
		b.em_vigor = bool(b.vale_em) and b.vale_em <= now_datetime()
	return bloqueios


def _gravar(doc):
	# Exceção listada em ci/regras.py: quem denuncia ou recorre não lê nem muda a fila; quem grava é o servidor.
	doc.save(ignore_permissions=True)
