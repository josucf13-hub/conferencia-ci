"""Rejeições dos autorizadores em linguagem simples (#59). Tabela versionada: mudou um texto ou entrou um código,
suba VERSAO; a versão vai na auditoria de cada rejeição, para saber que explicação a pessoa leu.

Por documento, porque o mesmo cStat muda de sentido (699 é seguro no MDF-e e download no CT-e). Cada linha:
cStat: (regra, texto do MOC sem os complementos entre colchetes, explicação que aponta o campo da tela).
Fonte: MOC Online da SEFAZ/PR (moc.sped.fazenda.pr.gov.br), CT-e 4.00 (Regras de Validação e Recepção de Eventos
Específicos) e MDF-e 3.00b (Regras de Validação, Recepção de Evento de Cancelamento), conferido em 24/12/2026;
652, 661 e 662, em 31/12/2026: são facultativas, cada UF decide, e o MOC não as dispensa na homologação. As do cadastro
da inscrição estadual (209 a 231, 421 a 490, 585, 716 e 719) e a 678, em 01/01/2027: dependem do cadastro da SEFAZ, e o
Simulado só as responde quando alguém escolhe no Desk. A 999 não está no MOC Online: é o erro interno do autorizador.
NFS-e: E0718 pelas Perguntas Frequentes; os do cancelamento, texto e regra do Anexo II do leiaute v1.02 de 08/12/2026
(gov.br/nfse, documentação atual), conferido em 26/12/2026. O caminho da análise fiscal é o do Guia do Emissor Web v1.4, item
5.3, e o protocolo na prefeitura, o do art. 10 da Resolução CGNFS-e 3/2023.
Código fora da tabela mostra o texto do autorizador como veio.
"""

import re

from frappe import _

from rota.emissor import paa

VERSAO = "2027.01.01.1"
# Resposta do simulador que não volta sozinha para a padrão: nem envio nem consulta respondem até o operador
# escolher outra no Desk. Simula o autorizador ou o Emissor Nacional fora do ar.
FORA_DO_AR = "Fora do ar"

_SUA_IE = "Confira o número no seu cadastro e emita de novo."
_IE_INVALIDA = "A inscrição estadual do seu cadastro tem um número errado. " + _SUA_IE
_IE_NAO_CADASTRADA = "A SEFAZ não achou a sua inscrição estadual no estado do seu cadastro. " + _SUA_IE
_IE_DE_OUTRO = "A inscrição estadual do seu cadastro não é deste CNPJ. " + _SUA_IE
_IE_DA_PARTE = "A SEFAZ não achou a inscrição estadual {0} no estado do endereço. Confira o número e a UF, ou deixe em branco se não tem."
_IE_DA_PARTE_DE_OUTRO = "A inscrição estadual {0} não é do CNPJ informado. Confira os dois na DANFE."
_IE_DA_PARTE_FALTA = "Falta a inscrição estadual {0}: no cadastro da SEFAZ, ela existe e está ativa. O número está na DANFE."
_MUITAS_IGUAIS = (
	"A SEFAZ recebeu muitos pedidos iguais deste CNPJ e parou de responder por até 1 hora. Espere esse tempo e emita de novo."
)
_ERRO_DA_SEFAZ = (
	"Deu erro no sistema da SEFAZ, e não nos dados da sua Nota. Espere alguns minutos e emita de novo. Se continuar, fale com o "
	"suporte."
)
_RESPONDER = "Toque em Emitir de novo: o app usa o próximo número."
_NFF = (
	"O CT-e está autorizado. Faça o MDF-e desta viagem na Nota Fiscal Fácil (NFF), o app da SEFAZ, até a SEFAZ "
	"acertar o número de série do seu CPF."
)
_SERIE_PAA = "A SEFAZ recusou o número de série desta Nota. Não é erro seu: fale com o suporte do app. A Nota fica guardada."
_ANALISE = (
	"A NFS-e continua valendo. Agora, peça a análise fiscal: entre em www.nfse.gov.br/EmissorNacional, abra esta NFS-e e "
	"toque em Cancelar, que o site oferece o pedido de análise. Depois leve à prefeitura que emitiu a nota o motivo e os "
	"comprovantes. Quem decide é a prefeitura."
)
_BLOQUEIO = (
	"A prefeitura bloqueou o cancelamento {0}. A NFS-e continua valendo. Procure o setor de ISS da prefeitura que emitiu a "
	"nota, com o motivo e os comprovantes, e pergunte como cancelar por lá."
)

