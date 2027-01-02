"""Eventos da Nota depois de emitida (#60), no Simulado: MariaDB de verdade, evento nos XSD oficiais,
assinatura de verdade com o A1 fictício e os simuladores dos autorizadores (o mesmo falso do Simulado).
"""

import base64
import hashlib
from datetime import datetime
from unittest.mock import MagicMock, patch

import frappe
from cryptography import x509
from frappe.utils import add_days, add_to_date, getdate, now_datetime
from frappe.utils.background_jobs import create_job_id, get_redis_conn
from lxml import etree
from rq.job import Job, JobStatus

from rota.emissor import acoes, autorizadores, dfe, emissao, envio, eventos, notas, rejeicoes
from rota.emissor.test_dfe import verificar
from rota.emissor.test_emissao import Emissao, endereco, nota_completa
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores, aparelho, certificado
from rota.nucleo.test_aparelho import Navegador

JUSTIFICATIVA = "Frete desfeito pelo contratante antes da viagem"


class TestEventos(Emissao):
	def autorizada(self):
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.enfileirar.reset_mock()
		return nota.name

	def pedir(self, nota, acao, navegador=None, **dados):
		"""A ação como o app faz: assinada pelo aparelho, e depois o que o worker roda."""

		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return eventos.pedir_assinado(nota, acao, dados, (navegador or self.eu.navegador).assinar(desafio, acao, nota))

		lida = self.como(self.eu, assinado)
		self.assertEqual(lida["situacao"], "Emitindo")
		chamada = self.enfileirar.call_args
		self.assertEqual(chamada.args, (eventos.processar_evento,))
		self.assertEqual((chamada.kwargs["queue"], chamada.kwargs["job_id"]), ("short", f"nota-{nota}"))
		job = {k: v for k, v in chamada.kwargs.items() if k not in ("queue", "job_id", "deduplicate", "enqueue_after_commit")}
		self.como(self.eu, eventos.processar_evento, **job)
		return frappe.get_doc("Nota", nota)

	def a1(self):
		pem = frappe.db.get_value("Certificado", self.emitente().certificado, "certificado_pem")
		return x509.load_pem_x509_certificate(pem.encode())

	def conferir_xml(self, evento, envelope, detalhe):
		"""O evento guardado segue os XSD oficiais e a assinatura confere com o A1 do emitente."""
		validar_xml(evento.xml, envelope)
		raiz = etree.fromstring(evento.xml.encode())
		validar_xml(etree.tostring(raiz.find(".//{*}detEvento")[0]), detalhe)
		verificar(evento.xml.encode(), self.a1())
		return raiz

	def test_cancelar_cancela_o_mdfe_e_o_cte_no_autorizador_de_cada_um(self):
		nota = self.pedir(self.autorizada(), "Cancelar", justificativa=JUSTIFICATIVA)

		self.assertEqual(nota.situacao, "Cancelada", nota.motivo_situacao)
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["motivo_do_cancelamento"], JUSTIFICATIVA)
		cte, mdfe = self.documento(nota, "CT-e"), self.documento(nota, "MDF-e")
		self.assertEqual((cte.situacao, mdfe.situacao), ("Cancelado", "Cancelado"))
		self.assertEqual([(e.chave, e.tipo_evento, e.cstat) for e in nota.eventos], [
			(mdfe.chave, "110111", "135"), (cte.chave, "110111", "135"),
		])  # fmt: skip
		for evento, documento in zip(nota.eventos, (mdfe, cte)):
			self.assertTrue(evento.protocolo)
			self.assertIn(f"ID110111{documento.chave}001", frappe.db.get_value("Envio Simulado", documento.chave, "eventos"))
		raiz = self.conferir_xml(nota.eventos[1], "cte-nt2026005-sn-1.01/eventoCTe_v4.00.xsd", "cte-nt2026005-sn-1.01/evCancCTe_v4.00.xsd")
		self.assertEqual(raiz.findtext(".//{*}nProt"), cte.protocolo)
		self.assertEqual(raiz.findtext(".//{*}xJust"), JUSTIFICATIVA)
		self.assertEqual(raiz[0].get("Id"), f"ID110111{cte.chave}001")
		self.conferir_xml(nota.eventos[0], "mdfe-300b-nt2025001-1.04/eventoMDFe_v3.00.xsd", "mdfe-300b-nt2025001-1.04/evCancMDFe_v3.00.xsd")
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["eventos"][0].get("xml"), None)

	def test_descarreguei_encerra_o_mdfe_no_destino_e_a_nota_fica_encerrada(self):
		nota = self.autorizada()
		self.assertEqual([n.name for n in self.como(self.eu, eventos.mdfe_abertos)], [nota])

		enfileirar = envio.enfileirar

		def na_fila(*args, **opcoes):  # enquanto a SEFAZ responde, a tela diz o que foi pedido
			[lida] = self.como(self.eu, notas.listar)["notas"]  # a lista do Início e de Notas
			self.assertEqual((lida["situacao"], lida["evento_pedido"]), ("Emitindo", "Encerrar"))
			return enfileirar(*args, **opcoes)

		with patch.object(envio, "enfileirar", na_fila):
			nota = self.pedir(nota, "Encerrar")

		self.assertEqual(nota.situacao, "Encerrada", nota.motivo_situacao)
		self.assertIn("135", nota.motivo_situacao)
		self.assertEqual((self.documento(nota, "CT-e").situacao, self.documento(nota, "MDF-e").situacao), ("Autorizado", "Encerrado"))
		raiz = self.conferir_xml(nota.eventos[0], "mdfe-300b-nt2025001-1.04/eventoMDFe_v3.00.xsd", "mdfe-300b-nt2025001-1.04/evEncMDFe_v3.00.xsd")
		self.assertEqual((raiz.findtext(".//{*}cUF"), raiz.findtext(".//{*}cMun")), ("31", "3170206"))  # Uberlândia (MG)
		self.assertEqual(raiz.findtext(".//{*}dtEnc"), str(datetime.now(emissao.BRASILIA).date()))  # a data de Brasília
		self.assertEqual(self.como(self.eu, eventos.mdfe_abertos), [])
		self.assertEqual(emissao.mdfe_abertos(self.emitente().name), 0)  # o hook do #82
		with self.assertRaisesRegex(frappe.ValidationError, "não tem MDF-e aberto"):
			self.pedir(nota.name, "Encerrar")

	def test_viagem_iniciada_nao_cancela_encerra(self):
		nota = self.autorizada()  # dentro das 168 horas do CT-e e das 24 do MDF-e

		with self.assertRaisesRegex(frappe.ValidationError, "Ajuste SINIEF 09/07.*Ajuste SINIEF 21/10.*onde o caminhão parou"):
			self.como(self.eu, eventos.cancelar, nota, JUSTIFICATIVA, viagem_iniciada="1")
		self.enfileirar.assert_not_called()
		mdfe = self.documento(frappe.get_doc("Nota", nota), "MDF-e")
		self.assertEqual(frappe.db.get_value("Envio Simulado", mdfe.chave, "eventos"), None)  # nada foi à SEFAZ

		nota = self.pedir(nota, "Encerrar", local={"uf": "MG", "cod_mun": "3170107"})  # parou em Uberaba
		self.assertEqual(nota.situacao, "Encerrada", nota.motivo_situacao)
		self.assertEqual((self.documento(nota, "CT-e").situacao, self.documento(nota, "MDF-e").situacao), ("Autorizado", "Encerrado"))

	def test_quebrou_em_uberaba_a_caminho_de_campinas_o_mdfe_encerra_em_uberaba(self):
		remetente, _ = nota_completa()["participantes"]
		campinas = {
			"destino_cod_mun": "3509502", "destino_municipio": "Campinas", "destino_uf": "SP", "cep_descarga": "13010-000",
			"percurso": "MG", "participantes": [remetente, {
				"papel": "Destinatário", "documento": "44555666000181", "ie": "110042490114", "nome": "DESTINATARIO FICTICIO",
				**endereco("3509502", "Campinas", "SP", "13010000"),
			}],
		}  # fmt: skip
		nota = self.emitir_e_processar(self.nova_nota(**campinas))
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.enfileirar.reset_mock()

		for local, texto in (({"uf": "SP", "cod_mun": "3170107"}, "não é da UF"), ({"uf": "MG", "cod_mun": "317"}, "não é da UF")):
			with self.subTest(local=local), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.pedir(nota.name, "Encerrar", local=local)  # a SEFAZ recusaria com 614 ou 714
		nota = self.pedir(nota.name, "Encerrar", local=frappe.as_json({"uf": "MG", "cod_mun": "3170107"}))  # como vem da tela

		self.assertEqual(nota.situacao, "Encerrada", nota.motivo_situacao)
		raiz = self.conferir_xml(nota.eventos[0], "mdfe-300b-nt2025001-1.04/eventoMDFe_v3.00.xsd", "mdfe-300b-nt2025001-1.04/evEncMDFe_v3.00.xsd")
		self.assertEqual((raiz.findtext(".//{*}cUF"), raiz.findtext(".//{*}cMun")), ("31", "3170107"))  # Uberaba (MG), não Campinas

	def test_inclui_dois_condutores_em_sequencia(self):
		nota = self.pedir(self.autorizada(), "Incluir condutor", nome="JOAO DA BOLEIA", cpf="123.456.789-09")
		nota = self.pedir(nota.name, "Incluir condutor", nome="MARIA DO VOLANTE", cpf="98765432100")

		self.assertEqual(nota.situacao, "Autorizada")
		self.assertEqual([e.sequencia for e in nota.eventos], [1, 2])
		lidos = self.como(self.eu, emissao.ler, nota.name)["eventos"]
		self.assertEqual([(e["condutor"], e.get("xml")) for e in lidos], [("JOAO DA BOLEIA", None), ("MARIA DO VOLANTE", None)])
		raiz = self.conferir_xml(
			nota.eventos[1], "mdfe-300b-nt2025001-1.04/eventoMDFe_v3.00.xsd",
			"mdfe-300b-nt2025001-1.04/evIncCondutorMDFe_v3.00.xsd",
		)  # fmt: skip
		self.assertEqual((raiz.findtext(".//{*}xNome"), raiz.findtext(".//{*}CPF")), ("MARIA DO VOLANTE", "98765432100"))
		self.assertTrue(raiz[0].get("Id").endswith("002"))
		with self.assertRaisesRegex(frappe.ValidationError, "CPF do condutor"):
			self.pedir(nota.name, "Incluir condutor", nome="SEM CPF", cpf="123")

	def test_carta_de_correcao_leva_a_condicao_de_uso_e_a_recusa_da_sefaz_volta_explicada(self):
		nota = self.pedir(self.autorizada(), "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2")

		self.assertEqual(nota.situacao, "Autorizada")
		raiz = self.conferir_xml(nota.eventos[0], "cte-nt2026005-sn-1.01/eventoCTe_v4.00.xsd", "cte-nt2026005-sn-1.01/evCCeCTe_v4.00.xsd")
		self.assertIn("Art. 58-B do CONVÊNIO/SINIEF 06/89", raiz.findtext(".//{*}xCondUso"))
		self.assertEqual(raiz.findtext(".//{*}valorAlterado"), "Entrega no galpão 2")

		adaptadores.escolher_resposta("autorizador_cte", "Recusar o evento")
		frappe.db.commit()  # nosemgrep
		nota = self.pedir(nota.name, "Carta de correção", grupo="vPrest", campo="vTPrest", valor="2000.00")
		self.assertEqual(nota.situacao, "Autorizada")
		self.assertEqual(nota.motivo_situacao, rejeicoes.explicar("CT-e", "681", ""))  # em linguagem simples (#59)
		self.assertEqual(len(nota.eventos), 1)  # a recusa não vira evento registrado

	def test_a_carta_de_correcao_seguinte_repete_o_que_as_anteriores_corrigiram(self):
		"""Ajuste SINIEF 09/07, cláusula décima sexta, § 4º: a última consolida o que já foi corrigido, com o valor mais novo."""
		nota = self.autorizada()
		for grupo, campo, valor in (("compl", "xObs", "Galpão 2"), ("enderDest", "nro", "45"), ("compl", "xObs", "Galpão 3")):
			lida = self.pedir(nota, "Carta de correção", grupo=grupo, campo=campo, valor=valor)
		raiz = self.conferir_xml(lida.eventos[2], "cte-nt2026005-sn-1.01/eventoCTe_v4.00.xsd", "cte-nt2026005-sn-1.01/evCCeCTe_v4.00.xsd")
		self.assertEqual([[c.text for c in i] for i in raiz.iterfind(".//{*}infCorrecao")], [["compl", "xObs", "Galpão 3"], ["enderDest", "nro", "45"]])

	def test_certificado_vencido_com_mdfe_aberto_avisa_e_pede_a_renovacao(self):
		nota = self.autorizada()
		frappe.db.set_value("Certificado", self.emitente().certificado, "validade", add_days(getdate(), -1))
		frappe.db.commit()  # nosemgrep

		for acao, dados in (("Encerrar", {}), ("Cancelar", {"justificativa": JUSTIFICATIVA})):
			with self.assertRaisesRegex(frappe.ValidationError, "Renove na certificadora.*MDF-e aberto desta Nota não encerra"):
				self.pedir(nota, acao, **dados)
		self.enfileirar.assert_not_called()
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Autorizada")
		self.assertEqual(frappe.db.get_value("Envio Simulado", self.documento(frappe.get_doc("Nota", nota), "MDF-e").chave, "eventos"), None)

	def test_aparelho_nao_registrado_nem_outro_caminhoneiro_cancelam(self):
		nota = self.autorizada()
		with self.assertRaises(frappe.PermissionError):
			self.pedir(nota, "Cancelar", navegador=Navegador(), justificativa=JUSTIFICATIVA)
		self.eu, dono = self.tac_cnpj(), self.eu
		self.enfileirar.reset_mock()
		with self.assertRaises(frappe.DoesNotExistError):
			self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA)
		self.eu = dono
		self.enfileirar.assert_not_called()
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Autorizada")

	def test_cnpj_que_passou_para_outra_conta_so_deixa_encerrar_a_nota_antiga(self):
		# O A1 do CNPJ agora é de outra conta (#82 c): a conta antiga não assina com ele, mas o MDF-e aberto tem de encerrar.
		nota = self.autorizada()
		outro = self.tac_cnpj(com_certificado=False)
		frappe.db.set_value("Emitente", self.emitente().name, "pessoa", frappe.db.get_value("Pessoa", {"cpf": outro.cpf}))
		frappe.db.commit()  # nosemgrep
		self.enfileirar.reset_mock()

		for acao, dados in (
			("Cancelar", {"justificativa": JUSTIFICATIVA}),
			("Incluir condutor", {"nome": "JOAO DA BOLEIA", "cpf": "12345678909"}),
			("Carta de correção", {"grupo": "compl", "campo": "xObs", "valor": "Entrega no galpão 2"}),
		):
			with self.subTest(acao=acao), self.assertRaisesRegex(frappe.ValidationError, "passou para outra conta"):
				self.pedir(nota, acao, **dados)
		self.enfileirar.assert_not_called()
		tela = self.como(self.eu, emissao.ler, nota)["acoes"]  # a tela não oferece o que seria recusado
		self.assertEqual({acao for acao, a in tela.items() if a["pode"]}, {"Encerrar"})
		self.assertIn("passou para outra conta", tela["Cancelar"]["motivo"])
		self.assertIsNone(tela["Cancelar"]["antes"])

		self.assertEqual(self.pedir(nota, "Encerrar").situacao, "Encerrada")

	def test_sem_resposta_a_nota_volta_e_o_novo_envio_e_aceito_como_duplicidade(self):
		nota = self.autorizada()
		adaptadores.escolher_resposta("autorizador_mdfe", "Sem resposta, mas autorizou")
		frappe.db.commit()  # nosemgrep

		nota = self.pedir(nota, "Encerrar")
		self.assertEqual((nota.situacao, nota.motivo_situacao), ("Autorizada", eventos.SEM_RESPOSTA))
		self.assertEqual(self.documento(nota, "MDF-e").situacao, "Autorizado")

		nota = self.pedir(nota.name, "Encerrar")  # o autorizador já tinha o evento: 631, e vale como registrado
		self.assertEqual(nota.situacao, "Encerrada")
		self.assertEqual(nota.eventos[0].cstat, "631")

	def test_cancelar_pede_o_motivo_com_15_letras(self):
		with self.assertRaisesRegex(frappe.ValidationError, "15 a 255"):
			self.pedir(self.autorizada(), "Cancelar", justificativa="desisti")
		self.enfileirar.assert_not_called()

	def test_cancelar_com_carta_de_correcao_e_recusado_e_nada_e_enviado(self):
		nota = self.pedir(self.autorizada(), "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2")
		self.enfileirar.reset_mock()

		with self.assertRaisesRegex(frappe.ValidationError, "carta de correção.*não pode mais ser cancelada"):
			self.pedir(nota.name, "Cancelar", justificativa=JUSTIFICATIVA)
		self.enfileirar.assert_not_called()
		nota = frappe.get_doc("Nota", nota.name)
		self.assertEqual(nota.situacao, "Autorizada")
		self.assertEqual(frappe.db.get_value("Envio Simulado", self.documento(nota, "MDF-e").chave, "eventos"), None)
		self.assertNotIn("110111", frappe.db.get_value("Envio Simulado", self.documento(nota, "CT-e").chave, "eventos"))

	def test_cancelar_depois_de_168_horas_do_cte_e_recusado_e_nada_e_enviado(self):
		nota = frappe.get_doc("Nota", self.autorizada())
		cte = self.documento(nota, "CT-e")
		frappe.db.set_value("Documento da Nota", cte.name, "autorizado_em", add_to_date(now_datetime(), hours=-169))
		frappe.db.commit()  # nosemgrep

		with self.assertRaisesRegex(frappe.ValidationError, "168 horas"):
			self.pedir(nota.name, "Cancelar", justificativa=JUSTIFICATIVA)
		self.enfileirar.assert_not_called()
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "situacao"), "Autorizada")
		self.assertEqual(frappe.db.get_value("Envio Simulado", self.documento(nota, "MDF-e").chave, "eventos"), None)

	def test_nota_com_a_viagem_encerrada_nao_cancela_e_nada_e_enviado(self):
		nota = self.pedir(self.autorizada(), "Encerrar")
		self.enfileirar.reset_mock()
		cte = self.documento(nota, "CT-e").chave
		antes = frappe.db.get_value("Envio Simulado", cte, "eventos")

		with self.assertRaisesRegex(frappe.ValidationError, "a viagem já aconteceu"):
			self.pedir(nota.name, "Cancelar", justificativa=JUSTIFICATIVA)
		self.enfileirar.assert_not_called()
		self.assertEqual(frappe.db.get_value("Envio Simulado", cte, "eventos"), antes)
		# A carta de correção continua.
		self.pedir(nota.name, "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2")

	def test_um_mdfe_encerrado_e_outro_aberto_ja_nao_cancela(self):
		doc = frappe.get_doc("Nota", self.autorizada())
		outro = doc.append("documentos", {**self.documento(doc, "MDF-e").as_dict(no_default_fields=True), "grupo": "SP", "chave": "9" * 44, "situacao": "Encerrado"})
		self.assertTrue(doc.autorizados("MDF-e"))
		with self.assertRaisesRegex(frappe.ValidationError, "a viagem já aconteceu"):
			acoes.exigir(doc, "Cancelar")
		outro.situacao = "Autorizado"
		acoes.exigir(doc, "Cancelar")

	def test_cancelar_depois_de_24_horas_do_mdfe_e_recusado_e_encerrado_na_coleta_o_cte_ainda_cancela(self):
		nota = frappe.get_doc("Nota", self.autorizada())
		for documento in nota.documentos:
			frappe.db.set_value("Documento da Nota", documento.name, "autorizado_em", add_to_date(now_datetime(), hours=-25))
		frappe.db.commit()  # nosemgrep

		with self.assertRaisesRegex(frappe.ValidationError, "24 horas"):
			self.pedir(nota.name, "Cancelar", justificativa=JUSTIFICATIVA)
		self.enfileirar.assert_not_called()
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "situacao"), "Autorizada")

		self.pedir(nota.name, "Encerrar", local={"uf": nota.origem_uf, "cod_mun": nota.origem_cod_mun})  # não saiu
		nota = self.pedir(nota.name, "Cancelar", justificativa=JUSTIFICATIVA)
		self.assertEqual((self.documento(nota, "MDF-e").situacao, self.documento(nota, "CT-e").situacao), ("Encerrado", "Cancelado"))

	def test_mdfe_cancelado_e_cte_recusado_a_nota_nao_fica_autorizada(self):
		nota = self.autorizada()
		adaptadores.escolher_resposta("autorizador_cte", "Recusar o evento")
		frappe.db.commit()  # nosemgrep

		nota = self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA)
		self.assertEqual((self.documento(nota, "MDF-e").situacao, self.documento(nota, "CT-e").situacao), ("Cancelado", "Autorizado"))
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertEqual(nota.motivo_situacao, rejeicoes.explicar('CT-e', '220', ''))
		self.assertEqual(self.como(self.eu, eventos.mdfe_abertos), [])
		with self.assertRaisesRegex(frappe.ValidationError, "MDF-e aberto"):
			self.pedir(nota.name, "Encerrar")

		nota = self.pedir(nota.name, "Cancelar", justificativa=JUSTIFICATIVA)  # de novo: só o CT-e vai
		self.assertEqual(nota.situacao, "Cancelada", nota.motivo_situacao)
		self.assertEqual([e.chave for e in nota.eventos], [self.documento(nota, "MDF-e").chave, self.documento(nota, "CT-e").chave])

	def test_mdfe_cancelado_e_cte_sem_resposta_a_nota_nao_fica_autorizada(self):
		nota = self.autorizada()
		adaptadores.escolher_resposta("autorizador_cte", "Sem resposta")
		frappe.db.commit()  # nosemgrep

		nota = self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA)
		self.assertEqual((nota.situacao, nota.motivo_situacao), ("Só CT-e autorizado", eventos.SEM_RESPOSTA))

	def test_mdfe_cancelado_e_cte_de_pe_emite_um_mdfe_novo_sem_reenviar_o_cte(self):
		nota = self.autorizada()
		adaptadores.escolher_resposta("autorizador_cte", "Recusar o evento")
		frappe.db.commit()  # nosemgrep
		nota = self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA)
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		cte, cancelado = self.documento(nota, "CT-e"), self.documento(nota, "MDF-e")
		cte_antes = (cte.chave, cte.protocolo, cte.xml)

		nota = self.emitir_e_processar(nota.name)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		mdfes = [d for d in nota.documentos if d.tipo == "MDF-e"]
		self.assertEqual([d.situacao for d in mdfes], ["Cancelado", "Autorizado"])
		antigo, novo = mdfes
		self.assertEqual((antigo.name, antigo.chave, antigo.protocolo), (cancelado.name, cancelado.chave, cancelado.protocolo))
		self.assertEqual((novo.serie, novo.numero), (antigo.serie, antigo.numero + 1))
		self.assertNotEqual(novo.codigo, antigo.codigo)
		self.assertNotEqual(novo.chave, antigo.chave)
		dfe.validar(etree.fromstring(novo.xml.encode()), dfe.MDFE)  # XSD oficial
		verificar(novo.xml.encode(), self.a1())
		self.assertIn(cte.chave, novo.xml)  # o MDF-e novo leva o mesmo CT-e
		self.assertEqual(self.emitente().ultimo_numero_mdfe, novo.numero)
		cte = self.documento(nota, "CT-e")
		self.assertEqual((cte.situacao, cte.chave, cte.protocolo, cte.xml), ("Autorizado", *cte_antes))
		self.assertEqual(frappe.db.get_value("Envio Simulado", cte.chave, "envios"), 1)  # o CT-e não foi reenviado
		self.assertEqual(frappe.db.get_value("Envio Simulado", antigo.chave, "envios"), 1)
		self.assertEqual([n.name for n in self.como(self.eu, eventos.mdfe_abertos)], [nota.name])

		# O cancelado continua na Nota com o XML e o procEvento do cancelamento.
		self.como(self.eu, emissao.baixar, nota.name, "MDF-e", "xml", antigo.chave)
		validar_xml(frappe.local.response.filecontent, dfe.MDFE["proc"])
		self.assertIn(antigo.protocolo, frappe.local.response.filecontent)
		self.como(self.eu, emissao.baixar, nota.name, "MDF-e", "xml")  # sem a chave: o mais novo
		self.assertIn(novo.chave, frappe.local.response.filename)
		cancelamento = nota.eventos[0]
		self.assertEqual(cancelamento.chave, antigo.chave)
		self.como(self.eu, notas.baixar_evento, nota.name, cancelamento.name)
		validar_xml(frappe.local.response.filecontent, dfe.MDFE["proc_evento"])

		# Cancelar de novo leva o MDF-e novo e o CT-e.
		nota = self.pedir(nota.name, "Cancelar", justificativa=JUSTIFICATIVA)
		self.assertEqual(nota.situacao, "Cancelada", nota.motivo_situacao)
		self.assertEqual([e.chave for e in nota.eventos], [antigo.chave, novo.chave, cte.chave])


