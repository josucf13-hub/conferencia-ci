"""Carga dividida (#117): um Caminhoneiro leva a carga de até duas Empresas no mesmo caminhão, na mesma viagem.

Cada Empresa tem o seu Frete e a sua Viagem, com as Paradas, o valor, o pagamento e os avisos dela. Por isso nada da outra chega
até ela: não há registro em comum para ler. O que os dois Fretes têm em comum é a marca `Frete.dividida`, que só o servidor lê, e
por ela o caminhão, a saída, o CIOT (no Frete de quem contratou primeiro) e as Notas.

A segunda entra antes da saída, no toque de quem leva. A divisão fecha quando ele toca em Fechar o caminhão, e só então o CIOT é
pedido: de carga fracionada com duas, de lotação com uma. A trava em comum é a Pessoa de quem dirige (`contratacao._travar`).

shortcut: só para o Caminhoneiro que dirige ele mesmo; Transportadora e motorista entram quando alguém pedir.
"""

from heapq import merge

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, flt, get_datetime, getdate, now_datetime, today

from rota.frete import carga as cargas, contratacao, contratado, divisao, papel, periodo, piso, trajeto
from rota.frete.carga import Num
from rota.frete.doctype.viagem.viagem import ENCERRADAS
from rota.nucleo import auditoria, formatos, produtor

FRETE, VIAGEM, PONTO = "Frete", "Viagem", "Ponto do Trajeto"
FECHADO = "Este caminhão já foi fechado e não recebe outra carga."
SO_COM_UMA = "Este caminhão leva a carga de duas Empresas. {0}"


def pode(doc, c):
	"""A Carga aceita dividir e quem leva é o Caminhoneiro que dirige ele mesmo. O resto segue a regra de uma Empresa só."""
	return cargas.aceita_dividir_o_caminhao(doc) and not (doc.carga_pai or doc.contrato or doc.transbordo_de or doc.devolucao_de) and bool(c.caminhoneiro and contratado.condutor(c))


# --- quem está no caminhão ---


def _do_caminhao(f):
	"""Os Fretes com a mesma marca, de quem contratou primeiro para o último. Vazio no Frete comum."""
	marca = f.dividida if isinstance(f, Document) else frappe.db.get_value(FRETE, f.name, "dividida")  # a lista não traz o campo
	return marca and frappe.db.sql(
		"""select f.name, f.situacao, v.name as viagem, v.situacao as viagem_situacao, v.iniciada_em from `tabFrete` f left join `tabViagem` v on v.frete = f.name
		where f.dividida = %s order by f.contratado_em, f.creation""", marca, as_dict=True,
	) or []  # fmt: skip


def _outro(f):
	return next((x for x in _do_caminhao(f) if x.name != f.name and x.situacao != "Cancelado"), None)


def outro(f):
	"""O Frete da outra Empresa no mesmo caminhão, ou None."""
	x = _outro(f)
	return x and frappe.get_doc(FRETE, x.name)


def outra_viagem(v, andando=False):
	"""A Viagem da outra Empresa no mesmo caminhão. `andando`: só se ela ainda não terminou."""
	x = v and _outro(frappe._dict(name=v.frete))
	return frappe.get_doc(VIAGEM, x.viagem) if x and not (andando and x.viagem_situacao in ENCERRADAS) else None


def juntas(viagem):
	"""Os nomes das Viagens deste caminhão, com ela: os pontos do trajeto ficam numa só."""
	f = frappe._dict(name=frappe.db.get_value(VIAGEM, viagem, "frete"))
	return [x.viagem for x in _do_caminhao(f) if x.viagem] or [viagem]


def aberta(f):
	"""Quem leva ainda não fechou o caminhão."""
	d = frappe.db.get_value(FRETE, f.name, ["dividida", "dividida_fechada_em"], as_dict=True)
	return bool(d and d.dividida and not d.dividida_fechada_em)


