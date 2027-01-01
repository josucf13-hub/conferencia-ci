"""Quem executa um Frete (#95): um Caminhoneiro ou uma Transportadora.

As funções recebem `c`, qualquer objeto com `caminhoneiro` ou `transportadora` preenchido: a Candidatura, o Frete ou o
que `de(eu)` devolve. Quem chama já conferiu a permissão. Nada aqui grava.
"""

import frappe
from frappe import _
from frappe.utils import flt, get_datetime

from rota.emissor import ciot as ciot_do_emissor, tributos
from rota.emissor.doctype.nota.nota import CAVALO
from rota.emissor.emissao import BRASILIA
from rota.frete import cadastro, moderacao, ponto, reputacao
from rota.nucleo import adaptadores, cadastro as cadastro_do_nucleo, certificado, formatos, motorista, papel_ativo, plano, produtor
from rota.nucleo.doctype.apolice import apolice
from rota.nucleo.doctype.emitente.emitente import no_paa
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc
from rota.nucleo.documentos import mascarado, so_documento

MAXIMO_DE_REBOQUES = 3
SO_COM_CPF = (
	"Você entrou só com o CPF. A emissão pela CNTA ainda não abriu e não tem data, e sem ela o app não deixa aceitar Frete. "
	"Você continua vendo o Mural. Se você tem CNPJ e certificado A1, escolha \"Tenho CNPJ\" na tela Documentos. Para frete "
	"entre cidades fechado fora do app, você pode emitir na Nota Fiscal Fácil, o aplicativo gratuito do governo."
)
SEM_CAPACIDADE = "Falta a capacidade (kg) de {0}, na tela {1}. Sem ela, o app não calcula a Estadia se o caminhão esperar mais de 5 horas."
SEM_APOLICE = (
	"Falta a apólice do seguro da carga (RCTR-C e RC-DC) no seu cadastro. Você pode fechar o Frete, mas o MDF-e só sai "
	"com o seguro da carga. Informe na tela {0}."
)
# Lei 11.442/2007, art. 13, § 4º: "No caso de subcontratação do TAC", o RCTR-C e o RC-DC são do "contratante do serviço
# emissor do conhecimento de transporte e do manifesto de transporte", e o RC-V, do "contratante do serviço, por viagem".
SEGURO_DO_REPASSE = (
	"O seguro da carga (RCTR-C e RC-DC) é da Transportadora que contratou você. O RC-V desta viagem também: ela contrata em "
	"seu nome. Peça a ela o número. Lei 11.442, art. 13, § 4º."
)
RC_V = "Confira o seu RC-V, o seguro do veículo para danos a terceiros. A Lei 11.442, art. 13, pede RCTR-C, RC-DC e RC-V."
# A prévia do imposto usa a capital da UF só quando a tabela de CEP não tem o município da entrega (`cod_mun`).
CAPITAL = {
	"AC": 1200401, "AL": 2704302, "AM": 1302603, "AP": 1600303, "BA": 2927408, "CE": 2304400, "DF": 5300108, "ES": 3205309,
	"GO": 5208707, "MA": 2111300, "MG": 3106200, "MS": 5002704, "MT": 5103403, "PA": 1501402, "PB": 2507507, "PE": 2611606,
	"PI": 2211001, "PR": 4106902, "RJ": 3304557, "RN": 2408102, "RO": 1100205, "RR": 1400100, "RS": 4314902, "SC": 4205407,
	"SE": 2800308, "SP": 3550308, "TO": 1721000,
}  # fmt: skip


def de(eu):
	"""O papel ativo, como Contratado."""
	return frappe._dict(caminhoneiro=eu.caminhoneiro, transportadora=None if eu.caminhoneiro else eu.empresa)


def campos(c):
	return {"caminhoneiro": c.caminhoneiro, "transportadora": c.transportadora}


def conferir_um_so(doc):
	if bool(doc.caminhoneiro) == bool(doc.transportadora):  # chave vazia vazaria para todos (ADR 0004)
		frappe.throw(_("O Contratado é um Caminhoneiro ou uma Transportadora."))


