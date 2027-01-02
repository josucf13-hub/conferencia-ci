"""Valor da Assinatura e repasse pelo split: por veículo de tração, mensal ou anual."""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, date_diff, flt, getdate, now_datetime

from rota.nucleo import adaptadores, auditoria, correio, modelos_de_email, papel_ativo, parecer
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import com_operadora
from rota.nucleo.plano import asaas
from rota.nucleo.plano.ciclo import da_assinatura, gravar_cobranca, inicio_do_periodo, ligada, renovacao

CAMPOS_DA_CADEIA = [
	"name", "cnpj", "entidade_pai", "percentual_repasse", "carteira_asaas", "repasse_revisado", "cnta", "termo_aceito_em", "teto_da_rede",
]  # fmt: skip


def ao_mudar_veiculo(doc, method=None):
	"""doc_events do Veiculo: o valor novo vale para a cobrança seguinte."""
	if doc.tipo != "Tração" and not doc.has_value_changed("tipo"):
		return
	if doc.empresa:
		emitente = frappe.db.get_value("Empresa", doc.empresa, "emitente")
	else:
		pessoa = frappe.db.get_value("Caminhoneiro", doc.caminhoneiro, "pessoa")
		emitente = pessoa and papel_ativo.emitente_do_caminhoneiro(pessoa, cnpj=["is", "set"])
	nome = emitente and frappe.db.get_value("Assinatura", {"emitente": emitente, "situacao": "Assinada"})
	if nome and ligada():
		try:
			atualizar_valor(frappe.get_doc("Assinatura", nome))
		except Exception:
			frappe.log_error(f"Plano: valor de {nome} não mudou no Asaas")  # o job diário tenta de novo


CONTRATADO = {"plano_preco_veiculo": "preco_veiculo", "plano_preco_fixo": "preco_fixo", "plano_desconto_anual": "desconto_anual"}


def precos(a, config):
	"""Os de quem já assinou são os do dia em que assinou: mudar a tabela no Desk não muda o plano de ninguém (cobranca.md, 4)."""
	if a.situacao == "Assinada" and a.preco_veiculo:
		return frappe._dict({campo: a.get(contratado) for campo, contratado in CONTRATADO.items()})
	return config


def valor_mensal(a, config):
	"""(valor por mês, veículos de tração, se é o valor fixo). Na de um patrocinador, a soma dos patrocinados (#119)."""
	config = precos(a, config)
	if a.patrocinador:
		return sum(mes for _m, mes in patrocinados(a, config)), 0, False
	empresa_ = frappe.db.get_value("Empresa", {"emitente": a.emitente})
	if empresa_:
		veiculos = frappe.db.count("Veiculo", {"empresa": empresa_, "tipo": "Tração"})
		if not veiculos:
			return flt(config.plano_preco_fixo), 0, True
	else:
		pessoa = frappe.db.get_value("Emitente", a.emitente, "pessoa")
		caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa}) or ""
		veiculos = frappe.db.count("Veiculo", {"caminhoneiro": caminhoneiro, "tipo": "Tração"})
	return flt(config.plano_preco_veiculo) * max(veiculos, 1), veiculos, False


def patrocinados(a, config):
	"""[(Assinatura do patrocinado, mês cheio dele)] de quem entra na próxima cobrança única do patrocinador (#119). O preço é o
	do dia em que o patrocinador assinou, também para quem entrou depois."""
	config = precos(a, config)
	filtros = [["patrocinador", "=", a.patrocinador], ["situacao", "=", "Ativa"], ["entra_em", "is", "set"]]
	if proxima := renovacao(a):
		filtros.append(["entra_em", "<=", proxima])
	deles = [frappe.get_doc("Assinatura", {"cnpj": cnpj}) for cnpj in frappe.get_all("Cobertura", filtros, pluck="cnpj", order_by="creation asc")]
	return [(m, valor_mensal(m, config)[0]) for m in deles]


def valor_anual(mensal, config):
	return flt(mensal * 12 * (1 - flt(config.plano_desconto_anual) / 100), 2)


def cadeia_de_repasse(a):
	"""Split do Asaas pela cadeia da Entidade de origem da Empresa ou do caminhoneiro com CNPJ. Vazio na cadeia da CNTA sem o Parecer (#127).
	A parte de quem ainda não pode receber sobe para a Entidade de cima; sem ninguém acima, fica na plataforma.
	Na de um patrocinador, a origem é a de cada patrocinado, no peso do valor dele (#119)."""
	if a.patrocinador:
		return _repasse_dos_patrocinados(a)
	empresa = frappe.db.get_value("Empresa", {"emitente": a.emitente}, ["entidade_origem"], as_dict=True)
	if empresa:
		origem = empresa.entidade_origem
	else:
		pessoa = frappe.db.get_value("Emitente", a.emitente, "pessoa")
		origem = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa, "entidade_aceite_em": ["is", "set"]}, "entidade_origem")
	entidades = cadeia(origem)
	if any(e.cnta for e in entidades) and not parecer.registrado(parecer.CADEIA_DA_CNTA):
		return []
	repasse, parte = [], 0
	for e in entidades:
		parte += flt(e.percentual_repasse)
		if parte > 0 and recebe(e):
			repasse.append({"walletId": e.carteira_asaas, "percentualValue": flt(parte)})
			parte = 0
	return repasse