def com_duas(f):
	"""O caminhão vai com duas Empresas, ou saiu com duas e uma cancelou depois: o CIOT e o rateio continuam os mesmos."""
	return any(x.name != f.name and (x.situacao != "Cancelado" or x.iniciada_em) for x in _do_caminhao(f))


def do_ciot(f):
	"""O nome do Frete que tem, ou vai ter, o CIOT da viagem: o de quem contratou primeiro. Com uma Empresa só, ele mesmo."""
	if not com_duas(f):
		return f.name
	fretes = _do_caminhao(f)
	com = frappe.db.get_value(contratacao.CIOT, {"parent": ["in", [x.name for x in fretes]], "parenttype": FRETE, "situacao": ["in", ("Registrado", "Gerando", "A encerrar")]}, "parent")
	return com or next((x.name for x in fretes if x.situacao != "Cancelado"), f.name)


def faltam(f):
	"""O que falta na Carga dividida. None: vale a regra de uma Empresa só."""
	if aberta(f):
		return ["CIOT"]
	if not com_duas(f):
		return None
	return [] if contratacao.ciots(do_ciot(f), "Registrado") else ["CIOT"]  # o Vale-Pedágio não existe aqui: o pedágio vai rateado


def exigir_que_gere(f):
	"""Só depois de fechado, e só no Frete de quem contratou primeiro."""
	if aberta(f):
		frappe.throw(_("Quem leva ainda não fechou o caminhão. O CIOT sai depois disso, porque muda se ele levar mais uma carga."))
	if do_ciot(f) != f.name:
		frappe.throw(_("Este caminhão leva mais uma carga, e a viagem tem um CIOT só, gerado por quem contratou primeiro. Você não precisa gerar outro."))


def exigir_uma_so(f, texto):
	if com_duas(f):
		frappe.throw(_(SO_COM_UMA).format(texto))


def segurou(v):
	"""O caminhão chegou no horário a uma Parada da outra Empresa e só foi liberado depois da janela dela: o atraso não é de quem leva."""
	o = outra_viagem(v)
	fim = o and {p.name: get_datetime(p.janela_fim) for p in cargas.do_frete(o.carga).paradas}
	return bool(o) and any(p.saiu_em and get_datetime(p.chegou_em) <= fim[p.parada] < get_datetime(p.saiu_em) for p in o.paradas)


# --- o roteiro e a conta ---


def num_so(docs):
	"""As Cargas do mesmo caminhão numa só, para a agenda e o piso: todas as coletas, depois as entregas, pelo fim da janela e
	sem mudar a ordem de cada Empresa. Tem o nome da última."""
	paradas = [
		p for tipo in ("Coleta", "Entrega")
		for p in merge(*([p for p in d.paradas if p.tipo == tipo] for d in docs), key=lambda p: get_datetime(p.janela_fim))
	]  # fmt: skip
	horas = {c: [d.flags.get(c) for d in docs] for c in ("saiu", "entregou")}
	de, para = paradas[0], paradas[-1]
	return frappe._dict(
		name=docs[-1].name, paradas=paradas, eixos=docs[-1].eixos, municipio_origem=de.municipio, uf_origem=de.uf, municipio_destino=para.municipio, uf_destino=para.uf,
		flags=frappe._dict(juntas=[d.name for d in docs], **{c: max(get_datetime(x) for x in xs) if all(xs) else None for c, xs in horas.items()}),
	)  # fmt: skip


def conta(docs, eixos, soma):
	"""A soma do que as Empresas pagam contra o piso da viagem inteira. Só avisa: quem decide é quem leva."""
	soma = flt(soma, 2)
	try:
		km = trajeto.distancia(num_so(docs).paradas, eixos)[0]
		# shortcut: com dois tipos de carga vale o maior piso; rever quando o jurídico disser qual tabela vale.
		do_piso = max(piso.calcular(tipo, eixos, km).piso for tipo in {d.tipo_carga for d in docs})
	except frappe.ValidationError:
		frappe.clear_last_message()  # sem o servidor de rota a tela abre sem a conta
		return {"soma": soma, "piso": None, "km": None, "aviso": None}
	aviso = _("O caminhão paga {0}, e o piso da ANTT da viagem inteira é {1}. Faltam {2}. Você decide se vale a pena.").format(formatos.reais(soma), formatos.reais(do_piso), formatos.reais(do_piso - soma))
	return {"soma": soma, "piso": do_piso, "km": km, "aviso": aviso if soma < do_piso else None}


