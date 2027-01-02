"""Baixar meus dados (#127): todo DocType do app e todo campo dele têm uma decisão escrita.

O DocType está no arquivo (`secao`), na lista do que fica de fora (`fora`) ou em SEM_PESSOA. O campo de um DocType do arquivo
está em alguma seção, ou aqui com o motivo. Novo sem decisão reprova: quem o criou é que sabe de quem é o dado.
O que cada pessoa recebe, e que nada é de outra, quem confere é a varredura (`test_vazamento.py`), com os dois cenários.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from rota.frete import meus_dados as do_frete
from rota.nucleo import meus_dados

SEM_PESSOA = {
	"tabela, configuração ou conferência da plataforma": (
		"Alerta", "Aliquota de ICMS", "Autorizador", "Banco", "Certidao do PES", "Coeficiente do Piso", "Configuracao do Emissor", "Cursor do DFeDistPAA",
		"Descontos do Autonomo", "Faixa do Imposto de Renda", "Fonte Oficial", "Fonte dos Pontos", "Hash do Dia", "ICMS do Autonomo", "NCM", "Operadora do App",
		"Parametros do Frete", "Parecer", "Passo a Passo da UF", "Ponto do CEP", "Seguradora",
		"Tabela do Piso", "Tabela do RNTRC", "Texto Legal", "Tipo de Certificado", "Valor da Estadia",
	),
	"só o código do evento e o da cobrança no Asaas, sem dizer de quem": ("Evento Asaas",),
	"a empresa parceira, com o e-mail técnico dela": ("Parceiro de Certificado",),
	"imitação de um serviço externo ou de uma Empresa, que em Produção não existe": (
		"Arquivo Guardado Simulado", "Carga Automatica", "Chamado Simulado", "E-mail Simulado", "Envio Simulado", "Notificacao Simulada", "Resposta do Simulador",
		"Vinculo Simulado", "WhatsApp Simulado",
	),
}  # fmt: skip

# O campo com este nome fica de fora em qualquer DocType.
EM_QUALQUER_UM = {
	"liga ao cadastro da própria pessoa: é por ele que a seção acha o que é dela": ("pessoa", "caminhoneiro", "emitente", "usuario"),
	"quem está do outro lado, ou a Empresa": ("contratante", "transportadora", "empresa"),
	"liga a outro registro, que tem a seção dele": (
		"acesso", "bloqueio", "cancelamento", "carga", "contrato", "entidade", "frete", "ocorrencia", "pagamento", "parada", "recebedor", "tabela",
		"tabela_do_piso", "veiculo", "viagem", "reboques", "motorista",
	),
	"quem da equipe ou do outro lado decidiu": ("decidido_por", "conferido_por"),
	"código para conferir ou não repetir, sem dizer nada da pessoa": ("id_local", "foto_hash", "sha256", "impressao", "nsu", "cod_sit"),
	"foto ou arquivo: pode mostrar outra pessoa, e abre na tela dele": ("foto", "comprovante"),
}  # fmt: skip

SEGREDO = "segredo"
DE_OUTRO = "dado de outra pessoa"
INTERNO = "controle interno, sem dizer nada da pessoa"
EQUIPE = "trabalho da equipe"
NA_SECAO = "é a pessoa logada, ou o título da seção já diz"
EM_OUTRA = "está em outra seção"
CAMPOS_DE_FORA = {
	"Aparelho": {SEGREDO: ("chave_publica",)},
	"Assinatura": {INTERNO: ("alerta_uso_em", "asaas_assinatura", "asaas_cliente", "aviso", "cobrada_de_verdade", "nfse_configurada", "reassinatura", "repasse"), DE_OUTRO: ("patrocinador",), EM_OUTRA: ("cobrancas",)},
	"Avaliacao do Frete": {NA_SECAO: ("lado",)},
	"Aviso": {INTERNO: ("falhas", "modelo", "no_app"), SEGREDO: ("dados", "texto_fora"), EM_OUTRA: ("email",)},  # os dados do e-mail podem ter link de entrada
	"Bloqueio do Frete": {EQUIPE: ("liberacao",)},
	"CIOT do Frete": {DE_OUTRO: ("documento",), INTERNO: ("referencia",)},
	"Cancelamento do Frete": {INTERNO: ("conta", "conta_em", "vazio"), "o teto do valor devido, que já sai": ("valor_visto",), "pendência fiscal de quem emite, na tela do Frete": ("para_o_contador",)},
	"Candidatura": {"o outro Frete do mesmo caminhão, em Fretes": ("junto",)},
	"Carga": {
		NA_SECAO: ("publicado_por",), "endereço de quem entrega e recebe, na tela da Carga": ("paradas", "divisao"),
		"liga a outra Carga ou Frete": ("carga_pai", "devolucao_de", "frete_pai", "transbordo_de"),
		INTERNO: ("candidatos_em", "distancia_fonte", "mdfe_de_quem_leva", "prioridade_ate", "prioridade_entidade"),
		"a Empresa de teste, que em Produção não existe": ("so_para",),
	},
	"Carga Recusada": {"o lugar da devolução e quem recebe lá": ("cep", "cod_mun", "endereco", "municipio", "uf"), "liga a outra Carga": ("devolucao",)},
	"Celular do Aviso": {SEGREDO: ("sessao", "token")},
	"Certificado": {
		EM_OUTRA: ("cnpj", "cpf_titular"), SEGREDO: ("certificado_pem", "emissor_pem"),
		INTERNO: ("apagar_em", "aviso_vencimento", "de_verdade", "numero_serie", "parceiro", "revogacao_conferida_em", "tipo"),
	},
	"Chave do Contador": {SEGREDO: ("resumo",)},
	"Cobertura": {INTERNO: ("aviso", "cobranca"), DE_OUTRO: ("patrocinador",)},
	"Cobranca da Assinatura": {INTERNO: ("assinatura", "avisada_em", "ciclo", "cobranca", "devolucao_link", "inicio", "link", "nfse", "pagamento_avisado_em")},
	"Codigo de Acesso": {NA_SECAO: ("cpf",), "pode ser de quem tentou entrar com o CPF da pessoa": ("destino", "ip"), SEGREDO: ("codigo_hmac",), INTERNO: ("prova",), "liga ao convite, que sai em Empresas de que você participa": ("convite",)},
	"Consulta de Posicao": {NA_SECAO: ("condutor",)},
	"Contestacao da Reputacao": {NA_SECAO: ("lado",), EM_OUTRA: ("registro",)},
	"Contestacao do Pagamento": {"pode ser a conta de outra pessoa": ("conta",)},
	"Contrato por Periodo": {NA_SECAO: ("proposto_por",), EM_OUTRA: ("rotas",), "está em placas": ("placa", "troca_reboques", "troca_veiculo")},
	"Convite do Recebedor": {NA_SECAO: ("usado_por",), DE_OUTRO: ("documento", "email", "razao_social"), SEGREDO: ("codigo", "nfe_chave"), INTERNO: ("envios",)},
	"Denuncia": {NA_SECAO: ("denunciante",), INTERNO: ("origem",)},
	"Documento da Nota": {
		"está no XML e no PDF, em Notas": ("ambiente", "chave", "codigo", "cstat", "emissao", "motivo", "protocolo_xml", "xml"),
		INTERNO: ("envios", "grupo", "guardado_em", "tentativa_em", "tentativa_hash", "tentativa_hash_em"),
	},
	"Emitente": {
		EM_OUTRA: ("certificado", "vinculo_paa"), "consulta pública pelo CNPJ: o que a pessoa escolheu já sai em inscrição estadual": ("inscricoes_achadas",),
		"a resposta da ANTT em código, que o cadastro mostra por extenso": ("rntrc_antt", "rntrc_na_antt"),
		INTERNO: ("codigo_municipio", "inscricao_buscada_em", "serie_cte", "serie_dps", "serie_mdfe", "ultimo_numero_cte", "ultimo_numero_dps", "ultimo_numero_mdfe"),
	},
	"Empresa": {"o produtor rural não tem": ("ciot_equiparada", "ciot_equiparada_em", "cnpj", "jornada_do_motorista")},
	"Entidade": {"é da Entidade": ("carteira_asaas", "cnpj", "cnta", "convite", "entidade_pai", "percentual_repasse", "repasse_revisado", "teto_da_rede"), NA_SECAO: ("termo_aceito_por",)},
	"Evento de Auditoria": {
		EM_OUTRA: ("cpf",), "a coluna fica vazia: o valor vem de Dados do Evento": ("aparelho", "ip"), "o detalhe pode citar outra pessoa": ("mudanca", "referencia_nome", "referencia_tipo"),
		INTERNO: ("dados_hash", "hash", "hash_anterior"),
	},
	"Frete": {
		DE_OUTRO: ("condutor_cpf", "destinatario_documento", "externo_documento", "externo_nome", "vale_pedagio_fornecedor", "vale_pedagio_pagador"),
		"endereço de quem entrega e recebe, na tela do Frete": ("divisao", "paradas"), EM_OUTRA: ("ciots",), EQUIPE: ("processo_em_andamento",),
		"o Frete de quem repassou": ("frete_pai",),
		INTERNO: ("complementos", "dividida", "dividida_fechada_em", "eixos_do_valor", "km_do_valor", "mdfe_de_quem_leva", "vale_pedagio_categoria", "vale_pedagio_comprovante"),
	},
	"Membro da Empresa": {NA_SECAO: ("cpf",)},
	"Motorista": {SEGREDO: ("convite",), INTERNO: ("convites_enviados",)},
	"Nota": {"o conteúdo tem dado de outras pessoas: sai no XML e no PDF, e o resto está na tela Notas": "*"},
	"Ocorrencia": {NA_SECAO: ("aberta_por",), INTERNO: ("conta", "conta_em")},
	"Parada da Viagem": {INTERNO: ("atraso_avisado_em", "capacidade_contestada_em"), "o motorista não vê a conta da Estadia; o Contratado tem em Estadias": ("contestacao_da_capacidade",)},
	"Pessoa": {SEGREDO: ("pin_erros",), "código que confere o texto aceito; a versão e a data saem": ("termos_hash",)},
	"Recebedor": {"o destinatário pode ser uma pessoa física": ("documento", "razao_social")},
	"Recurso do Bloqueio": {EM_OUTRA: ("nome",)},
	"Registro da Parada": {DE_OUTRO: ("recebedor_cpf",)},
	"Estadia": {INTERNO: ("lembrete_em", "nota_referencia"), EM_OUTRA: ("placas",)},
	"Suspensao do Emitente": {
		EM_OUTRA: ("documento", "nome"), INTERNO: ("caminho",), EQUIPE: ("aviso_fisco_em", "avisado_em", "certificado_apagado_em", "desvinculado_em", "em_massa"),
	},
	"Validacao do Caminhoneiro": {EQUIPE: ("decidir_ate",), "o texto pode trazer o documento de outra pessoa, da tabela da ANTT": ("motivo",)},
	"Veiculo": {DE_OUTRO: ("proprietario_documento", "proprietario_nome", "proprietario_rntrc", "proprietario_sou_eu")},
	"Viagem": {
		NA_SECAO: ("atribuida_por", "condutor", "condutor_nome"), EM_OUTRA: ("paradas",), EQUIPE: ("guardar_pontos",),
		"a Nota é de quem emite, e o motorista não vê": ("documentos_autorizados", "nota_referencia", "nota_situacao", "outras_notas"), INTERNO: ("previsao_de", "troca"),
	},
	"Vinculo PAA": {INTERNO: ("chaves_apagadas_em", "serie")},
}  # fmt: skip


def do_app():
	modulos = frappe.get_all("Module Def", {"app_name": "rota"}, pluck="name")
	return frappe.get_all("DocType", {"module": ["in", modulos]}, pluck="name")


def campos_de(doctype):
	return [f.fieldname for f in frappe.get_meta(doctype).fields if f.fieldtype not in frappe.model.no_value_fields or f.fieldtype in frappe.model.table_fields]


def no_arquivo(partes):
	"""{DocType: campos que saem em alguma seção}."""
	saem = {}
	for s in partes:
		if isinstance(s, meus_dados.Secao):
			origens = {campo.split(" as ")[0] for campo in s.campos}
			saem.setdefault(s.doctype, set()).update(o.split(".")[0] for o in origens)
	return saem


def de_fora(partes):
	return {d for x in partes if isinstance(x, meus_dados.Fora) for d in x.doctypes}


def sem_decisao(doctypes, partes):
	return sorted({*doctypes} - {*no_arquivo(partes)} - de_fora(partes) - {d for nomes in SEM_PESSOA.values() for d in nomes})


def campos_sem_decisao(doctype, campos, saem):
	motivos = CAMPOS_DE_FORA.get(doctype, {})
	if "*" in motivos.values():
		return []
	escritos = {c for nomes in (*EM_QUALQUER_UM.values(), *motivos.values()) for c in nomes}
	return sorted({*campos} - saem - escritos)


class TestMeusDados(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ninguem = frappe._dict(name="ninguém", cpf="-")  # as seções são as mesmas para todos; quem não tem nada recebe vazias
		# Com a CNTA aberta: fechada, a seção do vínculo só aparece a quem já teve um.
		with patch.object(do_frete, "logada", return_value=ninguem), patch.object(do_frete.papel, "ligado", return_value=True), patch.object(meus_dados.cadastro, "cnta_ativa", return_value=True):
			cls.partes = meus_dados.juntar(ninguem)

	def test_todo_doctype_do_app_tem_decisao(self):
		self.assertEqual(sem_decisao(do_app(), self.partes), [], "DocType sem decisão em Baixar meus dados")

	def test_todo_campo_de_um_doctype_do_arquivo_tem_decisao(self):
		for doctype, saem in no_arquivo(self.partes).items():
			with self.subTest(doctype=doctype):
				self.assertEqual(campos_sem_decisao(doctype, campos_de(doctype), saem), [])

	def test_nenhuma_decisao_sobra(self):
		"""Um DocType ou campo que saiu do app, ou que passou a sair no arquivo, não fica com o motivo antigo."""
		doctypes, saem = {*do_app()}, no_arquivo(self.partes)
		escritos = [d for nomes in SEM_PESSOA.values() for d in nomes]
		self.assertEqual(sorted({*escritos, *de_fora(self.partes)} - doctypes), [])
		self.assertEqual(sorted({*escritos} & ({*saem} | de_fora(self.partes))), [])
		for doctype, motivos in CAMPOS_DE_FORA.items():
			nomes = {c for campos in motivos.values() if campos != "*" for c in campos}
			with self.subTest(doctype=doctype):
				self.assertEqual(sorted(nomes - {*campos_de(doctype)}), [])
				self.assertEqual(sorted(nomes & saem[doctype]), [])

	def test_o_esquecido_reprova(self):
		"""O próprio teste: um DocType e um campo que ninguém decidiu aparecem."""
		self.assertEqual(sem_decisao([*do_app(), "Exame do Motorista"], self.partes), ["Exame do Motorista"])
		sem_o_ponto = [s for s in self.partes if getattr(s, "doctype", None) != "Ponto do Trajeto"]
		self.assertEqual(sem_decisao(do_app(), sem_o_ponto), ["Ponto do Trajeto"])
		saem = no_arquivo(self.partes)["Motorista"]
		self.assertEqual(campos_sem_decisao("Motorista", [*campos_de("Motorista"), "tipo_sanguineo"], saem), ["tipo_sanguineo"])

	def test_toda_secao_tem_rotulo_e_nenhum_titulo_repete(self):
		secoes = [s for s in self.partes if isinstance(s, meus_dados.Secao)]
		self.assertEqual([(s.doctype, r) for s in secoes for r in s.rotulos if r in ("No Label", "", None)], [])
		titulos = [s.titulo for s in secoes]
		self.assertEqual(sorted({t for t in titulos if titulos.count(t) > 1}), [])