TABELA = {
	"CT-e": {
		"209": ("G106", "Rejeição: IE do emitente inválida", _IE_INVALIDA),
		"230": ("G108", "Rejeição: IE do emitente não cadastrada", _IE_NAO_CADASTRADA),
		"231": ("G109", "Rejeição: IE do emitente não vinculada ao CNPJ", _IE_DE_OUTRO),
		"585": (
			"G111", "Rejeição: IE Emitente não autorizada a emitir CTe para o modal informado",
			"A sua inscrição estadual não está liberada para CT-e de transporte rodoviário. Peça a liberação na SEFAZ do seu "
			"estado e emita de novo; a Nota fica guardada.",
		),
		"421": ("G119", "Rejeição: IE do remetente não cadastrada", _IE_DA_PARTE.format("do remetente")),
		"422": ("G120", "Rejeição: IE do remetente não vinculada ao CNPJ", _IE_DA_PARTE_DE_OUTRO.format("do remetente")),
		"716": ("G121", "Rejeição: IE do Remetente não informada", _IE_DA_PARTE_FALTA.format("do remetente")),
		"426": ("G127", "Rejeição: IE do destinatário não cadastrada", _IE_DA_PARTE.format("do destinatário")),
		"427": ("G128", "Rejeição: IE do destinatário não vinculada ao CNPJ", _IE_DA_PARTE_DE_OUTRO.format("do destinatário")),
		"232": ("G129", "Rejeição: IE do destinatário não informada", _IE_DA_PARTE_FALTA.format("do destinatário")),
		"489": ("G153", "Rejeição: IE do tomador não cadastrada", _IE_DA_PARTE.format("de quem paga o frete")),
		"490": ("G154", "Rejeição: IE do tomador não vinculada ao CNPJ", _IE_DA_PARTE_DE_OUTRO.format("de quem paga o frete")),
		"719": ("G155", "Rejeição: IE do Tomador não informada", _IE_DA_PARTE_FALTA.format("de quem paga o frete")),
		"678": ("CI01", "Rejeição: Uso indevido", _MUITAS_IGUAIS),
		"999": ("fora do MOC", "Rejeição: Erro não catalogado", _ERRO_DA_SEFAZ),
		"203": (
			"G110", "Rejeição: Emitente não habilitado ou em situação irregular para emissão do CTe",
			"A SEFAZ do seu estado não liberou o seu CNPJ para emitir CT-e, ou a inscrição estadual está irregular. "
			"Peça a liberação para emitir CT-e na SEFAZ da sua UF e emita de novo; a Nota fica guardada.",
		),
		"220": (
			"O06", "Rejeição: CTe autorizado há mais de 7 dias (168 horas)",
			"Passou o prazo para cancelar: o CT-e só cancela até 168 horas (7 dias) depois de autorizado.",
		),
		"521": (
			"G059",
			"Rejeição: Os documentos de transporte anterior devem ser informados para os tipos de serviço "
			"Subcontratação, Redespacho e Redespacho Intermediário.",
			"Na subcontratação, o CT-e leva o documento da transportadora que contratou você. Confira na placa "
			"Contratado por transportadora a chave do CT-e dela.",
		),
		"539": (
			"G157", "Rejeição: Duplicidade de CTe, com diferença na Chave de Acesso",
			f"Este número de CT-e já foi usado num CT-e autorizado, talvez em outro sistema. {_RESPONDER} Se você "
			"emite em outro sistema, informe o último número usado em Eu, Dados do emitente.",
		),
		"652": (
			"G043", "Rejeição: NFe não pode estar cancelada ou denegada.",
			"Na SEFAZ, esta NF-e está cancelada ou foi negada. Não saia com a carga: peça a quem vendeu uma NF-e que valha, "
			"troque a chave e emita de novo. O resto da Nota fica guardado.",
		),
		"661": (
			"G041", "Rejeição: NFe inexistente na base de dados da SEFAZ.",
			"A SEFAZ não achou esta NF-e. Confira os 44 números da chave com a DANFE. Se estiverem certos, a NF-e pode ter "
			"acabado de sair: espere alguns minutos e emita de novo, ou peça a quem vendeu para confirmar a autorização. O "
			"resto da Nota fica guardado.",
		),
		"662": (
			"G042", "Rejeição: NFe com diferença de Chave de Acesso.",
			"Na SEFAZ, a NF-e com este número tem outra chave. Confira os 44 números com a DANFE, corrija a chave e emita de "
			"novo. O resto da Nota fica guardado.",
		),
		"681": (
			"O02", "Rejeição: Informação não pode ser alterada por carta de correção",
			"A carta de correção não muda este campo. Ela não muda, entre outros, o valor do frete, os impostos, a "
			"data da emissão, as chaves das NF-e e o CNPJ, CPF, IE ou UF de remetente, destinatário e de quem paga. "
			"Para mudar um deles, cancele o CT-e no prazo e emita outro.",
		),
		"699": (
			"G193", "Rejeição: CNPJ autorizado para download inválido.",
			"O CNPJ autorizado a baixar o XML deste CT-e está errado. Fale com o suporte do app; a Nota fica guardada.",
		),
		"739": (
			"G084", "Rejeição: O CTe substituído deve possuir evento de Prestação do Serviço em Desacordo",
			"A SEFAZ só aceita o CT-e substituto depois que quem paga o frete registra o desacordo do CT-e errado. Peça o registro e "
			"mande de novo.",
		),
		"746": (
			"G064", "Rejeição: Tipo de Serviço inválido para o tomador informado.",
			"Quem paga o frete não combina com o tipo de serviço: uma empresa que também emite CT-e e não é o "
			"remetente nem o destinatário contratou você como subcontratado. Confira em Quem paga o frete (tomador) "
			"e, se for o caso, informe a transportadora na placa Contratado por transportadora.",
		),
		"912": ("PAA", "Rejeição: Emissão por PAA com série inválida", _SERIE_PAA),
		"916": ("PAA03", "Rejeição: Emitente não associado ao PAA", paa.SEM_VINCULO_916),
	},
	"MDF-e": {
		"209": ("F73", "Rejeição: IE do emitente inválida", _IE_INVALIDA),
		"230": ("F75", "Rejeição: IE do emitente não cadastrada", _IE_NAO_CADASTRADA),
		"231": ("F76", "Rejeição: IE do emitente não vinculada ao CNPJ / CPF", _IE_DE_OUTRO),
		"999": ("fora do MOC", "Rejeição: Erro não catalogado", _ERRO_DA_SEFAZ),
		"203": (
			"F74", "Rejeição: Emissor não habilitado para emissão do MDFe",
			"A SEFAZ não liberou o seu CNPJ para emitir MDF-e. Peça a liberação na SEFAZ da sua UF e emita de novo; o "
			"CT-e autorizado fica guardado.",
		),
		"220": (
			"K04", "Rejeição: MDF-e autorizado há mais de 24 horas.",
			"Passou o prazo para cancelar: o MDF-e só cancela até 24 horas depois de autorizado. Para terminar a "
			"viagem, toque em Descarreguei.",
		),
		"233": ("F70", "Rejeição: CPF do emitente com série incompatível", f"A SEFAZ recusou o número de série do MDF-e do seu CPF. {_NFF}"),
		"234": (
			"F71", "Rejeição: Tipo de emitente inválido para emitente pessoa física",
			f"A SEFAZ recusou o MDF-e no seu CPF. {_NFF}",
		),
		"301": (
			"F55a", "Rejeição: O NCM do produto predominante da carga lotação deve ser informado",
			"Com um CT-e só na viagem (carga lotação), o MDF-e pede o NCM do produto principal da carga. Preencha na "
			"placa Notas fiscais e carga.",
		),
		"302": (
			"F55b", "Rejeição: As informações de pagamento devem ser informadas para carga lotação",
			"Com um CT-e só na viagem (carga lotação), o MDF-e pede como o frete vai ser pago. Preencha a placa CIOT e "
			"pagamento.",
		),
		"303": (
			"F113a", "Rejeição: Dados Bancários e de pagamento devem ser informados para TAC e equiparado a TAC",
			"Para TAC, o MDF-e pede quem paga o frete e o PIX ou a conta onde você recebe. Preencha a placa CIOT e "
			"pagamento.",
		),
		"521": (
			"F89a", "Rejeição: Placa de veículo inválida conforme SENATRAN",
			"A placa do caminhão ou do reboque não confere com a SENATRAN. Confira a placa do veículo em "
			"Caminhão e emita de novo.",
		),
		"539": (
			"F81", "Rejeição: Duplicidade de MDFe, com diferença na Chave de Acesso",
			f"Este número de MDF-e já foi usado num MDF-e autorizado, talvez em outro sistema. {_RESPONDER} Se você "
			"emite em outro sistema, informe o último número usado em Eu, Dados do emitente.",
		),
		"609": (
			"K06", "Rejeição: MDF-e já está encerrado na base de dados da SEFAZ",
			"Este MDF-e já está encerrado na SEFAZ, e um MDF-e encerrado não cancela nem recebe condutor.",
		),
		"611": (
			"F85", "Rejeição: Existe MDFe não encerrado para esta placa, tipo de emitente e UF descarregamento",
			"Há um MDF-e aberto para esta placa com descarga no mesmo estado. Encerre o da viagem anterior "
			"(Descarreguei, na Nota dele) e emita de novo.",
		),
		"686": (
			"F86", "Rejeição: Existe MDFe não encerrado há mais de 30 dias para o emitente",
			"Há um MDF-e seu aberto há mais de 30 dias. Encerre o da viagem antiga (Descarreguei, na Nota dela) e emita de novo.",
		),
		"462": (
			"F87", "Rejeição: Existe MDFe não encerrado há mais de 5 dias para placa com até 2 UF de percurso informadas",
			"Há um MDF-e desta placa aberto há mais de 5 dias. Encerre o da viagem anterior (Descarreguei, na Nota dela) e emita de novo.",
		),
		"662": (
			"F88", "Rejeição: Existe MDFe não encerrado para esta placa, tipo de emitente no sentido oposto da viagem",
			"Há um MDF-e aberto desta placa no sentido contrário. Encerre o da ida (Descarreguei, na Nota dela) e emita de novo.",
		),
		"663": (
			"F90", "Rejeição: Percurso informado inválido",
			"O percurso não confere. Na placa Percurso, informe na ordem os estados por onde o caminhão passa entre o "
			"de origem e o de destino, sem repetir esses dois.",
		),
		"684": (
			"F113", "Rejeição: CIOT deverá ser informado",
			"O MDF-e precisa do CIOT. Informe na placa CIOT e pagamento o número do CIOT e quem o gerou.",
		),
		"698": (
			"F91", "Rejeição: Seguro da carga é obrigatório para modal Prestador de Serviço de Transporte no modal rodoviário",
			"O MDF-e precisa do seguro da carga. Preencha a placa Seguro da carga: seguradora, CNPJ da seguradora, "
			"número da apólice e número da averbação.",
		),
		"699": (
			"F92", "Rejeição: Dados do seguro de carga incompletos para o modal rodoviário",
			"Os dados do seguro da carga estão incompletos. Confira na placa Seguro da carga: nome da seguradora, CNPJ "
			"da seguradora, número da apólice e número da averbação.",
		),
		"731": (
			"F95", "Rejeição: A categoria de combinação veicular deve ser preenchida para o grupo vale pedágio",
			"Com vale-pedágio, o MDF-e pede a categoria do veículo. Escolha o número de eixos na placa Vale-pedágio.",
		),
		"732": (
			"F96", "Rejeição: CNPJ do fornecedor do vale pedágio inválido.",
			"O CNPJ da fornecedora do vale-pedágio está errado. Confira na placa Vale-pedágio.",
		),
		"733": (
			"F97",
			"Rejeição: CNPJ do Fornecedor do Vale Pedágio inexistente na base da ANTT. Em caso de rejeição ligue para "
			"Ouvidoria ANTT pelo número 166",
			"A ANTT não conhece a fornecedora do vale-pedágio com esse CNPJ. Confira o CNPJ no comprovante, na placa "
			"Vale-pedágio; se estiver certo, ligue para a Ouvidoria da ANTT no 166.",
		),
		"734": (
			"F98", "Rejeição: CNPJ / CPF do responsável pelo pagamento do vale pedágio inválido",
			"O CPF ou CNPJ de quem pagou o vale-pedágio está errado. Confira na placa Vale-pedágio.",
		),
		"746": (
			"F58", "Rejeição: A soma dos componentes do pagamento deve ser igual ao valor do contrato",
			"A soma das partes do pagamento não bate com o valor do frete. Confira a placa CIOT e pagamento.",
		),
		"912": ("PAA", "Rejeição: Emissão por PAA com série inválida", _SERIE_PAA),
		"916": ("PAA03", "Rejeição: Emitente não associado ao PAA", paa.SEM_VINCULO_916),
	},
	# Emissor Nacional: o código vem da Receita, não do MOC. Perguntas frequentes da NFS-e v1.5 (23/11/2026), 17.7:
	# "Sem a procuração, a nota é rejeitada com o erro E0718"; o texto é o título do assunto 17.2 (#64).
	"NFS-e": {
		"E0718": (
			"FAQ 17.7", "Assinatura deve ser do emitente da DPS",
			"A NFS-e do frete dentro da cidade sai por procuração. Antes, dê a procuração eletrônica, no Portal de Serviços da "
			"Receita, ao CNPJ que aparece no passo a passo desta tela, e depois emita de novo.",
		),
		"E0116": (
			"Anexo I, prest/IM",
			"A inscrição municipal do prestador deve ser informada quando há registro complementar no CNC NFS-e do município emissor.",
			"A prefeitura tem o seu cadastro com inscrição municipal, e a nota foi sem ela. Escreva a inscrição municipal em Eu, "
			"Dados do emitente, e emita de novo.",
		),
		"E0120": (
			"Anexo I, prest/IM",
			"IM do prestador não deve ser informado, pois não existem informações complementares registradas no CNC NFS-e do município "
			"emissor informado na DPS.",
			"A prefeitura não registrou a sua inscrição municipal no sistema nacional da NFS-e. Apague a inscrição municipal em Eu, "
			"Dados do emitente, e emita de novo.",
		),
		"E0099": (
			"Anexo I, 210",
			"CPF do emitente prestador não possui estabelecimento ou domicílio em um município correspondente ao município emissor, "
			"na data de competência informada na DPS, conforme cadastro nacional complementar NFS-e.",
			"A prefeitura ainda não tem o seu CPF com esta inscrição municipal no sistema nacional da NFS-e. Peça na prefeitura o "
			"cadastro de autônomo no CNC da NFS-e, confira a inscrição em Eu, Dados do emitente, e emita de novo.",
		),
		"E0815": (
			"Anexo II, 112",
			"O CPF do autor do pedido de registro de evento não corresponde ao CPF informado no certificado digital da assinatura do pedido.",
			"A NFS-e não foi cancelada: falta a procuração eletrônica. Dê a procuração no Portal de Serviços da "
			"Receita, ao CNPJ que aparece no passo a passo desta tela, e depois toque em Cancelar de novo.",
		),
		"E0820": (
			"Anexo II, 29",
			"Não é permitido realizar o evento de NFS-e, para a chave de NFS-e indicada neste pedido de registro de evento, pois, o "
			"emitente da nota possui um registro de bloqueio parametrizado e vigente para o evento pretendido, conforme "
			"parametrização do município emissor da NFS-e.",
			_BLOQUEIO.format("para o seu cadastro"),
		),
		"E0822": (
			"Anexo II, 30",
			"O prazo para o cancelamento da NFS-e expirou, conforme parametrização do município emissor da NFS-e.",
			"Passou o prazo que a prefeitura dá para cancelar. " + _ANALISE,
		),
		"E0823": (
			"Anexo II, 31",
			"Valor da NFS-e a ser cancelada acima do permitido, conforme parametrização do município emissor da NFS-e.",
			"O valor desta NFS-e passa do limite que a prefeitura deixa cancelar direto. " + _ANALISE,
		),
		"E0824": (
			"Anexo II, 32",
			"NFS-e sem indentificação do tomador do serviço e emitida pelo prestador de serviço não pode ser cancelada, conforme "
			"parametrização do município emissor da NFS-e.",
			"A prefeitura não deixa cancelar direto a NFS-e sem o nome de quem contratou. " + _ANALISE,
		),
		"E0827": (
			"Anexo II, 33",
			"Não é permitido realizar um Evento de Cancelamento para NFS-e que possua Evento de Tributos Recolhidos vinculado, "
			"conforme parametrização do município de incidência do ISSQN da NFS-e.",
			"O imposto desta NFS-e já foi recolhido, e a prefeitura não deixa cancelar direto. " + _ANALISE,
		),
		"E0840": (
			"Anexo II, 37",
			"O Sistema Nacional NFS-e não pode recepecionar o EVENTO DE CANCELAMENTO DE NFS-e pois, o evento de "
			"<nome_evento_vinculado_a_NFS-e> já está vinculado à NFS-e indicada no evento enviado, impedindo sua recepção.",
			"Já existe outro registro nesta NFS-e que impede o cancelamento: um pedido de análise fiscal, a confirmação de quem "
			"contratou o frete ou um cancelamento feito fora do app. Abra a nota em www.nfse.gov.br/EmissorNacional para ver qual "
			"é. Se ela ainda estiver valendo, procure a prefeitura que emitiu a nota.",
		),
		"E0844": (
			"Anexo II, 38",
			"Não é permitido o cancelamento desta NFS-e, pois há um bloqueio do Evento de Cancelamento de NFS-e ativo, definido "
			"pelo município emissor da NFS-e, que abrange o período de competência da nota.",
			_BLOQUEIO.format("das notas deste período"),
		),
	},
}  # fmt: skip
# O número da rejeição já foi usado em outro documento autorizado: reenviar o mesmo não adianta (regras G157 e F81).
NUMERO_USADO = "539"

