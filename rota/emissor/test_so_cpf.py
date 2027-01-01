"""Só com CPF e com a CNTA fechada (30/12/2026): entre cidades a Nota sai na Nota Fiscal Fácil; na cidade, a NFS-e sai com o
e-CPF do próprio ou por procuração à operadora, cada uma com a sua chave no Desk. O e-CPF nunca assina CT-e nem MDF-e."""

import base64

import frappe
from frappe.utils import add_days, now_datetime
from lxml import etree

from rota.emissor import caminho, dfe, emissao, eventos, nff, nfse, notas, prontidao
from rota.emissor.situacao import NA_NFF
from rota.emissor.test_dfe import verificar
from rota.emissor.test_emissao import Emissao
from rota.emissor.test_nfse import na_cidade
from rota.emissor.test_varias_coletas import NFE_A, NFE_C, duas_cidades_de_mg
from rota.nucleo import aparelho, cadastro, certificado, formatos
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import carregar_a1, enviar_a1
from rota.nucleo.test_aparelho import PIN, Navegador
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.tests.certificados import CONFIG, gerar_a1

CNPJ_OPERADORA = "11222333000181"  # fictício
CAMPOS = (
	"paa_ativo", "nfse_ecpf_ativa", "nfse_procuracao_ativa", "termo_procuracao_revisto", "operadora_cnpj",
	"operadora_a1_cnpj", "operadora_a1_titular", "operadora_a1_validade",
)  # fmt: skip


