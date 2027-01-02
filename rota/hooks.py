app_name = "rota"
app_title = "Nota Fácil Caminhoneiro"
app_publisher = "Nota Fácil Caminhoneiro"
app_description = "Emissor, Frete e cadastros comuns (Núcleo)"
app_license = "Proprietária"
app_logo_url = "/emissor/fechou-nota.svg"  # front/public, servido pelo rota/web.py (o bench não liga /assets/rota)
# O Desktop (/desk) mostra um ícone por app; os grupos ficam no menu lateral. Sem "route", o ícone abre
# o primeiro grupo que a pessoa pode ver (o Contador cai nos Tributos).
add_to_apps_screen = [{"name": app_name, "logo": app_logo_url, "title": app_title}]

# CPF, CNPJ, placa, telefone e chave no formato do Brasil nas listas e nos campos só de leitura do Desk.
app_include_js = ["/emissor/formatos-no-desk.js"]
boot_session = "rota.emissor.desk.menu"

# Tela web do Emissor (Expo exportado para web) em /emissor, na mesma origem do Desk.
page_renderer = ["rota.web.TelaEmissor", "rota.web.PaginaLegal"]
# Quem digita só o endereço cai no app, não no login do Desk. 302: o navegador não guarda para sempre.
website_redirects = [{"source": "/", "target": "/emissor", "redirect_http_status": 302}]

# Fecha o Hash do Dia do Evento de Auditoria de cada dia já terminado (issue #38).
# Confere vencimento (avisos 30, 15 e 7 dias antes) e revogação de cada certificado A1 (#82).
# Lê o DFeDistPAA a cada minuto; o próprio job espera 3 minutos depois de 117 (#62).
scheduler_events = {
	"daily": [
		"rota.nucleo.auditoria.fechar_dias",
		"rota.nucleo.auditoria.apagar_dados_vencidos",  # quem, IP, aparelho e o que mudou, no prazo do tipo (#72c)
		"rota.nucleo.certificado.conferir_certificados",
		"rota.nucleo.plano.diario",
		"rota.nucleo.parceiro.apagar_nao_confirmados",  # do parceiro, sem confirmar em 7 dias (#84)
		"rota.emissor.vigia_do_icms.avisar_vencimentos",  # alíquota e isenção a 30 dias de vencer
		"rota.emissor.painel.avisar_certidoes",  # certidão do PES a 30 dias de vencer (#70)
		"rota.emissor.homologacao.emissao_diaria",  # só no ambiente Homologação: emite, cancela e alerta se falhar (#55)
		"rota.nucleo.trilha.copiar_do_dia",  # log do Traefik no bucket travado por 6 meses (#73)
		"rota.nucleo.trilha.limpar",  # Codigo de Acesso (CPF, e-mail e IP) depois dos 6 meses (#73)
	],
	"cron": {
		"* * * * *": [
			"rota.nucleo.vinculo_paa.ler_dfedistpaa",
			"rota.emissor.emissao.reenviar_pendentes",  # autorizador fora: reenvio com intervalo crescente (#59)
			"rota.emissor.liberacao.contas_a_decidir",  # MEI ou Empresa, quando a Receita não respondeu na hora
			"rota.emissor.liberacao.inscricoes_que_faltam",  # a inscrição estadual que nenhuma consulta trouxe ainda
		],
		"*/5 * * * *": [
			"rota.emissor.guarda.guardar_pendentes",  # XML autorizado guardado no dia (#67)
			"rota.nucleo.alertas.conferir",  # fronteira fora do ar e taxa de rejeição (#73)
		],
		"20 3 * * *": ["rota.nucleo.fontes.madrugada"],  # bancos, NCM, INSS, avisos dos órgãos: só as que venceram
		"0 8 * * *": ["rota.emissor.eventos.lembrar_encerrar"],  # MDF-e aberto no 1º e no 3º dia (#61)
	},
	"hourly": [
		"rota.emissor.ciot.transmitir",  # CIOT em contingência (168 horas, regra B96 da ANTT)
		"rota.emissor.ocr.apagar_vencidas",  # foto da DANFE não fica mais de 24 horas (#69)
	],
}

# Sessão curta do admin da CNTA (#70).
on_session_creation = ["rota.emissor.painel.sessao_curta"]

# O do Frappe deixa adivinhar campo escondido pelo filtro (#94b), e o formulário do Desk devolve o histórico cru (B1).
override_whitelisted_methods = {
	"frappe.client.get": "rota.nucleo.api_generica.get",
	# Quem entra em cada sala do socket.io: a de um DocType inteiro conta a todos o que cada um grava.
	"frappe.realtime.has_permission": "rota.nucleo.isolamento.pode_ouvir",
	**{
		f"frappe.desk.form.{metodo}": f"rota.nucleo.api_generica.{metodo.split('.')[1]}"
		for metodo in (
			"load.getdoc", "load.get_docinfo", "load.get_communications", "load.get_filtered_attachments",
			"load.get_user_info_for_viewers", "activity.get_activity_timeline", "activity.get_more_email_activities",
			"activity.get_more_milestone_activities", "save.savedocs", "save.cancel", "save.discard",
			"document_follow.update_follow", "document_follow.follow_document",
		)
	},
}  # fmt: skip

