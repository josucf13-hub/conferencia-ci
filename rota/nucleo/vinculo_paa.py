"""Vínculo do autônomo com o PAA da CNTA e espelho do DFeDistPAA (#62, spec #51, ADR 0009).

O caminhoneiro faz o vínculo no PES (SVRS), baixa o arquivo de chaves e envia pelo app. O arquivo é
lido em memória, a chave privada vai cifrada em envelope (adaptador `cifra`) e o original é descartado:
não vira File, argumento de job nem log. A emissão só sai depois de o arquivo conferir com o espelho do
DFeDistPAA: um job lê o feed por NSU, com cursor único, e guarda por CPF a situação, a série e a
impressão digital da chave pública. Quem assina pede `carregar(emitente, uso)`.

Tudo aqui é do autônomo: com `paa_ativo` desligado na Configuração do Emissor nada roda, e o caminhoneiro com CNPJ
não passa por este módulo.

O DFeDistPAA e o DFeManSitPAA seguem o MOPAA v1.02 e o pacote PL_DFePAA_102.zip (rota/emissor/xsd/paa-1.02;
adaptador real em rota/emissor/dfedistpaa.py):
- O feed vem por NSU em lotes de até 50: 117 é "nenhum vínculo localizado", 118 "vínculo localizado" e 495
  "Solicitante não autorizado ao serviço". Cada vínculo traz CPF, codSit (0 desvinculado pelo contribuinte,
  1 ativo, 2 pelo PAA, 3 pela administração tributária), série e as chaves RSA (gChavesPAA, privada e pública).
- O adaptador real descarta a gChavePrivada e entrega só a chave pública; o espelho guarda só a impressão dela.
- Suposição (o MOPAA não descreve o arquivo que o caminhoneiro baixa no PES): a chave privada vem em XML
  RSAKeyValue com os parâmetros privados, a estrutura do item 4 do MOPAA, ou em PEM, o formato em que o PES gera
  o par (RSA 1024). Conferir com o primeiro arquivo real, no piloto.
"""

import base64
import hashlib
import re
from xml.etree import ElementTree

import frappe
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import (
	Encoding,
	NoEncryption,
	PrivateFormat,
	PublicFormat,
	load_der_public_key,
	load_pem_private_key,
)
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, now_datetime
from frappe.utils.password import get_decrypted_password, remove_encrypted_password, set_encrypted_password

from rota.nucleo import adaptadores, aparelho, auditoria, cadastro, cifra, correio, modelos_de_email, papel_ativo
from rota.nucleo.doctype.emitente.emitente import do_cpf
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada

CURSOR = "Cursor do DFeDistPAA"
ESPERA_117 = 3  # minutos depois de "nenhum documento" (spec #51)
LOTES_POR_RODADA = 20
COD_SIT_ATIVO = "1"  # MOPAA item 4; 0, 2 e 3 são desfeitos
COD_SIT_DESFEITO = "2"  # desvinculado por comando do PAA, o que o DFeManSitPAA faz
SALTO = 50  # o tamanho do lote do DFeDistPAA (MOPAA item 4)
FECHADO = "Entre cidades, quem só tem CPF emite na Nota Fiscal Fácil, o aplicativo do governo."
ARQUIVO_INVALIDO = "Este arquivo não é o arquivo de chaves do PES. Baixe de novo no PES e envie aqui."
NAO_CONFERE = (
	"O arquivo enviado não é o que a SVRS tem para o seu CPF. Baixe de novo no PES o arquivo de chaves do "
	"vínculo mais recente e envie aqui. Se você acabou de refazer o vínculo, espere alguns minutos e envie "
	"de novo."
)
DESFEITO = "O seu vínculo com a CNTA foi desfeito na SVRS. Refaça o vínculo no PES e envie o arquivo novo."
SUSPENSO = "A CNTA suspendeu a sua emissão: {0}. O aviso e o recurso estão logo abaixo."
SEM_VINCULO = "Faça o vínculo com a CNTA no PES e envie aqui o arquivo de chaves para emitir."
BLOQUEIO = {
	"Chaves enviadas": "Ainda estamos conferindo o seu arquivo de chaves com a SVRS. Avisamos quando ficar pronto.",
	"Não confere": NAO_CONFERE,
	"Desfeito": DESFEITO,
}


# --- API do caminhoneiro ---


