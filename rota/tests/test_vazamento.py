"""Varredura de vazamento: nenhum perfil lê, muda nem descobre o que é de outro, por nenhuma porta HTTP do app.

Os métodos abertos saem do registro do próprio Frappe (`frappe.whitelisted`), não de uma lista: método novo sem caso
em CASOS falha o teste, e caso de método que não existe mais também.

Como acrescentar:
- Método novo: uma linha em CASOS. `alheio(...)` se ele recebe o nome de um registro: roda com o registro da vítima e
  com um que não existe, e as duas respostas têm de ser iguais. `da_sessao(...)` se ele só olha quem está logado.
  `so_papel(...)` se é do Desk. `publico("motivo")` se não mostra dado de ninguém.
- No Frete, cada registro tem mais de um dono, e quem está no mesmo Frete também é curioso: `_do_frete(...)` diz quem
  pode usar o método com aquele registro, e todos os outros, até os do mesmo Frete, recebem a resposta do que não existe.
- Registro novo de uma pessoa: um atributo na vítima (perfis.py, `vitima`) e o valor dele em `segredos`.
- Perfil novo: uma linha em `perfis` do cenário (perfis.py) e, se ele pode ver a vítima, o nome dele em DONOS.
- App ou módulo novo: DocType e método novos entram sozinhos; só o caso é escrito.
"""

import hashlib
import html
import functools
import importlib
import io
import json
import pkgutil
import re
import zipfile
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.model.base_document import get_controller
from frappe.tests import IntegrationTestCase
from werkzeug.wrappers import Response

import rota
from rota.emissor import dfe
from rota.emissor.test_danfe import chave_nfe, pdf_danfe
from rota.emissor.test_empresa import gerar_cnpj
from rota.emissor.test_ocr import PAGINAS as LINHAS_DA_DANFE
from rota.emissor.test_paa import CAMPOS_CNTA
from rota.frete import cnh, localizacao, meus_dados as meus_dados_do_frete, viagem
from rota.nucleo import adaptadores, formatos
from rota.nucleo.isolamento import Isolado
from rota.nucleo.test_entrar import gerar_cpf
from rota.tests import perfis
from rota.tests.escritas import aparece, escritas
from rota.tests.perfis import pedir

# Quem pode ver os registros de cada vítima; todos os outros perfis são os curiosos.
DA_TRANSPORTADORA = ("Transportadora", "Operador da Transportadora")
LADOS = ("Embarcador", *DA_TRANSPORTADORA)
PARTES = ("Motorista", *LADOS)
TAC = "TAC do Frete"
DONOS = {
	"tac": {"Caminhoneiro com CNPJ B"},
	"empresa": {"Gestor 1", "Operador 1", "Operador 1 sem emitir"},
	# --- os recortes do Frete (perfis.CenarioDoFrete) ---
	"frete": {*PARTES},
	"mercadoria": {*PARTES, "Recebedor"},
	"valores": {*LADOS},  # o Motorista não vê valor nem conta
	"frota": {*DA_TRANSPORTADORA},  # a Nota por dentro e quem dirige sem login: nem o Embarcador nem o Motorista
	"entrega": {"Recebedor"},
	"concluido": {"Embarcador", TAC, "Contador convidado"},
	"acordo": {"Segunda Empresa", TAC},  # o Embarcador é a primeira Empresa do mesmo caminhão, e não vê
	"repasse": {TAC, *DA_TRANSPORTADORA},  # o Embarcador não sabe o que a Transportadora paga ao TAC
	"complemento": {TAC, *DA_TRANSPORTADORA, "Contador convidado"},  # o CT-e, e não a Nota nem o Frete: o contador lê os do Emitente do TAC
	"pai": {*LADOS},
	"proprio": {TAC},
	"contador": {TAC, "Contador convidado"},
	"quem_convidou": {TAC, "Contador convidado", "Convidado"},  # o convite diz de que Emitente é, antes do aceite
	"convite": {"Convidado", TAC, "Admin da Entidade"},
	"entidade": {"Admin da Entidade", "Convidado"},
	"suspensao": {"Admin da Entidade", TAC},
	"patrocinio": {"Patrocinador", TAC},
	"equipe": set(),  # o parecer e a fila das Ocorrências paradas são do Desk: nem quem é parte do Frete lê
}
# Quem faz a chamada do dono no teste 3, quando o caso não diz em `so`.
O_DONO = {"tac": "Caminhoneiro com CNPJ B", "empresa": "Gestor 1", "frota": "Transportadora"}
NAO_EXISTE = "zzzzzzzzzz"
# (método, vítima, quem): é parte daquele Frete e já sabe que ele existe, então a recusa diz por quê: esta frase, e nada mais.
E_PARTE = {
	("rota.frete.dividida.ver", "concluido", "Embarcador"): (403, "Só quem leva a Carga faz isto."),  # contratou o `um_frete`
	("rota.frete.dividida.fechar", "concluido", "Embarcador"): (403, "Só quem leva a Carga faz isto."),
	("rota.frete.ocorrencia.ainda_aberta", "frete", "Motorista"): (403, "Quem responde é quem contratou ou quem leva a carga."),
	("rota.frete.ocorrencia.reabrir", "frete", "Motorista"): (403, "Quem responde é quem contratou ou quem leva a carga."),
	("rota.frete.nota.montar", "frota", "Motorista"): (417, "A Nota fica pronta quando o caminhão é liberado na coleta."),  # também pede (#112)
}
SORTEADOS = {"name", "parent", "creation", "modified"}
Caso = namedtuple("Caso", "tipo dados falso alvos dono revela cria sabe so", defaults=({}, ("tac", "empresa"), (), None, (), None, ()))


def alheio(dados, falso=("nota",), alvos=("tac", "empresa"), dono=None, revela=None, cria=(), sabe=None, so=()):
	"""`dados(v)`: os argumentos com o registro da vítima `v`. `falso`: quais deles viram um nome que não existe (ou um
	dict, ou uma função de `v`, com os valores falsos) na segunda chamada. `dono`: de quais vítimas o dono faz a mesma
	chamada e tem de receber outra resposta (sem isso, argumento errado passaria por proteção). `revela`: por que a
	resposta pode ser diferente, se a diferença é uma decisão do produto. `cria`: DocTypes que o curioso pode criar
	citando a vítima. `sabe(v)`: o que ele mesmo mandou de um jeito que não aparece nos argumentos. `so`: quem pode usar o
	método com este registro, no lugar de DONOS; o primeiro é quem faz a chamada do dono."""
	if not (callable(falso) or isinstance(falso, dict)):
		falso = dict.fromkeys(falso, NAO_EXISTE)
	return Caso("alheio", dados, falso, alvos, alvos if dono is None else dono, revela, cria, sabe, so)


def da_sessao(**dados):
	return Caso("sessao", lambda v: dados)


def so_papel(*papeis, **dados):
	return Caso("papel", lambda v: dados, alvos=("tac",), revela=papeis)


def publico(motivo):
	return Caso("publico", None, alvos=(), revela=motivo)


def _nota(**mais):
	return alheio(lambda v: {"nota": v.nota, **mais}, alvos=("tac", "empresa", "frota"))


def _do_frete(alvo, so, citados, **outros):
	"""`citados`: {argumento: atributo da vítima}, ou o nome dos dois quando é o mesmo. Todos viram um nome que não existe
	na segunda chamada. `outros`: os argumentos que não dizem de quem é."""
	citados = {citados: citados} if isinstance(citados, str) else citados
	so = (so,) if isinstance(so, str) else so
	return alheio(lambda v: {**{a: getattr(v, de) for a, de in citados.items()}, **outros}, tuple(citados), (alvo,), so=so)


def _preparada(**mais):
	return [alheio(lambda v: {"nota": v.preparada, **mais}, alvos=("empresa",)), _nota(**mais)]


def _outra_nfe(v):
	"""A mesma NF-e com outro código: válida, e em Nota nenhuma."""
	corpo = v.nfe[:35] + "00000001"
	return {"chave": corpo + dfe.digito(corpo)}


def _linhas_com(chave):
	"""A DANFE lida no celular, com a chave da vítima."""
	return [{"linhas": [{**x, "texto": chave} if x["texto"].replace(" ", "") == chave_nfe() else x for x in LINHAS_DA_DANFE[0]["linhas"]]}]


def _cpf_livre(v):
	"""Um CPF sem conta para cada vítima: as tentativas contam por CPF, e um só para todas chegaria antes ao limite."""
	return {"cpf": v.cpf_livre}


REMETENTE = {"papel": "Remetente", "nome": "TROCADO", "documento": "33444555000181"}
VEICULO = {"tipo": "Tração", "placa": "XYZ1A23", "tara": 9000, "tp_rod": "01", "tp_car": "02", "uf": "GO", "proprietario_sou_eu": 1}
EMISSOR, NUCLEO, FRETE = "rota.emissor.", "rota.nucleo.", "rota.frete."
MES = frappe.utils.today()[:7]
CARGA = perfis.CenarioDoFrete().dados(produto="Carga do curioso")
PLACAS = "XYZ1A23"
PROPOSTA = {
	"inicio": frappe.utils.today(), "fim": str(frappe.utils.add_days(frappe.utils.today(), 20)), "eixos": 3, "veiculo_exigido": "Truck 3 eixos",
	"preco_por": "Km", "valor_km": 6, "forma_de_pagamento": "PIX", "prazo_dias_uteis": 5, "adiantamento": 0,
}  # fmt: skip
REPASSE = {"valor": 5000, "forma_de_pagamento": "PIX", "prazo_dias_uteis": 5}
REST_DO_FRETE = "o nome do Frete é sorteado: 403 no lugar de 404 só diz que ele existe a quem já o tem"
CHAVE_DO_MDFE = "52261212345678000195580010000000011000000010"
# O Frete completado depois do CT-e: o do Embarcador com a Transportadora, e o dela com o TAC.
COM_COMPLEMENTO = (
	_do_frete("valores", LADOS, {"carga": "completado_pai_carga"}), _do_frete("repasse", (TAC, *DA_TRANSPORTADORA), {"carga": "completado_filho_carga"}),
)  # fmt: skip

