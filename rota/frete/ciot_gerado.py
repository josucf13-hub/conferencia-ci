"""O CIOT que o app gera para a Transportadora com mais de 3 caminhões (#113).

Quem gera e o piso são os de `rota.frete.ciot`. Aqui fica só a conversa com o Emissor (`rota.emissor.ciot_da_viagem`), por uma
referência em texto: a linha entra no Frete como "Gerando" na mesma transação do pedido, o worker do Emissor fala com a ANTT, e
o Frete relê a resposta quando o Emissor avisa, quando alguém abre a tela e no job de 5 minutos.

Gerar e encerrar saem com o A1 da Transportadora no toque de quem pode emitir por ela. Quem atribui ou troca o caminhão sem
essa permissão atribui e troca do mesmo jeito, e o app avisa quem pode gerar. Cancelar o que ele gerou, o app faz sozinho
quando o caminhão muda ou o Frete cai: a ANTT só aceita até 24 horas antes do início (Portaria SUROC 6/2026, art. 18, II).
"""

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime, today

from rota.emissor import ciot_da_viagem
from rota.frete import carga as cargas, ciot, contratado, divisao, nota as notas
from rota.frete.contratacao import CIOT, DOCTYPE, _avisar, _gravar, _rota, _travado, _travar, ciots
from rota.nucleo import auditoria, empresa, jobs
from rota.nucleo.documentos import documento_valido, so_digitos

ABERTOS = ("Gerando", "Registrado", "A cancelar", "A encerrar")
TROCOU = "Troca do caminhão antes da coleta"
CAIU = "Frete cancelado antes da coleta"
DA_NOTA = (
	"veiculo", "reboques", "origem_cod_mun", "destino_cod_mun", "cep_carga", "cep_descarga", "distancia_km", "ncm", "tipo_carga", "peso",
	"valor_frete", "pagamento_documento", "pagamento_pix", "pagamento_adiantamento", "pagamento_prazo",
)  # fmt: skip


def pelo_app(f):
	"""O CIOT deste Frete sai pelo app: a Transportadora gera, a integração está ligada e o pagamento é por PIX. O do externo
	(#107) é sempre de quem contratou."""
	# shortcut: a transferência pede à ANTT o tipo da conta (corrente ou poupança), que o app não guarda; aí o número se digita.
	return bool(f.carga) and f.forma_de_pagamento == "PIX" and ciot_da_viagem.ligado() and contratado.gera_o_ciot(f) == "Contratado"


def visao(f):
	"""O que a tela de quem leva mostra enquanto não há CIOT; None se o app não gera o deste Frete ou se ele já saiu."""
	if not (f.situacao == "Contratado" or ciot.trocou(f)) or ciots(f.name, "Registrado") or not pelo_app(f):
		return None
	posso, ultimo = empresa.pode_emitir(f.transportadora), f.ciots[-1] if f.ciots else None
	faltam = ciot_da_viagem.faltam(f.transportadora, _dados(f, today()))
	return {
		"gerando": bool(ciots(f.name, "Gerando")), "posso": posso, "quem_emite": [] if posso else _quem_emite(f.transportadora),
		"pede_destinatario": _(ciot_da_viagem.DESTINATARIO) in faltam, "faltam": [x for x in faltam if x != _(ciot_da_viagem.DESTINATARIO)],
		"recusado": ultimo.motivo if ultimo and ultimo.situacao == "Recusado" else None,
	}  # fmt: skip


@frappe.whitelist(methods=["POST"])
def gerar(frete: str, placas: str, destinatario: str | None = None):
	"""Quem pode emitir pela Transportadora manda gerar o CIOT do caminhão que está vendo. O toque repetido não gera outro."""
	f, _lado = ciot._do_frete(frete, "Contratado")
	f = ciot._conferir(acertar(f))
	if not pelo_app(f):
		frappe.throw(_("O app não gera o CIOT deste Frete. Gere no seu parceiro e digite o número."))
	empresa.exigir_emissao(f.transportadora)
	return ciot._visao(_pedir(f, placas, o_destinatario(destinatario)), "Contratado")


@frappe.whitelist(methods=["POST"])
def encerrar(frete: str, referencia: str):
	"""Encerra na ANTT o CIOT gerado pelo app: o que ela não aceitou cancelar, ou o da Viagem que terminou sem MDF-e a encerrar."""
	f, _lado = ciot._do_frete(frete, "Contratado")
	f = acertar(f)
	if any(x.referencia == referencia and x.situacao == "A encerrar" for x in f.ciots):
		_travado(ciot_da_viagem.encerrar, referencia)
	return ciot._visao(f, "Contratado")


def o_destinatario(texto):
	numero = so_digitos(texto)
	if numero and not documento_valido(numero):
		frappe.throw(_("Confira o CPF ou CNPJ de quem recebe a carga."))
	return numero


