"""O RNTRC e o CIOT digitado conferidos na ANTT antes de emitir, com o A1 do próprio Emitente.

Serviços ConsultarSituacaoTransportador (01) e ConsultarCIOTGerado (07) do DCS PEF v1.2, só leitura. A conferência avisa e
não impede: a pessoa pode emitir assim mesmo, e a Nota guarda o que a ANTT respondeu, quando, o protocolo e quem seguiu.
"Confirmado" só com a resposta da ANTT; sem ela, "Ainda não conferido". Abrir o A1 é só no worker (ADR 0007).
"""

import json
import uuid
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime

from rota.emissor import ciot, fila, liberacao, modelos_de_email, quem_pode
from rota.emissor.autorizadores import SemResposta
from rota.emissor.doctype.nota.nota import EDITAVEL
from rota.nucleo import adaptadores, auditoria, certificado, correio, empresa, formatos
from rota.nucleo.documentos import so_digitos

CONFIRMADO, PROBLEMA, SEM_CONFERIR = "Confirmado", "Problema", "Ainda não conferido"
VALE_POR = timedelta(minutes=10)  # abrir o Conferir de novo não repete a pergunta que já foi respondida
NAO_ACHADO, OUTRO_CERTIFICADO, CIOT_DE_OUTRO = "220", "311", "312"  # regras B34, B112 e B113
NAO_CORRESPONDE = ("207", "216")  # regras B3 e B14
RNTRC_INVALIDO = "O RNTRC tem 8 ou 9 números. Confira no seu cartão ou no site da ANTT."
RNTRC_CONFIRMADO = "A ANTT confirmou: RNTRC {0} ativo, de {1}."
RNTRC_INATIVO = "A ANTT respondeu que o RNTRC {0} não está ativo. Confira o número e a situação dele no site da ANTT."
RNTRC_NAO_BATE = (
	"A ANTT respondeu que o RNTRC {0} não é do CNPJ do certificado. Confira o número. Se ele está no seu CPF, confirme na ANTT "
	"se vale para emitir com o CNPJ."
)
RNTRC_NO_CPF = "O RNTRC {0} parece estar no seu CPF, e a ANTT só responde ao certificado do dono. Confira no site da ANTT."
CIOT_CONFIRMADO = "A ANTT achou o CIOT {0}."
CIOT_NAO_ACHADO = (
	"A ANTT não achou o CIOT {0}. Confira os 12 números. Se ele saiu em contingência, pode levar até 168 horas para aparecer: "
	"pergunte a quem gerou."
)
CIOT_NAO_E_SEU = (
	"A ANTT respondeu que o CIOT {0} não é do CNPJ do certificado. Confira o número com quem gerou e pergunte se ele saiu no seu CPF."
)
FORA_DO_RNTRC = (
	"A ANTT respondeu que o CNPJ deste certificado não está no RNTRC. Se o seu registro está no CPF, confirme na ANTT se ele vale "
	"para emitir com o CNPJ."
)
SEM_RESPOSTA = "A ANTT não respondeu agora. O app confere de novo antes de emitir."
# Lei 11.442/2007, art. 21, compilada, lida em 01/01/2027.
MULTA = "RNTRC ou CIOT errado pode dar multa da ANTT de R$ 550,00 a R$ 10.500,00 (Lei 11.442/2007, art. 21)."


# --- o cadastro ---


@frappe.whitelist(methods=["POST"])
def conferir_rntrc(rntrc: str):
	"""Ao sair do campo: o RNTRC digitado é do CNPJ do certificado e está ativo? A resposta vem pela fila."""
	if len(so_digitos(rntrc)) not in (8, 9):
		frappe.throw(_(RNTRC_INVALIDO))
	return fila.pedir("rota.emissor.antt.perguntar_rntrc", emitente=liberacao._meu_emitente().name, rntrc=rntrc)


def perguntar_rntrc(emitente, rntrc):
	emitente = frappe.get_doc("Emitente", emitente)
	achado = _rntrc(emitente, rntrc)
	emitente.db_set("rntrc_antt", json.dumps(achado), update_modified=False)
	_equiparada(frappe.db.get_value("Empresa", {"emitente": emitente.name}), achado)
	return achado


def _equiparada(empresa, rntrc):
	"""A ANTT diz de quem é o CIOT da Empresa: dela, ou de quem a contratou (`ciot.gera`)."""
	if empresa and rntrc.get("situacao") == CONFIRMADO and isinstance(rntrc.get("equiparado"), bool):
		ciot.guardar_equiparada(empresa, rntrc["equiparado"])