CASOS = {
	# --- a API genérica do Frappe ---
	"rota.nucleo.api_generica.get": alheio(lambda v: {"doctype": "Nota", "name": v.nota}, ("name",)),
	# --- Emissor: a Nota ---
	EMISSOR + "emissao.salvar": [
		_nota(produto="TROCADO"),
		alheio(lambda v: {"veiculo": v.veiculo}, ("veiculo",)),
		alheio(lambda v: {"reboques": [{"reboque": v.veiculo}]}, {"reboques": [{"reboque": NAO_EXISTE}]}, dono=()),  # é tração
		alheio(lambda v: {"motorista": v.motorista}, ("motorista",), ("empresa",)),
		alheio(lambda v: {"empresa": v.empresa}, ("empresa",), ("empresa",)),
		alheio(lambda v: {"foto": v.foto}, ("foto",), dono=()),  # a foto só some, a resposta é a mesma
		alheio(lambda v: {"nfes": [{"name": v.linha_nfe, "chave": "1" * 44}]}, {"nfes": [{"name": NAO_EXISTE, "chave": "1" * 44}]}, dono=()),
		alheio(lambda v: {"participantes": [{"name": v.linha_participante, **REMETENTE}]}, {"participantes": [{"name": NAO_EXISTE, **REMETENTE}]}, dono=()),
	],
	EMISSOR + "emissao.ler": _nota(),
	EMISSOR + "emissao.copiar": _preparada(),
	EMISSOR + "emissao.conferir_cidade": alheio(
		lambda v: {"municipio": "Goiânia", "uf": "GO", "empresa_da_nota": v.empresa}, ("empresa_da_nota",), ("empresa",)
	),
	EMISSOR + "emissao.emitir": _nota(),
	EMISSOR + "emissao.completar_averbacao": _nota(averbacao="123"),
	EMISSOR + "emissao.baixar": [_nota(tipo="CT-e", formato="xml"), _nota(tipo="CT-e"), _nota(tipo="MDF-e", formato="xml")],
	EMISSOR + "emissao.enviar_ao_motorista": _nota(canal="E-mail"),
	EMISSOR + "viagens.listar": da_sessao(),
	EMISSOR + "viagens.ler": alheio(lambda v: {"nota": v.nota}, dono=("empresa",)),
	EMISSOR + "viagens.baixar": alheio(lambda v: {"nota": v.nota, "tipo": "CT-e"}, dono=("empresa",)),
	EMISSOR + "viagens.encerrar": alheio(lambda v: {"nota": v.nota}, dono=("empresa",)),
	EMISSOR + "eventos.cancelar": _nota(justificativa="Frete desfeito pelo contratante", viagem_iniciada=0),
	EMISSOR + "eventos.encerrar": _nota(),
	EMISSOR + "eventos.incluir_condutor": _nota(nome="CURIOSO", cpf="12345678909"),
	EMISSOR + "eventos.corrigir": _nota(grupo="compl", campo="xObs", valor="curioso"),
	EMISSOR + "eventos.insucesso": _nota(motivo="2", foto="Rk9UTw=="),
	EMISSOR + "eventos.cancelar_insucesso": _nota(),
	EMISSOR + "correcao.preparar": _nota(motivo="valor_a_menos", valor="99999"),
	EMISSOR + "eventos.mdfe_abertos": [da_sessao(), alheio(lambda v: {"veiculo": v.veiculo}, ("veiculo",), dono=("tac",))],
	EMISSOR + "notas.listar": [
		da_sessao(), da_sessao(inicio=0, mes="2026-12", situacao="autorizadas"),
		alheio(lambda v: {"busca": f"remetente {v.marca}"}, {"busca": f"remetente {NAO_EXISTE}"}),
	],
	EMISSOR + "notas.recentes": da_sessao(),
	EMISSOR + "notas.da_nota": _nota(),
	EMISSOR + "notas.baixar_evento": alheio(lambda v: {"nota": v.nota, "evento": v.evento}),
	EMISSOR + "notas.zip_do_mes": Caso("sessao", lambda v: {"mes": frappe.utils.today()[:7]}),
	EMISSOR + "notas.zip_da_conta": da_sessao(),
	EMISSOR + "notas.trava_legal": _nota(marcar=1, motivo="processo do curioso"),
	EMISSOR + "ciot.encerrar": _nota(),
	EMISSOR + "nff.guardar_mdfe": _nota(chave=CHAVE_DO_MDFE),
	EMISSOR + "nff.encerrei": _nota(),
	EMISSOR + "nff.refazer": _nota(),
	EMISSOR + "nff.guardar_chaves": _nota(cte=CHAVE_DO_MDFE, mdfe=CHAVE_DO_MDFE),
	EMISSOR + "subcontratacao.ler_cte": da_sessao(chave="1" * 44),
	EMISSOR + "subcontratacao.buscar_mdfe": _nota(),
	EMISSOR + "subcontratacao.guardar_mdfe": _nota(chave=CHAVE_DO_MDFE),
	EMISSOR + "subcontratacao.baixar_mdfe": _nota(),
	EMISSOR + "subcontratacao.tirar_mdfe": _nota(mdfe="x"),
	EMISSOR + "fila.resposta": alheio(lambda v: {"pedido": v.pedido}, ("pedido",)),
	# --- Emissor: DANFE e foto ---
	EMISSOR + "danfe.conferir_chave": [
		alheio(lambda v: {"chave": v.nfe}, _outra_nfe),
		alheio(lambda v: {"chave": v.nfe, "nota": v.nota}),
	],
	EMISSOR + "danfe.ler_arquivo": alheio(lambda v: {"arquivo": pdf_danfe(chave=v.nfe), "nota": v.nota}, sabe=lambda v: [v.nfe]),
	EMISSOR + "danfe.sugerir_quem_paga": alheio(
		lambda v: {"transportador_documento": v.cnpj}, {"transportador_documento": "11222333000181"}, dono=()
	),
	EMISSOR + "crlv.ler": alheio(lambda v: {"foto": v.foto}, ("foto",)),
	EMISSOR + "crlv.resultado": alheio(lambda v: {"foto": v.foto}, ("foto",)),
	EMISSOR + "ocr.pedir_envio": da_sessao(tipo="image/jpeg"),
	EMISSOR + "ocr.ler": alheio(lambda v: {"foto": v.foto, "nota": v.nota}, ("foto",)),
	EMISSOR + "ocr.resultado": alheio(lambda v: {"foto": v.foto, "nota": v.nota}, ("foto",)),
	EMISSOR + "ocr.ler_linhas": alheio(lambda v: {"paginas": _linhas_com(v.nfe), "nota": v.nota}, sabe=lambda v: [v.nfe]),
	EMISSOR + "ocr.envio_simulado": alheio(lambda v: {"par": v.foto}, ("par",), dono=()),  # o par é sorteado, não é o nome da foto
	# --- Emissor: Nota preparada ---
	EMISSOR + "preparada.enviar": _preparada(),
	EMISSOR + "preparada.cancelar": _preparada(),
	EMISSOR + "preparada.aceitar": _preparada(),
	EMISSOR + "preparada.devolver": _preparada(motivo="motivo do curioso"),
	EMISSOR + "preparada.ler": _preparada(),
	EMISSOR + "preparada.listar": da_sessao(),
	EMISSOR + "preparada.abrir": alheio(
		lambda v: {"codigo": v.codigo}, ("codigo",), ("empresa",),
		revela="quem tem o código recebeu o e-mail da Empresa: a tela diz para entrar com a conta certa (#88)",
	),
	# --- Emissor: liberação, suspensão e Desk ---
	EMISSOR + "liberacao.minha": da_sessao(),
	EMISSOR + "prontidao.posso_emitir": da_sessao(),
	EMISSOR + "liberacao.testar_cnpj": [da_sessao(uf="GO"), _nota(uf="GO")],
	EMISSOR + "antt.conferir_rntrc": da_sessao(rntrc="12345678"),
	EMISSOR + "antt.conferir_nota": _preparada(),
	EMISSOR + "liberacao.confirmar": [da_sessao(), _nota()],
	EMISSOR + "suspensao.minha_suspensao": da_sessao(),
	EMISSOR + "suspensao.recorrer": da_sessao(texto="recurso do curioso"),
	EMISSOR + "visao_geral.o_que_falta": so_papel("System Manager"),
	EMISSOR + "desk.resumo": so_papel("System Manager", nota="x"),
	EMISSOR + "desk.baixar_xml": so_papel("System Manager", nota="x", linha="x"),
	EMISSOR + "desk.conferir_xml": so_papel("System Manager", nota="x", linha="x"),
	EMISSOR + "desk.conferir_auditoria": so_papel("System Manager"),
	EMISSOR + "visao_geral.assinaturas_atrasadas": so_papel("System Manager"),
	# --- Núcleo: a conta e o cadastro ---
	NUCLEO + "entrar.pedir_codigo": alheio(
		lambda v: {"cpf": v.cpf}, {"cpf": gerar_cpf()}, dono=(),
	),
	NUCLEO + "entrar.entrar": alheio(lambda v: {"cpf": v.cpf, "codigo": "000000"}, {"cpf": gerar_cpf()}, dono=(),
		revela="diz que há um código pedido e ainda não usado; não diz se o CPF tem conta"),
	NUCLEO + "retomada.retomar": alheio(lambda v: {"cpf": v.cpf, "email": "curioso@exemplo.com"}, _cpf_livre, dono=()),
	NUCLEO + "retomada.confirmar": alheio(lambda v: {"cpf": v.cpf, "codigo": "000000"}, _cpf_livre, dono=()),
	NUCLEO + "aparelho.desafio": da_sessao(),
	NUCLEO + "aparelho.meu_aparelho": da_sessao(),
	NUCLEO + "aparelho.pedir_codigo": da_sessao(chave_aparelho="invalida"),
	NUCLEO + "aparelho.emitir_por_este": da_sessao(codigo="000000", chave_aparelho="invalida", pin_secret="000000"),
	NUCLEO + "aparelho.pedir_pin": da_sessao(ligado=1, pin_secret="000000"),
	NUCLEO + "cadastro.caminhos": publico("os dois caminhos e os preços, iguais para todos"),
	NUCLEO + "cadastro.listar_entidades": publico("nomes das Entidades, para a pessoa escolher a dela no cadastro"),
	NUCLEO + "cadastro.meu_cadastro": da_sessao(),
	NUCLEO + "cadastro.salvar_caminhoneiro": da_sessao(celular="61955554444"),
	NUCLEO + "cadastro.mudar_lembrete": da_sessao(ligado=1),
	NUCLEO + "cadastro.mudar_whatsapp": da_sessao(aceito=0),
	NUCLEO + "cadastro.mudar_aviso_email": da_sessao(email="aviso-curioso@exemplo.com"),
	NUCLEO + "meus_dados.baixar": da_sessao(),
	NUCLEO + "cadastro.salvar_veiculo": alheio(lambda v: {"nome": v.veiculo, **VEICULO}, ("nome",), dono=("tac",)),
	NUCLEO + "cadastro.remover_veiculo": alheio(lambda v: {"nome": v.veiculo}, ("nome",), dono=("tac",)),
	NUCLEO + "cadastro.salvar_apolice": da_sessao(seguradora="S", seguradora_cnpj="55666777000181", apolice="1"),
	NUCLEO + "cadastro.remover_apolice": da_sessao(),
	NUCLEO + "certificado.enviar": da_sessao(pfx_secret="bm9wZQ==", password="x", arquivo="curioso.pfx"),
	NUCLEO + "certificado.meu_certificado": da_sessao(),
	NUCLEO + "certificado.salvar_emitente": da_sessao(numero="99"),
	NUCLEO + "certificado.conferir_inscricao": da_sessao(uf="GO", ie="102233445"),
	NUCLEO + "certificado.remover": da_sessao(confirmar=1),
	NUCLEO + "conta.antes_de_excluir": da_sessao(),
	NUCLEO + "conta.excluir": da_sessao(),
	NUCLEO + "consulta.cep": publico("endereço público pelo CEP"),
	NUCLEO + "consulta.cnpj": publico("cadastro público da Receita pelo CNPJ"),
	NUCLEO + "vinculo_paa.enviar": da_sessao(arquivo_secret="bm9wZQ=="),
	NUCLEO + "vinculo_paa.meu_vinculo": da_sessao(),
	# --- Núcleo: chamados ---
	NUCLEO + "chamado.abrir": [
		alheio(lambda v: {"texto": "curioso", "nota": v.nota}),
		alheio(lambda v: {"texto": "curioso", "emitente": v.emitente}, ("emitente",)),
	],
	NUCLEO + "chamado.meus": da_sessao(),
	NUCLEO + "chamado.ver": alheio(lambda v: {"ticket": v.ticket}, ("ticket",)),
	# --- Núcleo: Empresa ---
	NUCLEO + "empresa.criar": da_sessao(),
	NUCLEO + "empresa.eu_dirijo": da_sessao(),
	NUCLEO + "empresa.minha": da_sessao(),
	NUCLEO + "empresa.salvar": da_sessao(rntrc="11112222"),
	NUCLEO + "empresa.convidar": alheio(
		lambda v: {"cpf": v.cpf, "email": "curioso@exemplo.com"}, {"cpf": gerar_cpf()}, dono=(), cria=("Membro da Empresa",),
	),
	NUCLEO + "empresa.convites": da_sessao(),
	NUCLEO + "empresa.aceitar": alheio(
		lambda v: {"membro": v.convite, "codigo": "000000", "chave_aparelho": "invalida", "pin_secret": "135790"}, ("membro",), ("empresa",)
	),
	NUCLEO + "empresa.mudar": alheio(lambda v: {"membro": v.membro, "papel": "Gestor"}, ("membro",), ("empresa",)),
	NUCLEO + "empresa.remover": alheio(lambda v: {"membro": v.membro}, ("membro",), ("empresa",)),
	NUCLEO + "empresa.remover_aparelho": alheio(lambda v: {"nome": v.aparelho_da_equipe}, ("nome",), ("empresa",)),
	NUCLEO + "empresa.salvar_veiculo": alheio(lambda v: {"nome": v.veiculo, **VEICULO}, ("nome",), dono=("empresa",)),
	NUCLEO + "empresa.salvar_motorista": alheio(lambda v: {"motorista": v.motorista, "nome": "TROCADO"}, ("motorista",), ("empresa",)),
	NUCLEO + "empresa.convidar_motorista": alheio(lambda v: {"motorista": v.motorista}, ("motorista",), ("empresa",)),
	NUCLEO + "empresa.tirar_acesso": alheio(lambda v: {"motorista": v.motorista}, ("motorista",), ("empresa",)),
	NUCLEO + "empresa.remover_da_frota": [
		alheio(lambda v: {"doctype": "Veiculo", "nome": v.veiculo}, ("nome",), dono=("empresa",)),
		alheio(lambda v: {"doctype": "Motorista", "nome": v.motorista}, ("nome",), ("empresa",)),
	],
	# --- Núcleo: plano e parceiros ---
	NUCLEO + "plano.meu_plano": da_sessao(),
	NUCLEO + "plano.assinar": da_sessao(ciclo="Mensal"),
	NUCLEO + "plano.cancelar": da_sessao(),
	NUCLEO + "plano.mudar_forma": da_sessao(),
	NUCLEO + "plano.eventos_do_asaas.webhook": da_sessao(id="evt_curioso", event="PAYMENT_RECEIVED"),
	NUCLEO + "doctype.assinatura.assinatura.atrasadas": so_papel("System Manager"),
	NUCLEO + "plano.eventos_do_asaas.simular_pagamento": so_papel("System Manager", assinatura=NAO_EXISTE),
	NUCLEO + "plano.eventos_do_asaas.criar_webhook": so_papel("System Manager"),
	NUCLEO + "parceiro.enviar": da_sessao(cnpj="11222333000181", cpf="12345678909", pfx_secret="bm9wZQ==", password="x"),
	NUCLEO + "parceiro.meus_parceiros": da_sessao(),
	NUCLEO + "parceiro.confirmar": da_sessao(),
	NUCLEO + "parceiro.tirar_permissao": da_sessao(parceiro=NAO_EXISTE),
	NUCLEO + "doctype.parceiro_de_certificado.parceiro_de_certificado.gerar_credencial": so_papel("System Manager", parceiro=NAO_EXISTE),
	# --- Núcleo: Desk e trilha ---
	NUCLEO + "doctype.configuracao_do_emissor.configuracao_do_emissor.enviar_a1": so_papel(
		"System Manager", qual="cnta", pfx_secret="bm9wZQ==", password="x"
	),
	NUCLEO + "doctype.configuracao_do_emissor.configuracao_do_emissor.testar_conexao": so_papel("System Manager", integracao="email"),
	NUCLEO + "doctype.texto_legal.texto_legal.pendente": da_sessao(),
	NUCLEO + "doctype.texto_legal.texto_legal.aceitar": da_sessao(versao="0"),
	NUCLEO + "doctype.tabela_do_rntrc.tabela_do_rntrc.atualizar": so_papel("System Manager"),
	NUCLEO + "doctype.tabela_do_rntrc.tabela_do_rntrc.anexar": so_papel("System Manager"),
	NUCLEO + "fontes.conferir_agora": so_papel("System Manager", nome="Bancos"),
	NUCLEO + "fontes.ja_vi": so_papel("System Manager", nome="Bancos"),
	NUCLEO + "fontes.aprovar": so_papel("System Manager", nome="Bancos", inicio="2027-01-01"),
	NUCLEO + "listas.bancos": da_sessao(),
	NUCLEO + "listas.seguradoras": da_sessao(),
	NUCLEO + "listas.buscar_ncm": da_sessao(texto="soja"),
	NUCLEO + "isolamento.pode_ouvir": [alheio(lambda v: {"doctype": "Nota", "name": v.nota}, ("name",)), da_sessao(doctype="Nota")],
	NUCLEO + "trilha.registrar_consulta": so_papel("Auditor da Trilha", usuario="Administrator", consulta="x"),
	NUCLEO + "trilha.identificar": so_papel("Encarregado de Dados", cpf="12345678909"),
	# --- Emissor: o contador, pela sessão dele ou por chave de API ---
	EMISSOR + "contador.documentos": [da_sessao(mes=MES), _do_frete("contador", ("Contador convidado", TAC), "emitente", mes=MES)],
	EMISSOR + "contador.relacao_do_mes": [da_sessao(mes=MES), _do_frete("contador", ("Contador convidado", TAC), "emitente", mes=MES)],
	EMISSOR + "contador.zip_do_mes": [da_sessao(mes=MES), _do_frete("contador", ("Contador convidado", TAC), "emitente", mes=MES)],
	EMISSOR + "contador.baixar": [
		_do_frete("contador", ("Contador convidado", TAC), {"emitente": "emitente", "chave": "cte"}),
		# Sem o Emitente só passa a chave de API, que não é um perfil: nem o contador da Nota recebe outra resposta.
		alheio(lambda v: {"chave": v.cte}, ("chave",), ("concluido",), dono=(), so=("Contador convidado", TAC)),
	],
	# --- Núcleo: o que veio com o Frete ---
	NUCLEO + "aparelho.perdi": da_sessao(),
	NUCLEO + "api_generica.get": [
		alheio(lambda v: {"doctype": "Frete", "name": v.frete}, ("name",), ("valores",), revela=REST_DO_FRETE, so=LADOS),
		alheio(lambda v: {"doctype": "Nota", "name": v.nota}, ("name",), ("tac", "empresa", "frota")),
		da_sessao(doctype="Frete", filters={"condutor_cpf": ["like", "%"]}),
	],
	NUCLEO + "app_nativo.conta": da_sessao(),
	NUCLEO + "app_nativo.inicio": publico("as chaves públicas e as opções do app, as mesmas da página de entrada na web"),
	NUCLEO + "avisos.escolher": da_sessao(tipo="convite", canal="email", ligado=True),
	NUCLEO + "avisos.lidos": da_sessao(ate="2020-01-01 00:00:00"),
	NUCLEO + "avisos.meus": da_sessao(),
	NUCLEO + "avisos.preferencias": da_sessao(),
	NUCLEO + "avisos.registrar_celular": da_sessao(token="celular-do-curioso", sistema="android"),
	NUCLEO + "cadastro.entidade_do_convite": publico("o nome da Entidade, a quem tem o link dela; os nomes já estão em listar_entidades"),
	NUCLEO + "cadastro.pedir_aviso_da_cnta": da_sessao(),
	NUCLEO + "contador.aceitar": _do_frete("convite", "Convidado", {"acesso": "convite_de_contador"}),
	NUCLEO + "contador.contadores": da_sessao(),
	NUCLEO + "contador.convidar": alheio(
		lambda v: {"cpf": v.cpf, "email": "curioso@exemplo.com"}, {"cpf": gerar_cpf()}, ("proprio",), dono=(), cria=("Acesso do Contador",),
	),
	NUCLEO + "contador.criar_chave": _do_frete("contador", "Contador convidado", "acesso", vence_em="2099-01-01"),
	NUCLEO + "contador.meus": da_sessao(),
	NUCLEO + "contador.retirar": _do_frete("contador", TAC, "acesso"),
	NUCLEO + "contador.revogar_chave": _do_frete("contador", "Contador convidado", "chave"),
	NUCLEO + "motorista.abrir_convite": alheio(
		lambda v: {"codigo": v.codigo_do_motorista}, ("codigo",), ("convite",), so=("Convidado",),
		revela="o código tem 24 bytes e só vai ao e-mail do convidado; quem abre com outro CPF lê que o convite é de outra pessoa",
	),
	NUCLEO + "motorista.aceitar": alheio(
		lambda v: {"codigo": v.codigo_do_motorista}, ("codigo",), ("convite",), so=("Convidado",),
		revela="o mesmo de abrir_convite: quem tem o código lê que o convite é de outra pessoa, e não de quem",
	),
	NUCLEO + "motorista.convidar": _do_frete("frete", "Transportadora", "motorista"),
	NUCLEO + "motorista.da_frota": da_sessao(),
	NUCLEO + "motorista.deixar": _do_frete("frete", "Motorista", "motorista"),
	NUCLEO + "motorista.onde_dirijo": da_sessao(),
	NUCLEO + "motorista.remover": _do_frete("frete", "Transportadora", "motorista"),
	NUCLEO + "motorista.salvar": _do_frete("frete", "Transportadora", "motorista", nome="TROCADO"),
	NUCLEO + "papel_ativo.meus": da_sessao(),
	NUCLEO + "papel_ativo.trocar": da_sessao(papel="empresa:" + NAO_EXISTE),
	NUCLEO + "plano.aceitar_patrocinio": _do_frete("patrocinio", TAC, {"convite": "patrocinio"}),
	# Sem dono no teste 3: o convite é um só, e aceitar_patrocinio já o gastou. Os dois o acham pela mesma função.
	NUCLEO + "plano.recusar_patrocinio": _do_frete("patrocinio", TAC, {"convite": "patrocinio"})._replace(dono=()),
	NUCLEO + "plano.sair_do_patrocinio": da_sessao(),
	# --- Frete: a Carga e o Mural ---
	FRETE + "carga.calcular_piso": da_sessao(**{c: CARGA[c] for c in ("paradas", "tipo_carga", "eixos", "valor")}),
	FRETE + "carga.ler": [
		_do_frete("valores", LADOS, "carga"), _do_frete("repasse", (TAC, *DA_TRANSPORTADORA), {"carga": "filho_carga"}),
		_do_frete("concluido", ("Embarcador", TAC), {"carga": "um_carga"}), _do_frete("acordo", ("Segunda Empresa", TAC), {"carga": "dois_carga"}),
		*COM_COMPLEMENTO,
	],
	# O CEP é o da coleta da vítima: o ponto que a Empresa dela confirmou não pode vir como sugestão (#94b).
	FRETE + "carga.sugerir_ponto": da_sessao(cep="74000-000"),
	FRETE + "carga.marcar_ponto": da_sessao(cep="74000-000", latitude=-16.7, longitude=-49.3),
	FRETE + "carga.minhas": da_sessao(),
	FRETE + "carga.mudar_valor": _do_frete("valores", "Embarcador", "carga", valor=7000),
	FRETE + "carga.mural": da_sessao(),
	FRETE + "carga.publicar": da_sessao(**CARGA),
	FRETE + "agenda.pedir_revisao": _do_frete("concluido", (TAC, "Embarcador"), {"carga": "feito_carga"}),
	FRETE + "agenda.salvar_jornada": da_sessao(horas=2),
	FRETE + "empregado.pedir_revisao": _do_frete("acordo", (TAC, "Segunda Empresa"), {"carga": "por_convite"}),
	FRETE + "moderacao.denunciar": _do_frete("valores", LADOS, "carga", motivo="Outro", relato="curioso"),
	FRETE + "moderacao.meus_bloqueios": da_sessao(),
	FRETE + "moderacao.minhas_denuncias": da_sessao(),
	FRETE + "moderacao.recorrer": _do_frete("patrocinio", "Patrocinador", "bloqueio", texto="curioso"),
	FRETE + "prioridade.entidades": da_sessao(),
	FRETE + "mapa.pedaco": publico("o pedaço do mapa que a tela pede: igual para todos, sem dado de ninguém"),
	# --- Frete: contratar ---
	# Ninguém aceita a Carga que já foi fechada: não há dono que receba outra resposta.
	FRETE + "contratacao.aceitar": alheio(lambda v: {"carga": v.carga, "valor": 6543.21}, ("carga",), ("valores",), dono=()),
	FRETE + "contratacao.candidatar": alheio(lambda v: {"carga": v.carga, "valor": 6543.21}, ("carga",), ("valores",), dono=()),
	FRETE + "contratacao.candidatos": _do_frete("acordo", "Segunda Empresa", {"carga": "no_mural"}),
	FRETE + "contratacao.condicoes": _do_frete("acordo", (TAC, "Segunda Empresa"), {"carga": "por_convite"}),
	FRETE + "contratacao.convidar": _do_frete("acordo", "Segunda Empresa", {"carga": "por_convite"}, documento="12345678909"),
	FRETE + "contratacao.da_carga": [
		_do_frete("valores", LADOS, "carga"), _do_frete("repasse", (TAC, *DA_TRANSPORTADORA), {"carga": "filho_carga"}),
		_do_frete("acordo", ("Segunda Empresa", TAC), {"carga": "dois_carga"}),
	],
	FRETE + "contratacao.escolher": _do_frete("acordo", "Segunda Empresa", "candidatura"),
	FRETE + "contratacao.meus": da_sessao(),
	FRETE + "contratacao.responder": _do_frete("acordo", TAC, {"frete": "convite_de_frete"}, aceita=0),
	FRETE + "contratacao.retirar": _do_frete("acordo", TAC, "candidatura"),
	FRETE + "dividida.fechar": _do_frete("concluido", TAC, {"frete": "um_frete"}, soma=4500),
	FRETE + "dividida.ver": _do_frete("concluido", TAC, {"frete": "um_frete"}),
	FRETE + "externo.abrir": [da_sessao(), _do_frete("proprio", TAC, {"frete": "externo_frete"})],
	FRETE + "externo.registrar": da_sessao(  # com o documento errado, para não ocupar a agenda de quem serve a outros casos
		**{c: CARGA[c] for c in ("paradas", "tipo_carga", "produto", "peso_kg", "valor", "quem_paga", "forma_de_pagamento")}, nome="CURIOSO", documento="1",
	),
	FRETE + "periodo.aceitar": _do_frete("acordo", (TAC, "Segunda Empresa"), "contrato"),
	FRETE + "periodo.calcular_valor": _do_frete("acordo", ("Segunda Empresa", TAC), "contrato", **{c: CARGA[c] for c in ("paradas", "tipo_carga")}),
	FRETE + "periodo.encerrar": _do_frete("acordo", (TAC, "Segunda Empresa"), "contrato"),
	FRETE + "periodo.fechar": _do_frete("acordo", "Segunda Empresa", {"carga": "por_convite"}),
	FRETE + "periodo.meus": da_sessao(),
	FRETE + "periodo.pedir_troca": _do_frete("acordo", (TAC, "Segunda Empresa"), {"contrato": "contrato", "veiculo": "veiculo_do_tac"}),
	FRETE + "periodo.propor": alheio(
		lambda v: {**PROPOSTA, "documento": v.cpf}, {"documento": gerar_cpf()}, ("proprio",), dono=(), cria=("Contrato por Periodo", "Aviso"),
		revela="a Empresa só convida quem já usa o app, e a recusa diz que o CPF não está nele; de quem está, só o primeiro nome e a inicial",
	),
	FRETE + "periodo.publicar": _do_frete(
		"acordo", ("Segunda Empresa", TAC), "contrato",
		**{c: CARGA[c] for c in ("paradas", "tipo_carga", "produto", "ncm", "peso_kg", "quem_paga", "volta_vazia")},
	),
	FRETE + "periodo.responder_troca": _do_frete("acordo", ("Segunda Empresa", TAC), "contrato", placas=PLACAS, aceita=1),
	# --- Frete: repasse (#114) ---
	FRETE + "repasse.abrir": _do_frete("frota", DA_TRANSPORTADORA, {"frete": "pai_frete"}),
	FRETE + "repasse.publicar": _do_frete("frota", DA_TRANSPORTADORA, {"frete": "pai_frete"}, **REPASSE),
	FRETE + "repasse.retirar": _do_frete("frota", DA_TRANSPORTADORA, {"frete": "pai_frete"}),
	# --- Frete: CIOT, Vale-Pedágio e Nota ---
	FRETE + "ciot.abrir": [_do_frete("valores", LADOS, "frete"), _do_frete("repasse", (TAC, *DA_TRANSPORTADORA), {"frete": "filho_frete"})],
	FRETE + "ciot.cancelei": _do_frete("valores", LADOS, "frete", numero="000000000000"),
	FRETE + "ciot.completar": _do_frete("valores", LADOS, "frete", valor=1),
	FRETE + "ciot.desistir": _do_frete("valores", LADOS, "frete"),
	FRETE + "ciot.encerrei": _do_frete("valores", LADOS, "frete", numero="000000000000"),
	FRETE + "ciot.informar_pedagio": _do_frete("valores", LADOS, "frete", placas=PLACAS, fornecedor="11222333000181", comprovante="1", valor=1),
	FRETE + "ciot.registrar": _do_frete("valores", LADOS, "frete", numero="000000000000", placas=PLACAS),
	FRETE + "ciot.sem_pedagio": _do_frete("valores", LADOS, "frete", placas=PLACAS),
	FRETE + "ciot.trocar_caminhao": _do_frete("valores", (*DA_TRANSPORTADORA, "Embarcador"), {"frete": "frete", "veiculo": "veiculo_do_tac"}),
	FRETE + "ciot_gerado.encerrar": _do_frete("valores", LADOS, "frete", referencia=NAO_EXISTE),
	FRETE + "ciot_gerado.gerar": _do_frete("valores", LADOS, "frete", placas=PLACAS),
	FRETE + "nota.montar": _do_frete("frota", DA_TRANSPORTADORA, "viagem"),
	# --- Frete: quem dirige e a Viagem ---
	FRETE + "atribuicao.atribuir": _do_frete("frota", DA_TRANSPORTADORA, "viagem"),
	FRETE + "atribuicao.minhas": da_sessao(),
	FRETE + "atribuicao.opcoes": _do_frete("frota", DA_TRANSPORTADORA, "viagem"),
	FRETE + "atribuicao.pedir_revisao": _do_frete("frota", DA_TRANSPORTADORA, "viagem"),
	FRETE + "atribuicao.responder": _do_frete("frete", "Motorista", {"viagem": "por_aceitar_viagem"}, aceita=1),
	FRETE + "cadastro.entrar": da_sessao(),
	FRETE + "cadastro.salvar_cnh": da_sessao(numero="012.345.678-90", categoria="AE", validade="2030-05-10"),
	FRETE + "viagem.abrir": [
		da_sessao(), _do_frete("frete", PARTES, "frete"), _do_frete("repasse", (TAC, *DA_TRANSPORTADORA), {"frete": "filho_frete"}),
		_do_frete("concluido", ("Embarcador", TAC), {"frete": "um_frete"}), _do_frete("acordo", ("Segunda Empresa", TAC), {"frete": "dois_frete"}),
	],
	FRETE + "viagem.foto": _do_frete("frete", PARTES, "registro"),
	FRETE + "telefone.ver": [
		_do_frete("frete", PARTES, "frete"), _do_frete("repasse", (TAC, *DA_TRANSPORTADORA), {"frete": "filho_frete"}),
	],
	FRETE + "telefone.informar": da_sessao(telefone="(62) 3333-0000"),
	FRETE + "viagem.iniciar_trajeto": _do_frete("frete", "Motorista", "viagem"),
	FRETE + "viagem.registrar": _do_frete(
		"frete", "Motorista", {"viagem": "viagem", "parada": "parada"}, tipo="Chegada", foto="x", foto_hash="x", id_local="curioso", relogios={}
	),
	FRETE + "viagem.sair": _do_frete("frete", "Motorista", "viagem"),
	FRETE + "localizacao.enviar": _do_frete("frete", "Motorista", "viagem", pontos=[], envio={}),
	FRETE + "localizacao.escolher": da_sessao(ligada=True, texto=localizacao.TEXTO),
	FRETE + "localizacao.tela": da_sessao(),
	FRETE + "localizacao.ver": _do_frete("frete", LADOS, "viagem"),
	# O DACTE mostra o valor ao Motorista por decisão: só a ele, e só na Viagem dele.
	FRETE + "filas.cartao": so_papel("System Manager"),
	FRETE + "fiscalizacao.dacte": _do_frete("frete", "Motorista", "viagem"),
	FRETE + "fiscalizacao.abriu": _do_frete("frete", "Motorista", "viagem", id_local="curioso", relogios={}),
	FRETE + "ocorrencia.abrir": _do_frete("frete", PARTES, "viagem", tipo="Avaria", descricao="curioso", id_local="curioso"),
	FRETE + "ocorrencia.retomar": _do_frete("frete", PARTES, "viagem"),
	FRETE + "ocorrencia.ver": _do_frete("frete", PARTES, "frete"),
	FRETE + "ocorrencia.foto": _do_frete("frete", PARTES, "ocorrencia"),
	FRETE + "ocorrencia.concluir_parcial": _do_frete("frete", PARTES, "ocorrencia"),
	FRETE + "ocorrencia.encerrar": _do_frete("frete", PARTES, "ocorrencia", resolucao="curioso"),
	FRETE + "ocorrencia.informar_boletim": _do_frete("frete", PARTES, "ocorrencia", boletim="1"),
	FRETE + "ocorrencia.onde_deixar": _do_frete("frete", PARTES, "ocorrencia", cep="74000-000", uf="GO", municipio="Goiânia", endereco="Rua, 1"),
	FRETE + "ocorrencia.propor": _do_frete("frete", PARTES, "ocorrencia", valor=1),
	FRETE + "ocorrencia.responder": _do_frete("frete", PARTES, "ocorrencia", aceito=1, valor=1),
	FRETE + "ocorrencia.ainda_aberta": _do_frete("frete", LADOS, "ocorrencia"),
	FRETE + "ocorrencia.reabrir": [
		_do_frete("frete", LADOS, "ocorrencia"),
		_do_frete("proprio", TAC, {"ocorrencia": "ocorrencia_do_externo"}),  # no Frete externo, só quem o registrou
	],
	FRETE + "ocorrencia.restante": _do_frete("frete", PARTES, "ocorrencia"),
	# --- Frete: a entrega ---
	FRETE + "recebedor.abrir": _do_frete("entrega", "Recebedor que saiu", {"codigo": "link"}, nome="Curioso da Doca"),
	FRETE + "recebedor.aprovar": _do_frete("entrega", "Recebedor", {"recebedor": "colega"}),
	FRETE + "recebedor.confirmar": _do_frete("entrega", "Recebedor", "entrega"),
	FRETE + "recebedor.enviar_nfe": _do_frete("frete", "Embarcador", {"viagem": "viagem", "parada": "parada_da_entrega"}, arquivo="x"),
	FRETE + "recebedor.minhas": da_sessao(),
	FRETE + "recebedor.reenviar": _do_frete("frete", LADOS, {"viagem": "viagem", "parada": "parada_da_entrega"}),
	FRETE + "recebedor.remover": _do_frete("entrega", "Recebedor", {"recebedor": "colega"}),
	# --- Frete: o dinheiro ---
	FRETE + "pagamento.comprovante": _do_frete("valores", LADOS, "frete", parcela="Adiantamento"),
	FRETE + "pagamento.comprovar": _do_frete("valores", LADOS, "frete", parcela="Adiantamento", arquivo="x"),
	FRETE + "pagamento.historico": [_do_frete("valores", LADOS, "carga"), *COM_COMPLEMENTO],
	FRETE + "pagamento.marcar": _do_frete("valores", (*DA_TRANSPORTADORA, "Embarcador"), "frete", parcela="Pagamento final", recebi=1),
	FRETE + "pagamento.meus": da_sessao(),
	FRETE + "pagamento.salvar_conta": da_sessao(parentesco="curioso"),
	FRETE + "estadia.contestar": _do_frete("valores", LADOS, "estadia", motivo="curioso"),
	FRETE + "estadia.contestar_capacidade": _do_frete("valores", LADOS, {"viagem": "viagem", "parada": "parada"}, motivo="curioso"),
	FRETE + "estadia.mandar_documento": _do_frete("valores", DA_TRANSPORTADORA, "estadia", foto="x", foto_hash="x"),
	FRETE + "cancelamento.abrir": _do_frete("valores", LADOS, "frete"),
	FRETE + "cancelamento.conferir": _do_frete("valores", LADOS, "frete"),
	FRETE + "cancelamento.cancelar_carga": _do_frete("valores", "Embarcador", "carga"),
	FRETE + "cancelamento.cancelar": _do_frete("valores", LADOS, "frete", motivo="Carga cancelada"),
	FRETE + "cancelamento.cancelei_nfse": _do_frete("valores", LADOS, "frete"),
	FRETE + "cancelamento.devolvida": _do_frete("valores", LADOS, "frete"),
	FRETE + "cancelamento.dizer_onde": _do_frete("valores", LADOS, "frete", municipio="Goiânia", uf="GO"),
	FRETE + "recurso.recorrer": _do_frete("valores", "Transportadora", "frete", motivo="curioso"),
	FRETE + "despesa.apagar": _do_frete("proprio", TAC, "despesa"),
	FRETE + "despesa.da_viagem": _do_frete("proprio", TAC, {"viagem": "feito_viagem"}),
	FRETE + "despesa.foto": _do_frete("proprio", TAC, "despesa"),
	FRETE + "despesa.lancar": _do_frete("proprio", TAC, {"viagem": "feito_viagem"}, tipo="Diesel", valor=1, data=frappe.utils.today()),
	FRETE + "resumo.do_mes": da_sessao(),
	FRETE + "resumo.baixar": [da_sessao(mes=MES, formato="csv"), da_sessao(mes=MES, formato="pdf")],
	# --- Frete: a Reputação ---
	FRETE + "avaliacao.avaliar": _do_frete(
		"concluido", (TAC, "Embarcador"), {"frete": "feito_frete"}, notas={"pagamento_em_dia": 5, "espera": 4, "informacao_correta": 5}
	),
	FRETE + "avaliacao.contestar": alheio(
		lambda v: {"sobre": v.avaliacao["sobre"], "registro": v.avaliacao["name"], "texto": "curioso"}, ("registro",), ("concluido",), so=(TAC,)
	),
	FRETE + "avaliacao.minha": da_sessao(),
	# --- Frete: a Entidade e o patrocínio ---
	FRETE + "entidade.aceitar": _do_frete("convite", "Convidado", {"convite": "convite_da_entidade"}),
	FRETE + "entidade.aceitar_termo": _do_frete("entidade", "Admin da Entidade", {"entidade": "raiz"}, versao="curioso"),
	FRETE + "entidade.criar_abaixo": _do_frete(
		"entidade", "Admin da Entidade", {"entidade": "raiz"}, nome="Entidade do curioso", cnpj="1", cpf="12345678909", email="curioso@exemplo.com"
	),
	FRETE + "entidade.definir_percentual": _do_frete("entidade", "Admin da Entidade", {"entidade": "raiz"}, percentual=1),
	FRETE + "entidade.minha": da_sessao(),
	FRETE + "entidade.minhas": da_sessao(),
	FRETE + "entidade.painel": _do_frete("entidade", "Admin da Entidade", {"entidade": "raiz"}),
	FRETE + "entidade.recorrer": _do_frete("suspensao", TAC, "suspensao", texto="curioso"),
	FRETE + "entidade.responder": _do_frete("entidade", "Admin da Entidade", {"entidade": "raiz", "membro": "membro"}, aprovar=1),
	FRETE + "entidade.retirar_suspensao": _do_frete("entidade", "Admin da Entidade", {"entidade": "raiz", "membro": "membro"}),
	FRETE + "entidade.suspender": _do_frete(
		"entidade", "Admin da Entidade", {"entidade": "raiz", "membro": "membro"}, motivo="Uso indevido de um benefício", descricao="curioso"
	),
	FRETE + "patrocinio.convidar": [
		alheio(
			lambda v: {"cnpj": v.cnpj}, {"cnpj": gerar_cnpj()}, ("proprio",), dono=(),
			cria=("Cobertura", "Patrocinador", "Assinatura", "Aviso"), so=("Patrocinador",),  # ele já convidou este CNPJ, e sabe
		),
		_do_frete("entidade", "Admin da Entidade", {"entidade": "raiz", "membro": "membro"}),
	],
	FRETE + "patrocinio.painel": [da_sessao(), _do_frete("entidade", "Admin da Entidade", {"entidade": "raiz"})],
	FRETE + "patrocinio.parar": _do_frete("patrocinio", "Patrocinador", {"patrocinado": "patrocinio"}),
}  # fmt: skip
# Mudam o próprio curioso; rodam por último para os outros casos o acharem inteiro.
# Apagam o que é de quem chama; ficam para o teste 4, depois que todos já serviram à varredura.
# O que quem dirige pode ver da Nota da Empresa, e a cópia dos dados dele, com o próprio celular.
DIRIGE = "Dirige a viagem da Empresa 1"
DO_MOTORISTA = (EMISSOR + "viagens.", NUCLEO + "meus_dados.baixar")
SEM_NADA_A_LER = (EMISSOR + "notas.zip_do_mes", EMISSOR + "notas.zip_da_conta", EMISSOR + "liberacao.minha", NUCLEO + "isolamento.pode_ouvir")
# O Frete, o contador e a frota pedem o cadastro ou o convite antes, com a frase que diz o que fazer (rota/frete/papel.py).
RECUSA_CLARA = "primeiro o seu cadastro|Pe[^ ]+a um convite a ele|Termine antes o cadastro|o documento pelo nome|na equipe de nenhuma Empresa"
POR_ULTIMO = (NUCLEO + "empresa.criar", NUCLEO + "certificado.remover", NUCLEO + "aparelho.perdi", NUCLEO + "conta.excluir")
# No teste 3 o dono mexe no que é dele: o que acaba com o registro vai depois de quem ainda precisa dele.
ACABAM = ("remover", "apagar", "retirar", "cancelar", "responder", "patrocinio.parar")