def ao_atribuir(frete, destinatario=None):
	"""Depois da atribuição, que já vale: o CIOT sai no mesmo toque se quem atribuiu pode emitir. Se não pode, avisa quem pode;
	se falta algum dado, a tela diz qual."""
	f = ciot._conferir(acertar(frappe.get_doc(DOCTYPE, frete)))
	if not (f.situacao == "Contratado" or ciot.trocou(f)) or ciot._atual(f) or not pelo_app(f):
		return
	if empresa.pode_emitir(f.transportadora):
		try:
			_pedir(f, f.placas, destinatario)
		except frappe.ValidationError:
			frappe.db.rollback()
			frappe.clear_last_message()
		return
	texto = _("Quem vai dirigir o Frete de {0} já foi escolhido, e falta o CIOT. Só quem pode emitir pela Transportadora gera. Abra o Detalhe da Carga e toque em Gerar CIOT. Sem ele, o caminhão não sai para a coleta.")
	_avisar(contratado.pessoas_que_emitem(f), "documento", f"gere-ciot:{f.name}:{f.placas}", _("Gere o CIOT"), texto.format(_rota(ciot._carga(f))), tela=f"frete/carga?c={f.carga}")


def _pedir(f, placas, destinatario):
	return _travado(_gerar, f.name, cargas.chave(f), placas, destinatario, ciot._fim_sugerido(f))  # o servidor de rota, fora da trava


def _gerar(frete, carga, placas, destinatario, fim):
	_travar(carga)
	f = ciot._sem_o_ciot(frete)
	ciot._mesmo_caminhao(f, placas)
	if ciot._atual(f):
		return f
	ciot._exigir_o_piso(f)
	f.destinatario_documento = destinatario or f.destinatario_documento
	referencia = f"{f.name}/ciot/{len(f.ciots) + 1}"  # a linha nunca sai do Frete: o número não se repete
	ciot_da_viagem.pedir(referencia, f.transportadora, _dados(f, fim))
	f.append("ciots", {
		"referencia": referencia, "situacao": "Gerando", "gerado_por": "Contratado", "documento": ciot._documento(f, "Contratado"),
		"placas": f.placas, "eixos": f.eixos,
	})  # fmt: skip
	_gravar(f)
	auditoria.registrar("CIOT do Frete pedido à ANTT", {"referencia": referencia, "placas": f.placas}, documento=f)
	return f


def _dados(f, fim):
	doc = ciot._carga(f)
	da_nota = notas._dados(f, doc)
	inicio = max(getdate(doc.coleta_inicio), getdate())
	contratante = da_nota["pagamento_documento"]
	rotas = [
		{"origem_cod_mun": e["coleta_cod_mun"], "cep_carga": e["cep_coleta"], "destino_cod_mun": e["descarga_cod_mun"], "cep_descarga": e["cep_descarga"], "distancia_km": e["distancia_km"]}
		for e in notas.entregas(f, divisao.do_frete(f, doc))
	] if f.divisao else None  # fmt: skip
	return {
		**{c: da_nota[c] for c in DA_NOTA}, "distancia_km": f.distancia_km, "retorno_vazio": int(bool(f.km_da_volta)), "rotas": rotas and frappe.as_json(rotas), "viagem_inicio": inicio, "viagem_fim": max(getdate(fim), inicio),
		"destinatario_documento": f.destinatario_documento or (contratante if f.quem_paga == "Destinatário" else None),
	}  # fmt: skip


# --- o CIOT que não vale mais ---


def largar(f, linha, motivo):
	"""A linha passou a "A cancelar" ou "A encerrar", dentro da trava de quem chama."""
	if linha.situacao == "A encerrar":  # as entregas terminaram: encerra com o último MDF-e
		ciot_da_viagem.entregas_terminadas(linha.referencia)
	else:
		ciot_da_viagem.cancelar(linha.referencia, _(motivo or CAIU))


def pedir_o_encerramento(f, quando=""):
	"""Avisa quem emite pela Transportadora do CIOT gerado pelo app que ainda espera um toque. True se havia algum."""
	parados = [x for x in ciots(f.name, "A encerrar") if x.referencia and not x.pendente]
	for x in parados:
		texto = _("Frete de {0}: {1}").format(_rota(ciot._carga(f)), o_que_fazer(x, "A encerrar"))
		_avisar(contratado.pessoas_que_emitem(f), "documento", f"encerrar-ciot-do-app:{x.referencia}:{quando}", _("Encerre o CIOT"), texto, tela="frete/fretes")
	return bool(parados)


def o_que_fazer(x, situacao):
	if situacao == "A cancelar":
		return _("O app está cancelando na ANTT o CIOT {0}. Se ela recusar, ele fica a encerrar, e você é avisado.").format(x.numero or "")
	if x.mdfe_aberto:
		return _("Encerre o MDF-e na Nota: o app encerra o CIOT {0} junto.").format(x.numero)
	return _("O CIOT {0} está aberto na ANTT. Abra o Frete no app e toque em Encerrar na ANTT.").format(x.numero)


