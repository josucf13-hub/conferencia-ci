"""A Nota do Frete (#101): montada no Liberado da coleta, com o que foi contratado, e acompanhada até o trajeto.

O Frete só prepara e lê. Quem emite, cancela, encerra e corrige é o Emitente, na tela da Nota, no aparelho dele
(ADR 0009). A Viagem guarda a referência da Nota e o último retrato dela; o que vale é sempre o que o Emissor diz agora.

Com várias Paradas (#115), a Viagem tem uma Nota por estado de coleta, com as entregas de fora, e uma para cada entrega dentro
da cidade, todas com o mesmo CIOT. Elas saem por etapa: em cada cidade, com o que o caminhão carregou nela.

Na Carga dividida (#117) as entregas das duas Empresas vão na mesma Nota, porque a SEFAZ aceita um MDF-e só por caminhão e estado de
entrega. As duas Viagens guardam a mesma referência, e cada uma só lê os CT-e pagos pela contratante dela (`divisao.grupos`).
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, now_datetime

from rota.emissor import por_referencia
from rota.emissor.doctype.nota.nota import EDITAVEL, VALE_PEDAGIO
from rota.frete import atribuicao, carga as cargas, contratado, dividida, divisao, estadia, fiscalizacao, papel, repassado, repasse
from rota.frete.contratacao import VIAGEM, _avisar, _gravar, _rota, _travado, _travar, ciots, faltam, travar_com_o_filho
from rota.frete.doctype.viagem.viagem import ENCERRADAS
from rota.frete.pagamento import conta_de
from rota.nucleo import auditoria, jobs, produtor

FRETE = "Frete"
TOMA = {"Remetente": "0", "Destinatário": "3"}  # os demais entram como Tomador (4), com o nome e o endereço de quem contratou
DEVOLUCAO = "Esta carga está voltando porque o destinatário recusou. Antes de emitir, pergunte ao seu contador qual NF-e acompanha a volta."  # (#111)
NAO_MONTOU = "Nota do Frete não montada"
SEPARE = "Separe as chaves das NF-e e o número da averbação do seguro, que a seguradora dá depois do CT-e e antes do MDF-e. Sem ele o MDF-e não sai."
REDESPACHO = "Esta carga vem de outro caminhão, que parou na estrada. Antes de emitir, pergunte ao seu contador se é redespacho: o app emite o CT-e como transporte normal."
PEDIDA, NA_NOTA = "Pedida", "Na Nota"  # Viagem.troca: o MDF-e do caminhão que assumiu na estrada (#110)
SEPARE_AS_NFE = "Separe as chaves das NF-e. O seguro da carga é da Transportadora, e ela emite o CT-e dela antes do seu."  # (#114)


# --- montar ---


@frappe.whitelist(methods=["POST"])
def montar(viagem: str):
	"""Quem leva a Carga pede a Nota: a que não saiu no Liberado, ou outra no lugar da cancelada. O Motorista também
	pede (#112), mas quem confere e emite é quem tem o caminhão."""
	eu = papel.ativo_ou_motorista()
	v = papel.achar(VIAGEM, viagem)
	emito = v and (v.caminhoneiro == eu.caminhoneiro if eu.caminhoneiro else bool(eu.empresa) and v.transportadora == eu.empresa)
	if not v or not (emito or atribuicao.dirige_agora(v)):
		frappe.throw(_("Só quem leva esta Carga faz isto."), frappe.PermissionError)
	if v.situacao != "Carregado":
		frappe.throw(_("A Nota fica pronta quando o caminhão é liberado na coleta."))
	f = frappe.get_doc(FRETE, v.frete)
	if falta := _faltam(f):
		quem = _("Quem informa é a Empresa que contratou.") if f.carga else _("Peça a quem contratou e informe no app.")
		frappe.throw(_("Falta {0} para montar a Nota. {1}").format(" e ".join(falta), quem))
	if not _emite(f):
		frappe.throw(_("Para emitir por aqui, termine o seu cadastro de emissão. No Frete externo o documento é opcional no app."))
	_montar_e_avisar(v, outra=True)
	if o := dividida.outra_viagem(v, andando=True):  # a Nota cancelada era das duas (#117)
		_montar_e_avisar(o, outra=True)
	repasse.ligar(v.frete)
	v.reload()
	return retrato(v, dele=True) if emito else para_o_motorista(v)


def montar_de_novo(frete):
	"""A outra carga do caminhão foi cancelada, e a Nota que era das duas caiu junto (#117): sai outra, só com esta."""
	v = frappe.get_doc(VIAGEM, {"frete": frete})
	if v.situacao == "Carregado":
		_sem_derrubar(frete, lambda: _montar_e_avisar(v, outra=True))


def montar_se_der(frete):
	"""Depois do Liberado na coleta e do que faltava no Frete. O erro fica no Error Log: a prova já está gravada, a
	tela oferece montar de novo e o job tenta a cada 5 minutos. No repasse (#114), a da Transportadora vem antes."""
	if pai := repassado.pai_de(frete):
		montar_se_der(pai)
	v = frappe.db.get_value(VIAGEM, {"frete": frete}, ["name", "carga", "frete", "situacao", "nota_referencia", "troca"], as_dict=True)
	if v and v.troca == PEDIDA:
		_sem_derrubar(frete, lambda: _refazer_e_avisar(v))
	if v and v.situacao == "Carregado" and v.nota_referencia:
		repasse.levar_ela_mesma(v)
	if not v or v.situacao != "Carregado":
		return
	f = frappe.get_doc(FRETE, frete)
	if (v.nota_referencia and not f.divisao) or _faltam(f) or not _emite(f):  # com várias Paradas, a outra cidade ainda entra (#115)
		return
	_sem_derrubar(frete, lambda: (_montar_e_avisar(v), repasse.ligar(frete)))
	if (o := dividida.outra_viagem(v, andando=True)) and o.situacao == "Carregado" and not o.nota_referencia:  # esperava esta coleta, na mesma cidade (#117)
		_sem_derrubar(o.frete, lambda: _montar_e_avisar(o))


def _sem_derrubar(frete, acao):
	try:
		acao()
	except Exception:
		frappe.db.rollback()
		frappe.clear_last_message()
		titulo = f"{NAO_MONTOU}: {frete}"
		if not frappe.db.exists("Error Log", {"method": titulo, "creation": [">", add_days(now_datetime(), -1)]}):
			frappe.log_error(titulo)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o rollback de quem chama não leva o registro do erro


def _faltam(f):
	"""O CIOT e o Vale-Pedágio da Nota: no Frete repassado (#114), os do filho."""
	filho = repassado.filho_de(f.name)
	return faltam(frappe.get_doc(FRETE, filho) if filho else f)


def _emite(f):
	"""O Frete externo (#107) se registra também sem cadastro de emissão; o do app só fecha com ele."""
	return bool(f.carga or contratado.emitente(f))


def _montar_e_avisar(v, outra=False):
	if f := _travado(_montar, v.name, cargas.chave(v), outra):
		_avisar(
			contratado.pessoas_que_emitem(f), "documento", f"nota-pronta:{f.flags.nota_referencia}", _("A Nota está pronta para conferir"),
			_("O caminhão do Frete de {0} foi liberado na coleta, e a Nota está pronta no app com o que foi contratado. Confira e toque em Emitir. O caminhão só segue com os documentos autorizados.").format(_rota(_carga(v)))
			+ " " + _(SEPARE_AS_NFE if f.frete_pai else SEPARE)
			+ (" " + _(REDESPACHO) if f.carga and frappe.db.get_value(cargas.DOCTYPE, f.carga, "transbordo_de") else "")
			+ (" " + _("São {0} Notas nesta Viagem, com o mesmo CIOT. Emita cada uma.").format(f.flags.notas) if f.flags.notas > 1 else "")
			+ (" " + _(DEVOLUCAO) if f.carga and frappe.db.get_value(cargas.DOCTYPE, f.carga, "devolucao_de") else ""), tela=f"frete/viagem?f={f.name}",
		)  # fmt: skip


def _refazer_e_avisar(v):
	if (f := _travado(_refazer, v.name, cargas.chave(v))) and f.flags.destino:  # a carga recusada vai para outro município (#111)
		_avisar(
			contratado.pessoas_que_emitem(f), "documento", f"mdfe-da-recusa:{f.flags.nota_referencia}", _("Emita o MDF-e do novo destino"),
			_("A carga recusada do Frete de {0} vai para {1}. A Nota já está com o destino novo. Abra a Nota, confira com a seguradora se a averbação continua valendo e toque em Emitir. O CT-e continua o mesmo, e o caminhão só é liberado com o MDF-e novo autorizado.").format(_rota(_carga(v)), "{municipio}/{uf}".format(**f.flags.destino)), tela=f"frete/viagem?f={f.name}",
		)  # fmt: skip
	elif f:
		_avisar(
			contratado.pessoas_que_emitem(f), "documento", f"mdfe-novo:{f.flags.nota_referencia}:{f.flags.ciot}", _("Emita o MDF-e do caminhão novo"),
			_("O caminhão do Frete de {0} mudou no caminho. A Nota já está com o caminhão e o CIOT novos. Abra a Nota, confira com a seguradora se a averbação continua valendo e toque em Emitir. O CT-e continua o mesmo, e a carga só segue com o MDF-e novo autorizado.").format(_rota(_carga(v))), tela=f"frete/viagem?f={f.name}",
		)  # fmt: skip


def _refazer(viagem, carga):
	"""Trocou de caminhão na estrada (#110): com o MDF-e antigo encerrado, o CIOT e o Vale-Pedágio do novo, a mesma Nota passa
	a esperar outro MDF-e. Devolve o Frete da Nota que o emite, ou None se ainda falta algo ou se já foi."""
	_travar(carga)
	v = frappe.get_doc(VIAGEM, viagem)
	f = frappe.get_doc(FRETE, v.frete)
	if v.troca != PEDIDA or v.situacao in ENCERRADAS or not v.nota_referencia or _faltam(f):
		return None
	dona = repassado.outra_viagem(v) if f.frete_pai and not f.mdfe_de_quem_leva else v  # no repasse, um dos dois emite (#114)
	from rota.frete import carga_recusada  # importa este módulo

	destinos, f = carga_recusada.descargas(v), frappe.get_doc(FRETE, dona.frete)
	if dona is not v:  # a Parada do TAC pode ter outra ordem na Viagem dela (#110)
		destinos = {p.ordem: destinos[q.ordem] for p, q in repassado.pares(dona, v) if q.ordem in destinos}
	levar, entregues, notas = quem_leva(f, dona), {p.ordem for p in dona.paradas if p.tipo == "Entrega" and p.saiu_em}, []
	for linhas, nota in _notas(dona):
		ordens = [x.entrega.ordem for x in linhas]
		# No externo (#107) o caminhão pode ter saído com a carga recusada: ela segue a bordo até o MDF-e encerrar no destino novo.
		a_bordo = set() if v.carga else {x.entrega.ordem for x in linhas if (d := destinos.get(x.entrega.ordem)) and d["cod_mun"] not in (x.entrega.cod_mun, nota["encerrado_em"])}
		feitas = entregues - a_bordo
		if nota["na_cidade"] or set(ordens) <= feitas:
			continue
		# Com várias Notas (#115), a carga recusada só mexe na dela; o caminhão que mudou, em todas.
		if destinos and not set(ordens) & set(destinos) and nota["mdfe_aberto"] and nota["veiculo"] == levar["veiculo"]:
			continue
		if nota["situacao"] not in EDITAVEL and (nota["situacao"] not in ("Encerrada", "Só CT-e autorizado") or nota["mdfe_aberto"]):
			return None
		notas.append((nota, dict(zip(divisao.grupos(dona, nota), ordens)), feitas))
	emitem = []
	for nota, grupos, feitas in notas:
		if nota["situacao"] in EDITAVEL:  # no externo (#107) o caminhão sai sem a Nota emitida
			emite = por_referencia.informar(nota["referencia"], **levar)
		else:
			emite = por_referencia.refazer_mdfe(
				nota["referencia"], entregues=[*(g for g, ordem in grupos.items() if ordem in feitas), *_entregues_da_outra(dona, nota)], descargas={g: destinos[ordem] for g, ordem in grupos.items() if ordem in destinos},
				**{c: levar[c] for c in por_referencia.DO_MDFE_NOVO if c in levar},
			)  # fmt: skip
		emitem += [nota["referencia"]] if emite else []
	v.troca = NA_NOTA
	_retratar(v)
	_gravar(v)
	f.flags.update({"nota_referencia": next(iter(emitem), None), "destino": next(iter(destinos.values()), None), "ciot": levar.get("ciot_referencia") or levar.get("ciot")})
	return f if emitem else None


def ja_entregues(v, nota):
	"""Os grupos desta Nota que a Viagem já entregou: não vão no MDF-e novo."""
	feitas = _entregou(v)
	return [g for linhas, n in _notas(v) if n["nota"] == nota["nota"] for g, x in zip(divisao.grupos(v, n), linhas) if x.entrega.name in feitas] if feitas else []


def _entregou(v):
	return {p.parada for p in v.paradas if p.tipo == "Entrega" and p.saiu_em}


def _entregues_da_outra(v, nota):
	"""Os grupos que a outra Viagem da Carga dividida (#117) já entregou nesta Nota."""
	o = dividida.outra_viagem(v)
	return ja_entregues(o, nota) if o else []


def pedir_outro_mdfe(viagem, carga):
	"""O mesmo caminhão foi consertado, mas o MDF-e já tinha sido encerrado: a Nota espera outro, com os mesmos dados (#110)."""
	_travar(carga)
	v = frappe.get_doc(VIAGEM, viagem)
	if v.situacao == "Interrompida" and not v.troca and not todos_os_documentos(v):
		v.troca = PEDIDA
		_gravar(v)


def _montar(viagem, carga, outra):
	"""O Frete, se montou agora, com a referência e quantas Notas a Viagem tem; None se já está tudo montado."""
	travar_com_o_filho(carga)
	v = frappe.get_doc(VIAGEM, viagem)
	f = frappe.get_doc(FRETE, v.frete)
	if v.situacao != "Carregado" or f.situacao in ("Cancelamento pendente", "Cancelado") or _faltam(f):  # (#108)
		return None
	doc = cargas.do_frete(carga)
	if any(p.situacao == "Pendente" for p in _da_ultima_cidade(v, doc)):  # ainda carrega em outro endereço desta cidade (#115)
		return None
	if _a_outra_ainda_carrega(v, doc):
		return None
	carregou, refs = _carregou(v), divisao.referencias(v)
	todas = [_montar_a_parte(v, f, n, a_bordo, len(xs) > len(a_bordo), refs[n - 1] if n <= len(refs) else None, outra) for n, xs in enumerate(partes(f, doc), 1) if (a_bordo := [x for x in xs if x.coleta.name in carregou])]
	feitas = [x for x in todas if x]
	if not feitas:
		return None
	_retratar(v)
	_gravar(v)
	auditoria.registrar("Nota do Frete montada", {"referencia": ", ".join(feitas)}, documento=v)
	f.flags.update({"nota_referencia": feitas[0], "notas": len(todas)})
	return f


def _montar_a_parte(v, f, parte, linhas, falta, referencia, outra):
	"""A Nota da `parte` com as `linhas` que o caminhão já carregou. A que já existe recebe as da cidade nova. Devolve o que mudou."""
	comum = not dentro_da_cidade(linhas) and dividida.com_duas(f)
	if comum:
		return _montar_na_das_duas(v, f, parte, linhas, referencia, outra)
	atual = referencia and por_referencia.ler(referencia)
	if atual and not (outra and atual["situacao"] == "Cancelada"):
		novas = linhas[max(1, atual["entregas"]):]
		if not novas or atual["situacao"] == "Cancelada":
			return None
		por_referencia.acrescentar(referencia, entregas(f, novas, estadia.para_a_nota(f, novas), **_do_pagador(_quem_paga(f, _carga(v)), produtor.documento(f.contratante))), pagamento_adiantamento=_adiantamento(f, linhas), outra_coleta=int(falta), **({"mdfe_liberado": 0} if atual["ligada"] else {}))
		return f"{referencia}:{len(linhas)}"
	numero = cint(referencia.rpartition("/")[2]) + bool(atual) if referencia else 1
	referencia = f"{f.name}/{numero}" if parte == 1 else f"{f.name}-{parte}/{numero}"
	por_referencia.criar(
		referencia, contratado.emitente(f), {**_dados(f, _carga(v), linhas), "outra_coleta": int(falta), **quem_leva(f, v, dentro_da_cidade(linhas))}, caminhoneiro=f.caminhoneiro, empresa=f.transportadora,
		plano_liberado=int(bool(f.carga)),  # o externo (#107) não exigiu plano nenhum: quem exige é a emissão, como numa Nota avulsa
	)
	_guardar_a_referencia(v, parte, referencia)
	return referencia


def _guardar_a_referencia(v, parte, referencia):
	if parte == 1:
		v.nota_referencia = referencia
	elif linha := next((x for x in v.outras_notas if x.parte == parte), None):
		linha.referencia = referencia
	else:
		v.append("outras_notas", {"parte": parte, "referencia": referencia})


def _montar_na_das_duas(v, f, parte, linhas, referencia, outra):
	"""A Nota em comum da Carga dividida (#117), uma por estado de coleta: quem carregou primeiro a cria, e a outra entra nela."""
	base, o = f"{f.dividida}-{linhas[0].coleta.uf}/", dividida.outra_viagem(v)
	referencia = max((r for r in (referencia, *(divisao.referencias(o) if o else ())) if (r or "").startswith(base)), key=lambda r: cint(r.rpartition("/")[2]), default=None)
	atual = referencia and por_referencia.ler(referencia)
	refaz = outra and atual and atual["situacao"] == "Cancelada"
	if atual and atual["situacao"] == "Cancelada" and not refaz:
		return None
	dados, novas = _dados(f, _carga(v), linhas), linhas if refaz or not atual else linhas[len(divisao.grupos(v, atual)):]
	if not novas:
		return None
	contratante, paga = dados["participantes"][0], _quem_paga(f, _carga(v))
	conta = _conta(f)
	das_duas = {
		"contratantes": [{
			"documento": contratante["documento"], "nome": contratante["nome"], "ind_ie_toma": dados["ind_ie_toma"], "forma": f.forma_de_pagamento,
			"adiantamento": dados["pagamento_adiantamento"], "prazo": f.prazo_dias_uteis,
		}],
		"participantes": [{**contratante, "papel": papel_} for papel_ in dict.fromkeys(("Tomador", paga))],
		"entregas": entregas(f, novas, estadia.para_a_nota(f, novas), tomador=contratante["documento"], **_do_pagador(paga, contratante["documento"])),
		# a forma é a de cada Empresa; a conta que a pessoa já informou na Nota fica
		**{campo: valor for campo, valor in (("pagamento_pix", conta.pix), ("pagamento_banco", conta.banco), ("pagamento_agencia", conta.agencia)) if valor},
	}  # fmt: skip
	if atual and not refaz:
		por_referencia.acrescentar(referencia, **das_duas)
	else:
		referencia = f"{base}{cint(referencia.rpartition('/')[2]) + 1 if referencia else 1}"
		por_referencia.criar(referencia, contratado.emitente(f), {**dados, **das_duas, "toma": "4", "outra_coleta": 1, **quem_leva(f, v)}, caminhoneiro=f.caminhoneiro, empresa=f.transportadora)
	_guardar_a_referencia(v, parte, referencia)
	return f"{referencia}:{f.name}:{len(linhas)}"


def sair_da_nota(v):
	"""O Frete da Carga dividida foi cancelado (#117): o que ainda não saiu na Nota em comum deixa a Nota, e ela segue com a outra."""
	o = dividida.outra_viagem(v, andando=True)
	comuns = set(divisao.referencias(o)) if o else ()
	for parte, referencia in enumerate(divisao.referencias(v), 1) if comuns else ():
		if referencia in comuns and por_referencia.retirar(referencia, produtor.documento(v.contratante)) and not divisao.grupos(v, por_referencia.ler(referencia)):
			if parte == 1:
				v.nota_referencia = None
			v.set("outras_notas", [x for x in v.outras_notas if x.parte != parte])
			_gravar(v)


def partes(f, carga):
	"""O que cada Nota da Viagem leva, em linhas de `divisao.do_frete`: as entregas de fora por estado de coleta, e cada entrega
	dentro da cidade na dela (#115). A ordem não muda depois de fechado: a parte 1 é a de `Viagem.nota_referencia`."""
	todas, notas = divisao.do_frete(f, carga), {}
	for i, x in enumerate(todas):
		notas.setdefault(i if dentro_da_cidade([x]) else x.coleta.uf, []).append(x)
	return list(notas.values())


def dentro_da_cidade(linhas):
	"""As entregas dentro da cidade ficam sozinhas na Nota delas."""
	return divisao.mesma_cidade(linhas[0].coleta, linhas[0].entrega)


def _carregou(v):
	return {p.parada for p in v.paradas if p.tipo == "Coleta" and p.saiu_em}


def _a_outra_ainda_carrega(v, carga):
	"""A outra Empresa da Carga dividida (#117) ainda carrega na cidade em que o caminhão está: a Nota espera, e sai uma vez só."""
	o = dividida.outra_viagem(v, andando=True)
	faltam = {p.parada for p in o.paradas if p.tipo == "Coleta" and not p.saiu_em} if o else ()
	if not faltam:
		return False
	carregou = _carregou(v)
	aqui = [p for p in carga.paradas if p.name in carregou][-1]
	return any(divisao.mesma_cidade(p, aqui) for p in _carga(o).paradas if p.name in faltam)


def _da_ultima_cidade(v, carga):
	"""As Paradas da Viagem na cidade da última coleta feita."""
	carregou = _carregou(v)
	da_cidade = next(({p.name for p in ps} for ps in reversed(divisao.cidades(carga.paradas)) if any(p.name in carregou for p in ps)), ())
	return [p for p in v.paradas if p.parada in da_cidade]


def _quem_paga(f, carga):
	"""O papel da contratante nos CT-e. Só é o remetente, ou o destinatário, se o Frete inteiro tem um só; senão, Tomador (#115)."""
	pontas = {"Remetente": "Coleta", "Destinatário": "Entrega"}
	return f.quem_paga if [p.tipo for p in carga.paradas].count(pontas.get(f.quem_paga)) == 1 else "Tomador"


def entregas(f, linhas, estadias=None, **quem):
	"""As entregas da Nota, uma por CT-e, com a parte do frete e a da Estadia de cada uma. `quem` é o lado que já se sabe."""
	return [{
		**{f"{ponta}_{campo}": valor for ponta, p in (("coleta", x.coleta), ("descarga", x.entrega)) for campo, valor in (
			("cod_mun", contratado.cod_mun(p)), ("municipio", p.municipio), ("uf", p.uf),
		)},
		"cep_coleta": x.coleta.cep, "cep_descarga": x.entrega.cep, "peso": x.peso_kg, "distancia_km": max(1, round(x.distancia_km)),
		"valor_frete": x.valor, "valor_estadia": espera, "ajuste_motivo": x.ajuste_motivo, **({"valor_pedagio": x.pedagio} if x.pedagio else {}), **quem,
	} for x, espera in zip(linhas, estadias or [0] * len(linhas))]  # fmt: skip


def _do_pagador(paga, documento):
	return {"Remetente": {"remetente": documento}, "Destinatário": {"destinatario": documento}}.get(paga, {})


def _adiantamento(f, linhas):
	"""A parte do adiantamento nas `linhas`: a soma das Notas é a do Frete."""
	if not f.divisao:
		return f.adiantamento
	por_linha = {(x.coleta, x.entrega): v for x, v in zip(f.divisao, divisao.partes(f.adiantamento, [x.valor for x in f.divisao]))}
	return flt(sum(por_linha[x.coleta.ordem, x.entrega.ordem] for x in linhas), 2)


def _dados(f, carga, linhas=None):
	"""Os campos da Nota que a contratação já sabe. O que falta (NF-e, valor da carga, o outro lado, averbação) a pessoa informa.
	`linhas` são as entregas desta Nota; sem elas, as do Frete inteiro."""
	linhas = linhas or divisao.do_frete(f, carga)
	coleta, entrega, dentro = linhas[0].coleta, linhas[-1].entrega, dentro_da_cidade(linhas)
	estadias = estadia.para_a_nota(f, [] if dentro else linhas)
	paga = _quem_paga(f, carga)
	contratante = _contratante(f.contratante) if f.carga else frappe.db.get_value(FRETE, f.name, ["externo_nome as nome", "externo_documento as documento"], as_dict=True)
	conta = _conta(f)
	pix = f.forma_de_pagamento == "PIX"
	tipos = frappe.get_meta(cargas.DOCTYPE).get_field("tipo_carga").options.split("\n")
	return {
		**{f"{ponta}_{campo}": valor for ponta, p in (("origem", coleta), ("destino", entrega)) for campo, valor in (
			("cod_mun", contratado.cod_mun(p)), ("municipio", p.municipio), ("uf", p.uf),
		)},
		"cep_carga": coleta.cep, "cep_descarga": entrega.cep, "distancia_km": max(1, round(linhas[0].distancia_km)) if f.divisao else f.distancia_km,
		"produto": carga.produto, "ncm": carga.ncm, "peso": sum(x.peso_kg for x in linhas), "tipo_carga": f"{tipos.index(carga.tipo_carga) + 1:02d}",
		"ind_ie_toma": "1" if contratante.get("ie") else "9",  # quem paga é sempre a contratante
		"toma": TOMA.get(paga, "4"), "participantes": [{**contratante, "papel": paga}],
		"veiculo": f.veiculo, "reboques": _reboques(f),
		"valor_frete": flt(sum(x.valor for x in linhas), 2), "valor_estadia": flt(sum(estadias), 2), "pagamento_nome": contratante["nome"], "pagamento_documento": contratante["documento"],
		"pagamento_forma": f.forma_de_pagamento, "pagamento_prazo": f.prazo_dias_uteis, "pagamento_adiantamento": _adiantamento(f, linhas),
		"pagamento_pix": conta.pix if pix else None, "pagamento_banco": None if pix else conta.banco, "pagamento_agencia": None if pix else conta.agencia,
		**({"entregas": entregas(f, linhas, estadias, **_do_pagador(paga, contratante["documento"]))} if f.divisao and not dentro else {}),
		**repasse.subcontratado(f, contratante["documento"], dentro),
	}  # fmt: skip


def _conta(f):
	"""A conta informada no Frete (#104) vale mais que a do cadastro."""
	return conta_de(f) or f.caminhoneiro and frappe.db.get_value("Caminhoneiro", f.caminhoneiro, ["pix", "banco", "agencia"], as_dict=True) or frappe._dict()


def quem_leva(f, v, dentro=False):
	"""O caminhão, quem dirige, o Vale-Pedágio e o CIOT. Na Nota da Transportadora que repassou (#114) são os do Frete filho, e a
	Nota sabe disso (`ligada`): não gera CIOT e só emite o MDF-e na vez dela. Dentro da cidade sai só a NFS-e de cada um."""
	filho = repassado.filho_de(f.name)
	if filho and dentro:
		return {"ligada": 0, "veiculo": None, "reboques": [], "motorista": None}
	ff = frappe.get_doc(FRETE, filho) if filho else f
	return {
		"ligada": int(bool(filho or f.frete_pai) and not dentro), "veiculo": ff.veiculo,
		"reboques": _reboques(ff),
		**{c: ff.get(c) if ff.vale_pedagio == "Informado" else None for c in VALE_PEDAGIO}, **_ciot(ff),
		**({"motorista": None, "mdfe_de_quem_leva": ff.mdfe_de_quem_leva, **_condutor(ff)} if filho else {"motorista": v.motorista, "mdfe_de_quem_leva": 0}),
	}  # fmt: skip


def _reboques(f):
	return [{"reboque": r} for r in frappe.parse_json(f.reboques) or []]


def _condutor(f):
	v = frappe.db.get_value(VIAGEM, {"frete": f.name}, ["condutor_nome"], as_dict=True)
	return {"condutor_nome": v.condutor_nome, "condutor_cpf": f.condutor_cpf}


def _ciot(f):
	"""O gerado pelo app vai pela referência (#113): a Nota o recebe pronto, e todas as da Viagem usam o mesmo."""
	ciot = ciots(dividida.do_ciot(f), "Registrado")[0]  # na Carga dividida (#117), o de quem contratou primeiro
	return {"ciot_referencia": ciot.referencia} if ciot.referencia else {"ciot": ciot.numero, "ciot_documento": ciot.documento, "ciot_digitado": 1}


def _contratante(empresa):
	e = frappe.db.get_value("Empresa", empresa, ["razao_social", "emitente"], as_dict=True)
	campos = ["inscricao_estadual as ie", "logradouro", "numero", "complemento", "bairro", "codigo_municipio as cod_mun", "municipio", "uf", "cep"]
	endereco = e.emitente and frappe.db.get_value("Emitente", e.emitente, campos, as_dict=True)
	return {**(endereco or {}), "documento": produtor.documento(empresa), "nome": e.razao_social}


# --- acompanhar ---


def mudou(aviso):
	"""O gancho `rota_nota_mudou` do Emissor, no meio da transação dele: só pede a releitura. O aviso repetido ou fora de
	ordem não muda nada, porque quem vale é a Nota lida na hora. Vai na `default`: na `short`, que é atendida antes, estão os
	envios à SEFAZ, com a pessoa esperando."""
	frappe.enqueue(reler, queue="default", referencia=aviso["referencia"], enqueue_after_commit=True)


def reler(referencia):
	viagens = divisao.viagens_da(referencia)  # na Carga dividida (#117), as duas
	for nome in viagens:
		_reler_a_viagem(nome)
	if viagens:
		_avisar_se_rejeitada(frappe.db.get_value(VIAGEM, viagens[0], ["name", "carga", "frete"], as_dict=True), por_referencia.ler(referencia))


def _reler_a_viagem(nome):
	v = frappe.db.get_value(VIAGEM, nome, ["name", "carga", "frete", "nota_referencia", "troca"], as_dict=True)
	repasse.ligar(v.frete)
	outra = repassado.outra_viagem(v)
	for x in (v, outra) if outra else (v,):
		troca, situacao = frappe.db.get_value(VIAGEM, x.name, ["troca", "situacao"])
		if troca == PEDIDA or situacao == "Carregado":  # o MDF-e do caminhão antigo pode ter sido encerrado agora (#110)
			montar_se_der(x.frete)
	for x in (v, outra) if outra else (v,):  # os documentos do repasse são os dos dois: uma Nota libera a outra (#114)
		if _travado(_reler, x.name, cargas.chave(x)):
			_avisar_que_pode_ir(x)


def _reler(viagem, carga):
	"""Atualiza o retrato. True se os documentos ficaram autorizados agora."""
	_travar(carga)
	v = frappe.get_doc(VIAGEM, viagem)
	antes = (v.nota_situacao, v.documentos_autorizados)
	_retratar(v)
	if (v.nota_situacao, v.documentos_autorizados) == antes:
		return False
	_gravar(v)
	return bool(v.documentos_autorizados and not antes[1] and (not v.trajeto_em or v.troca or v.situacao == "Carregado"))  # carregou em outra cidade (#115)


def conferir():
	"""Job a cada 5 minutos: relê a Nota das Viagens abertas, para o aviso que se perdeu, e monta a que não saiu."""
	if not papel.ligado():
		return
	# shortcut: relê todas as abertas, uns 15 ms cada (44 s com 3 mil, medido em 01/01/2027); perto de 15 mil, reler só as que mudaram
	abertas = frappe.db.get_values(VIAGEM, {"situacao": ["not in", ENCERRADAS]}, ["name", "frete", "situacao", "nota_referencia"], as_dict=True)
	jobs.um_a_um("Nota do Frete não relida", [(v.frete, v) for v in abertas], lambda x: _conferir(x[1]))


def _conferir(v):
	for referencia in divisao.referencias(v):
		reler(referencia) if referencia else montar_se_der(v.frete)


def _retratar(v):
	feitas = _por_entregar(v, _notas(v))
	v.nota_situacao = next((nota["situacao"] for linhas, nota in feitas if not liberada(nota, linhas)), feitas[0][1]["situacao"] if feitas else None)
	v.documentos_autorizados = int(todos_os_documentos(v))


def todos_os_documentos(v):
	"""Os desta Viagem e, no repasse (#114), os do outro lado."""
	outra = repassado.outra_viagem(v)
	return documentos(v) and (not outra or documentos(outra))


def _notas(v):
	"""[(linhas, Nota)] das Notas da Viagem já montadas."""
	refs = divisao.referencias(v)
	if not any(refs):
		return []
	lidas = zip(partes(frappe.get_doc(FRETE, v.frete), _carga(v)), refs)
	return [(linhas, nota) for linhas, ref in lidas if ref and (nota := por_referencia.ler(ref))]


def grupos_da(v, parada):
	"""[(Nota, {grupo do CT-e: peso vezes distância})] do que sai da coleta, ou chega na entrega, `parada`: só as Notas já montadas (#115).
	O grupo é "" na Nota de uma entrega só."""
	achados = []
	for linhas, nota in _notas(v):
		grupos = {g: flt(x.peso_kg) * flt(x.distancia_km) for g, x in zip(divisao.grupos(v, nota), linhas) if parada in (x.coleta.name, x.entrega.name)}
		achados += [(nota, grupos)] if grupos else []
	return achados


def documentos(v):
	"""True se as Notas desta Viagem já têm o que o trajeto pede, com tudo o que o caminhão carregou."""
	feitas, carregou = _notas(v), _carregou(v)
	que_valem = _por_entregar(v, feitas)
	a_bordo = [x for linhas in partes(frappe.get_doc(FRETE, v.frete), _carga(v)) for x in linhas if x.coleta.name in carregou]
	return bool(feitas) and all(liberada(nota, linhas) and not repasse.do_que_saiu(v, nota) for linhas, nota in que_valem) and sum(len(divisao.grupos(v, nota)) for _linhas, nota in feitas) >= len(a_bordo)


def _por_entregar(v, feitas):
	"""As Notas com entrega por fazer. A que já foi toda entregue tem o MDF-e encerrado e não segura o caminhão que leva o resto (#110)."""
	entregou = _entregou(v)
	return [x for x in feitas if any(linha.entrega.name not in entregou for linha in x[0])] or feitas


def por_sair(v):
	"""As referências das Notas que o caminhão leva quando começa o trajeto."""
	return [nota["referencia"] for _linhas, nota in _por_entregar(v, _notas(v))]


def liberada(nota, linhas):
	"""Os documentos que o trajeto pede. A NFS-e só vale quando as Paradas são mesmo da mesma cidade."""
	return nota["autorizada"] and (not nota["na_cidade"] or dentro_da_cidade(linhas))


def retrato(v, dele):
	"""A Nota na tela da Viagem. A Empresa que contratou vê a situação; o nome, que abre a Nota, só quem emite."""
	feitas = _notas(v)
	if not feitas:
		return None
	_linhas, nota = next((x for x in _por_entregar(v, feitas) if not liberada(x[1], x[0])), feitas[0])  # com várias, a que falta (#115)
	visto = {"situacao": nota["situacao"], "autorizada": todos_os_documentos(v)}
	if not dele:
		return visto
	varias = [
		{"nome": n["nota"], "situacao": n["situacao"], "autorizada": liberada(n, xs), "motivo": n["motivo"], "mdfe_aberto": n["mdfe_aberto"], "entregas": [f"{x.coleta.municipio}/{x.coleta.uf} → {x.entrega.municipio}/{x.entrega.uf}" for x in xs]}
		for xs, n in feitas
	]  # fmt: skip
	return {
		**visto, "nome": nota["nota"], "motivo": nota["motivo"], **repasse.vez(v), "mdfe_aberto": any(n["mdfe_aberto"] for _xs, n in feitas),
		**({"notas": varias} if len(varias) > 1 else {}),
	}  # fmt: skip


def para_o_motorista(v):
	"""Só se já pode seguir: até a autorização, a tela dele diz "Aguardando documentos" (#112)."""
	if not v.nota_referencia:
		return None
	dacte = fiscalizacao.disponivel(v)
	return {"autorizada": bool(v.documentos_autorizados), **({"dacte": dacte} if dacte else {})}


def _carga(v):
	return cargas.do_frete(cargas.chave(v))


# --- os avisos ---


def avisar_quem_averba(f, carga, ciot):
	"""O CIOT saiu e o caminhão ainda não pode ter chegado: é quando dá tempo de falar com a seguradora. No repasse, quem fala
	é a Transportadora (#114)."""
	f = frappe.get_doc(FRETE, f.frete_pai) if f.frete_pai else f
	_avisar(contratado.pessoas_que_emitem(f), "documento", f"averbar:{ciot}", _("Prepare a averbação do seguro"), _("O CIOT do Frete de {0} está registrado, e o caminhão já pode ir para a coleta.").format(_rota(carga)) + " " + _(SEPARE), tela=f"frete/viagem?f={f.name}")


def avisar_na_chegada(f, carga):
	if not _emite(f):
		return
	if f.frete_pai:
		pai = frappe.get_doc(FRETE, f.frete_pai)
		avisar_na_chegada(pai, cargas.do_frete(cargas.chave(pai)))
	_avisar(
		contratado.pessoas_que_emitem(f), "documento", f"nota-na-chegada:{f.name}", _("O caminhão chegou à coleta, prepare a Nota"),
		_("O caminhão do Frete de {0} chegou à coleta. Quando ele for liberado, a Nota fica pronta no app para conferir e emitir.").format(_rota(carga)) + " " + _(SEPARE_AS_NFE if f.frete_pai else SEPARE), tela=f"frete/viagem?f={f.name}",
	)  # fmt: skip


def _avisar_se_rejeitada(v, nota):
	"""Uma vez por recusa. O MDF-e recusado deixa a Nota em "Só CT-e autorizado", e o caminhão também não sai."""
	if not nota or not nota["rejeicoes"] or nota["situacao"] not in ("Rejeitada", "Só CT-e autorizado"):
		return
	texto = _("A Nota do Frete de {0} foi rejeitada, e o caminhão não segue sem ela. {1}")
	rota = _rota(_carga(v))
	_avisar(
		contratado.pessoas_que_emitem(frappe.get_doc(FRETE, v.frete)), "nota_rejeitada", f"nota-rejeitada:{v.nota_referencia}:{nota['rejeicoes']}",
		_("A Nota foi rejeitada"), texto.format(rota, nota["motivo"] or ""), texto.format(rota, _("O motivo está no app, em Avisos.")), tela=f"frete/viagem?f={v.frete}",
	)  # fmt: skip


def _avisar_que_pode_ir(v):
	f, doc = frappe.get_doc(FRETE, v.frete), _carga(v)
	etapa = f":{len(_carregou(frappe.get_doc(VIAGEM, v.name)))}" if f.divisao else ""
	assunto, ocasiao = _("Documentos autorizados"), f"autorizados:{v.nota_referencia}{etapa}{f':{f.placas}' if v.get('troca') else ''}"
	if not repassado.filho_de(f.name):  # a do Frete repassado sai pela Viagem de quem leva (#114)
		_avisar_quem_dirige(v, f, doc, ocasiao, assunto)
	_avisar(contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "viagem", ocasiao, assunto, _("Os documentos do Frete de {0} foram autorizados. O caminhão já pode seguir para a entrega.").format(_rota(doc)), tela=f"frete/viagem?f={f.name}")


def _avisar_quem_dirige(v, f, doc, ocasiao, assunto):
	ao_volante = atribuicao.motorista_a_avisar(frappe.get_doc(VIAGEM, v.name))
	pode_ir = _("Os documentos do Frete de {0} foram autorizados. Abra a Viagem no app e toque em Iniciar trajeto.").format(_rota(doc))
	if v.get("troca"):
		pode_ir = _("O MDF-e do caminhão novo do Frete de {0} foi autorizado. Abra a Ocorrência no app e toque em O caminhão seguiu viagem.").format(_rota(doc))
	_avisar(ao_volante or contratado.pessoas(f), "viagem", ocasiao, assunto, pode_ir, tela=f"frete/ocorrencia?f={f.name}" if v.get("troca") else f"frete/viagem?f={f.name}")
	if ao_volante:
		_avisar(contratado.pessoas(f), "viagem", ocasiao, assunto, _("Os documentos do Frete de {0} foram autorizados. O motorista foi avisado de que já pode seguir.").format(_rota(doc)), tela=f"frete/viagem?f={f.name}")
