"""Cifra em envelope (ADR 0007): o segredo vai cifrado com uma chave de dados, e a chave de dados vai
embrulhada pela chave mestra, presa no OCI Vault: o banco guarda só a chave de dados embrulhada. Com o Vault
configurado, ele vale em qualquer ambiente. Sem ele, o Simulado usa a chave do próprio site (encryption_key), só
para segredo fictício: certificado de verdade é recusado (certificado._exigir_cofre).

Cada envelope leva a marca da cifra que o fez, e é ela que abre. O da chave do site só abre no Simulado.
"""

import base64
import json
import os

import frappe
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from frappe import _
from frappe.utils.password import decrypt, encrypt

from rota.nucleo import adaptadores


# Nomes com "secret" e "key": o traceback com variáveis do Frappe (developer_mode) mascara o valor.
def cifrar(secret: bytes) -> str:
	if not no_cofre():
		return adaptadores.adaptador("cifra").cifrar(secret)
	try:
		return CifraVault().cifrar(secret)
	except frappe.ValidationError:
		raise
	except Exception as erro:
		# Só o tipo do erro: o traceback passaria perto do segredo. Adiado, porque a recusa desfaz a transação.
		frappe.log_error("O OCI Vault não cifrou", f"{type(erro).__name__} {getattr(erro, 'code', '')}", defer_insert=True)
	# Fora do `except`: a exceção original não vai junto. Nunca cai para a chave do site.
	frappe.throw(_("O cofre das chaves não respondeu, e nada foi guardado. Tente de novo em alguns minutos."))


def decifrar(envelope: str) -> bytes:
	marca = json.loads(envelope).get("cifra")
	if marca == CifraVault.marca and no_cofre():
		return CifraVault().decifrar(envelope)
	if marca != CifraLocal.marca or not _aceita_a_local():
		frappe.throw(
			_("Este certificado foi guardado em outro ambiente e não abre aqui. Envie o certificado de novo.")
		)
	return CifraLocal("cifra").decifrar(envelope)


def no_cofre():
	"""O segredo novo vai para o OCI Vault? Um campo só preenchido já conta: o CifraVault diz qual falta."""
	config = frappe.get_cached_doc(adaptadores.CONFIG)
	return not _aceita_a_local() or bool(config.vault_chave_ocid or config.vault_endpoint_cripto)


def _aceita_a_local():
	"""O registro (hooks.py) dá a cifra local a este ambiente? Só no Simulado; ambiente sem registro também recusa."""
	return adaptadores.classe("cifra") is CifraLocal


class CifraLocal(adaptadores.Simulador):
	nome = "Cofre das chaves (OCI Vault)"
	marca = "local"

	def cifrar(self, secret: bytes) -> str:
		key = Fernet.generate_key()
		return json.dumps(
			{
				"cifra": self.marca,
				"chave": encrypt(key.decode()),
				"dados": Fernet(key).encrypt(secret).decode(),
			}
		)

	def decifrar(self, envelope: str) -> bytes:
		envelope = json.loads(envelope)
		return Fernet(decrypt(envelope["chave"]).encode()).decrypt(envelope["dados"].encode())

	def testar(self):
		return CifraVault().testar() if no_cofre() else super().testar()


class CifraVault(adaptadores.Real):
	"""Chave de dados AES-256 gerada pelo OCI Vault (GenerateDataEncryptionKey) e aberta por ele (Decrypt).

	A credencial da OCI é a do usuário do sistema que roda o app (~/.oci/config ou OCI_CONFIG_FILE), nunca
	o banco: quem tem o backup não abre a chave de dados sem o Vault.
	"""

	marca = "vault"

	def __init__(self, integracao="cifra", cliente=None):
		super().__init__(integracao)
		config = frappe.get_cached_doc(adaptadores.CONFIG)
		self.chave_ocid, self.endpoint = config.vault_chave_ocid, config.vault_endpoint_cripto
		self._cliente = cliente  # o teste passa um KmsCryptoClient falso; o app cria o de verdade

	@property
	def cliente(self):
		if not self._cliente:
			campos = ((_("a chave mestra"), self.chave_ocid), (_("o endereço do cofre"), self.endpoint))
			if faltam := [nome for nome, valor in campos if not valor]:
				frappe.throw(_("O cofre das chaves não está pronto: falta {0}, na Configuração do Emissor.").format(" e ".join(faltam)))
			import oci  # importação pesada: só quem fala com o Vault paga

			self._cliente = oci.key_management.KmsCryptoClient(
				oci.config.from_file(), service_endpoint=self.endpoint
			)
		return self._cliente

	def cifrar(self, secret: bytes) -> str:
		from oci.key_management.models import GenerateKeyDetails, KeyShape

		generated_key = self.cliente.generate_data_encryption_key(
			GenerateKeyDetails(
				key_id=self.chave_ocid,
				include_plaintext_key=True,
				key_shape=KeyShape(algorithm=KeyShape.ALGORITHM_AES, length=32),
			)
		).data
		nonce = os.urandom(12)
		cifrado = AESGCM(base64.b64decode(generated_key.plaintext)).encrypt(nonce, secret, None)
		return json.dumps(
			{
				"cifra": self.marca,
				"chave_ocid": self.chave_ocid,
				"chave": generated_key.ciphertext,
				"nonce": base64.b64encode(nonce).decode(),
				"dados": base64.b64encode(cifrado).decode(),
			}
		)

	def decifrar(self, envelope: str) -> bytes:
		from oci.key_management.models import DecryptDataDetails

		envelope = json.loads(envelope)
		plaintext_key = self.cliente.decrypt(
			DecryptDataDetails(key_id=envelope["chave_ocid"], ciphertext=envelope["chave"])
		).data.plaintext
		return AESGCM(base64.b64decode(plaintext_key)).decrypt(
			base64.b64decode(envelope["nonce"]), base64.b64decode(envelope["dados"]), None
		)

	def testar(self):
		if self.decifrar(self.cifrar(b"teste")) != b"teste":
			frappe.throw(_("O OCI Vault respondeu, mas a chave de dados não abriu o que cifrou."))
		return _("Conectou no OCI Vault: gerou uma chave de dados e abriu com ela.")
