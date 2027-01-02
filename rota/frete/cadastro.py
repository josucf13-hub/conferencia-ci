"""Entrar no Frete (#92): a mesma conta e o mesmo plano do Emissor, com RNTRC, CNH e veículo em ordem.

RNTRC, CNH e veículo bastam para trabalhar; a Entidade de origem é opcional e nunca é consultada aqui para barrar.
Nada é recusado sozinho: o que a Tabela do RNTRC ou o Datavalid não confirmam vai para uma pessoa no Desk
(Validacao do Caminhoneiro). A Empresa provou quem é com o A1 e entra liberada.
"""

from datetime import date

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, getdate, now_datetime

from rota.frete import filas, papel
from rota.nucleo import adaptadores, alertas, avisos, formatos, jobs, motorista, papel_ativo, produtor
from rota.nucleo.cadastro import aviso_rntrc, rntrc_conferido
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc
from rota.nucleo.documentos import so_digitos

EQUIPE = "Equipe da plataforma"  # a `fonte` do que uma pessoa conferiu no Desk
DOCTYPE = "Validacao do Caminhoneiro"
FALTA, EM_CONFERENCIA, EM_ORDEM, RECUSADA = "Falta", "Em conferência", "Em ordem", "Recusada"
CATEGORIAS = ("B", "AB", "C", "AC", "D", "AD", "E", "AE")
TABELA_VELHA = "Tabela do RNTRC"  # alvo do Alerta
DIAS_DA_TABELA = 60
DIAS_DA_CNH = 30


# --- o que o app faz ---


@frappe.whitelist(methods=["POST"])
def entrar():
	"""A tela do Frete: confere de novo o que mudou e diz o que falta em cada validação."""
	eu = papel.ativo()
	por_ler = {"nao_lidos": avisos.nao_lidos(frappe.db.get_value("Pessoa", {"usuario": frappe.session.user}))}
	if eu.empresa:
		aviso = produtor.impedimento(eu.empresa)  # #123: a equipe desligou o produtor rural
		extras = {"produtor": True} if frappe.db.get_value("Empresa", eu.empresa, "cpf") else {}  # não paga o plano de outras pessoas
		if frappe.db.get_value("Caminhoneiro", papel_ativo.antigo(frappe.session.user) or "", "entidade_situacao") == "Suspenso":
			extras["entidade_situacao"] = "Suspenso"  # de antes de virar Empresa: o prazo do recurso segue, e a tela mostra onde recorrer
		return {"papel": eu.papel, "apto": not aviso, "validacoes": [], **extras, **({"aviso": aviso} if aviso else {}), **por_ler}
	return {**situacao(eu.caminhoneiro), **por_ler}


@frappe.whitelist(methods=["POST"])
def salvar_cnh(numero: str, categoria: str, validade: str):
	"""Quem dirige informa a CNH uma vez; o Datavalid confere e, na dúvida, uma pessoa."""
	dono, cpf = _de_quem_e_a_cnh()
	numero, categoria = so_digitos(numero), (categoria or "").strip().upper()
	if len(numero) != 11:
		frappe.throw(_("Número de registro da CNH inválido. São 11 números."))
	if categoria not in CATEGORIAS:
		frappe.throw(_("Escolha a categoria da CNH."))
	try:
		validade = date.fromisoformat(validade)  # o getdate leria o campo vazio como hoje
	except ValueError:
		frappe.throw(_("Validade da CNH inválida. Exemplo: 31/12/2030."))
	if validade < getdate():
		frappe.throw(_("Esta CNH está vencida. Informe a nova."))
	v = _ler(dono, "CNH")
	if not v or (v.numero, v.categoria, v.validade) != (numero, categoria, validade):  # igual não gasta outra consulta
		duvida = _duvida_da_cnh(cpf, numero, categoria, validade)
		_gravar(dono, "CNH", "Datavalid", duvida, numero=numero, categoria=categoria, validade=validade)
	return situacao(dono["caminhoneiro"]) if "caminhoneiro" in dono and not papel_ativo.fora_de(papel_ativo.CAMINHONEIRO) else cnh_de(logada())


def _de_quem_e_a_cnh():
	"""({"caminhoneiro"} ou, do Motorista que não é Caminhoneiro (#112), {"pessoa"}, o CPF)."""
	eu, pessoa = papel.ativo_ou_motorista(), logada("name", "cpf")
	dono = _dono_da_cnh(pessoa.name)
	if not eu.caminhoneiro and not motorista.dirige():
		frappe.throw(_("Só quem dirige informa a CNH aqui."), frappe.PermissionError)
	return dono, pessoa.cpf


# --- para o resto do Frete ---


