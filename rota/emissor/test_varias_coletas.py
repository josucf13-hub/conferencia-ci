"""Várias NF-e, coletas e entregas na mesma Nota (#57), no Simulado: MariaDB de verdade, XML nos XSD oficiais,
assinatura com o A1 fictício e os simuladores dos autorizadores. Pesquisa em pesquisa/varias-coletas.md.
"""

from unittest.mock import patch

import frappe
from lxml import etree

from rota.emissor import ciot, dfe, emissao, eventos, notas, test_eventos
from rota.emissor.test_emissao import Emissao, endereco, nota_completa
from rota.nucleo import adaptadores, aparelho, cadastro

VENDEDOR_A, VENDEDOR_B = "33444555000181", "11222333000181"
COMPRADOR_MG, COMPRADOR_SP = "44555666000181", "22333444000181"
NFE_A = "52261233444555000181550010000012371000012376"
NFE_B = "52261211222333000181550010000004561000004561"
UBERLANDIA = {"descarga_cod_mun": "3170206", "descarga_municipio": "Uberlândia", "descarga_uf": "MG", "cep_descarga": "38400000"}
CAMPINAS = {"descarga_cod_mun": "3509502", "descarga_municipio": "Campinas", "descarga_uf": "SP", "cep_descarga": "13010000"}
GOIANIA = {"coleta_cod_mun": "5208707", "coleta_municipio": "Goiânia", "coleta_uf": "GO", "cep_coleta": "74000000"}
ANAPOLIS = {"coleta_cod_mun": "5201108", "coleta_municipio": "Anápolis", "coleta_uf": "GO", "cep_coleta": "75000000"}


def parte(papel, documento, nome, *local):
	return {"papel": papel, "documento": documento, "ie": "102233446", "nome": nome, **endereco(*local)}


def entrega(remetente, destinatario, nfe, descarga, peso, km, **mudancas):
	return {
		"remetente": remetente, "destinatario": destinatario, "nfes": nfe, **GOIANIA, **descarga,
		"peso": peso, "valor_carga": 20000, "distancia_km": km, **mudancas,
	}  # fmt: skip


DOIS_NUMEROS = "AVERB456\nAVERB457"  # um por CT-e, para a emissão não parar na pergunta da averbação


def duas_danfe_para_mg():
	"""Dois vendedores de Goiânia, o mesmo comprador em Uberlândia."""
	return {
		"averbacao": DOIS_NUMEROS,
		"participantes": [
			parte("Remetente", VENDEDOR_A, "VENDEDOR A"),
			parte("Remetente", VENDEDOR_B, "VENDEDOR B"),
			parte("Destinatário", COMPRADOR_MG, "COMPRADOR MG", "3170206", "Uberlândia", "MG", "38400000"),
		],
		"entregas": [
			entrega(VENDEDOR_A, COMPRADOR_MG, NFE_A, UBERLANDIA, 20000, 350),
			entrega(VENDEDOR_B, COMPRADOR_MG, NFE_B, UBERLANDIA, 10000, 350),
		],
	}


def goiania_para_uberlandia_e_campinas():
	return {
		"averbacao": DOIS_NUMEROS,
		"participantes": [
			parte("Remetente", VENDEDOR_A, "VENDEDOR A"),
			parte("Destinatário", COMPRADOR_MG, "COMPRADOR MG", "3170206", "Uberlândia", "MG", "38400000"),
			parte("Destinatário", COMPRADOR_SP, "COMPRADOR SP", "3509502", "Campinas", "SP", "13010000"),
		],
		"entregas": [
			entrega(VENDEDOR_A, COMPRADOR_MG, NFE_A, UBERLANDIA, 16000, 350),
			entrega(VENDEDOR_A, COMPRADOR_SP, None, CAMPINAS, 16000, 900),
		],
		"percurso": "MG",
		"declaracao": "Soja em grãos sem NF-e",
	}


def goiania_e_depois_anapolis_para_campinas():
	"""A revisão de 24/12/2026: o caminhão roda carregado entre as duas coletas."""
	return {
		"averbacao": DOIS_NUMEROS,
		"participantes": [
			parte("Remetente", VENDEDOR_A, "VENDEDOR A"),
			parte("Remetente", VENDEDOR_B, "VENDEDOR B", "5201108", "Anápolis", "GO", "75000000"),
			parte("Destinatário", COMPRADOR_SP, "COMPRADOR SP", "3509502", "Campinas", "SP", "13010000"),
		],
		"entregas": [
			entrega(VENDEDOR_A, COMPRADOR_SP, NFE_A, CAMPINAS, 20000, 900),
			entrega(VENDEDOR_B, COMPRADOR_SP, NFE_B, CAMPINAS, 10000, 850, **ANAPOLIS),
		],
		"percurso": "MG",
	}


UBERABA = {"descarga_cod_mun": "3170107", "descarga_municipio": "Uberaba", "descarga_uf": "MG", "cep_descarga": "38010000"}
TRES_LAGOAS = {"descarga_cod_mun": "5008305", "descarga_municipio": "Três Lagoas", "descarga_uf": "MS", "cep_descarga": "79600000"}
OUTRO_MG = "55666777000181"
NFE_C = "52261233444555000181550010000012351000012355"


def duas_cidades_de_mg(**mudancas):
	"""Um vendedor de Goiânia, que paga o frete, para um comprador em Uberlândia e outro em Uberaba."""
	return {
		"averbacao": DOIS_NUMEROS, "toma": "0", "valor_frete": 1500, "participantes": [
			parte("Remetente", VENDEDOR_A, "VENDEDOR A"),
			parte("Destinatário", COMPRADOR_MG, "COMPRADOR MG", "3170206", "Uberlândia", "MG", "38400000"),
			parte("Destinatário", OUTRO_MG, "OUTRO COMPRADOR MG", "3170107", "Uberaba", "MG", "38010000"),
		],
		"entregas": [
			entrega(VENDEDOR_A, COMPRADOR_MG, NFE_A, UBERLANDIA, 20000, 350), entrega(VENDEDOR_A, OUTRO_MG, NFE_C, UBERABA, 10000, 350),
		], **mudancas,
	}  # fmt: skip


def dois_compradores_em_uberlandia(**mudancas):
	"""Entre estados, com tudo descarregando na mesma cidade: cabe no CT-e Simplificado."""
	return _mudar_descargas(duas_cidades_de_mg(**mudancas), UBERLANDIA, UBERLANDIA)


def duas_cidades_de_goias(**mudancas):
	"""Dentro do estado, em duas cidades: também cabe no CT-e Simplificado."""
	return _mudar_descargas(
		duas_cidades_de_mg(**mudancas),
		{"descarga_cod_mun": "5201108", "descarga_municipio": "Anápolis", "descarga_uf": "GO", "cep_descarga": "75000000"},
		{"descarga_cod_mun": "5218805", "descarga_municipio": "Rio Verde", "descarga_uf": "GO", "cep_descarga": "75900000"},
	)


def _mudar_descargas(viagem, *cidades):
	for linha, comprador, cidade in zip(viagem["entregas"], viagem["participantes"][1:], cidades, strict=True):
		linha.update(cidade)
		comprador.update({"cod_mun": cidade["descarga_cod_mun"], "municipio": cidade["descarga_municipio"], "uf": cidade["descarga_uf"], "cep": cidade["cep_descarga"]})
	return viagem


