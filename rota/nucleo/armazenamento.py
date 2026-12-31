"""Guarda legal no Object Storage da OCI (#67): XML autorizados, eventos e protocolo (Emissor) e o Hash do Dia
(auditoria, issue #38). Cada arquivo é gravado uma vez só: o mesmo conteúdo de novo não é erro (o job pode
repetir), outro conteúdo no mesmo nome é recusado.

Bloqueio de apagar e cifra são do bucket, não de cada arquivo: regra de retenção travada (time-bound, locked)
e chave mestra do OCI Vault (kms_key_id). O `testar` confere as duas. Retenção conta da última modificação de
cada objeto e impede mudar e apagar (docs da OCI, "Using Retention Rules", conferido em 23/12/2026).
"""

import base64
import hashlib
import json
from datetime import date, datetime, timezone

import frappe
from frappe import _
from frappe.utils import getdate

from rota.nucleo import adaptadores

# 31/12 do 6º ano depois da emissão fica a menos de 7 anos de qualquer dia do ano da emissão.
ANOS_DE_RETENCAO = 7
OUTRO_CONTEUDO = "Já há outro arquivo guardado com o nome {0}. A guarda legal não troca arquivo guardado."
SEM_RESPOSTA = "O Object Storage não respondeu. O app tenta guardar de novo daqui a pouco."


def prazo_fiscal(momento) -> date:
	"""31/12 do 6º ano depois do ano de `momento` (docs/arquitetura.md, Segurança): o prazo do XML guardado e do
	dado pessoal do Evento de Auditoria fiscal, que vencem juntos. Lançamento decai em 5 anos do primeiro dia do
	exercício seguinte àquele em que poderia ser feito (CTN, art. 173, I); o pior caso é o de dezembro, apurado
	no ano seguinte."""
	return date(getdate(momento).year + 6, 12, 31)


def guardar(nome: str, conteudo: bytes, metadados: dict | None = None) -> str:
	"""Grava `conteudo` em `nome` uma vez só e devolve o SHA-256 (hex) do que ficou guardado."""
	return adaptadores.adaptador("armazenamento").guardar(nome, conteudo, metadados or {})


def sha256(conteudo: bytes) -> str:
	return hashlib.sha256(conteudo).hexdigest()


class Simulado(adaptadores.Simulador):
	"""O arquivo fica no DocType Arquivo Guardado Simulado, que só aceita inclusão, como o bucket travado."""

	nome = "Guarda legal (OCI Object Storage)"
	campos = ("storage_namespace", "storage_bucket")
	respostas = ("Guardar", "Sem resposta")

	def guardar(self, nome, conteudo, metadados):
		if self.proxima_resposta() == "Sem resposta":
			frappe.throw(_(SEM_RESPOSTA))
		hash_ = sha256(conteudo)
		guardado = frappe.db.get_value("Arquivo Guardado Simulado", nome, "sha256")
		if guardado:
			if guardado != hash_:
				frappe.throw(_(OUTRO_CONTEUDO).format(nome))
			return hash_
		frappe.get_doc(
			{
				"doctype": "Arquivo Guardado Simulado",
				"nome": nome,
				"sha256": hash_,
				"tamanho": len(conteudo),
				"metadados": json.dumps(metadados, ensure_ascii=False),
				"conteudo": base64.b64encode(conteudo).decode(),
			}
		).insert(ignore_permissions=True)
		return hash_


class ObjectStorage(adaptadores.Real):
	"""Bucket da Configuração (storage_namespace, storage_bucket). A credencial da OCI é a do usuário do sistema
	que roda o app (~/.oci/config), como no CifraVault."""

	campo_bucket = "storage_bucket"

	def __init__(self, integracao="armazenamento", cliente=None):
		super().__init__(integracao)
		config = frappe.get_cached_doc(adaptadores.CONFIG)
		self.namespace, self.bucket = config.storage_namespace, config.get(self.campo_bucket)
		self._cliente = cliente  # o teste passa um cliente do SDK apontado para o falso local

	@property
	def cliente(self):
		if not self._cliente:
			import oci  # importação pesada: só quem fala com a OCI paga

			self._cliente = oci.object_storage.ObjectStorageClient(oci.config.from_file())
		return self._cliente

	def guardar(self, nome, conteudo, metadados):
		import oci

		digest = hashlib.sha256(conteudo).digest()
		try:
			self.cliente.put_object(
				self.namespace, self.bucket, nome, conteudo,
				if_none_match="*",  # nunca sobrescreve
				opc_checksum_algorithm="SHA256", opc_content_sha256=base64.b64encode(digest).decode(),
				opc_meta={**metadados, "sha256": digest.hex()},
			)  # fmt: skip
		except oci.exceptions.ServiceError:
			# Já existe (ou a regra de retenção barrou): vale se for o mesmo conteúdo.
			try:
				guardado = self.cliente.head_object(self.namespace, self.bucket, nome).headers.get(
					"opc-meta-sha256"
				)
			except oci.exceptions.ServiceError:
				guardado = None
			if guardado is None:
				raise
			if guardado != digest.hex():
				frappe.throw(_(OUTRO_CONTEUDO).format(nome))
		return digest.hex()

	def testar(self):
		bucket = self.cliente.get_bucket(self.namespace, self.bucket).data
		regras = self.cliente.list_retention_rules(self.namespace, self.bucket).data.items
		agora = datetime.now(timezone.utc)
		# a trava agendada só vale quando chega a data dela: até lá a regra ainda pode ser removida
		travada = any(
			r.time_rule_locked and r.time_rule_locked <= agora and r.duration and self._retencao_basta(r.duration)
			for r in regras
		)
		faltas = []
		if not bucket.kms_key_id:
			faltas.append(_("cifra com a chave do OCI Vault"))
		if not travada:
			faltas.append(self._retencao_que_falta())
		if faltas:
			frappe.throw(_("O bucket {0} respondeu, mas falta: {1}.").format(self.bucket, ", ".join(faltas)))
		return _("Conectou no bucket {0}: cifrado com o OCI Vault e com bloqueio de apagar.").format(
			self.bucket
		)


	def _retencao_basta(self, duracao):
		return _anos(duracao) >= ANOS_DE_RETENCAO

	def _retencao_que_falta(self):
		return _("regra de retenção travada de {0} anos ou mais").format(ANOS_DE_RETENCAO)


def _anos(duracao):
	return duracao.time_amount if duracao.time_unit == "YEARS" else duracao.time_amount / 365
