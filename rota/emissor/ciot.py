"""CIOT da frota própria na ANTT (#89, decisão da issue #79).

A Nota da Empresa com mais de 3 caminhões tem o CIOT gerado pelo app: o número sai da DLL oficial da ANTT,
carregada pelo serviço interno em .NET (`servicos/gerador-ciot`), e a declaração, o encerramento e o
cancelamento vão direto ao webservice da ANTT com o A1 da Empresa (mTLS), em REST com JSON.

Leiaute e regras do DCS PEF v1.2 da ANTT (18/05/2026), conferidos em 23/12/2026:
- DeclaracaoOperacaoTransporte, CancelamentoOperacaoTransporte, EncerramentoOperacaoTransporte e
  ConsultarCIOTGerado, POST em https://appservices[-hml].antt.gov.br/pefServices/api/{nomeDoServico};
- B4: datas em yyyy-MM-ddTHH:mm:ss; o identificador da operação sai da DLL da ANTT;
- B96: a declaração em contingência vale até 168 horas depois da data da declaração;
- B115 (rejeição 314): ETC equiparada a TAC não gera CIOT para si; a Empresa cai no CIOT digitado;
- 110 e 111: sucesso. 251 (já encerrada) e 222 (já cancelada): o pedido já tinha sido atendido.
- B6, B12, B13, B21 e B22: o início previsto não é antes de hoje nem passa de 30 dias; o término não é antes do
  início e fica a até 90 dias dele (também na Portaria SUROC 6/2026, art. 14);
- B49, B83, B84 e B101: até 5 veículos, um só automotor; eixos de 2 a 4 no automotor e de 1 a 4 no implemento.

Portaria SUROC 6/2026 (DOU de 24/04/2026, texto em https://www.in.gov.br/web/dou/-/portaria-suroc-n-6-de-23-de-abril-de-2026-701137928),
conferida em 24/12/2026: o art. 11 pede "a totalidade dos veículos integrantes da combinação veicular efetivamente
empregada na prestação do serviço"; o art. 18, I, encerra o CIOT sozinho 5 dias depois da data prevista para o
término. Por isso a Nota guarda o início e o término previstos e manda todos os veículos.

Ordem na Nota: gera e declara antes do CT-e; ANTT fora deixa o CIOT em Contingência, a Nota emite e o job de
hora em hora transmite. Encerrar o MDF-e encerra o CIOT; cancelar a Nota cancela o CIOT.
"""

import hashlib
import http.client
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import frappe
import requests
from frappe import _
from frappe.utils import add_days, get_datetime, getdate, now_datetime, today

from rota.emissor import autorizadores, caminho, ciot_da_viagem, fila, quem_pode
from rota.emissor.autorizadores import SemResposta
from rota.emissor.situacao import Falta
from rota.nucleo import adaptadores, auditoria, formatos
from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc

PRAZO_CONTINGENCIA = 168  # horas (regra B96)
LIMITE_TAC = 3  # até 3 caminhões a Empresa segue a regra do caminhoneiro com CNPJ: digita o CIOT (issue #79)
KM_POR_DIA = 500  # shortcut: o término previsto padrão pela distância; a pessoa corrige se a viagem for mais lenta
MAXIMO_DIAS = 90  # entre o início e o término (regra B21; Portaria SUROC 6/2026, art. 14)
ABERTO = (
	"O CIOT {0} continua aberto na ANTT. {1} Se ninguém encerrar, a ANTT encerra sozinha 5 dias depois do término "
	"previsto da viagem (Portaria SUROC 6/2026, art. 18, I)."
)
DIAS_DA_ANTT = 5
JA_PODE_TER_ENCERRADO = (
	"O CIOT {0} ficou aberto na ANTT. {1} Já passaram 5 dias do término previsto da viagem ({2}), e a ANTT já pode ter "
	"encerrado sozinha (Portaria SUROC 6/2026, art. 18, I)."
)
SUCESSO = ("110", "111")
FORA_DO_RNTRC = "USUARIO_NAO_AUTORIZADO"  # regra C1, lida da ANTT de verdade em 01/01/2027: HTTP 401, sem Codigo
EQUIPARADA = "314"
JA_FEITO = {"Encerrar": "251", "Cancelar": "222"}
DECLARAR, CANCELAR, ENCERRAR, CONSULTAR, SITUACAO = (
	"DeclaracaoOperacaoTransporte", "CancelamentoOperacaoTransporte", "EncerramentoOperacaoTransporte",
	"ConsultarCIOTGerado", "ConsultarSituacaoTransportador",
)  # fmt: skip
SEM_ANTT = "A ANTT não respondeu. Toque em Emitir de novo em alguns minutos."
GERADOR_FORA = "O gerador do CIOT não respondeu."
JUSTIFICATIVA = "Webservice da ANTT sem resposta no momento da emissao"
CONTINGENCIA = "A ANTT não respondeu. O CIOT saiu em contingência e o app transmite em até 168 horas."
AVISO_DE_TESTE = "Aviso de teste da ANTT ao transportador."  # o AvisoTransportador do Simulado
FORA_DO_PRAZO = (
	"A ANTT não recebeu o CIOT em contingência em 168 horas e não aceita mais (regra B96). "
	"Fale com o suporte para regularizar na ANTT."
)
HOOK_EQUIPARADA = "rota_empresa_equiparada"
EQUIPARADA_TEXTO = (
	"O CIOT deste frete é de quem contratou a sua empresa. Ele gera o número na ANTT e passa a você: peça e digite na Nota."
)
SEM_GERADOR = (
	"A Nota não sai sem CIOT. Tente de novo em alguns minutos ou, se você tem um CIOT obtido por fora, "
	'responda Sim em "CIOT obtido por fora?", na placa CIOT e pagamento, digite o CIOT e o CPF ou CNPJ de quem '
	"o gerou e emita de novo."
)
TROCA = "Troca do veiculo da operacao de transporte"
TROCA_ABERTA = (
	"Outro veículo ou outros eixos pedem outro CIOT (Portaria SUROC 6/2026, art. 6º, § 2º), e o CIOT {0}, do caminhão {1}, continua "
	"aberto na ANTT. O novo só sai depois dele. {2}"
)
PRAZO_DE_CANCELAR = "221"  # regra B35 do DCS PEF v1.2: passou o prazo de cancelar