def _repasse_dos_patrocinados(a):
	partes, total = {}, 0
	for m, mes in patrocinados(a, frappe.get_cached_doc(adaptadores.CONFIG)):
		total += mes
		for p in cadeia_de_repasse(m):
			partes[p["walletId"]] = partes.get(p["walletId"], 0) + mes * p["percentualValue"]
	# O Asaas aceita 4 casas no percentual (docs.asaas.com/docs/split-de-pagamentos, conferida em 25/12/2026).
	return [{"walletId": w, "percentualValue": flt(v / total, 4)} for w, v in partes.items()]


def recebe(e):
	"""Subconta conferida pela equipe e, abaixo da primeira Entidade, o termo da rede aceito (#118)."""
	com_termo = not e.entidade_pai or (e.termo_aceito_em and not parecer.falta(parecer.TERMO_DA_REDE))
	return bool(e.carteira_asaas and e.repasse_revisado and com_termo)


def na_cadeia_da_cnta(entidade):
	return bool(entidade.cnta) or any(e.cnta for e in cadeia(entidade.entidade_pai))


def niveis_abaixo(nome):
	filhas = frappe.get_all("Entidade", {"entidade_pai": nome}, pluck="name")
	return max((1 + niveis_abaixo(f) for f in filhas), default=0)


def cadeia(nome):
	"""A Entidade `nome` e as de cima, até a primeira da rede."""
	achadas, vistas = [], set()
	while nome and nome not in vistas:
		vistas.add(nome)
		e = frappe.db.get_value(
			"Entidade", nome, CAMPOS_DA_CADEIA, as_dict=True
		)
		if not e:
			break
		achadas.append(e)
		nome = e.entidade_pai
	return achadas


def atualizar_valor(a):
	if a.pausada_em:
		return  # a vencida que falta pagar fica com o valor dela; o job diário muda depois de retomar
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	mensal, _veiculos, _fixo = valor_mensal(a, config)
	novo = mensal if a.ciclo == "Mensal" else valor_anual(mensal, precos(a, config))
	if not novo:
		return  # shortcut: patrocinador só com gente que já pagou além da renovação; a cobrança dela sai com o valor de antes
	repasse = cadeia_de_repasse(a)
	if flt(novo, 2) == flt(a.valor, 2) and repasse == frappe.parse_json(a.repasse or "[]"):
		return  # a troca de Entidade ou de percentual vale na próxima cobrança (#118)
	api = asaas.adaptador(a)
	api.mudar(a.asaas_assinatura, novo, repasse)
	antes = a.valor
	# No patrocínio quem aumenta o valor é gente nova, que já tem a cobrança de entrada (o TAC só tem um caminhão).
	avulsa = _proporcional(a, flt(novo) - flt(a.valor)) if a.ciclo == "Anual" and not a.patrocinador else 0
	if avulsa:
		# shortcut: se a gravação abaixo falhar depois da cobrança criada, ela fica só no Asaas (externalReference
		# aponta a Assinatura); trocar por fila com reconciliação se acontecer.
		descricao = com_operadora(_("Plano Nota Fácil Caminhoneiro: veículo de tração novo até a renovação"))
		gravar_cobranca(a, api.avulsa(a.asaas_cliente, avulsa, getdate(), descricao, a.name, repasse))
	a.update({"valor": novo, "repasse": frappe.as_json(repasse)})
	a.save(ignore_permissions=True)
	auditoria.registrar("Valor do plano mudou", mudanca={"de": antes, "para": novo, "avulsa": avulsa}, documento=a)


def _proporcional(a, diferenca):
	"""No anual, a parte da diferença por ano que cabe ao tempo que falta de cada ano já pago."""
	hoje, total = getdate(), 0
	for c in a.cobrancas:
		if c.situacao == "Paga" and da_assinatura(c, a):
			inicio = inicio_do_periodo(c)
			fim = add_months(inicio, 12)
			if fim > hoje:
				total += diferenca * date_diff(fim, max(hoje, inicio)) / date_diff(fim, inicio)
	return flt(total, 2) if diferenca > 0 else 0


def conferir_uso(a, config):
	limite = cint(config.plano_alerta_notas)
	if not limite or (a.alerta_uso_em and date_diff(getdate(), a.alerta_uso_em) < 30):
		return
	_mensal, veiculos, _fixo = valor_mensal(a, config)
	notas = frappe.db.count(
		"Documento da Nota",
		{"emitente": a.emitente, "tipo": "CT-e", "situacao": "Autorizado", "creation": [">=", add_days(now_datetime(), -30)]},
	)
	if notas <= limite * max(veiculos, 1):
		return
	for destino in (config.alertas_destino or "").split():
		correio.enviar(
			destino,
			modelos_de_email.USO_ACIMA,
			{"notas": notas, "veiculos": veiculos, "assinatura": a.name},
		)
	a.db_set("alerta_uso_em", getdate())
	auditoria.registrar("Alerta de uso acima do normal", mudanca={"notas": notas, "veiculos": veiculos}, documento=a)
