"""O texto padrão dos e-mails do Núcleo: {nome do Email Template: (assunto, corpo)}. Veja rota.nucleo.correio.

Mudar aqui muda o Desk no próximo migrate, menos o modelo que alguém editou lá: `semear`.
"""

CODIGO = "Nota Fácil Caminhoneiro: código para entrar"
CODIGO_APARELHO = "Nota Fácil Caminhoneiro: código para outro aparelho"
CONVITE = "Nota Fácil Caminhoneiro: convite para a equipe"
CONVITE_DO_MOTORISTA = "Nota Fácil Caminhoneiro: convite do motorista"
CNTA_ABRIU = "Nota Fácil Caminhoneiro: caminho da CNTA abriu"
CONFIRMAR_A1 = "Nota Fácil Caminhoneiro: confirmar o A1 da certificadora"
A1_VENCENDO = "Nota Fácil Caminhoneiro: certificado vencendo"
A1_VENCIDO = "Nota Fácil Caminhoneiro: certificado vencido"
A1_REVOGADO = "Nota Fácil Caminhoneiro: certificado revogado"
TESTE_ACABANDO = "Nota Fácil Caminhoneiro: teste grátis acabando"
PLANO_ATRASADO = "Nota Fácil Caminhoneiro: plano atrasado"
COBRANCA_NOVA = "Nota Fácil Caminhoneiro: cobrança nova"
DEVOLUCAO_DO_BOLETO = "Nota Fácil Caminhoneiro: devolução do boleto"
PAGAMENTO_RECEBIDO = "Nota Fácil Caminhoneiro: pagamento recebido"
PRIMEIRO_APARELHO = "Nota Fácil Caminhoneiro: primeiro aparelho"
OUTRO_APARELHO = "Nota Fácil Caminhoneiro: outro aparelho"
CNPJ_EM_OUTRA_CONTA = "Nota Fácil Caminhoneiro: CNPJ em outra conta"
CONTA_RETOMADA = "Nota Fácil Caminhoneiro: conta passou para o dono do CPF"
VINCULO_ATIVO = "Nota Fácil Caminhoneiro: vínculo com a CNTA ativo"
VINCULO_DESFEITO = "Nota Fácil Caminhoneiro: vínculo com a CNTA desfeito"
CHAVES_NAO_CONFEREM = "Nota Fácil Caminhoneiro: arquivo de chaves não conferiu"
ALERTA = "Equipe: alerta"
ALERTA_RESOLVIDO = "Equipe: alerta resolvido"
USO_ACIMA = "Equipe: uso acima do normal"
AVISO = "Aviso do app"  # o do assunto e texto já prontos, sem modelo próprio
# Os do Frete: o assunto e o texto vêm do aviso, e o tipo dele escolhe um dos cinco (rota.nucleo.avisos.MODELO).
TAREFA = "Aviso do Frete: tarefa"
ANDAMENTO = "Aviso do Frete: andamento"
DINHEIRO = "Aviso do Frete: dinheiro"
SEGURANCA = "Aviso do Frete: segurança"
DECISAO = "Aviso do Frete: decisão"

_SEGURANCA = '{{ rodape("Aviso de segurança da sua conta. Ele sempre chega, mesmo com os outros avisos desligados.") }}'
_DO_CERTIFICADO = '{{ rodape("Você recebeu porque este certificado está na sua conta.") }}'
_DO_PLANO = '{{ rodape("Você recebeu porque é responsável pelo plano desta conta.") }}'
_DA_EQUIPE = '{{ rodape("E-mail interno, só para quem está em Destino dos alertas.") }}'
_CHAMADO = '{{ botao("Não fui eu: abrir um chamado", link("/emissor/chamados")) }}'


def _do_frete(estado=""):
	return (
		"{{ d.assunto }}",
		'{{ marca(d.marca) }}\n{{ previa(d.texto.splitlines() | first) }}\n'
		+ estado
		+ """{{ titulo(d.assunto) }}
{{ texto(d.texto) }}
{{ botao(d.botao, link("/emissor/" ~ d.tela)) }}
{% if d.convidado %}{{ rodape("Você recebeu porque alguém informou este e-mail no app.") }}
{% elif d.fixo %}{{ rodape("Este aviso sempre chega, mesmo com os outros avisos desligados.") }}
{% else %}{{ rodape("Você escolhe no app quais avisos recebe por e-mail.") }}{% endif %}""",
	)


