"""Por quanto tempo o Frete guarda dados de pessoas (#124, docs/fluxos.md, Trilha de auditoria).

Cinco anos depois da conclusão, o Frete sai com tudo o que se liga a ele: Viagem, registros, fotos, comprovantes e versões.
Na trilha, o evento fica e só os dados dele saem, no mesmo prazo, sem mexer no encadeamento (rota.nucleo.auditoria). A Nota
não é daqui: tem o prazo fiscal. Processo em andamento, marcado pela equipe no Frete, suspende tudo; a Ocorrência, o
cancelamento e o recurso ainda abertos também.

[ABERTO] Os 5 anos esperam o jurídico (docs/ripd.md).
"""

import frappe
from frappe.utils import add_days, add_years, getdate
from rq.timeouts import JobTimeoutException

from rota.frete import carga as cargas, contratacao, despesa, dividida
from rota.nucleo import auditoria

FRETE, VIAGEM, CARGA, CONTRATO = "Frete", "Viagem", "Carga", "Contrato por Periodo"
PONTO = "Ponto do Trajeto"
DO_LINK = ("email", "codigo")  # do Convite do Recebedor
DIAS_DO_EMAIL = 30  # o mesmo prazo dos pontos do trajeto: o tempo de contestar a entrega
ANOS = auditoria.ANOS_DA_CONCLUSAO
# O Frete `f` que ainda não acabou, ou que tem processo: o prazo dele não corre.
EM_ABERTO = """(f.situacao not in ('Concluído', 'Cancelado') or f.processo_em_andamento = 1
	or exists (select 1 from `tabViagem` v where v.frete = f.name and v.guardar_pontos = 1))"""
# O cancelado não tem data própria: vale a da última mudança nele. A Ocorrência encerrada depois, também a do outro Frete do
# repasse (#114), empurra o começo (#127).
_ENCERRADA_EM = "coalesce((select {} max(o.encerrada_em) from {}), f.creation)"
# Uma busca por caminho, e a dos filhos começando por eles: com `in (f.name, f.frete_pai)`, ou na ordem que o banco escolhe, cada
# Frete lê todas as Ocorrências.
ACABOU_EM = f"""greatest(coalesce(f.concluido_em, f.modified),
	{_ENCERRADA_EM.format("", "`tabOcorrencia` o where o.frete = f.name")},
	{_ENCERRADA_EM.format("", "`tabOcorrencia` o where o.frete = f.frete_pai")},
	{_ENCERRADA_EM.format("straight_join", "`tabFrete` g join `tabOcorrencia` o on o.frete = g.name where g.frete_pai = f.name")})"""
# Como se chega do registro `x` ao Frete `f`: pelo próprio DocType ou pelo primeiro destes campos que ele tiver.
DO_PROPRIO = {FRETE: "f.name = x.name", CARGA: "f.carga = x.name", CONTRATO: "f.contrato = x.name"}
PELO_CAMPO = {
	"frete": "f.name = x.frete",
	"viagem": "f.name = (select w.frete from `tabViagem` w where w.name = x.viagem)",
	"carga": "f.carga = nullif(x.carga, '')",  # o Frete externo tem a Carga em branco
}