class TestInsucesso(Emissao):
	"""O insucesso na entrega (mudança 5 da spec #91). Regras O06 a O10 e O08 do MOC Online do CT-e, RecepcaoEventosEspecificos."""

	autorizada, pedir, conferir_xml, a1 = TestEventos.autorizada, TestEventos.pedir, TestEventos.conferir_xml, TestEventos.a1
	FOTO = base64.b64encode(b"foto do portao").decode()

	def registrar(self, nota, **dados):
		return self.pedir(nota, acoes.INSUCESSO, **{"motivo": "2", "tentativa_em": str(now_datetime()), "foto": self.FOTO, **dados})

	def test_registra_no_cte_com_a_hora_o_motivo_a_nfe_e_o_hash_da_foto_e_a_nota_fica_como_estava(self):
		nota = self.registrar(self.autorizada())

		self.assertEqual((nota.situacao, self.documento(nota, "CT-e").situacao), ("Autorizada", "Autorizado"), nota.motivo_situacao)
		(evento,), cte = nota.eventos, self.documento(nota, "CT-e")
		self.assertEqual((evento.chave, evento.tipo_evento, evento.cstat), (cte.chave, "110190", "135"))
		raiz = self.conferir_xml(evento, "cte-nt2026005-sn-1.01/eventoCTe_v4.00.xsd", "cte-nt2026005-sn-1.01/evIECTe_v4.00.xsd")
		campo = lambda nome: raiz.findtext(f".//{{*}}{nome}")  # noqa: E731
		self.assertEqual((campo("nProt"), campo("tpMotivo"), campo("xJustMotivo")), (cte.protocolo, "2", None))
		self.assertEqual([x.text for x in raiz.findall(".//{*}chNFe")], [n.chave for n in nota.nfes])
		self.assertEqual(campo("hashTentativaEntrega"), base64.b64encode(hashlib.sha1((cte.chave + self.FOTO).encode()).digest()).decode())  # noqa: S324
		self.assertTrue(campo("dhTentativaEntrega").endswith("-03:00"))
		auditado = frappe.get_all("Evento de Auditoria", {"referencia_nome": nota.name, "acao": "Evento da Nota pedido"}, pluck="dados")
		self.assertTrue(auditado)
		self.assertNotIn(self.FOTO, str(auditado))

	def test_so_um_por_cte_e_o_toque_repetido_nao_manda_outro(self):
		nota = self.registrar(self.autorizada())
		with self.assertRaisesRegex(frappe.ValidationError, "já foi feito"):
			self.registrar(nota.name)
		self.assertEqual(len(frappe.get_doc("Nota", nota.name).eventos), 1)

	def test_recusa_antes_de_enviar_o_que_a_sefaz_recusaria(self):
		nota = self.autorizada()
		for mudancas, texto in (
			({"motivo": "9"}, "Escolha por que"), ({"motivo": "4", "justificativa": "Curta"}, "25 a 250"), ({"foto": None}, "foto"),
			({"tentativa_em": str(add_days(now_datetime(), 1))}, "hora da tentativa"), ({"tentativa_em": str(add_days(now_datetime(), -2))}, "hora da tentativa"),
			({"nfes": "5" * 44}, "não é desta Nota"),
		):  # fmt: skip
			with self.subTest(mudancas), self.assertRaisesRegex(frappe.ValidationError, texto):
				self.registrar(nota, **mudancas)
			frappe.db.rollback()
		self.assertEqual(frappe.get_doc("Nota", nota).eventos, [])

	def test_outro_motivo_leva_a_justificativa(self):
		nota = self.registrar(self.autorizada(), motivo="4", justificativa="A rua estava fechada por uma enchente.")
		self.assertIn("<xJustMotivo>A rua estava fechada por uma enchente.</xJustMotivo>", nota.eventos[0].xml)

	def test_a_recusa_da_sefaz_volta_com_o_motivo(self):
		nota = self.autorizada()
		adaptadores.escolher_resposta("autorizador_cte", "Recusar o evento")
		self.addCleanup(adaptadores.escolher_resposta, "autorizador_cte", "Autorizar")
		nota = self.registrar(nota)
		self.assertEqual((nota.situacao, nota.eventos), ("Autorizada", []))
		self.assertIn("920", nota.motivo_situacao)

	def test_cancelado_o_registro_o_cte_segue_valendo_e_a_entrega_se_registra_de_novo(self):
		nota = self.registrar(self.autorizada())
		self.assertNotIn(acoes.INSUCESSO, acoes.da_nota(nota))
		self.assertTrue(acoes.da_nota(nota)[acoes.CANCELAR_INSUCESSO]["pode"])

		nota = self.pedir(nota.name, acoes.CANCELAR_INSUCESSO)

		registro, cancelamento = nota.eventos
		self.assertEqual((nota.situacao, self.documento(nota, "CT-e").situacao), ("Autorizada", "Autorizado"), nota.motivo_situacao)
		self.assertEqual((cancelamento.tipo_evento, cancelamento.cstat), ("110191", "135"))
		pacote = "cte-nt2026005-sn-1.01/{0}_v4.00.xsd"
		raiz = self.conferir_xml(cancelamento, pacote.format("eventoCTe"), pacote.format("evCancIECTe"))
		self.assertEqual(raiz.findtext(".//{*}nProtIE"), registro.protocolo)
		self.assertNotIn(acoes.CANCELAR_INSUCESSO, acoes.da_nota(nota))
		with self.assertRaisesRegex(frappe.ValidationError, "não tem registro"):
			self.pedir(nota.name, acoes.CANCELAR_INSUCESSO)

		nota = self.registrar(nota.name, motivo="1", tentativa_em=None)  # sem a hora, vale agora
		self.assertEqual((nota.eventos[-1].tipo_evento, nota.eventos[-1].sequencia), ("110190", 2))
		self.assertTrue(acoes.insucesso_registrado(nota, nota.eventos[-1].chave))

	def test_registro_que_ficou_sem_resposta_guarda_o_protocolo_que_vem_na_duplicidade(self):
		nota = self.autorizada()
		repetido = autorizadores.Resposta("631", "Rejeição: Duplicidade de evento [nProt:352260000012345][dhRegEvento: 2026-12-30T10:00:00-03:00]")
		with patch.object(autorizadores.AutorizadorSimulado, "registrar_evento", return_value=repetido):
			nota = self.registrar(nota)
		self.assertEqual(nota.eventos[0].protocolo, "352260000012345")