def condicoes(c, doc, veiculo, reboques, junto):
	"""Para quem vai pegar uma Carga que aceita dividir: os Fretes dele em que ela cabe, e a soma e o piso com o escolhido."""
	if not pode(doc, c):
		return None
	abertos = [
		f for nome in frappe.db.get_values(FRETE, {"caminhoneiro": c.caminhoneiro, "situacao": "Contratado", "dividida": ["is", "set"], "dividida_fechada_em": ["is", "not set"]}, "name", pluck=True, order_by="contratado_em asc")
		if (f := frappe.get_doc(FRETE, nome)).contratante != doc.empresa and not _outro(f)
	]  # fmt: skip
	com = next((f for f in abertos if f.name == junto), None)
	docs, soma = [*([cargas.do_frete(com.carga)] if com else []), doc], flt(com.valor if com else 0) + flt(doc.valor)
	try:
		da_conta = conta(docs, contratado.eixos(c, doc, veiculo, reboques), soma)
	except frappe.ValidationError:  # o cavalo escolhido ainda espera o reboque: a conta vem com o conjunto completo
		frappe.clear_last_message()
		da_conta = {"soma": soma, "piso": None, "km": None, "aviso": None}
	return {
		"junto": com and com.name, "fretes": [{"frete": f.name, "rota": contratacao._rota(cargas.do_frete(f.carga)), "valor": f.valor, "placas": f.placas} for f in abertos],
		**da_conta,
	}


# --- entrar ---


def entrar(doc, c, conjunto, junto, pela_empresa=False):
	"""Dentro da trava: a marca que o Frete novo recebe, ou None se ele não divide. `junto`: o Frete que já está no caminhão."""
	if not junto:
		return frappe.generate_hash(length=20) if pode(doc, c) and not periodo.reservado(conjunto.veiculo) else None
	try:
		return _juntar(doc, c, conjunto, junto)
	except frappe.ValidationError:
		if not pela_empresa:
			raise
		frappe.clear_last_message()  # o motivo fala da outra carga, e é só dele
		frappe.throw(_(contratacao.SEM_CONTRATADO))


def _juntar(doc, c, conjunto, junto):
	f = frappe.db.exists(FRETE, junto) and frappe.get_doc(FRETE, junto)
	if not f or not f.dividida or f.caminhoneiro != c.caminhoneiro:
		frappe.throw(_("Escolha um Frete seu que aceite dividir o caminhão."))
	if not pode(doc, c):
		frappe.throw(_("Esta Carga não aceita ir com a de outra Empresa."))
	if f.situacao != "Contratado" or f.dividida_fechada_em or frappe.db.get_value(VIAGEM, {"frete": f.name}, "situacao") != "Atribuída":
		frappe.throw(_(FECHADO))
	if _outro(f):
		frappe.throw(_("Este caminhão já leva a carga de duas Empresas."))
	if produtor.documento(f.contratante) == produtor.documento(doc.empresa):  # é o documento que separa as duas na Nota
		frappe.throw(_("As duas cargas são da mesma Empresa. Peça a ela uma Carga só, com as duas coletas ou entregas."))
	if (f.placas, f.eixos) != (conjunto.placas, conjunto.eixos):
		frappe.throw(_("A outra carga vai em {0}. Escolha o mesmo caminhão, com os mesmos reboques.").format(formatos.placas(f.placas)))
	if periodo.reservado(conjunto.veiculo):
		frappe.throw(_("Este caminhão está reservado por contrato por período e não divide a carga."))
	carga = cargas.do_frete(f.carga)
	peso = flt(carga.peso_kg) + flt(doc.peso_kg)
	if conjunto.capacidade_kg and peso > conjunto.capacidade_kg:
		frappe.throw(_("As duas cargas somam {0}, e o caminhão leva {1}.").format(formatos.peso(peso), formatos.peso(conjunto.capacidade_kg)))
	divisao.um_mdfe_por_estado([
		*((x.coleta, x.entrega) for x in divisao.do_frete(f, carga)), *_pares(doc),
	])  # fmt: skip
	return f.dividida


