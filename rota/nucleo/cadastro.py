"""Cadastro do Caminhoneiro, do veículo (issue #54) e da apólice do seguro da carga (#85), uma vez só.

A API é a única porta: o Caminhoneiro é o da sessão, achado pela Pessoa do usuário logado, e nenhuma
função recebe o nome de um cadastro de outro. Os DocTypes só dão acesso à equipe da plataforma.
"""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime, validate_email_address

from rota.nucleo import adaptadores, auditoria, avisos as central, empresa, formatos, modelos_de_email, papel_ativo, whatsapp
from rota.nucleo.doctype.apolice.apolice import da as apolice_de
from rota.nucleo.doctype.apolice.apolice import salvar as gravar_apolice
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc
from rota.nucleo.doctype.veiculo.veiculo import CAMPOS_VEICULO, gravar_veiculo
from rota.nucleo.documentos import so_documento

CAMINHOS = [
	{
		"caminho": adaptadores.CERTIFICADO_PROPRIO,
		"titulo": "Tenho CNPJ",
		# MEI: Ajuste SINIEF 9/22, cl. 1ª, § 2º, que limita o PAA aos intermediadores de comércio eletrônico.
		"explicacao": "Para a empresa de transporte (ETC), mesmo com um caminhão só, e também para quem é MEI. "
		"Você emite com o seu CNPJ e o seu certificado A1. É um plano pago, com 15 dias grátis para testar.",
	},
	{
		"caminho": adaptadores.CNTA,
		"titulo": "Só tenho CPF",
		"explicacao": "Para o autônomo (TAC). Você emite com o seu CPF, pela CNTA.",
	},
]
CNTA_FECHADA = (
	"Para o autônomo (TAC). Entre cidades, você monta a Nota aqui e emite na Nota Fiscal Fácil, o aplicativo do governo."
)
CONTA = ("pix", "banco", "agencia")  # onde recebe o frete
CAMPOS_CAMINHONEIRO = ("nome", "celular", "rntrc", "rntrc_do_cnpj", "caminho", "aviso_cnta", "entidade_origem", "pix", "banco", "agencia")
# Versão do texto que a pessoa marca para autorizar o uso da filiação (front/src/autoriza-entidade.tsx).
AUTORIZACAO = "2026-12-26"
OBRIGATORIOS = (
	("nome", "o nome"),
	("celular", "o celular"),
	("rntrc", "o RNTRC"),
)


def cnta_ativa():
	return bool(frappe.db.get_single_value(adaptadores.CONFIG, "paa_ativo"))


def nfse_do_cpf():
	"""Como a NFS-e de quem só tem CPF sai com a CNTA fechada: "certificado" (o e-CPF dele), "procuração" ou None (desligada)."""
	if frappe.db.get_single_value(adaptadores.CONFIG, "nfse_ecpf_ativa"):
		return "certificado"
	return "procuração" if frappe.db.get_single_value(adaptadores.CONFIG, "nfse_procuracao_ativa") else None


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method  # textos iguais para todos; a tela Entrar lê sem login
def caminhos():
	"""Os dois caminhos de cadastro, com a explicação e o custo; o da CNTA diz se já está aberto."""
	fechada = {} if cnta_ativa() else {"aberto": False, "explicacao": CNTA_FECHADA}
	return [{**c, "aberto": True, **(fechada if c["caminho"] == adaptadores.CNTA else {})} for c in CAMINHOS]


@frappe.whitelist(methods=["GET"])
def listar_entidades():
	return frappe.get_all("Entidade", None if cnta_ativa() else {"cnta": 0}, pluck="name", order_by="name")


@frappe.whitelist(methods=["GET"])
def entidade_do_convite(codigo: str):
	"""O nome da Entidade do link de convite. A tela já a deixa escolhida; quem decide e autoriza é a pessoa."""
	return {"entidade": frappe.db.get_value("Entidade", {"convite": codigo})}