@frappe.whitelist(methods=["POST"])
def enviar(arquivo_secret: str, chave_aparelho: str | None = None, pin_secret: str | None = None):
	"""Envio do arquivo de chaves do PES (base64) pelo autônomo logado.

	`chave_aparelho`: chave pública do aparelho que envia, que passa a ser o que emite (#63); `pin_secret`,
	o PIN de 6 números que cria ou troca (opcional).
	"""
	for campo in ("arquivo_secret", "pin_secret"):
		frappe.local.form_dict.pop(campo, None)
	if not cadastro.cnta_ativa():
		frappe.throw(_(FECHADO))
	pessoa = exigir_logada("cpf")
	if frappe.db.get_value("Caminhoneiro", papel_ativo.caminhoneiro() or "-", "caminho") != adaptadores.CNTA:
		frappe.throw(_("O arquivo de chaves é de quem emite pela CNTA. Escolha Só tenho CPF no seu cadastro."))
	chave = ler_chaves(arquivo_secret)
	del arquivo_secret
	if chave_aparelho:
		aparelho.conferir_chave(chave_aparelho)  # antes de mexer no vínculo
		aparelho.conferir_pin(pin_secret, pessoa.cpf)
	marca = impressao(chave.public_key())
	espelho = frappe.db.get_value(
		"Espelho PAA", pessoa.cpf, ["situacao", "impressao", "serie", "cod_sit", "nsu"], as_dict=True
	)
	if espelho and espelho.impressao != marca:
		frappe.throw(_(NAO_CONFERE))
	if espelho and espelho.situacao != "Ativo":
		frappe.throw(_(DESFEITO))
	emitente = do_cpf(pessoa, criar=True)
	vigente = emitente.vinculo_paa and frappe.get_doc("Vinculo PAA", emitente.vinculo_paa)
	if not (vigente and vigente.impressao == marca and vigente.situacao in ("Chaves enviadas", "Ativo")):
		novo = frappe.get_doc(
			{
				"doctype": "Vinculo PAA",
				"emitente": emitente.name,
				"cpf": pessoa.cpf,
				"impressao": marca,
				"enviado_em": now_datetime(),
			}
		).insert(ignore_permissions=True)
		# O envelope fica no __Auth do Frappe: nenhuma API de documento devolve esse valor.
		set_encrypted_password("Vinculo PAA", novo.name, _envelope(chave), "envelope")
		if vigente:
			_encerrar(vigente, "Substituído")
		emitente.db_set("vinculo_paa", novo.name)
		auditoria.registrar(
			"Arquivo de chaves enviado",
			mudanca={"impressao": marca, "anterior": vigente.name if vigente else None},
			documento=novo,
		)
		if espelho:
			_ativar(novo, espelho)
	del chave
	if chave_aparelho:
		aparelho.registrar(pessoa.name, chave_aparelho, "arquivo de chaves", pin_secret)
	return meu_vinculo()


@frappe.whitelist(methods=["GET"])
def meu_vinculo():
	"""Situação vista pelo caminhoneiro: Sem vínculo, Chaves enviadas (conferindo), Ativo, Não confere ou
	Desfeito, ou Suspenso pela CNTA (#71)."""
	resposta = {"aberto": cadastro.cnta_ativa(), "situacao": "Sem vínculo", "mensagem": _(SEM_VINCULO)}
	if not resposta["aberto"]:  # nada do caminho da CNTA aparece com ele fechado
		return {**resposta, "mensagem": _(FECHADO)}
	emitente = do_cpf(exigir_logada("cpf"))
	if papel_ativo.fora_de(papel_ativo.CAMINHONEIRO) or not (emitente and emitente.vinculo_paa):
		return resposta
	v = frappe.db.get_value(
		"Vinculo PAA", emitente.vinculo_paa, ["situacao", "serie", "enviado_em", "ativo_em"], as_dict=True
	)
	if emitente.suspenso:  # #71: o motivo, o aviso e o recurso vêm na mesma tela
		return {**resposta, **v, "situacao": "Suspenso", "mensagem": _(SUSPENSO).format(_(emitente.motivo_suspensao).lower())}
	return {**resposta, **v, "mensagem": _(BLOQUEIO[v.situacao]) if v.situacao in BLOQUEIO else None}


# --- quem assina ---


