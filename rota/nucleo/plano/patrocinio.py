"""Patrocínio do plano (#119): o convite, o aceite, a cobrança de quem paga e o fim.

Quem paga tem uma Assinatura só dele (`Assinatura.patrocinador`), com a soma dos patrocinados e a mesma regra de todas:
mensal ou anual, paga antes, atraso, pausa, devolução e NFS-e (ADR 0008). Aqui fica só o que ela tem a mais:

- Quem entra no meio do período ganha uma cobrança na hora, dos dias até a renovação, e depois entra na cobrança única.
- `acertar` leva ao Asaas o que falta, um passo por vez. Cada passo trava o Patrocinador e grava antes do próximo: dois
  aceites ao mesmo tempo não criam duas assinaturas, e o que falhou o job diário refaz.
- Quem sai fica coberto até o fim do que está pago. As datas estão em `cobertura`.

O Núcleo não conhece o Frete: a tela de quem paga, com a conferência de quem pode, é `rota.frete.patrocinio`.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, date_diff, flt, getdate

from rota.nucleo import adaptadores, auditoria, avisos, formatos, papel_ativo
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import com_operadora
from rota.nucleo.plano import asaas, cobertura
from rota.nucleo.plano.assinatura import abrir, encerrar as encerrar_assinatura, garantir_cliente
from rota.nucleo.plano.avisos import avisar_cobranca
from rota.nucleo.plano.ciclo import ABERTAS, PRAZO, da_assinatura, gravar_cobranca, inicio_do_periodo, ligada, meses, renovacao
from rota.nucleo.plano.cobertura import COBERTURA, PATROCINADOR
from rota.nucleo.plano.valor import atualizar_valor, cadeia_de_repasse, precos, valor_anual, valor_mensal

DIAS_ENTRE_CONVITES = 30  # do mesmo patrocinador à mesma pessoa, depois de um convite retirado ou recusado
TENTATIVAS = 3
PAROU = "O patrocinador parou"
CONVITE = "Alguém quer pagar o seu plano"
COMECOU = "O seu plano está pago"
ATRASOU = "Quem paga o seu plano está em atraso"
ACABOU = "A cobertura do seu plano acabou"
JA_COBERTO = "Você já tem quem pague o seu plano. Saia desse patrocínio antes de aceitar outro."
JA_ASSINADO = (
	"Cancele primeiro o plano que você assinou, aqui na tela Plano, para não pagar duas vezes. "
	"O patrocínio começa depois do período que você já pagou."
)


# --- quem paga (a tela e a conferência de quem pode ficam em rota.frete.patrocinio) ---


def patrocinador(quem, email=None):
	"""O Patrocinador de `quem` ({"entidade": ...} ou {"empresa": ...}); com `email`, cria se ainda não há."""
	achado = frappe.db.get_value(PATROCINADOR, quem)
	if achado or not email:
		return achado
	return frappe.get_doc({"doctype": PATROCINADOR, **quem, "email": email}).insert(ignore_permissions=True).name


def convidar(p, ciclo, **alvo):
	"""`alvo`: caminhoneiro=... (o membro da Entidade) ou cnpj=... (o que a Empresa digitou). Responde igual exista ou
	não a conta, e tenha ela ou não quem pague: quem convida não descobre nada antes do aceite. `ciclo` só vale enquanto
	ele não tem assinatura; depois segue o que já paga."""
	a = cobertura.assinatura(p)
	if cobertura.vencidas(a):
		frappe.throw(_("Pague primeiro a cobrança vencida."))
	antes = frappe.db.get_value(COBERTURA, {"patrocinador": p, **alvo}, ["name", "situacao", "modified"], as_dict=True, order_by="creation desc")
	if antes and antes.situacao in ("Convidada", "Ativa"):
		frappe.throw(_("Você já convidou esta pessoa."))
	if antes and antes.situacao == "Recusada" and date_diff(getdate(), antes.modified) < DIAS_ENTRE_CONVITES:
		volta = add_days(getdate(antes.modified), DIAS_ENTRE_CONVITES)
		frappe.throw(_("Esta pessoa recusou o seu convite. Você pode convidar de novo a partir de {0}.").format(formatos.data(volta)))
	if not (a and a.situacao == "Assinada"):
		frappe.db.set_value(PATROCINADOR, p, "ciclo", ciclo)
	if antes and antes.situacao == "Retirada":  # o mesmo convite volta para a tela dela, sem outro e-mail
		frappe.db.set_value(COBERTURA, antes.name, "situacao", "Convidada")
		return
	if antes and antes.situacao == "Recusada":
		frappe.db.delete(COBERTURA, {"name": antes.name})
	c = frappe.get_doc({"doctype": COBERTURA, "patrocinador": p, **alvo}).insert(ignore_permissions=True)
	auditoria.registrar("Convite de patrocínio do plano", documento=c)
	tac = alvo.get("caminhoneiro")
	if not tac and (emitente := frappe.db.get_value("Assinatura", {"cnpj": alvo["cnpj"]}, "emitente")):
		tac = cobertura.tac_da(frappe._dict(emitente=emitente))
	if tac:
		_avisar(tac, f"patrocinio-convite:{c.name}", CONVITE, _("Você recebeu um convite para ter o plano pago por outra pessoa. Veja de quem é na tela Plano do app e escolha se aceita."))


def parar(p, qual):
	"""Quem paga desiste. O convite some; a Cobertura vai até o fim do que está pago. A última em até 7 dias da assinatura
	é a desistência dela: o Asaas devolve o que foi pago, e a cobertura acaba hoje."""
	c = frappe.db.get_value(COBERTURA, {"name": qual, "patrocinador": p}, ["name", "situacao"], as_dict=True)
	if not c:
		frappe.throw(_("Patrocínio não encontrado."), frappe.DoesNotExistError)
	if c.situacao == "Convidada":
		frappe.db.set_value(COBERTURA, c.name, "situacao", "Retirada")
	elif c.situacao == "Ativa":
		encerrar(c.name, PAROU, avisa=False)
		fim = frappe.db.get_value(COBERTURA, c.name, "fim")
		acertar(p)
		c = frappe.get_doc(COBERTURA, c.name)
		if c.fim == fim:  # se mudou, foi a devolução, e `_devolvido` já avisou
			_avisar_o_fim(c)


# --- o patrocinado, na tela Plano ---


def aceitar(a, convite):
	acertar(_travado(_aceitar, a, convite))


def _aceitar(a, convite):
	c = _convite(a, convite)
	if a.situacao == "Assinada":
		frappe.throw(_(JA_ASSINADO))
	# Lê com trava: dois aceites ao mesmo tempo não viram dois pagadores.
	if any(x.situacao == "Ativa" for x in cobertura.do_cnpj(a.cnpj, for_update=True)):
		frappe.throw(_(JA_COBERTO))
	if cobertura.vencidas(cobertura.assinatura(c.patrocinador)):
		frappe.throw(_("Este patrocínio não pode começar agora. Fale com quem convidou você."))
	c.update({"situacao": "Ativa", "inicio": _inicio(a), "cnpj": a.cnpj, "caminhoneiro": cobertura.tac_da(a)})
	c.save(ignore_permissions=True)
	auditoria.registrar("Patrocínio do plano aceito", mudanca={"inicio": c.inicio}, documento=c)
	return c.patrocinador


def recusar(a, convite):
	c = _convite(a, convite)
	c.situacao = "Recusada"
	c.save(ignore_permissions=True)
	auditoria.registrar("Patrocínio do plano recusado", documento=c)


def sair(a, motivo="O patrocinado saiu"):
	"""Ele saiu, ou assinou o próprio plano. Não leva a dívida de quem pagava."""
	if c := cobertura.ativa(a.cnpj):
		encerrar(c.name, motivo, avisa=False)
		acertar(c.patrocinador)
	return bool(c)


def _convite(a, convite):
	tac = cobertura.tac_da(a)
	if not tac or convite not in [c.name for c in cobertura.convites(a, tac)]:
		frappe.throw(_("Convite não encontrado."), frappe.DoesNotExistError)
	return frappe.get_doc(COBERTURA, convite, for_update=True)


def _inicio(a):
	"""O primeiro dia que o patrocinador paga: nem o teste grátis, nem o que ele ou outro já pagou."""
	return max(getdate(), *(add_days(getdate(d), 1) for d in (a.teste_ate, a.emite_ate, cobertura.fim(a.cnpj)) if d))


# --- a cobrança ---


def acertar(p):
	"""Leva ao Asaas o que mudou. Não desfaz o aceite nem a saída se o Asaas não responder: o job diário tenta de novo."""
	try:
		while _travado(_um_passo, p):
			pass
	except Exception:
		frappe.db.rollback()
		frappe.clear_last_message()
		frappe.log_error(f"Patrocínio: {p} não foi acertado no Asaas")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o registro do erro


def _travado(acao, *args):
	"""Roda `acao` numa transação só dela e grava. Se outra mudou a mesma linha no meio, ou incluiu um Evento de Auditoria
	(erro 1020 do MariaDB), tenta de novo, como `rota.frete.contratacao._travado`."""
	for tentativa in range(TENTATIVAS):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # começa outra transação
		try:
			resposta = acao(*args)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o passo está feito, às vezes também no Asaas
			return resposta
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			if tentativa == TENTATIVAS - 1:
				raise


def _um_passo(p):
	"""Faz o próximo passo que falta e diz se pode haver outro."""
	frappe.db.sql("select name from `tabPatrocinador` where name = %s for update", p)
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	a = cobertura.assinatura(p, for_update=True)
	ativas = [frappe.get_doc(COBERTURA, n) for n in frappe.get_all(COBERTURA, {"patrocinador": p, "situacao": "Ativa"}, pluck="name", order_by="creation asc")]
	for x in a.cobrancas if a else []:
		if x.situacao in ABERTAS and _entrada_sem_dono(x):
			asaas.adaptador(a).remover(x.cobranca)
			x.situacao = "Removida"
			a.save(ignore_permissions=True)
			return True
	assinada = a and a.situacao == "Assinada"
	if assinada and not (ativas and a.asaas_assinatura):
		ultimo = frappe.db.get_value(COBERTURA, {"patrocinador": p, "situacao": "Encerrada"}, "motivo", order_by="modified desc")
		encerrar_assinatura(a.name, devolucao=ultimo == PAROU)
		_devolvido(p)
		return True
	if not ativas or not ligada(config):
		return False
	if not assinada:
		if a and a.asaas_cliente:
			_assinar(p, a, ativas, config)
		else:
			_criar_cliente(p, a)
		return True
	if any(_entrar(a, c, config) for c in ativas if not c.entra_em):
		return True
	atualizar_valor(a)
	for x in a.cobrancas:
		if x.situacao == "Pendente" and da_assinatura(x, a) and getdate(x.vencimento) >= getdate():
			x.valor = a.valor  # o que o Asaas passou a cobrar nela; `pagou` confere
	a.save(ignore_permissions=True)
	return False


def _entrada_sem_dono(x):
	"""A entrada de quem já saiu, ou a que venceu de vez com a pessoa já coberta pela cobrança única: não pausa a dos outros."""
	c = frappe.db.get_value(COBERTURA, {"cobranca": x.cobranca}, ["situacao", "pago_desde"], as_dict=True)
	return c and (c.situacao == "Encerrada" or (c.pago_desde and date_diff(getdate(), x.vencimento) > PRAZO))


def _criar_cliente(p, a):
	a = a or frappe.get_doc({"doctype": "Assinatura", "patrocinador": p, "situacao": "Cancelada"}).insert(ignore_permissions=True)
	d = frappe.db.get_value(PATROCINADOR, p, ["entidade", "empresa", "email"], as_dict=True)
	cnpj = frappe.db.get_value("Entidade", d.entidade, "cnpj") if d.entidade else frappe.db.get_value("Empresa", d.empresa, "cnpj")
	garantir_cliente(a, cobertura.nome(p), cnpj, d.email)


def _assinar(p, a, ativas, config):
	"""A primeira cobrança vence no dia em que o primeiro deles precisa; os outros entram nela ou depois, em `_entrar`."""
	inicios = {c.name: _inicio(_do_patrocinado(c)) for c in ativas}
	vencimento = min(inicios.values())
	for c in ativas:
		entra = vencimento if inicios[c.name] == vencimento else None
		c.db_set({"inicio": inicios[c.name], "entra_em": entra})
	abrir(a, frappe.db.get_value(PATROCINADOR, p, "ciclo"), vencimento, config)
	for x in a.cobrancas:
		if da_assinatura(x, a):
			avisar_cobranca(a.name, x.cobranca)


def _entrar(a, c, config):
	"""Põe `c` na cobrança única da próxima renovação e cobra agora os dias até lá. Devolve se entrou."""
	deste = _do_patrocinado(c)
	inicio, entra = _inicio(deste), renovacao(a)
	if not entra or entra < getdate() or inicio > entra:
		return False  # renovação atrasada, ou ainda no teste grátis quando ela chegar: o job diário volta aqui
	if inicio < entra:
		periodo = _por_periodo(a, deste, config)
		pagos = [inicio_do_periodo(x) for x in a.cobrancas if x.situacao == "Paga" and da_assinatura(x, a)]
		comeco = max(pagos, default=add_months(entra, -meses(a)))  # o do período de agora, que nem sempre é um mês antes: 31/1 e 28/2
		valor = flt(periodo * date_diff(entra, inicio) / date_diff(entra, comeco), 2)
		while valor < flt(config.asaas_valor_minimo):  # o Asaas não aceita: já paga junto o período seguinte
			valor, entra = valor + periodo, add_months(entra, meses(a))
		descricao = com_operadora(_("Plano Nota Fácil Caminhoneiro: entrada no patrocínio até a renovação"))
		# shortcut: se ele sair antes de o job refazer uma resposta perdida, a cobrança fica só no Asaas (referência: a Cobertura).
		api = asaas.adaptador(a)
		criada = api.da_referencia(c.name) or api.avulsa(
			a.asaas_cliente, valor, inicio, descricao, c.name, cadeia_de_repasse(deste)
		)
		c.cobranca, inicio = criada["id"], getdate(criada["vencimento"])
		gravar_cobranca(a, criada)
		a.save(ignore_permissions=True)
		auditoria.registrar("Entrada no patrocínio cobrada", mudanca={"valor": criada["valor"], "vencimento": inicio}, documento=a)
	c.update({"inicio": inicio, "entra_em": entra})
	c.save(ignore_permissions=True)
	if c.cobranca:
		if criada["situacao"] == "Paga":
			pagou(a, c.cobranca)
		else:
			avisar_cobranca(a.name, c.cobranca)
	return True


def _por_periodo(a, do_patrocinado, config):
	config = precos(a, config)
	mes = valor_mensal(do_patrocinado, config)[0]
	return mes if a.ciclo == "Mensal" else valor_anual(mes, config)


def pagou(a, cobranca, esperado=0):
	"""Sem pagamento, sem cobertura: aqui ela começa ou anda. `esperado` é o que a cobrança única devia trazer."""
	x = next(x for x in a.cobrancas if x.cobranca == cobranca)
	if not da_assinatura(x, a):
		for c in _ativas(a, {"cobranca": cobranca}):
			_cobrir(c, c.inicio, add_days(getdate(c.entra_em), -1))
		return
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	desde = inicio_do_periodo(x)
	sobra = flt(x.valor)
	for c in sorted(_ativas(a, {"entra_em": ["<=", desde]}), key=lambda c: not c.pago_desde):
		sobra -= _por_periodo(a, _do_patrocinado(c), config)
		if flt(x.valor, 2) < flt(esperado, 2) and not c.pago_desde and sobra < -0.05:
			# Paga antes de o Asaas somar quem acabou de aceitar: quem não coube ganha a cobrança de entrada, no job diário.
			c.db_set("entra_em", None)
		else:
			_cobrir(c, desde, add_days(add_months(desde, meses(a)), -1))


def _cobrir(c, desde, ate):
	comeca = not c.pago_desde
	c.db_set({"pago_desde": c.pago_desde or desde, "pago_ate": max(getdate(ate), getdate(c.pago_ate or ate)), "aviso": None})
	if comeca:
		_avisar(c.caminhoneiro, f"patrocinio-comecou:{c.name}", COMECOU, _("O seu plano está pago por outra pessoa a partir de {0}. Você pode emitir. Veja de quem é na tela Plano do app.").format(formatos.data(desde)))


def _ativas(a, filtros):
	nomes = frappe.get_all(COBERTURA, {"patrocinador": a.patrocinador, "situacao": "Ativa", **filtros}, pluck="name", order_by="creation asc")
	return [c for c in (frappe.get_doc(COBERTURA, n) for n in nomes) if c.entra_em]


def _do_patrocinado(c):
	return frappe.get_doc("Assinatura", {"cnpj": c.cnpj})


# --- o fim ---


def encerrar(nome, motivo, avisa=True):
	"""Vale até o fim do que está pago; na renovação atrasada, até hoje ou o 7º dia. O que nunca foi pago acaba sem cobrir."""
	c = frappe.get_doc(COBERTURA, nome, for_update=True)
	if c.situacao != "Ativa":
		return
	fim = max(getdate(c.pago_ate), min(getdate(), cobertura.ultimo_dia(c) or getdate())) if c.pago_desde else None
	c.update({"situacao": "Encerrada", "fim": fim, "motivo": motivo})
	c.save(ignore_permissions=True)
	auditoria.registrar("Patrocínio do plano acabou", mudanca={"fim": fim}, documento=c)
	if avisa:
		_avisar_o_fim(c)


def _avisar_o_fim(c):
	if not c.fim:
		texto = _("O pagamento do seu plano por outra pessoa não foi feito, e a cobertura não começou. Para emitir, assine o seu próprio plano na tela Plano.")
	else:
		texto = _(
			"A cobertura do seu plano vai até {0}. Para não parar de emitir, assine o seu próprio plano na tela Plano até {1}. "
			"Você não paga nada do que ficou em aberto por quem pagava."
		).format(formatos.data(c.fim), formatos.data(cobertura.assumir_ate(c, getdate(c.fim))))
	_avisar(c.caminhoneiro, f"patrocinio-fim:{c.name}:{c.fim}", ACABOU, texto)


def _devolvido(p):
	"""Devolvido o dinheiro, acaba hoje o que ele cobria. Sem devolução, fica até o fim do que está pago."""
	a = cobertura.assinatura(p)
	if a.emite_ate or not any(x.situacao in ("Devolução pedida", "Devolvida") for x in a.cobrancas):
		return
	for n in frappe.get_all(COBERTURA, {"patrocinador": p, "situacao": "Encerrada", "fim": [">", getdate()]}, pluck="name"):
		c = frappe.get_doc(COBERTURA, n)
		c.db_set({"fim": getdate(), "pago_ate": getdate()})
		_avisar_o_fim(c)


def acabou_no_asaas(a):
	"""A equipe removeu a assinatura no painel do Asaas: o que está pago segue até o fim."""
	for n in frappe.get_all(COBERTURA, {"patrocinador": a.patrocinador or "-", "situacao": "Ativa"}, pluck="name"):
		encerrar(n, "A assinatura acabou no Asaas")


def perdeu_o_beneficio(caminhoneiro, entidade):
	"""O Frete chama quando a situação dele na Entidade muda. `entidade`: a que ainda o beneficia, ou None.
	Acaba o que outra Entidade pagava; o que uma Empresa paga não tem nada com isso. O Asaas fica para o job diário: aqui
	quem chama está no meio de uma gravação."""
	for c in frappe.get_all(COBERTURA, {"caminhoneiro": caminhoneiro, "situacao": ["in", ("Convidada", "Ativa")]}, ["name", "patrocinador", "situacao"]):
		paga = frappe.db.get_value(PATROCINADOR, c.patrocinador, "entidade")
		if not paga or paga == entidade:
			continue
		if c.situacao == "Ativa":
			encerrar(c.name, "Os benefícios da Entidade acabaram")
		else:
			frappe.db.delete(COBERTURA, {"name": c.name})


def ao_excluir_conta(pessoa):
	"""O patrocinado que sai: a Cobertura acaba e fica sem CPF, CNPJ nem nome, só com as datas e o valor. Quem administra a
	Entidade ou a Empresa que paga pode sair: quem paga é ela, e a cobertura segue."""
	for caminhoneiro in frappe.get_all("Caminhoneiro", {"pessoa": pessoa.name}, pluck="name"):
		seus = papel_ativo.emitentes_do_caminhoneiro(pessoa.name, cnpj=["is", "set"])
		cnpjs = frappe.get_all("Emitente", {"name": ["in", [*seus, ""]]}, pluck="cnpj")
		dele = {"caminhoneiro": caminhoneiro, "cnpj": ["in", [*cnpjs, "-"]]}
		pagam = set()
		for c in frappe.get_all(COBERTURA, or_filters=dele, fields=["name", "patrocinador", "situacao"]):
			if c.situacao not in ("Ativa", "Encerrada"):
				frappe.db.delete(COBERTURA, {"name": c.name})
				continue
			encerrar(c.name, "Conta excluída", avisa=False)
			frappe.db.set_value(COBERTURA, c.name, {"caminhoneiro": None, "cnpj": None})
			pagam.add(c.patrocinador)
		for p in pagam:
			acertar(p)
	if pessoa.email:
		frappe.db.set_value(PATROCINADOR, {"email": pessoa.email}, "email", None)


# --- o job diário ---


def diario():
	"""Antes da conferência de cada Assinatura (`plano.diario`): os avisos e o fim por falta de pagamento, e o que ficou para
	trás no Asaas."""
	com_gente = frappe.get_all(COBERTURA, {"situacao": "Ativa"}, pluck="patrocinador")
	assinadas = frappe.get_all("Assinatura", {"patrocinador": ["is", "set"], "situacao": "Assinada"}, pluck="patrocinador")
	for p in {*com_gente, *assinadas}:
		try:
			for n in frappe.get_all(COBERTURA, {"patrocinador": p, "situacao": "Ativa"}, pluck="name"):
				_conferir_atraso(frappe.get_doc(COBERTURA, n))
			acertar(p)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(f"Plano: conferência diária do patrocinador {p}")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # um patrocinador com problema não desfaz os outros
	# O convite retirado ou recusado só fica para segurar o próximo; depois do intervalo, o CNPJ sai.
	frappe.db.delete(COBERTURA, {"situacao": ["in", ("Retirada", "Recusada")], "modified": ["<", add_days(getdate(), -DIAS_ENTRE_CONVITES)]})


def _conferir_atraso(c):
	if not (venceu := cobertura.venceu_em(c)):
		return
	ate = cobertura.ultimo_dia(c)
	if getdate() > (cobertura.assumir_ate(c, ate) if c.pago_desde else ate):
		encerrar(c.name, "O patrocinador não pagou", avisa=not cobertura.mes_inteiro(c))  # com mês inteiro, já foi avisado no 8º dia
		return
	if not c.pago_desde:
		return
	if getdate() > ate:
		chave, assunto = f"assumir {venceu}", ACABOU
		texto = _(
			"A cobertura do seu plano acabou em {0}. Para não parar de emitir, assine o seu próprio plano na tela Plano até {1}. "
			"Você não paga nada do que ficou em aberto por quem pagava."
		).format(formatos.data(ate), formatos.data(cobertura.assumir_ate(c, ate)))
	else:
		chave, assunto = f"atraso {venceu}", ATRASOU
		partes = [_("Quem paga o seu plano está com a cobrança em atraso. Até {0} nada muda para você.").format(formatos.data(ate))]
		if cobertura.mes_inteiro(c):
			partes.append(
				_("Se não for paga até lá, você tem até {0} para assinar o seu próprio plano sem parar de emitir.").format(formatos.data(cobertura.assumir_ate(c, ate)))
			)
		else:
			partes.append(_("Se não for paga até lá, assine o seu próprio plano na tela Plano para não parar de emitir."))
		texto = " ".join(partes)
	if c.aviso != chave:
		_avisar(c.caminhoneiro, f"patrocinio-atraso:{c.name}:{chave}", assunto, texto)
		c.db_set("aviso", chave)


# --- os avisos ---


def _avisar(caminhoneiro, ocasiao, assunto, texto):
	"""Ao TAC, sem dizer quem paga."""
	avisos.avisar([papel_ativo.do_caminhoneiro(caminhoneiro)], "plano", ocasiao, _(assunto), texto, tela="plano")


# --- o que quem paga vê ---


def do_patrocinador(p):
	"""De cada pessoa, o nome e até quando está coberta (GLOSSARY, Patrocinador). As cobranças vão sem nome: o valor de cada
	um diria quantos caminhões ele tem. Antes do aceite, a Empresa vê só o CNPJ que ela mesma digitou."""
	a = p and cobertura.assinatura(p)
	assinada = bool(a and a.situacao == "Assinada")
	venceu = min((getdate(x.vencimento) for x in cobertura.vencidas(a)), default=None)
	pessoas = []
	for c in frappe.get_all(COBERTURA, {"patrocinador": p or "-", "situacao": ["!=", "Retirada"]}, "*", order_by="creation asc"):
		if c.situacao == "Encerrada" and (not c.fim or c.fim < getdate()):
			continue
		pessoas.append(
			{
				"name": c.name, "nome": _nome(c), "situacao": c.situacao, "pago": bool(c.pago_desde),
				"inicio": c.pago_desde or c.inicio, "fim": c.fim if c.situacao == "Encerrada" else c.pago_ate,
			}
		)  # fmt: skip
	return {
		"pessoas": pessoas,
		"ciclo": a.ciclo if assinada else frappe.db.get_value(PATROCINADOR, p, "ciclo") if p else None,
		"assinada": assinada,
		"valor": a.valor if assinada else None,
		"renovacao": renovacao(a) if assinada else None,
		"venceu_em": venceu,
		"cobrancas": [
			{
				"vencimento": x.vencimento, "valor": x.valor, "situacao": x.situacao,
				"link": x.link if x.situacao in ABERTAS else None, "devolucao_link": x.devolucao_link,
			}
			for x in sorted(a.cobrancas if a else [], key=lambda x: getdate(x.vencimento), reverse=True)
		],
	}  # fmt: skip


def _nome(c):
	if c.caminhoneiro:
		return frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "nome")
	return f"CNPJ {formatos.documento(c.cnpj)}" if c.cnpj else _("Conta excluída")