class TestVariasColetas(Emissao):
	pedir = test_eventos.TestEventos.pedir

	def salvar(self, **mudancas):
		return self.como(self.eu, emissao.salvar, **nota_completa(**mudancas))

	def test_o_mesmo_par_no_mesmo_lugar_junta_as_nfe_e_noutra_cidade_sai_outro_cte(self):
		dados = duas_danfe_para_mg()
		linha, _outra = dados["entregas"]
		dados["participantes"] = [dados["participantes"][0], dados["participantes"][2]]
		dados["entregas"] = [linha, {**linha, "nfes": NFE_B, "peso": 5000}, {**linha, **ANAPOLIS, "nfes": None, "peso": 5000, "valor_carga": 1000}]
		nota = self.salvar(**dados, declaracao="Arroz em sacas")
		self.assertEqual(nota["pendencias"], [])
		feita = frappe.get_doc("Nota", nota["name"])
		self.assertEqual([(e.idx, e.coleta_municipio, e.nfes, e.peso, e.valor_carga) for e in feita.entregas], [
			(1, "Goiânia", f"{NFE_A},{NFE_B}", 25000, 40000), (2, "Anápolis", None, 5000, 1000),
		])  # fmt: skip
		self.assertEqual(sum(e.valor_frete for e in feita.entregas), feita.valor_frete)

	def xml(self, documento):
		raiz = etree.fromstring(documento.xml.encode())
		dfe.validar(raiz, dfe.CTE if documento.tipo == "CT-e" else dfe.MDFE)  # XSD oficial
		return raiz

	def test_o_ncm_so_faz_falta_no_mdfe_de_um_documento(self):
		# MOC do MDF-e, F55a (301): "possuir apenas um DF-e transportado".
		self.assertIn("NCM", str(self.salvar(ncm="")["pendencias"]))
		self.assertIn("NCM", str(self.salvar(**goiania_para_uberlandia_e_campinas(), ncm="")["pendencias"]))  # um MDF-e por estado
		lida = self.salvar(**duas_danfe_para_mg(), ncm="")
		self.assertEqual(lida["pendencias"], [])
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(lida["name"])
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)

	def test_duas_danfe_de_vendedores_diferentes_para_o_mesmo_estado_geram_2_cte_e_1_mdfe(self):
		lida = self.salvar(**duas_danfe_para_mg())
		self.assertEqual(lida["pendencias"], [])
		self.assertEqual(lida["previstos"], "Vão sair 2 CT-e e 1 MDF-e.")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(lida["name"])

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		ctes = [d for d in nota.documentos if d.tipo == "CT-e"]
		mdfes = [d for d in nota.documentos if d.tipo == "MDF-e"]
		self.assertEqual((len(ctes), len(mdfes)), (2, 1))
		ns = {"c": dfe.CTE["ns"]}
		remetentes = [self.xml(c).findtext(".//c:rem/c:CNPJ", namespaces=ns) for c in ctes]
		self.assertEqual(remetentes, [VENDEDOR_A, VENDEDOR_B])
		fretes = [self.xml(c).findtext(".//c:vTPrest", namespaces=ns) for c in ctes]
		self.assertEqual(fretes, ["1000.00", "500.00"])  # 20 t e 10 t, mesma distância
		ns = {"m": dfe.MDFE["ns"]}
		raiz = self.xml(mdfes[0])
		self.assertEqual(raiz.findtext(".//m:tot/m:qCTe", namespaces=ns), "2")
		self.assertEqual(raiz.findtext(".//m:tot/m:qCarga", namespaces=ns), "30000.0000")
		self.assertEqual(len(raiz.findall(".//m:infMunDescarga", ns)), 1)
		self.assertEqual(
			[c.text for c in raiz.findall(".//m:infMunDescarga/m:infCTe/m:chCTe", ns)], [c.chave for c in ctes]
		)
		self.assertIsNone(raiz.find(".//m:infLotacao", ns))  # só com um DF-e (regra F55)

	def test_goiania_para_uberlandia_e_campinas_gera_2_cte_2_mdfe_e_usa_1_ciot(self):
		lida = self.salvar(**goiania_para_uberlandia_e_campinas())
		self.assertEqual(lida["pendencias"], [])
		self.assertIn("Vão sair 2 CT-e e 2 MDF-e.", lida["previstos"])
		adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 611")  # o primeiro MDF-e volta
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(lida["name"])
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertTrue(nota.motivo_situacao.startswith("MDF-e da descarga em MG: "), nota.motivo_situacao)
		nota = self.emitir_e_processar(nota.name)  # reenviar não duplica os CT-e autorizados

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		ctes = [d for d in nota.documentos if d.tipo == "CT-e"]
		mdfes = [d for d in nota.documentos if d.tipo == "MDF-e"]
		self.assertEqual((len(ctes), len(mdfes)), (2, 2))
		self.assertEqual([d.situacao for d in nota.documentos], ["Autorizado"] * 4)
		ns = {"m": dfe.MDFE["ns"]}
		mg, sp = (self.xml(m) for m in mdfes)
		self.assertEqual([r.findtext(".//m:ide/m:UFFim", namespaces=ns) for r in (mg, sp)], ["MG", "SP"])
		self.assertEqual([r.findtext(".//m:ide/m:UFIni", namespaces=ns) for r in (mg, sp)], ["GO", "GO"])
		self.assertEqual([u.text for u in mg.findall(".//m:infPercurso/m:UFPer", ns)], [])
		self.assertEqual([u.text for u in sp.findall(".//m:infPercurso/m:UFPer", ns)], ["MG"])
		self.assertEqual([r.findtext(".//m:infCIOT/m:CIOT", namespaces=ns) for r in (mg, sp)], ["123456789012"] * 2)
		self.assertEqual(sp.findtext(".//m:infMunDescarga/m:xMunDescarga", namespaces=ns), "Campinas")
		self.assertEqual(sp.findtext(".//m:infCTe/m:chCTe", namespaces=ns), ctes[1].chave)
		self.assertIsNotNone(sp.find(".//m:infLotacao", ns))  # um CT-e só neste MDF-e
		ns = {"c": dfe.CTE["ns"]}
		self.assertEqual(self.xml(ctes[1]).findtext(".//c:ide/c:UFFim", namespaces=ns), "SP")

		nota = self.pedir(nota.name, "Encerrar", chave=mdfes[0].chave)  # descarregou em Uberlândia
		self.assertEqual(nota.situacao, "Autorizada")
		evento = etree.fromstring(nota.eventos[-1].xml.encode())
		self.assertEqual(evento.findtext(".//{*}cMun"), "3170206")
		nota = self.pedir(nota.name, "Encerrar")
		self.assertEqual(nota.situacao, "Encerrada")
		self.assertEqual(etree.fromstring(nota.eventos[-1].xml.encode()).findtext(".//{*}cMun"), "3509502")

	def test_a_lista_mostra_quem_manda_da_cidade_de_origem_e_nao_o_primeiro_da_tabela(self):
		dados = goiania_e_depois_anapolis_para_campinas()
		da_origem = next(p["nome"] for p in dados["participantes"] if p["documento"] == dados["entregas"][0]["remetente"])
		dados["participantes"].reverse()
		nota = self.salvar(**dados)["name"]
		for lida in (self.como(self.eu, notas.da_nota, nota), self.como(self.eu, notas.listar)["notas"][0]):
			self.assertEqual((lida["origem_municipio"], lida["remetente"]), ("Goiânia", da_origem))

	def test_a_entrega_sem_nfe_e_sem_descricao_nao_emite_e_a_tela_sabe_o_campo(self):
		viagem = goiania_para_uberlandia_e_campinas()  # a segunda vai sem NF-e
		lida = self.salvar(**{**viagem, "declaracao": None})
		self.assertEqual(lida["pendencias"], ["na entrega 2, a NF-e ou a descrição do que vai na carga"])
		self.assertEqual([c["campo"] for c in lida["campos_com_erro"]], ["entregas.2.nfes"])
		with self.assertRaisesRegex(frappe.ValidationError, "na entrega 2, a NF-e"):
			self.emitir(lida["name"])
		self.assertEqual(self.como(self.eu, emissao.salvar, lida["name"], declaracao="Mudança")["pendencias"], [])
		as_duas_sem = self.salvar(**{**viagem, "declaracao": None, "entregas": [{**e, "nfes": None} for e in viagem["entregas"]]})
		self.assertEqual([c["campo"] for c in as_duas_sem["campos_com_erro"]], ["entregas.1.nfes", "entregas.2.nfes"])

	def test_se_um_dos_cte_nao_monta_nenhum_sai_nem_gasta_numero(self):
		lida = self.salvar(**goiania_para_uberlandia_e_campinas())
		montar = emissao.MONTAR["CT-e"][0]

		def quebra_o_segundo(d):
			return montar({**d, "declaracao": None} if not d["nfes"] else d)

		ultimo = frappe.db.get_value("Emitente", self.emitente().name, "ultimo_numero_cte")
		usos = frappe.db.count("Evento de Auditoria", {"acao": "Certificado usado"})
		with patch.dict(emissao.MONTAR, {"CT-e": (quebra_o_segundo, dfe.validar)}), patch.object(ciot, "obter", return_value=None) as obter:
			nota = self.emitir_e_processar(lida["name"])
		self.assertEqual((nota.situacao, nota.motivo_codigo, nota.documentos), ("Pronta para emitir", "Não saiu", []))
		self.assertTrue(nota.motivo_situacao.startswith("CT-e da entrega 2:"), nota.motivo_situacao)
		obter.assert_not_called()  # o CIOT não é declarado para uma viagem que não sai
		self.assertEqual(frappe.db.get_value("Emitente", self.emitente().name, "ultimo_numero_cte"), ultimo)
		self.assertEqual(frappe.db.count("Evento de Auditoria", {"acao": "Certificado usado"}), usos)

		nota = self.emitir_e_processar(nota.name)  # com os dois certos, a prova não muda o que sai
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		ctes = [d for d in nota.documentos if d.tipo == "CT-e"]
		self.assertEqual([d.numero for d in ctes], [(ultimo or 0) + 1, (ultimo or 0) + 2])
		for d in ctes:
			xml = self.xml(d)
			self.assertEqual(xml.find(".//{*}infCte").get("Id"), f"CTe{d.chave}")
			self.assertEqual(xml.findtext(".//{*}dhEmi")[:19], d.emissao.isoformat())

	def test_o_segundo_cte_que_nao_sai_deixa_corrigir_so_a_entrega_dele(self):
		"""O certificado, o imposto ou a rede de dentro podem falhar depois do primeiro CT-e autorizado."""
		fixture = goiania_para_uberlandia_e_campinas()
		lida = self.salvar(**fixture)
		gerar = emissao._gerar

		def so_o_primeiro(doc, documento):
			if documento.grupo == "2":
				raise frappe.ValidationError("O certificado não abriu.")
			return gerar(doc, documento)

		with patch.object(emissao, "_gerar", so_o_primeiro):
			nota = self.emitir_e_processar(lida["name"])
		self.assertEqual((nota.situacao, nota.motivo_codigo), ("Rejeitada", "Não saiu"), nota.motivo_situacao)
		self.assertEqual([(d.grupo, d.situacao) for d in nota.documentos], [("1", "Autorizado"), ("2", "Reservado")])
		lida = self.como(self.eu, emissao.ler, nota.name)
		self.assertEqual((lida["ctes_que_faltam"], lida["o_que_resolve"]), (["2"], {"tipo": "emitir"}))

		self.assertTrue(self.como(self.eu, notas.listar)["notas"][0]["falta_cte"])
		self.assertEqual(lida["previstos"], "Falta sair o CT-e da entrega 2. O que já saiu não é reenviado.")
		# Quem paga é um só para a Nota, e já foi no primeiro CT-e: a troca é recusada, não esquecida calada.
		outro = "3" if nota.toma != "3" else "0"
		with self.assertRaisesRegex(frappe.ValidationError, "Quem paga o frete já foi no CT-e"):
			self.como(self.eu, emissao.salvar, nota.name, toma=outro)

		entregas = [{c: e.get(c) for c in (*fixture["entregas"][0], "valor_frete")} for e in nota.entregas]
		entregas[1]["peso"] = 12000
		self.como(self.eu, emissao.salvar, nota.name, entregas=entregas, declaracao="Milho em grãos", peso=1)
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.numero for d in nota.documentos if d.tipo == "CT-e"], [lida["documentos"][0]["numero"], lida["documentos"][1]["numero"]])
		self.assertEqual(self.xml(nota.documentos[1]).findtext(".//{*}descOutros"), "Milho em grãos")
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["ctes_que_faltam"], [])

	def test_a_descricao_que_ja_foi_num_cte_nao_muda(self):
		viagem = goiania_para_uberlandia_e_campinas()
		viagem["entregas"][0]["nfes"], viagem["entregas"][1]["nfes"] = None, NFE_A
		lida = self.salvar(**viagem)
		enviar = emissao._enviar

		def recusa_o_segundo(doc, documento):
			if documento.grupo == "2":
				adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
			return enviar(doc, documento)

		with patch.object(emissao, "_enviar", recusa_o_segundo):
			nota = self.emitir_e_processar(lida["name"])
		self.assertEqual(nota.situacao, "Rejeitada", nota.motivo_situacao)
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["ctes_que_faltam"], ["2"])
		self.como(self.eu, emissao.salvar, nota.name, declaracao="Outra carga")
		self.assertEqual(frappe.db.get_value("Nota", nota.name, "declaracao"), "Soja em grãos sem NF-e")

	def test_a_soma_dos_cte_e_igual_ao_valor_combinado(self):
		dados = duas_danfe_para_mg()
		dados["participantes"].append(parte("Destinatário", COMPRADOR_SP, "COMPRADOR SP", "3509502", "Campinas", "SP", "13010000"))
		dados["entregas"] = [
			entrega(VENDEDOR_A, COMPRADOR_MG, NFE_A, UBERLANDIA, 10000, 300),
			entrega(VENDEDOR_B, COMPRADOR_MG, NFE_B, UBERLANDIA, 10000, 300),
			entrega(VENDEDOR_A, COMPRADOR_SP, None, CAMPINAS, 10000, 300),
		]

		lida = self.salvar(valor_frete=1000, percurso="MG", **dados)

		fretes = [e["valor_frete"] for e in lida["entregas"]]
		self.assertEqual(fretes, [333.33, 333.33, 333.34])  # os centavos no último
		self.assertEqual(sum(round(f * 100) for f in fretes), 100000)
		self.assertIn("Peso (kg) vezes distância (km)", lida["criterio_frete"])

	def test_ajustar_o_valor_sem_motivo_nao_passa(self):
		lida = self.salvar(**duas_danfe_para_mg())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		entregas = lida["entregas"]
		entregas[0]["valor_frete"] = 900

		with self.assertRaisesRegex(frappe.ValidationError, "escreva o motivo"):
			self.como(self.eu, emissao.salvar, nota=lida["name"], entregas=entregas)
		frappe.db.rollback()

		entregas[0]["ajuste_motivo"] = "Descarga com chapa paga pelo vendedor A"
		lida = self.como(self.eu, emissao.salvar, nota=lida["name"], entregas=entregas)
		self.assertEqual([e["valor_frete"] for e in lida["entregas"]], [900, 600])
		self.assertIn("entrega 1 ajustada: Descarga com chapa", lida["criterio_frete"])

	def test_sp_para_ba_o_percurso_vem_pela_menor_rota_e_o_errado_nao_emite(self):
		sp_para_ba = {"origem_municipio": "São Paulo", "origem_uf": "SP", "destino_municipio": "Salvador", "destino_uf": "BA"}
		lida = self.salvar(**sp_para_ba)
		self.assertEqual(lida["percurso"], "MG")
		self.assertFalse([p for p in lida["pendencias"] if "percurso" in p], lida["pendencias"])

		lida = self.como(self.eu, emissao.salvar, nota=lida["name"], percurso="RJ")  # a pessoa corrigiu errado
		self.assertIn("o percurso de SP a BA, na ordem dos estados por onde o caminhão passa: RJ não faz divisa com BA", lida["pendencias"])
		with self.assertRaisesRegex(frappe.ValidationError, "percurso"):
			self.emitir(lida["name"])

	def test_sao_paulo_com_entrega_em_minas_e_no_rio_sai_sem_perguntar_o_percurso_nem_a_distancia(self):
		dados = duas_cidades_de_mg()
		_mudar_descargas(
			dados,
			{"descarga_cod_mun": "3106200", "descarga_municipio": "Belo Horizonte", "descarga_uf": "MG", "cep_descarga": "30110000"},
			{"descarga_cod_mun": "3304557", "descarga_municipio": "Rio de Janeiro", "descarga_uf": "RJ", "cep_descarga": "20040000"},
		)
		for linha in dados["entregas"]:
			linha.update(coleta_cod_mun="3550308", coleta_municipio="São Paulo", coleta_uf="SP", cep_coleta="01001000", distancia_km=None)
		lida = self.salvar(**dados, percurso="", distancia_km=None)
		self.assertEqual((lida["percurso"], lida["pendencias"]), ("MG", []))
		self.assertEqual([e["valor_frete"] for e in lida["entregas"]], [1000, 500])  # 20 t e 10 t
		self.assertNotIn("distância", lida["criterio_frete"])

		nota = self.emitir_e_processar(lida["name"])
		self.assertEqual([(d.tipo, d.situacao) for d in nota.documentos], [("CT-e", "Autorizado")] * 2 + [("MDF-e", "Autorizado")] * 2)
		ns = {"m": dfe.MDFE["ns"]}
		por_uf = {x.findtext(".//m:ide/m:UFFim", namespaces=ns): [u.text for u in x.findall(".//m:infPercurso/m:UFPer", ns)] for x in (self.xml(d) for d in nota.documentos[2:])}
		self.assertEqual(por_uf, {"MG": [], "RJ": ["MG"]})

	def test_ultima_entrega_num_estado_do_meio_do_caminho_diz_a_ida_e_a_volta(self):
		# F90 (663): as divisas na ordem. O MDF-e de SC leva o RS, por onde a carga passa antes de voltar.
		dados = duas_cidades_de_mg()
		_mudar_descargas(
			dados,
			{"descarga_cod_mun": "4314902", "descarga_municipio": "Porto Alegre", "descarga_uf": "RS", "cep_descarga": "90010000"},
			{"descarga_cod_mun": "4205407", "descarga_municipio": "Florianópolis", "descarga_uf": "SC", "cep_descarga": "88010000"},
		)
		for linha in dados["entregas"]:
			linha.update(coleta_cod_mun="3550308", coleta_municipio="São Paulo", coleta_uf="SP", cep_coleta="01001000")
		lida = self.salvar(**dados, percurso="")
		self.assertEqual((lida["percurso"], lida["pendencias"]), ("PR, SC, RS", []))

		nota = self.emitir_e_processar(lida["name"])
		self.assertEqual([(d.tipo, d.situacao) for d in nota.documentos], [("CT-e", "Autorizado")] * 2 + [("MDF-e", "Autorizado")] * 2)
		ns = {"m": dfe.MDFE["ns"]}
		por_uf = {x.findtext(".//m:ide/m:UFFim", namespaces=ns): [u.text for u in x.findall(".//m:infPercurso/m:UFPer", ns)] for x in (self.xml(d) for d in nota.documentos[2:])}
		self.assertEqual(por_uf, {"RS": ["PR", "SC"], "SC": ["PR", "SC", "RS"]})

	def test_o_percurso_sugerido_acompanha_a_entrega_nova_e_a_falta_diz_so_o_que_falta(self):
		dados = duas_cidades_de_mg()
		lida = self.salvar(**dados)
		self.assertFalse(lida["percurso"])  # Goiás e Minas fazem divisa
		dados["entregas"][1].update(descarga_cod_mun="2927408", descarga_municipio="Salvador", descarga_uf="BA", cep_descarga="40010000", peso=None)
		lida = self.salvar(**dados, nota=lida["name"])
		self.assertEqual(lida["percurso"], "MG")
		self.assertIn("na entrega 2, o peso", lida["pendencias"])

	def test_a_menor_rota_so_passa_por_estados_vizinhos(self):
		for origem in dfe.DIVISAS:
			for destino in dfe.DIVISAS:
				rota = [origem, *dfe.menor_percurso(origem, destino), destino]
				self.assertIsNone(dfe.sem_divisa(rota), rota)
		self.assertEqual(dfe.menor_percurso("SP", "MG"), [])

	def test_cavalo_mecanico_sem_reboque_nao_emite(self):
		frappe.db.set_value("Veiculo", {"placa": "ABC1D23"}, "tp_rod", "03")
		frappe.db.commit()  # nosemgrep

		lida = self.salvar()
		self.assertIn("o reboque: cavalo mecânico sem reboque não sai no MDF-e (rejeição 523 da SEFAZ)", lida["pendencias"])
		with self.assertRaisesRegex(frappe.ValidationError, "cavalo"):
			self.emitir(lida["name"])

	def test_coletas_em_estados_diferentes_e_entrega_na_cidade_pedem_outra_nota(self):
		dados = duas_danfe_para_mg()
		dados["entregas"][1].update(coleta_cod_mun="3550308", coleta_municipio="São Paulo", coleta_uf="SP")
		frappe.db.set_single_value(adaptadores.CONFIG, "ambiente", "Produção")
		try:  # o MDF-e com CT-e iniciado em outra UF espera o teste em homologação (#57)
			pendencias = " ".join(self.salvar(**dados)["pendencias"])
		finally:
			frappe.db.set_single_value(adaptadores.CONFIG, "ambiente", "Simulado")
		self.assertIn("as coletas num estado só", pendencias)
		self.assertIn("homologação", pendencias)

		dados = duas_danfe_para_mg()
		dados["entregas"][1].update(
			descarga_cod_mun="5208707", descarga_municipio="Goiânia", descarga_uf="GO", cep_descarga="74000000"
		)  # fmt: skip
		pendencias = " ".join(self.salvar(**dados)["pendencias"])
		self.assertIn("a entrega dentro da cidade da coleta numa Nota e as de fora em outra", pendencias)

	# --- averbação: menos números do que CT-e pergunta, e não barra ---

	def emitir_valendo_para_todos(self, nota):
		assinatura = lambda: self.eu.navegador.assinar(aparelho.desafio()["desafio"], "Emitir", nota)  # noqa: E731
		self.como(self.eu, lambda: emissao.emitir_assinado(nota, assinatura(), 1))
		self.como(self.eu, emissao.processar, nota)
		return frappe.get_doc("Nota", nota)

	def completar(self, nota, averbacao, vale=0):
		assinatura = lambda: self.eu.navegador.assinar(aparelho.desafio()["desafio"], "Emitir", nota)  # noqa: E731
		self.como(self.eu, lambda: emissao._completar_averbacao(nota, averbacao, assinatura(), vale))
		self.como(self.eu, emissao.processar, nota)
		return frappe.get_doc("Nota", nota)

	def averbacoes_do_mdfe(self, nota):
		mdfe = next(d for d in reversed(nota.documentos) if d.tipo == "MDF-e" and d.situacao == "Autorizado")
		return [n.text for n in self.xml(mdfe).findall(".//{*}nAver")]

	def test_dois_cte_com_um_numero_ja_na_nota_pergunta_e_o_sim_emite(self):
		lida = self.salvar(**duas_danfe_para_mg() | {"averbacao": "AVERB456"})
		self.assertEqual((lida["pendencias"], lida["averbacao_em_duvida"]), ([], {"ctes": 2, "numeros": 1}))
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_valendo_para_todos(lida["name"])

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.averbacoes_do_mdfe(nota), ["AVERB456"])

	def test_sem_resposta_a_pergunta_os_cte_saem_e_o_mdfe_espera(self):
		"""A tela antiga, ou o emitir direto pela API: nenhuma carga viaja sem a pessoa responder."""
		nota = self.emitir_e_processar(self.salvar(**duas_danfe_para_mg() | {"averbacao": "AVERB456"})["name"])
		self.assertEqual((nota.situacao, nota.motivo_codigo), ("Só CT-e autorizado", "Falta a averbação"))
		self.assertIn("São 2 CT-e", nota.motivo_situacao)
		self.assertEqual([d.tipo for d in nota.documentos], ["CT-e", "CT-e"])

		for mesmo in ("AVERB456", "AVERB456\nAVERB456", "AVERB456; AVERB456"):  # repetido conta como um
			with self.subTest(mesmo), self.assertRaisesRegex(frappe.ValidationError, "São 2 CT-e"):
				self.completar(nota.name, mesmo)
			frappe.db.rollback()

		nota = self.completar(nota.name, "AVERB456\nAVERB999")
		self.assertEqual((nota.situacao, self.averbacoes_do_mdfe(nota)), ("Autorizada", ["AVERB456", "AVERB999"]))

	def test_depois_do_cte_o_sim_leva_um_numero_so(self):
		nota = self.emitir_e_processar(self.salvar(**duas_danfe_para_mg() | {"averbacao": None})["name"])
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertIsNone(self.como(self.eu, emissao.ler, nota.name)["averbacao_em_duvida"])  # sem número ainda não há o que perguntar

		nota = self.completar(nota.name, "UNICO", vale=1)

		self.assertEqual((nota.situacao, self.averbacoes_do_mdfe(nota)), ("Autorizada", ["UNICO"]))

	def test_na_segunda_coleta_o_numero_da_primeira_nao_serve_calado(self):
		nota = self.emitir_e_processar(self.salvar(**goiania_e_depois_anapolis_para_campinas() | {"averbacao": "DE-GOIANIA"})["name"])
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)  # um CT-e, um número

		nota = self.emitir_e_processar(nota.name)  # em Anápolis
		self.assertEqual((nota.situacao, nota.motivo_codigo), ("Só CT-e autorizado", "Falta a averbação"))
		self.assertEqual([(d.tipo, d.situacao) for d in nota.documentos], [("CT-e", "Autorizado"), ("MDF-e", "Autorizado"), ("CT-e", "Autorizado")])

		nota = self.completar(nota.name, "DE-GOIANIA\nDE-ANAPOLIS")
		self.assertEqual((nota.situacao, self.averbacoes_do_mdfe(nota)), ("Autorizada", ["DE-GOIANIA", "DE-ANAPOLIS"]))

	def test_o_vale_para_todos_cai_quando_os_numeros_mudam_e_nao_vai_na_copia(self):
		lida = self.salvar(**duas_danfe_para_mg() | {"averbacao": "AVERB456"})
		frappe.db.set_value("Nota", lida["name"], "averbacao_ctes", 2)
		self.assertIsNone(self.como(self.eu, emissao.ler, lida["name"])["averbacao_em_duvida"])

		mudou = self.como(self.eu, emissao.salvar, nota=lida["name"], averbacao="OUTRO")
		self.assertEqual(mudou["averbacao_em_duvida"], {"ctes": 2, "numeros": 1})
		pela_api = self.como(self.eu, emissao.salvar, nota=lida["name"], averbacao_ctes=2)
		self.assertEqual(pela_api["averbacao_em_duvida"], {"ctes": 2, "numeros": 1})  # a resposta entra no emitir, não no salvar

	def test_uma_nota_sem_entregas_segue_como_antes(self):
		lida = self.salvar()
		self.assertIsNone(lida["previstos"])
		nota = self.emitir_e_processar(lida["name"])
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.grupo for d in nota.documentos], [None, None])

	def test_encerrada_com_coleta_por_fazer_a_viagem_acaba_ali(self):
		nota = self.emitir_e_processar(self.salvar(**goiania_e_depois_anapolis_para_campinas())["name"])
		nota = self.pedir(nota.name, "Encerrar")
		self.assertEqual((nota.situacao, [(d.tipo, d.situacao) for d in nota.documentos]), ("Encerrada", [("CT-e", "Autorizado"), ("MDF-e", "Encerrado")]))
		self.assertIsNone(emissao.falta_coletar(nota))
		with self.assertRaisesRegex(frappe.ValidationError, "já está encerrada"):
			self.emitir(nota.name)

	def test_coleta_em_goiania_e_depois_em_anapolis_o_mdfe_e_refeito_com_os_dois_cte_e_o_mesmo_ciot(self):
		lida = self.salvar(**goiania_e_depois_anapolis_para_campinas())
		self.assertEqual(lida["pendencias"], [])
		self.assertIn("Coletas em 2 cidades", lida["previstos"])
		ns = {"m": dfe.MDFE["ns"]}

		nota = self.emitir_e_processar(lida["name"])  # em Goiânia, com a carga de lá no caminhão
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertIn("Anápolis", nota.motivo_situacao)
		self.assertEqual([(d.tipo, d.situacao) for d in nota.documentos], [("CT-e", "Autorizado"), ("MDF-e", "Autorizado")])
		cte1, mdfe1 = nota.documentos
		primeiro = self.xml(mdfe1)
		self.assertEqual([c.text for c in primeiro.findall(".//m:infCTe/m:chCTe", ns)], [cte1.chave])
		self.assertEqual([m.text for m in primeiro.findall(".//m:infMunCarrega/m:cMunCarrega", ns)], ["5208707"])
		fretes = [e.valor_frete for e in nota.entregas]
		self.assertEqual([a.proxima_coleta for a in self.como(self.eu, eventos.mdfe_abertos)], ["Anápolis"])

		nota = self.emitir_e_processar(nota.name)  # em Anápolis
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertFalse(nota.motivo_situacao)
		self.assertEqual(
			[(d.tipo, d.situacao) for d in nota.documentos],
			[("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("CT-e", "Autorizado"), ("MDF-e", "Autorizado")],
		)
		cte2, mdfe2 = nota.documentos[2:]
		self.assertEqual((mdfe2.serie, mdfe2.numero), (mdfe1.serie, mdfe1.numero + 1))  # número e chave novos
		self.assertNotEqual(mdfe2.chave, mdfe1.chave)
		encerramento = etree.fromstring(nota.eventos[-1].xml.encode())
		self.assertEqual((nota.eventos[-1].chave, encerramento.findtext(".//{*}cMun")), (mdfe1.chave, "5201108"))
		self.assertEqual((encerramento.findtext(".//{*}tpEvento"), encerramento.findtext(".//{*}evEncMDFe/{*}cUF")), ("110112", "52"))
		segundo = self.xml(mdfe2)
		self.assertEqual([c.text for c in segundo.findall(".//m:infCTe/m:chCTe", ns)], [cte1.chave, cte2.chave])
		self.assertEqual(segundo.findtext(".//m:ide/m:UFIni", namespaces=ns), "GO")
		self.assertEqual(
			[r.findtext(".//m:infCIOT/m:CIOT", namespaces=ns) for r in (primeiro, segundo)], ["123456789012"] * 2
		)  # fmt: skip
		self.assertEqual([e.valor_frete for e in nota.entregas], fretes)  # o valor de cada CT-e não muda
		with self.assertRaisesRegex(frappe.ValidationError, "autorizada"):
			self.emitir(nota.name)  # não há outra coleta

		nota = self.pedir(nota.name, "Encerrar")  # descarregou em Campinas
		self.assertEqual(nota.situacao, "Encerrada")

	def test_rejeitada_com_documento_autorizado_so_muda_a_entrega_que_nao_saiu(self):
		"""A coleta de Goiânia saiu; o CT-e de Anápolis voltou. O que já foi no CT-e e no MDF-e autorizados não muda
		(#57 c): só a entrega rejeitada se corrige, e o frete que mudar é o dela."""
		fixture = goiania_e_depois_anapolis_para_campinas()
		lida = self.salvar(**fixture)
		nota = self.emitir_e_processar(lida["name"])  # em Goiânia
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		primeira = nota.entregas[0].valor_frete
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(nota.name)  # em Anápolis
		self.assertEqual(nota.situacao, "Rejeitada", nota.motivo_situacao)

		entregas = [{c: e.get(c) for c in (*fixture["entregas"][0], "valor_frete")} for e in nota.entregas]
		entregas[1]["peso"] = 12000
		self.como(
			self.eu, emissao.salvar, nota.name, valor_frete=9999, pagamento_pix="outra@pix.com",
			participantes=[*fixture["participantes"][:2], parte("Destinatário", COMPRADOR_SP, "OUTRO COMPRADOR", "3509502", "Campinas", "SP", "13010000")],
			entregas=entregas,
		)  # fmt: skip
		depois = frappe.get_doc("Nota", nota.name)
		self.assertEqual((depois.valor_frete, depois.pagamento_pix), (9999, nota.pagamento_pix))
		self.assertEqual(depois.participante("Destinatário").nome, "COMPRADOR SP")
		self.assertEqual([e.peso for e in depois.entregas], [20000, 12000])  # a rejeitada se corrige
		self.assertEqual(depois.entregas[0].valor_frete, primeira)  # a autorizada não é recalculada
		self.assertEqual(sum(e.valor_frete for e in depois.entregas), 9999)

	def test_fora_da_producao_a_coleta_em_outro_estado_refaz_o_mdfe_com_a_ufini_dela(self):
		dados = goiania_e_depois_anapolis_para_campinas()
		dados["entregas"][1].update(coleta_cod_mun="3170206", coleta_municipio="Uberlândia", coleta_uf="MG", cep_coleta="38400000")
		dados["percurso"] = "MS"
		self.assertIn("o percurso passando por MG, onde há coleta", self.salvar(**dados)["pendencias"])
		dados["percurso"] = ""  # em branco, o app sugere já na primeira gravação
		lida = self.salvar(**dados)
		self.assertEqual(lida["pendencias"], [])
		ns = {"m": dfe.MDFE["ns"]}

		nota = self.emitir_e_processar(lida["name"])
		primeiro = self.xml(nota.documentos[1])
		self.assertEqual(primeiro.findtext(".//m:ide/m:UFIni", namespaces=ns), "GO")
		self.assertEqual([u.text for u in primeiro.findall(".//m:infPercurso/m:UFPer", ns)], ["MG"])
		self.assertEqual(self.como(self.eu, emissao.ler, nota.name)["proxima_coleta"], "Uberlândia")

		nota = self.emitir_e_processar(nota.name)  # em Uberlândia
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.situacao for d in nota.documentos if d.tipo == "MDF-e"], ["Encerrado", "Autorizado"])
		encerramento = etree.fromstring(nota.eventos[-1].xml.encode())
		self.assertEqual((encerramento.findtext(".//{*}cUF"), encerramento.findtext(".//{*}cMun")), ("31", "3170206"))
		segundo = self.xml(nota.documentos[3])
		self.assertEqual(segundo.findtext(".//m:ide/m:UFIni", namespaces=ns), "MG")
		self.assertEqual([m.text for m in segundo.findall(".//m:infMunCarrega/m:cMunCarrega", ns)], ["3170206"])
		self.assertEqual([u.text for u in segundo.findall(".//m:infPercurso/m:UFPer", ns)], [])
		self.assertEqual(len(segundo.findall(".//m:infCTe/m:chCTe", ns)), 2)
		self.assertIsNone(self.como(self.eu, emissao.ler, nota.name)["proxima_coleta"])

	def test_o_encerramento_recusado_na_coleta_seguinte_segura_o_mdfe_novo(self):
		nota = self.emitir_e_processar(self.salvar(**goiania_e_depois_anapolis_para_campinas())["name"])
		adaptadores.escolher_resposta("autorizador_mdfe", "Recusar o evento")  # o encerramento do primeiro
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertIn("O MDF-e aberto da descarga em SP não encerrou", nota.motivo_situacao)
		self.assertEqual([d.tipo for d in nota.documentos], ["CT-e", "MDF-e", "CT-e"])
		nota = self.emitir_e_processar(nota.name)  # de novo, sem passar para outra coleta
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.situacao for d in nota.documentos], ["Autorizado", "Encerrado", "Autorizado", "Autorizado"])

	def test_descarregou_num_estado_e_o_mdfe_recusado_de_outro_sai_sem_refazer_o_encerrado(self):
		dados = goiania_para_uberlandia_e_campinas()
		dados["participantes"].append(parte("Destinatário", OUTRO_MG, "COMPRADOR MS", "5008305", "Três Lagoas", "MS", "79600000"))
		dados["entregas"].append(entrega(VENDEDOR_A, OUTRO_MG, NFE_C, TRES_LAGOAS, 5000, 800))
		lida = self.salvar(**{**dados, "averbacao": DOIS_NUMEROS + "\nAVERB458", "percurso": "MG, SP"})
		self.assertEqual(lida["pendencias"], [])
		enviar = emissao._enviar

		def recusa_o_de_ms(doc, documento):
			if documento.grupo == "MS":
				adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 611")
			return enviar(doc, documento)

		with patch.object(emissao, "_enviar", recusa_o_de_ms):
			nota = self.emitir_e_processar(lida["name"])
		self.assertEqual(self.mdfes(nota), [("MG", "Autorizado"), ("SP", "Autorizado"), ("MS", "Rejeitado")])
		self.assertEqual(nota.situacao, "Só CT-e autorizado")

		nota = self.pedir(nota.name, "Encerrar", chave=self.do_grupo(nota, "MG").chave)  # Descarreguei em MG
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		nota = self.emitir_e_processar(nota.name)

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.mdfes(nota), [("MG", "Encerrado"), ("SP", "Autorizado"), ("MS", "Autorizado")])

	def test_descarregou_no_unico_estado_que_saiu_e_a_viagem_segue_ate_o_outro_mdfe(self):
		enviar = emissao._enviar

		def recusa_o_de_sp(doc, documento):
			if documento.grupo == "SP" and documento.tipo == "MDF-e":
				adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 611")
			return enviar(doc, documento)

		with patch.object(emissao, "_enviar", recusa_o_de_sp):
			nota = self.emitir_e_processar(self.salvar(**goiania_para_uberlandia_e_campinas())["name"])
		self.assertEqual(self.mdfes(nota), [("MG", "Autorizado"), ("SP", "Rejeitado")])

		nota = self.pedir(nota.name, "Encerrar", chave=self.do_grupo(nota, "MG").chave)
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.mdfes(nota), [("MG", "Encerrado"), ("SP", "Autorizado")])

	def test_descarregou_num_estado_e_a_coleta_seguinte_nao_refaz_o_mdfe_dele(self):
		dados = goiania_para_uberlandia_e_campinas()  # em Uberlândia, descarrega e coleta mais carga para Campinas
		dados["participantes"].append(parte("Remetente", VENDEDOR_B, "VENDEDOR B", "3170206", "Uberlândia", "MG", "38400000"))
		em_uberlandia = {"coleta_cod_mun": "3170206", "coleta_municipio": "Uberlândia", "coleta_uf": "MG", "cep_coleta": "38400000"}
		dados["entregas"].append(entrega(VENDEDOR_B, COMPRADOR_SP, NFE_B, CAMPINAS, 5000, 550, **em_uberlandia))
		lida = self.salvar(**{**dados, "averbacao": DOIS_NUMEROS + "\nAVERB458", "percurso": ""})
		self.assertEqual(lida["pendencias"], [])
		nota = self.emitir_e_processar(lida["name"])
		self.assertEqual(self.mdfes(nota), [("MG/1", "Autorizado"), ("SP/1", "Autorizado")])

		nota = self.pedir(nota.name, "Encerrar", chave=self.do_grupo(nota, "MG/1").chave)
		nota = self.emitir_e_processar(nota.name)  # Coletei em Uberlândia

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.mdfes(nota), [("MG/1", "Encerrado"), ("SP/1", "Encerrado"), ("SP/2", "Autorizado")])

	def recusar_mdfe(self, grupo, cstat="611"):
		enviar = emissao._enviar

		def recusa(doc, documento):
			if documento.tipo == "MDF-e" and documento.grupo == grupo:
				adaptadores.escolher_resposta("autorizador_mdfe", f"Rejeição {cstat}")
			return enviar(doc, documento)

		return patch.object(emissao, "_enviar", recusa)

	def test_descarregar_num_estado_nao_acaba_a_viagem_com_o_mdfe_do_outro_recusado(self):
		lida = self.salvar(**goiania_para_uberlandia_e_campinas())
		with self.recusar_mdfe("SP"):
			nota = self.emitir_e_processar(lida["name"])
		recusa = (nota.situacao, nota.motivo_situacao, nota.motivo_codigo, nota.motivo_cstat)
		self.assertEqual((recusa[0], *recusa[2:]), ("Só CT-e autorizado", "Recusado", "611"))

		with patch.object(ciot, "junto") as encerra_o_ciot:
			nota = self.pedir(nota.name, "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2")
			self.assertEqual((nota.situacao, nota.motivo_situacao, nota.motivo_codigo, nota.motivo_cstat), recusa)
			nota = self.pedir(nota.name, "Encerrar")  # Descarreguei em MG; a carga de SP ainda vai
			self.assertEqual((nota.situacao, nota.motivo_situacao, nota.motivo_codigo, nota.motivo_cstat), recusa)
			encerra_o_ciot.assert_not_called()

			nota = self.emitir_e_processar(nota.name)
			self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
			self.assertEqual(self.mdfes(nota), [("MG", "Encerrado"), ("SP", "Autorizado")])
			nota = self.pedir(nota.name, "Encerrar")
			self.assertEqual(nota.situacao, "Encerrada")
			encerra_o_ciot.assert_called_once()

	def test_descarregar_com_a_carga_da_segunda_coleta_sem_mdfe_nao_acaba_a_viagem(self):
		nota = self.emitir_e_processar(self.salvar(**goiania_e_depois_anapolis_para_campinas())["name"])
		with self.recusar_mdfe("SP/2"):
			nota = self.emitir_e_processar(nota.name)
		self.assertEqual(self.mdfes(nota), [("SP/1", "Encerrado"), ("SP/2", "Rejeitado")])
		self.assertEqual(nota.situacao, "Só CT-e autorizado")

		nota = self.emitir_e_processar(self.salvar(**{**goiania_e_depois_anapolis_para_campinas(), "averbacao": "AVERB456"})["name"])
		nota = self.emitir_e_processar(nota.name)  # a averbação da segunda carga ainda não veio
		self.assertEqual((nota.situacao, nota.motivo_codigo), ("Só CT-e autorizado", "Falta a averbação"))
		falta = nota.motivo_situacao
		nota = self.pedir(nota.name, "Encerrar")
		self.assertEqual((nota.situacao, nota.motivo_codigo, nota.motivo_situacao), ("Só CT-e autorizado", "Falta a averbação", falta))

	def test_quem_desiste_da_carga_sem_mdfe_encerra_a_viagem_e_o_ciot(self):
		lida = self.salvar(**goiania_para_uberlandia_e_campinas())
		with self.recusar_mdfe("SP"):
			nota = self.emitir_e_processar(lida["name"])
		self.assertIsNone(emissao.ler(nota.name)["acoes"]["Encerrar"]["sem_mdfe"])  # o de MG ainda está aberto

		nota = self.pedir(nota.name, "Encerrar")
		encerrar = emissao.ler(nota.name)["acoes"]["Encerrar"]
		self.assertEqual((encerrar["pode"], encerrar["sem_mdfe"]), (True, ["SP"]))
		for toque in ({}, {"chave": self.do_grupo(nota, "MG").chave}, {"local": {"uf": "MG", "cod_mun": "3170206"}}):
			with self.assertRaisesRegex(frappe.ValidationError, "MDF-e"):  # o Descarreguei repetido não acaba a viagem
				self.pedir(nota.name, "Encerrar", **toque)
		with patch.object(ciot, "junto") as encerra_o_ciot:
			nota = self.pedir(nota.name, "Encerrar", sem_a_carga="1")
		self.assertEqual(nota.situacao, "Encerrada")
		self.assertEqual(encerra_o_ciot.call_args.args[1], "Encerrar")
		self.assertEqual(self.mdfes(nota), [("MG", "Encerrado"), ("SP", "Rejeitado")])
		self.assertNotIn("Encerrar", emissao.ler(nota.name)["acoes"])
		with patch.object(ciot, "junto") as encerra_o_ciot:
			nota = self.pedir(nota.name, "Carta de correção", grupo="compl", campo="xObs", valor="Entrega no galpão 2")
		self.assertEqual(nota.situacao, "Encerrada")
		encerra_o_ciot.assert_not_called()

	def sp_sem_mdfe(self):
		with self.recusar_mdfe("SP"):
			return self.emitir_e_processar(self.salvar(**goiania_para_uberlandia_e_campinas())["name"])

	def test_o_reboque_cadastrado_no_meio_da_viagem_nao_entra_no_mdfe_que_falta(self):
		nota = self.sp_sem_mdfe()
		self.como(self.eu, cadastro.salvar_veiculo, tipo="Reboque", placa="RBQ1A11", tara=7000, cap_kg=30000, tp_car="02", uf="GO", proprietario_sou_eu=1)
		self.como(self.eu, emissao.salvar, nota=nota.name, averbacao=DOIS_NUMEROS.replace("1", "2"))
		self.assertEqual(frappe.get_doc("Nota", nota.name).reboques, [])  # o MDF-e de MG foi sem ele

	def test_mdfe_encerrado_na_coleta_sai_de_novo_com_o_que_faltava(self):
		nota = self.pedir(self.sp_sem_mdfe().name, "Encerrar", local={"uf": "GO", "cod_mun": "5208707"})  # não saiu
		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertCountEqual(self.mdfes(nota), [("MG", "Encerrado"), ("SP", "Autorizado"), ("MG", "Autorizado")])

	def test_mdfe_que_a_sefaz_ja_tinha_encerrado_nao_levou_a_carga(self):
		nota = self.sp_sem_mdfe()
		frappe.db.set_value("Documento da Nota", self.do_grupo(nota, "SP").name, {"situacao": "Encerrado", "cstat": "132"})
		nota = self.pedir(nota.name, "Encerrar")
		self.assertEqual((nota.situacao, nota.motivo_codigo), ("Só CT-e autorizado", "Não saiu"))
		self.assertIn("MDF-e da descarga em SP", nota.motivo_situacao)
		self.assertEqual(self.emitir_e_processar(nota.name).situacao, "Autorizada")

	def test_trocar_a_coleta_da_entrega_recusada_nao_prende_a_viagem(self):
		viagem = goiania_para_uberlandia_e_campinas()
		viagem["participantes"].append(parte("Remetente", VENDEDOR_B, "VENDEDOR B", "5201108", "Anápolis", "GO", "75000000"))
		terceira = entrega(VENDEDOR_B, COMPRADOR_SP, NFE_B, CAMPINAS, 1000, 850, **ANAPOLIS)
		nota = self.emitir_e_processar(self.salvar(**{**viagem, "entregas": [*viagem["entregas"], terceira]})["name"])
		self.assertEqual(self.mdfes(nota), [("MG/1", "Autorizado"), ("SP/1", "Autorizado")])
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Rejeitada")

		entregas = emissao.ler(nota.name)["entregas"]
		entregas[2].update(GOIANIA)  # a pessoa corrige: ela também sai de Goiânia, e os grupos viram MG e SP
		self.como(self.eu, emissao.salvar, nota=nota.name, entregas=entregas)
		nota = self.pedir(nota.name, "Encerrar", chave=self.do_grupo(nota, "MG/1").chave)
		self.assertNotEqual(nota.situacao, "Encerrada")
		nota = self.pedir(nota.name, "Encerrar", chave=self.do_grupo(nota, "SP/1").chave)
		self.assertEqual(nota.situacao, "Encerrada")

	def test_cte_que_nao_cancela_mais_manda_emitir_o_mdfe_e_nao_cancelar(self):
		nota = self.emitir_e_processar(self.salvar(**goiania_para_uberlandia_e_campinas())["name"])
		frappe.db.set_value("Documento da Nota", self.do_grupo(nota, "MG").name, "situacao", "Cancelado")
		frappe.db.set_value("Nota", nota.name, "situacao", "Só CT-e autorizado")  # o MDF-e de SP não cancelou
		self.assertTrue(emissao.ler(nota.name)["mdfe_cancelado"])
		nota = self.pedir(nota.name, "Encerrar")
		self.assertIsNone(emissao.ler(nota.name)["mdfe_cancelado"])
		self.assertIn("MDF-e da descarga em MG", nota.motivo_situacao)
		self.assertEqual(self.emitir_e_processar(nota.name).situacao, "Autorizada")

	def test_sem_o_cte_da_segunda_coleta_descarregar_acaba_a_viagem(self):
		nota = self.emitir_e_processar(self.salvar(**goiania_e_depois_anapolis_para_campinas())["name"])
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Rejeitada")
		self.assertEqual(self.pedir(nota.name, "Encerrar").situacao, "Encerrada")  # essa carga não viajou

	def recusar_cte(self, grupo):
		enviar = emissao._enviar

		def recusa(doc, documento):
			if documento.tipo == "CT-e" and documento.grupo == grupo:
				adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
			return enviar(doc, documento)

		return patch.object(emissao, "_enviar", recusa)

	def test_tirar_a_entrega_recusada_nao_emite_outro_cte_da_que_ja_saiu(self):
		with self.recusar_cte("2"):
			nota = self.emitir_e_processar(self.salvar(**goiania_para_uberlandia_e_campinas())["name"])
		self.assertEqual(nota.situacao, "Rejeitada")
		primeira = nota.entregas[0].as_dict()

		lida = self.como(self.eu, emissao.salvar, nota=nota.name, entregas=[])  # com uma só, a tela não manda a tabela
		self.assertEqual(lida["pendencias"], [])
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual([d.situacao for d in nota.documentos if d.tipo == "CT-e" and d.situacao == "Autorizado"], ["Autorizado"])
		self.assertEqual(self.mdfes(nota), [("MG", "Autorizado")])
		# A Nota resume só a carga que foi.
		self.assertEqual((nota.peso, nota.valor_carga, nota.destino_uf), (primeira.peso, primeira.valor_carga, "MG"))
		self.assertEqual((nota.valor_frete, [n.chave for n in nota.nfes]), (primeira.valor_frete, [primeira.nfes]))

	def test_tirar_a_entrega_da_coleta_recusada_fica_com_o_mdfe_da_primeira(self):
		nota = self.emitir_e_processar(self.salvar(**goiania_e_depois_anapolis_para_campinas())["name"])
		with self.recusar_cte("2"):
			nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Rejeitada")
		self.como(self.eu, emissao.salvar, nota=nota.name, entregas=[])
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.mdfes(nota), [("SP/1", "Autorizado")])  # leva a mesma carga: não encerra nem sai outro
		self.assertEqual(self.pedir(nota.name, "Encerrar").situacao, "Encerrada")

	def test_a_entrega_recusada_que_passa_para_a_primeira_coleta_sai_e_a_nota_nao_prende(self):
		nota = self.emitir_e_processar(self.salvar(**goiania_e_depois_anapolis_para_campinas())["name"])
		with self.recusar_cte("2"):
			nota = self.emitir_e_processar(nota.name)
		entregas = emissao.ler(nota.name)["entregas"]
		entregas[1].update(GOIANIA)
		self.como(self.eu, emissao.salvar, nota=nota.name, entregas=entregas)
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertEqual(self.mdfes(nota), [("SP/1", "Encerrado"), ("SP", "Autorizado")])

	def test_com_um_cte_ja_emitido_tira_a_terceira_entrega_e_muda_o_frete_da_que_falta(self):
		viagem = goiania_para_uberlandia_e_campinas()
		viagem["participantes"].append(parte("Remetente", VENDEDOR_B, "VENDEDOR B", "5201108", "Anápolis", "GO", "75000000"))
		terceira = entrega(VENDEDOR_B, COMPRADOR_SP, NFE_B, CAMPINAS, 1000, 850, **GOIANIA)
		with self.recusar_cte("3"):
			nota = self.emitir_e_processar(self.salvar(**{**viagem, "entregas": [*viagem["entregas"], terceira]})["name"])
		self.assertEqual(nota.situacao, "Rejeitada")
		fretes = [e.valor_frete for e in nota.entregas]

		lida = self.como(self.eu, emissao.salvar, nota=nota.name, valor_frete=nota.valor_frete + 100, entregas=emissao.ler(nota.name)["entregas"])
		self.assertEqual([round(e["valor_frete"] - f, 2) for e, f in zip(lida["entregas"], fretes)], [0, 0, 100])
		lida = self.como(self.eu, emissao.salvar, nota=nota.name, valor_frete=lida["valor_frete"], entregas=lida["entregas"][:2])
		self.assertEqual(round(lida["valor_frete"], 2), round(sum(fretes[:2]), 2))
		with self.assertRaisesRegex(frappe.ValidationError, "já tem CT-e"):
			self.como(self.eu, emissao.salvar, nota=nota.name, entregas=lida["entregas"][:1])

	def mdfes(self, nota):
		return [(d.grupo, d.situacao) for d in nota.documentos if d.tipo == "MDF-e"]

	def do_grupo(self, nota, grupo):
		return next(d for d in nota.documentos if d.tipo == "MDF-e" and d.grupo == grupo)

	def test_mdfe_com_dois_cte_leva_a_soma_dos_fretes_em_vcontrato(self):
		nota = self.emitir_e_processar(self.salvar(**duas_danfe_para_mg())["name"])  # fretes 1000 e 500
		raiz = self.xml(self.documento(nota, "MDF-e"))
		ns = {"m": dfe.MDFE["ns"]}
		self.assertEqual(raiz.findtext(".//m:infPag/m:vContrato", namespaces=ns), "1500.00")
		self.assertEqual(raiz.findtext(".//m:infPag/m:Comp/m:vComp", namespaces=ns), "1500.00")  # F58, rejeição 746

		nota = self.emitir_e_processar(self.salvar(**goiania_e_depois_anapolis_para_campinas())["name"])
		nota = self.emitir_e_processar(nota.name)  # o MDF-e refeito em Anápolis leva os dois CT-e
		valores = [self.xml(d).findtext(".//m:infPag/m:vContrato", namespaces=ns) for d in nota.documentos if d.tipo == "MDF-e"]
		self.assertEqual(valores, [f"{nota.entregas[0].valor_frete:.2f}", "1500.00"])