def carregar(emitente, uso, evento=False):
	"""A chave privada RSA do autônomo, em memória, para assinar `uso` (ex.: "CT-e 5326...") no infPAA.

	Só no worker de emissão. Não devolva, não logue e não passe adiante o que sai daqui. Sem vínculo
	vigente ativo: ValidationError com a mensagem para o caminhoneiro. No `evento`, a regra PAA03 não
	exige o vínculo ativo: vale a chave que ficou guardada (o "Desfeito" guarda). Aparelho e suspensão
	ficam com quem emite (#63, #64, #71).
	"""
	nome = frappe.db.get_value("Emitente", emitente, "vinculo_paa")
	if not nome:
		frappe.throw(_(SEM_VINCULO))
	vinculo = frappe.get_doc("Vinculo PAA", nome)
	envelope = (vinculo.situacao == "Ativo" or evento) and get_decrypted_password(
		"Vinculo PAA", nome, "envelope", raise_exception=False
	)
	if not envelope:
		frappe.throw(_(BLOQUEIO.get(vinculo.situacao, SEM_VINCULO)))
	chave = load_pem_private_key(cifra.decifrar(envelope), None)
	auditoria.registrar("Chaves do vínculo usadas", mudanca={"uso": uso}, documento=vinculo)
	return chave


# --- leitura do DFeDistPAA ---


def ler_dfedistpaa():
	"""Job do agendador (a cada minuto): lê o feed por NSU, em lotes, desde o ultNSU do cursor único;
	depois de 117 ou de uma rejeição espera 3 minutos. Com o feed em dia, confere os vínculos vigentes.
	"""
	if not cadastro.cnta_ativa():
		return
	cursor = frappe.get_doc(CURSOR)
	if cursor.proxima_leitura and get_datetime(cursor.proxima_leitura) > now_datetime():
		return
	dfe = adaptadores.adaptador("dfedistpaa")
	em_dia = False
	for _lote in range(LOTES_POR_RODADA):
		lote = dfe.consultar(cursor.ult_nsu or "0")
		cursor.ultimo_cstat, cursor.ultima_leitura = lote["cStat"], now_datetime()
		# MOPAA item 4: 117 com o maior NSU a mais de 50 é salto na base; anda 50 e pede de novo, sem esperar.
		salto = lote["cStat"] == "117" and cint(lote["maxNSU"]) - cint(lote["ultNSU"]) > SALTO
		if lote["cStat"] == "118":
			for documento in lote["documentos"]:
				_espelhar(documento)
			cursor.ult_nsu, cursor.max_nsu = lote["ultNSU"], lote["maxNSU"]
		elif salto:
			cursor.ult_nsu, cursor.max_nsu = str(cint(lote["ultNSU"]) + SALTO), lote["maxNSU"]
		else:
			if lote["cStat"] == "117":
				cursor.ult_nsu, cursor.max_nsu = lote["ultNSU"], lote["maxNSU"]
				em_dia = True
			else:
				frappe.log_error(
					"DFeDistPAA recusou a leitura", f"cStat {lote['cStat']}: {lote.get('xMotivo')}"
				)
			cursor.proxima_leitura = add_to_date(now_datetime(), minutes=ESPERA_117)
		cursor.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # cada lote fica gravado mesmo se o seguinte falhar
		if lote["cStat"] != "118" and not salto:
			break
	if em_dia:
		conferir_vinculos()


def _espelhar(documento):
	"""Guarda a última situação do CPF. Documento com NSU já visto não volta o espelho."""
	cpf, nsu = documento["cpf"], documento["nsu"]
	espelho = frappe.db.get_value("Espelho PAA", cpf, "nsu")
	if espelho and cint(espelho) >= cint(nsu):
		return
	dados = {
		"situacao": "Ativo" if documento["cod_sit"] == COD_SIT_ATIVO else "Desfeito",
		"cod_sit": documento["cod_sit"],
		"serie": documento["serie"],
		"impressao": impressao(load_der_public_key(base64.b64decode(documento["chave_publica"]))),
		"nsu": nsu,
		"atualizado_em": now_datetime(),
	}
	if espelho:
		frappe.db.set_value("Espelho PAA", cpf, dados)
	else:
		frappe.get_doc({"doctype": "Espelho PAA", "cpf": cpf, **dados}).insert(ignore_permissions=True)


def conferir_vinculos():
	"""Compara cada vínculo vigente (Chaves enviadas ou Ativo) com o espelho e avisa quem mudou."""
	for nome in frappe.get_all("Vinculo PAA", {"situacao": ["in", ("Chaves enviadas", "Ativo")]}, pluck="name"):
		vinculo = frappe.get_doc("Vinculo PAA", nome)
		espelho = frappe.db.get_value(
			"Espelho PAA", vinculo.cpf, ["situacao", "impressao", "serie", "cod_sit", "nsu"], as_dict=True
		)
		if not espelho:
			continue  # o CPF ainda não chegou no feed
		if espelho.impressao != vinculo.impressao:
			if vinculo.situacao == "Chaves enviadas":
				_encerrar(vinculo, "Não confere")
				_avisar(vinculo, modelos_de_email.CHAVES_NAO_CONFEREM)
			else:
				_encerrar(vinculo, "Desfeito")
				_avisar(vinculo, modelos_de_email.VINCULO_DESFEITO)
		elif espelho.situacao != "Ativo":
			_encerrar(vinculo, "Desfeito")
			_avisar(vinculo, modelos_de_email.VINCULO_DESFEITO)
		elif vinculo.situacao == "Chaves enviadas":
			_ativar(vinculo, espelho)
			_avisar(vinculo, modelos_de_email.VINCULO_ATIVO)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # fim do job


