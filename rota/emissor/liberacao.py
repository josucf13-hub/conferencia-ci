"""Teste do CNPJ por estado (#83): o CNPJ já pode emitir CT-e na UF dele?

O credenciamento para emitir CT-e é feito em cada SEFAZ e vale só na UF (Portal Nacional do CT-e, Perguntas
Frequentes, "Quais os procedimentos para que uma empresa interessada possa passar a emitir CT-e?", lido em
24/12/2026). A SEFAZ responde pelo serviço NfeConsultaCadastro (CadConsultaCadastro4), campo indCredCTe do
retConsCad 2.00: 0 não credenciado; 1, 2 e 3 credenciado; 4 a SEFAZ não fornece a informação (MOC da NF-e,
NFeConsultaCadastro.html, "Atualizado até a NT 2025.002-RTC v1.61 de dezembro de 2026", lido em 24/12/2026).
Só emitente de NF-e consulta (regra K02, cStat 257): a consulta sai com o A1 da plataforma, não com o do titular.

Nada aqui trava a emissão: a certeza vem no primeiro CT-e, e a rejeição 203 devolve a pessoa ao passo a passo
com a Nota guardada. A NFS-e do frete na cidade não espera esta liberação.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, now_datetime
from lxml import etree

from rota.emissor import autorizadores, caminho, fila, nfse
from rota.emissor.autorizadores import SemResposta
from rota.emissor.montador import Montador
from rota.nucleo import adaptadores, auditoria, certificado, consulta, empresa, papel_ativo
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import carregar_a1
from rota.nucleo.doctype.pessoa.pessoa import logada

NS_NFE = "http://www.portalfiscal.inf.br/nfe"
SVRS = "SVRS"
SO_QUEM_EMITE_NFE = "257"
COMPLETA = ("regime", "inscricao_estadual", *certificado.ENDERECO)  # o que a consulta preenche sozinha
FONTE_CONSULTA = "Portal Nacional da NF-e, Relação de Serviços Web (nfe.fazenda.gov.br), lida em 24/12/2026"
# UFs com NfeConsultaCadastro 4.00 e o endereço de produção (a mesma página; AC, ES, RN, PB e SC usam a SVRS).
# O leiaute não tem tpAmb: a consulta é ao cadastro de verdade, em qualquer ambiente do app.
ENDERECOS = {
	"AM": "https://nfe.sefaz.am.gov.br/services2/services/CadConsultaCadastro4",
	"BA": "https://nfe.sefaz.ba.gov.br/webservices/CadConsultaCadastro4/CadConsultaCadastro4.asmx",
	"GO": "https://nfe.sefaz.go.gov.br/nfe/services/CadConsultaCadastro4",
	"MG": "https://nfe.fazenda.mg.gov.br/nfe2/services/CadConsultaCadastro4",
	"MS": "https://nfe.sefaz.ms.gov.br/ws/CadConsultaCadastro4",
	"MT": "https://nfe.sefaz.mt.gov.br/nfews/v2/services/CadConsultaCadastro4",
	"PE": "https://nfe.sefaz.pe.gov.br/nfe-service/services/CadConsultaCadastro4",
	"PR": "https://nfe.sefa.pr.gov.br/nfe/CadConsultaCadastro4",
	"RS": "https://cad.svrs.rs.gov.br/ws/cadconsultacadastro/cadconsultacadastro4.asmx",
	"SP": "https://nfe.fazenda.sp.gov.br/ws/cadconsultacadastro4.asmx",
}
ENDERECOS.update(dict.fromkeys(("AC", "ES", "PB", "RN", "SC"), ENDERECOS["RS"]))
UFS = tuple(
	"AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
)  # as 27 UFs, a mesma lista do Select do Emitente

LIBERADO, NAO_LIBERADO, SEM_INFORMACAO = "Liberado", "Não liberado", "Sem informação"
CONFIRMADO, RECUSADO = "Confirmado pela pessoa", "Recusado (203)"
LIBERA = (LIBERADO, CONFIRMADO)
PRECISA_DO_PASSO = (NAO_LIBERADO, SEM_INFORMACAO, RECUSADO)  # o que mostra o passo a passo
PEDE_CONFIRMACAO = (SEM_INFORMACAO, RECUSADO)  # o 0 da SEFAZ não se confirma: refaz o teste
AVISO_CERTEZA = (
	"O app não consegue ter certeza daqui: a certeza vem no primeiro CT-e. Se a SEFAZ recusar com a rejeição 203, "
	"você volta a este passo a passo e a sua Nota fica guardada."
)
SEM_CONSULTA = "A SEFAZ de {0} não tem consulta de credenciamento para o app."
SEM_RESPOSTA = "A SEFAZ de {0} não respondeu à consulta agora."
PASSOS_GERAIS = (
	"Entre no site da SEFAZ do seu estado (botão abaixo) com o certificado digital ou com o acesso da empresa.",
	"Procure o pedido de credenciamento (ou habilitação) para emitir CT-e e peça para o CNPJ e a inscrição "
	"estadual do estabelecimento. O credenciamento vale só no estado em que você pede: se tem filial em outro "
	"estado e vai emitir lá, peça também nele.",
	"Espere a SEFAZ responder que o CNPJ foi credenciado. Volte aqui e toque em Testar de novo; se o app não "
	"consegue consultar o seu estado, toque em Já estou liberado.",
)
FONTE_PASSOS = "Portal Nacional do CT-e, Perguntas Frequentes, Credenciamento (cte.fazenda.gov.br), lido em 24/12/2026"
FONTE_DATA = "2026-12-24"
FONTE_CONFERIDA_EM = "2026-12-25"
LIDAS_DEPOIS = dict.fromkeys(("CE", "MA", "MT", "PI"), "2026-12-30")  # UF lida em outro dia
# Links da lista "Portais Estaduais do CT-e" e "Secretarias de Fazenda" do Portal Nacional do CT-e (principal.aspx,
# lida em 24/12/2026): a página do CT-e da UF quando o portal a lista, senão o site da Secretaria.
LINKS = {
	"AC": "http://www.sefaz.ac.gov.br/", "AL": "http://www.sefaz.al.gov.br/", "AM": "http://www.sefaz.am.gov.br/",
	"AP": "http://www.sefaz.ap.gov.br/", "BA": "http://www.sefaz.ba.gov.br/scripts/default/cte.asp",
	"CE": "http://www.sefaz.ce.gov.br/", "DF": "http://www.fazenda.df.gov.br/", "ES": "http://www.sefaz.es.gov.br/",
	"GO": "http://www.sefaz.go.gov.br/", "MA": "http://www.sefaz.ma.gov.br/",
	"MG": "http://www.sped.fazenda.mg.gov.br/", "MS": "https://www.sefaz.ms.gov.br/documentos-fiscais-eletronicos/ct-e/",
	"MT": "http://www.sefaz.mt.gov.br/portal/cte/", "PA": "http://www.sefa.pa.gov.br/",
	"PB": "http://www.sefin.pb.gov.br/", "PE": "https://www.sefaz.pe.gov.br/Servicos/Conhecimento-de-Transporte-Eletronico/Paginas/Sobre-o-Conhecimento-de-Transporte-Eletronico.aspx",
	"PI": "http://www.sefaz.pi.gov.br/", "PR": "http://www.sped.fazenda.pr.gov.br/modules/conteudo/conteudo.php?conteudo=2",
	"RJ": "http://www.sefaz.rj.gov.br/", "RN": "http://www.set.rn.gov.br/", "RO": "http://www.sefin.ro.gov.br/",
	"RR": "http://www.sefaz.rr.gov.br/", "RS": "http://www.sefaz.rs.gov.br/Site/MontaMenu.aspx?MenuAlias=m_cte",
	"SC": "http://www.sef.sc.gov.br/", "SE": "http://www.sefaz.se.gov.br/",
	"SP": "https://portal.fazenda.sp.gov.br/servicos/cte/", "TO": "http://www.sefaz.to.gov.br/",
}  # fmt: skip


# UFs com o texto lido na página ou no documento oficial da própria SEFAZ em 25/12/2026 (fontes e o que não deu: pesquisa/passo-a-passo-ufs.md).
# uf: (link para a pessoa, passos). A fonte gravada é o próprio link. As outras UFs ficam com o texto geral e sem a marca
# de conferido, e entram em "O que falta para produção".
CONFERIDAS = {
	"AM": ("https://dbcon.sefaz.am.gov.br/cte/index.html", (
		"No Amazonas, quem tem inscrição estadual ativa e regular e atividade (CNAE) de transporte da lista da SEFAZ pode emitir CT-e sem pedir credenciamento antes.",
		"Tenha o certificado digital ICP-Brasil A1 ou A3, internet e um programa emissor de CT-e.",
		"Tenha também os registros exigidos pelos órgãos nacionais de transporte.",
	)),
	"AP": ("https://sefaz.portal.ap.gov.br/detalhe?id=10", (
		"Tenha o certificado digital de pessoa jurídica (e-CNPJ). Sem ele não dá para assinar o CT-e nem testar. A filial pode usar o da matriz.",
		"Baixe na página o requerimento de credenciamento do CT-e e peça a assinatura do representante da empresa.",
		"Vá à unidade da Receita Estadual, na Av. Raimundo Álvares da Costa, 367, Centro, em Macapá (o pedido é presencial). Leve o requerimento, a cópia do CNPJ e a cópia do credenciamento para uso de sistema eletrônico de processamento de dados.",
	)),
	"CE": ("https://nfe.sefaz.ce.gov.br/pages/credenciamento.jsf", (
		"Esteja com a situação regular no Cadastro Geral da Fazenda do Ceará.",
		"Tenha o certificado digital ICP-Brasil com o CNPJ da empresa ou da matriz.",
		"Entre em https://nfe.sefaz.ce.gov.br, menu Serviços, Credenciar Empresa, e peça o credenciamento com o certificado. Para testar antes, faça o mesmo em https://nfeh.sefaz.ce.gov.br.",
		"Dúvidas: SEFAZ do Ceará, (85) 3108-2200.",
	)),
	"DF": ("https://www.receita.fazenda.df.gov.br/aplicacoes/CartaServicos/servico.cfm?codServico=786&codTipoPessoa=7&codCategoriaServico=96&codSubCategoria=217", (
		"Use o certificado digital ICP-Brasil da própria empresa (matriz ou filial). Certificado de procurador não vale.",
		"Entre na área restrita do Portal da Receita do DF: Painel de Serviços, Meus Serviços, DF-e, Efetuar Credenciamento / Descredenciamento.",
		"Escolha o modelo do documento (para testar, o CT-e de homologação) e os estabelecimentos, preencha CPF, nome, telefone e e-mail e confirme.",
		"A empresa fica liberada em até 1 dia. Cada tipo de documento precisa do seu credenciamento.",
	)),
	"ES": ("https://sefaz.es.gov.br/Noticia/novo-sistema-automatiza-e-simplifica-processo-de-credenciamento-de-contribuintes", (
		"No Espírito Santo o credenciamento para emitir documentos fiscais eletrônicos é automático: a SEFAZ libera conforme as atividades (CNAE) que a empresa declarou ao se inscrever.",
		"Quando a SEFAZ credencia, ela avisa por mensagem no Domicílio Tributário Eletrônico (DT-e), na Agência Virtual. Confira lá.",
		"Dúvidas: Fale Conosco no site da SEFAZ do Espírito Santo.",
	)),
	"GO": ("https://goias.gov.br/economia/ct-e-conhecimento-de-transporte-eletronico/", (
		"Confira se a inscrição estadual tem atividade (CNAE) de transporte de cargas, valores ou pessoas. Sem isso o credenciamento é negado. A lista de CNAEs está na página. Mantenha a situação fiscal regular.",
		"Tenha o certificado digital de pessoa jurídica (e-CNPJ).",
		"Credencie-se antes no Domicílio Tributário Eletrônico (DT-e): https://goias.gov.br/economia/sobre-o-dte/",
		"Peça o credenciamento para emitir CT-e, com o certificado digital, em https://nfe.sefaz.go.gov.br/nfeweb/sites/credenciamento/principal",
	)),
	"MA": ("https://portal-sgc.sefaz.ma.gov.br/portal/pagina?id=3548", (
		"Tenha o cadastro no SEFAZ.NET do Maranhão (https://sefaznet.sefaz.ma.gov.br/sefaznet/), o certificado digital ICP-Brasil e um programa emissor de CT-e.",
		"Peça o credenciamento para emitir CT-e. A página da SEFAZ não diz em que tela: se não achar no SEFAZ.NET, fale com a SEFAZ do Maranhão.",
		"Feito o pedido, a SEFAZ credencia a empresa no cadastro nacional e na SEFAZ Virtual do RS, que autoriza os CT-e do estado. O programa emissor não precisa de credenciamento.",
		"Teste no ambiente de homologação antes de emitir de verdade.",
	)),
	"MG": ("https://www.mg.gov.br/servico/credenciar-junto-sef-como-emissor-de-documentos-fiscais-eletronicos-nf-e-nfc-e-bp-e-ct-e-e-ct-e-os", (
		"Tenha o certificado digital ICP-Brasil instalado e um programa emissor de CT-e.",
		"Entre no SIARE com a inscrição estadual, o CPF do Responsável Máster e a senha. Vá em Documentos Eletrônicos, Credenciar Emissor.",
		"Escolha a inscrição e o CT-e, preencha os dados, o tipo de certificado e a autoridade certificadora e confirme. A homologação (teste) sai na hora.",
		"Para emitir de verdade, espere 2 horas e peça em Documentos Eletrônicos, Liberação de acesso ao ambiente de produção.",
		"É gratuito. O MDF-e não pede credenciamento próprio: quem está credenciado para NF-e ou CT-e já está.",
	)),
	"MS": ("https://www.sefaz.ms.gov.br/programas-e-projetos/ct-e/", (
		"Entre na página do CT-e da SEFAZ de Mato Grosso do Sul (botão abaixo).",
		"Toque no botão Credenciamento CT-e para fazer o credenciamento online.",
		"Para ver se a empresa já está credenciada, use na mesma página a consulta Empresas Credenciadas, pelo CNPJ ou pela inscrição estadual. Dúvidas: Fale Conosco no site da SEFAZ.",
	)),
	"MT": ("https://www5.sefaz.mt.gov.br/en/servicos?c=16773297&e=74926526&s=74926946", (
		"Em Mato Grosso quem pede o credenciamento é o contador da empresa, com o login e a senha dele no Sefaz Digital.",
		"No Sefaz Digital: Sistema de Credenciamento Especial, Manter Credenciamento de Obrigatoriedades. Em Operação, escolha Credenciar; em Sistema, CTE.",
		"Escolha o tipo de credenciamento, informe a data inicial e, em Tipo do lançamento, Por inscrição estadual. Informe a inscrição e confirme.",
	)),
	"PE": ("https://www.sefaz.pe.gov.br/Servicos/conhecimento-de-transporte-eletronico/Paginas/Credenciamento-de-Contribuintes.aspx", (
		"Entre no e-Fisco da SEFAZ de Pernambuco com CPF e certificado digital (ou conta gov.br) do sócio, do responsável ou do contador, e informe a inscrição estadual da empresa.",
		"Vá em Tributário, Cadastros e Credenciamentos, Credenciamento de Contribuintes, Credenciamento de Emissor de DF-e.",
		"Primeiro peça o serviço 61 (CT-e em ambiente de homologação). O deferimento é automático e os testes ficam liberados no dia seguinte. Faça no mínimo 10 testes.",
		"Depois dos testes, peça o serviço 62 (CT-e em produção). A emissão fica liberada no dia seguinte ao deferimento.",
	)),
	"PI": ("https://portaldalegislacao.sefaz.pi.gov.br/Arquivos/ARQUIVOS_CHRONUS/ARQUIVO_PRINCIPAL_LEGISLACAO/1394/Decreto_n_21.866_2023_-_ANEXO_VI.pdf", (
		"No Piauí o credenciamento não é automático: é preciso pedir antes de emitir CT-e (Regulamento do ICMS, Anexo VI, art. 160).",
		"Peça pelo Portal de Declarações e Documentos Eletrônicos, no site da SEFAZ do Piauí: https://portal.sefaz.pi.gov.br.",
		"Tenha a inscrição estadual ativa, o certificado digital ICP-Brasil e um programa emissor de CT-e.",
	)),
	"PR": ("https://sped.fazenda.pr.gov.br/CTe/Pagina/Regras-de-Credenciamento", (
		"Para testar (homologação), o Paraná credencia sozinho o estabelecimento ativo no cadastro de ICMS com atividade (CNAE) de transporte de cargas.",
		"Para emitir de verdade, peça a autorização de uso de sistema de processamento de dados (UPD) no portal de serviços da Receita do Paraná.",
		"Tenha certificado digital ICP-Brasil e um programa emissor de CT-e que siga o Manual de Integração e esteja registrado na Receita Estadual (finalidade 57). Peça isso ao fornecedor do programa.",
		"Cumpridos os prazos e requisitos, o estabelecimento fica credenciado.",
	)),
	"RJ": ("https://portal.fazenda.rj.gov.br/dfe/wp-content/uploads/sites/17/2023/01/DF_e_CT-e.pdf", (
		"No Rio de Janeiro o credenciamento para emitir CT-e é automático para a inscrição estadual habilitada, do tipo unidade operacional, com atividade (CNAE) de transporte de carga intermunicipal ou interestadual no cadastro. Só transporte municipal não basta.",
		"Para ver se já está credenciado: portal.fazenda.rj.gov.br/dfe, Serviços eletrônicos, Consulta de contribuintes credenciados.",
		"Se não estiver, confira no Portal do Cadastro (portal.fazenda.rj.gov.br/cadastro) a situação, as atividades e o tipo de unidade, e corrija o que faltar: o credenciamento volta sozinho. Tenha também o certificado digital ICP-Brasil com o CNPJ e um programa emissor de CT-e.",
	)),
	"RN": ("https://www.sefaz.rn.gov.br/postagem/cte-adesao/", (
		"Esteja com a situação cadastral e fiscal regular na SEFAZ do Rio Grande do Norte e com a atividade (CNAE) compatível com o transporte.",
		"Tenha o certificado digital A1 ou A3, internet e um programa emissor de CT-e.",
		"Peça o credenciamento para emitir CT-e pela UVT, no site da SEFAZ. Em alguns casos a SEFAZ credencia sozinha, sem pedido.",
	)),
	"RO": ("https://www.sefin.ro.gov.br/conteudo.jsp?idCategoria=525", (
		"Tenha o certificado digital ICP-Brasil e internet.",
		"Tenha um programa emissor de CT-e, ou use o Emissor de CT-e gratuito do Portal Nacional do CT-e.",
		"Entre no Portal do Contribuinte da SEFIN (é preciso ter a senha de acesso).",
		"Escolha a opção Credenciamento Emissor CTe e peça o credenciamento. Ajuda: cte@sefin.ro.gov.br ou (69) 3211-6100, ramais 1021 e 1121, ou uma Agência de Rendas.",
	)),
	"RS": ("https://atendimento.receita.rs.gov.br/carta-de-servicos/servicos?servico=1729", (
		"Tenha inscrição estadual ativa no RS, o RNTRC ativo na ANTT ligado ao CNPJ e atividade (CNAE) de transporte de cargas.",
		"Peça a liberação para emitir CT-e à Receita Estadual pelo formulário eletrônico do Fale Conosco: https://atendimento.receita.rs.gov.br/ct-e-conhecimento-de-transporte-eletronico",
		"Tenha um programa emissor de CT-e e o certificado digital A1 ou A3. O prazo da Receita é de até 1 dia útil.",
	)),
	"SC": ("https://legislacao.sef.sc.gov.br/html/portarias/2012/port_12_003.htm", (
		"Em Santa Catarina quem pede o credenciamento é o contador ou o escritório contábil habilitado da empresa, pelo SAT (Sistema de Administração Tributária) da SEF.",
		"Os testes (ambiente de homologação) já ficam abertos para qualquer inscrição estadual ativa. Emitir de verdade, só depois do credenciamento.",
		"Para ver se já está credenciado, consulte no SAT ou na página da SEF. A SEF avisa o contador por mensagem eletrônica.",
	)),
	"SP": ("https://portal.fazenda.sp.gov.br/servicos/cte/Paginas/CredenciamentoDescredenciamento-.aspx", (
		"Entre em https://nfe.fazenda.sp.gov.br/CTeCredenciamento com o certificado digital ICP-Brasil da empresa e escolha o estabelecimento.",
		"Se a SEFAZ ainda não credenciou sozinha, toque em Credenciar só em Homologação para testar (recomendado, não obrigatório).",
		"Para emitir de verdade, toque em Credenciar em Homologação e Produção. Não tem taxa.",
		"Tenha um programa emissor de CT-e (próprio, comprado ou o gratuito da SEFAZ).",
	)),
	"TO": ("https://www.to.gov.br/sefaz/ct-e-conhecimento-de-transporte-eletronico/52t3vfp2epe7", (
		"O credenciamento é feito na SEFAZ do estado do estabelecimento e vale só nele. Se tem filial em outro estado e vai emitir lá, peça também nele.",
		"Tenha o certificado digital ICP-Brasil com o CNPJ da empresa e internet.",
		"Teste no ambiente de homologação e depois peça a autorização para emitir em produção. A página não diz qual sistema usar: se não achar, fale com a SEFAZ do Tocantins.",
	)),
}


def semear():
	"""Uma linha do Passo a Passo por UF que ainda não tem; não mexe no que o Desk já mudou. Install e migrate.
	Site antigo: a linha ainda com o texto geral e sem conferência passa para o texto conferido da UF."""
	for uf in UFS:
		link, passos = CONFERIDAS.get(uf, (LINKS[uf], PASSOS_GERAIS))
		conferida = uf in CONFERIDAS
		dados = {
			"link": link, "fonte": link if conferida else FONTE_PASSOS, "conferido_na_uf": int(conferida),
			"fonte_em": LIDAS_DEPOIS.get(uf, FONTE_CONFERIDA_EM) if conferida else FONTE_DATA, "passos": "\n".join(passos),
		}
		if not frappe.db.exists("Passo a Passo da UF", uf):
			frappe.get_doc({"doctype": "Passo a Passo da UF", "uf": uf, **dados}).insert()
		elif conferida:
			atual = frappe.db.get_value("Passo a Passo da UF", uf, ["fonte", "conferido_na_uf"], as_dict=True)
			if atual.fonte == FONTE_PASSOS and not atual.conferido_na_uf:
				frappe.db.set_value("Passo a Passo da UF", uf, dados)


def ufs_sem_passo_conferido():
	"""Pendência de produção: UF cujo texto ainda é o geral do Portal Nacional, sem leitura da página da SEFAZ."""
	faltam = frappe.get_list("Passo a Passo da UF", {"conferido_na_uf": 0}, pluck="name", order_by="name")
	if not faltam:
		return []
	texto = _("Passo a passo do credenciamento a conferir na página da própria SEFAZ: {0}").format(", ".join(faltam))
	return [{"item": texto, "trava": adaptadores.CERTIFICADO_PROPRIO}]


# --- a consulta ao cadastro (adaptador `consulta_cadastro`) ---


class Cadastro:
	"""O que a SEFAZ devolveu para o CNPJ na UF. `ind_cred_cte` é o indCredCTe (0 a 4), ou None se não houve infCad."""

	def __init__(self, cstat, motivo, ind_cred_cte=None, ie=None, endereco=None):
		self.cstat, self.motivo, self.ind_cred_cte, self.ie, self.endereco = cstat, motivo, ind_cred_cte, ie, endereco or {}


def pedido(uf, cnpj):
	"""consCad 2.00 (MOC da NF-e, NFeConsultaCadastro, 1.1): xServ CONS-CAD, UF e o CNPJ."""
	m = Montador(NS_NFE, do_leiaute=False)
	raiz = m.raiz("ConsCad", versao="2.00")
	inf = m(raiz, "infCons")
	for nome, valor in (("xServ", "CONS-CAD"), ("UF", uf), ("CNPJ", cnpj)):
		m(inf, nome, valor)
	return etree.tostring(raiz).decode()


def ler_retorno(ret, uf):
	"""Cadastro a partir do retConsCad. Com várias infCad (cStat 112), vale a ativa da UF consultada; sem a ativa, a
	primeira. Sem infCad (consulta rejeitada), só o cStat e o motivo."""
	def texto(el, campo):
		return el.findtext(f"{{{NS_NFE}}}{campo}") if el is not None else None

	inf = ret.find(f"{{{NS_NFE}}}infCons")
	cstat, motivo = texto(inf, "cStat"), texto(inf, "xMotivo")
	achados = inf.findall(f"{{{NS_NFE}}}infCad") if inf is not None else []
	if not achados:
		return Cadastro(cstat, motivo)
	escolhida = next((c for c in achados if texto(c, "UF") == uf and texto(c, "cSit") == "1"), achados[0])
	ender = escolhida.find(f"{{{NS_NFE}}}ender")
	campos = {
		"logradouro": "xLgr", "numero": "nro", "complemento": "xCpl", "bairro": "xBairro",
		"codigo_municipio": "cMun", "municipio": "xMun", "cep": "CEP",
	}  # fmt: skip
	endereco = {c: texto(ender, tag) for c, tag in campos.items() if texto(ender, tag)}
	indicador = texto(escolhida, "indCredCTe")
	return Cadastro(cstat, motivo, None if indicador is None else int(indicador), texto(escolhida, "IE"), endereco)


class SimuladoCadastro(adaptadores.Simulador):
	"""O mesmo falso dos testes e do ambiente Simulado: o cadastro de um contribuinte fictício."""

	nome = "SEFAZ, liberação para emitir CT-e"
	respostas = ("Credenciado", "Não credenciado", "SEFAZ não informa (4)", "Sem resposta", "Rejeição 257")

	def consultar(self, cnpj, uf, emitente):
		resposta = self.proxima_resposta()
		if resposta == "Sem resposta":
			raise SemResposta(uf)
		if resposta == "Rejeição 257":
			return Cadastro("257", "Rejeição: Solicitante não habilitado para emissão da NF-e")
		indicador = {"Credenciado": 1, "Não credenciado": 0}.get(resposta, 4)
		return Cadastro(
			"111", "Consulta cadastro com uma ocorrência", indicador, "101234562",
			{
				"logradouro": "RUA DO CADASTRO SIMULADO", "numero": "100", "bairro": "CENTRO",
				"codigo_municipio": "5208707", "municipio": "Goiânia", "cep": "74000000",
			},
		)  # fmt: skip


class ConsultaCadastro(autorizadores.AutorizadorReal):
	"""CadConsultaCadastro4 em SOAP 1.2 com o A1 do próprio Emitente. Sem prova: o namespace do WSDL e o método seguem a
	convenção do MOC e o Testar confere no WSDL publicado; nenhuma chamada real foi feita (regras do projeto)."""

	nome, tipo, ns, versao, prefixo, dados = "SEFAZ, liberação para emitir CT-e", "NF-e", NS_NFE, "2.00", "", "nfeDadosMsg"
	servicos = {"consultar": ("CadConsultaCadastro4", "consultaCadastro")}
	retorno = {"consultar": "retConsCad"}

	@classmethod
	def pendencias(cls, config):
		return []

	def consultar(self, cnpj, uf, emitente):
		"""Com o A1 da própria pessoa. A SEFAZ só responde a quem emite NF-e (rejeição 257), e a transportadora pode não
		emitir: só nesse caso a plataforma pergunta com o A1 dela, se tiver um."""
		cadastro = self._perguntar(cnpj, uf, caminho.do(emitente).abrir("Consulta do cadastro na SEFAZ"))
		if cadastro.cstat == SO_QUEM_EMITE_NFE and frappe.db.get_single_value(adaptadores.CONFIG, "plataforma_a1_cnpj"):
			return self._perguntar(cnpj, uf, carregar_a1("plataforma"))
		return cadastro

	def _perguntar(self, cnpj, uf, par):
		sigla = SVRS if uf in ("AC", "ES", "PB", "RN", "SC") else uf
		return ler_retorno(self._enviar(sigla, "consultar", pedido(uf, cnpj), par), uf)

	def testar(self):
		"""O namespace que cada SEFAZ publica no WSDL, contra o que o app usa."""
		par = carregar_a1("plataforma")
		linhas = []
		for sigla in dict.fromkeys(SVRS if uf in ("AC", "ES", "PB", "RN", "SC") else uf for uf in ENDERECOS):
			try:
				publicado = self._namespace_publicado(sigla, "consultar", par)
				linhas.append(f"{sigla}: {'ok' if publicado == self._ns('consultar') else publicado}")
			except SemResposta:
				linhas.append(_("{0}: não respondeu. O detalhe ficou no Error Log.").format(sigla))
		return "\n".join(linhas)

	def _url(self, sigla, nome):
		return ENDERECOS["RS" if sigla == SVRS else sigla]


# --- o que o app chama ---


def _meu_emitente(nota=None):
	"""O Emitente da `nota` (a da Empresa, para o Operador e o Gestor) ou o do certificado do titular logado."""
	if nota:
		doc = frappe.get_doc("Nota", nota)
		doc.check_permission("write")
		if not doc.emitente:
			frappe.throw(_("Esta Nota ainda não tem emitente."))
		return frappe.get_doc("Emitente", doc.emitente)
	pessoa = logada()
	nome = pessoa and next(iter(papel_ativo.emitentes(pessoa, cnpj=["is", "set"])), None)
	if not nome and pessoa:  # a tela Empresa chama sem Nota: o Gestor cuida da liberação do CNPJ da Empresa
		empresa = frappe.db.get_value("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo", "papel": "Gestor", **papel_ativo.so_a_empresa()}, "empresa")
		nome = empresa and frappe.db.get_value("Empresa", empresa, "emitente")
	if not nome:
		frappe.throw(_("Envie primeiro o seu certificado A1."))
	return frappe.get_doc("Emitente", nome)


@frappe.whitelist(methods=["GET"])
def minha():
	return estado(_meu_emitente())


@frappe.whitelist(methods=["POST"])
def testar_cnpj(uf: str | None = None, nota: str | None = None):
	"""Consulta a SEFAZ da UF (se ela oferece) e diz se o CNPJ já emite CT-e. Abre o A1 da pessoa, então roda na fila.
	Também roda sozinho quando o certificado chega (`testar_depois`)."""
	emitente = _meu_emitente(nota)
	return fila.pedir("rota.emissor.liberacao.testar", emitente=emitente.name, uf=_conferir(emitente, uf))


def testar_depois(emitente):
	"""Hook `rota_emitente_mudou` do Núcleo (certificado ativado, emitente salvo): completa o cadastro com o que é
	público e testa na fila o que ainda não foi testado para esta UF (#83). A consulta não espera na requisição."""
	e = frappe.get_doc("Emitente", emitente)
	if e.cnpj and (empresa.falta_decidir(e) or e.uf not in UFS or e.liberacao_uf != e.uf or not e.liberacao_testada_em):
		frappe.enqueue(
			testar_na_fila, queue="short", emitente=emitente, job_id=f"liberacao-{emitente}", deduplicate=True,
			enqueue_after_commit=True, now=frappe.in_test,  # sem worker no teste, a fila só cresceria
		)  # fmt: skip


def testar_na_fila(emitente):
	emitente = frappe.get_doc("Emitente", emitente)
	if not _certificado_ativo(emitente):
		return
	if not emitente.mei or emitente.uf not in UFS or not emitente.regime:
		_completar(emitente, empresa.perguntar_a_receita(emitente))
	empresa.decidir(emitente)
	if emitente.uf in UFS and (emitente.liberacao_uf != emitente.uf or not emitente.liberacao_testada_em):
		_testar(emitente, emitente.uf)
		buscar_inscricao(emitente)


def _certificado_ativo(emitente):
	return emitente.certificado and frappe.db.get_value("Certificado", emitente.certificado, "situacao") == "Ativo"


def _conferir(emitente, uf):
	uf = (uf or emitente.uf or "").upper()
	if uf not in UFS:
		frappe.throw(_("Informe a UF do estabelecimento."))
	if not _certificado_ativo(emitente):
		frappe.throw(_(certificado.SEM_CERTIFICADO))
	return uf


def testar(emitente, uf):
	"""O job do `testar_cnpj`: `emitente` é o nome, já conferido na requisição."""
	return _testar(frappe.get_doc("Emitente", emitente), uf)


def _testar(emitente, uf):
	cadastro, motivo = None, _(SEM_CONSULTA).format(uf)
	if uf in ENDERECOS:
		try:
			ambiente = certificado.ambiente_do(emitente.name)
			cadastro = adaptadores.adaptador("consulta_cadastro", ambiente).consultar(emitente.cnpj, uf, emitente.name)
			motivo = f"{cadastro.cstat} {cadastro.motivo}"
		except SemResposta:
			motivo = _(SEM_RESPOSTA).format(uf)
	indicador = cadastro and cadastro.ind_cred_cte
	situacao = LIBERADO if indicador in (1, 2, 3) else NAO_LIBERADO if indicador == 0 else SEM_INFORMACAO
	if cadastro and indicador is not None:
		_completar(emitente, {"inscricao_estadual": cadastro.ie, **cadastro.endereco} if uf == (emitente.uf or uf) else {})
	emitente.db_set({
		"liberacao_cte": situacao, "liberacao_uf": uf, "liberacao_testada_em": now_datetime(),
		"liberacao_confirmada_em": None,
	}, update_modified=False)  # fmt: skip
	auditoria.registrar(
		"Teste do CNPJ por estado", mudanca={"uf": uf, "indCredCTe": indicador, "resultado": situacao, "retorno": motivo},
		documento=emitente,
	)  # fmt: skip
	return estado(emitente)


@frappe.whitelist(methods=["POST"])
def confirmar(nota: str | None = None):
	"""A pessoa diz que já está liberada. Só onde o app não tem a certeza (UF sem consulta, 4, erro, 203)."""
	emitente = _meu_emitente(nota)
	if emitente.liberacao_cte not in PEDE_CONFIRMACAO:
		frappe.throw(_("Não há o que confirmar agora."))
	emitente.db_set({"liberacao_cte": CONFIRMADO, "liberacao_confirmada_em": now_datetime()}, update_modified=False)
	auditoria.registrar("Liberação do CT-e confirmada pela pessoa", mudanca={"uf": emitente.liberacao_uf}, documento=emitente)
	return estado(emitente)


def recusado(emitente):
	"""A SEFAZ rejeitou o CT-e com 203: volta ao passo a passo; a confirmação da pessoa deixa de valer."""
	# update_modified=False: o CNPJ da pessoa é o último que ela mexeu, e a resposta da SEFAZ não é escolha dela.
	uf = frappe.db.get_value("Emitente", emitente, ["uf", "liberacao_uf"], as_dict=True)
	frappe.db.set_value("Emitente", emitente, {
		"liberacao_cte": RECUSADO, "liberacao_uf": uf.liberacao_uf or uf.uf, "liberacao_confirmada_em": None,
	}, update_modified=False)  # fmt: skip


def cte_autorizado(emitente):
	"""O CT-e que a SEFAZ autoriza prova a liberação na UF: a recusa de antes, ou o teste sem resposta, deixa de valer."""
	e = frappe.db.get_value("Emitente", emitente, ["cnpj", "uf", "liberacao_cte"], as_dict=True)
	if e.cnpj and e.liberacao_cte in PRECISA_DO_PASSO:
		frappe.db.set_value("Emitente", emitente, {
			"liberacao_cte": LIBERADO, "liberacao_uf": e.uf, "liberacao_testada_em": now_datetime(), "liberacao_confirmada_em": None,
		}, update_modified=False)  # fmt: skip


def estado(emitente):
	"""O que a tela mostra: situação, o passo a passo da UF e se pede a confirmação."""
	situacao = emitente.liberacao_cte or None
	passo = None
	if situacao in PRECISA_DO_PASSO:
		linha = frappe.db.get_value(
			"Passo a Passo da UF", emitente.liberacao_uf or emitente.uf, ["uf", "link", "passos", "fonte", "fonte_em"], as_dict=True
		)
		if linha:
			passo = {**linha, "passos": [p for p in linha.passos.split("\n") if p.strip()], "fonte_em": str(linha.fonte_em)}
	return {
		"situacao": situacao, "liberado": situacao in LIBERA, "uf": emitente.liberacao_uf, "passo_a_passo": passo,
		"pede_confirmacao": situacao in PEDE_CONFIRMACAO, "aviso": _(AVISO_CERTEZA) if situacao in PEDE_CONFIRMACAO else None,
		"de_novo": situacao == RECUSADO, "testada_em": emitente.liberacao_testada_em,
	}  # fmt: skip


def da_nota(doc):
	"""Na Nota entre municípios: o estado e o passo a passo da UF enquanto o CNPJ não está liberado (ou depois do
	203). A NFS-e do frete na cidade não espera a liberação, e a Nota que já foi emitida não tem mais o que liberar."""
	if not doc.emitente or doc.situacao not in ("Rascunho", "Pronta para emitir", "Rejeitada") or nfse.na_cidade(doc):
		return None
	dados = estado(frappe.get_doc("Emitente", doc.emitente))
	return dados if dados["passo_a_passo"] else None


def _completar(emitente, achado):
	"""Completa o cadastro com o que a consulta devolveu, só nos campos ainda vazios: o que a pessoa digitou fica, também
	o que ela salvou enquanto a consulta estava no ar."""
	emitente.reload()
	novos = {c: v for c, v in achado.items() if c in COMPLETA and v and not emitente.get(c)}
	if not novos:
		return
	emitente.update(novos)
	try:
		emitente.validate()
	except frappe.ValidationError:  # o cadastro público veio fora do formato: a pessoa preenche
		frappe.clear_last_message()
		frappe.log_error("Cadastro público fora do formato", frappe.as_json(novos))
		emitente.reload()
		return
	# Sem mexer em `modified`: o Emitente da conta é o último que a pessoa mudou, e isto não é escolha dela.
	emitente.db_set({c: emitente.get(c) for c in {*novos, "municipio", "uf", "codigo_municipio"}}, update_modified=False)


def buscar_inscricao(emitente):
	"""A inscrição estadual que a SEFAZ não trouxe, no CNPJ.ws. Uma ativa no estado entra no cadastro; com mais de uma,
	a pessoa escolhe. Sem vez ou fora do ar, `inscricoes_que_faltam` tenta de novo."""
	if emitente.inscricao_estadual:
		return
	achadas = consulta.inscricoes(emitente.cnpj, emitente.uf, certificado.ambiente_do(emitente.name))
	if achadas is None:
		return
	emitente.db_set({"inscricao_buscada_em": now_datetime(), "inscricoes_achadas": ",".join(achadas) or None}, update_modified=False)
	if len(achadas) == 1:
		_completar(emitente, {"inscricao_estadual": achadas[0]})


def contas_a_decidir():
	"""A cada minuto, a conta que a Receita ainda não disse se é de MEI, ou a que esperava uma Nota sair para virar Empresa."""
	e, c, dona = (frappe.qb.DocType(d) for d in ("Emitente", "Certificado", "Empresa"))
	antes = lambda **quanto: add_to_date(now_datetime(), **quanto)  # noqa: E731
	falta = (
		frappe.qb.from_(e).join(c).on(c.name == e.certificado).left_join(dona).on(dona.emitente == e.name).select(e.name)
		.where((c.situacao == "Ativo") & e.cnpj.isnotnull() & e.pessoa.isnotnull() & dona.name.isnull())
		.where(e.mei.isnull() | (e.mei != "Sim"))
		.where(  # o MEI novo que ainda não consta é perguntado uma vez por dia
			e.mei_buscado_em.isnull() | (e.mei_buscado_em < antes(days=-1))
			| ((e.mei_buscado_em < antes(minutes=-10)) & (e.mei.isnull() | (e.mei != "Não consta")))
		)
		.orderby(e.mei_buscado_em).limit(1).run()
	)  # fmt: skip
	if falta:
		frappe.db.set_value("Emitente", falta[0][0], "mei_buscado_em", now_datetime(), update_modified=False)
		testar_na_fila(falta[0][0])


def inscricoes_que_faltam():
	"""A cada minuto, um Emitente por vez, que é o ritmo que o CNPJ.ws aceita. Quem não tem inscrição lá volta no dia seguinte."""
	e, c = frappe.qb.DocType("Emitente"), frappe.qb.DocType("Certificado")
	falta = (
		frappe.qb.from_(e).join(c).on(c.name == e.certificado).select(e.name)
		.where((c.situacao == "Ativo") & e.cnpj.isnotnull() & e.uf.isnotnull() & e.inscricao_estadual.isnull())
		.where(e.inscricao_buscada_em.isnull() | (e.inscricao_buscada_em < add_days(now_datetime(), -1)))
		.orderby(e.inscricao_buscada_em).limit(1).run()
	)  # fmt: skip
	if falta:
		buscar_inscricao(frappe.get_doc("Emitente", falta[0][0]))