# O registro só cresce, e cresce de propósito (a recusa fica na trilha): não conta como mudança na vítima.
SO_CRESCE = {"Evento de Auditoria", "Dados do Evento", "Codigo de Acesso", "E-mail Simulado", "WhatsApp Simulado", "Alerta", "Hash do Dia"}
DO_FRAPPE = ("User", "File", "User Permission", "Has Role", "DocShare", "Comment", "Version", "__Auth")


def metodos():
	"""{caminho: verbos} de cada método aberto do app, depois de importar todos os módulos dele."""
	for modulo in pkgutil.walk_packages(rota.__path__, "rota."):
		if not re.search(r"(^|\.)(test_|tests)", modulo.name):
			importlib.import_module(modulo.name)
	achados = {}
	for funcao in frappe.whitelisted:
		funcao = getattr(funcao, "__func__", funcao)
		if funcao.__module__.startswith("rota.") and ".test" not in funcao.__module__:
			modulo = funcao.__module__
			achados[f"{modulo}.{funcao.__qualname__}"] = frappe.allowed_http_methods_for_whitelisted_func[funcao]
	return achados


def doctypes():
	"""Os DocTypes do app, lidos dos arquivos."""
	dados = [json.loads(a.read_text()) for a in Path(rota.__path__[0]).glob("*/doctype/*/*.json")]
	return sorted(d["name"] for d in dados if d.get("doctype") == "DocType")