@frappe.whitelist(methods=["GET"])
def meu_cadastro():
	caminhoneiro = _meu(criar=False)
	if not caminhoneiro:
		return {"caminhoneiro": None, "da_empresa": bool(empresa.minha_empresa()), "veiculos": [], "apolice": None, "cnta_ativa": cnta_ativa(), "nfse_do_cpf": nfse_do_cpf(), "aviso_email": _email_do_login()}
	return {
		"caminhoneiro": _dados(caminhoneiro, ("name", "cpf", *CAMPOS_CAMINHONEIRO, "avisado_em", "lembrete_mdfe", "whatsapp_aceito", "entidade_aceite_em")),
		"veiculos": veiculos(caminhoneiro.name),
		"apolice": apolice_de("caminhoneiro", caminhoneiro.name),
		"aviso_rntrc": aviso_rntrc(caminhoneiro),
		"rntrc_conferido": rntrc_conferido(caminhoneiro),  # None: a tela pergunta se o RNTRC é o do CNPJ
		"cnta_ativa": cnta_ativa(),
		"nfse_do_cpf": nfse_do_cpf(),
		"aviso_email": caminhoneiro.aviso_email or _email_do_login(),  # para onde vai o aviso de abertura da CNTA
		"whatsapp_ligado": whatsapp.ligado(),
	}


@frappe.whitelist(methods=["POST"])
def salvar_caminhoneiro(
	caminho: str | None = None, nome: str | None = None, celular: str | None = None, rntrc: str | None = None,
	entidade_origem: str | None = None, convite: str | None = None, pix: str | None = None, banco: str | None = None,
	agencia: str | None = None, rntrc_do_cnpj: str | None = None, entidade_aceite: int | str = 0,
):
	"""Cria ou atualiza o cadastro de quem está logado. `convite` (link de convite) vale mais que a lista.
	`entidade_aceite`: a pessoa autorizou, em separado, o uso da filiação (LGPD, art. 11, I). Sair não pede nada."""
	empresa.nao_e_membro(exigir_logada("cpf").name)
	caminhoneiro = _meu(criar=True)
	if convite:
		entidade_origem = frappe.db.get_value("Entidade", {"convite": convite})
		if not entidade_origem:
			frappe.throw(_("Convite inválido."))
	novos = {
		"caminho": caminho,
		"nome": nome,
		"celular": celular,
		"rntrc": rntrc,
		"rntrc_do_cnpj": rntrc_do_cnpj,  # a resposta do caminhoneiro com CNPJ: "Sim" ou "Não" (#54)
		"entidade_origem": entidade_origem,
		"pix": pix,  # onde recebe o frete; a Nota preparada usa esta (#88)
		"banco": banco,
		"agencia": agencia,
	}
	mudou = [c for c, v in novos.items() if v is not None and v != caminhoneiro.get(c)]
	conta_antes = {c: caminhoneiro.get(c) for c in CONTA}
	caminhoneiro.update({c: novos[c] for c in mudou})
	autorizou = bool(cint(entidade_aceite) and caminhoneiro.entidade_origem)
	if autorizou:
		caminhoneiro.entidade_aceite_em = now_datetime()
	elif "entidade_origem" in mudou and entidade_origem:
		frappe.throw(_("Para escolher uma Entidade, marque que autoriza o uso dessa informação. Ou siga sem Entidade."))
	if caminhoneiro.caminho not in (adaptadores.CERTIFICADO_PROPRIO, adaptadores.CNTA):
		frappe.throw(_("Escolha entre Tenho CNPJ e Só tenho CPF."))
	if caminhoneiro.caminho == adaptadores.CNTA and not cnta_ativa():
		caminhoneiro.aviso_cnta = 0  # o app não fala da CNTA com o caminho fechado; a Nota cobra o que faltar quando for a hora
	else:
		caminhoneiro.aviso_cnta = 0
		faltam = [texto for campo, texto in OBRIGATORIOS if not caminhoneiro.get(campo)]
		if faltam:
			*antes, ultimo = faltam
			frappe.throw(_("Informe {0}.").format(f"{', '.join(antes)} e {ultimo}" if antes else ultimo))
	caminhoneiro.save(ignore_permissions=True)
	if "nome" in mudou:  # o autônomo emite com o nome dele; o do CNPJ vem do certificado
		frappe.db.set_value("Emitente", {"cpf": caminhoneiro.cpf, "cnpj": ["is", "not set"]}, "razao_social", caminhoneiro.nome)
	if {*CONTA} & {*mudou}:
		for funcao in frappe.get_hooks("rota_conta_mudou"):
			frappe.get_attr(funcao)(caminhoneiro.name, conta_antes)
	auditoria.registrar("Cadastro do caminhoneiro salvo", mudanca={"campos": mudou}, documento=caminhoneiro)
	if autorizou:  # a prova do consentimento (LGPD, art. 8º, § 2º), sem o nome da Entidade
		auditoria.registrar("Uso da filiação autorizado", mudanca={"texto": AUTORIZACAO}, documento=caminhoneiro)
	return meu_cadastro()