# Adaptadores de cada fronteira, por ambiente (#75). O Simulado é obrigatório e é o falso dos testes;
# ambiente sem classe vira pendência na Configuração do Emissor. Roteiro em pesquisa/adaptadores.md.
# Uma linha de "próxima resposta" por simulador na Configuração do Emissor.
# O A1 como Tipo de Certificado aceito, se não houver nenhum.
after_install = [
	"rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor.linhas_dos_simuladores",
	"rota.nucleo.certificado.tipos_padrao",
	"rota.emissor.nfse.enderecos_padrao",  # os endereços do Emissor Nacional que os manuais publicam
	"rota.emissor.dfedistpaa.enderecos_padrao",  # o endereço de produção do PAA da SVRS (MOPAA v1.02)
	"rota.nucleo.fontes.carga_inicial",  # as listas oficiais que vão no app, sem depender da internet
	"rota.nucleo.doctype.seguradora.seguradora.semear",  # as que o app oferece pelo nome; as mudadas no Desk ficam como estão
	"rota.nucleo.certificado.raizes_padrao",  # as raízes da ICP-Brasil do ITI, se não houver nenhuma
	"rota.nucleo.doctype.caminhoneiro.caminhoneiro.papel_e_isolamento",
	"rota.nucleo.empresa.papel",
	"rota.emissor.autorizadores.semear",
	"rota.emissor.liberacao.semear",
	"rota.emissor.doctype.aliquota_de_icms.aliquota_de_icms.papel_e_ufs",
	"rota.emissor.doctype.icms_do_autonomo.icms_do_autonomo.semear",
	"rota.emissor.doctype.descontos_do_autonomo.descontos_do_autonomo.semear",
	"rota.emissor.painel.papel",  # Admin da CNTA: Desk com segundo fator (#70)
	"rota.nucleo.trilha.semear",
	"rota.nucleo.doctype.texto_legal.texto_legal.semear",  # os rascunhos dos textos legais que faltam
	"rota.nucleo.correio.semear",  # os modelos de e-mail; os editados no Desk ficam como estão
	"rota.emissor.visao_geral.bloco",  # a lista "O que falta para produção" da Visão geral (#77)
]
after_migrate = after_install
# O texto padrão de cada e-mail que o app manda, por nome do Email Template (rota.nucleo.correio).
rota_modelos_de_email = ["rota.nucleo.modelos_de_email.MODELOS", "rota.emissor.modelos_de_email.MODELOS"]
# Tudo o que vem de um órgão oficial e muda com o tempo; cada módulo declara as suas (rota.nucleo.fontes).
rota_fontes_oficiais = [
	"rota.nucleo.listas.FONTES",
	"rota.nucleo.doctype.tabela_do_rntrc.tabela_do_rntrc.FONTES",
	"rota.emissor.doctype.descontos_do_autonomo.tabela_oficial.FONTES",
	"rota.emissor.avisos_oficiais.FONTES",
	"rota.emissor.vigia_do_icms.FONTES",
]
# O menu do Desk é um só, o do Emissor, com os grupos de todos os módulos (#77).
code_only_modules = {"Nucleo": ["Emissor"]}
# Hash do usuário em cada resposta, gravado pelo Traefik com IP, porta e hora (Marco Civil, #73).
after_request = ["rota.nucleo.trilha.cabecalho", "rota.nucleo.entrar.visitante_sem_cookie", "rota.nucleo.entrar.sem_sessao"]
# Pendências de produção que moram fora do Núcleo: a Configuração do Emissor só as chama (Nucleo < Emissor).
rota_pendencias_de_producao = [
	"rota.emissor.doctype.aliquota_de_icms.aliquota_de_icms.ufs_sem_aliquota",
	"rota.emissor.doctype.icms_do_autonomo.icms_do_autonomo.pendencias",
	"rota.emissor.doctype.descontos_do_autonomo.descontos_do_autonomo.pendencias",
	"rota.emissor.liberacao.ufs_sem_passo_conferido",
	"rota.emissor.ocr.pendencias",
	"rota.nucleo.doctype.operadora_do_app.operadora_do_app.pendencias",
	"rota.nucleo.doctype.texto_legal.texto_legal.pendencias",
	"rota.nucleo.plano.asaas.pendencias_de_producao",
]
# Veículo de tração novo ou removido muda o valor do plano na cobrança seguinte (#90).
# O admin da CNTA vê e abre só as suspensões do PAA (#71).
# A Nota só aparece para o Caminhoneiro ou a equipe da Empresa dela, também sem User Permission nenhuma (ADR 0004).
permission_query_conditions = {
	"Nota": "rota.nucleo.isolamento.consulta",
	"Suspensao do Emitente": "rota.emissor.suspensao.consulta",
}
has_permission = {"Nota": "rota.nucleo.isolamento.pode", "Suspensao do Emitente": "rota.emissor.suspensao.pode"}
doc_events = {
	# Logs do Frappe com IP ou dado de acesso em no máximo 180 dias (#72).
	"Log Settings": {"validate": "rota.nucleo.trilha.prazo_dos_logs"},
	"User": {
		"before_validate": [
			"rota.emissor.doctype.aliquota_de_icms.aliquota_de_icms.perfil_do_contador",
			"rota.emissor.painel.so_papel_proprio",
		]
	},
	"Veiculo": {
		"after_insert": ["rota.nucleo.plano.ao_mudar_veiculo", "rota.emissor.notas.entrou_no_cadastro", "rota.emissor.antt.frota_mudou"],
		"on_update": "rota.nucleo.plano.ao_mudar_veiculo",
		"on_trash": "rota.emissor.notas.saiu_da_frota",
		"after_delete": ["rota.nucleo.plano.ao_mudar_veiculo", "rota.emissor.antt.frota_mudou"],
	},
	"Motorista": {"on_trash": "rota.emissor.notas.saiu_da_frota"},
}
rota_adaptadores = {
	"email": {
		"Simulado": "rota.nucleo.correio.EmailSimulado",
		"Homologação": "rota.nucleo.correio.EmailFrappe",
		"Produção": "rota.nucleo.correio.EmailFrappe",
	},
	"cifra": {
		"Simulado": "rota.nucleo.cifra.CifraLocal",
		"Homologação": "rota.nucleo.cifra.CifraVault",
		"Produção": "rota.nucleo.cifra.CifraVault",
	},
	"revogacao": {
		"Simulado": "rota.nucleo.revogacao.Simulado",
		"Homologação": "rota.nucleo.revogacao.LCR",
		"Produção": "rota.nucleo.revogacao.LCR",
	},
	"autorizador_cte": {
		"Simulado": "rota.emissor.autorizadores.SimuladoCTe",
		"Homologação": "rota.emissor.autorizadores.AutorizadorCTe",
		"Produção": "rota.emissor.autorizadores.AutorizadorCTe",
	},
	"autorizador_mdfe": {
		"Simulado": "rota.emissor.autorizadores.SimuladoMDFe",
		"Homologação": "rota.emissor.autorizadores.AutorizadorMDFe",
		"Produção": "rota.emissor.autorizadores.AutorizadorMDFe",
	},
	"asaas": {
		"Simulado": "rota.nucleo.plano.asaas.Simulado",
		"Homologação": "rota.nucleo.plano.asaas.AsaasDeTestes",
		"Produção": "rota.nucleo.plano.asaas.Asaas",
	},
	# Guarda legal do XML e do Hash do Dia, com bloqueio de apagar (#67).
	"armazenamento": {
		"Simulado": "rota.nucleo.armazenamento.Simulado",
		"Homologação": "rota.nucleo.armazenamento.ObjectStorage",
		"Produção": "rota.nucleo.armazenamento.ObjectStorage",
	},
	# Cópia diária da trilha do Marco Civil, noutro bucket, travado por 6 meses (#73).
	"trilha": {
		"Simulado": "rota.nucleo.trilha.Simulado",
		"Homologação": "rota.nucleo.trilha.BucketDaTrilha",
		"Produção": "rota.nucleo.trilha.BucketDaTrilha",
	},
	"helpdesk": {
		"Simulado": "rota.nucleo.helpdesk.Simulado",
		"Homologação": "rota.nucleo.helpdesk.HelpdeskFrappe",
		"Produção": "rota.nucleo.helpdesk.HelpdeskFrappe",
	},
	# A conta Meta (WhatsApp Business) e o número dedicado vêm da Configuração; desligado de início (#76).
	"whatsapp": {
		"Simulado": "rota.nucleo.whatsapp.Simulado",
		"Homologação": "rota.nucleo.whatsapp.CloudApi",
		"Produção": "rota.nucleo.whatsapp.CloudApi",
	},
	# DFeDistPAA e DFeManSitPAA da SVRS com o e-CNPJ da CNTA (#62, #64b); o endereço de homologação não é publicado.
	"dfedistpaa": {
		"Simulado": "rota.nucleo.vinculo_paa.Simulado",
		"Homologação": "rota.emissor.dfedistpaa.DFeDistPAA",
		"Produção": "rota.emissor.dfedistpaa.DFeDistPAA",
	},
	# O MDF-e da transportadora na subcontratação (#86); liga e desliga em busca_mdfe_ativa.
	"distribuicao_mdfe": {
		"Simulado": "rota.emissor.subcontratacao.SimuladoDistribuicao",
		"Homologação": "rota.emissor.subcontratacao.DistribuicaoMDFe",
		"Produção": "rota.emissor.subcontratacao.DistribuicaoMDFe",
	},
	# Consulta de cadastro da SEFAZ (indCredCTe) para o teste do CNPJ por estado (#83), com o A1 do próprio Emitente.
	"consulta_cadastro": {
		"Simulado": "rota.emissor.liberacao.SimuladoCadastro",
		"Homologação": "rota.emissor.liberacao.ConsultaCadastro",
		"Produção": "rota.emissor.liberacao.ConsultaCadastro",
	},
	# O RNTRC e o CIOT digitado conferidos na ANTT antes de emitir, com o A1 do Emitente.
	"conferencia_antt": {
		"Simulado": "rota.emissor.antt.Simulado",
		"Homologação": "rota.emissor.antt.ANTT",
		"Produção": "rota.emissor.antt.ANTT",
	},
	# Endereço pelo CEP e empresa pelo CNPJ, para a pessoa não digitar o que é público.
	"consulta": {
		"Simulado": "rota.nucleo.consulta.Simulado",
		"Homologação": "rota.nucleo.consulta.BrasilAPI",
		"Produção": "rota.nucleo.consulta.BrasilAPI",
	},
	# Foto ou PDF escaneado da DANFE (#56, #69): bucket do OCR e Document Understanding da Oracle.
	"ocr": {
		"Simulado": "rota.emissor.ocr.OcrSimulado",
		"Homologação": "rota.emissor.ocr.OcrOci",
		"Produção": "rota.emissor.ocr.OcrOci",
	},
	# IBS e CBS do CT-e (#58); a NFS-e (#66) usa a mesma.
	"calculadora": {
		"Simulado": "rota.emissor.tributos.Simulado",
		"Homologação": "rota.emissor.tributos.Calculadora",
		"Produção": "rota.emissor.tributos.Calculadora",
	},
	# NFS-e do frete dentro da cidade, com o A1 do Emitente (#66).
	"emissor_nacional": {
		"Simulado": "rota.emissor.nfse.Simulado",
		"Homologação": "rota.emissor.nfse.EmissorNacional",
		"Produção": "rota.emissor.nfse.EmissorNacional",
	},
	# O número sai da DLL da ANTT no serviço interno (servicos/gerador-ciot); o resto vai à ANTT com o A1 (#89).
	"ciot": {
		"Simulado": "rota.emissor.ciot.Simulado",
		"Homologação": "rota.emissor.ciot.ANTT",
		"Produção": "rota.emissor.ciot.ANTT",
	},
}