# --- leiaute do DCS PEF v1.2: campo: (tipo, obrigatório, tamanho ou campos de dentro) ---
# Tipos do DCS: C alfanumérico, N numérico, F decimal (inteiros, decimais), D data (10) ou data e hora
# (19), B booleano, O objeto, A lista de objetos. Tamanho em tupla: só aqueles (o código da DLL tem 12). Obrigatório só quando é sempre; os condicionais o
# montador preenche. Campo fora do leiaute é recusado (regra B99).
DOC = (11, 14)
PONTA = {
	"CodigoMunicipio{0}": ("N", False, 7), "Cep{0}": ("C", False, 8),
	"Latitude{0}": ("F", False, (4, 6)), "Longitude{0}": ("F", False, (4, 6)),
}  # fmt: skip
ORIGEM_DESTINO = {
	"Origem": ("O", False, {k.format("Origem"): v for k, v in PONTA.items()}),
	"Destino": ("O", False, {k.format("Destino"): v for k, v in PONTA.items()}),
	"DistanciaPercorrida": ("N", False, 8),
}
LEIAUTE = {
	DECLARAR: {
		"IdOperacaoTransporte": ("C", True, (12,)), "TipoOperacao": ("N", True, 1),
		"CpfCnpjContratado": ("C", True, DOC), "RNTRCContratado": ("C", True, 9),
		"CpfCnpjContratante": ("C", True, DOC), "RNTRCContratante": ("C", False, 9),
		"CpfCnpjDestinatario": ("C", True, DOC), "ValorFrete": ("F", True, (8, 2)),
		"DataDeclaracao": ("D", True, 19), "IndContingencia": ("B", True, None),
		"JustificativaContingencia": ("C", False, 255),
		"DataInicioViagem": ("D", True, 10), "DataFimViagem": ("D", True, 10),
		"Veiculos": ("A", True, {"Placa": ("C", True, 7), "RNTRCVeiculo": ("C", False, 9), "NumeroEixos": ("C", True, 2)}),
		"OrigemDestino": ("A", False, ORIGEM_DESTINO),
		"DadosCarga": ("O", False, {
			"CodigoNaturezaCarga": ("N", False, 4), "PesoCarga": ("F", False, (8, 2)), "CodigoTipoCarga": ("N", False, 2),
			# Campo 15.4: obrigatório na fracionada (B67) e proibido na lotação (B64). shortcut: a tabela do DCS v1.1 grafa
			# "ContratantesCargaFrac"; o nome certo se prova em homologação.
			"ContratantesCargFrac": ("L", False, DOC),
		}),
		# Lista, como no exemplo JSON do DCS (p. 27): a tabela diz objeto, mas põe NumeroParcela, DataVencimento e
		# ValorParcela (16.10 a 16.12) no nível 3 sem grupo, e um objeto só não leva mais de uma parcela.
		"InfPagamento": ("A", True, {
			"TipoPagamento": ("N", True, 1), "CodigoInstituicaoFinanceira": ("N", False, 3),
			"NumeroAgencia": ("C", False, 10), "NumeroConta": ("C", False, 20), "ChavePix": ("C", False, 77),
			"CpfCnpjCreditado": ("C", True, DOC), "CodigoPagamento": ("N", False, 50),
			"IdentificadorPix": ("C", False, 32), "IndPagamento": ("N", True, 1),
			"NumeroParcela": ("N", False, 3), "DataVencimento": ("D", False, 10), "ValorParcela": ("F", False, (10, 2)),
		}),
		"InfIndicadoresOperacionais": ("O", False, {
			"IndAltoDesempenho": ("B", False, None), "IndRetornoVazio": ("B", False, None),
			"ComposicaoVeicular": ("B", False, None),
		}),
	},
	CANCELAR: {"CodigoIdentificacaoOperacao": ("C", True, (16,)), "MotivoCancelamento": ("C", True, 500)},
	ENCERRAR: {
		"CodigoIdentificacaoOperacao": ("C", True, (16,)),
		"OrigemDestino": ("A", False, {**ORIGEM_DESTINO, "QtdViagens": ("N", False, 3)}),
		"DadosCarga": ("O", False, {"PesoCarga": ("F", False, (8, 2))}),
	},
	CONSULTAR: {"CodigoIdentificacaoOperacao": ("C", True, (12,)), "AnoDeclaracao": ("N", False, 4)},
	SITUACAO: {
		"CpfCnpjInteressado": ("C", True, DOC), "CpfCnpjTransportador": ("C", True, DOC), "RNTRCTransportador": ("C", True, (9,)),
	},
}  # fmt: skip
FORMATO_DATA = {10: "%Y-%m-%d", 19: "%Y-%m-%dT%H:%M:%S"}


def validar(servico, mensagem):
	"""Confere a mensagem no leiaute do DCS (regras B1 e B4). Fora dele: ValidationError com o campo."""
	erros = _conferir(LEIAUTE[servico], mensagem, "")
	if erros:
		frappe.throw(
			_("Mensagem do CIOT fora do leiaute da ANTT ({0}): {1}").format(servico, "; ".join(erros))
		)


