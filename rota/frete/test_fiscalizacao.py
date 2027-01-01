"""O DACTE com o Motorista, na fiscalização: quem abre, quando pode, o registro da abertura e o que continua sem valor.

O João tem dois caminhões (`self.eu`) e o José do Volante dirige o segundo; a Lima é a Empresa que contratou.
"""

import base64
import io
import json

import frappe
import pdfplumber
from frappe.utils import add_months, add_to_date, get_datetime, now_datetime
from PIL import Image

from rota.frete import fiscalizacao
from rota.frete.test_entrar_no_frete import DO_FRETE
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_viagem import ENTREGA, relogios


class TestDacteNaFiscalizacao(ComMotorista):
	def carregado(self):
		"""O Motorista no pátio, com a carga e ainda sem os documentos."""
		ator, v = self.do_segundo()
		self.assumir(v, ator)
		return ator, self.enviar(self.enviar(self.ver(v["frete"], ator), ator=ator), tipo="Saída", ator=ator)

	def autorizado(self):
		ator, v = self.carregado()
		self.autorizar(v)
		return ator, self.ver(v["frete"], ator)

	def abrir_o_dacte(self, v, ator):
		return self.como(ator, fiscalizacao.dacte, v["name"])

	def registrar_a_abertura(self, v, ator, atras=0, id_local="abertura-1"):
		return self.como(ator, fiscalizacao.abriu, v["name"], id_local, relogios(atras))

	def aberturas(self, v, ator):
		return self.ver(v["frete"], ator)["aberturas"]

	def test_so_com_os_documentos_autorizados_e_ate_a_entrega_quem_dirige_recebe_o_dacte(self):
		ator, v = self.carregado()
		self.assertNotIn("dacte", v["nota"])
		self.recusa(ator, fiscalizacao.dacte, v["name"], texto="ainda não")
		self.autorizar(v)
		v = self.ver(v["frete"], ator)
		dele = self.abrir_o_dacte(v, ator)
		self.assertEqual(dele["dacte"], v["nota"]["dacte"])
		(pagina,) = dele["paginas"]
		imagem = Image.open(io.BytesIO(base64.b64decode(pagina)))
		self.assertEqual((imagem.format, round(imagem.height / imagem.width, 2)), ("PNG", 1.41))  # A4 inteira
		self.assertGreater(imagem.width, 1600)  # 200 pontos por polegada: o QR Code se lê na tela

		v = self.seguir(v, ator)
		self.assertTrue(v["nota"]["dacte"])
		v = self.canhoto(self.enviar(v, 1, posicao=ENTREGA, ator=ator), ator=ator)
		v = self.enviar(v, 1, "Saída", posicao=ENTREGA, ator=ator)
		self.assertEqual(v["situacao"], "Entregue")
		self.assertNotIn("dacte", v["nota"])
		self.recusa(ator, fiscalizacao.dacte, v["name"], texto="terminou")

	def test_ninguem_mais_recebe_o_arquivo_por_este_caminho(self):
		ator, v = self.autorizado()
		for outro in (self.empresa, self.eu, self.logado()):
			self.recusa(outro, fiscalizacao.dacte, v["name"], erro=frappe.PermissionError)
			self.recusa(outro, fiscalizacao.abriu, v["name"], "x", relogios(), erro=frappe.PermissionError)
		frappe.db.set_value("Motorista", {"pessoa": frappe.db.get_value("Pessoa", {"usuario": ator.usuario})}, "situacao", "Sem convite")
		self.recusa(ator, fiscalizacao.dacte, v["name"], erro=frappe.PermissionError)

	def test_no_cancelamento_o_arquivo_para_de_sair(self):
		ator, v = self.autorizado()
		frappe.db.set_value("Viagem", v["name"], "situacao", "Cancelada")
		self.recusa(ator, fiscalizacao.dacte, v["name"], texto="terminou")

	def test_a_abertura_fica_com_quem_e_a_hora_uma_vez_so_e_so_o_dono_le(self):
		ator, v = self.autorizado()
		self.assertEqual(self.aberturas(v, self.eu), [])
		frappe.db.set_value("Parada da Viagem", {"parent": v["name"], "tipo": "Coleta"}, "saiu_em", add_to_date(now_datetime(), hours=-5))
		self.limpar_emails()
		for _vez in range(2):  # a fila do aparelho repete quando a resposta não chega
			self.registrar_a_abertura(v, ator, atras=60)
		self.registrar_a_abertura(v, ator, id_local="abertura-2")
		agora, sem_sinal = self.aberturas(v, self.eu)
		self.assertEqual([(a["nome"], a["offline"]) for a in (agora, sem_sinal)], [("JOSE DO VOLANTE", 0), ("JOSE DO VOLANTE", 1)])
		self.assertAlmostEqual((now_datetime() - get_datetime(sem_sinal["hora"])).total_seconds(), 3600, delta=60)
		self.assertIsNone(self.aberturas(v, self.empresa))  # a Empresa que contratou não vê
		self.assertIsNone(self.aberturas(v, ator))
		self.assertEqual(frappe.get_all("E-mail Simulado", DO_FRETE), [])  # sem aviso
		for outro in (self.empresa, self.eu, ator):
			self.recusa(outro, frappe.client.get_list, "Abertura do DACTE", erro=frappe.PermissionError)

	def test_a_abertura_sem_sinal_sobe_mesmo_depois_da_entrega_e_some_em_6_meses(self):
		ator, v = self.autorizado()
		frappe.db.set_value("Viagem", v["name"], "situacao", "Entregue")
		frappe.db.set_value("Motorista", {"pessoa": frappe.db.get_value("Pessoa", {"usuario": ator.usuario})}, "situacao", "Sem convite")
		self.registrar_a_abertura(v, ator)  # e mesmo fora da frota
		self.assertEqual(len(self.aberturas(v, self.eu)), 1)
		for quando, ficam in ((add_to_date(add_months(now_datetime(), 6), days=-1), 1), (add_to_date(add_months(now_datetime(), 6), days=1), 0)):
			with self.freeze_time(quando):
				fiscalizacao.apagar()
				self.assertEqual(frappe.db.count("Abertura do DACTE"), ficam)

	def test_so_o_arquivo_mostra_o_valor(self):
		ator, v = self.autorizado()
		nota = frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		(cte,) = nota.autorizados("CT-e")
		from rota.emissor import dacte as dacte_do_emissor

		with pdfplumber.open(io.BytesIO(dacte_do_emissor.pdf(nota, cte))) as pdf:
			self.assertIn("4.400,00", pdf.pages[0].extract_text())
		self.registrar_a_abertura(v, ator)
		resto = json.dumps([
			self.ver(v["frete"], ator), {k: x for k, x in self.abrir_o_dacte(v, ator).items() if k != "paginas"},
			frappe.get_all("E-mail Simulado", {"destino": ator.email}, ["assunto", "texto"]),
		], default=str, ensure_ascii=False)  # fmt: skip
		for segredo in ("4400", "4.400", nota.name, cte.chave):
			self.nao_vaza(segredo, resto)