# --- a resposta da ANTT ---


def mudou(aviso):
	"""O gancho `rota_ciot_mudou` do Emissor, no worker dele: só pede a releitura."""
	frappe.enqueue(reler, queue="short", referencia=aviso["referencia"], enqueue_after_commit=True)


def reler(referencia):
	if frete := frappe.db.get_value(CIOT, {"referencia": referencia}, "parent"):
		acertar(frappe.get_doc(DOCTYPE, frete))


def conferir():
	"""Job a cada 5 minutos: o aviso que a fila perdeu."""
	fretes = set(frappe.db.get_values(CIOT, {"referencia": ["is", "set"], "situacao": ["in", ABERTOS]}, "parent", pluck=True))
	jobs.um_a_um("CIOT do Frete não relido", fretes, lambda frete: acertar(frappe.get_doc(DOCTYPE, frete)))


def equiparou(empresa):
	"""O gancho `rota_empresa_equiparada` do Emissor: a ANTT recusou com a 314."""
	frappe.enqueue(reconferir, queue="short", empresa=empresa, enqueue_after_commit=True)


def reconferir(empresa):
	"""Os Fretes fechados e ainda sem CIOT passam a pedir o número ao contratante."""
	nomes = frappe.db.get_values(DOCTYPE, {"transportadora": empresa, "situacao": "Contratado"}, "name", pluck=True)
	jobs.um_a_um("CIOT do Frete não conferido", nomes, lambda nome: ciot._conferir(acertar(frappe.get_doc(DOCTYPE, nome))))


def acertar(f):
	"""O Frete com o que o Emissor sabe agora de cada CIOT gerado pelo app."""
	if not any(_mudancas(f)):
		return f
	f, mudaram = _travado(_acertar, f.name, cargas.chave(f))
	doc = ciot._carga(f)
	for linha in mudaram:
		if linha.situacao == "Registrado":
			notas.avisar_quem_averba(f, doc, linha.numero) if f.situacao == "Contratado" else notas.montar_se_der(f.name)
		elif linha.situacao == "Recusado":
			_avisar(
				contratado.pessoas_que_emitem(f), "documento", f"ciot-recusado:{linha.referencia}", _("O CIOT não saiu"),
				_("O CIOT do Frete de {0} não saiu. {1}").format(_rota(doc), linha.motivo or ""),
				_("O CIOT do Frete de {0} não saiu. {1}").format(_rota(doc), _("O motivo está no app, em Avisos.")), tela=f"frete/carga?c={f.carga}",
			)  # fmt: skip
			f = ciot._conferir(f)  # a 314 muda quem gera
		elif linha.situacao == "A encerrar":
			pedir_o_encerramento(f)
	return f


def _acertar(frete, carga):
	_travar(carga)
	f, mudaram = frappe.get_doc(DOCTYPE, frete), []
	for linha, novo in _mudancas(f):
		antes = linha.situacao
		linha.update(novo)
		if linha.situacao != antes:
			mudaram.append(linha)
			auditoria.registrar("CIOT do Frete: resposta da ANTT", {"ciot": linha.numero, "situacao": linha.situacao}, documento=f)
	_gravar(f)
	return f, mudaram


def _mudancas(f):
	for x in f.ciots:
		lido = ciot_da_viagem.ler(x.referencia) if x.referencia and x.situacao in ABERTOS else None
		if not lido:
			continue
		novo = {"situacao": _depois(x.situacao, lido), "numero": lido["numero"], "motivo": lido["motivo"], "fim_previsto": lido["fim"]}
		if any((x.get(c) or None) != (v or None) for c, v in novo.items()):
			if novo["situacao"] != x.situacao:
				novo["registrado_em" if novo["situacao"] == "Registrado" else "encerrado_em"] = None if novo["situacao"] == "A encerrar" else now_datetime()
			yield x, novo


def _depois(situacao, lido):
	na_antt = lido["situacao"]
	if na_antt in ("Encerrado", "Cancelado"):
		return na_antt
	if na_antt in ("Recusado", "Fora do prazo"):
		return "Recusado"
	if situacao == "Gerando" and na_antt in ciot_da_viagem.VALE:
		return "Registrado"
	if situacao == "A cancelar" and lido["nao_cancelou"]:
		return "A encerrar"
	return situacao


def _quem_emite(empresa_):
	"""Os papéis, e não os nomes: o contato dos colegas só o Gestor vê, na tela da Empresa."""
	return sorted(set(frappe.db.get_values("Membro da Empresa", {"empresa": empresa_, "situacao": "Ativo", "pode_emitir": 1}, "papel", pluck=True)))
