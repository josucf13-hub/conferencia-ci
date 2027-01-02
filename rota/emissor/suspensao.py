"""Suspensão do Emitente e comprometimento em massa (#71, spec #51).

A CNTA suspende um autônomo (caminho PAA) e a equipe da plataforma um emitente com A1, este só em fraude ou
certificado comprometido. A suspensão bloqueia só criar e emitir Nota (`exigir_ativo`): encerrar MDF-e,
cancelar, corrigir e incluir condutor não passam por aqui. Motivo de lista fechada, aviso ao emitente, recurso
pelo app em 7 dias e decisão da plataforma em 5 dias corridos. Nunca por falta de pagamento: isso é do plano.

No PAA, fraude e chave comprometida desfazem o vínculo na SVRS (DFeManSitPAA); esses e a suspeita de uso
indevido, perda ou roubo registram o aviso ao Fisco (spec, "Suspensão"). A suspeita também desconecta os
aparelhos e as sessões da pessoa, nos dois apps (#126). A exclusão de conta desfaz pelo #72.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime, today
from frappe.utils.password import get_decrypted_password, set_encrypted_password

from rota.emissor import modelos_de_email, painel
from rota.nucleo import alertas, aparelho, auditoria, cadastro, certificado, cifra, correio, formatos, papel_ativo, parceiro, vinculo_paa
from rota.nucleo.doctype.emitente.emitente import A1, PAA, caminho
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.documentos import so_documento

DOCTYPE = "Suspensao do Emitente"
FRAUDE = "Fraude"
COMPROMETIDA = "Chave ou certificado comprometido"
SUSPEITA = "Suspeita de uso indevido, perda ou roubo da chave"
SO_A1 = (FRAUDE, COMPROMETIDA)
DESVINCULA = (FRAUDE, COMPROMETIDA)
AVISA_FISCO = (FRAUDE, COMPROMETIDA, SUSPEITA)
ABERTAS = ("Suspenso", "Em recurso", "Mantida")
DIAS_RECURSO = 7
DIAS_DECISAO = 5  # corridos: Decreto 7.962/2013, art. 4º, parágrafo único
LIBERADOS = "Encerrar MDF-e, cancelar, fazer carta de correção e incluir condutor continuam liberados."
BLOQUEIO = "A emissão está suspensa: {0}. " + LIBERADOS + " O aviso e o recurso estão no app, em Eu, Emissão suspensa."


# --- o que a Nota pergunta ---


def exigir_ativo(emitente):
	"""Recusa criar e emitir Nota do Emitente suspenso."""
	if emitente and frappe.db.get_value("Emitente", emitente, "suspenso"):
		motivo = frappe.db.get_value("Emitente", emitente, "motivo_suspensao")
		frappe.throw(_(BLOQUEIO).format(_(motivo).lower()), title=_("Emissão suspensa"))


# --- o que o emitente vê e faz pelo app ---


@frappe.whitelist(methods=["GET"])
def minha_suspensao():
	"""A suspensão aberta de quem está logado, ou None."""
	nome = _minha_aberta()
	if not nome:
		return {"suspensao": None}
	s = frappe.db.get_value(
		DOCTYPE, nome,
		["motivo", "descricao", "situacao", "suspenso_em", "recurso_ate", "recurso", "decidir_ate", "decisao"],
		as_dict=True,
	)  # fmt: skip
	s.pode_recorrer = not _so_da_equipe() and s.situacao == "Suspenso" and getdate() <= getdate(s.recurso_ate)
	return {"suspensao": s}


@frappe.whitelist(methods=["POST"])
def recorrer(texto: str):
	"""Recurso do emitente, em até 7 dias da suspensão. A plataforma decide em até 5 dias corridos."""
	if _so_da_equipe():
		frappe.throw(_("Só o Gestor da Empresa faz isso."), frappe.PermissionError)
	nome = _minha_aberta()
	doc = nome and frappe.get_doc(DOCTYPE, nome)
	if not doc or doc.situacao != "Suspenso":
		frappe.throw(_("Não há suspensão aberta para recorrer."))
	if getdate() > getdate(doc.recurso_ate):
		frappe.throw(_("O prazo do recurso acabou em {0}.").format(formatos.data(doc.recurso_ate)))
	texto = (texto or "").strip()
	if not texto:
		frappe.throw(_("Escreva o seu recurso: o que aconteceu e por que a emissão deve voltar."))
	# Quem recorre não edita a suspensão (sem permissão no DocType): o servidor grava só estes campos.
	doc.db_set(
		{"recurso": texto, "recorrido_em": now_datetime(), "decidir_ate": add_days(today(), DIAS_DECISAO), "situacao": "Em recurso"}
	)
	auditoria.registrar("Recurso da suspensão recebido", documento=doc)
	alertas.abrir(_alvo(doc), _("{0} recorreu da suspensão ({1}). Decidir até {2}.").format(doc.nome, doc.motivo, formatos.data(doc.decidir_ate)))
	return minha_suspensao()


def _minha_aberta():
	pessoa = logada()
	da_empresa = pessoa and certificado.emitente_da_empresa(pessoa, **papel_ativo.so_a_empresa())
	emitentes = pessoa and [*papel_ativo.emitentes(pessoa), *([da_empresa] if da_empresa else [])]
	return emitentes and frappe.db.get_value(DOCTYPE, {"emitente": ["in", emitentes], "situacao": ["in", ABERTAS]})


def _so_da_equipe():
	"""Operador da Empresa: vê o motivo, e quem recorre é o Gestor."""
	return bool(certificado.emitente_da_empresa(logada())) and not certificado.emitente_da_empresa(logada(), papel="Gestor")


# --- o controlador do DocType ---


def preparar(doc):
	"""Antes de incluir: quem é o emitente, quem pode suspender e por qual motivo."""
	numero = so_documento(doc.documento)
	campo = {11: "cpf", 14: "cnpj"}.get(len(numero))
	if campo != "cpf" and not _plataforma():
		frappe.throw(_("A CNTA suspende só o autônomo que emite por ela. O emitente com A1 é suspenso pela equipe da plataforma."), frappe.PermissionError)
	emitente = campo and frappe.db.get_value("Emitente", {campo: numero}, ["name", "razao_social", "suspenso", "cpf", "cnpj"], as_dict=True)
	if not emitente:
		frappe.throw(_("Não há emitente com este CPF ou CNPJ."))
	if emitente.suspenso:
		frappe.throw(_("Este emitente já está suspenso. Veja a suspensão aberta na lista."))
	doc.update({"documento": numero, "emitente": emitente.name, "nome": emitente.razao_social, "caminho": caminho(emitente)})
	if doc.caminho == A1 and doc.motivo not in SO_A1:
		frappe.throw(_("No caminho A1 a suspensão é só por fraude ou certificado comprometido."))
	doc.update({"situacao": "Suspenso", "suspenso_em": now_datetime(), "recurso_ate": add_days(today(), DIAS_RECURSO)})


def mudar(doc):
	"""Depois de incluída, a suspensão só muda de situação: reativar, ou manter e reativar no recurso."""
	antes = doc.get_doc_before_save()
	if not (antes and doc.has_value_changed("situacao")):
		return
	if antes.situacao == "Reativado":
		frappe.throw(_("Esta suspensão já terminou. Uma suspensão nova é um registro novo."))
	if doc.situacao in ("Suspenso", "Em recurso"):
		frappe.throw(_("A suspensão não volta para {0}. O recurso chega pelo app.").format(doc.situacao))
	if doc.situacao == "Mantida" and antes.situacao != "Em recurso":
		frappe.throw(_("Manter a suspensão é a decisão de um recurso."))
	if antes.situacao == "Em recurso":
		if not _plataforma():
			frappe.throw(_("O recurso é decidido pela equipe da plataforma."), frappe.PermissionError)
		if not (doc.decisao or "").strip():
			frappe.throw(_("Escreva o fundamento da decisão do recurso."))
		doc.decidido_em = now_datetime()
	if doc.situacao == "Reativado":
		doc.reativado_em = now_datetime()


def aplicar(doc):
	"""Depois de incluir: bloqueia, faz o que o motivo pede e avisa o emitente. Em massa, o roteiro faz o resto,
	com o bloqueio já gravado."""
	frappe.db.set_value("Emitente", doc.emitente, {"suspenso": 1, "motivo_suspensao": doc.motivo}, update_modified=False)
	auditoria.registrar("Emitente suspenso", mudanca={"motivo": doc.motivo, "caminho": doc.caminho, "em_massa": doc.em_massa}, documento=doc)
	if doc.em_massa:
		return
	efeitos(doc)
	if doc.motivo == SUSPEITA and (pessoa := frappe.db.get_value("Emitente", doc.emitente, "pessoa")):
		aparelho.bloquear(pessoa)  # perda ou roubo derruba a chave e a sessão dos dois apps (#126)
	_avisar(doc, modelos_de_email.SUSPENSA, _dados_da_suspensao(doc))


def depois_de_mudar(doc):
	"""Depois de salvar: reativou ou manteve. Salvar de novo refaz o que faltou (a SVRS sem resposta)."""
	efeitos(doc)
	antes = doc.get_doc_before_save()
	if not (antes and doc.has_value_changed("situacao")):
		return
	if antes.situacao == "Em recurso":
		alertas.fechar(_alvo(doc))
		auditoria.registrar("Recurso da suspensão decidido", mudanca={"situacao": doc.situacao}, documento=doc)
	if doc.situacao == "Reativado":
		frappe.db.set_value("Emitente", doc.emitente, {"suspenso": 0, "motivo_suspensao": None}, update_modified=False)
		auditoria.registrar("Emitente reativado", documento=doc)
		_avisar(
			doc,
			modelos_de_email.VOLTOU,
			{"vinculo_desfeito": bool(doc.desvinculado_em), "certificado_apagado": bool(doc.certificado_apagado_em)},
		)
	elif doc.situacao == "Mantida":
		_avisar(
			doc,
			modelos_de_email.RECURSO_NEGADO,
			{"decisao": doc.decisao, "liberados": _(LIBERADOS)},
		)


def efeitos(doc):
	"""Aviso ao Fisco, desvínculo na SVRS e, no comprometimento em massa, o A1 cifrado apagado. Só o que falta."""
	_avisar_o_fisco(doc)
	try:
		_desvincular(doc)
	except frappe.ValidationError:
		# A suspensão vale do mesmo jeito; salvar de novo (ou rodar o roteiro em massa) tenta de novo.
		frappe.msgprint(_("A SVRS não respondeu: a emissão está suspensa, mas o vínculo ainda não foi desfeito. Salve de novo para tentar."))
	_apagar_o_a1(doc)


def _avisar_o_fisco(doc):
	if doc.caminho == PAA and (doc.motivo in AVISA_FISCO or doc.em_massa) and not doc.aviso_fisco_em:
		auditoria.registrar("Aviso ao Fisco registrado", mudanca={"motivo": doc.motivo}, documento=doc)
		doc.db_set("aviso_fisco_em", now_datetime())


def _desvincular(doc):
	if doc.caminho == PAA and (doc.motivo in DESVINCULA or doc.em_massa) and not doc.desvinculado_em:
		vinculo_paa.desvincular(doc.emitente, doc.motivo)
		doc.db_set("desvinculado_em", now_datetime())


def _apagar_o_a1(doc):
	if doc.caminho == A1 and doc.em_massa and not doc.certificado_apagado_em:
		nome = frappe.db.get_value("Emitente", doc.emitente, "certificado")
		if nome and frappe.db.get_value("Certificado", nome, "situacao") not in ("Removido", "Substituído"):
			certificado.apagar_chave(nome, "Removido")
			auditoria.registrar("Certificado removido no comprometimento em massa", documento=frappe.get_doc("Certificado", nome))
		doc.db_set("certificado_apagado_em", now_datetime())


# --- comprometimento em massa ---


def comprometimento_em_massa(descricao):
	"""Roteiro do Vault vazado (spec #51, história 122), pela equipe da plataforma.

	1. No OCI Vault, crie a chave mestra nova (ou uma versão nova) e ponha o OCID na Configuração do Emissor.
	   Deixe a antiga ligada até o fim deste roteiro: é ela que abre os envelopes para reembrulhar.
	2. bench --site <site> execute rota.emissor.suspensao.comprometimento_em_massa --kwargs '{"descricao": "..."}'
	3. Leia o resultado. `falhas` diz quem falhou e em qual passo, e `envelopes_que_nao_abriram`, quais segredos
	   continuam na chave antiga. O motivo de cada um está no Error Log. Corrija e rode de novo, com a
	   mesma descrição: só o que faltou é refeito. Enquanto qualquer um dos dois tiver algo, NÃO desligue a chave antiga.
	4. Com os dois vazios, desligue a chave antiga no Vault. A CNTA recebe por e-mail o rascunho da comunicação à ANPD.

	Suspende a emissão de todos, apaga os A1 cifrados (o titular revoga na certificadora e envia de novo), inclusive
	os que esperavam o titular confirmar, desfaz os vínculos do PAA, registra o aviso à SVRS, avisa cada emitente e
	reembrulha o que sobrou com a chave mestra atual. Cada passo de cada pessoa é gravado sozinho: o que falha não
	desfaz a suspensão nem para os seguintes.
	"""
	frappe.only_for("System Manager")
	descricao = (descricao or "").strip()
	if not descricao:
		frappe.throw(_("Descreva o incidente: vai no aviso aos emitentes e na comunicação à ANPD."))
	falhas = []
	emitentes = frappe.get_list(
		"Emitente",
		or_filters={"vinculo_paa": ["is", "set"], "certificado": ["is", "set"]},
		fields=["name", "cpf", "cnpj", "razao_social"],
	)
	suspensas = []
	for e in emitentes:
		# A conta excluída (conta.py) não tem mais CPF, nem A1, nem chaves do PAA.
		if e.cpf or e.cnpj:
			doc = _passo(falhas, e.razao_social or e.name, "suspender", _suspender_em_massa, e, descricao)
			if doc:
				suspensas.append(doc)
	for doc in suspensas:  # só depois de todos bloqueados: a SVRS e o e-mail podem demorar
		for passo, funcao in (
			("apagar o A1", _apagar_o_a1),
			("desfazer o vínculo na SVRS", _desvincular),
			("registrar o aviso ao Fisco", _avisar_o_fisco),
			("avisar o emitente", lambda d: _avisar_em_massa(d, descricao)),
		):
			_passo(falhas, doc.nome or doc.emitente, passo, funcao, doc)
	for nome in frappe.get_list("Certificado", {"situacao": parceiro.AGUARDANDO}, pluck="name"):
		_passo(falhas, f"Certificado {nome}", "apagar o A1 que esperava o titular", parceiro.descartar, nome, "Removido")

	massa = frappe.get_list(
		DOCTYPE,
		{"em_massa": 1, "situacao": ["in", ABERTAS]},
		["caminho", "desvinculado_em", "certificado_apagado_em", "avisado_em"],
	)
	paa = [s for s in massa if s.caminho == PAA]
	feitos, nao_abriram = rotacionar()
	resultado = {
		"suspensos": len(massa),
		"paa": len(paa),
		"desvinculados": len([s for s in paa if s.desvinculado_em]),
		"certificados_apagados": len([s for s in massa if s.certificado_apagado_em]),
		"avisados": len([s for s in massa if s.avisado_em]),
		"envelopes_reembrulhados": feitos,
		"envelopes_que_nao_abriram": nao_abriram,
		"falhas": falhas,
	}
	resultado["comunicacao_anpd"] = _comunicacao_anpd(descricao, resultado)
	_passo(
		falhas, "SVRS", "registrar o aviso à SVRS", auditoria.registrar,
		"Aviso à SVRS do comprometimento em massa registrado", {k: v for k, v in resultado.items() if k != "comunicacao_anpd"},
	)  # fmt: skip
	for destino in painel.admins():
		_passo(
			falhas, destino, "mandar o rascunho da ANPD", correio.enviar,
			destino, modelos_de_email.RASCUNHO_ANPD, {"rascunho": resultado["comunicacao_anpd"]},
		)  # fmt: skip
	_passo(
		falhas, "CNTA", "registrar a comunicação à ANPD", auditoria.registrar,
		"Comunicação à ANPD preparada para a CNTA", {k: v for k, v in resultado.items() if k != "comunicacao_anpd"},
	)  # fmt: skip
	return resultado


def _passo(falhas, quem, passo, funcao, *args):
	"""Roda e grava um passo do roteiro. Se falhar, desfaz só ele, registra o erro, anota em `falhas` e segue."""
	try:
		feito = funcao(*args)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # fica gravado mesmo se o seguinte falhar
		return feito
	except Exception:
		frappe.db.rollback()
		frappe.clear_last_message()
		frappe.log_error(f"Comprometimento em massa: {passo}"[:140])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o registro do erro
		falhas.append({"quem": quem, "passo": passo})


def _suspender_em_massa(e, descricao):
	aberta = frappe.db.get_value(DOCTYPE, {"emitente": e.name, "situacao": ["in", ABERTAS]})
	if not aberta:
		# Rodar de novo, com a mesma descrição, refaz só o que faltou: quem a equipe já reativou fica como está, com o A1 novo.
		feitas = frappe.db.get_values(DOCTYPE, {"emitente": e.name, "em_massa": 1, "situacao": "Reativado"}, "descricao", pluck=True)
		if any(d.endswith(descricao) for d in feitas):
			return None
		return frappe.get_doc(
			{"doctype": DOCTYPE, "documento": e.cpf or e.cnpj, "motivo": COMPROMETIDA, "descricao": descricao, "em_massa": 1}
		).insert()
	doc = frappe.get_doc(DOCTYPE, aberta)
	if not doc.em_massa:  # já suspenso por outro motivo: entra no roteiro e recebe o aviso deste incidente
		doc.db_set({"em_massa": 1, "avisado_em": None, "descricao": f"{doc.descricao}\n{descricao}"})
	return doc


def _avisar_em_massa(doc, descricao):
	if not doc.avisado_em and _avisar(doc, modelos_de_email.SUSPENSA, _dados_da_suspensao(doc, descricao)):
		doc.db_set("avisado_em", now_datetime())


def rotacionar():
	"""Reembrulha cada envelope guardado (chaves do PAA, A1 da CNTA e da plataforma) com a chave mestra atual.
	Devolve (quantos, os que não abriram): o nome de cada registro, nunca o conteúdo. O envelope feito em outro
	ambiente também não abre aqui, e fica como está."""
	auth = frappe.qb.Table("__Auth")
	linhas = frappe.qb.from_(auth).select(auth.doctype, auth.name, auth.fieldname).where(auth.fieldname.like("%envelope")).run(as_dict=True)
	feitos, nao_abriram = 0, []
	for linha in linhas:
		try:
			envelope = get_decrypted_password(linha.doctype, linha.name, linha.fieldname)
			set_encrypted_password(linha.doctype, linha.name, cifra.cifrar(cifra.decifrar(envelope)), linha.fieldname)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o já reembrulhado fica
			feitos += 1
		except Exception as erro:
			frappe.db.rollback()
			registro = f"{linha.doctype} {linha.name} {linha.fieldname}"
			# Só o tipo do erro: o traceback passaria perto do segredo.
			frappe.log_error("Comprometimento em massa: envelope não abriu", f"{registro}: {type(erro).__name__}")
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o registro do erro
			nao_abriram.append(registro)
	return feitos, nao_abriram


def _comunicacao_anpd(descricao, r):
	"""Rascunho para a CNTA, controladora do PAA, com o mínimo do art. 48, § 1º, da LGPD."""
	return _(
		"Rascunho da comunicação de incidente de segurança à ANPD (LGPD, art. 48, § 1º). Revise e complete antes de enviar.\n\n"
		"Incidente: {descricao}\n\n"
		"I. Natureza dos dados afetados: chaves privadas do PAA (arquivos de chaves do PES), guardadas cifradas em envelope, "
		"e CPF e nome dos autônomos (TAC) vinculados.\n"
		"II. Titulares envolvidos: {paa} autônomo(s) (TAC) com vínculo no PAA da CNTA. A lista está no Desk, em Suspensao do Emitente.\n"
		"III. Medidas de proteção que havia: cifra em envelope com a chave mestra no OCI Vault; o arquivo original "
		"é descartado no envio e a chave não sai do servidor.\n"
		"IV. Riscos: emissão de CT-e e MDF-e em nome do TAC com a chave vazada.\n"
		"V. Motivos da demora, se a comunicação não for imediata: [preencher].\n"
		"VI. Medidas adotadas: emissão suspensa de {suspensos} emitentes; {desvinculados} de {paa} vínculos desfeitos na SVRS "
		"(DFeManSitPAA) e aviso à SVRS registrado; chave mestra rotacionada ({envelopes} envelopes reembrulhados, "
		"{nao_abriram} não abriram); {avisados} emitentes avisados por e-mail; {certificados} certificados A1 cifrados apagados, "
		"com pedido de revogação e novo envio. Passos que falharam e serão refeitos: {falhas}."
	).format(
		descricao=descricao, paa=r["paa"], suspensos=r["suspensos"], desvinculados=r["desvinculados"],
		envelopes=r["envelopes_reembrulhados"], certificados=r["certificados_apagados"],
		nao_abriram=len(r["envelopes_que_nao_abriram"]), avisados=r["avisados"], falhas=len(r["falhas"]),
	)  # fmt: skip


# --- quem pode ---


def _plataforma(user=None):
	return "System Manager" in frappe.get_roles(user)


def _so_cnta(user):
	return painel.PAPEL in frappe.get_roles(user) and not _plataforma(user)


def consulta(user=None):
	"""permission_query_conditions: o admin da CNTA vê só as suspensões do PAA."""
	return "`tabSuspensao do Emitente`.caminho = 'PAA'" if _so_cnta(user or frappe.session.user) else ""


def pode(doc, ptype=None, user=None):
	"""has_permission: o admin da CNTA só abre suspensão do PAA (a nova ainda sem caminho passa pelo `preparar`)."""
	return not _so_cnta(user or frappe.session.user) or doc.caminho in (None, "", PAA)


# --- avisos e prazos ---


# Feriados nacionais (mês, dia): Lei 662/1949, art. 1º (redação da Lei 10.607/2002), Lei 6.802/1980 (12/10) e
# Lei 14.759/2023 (20/11).
FERIADOS_NACIONAIS = {(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)}


def dias_uteis(inicio, dias):
	# shortcut: só os feriados nacionais; os estaduais e municipais ficam fora até haver Holiday List na operação.
	data = getdate(inicio)
	while dias:
		data = add_days(data, 1)
		dias -= data.weekday() < 5 and (data.month, data.day) not in FERIADOS_NACIONAIS
	return data


def parcela_unica(valor, adiantamento, prazo, desde):
	"""O saldo do frete numa parcela só, com o prazo em dias úteis; vazio à vista."""
	saldo = flt(flt(valor) - flt(adiantamento), 2)
	return [{"vencimento": dias_uteis(desde, cint(prazo)), "valor": saldo}] if saldo > 0 and (adiantamento or prazo) else []


def _alvo(doc):
	return f"Recurso da suspensão {doc.name}"


def _avisar(doc, modelo, dados):
	pessoa = frappe.db.get_value("Emitente", doc.emitente, "pessoa")
	email = pessoa and frappe.db.get_value("Pessoa", pessoa, "email")
	if email:
		correio.enviar(email, modelo, dados)
	return bool(email)


def _dados_da_suspensao(doc, descricao=None):
	pela_cnta = doc.caminho == PAA and cadastro.cnta_ativa()
	return {
		"quem": _("A CNTA") if pela_cnta else _("A plataforma"),
		"motivo": _(doc.motivo).lower(),
		"descricao": descricao or doc.descricao,
		"suspensa_em": formatos.data(doc.suspenso_em or today()),
		"recurso_ate": formatos.data(doc.recurso_ate),
		"vinculo_desfeito": bool(doc.desvinculado_em or (pela_cnta and (doc.motivo in DESVINCULA or doc.em_massa))),
		"certificado_apagado": bool(doc.caminho == A1 and doc.em_massa),
		"liberados": _(LIBERADOS),
	}
