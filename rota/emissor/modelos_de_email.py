"""O texto padrão dos e-mails do Emissor, como em rota.nucleo.modelos_de_email."""

NOTA_PREPARADA = "Nota Fácil Caminhoneiro: Nota preparada para emitir"
NOTA_DEVOLVIDA = "Nota Fácil Caminhoneiro: Nota preparada devolvida"
TAC_TROCOU_A_CONTA = "Nota Fácil Caminhoneiro: TAC trocou a conta em que recebe"
ENCERRAR_MDFE = "Nota Fácil Caminhoneiro: encerrar o MDF-e"
DOCUMENTOS = "Nota Fácil Caminhoneiro: documentos da viagem"
MOTORISTA_DESCARREGOU = "Nota Fácil Caminhoneiro: motorista descarregou"
AVISO_DA_ANTT = "Nota Fácil Caminhoneiro: aviso da ANTT na viagem"
SUSPENSA = "Nota Fácil Caminhoneiro: emissão suspensa"
VOLTOU = "Nota Fácil Caminhoneiro: emissão liberada de novo"
RECURSO_NEGADO = "Nota Fácil Caminhoneiro: recurso negado"
CERTIDOES = "Equipe: certidões do PES vencendo"
RASCUNHO_ANPD = "Equipe: rascunho da comunicação à ANPD"

_CONTA = '{{ rodape("Aviso sobre a sua conta. Ele sempre chega, mesmo com os outros avisos desligados.") }}'
_DA_CNTA = '{{ rodape("E-mail interno, só para os administradores da CNTA.") }}'
_VIAGEM = '{{ dados([["De", d.de], ["Para", d.para]]) }}'

