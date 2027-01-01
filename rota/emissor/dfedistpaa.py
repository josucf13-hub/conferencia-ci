"""Adaptador real do DFeDistPAA e do DFeManSitPAA da SVRS (#64b), o mesmo contrato do `vinculo_paa.Simulado`.

Fonte: MOPAA v1.02 (portal PES, Documentos, 16/09/2026), capítulo 9 e itens 4 e 5, e o pacote de XSD
PL_DFePAA_102.zip (rota/emissor/xsd/paa-1.02). SOAP 1.2 e TLS 1.2 mútuo com o e-CNPJ A1 da CNTA, que precisa
estar habilitado no PES (senão, rejeição 495). O pedido não leva tpAmb: o ambiente é só o endereço.

O retorno do distPAA traz a chave privada de cada vínculo (gChavesPAA/gChavePrivada). O app não a usa: a chave
que assina é a do arquivo que o próprio caminhoneiro envia (ADR 0009). Daqui só sai a pública.
"""

import base64

import frappe
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from frappe import _
from frappe.utils import cint, today

from rota.emissor.autorizadores import SVRS, AutorizadorReal
from rota.nucleo import adaptadores
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import carregar_a1

NS = "http://www.portalfiscal.inf.br/paa"
VER_APLIC = "RotaFacil-1"
# Página Pes/Servicos da SVRS e MOPAA v1.02; {servico} é dfeDistPAA ou dfeManSitPAA. Homologação não publicada.
ENDERECOS = {"paa_url_producao": "https://svd.svrs.rs.gov.br/PRPAASVD/{servico}/{servico}.asmx"}
JA_DESVINCULADO = "315"
DESVINCULADO = ("100", JA_DESVINCULADO)
JUSTIFICATIVA = "Vínculo desfeito pelo PAA da CNTA"


def enderecos_padrao():
	"""Preenche o endereço de produção, se vazio. Roda no install e no migrate."""
	vazios = {c: v for c, v in ENDERECOS.items() if not frappe.db.get_single_value(adaptadores.CONFIG, c)}
	if vazios:
		frappe.db.set_single_value(adaptadores.CONFIG, vazios)


class DFeDistPAA(AutorizadorReal):
	"""Lê o feed de vínculos por NSU (distPAA) e desfaz um vínculo (manSitPAA). Sem resposta, erro de rede ou HTTP
	fora de 200: SemResposta, e o job tenta de novo no minuto seguinte.

	shortcut: o envelope segue a convenção dos DF-e da SVRS (paaDadosMsg no namespace wsdl/<serviço>), sem prova; o
	WSDL pede certificado e não foi lido. O Testar confere o namespace no WSDL publicado antes de ligar.
	"""

	nome, tipo, dados = "Vínculo do autônomo (PAA)", "PAA", "paaDadosMsg"
	leiaute = {"ns": NS, "versao": "1.00", "prefixo": ""}
	servicos = {"distribuir": ("dfeDistPAA", "distPAA"), "manter": ("dfeManSitPAA", "manSitPAA")}
	retorno = {"distribuir": "retDistPAA", "manter": "retManSitPAA"}
	wsdl = {"distribuir": f"{NS}/wsdl/DFeDistPAA", "manter": f"{NS}/wsdl/DFeManSitPAA"}
	fora = adaptadores.Real.fora  # sem status do serviço: fora do ar é o Testar falhar

	@classmethod
	def pendencias(cls, config):
		if config.get("ambiente") == "Homologação" and not config.get("paa_url_homologacao"):
			return [_("falta o endereço de homologação, que a SVRS não publica")]
		if config.get("ambiente") != "Homologação" and not config.get("paa_url_producao"):
			return [_("falta o endereço de produção")]
		return []

	def consultar(self, ult_nsu):
		pedido = self._xml(
			"distPAA", verAplic=VER_APLIC, CNPJPAA=self._cnpj(), ultNSU=f"{cint(ult_nsu):015d}"
		)
		ret = self._enviar(SVRS, "distribuir", pedido, carregar_a1("cnta"))
		lote = {c: self._texto(ret, c) for c in ("cStat", "xMotivo", "ultNSU")}
		lote["maxNSU"] = self._texto(ret, "ultNSUSVD")
		# O vínculo de CNPJ (CNPJEmit) não é do autônomo: o espelho é por CPF.
		lote["documentos"] = [
			self._vinculo(inf) for inf in ret.iter(f"{{{NS}}}infPAA") if self._campo(inf, "CPFEmit")
		]
		return lote

	def desfazer(self, cpf):
		"""tpMan 1, Desvincular. 315 (já desvinculado) também serve: o que se queria já está feito."""
		pedido = self._xml(
			"ManSitPAA",
			verAplic=VER_APLIC,
			CNPJPAA=self._cnpj(),
			CPFEmit=cpf,
			tpMan=1,
			dReg=today(),
			xJust=JUSTIFICATIVA,
		)
		ret = self._enviar(SVRS, "manter", pedido, carregar_a1("cnta"))
		cstat = self._texto(ret, "cStat")
		if cstat not in DESVINCULADO:
			frappe.throw(
				_("A SVRS recusou desfazer o vínculo: {0} {1}").format(cstat, self._texto(ret, "xMotivo"))
			)

	def testar(self):
		linhas = []
		for servico, (nome, _metodo) in self.servicos.items():
			publicado = self._namespace_publicado(SVRS, servico, carregar_a1("cnta"))
			linhas.append(
				_("{0}: no ar").format(nome)
				if publicado == self._ns(servico)
				else _("{0}: o WSDL publica outro namespace, {1}").format(nome, publicado)
			)
		return "\n".join(linhas)

	# --- por dentro ---

	def _ns(self, servico):
		return self.wsdl[servico]

	def _url(self, sigla, nome):
		campo = "paa_url_producao" if self.tp_amb == 1 else "paa_url_homologacao"
		modelo = frappe.db.get_single_value(adaptadores.CONFIG, campo)
		if not modelo:
			frappe.throw(_("Falta o endereço do PAA da SVRS na Configuração do Emissor."))
		return modelo.format(servico=nome)

	def _cnpj(self):
		return frappe.db.get_single_value(adaptadores.CONFIG, "cnta_cnpj")

	def _campo(self, el, nome):
		return el.findtext(f"{{{NS}}}{nome}")

	def _vinculo(self, inf):
		"""O documento do feed como o Simulado entrega: a chave pública em SubjectPublicKeyInfo DER, base64."""
		chave = inf.find(f"{{{NS}}}gChavesPAA/{{{NS}}}gChavePublica/{{{NS}}}RSAKeyValue")
		n, e = (
			int.from_bytes(base64.b64decode(chave.findtext(f"{{{NS}}}{c}"))) for c in ("Modulus", "Exponent")
		)
		spki = (
			rsa.RSAPublicNumbers(e, n)
			.public_key()
			.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
		)
		return {
			"nsu": inf.get("NSUPAA"),
			"cpf": self._campo(inf, "CPFEmit"),
			"cod_sit": self._campo(inf, "codSit"),
			"serie": self._campo(inf, "serie"),
			"chave_publica": base64.b64encode(spki).decode(),
		}