def por_documento(documento):
	"""O Contratado com este CPF ou CNPJ, ou None."""
	documento = so_documento(documento)
	if len(documento) == 14 and (empresa := frappe.db.get_value("Empresa", {"cnpj": documento})):
		return frappe._dict(transportadora=empresa)
	filtro = {"cpf": documento}
	if len(documento) == 14:
		filtro = {"pessoa": frappe.db.get_value("Emitente", {"cnpj": documento}, "pessoa") or ""}
	caminhoneiro = len(documento) in (11, 14) and frappe.db.get_value("Caminhoneiro", filtro)
	return frappe._dict(caminhoneiro=caminhoneiro) if caminhoneiro else None


def emitente(c):
	if c.transportadora:
		return frappe.db.get_value("Empresa", c.transportadora, "emitente")
	return certificado.emitente_do(frappe.db.get_value("Caminhoneiro", c.caminhoneiro, ["pessoa", "cpf", "caminho"], as_dict=True))


def condutor(c):
	"""CPF de quem dirige, ou None enquanto só a atribuição diz (#112): na Transportadora e no Caminhoneiro que tem motorista."""
	if isinstance(c, dict) and "condutor_cpf" in c:  # de `quem_dirige`, ou da atribuição
		return c["condutor_cpf"]
	return frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "cpf") if c.caminhoneiro and not escolhe_quem_dirige(c.caminhoneiro) else None


def escolhe_quem_dirige(caminhoneiro):
	"""Com 2 ou 3 caminhões e motorista no app, o Caminhoneiro diz em cada Viagem quem dirige."""
	return bool(frappe.db.exists("Motorista", {"caminhoneiro": caminhoneiro, "situacao": "Ativo"})) and motorista.tem_mais_de_um_caminhao(caminhoneiro)


def quem_dirige(f):
	"""O Contratado do Frete `f` com quem dirige agora, para a agenda."""
	return motorista_de(f, f.condutor_cpf)


def motorista_de(c, cpf):
	"""O Contratado `c` com este CPF ao volante. Empregado segue a CLT; quem é só condutor, a regra do TAC."""
	dono = {"empresa": c.transportadora} if c.transportadora else {"caminhoneiro": c.caminhoneiro}
	m = cpf and frappe.db.get_value("Motorista", {**dono, "cpf": cpf}, ["name", "empregado"], as_dict=True)
	return frappe._dict(
		campos(c), condutor_cpf=cpf, motorista=m and m.name, empregado=bool(m and m.empregado),
		de_fora=cpf != (logada("cpf") or frappe._dict()).cpf,  # quem olha a agenda não é o dono dela
	)  # fmt: skip


def gera_o_ciot(c):
	"""Quem gera o CIOT: "Contratado" só quando ele é Transportadora com mais de 3 caminhões; o resto, "Contratante".

	TAC, cooperativa e Transportadora de até 3 seguem a mesma regra (Lei 11.442/2007, art. 5º-A, § 3º). A tabela da ANTT
	não traz o tamanho da frota: "Contratado" pede que ela diga ETC não equiparada E que a frota no app passe de 3, só
	com a tração. Na dúvida, "Contratante".
	"""
	if not c.transportadora:
		return "Contratante"
	e = frappe.db.get_value("Empresa", c.transportadora, ["cnpj", "rntrc", "ciot_equiparada"], as_dict=True)
	linha = tabela_do_rntrc.consultar(e.rntrc)
	# shortcut: os valores da coluna "equiparado" no CSV real não foram vistos; o que não for "Não" conta como equiparada.
	maior = (
		linha
		and so_documento(linha.documento) == e.cnpj
		and (linha.categoria or "").strip().upper() == "ETC"
		and (linha.equiparado or "").strip().upper() in ("NÃO", "NAO", "N")
		and not e.ciot_equiparada
		and frappe.db.count("Veiculo", {"empresa": c.transportadora, "tipo": "Tração"}) > ciot_do_emissor.LIMITE_TAC
	)
	return "Contratado" if maior else "Contratante"