@functools.cache
def colunas_de_texto(tabela):
	colunas = frappe.db.sql(f"show columns from `{tabela}`", as_dict=True)  # nosemgrep  # nome de tabela do código
	return [c.Field for c in colunas if re.match(r"(var)?char|\w*text|enum|json", c.Type)]


def casos(nome):
	caso = CASOS[nome]
	return caso if isinstance(caso, list) else [caso]


def texto(resposta):
	"""O corpo inteiro que a pessoa recebe, com o que está dentro do ZIP."""
	corpo = resposta.get_data()
	if corpo.startswith(b"PK"):
		with zipfile.ZipFile(io.BytesIO(corpo)) as pacote:
			corpo = b"\n".join([*(n.encode() for n in pacote.namelist()), *(pacote.read(n) for n in pacote.namelist())])
	return corpo.decode("utf-8", "replace") + json.dumps(dict(resposta.headers))


class TestMontagemQuebrada(IntegrationTestCase):
	def test_a_montagem_que_quebra_no_meio_devolve_a_configuracao_da_cnta(self):
		antes = frappe.db.get_singles_dict(adaptadores.CONFIG)
		cenario = perfis.Cenario()
		with patch.object(perfis.Cenario, "vitima", side_effect=RuntimeError("quebrou")), self.assertRaises(RuntimeError):
			cenario.montar()
		cenario.desmontar()
		depois = frappe.db.get_singles_dict(adaptadores.CONFIG)
		for campo in CAMPOS_CNTA:
			self.assertEqual(depois.get(campo), antes.get(campo), campo)

	def test_o_frete_que_quebra_no_meio_devolve_os_ajustes_da_equipe(self):
		"""Inclusive o que não estava no valor de um site novo, e a chave dos vários papéis, que o teste liga depois."""
		de_fora = perfis.CenarioDoFrete()
		de_fora.guardar_os_ajustes()
		self.addCleanup(de_fora.devolver_os_ajustes)
		frappe.get_single("Parametros do Frete").update({"aviso_do_contrato": 7}).save(ignore_permissions=True)  # como o Desk: grava o formulário inteiro
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		def ajustes():
			singles = {d: {c: str(x) for c, x in frappe.db.get_singles_dict(d).items()} for d in perfis.AJUSTES}
			return singles, frappe.get_all("Resposta do Simulador", {"parent": adaptadores.CONFIG}, ["name", "integracao", "resposta"], order_by="name asc")

		def quebrar(cenario):
			perfis.ComPapeis.ligar(cenario)
			adaptadores.escolher_resposta("cnh", cnh.FORA)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			self.assertNotEqual(ajustes(), antes)
			raise RuntimeError("quebrou")

		antes, cenario = ajustes(), perfis.CenarioDoFrete()
		with patch.object(perfis.CenarioDoFrete, "frete_da_transportadora", quebrar), self.assertRaises(RuntimeError):
			cenario.montar()
		cenario.desmontar()
		self.assertEqual(ajustes(), antes)