def _conferir(leiaute, dados, prefixo):
	erros = [f"{prefixo}{c} não existe no leiaute" for c in dados if c not in leiaute]
	for campo, (tipo, obrigatorio, tam) in leiaute.items():
		valor, nome = dados.get(campo), f"{prefixo}{campo}"
		if valor is None or valor == "" or valor == []:
			if obrigatorio:
				erros.append(f"{nome} é obrigatório")
			continue
		if tipo == "L":  # lista de textos
			if not isinstance(valor, list) or not all(_do_tipo("C", tam, x) for x in valor):
				erros.append(f"{nome} fora do formato ({tipo} {tam})")
			continue
		if tipo in ("O", "A"):
			linhas = valor if tipo == "A" else [valor]
			if not isinstance(valor, list if tipo == "A" else dict) or not all(
				isinstance(x, dict) for x in linhas
			):
				erros.append(f"{nome} deve ser {'lista' if tipo == 'A' else 'objeto'}")
				continue
			for linha in linhas:
				erros += _conferir(tam, linha, f"{nome}.")
		elif not _do_tipo(tipo, tam, valor):
			erros.append(f"{nome} fora do formato ({tipo} {tam})")
	return erros


def _do_tipo(tipo, tam, valor):
	if tipo == "B":
		return isinstance(valor, bool)
	if tipo == "N":
		return isinstance(valor, int) and not isinstance(valor, bool) and 0 <= valor < 10**tam
	if tipo == "F":
		inteiros, decimais = tam
		return isinstance(valor, int | float) and not isinstance(valor, bool) and abs(valor) < 10**inteiros \
			and round(valor, decimais) == valor  # fmt: skip
	if tipo == "D":
		try:
			datetime.strptime(valor, FORMATO_DATA[tam])
		except TypeError, ValueError:
			return False
		return len(valor) == tam
	return isinstance(valor, str) and (len(valor) in tam if isinstance(tam, tuple) else 0 < len(valor) <= tam)


@dataclass
class Resposta:
	codigo: str
	mensagem: str
	protocolo: str | None = None
	verificador: str | None = None
	aviso: str | None = None
	dados: dict | None = None  # a resposta inteira, para quem lê outros campos

	@property
	def ok(self):
		return self.codigo in SUCESSO


def digitado(numero, documento):
	"""O CIOT gerado por fora está completo: 12 números e o CPF ou CNPJ de quem o gerou."""
	return len(numero or "") == 12 and len(documento or "") in (11, 14)


# --- quando o app gera ---


def gera(doc):
	"""O app gera o CIOT da Nota: integração ligada e Empresa que a ANTT não equipara a TAC. Enquanto a ANTT não disse, vale a contagem
	dos caminhões no app (Lei 11.442/2007, art. 5º-A, § 3º: até 3 no RNTRC)."""
	if doc.get("ciot_gerado"):
		return True
	if doc.get("ciot_digitado") or doc.get("so_estadia"):
		return False
	if not doc.empresa or doc.get("tac_documento") or doc.get("ligada"):  # no repasse o CIOT é o de quem leva (#114)
		return False
	if not frappe.db.get_single_value(adaptadores.CONFIG, "ciot_ativo"):
		return False
	if doc.get("ciot") and not doc.get("ciot_declarado_em"):  # veio de quem contratou, e a resposta da ANTT mudou depois
		return False
	resposta = equiparada(doc.empresa)
	if resposta is not None:
		return not resposta
	return frappe.db.count("Veiculo", {"empresa": doc.empresa, "tipo": "Tração"}) > LIMITE_TAC


def equiparada(empresa):
	"""Se a ANTT equipara a Empresa a TAC: a última resposta dela e, sem resposta, a tabela pública do RNTRC. None: não se sabe."""
	e = frappe.db.get_value("Empresa", empresa, ["ciot_equiparada", "ciot_equiparada_em", "rntrc"], as_dict=True)
	if e.ciot_equiparada or e.ciot_equiparada_em:
		return bool(e.ciot_equiparada)
	linha = tabela_do_rntrc.consultar(e.rntrc) if e.rntrc else None
	return {"SIM": True, "NÃO": False, "NAO": False}.get(((linha and linha.equiparado) or "").strip().upper())


def guardar_equiparada(empresa, resposta):
	"""A resposta da ANTT, nos dois sentidos: a Empresa passa de 3 caminhões, ou volta a ter até 3. Quem ouve o hook sabe da que passou."""
	antes = frappe.db.get_value("Empresa", empresa, "ciot_equiparada")
	frappe.db.set_value("Empresa", empresa, {"ciot_equiparada": int(resposta), "ciot_equiparada_em": now_datetime()}, update_modified=False)
	if antes or not resposta:
		return
	for metodo in frappe.get_hooks(HOOK_EQUIPARADA):
		try:
			frappe.call(metodo, empresa=empresa)  # nosemgrep: frappe-codeinjection-eval  # o método vem do hooks.py, não de quem usa
		except Exception:
			frappe.log_error(f"Aviso da Empresa equiparada não entregue: {metodo}")