# --- pode fechar Frete? ---


def cnta_fechada(c):
	"""Autônomo (TAC) com a emissão pela CNTA desligada: só vê o Mural."""
	return (
		bool(c.caminhoneiro)
		and frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "caminho") == adaptadores.CNTA
		and not cadastro_do_nucleo.cnta_ativa()
	)


def bloqueio(c):
	"""O bloqueio de Frete novo pela plataforma (#98), em palavras para ele mesmo; None se não há."""
	if c.transportadora:
		return moderacao.impedimento(empresa=c.transportadora)
	return moderacao.impedimento(pessoa=frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "pessoa"))


def impedimento(c):
	"""Por que este Contratado não pode fechar Frete agora, em palavras para ele mesmo; None se pode."""
	if motivo := bloqueio(c):
		return motivo
	if cnta_fechada(c):
		return _(SO_COM_CPF)
	if c.caminhoneiro:
		faltam = [v["nome"] for v in cadastro.situacao(c.caminhoneiro)["validacoes"] if v["situacao"] != cadastro.EM_ORDEM]
		if faltam:
			return _("Antes de pegar Frete, falta deixar em ordem: {0}. Veja na tela Frete.").format(", ".join(faltam))
	elif frappe.db.get_value("Empresa", c.transportadora, "cpf"):
		return _(produtor.SO_CONTRATA)
	elif not frappe.db.get_value("Empresa", c.transportadora, "rntrc"):
		return _("Para levar carga, a Empresa precisa do RNTRC. Informe na tela Empresa.")
	return plano_bloqueado(emitente(c))


def plano_bloqueado(emitente_):
	try:
		plano.exigir_em_dia(emitente_)
	except frappe.ValidationError as motivo:
		frappe.clear_last_message()
		return str(motivo)
	return None


def avisos(c, repasse=False):
	"""O seguro: o app avisa e não barra. No repasse (#114) o da carga e o RC-V da viagem são de quem contratou o TAC."""
	dono = ("empresa", c.transportadora) if c.transportadora else ("caminhoneiro", c.caminhoneiro)
	falta = [] if repasse or apolice.da(*dono) else [_(SEM_APOLICE).format(_("Empresa") if c.transportadora else _("Documentos"))]
	sem_kg = [formatos.placa(v.placa) for v in veiculos(c) if v.tp_rod != CAVALO and not v.cap_kg]
	if sem_kg:
		falta.append(_(SEM_CAPACIDADE).format(", ".join(sem_kg), _("Empresa") if c.transportadora else _("Documentos")))
	return [*falta, _(SEGURO_DO_REPASSE if repasse else RC_V)]


# --- com que caminhão e por quanto ---


def _frota(c):
	return {"empresa": c.transportadora} if c.transportadora else {"caminhoneiro": c.caminhoneiro}


def veiculos(c):
	return frappe.db.get_values("Veiculo", _frota(c), ["name", "tipo", "placa", "eixos", "tp_rod", "cap_kg"], as_dict=True, order_by="creation asc")


def conjunto(c, veiculo=None, reboques=None):
	"""{veiculo, reboques (em JSON, como fica no registro), placas, eixos}: os escolhidos, com a soma real dos eixos."""
	dele = {v.name: v for v in veiculos(c)}
	if not veiculo:
		tracoes = [v.name for v in dele.values() if v.tipo == "Tração"]
		if len(tracoes) != 1:
			frappe.throw(_("Escolha o caminhão que vai levar a Carga.") if tracoes else _("Cadastre o caminhão antes de pegar Frete."))
		veiculo = tracoes[0]
	reboques = list(dict.fromkeys(frappe.parse_json(reboques) or []))
	if len(reboques) > MAXIMO_DE_REBOQUES:
		frappe.throw(_("Só cabem 3 reboques."))
	escolhidos = []
	for nome, tipo in ((veiculo, "Tração"), *((r, "Reboque") for r in reboques)):
		v = dele.get(nome)
		if not v or v.tipo != tipo:
			frappe.throw(_("Veículo não encontrado."), frappe.DoesNotExistError)
		if not v.eixos:
			frappe.throw(
				_("Informe quantos eixos tem o veículo {0}: o piso da ANTT depende disso.").format(formatos.placa(v.placa))
			)
		escolhidos.append(v)
	if not reboques and frappe.db.get_value("Veiculo", veiculo, "tp_rod") == CAVALO:
		frappe.throw(_("Cavalo mecânico não leva carga sozinho. Marque o reboque."))
	return frappe._dict(
		veiculo=veiculo, reboques=frappe.as_json(reboques, indent=None), placas=", ".join(v.placa for v in escolhidos), eixos=sum(v.eixos for v in escolhidos),
		capacidade_kg=_capacidade(escolhidos),
	)


