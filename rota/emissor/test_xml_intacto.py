"""O XML fiscal guardado não muda quando a Nota é salva de novo, e a guarda legal recusa o que não é do documento.

O save do Frappe limpa o HTML dos campos de texto (Document._sanitize_content) e apagava as tags do XML. Tudo aqui
compara byte a byte com o que foi assinado e com o que o autorizador devolveu, no Simulado.
"""

import base64
import gzip
import io
import json
import zipfile

import frappe
from frappe.desk.form.save import savedocs

from rota.emissor import emissao, guarda, notas, subcontratacao, test_eventos, test_seguro
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_nfse import DESISTIU, na_cidade
from rota.emissor.test_subcontratacao import subcontratada
from rota.nucleo import adaptadores

XML = {"Documento da Nota": ("xml", "protocolo_xml"), "Evento da Nota": ("xml", "retorno"), "MDF-e da Transportadora": ("xml",)}


class ComXML(Emissao):
	pedir = test_eventos.TestEventos.pedir
	completar = test_seguro.TestSeguro.completar

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.delete, "Alerta", {"alvo": ["like", "Guarda legal%"]})

	def no_banco(self, nota):
		"""{(tabela, linha, campo): texto} de todo XML da Nota, direto do banco."""
		achados = {}
		for tabela, campos in XML.items():
			for linha in frappe.get_all(tabela, {"parent": nota}, ["name", *campos]):
				achados.update({(tabela, linha.name, c): linha[c] for c in campos if linha[c]})
		self.assertTrue(achados)
		for texto in achados.values():
			self.assertIn("<", texto)  # começou inteiro
		return achados

	def so_cte(self, **mudancas):
		nota = self.emitir_e_processar(self.nova_nota(averbacao=None, **mudancas))
		self.assertEqual(nota.situacao, "Só CT-e autorizado", nota.motivo_situacao)
		return nota.name

	def salvar_no_desk(self, nota, **mudancas):
		"""O botão Salvar do Desk: o formulário inteiro volta em JSON."""
		doc = json.loads(frappe.get_doc("Nota", nota).as_json())
		savedocs(json.dumps({**doc, **mudancas, "__unsaved": 1}), "Save")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def guardado(self, nome):
		conteudo = frappe.db.get_value("Arquivo Guardado Simulado", {"nome": ["like", f"%/{nome}.xml.gz"]}, "conteudo")
		return conteudo and gzip.decompress(base64.b64decode(conteudo)).decode()


class TestSalvarNaoMudaOXML(ComXML):
	def test_completar_a_averbacao_com_o_cte_ja_autorizado(self):
		nota = self.so_cte()
		antes = self.no_banco(nota)
		self.completar(nota, "AVERB789")
		depois = self.no_banco(nota)
		self.assertEqual({k: depois[k] for k in antes}, antes)

	def test_guardar_o_ciot_depois_da_nfse_autorizada(self):
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade(ciot="", ciot_documento=""))).name
		antes = self.no_banco(nota)
		self.como(self.eu, emissao.salvar, nota=nota, ciot="123456789012", ciot_documento="33444555000181")
		self.assertEqual(self.no_banco(nota), antes)

	def test_desk_nota_autorizada(self):
		nota = self.so_cte()
		antes = self.no_banco(nota)
		self.salvar_no_desk(nota, averbacao="AVERB789")
		self.assertEqual(frappe.db.get_value("Nota", nota, "averbacao"), "AVERB789")  # salvou mesmo
		self.assertEqual(self.no_banco(nota), antes)

	def test_desk_nota_com_evento(self):
		nota = self.so_cte()
		self.pedir(nota, "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2")
		antes = self.no_banco(nota)
		self.assertIn("Evento da Nota", {tabela for tabela, _linha, _campo in antes})
		self.salvar_no_desk(nota, averbacao="AVERB789")
		self.assertEqual(self.no_banco(nota), antes)

	def test_desk_nota_de_subcontratacao_com_o_mdfe_da_transportadora(self):
		frappe.db.set_single_value(adaptadores.CONFIG, "busca_mdfe_ativa", 1)
		self.addCleanup(frappe.db.set_single_value, adaptadores.CONFIG, "busca_mdfe_ativa", 0)
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(self.nova_nota(**subcontratada(mdfe_transportadora="Sim"))).name
		self.pela_fila(self.eu, subcontratacao.buscar_mdfe, nota)
		antes = self.no_banco(nota)
		self.assertIn("MDF-e da Transportadora", {tabela for tabela, _linha, _campo in antes})
		self.salvar_no_desk(nota)
		self.assertEqual(self.no_banco(nota), antes)

	def test_o_que_a_simulacao_do_autorizador_recebeu(self):
		chave = self.documento(frappe.get_doc("Nota", self.so_cte()), "CT-e").chave
		antes = frappe.db.get_value("Envio Simulado", chave, "protocolo_xml")
		self.assertIn("<", antes)
		savedocs(json.dumps({**json.loads(frappe.get_doc("Envio Simulado", chave).as_json()), "__unsaved": 1}), "Save")
		self.assertEqual(frappe.db.get_value("Envio Simulado", chave, "protocolo_xml"), antes)

	def test_guarda_download_e_zip_iguais_ao_que_o_autorizador_devolveu(self):
		nota = self.so_cte()
		cte = self.documento(frappe.get_doc("Nota", nota), "CT-e")
		assinado, devolvido = cte.xml, frappe.db.get_value("Envio Simulado", cte.chave, "protocolo_xml")
		self.pedir(nota, "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2")
		evento = frappe.get_doc("Nota", nota).eventos[0]
		pedido, retorno = evento.xml, evento.retorno
		self.salvar_no_desk(nota, averbacao="AVERB789")

		guarda.guardar_pendentes()
		guardado = self.guardado(cte.chave)
		self.assertTrue(guardado.endswith(f"{assinado}{devolvido}</cteProc>"), "o assinado e o protocolo, sem mudar nada")
		do_evento = self.guardado(f"{evento.chave}-{evento.tipo_evento}-{evento.sequencia}")
		self.assertTrue(do_evento.endswith(f"{pedido}{retorno}</procEventoCTe>"))

		self.como(self.eu, emissao.baixar, nota, "CT-e", "xml")
		self.assertEqual(frappe.safe_decode(frappe.local.response.filecontent), guardado)
		pacote = zipfile.ZipFile(io.BytesIO(notas.compactar([nota], lambda _quando: True)[0]))
		self.assertEqual({pacote.read(n).decode() for n in pacote.namelist()}, {guardado, do_evento})