def situacao(caminhoneiro):
	"""O que falta em cada validação. `apto`: pode trabalhar. Quem chama já conferiu a permissão."""
	c = frappe.get_doc("Caminhoneiro", caminhoneiro)
	validacoes = [
		{"nome": nome, "situacao": situacao_, "texto": texto}
		for nome, (situacao_, texto) in (("RNTRC", _rntrc(c)), ("CNH", _cnh({"caminhoneiro": c.name})), ("Veículo", _veiculo(c)))
	]
	return {
		"papel": "Caminhoneiro",
		"apto": all(v["situacao"] == EM_ORDEM for v in validacoes),
		"validacoes": validacoes,
		"aviso": aviso_rntrc(c),
		"cnh": _ler({"caminhoneiro": c.name}, "CNH", ["numero", "categoria", "validade"]),
		"entidade": c.entidade_origem,
		"entidade_situacao": c.entidade_situacao,
	}


def cnh_de(pessoa):
	"""{"situacao", "texto", "cnh"} da CNH de quem dirige, com as mesmas conferências do aceite."""
	dono = _dono_da_cnh(pessoa)
	situacao_, texto = _cnh(dono)
	return {"situacao": situacao_, "texto": texto, "cnh": _ler(dono, "CNH", ["numero", "categoria", "validade"])}


def _dono_da_cnh(pessoa):
	caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa})
	return {"caminhoneiro": caminhoneiro} if caminhoneiro else {"pessoa": pessoa}


# --- cada validação ---


def _rntrc(c):
	"""Confere de novo na tabela da ANTT a cada chamada: ela muda todo mês."""
	if not c.rntrc:
		return FALTA, _("Informe o RNTRC na tela Documentos.")
	linha = tabela_do_rntrc.consultar(c.rntrc)
	if linha and rntrc_conferido(c) is None:
		return FALTA, _("Envie o certificado A1 na tela Documentos: é com ele que conferimos se o RNTRC é do seu CNPJ.")
	duvida = _duvida_do_rntrc(c, linha)
	v = _ler({"caminhoneiro": c.name}, "RNTRC")
	# A decisão da pessoa vale para este RNTRC até a tabela dizer outra coisa.
	decidida = v and v.fonte == EQUIPE and v.numero == c.rntrc and duvida and (not linha or v.motivo == duvida)
	if not decidida and (not v or (v.numero, v.motivo, v.fonte) != (c.rntrc, duvida, None if duvida else "Tabela da ANTT")):
		_gravar({"caminhoneiro": c.name}, "RNTRC", "Tabela da ANTT", duvida, numero=c.rntrc)
		v = _ler({"caminhoneiro": c.name}, "RNTRC")
	return _dizer(v)


def _duvida_do_rntrc(c, linha):
	if not linha:
		return _("RNTRC fora da tabela da ANTT.") if _tabela_de() else _("Nenhuma tabela da ANTT carregada.")
	if rntrc_conferido(c) is False:
		return _("Na tabela da ANTT, este RNTRC é de outro documento: {0}.").format(formatos.documento(linha.documento))
	if (linha.situacao or "").strip().upper() != "ATIVO":
		return _("Na tabela da ANTT, a situação deste RNTRC é {0}.").format(linha.situacao)
	return None


def _tabela_de():
	"""Quando a tabela entrou; None sem tabela (o get_single_value devolveria a hora de agora)."""
	return frappe.get_single("Tabela do RNTRC").carregada_em


def _cnh(dono):
	v = _ler(dono, "CNH")
	if not v:
		return FALTA, _("Informe a sua CNH.")
	if v.validade < getdate():
		return FALTA, _("A sua CNH venceu em {0}. Informe a nova.").format(formatos.data(v.validade))
	return _dizer(v)


def _duvida_da_cnh(cpf, numero, categoria, validade):
	try:
		diferentes = adaptadores.adaptador("cnh").conferir(cpf, numero, categoria, validade)
	except Exception:
		frappe.log_error("CNH: Datavalid não respondeu")
		frappe.clear_messages()
		return _("O Datavalid não respondeu.")
	return _("No Datavalid não confere: {0}.").format(", ".join(diferentes)) if diferentes else None


def _veiculo(c):
	if frappe.db.exists("Veiculo", {"caminhoneiro": c.name, "tipo": "Tração"}):
		return EM_ORDEM, _("Caminhão cadastrado.")
	return FALTA, _("Cadastre o caminhão na tela Documentos.")


def _dizer(v):
	if v.situacao == EM_ORDEM:
		return EM_ORDEM, _("Conferido.")
	if v.situacao == RECUSADA:
		return RECUSADA, _("{0} Corrija o dado ou fale com a gente em Ajuda e chamados.").format(v.resposta)
	return EM_CONFERENCIA, _("Uma pessoa da nossa equipe está conferindo.")


def _ler(dono, tipo, campos=("situacao", "numero", "categoria", "validade", "motivo", "fonte", "resposta")):
	return frappe.db.get_value(DOCTYPE, {**dono, "tipo": tipo}, list(campos), as_dict=True)