def capacidade_de_agora(candidatura):
	"""A do conjunto da Candidatura com o cadastro de hoje, que é a que o Frete vai guardar ao fechar."""
	try:
		return conjunto(candidatura, candidatura.veiculo, candidatura.reboques).capacidade_kg
	except frappe.ValidationError:  # o caminhão saiu do cadastro: `_fechar` recusa e diz por quê
		frappe.clear_last_message()
		return 0


def _capacidade(veiculos):
	"""A capacidade total do conjunto, que a lei usa na Estadia (Lei 11.442/2007, art. 11, § 7º). O cavalo puxa e não carrega.
	Zero se faltar a de algum veículo: conta menor que a devida não serve."""
	kg = [v.cap_kg for v in veiculos if v.tp_rod != CAVALO]
	return sum(kg) if all(kg) else 0


def eixos(c, carga, veiculo=None, reboques=None):
	"""Os do caminhão escolhido. Sem escolha e sem um caminhão só para supor, os que a Carga pede."""
	try:
		return conjunto(c, veiculo, reboques).eixos
	except frappe.ValidationError:
		if veiculo:
			raise
		frappe.clear_last_message()
		return carga.eixos


def cod_mun(parada):
	"""O código IBGE guardado na Parada; na Carga publicada antes do #101, procurado agora na tabela de CEP."""
	return parada.cod_mun or ponto.cod_mun(parada.cep, parada.municipio, parada.uf)


def total(c, carga, valor):
	"""{valor, ibs, cbs, total}: a prévia do que a Nota deste Contratado vai cobrar, com IBS e CBS por cima do valor.
	`total` None quando não dá para calcular agora. O Simples e quem emite pela CNTA não somam nada."""
	# shortcut: uma consulta à Calculadora por candidato do regime normal; guardar na Candidatura se a lista crescer.
	sem = {"valor": flt(valor, 2), "ibs": None, "cbs": None, "total": None}
	nome = emitente(c)
	doc = nome and frappe.get_doc("Emitente", nome)
	if not doc or not (doc.regime or no_paa(doc)):
		return sem
	# shortcut: com várias entregas, a prévia usa o destino da última; somar uma prévia por CT-e se as alíquotas se afastarem.
	no_cte = frappe._dict(
		name=carga.name, subcontratacao=int(bool(carga.get("carga_pai"))), ind_ie_toma="1", valor_frete=valor, nfes=[1], origem_uf=carga.uf_origem,
		destino_uf=carga.uf_destino, destino_cod_mun=cod_mun(carga.paradas[-1]) or CAPITAL[carga.uf_destino],
	)  # fmt: skip
	try:
		grupo = tributos.do_cte(no_cte, doc, get_datetime(carga.coleta_inicio).replace(tzinfo=BRASILIA))["ibscbs"] or {}
	except (tributos.FalhaCalculadora, frappe.ValidationError):
		frappe.clear_messages()
		return sem
	ibscbs = grupo.get("gIBSCBS")
	if ibscbs and (carga.municipio_origem, carga.uf_origem) == (carga.municipio_destino, carga.uf_destino):
		return sem  # dentro da cidade sai NFS-e, e a base depende do ISS do município
	ibs, cbs = (flt(ibscbs["vIBS"], 2), flt(ibscbs["gCBS"]["vCBS"], 2)) if ibscbs else (0, 0)
	return {"valor": flt(valor, 2), "ibs": ibs, "cbs": cbs, "total": flt(flt(valor) + ibs + cbs, 2)}