MODELOS = {
	NOTA_PREPARADA: (
		"Nota pronta para você emitir: {{ d.origem }} a {{ d.destino }}",
		"""{{ previa(d.empresa ~ " preparou. Confira e emita.") }}
{{ titulo("Tem uma Nota esperando você emitir") }}
{{ texto(d.empresa ~ " preparou a nota do seu frete. Abra, confira os dados e emita. Entre com o seu CPF, mesmo que a nota seja do seu CNPJ.") }}
{{ dados([["De", d.de], ["Para", d.para], ["Quem preparou", d.empresa]]) }}
{{ botao("Conferir a Nota", d.url) }}
{{ depois("Ainda não tem conta? O cadastro começa pelo mesmo botão, com o seu CPF.") }}
{{ rodape(d.empresa ~ " informou este e-mail ao preparar a Nota.") }}""",
	),
	NOTA_DEVOLVIDA: (
		"Nota preparada devolvida: {{ d.origem }} a {{ d.destino }}",
		"""{{ previa("Corrija e mande de novo.") }}
{{ estado("aviso", "Devolvida") }}
{{ titulo("O TAC devolveu a Nota preparada") }}
{{ texto("Motivo: " ~ d.motivo) }}
"""
		+ _VIAGEM
		+ """
{{ botao("Corrigir a Nota", link("/emissor/preparadas")) }}
{{ depois("Corrija e mande de novo na tela Notas preparadas.") }}
{{ rodape("Você recebeu porque preparou esta Nota.") }}""",
	),
	TAC_TROCOU_A_CONTA: (
		"O TAC trocou a conta em que recebe",
		"""{{ previa("Confira com o TAC antes de pagar.") }}
{{ estado("aviso", "Confira antes de pagar") }}
{{ titulo("Mudou a conta que recebe o frete") }}
{{ texto("O MDF-e sai com a conta nova. Ligue para o TAC em um número que você já conhece e confirme antes de pagar.") }}
{{ dados([["De", d.de], ["Para", d.para], ["Conta anterior", d.antes], ["Conta nova", d.agora]]) }}
{{ botao("Ver a Nota preparada", link("/emissor/preparadas")) }}
{{ rodape("Você recebeu porque preparou esta Nota.") }}""",
	),
	ENCERRAR_MDFE: (
		"Encerre o MDF-e: {{ d.origem }} a {{ d.destino }}",
		"""{{ previa("A viagem acabou? Falta encerrar.") }}
{{ estado("aviso", "MDF-e aberto") }}
{{ titulo("Já descarregou? Encerre o MDF-e") }}
{% if d.chave_nff %}
{{ texto("O MDF-e desta viagem, feito na Nota Fiscal Fácil, pode estar aberto. Encerre na NFF e toque em Já encerrei na NFF, na Nota do app.") }}
{% else %}
{{ texto("O MDF-e desta viagem continua aberto. Abra a Nota no app e toque em Descarreguei.") }}
{% endif %}
{{ texto("Enquanto ele estiver aberto, a SEFAZ pode recusar o próximo MDF-e desta placa.") }}
{{ dados([["Viagem", d.origem ~ " a " ~ d.destino], ["Placa", d.placa]] + ([["Chave", d.chave_nff]] if d.chave_nff else [])) }}
{{ botao("Abrir a Nota", link("/emissor/" ~ (d.onde or "nota") ~ "?nome=" ~ d.nota)) }}
{{ depois("Ainda está na estrada? Encerre só depois de descarregar.") }}
{{ rodape("Você recebeu porque esta viagem é da sua Empresa." if d.da_empresa else "Para não receber este lembrete, desligue em Eu, no app.") }}""",
	),
	DOCUMENTOS: (
		"Documentos da viagem: {{ d.origem }} a {{ d.destino }}",
		"""{{ previa("Os PDFs estão em anexo.") }}
{{ titulo(d.motorista ~ ", aqui estão os documentos da viagem") }}
{{ texto("Baixe agora, antes de perder o sinal, e leve no celular durante a viagem. Mostre na fiscalização se pedirem.") }}
{{ anexos(d.documentos) }}
"""
		+ _VIAGEM
		+ """
{{ rodape("Quem emitiu a Nota mandou para você, como motorista da viagem.") }}""",
	),
	MOTORISTA_DESCARREGOU: (
		"Descarregou: {{ d.origem }} a {{ d.destino }}",
		"""{{ previa(d.motorista ~ " encerrou o MDF-e pelo app.") }}
{{ estado("ok", "MDF-e encerrado") }}
{{ titulo(d.motorista ~ " descarregou e encerrou o MDF-e") }}
{{ texto("A SEFAZ já registrou. " ~ ("Ainda falta encerrar " ~ d.faltam ~ " MDF-e desta viagem, de outro estado." if d.faltam else "A placa está livre para a próxima Nota.")) }}
{{ dados([["De", d.de], ["Para", d.para], ["Placa", d.placa], ["Motorista", d.motorista]]) }}
{{ botao("Abrir a Nota", link("/emissor/nota?nome=" ~ d.nota)) }}
{{ rodape("Você recebeu porque é Gestor da Empresa desta viagem.") }}""",
	),
	AVISO_DA_ANTT: (
		"Confira o RNTRC e o CIOT: {{ d.origem }} a {{ d.destino }}",
		"""{{ previa("A Nota foi emitida com um aviso da ANTT.") }}
{{ estado("aviso", "Aviso da ANTT") }}
{{ titulo("A viagem foi emitida com um aviso da ANTT") }}
{% for aviso in d.avisos %}{{ texto(aviso) }}{% endfor %}
{{ texto(d.multa) }}
{{ dados([["De", d.de], ["Para", d.para], ["Placa", d.placa]]) }}
{{ botao("Abrir a Nota", link("/emissor/nota?nome=" ~ d.nota)) }}
{{ rodape("Você recebeu porque é Gestor da Empresa desta viagem.") }}""",
	),
	SUSPENSA: (
		"A emissão das suas Notas foi suspensa",
		"""{{ previa("Veja o motivo e como recorrer.") }}
{{ estado("erro", "Suspensa") }}
{{ titulo("Você não pode emitir Notas por enquanto") }}
{{ texto(d.quem ~ " suspendeu a emissão das suas Notas. Motivo: " ~ d.motivo ~ ".") }}
{% if d.descricao %}{{ texto(d.descricao) }}{% endif %}
{{ dados([["Suspensa em", d.suspensa_em], ["Recorra até", d.recurso_ate]]) }}
{{ texto("Você pode recorrer no app, em Eu, Emissão suspensa. A plataforma responde em até 5 dias corridos depois do recurso.") }}
{% if d.vinculo_desfeito %}{{ texto("O seu vínculo com a CNTA foi desfeito na SVRS. Quando a emissão voltar, refaça o vínculo no PES e envie o arquivo novo.") }}{% endif %}
{% if d.certificado_apagado %}{{ texto("O seu certificado A1 guardado no app foi apagado. Revogue esse certificado na certificadora e envie um novo no app, em Certificado.") }}{% endif %}
{{ botao("Ver o motivo e recorrer", link("/emissor/documentos")) }}
{{ depois(d.liberados) }}
"""
		+ _CONTA,
	),
	VOLTOU: (
		"A emissão das suas Notas voltou",
		"""{{ previa("A emissão foi liberada de novo.") }}
{{ estado("ok", "Liberada") }}
{{ titulo("Você pode emitir Notas de novo") }}
{{ texto("A emissão das suas Notas foi liberada de novo.") }}
{% if d.vinculo_desfeito %}{{ texto("Antes de emitir, refaça o vínculo com a CNTA no PES e envie o arquivo de chaves novo.") }}{% endif %}
{% if d.certificado_apagado %}{{ texto("Antes de emitir, envie o certificado A1 novo no app, em Certificado.") }}{% endif %}
{{ botao("Abrir o app", link("/emissor/documentos")) }}
"""
		+ _CONTA,
	),
	RECURSO_NEGADO: (
		"O seu recurso foi negado",
		"""{{ previa("A suspensão da emissão continua.") }}
{{ estado("erro", "Recurso negado") }}
{{ titulo("A suspensão da emissão continua") }}
{{ texto("A plataforma manteve a suspensão da emissão. Fundamento: " ~ d.decisao) }}
{{ botao("Ver a decisão", link("/emissor/documentos")) }}
{{ depois(d.liberados) }}
"""
		+ _CONTA,
	),
	CERTIDOES: (
		"Certidões do PES perto de vencer",
		"""{{ previa("Renove no PES e cadastre a nova validade.") }}
{{ estado("aviso", "Certidões do PES") }}
{{ titulo("Renove as certidões da CNTA") }}
{{ texto("Estas certidões vencem em até 30 dias ou já venceram.") }}
{{ dados(d.certidoes) }}
{{ texto("Renove no PES e cadastre a nova validade no Desk.") }}
{{ botao("Abrir no Desk", link("/desk/certidao-do-pes")) }}
"""
		+ _DA_CNTA,
	),
	RASCUNHO_ANPD: (
		"Rascunho da comunicação à ANPD: comprometimento das chaves do PAA",
		"""{{ previa("Revise e complete antes de enviar.") }}
{{ estado("erro", "Incidente de segurança") }}
{{ titulo("Revise a comunicação à ANPD") }}
{{ texto(d.rascunho) }}
"""
		+ _DA_CNTA,
	),
}


def trajeto(doc):
	return {
		"origem": doc.origem_municipio, "destino": doc.destino_municipio,
		"de": f"{doc.origem_municipio}, {doc.origem_uf}", "para": f"{doc.destino_municipio}, {doc.destino_uf}",
	}  # fmt: skip
