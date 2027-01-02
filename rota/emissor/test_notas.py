"""Tela Notas e guarda legal do XML (#67), no Simulado: MariaDB de verdade, XML nos XSD oficiais, assinatura de
verdade com o A1 fictício, os simuladores dos autorizadores e o do Object Storage (o mesmo falso do Simulado).
"""

import base64
import gzip
import hashlib
import io
import zipfile
from datetime import date

import frappe
from frappe.utils import add_months, add_to_date, getdate

from rota.emissor import emissao, guarda, notas, test_eventos
from rota.emissor.test_emissao import Emissao, nota_completa
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores, auditoria

VAZIA = {
	"notas": [], "quantas": 0, "autorizadas": 0, "valor_autorizado": 0, "achadas": 0,
	"por_situacao": dict.fromkeys(notas.SITUACOES, 0),
}  # fmt: skip


class TestNotas(Emissao):
	autorizada = test_eventos.TestEventos.autorizada  # importar a classe rodaria os testes dela aqui também
	pedir = test_eventos.TestEventos.pedir

	def guardado(self, chave_ou_nome):
		nome = frappe.db.get_value(
			"Arquivo Guardado Simulado", {"nome": ["like", f"%/{chave_ou_nome}.xml.gz"]}, "name"
		)
		return nome and gzip.decompress(
			base64.b64decode(frappe.db.get_value("Arquivo Guardado Simulado", nome, "conteudo"))
		)

	def baixar(self, ator, funcao, *args):
		self.como(ator, funcao, *args)
		return frappe.local.response.filename, frappe.local.response.filecontent

	def test_xml_autorizado_vai_para_a_guarda_com_o_protocolo_sha256_e_prazo(self):
		nota = self.autorizada()

		guarda.guardar_pendentes()

		doc = frappe.get_doc("Nota", nota)
		for tipo in ("CT-e", "MDF-e"):
			documento = self.documento(doc, tipo)
			guardado = self.guardado(documento.chave)
			# O mesmo cteProc/mdfeProc que o tomador baixa (Ajuste SINIEF 09/07, cl. 8ª § 9º), no XSD do proc.
			self.assertEqual(guardado, self.baixar(self.eu, emissao.baixar, nota, tipo, "xml")[1].encode())
			validar_xml(guardado, emissao.TIPOS[tipo]["proc"])
			self.assertEqual(documento.sha256, hashlib.sha256(guardado).hexdigest())
			self.assertEqual(getdate(documento.guardado_em), getdate())  # no dia
			self.assertEqual(
				getdate(documento.guardar_ate), date(getdate(documento.emissao).year + 6, 12, 31)
			)
		self.assertEqual(guarda.prazo(doc), date(getdate().year + 6, 12, 31))

	def test_evento_fiscal_e_xml_do_mesmo_dia_vencem_juntos(self):
		frappe.local.request_ip = "203.0.113.9"
		try:
			nota = self.autorizada()
		finally:
			frappe.local.request_ip = None

		guarda.guardar_pendentes()

		evento = frappe.db.get_value(
			"Evento de Auditoria",
			{"acao": "Nota enviada para emissão", "referencia_tipo": "Nota", "referencia_nome": nota},
		)
		dados = frappe.db.get_value("Evento de Auditoria", evento, "dados")
		documento = self.documento(frappe.get_doc("Nota", nota), "CT-e")
		self.assertEqual(
			getdate(frappe.db.get_value("Dados do Evento", dados, "apagar_em")), getdate(documento.guardar_ate)
		)
		# O IP do evento fiscal não sai com os 6 meses do Marco Civil: fica até o prazo fiscal.
		with self.freeze_time(add_to_date(add_months(getdate(), 6), days=1)):
			auditoria.apagar_dados_vencidos()
		self.assertEqual(frappe.get_doc("Evento de Auditoria", evento).ip, "203.0.113.9")

	def test_evento_registrado_vai_para_a_guarda_como_procevento(self):
		nota = self.pedir(self.autorizada(), "Cancelar", justificativa=test_eventos.JUSTIFICATIVA)

		guarda.guardar_pendentes()

		nota = frappe.get_doc("Nota", nota.name)
		for evento in nota.eventos:
			guardado = self.guardado(f"{evento.chave}-{evento.tipo_evento}-{evento.sequencia}")
			tipo = self.documento(
				nota, "CT-e" if evento.chave == self.documento(nota, "CT-e").chave else "MDF-e"
			).tipo
			validar_xml(guardado, emissao.TIPOS[tipo]["proc_evento"])
			self.assertIn(evento.protocolo.encode(), guardado)
			self.assertEqual(
				frappe.db.get_value("Evento da Nota", evento.name, "sha256"),
				hashlib.sha256(guardado).hexdigest(),
			)

	def test_storage_fora_do_ar_nao_perde_o_xml_e_a_proxima_rodada_guarda(self):
		nota = self.autorizada()
		cte = self.documento(frappe.get_doc("Nota", nota), "CT-e")

		adaptadores.escolher_resposta("armazenamento", "Sem resposta")
		with self.assertRaisesRegex(frappe.ValidationError, "não respondeu"):
			guarda.guardar(frappe.get_doc("Nota", nota), "Documento da Nota", cte.name)
		self.assertFalse(frappe.db.get_value("Documento da Nota", cte.name, "guardado_em"))

		guarda.guardar_pendentes()
		self.assertTrue(frappe.db.get_value("Documento da Nota", cte.name, "guardado_em"))
		self.assertTrue(self.guardado(cte.chave))

	def test_trava_legal_segura_a_guarda_sem_data_ate_sair(self):
		nota = self.autorizada()

		with self.assertRaisesRegex(frappe.ValidationError, "qual é o processo"):
			self.como(self.eu, notas.trava_legal, nota, 1)
		lida = self.como(self.eu, notas.trava_legal, nota, 1, "Auto de infração SEFAZ-GO 123/2026")
		self.assertEqual((lida["trava_legal"], lida["guardar_ate"]), (1, None))
		self.assertEqual((lida["processo"], lida["guardar_ate_sem_trava"]), ("Auto de infração SEFAZ-GO 123/2026", date(getdate().year + 6, 12, 31)))
		self.assertEqual(
			frappe.get_last_doc("Evento de Auditoria", {"referencia_nome": nota, "acao": "Trava legal marcada"}).mudanca,
			'{"motivo": "Auto de infração SEFAZ-GO 123/2026"}',
		)

		lida = self.como(self.eu, notas.trava_legal, nota, 0)
		self.assertEqual(lida["guardar_ate"], date(getdate().year + 6, 12, 31))
		outro = self.tac_cnpj()
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(outro, notas.trava_legal, nota, 1, "Processo de outra pessoa")

	def test_zip_do_mes_traz_os_xml_com_protocolo_dos_documentos_e_eventos(self):
		nota = self.pedir(self.autorizada(), "Encerrar")
		mes = getdate().strftime("%Y-%m")

		nome, conteudo = self.baixar(self.eu, notas.zip_do_mes, mes)

		self.assertEqual(nome, f"notas-{mes}.zip")
		pacote = zipfile.ZipFile(io.BytesIO(conteudo))
		cte, mdfe = self.documento(nota, "CT-e"), self.documento(nota, "MDF-e")
		encerramento = nota.eventos[0]
		self.assertEqual(
			sorted(pacote.namelist()),
			sorted(
				[f"CTe-{cte.chave}.xml", f"MDFe-{mdfe.chave}.xml", f"procEvento-110112-{mdfe.chave}-1.xml"]
			),
		)
		validar_xml(pacote.read(f"CTe-{cte.chave}.xml"), emissao.TIPOS["CT-e"]["proc"])
		validar_xml(
			pacote.read(f"procEvento-110112-{mdfe.chave}-1.xml"), emissao.TIPOS["MDF-e"]["proc_evento"]
		)
		self.assertEqual(
			pacote.read(f"procEvento-110112-{mdfe.chave}-1.xml"),
			self.baixar(self.eu, notas.baixar_evento, nota.name, encerramento.name)[1].encode(),
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Nenhum documento autorizado em 01/2020"):
			self.como(self.eu, notas.zip_do_mes, "2020-01")

	def test_outro_caminhoneiro_nao_le_lista_xml_pdf_evento_nem_zip(self):
		nota = self.pedir(self.autorizada(), "Encerrar")
		outro = self.tac_cnpj()

		self.assertEqual([n["name"] for n in self.como(self.eu, notas.listar)["notas"]], [nota.name])
		self.assertEqual(self.como(outro, notas.listar), VAZIA)
		for funcao, args in (
			(emissao.baixar, (nota.name, "CT-e", "xml")),
			(emissao.baixar, (nota.name, "MDF-e", "pdf")),
			(notas.baixar_evento, (nota.name, nota.eventos[0].name)),
		):
			with self.assertRaises(frappe.DoesNotExistError):
				self.como(outro, funcao, *args)
		with self.assertRaisesRegex(frappe.ValidationError, "Nenhum documento"):
			self.como(outro, notas.zip_do_mes, getdate().strftime("%Y-%m"))

	def test_lista_do_mes_traz_valor_e_remetente_e_a_tela_da_nota_le_uma_so(self):
		nota = self.autorizada()

		[lida] = self.como(self.eu, notas.listar, 0, getdate().strftime("%Y-%m"))["notas"]

		self.assertEqual((lida["valor_frete"], lida["remetente"]), (1500, "REMETENTE FICTICIO"))
		self.assertEqual(self.como(self.eu, notas.listar, 0, "2020-01"), VAZIA)
		with self.assertRaisesRegex(frappe.ValidationError, "AAAA-MM"):
			self.como(self.eu, notas.listar, 0, "janeiro")
		self.assertEqual(self.como(self.eu, notas.da_nota, nota), lida)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(self.tac_cnpj(), notas.da_nota, nota)

		# O recusado que já tem outro no lugar não aparece, como na tela da Nota.
		refeita = frappe.get_doc("Nota", lida["name"])
		velho = refeita.documentos[0]
		refeita.append("documentos", {**{c: velho.get(c) for c in ("tipo", "emitente", "serie", "emissao")}, "situacao": "Rejeitado", "numero": 990, "chave": "9" * 44})
		refeita.documentos.insert(0, refeita.documentos.pop())
		for i, d in enumerate(refeita.documentos, 1):
			d.idx = i
		refeita.flags.ignore_validate = True
		refeita.save(ignore_permissions=True)
		[na_lista] = self.como(self.eu, notas.listar)["notas"]
		self.assertEqual([d["numero"] for d in na_lista["documentos"] if d["numero"] == 990], [])
		self.assertEqual(len(na_lista["documentos"]), len(self.como(self.eu, emissao.ler, lida["name"])["documentos"]))

		# A lista lê só parte da Nota: o campo que faltar nela chegaria vazio à tela, sem erro nenhum.
		inteira = frappe.get_doc("Nota", lida["name"])
		inteira.db_set({"evento_pedido": "Encerrar", "cte_complementado": "1" * 44})
		inteira.documentos[0].db_set("grupo", "1")
		[na_lista] = self.como(self.eu, notas.listar)["notas"]
		self.assertEqual(na_lista, notas.resumo(frappe.get_doc("Nota", lida["name"])))

	def test_mes_com_mais_de_30_notas_conta_e_busca_tudo_sem_a_nota_de_outra_pessoa(self):
		primeira = self.autorizada()
		numero = self.documento(frappe.get_doc("Nota", primeira), "CT-e").numero
		participantes = nota_completa()["participantes"]
		participantes[0]["nome"] = "AÇOUGUE SÃO JOÃO"
		self.nova_nota(participantes=participantes)
		self.nova_nota(origem_municipio="São Paulo", origem_uf="SP")
		for _i in range(30):
			self.nova_nota(produto=None)  # rascunhos
		outro = self.tac_cnpj()
		self.nova_nota(outro)
		mes = getdate().strftime("%Y-%m")

		def listar(*args):
			return self.como(self.eu, notas.listar, *args)

		pagina = listar(0, mes)
		self.assertEqual({c: v for c, v in pagina.items() if c != "notas"}, {
			"quantas": 33, "autorizadas": 1, "valor_autorizado": 1500, "achadas": 33,
			"por_situacao": {"autorizadas": 1, "rascunhos": 32, "recusadas": 0, "na_nff": 0, "encerradas": 0, "canceladas": 0},
		})  # fmt: skip
		resto = listar(30, mes)
		self.assertEqual((len(pagina["notas"]), len(resto["notas"])), (30, 3))
		self.assertEqual(len({n["name"] for n in pagina["notas"] + resto["notas"]}), 33)
		self.assertEqual(resto["notas"][-1]["name"], primeira)

		achada = listar(0, mes, " acougue sao ")
		self.assertEqual((achada["quantas"], achada["autorizadas"], achada["achadas"]), (33, 1, 1))
		self.assertEqual(achada["notas"][0]["remetente"], "AÇOUGUE SÃO JOÃO")
		self.assertEqual(listar(0, mes, "SAO PAULO")["achadas"], 1)
		self.assertEqual(listar(0, mes, "goiania")["achadas"], 32)
		self.assertIn(primeira, [n["name"] for n in listar(0, mes, str(numero))["notas"]])
		self.assertEqual(listar(0, mes, "não existe")["notas"], [])
		self.assertEqual(self.como(outro, notas.listar, 0, mes)["quantas"], 1)

	def test_filtro_por_situacao_com_a_segunda_pagina(self):
		nomes = [self.nova_nota(produto=None) for _i in range(38)]
		reais = ("Autorizada", "Encerrada", "Rejeitada", "Cancelada", "Emitindo", "Só CT-e autorizado")
		for nome, real in zip(nomes, reais):
			frappe.db.set_value("Nota", nome, "situacao", real)
		self.nova_nota(origem_municipio="São Paulo", origem_uf="SP")
		self.nova_nota(self.tac_cnpj())  # a de outra pessoa não entra em conta nenhuma
		mes = getdate().strftime("%Y-%m")

		def listar(*args, **kwargs):
			return self.como(self.eu, notas.listar, *args, **kwargs)

		pagina, resto = listar(0, mes, situacao="rascunhos"), listar(30, mes, situacao="rascunhos")
		self.assertEqual((len(pagina["notas"]), len(resto["notas"]), resto["achadas"]), (30, 3, 33))
		self.assertEqual(len({n["name"] for n in pagina["notas"] + resto["notas"]} - set(nomes[:6])), 33)
		self.assertLessEqual({n["situacao"] for n in pagina["notas"] + resto["notas"]}, {"Rascunho", "Pronta para emitir"})
		# As contas do mês não mudam com o filtro; Emitindo e Só CT-e autorizado entram só em `quantas`.
		por = {"autorizadas": 1, "rascunhos": 33, "recusadas": 1, "na_nff": 0, "encerradas": 1, "canceladas": 1}
		for lida in (pagina, listar(0, mes), listar(0, mes, "nada disso", "recusadas")):
			self.assertEqual((lida["quantas"], lida["autorizadas"], lida["por_situacao"]), (39, 2, por))
		self.assertEqual(sum(por.values()) + 2, 39)
		for chave, quantas in por.items():
			self.assertEqual(listar(0, mes, situacao=chave)["achadas"], quantas, chave)
		self.assertEqual([n["name"] for n in listar(0, mes, situacao="encerradas")["notas"]], [nomes[1]])
		self.assertEqual((listar(0, mes, "sao paulo", "rascunhos")["achadas"], listar(0, mes, "sao paulo", "recusadas")["achadas"]), (1, 0))
		with self.assertRaisesRegex(frappe.ValidationError, "Situação desconhecida"):
			listar(0, mes, situacao="Autorizada")

	def test_recentes_traz_o_que_se_repete_so_das_minhas(self):
		nota = self.nova_nota(distancia_km=430)
		cancelada = self.nova_nota(origem_municipio="São Paulo", origem_uf="SP")
		frappe.db.set_value("Nota", cancelada, "situacao", "Cancelada")
		doc = frappe.get_doc("Nota", nota)
		frappe.db.set_value("Veiculo", doc.veiculo, "eixos", 3)
		frappe.db.commit()  # nosemgrep
		outro = self.tac_cnpj()
		self.nova_nota(outro)

		[lida] = self.como(self.eu, notas.recentes)

		self.assertEqual((lida["name"], lida["valor_frete"], lida["distancia_km"]), (nota, doc.valor_frete, 430))
		self.assertEqual((lida["entregas"], lida["eixos"]), (0, 3))
		self.assertEqual([p["documento"] for p in lida["participantes"]], [p.documento for p in doc.participantes])
		self.assertEqual(len(self.como(outro, notas.recentes)), 1)
		self.assertEqual(self.como(self.tac_cnpj(), notas.recentes), [])

	def test_lista_mostra_documentos_eventos_e_prazo_sem_o_xml(self):
		nota = self.pedir(self.autorizada(), "Encerrar")

		[lida] = self.como(self.eu, notas.listar)["notas"]

		self.assertEqual(lida["situacao"], "Encerrada")
		self.assertEqual(
			[(d["tipo"], d["situacao"]) for d in lida["documentos"]],
			[("CT-e", "Autorizado"), ("MDF-e", "Encerrado")],
		)
		self.assertEqual([e["descricao"] for e in lida["eventos"]], ["Encerrar"])
		self.assertNotIn("<", frappe.as_json(lida))  # nada de XML na lista
		self.assertEqual(lida["guardar_ate"], date(getdate().year + 6, 12, 31))
		self.assertEqual(nota.name, lida["name"])