def _pares(doc):
	por_ordem = {p.ordem: p for p in doc.paradas}
	return [(por_ordem[x.coleta], por_ordem[x.entrega]) for x in doc.divisao] or [(doc.paradas[0], doc.paradas[-1])]


# --- fechar o caminhão ---


@frappe.whitelist()
def ver(frete: str):
	"""A Carga dividida para quem leva: as cargas, a soma, o piso da viagem inteira e se ainda dá para juntar outra."""
	return _tela(_meu(frete))


@frappe.whitelist(methods=["POST"])
def fechar(frete: str, soma: Num, pedagio: Num = 0):
	"""Quem leva fecha o caminhão, com a `soma` que viu e o pedágio da viagem inteira. Daí em diante ninguém mais entra, e a
	primeira Empresa gera o CIOT. De novo, não muda nada."""
	f = _meu(frete)
	try:
		pedagio = float(pedagio)  # `flt` leria uma letra como 0, e o pedágio sumiria sem aviso
	except (TypeError, ValueError):
		pedagio = -1
	if not 0 <= pedagio < float("inf"):
		frappe.throw(_("Confira o valor do pedágio."))
	fechou = contratacao._travado(_fechar, f.name, f.carga, f.condutor_cpf, flt(soma, 2), flt(pedagio, 2))
	for x in fechou:
		if len(fechou) == 1 and cobra_o_piso(x):
			avisar_o_piso(x)
		contratacao.pedir_o_que_falta(x, cargas.do_frete(x.carga))
	return _tela(_meu(frete))


def _fechar(frete, carga, cpf, soma, pedagio):
	contratacao._travar(carga, cpf)
	f = frappe.get_doc(FRETE, frete)
	if f.dividida_fechada_em:
		return ()
	if f.situacao != "Contratado":
		frappe.throw(_("Este Frete não está mais esperando a coleta."))
	fretes = [x for x in (f, outro(f)) if x]
	if flt(sum(flt(x.valor) for x in fretes), 2) != soma:  # a segunda entrou, ou saiu, enquanto ele olhava a tela
		frappe.throw(_("As cargas deste caminhão mudaram agora. Confira a soma e toque de novo em Fechar o caminhão."))
	partes = ratear(pedagio, fretes) if len(fretes) > 1 else [0]
	for x, parte in zip(fretes, partes):
		x.update({"dividida_fechada_em": now_datetime(), "pedagio": parte})
		contratacao._gravar(x)
		auditoria.registrar("Caminhão fechado", {"cargas": len(fretes), "pedagio": parte}, documento=x)
	return fretes


def ratear(pedagio, fretes):
	"""O pedágio da viagem pelo peso vezes a distância de cada carga, como o frete entre as entregas."""
	# shortcut: o critério é o mesmo do frete; mudar aqui quando o contador disser outro.
	pesos = [sum(divisao.peso_do_pedagio(x) for x in divisao.do_frete(f, cargas.do_frete(f.carga))) for f in fretes]
	return divisao.partes(pedagio, pesos) if pedagio and sum(pesos) else [0] * len(fretes)


def _meu(frete):
	eu, f = papel.ativo(), papel.abrir(FRETE, frete)
	if not f.dividida or not eu.caminhoneiro or f.caminhoneiro != eu.caminhoneiro:
		frappe.throw(_("Só quem leva a Carga faz isto."), frappe.PermissionError)
	return f