def datas_previstas(doc):
	"""O padrão do início (hoje) e do término previsto (pela distância), antes de o CIOT ser gerado."""
	if doc.get("ciot_gerado") or not gera(doc):
		return
	doc.viagem_inicio = doc.viagem_inicio or today()
	if not doc.viagem_fim and doc.distancia_km:
		doc.viagem_fim = add_days(doc.viagem_inicio, min(-(-doc.distancia_km // KM_POR_DIA), MAXIMO_DIAS))


def pendencias(doc):
	"""O que a declaração pede além do que a Nota já pede para o CT-e e o MDF-e."""
	if doc.get("ciot_da_viagem"):
		return []  # já declarado, antes da Nota (#113)
	faltam = []
	if not doc.distancia_km:
		faltam.append(Falta(_("a distância da viagem em km (para o CIOT)"), "distancia_km"))
	if len(doc.ncm or "") < 4:
		faltam.append(Falta(_("o NCM da carga (a natureza da carga do CIOT)"), "ncm"))
	if not doc.pagamento_pix and (doc.get("pagamento_banco") or doc.get("pagamento_agencia")):
		# a conta bancária do DCS (2, 3 ou 4) pede o número da conta, que a Nota não guarda; o 5 diverge do MDF-e
		faltam.append(Falta(_("a chave PIX onde a Empresa recebe o frete (para o CIOT)"), "pagamento_pix"))
	inicio, fim = doc.viagem_inicio and getdate(doc.viagem_inicio), doc.viagem_fim and getdate(doc.viagem_fim)
	if not (inicio and fim):
		if doc.distancia_km:  # sem a distância, o término padrão sai quando ela entrar
			campos = [c for c, dia in (("viagem_inicio", inicio), ("viagem_fim", fim)) if not dia]
			faltam.append(Falta(_("o início e o término previstos da viagem (para o CIOT)"), *campos))
	elif not doc.ciot_gerado and not getdate(today()) <= inicio <= getdate(add_days(today(), 30)):
		faltam.append(Falta(_("o início previsto da viagem entre hoje e daqui a 30 dias (para o CIOT)"), "viagem_inicio"))
	elif not 0 <= (fim - inicio).days <= MAXIMO_DIAS:
		faltam.append(Falta(_("o término previsto da viagem depois do início e a até 90 dias dele (para o CIOT)"), "viagem_fim"))
	for veiculo in _veiculos(doc):
		if not veiculo.eixos:
			faltam.append(_("o número de eixos do veículo {0}, na frota (para o CIOT)").format(formatos.placa(veiculo.placa)))
	return faltam


def _veiculos(doc):
	"""A combinação veicular inteira: a tração e os reboques (Portaria SUROC 6/2026, art. 11)."""
	tracao = [frappe.get_doc("Veiculo", doc.veiculo)] if doc.veiculo else []
	return tracao + doc.reboques_da_viagem()


def aberto(doc):
	"""A Nota acabou (MDF-e encerrado ou Nota cancelada), mas o CIOT gerado pelo app ficou aberto na ANTT."""
	return bool(doc.get("ciot_gerado")) and doc.ciot_situacao == "Declarado" and not doc.ciot_pendente \
		and doc.situacao in ("Encerrada", "Cancelada")  # fmt: skip


def so_ele(doc):
	"""Cancelar a Nota que não tem documento autorizado (o CT-e voltou, ou nem saiu) ainda cancela o CIOT gerado (#89 a)."""
	return bool(doc.get("ciot_gerado")) and doc.ciot_situacao in ("Declarado", "Contingência") \
		and doc.situacao in ("Rascunho", "Pronta para emitir", "Rejeitada") \
		and not doc.autorizados()  # fmt: skip


def aviso_aberto(doc):
	if not aberto(doc):
		return None
	texto = JA_PODE_TER_ENCERRADO if passou_da_antt(doc.viagem_fim) else ABERTO
	return _(texto).format(doc.ciot, doc.ciot_motivo or "", formatos.data(doc.viagem_fim))


def passou_da_antt(fim):
	"""Depois destes dias do término previsto, a ANTT encerra sozinha o CIOT: o app não sabe mais se ele está aberto."""
	return bool(fim) and add_days(getdate(fim), DIAS_DA_ANTT) < getdate(today())


@frappe.whitelist(methods=["POST"])
def encerrar(nota: str):
	"""A ANTT recusou encerrar ou cancelar: a tela mostra o CIOT aberto e oferece encerrar de novo."""
	return encerrar_assinado(nota, None)


def encerrar_assinado(nota, assinatura_do_aparelho):
	doc = frappe.get_doc("Nota", nota)
	aparelho_ = quem_pode.exigir("Encerrar CIOT", doc, assinatura_do_aparelho)
	if not aberto(doc):
		frappe.throw(_("Esta Nota não tem CIOT aberto para encerrar."))
	auditoria.registrar("CIOT: encerrar pedido na tela", mudanca={"ciot": doc.ciot}, documento=doc, aparelho=aparelho_)
	# O mTLS com a ANTT abre o A1 da Empresa, que só se decifra no worker (ADR 0007).
	return fila.pedir("rota.emissor.ciot.encerrar_na_antt", nota=doc.name)


def encerrar_na_antt(nota):
	"""O job de `encerrar`."""
	doc = frappe.get_doc("Nota", nota)
	junto(doc, "Encerrar")
	return {"ciot_aberto": aviso_aberto(doc)}  # um objeto: a tela trata resposta vazia como erro


# --- o worker da Nota ---


def obter(doc):
	"""Gera o número na DLL e declara na ANTT, antes do CT-e. Devolve o motivo se a Nota não pode seguir."""
	if not gera(doc):
		return None
	if doc.ciot_da_viagem:
		return ciot_da_viagem.recusa(doc)
	if doc.ciot_gerado:
		if doc.ciot_situacao != "Encerrado" and doc.ciot_veiculos == combinacao(doc) and doc.ciot_conteudo in (None, _conteudo(doc)):  # None: anterior
			return None
		# Outro veículo, outra operação de transporte; o frete, a carga ou o percurso diferentes do declarado, o
		# MDF-e não sai com um CIOT que diz outra coisa (#89 c). shortcut: valor e carga teriam a retificação do
		# DCS (p. 33 a 35); o app gera outro. Trocar pela retificação se a troca pesar.
		motivo = _trocar(doc)
		if motivo:
			return motivo
	antt = adaptadores.adaptador("ciot")
	cnpj = frappe.db.get_value("Empresa", doc.empresa, "cnpj")
	try:
		numero = antt.gerar(cnpj)
	except frappe.ValidationError as erro:  # gerador fora ou recusando: nada foi gravado ainda
		return f"{erro} {_(SEM_GERADOR)}"
	_gravar(
		doc, ciot=numero, ciot_documento=cnpj, ciot_declarado_em=now_datetime(), ciot_placa=_placa(doc),
		ciot_veiculos=combinacao(doc), ciot_conteudo=_conteudo(doc),
	)  # fmt: skip
	try:
		resposta = antt.declarar(declaracao(doc), doc.emitente)
	except SemResposta:
		_gravar(doc, ciot_gerado=1, ciot_situacao="Contingência", ciot_motivo=_(CONTINGENCIA), antt_aviso=_(CONTINGENCIA))
		auditoria.registrar("CIOT em contingência", mudanca={"ciot": doc.ciot}, documento=doc)
		return None
	except frappe.ValidationError:  # fora do leiaute ou certificado: o número não declarado não fica na Nota
		frappe.db.rollback()
		_gravar(
			doc, ciot=None, ciot_documento=None, ciot_declarado_em=None, ciot_placa=None, ciot_veiculos=None,
			ciot_conteudo=None,
		)  # fmt: skip
		raise
	if resposta.ok:
		_declarado(doc, resposta)
		return None
	_gravar(
		doc, ciot=None, ciot_documento=None, ciot_declarado_em=None, ciot_motivo=None, ciot_placa=None, ciot_veiculos=None,
		ciot_conteudo=None,
	)  # fmt: skip
	if resposta.codigo == EQUIPARADA:
		marcar_equiparada(doc.empresa)
		return _(EQUIPARADA_TEXTO)
	return _("A ANTT recusou o CIOT. {0}: {1}").format(resposta.codigo, resposta.mensagem)


def marcar_equiparada(empresa_):
	"""A ANTT recusou com a 314: a próxima Nota da Empresa já pede o CIOT digitado."""
	guardar_equiparada(empresa_, True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o que a ANTT respondeu não pode se perder


def _placa(doc):
	return frappe.db.get_value("Veiculo", doc.veiculo, "placa")


def combinacao(doc):
	"""Placa e eixos da tração e de cada reboque, como a declaração leva (campo 13 do DCS PEF v1.2)."""
	return " ".join(f"{v.placa}:{v.eixos}" for v in _veiculos(doc))


SO_DA_VEZ = ("IdOperacaoTransporte", "DataDeclaracao", "IndContingencia", "JustificativaContingencia")


def _conteudo(doc):
	"""O que a declaração leva além dos veículos (comparados à parte, em ciot_veiculos) e do que muda a cada envio."""
	mensagem = declaracao(doc)
	for campo in (*SO_DA_VEZ, "Veiculos", "InfIndicadoresOperacionais"):
		mensagem.pop(campo, None)
	return hashlib.sha256(json.dumps(mensagem, sort_keys=True, default=str).encode()).hexdigest()


def _trocar(doc):
	"""A mudança de informação do veículo pede nova operação (Portaria SUROC 6/2026, art. 6º, § 2º): caminhão,
	reboque ou eixos. A retificação do DCS não muda os veículos. O CIOT antigo cancela ou, passado o prazo de
	cancelar, encerra, e só então sai o novo. Devolve o motivo se o antigo ficou aberto."""
	if doc.ciot_situacao in ("Declarado", "Contingência"):
		_gravar(doc, ciot_pendente="Cancelar", ciot_justificativa=TROCA)
		if acertar(doc) == PRAZO_DE_CANCELAR:
			_gravar(doc, ciot_pendente="Encerrar")
			acertar(doc)
	if doc.ciot_situacao in ("Declarado", "Contingência"):
		return _(TROCA_ABERTA).format(doc.ciot, formatos.placa(doc.ciot_placa), doc.ciot_motivo or "")
	auditoria.registrar(
		"CIOT trocado com o caminhão", mudanca={"ciot": doc.ciot, "placa": doc.ciot_placa}, documento=doc
	)
	_gravar(doc, **{f"ciot_{c}": None for c in (
		"situacao", "pendente", "motivo", "verificador", "protocolo", "declarado_em", "justificativa", "placa",
		"veiculos", "conteudo",
	)}, antt_aviso=None, ciot=None, ciot_documento=None, ciot_gerado=0)  # fmt: skip
	return None


def junto(doc, acao, justificativa=None):
	"""Depois de encerrar o MDF-e ou cancelar a Nota (#60), o CIOT gerado pelo app vai junto."""
	if doc.ciot_da_viagem:  # é da viagem, e não desta Nota: cancelada, sai outra Nota com o mesmo número (#113)
		return ciot_da_viagem.mdfe_encerrou(doc) if acao == "Encerrar" else None
	if not doc.ciot_gerado or doc.ciot_situacao in ("Encerrado", "Cancelado"):
		return
	_gravar(doc, ciot_pendente=acao, ciot_justificativa=justificativa)
	acertar(doc)


def acertar(doc):
	"""Transmite o CIOT em contingência e faz o encerramento ou cancelamento pendente, nessa ordem. Devolve o
	código da ANTT ao pendente."""
	antt = adaptadores.adaptador("ciot")
	try:
		if doc.ciot_situacao == "Contingência" and not _transmitir(doc, antt):
			return None
		if doc.ciot_pendente:
			return _pendente(doc, antt)
	except SemResposta:
		_gravar(doc, ciot_motivo=_("A ANTT não respondeu. O app tenta de novo de hora em hora."))
	except frappe.ValidationError as erro:
		# Certificado bloqueado ou mensagem fora do leiaute: grava o motivo e o job tenta de novo.
		frappe.db.rollback()
		_gravar(doc, ciot_motivo=str(erro))


def transmitir():
	"""Job de hora em hora: contingências e encerramentos ou cancelamentos que a ANTT não recebeu ainda."""
	for nome in frappe.get_list(
		"Nota", filters={"ciot_gerado": 1}, or_filters={"ciot_situacao": "Contingência", "ciot_pendente": ["is", "set"]},
		pluck="name",
	):  # fmt: skip
		acertar(frappe.get_doc("Nota", nome))


def _transmitir(doc, antt):
	if now_datetime() - get_datetime(doc.ciot_declarado_em) > timedelta(hours=PRAZO_CONTINGENCIA):
		_gravar(doc, ciot_situacao="Fora do prazo", ciot_motivo=_(FORA_DO_PRAZO))
		auditoria.registrar("CIOT fora do prazo da contingência", mudanca={"ciot": doc.ciot}, documento=doc)
		return False
	consulta = antt.consultar(
		{"CodigoIdentificacaoOperacao": doc.ciot, "AnoDeclaracao": doc.ciot_declarado_em.year}, doc.emitente
	)
	if consulta.ok:  # a declaração sem resposta tinha chegado
		_declarado(doc, consulta)
		return True
	resposta = antt.declarar(declaracao(doc, contingencia=True), doc.emitente)
	if resposta.ok:
		_declarado(doc, resposta)
		return True
	if resposta.codigo == EQUIPARADA:
		marcar_equiparada(doc.empresa)
	frappe.log_error(
		"CIOT em contingência recusado", f"{doc.name} {doc.ciot}: {resposta.codigo} {resposta.mensagem}"
	)
	_gravar(
		doc,
		ciot_motivo=_("A ANTT recusou o CIOT em contingência. {0}: {1}").format(
			resposta.codigo, resposta.mensagem
		),
	)
	return False


def _pendente(doc, antt):
	acao, completo = doc.ciot_pendente, f"{doc.ciot}{doc.ciot_verificador or ''}"
	if acao == "Encerrar":
		resposta = antt.encerrar(
			{"CodigoIdentificacaoOperacao": completo, "DadosCarga": {"PesoCarga": float(doc.peso)}},
			doc.emitente,
		)
	else:
		# Prazo do cancelamento em dúvida, sem regra no app: a Portaria SUROC 6/2026, art. 18, II, diz "até 24
		# (vinte e quatro) horas antes da data do início"; a regra B35 do DCS PEF v1.2 aceita até 24 horas depois
		# do início (rejeição 221). Vai como está e a resposta da ANTT fica gravada.
		resposta = antt.cancelar(
			{"CodigoIdentificacaoOperacao": completo, "MotivoCancelamento": doc.ciot_justificativa},
			doc.emitente,
		)
	if resposta.ok or resposta.codigo == JA_FEITO[acao]:
		situacao = "Encerrado" if acao == "Encerrar" else "Cancelado"
		_gravar(
			doc,
			ciot_situacao=situacao,
			ciot_pendente=None,
			ciot_motivo=None,
			ciot_protocolo=resposta.protocolo or doc.ciot_protocolo,
		)
		auditoria.registrar(
			f"CIOT {situacao.lower()} na ANTT",
			mudanca={"ciot": doc.ciot, "codigo": resposta.codigo},
			documento=doc,
		)
		return resposta.codigo
	frappe.log_error(
		f"CIOT: {acao} recusado", f"{doc.name} {doc.ciot}: {resposta.codigo} {resposta.mensagem}"
	)
	# Sem o pendente o job não insiste no que a ANTT recusou; a tela da Nota mostra o CIOT aberto (aberto()).
	_gravar(
		doc,
		ciot_pendente=None,
		ciot_motivo=_("A ANTT recusou {0}: {1}: {2}").format(acao.lower(), resposta.codigo, resposta.mensagem),
	)
	return resposta.codigo


def _declarado(doc, resposta):
	_gravar(
		doc, ciot_gerado=1, ciot_situacao="Declarado", ciot_verificador=resposta.verificador,
		ciot_protocolo=resposta.protocolo, ciot_motivo=resposta.aviso and _("Aviso da ANTT: {0}").format(resposta.aviso),
		antt_aviso=resposta.aviso,
	)  # fmt: skip
	auditoria.registrar(
		"CIOT declarado na ANTT", mudanca={"ciot": doc.ciot, "protocolo": resposta.protocolo}, documento=doc
	)


def _gravar(doc, **valores):
	doc.db_set(valores, update_modified=False)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o que a ANTT devolveu não pode se perder


# --- mensagens ---


def declaracao(doc, contingencia=False):
	"""A declaração da operação da frota própria, com a Empresa como contratada: lotação ou, com mais de um contratante,
	fracionada (Portaria SUROC 6/2026, art. 7º, §§ 1º e 2º; #117)."""
	papel = {"0": "remetente", "3": "destinatario"}
	pagam = [g.get(papel.get(g.toma, "tomador")) for g in doc.grupos()]  # quem paga cada CT-e; o CIOT da Viagem não diz: é de um contratante só (#113)
	contratantes = dict.fromkeys(p.documento for p in pagam if p)
	fracionada = len(contratantes) > 1
	empresa = frappe.db.get_value("Empresa", doc.empresa, ["cnpj", "rntrc"], as_dict=True)
	veiculos = _veiculos(doc)
	declarada = get_datetime(doc.ciot_declarado_em)
	mensagem = {
		"IdOperacaoTransporte": doc.ciot,
		"TipoOperacao": 2 if fracionada else 1,
		"CpfCnpjContratado": empresa.cnpj,
		"RNTRCContratado": (empresa.rntrc or "").zfill(9),
		"CpfCnpjContratante": doc.pagamento_documento,  # quem paga o frete contrata a Empresa
		# shortcut: o campo 7 é um só; com várias entregas vai o destinatário da última (pesquisa/varias-coletas.md).
		"CpfCnpjDestinatario": doc.grupos()[-1].destinatario.documento,
		"ValorFrete": float(doc.valor_frete),
		"DataDeclaracao": declarada.strftime("%Y-%m-%dT%H:%M:%S"),
		"IndContingencia": contingencia,
		"JustificativaContingencia": JUSTIFICATIVA if contingencia else None,
		"DataInicioViagem": str(getdate(doc.viagem_inicio)),
		"DataFimViagem": str(getdate(doc.viagem_fim)),
		"Veiculos": [{"Placa": v.placa, "NumeroEixos": str(v.eixos)} for v in veiculos],
		# Um par por entrega (campo 14 é lista): um contratante com vários pontos segue lotação (SUROC 6/2026,
		# art. 7º, § 1º, com a redação da SUROC 16/2026).
		"OrigemDestino": [
			{
				"Origem": {"CodigoMunicipioOrigem": int(g.origem["cod_mun"]), "CepOrigem": g.cep_carga},
				"Destino": {"CodigoMunicipioDestino": int(g.destino["cod_mun"]), "CepDestino": g.cep_descarga},
				"DistanciaPercorrida": int(g.get("distancia_km") or doc.distancia_km),
			}
			for g in doc.grupos()
		],
		"DadosCarga": {
			# shortcut: natureza da carga pelos 4 primeiros números do NCM, sem prova contra a tabela da ANTT (B9)
			"CodigoNaturezaCarga": int(doc.ncm[:4]),
			"PesoCarga": float(doc.peso),
			"CodigoTipoCarga": int(doc.tipo_carga),
			**({"ContratantesCargFrac": [c for c in contratantes if c != doc.pagamento_documento]} if fracionada else {}),
		},
		"InfPagamento": _pagamento({"TipoPagamento": 6, "ChavePix": doc.pagamento_pix, "CpfCnpjCreditado": empresa.cnpj}, doc),
		"InfIndicadoresOperacionais": {
			"IndAltoDesempenho": False,
			"IndRetornoVazio": bool(doc.get("retorno_vazio")),  # só o do Frete responde; a Nota avulsa não pergunta
			"ComposicaoVeicular": len(veiculos) > 1,  # tração com reboque
		},
	}
	return {c: v for c, v in mensagem.items() if v is not None}


def _pagamento(meio, doc):
	"""A forma e o prazo do frete, os mesmos do MDF-e (#89; Lei 13.703/2018, art. 7º, § 12): uma linha por parcela.
	shortcut: o DCS não tem campo de adiantamento; ele fica no ValorFrete menos as parcelas, como no infPrazo."""
	if not doc.pagamento_a_prazo:
		return [{**meio, "IndPagamento": 0}]
	return [
		{**meio, "IndPagamento": 1, "NumeroParcela": n, "DataVencimento": str(getdate(p.vencimento)), "ValorParcela": float(p.valor)}
		for n, p in enumerate(doc.parcelas, 1)
	]  # fmt: skip


# --- adaptadores (#75) ---


class Simulado(adaptadores.Simulador):
	"""O falso da ANTT e do gerador: confere cada mensagem no leiaute e responde como a ANTT."""

	nome = "CIOT na ANTT"
	respostas = ("Aceitar", "Rejeição 314", "Sem resposta", "Gerador fora", "Rejeição 221", "Aceitar com aviso")
	chave = "ciot_ativo"
	respostas_fora = ("Gerador fora",)
	_guardada = None  # a resposta que o gerar leu e não era para ele: vale para o declarar logo depois

	def gerar(self, documento):
		self._guardada = self.proxima_resposta()
		if self._guardada == "Gerador fora":
			frappe.throw(_(GERADOR_FORA))
		return "".join(str(secrets.randbelow(10)) for _ in range(12))

	def declarar(self, mensagem, emitente):
		validar(DECLARAR, mensagem)
		for p in mensagem["InfPagamento"]:  # regras B105 e B106 do DCS PEF v1.2
			parcela = [p.get(c) is not None for c in ("NumeroParcela", "DataVencimento", "ValorParcela")]
			if p["IndPagamento"] == 1 and not all(parcela):
				return Resposta("252", "Os campos de parcelamento devem ser informados quando o pagamento for parcelado.")
			if p["IndPagamento"] == 0 and any(parcela):
				return Resposta("215", "Os campos de parcelamento não devem ser informados quando o pagamento for à vista.")
		resposta, self._guardada = self._guardada or self.proxima_resposta(), None
		match resposta:
			case "Rejeição 314":
				return Resposta(
					EQUIPARADA,
					"A empresa transportadora só pode emitir CIOT diretamente em nome próprio quando for o transportador contratado.",
				)
			case "Sem resposta":
				raise SemResposta("ANTT")
		return Resposta(
			"110", "Dados inseridos com sucesso!", _protocolo(), f"{secrets.randbelow(10**4):04d}",
			AVISO_DE_TESTE if resposta == "Aceitar com aviso" else None,
		)

	def consultar(self, mensagem, emitente):
		validar(CONSULTAR, mensagem)
		return Resposta("220", "Não foi encontrada nenhuma Operação de Transporte com os dados informados.")

	def encerrar(self, mensagem, emitente):
		return self._evento(ENCERRAR, mensagem)

	def cancelar(self, mensagem, emitente):
		return self._evento(CANCELAR, mensagem)

	def _evento(self, servico, mensagem):
		validar(servico, mensagem)
		resposta = self.proxima_resposta()
		if resposta == "Sem resposta":
			raise SemResposta("ANTT")
		if resposta == "Rejeição 221" and servico == CANCELAR:  # regra B35 do DCS PEF v1.2
			return Resposta("221", "O prazo para cancelamento da operação de transporte foi excedido.")
		return Resposta("110", "Dados inseridos com sucesso!", _protocolo())


def _protocolo():
	return "".join(str(secrets.randbelow(10)) for _ in range(16))


class ANTT(adaptadores.Real):
	"""O número vem do serviço interno com a DLL; o resto vai ao webservice da ANTT com o A1 da Empresa."""

	tempo = 30
	_tls = autorizadores.AutorizadorReal._tls  # o mesmo TLS 1.2 com o A1 e as raízes ICP-Brasil dos autorizadores

	def __init__(self, integracao="ciot", gerador_url=None):
		super().__init__(integracao)
		config = frappe.get_cached_doc(adaptadores.CONFIG)
		self.gerador_url = (gerador_url or config.ciot_gerador_url or "").rstrip("/")
		producao = adaptadores.ambiente() == "Produção"
		self.modelo = config.ciot_antt_url_producao if producao else config.ciot_antt_url_homologacao
		self.raizes = config.raizes_icp_brasil

	@classmethod
	def pendencias(cls, config):
		faltas = [] if config.ciot_gerador_url else [_("endereço do serviço interno do CIOT (gerador)")]
		for campo, nome in (
			("ciot_antt_url_homologacao", "homologação"),
			("ciot_antt_url_producao", "produção"),
		):
			if not config.get(campo):
				faltas.append(_("endereço do webservice da ANTT de {0}").format(nome))
		return faltas

	def testar(self):
		"""Só o serviço interno: a ANTT pede o A1 de uma Empresa ETC, que a plataforma não tem."""
		saude = self._gerador("GET", "/saude")
		return _("O serviço interno do CIOT carregou {0} ({1}).").format(saude["dll"], saude["metodo"])

	def gerar(self, documento):
		return self._gerador("POST", "/gerar", {"documento": documento})["ciot"]

	def declarar(self, mensagem, emitente):
		return self._chamar(DECLARAR, mensagem, emitente)

	def consultar(self, mensagem, emitente):
		return self._chamar(CONSULTAR, mensagem, emitente)

	def encerrar(self, mensagem, emitente):
		return self._chamar(ENCERRAR, mensagem, emitente)

	def cancelar(self, mensagem, emitente):
		return self._chamar(CANCELAR, mensagem, emitente)

	def _gerador(self, metodo, caminho, corpo=None):
		try:
			resposta = requests.request(metodo, self.gerador_url + caminho, json=corpo, timeout=self.tempo)
			dados = resposta.json()
		except (requests.RequestException, ValueError) as erro:
			frappe.log_error("CIOT: serviço interno sem resposta", repr(erro))
			frappe.throw(_(GERADOR_FORA))
		if resposta.status_code != 200:
			frappe.throw(_("O gerador do CIOT recusou: {0}").format(dados.get("erro")))
		return dados

	def _chamar(self, servico, mensagem, emitente):
		validar(servico, mensagem)
		if not self.modelo:
			frappe.throw(_("Falta o endereço do webservice da ANTT na Configuração do Emissor."))
		par = caminho.do(emitente).abrir(f"CIOT {servico}")
		url = urlsplit(self.modelo.format(servico=servico))
		conexao = http.client.HTTPSConnection(
			url.hostname, url.port, timeout=self.tempo, context=self._tls(*par)
		)
		try:
			conexao.request("POST", url.path, json.dumps(mensagem), {"Content-Type": "application/json"})
			resposta = conexao.getresponse()
			dados = json.loads(resposta.read() or b"{}")
		except (OSError, http.client.HTTPException, ValueError) as erro:
			frappe.log_error(f"CIOT: {servico} sem resposta", repr(erro))
			raise SemResposta("ANTT") from erro
		finally:
			conexao.close()
		if dados.get("error") == FORA_DO_RNTRC:
			return Resposta(FORA_DO_RNTRC, _texto(dados.get("message")), dados.get("correlationId"), dados=dados)
		codigo = _texto(dados.get("Codigo"))
		if not codigo:  # também o CERTIFICADO_NAO_FORNECIDO, que é defeito nosso
			frappe.log_error(f"CIOT: {servico} HTTP {resposta.status} sem código", f"{dados.get('error') or ''} {autorizadores.resumo_json(dados)}".strip())
			raise SemResposta("ANTT")
		completo = _texto(dados.get("CodigoIdentificacaoOperacao"))
		return Resposta(
			codigo, _texto(dados.get("Mensagem")), dados.get("Protocolo"),
			dados.get("CodigoVerificador") or (completo[12:] if servico == CONSULTAR else None),
			dados.get("AvisoTransportador") or None, dados,
		)  # fmt: skip


def _texto(valor):
	"""O DCS manda Codigo e Mensagem como texto ou como lista (ConsultarCIOTGerado)."""
	return (
		", ".join(str(v) for v in valor)
		if isinstance(valor, list)
		else re.sub(r"\s+", " ", str(valor or "")).strip()
	)