def diario():
	"""Job diário: conta o prazo dos eventos, apaga os dados deles que venceram e só depois os Fretes, porque a conta
	precisa do Frete."""
	for doctype in _doctypes():
		_suspender(doctype, "f.processo_em_andamento = 1")
		auditoria.contar_da_conclusao(
			doctype, f"(select if(sum({EM_ABERTO}), null, coalesce(max({ACABOU_EM}), e.momento)) from `tabFrete` f where {_liga(doctype)})"
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a conta trava a trilha, e quem emite uma Nota grava nela
	auditoria.apagar_dados_vencidos()
	_apagar_emails()
	limite = add_years(getdate(), -ANOS)
	for doctype, vencidos, apaga in (
		(FRETE, f"select f.name from `tabFrete` f where f.creation < %(limite)s and not {EM_ABERTO} and date({ACABOU_EM}) < %(limite)s", apagar),
		(CARGA, """select x.name from `tabCarga` x where x.situacao not in %(abertas)s and x.modified < %(limite)s
			and not exists (select 1 from `tabFrete` f where f.carga = x.name)""", _apagar_cargas),
		(CONTRATO, """select x.name from `tabContrato por Periodo` x where x.situacao = 'Encerrado' and x.modified < %(limite)s
			and not exists (select 1 from `tabFrete` f where f.contrato = x.name)""", lambda nomes: despesa.apagar_de_vez(CONTRATO, nomes)),
		("Bloqueio do Frete", "select name from `tabBloqueio do Frete` where situacao != 'Bloqueado' and liberado_em < %(limite)s", _apagar_bloqueios),
	):  # fmt: skip
		# nosemgrep: frappe-sql-format-injection  # só constantes deste arquivo
		for nome in frappe.db.sql(vencidos, {"limite": limite, "abertas": cargas.ABERTAS}, pluck=True):
			_um(doctype, nome, apaga)


def _um(doctype, nome, apaga):
	"""Um por transação: o que falhar fica para amanhã e não segura os outros."""
	try:
		auditoria.registrar("Dados apagados no fim do prazo", documento=frappe._dict(doctype=doctype, name=nome))
		apaga([nome])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # cada registro sai inteiro ou não sai
	except JobTimeoutException:  # o tempo do job acabou: os que faltam ficam para a próxima volta
		frappe.db.rollback()
		raise
	except Exception:
		frappe.db.rollback()
		frappe.log_error(f"Fim do prazo de guarda: {doctype} {nome}")


def suspender(frete, valor):
	"""Os dados dos eventos deste Frete: suspensos (1), ou de volta ao prazo (0)."""
	for doctype in _doctypes():
		_suspender(doctype, "f.name = %(frete)s", valor, {"frete": frete})


def _suspender(doctype, quais, valor=1, valores=None):
	auditoria.suspender(doctype, f"exists (select 1 from `tabFrete` f where {quais} and {_liga(doctype)})", valor, valores)


def apagar(fretes):
	"""Estes Fretes e todo registro que se liga a eles ou às Viagens deles, com fotos, versões e comentários."""
	if not fretes:  # com a lista vazia, o filtro traria o que tem o campo em branco
		return
	viagens = _nomes(VIAGEM, {"frete": ["in", fretes]})
	dividida.ao_apagar(fretes, viagens)
	if viagens:
		frappe.db.delete(PONTO, {"viagem": ["in", viagens]})  # são centenas por Viagem, sem foto nem versão
	_apagar_ligados({"frete": fretes, "viagem": viagens})
	despesa.apagar_de_vez(VIAGEM, viagens)
	despesa.apagar_de_vez(FRETE, fretes)


def ao_excluir_conta(pessoa, emitentes):
	"""rota_ao_excluir_conta, o último do Frete: o que os outros não apagam e ligaria o código a alguém. O Frete em si fica até
	o fim do prazo, só com códigos: é a prova do outro lado."""
	cpf = frappe.db.get_value("Pessoa", pessoa, "cpf")
	caminhoneiros = _nomes("Caminhoneiro", {"pessoa": pessoa})
	if caminhoneiros:
		for frete, carga in frappe.db.get_values(FRETE, {"caminhoneiro": ["in", caminhoneiros], "situacao": "Convidado"}, ["name", "carga"]):
			contratacao._encerrar_convite(frete, carga)
		# A escolhida virou Frete e sai com ele.
		despesa.apagar_de_vez("Candidatura", _nomes("Candidatura", {"caminhoneiro": ["in", caminhoneiros], "situacao": ["!=", "Escolhida"]}))
	_apagar_trajetos(pessoa, caminhoneiros)
	if cpf:  # com o campo vazio, o filtro traria os registros de todo mundo
		_tirar_o_cpf(cpf)
		despesa.apagar_de_vez("Revisao do Vinculo", _nomes("Revisao do Vinculo", {"motorista": ["in", [*_nomes("Motorista", {"cpf": cpf}), "-"]]}))
	_apagar_versoes_com([VIAGEM], pessoa)  # o nome de quem dirige muda junto com o código
	_apagar_versoes("Recebedor", _nomes("Recebedor", {"pessoa": pessoa}), "nome")
	cnpjs = frappe.db.get_values("Emitente", {"name": ["in", emitentes]}, "cnpj", pluck=True) if emitentes else []
	if documentos := [d for d in (cpf, *cnpjs) if d]:
		_soltar_bloqueios(documentos)
	_apagar_enderecos(contratacao._da_pessoa(emitentes))


# --- por dentro ---


def _tirar_o_cpf(cpf):
	"""De quem dirigiu, de quem contratou com CPF e de quem registrou o CIOT ou o Vale-Pedágio. A Nota guarda o que a lei manda."""
	encerrado = {"situacao": ["in", ("Concluído", "Cancelado")], "processo_em_andamento": 0}
	for campo in ("condutor_cpf", "destinatario_documento", "vale_pedagio_pagador"):
		for frete in _nomes(FRETE, {campo: cpf, **encerrado}):
			frappe.db.set_value(FRETE, frete, campo, None, update_modified=False)
	for ciot, frete in frappe.db.get_values("CIOT do Frete", {"documento": cpf}, ["name", "parent"]):
		if frappe.db.exists(FRETE, {"name": frete, **encerrado}):
			frappe.db.set_value("CIOT do Frete", ciot, "documento", None, update_modified=False)
	# Quem recebia a Carga: com a Viagem aberta, o documento ainda é o que diz quem pode confirmar a entrega.
	for convite, viagem in frappe.db.get_values("Convite do Recebedor", {"documento": cpf}, ["name", "viagem"]):
		if frappe.db.exists(FRETE, {"name": frappe.db.get_value(VIAGEM, viagem, "frete") or "-", **encerrado}):
			frappe.db.set_value("Convite do Recebedor", convite, dict.fromkeys(("documento", "razao_social", *DO_LINK)), update_modified=False)
	_apagar_versoes_com(_doctypes(), cpf)  # também a do Frete em que ela dirigiu e outra pessoa assumiu


def _apagar_emails():
	"""O e-mail de quem recebe só serve para mandar o link; DIAS_DO_EMAIL depois do Frete, sai com o link."""
	convites = frappe.db.sql(  # nosemgrep: frappe-sql-format-injection  # só constantes deste arquivo
		f"""select c.name from `tabConvite do Recebedor` c join `tabViagem` w on w.name = c.viagem join `tabFrete` f on f.name = w.frete
		where c.email is not null and not {EM_ABERTO} and {ACABOU_EM} < %s""",
		add_days(getdate(), -DIAS_DO_EMAIL), pluck=True,
	)  # fmt: skip
	if convites:
		frappe.db.set_value("Convite do Recebedor", {"name": ["in", convites]}, dict.fromkeys(DO_LINK), update_modified=False)
		_apagar_versoes("Convite do Recebedor", convites, "email")


def _apagar_trajetos(pessoa, caminhoneiros):
	"""Os pontos do trajeto vieram do consentimento dela: saem já, e não em 30 dias, se nada aberto precisa deles."""
	dirigidas = _nomes(VIAGEM, {"condutor": pessoa, "guardar_pontos": 0})
	if caminhoneiros:
		dirigidas += _nomes(VIAGEM, {"caminhoneiro": ["in", caminhoneiros], "condutor": ["is", "not set"], "guardar_pontos": 0})
	if dirigidas:
		dividida.separar_os_pontos(dirigidas)
		frappe.db.delete(PONTO, {"viagem": ["in", dirigidas]})


def _apagar_versoes(doctype, nomes, campo):
	"""A versão antiga repete o valor que acabou de sair do campo."""
	if nomes:
		frappe.db.delete("Version", {"ref_doctype": doctype, "docname": ["in", nomes], "data": ["like", f'%"{campo}"%']})


def _apagar_versoes_com(doctypes, texto):
	"""As do Frete com processo em andamento, e as da Viagem dele, ficam."""
	# shortcut: lê todas as versões destes DocTypes; pôr na fila quando a exclusão passar de segundos.
	com_processo = _nomes(FRETE, {"processo_em_andamento": 1})
	viagens = _nomes(VIAGEM, {"frete": ["in", com_processo]}) if com_processo else []
	ficam = [*com_processo, *viagens, "-"]
	frappe.db.delete("Version", {"ref_doctype": ["in", doctypes], "docname": ["not in", ficam], "data": ["like", f"%{texto}%"]})


def _soltar_bloqueios(documentos):
	"""O bloqueio liberado não serve mais e sai. O em vigor fica só com o CPF ou CNPJ, sem o nome: sem ele, bastaria excluir a
	conta e voltar."""
	dela = {"documento": ["in", documentos]}
	_apagar_bloqueios(_nomes("Bloqueio do Frete", {**dela, "situacao": "Liberado"}))
	if em_vigor := _nomes("Bloqueio do Frete", dela):
		recursos = _nomes("Recurso do Bloqueio", {"bloqueio": ["in", em_vigor]})
		for doctype, nomes in (("Bloqueio do Frete", em_vigor), ("Recurso do Bloqueio", recursos)):
			for nome in nomes:
				frappe.db.set_value(doctype, nome, "nome", None, update_modified=False)
			_apagar_versoes(doctype, nomes, "nome")


def _apagar_enderecos(empresas):
	"""As Cargas do produtor rural que nunca viraram Frete perdem o endereço e o ponto, que costumam ser os da casa dele."""
	for empresa in empresas:
		sem_frete = [c for c in _nomes(CARGA, {"empresa": empresa}) if not frappe.db.exists(FRETE, {"carga": c})]
		if sem_frete:
			frappe.db.set_value("Parada da Carga", {"parent": ["in", sem_frete], "parenttype": CARGA}, {"endereco": None, "latitude": 0, "longitude": 0})
			_apagar_versoes(CARGA, sem_frete, "endereco")


def _apagar_cargas(nomes):
	_apagar_ligados({"carga": nomes})
	despesa.apagar_de_vez(CARGA, nomes)


def _apagar_bloqueios(nomes):
	despesa.apagar_de_vez("Recurso do Bloqueio", _nomes("Recurso do Bloqueio", {"bloqueio": ["in", nomes]}))
	despesa.apagar_de_vez("Bloqueio do Frete", nomes)


def _apagar_ligados(donos):
	for doctype in _doctypes():
		if doctype in DO_PROPRIO or doctype == VIAGEM:
			continue
		for campo, nomes in donos.items():
			if nomes and frappe.get_meta(doctype).has_field(campo):
				despesa.apagar_de_vez(doctype, _nomes(doctype, {campo: ["in", nomes]}))


def _doctypes():
	"""Os registros do Frete, pelo próprio módulo: DocType novo entra sozinho."""
	return _nomes("DocType", {"module": "Frete", "istable": 0, "issingle": 0})


def _liga(doctype):
	campos = frappe.get_meta(doctype)
	return DO_PROPRIO.get(doctype) or next((sql for campo, sql in PELO_CAMPO.items() if campos.has_field(campo)), "false")


def _nomes(doctype, filtros):
	return frappe.db.get_values(doctype, filtros, "name", pluck=True)
