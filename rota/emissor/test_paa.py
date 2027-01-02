"""Emissão do autônomo pelo PAA da CNTA (#64), no Simulado: MariaDB de verdade, XML nos XSD oficiais, a
XMLDSig com um e-CNPJ fictício da CNTA e o infPAA com a chave do vínculo, conferidos por fora (signxml e a
verificação RSA da cryptography). Fronteiras falsas só nos simuladores do Simulado (autorizadores, DFeDistPAA,
Emissor Nacional), os mesmos do app.
"""

import base64

import frappe
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from frappe.utils import add_days, now_datetime
from lxml import etree

from rota.emissor import dfe, emissao, eventos, nff, nfse, paa
from rota.emissor.doctype.descontos_do_autonomo import descontos_do_autonomo
from rota.emissor.test_dfe import verificar
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_nfse import na_cidade
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores, aparelho, cadastro, certificado, conta, formatos, vinculo_paa
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import carregar_a1, enviar_a1
from rota.nucleo.test_aparelho import PIN, Navegador
from rota.nucleo.test_auditoria import eventos_com
from rota.nucleo.test_certificado import SENHA
from rota.nucleo.test_configuracao import CNPJ_CNTA
from rota.nucleo.test_vinculo_paa import arquivo_de_chaves
from rota.tests.certificados import CONFIG, gerar_a1

CPF_RESPONSAVEL_CNTA = "12345678909"  # fictício, com dígitos válidos
CAMPOS_CNTA = ("paa_ativo", "cnta_cnpj", "cnta_razao_social", "cnta_a1_cnpj", "cnta_a1_validade", "cnta_a1_titular")
JUSTIFICATIVA = "Frete desfeito pelo contratante antes da viagem"


