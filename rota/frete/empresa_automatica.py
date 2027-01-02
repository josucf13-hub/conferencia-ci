"""A Empresa que responde sozinha, para uma pessoa testar o Frete inteiro sem outra do outro lado. Só em site de teste (`empresa_de_teste.ligada`).

Um job por minuto entra como o Gestor da Empresa de teste e usa as ações do app, com as permissões de sempre. Cada Caminhoneiro e cada
Transportadora recebe uma Carga de cada situação, que só ele vê (`Carga.so_para`), e outra quando aquela acaba. Nada é gravado por fora,
menos a hora: para não esperar 9 horas por uma Estadia, `_recuar` leva o que já aconteceu para trás, como os testes fazem.
"""

import base64
import io
import random
from contextlib import contextmanager
from math import ceil

import frappe
from frappe.utils import add_days, add_to_date, get_datetime, getdate, now_datetime
from pypdf import PdfWriter

from rota.frete import cancelamento, carga, ciot, contratacao, contratado, estadia, moderacao, ocorrencia, pagamento, repassado
from rota.frete.empresa_de_teste import DOCTYPE, EMPRESAS, NAO_PAGA, PAGA, ligada
from rota.nucleo import empresa as empresas
from rota.nucleo import jobs, papel_ativo
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.entrar import pessoa_do_cpf

TUDO_CERTO, VAZIO, NA_ESTRADA = "Tudo certo", "A Empresa cancela com o caminhão vazio", "A Empresa cancela com a carga na estrada"
SEM_CARREGAR, ESTADIA, CAPACIDADE = "Ninguém carregou em 24 horas", "Atraso com Estadia", "A Empresa discorda da capacidade"
RECUSA, ATRASADO, CALOTE = "Recusa na entrega", "Pagamento atrasado", "Não paga"
CONTEINER, OUTRO, SEM_DOCUMENTO = "Contêiner com volta paga", "A Empresa escolhe outro", "Documento faltando na coleta"
CONVITE, SURPRESA = "Convite", "Surpresa"
# O que muda na Carga de cada situação. A ordem dá o dia da coleta: cada uma no seu, para a agenda não barrar a segunda.
SITUACOES = {
	TUDO_CERTO: {"modalidade": "Candidatura"}, VAZIO: {}, NA_ESTRADA: {}, SEM_CARREGAR: {}, ESTADIA: {}, CAPACIDADE: {}, RECUSA: {}, ATRASADO: {}, CALOTE: {},
	CONTEINER: {"tipo_carga": "Conteinerizada", "volta_vazia": None, "volta_contratada": 0, "produto": "Peças em contêiner", "ncm": "87089990"},
	OUTRO: {"modalidade": "Candidatura"}, SEM_DOCUMENTO: {}, CONVITE: {"modalidade": "Convite"}, SURPRESA: {},
}  # fmt: skip
DIAS_ENTRE_ELAS = 4  # a agenda conta o pior horário de cada janela e o descanso: com 2 dias, três Fretes seguidos já barram o próximo
SORTEIA = (TUDO_CERTO, VAZIO, NA_ESTRADA, SEM_CARREGAR, ESTADIA, CAPACIDADE, ATRASADO, SEM_DOCUMENTO)
HORAS_PARA_TRAS = {ESTADIA: 9, CAPACIDADE: 9, SEM_CARREGAR: 25}  # depois do Cheguei na coleta
CPFS = {PAGA: "00000001244", NAO_PAGA: "00000001325"}  # fictícios: nenhum teste nem exemplo do projeto usa estes
ABERTA, ENTREGUE, FECHADA = "Aberta", "Entregue", "Fechada"
LOCAIS = (
	("Coleta", "74000-000", "Goiânia", "GO", -16.68, -49.26),
	("Entrega", "38440-000", "Araguari", "MG", -18.6475, -48.1933),
)
ONDE_DEIXAR = {"cep": "38440-000", "uf": "MG", "municipio": "Araguari", "endereco": "Depósito de teste, 200"}


def andar():
	"""Job a cada minuto. A chave é conferida aqui e antes de cada passo."""
	if not ligada():
		return
	jobs.um_a_um("Empresa de teste sem cadastro", list(EMPRESAS), _preparar)
	jobs.um_a_um("Empresa de teste sem Carga", _faltam(), _publicar)
	jobs.um_a_um("Empresa de teste parada", frappe.db.get_values(DOCTYPE, {"estado": ["in", (ABERTA, ENTREGUE)]}, "name", order_by="creation asc", pluck=True), _andar)


# --- o cadastro ---