MODELOS = {
	TAREFA: _do_frete(),
	ANDAMENTO: _do_frete('{{ estado("info", "Andamento do Frete") }}\n'),
	DINHEIRO: _do_frete('{{ estado("info", "Pagamento") }}\n'),
	SEGURANCA: _do_frete('{{ estado("aviso", "Segurança da conta") }}\n'),
	DECISAO: _do_frete('{{ estado("info", "Leia com atenção") }}\n'),
	AVISO: (
		"{{ d.assunto }}",
		"""{{ previa(d.texto.splitlines() | first) }}
{{ titulo(d.assunto) }}
{{ texto(d.texto) }}
{{ rodape("Você recebeu porque tem conta no app ou alguém convidou você.") }}""",
	),
	CODIGO: (
		"{{ d.codigo }} é o seu código para entrar",
		"""{{ previa("Vale por " ~ d.minutos ~ " minutos e só uma vez.") }}
{{ titulo("Seu código para entrar") }}
{{ texto("Digite este código no app. Ele vale por " ~ d.minutos ~ " minutos e só uma vez.") }}
{{ codigo(d.codigo) }}
{{ depois("Não pediu? Ignore este e-mail. Ninguém da nossa equipe pede este código.") }}
{{ rodape("Você recebeu porque alguém digitou o seu CPF na tela Entrar.") }}""",
	),
	CODIGO_APARELHO: (
		"{{ d.codigo }} é o seu código para emitir em outro aparelho",
		"""{{ previa("Só digite se foi você que pediu.") }}
{{ estado("aviso", "Confira antes de usar") }}
{{ titulo("Outro aparelho quer emitir as suas Notas") }}
{{ texto("Se é você, digite este código no aparelho que pediu. Ele vale por " ~ d.minutos ~ " minutos, só uma vez, e não serve para entrar.") }}
{{ codigo(d.codigo) }}
{{ depois("Não foi você? Alguém entrou na sua conta com este e-mail. Troque a senha do e-mail e não conte este código a ninguém.") }}
"""
		+ _SEGURANCA,
	),
	CONVITE: (
		"Convite da {{ d.empresa }} para a equipe",
		"""{{ previa("Entre com o seu CPF e aceite o convite.") }}
{{ titulo(d.empresa ~ " convidou você para a equipe") }}
{{ texto("Entre no app com o seu CPF, no aparelho de onde você vai trabalhar. Se o app pedir um código para aceitar o convite, digite este. Ele vale por " ~ d.dias ~ " dias e só uma vez, e não serve para entrar.") }}
{{ codigo(d.codigo) }}
{{ botao("Ver o convite", link("/emissor/entrar")) }}
{% if d.regra %}{{ depois(d.regra) }}{% endif %}
{{ rodape(d.empresa ~ " convidou o seu CPF para a equipe.") }}""",
	),
	CONVITE_DO_MOTORISTA: (
		"Convite da {{ d.empresa }}: as suas viagens no app",
		"""{{ previa("Entre com o seu CPF e aceite o convite.") }}
{{ titulo(d.motorista ~ ", a " ~ d.empresa ~ " convidou você para o app") }}
{{ texto("No app, você vê as viagens em que dirige, baixa os documentos e avisa que descarregou. Entre com o seu CPF, no celular que vai com você. Se o app pedir um código para aceitar o convite, digite este. Ele vale por " ~ d.dias ~ " dias e só uma vez, e não serve para entrar.") }}
{{ codigo(d.codigo) }}
{{ botao("Ver o convite", link("/emissor/entrar")) }}
{{ rodape(d.empresa ~ " cadastrou você como motorista da frota. Usar o app é opcional.") }}""",
	),
	CNTA_ABRIU: (
		"O caminho da CNTA abriu",
		"""{{ previa("Você já pode terminar o seu cadastro.") }}
{{ estado("ok", "Aberto") }}
{{ titulo("O cadastro para emitir pela CNTA já está aberto") }}
{{ texto("Entre no app para terminar o seu cadastro.") }}
{{ botao("Terminar o cadastro", link("/emissor/entrar")) }}
{{ rodape("Você deixou este e-mail no app para saber quando o caminho da CNTA abrisse.") }}""",
	),
	CONFIRMAR_A1: (
		"Confirme o certificado A1 até {{ d.ate }}",
		"""{{ previa("Depois disso, ele é apagado.") }}
{{ estado("aviso", "Confirme até " ~ d.ate) }}
{{ titulo("A certificadora mandou o seu certificado") }}
{{ texto("Confirme no app para usar, com a senha do certificado. Depois de " ~ d.ate ~ ", ele é apagado e a certificadora precisa enviar de novo.") }}
{{ dados([["Certificadora", d.certificadora], ["CNPJ", d.cnpj], ["Confirme até", d.ate]]) }}
{{ botao("Confirmar o certificado", link("/emissor/documentos")) }}
{{ rodape("A certificadora enviou este certificado para o seu CPF.") }}""",
	),
	A1_VENCENDO: (
		"Seu certificado A1 vence em {{ d.dias }} dias",
		"""{{ previa("Renove até " ~ d.validade ~ " para não parar de emitir.") }}
{{ estado("aviso", "Vence em " ~ d.dias ~ " dias") }}
{{ titulo("Renove o seu certificado até " ~ d.validade) }}
{{ texto("Depois dessa data, você não emite mais Notas. Renove na certificadora e envie o arquivo novo no app.") }}
{{ dados([["Vence em", d.validade]]) }}
{{ botao("Enviar o certificado novo", link("/emissor/documentos")) }}
"""
		+ _DO_CERTIFICADO,
	),
	A1_VENCIDO: (
		"Seu certificado A1 venceu",
		"""{{ previa("Envie um novo para voltar a emitir.") }}
{{ estado("erro", "Vencido") }}
{{ titulo("O seu certificado venceu em " ~ d.validade) }}
{{ texto("Você não emite Notas até trocar. Renove na certificadora e envie o arquivo novo no app, em Certificado.") }}
{{ dados([["Venceu em", d.validade]]) }}
{{ botao("Enviar o certificado novo", link("/emissor/documentos")) }}
"""
		+ _DO_CERTIFICADO,
	),
	A1_REVOGADO: (
		"Seu certificado A1 foi revogado",
		"""{{ previa("Envie um novo para voltar a emitir.") }}
{{ estado("erro", "Revogado") }}
{{ titulo("A certificadora revogou o seu certificado") }}
{{ texto("Você não emite Notas com ele. Envie um certificado novo no app, em Certificado, para voltar a emitir.") }}
{{ botao("Enviar o certificado novo", link("/emissor/documentos")) }}
{{ depois("Não pediu a revogação? Fale com a certificadora.") }}
"""
		+ _DO_CERTIFICADO,
	),
	TESTE_ACABANDO: (
		"Seu teste grátis acaba em {{ d.ate }}",
		"""{{ previa("Assine para continuar emitindo.") }}
{{ estado("info", "Teste grátis") }}
{{ titulo("Seu teste grátis acaba em " ~ d.ate) }}
{{ texto("Para continuar emitindo depois dessa data, assine o plano. Você vê o preço no app antes de assinar.") }}
{{ botao("Ver o plano", link("/emissor/plano")) }}
{{ depois("Sem plano, você ainda encerra MDF-e, cancela e baixa o que já emitiu.") }}
"""
		+ _DO_PLANO,
	),
	PLANO_ATRASADO: (
		"O pagamento do plano está atrasado",
		"""{{ previa("Pague até " ~ d.ate ~ " para não parar de emitir.") }}
{{ estado("erro", "Atrasado") }}
{{ titulo("Pague o plano até " ~ d.ate) }}
{{ texto("A cobrança do plano que venceu em " ~ d.vencimento ~ " ainda não foi paga. Pague na tela Plano para não parar de emitir.") }}
{{ dados([["Venceu em", d.vencimento], ["Pague até", d.ate]]) }}
{{ botao("Pagar o plano", link("/emissor/plano")) }}
{{ depois("Encerrar MDF-e, cancelar e baixar o que você já emitiu continuam liberados.") }}
"""
		+ _DO_PLANO,
	),
	COBRANCA_NOVA: (
		"Cobrança do plano: {{ d.valor }}, vence em {{ d.vencimento }}",
		"""{{ previa("Pague até " ~ d.vencimento ~ " no app.") }}
{{ estado("info", "Vence em " ~ d.vencimento) }}
{{ titulo("Chegou a cobrança do seu plano") }}
{{ valor(d.valor) }}
{{ texto("Pague até " ~ d.vencimento ~ " por Pix, boleto ou cartão. O boleto não é confirmado na hora: não deixe para o último dia.") }}
{{ botao("Pagar o plano", link("/emissor/plano")) }}
{{ depois("Já pagou? Não precisa fazer nada. Avisamos quando o pagamento for confirmado.") }}
"""
		+ _DO_PLANO,
	),
	DEVOLUCAO_DO_BOLETO: (
		"Falta a sua conta para devolver {{ d.valor }}",
		"""{{ previa("Informe a conta que recebe a devolução.") }}
{{ estado("aviso", "Falta um passo seu") }}
{{ titulo("Diga em que conta devolver o boleto") }}
{{ valor(d.valor) }}
{{ texto("Você cancelou o plano dentro do prazo, e o valor volta para você. Como foi pago por boleto, a devolução só começa depois que você informar a sua conta na página do Asaas, a empresa que recebe os pagamentos.") }}
{{ botao("Informar a minha conta", d.link) }}
"""
		+ _DO_PLANO,
	),
	PAGAMENTO_RECEBIDO: (
		"Pagamento do plano recebido: {{ d.valor }}",
		"""{{ previa("O seu plano está em dia.") }}
{{ estado("ok", "Pago") }}
{{ titulo("Recebemos o seu pagamento") }}
{{ valor(d.valor) }}
{{ dados([["Pago em", d.pago_em]] + ([["Plano vale até", d.cobre_ate]] if d.cobre_ate else [])) }}
{{ botao("Ver o plano", link("/emissor/plano")) }}
"""
		+ _DO_PLANO,
	),
	PRIMEIRO_APARELHO: (
		"Um aparelho passou a emitir pela sua conta",
		"""{{ previa("Se não foi você, aja agora.") }}
{{ estado("aviso", "Segurança") }}
{{ titulo("Um aparelho agora emite as suas Notas") }}
{{ texto("Ele passou a emitir pela sua conta no Nota Fácil Caminhoneiro.") }}
{{ dados([["Quando", d.quando], ["Aparelho", d.aparelho]]) }}
"""
		+ _CHAMADO
		+ '\n{{ depois("Foi você? Não precisa fazer nada.") }}\n'
		+ _SEGURANCA,
	),
	OUTRO_APARELHO: (
		"{{ 'Sua conta passou para outro aparelho' if d.trocou else 'Um aparelho passou a emitir pela sua conta' }}",
		"""{{ previa("Se não foi você, aja agora.") }}
{{ estado("aviso", "Segurança") }}
{{ titulo("Outro aparelho emite pela sua conta") }}
{% if d.prova == "certificado" %}
{{ texto("O seu certificado foi enviado de outro aparelho, que agora emite pela sua conta. O que emitia antes por esse app saiu da conta. Para ver as Notas nele, entre de novo.") }}
{% elif d.prova == "arquivo de chaves" %}
{{ texto("O seu arquivo de chaves do PES foi enviado de outro aparelho, que agora emite pela sua conta. O que emitia antes por esse app saiu da conta. Para ver as Notas nele, entre de novo.") }}
{% else %}
{{ texto("A troca foi feita com o código enviado a este e-mail" ~ (" e o seu PIN" if d.prova == "código e PIN" else "") ~ ". O que emitia antes por esse app, se havia, saiu da conta. Para ver as Notas nele, entre de novo.") }}
{% endif %}
{{ dados([["Quando", d.quando], ["Aparelho", d.aparelho]]) }}
{% if d.prova == "certificado" %}
{{ texto("Não foi você? Abra um chamado no app e revogue o certificado na certificadora.") }}
{% elif d.prova == "arquivo de chaves" %}
{{ texto("Não foi você? Abra um chamado no app e refaça o vínculo com a CNTA no PES.") }}
{% else %}
{{ texto("Não foi você? Troque a senha deste e-mail. Depois, no app, em Aparelho que emite, envie de novo o certificado A1" ~ (" ou o arquivo de chaves" if d.cnta else "") ~ ", e abra um chamado no app.") }}
{% endif %}
"""
		+ _CHAMADO
		+ '\n{{ depois("Foi você? Não precisa fazer nada.") }}\n'
		+ _SEGURANCA,
	),
	CNPJ_EM_OUTRA_CONTA: (
		"O CNPJ {{ d.cnpj }} passou para outra conta",
		"""{{ previa("Se não foi você, abra um chamado.") }}
{{ estado("aviso", "Segurança") }}
{{ titulo("O seu CNPJ passou para outra conta") }}
{{ texto("Um certificado válido deste CNPJ foi enviado de outra conta, que agora emite por ele. Esta conta e os aparelhos dela não emitem mais por esse CNPJ.") }}
{{ dados([["CNPJ", d.cnpj], ["Quando", d.quando]]) }}
"""
		+ _CHAMADO
		+ "\n"
		+ _SEGURANCA,
	),
	CONTA_RETOMADA: (
		"A sua conta passou para o dono do CPF",
		"""{{ previa("Este e-mail não entra mais nesta conta.") }}
{{ estado("aviso", "Segurança") }}
{{ titulo("A conta passou para o dono do CPF") }}
{{ texto("O dono do CPF provou com o " ~ d.prova ~ " que a conta é dele e trocou o e-mail de acesso. Este e-mail não recebe mais os códigos, e as sessões e os aparelhos ligados a ele foram desconectados.") }}
{{ dados([["Quando", d.quando]]) }}
{{ texto("O CPF é seu? Retome a conta na tela Entrar, em \\"Esse e-mail não é meu\\", com o seu certificado A1" ~ (" ou o arquivo de chaves do PES" if d.cnta else "") ~ ".") }}
{{ botao("Retomar a conta", link("/emissor/entrar")) }}
"""
		+ _SEGURANCA,
	),
	VINCULO_ATIVO: (
		"O seu vínculo com a CNTA está ativo",
		"""{{ previa("Você já pode emitir pelo app.") }}
{{ estado("ok", "Vínculo ativo") }}
{{ titulo("Você já pode emitir") }}
{{ texto("A SVRS confirmou o seu vínculo com a CNTA. Você já pode emitir pelo app.") }}
{{ botao("Criar uma Nota", link("/emissor/nota")) }}
{{ rodape("Você recebeu porque enviou o arquivo de chaves do PES no app.") }}""",
	),
	VINCULO_DESFEITO: (
		"O seu vínculo com a CNTA foi desfeito",
		"""{{ previa("Refaça o vínculo no PES para voltar a emitir.") }}
{{ estado("erro", "Vínculo desfeito") }}
{{ titulo("O seu vínculo com a CNTA foi desfeito") }}
{{ texto("O vínculo foi desfeito na SVRS e você não emite até refazer. Refaça o vínculo no PES e envie o arquivo novo.") }}
{{ botao("Enviar o arquivo novo", link("/emissor/documentos")) }}
{{ depois("Não foi você que desfez? Abra um chamado no app.") }}
"""
		+ _SEGURANCA,
	),
	CHAVES_NAO_CONFEREM: (
		"O arquivo de chaves não conferiu",
		"""{{ previa("Baixe de novo no PES e envie outra vez.") }}
{{ estado("erro", "Não conferiu") }}
{{ titulo("Envie de novo o arquivo de chaves") }}
{{ texto("O arquivo enviado não é o que a SVRS tem para o seu CPF. Baixe de novo no PES o arquivo de chaves do vínculo mais recente e envie no app.") }}
{{ botao("Enviar o arquivo", link("/emissor/documentos")) }}
{{ depois("Acabou de refazer o vínculo? Espere alguns minutos e envie de novo.") }}
"""
		+ _SEGURANCA,
	),
	ALERTA: (
		"Alerta: {{ d.alvo }}",
		"""{{ previa("Alerta interno.") }}
{{ estado("erro", "Alerta aberto") }}
{{ titulo(d.alvo) }}
{{ texto(d.motivo) }}
{{ dados([["Desde", d.quando]]) }}
{{ botao("Abrir no Desk", link("/desk/alerta")) }}
{{ depois("O aviso de volta ao normal chega neste mesmo e-mail.") }}
"""
		+ _DA_EQUIPE,
	),
	ALERTA_RESOLVIDO: (
		"Resolvido: {{ d.alvo }}",
		"""{{ previa("Voltou ao normal.") }}
{{ estado("ok", "Resolvido") }}
{{ titulo(d.alvo) }}
{{ texto("Voltou ao normal.") }}
{{ dados([["Desde", d.quando]]) }}
{{ botao("Abrir no Desk", link("/desk/alerta")) }}
"""
		+ _DA_EQUIPE,
	),
	USO_ACIMA: (
		"Uso acima do normal num plano",
		"""{{ previa(d.notas ~ " CT-e em 30 dias.") }}
{{ estado("aviso", "Uso acima do normal") }}
{{ titulo("Converse antes de virar abuso") }}
{{ texto("Este plano autorizou mais CT-e do que o normal para os veículos que tem.") }}
{{ dados([["CT-e em 30 dias", d.notas], ["Veículos de tração", d.veiculos]]) }}
{{ botao("Abrir a assinatura", link("/desk/assinatura/" ~ d.assinatura)) }}
"""
		+ _DA_EQUIPE,
	),
}