class TestProcEvento(Emissao):
	"""O retorno do autorizador fica no Evento da Nota como veio; com o evento assinado, forma o
	procEventoCTe/procEventoMDFe (base do #67 e do #88)."""

	autorizada, pedir = TestEventos.autorizada, TestEventos.pedir

	def test_evento_registrado_forma_o_proc_evento_no_xsd_com_o_mesmo_nprot(self):
		nota = self.pedir(self.autorizada(), "Cancelar", justificativa=JUSTIFICATIVA)

		for evento, documento in zip(nota.eventos, (self.documento(nota, "MDF-e"), self.documento(nota, "CT-e"))):
			leiaute = emissao.TIPOS[documento.tipo]
			xml = dfe.proc_evento(leiaute, evento.xml, evento.retorno)
			validar_xml(xml, leiaute["proc_evento"])
			raiz = etree.fromstring(xml.encode())
			self.assertEqual(raiz.findtext(f"{{*}}retEvento{leiaute['prefixo']}/{{*}}infEvento/{{*}}nProt"), evento.protocolo)
			self.assertEqual(raiz.findtext(".//{*}retEvento" + leiaute["prefixo"] + "//{*}ch" + leiaute["prefixo"]), documento.chave)
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["eventos"][0].get("retorno"), None)

	def test_xml_do_mdfe_encerrado_e_dos_cancelados_continua_baixavel_com_o_protocolo(self):
		nota = self.pedir(self.autorizada(), "Encerrar")
		self.assertEqual(nota.situacao, "Encerrada")
		self.assertIsNone(self.como(self.eu, emissao.ler, nota.name)["motivo_do_cancelamento"])
		outra = self.pedir(self.autorizada(), "Cancelar", justificativa=JUSTIFICATIVA)
		self.assertEqual(outra.situacao, "Cancelada")

		for doc, tipo in ((nota, "MDF-e"), (outra, "MDF-e"), (outra, "CT-e")):
			documento = self.documento(doc, tipo)
			self.como(self.eu, emissao.baixar, doc.name, tipo, "xml")
			validar_xml(frappe.local.response.filecontent, emissao.TIPOS[tipo]["proc"])
			self.assertIn(documento.protocolo, frappe.local.response.filecontent)
		with self.assertRaisesRegex(frappe.ValidationError, "não foi autorizado"):  # o PDF segue só do autorizado
			self.como(self.eu, emissao.baixar, outra.name, "CT-e")