class TestSoCPF(Emissao):
	def setUp(self):
		super().setUp()
		antes = frappe.db.get_singles_dict(CONFIG)
		self.addCleanup(self.restaurar, {c: antes.get(c) for c in CAMPOS})
		self.config(paa_ativo=0, nfse_ecpf_ativa=0, nfse_procuracao_ativa=0)
		self.ze = self.so_cpf()

	def restaurar(self, antes):
		frappe.db.rollback()
		frappe.db.delete("Singles", {"doctype": CONFIG, "field": ("in", CAMPOS)})
		frappe.db.set_single_value(CONFIG, {k: v for k, v in antes.items() if v})
		frappe.db.delete("__Auth", {"doctype": CONFIG, "fieldname": "operadora_a1_envelope"})
		frappe.clear_document_cache(CONFIG, CONFIG)
		frappe.db.commit()  # nosemgrep

	def config(self, **campos):
		frappe.db.set_single_value(CONFIG, campos)
		frappe.db.commit()  # nosemgrep

	def so_cpf(self):
		"""Escolheu Só tenho CPF, com a CNTA fechada: cadastro e caminhão, sem certificado nem aparelho."""
		ator = self.entrar()
		frappe.db.rollback()
		ator.usuario = frappe.db.get_value("Pessoa", {"cpf": ator.cpf}, "usuario")
		ator.navegador = Navegador()
		self.como(
			ator, cadastro.salvar_caminhoneiro,
			caminho="CNTA", nome="ZE SO CPF", celular="61999990002", rntrc="87654322", entidade_origem=self.entidade,
		)  # fmt: skip
		self.como(
			ator, cadastro.salvar_veiculo,
			tipo="Tração", placa="CPF1D23", tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep
		return ator

	def ecpf(self, cpf=None):
		return base64.b64encode(gerar_a1("", SENHA, "ZE SO CPF", cpf=cpf or self.ze.cpf, ecpf=True)).decode()

	def chave(self, modelo, numero=7):
		return dfe.chave("GO", now_datetime(), self.ze.cpf, modelo, 1, numero, 12345678)

	def endereco_do_emitente(self):
		self.como(
			self.ze, certificado.salvar_emitente,
			logradouro="Rua Fictícia", numero="20", bairro="Centro", codigo_municipio="5208707",
			municipio="Goiânia", uf="GO", cep="74000000", inscricao_municipal="445566",
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep

	# --- a trava ---

	def test_o_ecpf_nunca_assina_cte_nem_mdfe(self):
		nota = self.nova_nota(self.ze)
		self.config(nfse_ecpf_ativa=1)
		self.como(self.ze, certificado.enviar, self.ecpf(), SENHA, self.ze.navegador.publica(), PIN)
		frappe.db.commit()  # nosemgrep
		via = caminho.do(frappe.db.get_value("Nota", nota, "emitente"))
		self.assertTrue(via.com_ecpf)

		for raiz in ("CTe", "MDFe", "eventoCTe", "eventoMDFe"):
			with self.subTest(raiz=raiz), self.assertRaises(frappe.ValidationError):
				via.assinar(etree.Element(raiz), "teste", evento=raiz.startswith("evento"))
		with self.assertRaisesRegex(frappe.ValidationError, "não aceita certificado de CPF.*Nota Fiscal Fácil"):
			self.emitir(nota, self.ze)
		self.assertNotIn(emissao.processar, [c.args[0] for c in self.enfileirar.call_args_list])
		self.assertFalse(frappe.db.exists("Documento da Nota", {"parent": nota}))

	def test_ecpf_no_caminho_do_cnpj_explica_e_leva_a_nota_fiscal_facil(self):
		self.config(nfse_ecpf_ativa=1)  # nem com a chave da NFS-e ligada ele entra em Tenho CNPJ
		with self.assertRaisesRegex(frappe.ValidationError, "certificado de CPF.*Nota Fiscal Fácil"):
			self.como(self.eu, certificado.enviar, self.ecpf(self.eu.cpf), SENHA, self.eu.navegador.publica(), PIN)

	def test_ecpf_com_a_chave_desligada_ou_de_outra_pessoa_nao_entra(self):
		with self.assertRaisesRegex(frappe.ValidationError, "certificado de CPF"):
			self.como(self.ze, certificado.enviar, self.ecpf(), SENHA, self.ze.navegador.publica(), PIN)
		self.config(nfse_ecpf_ativa=1)
		with self.assertRaisesRegex(frappe.ValidationError, "de outra pessoa"):
			self.como(self.ze, certificado.enviar, self.ecpf(self.eu.cpf), SENHA, self.ze.navegador.publica(), PIN)

	# --- entre cidades, na Nota Fiscal Fácil ---

	def test_a_nota_mostra_os_dados_na_ordem_do_aplicativo_e_guarda_as_chaves(self):
		nfes = [dfe.chave("GO", now_datetime(), "33444555000181", "55", 1, n, n) for n in (11, 12)]
		nota = self.nova_nota(self.ze, nfes=[{"chave": c} for c in nfes], peso=8500, valor_frete=4500)
		lida = self.como(self.ze, emissao.ler, nota)
		self.assertEqual((lida["pendencias"], lida["so_na_nff"]), ([], True))
		self.assertTrue(lida["nff"]["inteira"])
		rotulos = [r for r, _lido, _copia in lida["nff"]["dados"]]
		ordem = [
			"Chave da NF-e", "Peso da carga (kg)", "Tipo de carga", "Contratante do serviço", "Motorista",
			"Placa do caminhão", "Local de carregamento", "Local de descarregamento", "Valor do frete",
		]  # fmt: skip
		self.assertEqual(list(dict.fromkeys(r for r in rotulos if r in ordem)), ordem)
		self.assertEqual([copia for r, _lido, copia in lida["nff"]["dados"] if r == "Chave da NF-e"], nfes)
		linhas = {r: (lido, copia) for r, lido, copia in lida["nff"]["dados"]}
		for rotulo, esperado in {
			"Chave da NF-e": (formatos.chave(nfes[1]), nfes[1]),
			"Peso da carga (kg)": ("8.500", "8500,00"),
			"CPF ou CNPJ do contratante": ("33.444.555/0001-81", "33444555000181"),
			"CPF do motorista": (formatos.documento(self.ze.cpf), self.ze.cpf),
			"Placa do caminhão": ("CPF1D23", "CPF1D23"),
			"Valor do frete": ("R$ 4.500,00", "4500,00"),
		}.items():
			self.assertEqual(linhas[rotulo], esperado, rotulo)

		cte, mdfe = self.chave("57"), self.chave("58")
		for errado in ((mdfe, mdfe), (cte, cte), ("", mdfe), (cte[:43], mdfe)):
			with self.subTest(errado=errado), self.assertRaisesRegex(frappe.ValidationError, "44 números"):
				self.como(self.ze, nff.guardar_chaves, nota, *errado)
		espacada = " ".join(cte[i : i + 4] for i in range(0, 44, 4))
		lida = self.como(self.ze, nff.guardar_chaves, nota, f"{espacada}\n{self.chave('57', 8)}", mdfe)
		self.assertEqual(lida["situacao"], NA_NFF)
		self.assertEqual(lida["cte_nff_chaves"].split("\n"), [cte, self.chave("57", 8)])
		self.assertTrue(lida["nff"]["dados"])  # os dados continuam à mão
		with self.assertRaisesRegex(frappe.ValidationError, "não muda mais"):
			self.como(self.ze, emissao.salvar, nota=nota, valor_frete=1)
		self.assertEqual(self.como(self.ze, notas.listar, situacao="na_nff")["achadas"], 1)
		self.assertEqual(nff.abertos([frappe.db.get_value("Nota", nota, "emitente")]), 1)
		lida = self.como(self.ze, nff.encerrei, nota)
		self.assertEqual(lida["situacao"], "Encerrada")
		self.assertEqual(nff.abertos([frappe.db.get_value("Nota", nota, "emitente")]), 0)

	def test_chave_errada_ou_cancelada_na_nff_volta_a_nota_para_guardar_outra(self):
		nota = self.nova_nota(self.ze)
		self.como(self.ze, nff.guardar_chaves, nota, self.chave("57"), self.chave("58"))
		lida = self.como(self.ze, nff.refazer, nota)
		self.assertEqual((lida["situacao"], lida["cte_nff_chaves"], lida["mdfe_nff_chave"]), ("Pronta para emitir", None, None))
		self.assertEqual(nff.abertos([frappe.db.get_value("Nota", nota, "emitente")]), 0)
		self.assertEqual(self.como(self.ze, notas.listar, situacao="na_nff")["achadas"], 0)
		self.como(self.ze, emissao.salvar, nota=nota, valor_frete=5000)  # dá para corrigir o que saiu errado
		lida = self.como(self.ze, nff.guardar_chaves, nota, self.chave("57", 9), self.chave("58", 9))
		self.assertEqual((lida["situacao"], lida["cte_nff_chaves"]), (NA_NFF, self.chave("57", 9)))
		self.como(self.ze, nff.encerrei, nota)
		with self.assertRaises(frappe.ValidationError):
			self.como(self.ze, nff.refazer, nota)

	def test_tirar_as_chaves_depois_de_remover_o_caminhao_pede_outro_caminhao(self):
		nota = self.nova_nota(self.ze)
		self.como(self.ze, nff.guardar_chaves, nota, self.chave("57"), self.chave("58"))
		self.como(self.ze, cadastro.remover_veiculo, frappe.db.get_value("Nota", nota, "veiculo"))
		lida = self.como(self.ze, nff.refazer, nota)
		self.assertEqual((lida["situacao"], lida["mdfe_nff_chave"], lida["veiculo"]), ("Rascunho", None, None))

	def test_com_varias_entregas_a_nff_e_uma_vez_por_entrega(self):
		"""Manual da NFF, Módulo Caminhoneiro, p. 19 a 23: cada emissão pede um lugar de carga e um de descarga."""
		lida = self.como(self.ze, emissao.ler, self.nova_nota(self.ze, **duas_cidades_de_mg()))
		self.assertEqual((lida["pendencias"], lida["so_na_nff"], lida["cte_simplificado"]), ([], True, None))
		self.assertIn("2 entregas", " ".join(lida["nff"]["passos"]))
		dados = {r: copia for r, _lido, copia in lida["nff"]["dados"]}
		lidos = {r: lido for r, lido, _copia in lida["nff"]["dados"]}
		self.assertEqual((lidos["Entrega 1: Peso da carga (kg)"], lidos["Entrega 2: Valor do frete"]), ("20.000", "R$ 500,00"))
		self.assertEqual(lidos["Entrega 1: Chave da NF-e"], formatos.chave(NFE_A))
		self.assertEqual(
			[dados[f"Entrega {n}: {r}"] for n in (1, 2) for r in ("Chave da NF-e", "Peso da carga (kg)", "Local de descarregamento", "Valor do frete")],
			[NFE_A, "20000,00", "Uberlândia, MG", "1000,00", NFE_C, "10000,00", "Uberaba, MG", "500,00"],
		)
		self.assertNotIn("Valor do frete", dados)  # o total da viagem não se copia para nenhuma delas

		viagem = duas_cidades_de_mg()
		viagem["entregas"][1].update(nfes=None, peso=None)
		falta = self.como(self.ze, emissao.ler, self.nova_nota(self.ze, **viagem))
		self.assertEqual(falta["pendencias"], ["na entrega 2, a chave da NF-e, a coleta e a descarga (cidade e UF), o peso e o valor do frete"])
		campos = {c["campo"] for c in falta["campos_com_erro"]}
		self.assertLessEqual({"entregas.2.nfes", "entregas.2.peso"}, campos)
		self.assertFalse([c for c in campos if not c.startswith("entregas.2.")])

		mdfes = [self.chave("58"), self.chave("58", 9)]
		with self.assertRaisesRegex(frappe.ValidationError, "2 entregas.*1 chave"):
			self.como(self.ze, nff.guardar_chaves, lida["name"], self.chave("57"), "\n".join(mdfes))
		lida = self.como(self.ze, nff.guardar_chaves, lida["name"], f"{self.chave('57')}\n{self.chave('57', 8)}", "\n".join(mdfes))
		self.assertEqual(lida["mdfe_nff_chave"].split("\n"), mdfes)
		frappe.db.set_value("Nota", lida["name"], "mdfe_nff_em", add_days(now_datetime(), -1))
		frappe.db.commit()  # nosemgrep
		eventos.lembrar_encerrar()
		aviso = frappe.get_last_doc("E-mail Simulado").texto
		self.assertIn(", ".join(formatos.chave(m) for m in mdfes), aviso)  # o lembrete traz as duas, separadas
		self.assertEqual(self.como(self.ze, nff.encerrei, lida["name"])["situacao"], "Encerrada")

	def test_falta_so_o_que_o_aplicativo_do_governo_pergunta(self):
		nota = self.nova_nota(self.ze, ciot="", ciot_documento="", ncm="", valor_frete=0)
		lida = self.como(self.ze, emissao.ler, nota)
		self.assertEqual(lida["pendencias"], ["o valor do frete"])
		self.assertIsNone(lida["nff"])
		with self.assertRaisesRegex(frappe.ValidationError, "o valor do frete"):
			self.como(self.ze, nff.guardar_chaves, nota, self.chave("57"), self.chave("58"))

	def test_quem_tem_cnpj_nao_marca_a_nota_como_feita_na_nff(self):
		nota = self.nova_nota()
		self.assertFalse(self.como(self.eu, emissao.ler, nota)["so_na_nff"])
		with self.assertRaisesRegex(frappe.ValidationError, "não é para fazer"):
			self.como(self.eu, nff.guardar_chaves, nota, self.chave("57"), self.chave("58"))

	def test_lembra_de_encerrar_o_mdfe_feito_na_nff(self):
		nota = self.nova_nota(self.ze)
		self.como(self.ze, nff.guardar_chaves, nota, self.chave("57"), self.chave("58"))
		frappe.db.set_value("Nota", nota, "mdfe_nff_em", add_days(now_datetime(), -1))
		frappe.db.commit()  # nosemgrep
		eventos.lembrar_encerrar()
		self.assertTrue(frappe.db.exists("Evento de Auditoria", {"acao": eventos.LEMBRETE, "referencia_nome": nota}))

	def test_pronto_sem_certificado_e_sem_vinculo(self):
		pronto = self.como(self.ze, prontidao.posso_emitir)
		self.assertEqual((pronto["pode"], pronto["falta"], pronto["so_cpf"]), (True, [], True))

	# --- na cidade, a NFS-e ---

	def test_com_as_chaves_desligadas_a_nfse_nao_sai(self):
		nota = self.nova_nota(self.ze, **na_cidade())
		self.endereco_do_emitente()
		emitente = frappe.db.get_value("Nota", nota, "emitente")
		self.assertEqual(emissao.aviso_da_cidade(emitente, "5208707"), {"aviso": caminho.SEM_NFSE})
		with self.assertRaisesRegex(frappe.ValidationError, "ainda não sai por este app"):
			caminho.do(emitente).conferir()

	def test_a_nfse_sai_com_o_ecpf_dele(self):
		self.config(nfse_ecpf_ativa=1)
		self.como(self.ze, certificado.enviar, self.ecpf(), SENHA, self.ze.navegador.publica(), PIN)
		nota = self.nova_nota(self.ze, **na_cidade())
		self.assertRegex("; ".join(self.como(self.ze, emissao.ler, nota)["pendencias"]), "inscrição municipal")
		self.endereco_do_emitente()

		self.emitir(nota, self.ze)
		self.como(self.ze, emissao.processar, nota)

		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		dps = next(d for d in doc.documentos if d.tipo == "NFS-e").xml.encode()
		verificar(dps, certificado.carregar(doc.emitente, "teste")[1])
		prest = etree.fromstring(dps)[0].find("{*}prest")
		lido = [prest.findtext(f"{{*}}{c}") for c in ("CPF", "IM", "regTrib/{*}opSimpNac")]
		self.assertEqual(lido, [self.ze.cpf, "445566", "1"])
		self.assertFalse(frappe.db.exists("Assinatura", {"emitente": doc.emitente}))  # o preço deste caminho não foi decidido
		self.assertIsNone(self.como(self.ze, emissao.ler, nota)["passo_a_passo_procuracao"])

	def test_a_procuracao_so_liga_com_tudo_e_a_nfse_sai_pela_operadora(self):
		config = frappe.get_doc(CONFIG)
		config.nfse_procuracao_ativa = 1
		with self.assertRaisesRegex(frappe.ValidationError, "CNPJ da operadora.*termo.*e-CNPJ A1"):
			config._conferir_procuracao()
		self.config(operadora_cnpj=CNPJ_OPERADORA, termo_procuracao_revisto=1)
		pfx = gerar_a1(CNPJ_OPERADORA, SENHA, "OPERADORA FICTICIA", cpf="12345678909")
		enviar_a1("operadora", base64.b64encode(pfx).decode(), SENHA)
		config = frappe.get_doc(CONFIG)
		config.nfse_procuracao_ativa = 1
		config._conferir_procuracao()
		self.config(nfse_procuracao_ativa=1)

		nota = self.nova_nota(self.ze, **na_cidade())
		self.endereco_do_emitente()
		passo = self.como(self.ze, emissao.ler, nota)["passo_a_passo_procuracao"]
		self.assertEqual((passo["cnpj"], passo["pela_cnta"]), (CNPJ_OPERADORA, False))
		self.como(self.ze, aparelho.emitir_por_este, self.ze.navegador.publica())  # não há arquivo para enviar
		frappe.db.commit()  # nosemgrep

		self.emitir(nota, self.ze)
		self.como(self.ze, emissao.processar, nota)

		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(doc.situacao, "Autorizada", doc.motivo_situacao)
		dps = next(d for d in doc.documentos if d.tipo == "NFS-e").xml.encode()
		verificar(dps, carregar_a1("operadora")[1])
		self.assertEqual(etree.fromstring(dps)[0].findtext("{*}prest/{*}CPF"), self.ze.cpf)

	def test_o_autonomo_com_cpf_nao_passa_por_mei_na_cidade(self):
		"""E0039: só o Simples, do CNPJ, dispensa a cidade de liberar o Emissor Nacional."""
		pedidos = []

		class Emissor:
			def no_convenio(self, emitente, municipio, simples):
				pedidos.append(simples)
				return True

		self.config(nfse_ecpf_ativa=1)
		nota = self.nova_nota(self.ze, **na_cidade())
		with self.trocar_emissor(Emissor()):
			nfse.fora_do_emissor(frappe.db.get_value("Nota", nota, "emitente"), "5208707")
		self.assertEqual(pedidos, [False])

	def trocar_emissor(self, emissor):
		from unittest.mock import patch

		return patch.object(nfse.adaptadores, "adaptador", return_value=emissor)

	def test_a_tela_sabe_como_a_nfse_sai_e_o_endereco_salva_antes_da_primeira_nota(self):
		def lido():
			return self.como(self.ze, cadastro.meu_cadastro)["nfse_do_cpf"]

		self.assertIsNone(lido())
		self.config(nfse_procuracao_ativa=1)
		self.assertEqual(lido(), "procuração")
		self.config(nfse_ecpf_ativa=1)
		self.assertEqual(lido(), "certificado")
		salvo = self.como(self.ze, certificado.salvar_emitente, inscricao_municipal="998877", serie_cte=5)
		self.assertEqual(salvo["emitente"]["inscricao_municipal"], "998877")
		self.assertNotEqual(salvo["emitente"].get("serie_cte"), 5)  # a série não é de quem só tem CPF

	def test_quem_manda_o_a1_do_cnpj_passa_a_emitir_com_ele_e_o_regime_digitado_fica(self):
		self.endereco_do_emitente()  # já tem o Emitente do CPF
		nota = self.nova_nota(self.ze)
		self.assertTrue(self.como(self.ze, emissao.ler, nota)["so_na_nff"])
		cnpj = gerar_cnpj()
		a1 = base64.b64encode(gerar_a1(cnpj, SENHA, "ZE TRANSPORTES FICTICIA", cpf=self.ze.cpf)).decode()
		enviado = self.como(self.ze, certificado.enviar, a1, SENHA, self.ze.navegador.publica())
		self.assertEqual((enviado["emitente"]["cnpj"], enviado["certificado"]["situacao"]), (cnpj, "Ativo"))
		salvo = self.como(self.ze, certificado.salvar_emitente, regime="1", inscricao_estadual="123456789")["emitente"]
		self.assertEqual((salvo["regime"], salvo["inscricao_estadual"]), ("1", "123456789"))
		self.assertEqual(self.como(self.ze, cadastro.meu_cadastro)["caminhoneiro"]["caminho"], "Certificado próprio")
		self.assertFalse(self.como(self.ze, emissao.ler, nota)["so_na_nff"])  # a Nota aberta também sai pelo CNPJ
		self.assertEqual(frappe.db.get_value("Emitente", frappe.db.get_value("Nota", nota, "emitente"), "cnpj"), cnpj)