def _gravar(dono, tipo, fonte, duvida, **dados):
	"""Uma linha por Caminhoneiro (ou Pessoa) e tipo. Com `duvida`, vai para uma pessoa no Desk."""
	nome = frappe.db.get_value(DOCTYPE, {**dono, "tipo": tipo})
	doc = frappe.get_doc(DOCTYPE, nome) if nome else frappe.new_doc(DOCTYPE)
	# O app confere de novo a cada entrada: o prazo de quem já espera não recomeça.
	ate = (doc.situacao == EM_CONFERENCIA and doc.decidir_ate) or filas.prazo(frappe.get_cached_doc("Parametros do Frete").prazo_da_revisao)
	doc.update({
		**dono, "tipo": tipo, "motivo": duvida, "resposta": None, "conferido_por": None,
		"situacao": EM_CONFERENCIA if duvida else EM_ORDEM, "fonte": None if duvida else fonte,
		"conferido_em": None if duvida else now_datetime(), "decidir_ate": ate if duvida else None, **dados,
	})  # fmt: skip
	doc.flags.do_app = True
	# Exceção listada em ci/regras.py: o Caminhoneiro só lê a própria validação; quem grava é o servidor.
	doc.save(ignore_permissions=True)


# --- ganchos (hooks.py) ---


def pendencias():
	"""rota_pendencias_de_producao: sem a tabela, todo RNTRC vai para uma pessoa."""
	if _tabela_de():
		return []
	return [{"item": _("Tabela do RNTRC: anexe o CSV da ANTT e toque em Atualizar"), "trava": adaptadores.FRETE, "link": "/desk/tabela-do-rntrc"}]


def avisar_cnh():
	"""Job diário: a CNH do Caminhoneiro e do Motorista, uma vez a 30 dias do fim e uma no dia (ou na semana seguinte, se o
	job parou). A central recusa a segunda da mesma validade."""
	if not papel.ligado():
		return
	perto = {"tipo": "CNH", "situacao": ["!=", RECUSADA], "validade": ["between", [add_days(getdate(), -7), add_days(getdate(), DIAS_DA_CNH)]]}
	nomes = frappe.db.get_values(DOCTYPE, perto, ["name", "caminhoneiro", "pessoa", "validade"])
	jobs.um_a_um("CNH vencendo não avisada", nomes, _avisar_cnh)


def _avisar_cnh(cnh):
	nome, caminhoneiro, pessoa, validade = cnh
	if caminhoneiro:
		quem = papel_ativo.do_caminhoneiro(caminhoneiro)
	elif frappe.db.exists("Motorista", {"pessoa": pessoa, "acesso": "Ativo"}):
		quem = papel_ativo.destino(pessoa, "motorista")
	else:
		return  # não dirige mais para ninguém
	fim = validade <= getdate()
	avisos.avisar(
		[quem], "vencimento", f"cnh:{nome}:{validade}:{0 if fim else DIAS_DA_CNH}",
		_("A sua CNH venceu") if validade < getdate() else _("A sua CNH vence hoje") if fim else _("A sua CNH está para vencer"),
		_("A validade da sua CNH é {0}. Depois dela, você não pega Frete nem dirige pelo app. Renove e informe a nova no app.").format(formatos.data(validade)), tela="frete" if caminhoneiro else "frete/motorista",
	)  # fmt: skip


def avisar_tabela_velha():
	"""Job diário: um Alerta no Desk quando a tabela carregada tem mais de 60 dias; a nova fecha o Alerta."""
	# Conta da carga, e não do mês do arquivo: a ANTT publica com até 40 dias de atraso.
	carregada = _tabela_de()
	if papel.ligado() and carregada and date_diff(getdate(), carregada) > DIAS_DA_TABELA:
		alertas.abrir(
			TABELA_VELHA,
			_("A tabela da ANTT foi carregada em {0}, há mais de {1} dias. Anexe o arquivo do mês e toque em Atualizar.").format(
				formatos.data(carregada), DIAS_DA_TABELA
			),
		)
	else:
		alertas.fechar(TABELA_VELHA)


def apagar(pessoa, emitentes):
	"""rota_ao_excluir_conta: o RNTRC, a CNH e as revisões de agenda saem com o cadastro (#72)."""
	frappe.db.delete(DOCTYPE, {"pessoa": pessoa})  # a CNH de quem só dirige para outros (#112)
	caminhoneiros = frappe.db.get_values("Caminhoneiro", {"pessoa": pessoa}, "name", pluck=True)
	if caminhoneiros:
		for doctype in (DOCTYPE, "Revisao da Agenda"):
			frappe.db.delete(doctype, {"caminhoneiro": ["in", caminhoneiros]})
