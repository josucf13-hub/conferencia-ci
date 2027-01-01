"""As seções do Frete em Baixar meus dados (#127), pelo hook `rota_meus_dados` do Núcleo.

Sai o que é da pessoa logada, tenha tela ou não: o que ela fez como Caminhoneiro, como Motorista na frota de outro, como
Recebedor, como admin de Entidade e pela Empresa em que trabalha. Da Empresa, só o que a pessoa fez; os Fretes e os
pagamentos são da Empresa. A exceção é o produtor rural (#123): a Empresa dele é ele mesmo, com o CPF.

O que o Motorista não vê no app também não sai aqui: valor, conta e Nota do dono do caminhão. A posição é de quem dirigia, e
não do dono: a do motorista contratado não vai no arquivo do Caminhoneiro.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime
from frappe.utils.password import decrypt

from rota.frete import papel
from rota.frete.pagamento import PROPRIA
from rota.frete.reputacao import AVALIACAO, CRITERIOS, OUTRO
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.isolamento import NINGUEM
from rota.nucleo.meus_dados import fora, secao

DECISAO = ("situacao", "resposta", "decidir_ate", "decidido_em")
CONTA_DO_TRECHO = ("ate_onde", "km", "valor_do_trecho", "piso_do_trecho", "valor_devido")
PONTO = ("latitude", "longitude", "precisao_m")


def meus_dados(caminhoneiros, emitentes):
	pessoa = logada("name", "cpf")
	partes = _secoes(pessoa, caminhoneiros, emitentes)
	if not papel.ligado() and not any(s.linhas for s in partes):  # quem só usa o Emissor não lê uma lista do Frete
		return []
	return [*partes, *_de_fora()]


def _secoes(pessoa, caminhoneiros, emitentes):
	so = lambda campo, valores: {campo: ["in", [*valores, NINGUEM]]}  # noqa: E731
	eu, meus = {"pessoa": pessoa.name}, so("caminhoneiro", caminhoneiros)
	rural = so("contratante", _nomes("Empresa", {"cpf": pessoa.cpf}))  # quem contrata com o CPF
	meus_motoristas = so("motorista", _nomes("Motorista", eu))
	# Quem dirigiu. As Viagens de antes do #112 não têm `condutor`: era o próprio Caminhoneiro.
	dirigi = so("viagem", _nomes("Viagem", {"condutor": pessoa.name}, {**meus, "condutor": ["is", "not set"], "motorista": ["is", "not set"]}))
	pagamentos = _nomes("Pagamento do Frete", meus, rural)
	bloqueios = _nomes("Bloqueio do Frete", so("documento", [pessoa.cpf, *frappe.db.get_values("Emitente", so("name", emitentes), "cnpj", pluck=True)]))
	dos_dois = lambda doctype: so("name", _nomes(doctype, meus, rural))  # noqa: E731
	return [
		# --- o cadastro ---
		secao(
			_("RNTRC e CNH conferidos"), "Validacao do Caminhoneiro", so("name", _nomes("Validacao do Caminhoneiro", eu, meus)),
			("tipo", "numero", "categoria", "validade", "situacao", "resposta", "fonte", "conferido_em", "creation"),
		),
		secao(_("Conta para receber, no seu nome"), "Conta do Contratado", {**meus, "parentesco": PROPRIA}, ("titular", "pix", "banco", "agencia", "conta", "creation", "mudou_em")),
		secao(_("Conta para receber, no nome de outra pessoa"), "Conta do Contratado", {**meus, "parentesco": ["!=", PROPRIA]}, ("parentesco", "creation", "mudou_em")),
		secao(_("Entidades de que você cuida"), "Admin da Entidade", {"cpf": pessoa.cpf}, ("entidade.nome as entidade", "cpf", "email", "situacao", "aceito_em")),
		secao(_("Termo da rede que você aceitou"), "Entidade", {"termo_aceito_por": pessoa.name}, ("nome", "termo_versao", "termo_aceito_em")),
		secao(
			_("Suspensões na Entidade"), "Suspensao da Entidade", meus,
			("nome", "motivo", "descricao", "suspenso_em", "recurso_ate", "pedido", "pedido_em", *DECISAO),
		),
		secao(_("Entregas que você pode confirmar"), "Recebedor", eu, ("nome", "situacao", "aprova", "creation", "decidido_em")),
		secao(_("Links de entrega que você usou"), "Convite do Recebedor", {"usado_por": pessoa.name}, ("enviado_em", "vence_em")),
		# --- a posição e o trajeto de quem dirige ---
		secao(_("Viagens que você dirigiu"), "Viagem", so("name", dirigi["viagem"][1]), ("name as viagem", "situacao", "responder_ate", "iniciada_em", "saida_cod_mun", "trajeto_em", "entregue_em", "creation")),
		secao(_("Chegadas e saídas nas Viagens que você dirigiu"), "Parada da Viagem", so("parent", dirigi["viagem"][1]), ("parent as viagem", "ordem", "tipo", "situacao", "previsao", "chegou_em", "saiu_em")),
		secao(
			_("Cheguei, Liberado e canhoto que você registrou"), "Registro da Parada", {**dirigi, "tipo": ["!=", "Confirmação"]},
			("viagem", "tipo", "hora", *PONTO, "distancia_m", "raio_m", "offline", "contestavel", "motivos", "recebido_em", "relogios"),
		),
		secao(_("Entregas que você confirmou"), "Registro da Parada", so("recebedor", _nomes("Recebedor", eu)), ("hora", "recebedor_nome", "ressalva")),
		secao(
			_("Posições do trajeto"), "Ponto do Trajeto", dirigi,
			("viagem", "hora", *PONTO, "simulada", "relogio_nao_conferido", "hora_do_aparelho", "recebido_em"),
		),
		secao(_("Quem consultou a sua posição"), "Consulta de Posicao", {"condutor": pessoa.name}, ("viagem", "quando", "consultou.razao_social as consultou", "papel", "posicao_de")),
		secao(_("Vezes em que você abriu o DACTE na estrada"), "Abertura do DACTE", eu, ("viagem", "hora", "offline", "recebido_em", "relogio_alterado")),
		secao(_("Viagens que você recusou"), "Recusa da Viagem", eu, ("creation", "motivo"), ler={"motivo": lambda x: x and decrypt(x)}),
		secao(
			_("Revisões da agenda"), "Revisao da Agenda", so("name", _nomes("Revisao da Agenda", meus, meus_motoristas)),
			("carga", "motivo", "fretes", "eixos", "pedido", "pedido_em", *DECISAO),
		),
		secao(_("Revisões do seu vínculo de empregado"), "Revisao do Vinculo", meus_motoristas, ("nome", "pedido", "pedido_em", *DECISAO)),
		secao(
			_("Ocorrências que você registrou"), "Ocorrencia", {"aberta_por": pessoa.name},
			("tipo", "hora", "descricao", "boletim", "interrompeu", *PONTO, "offline", "motivos", "recebido_em", "relogios"),
		),
		# --- os Fretes de quem é o Contratado ou contrata com o CPF ---
		secao(_("Candidaturas"), "Candidatura", meus, ("carga", "situacao", "valor", "placas", "eixos", "distancia_km", "creation")),
		secao(
			_("Cargas do produtor rural"), "Carga", so("empresa", rural["contratante"][1]),
			("name as carga", "situacao", "modalidade", "publicada_em", "motivo_da_pausa", "municipio_origem", "uf_origem", "municipio_destino", "uf_destino",
			 "coleta_inicio", "coleta_fim", "distancia_km", "tipo_carga", "eixos", "veiculo_exigido", "caminhoes", "aceita_dividir", "produto",
			 "ncm", "peso_kg", "seguro_proprio", "seguro_apolice", "valor", "piso", "volta_vazia", "volta_contratada", "destino_da_volta", "km_da_volta", "piso_da_volta", "quem_paga", "adiantamento", "forma_de_pagamento",
			 "prazo_dias_uteis", "estadia_tonelada_hora", "creation"),
		),
		secao(
			_("Fretes"), "Frete", dos_dois("Frete"),
			("name as frete", "situacao", "modalidade", "carga.municipio_origem as municipio_origem", "carga.municipio_destino as municipio_destino",
			 "contratado_em", "concluido_em", "convite_vence_em", "motivo_do_cancelamento", "culpa", "placas", "eixos", "capacidade_kg",
			 "distancia_km", "tipo_carga", "produto", "ncm", "peso_kg", "valor", "ibs", "cbs", "total", "piso", "km_da_volta", "piso_da_volta", "adiantamento", "pedagio",
			 "vale_pedagio", "vale_pedagio_valor", "forma_de_pagamento", "prazo_dias_uteis", "estadia_tonelada_hora", "quem_paga",
			 "ciot_quem_gera", "mesma_pessoa", "creation"),
		),
		secao(
			_("CIOTs dos Fretes"), "CIOT do Frete", so("parent", _nomes("Frete", meus, rural)),
			("parent as frete", "numero", "situacao", "gerado_por", "placas", "eixos", "fim_previsto", "registrado_em", "encerrado_em", "motivo"),
		),
		secao(
			_("Contratos por período"), "Contrato por Periodo", dos_dois("Contrato por Periodo"),
			("name as contrato", "situacao", "inicio", "fim", "aceito_em", "termina_em", "aviso_dias", "aviso_de", "motivo", "veiculo_exigido", "eixos_pedidos", "placas", "eixos", "troca_placas",
			 "troca_eixos", "preco_por", "valor_km", "forma_de_pagamento", "prazo_dias_uteis", "adiantamento", "creation"),
		),
		secao(
			_("Preço das rotas dos contratos"), "Rota do Contrato", so("parent", _nomes("Contrato por Periodo", meus, rural)),
			("parent as contrato", "municipio_origem", "uf_origem", "municipio_destino", "uf_destino", "valor"),
		),
		secao(
			_("Estadias"), "Estadia", dos_dois("Estadia"),
			("frete", "situacao", "tipo", "chegou_em", "saiu_em", "horas", "carencia_horas", "desconto_horas", "capacidade_kg", "valor_tonelada_hora",
			 "valor", "contestavel", "motivos", "contestar_ate", "contestacao", "contestada_em", "contestacao_da_capacidade",
			 "capacidade_decidida_kg", "resposta", "decidir_ate", "decidido_em", "emitir_ate"),
		),
		secao(
			_("Ocorrências dos seus Fretes"), "Ocorrencia", dos_dois("Ocorrencia"),
			("frete", "tipo", "lado", "hora", "situacao", "descricao", "boletim", "interrompeu", "retomada_em", "caminho", "decidida_em",
			 *CONTA_DO_TRECHO, "acordo", "valor_do_acordo", "proposto_por", "acordado_em", "resolucao", "encerrada_em", "sem_solucao"),
		),
		secao(
			_("Cargas recusadas na entrega"), "Carga Recusada", dos_dois("Carga Recusada"),
			("frete", "recusaram", "destino", "responder_ate", "oferta_recusada_em", *DECISAO),
		),
		secao(
			_("Cancelamentos"), "Cancelamento do Frete", dos_dois("Cancelamento do Frete"),
			("frete", "lado", "motivo", "culpa", "pedido_em", "concluido_em", "acao", "limite", "nfse_cancelada", "espera_desde", "espera_ate",
			 "espera_devolucao", "devolvida_em", *CONTA_DO_TRECHO, "destino_da_volta", "km_da_volta", "valor_da_volta", "parou_em", "saiu_de", "estava_em", "novo_destino", *DECISAO),
		),
		secao(
			_("Recursos do valor ou da culpa"), "Recurso do Frete", meus,
			("frete", "pedido_por", "motivo", "pedido_em", "valor_antes", "volta_antes", "culpa_antes", "valor_devido", "valor_da_volta", "culpa", *DECISAO),
		),
		secao(_("Pagamentos"), "Pagamento do Frete", so("name", pagamentos), ("frete", "parcela", "valor", "vence_em", "situacao", "informado_por", "marcado_em", "correcao", "resultado")),
		secao(
			_("Pagamentos contestados"), "Contestacao do Pagamento", so("pagamento", pagamentos),
			("frete", "parcela", "valor", "vence_em", "pedida_em", "responder_ate", "comprovante_em", *DECISAO),
		),
		secao(_("Despesas"), "Despesa da Viagem", meus, ("viagem", "data", "tipo", "descricao", "valor")),
		# --- a reputação e a moderação ---
		*_avaliacoes("Contratado", meus, _("levando carga")),
		*_avaliacoes("Contratante", rural, _("contratando")),
		secao(
			_("Avaliações e cancelamentos que você contestou"), "Contestacao da Reputacao",
			so("name", _nomes("Contestacao da Reputacao", {**meus, "lado": "Contratado"}, {**rural, "lado": "Contratante"})),
			("frete", "sobre", "pedido", "pedido_em", *DECISAO),
		),
		secao(
			_("Bloqueios"), "Bloqueio do Frete", so("name", bloqueios),
			("documento", "nome", "motivo", "descricao", "situacao", "bloqueado_em", "vale_em", "recurso_ate", "liberado_em"),
		),
		secao(_("Recursos dos bloqueios"), "Recurso do Bloqueio", so("bloqueio", bloqueios), ("motivo", "pedido", "pedido_em", *DECISAO)),
		secao(_("Denúncias que você fez"), "Denuncia", {"denunciante": pessoa.name}, ("carga", "motivo", "relato", "recebida_em", *DECISAO)),
		# --- o que a pessoa fez pela Empresa ---
		secao(_("Cargas que você publicou"), "Carga", {"publicado_por": pessoa.name}, ("creation", "publicada_em")),
		secao(_("Viagens que você atribuiu"), "Viagem", {"atribuida_por": pessoa.name}, ("creation",)),
		secao(_("Contratos por período que você propôs"), "Contrato por Periodo", {"proposto_por": pessoa.name}, ("creation",)),
		secao(_("Vezes em que você consultou a posição de um caminhão"), "Consulta de Posicao", eu, ("quando", "papel")),
	]  # fmt: skip


def _avaliacoes(lado, dono, fazendo):
	"""As que a pessoa fez e as que já apareceram para ela: antes da hora, a do outro lado não aparece para ninguém."""
	recebidas = {**dono, "lado": OUTRO[lado], "aparece_em": ["<=", now_datetime()]}
	return [
		secao(_("Avaliações que você fez {0}").format(fazendo), AVALIACAO, {**dono, "lado": lado}, ("frete", *CRITERIOS[lado], "avaliada_em", "aparece_em")),
		secao(_("Avaliações que você recebeu {0}").format(fazendo), AVALIACAO, recebidas, ("frete", *CRITERIOS[OUTRO[lado]], "aparece_em")),
	]  # fmt: skip


def _de_fora():
	return [
		fora(
			_("Quem contratou, quem dirigiu para você e quem recebeu a carga"),
			_("Nome, CPF, telefone, endereço e posição são dessas pessoas, e cada uma pede os seus. O que o app mostra do Frete está na tela dele."),
			"Parada da Carga",
		),
		fora(_("Denúncias feitas por outras pessoas"), _("O app nunca diz quem denunciou, nem se existe denúncia ou análise em andamento.")),
		fora(_("Avaliações que ainda não apareceram"), _("A avaliação aparece para os dois lados na mesma hora. Depois disso, ela entra neste arquivo.")),
		fora(_("Os dados da conta que está no nome de outra pessoa"), _("São dados do titular da conta. Você vê a conta na tela Pagamentos do Frete.")),
		fora(_("Fotos, canhotos e comprovantes"), _("Podem mostrar outras pessoas e documentos delas. Abra cada um na tela do Frete ou da Viagem.")),
		fora(
			_("O trabalho da nossa equipe"), _("Quem da equipe decidiu, as anotações dela e as filas de trabalho. A decisão e o fundamento estão neste arquivo."),
			"Ocorrencia sem Movimento",
		),
		fora(_("Os Fretes, as Cargas e os pagamentos da Empresa em que você trabalha"), _("São da Empresa. Quem cuida dela vê no app."), "Entrega da Carga", "Nota da Viagem"),
	]  # fmt: skip


def _nomes(doctype, *filtros):
	"""Os nomes dos registros que atendem a qualquer um dos filtros."""
	return list({nome for f in filtros for nome in frappe.db.get_values(doctype, f, "name", pluck=True)})
