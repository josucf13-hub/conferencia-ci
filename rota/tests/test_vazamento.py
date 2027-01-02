"""Varredura de vazamento: nenhum perfil lê, muda nem descobre o que é de outro, por nenhuma porta HTTP do app.

Os métodos abertos saem do registro do próprio Frappe (`frappe.whitelisted`), não de uma lista: método novo sem caso
em CASOS falha o teste, e caso de método que não existe mais também.

Como acrescentar (o Frete entra por aqui):
- Método novo: uma linha em CASOS. `alheio(...)` se ele recebe o nome de um registro: roda com o registro da vítima e
  com um que não existe, e as duas respostas têm de ser iguais. `da_sessao(...)` se ele só olha quem está logado.
  `so_papel(...)` se é do Desk. `publico("motivo")` se não mostra dado de ninguém.
- Registro novo de uma pessoa: um atributo na vítima (perfis.py, `vitima`) e o valor dele em `segredos`.
- Perfil novo: uma linha em `Cenario.perfis` (perfis.py) e, se ele pode ver a vítima, o nome dele em DONOS.
- App ou módulo novo: DocType e método novos entram sozinhos; só o caso é escrito.
"""

import importlib
import io
import json
import pkgutil
import re
import zipfile
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.wrappers import Response

import rota
from rota.emissor import dfe
from rota.emissor.test_danfe import pdf_danfe
from rota.emissor.test_paa import CAMPOS_CNTA
from rota.nucleo import adaptadores, formatos
from rota.nucleo.test_entrar import gerar_cpf
from rota.tests import perfis
from rota.tests.escritas import aparece, escritas
from rota.tests.perfis import pedir

# Quem pode ver os registros de cada vítima; todos os outros perfis são os curiosos.
DONOS = {
	"tac": {"Caminhoneiro com CNPJ B"},
	"empresa": {"Gestor 1", "Operador 1", "Operador 1 sem emitir"},
}
NAO_EXISTE = "zzzzzzzzzz"
SORTEADOS = {"name", "parent", "creation", "modified"}
Caso = namedtuple("Caso", "tipo dados falso alvos dono revela cria sabe", defaults=({}, ("tac", "empresa"), (), None, (), None))


def alheio(dados, falso=("nota",), alvos=("tac", "empresa"), dono=None, revela=None, cria=(), sabe=None):
	"""`dados(v)`: os argumentos com o registro da vítima `v`. `falso`: quais deles viram um nome que não existe (ou um
	dict, ou uma função de `v`, com os valores falsos) na segunda chamada. `dono`: de quais vítimas o dono faz a mesma
	chamada e tem de receber outra resposta (sem isso, argumento errado passaria por proteção). `revela`: por que a
	resposta pode ser diferente, se a diferença é uma decisão do produto. `cria`: DocTypes que o curioso pode criar
	citando a vítima. `sabe(v)`: o que ele mesmo mandou de um jeito que não aparece nos argumentos."""
	if not (callable(falso) or isinstance(falso, dict)):
		falso = dict.fromkeys(falso, NAO_EXISTE)
	return Caso("alheio", dados, falso, alvos, alvos if dono is None else dono, revela, cria, sabe)


def da_sessao(**dados):
	return Caso("sessao", lambda v: dados)


def so_papel(*papeis, **dados):
	return Caso("papel", lambda v: dados, alvos=("tac",), revela=papeis)


def publico(motivo):
	return Caso("publico", None, alvos=(), revela=motivo)


def _nota(**mais):
	return alheio(lambda v: {"nota": v.nota, **mais})


def _preparada(**mais):
	return [alheio(lambda v: {"nota": v.preparada, **mais}, alvos=("empresa",)), _nota(**mais)]


def _outra_nfe(v):
	"""A mesma NF-e com outro código: válida, e em Nota nenhuma."""
	corpo = v.nfe[:35] + "00000001"
	return {"chave": corpo + dfe.digito(corpo)}


def _cpf_livre(v):
	"""Um CPF sem conta para cada vítima: as tentativas contam por CPF, e um só para todas chegaria antes ao limite."""
	return {"cpf": v.cpf_livre}