class ComPerfis(IntegrationTestCase):
	cenarios = {"c": perfis.Cenario}  # montados nesta ordem e desmontados na contrária

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.perfis, cls.vitimas = {}, {}
		for nome, classe in cls.cenarios.items():
			cenario = classe()
			setattr(cls, nome, cenario)
			cls.addClassCleanup(cenario.desmontar)
			cenario.montar()
			cls.perfis.update(cenario.perfis)
			cls.vitimas.update(cenario.vitimas)
		# Quem montou por último pode ter derrubado a sessão de um dos primeiros. O arquivo e a página não avisam; esta chamada, sim.
		for nome, perfil in cls.perfis.items():
			if perfil.usuario != "Guest" and pedir(perfil, "/api/method/frappe.auth.get_logged_user").json.get("message") != perfil.usuario:
				raise AssertionError(f"{nome} não está com a sessão dele")

	def curiosos(self, alvo, so=(), metodo=""):
		return {nome: p for nome, p in self.perfis.items() if nome not in (so or self.donos(alvo, metodo))}

	def donos(self, alvo, metodo=""):
		"""Quem dirige a viagem da vítima só deixa de ser curioso nos métodos dele: no resto, a Nota é de outro."""
		return DONOS[alvo] | ({DIRIGE} if alvo == "empresa" and metodo.startswith(DO_MOTORISTA) else set())

	def alheias(self, quem, metodo=""):
		"""{alvo: vítima} de tudo o que `quem` não pode ver."""
		return {alvo: v for alvo, v in self.vitimas.items() if quem not in self.donos(alvo, metodo)}

	def nada_alheio(self, resposta, quem, enviado=(), metodo=""):
		self.assertLess(resposta.status_code, 500, texto(resposta)[:600])
		for alvo, v in self.alheias(quem, metodo).items():
			self.assertEqual(self.achar_segredos(resposta, v, [*enviado, self.da_frota(v, quem, metodo)]), [], alvo)

	def da_frota(self, v, quem, metodo):
		"""A vítima também dirige pela frota da Empresa 1, que digitou o CPF e o e-mail dela no convite: só isso, e só na tela da frota."""
		mostra = "c" in self.cenarios and v is self.c.tac_vitima and quem in DONOS["empresa"] and metodo.startswith((NUCLEO + "empresa.", NUCLEO + "motorista.da_frota"))
		return [v.ator.cpf, v.ator.email] if mostra else []

	def chamar(self, perfil, metodo, dados, verbos=("GET",)):
		verbo = "post" if "POST" in verbos else "put" if "PUT" in verbos else "get"
		return pedir(perfil, f"/api/method/{metodo}", verbo, dados)

	def falsos(self, caso, v):
		return {**caso.dados(v), **(caso.falso(v) if callable(caso.falso) else caso.falso)}

	def achar_segredos(self, resposta, v, enviado=()):
		"""O que é da vítima e apareceu na resposta, fora o que o próprio curioso mandou."""
		corpo, enviado = texto(resposta), json.dumps(enviado, default=str)
		return sorted(s for s in v.segredos if aparece(s, corpo) and not aparece(s, enviado))

	def igualar(self, resposta, dados):
		"""A resposta sem o que muda por si: os valores mandados viram o mesmo texto, e o registro novo, sem nome nem hora."""
		corpo = re.sub(r"[0-9a-f]{40,64}", "<sorteado>", resposta.get_data().decode("utf-8", "replace"))  # o id do erro no Frappe
		mandados = re.findall(r'"([^"]{8,})"', json.dumps(dados, ensure_ascii=False))
		valores = {escrita for s in mandados for escrita in escritas(s) if escrita in corpo}
		for valor in sorted(valores, key=len, reverse=True):
			corpo = corpo.replace(valor, "<valor>")
		try:
			corpo = json.loads(corpo, object_hook=lambda d: {c: x for c, x in d.items() if c not in SORTEADOS})
		except ValueError:
			pass
		return resposta.status_code, corpo

	def banco(self, v):
		"""Cada linha do app (e do Frappe) que cita a vítima, para comparar antes e depois."""
		return self.bancos({"v": v})["v"]

	def bancos(self, vitimas):
		"""O `banco` de cada vítima, com uma leitura só."""
		frappe.db.rollback()  # leitura nova: enxerga o que o HTTP gravou
		linhas = {alvo: {} for alvo in vitimas}
		segredos = tuple(set().union(*(v.segredos for v in vitimas.values())))
		for doctype in [*doctypes(), *DO_FRAPPE]:
			if doctype in SO_CRESCE or (doctype != "__Auth" and frappe.get_meta(doctype).issingle):
				continue
			tabela = doctype if doctype == "__Auth" else f"tab{doctype}"
			# O banco separa as linhas que citam alguém, porque as sobras de outras rodadas passam de cem mil. Ele não olha
			# maiúscula nem acento, então pode trazer a mais, nunca a menos: quem decide é a comparação exata logo abaixo.
			cita = " or ".join(f"`{c}` in %(segredos)s" for c in colunas_de_texto(tabela))
			for linha in frappe.db.sql(f"select * from `{tabela}` where {cita}", {"segredos": segredos}, as_dict=True):  # nosemgrep  # nomes de tabela do código
				valores = {x for x in linha.values() if isinstance(x, str)}
				for volatil in ("last_active", "last_login", "last_ip"):
					linha.pop(volatil, None)
				for alvo, v in vitimas.items():
					if not valores.isdisjoint(v.segredos):
						linhas[alvo][doctype, str(linha.get("name") or linha.get("fieldname"))] = linha
		return linhas

	def sem_mudanca(self, v, antes, depois=None):
		depois = self.banco(v) if depois is None else depois
		for chave in {*antes, *depois}:
			self.assertEqual(depois.get(chave), antes.get(chave), f"mudou no banco: {chave}")

	def criados(self, caso):
		frappe.db.rollback()  # leitura nova: enxerga o que o HTTP gravou
		return {(doctype, nome) for doctype in caso.cria for nome in frappe.get_all(doctype, pluck="name")}

	def desfazer(self, caso, antes):
		for doctype, nome in self.criados(caso) - antes:
			frappe.db.delete(doctype, {"name": nome})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def conferir(self, nome, caso, v, quem, perfil, dados, verbos):
		antes = self.criados(caso)
		if nome == NUCLEO + "entrar.pedir_codigo":  # os logins de antes contam no limite por CPF, com ou sem conta
			frappe.db.delete("Codigo de Acesso", {"cpf": ["in", [dados["cpf"], self.falsos(caso, v)["cpf"]]]})
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
		try:
			resposta = self.chamar(perfil, nome, dados, verbos)
		finally:
			self.desfazer(caso, antes)  # a segunda resposta não pode trazer o que a primeira criou
		da_frota = self.da_frota(v, quem, nome)
		self.nada_alheio(resposta, quem, [dados, caso.sabe and caso.sabe(v)], nome)
		if caso.tipo == "papel":
			self.assertEqual(resposta.status_code, 403)
		elif recusa := E_PARTE.get((nome, *caso.alvos, quem)):
			(mensagem,) = (json.loads(m)["message"] for m in json.loads(resposta.json["_server_messages"]))
			self.assertEqual((resposta.status_code, mensagem), recusa)
		elif caso.falso and not caso.revela:
			falsos = self.falsos(caso, v)
			try:
				inexistente = self.chamar(perfil, nome, falsos, verbos)
			finally:
				self.desfazer(caso, antes)
			self.assertEqual(
				self.igualar(resposta, [dados, da_frota]), self.igualar(inexistente, [falsos, da_frota]),
				"a resposta do registro alheio é diferente da de um que não existe",
			)  # fmt: skip


class ComOFrete(ComPerfis):
	"""Os dois cenários: quem é do Frete é curioso no Emissor, e o contrário."""

	cenarios = {"c": perfis.Cenario, "f": perfis.CenarioDoFrete}


class SoOFrete(ComPerfis):
	cenarios = {"f": perfis.CenarioDoFrete}


class TestAVarreduraEnxerga(ComOFrete):
	def test_acha_o_dado_da_vitima_cru_ou_com_pontos(self):
		"""Com a tela no formato do Brasil, procurar só os números deixava passar o CPF com pontos de outra pessoa."""
		for alvo, v in self.c.vitimas.items():
			com_pontos = {
				v.cpf: formatos.documento(v.cpf), v.cnpj: formatos.documento(v.cnpj), v.placa: formatos.placa(v.placa),
				v.nfe: formatos.chave(v.nfe), v.chave: formatos.chave(v.chave), v.celular: formatos.telefone(v.celular),
			}  # fmt: skip
			for cru, escrito in com_pontos.items():
				for texto_ in (cru, escrito):
					with self.subTest(alvo=alvo, texto=texto_):
						resposta = Response(json.dumps({"message": f"Fale com {texto_}."}))
						self.assertIn(cru, self.achar_segredos(resposta, v))  # a chave traz também o CNPJ dentro dela
						for mandado in (cru, escrito):  # o que o próprio curioso mandou pode voltar
							self.assertNotIn(cru, self.achar_segredos(resposta, v, [mandado]))

	def test_acha_o_segredo_do_frete_em_cada_escrita(self):
		"""O CPF do Recebedor e o do Motorista, a chave e o resto do Frete, do jeito que a tela do Brasil escreve."""
		com_pontos = 0
		for alvo, v in self.f.vitimas.items():
			for cru in v.segredos:
				for escrita in escritas(cru):
					com_pontos += escrita != cru
					with self.subTest(alvo=alvo, texto=escrita):
						self.assertIn(cru, self.achar_segredos(Response(json.dumps({"message": f"Fale com {escrita}."}, ensure_ascii=False)), v))
		self.assertGreater(com_pontos, 3)


class TestMetodos(ComOFrete):
	def test_1_todo_metodo_aberto_tem_caso_e_todo_caso_tem_metodo(self):
		abertos = set(metodos())
		self.assertEqual(sorted(abertos - set(CASOS)), [], "método aberto sem caso de vazamento em CASOS")
		self.assertEqual(sorted(set(CASOS) - abertos), [], "caso de um método que não existe mais")

	def test_2_nenhum_metodo_mostra_muda_nem_confirma_o_registro_de_outro(self):
		verbos = metodos()
		for nome in sorted({*CASOS} - {*POR_ULTIMO}):
			if nome not in verbos:
				continue  # o teste 1 já falhou por ele
			for caso in casos(nome):
				if caso.tipo == "sessao":
					self.conferir_a_sessao(nome, caso.dados(None), verbos[nome])
					continue
				for alvo in caso.alvos:
					v = self.vitimas[alvo]
					antes = self.banco(v)
					dados = caso.dados(v)
					for quem, perfil in self.curiosos(alvo, caso.so, nome).items():
						with self.subTest(metodo=nome, vitima=alvo, quem=quem, dados=[*dados]):
							self.conferir(nome, caso, v, quem, perfil, dados, verbos[nome])
					with self.subTest(metodo=nome, vitima=alvo, dados=[*dados], banco="igual"):
						self.sem_mudanca(v, antes)

	def conferir_a_sessao(self, nome, dados, verbos):
		"""O método que só olha quem está logado responde o mesmo para todas as vítimas: uma chamada por perfil serve a
		todas. Primeiro vão juntos os que não são donos de nada; cada dono vai sozinho, porque pode mudar o que é dele."""
		donos = set().union(*DONOS.values())
		grupos = [[q for q in self.perfis if q not in donos], *([q] for q in self.perfis if q in donos)]
		antes = self.bancos(self.vitimas)
		for grupo in grupos:
			for quem in grupo:
				with self.subTest(metodo=nome, quem=quem, dados=[*dados]):
					self.nada_alheio(self.chamar(self.perfis[quem], nome, dados, verbos), quem, [dados], nome)
			depois = self.bancos(self.vitimas)
			for alvo in self.alheias(grupo[0], nome):
				with self.subTest(metodo=nome, quem=grupo, vitima=alvo, banco="igual"):
					self.sem_mudanca(self.vitimas[alvo], antes[alvo], depois[alvo])
			antes = depois

	def test_2b_quem_acabou_de_criar_a_conta_abre_as_telas_sem_erro(self):
		"""Sem cadastro não há papel, e a leitura de Nota recusava a pessoa no Início e em Notas (hml, 30/12/2026)."""
		nova, erros = self.c.perfis["Conta nova"], {}
		self.assertFalse({"Caminhoneiro", "Equipe da Empresa"} & {*frappe.get_roles(nova.usuario)})
		for nome, verbos in metodos().items():
			for caso in casos(nome):
				# Baixar sem ter documento é recusa em português; ouvir a lista de Notas em tempo real é só do Desk.
				if "GET" in verbos and caso.tipo == "sessao" and nome not in SEM_NADA_A_LER:
					resposta = self.chamar(nova, nome, caso.dados(None))
					if resposta.status_code >= 400 and not re.search(RECUSA_CLARA, texto(resposta)):
						erros[nome] = (resposta.status_code, texto(resposta)[:400])
		self.assertEqual(erros, {})
		for nome in SEM_NADA_A_LER[:3]:
			resposta = self.chamar(nova, nome, casos(nome)[0].dados(None))
			self.assertEqual(resposta.status_code, 417)
			self.assertRegex(texto(resposta), "Nenhum documento autorizado|ainda n[^ ]+ tem documento|certificado")

	def test_3_para_o_dono_o_registro_existe(self):
		"""Sem isto a varredura podia passar com argumentos errados: o dono não recebe a resposta de "não existe"."""
		verbos = metodos()
		for nome in sorted(CASOS, key=lambda n: (any(a in n for a in ACABAM), "salvar" in n, n.endswith("empresa.remover"), n)):
			for caso in casos(nome):
				for alvo in caso.dono if nome in verbos else ():
					quem = caso.so[0] if caso.so else DIRIGE if nome.startswith(EMISSOR + "viagens.") else O_DONO[alvo]
					perfil = self.c.convidado_1 if nome.endswith("empresa.aceitar") else self.perfis[quem]
					dados = caso.dados(self.vitimas[alvo])
					falsos = self.falsos(caso, self.vitimas[alvo])
					with self.subTest(metodo=nome, dono=alvo, dados=[*dados]):
						resposta = self.chamar(perfil, nome, dados, verbos[nome])
						self.assertNotEqual(self.igualar(resposta, dados), self.igualar(self.chamar(perfil, nome, falsos, verbos[nome]), falsos))
						if caso.so and alvo != "convite":  # quem aceita um convite ganha, ali mesmo, o direito de ver
							self.nada_alheio(resposta, quem, [dados], nome)

	def test_4_apagar_o_que_e_meu_nao_leva_o_dos_outros(self):
		verbos, antes = metodos(), self.bancos(self.vitimas)
		donos = {"sem login"}.union(*DONOS.values())
		for nome in POR_ULTIMO:
			feitos = []
			for quem, perfil in self.perfis.items():
				if quem in donos:
					continue
				eu = {perfil.usuario, frappe.db.get_value("Pessoa", {"usuario": perfil.usuario}) or perfil.usuario}
				resposta = self.chamar(perfil, nome, casos(nome)[0].dados(None), verbos[nome])
				feitos += [quem] if resposta.status_code == 200 else []
				with self.subTest(metodo=nome, quem=quem):
					self.assertLess(resposta.status_code, 500, texto(resposta)[:600])
					agora = self.bancos(self.vitimas)
					for alvo, v in self.vitimas.items():
						self.assertEqual(self.achar_segredos(resposta, v), [])
						depois = agora[alvo]  # a linha que é de quem chamou (o ex-membro da Empresa 1) pode mudar
						minhas = [c for c, linha in antes[alvo].items() if linha and eu & {linha.get(k) for k in ("name", "pessoa", "parent", "user")}]
						antes[alvo].update({c: depois.get(c) for c in minhas})
						self.sem_mudanca(v, antes[alvo])
			self.assertTrue(feitos, f"{nome}: ninguém conseguiu, então nada foi provado")


