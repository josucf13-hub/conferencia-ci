"""Foto, print e PDF que a pessoa anexa ao chamado. O tipo sai do conteúdo, nunca do nome: XML, certificado, compactado,
HTML, SVG e programa não abrem como foto nem como PDF, e são recusados."""

import base64
import binascii
import io

import frappe
import pypdf
from frappe import _
from PIL import Image, ImageOps

MAXIMO = 3
# Somados. Em base64 dão uns 14 MB na Email Queue, abaixo dos 16 MB do max_allowed_packet padrão do MariaDB.
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 50_000_000  # a foto pequena no arquivo e enorme aberta derrubaria o servidor


def conferir(arquivos):
	"""Os arquivos em base64 como [(nome, conteúdo)] prontos para o e-mail. O nome é do app: o da pessoa pode trazer CPF ou a
	chave da nota (o PDF da DANFE costuma se chamar assim)."""
	if len(arquivos) > MAXIMO:
		frappe.throw(_("Mande até {0} arquivos.").format(MAXIMO))
	_caber(sum(len(a) for a in arquivos) * 3 // 4 - 2 * len(arquivos))  # antes de decodificar
	prontos = []
	for numero, arquivo in enumerate(arquivos, 1):
		try:
			conteudo = base64.b64decode(arquivo, validate=True)
		except binascii.Error, ValueError:
			conteudo = b""
		if conteudo.startswith(b"%PDF-"):
			_abrir_pdf(conteudo)
			prontos.append((f"arquivo-{numero}.pdf", conteudo))
		else:
			prontos.append((f"foto-{numero}.jpg", _so_a_imagem(conteudo)))
	_caber(sum(len(conteudo) for _nome, conteudo in prontos))
	return prontos


def _caber(tamanho):
	if tamanho > MAX_BYTES:
		frappe.throw(_("Os arquivos passam de 10 MB juntos. Tire um deles."))


def _so_a_imagem(conteudo):
	"""A foto regravada só com os pontos da imagem, em pé: o lugar, a data e o aparelho ficam de fora."""
	try:
		with Image.open(io.BytesIO(conteudo), formats=("JPEG", "PNG", "WEBP")) as foto:
			if foto.width * foto.height > MAX_PIXELS:
				raise ValueError("foto grande demais")
			em_pe = ImageOps.exif_transpose(foto).convert("RGBA")
	except Exception:  # o Pillow lança de tudo com arquivo estragado, e nenhum caso é erro nosso
		frappe.throw(_("Mande só foto, print ou PDF. Um dos arquivos não é nenhum dos três, ou está com defeito."))
	limpa = Image.new("RGB", em_pe.size, "white")  # o print transparente não fica preto
	limpa.paste(em_pe, mask=em_pe.getchannel("A"))
	saida = io.BytesIO()
	limpa.save(saida, "JPEG", quality=88)
	return saida.getvalue()


def _abrir_pdf(conteudo):
	try:
		pdf = pypdf.PdfReader(io.BytesIO(conteudo))
		paginas, dentro = len(pdf.pages), list(pdf.attachments)
	except Exception:
		paginas, dentro = 0, []
	if not paginas:
		frappe.throw(_("Não conseguimos abrir o PDF. Se ele tem senha, mande um print."))
	if dentro:
		frappe.throw(_("Este PDF tem outro arquivo dentro. Mande um print."))