def _preparar(cnpj):
	if not ligada():
		return
	if not frappe.db.exists("Empresa", {"cnpj": cnpj}):
		pessoa = pessoa_do_cpf(CPFS[cnpj], None)  # sem e-mail: ninguém recebe os avisos dela
		emitente = frappe.get_doc({
			"doctype": "Emitente", "pessoa": pessoa.name, "razao_social": EMPRESAS[cnpj], "cnpj": cnpj,
			"logradouro": "Rua de Teste", "numero": "100", "bairro": "Centro", "municipio": "Goiânia", "uf": "GO", "codigo_municipio": "5208707", "cep": "74000000",
		}).insert()  # fmt: skip
		empresas.cadastrar(emitente, pessoa, cnpj=cnpj)
	with _como(cnpj):
		if falta := texto_legal.falta_aceitar():
			texto_legal.aceitar(falta["versao"])


@contextmanager
def _como(cnpj):
	antes = frappe.session.user
	pessoa = frappe.db.get_value("Membro da Empresa", {"empresa": _empresa(cnpj), "papel": "Gestor"}, "pessoa")
	frappe.set_user(frappe.db.get_value("Pessoa", pessoa, "usuario"))  # nosemgrep: frappe-setuser  # só o Gestor das duas Empresas de teste, com as permissões dele
	try:
		yield
	finally:
		frappe.set_user(antes)  # nosemgrep: frappe-setuser  # volta ao usuário do job


def _empresa(cnpj):
	return frappe.db.get_value("Empresa", {"cnpj": cnpj})


# --- as Cargas ---


def _faltam():
	"""(rótulo, para quem, lado, situação) de cada Carga que a pessoa não tem agora."""
	# Quem virou Empresa não abre mais o que chega ao cadastro de caminhoneiro.
	na_equipe = papel_ativo.na_equipe()
	donos = [(nome, "caminhoneiro") for nome, pessoa in frappe.db.get_values("Caminhoneiro", {}, ["name", "pessoa"]) if pessoa not in na_equipe]
	donos += [(nome, "empresa") for nome in set(frappe.db.get_values("Veiculo", {"empresa": ["is", "set"]}, "empresa", pluck=True))]
	tem = set(frappe.db.get_values(DOCTYPE, {"estado": ABERTA}, ["para", "situacao"]))
	return [(f"{s} de {para}", para, lado, s) for para, lado in donos for s in SITUACOES if (para, s) not in tem]


def _publicar(item):
	_rotulo, para, lado, situacao = item
	cnpj = NAO_PAGA if situacao == CALOTE else PAGA
	if not ligada() or moderacao.divida(_empresa(cnpj)):
		return
	dados = {
		"tipo_carga": "Carga Geral", "volta_vazia": "Não", "produto": "Arroz em sacas", "ncm": "10063021", "peso_kg": 10000, "quem_paga": "Remetente",
		"forma_de_pagamento": "PIX", "prazo_dias_uteis": 10, "modalidade": "Aceite imediato", **SITUACOES[situacao],
	}  # fmt: skip
	dia = DIAS_ENTRE_ELAS * list(SITUACOES).index(situacao) + 1
	paradas = [
		{
			"tipo": tipo, "cep": cep, "municipio": municipio, "uf": uf, "endereco": "Galpão de teste, 100", "latitude": latitude, "longitude": longitude,
			"janela_inicio": f"{add_days(getdate(), dia + i)} 06:00", "janela_fim": f"{add_days(getdate(), dia + i)} 20:00", "tem_internet": 1,
		}
		for i, (tipo, cep, municipio, uf, latitude, longitude) in enumerate(LOCAIS)
	]  # fmt: skip
	eixos = _eixos(para, lado)
	with _como(cnpj):
		volta = {c: dados[c] for c in ("volta_vazia", "volta_contratada") if c in dados}
		piso = carga.calcular_piso(paradas, dados["tipo_carga"], eixos, **volta)["piso"]
		valor = ceil(piso * 1.2 / 100) * 100
		nome = carga.publicar(paradas, eixos=eixos, veiculo_exigido=f"Caminhão de {eixos} eixos", valor=valor, adiantamento=round(valor * 0.3, 2), **dados)["name"]
		doc = frappe.get_doc(carga.DOCTYPE, nome)
		doc.so_para = para  # na mesma transação: ninguém chega a ver a Carga sem dono
		carga._gravar(doc)
	surpresa = random.choice(SORTEIA) if situacao == SURPRESA else None
	frappe.get_doc({"doctype": DOCTYPE, "carga": nome, "para": para, "situacao": situacao, "surpresa": surpresa, "estado": ABERTA}).insert()