class TestPortasDoFrappe(ComPerfis):
	"""As portas que o Frappe abre sozinho para todo DocType: REST, busca, relatórios, impressão e arquivo."""

	def recusado(self, resposta, v, dados=()):
		self.assertLess(resposta.status_code, 500, texto(resposta)[:600])
		self.assertEqual(self.achar_segredos(resposta, v, dados), [])

	def publicos(self, doctype, v):
		"""Quem entra no Desk (Admin da CNTA e Contador) escolhe usuário em lista: o Frappe dá o `select` do User. O id
		não diz quem é a pessoa: é sorteado, sem nome, CPF nem e-mail."""
		return [v.pessoa, v.ator.usuario] if doctype == "User" else []

	def test_rest_de_cada_doctype(self):
		for alvo, v in self.vitimas.items():
			antes = self.banco(v)
			linhas = {}
			for doctype, nome in antes:
				if doctype != "__Auth":
					linhas.setdefault(doctype, nome)
			for doctype in [*doctypes(), *DO_FRAPPE[:-1]]:
				for quem, perfil in self.curiosos(alvo).items():
					for api in ("resource", "v2/document"):
						with self.subTest(doctype=doctype, api=api, quem=quem, vitima=alvo):
							unico = frappe.get_meta(doctype).issingle  # a lista de um DocType único dá erro 500 no Frappe
							if not unico:
								tudo = {"fields": '["*"]', "limit": 500, "limit_page_length": 500}
								self.recusado(pedir(perfil, f"/api/{api}/{doctype}", dados=tudo), v, self.publicos(doctype, v))
							if nome := doctype if unico else linhas.get(doctype):
								caminho = [f"/api/{api}/{doctype}/{nome}", *self.publicos(doctype, v)]
								self.recusado(pedir(perfil, caminho[0]), v, caminho)
								self.recusado(pedir(perfil, caminho[0], "put", {"docstatus": 0, "owner": "x@exemplo.com"}), v, caminho)
								self.recusado(pedir(perfil, caminho[0], "delete"), v, caminho)
			with self.subTest(vitima=alvo, banco="igual"):
				self.sem_mudanca(v, antes)

	def test_a_nota_alheia_responde_no_rest_como_a_que_nao_existe(self):
		for alvo, v in self.vitimas.items():
			for doctype, nome in (("Nota", v.nota), ("Foto da DANFE", v.foto)):
				for quem, perfil in self.curiosos(alvo).items():
					for verbo in ("get", "put", "delete"):
						with self.subTest(doctype=doctype, verbo=verbo, quem=quem, vitima=alvo):
							alheia = pedir(perfil, f"/api/resource/{doctype}/{nome}", verbo, {"produto": "x"} if verbo == "put" else None)
							falsa = pedir(perfil, f"/api/resource/{doctype}/{NAO_EXISTE}", verbo, {"produto": "x"} if verbo == "put" else None)
							self.assertEqual(self.igualar(alheia, [nome]), self.igualar(falsa, [NAO_EXISTE]))

	def test_a_linha_de_tabela_nao_diz_o_nome_do_pai(self):
		"""A recusa do Frappe a uma linha de tabela cita o registro pai. `Isolado` responde como a linha que não existe."""
		de_ninguem = {"Coeficiente do Piso": "a tabela do piso é a da ANTT, pública", "Faixa do Imposto de Renda": "a tabela do imposto é a da Receita, pública", "Resposta do Simulador": "a Configuração é uma só, e o nome dela é o do DocType"}
		tabelas = {t.options for d in doctypes() for t in frappe.get_meta(d).get_table_fields()}
		self.assertEqual({t for t in tabelas if not issubclass(get_controller(t), Isolado)}, {*de_ninguem})

	def test_a_cobranca_alheia_responde_como_a_que_nao_existe(self):
		"""A Assinatura só a equipe lê, e a cobrança dela é linha de tabela: nem a Assinatura nem quem paga aparecem."""
		for alvo, v in self.vitimas.items():
			pai = frappe.db.get_value("Assinatura", {}, "name", order_by="creation desc")
			self.assertTrue(pai)
			linha = frappe.get_doc({
				"doctype": "Cobranca da Assinatura", "parent": pai, "parenttype": "Assinatura", "parentfield": "cobrancas",
				"idx": 99, "cobranca": f"pay_{v.marca}", "valor": 59.9, "link": f"https://exemplo.com/{v.marca}",
			})  # fmt: skip
			linha.db_insert()
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o HTTP lê de outra conexão
			for quem, perfil in self.perfis.items():
				for api in ("resource", "v2/document"):
					for verbo in ("get", "put", "delete"):
						with self.subTest(api=api, verbo=verbo, quem=quem, vitima=alvo):
							dados = {"valor": 1} if verbo == "put" else None
							alheia, falsa = (pedir(perfil, f"/api/{api}/Cobranca da Assinatura/{nome}", verbo, dados) for nome in (linha.name, NAO_EXISTE))
							self.assertNotIn(pai, texto(alheia))
							self.assertEqual(self.igualar(alheia, [linha.name]), self.igualar(falsa, [NAO_EXISTE]))
			self.assertEqual(frappe.db.get_value("Cobranca da Assinatura", linha.name, "valor"), 59.9)
			frappe.db.delete("Cobranca da Assinatura", linha.name)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_metodos_genericos_do_frappe(self):
		for alvo, v in self.vitimas.items():
			antes = self.banco(v)
			nota = {"doctype": "Nota", "name": v.nota}
			tudo = {"doctype": "Nota", "fields": json.dumps(["*"])}
			chamadas = [
				("frappe.client.get", nota), ("frappe.client.get_list", tudo),
				("frappe.client.get_list", {**tudo, "filters": json.dumps({"produto": ["like", f"%{v.marca}%"]})}),
				("frappe.client.get_value", {"doctype": "Nota", "filters": v.nota, "fieldname": json.dumps(["produto", "owner"])}),
				("frappe.client.get_value", {"doctype": "Pessoa", "filters": json.dumps({"cpf": v.cpf}), "fieldname": "email"}),
				("frappe.client.get_list", {"doctype": "Documento da Nota", "parent": "Nota", "fields": json.dumps(["*"])}),
				("frappe.client.set_value", {**nota, "fieldname": "produto", "value": "TROCADO"}),
				("frappe.client.delete", nota), ("frappe.client.validate_link", {"doctype": "Nota", "docname": v.nota}),
				("frappe.client.get_password", {"doctype": "Pessoa", "name": v.pessoa, "fieldname": "pin"}),
				("frappe.desk.reportview.get", tudo), ("frappe.desk.reportview.export_query", {**tudo, "file_format_type": "CSV", "title": "x"}),
				("frappe.desk.form.load.getdoc", nota), ("frappe.desk.form.load.get_docinfo", nota),
				("frappe.desk.form.utils.add_comment", {"reference_doctype": "Nota", "reference_name": v.nota, "content": "x", "comment_email": "x@exemplo.com", "comment_by": "x"}),
				("frappe.desk.form.assign_to.add", {"doctype": "Nota", "name": v.nota, "assign_to": json.dumps(["Administrator"])}),
				("frappe.share.add", {"doctype": "Nota", "name": v.nota, "user": self.c.perfis["Caminhoneiro com CNPJ A"].usuario, "read": 1}),
				("frappe.utils.print_format.download_pdf", nota), ("frappe.www.printview.get_html_and_style", {"doc": "Nota", "name": v.nota}),
				("run_doc_method", {"dt": "Nota", "dn": v.nota, "method": "vincular", "args": json.dumps({"caminhoneiro": "x"})}),
				("upload_file", {"doctype": "Nota", "docname": v.nota, "file_url": v.arquivo.file_url, "is_private": 1}),
				*(("frappe.desk.search.search_link", {"doctype": d, "txt": "", "page_length": 500}) for d in doctypes() if not frappe.get_meta(d).issingle),
				*(("frappe.desk.query_report.run", {"report_name": r}) for r in frappe.get_all("Report", {"module": ["in", ["Emissor", "Nucleo", "Frete"]]}, pluck="name")),
			]  # fmt: skip
			for metodo, dados in chamadas:
				for quem, perfil in self.curiosos(alvo).items():
					with self.subTest(metodo=metodo, quem=quem, vitima=alvo, dados=str(dados)[:80]):
						resposta = pedir(perfil, f"/api/method/{metodo}", "post", dados)
						self.recusado(resposta, v, dados)
			for quem, perfil in self.curiosos(alvo).items():
				with self.subTest(metodo="printview", quem=quem, vitima=alvo):
					self.recusado(pedir(perfil, "/printview", dados=nota), v, nota)
			with self.subTest(vitima=alvo, banco="igual"):
				self.sem_mudanca(v, antes)

	def test_arquivo_privado_so_abre_para_quem_le_a_nota(self):
		donos = {"tac": "Caminhoneiro com CNPJ B", "empresa": "Operador 1 sem emitir"}
		for alvo, v in self.vitimas.items():
			url, conteudo = v.arquivo.file_url, perfis.ANEXO.decode() + v.marca
			self.assertIn(conteudo, texto(pedir(self.c.perfis[donos[alvo]], url)))
			for quem, perfil in self.curiosos(alvo).items():
				# Também depois de tentar ficar com o arquivo: outro File que aponta para a mesma URL.
				tentativas = (
					None, ("/api/resource/File", {"file_url": url, "file_name": "meu.txt", "is_private": 1}),
					("/api/method/upload_file", {"file_url": url, "is_private": 1}),
					("/api/method/upload_file", {"library_file_name": v.arquivo.name}),
				)  # fmt: skip
				for tentativa in tentativas:
					with self.subTest(vitima=alvo, quem=quem, tentativa=tentativa and tentativa[0]):
						if tentativa:
							pedir(perfil, tentativa[0], "post", tentativa[1])
						for caminho, dados in ((url, None), ("/api/method/download_file", {"file_url": url})):
							self.assertNotIn(conteudo, texto(pedir(perfil, caminho, dados=dados)))


class TestBastidoresDaNota(ComPerfis):
	"""O que a equipe escreve e o que o Frappe guarda em volta da Nota não chega a quem só usa o app, nem ao dono dela."""

	SEGREDO = "COMENTARIO INTERNO DA EQUIPE"
	QUEM = "equipe.interna@exemplo.com"

	def com_bastidores(self, nota):
		onde = {"reference_doctype": "Nota", "reference_name": nota}
		historico = json.dumps({"changed": [["produto", self.SEGREDO, "x"]]})  # o Frappe não grava Version em teste
		docs = [
			frappe.get_doc({"doctype": "Version", "ref_doctype": "Nota", "docname": nota, "data": historico}).insert(),
			frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "content": self.SEGREDO, "comment_email": self.QUEM, **onde}).insert(),
			frappe.get_doc({"doctype": "Communication", "subject": self.SEGREDO, "content": self.SEGREDO, "sender": self.QUEM, "sent_or_received": "Sent", **onde}).insert(),
		]  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a API lê por outra conexão
		return docs

	def limpar(self, nota, docs):
		frappe.db.rollback()
		for doc in docs:
			frappe.db.delete(doc.doctype, {"name": doc.name})
		frappe.db.set_value("Nota", nota, "_comments", None, update_modified=False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def portas(self, nota, docs):
		do_registro = {"doctype": "Nota", "name": nota}
		form = "/api/method/frappe.desk.form"
		filtro = json.dumps([["name", "=", nota]])
		yield from (
			(f"{form}.load.getdoc", do_registro), (f"{form}.load.getdoc/x", do_registro),
			("/api/v2/method/frappe.desk.form.load.getdoc", do_registro),
			(f"{form}.load.get_docinfo", do_registro), ("/api/v2/method/frappe.desk.form.load.get_docinfo", do_registro),
			(f"{form}.load.get_communications", do_registro),
			(f"{form}.load.get_filtered_attachments", {"dt": "Nota", "dn": nota, "filters": "[]"}),
			(f"{form}.activity.get_activity_timeline", do_registro),
			(f"/api/resource/Nota/{nota}", None), (f"/api/v2/document/Nota/{nota}", None),
			("/api/method/frappe.client.get", do_registro),
			("/api/resource/Nota", {"fields": '["*"]', "filters": filtro}),
			("/api/resource/Nota", {"fields": '["_comments"]', "filters": filtro}),
			("/api/v2/document/Nota", {"fields": '["_comments"]', "filters": filtro}),
			("/api/method/frappe.client.get_value", {"doctype": "Nota", "fieldname": "_comments", "filters": filtro}),
			("/api/method/frappe.desk.reportview.get", {"doctype": "Nota", "fields": '["_comments"]', "filters": filtro}),
			("/printview", do_registro),
		)  # fmt: skip
		for doc in docs:
			yield f"/api/resource/{doc.doctype}/{doc.name}", None
			yield f"/api/resource/{doc.doctype}", {"fields": '["*"]', "limit_page_length": 500}

	def test_comentario_e_historico_nao_chegam_a_quem_so_usa_o_app(self):
		for alvo, v in self.vitimas.items():
			docs = self.com_bastidores(v.nota)
			self.addCleanup(self.limpar, v.nota, docs)
			dono = self.c.perfis[min(DONOS[alvo])]
			self.assertEqual(pedir(dono, f"/api/resource/Nota/{v.nota}").status_code, 200, "preparo: o dono lê a Nota")
			for quem, perfil in self.c.perfis.items():
				for caminho, dados in self.portas(v.nota, docs):
					with self.subTest(porta=caminho, dados=str(dados)[:60], quem=quem, vitima=alvo):
						resposta = pedir(perfil, caminho, dados=dados)
						self.assertLess(resposta.status_code, 500, texto(resposta)[:300])
						for segredo in (self.SEGREDO, self.QUEM):
							self.assertNotIn(segredo, texto(resposta))
						if ".form." in caminho:
							self.assertIn(resposta.status_code, (401, 403))

	def test_a_equipe_do_desk_continua_vendo(self):
		v = self.vitimas["tac"]
		docs = self.com_bastidores(v.nota)
		self.addCleanup(self.limpar, v.nota, docs)
		for metodo in ("getdoc", "get_docinfo"):
			frappe.local.response = frappe._dict(docs=[])
			frappe.call(frappe.get_attr(frappe.override_whitelisted_method(f"frappe.desk.form.load.{metodo}")), doctype="Nota", name=v.nota)
			docinfo = frappe.response["docinfo"]
			self.assertIn(self.SEGREDO, frappe.as_json(docinfo.comments))
			self.assertIn(self.SEGREDO, frappe.as_json(docinfo.versions))

	def test_o_filtro_do_get_nao_conta_o_que_ha_na_nota_alheia(self):
		"""O `get` do Frappe procura antes de conferir: "não pode" ou "não achei" contaria o que há na Nota de outro."""
		for alvo, v in self.vitimas.items():
			produto = frappe.db.get_value("Nota", v.nota, "produto")
			for quem, perfil in self.curiosos(alvo).items():
				with self.subTest(quem=quem, vitima=alvo):
					existe, falso = (
						pedir(perfil, "/api/method/frappe.client.get", dados={"doctype": "Nota", "filters": json.dumps({"produto": valor})})
						for valor in (produto, "produto que ninguem levou")
					)
					self.assertEqual(self.igualar(existe, [produto]), self.igualar(falso, ["produto que ninguem levou"]))


class TestForjar(ComPerfis):
	"""O curioso com permissão de criar Nota tenta pôr nela o que é de outro."""

	def minha_nota(self, quem="Caminhoneiro com CNPJ A"):
		return pedir(self.c.perfis[quem], "/api/method/rota.emissor.emissao.salvar", "post", {"produto": "MINHA"}).json["message"]["name"]

	def test_nota_nao_entra_na_empresa_de_outro_pelo_rest(self):
		a, v = self.c.perfis["Caminhoneiro com CNPJ A"], self.vitimas["empresa"]
		eu = frappe.db.get_value("Caminhoneiro", {"cpf": a.cpf})
		antes = self.banco(v)
		resposta = pedir(a, "/api/resource/Nota", "post", {"empresa": v.empresa, "caminhoneiro": eu, "tac_documento": a.cpf})
		self.assertNotEqual(resposta.status_code, 200, "a Nota forjada entrou na lista da Empresa")
		self.assertEqual(self.achar_segredos(resposta, v, [v.empresa]), [])
		self.sem_mudanca(v, antes)

	def test_a_empresa_nao_puxa_o_cadastro_de_um_tac_pelo_rest(self):
		o, v = self.c.perfis["Operador 2"], self.vitimas["tac"]
		dados = {"empresa": self.c.perfis["Gestor 2"].empresa, "caminhoneiro": v.caminhoneiro, "tac_documento": v.cpf}
		resposta = pedir(o, "/api/resource/Nota", "post", dados)
		self.assertEqual(self.achar_segredos(resposta, v, dados), [], "CPF, PIX ou veículo do TAC sem ele abrir o link")
		self.assertNotEqual(resposta.status_code, 200)

	def test_linha_de_outra_nota_nao_muda_de_dono(self):
		for alvo, v in self.vitimas.items():
			a, minha = self.c.perfis["Caminhoneiro com CNPJ A"], self.minha_nota()
			pedir(a, "/api/method/rota.emissor.emissao.salvar", "post", {"nota": minha, "nfes": [{"chave": self.c.chave_de_nfe()}]})
			frappe.db.rollback()
			linha = frappe.db.get_value("NF-e da Nota", {"parent": minha})
			roubo = {"nfes": [{"name": v.linha_nfe, "chave": "1" * 44}]}
			participante = {"participantes": [{"name": v.linha_participante, **REMETENTE}]}
			for via, verbo, caminho, dados in (
				("salvar", "post", "/api/method/rota.emissor.emissao.salvar", {"nota": minha, **roubo}),
				("REST", "put", f"/api/resource/Nota/{minha}", participante),
				("REST novo", "post", "/api/resource/Nota", {"caminhoneiro": frappe.db.get_value("Nota", minha, "caminhoneiro"), **participante}),
				("pôr a minha na dele", "put", f"/api/resource/NF-e da Nota/{linha}", {"parent": v.nota}),
				("criar na dele", "post", "/api/resource/NF-e da Nota", {"parent": v.nota, "parenttype": "Nota", "parentfield": "nfes", "chave": "1" * 44}),
			):
				with self.subTest(vitima=alvo, via=via):
					antes = self.banco(v)
					pedir(a, caminho, verbo, dados)
					self.sem_mudanca(v, antes)

	def test_campo_do_sistema_nao_entra_pelo_rest(self):
		"""O caminho do PDF da transportadora é lido sem olhar o File: se a pessoa o gravasse, baixava o de outro."""
		a, v, minha = self.c.perfis["Caminhoneiro com CNPJ A"], self.vitimas["tac"], self.minha_nota()
		pedir(a, f"/api/resource/Nota/{minha}", "put", {"mdfes_da_transportadora": [{"pdf": v.arquivo.file_url}]})
		eu = frappe.db.get_value("Caminhoneiro", {"cpf": a.cpf})
		pedir(a, "/api/resource/Nota", "post", {"caminhoneiro": eu, "mdfes_da_transportadora": [{"pdf": v.arquivo.file_url}]})
		frappe.db.rollback()
		minhas = frappe.get_all("Nota", {"caminhoneiro": eu}, pluck="name")
		self.assertEqual(frappe.get_all("MDF-e da Transportadora", {"parent": ["in", minhas], "pdf": ["is", "set"]}), [])

	def test_motorista_da_empresa_nao_entra_na_nota_do_tac(self):
		"""`enviar_ao_motorista` lê o nome, o e-mail e o celular do motorista que está na Nota."""
		minha = self.minha_nota()
		pedir(self.c.perfis["Caminhoneiro com CNPJ A"], f"/api/resource/Nota/{minha}", "put", {"motorista": self.vitimas["empresa"].motorista})
		frappe.db.rollback()
		self.assertIsNone(frappe.db.get_value("Nota", minha, "motorista"))

	def test_evento_de_outra_nota_na_minha(self):
		a, v, minha = self.c.perfis["Caminhoneiro com CNPJ A"], self.vitimas["tac"], self.minha_nota()
		resposta = pedir(a, "/api/method/rota.emissor.notas.baixar_evento", dados={"nota": minha, "evento": v.evento})
		self.assertEqual(self.achar_segredos(resposta, v, [v.evento]), [])


class TestSemDono(ComPerfis):
	"""A Nota com o campo de dono vazio (defeito ou carga no banco) não aparece para ninguém do app."""

	def test_nota_sem_dono_nao_aparece(self):
		solta = self.vitimas["tac"].rascunho
		frappe.db.set_value("Nota", solta, {"caminhoneiro": None, "empresa": None})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o HTTP lê de outra conexão
		for quem, perfil in self.c.perfis.items():
			with self.subTest(quem=quem):
				for caminho in ("/api/resource/Nota?limit_page_length=500", f"/api/resource/Nota/{solta}", "/api/method/rota.emissor.notas.listar"):
					resposta = pedir(perfil, caminho)
					self.assertFalse(resposta.status_code == 200 and solta in texto(resposta), caminho)


class TestMeusDados(ComPerfis):
	"""O que junta muitos registros numa resposta só: a conta da lista e o arquivo de Baixar meus dados."""

	def test_a_contagem_e_a_soma_da_lista_sao_so_das_minhas_notas(self):
		for quem, perfil in self.c.perfis.items():
			frappe.db.rollback()
			pessoa = frappe.db.get_value("Pessoa", {"usuario": perfil.usuario}, ["name", "cpf"], as_dict=True) or frappe._dict()
			tac = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa.name or ""})
			empresa = frappe.db.get_value("Membro da Empresa", {"cpf": pessoa.cpf or "", "situacao": "Ativo"}, "empresa")
			minhas = [
				n for n in frappe.get_all("Nota", fields=["caminhoneiro", "empresa", "situacao", "valor_frete"])
				if (tac and n.caminhoneiro == tac) or (empresa and n.empresa == empresa)
			]  # fmt: skip
			resposta = self.chamar(perfil, EMISSOR + "notas.listar", {})
			with self.subTest(quem=quem, minhas=len(minhas)):
				if resposta.status_code != 200:
					self.assertEqual((resposta.status_code, minhas), (403, []))
					continue
				lista = resposta.json["message"]
				autorizadas = [n for n in minhas if n.situacao in ("Autorizada", "Encerrada")]
				self.assertEqual((lista["quantas"], lista["achadas"], lista["autorizadas"]), (len(minhas), len(minhas), len(autorizadas)))
				self.assertEqual(lista["valor_autorizado"], round(sum(n.valor_frete or 0 for n in autorizadas), 2))
				self.assertLessEqual(sum(lista["por_situacao"].values()), len(minhas))

	def test_baixar_meus_dados_nao_leva_segredo_nem_terceiro(self):
		equipe = [self.c.perfis[p] for p in ("Gestor 1", "Operador 1", "Operador 1 sem emitir")]
		for quem in ("Caminhoneiro com CNPJ B", "Autônomo", "Gestor 1", "Operador 1", "Saiu da Empresa 1"):
			perfil = self.c.perfis[quem]
			resposta = self.chamar(perfil, NUCLEO + "meus_dados.baixar", {})
			self.assertEqual(resposta.status_code, 200, quem)
			corpo = texto(resposta)
			with self.subTest(quem=quem):
				self.assertIn(formatos.documento(perfil.cpf), corpo)
				frappe.db.rollback()
				pessoa = frappe.db.get_value("Pessoa", {"cpf": perfil.cpf})
				chaves = frappe.get_all("Aparelho", {"pessoa": pessoa}, pluck="chave_publica")
				partes = [f"{papel} {v.marca}" for papel in ("REMETENTE", "DESTINATARIO") for v in self.vitimas.values()]
				colegas = [x for p in equipe if p is not perfil for x in (p.cpf, p.email)]
				proibido = ["PRIVATE KEY", "BEGIN CERTIFICATE", "33444555000181", *chaves, *partes, *colegas]
				self.assertEqual([p for p in proibido if aparece(p, corpo)], [])

	def test_o_nome_do_arquivo_do_certificado_so_sai_para_o_titular(self):
		for alvo, titular in (("tac", "Caminhoneiro com CNPJ B"), ("empresa", "Gestor 1")):
			arquivo = f"certificado {self.vitimas[alvo].marca}.pfx"
			for quem, perfil in self.c.perfis.items():
				with self.subTest(alvo=alvo, quem=quem):
					respostas = [self.chamar(perfil, NUCLEO + m, {}) for m in ("certificado.meu_certificado", "empresa.minha", "meus_dados.baixar")]
					self.assertEqual(any(arquivo in texto(r) for r in respostas), quem == titular)