@frappe.whitelist(methods=["POST"])
def mudar_lembrete(ligado: int):
	"""Em Eu: liga ou desliga o lembrete de encerrar o MDF-e (#61)."""
	caminhoneiro = _meu(criar=False)
	if not caminhoneiro:
		frappe.throw(_("Faça o seu cadastro antes."))
	caminhoneiro.db_set("lembrete_mdfe", cint(ligado))
	auditoria.registrar("Lembrete do MDF-e mudado", mudanca={"ligado": cint(ligado)}, documento=caminhoneiro)
	return meu_cadastro()


@frappe.whitelist(methods=["POST"])
def mudar_aviso_email(email: str = ""):
	"""Só com CPF: outro e-mail para o aviso de abertura da CNTA. Vazio, volta a valer o do login."""
	caminhoneiro = _meu(criar=False)
	if not caminhoneiro:
		frappe.throw(_("Faça o seu cadastro antes."))
	email = (email or "").strip().lower()
	if email and ("," in email or validate_email_address(email) != email):  # a função do Frappe aceita uma lista
		frappe.throw(_("Confira o e-mail."))
	caminhoneiro.db_set("aviso_email", None if email == _email_do_login() else email or None)
	auditoria.registrar("E-mail do aviso de abertura mudado", documento=caminhoneiro)  # sem o e-mail: a trilha não se apaga
	return meu_cadastro()


def _email_do_login():
	return exigir_logada("email").email


@frappe.whitelist(methods=["POST"])
def mudar_whatsapp(aceito: int):
	"""Em Eu: aceita ou deixa de aceitar o código e os avisos pelo WhatsApp (#76). O evento guarda o aceite
	(a Meta exige opt-in) e a revogação, a qualquer momento, no mesmo lugar (LGPD art. 8º, § 5º)."""
	caminhoneiro = _meu(criar=False)
	if not caminhoneiro:
		frappe.throw(_("Faça o seu cadastro antes."))
	caminhoneiro.db_set("whatsapp_aceito", cint(aceito))
	auditoria.registrar("WhatsApp aceito mudado", mudanca={"aceito": cint(aceito)}, documento=caminhoneiro)
	return meu_cadastro()


@frappe.whitelist(methods=["POST"])
def salvar_veiculo(nome: str | None = None, **campos):
	"""Inclui um veículo, ou muda o `nome` dado, se for do Caminhoneiro logado."""
	caminhoneiro = _meu(criar=False)
	if not caminhoneiro:
		frappe.throw(_("Faça primeiro o seu cadastro."))
	veiculo = _veiculo(nome, caminhoneiro) if nome else frappe.new_doc("Veiculo")
	veiculo.caminhoneiro = caminhoneiro.name
	gravar_veiculo(veiculo, campos)
	return meu_cadastro()


@frappe.whitelist(methods=["POST"])
def remover_veiculo(nome: str):
	veiculo = _veiculo(nome, _meu(criar=False))
	auditoria.apagar("Veículo removido", veiculo, mudanca={"placa": veiculo.placa})
	return meu_cadastro()


@frappe.whitelist(methods=["POST"])
def salvar_apolice(
	seguradora: str | None = None, seguradora_cnpj: str | None = None, apolice: str | None = None
):
	"""A apólice própria do seguro da carga, que entra em cada Nota em que o seguro é do emitente."""
	caminhoneiro = _meu(criar=False)
	if not caminhoneiro:
		frappe.throw(_("Faça primeiro o seu cadastro."))
	doc = gravar_apolice(
		"caminhoneiro", caminhoneiro.name, {"seguradora": seguradora, "seguradora_cnpj": seguradora_cnpj, "apolice": apolice}
	)
	auditoria.registrar("Apólice salva", mudanca={"seguradora": doc.seguradora, "apolice": doc.apolice}, documento=doc)
	return meu_cadastro()


@frappe.whitelist(methods=["POST"])
def remover_apolice():
	caminhoneiro = _meu(criar=False)
	nome = caminhoneiro and frappe.db.get_value("Apolice", {"caminhoneiro": caminhoneiro.name})
	if nome:
		auditoria.apagar("Apólice removida", frappe.get_doc("Apolice", nome))
	return meu_cadastro()


def aviso_rntrc(caminhoneiro):
	"""O que a pessoa precisa saber do RNTRC dela antes de emitir, ou None. Só avisa, não impede."""
	if not caminhoneiro:
		return None
	return " ".join(a for a in (tabela_do_rntrc.parado(caminhoneiro.rntrc), _aviso_do_dono(caminhoneiro)) if a) or None