def _eixos(para, lado):
	"""Os do maior caminhão dele, com a maior carreta se for cavalo mecânico."""
	veiculos = frappe.db.get_values("Veiculo", {lado: para}, ["tipo", "tp_rod", "eixos"], as_dict=True)
	maior = lambda tipo: max((v for v in veiculos if (v.tipo == "Reboque") == (tipo == "Reboque") and v.eixos), key=lambda v: v.eixos, default=None)  # noqa: E731
	tracao, reboque = maior("Tração"), maior("Reboque")
	if not tracao:
		return 3
	return tracao.eixos + (reboque.eixos if reboque and tracao.tp_rod == "03" else 0)


# --- os passos ---


def _andar(nome):
	if not ligada():
		return
	x = frappe.get_doc(DOCTYPE, nome)
	c = frappe.get_doc(carga.DOCTYPE, x.carga) if frappe.db.exists(carga.DOCTYPE, x.carga) else None
	if not c:  # a guarda já apagou a Carga
		return _mudar(x, estado=FECHADA)
	frete = frappe.db.get_value("Frete", {"carga": c.name, "contratado_em": ["is", "set"]}, order_by="contratado_em desc")
	if frete and frete != x.frete:  # a Carga reabriu e fechou de novo: a situação recomeça
		_mudar(x, frete=frete, feito="{}")
	with _como(frappe.db.get_value("Empresa", c.empresa, "cnpj")):
		if c.situacao in carga.ABERTAS:
			return _no_mural(x, c)
		f = frete and frappe.get_doc("Frete", frete)
		if f and f.situacao != "Cancelado":
			return _no_frete(x, f)
		if f and _espera_a_mercadoria(f):
			return cancelamento.devolvida(f.name) if _passou(x, "a mercadoria voltou", 5) else None
	return _mudar(x, estado=FECHADA)


def _no_mural(x, c):
	if c.modalidade == "Convite":
		convites = frappe.db.get_values("Frete", {"carga": c.name}, "situacao", pluck=True)
		documento = _documento(x.para)
		# Quem ainda não pode fechar Frete espera: tentar a cada minuto gastaria o limite de convites de todos.
		if not convites and not contratado.impedimento(contratado.por_documento(documento)):
			contratacao.convidar(c.name, documento)
		elif convites and "Convidado" not in convites:  # recusou, deixou vencer ou o Frete caiu: a próxima Carga traz outro convite
			cancelamento.cancelar_carga(c.name)
		return
	candidatura = frappe.db.get_value(contratacao.CANDIDATURA, {"carga": c.name, "situacao": "Enviada"}, order_by="creation asc")
	if candidatura and x.situacao == OUTRO:
		cancelamento.cancelar_carga(c.name)
	elif candidatura:
		contratacao.escolher(candidatura)


def _documento(para):
	return frappe.db.get_value("Caminhoneiro", para, "cpf") or frappe.db.get_value("Empresa", para, "cnpj")


def _espera_a_mercadoria(f):
	return frappe.db.exists(cancelamento.DOCTYPE, {"frete": f.name, "situacao": ["in", (cancelamento.CONCLUIDO, cancelamento.MANTIDO)], "espera_devolucao": 1, "devolvida_em": ["is", "not set"]})


def _no_frete(x, f):
	situacao = x.surpresa or x.situacao
	v = frappe.get_doc(contratacao.VIAGEM, {"frete": f.name})
	feita = repassado.execucao(v)[0]  # no repasse, quem roda é o TAC
	coleta = feita.paradas[0]
	_documentos(x, f, coleta, situacao)
	_responder_as_ocorrencias(x, f)
	if f.situacao == "Em execução":
		_na_viagem(x, f, v, feita, coleta, situacao)
	elif f.situacao == "Concluído":
		_depois_da_entrega(x, f, situacao)


def _documentos(x, f, coleta, situacao):
	"""O CIOT e o Vale-Pedágio, também os do caminhão novo de uma troca."""
	falta = contratacao.faltam(f)
	if "CIOT" in falta and contratado.gera_o_ciot(f) == "Contratante":
		if (abaixo := ciot.abrir(f.name)["falta_para_o_piso"]) and abaixo > 0:
			ciot.completar(f.name, f.valor + abaixo)
		ciot.registrar(f.name, f"{random.randrange(10**11, 10**12)}", placas=f.placas)
	if "Vale-Pedágio" in falta and (situacao != SEM_DOCUMENTO or coleta.saiu_em or (coleta.chegou_em and _passou(x, "pedágio", 5))):
		ciot.informar_pedagio(f.name, f.placas, "11.222.333/0001-81", f"{random.randrange(10**8, 10**9)}", 210.5)