# O campo da Nota em que a rejeição se resolve; as que não dizem um só ficam de fora (seguro incompleto, placa).
CAMPOS = {
	"CT-e": {
		"521": "cte_transportadora", "652": "nfes", "661": "nfes", "662": "nfes", "746": "toma",
		"421": "remetente.ie", "422": "remetente.ie", "716": "remetente.ie",
		"426": "destinatario.ie", "427": "destinatario.ie", "232": "destinatario.ie",
	},
	"MDF-e": {
		"301": "ncm", "663": "percurso", "684": "ciot", "731": "vale_pedagio_categoria",
		"732": "vale_pedagio_fornecedor", "733": "vale_pedagio_fornecedor", "734": "vale_pedagio_pagador",
	},
}  # fmt: skip

# A recusa que nenhum dado da Nota resolve, e o que resolve: é para lá que o botão principal da tela leva.
O_QUE_RESOLVE = {
	"CT-e": {
		"203": "liberacao", "209": "emitente", "230": "emitente", "231": "emitente", "539": "emitir", "585": "emitir", "678": "emitir",
		"699": "suporte", "739": "emitir", "912": "suporte", "916": "emitente", "999": "emitir",
	},
	"MDF-e": {
		"203": "emitir", "462": "viagem", "539": "emitir", "611": "viagem", "662": "viagem", "686": "viagem", "912": "suporte",
		"916": "emitente", "209": "emitente", "230": "emitente", "231": "emitente", "999": "emitir",
	},
	"NFS-e": {"E0099": "emitente", "E0116": "emitente", "E0120": "emitente", "E0718": "procuracao"},
}  # fmt: skip


def texto_do_moc(tipo, cstat):
	return TABELA[tipo][cstat][1]


def explicacao(tipo, cstat):
	return _(TABELA[tipo][cstat][2])


def explicar(tipo, cstat, motivo):
	"""'cStat: explicação' para a tela; sem explicação na tabela, o motivo do autorizador como veio."""
	linha = TABELA.get(tipo, {}).get(cstat)
	if not linha:
		return f"{cstat}: {motivo}"
	nfe = re.search(r"chNFe:\s*[0-9A-Z]{25}(\d{9})\d{10}\b", motivo or "")  # com várias NF-e, a SEFAZ diz qual foi
	return f"{cstat}: {_(linha[2])}" + (" " + _("É a NF-e número {0}.").format(int(nfe[1])) if nfe else "")