def ao_sair_do_simulado():
	"""O espelho feito com o feed simulado não vale fora do Simulado: apaga o feed e o espelho, volta o
	cursor para o NSU zero e devolve os vínculos ativos para conferência com o feed de verdade."""
	frappe.db.delete("Vinculo Simulado")
	frappe.db.delete("Espelho PAA")
	frappe.db.set_single_value(CURSOR, {"ult_nsu": "0", "max_nsu": None, "proxima_leitura": None})
	for nome in frappe.get_all("Vinculo PAA", {"situacao": "Ativo"}, pluck="name"):
		frappe.db.set_value("Vinculo PAA", nome, {"situacao": "Chaves enviadas", "ativo_em": None})


# --- arquivo e chaves ---


def ler_chaves(arquivo_secret):
	"""A chave privada RSA do arquivo de chaves (base64). Suposição do formato: ver o docstring."""
	try:
		conteudo = base64.b64decode(arquivo_secret, validate=True)
		if b"-----BEGIN" in conteudo:
			chave = load_pem_private_key(conteudo, None)
		else:
			chave = _rsa_de_xml(conteudo)
	except Exception:
		frappe.throw(_(ARQUIVO_INVALIDO))
	if not isinstance(chave, rsa.RSAPrivateKey):
		frappe.throw(_(ARQUIVO_INVALIDO))
	return chave


def _rsa_de_xml(conteudo):
	"""RSAKeyValue com os parâmetros privados, como o RSA.ToXmlString(true) do .NET."""
	raiz = ElementTree.fromstring(conteudo)
	no = raiz if raiz.tag.endswith("RSAKeyValue") else next(e for e in raiz.iter() if e.tag.endswith("RSAKeyValue"))
	n = {re.sub(r"^\{.*\}", "", e.tag): int.from_bytes(base64.b64decode(e.text.strip())) for e in no}
	publica = rsa.RSAPublicNumbers(n["Exponent"], n["Modulus"])
	return rsa.RSAPrivateNumbers(n["P"], n["Q"], n["D"], n["DP"], n["DQ"], n["InverseQ"], publica).private_key()


def impressao(chave_publica):
	"""SHA-256 do SubjectPublicKeyInfo DER, em hexadecimal: o que se compara sem guardar a chave."""
	return hashlib.sha256(chave_publica.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).hexdigest()


def _envelope(chave):
	return cifra.cifrar(chave.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))


# --- situação do vínculo ---


def desfazer(emitente):
	"""Exclusão de conta (#72): desfaz o vínculo na SVRS (DFeManSitPAA) e apaga as chaves na hora. O registro do
	vínculo fica pelo prazo legal (spec #51, "na exclusão só as chaves são apagadas")."""
	desvincular(emitente, "Exclusão de conta")
	for nome in frappe.get_all("Vinculo PAA", {"emitente": emitente}, pluck="name"):
		vinculo = frappe.get_doc("Vinculo PAA", nome)
		if not vinculo.chaves_apagadas_em:
			remove_encrypted_password("Vinculo PAA", nome, "envelope")
			vinculo.db_set("chaves_apagadas_em", now_datetime())


def desvincular(emitente, motivo):
	"""DFeManSitPAA: desfaz o vínculo na SVRS e encerra o vigente. Só em fraude, chave comprometida ou exclusão de
	conta (spec #51); quem chama decide. As chaves ficam: o evento da Nota não exige o vínculo ativo (PAA03)."""
	cpf = frappe.db.get_value("Emitente", emitente, "cpf")
	if cpf and frappe.db.get_value("Espelho PAA", cpf, "situacao") == "Ativo":
		adaptadores.adaptador("dfedistpaa").desfazer(cpf)
		auditoria.registrar("Vínculo PAA desfeito na SVRS", mudanca={"motivo": motivo}, documento=frappe.get_doc("Emitente", emitente))
	for nome in frappe.get_all("Vinculo PAA", {"emitente": emitente, "situacao": ["in", ("Chaves enviadas", "Ativo")]}, pluck="name"):
		_encerrar(frappe.get_doc("Vinculo PAA", nome), "Desfeito")