def nome(c):
	"""Só o nome, para as listas: o `perfil` calcula também a Reputação."""
	return frappe.db.get_value("Empresa", c.transportadora, "razao_social") if c.transportadora else frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "nome")


def perfil(c):
	"""O que a Empresa vê de quem se candidatou, foi convidado ou fechou Frete com ela."""
	if c.transportadora:
		e = frappe.db.get_value("Empresa", c.transportadora, ["razao_social", "cnpj", "rntrc"], as_dict=True)
		quem = {"nome": e.razao_social, "tipo": _("Transportadora"), "documento": e.cnpj, "rntrc": e.rntrc}
	else:
		m = frappe.db.get_value("Caminhoneiro", c.caminhoneiro, ["nome", "caminho", "cpf", "rntrc"], as_dict=True)
		com_cnpj = m.caminho == adaptadores.CERTIFICADO_PROPRIO
		e = com_cnpj and frappe.db.get_value("Emitente", emitente(c), ["cnpj", "regime"], as_dict=True) or frappe._dict()
		# Só o MEI se reconhece aqui, pelo regime; os outros com CNPJ não se afirmam ETC: a categoria é da ANTT.
		tipo = _("Autônomo (TAC)") if not com_cnpj else _("Autônomo inscrito como MEI") if e.regime == "4" else _("Caminhoneiro com CNPJ")
		quem = {"nome": m.nome, "tipo": tipo, "documento": e.cnpj or mascarado(m.cpf) or "***", "rntrc": m.rntrc}
	dono = ("empresa", c.transportadora) if c.transportadora else ("caminhoneiro", c.caminhoneiro)
	return {**quem, "seguro": bool(apolice.da(*dono)), "reputacao": reputacao.de(**{k: v for k, v in campos(c).items() if v})}


def perfil_do_convidado(c):
	"""Antes do aceite, quem convida vê só o primeiro nome e a inicial do sobrenome: senão o convite viraria consulta de
	nome por CPF. Da Transportadora, que é pessoa jurídica, vê o perfil."""
	if c.transportadora:
		return perfil(c)
	primeiro, *resto = (frappe.db.get_value("Caminhoneiro", c.caminhoneiro, "nome") or "").split() or [""]
	nome = f"{primeiro} {resto[-1][0]}" if resto else primeiro
	return {"nome": nome, **dict.fromkeys(("tipo", "documento", "rntrc", "seguro", "reputacao"))}


def pessoas(c):
	"""Quem recebe os avisos do Contratado: o Caminhoneiro, ou os Gestores da Transportadora."""
	if c.transportadora:
		return pessoas_da_empresa(c.transportadora)
	return [papel_ativo.do_caminhoneiro(c.caminhoneiro)]


def pessoas_que_emitem(c):
	"""Na Transportadora, quem tem "emitir"; o Caminhoneiro emite a dele."""
	if not c.transportadora:
		return pessoas(c)
	emitem = frappe.db.get_values("Membro da Empresa", {"empresa": c.transportadora, "situacao": "Ativo", "pode_emitir": 1}, "pessoa", pluck=True)
	return [papel_ativo.destino(p, f"empresa:{c.transportadora}") for p in emitem]


def pessoas_da_empresa(empresa, pessoa=None):
	"""Os Gestores da Empresa e a `pessoa` da equipe que publicou."""
	if not empresa:  # o Frete externo (#107): quem contratou não tem conta
		return []
	membros = frappe.db.get_values("Membro da Empresa", {"empresa": empresa, "situacao": "Ativo"}, ["papel", "pessoa"], as_dict=True)
	return [papel_ativo.destino(p, f"empresa:{empresa}") for p in {m.pessoa for m in membros if m.papel == "Gestor" or m.pessoa == pessoa}]