def _tela(f):
	fretes = [x for x in (f, outro(f)) if x and x.situacao != "Cancelado"] or [f]
	docs = [cargas.do_frete(x.carga) for x in fretes]
	return {
		"frete": f.name, "aberta": aberta(f), "situacao": f.situacao, "pedagio": flt(sum(flt(x.pedagio) for x in fretes), 2),
		"cargas": [{"frete": x.name, "rota": contratacao._rota(d), "valor": x.valor, "peso_kg": d.peso_kg, "pedagio": x.pedagio} for x, d in zip(fretes, docs)],
		"paradas": [{k: p.get(k) for k in ("tipo", "municipio", "uf", "janela_inicio", "janela_fim")} for p in num_so(docs).paradas],
		**conta(docs, f.eixos, sum(flt(x.valor) for x in fretes)),
	}  # fmt: skip


def retrato(f, da_empresa):
	"""O que o Frete e a Viagem mostram da divisão. À Empresa, só que há mais uma carga e o horário ocupado."""
	if f.situacao == "Cancelado" or not _do_caminhao(f):
		return None
	o = outro(f)
	visto = {"aberta": aberta(f), "mais_uma": bool(o), "com_duas": com_duas(f), "gera_o_ciot": do_ciot(f) == f.name}
	if not o:
		return visto
	paradas = cargas.do_frete(o.carga).paradas
	if da_empresa:
		return {**visto, "ocupado": {"inicio": min(get_datetime(p.janela_inicio) for p in paradas), "fim": max(get_datetime(p.janela_fim) for p in paradas)}}
	v = frappe.get_doc(VIAGEM, {"frete": o.name})
	no_trajeto = bool(v.paradas[0].saiu_em and not v.paradas[-1].chegou_em)  # o aparelho segue mandando a posição (#103)
	return {**visto, "outro": {"frete": o.name, "viagem": v.name, "rota": contratacao._rota(cargas.do_frete(o.carga)), "no_trajeto": no_trajeto}}


# --- com uma Empresa só ---


def cobra_o_piso(f):
	"""O valor está abaixo do piso com esta carga sozinha, e já é hora de a Empresa completar: o caminhão fechou só com ela, ou a
	coleta é amanhã. Antes disso outra carga ainda pode entrar."""
	from rota.frete import ciot  # importa este módulo

	if com_duas(f) or flt(f.valor, 2) >= ciot._piso(f).piso:
		return False
	return not aberta(f) or getdate(cargas.do_frete(f.carga).coleta_inicio) <= getdate(add_days(today(), 1))


def avisar_o_piso(f):
	from rota.frete import ciot  # importa este módulo

	doc, do_piso = cargas.do_frete(f.carga), ciot._piso(f).piso
	contratacao._avisar(
		contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "frete", f"dividida-piso:{f.name}:{today()}", _("Complete o valor até o piso da ANTT"),
		_("O caminhão do Frete de {0} vai só com a sua carga. O piso da ANTT é {1}, e o valor combinado é {2}. Complete {3} no Detalhe da Carga. Sem o complemento, quem leva pode desistir sem culpa.").format(
			contratacao._rota(doc), formatos.reais(do_piso), formatos.reais(f.valor), formatos.reais(do_piso - flt(f.valor, 2))
		), tela=f"frete/carga?c={doc.name}",
	)  # fmt: skip


def avisar_na_vespera(f):
	"""A coleta é amanhã e o caminhão está aberto: lembra quem leva de fechar e, se falta para o piso, a Empresa de completar."""
	if cobra_o_piso(f):
		avisar_o_piso(f)
	rota = contratacao._rota(cargas.do_frete(f.carga))
	contratacao._avisar(
		contratado.pessoas(f), "frete", f"fechar-caminhao:{f.name}:{today()}", _("Feche o caminhão"),
		_("A coleta do Frete de {0} é amanhã. Toque em Fechar o caminhão na Viagem: só depois disso a Empresa gera o CIOT, e sem ele você não sai.").format(rota), tela=f"frete/viagem?f={f.name}",
	)  # fmt: skip


# --- uma das duas sai, ou termina ---