REMETENTE = {"papel": "Remetente", "nome": "TROCADO", "documento": "33444555000181"}
VEICULO = {"tipo": "Tração", "placa": "XYZ1A23", "tara": 9000, "tp_rod": "01", "tp_car": "02", "uf": "GO", "proprietario_sou_eu": 1}
EMISSOR, NUCLEO = "rota.emissor.", "rota.nucleo."
CHAVE_DO_MDFE = "52261212345678000195580010000000011000000010"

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
}  # fmt: skip
# Mudam o próprio curioso; rodam por último para os outros casos o acharem inteiro.
# Apagam o que é de quem chama; ficam para o teste 4, depois que todos já serviram à varredura.
# O que quem dirige pode ver da Nota da Empresa, e a cópia dos dados dele, com o próprio celular.
DIRIGE = "Dirige a viagem da Empresa 1"
DO_MOTORISTA = (EMISSOR + "viagens.", NUCLEO + "meus_dados.baixar")
SEM_NADA_A_LER = (EMISSOR + "notas.zip_do_mes", EMISSOR + "notas.zip_da_conta", EMISSOR + "liberacao.minha", NUCLEO + "isolamento.pode_ouvir")
POR_ULTIMO = (NUCLEO + "empresa.criar", NUCLEO + "certificado.remover", NUCLEO + "conta.excluir")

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