def _responder_as_ocorrencias(x, f):
	if not frappe.db.exists(ocorrencia.DOCTYPE, {"frete": f.name, "situacao": ocorrencia.ABERTA}):
		return
	for o in ocorrencia.ver(f.name)["ocorrencias"]:
		if o.get("pode_responder"):
			ocorrencia.responder(o["name"], 1, o["acordo"]["valor"])
		elif o["recusa"] and o["recusa"]["pode_indicar"]:
			ocorrencia.onde_deixar(o["name"], **ONDE_DEIXAR)
		elif o["pode_encerrar"] and not o["recusa"] and _passou(x, f"encerrar {o['name']}", 10):
			ocorrencia.encerrar(o["name"], "A Empresa de teste leu e encerrou.")


def _na_viagem(x, f, v, feita, coleta, situacao):
	if situacao == VAZIO and feita.iniciada_em and not coleta.saiu_em:
		if _uma_vez(x, "recuar"):
			_recuar(f, v, feita, 2)
		cancelamento.cancelar(f.name, "Carga cancelada")
	elif situacao == NA_ESTRADA and feita.trajeto_em and not feita.paradas[-1].chegou_em:
		cancelamento.cancelar(f.name, "Carga cancelada")
	elif situacao in HORAS_PARA_TRAS and coleta.chegou_em and not coleta.saiu_em and _uma_vez(x, "recuar"):
		_recuar(f, v, feita, HORAS_PARA_TRAS[situacao])
		if situacao == CAPACIDADE and repassado.capacidade(f):  # sem o número no cadastro não há o que contestar
			estadia.contestar_capacidade(v.name, v.paradas[0].parada, "O número não parece o do documento do caminhão.")


def _recuar(f, v, feita, horas):
	"""Tudo o que já aconteceu neste Frete vai `horas` para trás junto: as contas saem da diferença entre uma hora e outra."""
	for viagem in {v.name, feita.name}:
		for doctype, filtro, campos in (
			("Viagem", "name", ("iniciada_em",)), ("Parada da Viagem", "parent", ("chegou_em",)),
			("Registro da Parada", "viagem", ("hora",)), ("Ponto do Trajeto", "viagem", ("hora",)),
		):  # fmt: skip
			for campo in campos:
				for nome, quando in frappe.db.get_values(doctype, {filtro: viagem, campo: ["is", "set"]}, ["name", campo]):
					frappe.db.set_value(doctype, nome, campo, add_to_date(quando, hours=-horas))
		frete = frappe.db.get_value("Viagem", viagem, "frete")
		frappe.db.set_value("Frete", frete, "contratado_em", add_to_date(frappe.db.get_value("Frete", frete, "contratado_em"), hours=-horas))


def _depois_da_entrega(x, f, situacao):
	if x.estado == ABERTA:
		_mudar(x, estado=ENTREGUE)  # a pessoa já recebe outra Carga desta situação
	if situacao in (ATRASADO, CALOTE) and _uma_vez(x, "vencer"):
		frappe.db.set_value("Frete", f.name, "concluido_em", add_days(f.concluido_em, -30))
	for nome, parcela in frappe.db.get_values(pagamento.CONTESTACAO, {"frete": f.name, "situacao": pagamento.COM_A_EMPRESA, "comprovante": ["is", "not set"]}, ["name", "parcela"]):
		if situacao == CALOTE:  # não responde: o prazo dela acaba, e o caso vai à equipe
			frappe.db.set_value(pagamento.CONTESTACAO, nome, "responder_ate", now_datetime())
		elif _passou(x, f"comprovante {nome}", 2):
			pagamento.comprovar(f.name, parcela, _comprovante())
	if frappe.db.count(pagamento.DOCTYPE, {"frete": f.name, "situacao": pagamento.RECEBIDO}) >= 2:  # o adiantamento e o final
		_mudar(x, estado=FECHADA)


def _comprovante():
	pdf, arquivo = PdfWriter(), io.BytesIO()
	pdf.add_blank_page(width=595, height=842)
	pdf.write(arquivo)
	return base64.b64encode(arquivo.getvalue()).decode()


# --- o que já foi feito ---


def _mudar(x, **campos):
	frappe.db.set_value(DOCTYPE, x.name, campos)
	x.update(campos)


def _uma_vez(x, passo):
	"""True na primeira vez. Fica gravado antes do passo, na mesma transação dele."""
	feito = frappe.parse_json(x.feito) or {}
	if passo in feito:
		return False
	_mudar(x, feito=frappe.as_json({**feito, passo: str(now_datetime())}, indent=None))
	return True


def _passou(x, passo, minutos):
	"""True `minutos` depois da primeira vez que se perguntou: a resposta que chega na hora não deixa ver a tela de espera."""
	_uma_vez(x, passo)
	return add_to_date(get_datetime(frappe.parse_json(x.feito)[passo]), minutes=minutos) <= now_datetime()