def _aviso_do_dono(caminhoneiro):
	"""Caminhoneiro com CNPJ: o RNTRC tem de ser o da empresa, com o caminhão vinculado a ela (#54, revisão de 24/12/2026).

	Para o CNPJ a ANTT inscreve uma ETC, dona, comodatária ou arrendatária do caminhão (Resolução ANTT 5.982/2022,
	art. 4º, II, e, e art. 12); o caminhão do CPF entra no RNTRC da ETC por arrendamento (ANTT, perguntas do
	CIOT, 10.7). Com o RNTRC na Tabela do RNTRC da ANTT, o app confere sozinho; o veículo não está no arquivo, então
	o vínculo do caminhão continua perguntado. Só avisa, não impede emitir. O autônomo só é avisado quando a tabela
	diz que o RNTRC é de outro.

	O MEI (regime 4) pode ser TAC ou ETC na ANTT, e a resolução não diz qual: para ele o aviso só manda confirmar.
	"""
	if caminhoneiro and caminhoneiro.caminho == adaptadores.CNTA and rntrc_conferido(caminhoneiro) is False:
		return _("Pela tabela da ANTT, o RNTRC {0} não é o do seu CPF.").format(caminhoneiro.rntrc)
	if not caminhoneiro or caminhoneiro.caminho != adaptadores.CERTIFICADO_PROPRIO or not caminhoneiro.rntrc:
		return None
	avisos = []
	conferido = rntrc_conferido(caminhoneiro)
	regime = frappe.db.get_value(
		"Emitente", {"pessoa": caminhoneiro.pessoa, "cnpj": ["is", "set"]}, "regime", order_by="modified desc"
	)
	if regime == "4":
		if conferido or (conferido is None and caminhoneiro.rntrc_do_cnpj == "Sim"):
			return None
		if conferido is False:
			avisos.append(_("Pela tabela da ANTT, o RNTRC {0} não é o do seu CNPJ.").format(caminhoneiro.rntrc))
		avisos.append(_("Você é MEI: antes de emitir com o CNPJ, confirme na ANTT a categoria do seu registro e se ele vale para o seu CNPJ."))
		return " ".join(avisos)
	if conferido is False:
		avisos.append(_("Pela tabela da ANTT, o RNTRC {0} não é o do seu CNPJ.").format(caminhoneiro.rntrc))
	if conferido is False or (conferido is None and caminhoneiro.rntrc_do_cnpj == "Não"):
		avisos.append(_(
			"Para emitir com o CNPJ, use o RNTRC da sua empresa, com o caminhão vinculado a ela: o RNTRC do seu CPF "
			"não serve. Se o caminhão está no seu CPF, ele entra no RNTRC da empresa por arrendamento registrado no RNTRC "
			"(ANTT, perguntas do CIOT, 10.7)."
		))  # fmt: skip
	elif conferido is None and caminhoneiro.rntrc_do_cnpj != "Sim":
		avisos.append(_(
			"Confirme em RNTRC se o número informado é o do seu CNPJ: para emitir com o CNPJ, ele precisa ser o "
			"RNTRC da sua empresa. Não conseguimos conferir na tabela da ANTT, que atrasa até cerca de 40 dias."
		))  # fmt: skip
	no_cpf = frappe.get_all(
		"Veiculo",
		{"caminhoneiro": caminhoneiro.name, "tipo": "Tração", "proprietario_sou_eu": 0, "proprietario_documento": caminhoneiro.cpf},
		pluck="placa",
	)
	for placa in no_cpf:
		avisos.append(_(
			"O caminhão {0} está no seu CPF. Para emitir com o CNPJ, ele precisa estar vinculado ao RNTRC da empresa, "
			"por arrendamento registrado no RNTRC (ANTT, perguntas do CIOT, 10.7)."
		).format(formatos.placa(placa)))  # fmt: skip
	if avisos and not regime:
		avisos.append(_("Se você é MEI, confirme na ANTT a categoria do seu registro."))
	return " ".join(avisos) or None


def _confirmado_na_antt(caminhoneiro):
	"""A ANTT respondeu, com o certificado do CNPJ, que este RNTRC é dele e está ativo (rota.emissor.antt)."""
	guardado = frappe.db.get_value(
		"Emitente", {"pessoa": caminhoneiro.pessoa, "cnpj": ["is", "set"]}, "rntrc_antt", order_by="modified desc"
	)
	achado = frappe.parse_json(guardado) if guardado else {}
	return achado.get("situacao") == "Confirmado" and achado["numero"].lstrip("0") == (caminhoneiro.rntrc or "").lstrip("0")