# Quantos MDF-e abertos dependem do certificado de um Emitente: função(emitente) -> int. Remover o
# certificado avisa antes (#82).
rota_mdfe_abertos = ["rota.emissor.emissao.mdfe_abertos"]
# Há Nota à espera do autorizador? função(emitente) -> bool. A chave do CNPJ antigo só sai depois da resposta.
rota_espera_resposta = ["rota.emissor.emissao.espera_resposta"]
# O que o Emissor impede na exclusão de conta (#72): MDF-e aberto, CT-e cancelável, ZIP não baixado.
rota_pendencias_da_exclusao = ["rota.emissor.notas.pendencias_da_exclusao"]
# O que o Emissor apaga na exclusão de conta (#72), com (pessoa, emitentes): a Nota que nunca foi autorizada.
rota_ao_excluir_conta = ["rota.emissor.notas.apagar_nao_autorizadas"]
# O que o Emissor limpa quando o dono retoma a conta, com a pessoa: a conta de receber que a Nota copiou do cadastro.
rota_ao_retomar_conta = ["rota.emissor.notas.limpar_conta_de_receber"]
# O caminhoneiro trocou o PIX ou o banco no cadastro: função(caminhoneiro, conta de antes).
rota_conta_mudou = ["rota.emissor.preparada.trocar_conta_de_receber"]
# O Caminhoneiro virou Empresa: função(caminhoneiro, empresa, motorista), e as Notas dele vão junto.
rota_virou_empresa = ["rota.emissor.notas.virou_empresa"]
# As seções do Emissor em Baixar meus dados (rota/nucleo/meus_dados.py): função(caminhoneiros, emitentes) da pessoa.
rota_meus_dados = ["rota.emissor.notas.meus_dados"]
# Certificado ativado ou emitente salvo (#83), com o nome do Emitente: o teste do CNPJ por estado, na fila, e as Notas abertas.
rota_emitente_mudou = ["rota.emissor.liberacao.testar_depois", "rota.emissor.notas.emitente_mudou"]