def job_em(situacao):
	return MagicMock(**{"get_status.return_value": situacao})


class TestTrabalhoQueMorre(Emissao):
	"""O job que cai no meio (processo morto, cofre fora do ar) não deixa a Nota presa em "Emitindo"."""

	autorizada, pedir = TestEventos.autorizada, TestEventos.pedir

	def passar_a_hora(self, nota):
		self.assertTrue(frappe.db.get_value("Nota", nota, "reenviar_em"), "sem hora para conferir de novo, fica presa")
		frappe.db.set_value("Nota", nota, "reenviar_em", add_to_date(now_datetime(), minutes=-1))
		frappe.db.commit()  # nosemgrep
		self.enfileirar.reset_mock()

	def pedir_sem_rodar(self, nota, acao, **dados):
		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return eventos.pedir_assinado(nota, acao, dados, self.eu.navegador.assinar(desafio, acao, nota))

		self.como(self.eu, assinado)

	def test_emissao_que_nunca_rodou_volta_para_a_fila_sozinha(self):
		nota = self.nova_nota()
		self.emitir(nota)  # vai para a fila, e o job morre sem gravar nada
		self.passar_a_hora(nota)

		emissao.reenviar_pendentes()

		self.assertEqual(self.enfileirar.call_args.kwargs["nota"], nota)
		self.assertGreater(frappe.db.get_value("Nota", nota, "reenviar_em"), now_datetime())  # se morrer de novo, volta
		emissao.processar(nota)
		self.assertEqual(frappe.db.get_value("Nota", nota, ["situacao", "reenviar_em"]), ("Autorizada", None))

	def test_cofre_fora_do_ar_no_meio_da_emissao_nao_prende_a_nota(self):
		nota = self.nova_nota()
		self.emitir(nota)
		with patch.object(certificado, "abrir", side_effect=ConnectionError("cofre fora")), self.assertRaises(ConnectionError):
			emissao.processar(nota)
		frappe.db.rollback()
		self.passar_a_hora(nota)

		emissao.reenviar_pendentes()
		emissao.processar(nota)

		doc = frappe.get_doc("Nota", nota)
		self.assertEqual((doc.situacao, len(doc.documentos)), ("Autorizada", 2))  # sem documento repetido

	def test_evento_que_morreu_devolve_a_nota_e_o_segundo_pedido_vale(self):
		nota = self.autorizada()
		self.pedir_sem_rodar(nota, "Cancelar", justificativa=JUSTIFICATIVA)
		self.passar_a_hora(nota)

		emissao.reenviar_pendentes()

		self.enfileirar.assert_not_called()  # o evento nunca vira emissão
		situacao, motivo = frappe.db.get_value("Nota", nota, ["situacao", "motivo_situacao"])
		self.assertEqual((situacao, motivo), ("Autorizada", eventos.SEM_RESPOSTA))
		self.assertEqual(self.pedir(nota, "Cancelar", justificativa=JUSTIFICATIVA).situacao, "Cancelada")

	def test_job_ainda_na_fila_ou_rodando_nao_e_mexido(self):
		nota = self.autorizada()
		self.pedir_sem_rodar(nota, "Cancelar", justificativa=JUSTIFICATIVA)
		self.passar_a_hora(nota)
		with patch.object(envio, "get_job", return_value=job_em(JobStatus.STARTED)):
			emissao.reenviar_pendentes()
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Emitindo")

	def test_queda_repetida_espera_o_dobro_avisa_a_equipe_e_a_pessoa(self):
		nota = self.nova_nota()
		self.emitir(nota)
		esperas = []
		for queda in range(1, 5):
			self.passar_a_hora(nota)
			inicio = now_datetime()
			with patch.object(envio, "get_job", return_value=job_em(JobStatus.FAILED)):
				emissao.reenviar_pendentes()
			self.enfileirar.assert_called_once()
			situacao, motivo, quando = frappe.db.get_value("Nota", nota, ["situacao", "motivo_situacao", "reenviar_em"])
			esperas.append(round((quando - inicio).total_seconds() / 60))
			self.assertEqual((situacao, motivo), ("Emitindo", envio.PAROU if queda < envio.QUEDAS_ATE_AVISAR else f"{envio.PAROU} {envio.EQUIPE_AVISADA}"))
			self.assertEqual(self.alerta_aberto(), queda >= envio.QUEDAS_ATE_AVISAR)
		self.assertEqual(esperas, [2, 4, 8, 16])

		emissao.processar(nota)  # a causa passou
		emissao.reenviar_pendentes()
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Autorizada")
		self.assertFalse(self.alerta_aberto())

	def test_o_alerta_que_nao_sai_nao_segura_a_nota(self):
		nota = self.nova_nota()
		self.emitir(nota)
		frappe.db.set_value("Nota", nota, "reenvios", envio.QUEDAS_ATE_AVISAR)
		self.passar_a_hora(nota)
		with (
			patch.object(envio, "get_job", return_value=job_em(JobStatus.FAILED)),
			patch.object(envio.alertas, "abrir", side_effect=frappe.ValidationError("e-mail fora")),
		):
			emissao.reenviar_pendentes()
		self.enfileirar.assert_called_once()
		self.assertGreater(frappe.db.get_value("Nota", nota, "reenviar_em"), now_datetime())

	def alerta_aberto(self):
		return bool(frappe.db.exists("Alerta", {"alvo": envio.ALERTA_DE_QUEDA, "resolvido_em": ["is", "not set"]}))

	def test_ct_e_enviado_sem_consulta_nao_libera_a_nota_para_editar(self):
		"""O job caiu depois de enviar o CT-e, e o A1 foi bloqueado antes da consulta: ele pode estar autorizado."""
		nota = self.nova_nota()
		self.emitir(nota)
		cte = adaptadores.classe("autorizador_cte")
		with patch.object(cte, "autorizar", side_effect=ConnectionError("morreu")), self.assertRaises(ConnectionError):
			emissao.processar(nota)
		frappe.db.rollback()
		with patch.object(cte, "consultar", side_effect=frappe.ValidationError("Certificado vencido")):
			emissao.processar(nota)
		situacao, motivo, quando = frappe.db.get_value("Nota", nota, ["situacao", "motivo_situacao", "reenviar_em"])
		self.assertEqual(situacao, "Emitindo")
		self.assertIn("Certificado vencido", motivo)
		self.assertTrue(quando)
		emissao.processar(nota)  # o certificado novo entrou
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual((doc.situacao, len(doc.documentos)), ("Autorizada", 2))

	def test_residuo_do_worker_morto_e_erro_em_uma_nota_nao_param_a_rotina(self):
		"""O worker morto deixa no Redis uma execução que não existe mais, e o RQ falha ao apagar o job."""
		primeira, segunda = self.nova_nota(), self.nova_nota()
		job = Job.create("frappe.ping", id=create_job_id(f"nota-{primeira}"), connection=get_redis_conn())
		job.save()
		job.set_status(JobStatus.FAILED)
		self.addCleanup(job.delete)
		job.connection.zadd(job.execution_registry.key, {"fantasma": now_datetime().timestamp() + 90})
		for nota in (primeira, segunda):
			self.emitir(nota)
			self.passar_a_hora(nota)

		self.enfileirar.side_effect = [RuntimeError("Redis"), None]
		emissao.reenviar_pendentes()
		self.enfileirar.side_effect = None

		self.assertEqual({c.kwargs["nota"] for c in self.enfileirar.call_args_list}, {primeira, segunda})
		self.assertEqual(job.get_executions(), [])
