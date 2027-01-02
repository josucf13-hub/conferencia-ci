"""O caminho de emissão do Emitente (ADR 0005): quem assina, com que série, em que condições e o que muda no XML.

`do(emitente)` escolhe entre o `A1` do titular, o `PAA` da CNTA e, com a CNTA fechada, o `SoCPF`; a emissão, os eventos, a NFS-e e o CIOT usam a mesma
interface sem perguntar qual é. Caminho novo entra aqui, como outra classe, sem tocar neles.

A credencial tem três cuidados que ninguém de fora precisa lembrar: só se abre no worker (ADR 0007), o uso do A1, da chave
do vínculo e da procuração fica na auditoria e a trava da cadeia da auditoria (#82) sai antes de falar com a rede. As regras de imposto do autônomo continuam em
tributos.py: são da pessoa, não do caminho.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from rota.emissor import assinatura, paa
from rota.nucleo import adaptadores, auditoria, cadastro, certificado, vinculo_paa
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import carregar_a1
from rota.nucleo.doctype.emitente import emitente as doctype_emitente

NO_XML = ("inscricao_estadual", "regime", "logradouro", "numero", "bairro", "codigo_municipio", "municipio", "uf")
SO_NO_WORKER = "A assinatura só se abre na fila de emissão. Tente de novo pelo app."
# MOC do CT-e, regra D03 (rejeição 292): "CPF apenas para o evento assinado pelo CPF do tomador do serviço". MOC do MDF-e,
# regra F71 (234): com CPF, só carga própria. As duas abrem exceção só para a Nota Fiscal Fácil.
NA_NFF = (
	"Só com CPF, o CT-e e o MDF-e não saem por este app: a SEFAZ não aceita certificado de CPF para frete. Emita na Nota "
	"Fiscal Fácil, o aplicativo do governo. A Nota mostra os dados prontos para copiar."
)
SEM_NFSE = (
	"Só com CPF, a NFS-e do frete dentro da cidade ainda não sai por este app. Pergunte na prefeitura como emitir com o seu "
	"CPF."
)
OPERADORA_SEM_A1 = "A NFS-e por procuração está parada: o certificado da operadora venceu. A Nota fica guardada."


def do(emitente):
	"""O caminho do Emitente (o nome dele)."""
	if doctype_emitente.caminho(emitente) == doctype_emitente.A1:
		return A1(emitente)
	return (PAA if cadastro.cnta_ativa() else SoCPF)(emitente)


class Caminho:
	"""O que não muda de um caminho para outro."""

	fora_do_cadastro = ()  # o que o cadastro do Emitente não precisa ter

	def __init__(self, emitente):
		self.emitente = emitente

	so_cpf = False  # sem A1 e sem CNTA: o CT-e e o MDF-e saem na Nota Fiscal Fácil
	falta_no_cadastro = "o regime, a inscrição estadual e o endereço do emitente, em Eu, Dados do emitente"

	def recusa_da_nfse(self):
		"""Por que a NFS-e não sai por aqui, ou None."""
		return None

	def cadastro_completo(self):
		"""O Emitente tem o que o XML pede: o endereço e, no A1, o regime e a inscrição estadual."""
		campos = [c for c in NO_XML if c not in self.fora_do_cadastro]
		return all(frappe.db.get_value("Emitente", self.emitente, campos))


class A1(Caminho):
	"""O CNPJ com o próprio certificado: direto na SEFAZ e na SVRS."""

	paa = False  # procEmi 4 e infPAA no XML (#64)
	sempre_svrs = False  # o autorizador do CT-e é o da UF
	pela_procuracao = False  # a NFS-e sai assinada pelo próprio emitente

	def conferir(self, evento=False):
		"""ValidationError com a mensagem para a pessoa se não dá para assinar agora. Não abre a chave nem grava nada."""
		certificado.conferir(self.emitente)

	def serie(self):
		"""A série que o caminho impõe ao CT-e e ao MDF-e, ou None: vale a do cadastro."""
		return None

	def autor(self, chave):
		"""(tag, documento) de quem pede o evento do documento `chave`."""
		return "CNPJ", chave[6:20]

	def aviso_do_evento(self):
		"""O que avisar a quem pede um evento, ou None."""
		return None

	def abrir(self, uso):
		"""(chave privada, certificado) para o TLS mútuo com o autorizador. Vive só na memória do worker."""
		_so_no_worker()
		par = certificado.carregar(self.emitente, uso)
		_soltar_a_auditoria()
		return par

	def assinar(self, raiz, uso, evento=False):
		"""Assina o CT-e, o MDF-e ou o evento deles, no lugar."""
		assinatura.assinar(raiz, *self.abrir(uso))

	def assinar_nfse(self, raiz, uso, nota):
		"""Assina a DPS da NFS-e ou o pedido de cancelamento dela, no lugar."""
		assinatura.assinar(raiz, *self.abrir(uso))


class PAA(Caminho):
	"""O autônomo pela CNTA: a chave do vínculo vai no infPAA, e o e-CNPJ da CNTA assina o XML e abre o TLS (#64)."""

	paa = True
	procuradora = "cnta"  # de quem é o e-CNPJ que assina a NFS-e
	sempre_svrs = True  # regra 909 da NT CT-e 2024.003, também para os eventos
	pela_procuracao = True
	fora_do_cadastro = ("inscricao_estadual", "regime")  # CRT 4 e sem IE (regra G105, #58)
	falta_no_cadastro = "o seu endereço, em Eu, Dados do emitente"

	def conferir(self, evento=False):
		paa.exigir_cnta()
		if not evento:  # a SVRS aceita evento de vínculo desfeito (regra PAA03)
			paa.exigir_vinculo(self.emitente)
			if frappe.db.get_value("Emitente", self.emitente, "regime_regular_ibscbs"):
				frappe.throw(_(paa.OPTANTE))

	def serie(self):
		return paa.serie(self.emitente)  # a que a SVRS deu no vínculo (regra 912)

	def autor(self, chave):
		return "CPF", chave[9:20]

	def aviso_do_evento(self):
		vinculo = frappe.db.get_value("Emitente", self.emitente, "vinculo_paa")
		return None if frappe.db.get_value("Vinculo PAA", vinculo, "situacao") == "Ativo" else _(paa.EVENTO_SEM_VINCULO)

	def abrir(self, uso):
		# O TLS da CNTA não vai à auditoria: quem registra o uso é a assinatura, com a chave do vínculo.
		# shortcut: no PAA o TLS sai com o e-CNPJ da CNTA (o mesmo da XMLDSig); conferir no piloto da Fase 2.
		_so_no_worker()
		return carregar_a1("cnta")

	def assinar(self, raiz, uso, evento=False):
		_so_no_worker()
		par = paa.assinar(raiz, self.emitente, uso, evento=evento)  # infPAA, com a chave do vínculo mesmo desfeito no evento
		_soltar_a_auditoria()
		assinatura.assinar(raiz, *par)

	def assinar_nfse(self, raiz, uso, nota):
		"""A CNTA como procuradora do TAC no Emissor Nacional (spec #51): sem infPAA e sem depender do vínculo."""
		_so_no_worker()
		par = carregar_a1(self.procuradora)
		auditoria.registrar("Procuração da NFS-e usada", mudanca={"uso": uso}, documento=nota)
		_soltar_a_auditoria()
		assinatura.assinar(raiz, *par)


class SoCPF(PAA):
	"""O autônomo com a CNTA fechada. Entre cidades, os documentos são da Nota Fiscal Fácil e aqui nada assina CT-e nem MDF-e.
	Na cidade, a NFS-e sai com o e-CPF dele ou por procuração à operadora (FAQ da NFS-e, 17.2 e 17.7), se a chave estiver
	ligada no Desk."""

	so_cpf = True
	procuradora = "operadora"
	falta_no_cadastro = "o seu endereço e a sua inscrição municipal, em Documentos, NFS-e na sua cidade"

	def __init__(self, emitente):
		super().__init__(emitente)
		procuracao = frappe.db.get_single_value(adaptadores.CONFIG, "nfse_procuracao_ativa")
		ecpf = frappe.db.get_single_value(adaptadores.CONFIG, "nfse_ecpf_ativa")
		nome = ecpf and frappe.db.get_value("Emitente", emitente, "certificado")
		tem = nome and frappe.db.get_value("Certificado", nome, "situacao") == "Ativo"
		self.com_ecpf = bool(ecpf and (tem or not procuracao))
		self.pela_procuracao = bool(procuracao and not self.com_ecpf)
		self.validade = frappe.db.get_single_value(adaptadores.CONFIG, "operadora_a1_validade")

	def cadastro_completo(self):
		"""A NFS-e de CPF leva a inscrição municipal: o município acha a pessoa no CNC por cidade, CPF e inscrição (E0099)."""
		return super().cadastro_completo() and bool(frappe.db.get_value("Emitente", self.emitente, "inscricao_municipal"))

	def recusa_da_nfse(self):
		"""Por que a NFS-e não sai por aqui para quem só tem CPF, ou None."""
		return None if self.com_ecpf or self.pela_procuracao else _(SEM_NFSE)

	def conferir(self, evento=False):
		if recusa := self.recusa_da_nfse():
			frappe.throw(_(vinculo_paa.FECHADO) if evento else recusa)
		if self.com_ecpf:
			certificado.conferir(self.emitente)
		elif not self.validade or getdate(self.validade) < getdate():
			frappe.throw(_(OPERADORA_SEM_A1))

	def abrir(self, uso):
		_so_no_worker()
		if not self.com_ecpf:
			return carregar_a1(self.procuradora)
		par = certificado.carregar(self.emitente, uso)
		_soltar_a_auditoria()
		return par

	def assinar(self, raiz, uso, evento=False):
		frappe.throw(_(vinculo_paa.FECHADO if evento else NA_NFF))

	def assinar_nfse(self, raiz, uso, nota):
		if self.com_ecpf:
			assinatura.assinar(raiz, *self.abrir(uso))
		else:
			super().assinar_nfse(raiz, uso, nota)


def _so_no_worker():
	if getattr(frappe.local, "request", None):
		frappe.throw(_(SO_NO_WORKER))


def _soltar_a_auditoria():
	# Registrar o uso trava a cadeia da auditoria até o commit (#82): solta antes de sair para a rede.
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o uso da credencial fica registrado mesmo se o envio falhar