class TestGuardaRecusaXMLEstragado(ComXML):
	def recusa(self, tabela, linha, nome):
		"""A rodada não guarda a linha, registra o erro uma vez e abre um Alerta."""
		frappe.db.commit()  # nosemgrep
		guarda.guardar_pendentes()
		guarda.guardar_pendentes()
		self.assertFalse(frappe.db.get_value(tabela, linha, "guardado_em"))
		self.assertFalse(self.guardado(nome))
		alvo = guarda.alvo(tabela, linha)
		self.assertEqual(frappe.db.count("Error Log", {"method": alvo}), 1)
		self.assertTrue(frappe.db.exists("Alerta", {"alvo": alvo, "resolvido_em": ["is", "not set"]}))

	def volta(self, tabela, linha, **certo):
		"""Com o XML certo de volta, guarda e fecha o Alerta."""
		frappe.db.set_value(tabela, linha, certo)
		guarda.guardar_pendentes()
		self.assertTrue(frappe.db.get_value(tabela, linha, "guardado_em"))
		self.assertFalse(frappe.db.exists("Alerta", {"alvo": guarda.alvo(tabela, linha), "resolvido_em": ["is", "not set"]}))

	def test_cte_sem_as_tags(self):
		cte = self.documento(frappe.get_doc("Nota", self.so_cte()), "CT-e")
		frappe.db.set_value("Documento da Nota", cte.name, "xml", frappe.utils.strip_html(cte.xml))
		self.recusa("Documento da Nota", cte.name, cte.chave)
		self.volta("Documento da Nota", cte.name, xml=cte.xml)

	def test_cte_inteiro_mas_de_outra_nota(self):
		cte, outro = (self.documento(frappe.get_doc("Nota", self.so_cte()), "CT-e") for _ in range(2))
		frappe.db.set_value("Documento da Nota", cte.name, {"xml": outro.xml, "protocolo_xml": outro.protocolo_xml})
		self.recusa("Documento da Nota", cte.name, cte.chave)

	def test_nfse_sem_as_tags_ou_de_outra_nota(self):
		nfse, outra = (self.documento(self.emitir_e_processar(self.nova_nota(**na_cidade())), "NFS-e") for _ in range(2))
		for estragado in (frappe.utils.strip_html(nfse.protocolo_xml), outra.protocolo_xml):
			frappe.db.delete("Error Log", {"method": guarda.alvo("Documento da Nota", nfse.name)})
			frappe.db.set_value("Documento da Nota", nfse.name, "protocolo_xml", estragado)
			self.recusa("Documento da Nota", nfse.name, nfse.chave)
		self.volta("Documento da Nota", nfse.name, protocolo_xml=nfse.protocolo_xml)

	def test_evento_do_cte_sem_as_tags_ou_de_outro_documento(self):
		eventos = []
		for _ in range(2):
			nota = self.so_cte()
			self.pedir(nota, "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2")
			eventos.append(frappe.get_doc("Nota", nota).eventos[0])
		este, outro = eventos
		for estragado in ({"xml": frappe.utils.strip_html(este.xml)}, {"xml": outro.xml, "retorno": outro.retorno}):
			frappe.db.delete("Error Log", {"method": guarda.alvo("Evento da Nota", este.name)})
			frappe.db.set_value("Evento da Nota", este.name, estragado)
			self.recusa("Evento da Nota", este.name, f"{este.chave}-{este.tipo_evento}-{este.sequencia}")
		self.volta("Evento da Nota", este.name, xml=este.xml, retorno=este.retorno)

	def test_evento_da_nfse_sem_as_tags(self):
		nota = self.emitir_e_processar(self.nova_nota(**na_cidade())).name
		self.pedir(nota, "Cancelar", **DESISTIU)
		evento = frappe.get_doc("Nota", nota).eventos[0]
		frappe.db.set_value("Evento da Nota", evento.name, "retorno", frappe.utils.strip_html(evento.retorno))
		self.recusa("Evento da Nota", evento.name, f"{evento.chave}-{evento.tipo_evento}-{evento.sequencia}")
		self.volta("Evento da Nota", evento.name, retorno=evento.retorno)