class TestTempoReal(ComOFrete):
	"""O socket.io do Frappe: em que sala cada aviso sai, e quem o servidor deixa entrar nela. Quem decide a sala do
	documento e a do DocType é `frappe.realtime.has_permission`, chamado por HTTP com a sessão da pessoa."""

	@classmethod
	def setUpClass(cls):
		"""Guarda todo aviso que sai enquanto os perfis se cadastram, emitem, corrigem, mandam foto e abrem chamado."""
		with patch("frappe.realtime.emit_via_redis") as emitir:
			super().setUpClass()
		cls.saidos = [c.args for c in emitir.call_args_list]

	def ouve(self, perfil, sala):
		if sala.startswith("user:"):
			return sala == f"user:{perfil.usuario}"
		if sala == "website":
			return True
		if sala == "all":
			return frappe.db.get_value("User", perfil.usuario, "user_type") == "System User"
		tipo, _, resto = sala.partition(":")
		doctype, _, nome = resto.partition("/")
		if tipo not in ("doctype", "doc"):
			return False
		return pedir(perfil, "/api/method/frappe.realtime.has_permission", dados={"doctype": doctype, "name": nome}).status_code == 200

	def test_aviso_sobre_a_vitima_so_chega_a_quem_pode_ver(self):
		self.assertIn(("list_update", "doctype:User"), {(evento, sala) for evento, _m, sala in self.saidos}, "nada foi guardado")
		for alvo, v in self.vitimas.items():
			salas = {}
			for evento, mensagem, sala in self.saidos:
				if citado := {s for s in v.segredos if aparece(s, json.dumps(mensagem, default=str))}:
					salas.setdefault((evento, sala), set()).update(citado)
			for (evento, sala), citado in salas.items():
				for quem, perfil in self.curiosos(alvo).items():
					with self.subTest(evento=evento, sala=sala, quem=quem, vitima=alvo):
						self.assertFalse(self.ouve(perfil, sala), f"ouve {sorted(citado)}")

	def test_quem_saiu_da_empresa_nao_recebe_a_situacao_da_nota_que_criou(self):
		from rota.emissor import envio
		from rota.emissor.situacao import Codigo, Motivo

		with patch("frappe.realtime.emit_via_redis") as emitir:
			envio.mudar_situacao(frappe.get_doc("Nota", self.c.nota_de_quem_saiu), "Rejeitada", Motivo("x", Codigo.RECUSADO))
		for _evento, _mensagem, sala in (c.args for c in emitir.call_args_list):
			self.assertFalse(self.ouve(self.c.perfis["Saiu da Empresa 1"], sala), sala)


class TestDentroDaEmpresa(ComPerfis):
	"""A mesma Empresa, papéis diferentes: o Operador não faz o que é do Gestor, e sem permissão não emite."""

	def test_operador_nao_faz_o_que_e_do_gestor(self):
		v, antes = self.vitimas["empresa"], self.banco(self.vitimas["empresa"])
		for quem in ("Operador 1", "Operador 1 sem emitir"):
			for metodo, dados in {
				"empresa.salvar": {"rntrc": "1"},
				"empresa.convidar": {"cpf": gerar_cpf(), "email": "x@exemplo.com"},
				"empresa.mudar": {"membro": v.membro, "papel": "Gestor", "pode_emitir": 1},
				"empresa.remover": {"membro": v.membro},
				"empresa.remover_aparelho": {"nome": v.aparelho},
				"empresa.salvar_veiculo": VEICULO,
				"empresa.salvar_motorista": {"motorista": v.motorista, "nome": "x"},
				"empresa.convidar_motorista": {"motorista": v.motorista},
				"empresa.tirar_acesso": {"motorista": v.motorista},
				"empresa.remover_da_frota": {"doctype": "Veiculo", "nome": v.veiculo},
				"plano.assinar": {"ciclo": "Mensal"},
				"plano.cancelar": {},
				"plano.mudar_forma": {},
			}.items():
				with self.subTest(quem=quem, metodo=metodo):
					self.assertEqual(self.chamar(self.c.perfis[quem], NUCLEO + metodo, dados, ("POST",)).status_code, 403)
			minha = self.chamar(self.c.perfis[quem], NUCLEO + "empresa.minha", {}).json["message"]
			self.assertNotIn("equipe", minha)
			self.assertNotIn("aparelhos", minha)
		self.sem_mudanca(v, antes)

	def test_sem_permissao_de_emitir_nao_emite_nem_manda_evento(self):
		v, antes = self.vitimas["empresa"], self.banco(self.vitimas["empresa"])
		for metodo in ("correcao.preparar", "emissao.emitir", "eventos.cancelar", "eventos.encerrar", "eventos.incluir_condutor", "eventos.corrigir", "eventos.insucesso", "eventos.cancelar_insucesso", "ciot.encerrar"):
			with self.subTest(metodo=metodo):
				dados = casos(EMISSOR + metodo)[0].dados(v)
				self.assertEqual(self.chamar(self.c.perfis["Operador 1 sem emitir"], EMISSOR + metodo, dados, ("POST",)).status_code, 403)
		self.sem_mudanca(v, antes)


# O que se lê de um Frete, pelo Frete, pela Carga ou pela Viagem dele.
LEITURAS = {
	"frete": ("viagem.abrir", "ocorrencia.ver", "ciot.abrir", "cancelamento.abrir", "dividida.ver", "repasse.abrir"),
	"carga": ("carga.ler", "contratacao.da_carga", "contratacao.candidatos", "contratacao.condicoes", "pagamento.historico"),
	"viagem": ("localizacao.ver", "atribuicao.opcoes", "despesa.da_viagem"),
}