class ComPerfis(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.c = perfis.Cenario()
		cls.addClassCleanup(cls.c.desmontar)
		cls.c.montar()
		cls.vitimas = {"tac": cls.c.tac_vitima, "empresa": cls.c.empresa_vitima}

	def curiosos(self, alvo, metodo=""):
		"""Quem dirige a viagem da vítima só deixa de ser curioso nos métodos dele: no resto, a Nota é de outro."""
		donos = DONOS[alvo] | ({DIRIGE} if alvo == "empresa" and metodo.startswith(DO_MOTORISTA) else set())
		return {nome: p for nome, p in self.c.perfis.items() if nome not in donos}

	def chamar(self, perfil, metodo, dados, verbos=("GET",)):
		verbo = "post" if "POST" in verbos else "put" if "PUT" in verbos else "get"
		cookies = dict(perfil.cliente._cookies)
		resposta = pedir(perfil, f"/api/method/{metodo}", verbo, dados)
		perfil.cliente._cookies = cookies  # o 401 do webhook apaga o cookie, e o resto passaria sem sessão nenhuma
		self.assertNotIn(b"session_expired", resposta.get_data(), f"{metodo}: a sessão do perfil caiu e o caso não prova nada")
		return resposta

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
		frappe.db.rollback()  # leitura nova: enxerga o que o HTTP gravou
		linhas = {}
		for doctype in [*doctypes(), *DO_FRAPPE]:
			if doctype in SO_CRESCE or (doctype != "__Auth" and frappe.get_meta(doctype).issingle):
				continue
			tabela = doctype if doctype == "__Auth" else f"tab{doctype}"
			for linha in frappe.db.sql(f"select * from `{tabela}`", as_dict=True):  # nosemgrep  # nomes de tabela do código
				if any(isinstance(x, str) and x in v.segredos for x in linha.values()):
					for volatil in ("last_active", "last_login", "last_ip"):
						linha.pop(volatil, None)
					linhas[doctype, str(linha.get("name") or linha.get("fieldname"))] = linha
		return linhas

	def sem_mudanca(self, v, antes):
		depois = self.banco(v)
		for chave in {*antes, *depois}:
			self.assertEqual(depois.get(chave), antes.get(chave), f"mudou no banco: {chave}")


class TestAVarreduraEnxerga(ComPerfis):
	def test_acha_o_dado_da_vitima_cru_ou_com_pontos(self):
		"""Com a tela no formato do Brasil, procurar só os números deixava passar o CPF com pontos de outra pessoa."""
		for alvo, v in self.vitimas.items():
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


class TestMetodos(ComPerfis):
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
				for alvo in caso.alvos:
					v = self.vitimas[alvo]
					antes = self.banco(v)
					dados = caso.dados(v)
					for quem, perfil in self.curiosos(alvo, nome).items():
						with self.subTest(metodo=nome, vitima=alvo, quem=quem, dados=[*dados]):
							self.conferir(nome, caso, v, quem, perfil, dados, verbos[nome])
					with self.subTest(metodo=nome, vitima=alvo, dados=[*dados], banco="igual"):
						self.sem_mudanca(v, antes)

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
		self.assertLess(resposta.status_code, 500, texto(resposta)[:600])
		# A vítima também dirige pela frota da Empresa 1, que digitou o CPF e o e-mail dela no convite: só isso, e só na tela da frota.
		da_frota = [v.ator.cpf, v.ator.email] if v is self.c.tac_vitima and quem in DONOS["empresa"] and nome.startswith(NUCLEO + "empresa.") else []
		self.assertEqual(self.achar_segredos(resposta, v, [dados, caso.sabe and caso.sabe(v), da_frota]), [])
		if caso.tipo == "papel":
			self.assertEqual(resposta.status_code, 403)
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

	def test_2b_quem_acabou_de_criar_a_conta_abre_as_telas_sem_erro(self):
		"""Sem cadastro não há papel, e a leitura de Nota recusava a pessoa no Início e em Notas (hml, 30/12/2026)."""
		nova, erros = self.c.perfis["Conta nova"], {}
		self.assertFalse({"Caminhoneiro", "Equipe da Empresa"} & {*frappe.get_roles(nova.usuario)})
		for nome, verbos in metodos().items():
			for caso in casos(nome):
				# Baixar sem ter documento é recusa em português; ouvir a lista de Notas em tempo real é só do Desk.
				if "GET" in verbos and caso.tipo == "sessao" and nome not in SEM_NADA_A_LER:
					resposta = self.chamar(nova, nome, caso.dados(None))
					if resposta.status_code >= 400:
						erros[nome] = (resposta.status_code, texto(resposta)[-160:])
		self.assertEqual(erros, {})
		for nome in SEM_NADA_A_LER[:3]:
			resposta = self.chamar(nova, nome, casos(nome)[0].dados(None))
			self.assertEqual(resposta.status_code, 417)
			self.assertRegex(texto(resposta), "Nenhum documento autorizado|ainda n[^ ]+ tem documento|certificado")

	def test_3_para_o_dono_o_registro_existe(self):
		"""Sem isto a varredura podia passar com argumentos errados: o dono não recebe a resposta de "não existe"."""
		verbos = metodos()
		donos = {"tac": "Caminhoneiro com CNPJ B", "empresa": "Gestor 1"}
		for nome in sorted(CASOS, key=lambda n: ("remover" in n, "salvar" in n, n.endswith("empresa.remover"), n)):
			for caso in casos(nome):
				for alvo in caso.dono if nome in verbos else ():
					perfil = self.c.convidado_1 if nome.endswith("empresa.aceitar") else self.c.perfis[donos[alvo]]
					if nome.startswith(EMISSOR + "viagens."):
						perfil = self.c.perfis[DIRIGE]
					dados = caso.dados(self.vitimas[alvo])
					falsos = self.falsos(caso, self.vitimas[alvo])
					with self.subTest(metodo=nome, dono=alvo, dados=[*dados]):
						self.assertNotEqual(
							self.igualar(self.chamar(perfil, nome, dados, verbos[nome]), dados),
							self.igualar(self.chamar(perfil, nome, falsos, verbos[nome]), falsos),
						)


	def test_4_apagar_o_que_e_meu_nao_leva_o_dos_outros(self):
		verbos, antes = metodos(), {alvo: self.banco(v) for alvo, v in self.vitimas.items()}
		donos = {"sem login", *DONOS["tac"], *DONOS["empresa"]}
		for nome in POR_ULTIMO:
			feitos = []
			for quem, perfil in self.c.perfis.items():
				if quem in donos:
					continue
				eu = {perfil.usuario, frappe.db.get_value("Pessoa", {"usuario": perfil.usuario}) or perfil.usuario}
				resposta = self.chamar(perfil, nome, casos(nome)[0].dados(None), verbos[nome])
				feitos += [quem] if resposta.status_code == 200 else []
				with self.subTest(metodo=nome, quem=quem):
					self.assertLess(resposta.status_code, 500, texto(resposta)[:600])
					for alvo, v in self.vitimas.items():
						self.assertEqual(self.achar_segredos(resposta, v), [])
						depois = self.banco(v)  # a linha que é de quem chamou (o ex-membro da Empresa 1) pode mudar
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
				*(("frappe.desk.query_report.run", {"report_name": r}) for r in frappe.get_all("Report", {"module": ["in", ["Emissor", "Nucleo"]]}, pluck="name")),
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


class TestTempoReal(ComPerfis):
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