def _ativar(vinculo, espelho):
	vinculo.db_set(
		{"situacao": "Ativo", "serie": espelho.serie, "cod_sit": espelho.cod_sit, "nsu": espelho.nsu, "ativo_em": now_datetime()}
	)
	pessoa = frappe.db.get_value("Emitente", vinculo.emitente, "pessoa")
	frappe.db.set_value("Pessoa", pessoa, "situacao", "Verificada")
	auditoria.registrar("Vínculo PAA ativo", mudanca={"serie": espelho.serie, "nsu": espelho.nsu}, documento=vinculo)


def _encerrar(vinculo, situacao):
	"""Não confere, Desfeito ou Substituído. O registro fica pelo prazo legal; a chave substituída sai na hora."""
	mudanca = {"situacao": situacao, "encerrado_em": now_datetime()}
	if situacao in ("Substituído", "Não confere"):
		remove_encrypted_password("Vinculo PAA", vinculo.name, "envelope")
		mudanca["chaves_apagadas_em"] = now_datetime()
	vinculo.db_set(mudanca)
	auditoria.registrar(f"Vínculo PAA {situacao.lower()}", documento=vinculo)


def _avisar(vinculo, modelo):
	pessoa = frappe.db.get_value("Emitente", vinculo.emitente, "pessoa")
	correio.enviar(frappe.db.get_value("Pessoa", pessoa, "email"), modelo, {})


# --- simulador ---


class Simulado(adaptadores.Simulador):
	"""O DFeDistPAA no modo Simulado: o feed são os registros de Vinculo Simulado (nome = NSU)."""

	nome = "Vínculo do autônomo (PAA)"
	respostas = ("Responder", "Rejeição 495", "Sem resposta")
	trava = adaptadores.CNTA
	chave = "paa_ativo"
	lote = SALTO

	def consultar(self, ult_nsu):
		match self.proxima_resposta():
			case "Rejeição 495":
				return {"cStat": "495", "xMotivo": "Solicitante não autorizado ao serviço"}
			case "Sem resposta":
				frappe.throw(_("A SVRS não respondeu. A leitura do DFeDistPAA tenta de novo no próximo minuto."))
		ultimo = frappe.get_all("Vinculo Simulado", order_by="name desc", limit=1, pluck="name")
		maximo = str(ultimo[0] if ultimo else 0)
		documentos = frappe.get_all(
			"Vinculo Simulado",
			{"name": [">", cint(ult_nsu)]},
			["name as nsu", "cpf", "cod_sit", "serie", "chave_publica"],
			order_by="name asc",
			limit=self.lote,
		)
		if not documentos:
			return {"cStat": "117", "xMotivo": "Nenhum documento localizado", "ultNSU": maximo, "maxNSU": maximo}
		for d in documentos:
			d.nsu = str(d.nsu)
		return {
			"cStat": "118",
			"xMotivo": "Documento localizado",
			"ultNSU": documentos[-1].nsu,
			"maxNSU": maximo,
			"documentos": documentos,
		}

	def desfazer(self, cpf):
		"""O DFeManSitPAA no Simulado: a SVRS desfaz o vínculo e o feed traz o CPF desfeito."""
		if self.proxima_resposta() == "Sem resposta":
			frappe.throw(_("A SVRS não respondeu ao pedido de desfazer o vínculo. Tente de novo em alguns minutos."))
		ultimo = frappe.get_last_doc("Vinculo Simulado", {"cpf": cpf})
		frappe.get_doc(
			{"doctype": "Vinculo Simulado", "cpf": cpf, "cod_sit": COD_SIT_DESFEITO, "serie": ultimo.serie,
			 "chave_publica": ultimo.chave_publica}
		).insert(ignore_permissions=True)  # fmt: skip

	@staticmethod
	def vincular(cpf, chave_publica, cod_sit=COD_SIT_ATIVO, serie=970):
		"""O que o PES faz ao vincular (ou desfazer) um CPF: um documento novo no feed. Para testes e Desk."""
		spki = chave_publica.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
		return frappe.get_doc(
			{
				"doctype": "Vinculo Simulado",
				"cpf": cpf,
				"cod_sit": cod_sit,
				"serie": serie,
				"chave_publica": base64.b64encode(spki).decode(),
			}
		).insert(ignore_permissions=True)