def frota_mudou(veiculo, method=None):
	"""doc_event do Veículo: o caminhão que entra ou sai pode mudar de quem é o CIOT da Empresa."""
	if veiculo.empresa and veiculo.tipo == "Tração":
		perguntar_depois(veiculo.empresa)


def perguntar_depois(empresa, se_passou=timedelta(0)):
	"""Pergunta de novo à ANTT, na fila, se ela não respondeu dentro de `se_passou`."""
	e = frappe.db.get_value("Empresa", empresa, ["emitente", "rntrc", "ciot_equiparada_em"], as_dict=True)
	if e and e.emitente and e.rntrc and not (e.ciot_equiparada_em and now_datetime() - e.ciot_equiparada_em < se_passou):
		frappe.enqueue(
			perguntar_rntrc, queue="short", emitente=e.emitente, rntrc=e.rntrc, job_id=f"antt-{e.emitente}", deduplicate=True,
			enqueue_after_commit=True, now=frappe.in_test,
		)  # fmt: skip


def _rntrc(emitente, rntrc):
	numero = so_digitos(rntrc).zfill(9)  # regra B60: 8 números ganham um zero à esquerda
	mensagem = {"CpfCnpjInteressado": emitente.cnpj, "CpfCnpjTransportador": emitente.cnpj, "RNTRCTransportador": numero}
	resposta = _perguntar(emitente, "situacao", mensagem)
	dados = (resposta and resposta.dados) or {}
	if not resposta:
		situacao, texto = SEM_CONFERIR, SEM_RESPOSTA
	elif resposta.ok and dados.get("RNTRCAtivo") is True:
		situacao, texto = CONFIRMADO, RNTRC_CONFIRMADO
	elif resposta.ok and dados.get("RNTRCAtivo") is False:
		situacao, texto = PROBLEMA, RNTRC_INATIVO
	elif resposta.codigo == ciot.FORA_DO_RNTRC:
		situacao, texto = PROBLEMA, FORA_DO_RNTRC
	elif resposta.codigo in NAO_CORRESPONDE or "nenhum transportador" in resposta.mensagem.lower():
		situacao, texto = PROBLEMA, RNTRC_NAO_BATE
	elif resposta.codigo == OUTRO_CERTIFICADO:
		situacao, texto = SEM_CONFERIR, RNTRC_NO_CPF
	else:
		situacao, texto = SEM_CONFERIR, SEM_RESPOSTA
	quem = dados.get("NomeRazaoSocialTransportador") or emitente.razao_social
	return {
		**_registro(numero, situacao, _(texto).format(so_digitos(rntrc), quem), resposta),
		"tipo": dados.get("TipoTransportador"), "equiparado": dados.get("EquiparadoTAC"),
	}  # fmt: skip


def _ciot(emitente, numero):
	resposta = _perguntar(emitente, "conferir", {"CodigoIdentificacaoOperacao": numero})
	if not resposta:
		situacao, texto = SEM_CONFERIR, SEM_RESPOSTA
	elif resposta.ok:
		situacao, texto = CONFIRMADO, CIOT_CONFIRMADO
	elif resposta.codigo == NAO_ACHADO:
		situacao, texto = PROBLEMA, CIOT_NAO_ACHADO
	elif resposta.codigo == CIOT_DE_OUTRO:
		situacao, texto = PROBLEMA, CIOT_NAO_E_SEU
	elif resposta.codigo == ciot.FORA_DO_RNTRC:  # recusou o certificado: do CIOT, a ANTT não disse nada
		situacao, texto = SEM_CONFERIR, FORA_DO_RNTRC
	else:
		situacao, texto = SEM_CONFERIR, SEM_RESPOSTA
	return _registro(numero, situacao, _(texto).format(numero), resposta)


def _perguntar(emitente, servico, mensagem):
	"""A Resposta da ANTT, ou None: sem certificado, sem o endereço da ANTT ou sem resposta. Nada disso impede emitir."""
	try:
		antt = adaptadores.adaptador("conferencia_antt", certificado.ambiente_do(emitente.name))
		return getattr(antt, servico)(mensagem, emitente.name)
	except SemResposta:
		return None
	except frappe.ValidationError as erro:
		frappe.clear_last_message()
		frappe.log_error("Conferência na ANTT não saiu", str(erro))
		return None


def _registro(numero, situacao, texto, resposta):
	return {
		"numero": numero, "situacao": situacao, "texto": texto, "em": str(now_datetime()),
		"codigo": resposta and resposta.codigo, "protocolo": resposta and resposta.protocolo,
	}  # fmt: skip