def largar_o_ciot(f, v, cancelado=False):
	"""O Frete terminou ou caiu, dentro da trava. True se a viagem é de duas Empresas, e o CIOT já foi resolvido aqui: antes da
	saída ele é refeito para a que ficou; depois, vale até a última terminar."""
	from rota.frete import ciot  # importa este módulo

	if not com_duas(f):
		return False
	o, nome = outro(f), do_ciot(f)
	dono = f if nome == f.name else frappe.get_doc(FRETE, nome) if not o or nome != o.name else o
	antes = cancelado and not (v and v.iniciada_em)
	if antes:
		ciot.a_encerrar(dono, "A cancelar")
		o.pedagio = 0
	elif not o or o.situacao == "Concluído":  # shortcut: se uma saiu depois da partida, o parceiro ainda vai dizer como tratar o CIOT.
		ciot.a_encerrar(dono)
	for x in {x.name: x for x in (o if antes else None, dono) if x and x is not f}.values():
		contratacao._gravar(x)
	return True


def separar_os_pontos(viagens=(), ate=None):
	"""Os pontos do caminhão ficam numa Viagem só. O prazo destas `viagens` acabou, ou o das que terminaram antes de `ate`; se a
	outra do caminhão tem caso ou processo aberto, ela fica com os pontos até a última entrega dela, e só com eles (#124)."""
	pares = frappe.db.sql(
		"""select v.name, o.name from `tabViagem` o join `tabFrete` g on g.name = o.frete
		join `tabFrete` f on f.dividida = g.dividida and f.name != g.name join `tabViagem` v on v.frete = f.name
		where o.guardar_pontos = 1 and v.guardar_pontos = 0
		and (v.name in %s or (v.situacao in ('Entregue', 'Cancelada') and coalesce(v.entregue_em, v.modified) < %s))""",
		(tuple(viagens) or ("-",), ate or "1900-01-01"),
	)  # fmt: skip
	for vencida, com_caso in pares:
		fim = frappe.get_doc(VIAGEM, com_caso).paradas[-1].chegou_em
		frappe.db.set_value(PONTO, {"viagem": vencida, **({"hora": ["<=", fim]} if fim else {})}, "viagem", com_caso, update_modified=False)
		if fim:
			frappe.db.delete(PONTO, {"viagem": com_caso, "hora": [">", fim]})


def ao_apagar(fretes, viagens):
	"""O prazo de guarda destes Fretes acabou (`guarda.apagar`): o outro do caminhão, se fica, não guarda mais nada que leve a eles."""
	separar_os_pontos(viagens)
	frappe.db.set_value("Candidatura", {"junto": ["in", fretes]}, "junto", None, update_modified=False)
	if marcas := [m for m in frappe.db.get_values(FRETE, {"name": ["in", fretes]}, "dividida", pluck=True) if m]:
		frappe.db.set_value(FRETE, {"dividida": ["in", marcas], "name": ["not in", fretes]}, "dividida", None, update_modified=False)


def avisar_que_ficou_so(frete):
	"""A outra carga saiu antes da partida: a Empresa que ficou cancela o CIOT fracionado, se era o dela, e gera outro."""
	from rota.frete import ciot  # importa este módulo

	f = frappe.get_doc(FRETE, frete)
	if f.situacao != "Contratado" or aberta(f):
		return
	doc = cargas.do_frete(f.carga)
	texto = _("O caminhão do Frete de {0} agora vai só com a sua carga. O CIOT muda para o de carga lotação, e o pedágio volta a ser por Vale-Pedágio.").format(contratacao._rota(doc))
	if velhos := [x.numero for x in contratacao.ciots(f.name, "A cancelar")]:
		texto += " " + _(ciot.DO_CANCELADO["A cancelar"]).format(", ".join(velhos))
	contratacao._avisar(contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "documento", f"ficou-so:{f.name}:{f.modified}", _("O CIOT precisa ser refeito"), texto, tela=f"frete/carga?c={doc.name}")
	if cobra_o_piso(f):
		avisar_o_piso(f)
	contratacao.pedir_o_que_falta(f, doc)