class TestNoMesmoFrete(SoOFrete):
	"""Quem está no mesmo Frete também é curioso: cada um lê a parte dele, e quem saiu não lê mais nada."""

	def test_cada_um_le_so_a_sua_parte(self):
		verbos, i, vistos = metodos(), self.f.i, {alvo: set() for alvo in self.vitimas}
		for prefixo in ("", "feito_", "um_", "dois_", "pai_", "filho_", "completado_pai_", "completado_filho_", "externo_"):
			for argumento, nomes in LEITURAS.items():
				for nome in nomes:
					dados = {argumento: getattr(i, prefixo + argumento)}
					if not dados[argumento]:
						continue  # o Frete externo não tem Carga
					for quem, perfil in self.perfis.items():
						resposta = self.chamar(perfil, FRETE + nome, dados, verbos[FRETE + nome])
						for alvo in {*self.vitimas} - {*self.alheias(quem)}:
							vistos[alvo].update(self.achar_segredos(resposta, self.vitimas[alvo], [dados]))
						with self.subTest(metodo=nome, frete=prefixo or "da Transportadora", quem=quem):
							self.nada_alheio(resposta, quem, [dados])
		for alvo in ("frete", "valores", "frota", "concluido", "acordo", "repasse", "pai", "proprio"):
			with self.subTest(alvo=alvo):
				self.assertTrue(vistos[alvo], "nem o dono viu nada: a varredura não mede")

	def test_a_nota_do_complemento_esta_no_que_quem_emite_le(self):
		"""Sem isto, a lista e o arquivo podiam passar na varredura por não terem o complemento. O arquivo só leva as Notas do TAC."""
		i = self.f.i
		dela, dele = perfis.formas(perfis.COMPLEMENTO), perfis.formas(perfis.COMPLEMENTO_DO_TAC)
		for metodo, dados, quem, esperados in (
			(EMISSOR + "notas.listar", {}, "Transportadora", (dela, [i.nota_do_complemento], [i.cte_do_complemento])),
			(EMISSOR + "notas.listar", {}, TAC, (dele, [i.nota_do_complemento_do_tac], [i.cte_do_complemento_do_tac])),
			(NUCLEO + "meus_dados.baixar", {}, TAC, (dele,)),
			(EMISSOR + "contador.documentos", {"mes": MES, "emitente": i.emitente}, "Contador convidado", ([i.cte_do_complemento_do_tac],)),
		):
			resposta = self.chamar(self.perfis[quem], metodo, dados)
			for formas in esperados:
				with self.subTest(metodo=metodo, quem=quem, procura=formas):
					self.assertTrue(any(x in texto(resposta) for x in formas))
			self.nada_alheio(resposta, quem, [dados])

	def meus_dados(self):
		"""{quem: o arquivo de Baixar meus dados}, conferido contra as vítimas de cada um."""
		arquivos = {}
		for quem, perfil in self.perfis.items():
			resposta = self.chamar(perfil, NUCLEO + "meus_dados.baixar", {})
			self.assertEqual(resposta.status_code, 200, quem)
			arquivos[quem] = html.unescape(texto(resposta))
		return arquivos

	def dos_outros(self, quem, arquivo):
		"""CPF e e-mail de outra pessoa do cenário no arquivo de `quem`."""
		return sorted({x for outro, p in self.perfis.items() if outro != quem for x in (p.cpf, p.email) if aparece(x, arquivo)})

	def test_o_arquivo_dos_meus_dados_tem_o_que_e_da_pessoa_e_nada_de_outra(self):
		i, m, arquivos = self.f.i, self.f.marca_de, self.meus_dados()
		lugar = str(perfis.POSICAO["latitude"])
		esperado = {
			TAC: (f"RELATO {m['proprio']}", "5123.45", "812.43", f"SUSPENSAO {m['suspensao']}", i.externo_viagem, str(perfis.VALOR_FILHO)),
			"Motorista": (lugar, str(frappe.db.get_value("Registro da Parada", i.registro, "latitude")), f"OCORRENCIA {m['frete']}", i.viagem, "Vezes em que você abriu o DACTE na estrada"),
			"Motorista que recusou": (perfis.MOTIVO_DA_RECUSA,),
			"Recebedor": ("Entregas que você pode confirmar",),
			"Admin da Entidade": ("Entidades de que você cuida",),
			"Produtor rural": ("Produtor rural com o seu CPF", "Quem emite as Notas"),
			"Embarcador": ("Cargas que você publicou",),
		}
		for quem, partes in esperado.items():
			dele = arquivos[quem].split("Sem registro:")[0]  # o título da seção vazia também está na página
			with self.subTest(quem=quem):
				self.assertEqual([x for x in partes if not aparece(x, dele)], [])
		for quem, arquivo in arquivos.items():
			with self.subTest(quem=quem):
				self.assertTrue(aparece(self.perfis[quem].cpf, arquivo))
				self.assertEqual(self.dos_outros(quem, arquivo), [])
				self.assertEqual({alvo: x for alvo, v in self.alheias(quem).items() if (x := [s for s in v.segredos if aparece(s, arquivo)])}, {})
				self.assertEqual(aparece(lugar, arquivo), quem == "Motorista")  # a posição é de quem dirigia, e não dos dois lados

	def test_o_que_ficou_de_fora_e_igual_para_todo_mundo(self):
		"""Se a lista mudasse, a linha das denúncias diria a alguém que foi denunciado."""
		listas = {arquivo.split("O que ficou de fora, e por quê")[1].split("</html>")[0] for arquivo in self.meus_dados().values()}
		self.assertEqual(len(listas), 1)
		self.assertIn("Denúncias feitas por outras pessoas", listas.pop())

	def test_dado_de_outra_pessoa_posto_no_arquivo_aparece(self):
		"""O próprio teste: com o CPF de quem dirigiu numa seção, o arquivo acusa."""
		do_frete = meus_dados_do_frete
		de_verdade = do_frete._secoes
		com_terceiro = lambda *a: [*de_verdade(*a), do_frete.secao("Fretes com quem dirigiu", "Frete", {}, ("condutor_cpf",))]  # noqa: E731
		with patch.object(do_frete, "_secoes", com_terceiro):
			self.assertTrue(self.dos_outros("Embarcador", self.meus_dados()["Embarcador"]))

	def test_o_motivo_da_recusa_e_so_do_gestor_e_de_quem_recusou(self):
		dados, verbos = {"viagem": self.f.i.viagem}, metodos()
		leu = {}
		for quem, perfil in self.perfis.items():
			opcoes = self.chamar(perfil, FRETE + "atribuicao.opcoes", dados, verbos[FRETE + "atribuicao.opcoes"])
			minhas = self.chamar(perfil, FRETE + "atribuicao.minhas", {}, verbos[FRETE + "atribuicao.minhas"])
			recusas = [r for x in (opcoes, minhas) if x.status_code == 200 for r in x.json["message"]["recusas"]]
			if recusas:
				leu[quem] = [r["motivo"] for r in recusas]
		motivo = [perfis.MOTIVO_DA_RECUSA]
		self.assertEqual(leu, {"Transportadora": motivo, "Operador da Transportadora": [None], "Motorista que recusou": motivo})

	def test_a_posicao_e_so_dos_dois_lados(self):
		dados, verbos = {"viagem": self.f.i.viagem}, metodos()
		viram = {
			quem for quem, perfil in self.perfis.items()
			if str(perfis.POSICAO["latitude"]) in texto(self.chamar(perfil, FRETE + "localizacao.ver", dados, verbos[FRETE + "localizacao.ver"]))
		}  # fmt: skip
		self.assertEqual(viram, {*LADOS})


class TestPortasDoFrete(SoOFrete):
	"""As portas que o Frappe abre sozinho, para os registros do Frete."""

	def test_rest_de_cada_doctype(self):
		antes = self.bancos(self.vitimas)
		citam = {}  # {DocType: {nome: os alvos de que ele fala}}
		for alvo, linhas in antes.items():
			um_de_cada = {doctype: nome for doctype, nome in linhas if doctype != "__Auth"}
			for doctype, nome in um_de_cada.items():
				citam.setdefault(doctype, {}).setdefault(nome, set()).add(alvo)
		pais = {c.options: d for d in doctypes() for c in frappe.get_meta(d).get_table_fields()}
		for doctype in [*doctypes(), *DO_FRAPPE[:-1]]:
			if frappe.get_meta(doctype).issingle:
				continue  # não têm registro de ninguém; TestPortasDoFrappe já passa por eles
			tudo = {"fields": '["*"]', "limit": 500, "limit_page_length": 500}
			for quem, perfil in self.perfis.items():
				with self.subTest(doctype=doctype, quem=quem):
					for api in ("resource", "v2/document"):
						self.nada_alheio(pedir(perfil, f"/api/{api}/{doctype}", dados=tudo), quem)
					lista = {"doctype": doctype, "parent": pais.get(doctype), **tudo}
					self.nada_alheio(pedir(perfil, "/api/method/frappe.client.get_list", "post", lista), quem)
					relatorio = {"doctype": doctype, "parent_doctype": pais.get(doctype), **tudo}
					self.nada_alheio(pedir(perfil, "/api/method/frappe.desk.reportview.get", "post", relatorio), quem)
					busca = {"doctype": doctype, "txt": "", "page_length": 500}
					self.nada_alheio(pedir(perfil, "/api/method/frappe.desk.search.search_link", "post", busca), quem)
				for nome, alvos in citam.get(doctype, {}).items():
					if any(quem in DONOS[alvo] for alvo in alvos):
						continue
					with self.subTest(doctype=doctype, quem=quem, registro_de=sorted(alvos)):
						for api in ("resource", "v2/document"):
							caminho = f"/api/{api}/{doctype}/{nome}"
							self.nada_alheio(pedir(perfil, caminho), quem, [caminho])
							self.nada_alheio(pedir(perfil, caminho, "put", {"docstatus": 0, "owner": "x@exemplo.com"}), quem, [caminho])
							self.nada_alheio(pedir(perfil, caminho, "delete"), quem, [caminho])
		depois = self.bancos(self.vitimas)
		for alvo, v in self.vitimas.items():
			with self.subTest(vitima=alvo, banco="igual"):
				self.sem_mudanca(v, antes[alvo], depois[alvo])

	def test_historico_e_docinfo_sao_so_da_equipe(self):
		"""B1: o histórico leva quem mudou o quê, e nem os dois lados do Frete o recebem."""
		i = self.f.i
		for doctype, nome in (("Frete", i.frete), ("Viagem", i.viagem), ("Carga", i.carga), ("Candidatura", i.candidatura)):
			for metodo in ("getdoc", "get_docinfo"):
				for quem, perfil in self.perfis.items():
					with self.subTest(doctype=doctype, metodo=metodo, quem=quem):
						resposta = pedir(perfil, f"/api/method/frappe.desk.form.load.{metodo}", dados={"doctype": doctype, "name": nome})
						self.assertEqual(resposta.status_code, 403)
						self.nada_alheio(resposta, quem, [nome])

	def test_arquivo_privado_so_abre_para_quem_pode(self):
		i = self.f.i
		for doctype, nome, quem_abre in (
			("Registro da Parada", i.registro, PARTES),  # a foto segue o registro, e o Motorista a mandou
			("Contestacao do Pagamento", i.contestacao, ("Embarcador",)),  # a Transportadora baixa por pagamento.comprovante
			("Despesa da Viagem", i.despesa, (TAC,)),
		):
			arquivo = frappe.get_doc("File", {"attached_to_doctype": doctype, "attached_to_name": nome})
			conteudo = arquivo.get_content()
			conteudo = conteudo.encode() if isinstance(conteudo, str) else conteudo
			abriram = set()
			for quem, perfil in self.perfis.items():
				for caminho, dados in ((arquivo.file_url, None), ("/api/method/download_file", {"file_url": arquivo.file_url})):
					if conteudo in pedir(perfil, caminho, dados=dados).get_data():
						abriram.add(quem)
			with self.subTest(doctype=doctype):
				self.assertTrue(abriram, "nem o dono abriu: o teste não mede")
				self.assertLessEqual(abriram, {*quem_abre})

	def test_a_foto_igual_nao_troca_a_prova_nem_diz_de_quem_e(self):
		"""Quem baixou a foto pode mandá-la de novo no Frete dele, com outro EXIF. O Frappe compara sem o EXIF."""
		i, registro = self.f.i, "Registro da Parada"
		prova = frappe.get_doc("File", {"attached_to_doctype": registro, "attached_to_name": i.registro})
		no_disco = Path(prova.get_full_path())
		copia = no_disco.read_bytes().replace(b"Camera Ficticia", b"Camera Trocada!")
		self.assertNotEqual(copia, no_disco.read_bytes())
		viagem.guardar_foto(SimpleNamespace(doctype="Viagem", name=i.feito_viagem, db_set=lambda *a, **k: None), copia, "copia")
		segunda = frappe.get_last_doc("File", {"attached_to_name": i.feito_viagem})
		self.assertEqual(hashlib.sha256(no_disco.read_bytes()).hexdigest(), frappe.db.get_value(registro, i.registro, "foto_hash"))
		self.assertNotIn(i.registro, segunda.file_url)
		self.assertEqual(Path(segunda.get_full_path()).read_bytes(), copia)
		segunda.delete(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o arquivo só sai do disco depois do commit
		self.assertEqual((no_disco.exists(), Path(segunda.get_full_path()).exists()), (True, False))

	def test_a_mesma_foto_de_novo_no_mesmo_registro_nao_deixa_sobra_no_disco(self):
		registro = SimpleNamespace(doctype="Viagem", name=self.f.i.feito_viagem, db_set=lambda *a, **k: None)
		pasta = Path(frappe.get_site_path("private", "files"))
		antes, fotos = {*pasta.iterdir()}, []
		for _vez in range(2):
			viagem.guardar_foto(registro, perfis.jpeg(), "troca")
			fotos.append(frappe.get_last_doc("File", {"attached_to_name": registro.name, "name": ["not in", [f.name for f in fotos] or ["-"]]}))
		velha, nova = fotos
		self.assertNotEqual(velha.file_url, nova.file_url)
		self.apagar(velha, no_disco=False)
		self.assertTrue(Path(nova.get_full_path()).exists())
		self.apagar(nova, no_disco=False)
		self.assertEqual({*pasta.iterdir()} - antes, set())

	def anexar(self, **dados):
		return frappe.get_doc({"doctype": "File", "is_private": 1, **dados}).insert(ignore_permissions=True)

	def test_o_anexo_igual_e_solto_nao_leva_o_endereco_do_outro(self):
		primeiro = self.anexar(file_name="prova-de-um.txt", content="Conteúdo igual e fictício")
		outro = self.anexar(file_name="prova-de-outro.txt", content="Conteúdo igual e fictício")
		self.assertNotEqual(primeiro.file_url, outro.file_url)
		self.apagar(outro, no_disco=False)
		self.apagar(primeiro, no_disco=False)

	def test_o_anexo_que_so_tem_o_endereco_continua_nele(self):
		"""Como o Frappe anexa o que o formulário já traz. O arquivo fica no disco até o último dos dois sair."""
		for sai_antes in (0, 1):
			with self.subTest(sai_antes=("o que trouxe o conteúdo", "o que só tem o endereço")[sai_antes]):
				com_conteudo = self.anexar(file_name=f"formulario-{sai_antes}.txt", content=f"Conteúdo fictício {sai_antes}")
				so_o_endereco = self.anexar(file_url=com_conteudo.file_url, attached_to_doctype="Viagem", attached_to_name=self.f.i.feito_viagem)
				self.assertEqual(so_o_endereco.file_url, com_conteudo.file_url)
				dois = [com_conteudo, so_o_endereco]
				self.apagar(dois.pop(sai_antes), no_disco=True)
				self.apagar(dois.pop(), no_disco=False)

	def apagar(self, arquivo, no_disco):
		caminho = Path(arquivo.get_full_path())
		self.assertTrue(caminho.exists())
		arquivo.delete(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o arquivo só sai do disco depois do commit
		self.assertEqual(caminho.exists(), no_disco)


class TestComVariosPapeis(SoOFrete):
	"""Uma pessoa com três papéis (#122): o TAC, que também é Operador da Segunda Empresa e Motorista da Transportadora.
	Em cada papel ela vê só o que veria quem tem só aquele."""

	NO_LUGAR_DE = {"caminhoneiro:": TAC, "empresa:": "Segunda Empresa", "motorista": None}
	DA_PESSOA = {
		NUCLEO + "meus_dados.baixar": "o arquivo da LGPD é da pessoa inteira, e não de um papel",
	}

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		perfis.ComPapeis.ligar(cls.f)
		# [DECIDIDO] O aviso gravado antes de a chave ligar não diz de que papel é, e aparece em todos: é da própria pessoa, e é melhor do que sumir.
		cls.antigos = set(frappe.get_all("Aviso", {"papel": ["is", "not set"]}, pluck="name"))
		cls.f.entra_na(cls.f.segunda)
		cls.f.motorista(cls.f.dona, cls.f.eu, cnh=False)

	def no_papel(self, comeco):
		chave = self.f.trocar(comeco)
		return SimpleNamespace(cliente=self.f.eu.cliente, usuario=self.f.eu.usuario, papel=chave)

	def test_o_papel_ativo_limita_o_que_se_ve(self):
		verbos = metodos()
		for comeco, como in self.NO_LUGAR_DE.items():
			perfil = self.no_papel(comeco)
			for nome in sorted({*CASOS} & {*verbos} - {*POR_ULTIMO, *self.DA_PESSOA}):
				for caso in casos(nome):
					if caso.tipo == "sessao" and "GET" in verbos[nome]:
						with self.subTest(papel=comeco, metodo=nome):
							resposta = self.chamar(perfil, nome, caso.dados(None), verbos[nome])
							if nome == NUCLEO + "avisos.meus":
								novos = [a for a in resposta.json["message"]["avisos"] if a["name"] not in self.antigos]
								resposta = SimpleNamespace(status_code=200, get_data=json.dumps(novos).encode, headers={})
							self.nada_alheio(resposta, como, [caso.dados(None)])
					for alvo in caso.alvos if caso.tipo == "alheio" else ():
						if alvo not in self.vitimas or como in (caso.so or DONOS[alvo]):
							continue
						v = self.vitimas[alvo]
						with self.subTest(papel=comeco, metodo=nome, vitima=alvo):
							self.conferir(nome, caso, v, como, perfil, caso.dados(v), verbos[nome])

	def test_a_tela_que_ficou_em_outro_papel_nao_le_nem_faz(self):
		do_tac = self.no_papel("caminhoneiro:")
		metodo, dados = FRETE + "despesa.da_viagem", {"viagem": self.f.i.feito_viagem}
		verbos = metodos()[metodo]
		self.assertTrue(self.achar_segredos(self.chamar(do_tac, metodo, dados, verbos), self.vitimas["proprio"], [dados]))
		self.no_papel("empresa:")
		resposta = self.chamar(do_tac, metodo, dados, verbos)
		self.assertEqual(resposta.status_code, 409)
		self.nada_alheio(resposta, None, [dados])