# --- a Nota ---


@frappe.whitelist(methods=["POST"])
def conferir_nota(nota: str):
	"""Ao abrir o Conferir: RNTRC e CIOT perguntados de novo, com o A1 de quem emite a Nota."""
	doc = frappe.get_doc("Nota", nota)
	quem_pode.conferir("Emitir", doc)
	return fila.pedir("rota.emissor.antt.perguntar_nota", nota=doc.name)


def perguntar_nota(nota):
	doc = frappe.get_doc("Nota", nota)
	if not confere(doc):
		return quadro(doc)
	emitente, antes, agora = frappe.get_doc("Emitente", doc.emitente), _guardado(doc), {}
	for campo, numero in _numeros(doc).items():
		velho = antes.get(campo) or {}
		ainda_vale = (
			velho.get("situacao") == CONFIRMADO and velho["numero"] == numero and now_datetime() - get_datetime(velho["em"]) < VALE_POR
		)
		agora[campo] = velho if ainda_vale else (_rntrc if campo == "rntrc" else _ciot)(emitente, numero)
	doc.db_set("antt_conferencia", json.dumps(agora), update_modified=False)
	if (dono := doc.dono())[0] == "Empresa":
		_equiparada(dono[1], agora.get("rntrc") or {})
	return quadro(doc)


def confere(doc):
	return bool(doc.emitente and doc.situacao in EDITAVEL and not doc.na_nff() and frappe.db.get_value("Emitente", doc.emitente, "cnpj"))


def _numeros(doc):
	"""O RNTRC de quem transporta e o CIOT que veio de fora; o que o próprio app declarou a ANTT já conhece."""
	numeros = {"rntrc": so_digitos(frappe.db.get_value(*doc.dono(), "rntrc") or "").zfill(9)}
	if len(doc.ciot or "") == 12 and not doc.ciot_gerado:
		numeros["ciot"] = doc.ciot
	return {c: n for c, n in numeros.items() if n.strip("0")}


def _guardado(doc):
	return json.loads(doc.antt_conferencia or "{}")


def quadro(doc):
	"""O que a tela Conferir mostra. A resposta sobre um número que a pessoa já trocou não vale mais."""
	if not confere(doc):
		return None
	guardado = _guardado(doc)
	itens = [
		{"campo": campo, **{c: guardado[campo][c] for c in ("situacao", "texto", "em")}} if (guardado.get(campo) or {}).get("numero") == numero
		else {"campo": campo, "situacao": SEM_CONFERIR, "texto": None, "em": None}
		for campo, numero in _numeros(doc).items()
	]  # fmt: skip
	return {"itens": itens, "multa": _(MULTA) if any(i["situacao"] == PROBLEMA for i in itens) else None}


def seguiu(doc, aparelho):
	"""A pessoa emitiu com a ANTT dizendo que algo não bate: fica na Nota e na trilha, e os Gestores ficam sabendo."""
	visto = quadro(doc)
	if not (visto and visto["multa"]):
		return
	textos = [i["texto"] for i in visto["itens"] if i["situacao"] == PROBLEMA]
	guardado = {**_guardado(doc), "seguiu_em": str(now_datetime()), "seguiu": frappe.session.user}
	doc.db_set("antt_conferencia", json.dumps(guardado), update_modified=False)
	auditoria.registrar("Nota emitida com aviso da ANTT", mudanca={"avisos": textos}, documento=doc, aparelho=aparelho)
	if doc.dono()[0] == "Empresa":
		frappe.enqueue(avisar_gestores, queue="short", nota=doc.name, textos=textos, enqueue_after_commit=True, now=frappe.in_test)


def avisar_gestores(nota, textos):
	doc = frappe.get_doc("Nota", nota)
	placa = doc.veiculo and frappe.db.get_value("Veiculo", doc.veiculo, "placa")
	dados = {"nota": doc.name, "placa": formatos.placa(placa) if placa else "-", "avisos": textos, "multa": _(MULTA), **modelos_de_email.trajeto(doc)}
	for gestor in empresa.gestores(doc.dono()[1]):
		try:
			correio.enviar(gestor.email, modelos_de_email.AVISO_DA_ANTT, dados)
		except frappe.ValidationError:  # o de um Gestor que não sai não segura o dos outros
			frappe.clear_last_message()
			frappe.log_error(f"Aviso da ANTT da Nota {doc.name}")


# --- adaptadores ---