class ComPAA(Emissao):
	"""Um autônomo (`self.tac`) com vínculo ativo, ao lado do CNPJ com A1 da Emissao."""

	def setUp(self):
		super().setUp()
		# Sem cast: o get_value devolve data vazia como date(1, 1, 1), e o restaurar a gravaria de volta.
		antes = frappe.db.get_singles_dict(CONFIG)
		antes = {c: antes.get(c) for c in CAMPOS_CNTA}  # o Single só devolve os campos que já têm linha
		self.addCleanup(self.restaurar, antes)
		frappe.db.set_single_value(CONFIG, {"paa_ativo": 1, "cnta_cnpj": CNPJ_CNTA, "cnta_razao_social": "CNTA FICTICIA"})
		pfx = gerar_a1(CNPJ_CNTA, SENHA, "CNTA FICTICIA", cpf=CPF_RESPONSAVEL_CNTA)
		enviar_a1("cnta", base64.b64encode(pfx).decode(), SENHA)
		frappe.db.commit()  # nosemgrep
		self.zerar_feed()
		self.chave = rsa.generate_private_key(public_exponent=65537, key_size=1024)  # item 3 das NT: RSA 1024
		self.tac = self.tac_cpf()
		for integracao in ("autorizador_cte", "autorizador_mdfe", "emissor_nacional"):
			self.addCleanup(adaptadores.escolher_resposta, integracao, adaptadores.simulador(integracao).respostas[0])

	def tearDown(self):
		frappe.db.rollback()
		vinculos = frappe.get_all("Vinculo PAA", {"cpf": ["in", self.cpfs]}, pluck="name")
		frappe.db.delete("__Auth", {"doctype": "Vinculo PAA", "name": ["in", vinculos]})
		frappe.db.delete("Vinculo PAA", {"name": ["in", vinculos]})
		self.zerar_feed()
		super().tearDown()

	def restaurar(self, antes):
		# Vazio sai da tabela, como antes do teste: uma linha vazia de data volta como 0001-01-01 no get_value.
		frappe.db.set_single_value(CONFIG, {k: v for k, v in antes.items() if v})
		vazios = [k for k, v in antes.items() if not v]
		if vazios:
			frappe.db.delete("Singles", {"doctype": CONFIG, "field": ("in", vazios)})
		frappe.clear_document_cache(CONFIG, CONFIG)
		frappe.db.delete("__Auth", {"doctype": CONFIG, "fieldname": "cnta_a1_envelope"})
		frappe.db.commit()  # nosemgrep

	def zerar_feed(self):
		frappe.db.delete("Vinculo Simulado")
		frappe.db.delete("Espelho PAA")
		frappe.db.set_single_value(vinculo_paa.CURSOR, {"ult_nsu": "0", "max_nsu": None, "proxima_leitura": None})
		frappe.db.commit()  # nosemgrep

	# --- emitir e pedir evento, como o autônomo ---

	def autorizada(self, **mudancas):
		nota = self.nova_nota(self.tac, **mudancas)
		self.assertEqual(self.emitir(nota, self.tac)["situacao"], "Emitindo")
		self.como(self.tac, emissao.processar, nota)
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		self.enfileirar.reset_mock()
		return doc

	def pedir(self, nota, acao, **dados):
		"""O evento como o app pede (assinado pelo aparelho) e o que o worker roda. Devolve a leitura do app
		logo depois do pedido e a Nota depois do worker."""

		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return eventos.pedir_assinado(nota, acao, dados, self.tac.navegador.assinar(desafio, acao, nota))

		lida = self.como(self.tac, assinado)
		job = {k: v for k, v in self.enfileirar.call_args.kwargs.items() if k in ("nota", "acao", "antes", "dados")}
		self.como(self.tac, eventos.processar_evento, **job)
		return lida, frappe.get_doc("Nota", nota)

	# --- o autônomo e o que a SVRS faz ---

	def tac_cpf(self):
		"""Um autônomo com cadastro, veículo, vínculo ativo na série 971 e este aparelho registrado."""
		ator = self.entrar()
		frappe.db.rollback()
		ator.usuario = frappe.db.get_value("Pessoa", {"cpf": ator.cpf}, "usuario")
		ator.navegador = Navegador()
		self.como(
			ator, cadastro.salvar_caminhoneiro,
			caminho="CNTA", nome="ZE DO PAA", celular="61999990001", rntrc="87654321", entidade_origem=self.entidade, entidade_aceite=1,
		)  # fmt: skip
		self.como(
			ator, cadastro.salvar_veiculo,
			tipo="Tração", placa="PAA1D23", tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		self.svrs_vincula(ator, serie=971)
		arquivo, _ = arquivo_de_chaves(self.chave)
		self.assertEqual(self.como(ator, vinculo_paa.enviar, arquivo, ator.navegador.publica(), PIN)["situacao"], "Ativo")
		self.como(
			ator, certificado.salvar_emitente,
			logradouro="Rua Fictícia", numero="20", bairro="Centro", codigo_municipio="5208707",
			municipio="Goiânia", uf="GO", cep="74000000",
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep
		return ator

	def svrs_vincula(self, ator, cod_sit="1", serie=971):
		vinculo_paa.Simulado.vincular(ator.cpf, self.chave.public_key(), cod_sit=cod_sit, serie=serie)
		frappe.db.set_single_value(vinculo_paa.CURSOR, "proxima_leitura", None)
		frappe.db.commit()  # nosemgrep
		vinculo_paa.ler_dfedistpaa()
		frappe.db.rollback()

	def desfazer_vinculo(self):
		self.svrs_vincula(self.tac, cod_sit="2")
		self.assertEqual(self.como(self.tac, vinculo_paa.meu_vinculo)["situacao"], "Desfeito")

	def cnta(self):
		return carregar_a1("cnta")[1]

	def conferir_paa(self, xml):
		"""infPAA no fim do infCte/infMDFe/infEvento: CNPJ da CNTA, a chave pública do vínculo e o Id assinado
		com a chave privada dele (item 4 das NT); a XMLDSig confere com o e-CNPJ da CNTA."""
		raiz = etree.fromstring(xml.encode())
		inf = raiz[0]
		paa_ = inf[-1]
		self.assertEqual(etree.QName(paa_).localname, "infPAA")
		self.assertEqual(paa_.findtext("{*}CNPJPAA"), CNPJ_CNTA)
		publica = self.chave.public_key().public_numbers()
		modulo = int.from_bytes(base64.b64decode(paa_.findtext("{*}PAASignature/{*}RSAKeyValue/{*}Modulus")))
		self.assertEqual(modulo, publica.n)
		self.assertEqual(paa_.findtext("{*}PAASignature/{*}RSAKeyValue/{*}Exponent"), "AQAB")
		assinatura = base64.b64decode(paa_.findtext("{*}PAASignature/{*}SignatureValue"))
		self.chave.public_key().verify(assinatura, inf.get("Id").encode(), padding.PKCS1v15(), hashes.SHA1())
		verificar(xml.encode(), self.cnta())
		return raiz


class TestPAA(ComPAA):
	# --- emissão ---

	def test_tac_cpf_emite_pela_cnta_com_infpaa_procemi_4_e_a_serie_do_vinculo(self):
		nota = self.nova_nota(self.tac)
		self.emitir(nota, self.tac)
		vinculo = frappe.db.get_value("Emitente", {"cpf": self.tac.cpf}, "vinculo_paa")
		usadas = {"acao": "Chaves do vínculo usadas", "referencia_nome": vinculo}
		self.assertFalse(frappe.db.exists("Evento de Auditoria", usadas))  # a chave só abre no worker

		self.como(self.tac, emissao.processar, nota)

		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		for documento, tipo in ((self.documento(doc, "CT-e"), dfe.CTE), (self.documento(doc, "MDF-e"), dfe.MDFE)):
			self.assertEqual((documento.situacao, documento.serie, documento.numero), ("Autorizado", 971, 1))
			self.assertEqual(documento.chave[22:25], "971")
			self.assertEqual(documento.chave[6:20], f"000{self.tac.cpf}")
			raiz = self.conferir_paa(documento.xml)
			dfe.validar(raiz, tipo)  # XSD oficial, com o infPAA
			self.assertEqual(raiz.findtext(".//{*}ide/{*}procEmi"), "4")
			self.assertEqual(raiz.findtext(".//{*}emit/{*}CPF"), self.tac.cpf)
		self.assertEqual(frappe.db.count("Evento de Auditoria", usadas), 2)

	def test_antes_de_emitir_diz_quem_paga_o_icms_e_a_previa_nao_mostra_zero(self):
		nota = self.nova_nota(self.tac)
		[aviso] = self.como(self.tac, emissao.ler, nota)["icms_avisos"]
		self.assertEqual(aviso["uf"], "GO")
		self.assertIn("ICMS", aviso["texto"])
		self.assertEqual([t["icms"] for t in self.como(self.tac, emissao._tributos_previstos, nota)], [None])
		self.assertEqual(self.como(self.eu, emissao.ler, self.nova_nota())["icms_avisos"], [])  # com o próprio CNPJ, não

	def test_antes_de_emitir_ele_ve_quanto_cai_na_conta_somando_as_notas_do_mes(self):
		nota = self.nova_nota(self.tac)
		antes = self.como(self.tac, emissao.ler, nota)["descontos"]
		self.assertEqual([r for r, _v in antes["linhas"]], ["INSS", "SEST/SENAT", "Imposto de renda"])
		self.assertEqual(antes["recebe"], round(antes["valor"] - sum(v for _r, v in antes["linhas"]), 2))
		self.assertIsNone(self.como(self.eu, emissao.ler, self.nova_nota())["descontos"])  # com o próprio CNPJ, não

		emitida = self.autorizada()
		outra = frappe.get_doc("Nota", self.nova_nota(self.tac))
		[(documento, valor)] = descontos_do_autonomo._do_mes(outra)
		self.assertEqual((documento, valor), (outra.pagador()[1], emitida.valor_frete))

	def test_quem_optou_pelo_ibs_e_cbs_nao_emite_como_nao_contribuinte(self):
		nota = self.nova_nota(self.tac)
		self.como(self.tac, certificado.salvar_emitente, regime_regular_ibscbs=1, regime="3")
		frappe.db.commit()  # nosemgrep
		salvo = frappe.db.get_value("Emitente", {"cpf": self.tac.cpf}, ["regime_regular_ibscbs", "regime"])
		self.assertEqual(salvo[0], 1)
		self.assertNotEqual(salvo[1], "3")  # do cadastro, o autônomo só muda o endereço e esta resposta
		with self.assertRaisesRegex(frappe.ValidationError, "optou por recolher o IBS e a CBS"):
			self.emitir(nota, self.tac)

	def test_so_emite_com_o_caminho_aberto_e_o_vinculo_ativo(self):
		nota = self.nova_nota(self.tac)
		frappe.db.set_single_value(CONFIG, "paa_ativo", 0)
		frappe.db.commit()  # nosemgrep
		with self.assertRaisesRegex(frappe.ValidationError, "Nota Fiscal Fácil"):  # com a CNTA fechada, vai para lá
			self.emitir(nota, self.tac)

		frappe.db.set_single_value(CONFIG, "paa_ativo", 1)
		frappe.db.commit()  # nosemgrep
		self.desfazer_vinculo()
		with self.assertRaisesRegex(frappe.ValidationError, "desfeito"):
			self.emitir(nota, self.tac)
		with self.assertRaises(frappe.PermissionError):  # outro aparelho só lê
			self.emitir(nota, self.tac, Navegador())
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Pronta para emitir")

	def test_com_o_paa_desligado_o_tac_cnpj_emite_como_antes(self):
		frappe.db.set_single_value(CONFIG, "paa_ativo", 0)
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		for documento in nota.documentos:
			raiz = etree.fromstring(documento.xml.encode())
			self.assertEqual((documento.serie, raiz.findtext(".//{*}ide/{*}procEmi")), (700, "0"))  # a série só do app, a mesma de todo CNPJ novo (test_emissao), não a do PAA
			self.assertEqual(raiz.findtext(".//{*}ide/{*}verProc"), "NF Caminhoneiro 1.0")  # a marca vai no XML da SEFAZ
			self.assertIsNone(raiz.find(".//{*}infPAA"))

	# --- eventos (regra PAA03: o vínculo ativo não é exigido no evento) ---

	def test_mdfe_encerra_mesmo_sem_vinculo(self):
		nota = self.autorizada()
		self.desfazer_vinculo()

		lida, doc = self.pedir(nota.name, "Encerrar")

		self.assertEqual(lida["motivo_situacao"], paa.EVENTO_SEM_VINCULO)
		self.assertEqual(doc.situacao, "Encerrada", doc.motivo_situacao)
		raiz = self.conferir_paa(doc.eventos[0].xml)
		self.assertEqual(raiz.findtext("{*}infEvento/{*}CPF"), self.tac.cpf)
		validar_xml(doc.eventos[0].xml, "mdfe-300b-nt2025001-1.04/eventoMDFe_v3.00.xsd")

	def test_vinculo_desfeito_mais_cancelar_cte_avisa_envia_e_com_916_explica(self):
		nota = self.autorizada()
		self.desfazer_vinculo()
		for integracao in ("autorizador_cte", "autorizador_mdfe"):
			adaptadores.escolher_resposta(integracao, "Rejeição 916")
		frappe.db.commit()  # nosemgrep

		lida, doc = self.pedir(nota.name, "Cancelar", justificativa=JUSTIFICATIVA)

		self.assertEqual(lida["motivo_situacao"], paa.EVENTO_SEM_VINCULO)  # avisa
		self.assertTrue(eventos_com(["Chaves do vínculo usadas"], mudanca="%Evento 110111%"))  # envia
		self.assertEqual(doc.situacao, "Autorizada")
		self.assertEqual(doc.motivo_situacao, f"916: {paa.SEM_VINCULO_916}")  # explica
		self.assertEqual([d.situacao for d in doc.documentos], ["Autorizado", "Autorizado"])

	# --- NFS-e dentro da cidade, com a CNTA como procuradora ---

	def test_no_paa_sem_procuracao_e0718_leva_ao_passo_a_passo(self):
		primeira = self.nova_nota(self.tac, **na_cidade())
		self.assertTrue(self.como(self.tac, emissao.ler, primeira)["passo_a_passo_procuracao"])  # a primeira vez

		self.emitir(primeira, self.tac)
		self.como(self.tac, emissao.processar, primeira)

		doc = frappe.get_doc("Nota", primeira)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		dps = self.documento(doc, "NFS-e")
		validar_xml(dps.xml.encode(), "nfse-1.02-20261208/DPS_v1.02.xsd")
		verificar(dps.xml.encode(), self.cnta())  # assinada pela CNTA, procuradora
		inf = etree.fromstring(dps.xml.encode())[0]
		self.assertEqual(inf.findtext("{*}prest/{*}CPF"), self.tac.cpf)  # o emitente continua sendo o TAC
		self.assertEqual(inf.findtext("{*}prest/{*}regTrib/{*}opSimpNac"), "1")  # pessoa física: não optante
		usada = {"acao": "Procuração da NFS-e usada", "referencia_nome": primeira}
		self.assertTrue(frappe.db.exists("Evento de Auditoria", usada))

		# A procuração deixou de valer: a Sefin recusa com E0718 e o passo a passo volta.
		segunda = self.nova_nota(self.tac, **na_cidade())
		self.assertFalse(self.como(self.tac, emissao.ler, segunda)["passo_a_passo_procuracao"])
		adaptadores.escolher_resposta("emissor_nacional", "Rejeição E0718")
		frappe.db.commit()  # nosemgrep
		self.emitir(segunda, self.tac)
		self.como(self.tac, emissao.processar, segunda)

		lida = self.como(self.tac, emissao.ler, segunda)
		self.assertEqual(lida["situacao"], "Rejeitada")
		self.assertEqual(lida["motivo_situacao"], f"E0718: {nfse.PASSO_A_PASSO}")
		self.assertTrue(lida["passo_a_passo_procuracao"])

	def test_no_paa_a_cnta_procuradora_cancela_a_nfse_do_tac(self):
		nota = self.nova_nota(self.tac, **na_cidade())
		self.emitir(nota, self.tac)
		self.como(self.tac, emissao.processar, nota)
		self.enfileirar.reset_mock()
		self.desfazer_vinculo()  # a NFS-e sai pela procuração: o vínculo do PAA não entra
		adaptadores.escolher_resposta("emissor_nacional", "Rejeição E0815")
		frappe.db.commit()  # nosemgrep
		dados = {"codigo": "2", "justificativa": JUSTIFICATIVA}

		lida, doc = self.pedir(nota, "Cancelar", **dados)
		self.assertIsNone(lida["motivo_situacao"])
		self.assertIn("falta a procuração", doc.motivo_situacao)
		self.assertTrue(self.como(self.tac, emissao.ler, nota)["passo_a_passo_procuracao"])

		_lida, doc = self.pedir(nota, "Cancelar", **dados)
		self.assertEqual(doc.situacao, "Cancelada", doc.motivo_situacao)
		xml = doc.eventos[0].xml
		verificar(xml.encode(), self.cnta())  # assinada pela CNTA, sem infPAA
		self.assertEqual(etree.fromstring(xml.encode()).findtext("{*}infPedReg/{*}CPFAutor"), self.tac.cpf)

	# --- conflito de série do MDF-e (#65): F70 e F71 contra a série do vínculo ---

	def recusado_pela_serie(self, cstat="233"):
		adaptadores.escolher_resposta("autorizador_mdfe", f"Rejeição {cstat}")
		frappe.db.commit()  # nosemgrep
		nota = self.nova_nota(self.tac)
		self.emitir(nota, self.tac)
		self.como(self.tac, emissao.processar, nota)
		return frappe.get_doc("Nota", nota)

	def mdfe_da_nff(self, numero=7):
		return dfe.chave("GO", now_datetime(), self.tac.cpf, "58", 1, numero, 12345678)

	def test_233_deixa_a_nota_em_so_cte_autorizado(self):
		for cstat in ("233", "234"):
			with self.subTest(cstat=cstat):
				doc = self.recusado_pela_serie(cstat)

				self.assertEqual(doc.situacao, "Só CT-e autorizado", doc.motivo_situacao)
				self.assertIn("Nota Fiscal Fácil", doc.motivo_situacao)
				cte, mdfe = self.documento(doc, "CT-e"), self.documento(doc, "MDF-e")
				self.assertEqual((cte.situacao, mdfe.situacao, mdfe.cstat), ("Autorizado", "Rejeitado", cstat))
				lida = self.como(self.tac, emissao.ler, doc.name)
				self.assertTrue(lida["nff"]["passos"])
				dados = {r: copia for r, _lido, copia in lida["nff"]["dados"]}  # tirado do MDF-e que a SVRS recusou
				lidos = {r: lido for r, lido, _copia in lida["nff"]["dados"]}
				self.assertEqual((dados["Chave do CT-e"], lidos["Chave do CT-e"]), (cte.chave, formatos.chave(cte.chave)))
				self.assertEqual((dados["Valor da carga"], lidos["Valor da carga"]), ("48000,50", "R$ 48.000,50"))
				self.assertEqual((dados["CEP de carregamento"], lidos["CEP de carregamento"]), ("74000000", "74000-000"))
				self.assertEqual(dados["CPF do condutor"], self.tac.cpf)
				self.assertEqual(lidos["CPF do condutor"], formatos.documento(self.tac.cpf))
				self.assertEqual(dados["Placa do caminhão"], "PAA1D23")
				self.assertEqual(dados["RNTRC"], "87654321")
				self.assertEqual(dados["Município de carregamento"], doc.origem_municipio)
				self.assertEqual(dados["Município de descarregamento"], doc.destino_municipio)

				# Emitir de novo não manda outro MDF-e com a mesma série: a SVRS recusaria igual.
				adaptadores.escolher_resposta("autorizador_mdfe", "Autorizar")
				frappe.db.commit()  # nosemgrep
				self.emitir(doc.name, self.tac)
				self.como(self.tac, emissao.processar, doc.name)
				doc = frappe.get_doc("Nota", doc.name)
				self.assertEqual(doc.situacao, "Só CT-e autorizado")
				self.assertEqual(doc.motivo_situacao, nff.FORA_DO_APP)
				self.assertEqual(frappe.db.get_value("Envio Simulado", mdfe.chave, "envios"), 1)

	def test_mdfe_feito_na_nff_lembra_de_encerrar_e_segura_a_exclusao(self):
		doc = self.recusado_pela_serie()
		with self.assertRaisesRegex(frappe.ValidationError, "MDF-e"):
			self.como(self.tac, nff.guardar_mdfe, doc.name, self.documento(doc, "CT-e").chave)  # a chave do CT-e
		chave = self.mdfe_da_nff()
		lida = self.como(self.tac, nff.guardar_mdfe, doc.name, chave)
		self.assertEqual(lida["mdfe_nff_chave"], chave)
		frappe.db.commit()  # nosemgrep

		frappe.db.set_value("Nota", doc.name, "mdfe_nff_em", add_days(now_datetime(), -1))
		frappe.db.commit()  # nosemgrep
		eventos.lembrar_encerrar()
		textos = frappe.get_all("E-mail Simulado", {"destino": self.tac.email, "assunto": ["like", "Encerre o MDF-e:%"]}, pluck="texto")
		self.assertEqual(len(textos), 1)
		self.assertIn(formatos.chave(chave), textos[0])
		self.assertIn("Nota Fiscal Fácil", textos[0])
		pendencias = self.como(self.tac, conta.antes_de_excluir)["pendencias"]
		self.assertTrue(any("Nota Fiscal Fácil" in p for p in pendencias), pendencias)

		lida = self.como(self.tac, nff.encerrei, doc.name)
		frappe.db.commit()  # nosemgrep

		self.assertEqual(lida["situacao"], "Encerrada")
		frappe.db.delete("E-mail Simulado", {"destino": self.tac.email})
		eventos.lembrar_encerrar()
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": self.tac.email}))
		pendencias = self.como(self.tac, conta.antes_de_excluir)["pendencias"]
		self.assertFalse(any("Nota Fiscal Fácil" in p for p in pendencias), pendencias)

	def test_so_guarda_mdfe_da_nff_quando_a_serie_foi_recusada(self):
		nota = self.autorizada()
		with self.assertRaisesRegex(frappe.ValidationError, "Nota Fiscal Fácil"):
			self.como(self.tac, nff.guardar_mdfe, nota.name, self.mdfe_da_nff())