def rntrc_conferido(caminhoneiro):
	"""True ou False se a Tabela do RNTRC diz de quem é o RNTRC; None sem tabela, fora dela ou sem o CNPJ."""
	if not caminhoneiro or caminhoneiro.caminho not in (adaptadores.CERTIFICADO_PROPRIO, adaptadores.CNTA):
		return None
	if caminhoneiro.caminho == adaptadores.CERTIFICADO_PROPRIO and _confirmado_na_antt(caminhoneiro):
		return True
	if not (linha := tabela_do_rntrc.consultar(caminhoneiro.rntrc)):
		return None
	documento = so_documento(linha.documento)
	if caminhoneiro.caminho == adaptadores.CNTA:
		# shortcut: a ANTT mascara o CPF ("515.***.***-72"); só os 5 dígitos que aparecem são comparados.
		cpf = "".join(c for c in caminhoneiro.cpf or "" if c.isdigit())
		return len(documento) == 5 and documento == cpf[:3] + cpf[-2:]
	if len(documento) != 14:
		return False  # CPF, que a ANTT mascara: RNTRC de pessoa física
	cnpj = frappe.db.get_value("Emitente", papel_ativo.emitente_do_caminhoneiro(caminhoneiro.pessoa, cnpj=["is", "set"]) or "-", "cnpj")
	return documento == cnpj if cnpj else None


def avisar_abertura():
	"""Avisa quem deixou o contato para emitir pela CNTA, pela central. O #75 chama ao ligar o caminho da CNTA."""
	for nome in frappe.get_all(
		"Caminhoneiro", {"caminho": adaptadores.CNTA, "aviso_cnta": 1, "avisado_em": ["is", "not set"]}, pluck="name"
	):
		caminhoneiro = frappe.get_doc("Caminhoneiro", nome)
		central.avisar(  # a falha no envio não segura o aviso dos outros: fica na central
			[papel_ativo.do_caminhoneiro(nome)], "plataforma", f"abertura-da-cnta:{nome}:{now_datetime()}", _("O caminho da CNTA abriu"),
			_("O cadastro para emitir pela CNTA já está aberto. Entre no app para terminar o seu cadastro."),
			modelo=modelos_de_email.CNTA_ABRIU, email=caminhoneiro.aviso_email,
		)
		caminhoneiro.db_set("avisado_em", now_datetime())
		auditoria.registrar("Aviso de abertura da CNTA enviado", documento=caminhoneiro)


@frappe.whitelist(methods=["POST"])
def pedir_aviso_da_cnta():
	"""Quem só tem CPF pede para ser avisado quando o caminho da CNTA abrir (#95). Quem já foi avisado uma vez pode pedir de novo."""
	caminhoneiro = _meu(criar=False)
	if not caminhoneiro or caminhoneiro.caminho != adaptadores.CNTA or cnta_ativa():
		frappe.throw(_("Este aviso é só para quem tem só o CPF, enquanto o caminho da CNTA não abre."))
	caminhoneiro.db_set({"aviso_cnta": 1, "avisado_em": None})
	auditoria.registrar("Aviso de abertura da CNTA pedido", documento=caminhoneiro)
	return {"aviso_pedido": True}


def _meu(criar):
	"""O Caminhoneiro da sessão. De quem virou Empresa o registro fica, e quem vale é o cadastro da Empresa."""
	pessoa = exigir_logada("cpf")
	if not criar and empresa.minha_empresa():
		return None
	nome = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa.name})
	if nome and papel_ativo.fora_de(papel_ativo.CAMINHONEIRO):
		return frappe.throw(_(papel_ativo.TROQUE), frappe.PermissionError) if criar else None
	if nome:
		return frappe.get_doc("Caminhoneiro", nome)
	return frappe.new_doc("Caminhoneiro").update({"pessoa": pessoa.name, "cpf": pessoa.cpf}) if criar else None


def veiculos(caminhoneiro):
	return frappe.get_all(
		"Veiculo", {"caminhoneiro": caminhoneiro}, ["name", *CAMPOS_VEICULO], order_by="creation"
	)


def _veiculo(nome, caminhoneiro):
	# Veículo de outro cadastro responde como se não existisse.
	if not caminhoneiro or frappe.db.get_value("Veiculo", nome, "caminhoneiro") != caminhoneiro.name:
		frappe.throw(_("Veículo não encontrado."), frappe.DoesNotExistError)
	return frappe.get_doc("Veiculo", nome)


def _dados(origem, campos):
	return {c: origem.get(c) for c in campos}