class Simulado(adaptadores.Simulador):
	nome = "Conferência do RNTRC e do CIOT na ANTT"
	do_rntrc = ("RNTRC inativo", "RNTRC não bate", "Certificado recusado", "Equiparada a TAC", "Não equiparada a TAC")
	do_ciot = ("CIOT não encontrado", "CIOT de outro")
	dos_dois = ("CNPJ fora do RNTRC", "Sem resposta")
	respostas = ("Confirmar", *do_rntrc, *do_ciot, *dos_dois)
	respostas_fora = ("Sem resposta",)

	def _para(self, as_dele):
		"""A resposta escolhida no Desk, sem gastar a que é do outro serviço."""
		escolhida = frappe.db.get_value(
			"Resposta do Simulador", {"parent": adaptadores.CONFIG, "integracao": self.integracao}, "resposta"
		)
		resposta = self.proxima_resposta() if escolhida in (*as_dele, *self.dos_dois) else self.respostas[0]
		if resposta == "Sem resposta":
			raise SemResposta("ANTT")
		return resposta

	def _fora_do_rntrc(self):
		return ciot.Resposta(
			ciot.FORA_DO_RNTRC, "Rejeição: O CPF/CNPJ do certificado digital não corresponde a nenhum transportador cadastrado no RNTRC",
			str(uuid.uuid4()),
		)  # fmt: skip

	def situacao(self, mensagem, emitente):
		ciot.validar(ciot.SITUACAO, mensagem)
		resposta = self._para(self.do_rntrc)
		if resposta == "CNPJ fora do RNTRC":
			return self._fora_do_rntrc()
		if resposta == "RNTRC não bate":
			return ciot.Resposta("207", "Não foi encontrado transportador contratado com CPF/CNPJ e RNTRC informados.")
		if resposta == "Certificado recusado":
			return ciot.Resposta(OUTRO_CERTIFICADO, "O CPF/CNPJ do certificado digital não corresponde ao CPF/CNPJ do transportador informado.")
		dona = frappe.db.get_value("Empresa", {"emitente": emitente})
		ate_3 = not dona or frappe.db.count("Veiculo", {"empresa": dona, "tipo": "Tração"}) <= ciot.LIMITE_TAC
		dados = {
			"NomeRazaoSocialTransportador": frappe.db.get_value("Emitente", emitente, "razao_social"),
			"RNTRCAtivo": resposta != "RNTRC inativo", "TipoTransportador": "ETC",
			"EquiparadoTAC": {"Equiparada a TAC": True, "Não equiparada a TAC": False}.get(resposta, ate_3),
		}  # fmt: skip
		return ciot.Resposta("110", "Sucesso", ciot._protocolo(), dados=dados)

	def conferir(self, mensagem, emitente):
		ciot.validar(ciot.CONSULTAR, mensagem)
		resposta = self._para(self.do_ciot)
		if resposta == "CNPJ fora do RNTRC":
			return self._fora_do_rntrc()
		if resposta == "CIOT não encontrado":
			return ciot.Resposta(NAO_ACHADO, "Não foi encontrada nenhuma Operação de Transporte com os dados informados.")
		if resposta == "CIOT de outro":
			return ciot.Resposta(CIOT_DE_OUTRO, "O CPF/CNPJ do certificado digital não corresponde ao responsável pelo CIOT informado.")
		return ciot.Resposta("110", "Sucesso", ciot._protocolo())


class ANTT(ciot.ANTT):
	"""O mesmo TLS do CIOT, só as duas consultas, e sempre no endereço de produção: o de homologação da ANTT não aceitou
	conexão em 01/01/2027, e consultar não muda nada lá. Declarar, encerrar e cancelar seguem o ambiente (ciot.ANTT)."""

	def __init__(self, integracao="conferencia_antt"):
		super().__init__(integracao)
		self.modelo = frappe.get_cached_doc(adaptadores.CONFIG).ciot_antt_url_producao

	def situacao(self, mensagem, emitente):
		return self._chamar(ciot.SITUACAO, mensagem, emitente)

	def conferir(self, mensagem, emitente):
		return self.consultar(mensagem, emitente)

	@classmethod
	def pendencias(cls, config):
		return []  # as do CIOT já dizem o endereço que falta, e sem ele a conferência só fica "Ainda não conferido"

	def testar(self):
		return _("A conferência usa o certificado de cada cliente. Falta o endereço da ANTT.") if not self.modelo else _(
			"A conferência usa o certificado de cada cliente, no endereço de produção da ANTT, só para consultar."
		)
