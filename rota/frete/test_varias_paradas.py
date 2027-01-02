"""Várias coletas, várias entregas e vários caminhões (#115), como as pessoas logadas dos dois lados.

MariaDB de verdade; o autorizador, o servidor de rota e a ANTT são os simulados. As distâncias saem da conta do simulador de rota
(50 km mais 1 km a cada 100 de diferença entre os 5 primeiros números dos CEPs): Goiânia a Uberlândia, 406 km; Uberlândia a
Campinas, 303,9; Goiânia a Campinas, 659,9.
"""

import re
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, flt, now_datetime
from lxml import etree

from rota.emissor import dfe, emissao, por_referencia, test_varias_coletas as varias
from rota.emissor.test_danfe import chave_nfe
from rota.emissor.test_emissao import nota_completa
from rota.frete import cancelamento, carga, ciot, contratacao, divisao, externo, ocorrencia, pagamento, ponto, recebedor, resumo, viagem
from rota.frete.pagamento import FINAL
from rota.frete.test_cancelamento import A_390_KM
from rota.frete.test_carga_recusada import CAMPINAS, EM_SAO_PAULO, NO_MESMO_MUNICIPIO, NOUTRO_MUNICIPIO, ComRecusa
from rota.frete.test_ciot import CIOT
from rota.frete.test_entrega import nfe
from rota.frete.test_externo import SO_NUMEROS, ComExterno
from rota.frete.test_ponto import GOIANIA, SAO_PAULO, VERSAO, ceps_gz
from rota.frete.test_publicar_carga import PISO, em
from rota.frete.test_repasse import VALOR_PAI, ComRepasse, formas
from rota.nucleo import adaptadores

LOCAIS = {
	"Goiânia": ("GO", "74000000", "5208707", -16.68, -49.26), "Anápolis": ("GO", "75000000", "5201108", -16.33, -48.95),
	"Cristalina": ("GO", "73850000", "5206206", -16.77, -47.61), "Brasília": ("DF", "70000000", "5300108", -15.79, -47.88),
	"São Paulo": ("SP", "01000000", "3550308", -23.55, -46.63), "Uberlândia": ("MG", "38400000", "3170206", -18.92, -48.28), "Campinas": ("SP", "13010000", "3509502", -22.9, -47.06),
}  # fmt: skip
OUTRAS = [f"{cep},{la},{lo},35000,900,{m},{uf},{cod}" for m, (uf, cep, cod, la, lo) in LOCAIS.items() if m not in ("Goiânia", "São Paulo", "Campinas")]
# Uma inscrição estadual por cidade: o mesmo CPF ou CNPJ pode ter mais de um lugar.
IES = {m: str(102233445 + i) for i, m in enumerate(LOCAIS)}
VALOR = 6000
VENDEDORES = {"Goiânia": varias.VENDEDOR_A, "Anápolis": varias.VENDEDOR_B, "Brasília": varias.VENDEDOR_B, "Cristalina": varias.VENDEDOR_A}
# Com o dígito certo: o XML da NF-e só entra com o destinatário válido.
COMPRADOR_MG, COMPRADOR_SP = "44555666000181", "22333444000181"
COMPRADORES = {"Brasília": COMPRADOR_MG, "São Paulo": COMPRADOR_MG, "Uberlândia": COMPRADOR_MG, "Campinas": COMPRADOR_SP, "Anápolis": COMPRADOR_MG, "Cristalina": COMPRADOR_SP}
VALOR_DO_TAC = 5500  # acima do piso das três Paradas
RIBEIRAO_PRETO = {"cep": "14010-000", "uf": "SP", "municipio": "Ribeirão Preto", "endereco": "Armazém Fictício, 50, com a Lia"}
DE_VOLTA = {"cep": "74000-000", "uf": "GO", "municipio": "Goiânia", "endereco": "Rua de Goiânia, 1"}
SEGURADA = {c: nota_completa()[c] for c in ("seguradora", "seguradora_cnpj", "apolice", "averbacao")}


def nfe_de(coleta, entrega, vez=0):
	return chave_nfe(1000 + 100 * vez + 10 * list(LOCAIS).index(coleta) + list(LOCAIS).index(entrega))


def local(tipo, municipio, de, ate, **mudancas):
	uf, cep, _cod_mun, latitude, longitude = LOCAIS[municipio]
	return {
		"tipo": tipo, "cep": cep, "municipio": municipio, "uf": uf, "endereco": f"Rua de {municipio}, 1", "latitude": latitude, "longitude": longitude,
		"janela_inicio": em(de), "janela_fim": em(ate), "tem_internet": 1, **mudancas,
	}  # fmt: skip


def peso(coleta, entrega, kg, **ajuste):
	return {"coleta": coleta, "entrega": entrega, "peso_kg": kg, **ajuste}


def duas_entregas():
	"""Goiânia, Uberlândia e Campinas: 10 t e 15 t."""
	return {
		"paradas": [local("Coleta", "Goiânia", 1, 2), local("Entrega", "Uberlândia", 2, 4), local("Entrega", "Campinas", 3, 6)],
		"divisao": [peso(1, 2, 10000), peso(1, 3, 15000)], "valor": VALOR, "peso_kg": 0,
	}  # fmt: skip


class ComVarias(ComRepasse):
	"""Cargas com mais de duas Paradas ou mais de um caminhão."""

	def setUp(self):
		super().setUp()
		ponto.carregar(ceps_gz(self, GOIANIA, SAO_PAULO, CAMPINAS, *OUTRAS), *VERSAO)  # a do repasse não tem as outras cidades

	def contratada(self, **dados):
		"""A Viagem do TAC, com o CIOT e o Vale-Pedágio."""
		frete = self.aceitar(self.publicar(modalidade="Aceite imediato", **dados)["name"], valor=dados["valor"])["name"]
		self.registrar(frete)
		self.pedagio(frete)
		self.limpar_emails()
		return self.ver(frete)

	def na_parada(self, v, i, ator=None, tipos=("Chegada", "Saída"), **dados):
		"""Os registros da Parada `i`, no lugar dela."""
		p = v["paradas"][i]
		posicao = {**dict(zip(("latitude", "longitude"), LOCAIS[p["municipio"]][3:])), "precisao": 12, "simulada": False}
		for tipo in tipos:
			canhoto = {"nome": "Maria da Doca", "cpf_inicio": "123"} if tipo == "Canhoto" else {}
			v = self.enviar(v, i, tipo, ator, posicao=posicao, **{**canhoto, **dados})
		return v

	def entregar(self, v, i, ator=None):
		return self.na_parada(v, i, ator, ("Chegada", "Canhoto", "Saída"))

	def notas_da(self, frete):
		v = frappe.get_doc("Viagem", {"frete": frete})
		return [frappe.get_doc("Nota", {"referencia": r}) for r in divisao.referencias(v)]

	def preencher(self, nota, ator=None, **campos):
		"""O que a contratação não sabe, em cada entrega: quem manda, quem recebe, a NF-e e o valor da carga."""
		partes = {(p.papel, p.documento, p.ie): {**varias.parte(p.papel, p.documento, p.nome or "QUEM PAGA"), "ie": p.ie or "102233445"} for p in nota.participantes}
		linhas = []
		for e in nota.entregas:
			linha = {c: x for c, x in e.as_dict().items() if c not in ("name", "parent", "creation", "modified")}
			for papel, ponta, quem in (("Remetente", "coleta", VENDEDORES), ("Destinatário", "descarga", COMPRADORES)):
				campo = {"Remetente": "remetente", "Destinatário": "destinatario"}[papel]
				municipio = e.get(f"{ponta}_municipio")
				uf, cep, cod_mun = LOCAIS[municipio][:3]
				linha[campo] = e.get(campo) or quem[municipio]
				ie = linha[f"{campo}_ie"] = IES[municipio]
				partes[papel, linha[campo], ie] = {**varias.parte(papel, linha[campo], f"QUEM FICA EM {municipio}", cod_mun, municipio, uf, cep), "ie": ie}
			vez = sum((x["coleta_municipio"], x["descarga_municipio"]) == (e.coleta_municipio, e.descarga_municipio) for x in linhas)
			linhas.append({**linha, "nfes": nfe_de(e.coleta_municipio, e.descarga_municipio, vez), "valor_carga": 20000})
		numeros = "\n".join([SEGURADA["averbacao"], *(f"AVERB{i}" for i in range(2, len(linhas) + 1))])  # um por CT-e, senão a Nota pergunta antes do MDF-e
		faltam_numeros = len((nota.averbacao or "").split()) < len(linhas)  # a outra coleta entrou na mesma Nota
		seguro = {c: x for c, x in {**SEGURADA, "averbacao": numeros}.items() if not nota.get(c) or (c == "averbacao" and faltam_numeros)}
		salva = self.como(ator or self.eu, emissao.salvar, nota=nota.name, entregas=linhas, participantes=list(partes.values()), pagamento_pix="ze@exemplo.com", **{**seguro, **campos})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(salva["pendencias"], [])
		return salva

	def emitir_a(self, nota, ator=None, **campos):
		feita = self.sair(self.preencher(nota, ator, **campos)["name"], ator or self.eu)
		return feita

	def xmls(self, nota, tipo, situacao="Autorizado"):
		"""Os documentos que valem, conferidos no XSD oficial."""
		raizes = [etree.fromstring(d.xml.encode()) for d in nota.documentos if (d.tipo, d.situacao) == (tipo, situacao)]
		for raiz in raizes:
			dfe.validar(raiz, dfe.CTE if tipo == "CT-e" else dfe.MDFE)
		return raizes


class TestPublicar(ComVarias):
	def test_todas_as_coletas_vem_antes_da_primeira_entrega(self):
		dados = duas_entregas()
		a, b, c = dados["paradas"]
		for paradas in ([b, a, c], [a, b, {**a}, c], [a], [b, c]):
			self.recusa("Todas as coletas vêm antes", self.empresa, carga.publicar, **self.dados(**{**dados, "paradas": paradas}))
		longe = [local("Coleta", "Goiânia", 1, 2), local("Coleta", "Anápolis", 1, 2), local("Coleta", "Goiânia", 1, 2), local("Entrega", "Campinas", 3, 6)]
		self.recusa("mesma cidade em seguida", self.empresa, carga.publicar, **self.dados(**{**dados, "paradas": longe, "divisao": [peso(i, 4, 1000) for i in (1, 2, 3)]}))

	def test_o_valor_se_divide_por_peso_vezes_distancia_e_o_piso_e_o_da_rota_inteira(self):
		minha = self.publicar(**duas_entregas())
		self.assertEqual((minha["distancia_km"], minha["peso_kg"], minha["valor"]), (709.9, 25000, VALOR))
		self.assertEqual([(x["distancia_km"], x["peso_kg"]) for x in minha["divisao"]], [(406.0, 10000), (659.9, 15000)])
		# 10.000 x 406 e 15.000 x 659,9: 29,0862% e 70,9138%
		self.assertEqual([x["valor"] for x in minha["divisao"]], [1745.17, 4254.83])
		# Quem vai levar vê a mesma divisão antes de aceitar.
		self.assertEqual(self.como(self.eu, carga.ler, minha["name"])["divisao"], minha["divisao"])

	def test_o_peso_de_cada_entrega_e_conferido(self):
		dados = duas_entregas()
		for linhas in (None, [peso(1, 2, 10000)], [peso(1, 2, 1), peso(1, 2, 1), peso(1, 3, 1)], [peso(2, 3, 5), peso(1, 2, 1), peso(1, 3, 1)], [peso(1, 2, -1), peso(1, 3, 5)]):
			self.recusa("peso", self.empresa, carga.publicar, **self.dados(**{**dados, "divisao": linhas}))

	def test_dois_estados_de_coleta_nao_entregam_no_mesmo_estado_num_caminhao_so(self):
		"""Seriam dois MDF-e abertos da mesma placa para a mesma UF, e a SEFAZ recusaria o segundo com o caminhão carregado (611)."""
		dados = duas_coletas()
		dados["paradas"][1] = local("Coleta", "Brasília", 1, 3)
		recusa = "As entregas em SP recebem carga coletada em DF e GO.*Faça um Frete para cada estado de coleta"
		self.recusa(recusa, self.empresa, carga.publicar, **self.dados(**dados))
		self.recusa(recusa, self.empresa, carga.calcular_piso, dados["paradas"], "Carga Geral", 3, divisao=dados["divisao"])
		# A entrega dentro da cidade sai com NFS-e, sem MDF-e: não conta.
		na_cidade = [*dados["paradas"][:2], local("Entrega", "Goiânia", 2, 5, endereco="Rua de Goiânia, 900"), local("Entrega", "Anápolis", 3, 6)]
		linhas = [peso(1, 3, 10000), peso(2, 4, 15000)]
		self.assertEqual(len(self.publicar(**{**dados, "paradas": na_cidade, "divisao": linhas})["divisao"]), 2)

	def test_a_empresa_ajusta_a_divisao_com_motivo_antes_de_contratar(self):
		nome = self.publicar(modalidade="Aceite imediato", **duas_entregas())["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição: a recusa desfaz o que não foi gravado
		self.recusa("motivo", self.empresa, carga.mudar_valor, nome, VALOR, divisao=[peso(1, 2, 0, valor=2500)])
		self.recusa("precisa somar", self.empresa, carga.mudar_valor, nome, VALOR, divisao=[peso(1, 2, 0, valor=6000, ajuste_motivo="Descarga demorada")])
		mudada = self.como(self.empresa, carga.mudar_valor, nome, VALOR, divisao=[peso(1, 2, 0, valor=2500, ajuste_motivo="Descarga demorada")])
		self.assertEqual([(x["valor"], x["ajuste_motivo"]) for x in mudada["divisao"]], [(2500, "Descarga demorada"), (3500, None)])
		# O valor novo guarda o ajuste e refaz só o resto.
		mudada = self.como(self.empresa, carga.mudar_valor, nome, 6500)
		self.assertEqual([x["valor"] for x in mudada["divisao"]], [2500, 4000])
		frete = self.aceitar(nome, valor=6500)["name"]
		self.recusa("publicada ou pausada", self.empresa, carga.mudar_valor, nome, VALOR, divisao=[])
		self.assertEqual([x.valor for x in frappe.get_doc("Frete", frete).divisao], [2500, 4000])

	def test_a_carga_simples_continua_sem_divisao(self):
		minha = self.publicar()
		self.assertEqual((minha["divisao"], minha["caminhoes"], minha["situacao"]), ([], 1, "Publicada"))

	def test_quem_nao_pode_ler_a_carga_nao_le_a_divisao_pela_api(self):
		nome = self.publicar(modalidade="Convite", **duas_entregas())["name"]
		outra = self.transportadora(1)
		linhas = "/api/resource/Entrega%20da%20Carga?parent=Carga&limit=100&fields=" + '["parent","valor"]'
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição usa outra conexão
		for ator, ve in ((outra, []), (self.eu, []), (self.empresa, [(nome, 1745.17), (nome, 4254.83)])):
			self.assertEqual(sorted((r["parent"], r["valor"]) for r in self.pela_api(ator, linhas).json["data"]), ve)


class TestVariosCaminhoes(ComVarias):
	def tres(self, **dados):
		return self.publicar(modalidade="Aceite imediato", caminhoes=3, **dados)["name"]

	def test_a_carga_fica_parcialmente_contratada_ate_fechar_todos(self):
		nome = self.tres()
		self.assertEqual(self.como(self.eu, carga.ler, nome)["caminhoes"], 3)
		primeiro = self.aceitar(nome)["name"]
		self.assertEqual(self.situacao("Carga", nome), "Parcialmente contratada")
		self.assertIn(nome, self.nomes_no_mural(self.dona))
		# O mesmo caminhão, ou a mesma pessoa, não leva duas partes; o toque repetido também não.
		self.recusa("", self.eu, contratacao.aceitar, nome, valor=PISO)
		self.assertEqual(frappe.db.count("Frete", {"carga": nome}), 1)
		self.aceitar(nome, self.dona, veiculo=self.dona.veiculo)
		outro = self.outro_tac()
		self.aceitar(nome, outro)
		self.assertEqual(self.situacao("Carga", nome), "Contratada")
		self.assertNotIn(nome, self.nomes_no_mural(self.dona))
		self.assertEqual(frappe.db.count("Frete", {"carga": nome, "situacao": "Contratado"}), 3)
		self.assertEqual({flt(v) for v in frappe.get_all("Frete", {"carga": nome}, pluck="valor")}, {PISO})  # o valor é por caminhão
		# Um desiste: a vaga dele volta ao Mural, e os outros dois Fretes não mudam.
		self.como(self.eu, cancelamento.cancelar, primeiro, "Veículo indisponível")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.situacao("Carga", nome), "Parcialmente contratada")
		self.assertEqual(frappe.db.count("Frete", {"carga": nome, "situacao": "Contratado"}), 2)

	def test_a_transportadora_leva_duas_partes_com_dois_caminhoes_dela(self):
		nome = self.tres()
		outro = frappe.db.get_value("Veiculo", {"empresa": self.dona.empresa, "tipo": "Tração", "name": ["!=", self.dona.veiculo]})
		self.aceitar(nome, self.dona, veiculo=self.dona.veiculo)
		self.recusa("outra parte desta Carga", self.dona, contratacao.aceitar, nome, valor=PISO, veiculo=self.dona.veiculo)
		self.aceitar(nome, self.dona, veiculo=outro)
		self.assertEqual(frappe.db.count("Frete", {"carga": nome, "transportadora": self.dona.empresa}), 2)

	def test_dois_caminhoes_aceitam_juntos_e_os_dois_levam_mas_o_terceiro_nao_passa_do_limite(self):
		nome = self.publicar(modalidade="Aceite imediato", caminhoes=2)["name"]
		outro = self.outro_tac()
		pedidos = [(quem, "aceitar", {"carga": nome, "valor": PISO}) for quem in (self.eu, outro)]
		pedidos.append((self.dona, "aceitar", {"carga": nome, "valor": PISO, "veiculo": self.dona.veiculo}))
		respostas = self.ao_mesmo_tempo(pedidos, [("Carga", nome)])
		self.assertEqual(sorted(r.status_code for r in respostas), [200, 200, 417], [r.text for r in respostas])
		self.assertEqual((self.situacao("Carga", nome), frappe.db.count("Frete", {"carga": nome, "situacao": "Contratado"})), ("Contratada", 2))

	def test_o_toque_repetido_ao_mesmo_tempo_fecha_um_caminhao_so(self):
		nome = self.tres()
		respostas = self.ao_mesmo_tempo([(self.eu, "aceitar", {"carga": nome, "valor": PISO})] * 2, [("Carga", nome)])
		self.assertEqual(sorted(r.status_code for r in respostas)[0], 200)
		self.assertEqual((self.situacao("Carga", nome), frappe.db.count("Frete", {"carga": nome})), ("Parcialmente contratada", 1))

	def test_a_candidatura_dos_outros_continua_ate_fechar_todos(self):
		nome = self.publicar(caminhoes=2)["name"]
		outro = self.outro_tac()
		nomes = [self.como(quem, contratacao.candidatar, nome, valor=PISO)["name"] for quem in (self.eu, outro)]
		self.como(self.empresa, contratacao.escolher, nomes[0])
		self.assertEqual(self.situacao("Candidatura", nomes[1]), "Enviada")
		self.como(self.empresa, contratacao.escolher, nomes[1])
		self.assertEqual([self.situacao("Candidatura", n) for n in nomes], ["Escolhida", "Escolhida"])
		self.assertEqual(self.situacao("Carga", nome), "Contratada")


def duas_coletas(**mudancas):
	"""Goiânia e Anápolis carregam, cada uma, para Campinas."""
	return {
		"paradas": [local("Coleta", "Goiânia", 1, 2), local("Coleta", "Anápolis", 1, 3), local("Entrega", "Campinas", 3, 6)],
		"divisao": [peso(1, 3, 10000), peso(2, 3, 15000)], "valor": VALOR, "peso_kg": 0, **mudancas,
	}  # fmt: skip


class TestEtapas(ComVarias):
	def test_o_caminhao_sai_de_cada_cidade_com_documento(self):
		v = self.contratada(**duas_coletas())
		v = self.na_parada(v, 0)
		(nota,) = self.notas_da(v["frete"])
		self.assertEqual([(e.coleta_municipio, e.descarga_municipio) for e in nota.entregas], [("Goiânia", "Campinas")])
		self.recusa("autorizados", self.eu, viagem.iniciar_trajeto, v["name"])
		primeira = self.emitir_a(nota, percurso="MG")
		self.assertEqual(primeira.situacao, "Autorizada", primeira.motivo_situacao)
		v = self.seguir(self.ver(v["frete"]))
		saiu_em = frappe.db.get_value("Viagem", v["name"], "trajeto_em")
		self.assertEqual((v["situacao"], bool(saiu_em)), ("Em trânsito", True))
		# Não pula a segunda coleta.
		with self.assertRaisesRegex(frappe.ValidationError, "Termine primeiro a Parada 2, de coleta"):
			self.enviar(v, 2)
		frappe.db.rollback()

		v = self.na_parada(v, 1)
		self.assertEqual(v["situacao"], "Carregado")
		self.recusa("autorizados", self.eu, viagem.iniciar_trajeto, v["name"])
		(nota,) = self.notas_da(v["frete"])  # a mesma Nota, do mesmo estado, com a entrega nova
		self.assertEqual((nota.name, [e.coleta_municipio for e in nota.entregas]), (primeira.name, ["Goiânia", "Anápolis"]))
		feita = self.emitir_a(nota)
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		self.assertEqual([(d.tipo, d.situacao) for d in feita.documentos], [("CT-e", "Autorizado"), ("MDF-e", "Encerrado"), ("CT-e", "Autorizado"), ("MDF-e", "Autorizado")])
		ctes, (mdfe,) = self.xmls(feita, "CT-e"), self.xmls(feita, "MDF-e")
		# 10.000 x 659,9 e 15.000 x 669,9: 39,6396% e 60,3604%
		self.assertEqual([c.findtext(".//{*}vTPrest") for c in ctes], ["2378.38", "3621.62"])
		self.assertEqual(len(mdfe.findall(".//{*}chCTe")), 2)
		self.assertEqual(mdfe.findtext(".//{*}vContrato"), "6000.00")

		v = self.seguir(self.ver(v["frete"]))
		self.assertEqual((v["situacao"], frappe.db.get_value("Viagem", v["name"], "trajeto_em")), ("Em trânsito", saiu_em))
		v = self.entregar(v, 2)
		self.assertEqual(self.situacao("Viagem", v["name"]), "Entregue")

	def test_as_coletas_da_mesma_cidade_saem_juntas_num_documento_so(self):
		dados = duas_coletas()
		dados["paradas"][1] = local("Coleta", "Goiânia", 1, 3, endereco="Rua de Goiânia, 900", latitude=-16.70)
		v = self.contratada(**dados)
		v = self.na_parada(v, 0)
		self.assertEqual(self.notas_da(v["frete"])[0:1] if frappe.db.get_value("Viagem", v["name"], "nota_referencia") else [], [])
		v = self.enviar(v, 1, posicao={"latitude": -16.70, "longitude": -49.26, "precisao": 12, "simulada": False})
		v = self.enviar(v, 1, "Saída", posicao={"latitude": -16.70, "longitude": -49.26, "precisao": 12, "simulada": False})
		(nota,) = self.notas_da(v["frete"])
		self.assertEqual(len(nota.entregas), 2)

	def test_o_toque_repetido_no_iniciar_trajeto_e_no_liberado_nao_muda_nada(self):
		v = self.na_parada(self.contratada(**duas_coletas()), 0)
		self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		uma = self.seguir(self.ver(v["frete"]))
		self.assertEqual(self.seguir(uma)["situacao"], "Em trânsito")
		v = self.na_parada(uma, 1)
		id_local = frappe.generate_hash()
		self.na_parada(v, 1, tipos=("Saída",), id_local=id_local)
		self.assertEqual(len(self.notas_da(v["frete"])[0].entregas), 2)


class TestParadoNaOutraColeta(ComVarias):
	def test_24_horas_parado_com_parte_da_carga_o_valor_se_combina(self):
		"""Na outra coleta, já com parte da carga: até as 24 horas vale a conta do trecho; depois, o app não cobra valor nenhum."""
		v = self.na_parada(self.contratada(**duas_coletas()), 0)
		(nota,) = self.notas_da(v["frete"])
		self.emitir_a(nota, percurso="MG")
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1, tipos=("Chegada",))
		self.assertNotEqual(self.como(self.empresa, cancelamento.conferir, v["frete"])["conta"], {"estado": "Sem local"})
		with self.freeze_time(add_to_date(now_datetime(), hours=25)):
			self.assertEqual(self.como(self.empresa, cancelamento.conferir, v["frete"]), {"conta": {"estado": "Sem local"}, "por_km": None})
			conta = self.como(self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada", valor_visto=None)["cancelamento"]["conta"]
			self.assertEqual(conta, {"estado": "Sem local"})
			cancelamento.acompanhar()
			self.assertEqual(self.como(self.eu, cancelamento.abrir, v["frete"])["cancelamento"]["conta"], {"estado": "Sem local"})


class TestMesmoPar(ComVarias):
	"""Revisão final, A2: duas fazendas do mesmo produtor, ou dois galpões da mesma empresa. O que a Carga aceita, a Nota emite."""

	def setUp(self):
		super().setUp()
		for quem, documento in ((VENDEDORES, varias.VENDEDOR_A), (COMPRADORES, COMPRADOR_SP)):
			trocado = patch.dict(quem, dict.fromkeys(LOCAIS, documento))
			trocado.start()
			self.addCleanup(trocado.stop)

	def test_duas_fazendas_do_mesmo_produtor_cada_uma_com_o_seu_cte_e_a_sua_inscricao(self):
		v = self.na_parada(self.contratada(**duas_coletas()), 0)
		self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1)
		feita = self.emitir_a(self.notas_da(v["frete"])[0])
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		ctes = self.xmls(feita, "CT-e")
		self.assertEqual([[c.findtext(f".//{{*}}{campo}") for campo in ("cMunIni", "rem/{*}CNPJ", "rem/{*}IE", "vTPrest")] for c in ctes], [
			["5208707", varias.VENDEDOR_A, IES["Goiânia"], "2378.38"], ["5201108", varias.VENDEDOR_A, IES["Anápolis"], "3621.62"],
		])  # fmt: skip
		self.assertEqual(self.seguir(self.ver(v["frete"]))["situacao"], "Em trânsito")

	def test_duas_entregas_ao_mesmo_cnpj_em_cidades_diferentes_ou_na_mesma(self):
		dados = duas_entregas()
		dados["paradas"].append(local("Entrega", "Campinas", 3, 7, cep="13010001", endereco="Rua do outro galpão, 9"))
		dados["divisao"] = [peso(1, 2, 10000), peso(1, 3, 10000), peso(1, 4, 5000)]
		v = self.na_parada(self.contratada(**dados), 0)
		feita = self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		self.assertEqual([c.findtext(".//{*}dest/{*}enderDest/{*}cMun") for c in self.xmls(feita, "CT-e")], ["3170206", "3509502", "3509502"])
		self.assertEqual(self.seguir(self.ver(v["frete"]))["situacao"], "Em trânsito")

	def test_sem_a_tabela_de_cep_o_municipio_escrito_certo_e_achado(self):
		"""Achado no navegador em 31/12/2026: a demonstração não tem a tabela, e "Araguari/MG" era recusado como nome errado."""
		frappe.db.delete(ponto.TABELA)
		f = frappe.get_doc("Carga", self.como(self.empresa, carga.publicar, **self.dados(**duas_entregas()))["name"])
		self.assertEqual([p.cod_mun for p in f.paradas], ["5208707", "3170206", "3509502"])

	def test_municipio_que_o_app_nao_acha_e_recusado_ao_publicar(self):
		dados = duas_coletas()
		dados["paradas"][1]["municipio"] = "Anapls"
		dados["paradas"][1]["cep"] = "75999999"
		self.recusa("Não achamos o município Anapls/GO", self.empresa, carga.publicar, **self.dados(**dados))


class TestVariasNotas(ComVarias):
	def test_uma_nota_por_estado_de_coleta_com_o_mesmo_ciot(self):
		dados = duas_coletas()
		dados["paradas"][1] = local("Coleta", "Brasília", 1, 3)
		dados["paradas"].insert(2, local("Entrega", "Uberlândia", 2, 5))
		dados["divisao"] = [peso(1, 4, 10000), peso(2, 3, 15000)]  # cada estado de coleta descarrega num estado
		v = self.na_parada(self.contratada(**dados), 0)
		self.assertEqual(len(self.notas_da(v["frete"])), 1)
		self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1)
		primeira, segunda = self.notas_da(v["frete"])
		self.assertEqual([[(e.coleta_uf, e.descarga_uf) for e in n.entregas] for n in (primeira, segunda)], [[("GO", "SP")], [("DF", "MG")]])
		self.recusa("autorizados", self.eu, viagem.iniciar_trajeto, v["name"])
		segunda = self.emitir_a(segunda, percurso="GO")
		self.assertEqual(segunda.situacao, "Autorizada", segunda.motivo_situacao)
		self.assertEqual({n.ciot for n in self.notas_da(v["frete"])}, {segunda.ciot})
		self.assertTrue(segunda.ciot)
		tela = self.ver(v["frete"])
		self.assertEqual([(n["situacao"], n["autorizada"]) for n in tela["nota"]["notas"]], [("Autorizada", True)] * 2)
		self.assertEqual(self.seguir(tela)["situacao"], "Em trânsito")
		self.assertEqual(flt(sum(n.valor_frete for n in self.notas_da(v["frete"])), 2), VALOR)

	def test_so_com_a_primeira_nota_o_pagamento_e_o_combinado_e_com_as_duas_a_soma_delas(self):
		dados = duas_coletas()
		dados["paradas"][1] = local("Coleta", "Brasília", 1, 3)
		dados["paradas"].insert(2, local("Entrega", "Uberlândia", 2, 5))
		dados["divisao"] = [peso(1, 4, 10000), peso(2, 3, 15000)]
		v = self.na_parada(self.contratada(**dados), 0)
		adiantamento = frappe.db.get_value("Frete", v["frete"], "adiantamento")
		primeira = self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		self.assertEqual(primeira.situacao, "Autorizada", primeira.motivo_situacao)
		combinado = flt(VALOR - adiantamento, 2)
		self.assertEqual(self.pagamento_nas_telas(v), [combinado] * 3)
		self.recusa("só se marca depois da entrega", self.eu, pagamento.marcar, v["frete"], FINAL, 1)

		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1)
		self.assertEqual(self.pagamento_nas_telas(v), [combinado] * 3)
		segunda = self.emitir_a(self.notas_da(v["frete"])[1], percurso="GO")
		self.assertEqual(segunda.situacao, "Autorizada", segunda.motivo_situacao)
		das_duas = flt(sum(por_referencia.total(n.referencia)["total"] for n in (primeira, segunda)) - adiantamento, 2)
		self.assertEqual(self.pagamento_nas_telas(v), [das_duas] * 3)

		v = self.entregar(self.entregar(self.seguir(self.ver(v["frete"])), 2), 3)
		self.marcar(v)
		self.assertEqual(frappe.db.get_value("Pagamento do Frete", {"frete": v["frete"], "parcela": FINAL}, ["situacao", "valor"]), ("Recebido", das_duas))

	def pagamento_nas_telas(self, v):
		"""O pagamento final em Pagamentos, dos dois lados, e no Resumo de quem leva."""
		(no_resumo,) = [x["valor"] for x in self.como(self.eu, resumo.do_mes)["linhas"] if x["frete"] == v["frete"] and x["o_que"] == FINAL]
		return [*(self.parcela(v, FINAL, a)["valor"] for a in (self.eu, self.empresa)), no_resumo]

	def test_com_o_frete_completado_ate_o_piso_a_divisao_e_a_do_frete_e_bate_com_os_cte(self):
		nome = self.publicar(**duas_entregas())["name"]
		candidatura = self.como(self.eu, contratacao.candidatar, nome, valor=VALOR)["name"]
		frete = self.como(self.empresa, contratacao.escolher, candidatura)["name"]
		self.tabela_ficticia(aumento=3)  # CCD de 5 para 8: 709,9 x 8 + 500 = R$ 6.179,20
		self.como(self.empresa, ciot.completar, frete, 6600)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(frappe.db.get_value("Carga", nome, "valor"), VALOR)
		for ator in (self.eu, self.empresa):
			(tela,) = self.como(ator, contratacao.da_carga, nome)
			# 29,0862% e 70,9138% dos R$ 6.600 do Frete, e não dos R$ 6.000 da Carga.
			self.assertEqual([(x["coleta"], x["entrega"], x["valor"]) for x in tela["divisao"]], [(1, 2, 1919.69), (1, 3, 4680.31)])
			self.assertEqual(flt(sum(x["valor"] for x in tela["divisao"]), 2), tela["valor"])
		self.registrar(frete)
		self.pedagio(frete)
		v = self.na_parada(self.ver(frete), 0)
		feita = self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		self.assertEqual([x.findtext(".//{*}vTPrest") for x in self.xmls(feita, "CT-e")], ["1919.69", "4680.31"])

	def test_a_entrega_dentro_da_cidade_tem_a_nota_dela(self):
		dados = duas_entregas()
		dados["paradas"][1] = local("Entrega", "Goiânia", 2, 4, endereco="Rua de Goiânia, 900")
		v = self.na_parada(self.contratada(**dados), 0)
		dentro, fora = self.notas_da(v["frete"])
		self.assertEqual((len(dentro.entregas), dentro.destino_municipio), (0, "Goiânia"))
		self.assertEqual([e.descarga_municipio for e in fora.entregas], ["Campinas"])
		self.assertEqual(flt(dentro.valor_frete + fora.valor_frete, 2), VALOR)
		self.emitir_a(fora, percurso="MG")
		self.recusa("autorizados", self.eu, viagem.iniciar_trajeto, v["name"])  # falta a NFS-e da entrega de dentro


class TestRepasse(ComVarias):
	def test_transportadora_com_duas_entregas_no_mesmo_estado_repassa_ao_tac(self):
		"""Saem 2 CT-e dela, 2 do TAC, cada um ligado ao seu, e 1 MDF-e."""
		dados = duas_entregas()
		dados["paradas"][1] = local("Entrega", "São Paulo", 2, 4)
		pai = self.aceitar(self.publicar(modalidade="Aceite imediato", **{**dados, "valor": VALOR_PAI})["name"], self.dona, valor=VALOR_PAI, veiculo=self.dona.veiculo)["name"]
		filho = self.aceitar(self.repassar(pai, valor=VALOR_DO_TAC)["name"], valor=VALOR_DO_TAC)["name"]
		self.registrar(filho, "998877665544", ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		v = self.na_parada(self.ver(filho), 0)

		(dela,), (dele,) = self.notas_da(pai), self.notas_da(filho)
		self.assertEqual([len(n.entregas) for n in (dela, dele)], [2, 2])
		dela = self.emitir_a(dela, self.dona, percurso="MG")
		self.assertEqual([(d.tipo, d.situacao) for d in dela.documentos], [("CT-e", "Autorizado")] * 2, dela.motivo_situacao)
		chaves = [d.chave for d in dela.documentos]
		(dele,) = self.notas_da(filho)
		self.assertEqual([e.cte_transportadora for e in dele.entregas], chaves)

		dele = self.emitir_a(dele, percurso="MG")
		ctes = self.xmls(dele, "CT-e")
		self.assertEqual([c.findtext(".//{*}docAnt//{*}chCTe") for c in ctes], chaves)
		self.assertEqual([c.findtext(".//{*}xMunFim") for c in ctes], [c.findtext(".//{*}xMunFim") for c in self.xmls(dela, "CT-e")])
		dela = self.sair(dela.name, self.dona)
		(mdfe,) = self.xmls(dela, "MDF-e")
		self.assertEqual([x.text for x in mdfe.iterfind(".//{*}chCTe")], chaves)
		self.assertIn("998877665544", frappe.as_json([d.xml for d in dela.documentos]))
		self.assertEqual([(d.tipo, d.situacao) for n in (dela, *self.notas_da(filho)) for d in n.documentos], [("CT-e", "Autorizado")] * 2 + [("MDF-e", "Autorizado")] + [("CT-e", "Autorizado")] * 2)
		self.assertEqual(self.seguir(self.ver(v["frete"]))["situacao"], "Em trânsito")
		for valor in formas(VALOR_PAI):  # o TAC não vê o valor dela
			self.assertNotIn(valor, frappe.as_json([d.xml for d in self.notas_da(filho)[0].documentos]))


	def test_descargas_em_dois_estados_mandam_ao_tac_todos_os_mdfe_dela(self):
		"""O MDF-e é um por UF de descarga (Ajuste SINIEF 21/10, cl. 3ª, § 2º): Uberlândia e Campinas dão dois, e ele espera os dois."""
		pai = self.aceitar(self.publicar(modalidade="Aceite imediato", **{**duas_entregas(), "valor": VALOR_PAI})["name"], self.dona, valor=VALOR_PAI, veiculo=self.dona.veiculo)["name"]
		filho = self.aceitar(self.repassar(pai, valor=VALOR_DO_TAC)["name"], valor=VALOR_DO_TAC)["name"]
		self.registrar(filho, "998877665544", ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		v = self.na_parada(self.ver(filho), 0)
		self.emitir_a(self.notas_da(pai)[0], self.dona, percurso="MG")
		self.emitir_a(self.notas_da(filho)[0], percurso="MG")
		self.assertEqual(self.notas_da(filho)[0].mdfes_da_transportadora, [])

		dela = self.sair(self.notas_da(pai)[0].name, self.dona)

		mdfes = [d.chave for d in dela.documentos if (d.tipo, d.situacao) == ("MDF-e", "Autorizado")]
		self.assertEqual(len(mdfes), 2)
		(dele,) = self.notas_da(filho)
		self.assertEqual(sorted(m.chave for m in dele.mdfes_da_transportadora), sorted(mdfes))
		self.assertTrue(por_referencia.ler(dele.referencia)["autorizada"])
		self.assertEqual(self.seguir(self.ver(v["frete"]))["situacao"], "Em trânsito")


class TestSimplificado(ComVarias):
	"""Um CT-e só para as entregas dentro do estado (Ajuste SINIEF 09/07, cl. 3ª-B), por escolha de quem emite."""

	def dentro_de_goias(self):
		return {**duas_entregas(), "paradas": [local("Coleta", "Goiânia", 1, 2), local("Entrega", "Anápolis", 2, 4), local("Entrega", "Cristalina", 3, 6)]}

	def test_o_cte_unico_vale_para_todas_as_entregas_no_trajeto_e_no_pagamento(self):
		v = self.na_parada(self.contratada(**self.dentro_de_goias()), 0)
		(nota,) = self.notas_da(v["frete"])
		self.assertEqual(self.preencher(nota)["cte_simplificado"], {"pode": True, "motivos": []})
		feita = self.emitir_a(nota, simplificado=1)
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		(cte,) = self.xmls(feita, "CT-e")
		self.assertEqual(etree.QName(cte).localname, "CTeSimp")
		self.assertEqual((cte.findtext(".//{*}total/{*}vTPrest"), len(cte.findall(".//{*}det"))), (f"{VALOR}.00", 2))
		chave = next(d.chave for d in feita.documentos if d.tipo == "CT-e")
		lida = por_referencia.ler(feita.referencia)
		self.assertEqual((lida["ctes"], lida["autorizada"]), ({"1": chave, "2": chave}, True))
		self.assertEqual(divisao._documentos(frappe.get_doc("Viagem", v["name"]), lida), [f"CT-e {chave}"])
		self.assertGreaterEqual(por_referencia.total(feita.referencia)["total"], VALOR)

		v = self.seguir(self.ver(v["frete"]))
		self.assertEqual(v["situacao"], "Em trânsito")
		for i in (1, 2):
			v = self.entregar(v, i)
		self.assertEqual(v["situacao"], "Entregue")
		self.assertEqual(self.parcela(v, FINAL)["valor"], VALOR * 0.7)  # o resto foi o adiantamento

	def test_a_estadia_da_entrega_nao_vira_complementar_do_cte_unico(self):
		"""Cl. 3ª-B, § 3º: valor a menor no Simplificado só com CT-e de substituição. O app não emite nada e a Estadia fica à vista."""
		v = self.na_parada(self.contratada(**self.dentro_de_goias()), 0)
		feita = self.emitir_a(self.notas_da(v["frete"])[0], simplificado=1)
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1, tipos=("Chegada",))
		self.chegou_ha(v, 7, 1)
		self.na_parada(v, 1, tipos=("Canhoto", "Saída"))
		e = frappe.db.get_value("Estadia", {"viagem": v["name"], "tipo": "Entrega"}, ["valor", "nota_referencia"], as_dict=True)
		self.assertGreater(e.valor, 0)
		self.assertFalse(e.nota_referencia)

	def test_com_coleta_por_fazer_em_outra_cidade_o_cte_unico_nao_e_oferecido(self):
		dados = {
			"paradas": [local("Coleta", "Goiânia", 1, 2), local("Coleta", "Anápolis", 1, 3), local("Entrega", "Cristalina", 3, 6), local("Entrega", "Brasília", 4, 7)],
			"divisao": [peso(1, 3, 5000), peso(1, 4, 5000), peso(2, 3, 15000)], "valor": VALOR, "peso_kg": 0,
		}  # fmt: skip
		v = self.na_parada(self.contratada(**dados), 0)
		(nota,) = self.notas_da(v["frete"])
		self.assertIn("já tem de ter coletado em todas as cidades", " ".join(self.como(self.eu, emissao.ler, nota.name)["cte_simplificado"]["motivos"]))
		self.emitir_a(nota, percurso="MG")
		self.na_parada(self.seguir(self.ver(v["frete"])), 1)
		(nota,) = self.notas_da(v["frete"])
		self.assertEqual((len(nota.entregas), nota.outra_coleta), (3, 0))
		self.assertIsNone(self.como(self.eu, emissao.ler, nota.name)["cte_simplificado"])  # um CT-e comum já saiu, e a tela nem tem a opção


class TestEstadia(ComVarias):
	def esperar_na(self, v, i, horas, tipos=("Saída",)):
		v = self.na_parada(v, i, tipos=("Chegada",))
		self.chegou_ha(v, horas, i)
		return self.na_parada(v, i, tipos=tipos)

	def test_a_da_coleta_se_divide_entre_os_ct_e_dela_e_cada_parada_tem_a_sua(self):
		v = self.esperar_na(self.contratada(**duas_entregas()), 0, 9)
		(nota,) = self.notas_da(v["frete"])
		na_coleta = flt(frappe.db.get_value("Estadia", {"viagem": v["name"], "tipo": "Coleta"}, "valor"), 2)
		self.assertGreater(na_coleta, 0)
		self.assertEqual(flt(sum(e.valor_estadia for e in nota.entregas), 2), na_coleta)
		self.assertAlmostEqual(nota.entregas[0].valor_estadia / na_coleta, 0.290862, places=3)
		self.assertEqual([e.valor_frete for e in nota.entregas], [1745.17, 4254.83])  # a Estadia não altera o frete
		feita = self.emitir_a(nota, percurso="MG")
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		v = self.seguir(self.ver(v["frete"]))
		for i in (1, 2):
			v = self.esperar_na(v, i, 7, ("Canhoto", "Saída"))
		das_entregas = frappe.get_all("Estadia", {"viagem": v["name"], "tipo": "Entrega"}, ["name", "parada", "valor", "situacao"], order_by="creation asc")
		self.assertEqual([e.parada for e in das_entregas], [p["parada"] for p in v["paradas"][1:]])
		self.assertEqual(self.parcela(v, "Estadia da coleta")["valor"], na_coleta)
		# A de cada entrega sai no CT-e complementar do CT-e dela, e é uma parcela.
		ctes = [d.chave for d in feita.documentos if d.tipo == "CT-e"]
		for i, e in enumerate(das_entregas):
			so_dela = frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Estadia", e.name, "nota_referencia")})
			self.assertEqual([x.cte_complementado for x in so_dela.entregas], [ctes[i]])
			complementar = self.sair(so_dela.name, self.eu)
			(cte,) = self.xmls(complementar, "CT-e")
			self.assertEqual((cte.findtext(".//{*}infCteComp/{*}chCTe"), float(cte.findtext(".//{*}vTPrest"))), (ctes[i], flt(e.valor, 2)))
		self.assertEqual([self.parcela(v, f"Estadia da entrega {n}")["valor"] for n in (1, 2)], [flt(e.valor, 2) for e in das_entregas])
		self.como(self.eu, pagamento.marcar, v["frete"], "Estadia da entrega 2", 1)
		self.assertEqual([self.situacao("Estadia", e.name) for e in das_entregas], ["No documento", "Paga"])


class TestVazamento(ComVarias):
	def test_o_recebedor_de_uma_entrega_nao_ve_a_outra(self):
		v = self.na_parada(self.contratada(**duas_entregas()), 0)
		self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		emails = [f"recebe-{frappe.generate_hash(length=8)}@exemplo.com" for _ in range(2)]
		self.emails.extend(emails)
		pares = (("Uberlândia", COMPRADOR_MG), ("Campinas", COMPRADOR_SP))
		xmls = [nfe(chave=nfe_de("Goiânia", municipio), documento=documento, email=email) for (municipio, documento), email in zip(pares, emails)]
		self.recusa("não é a deste Frete", self.empresa, recebedor.enviar_nfe, v["name"], v["paradas"][1]["parada"], xmls[1])  # a NF-e da outra entrega
		for i, xml in enumerate(xmls, 1):
			self.como(self.empresa, recebedor.enviar_nfe, v["name"], v["paradas"][i]["parada"], xml)
		v = self.seguir(self.ver(v["frete"]))
		for email, (meu, documento), (alheio, outro) in zip(emails, pares, pares[::-1]):
			(texto,) = frappe.get_all("E-mail Simulado", {"destino": email}, pluck="texto")
			self.assertIn(meu, texto)
			codigo = re.search(r"/emissor/frete/entrega\?c=([\w-]+)", texto).group(1)
			ator = self.logado()
			visto = frappe.as_json([self.como(ator, recebedor.abrir, codigo, "Maria da Doca"), self.como(ator, recebedor.minhas), texto])
			for segredo in (alheio, outro, nfe_de("Goiânia", alheio), LOCAIS[alheio][1], "1745", "4254"):
				self.assertNotIn(segredo, visto)
			ator.entregas = self.como(ator, recebedor.minhas)["entregas"]
			self.assertEqual([e["municipio"] for e in ator.entregas], [meu])


class TestNaEstrada(ComVarias, ComRecusa):
	"""O que dá errado com mais de uma entrega: cada uma tem o seu desfecho."""

	def em_transito(self, dados):
		v = self.na_parada(self.contratada(**dados), 0)
		feita = self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		v = self.seguir(self.ver(v["frete"]))
		self.limpar_emails()
		return v

	def test_a_entrega_feita_vale_inteira_e_o_resto_vai_por_km(self):
		v = self.entregar(self.em_transito(duas_entregas()), 1)
		nome = self.ocorrer(v, posicao={**dict(zip(("latitude", "longitude"), LOCAIS["Uberlândia"][3:])), "precisao": 12, "simulada": False})["ocorrencias"][0]["name"]
		falta = self.como(self.empresa, ocorrencia.restante, nome)
		self.assertEqual((falta["entrega"]["municipio"], falta["peso_kg"], falta.get("paradas")), ("Campinas", 15000, None))
		self.concluir(nome)
		# 1.745,17 da entrega feita, e 406 dos 709,9 km sobre os 4.254,83 que faltavam.
		self.assertEqual(self.ver_ocorrencias(v)["ocorrencias"][0]["conta"]["valor_devido"], 4178.56)

	def test_cancelado_depois_de_uma_entrega_a_carga_nao_volta_inteira_ao_mural(self):
		v = self.entregar(self.em_transito(duas_entregas()), 1)
		carga_ = frappe.db.get_value("Frete", v["frete"], "carga")
		self.como(self.empresa, cancelamento.cancelar, v["frete"], "Carga cancelada")
		nome = frappe.db.get_value("Cancelamento do Frete", {"frete": v["frete"]})
		c = frappe.get_doc("Cancelamento do Frete", nome)
		c.flags.do_app = True
		c.update({"situacao": "Concluído", "concluido_em": now_datetime(), "espera_devolucao": 1}).save()  # o MDF-e encerrado, sem passar pela SEFAZ
		contratacao.derrubar(frappe.get_doc("Frete", v["frete"]), c.motivo, c.culpa, "Recusada")  # como em _concluir
		self.limpar_emails()
		self.como(self.empresa, cancelamento.devolvida, v["frete"])
		self.assertEqual(frappe.db.get_value("Carga", carga_, "situacao"), "Cancelada")
		self.assertIn("Publique o que falta entregar", self.avisos_por_email(self.empresa))

	def test_o_transbordo_leva_so_o_que_falta_com_o_peso_de_cada_entrega(self):
		v = self.em_transito(duas_entregas())
		nome = self.ocorrer(v)["ocorrencias"][0]["name"]
		falta = self.como(self.empresa, ocorrencia.restante, nome)
		self.assertEqual([p["municipio"] for p in falta["paradas"]], ["Uberlândia", "Campinas"])
		self.assertEqual(falta["divisao"], [peso(1, 2, 10000), peso(1, 3, 15000)])
		parou = local("Coleta", "Anápolis", 1, 3)
		entregas = [local("Entrega", "Uberlândia", 2, 5), local("Entrega", "Campinas", 3, 7)]
		dados = {"valor": VALOR, "peso_kg": 0, "transbordo": nome}
		sem_uma = [parou, entregas[1]]
		self.recusa("mesma carga", self.empresa, carga.publicar, **self.dados(**{**dados, "peso_kg": 25000}, paradas=sem_uma))
		nova = self.publicar(**dados, paradas=[parou, *entregas], divisao=falta["divisao"])
		self.assertEqual((nova["peso_kg"], len(nova["divisao"])), (25000, 2))

	def test_o_transbordo_nao_leva_a_coleta_que_o_caminhao_nao_fez(self):
		"""Quem parou em outro estado antes da segunda coleta teria duas coletas de estados diferentes para a mesma UF (611)."""
		v = self.em_transito(duas_coletas())
		nome = self.ocorrer(v)["ocorrencias"][0]["name"]
		falta = self.como(self.empresa, ocorrencia.restante, nome)
		self.assertEqual((falta["entrega"]["municipio"], falta["peso_kg"], falta.get("paradas"), falta["por_carregar"]), ("Campinas", 10000, None, ["Anápolis/GO"]))
		nova = self.publicar(valor=VALOR, peso_kg=10000, transbordo=nome, paradas=[local("Coleta", "Uberlândia", 1, 3), local("Entrega", "Campinas", 2, 7)])
		self.assertEqual((nova["peso_kg"], nova["divisao"]), (10000, []))

	def test_a_carga_recusada_nao_vai_para_o_estado_de_outra_entrega_com_outro_mdfe(self):
		dados = duas_coletas()
		dados["paradas"] = [dados["paradas"][0], local("Coleta", "Brasília", 1, 3), local("Entrega", "Uberlândia", 2, 5), dados["paradas"][2]]
		dados["divisao"] = [peso(1, 4, 10000), peso(2, 3, 15000)]
		v = self.na_parada(self.em_transito(dados), 1)
		self.emitir_a(self.notas_da(v["frete"])[1], percurso="GO")
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 2, tipos=("Chegada",))
		nome = self.recusar(v, parada=v["paradas"][2]["parada"])
		self.recusa("outra entrega em SP, com outro MDF-e", self.empresa, ocorrencia.onde_deixar, nome, **NOUTRO_MUNICIPIO)

	def test_a_carga_recusada_numa_entrega_so_mexe_nela(self):
		dados = duas_entregas()
		dados["paradas"][1] = local("Entrega", "São Paulo", 2, 4)
		v = self.na_parada(self.em_transito(dados), 1, tipos=("Chegada",))
		self.assertEqual([d.tipo for d in self.notas_da(v["frete"])[0].documentos], ["CT-e", "CT-e", "MDF-e"])
		nome = self.recusar(v)
		volta = self.como(self.empresa, ocorrencia.restante, nome)
		self.assertEqual((volta["peso_kg"], volta["coleta"]["municipio"], volta["entrega"]["municipio"]), (10000, "São Paulo", "Goiânia"))
		# O insucesso é só do CT-e desta entrega.
		(nota,) = self.notas_da(v["frete"])
		self.assertEqual([bool(d.tentativa_hash) for d in nota.documentos if d.tipo == "CT-e"], [True, False])
		self.onde_deixar(nome, NOUTRO_MUNICIPIO)
		self.evento(v, "Encerrar", local=EM_SAO_PAULO)
		feita = self.sair(nota.name, self.eu)
		(mdfe,) = self.xmls(feita, "MDF-e")
		self.assertEqual({x.text for x in mdfe.iterfind(".//{*}cMunDescarga")}, {"3509502"})
		self.assertEqual(len(mdfe.findall(".//{*}chCTe")), 2)  # a outra entrega continua no MDF-e novo
		v = self.na_parada(self.ver(v["frete"]), 1, tipos=("Saída",))
		self.assertEqual((v["paradas"][1]["situacao"], v["situacao"]), ("Recusada", "Em trânsito"))
		self.assertEqual(self.entregar(v, 2)["situacao"], "Entregue")


class TestNoExterno(ComVarias):
	"""O Frete externo com várias coletas e entregas (#115): a mesma divisão da Carga publicada, sem Carga."""

	do_externo, externo, em_viagem = ComExterno.do_externo, ComExterno.externo, ComExterno.em_viagem

	def emitida(self, v, **campos):
		(nota,) = self.notas_da(v["frete"])
		feita = self.emitir_a(nota, **campos)
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		return feita

	def test_duas_entregas_em_estados_diferentes_do_registro_ao_encerramento(self):
		r = self.externo(**duas_entregas())
		self.assertNotIn("abaixo do piso", " ".join(r["avisos"]))
		self.assertEqual((r["frete"]["valor"], r["frete"]["rota"]), (VALOR, "Goiânia/GO para Campinas/SP"))
		# 10.000 kg x 406 km e 15.000 kg x 659,9 km: 29,0862% e 70,9138%, como na Carga publicada.
		self.assertEqual([(x["coleta"], x["entrega"], x["peso_kg"], x["valor"]) for x in r["frete"]["divisao"]], [(1, 2, 10000, 1745.17), (1, 3, 15000, 4254.83)])
		self.assertEqual(frappe.db.get_value("Frete", r["frete"]["name"], "peso_kg"), 25000)

		v = self.na_parada(self.ver(r["frete"]["name"]), 0)
		feita = self.emitida(v, percurso="MG")
		ctes, mdfes = self.xmls(feita, "CT-e"), self.xmls(feita, "MDF-e")
		self.assertEqual([(c.findtext(".//{*}UFFim"), c.findtext(".//{*}vTPrest")) for c in ctes], [("MG", "1745.17"), ("SP", "4254.83")])
		self.assertEqual([c.findtext(".//{*}rem/{*}CNPJ") for c in ctes], [SO_NUMEROS] * 2)  # quem contratou é o remetente
		# Um MDF-e por estado de descarga, cada um com o CT-e dele e o mesmo CIOT.
		chaves = [d.chave for d in feita.documentos if d.tipo == "CT-e"]
		self.assertEqual([(m.findtext(".//{*}cMunDescarga"), [x.text for x in m.iterfind(".//{*}chCTe")], m.findtext(".//{*}CIOT")) for m in mdfes], [("3170206", chaves[:1], CIOT), ("3509502", chaves[1:], CIOT)])

		v = self.seguir(self.ver(v["frete"]))
		v = self.na_parada(v, 1, tipos=("Chegada",))
		with self.assertRaisesRegex(frappe.ValidationError, "canhoto"):
			self.na_parada(v, 1, tipos=("Saída",))
		frappe.db.rollback()
		v = self.na_parada(v, 1, tipos=("Canhoto", "Saída"))
		self.assertEqual((v["situacao"], self.situacao("Frete", v["frete"])), ("Em trânsito", "Em execução"))
		v = self.entregar(v, 2)
		self.assertEqual((v["situacao"], self.situacao("Frete", v["frete"])), ("Entregue", "Concluído"))
		self.evento(v, "Encerrar")
		(nota,) = self.notas_da(v["frete"])
		self.assertEqual((nota.situacao, [d.situacao for d in nota.documentos]), ("Encerrada", ["Autorizado", "Autorizado", "Encerrado", "Encerrado"]))
		self.assertEqual(self.parcela(v, FINAL)["valor"], VALOR)
		self.marcar(v)
		self.assertEqual(self.parcela(v, FINAL)["situacao"], "Recebido")

	def test_duas_coletas_somam_na_mesma_nota_e_cada_uma_tem_o_seu_cte(self):
		v = self.na_parada(self.em_viagem(**duas_coletas()), 0)
		primeira = self.emitida(v, percurso="MG")
		self.assertEqual([c.findtext(".//{*}vTPrest") for c in self.xmls(primeira, "CT-e")], ["2378.38"])
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1)
		feita = self.emitida(v)
		self.assertEqual(feita.name, primeira.name)
		self.assertEqual([(c.findtext(".//{*}xMunIni"), c.findtext(".//{*}vTPrest")) for c in self.xmls(feita, "CT-e")], [("Goiânia", "2378.38"), ("Anápolis", "3621.62")])
		self.assertEqual(self.entregar(self.seguir(self.ver(v["frete"])), 2)["situacao"], "Entregue")

	def test_uma_nota_por_estado_de_coleta_e_sem_a_segunda_o_app_so_lembra(self):
		dados = duas_coletas()
		dados["paradas"] = [dados["paradas"][0], local("Coleta", "Brasília", 1, 3), local("Entrega", "Uberlândia", 2, 5), dados["paradas"][2]]
		dados["divisao"] = [peso(1, 4, 10000), peso(2, 3, 15000)]  # cada estado de coleta descarrega num estado
		v = self.na_parada(self.em_viagem(**dados), 0)
		self.emitida(v, percurso="MG")
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1)
		_, segunda = self.notas_da(v["frete"])
		self.assertEqual(self.seguir(v)["situacao"], "Em trânsito")  # no Frete do app, o caminhão não sai sem a segunda
		segunda = self.emitir_a(segunda, percurso="GO")
		self.assertEqual(segunda.situacao, "Autorizada", segunda.motivo_situacao)
		# 10.000 kg x 659,9 km e 15.000 kg x 366 km: 54,5868% e 45,4132%.
		do_xml = []
		for nota in self.notas_da(v["frete"]):
			(cte,), (mdfe,) = self.xmls(nota, "CT-e"), self.xmls(nota, "MDF-e")
			self.assertEqual([x.text for x in mdfe.iterfind(".//{*}chCTe")], [d.chave for d in nota.documentos if d.tipo == "CT-e"])
			self.assertEqual(cte.findtext(".//{*}toma4/{*}CNPJ") or cte.findtext(".//{*}rem/{*}CNPJ"), SO_NUMEROS)  # com duas coletas, quem contratou é o tomador
			do_xml.append((cte.findtext(".//{*}UFIni"), cte.findtext(".//{*}UFFim"), cte.findtext(".//{*}vTPrest"), mdfe.findtext(".//{*}CIOT"), cte.findtext(".//{*}toma3/{*}toma")))
		# Quem contratou é também o vendedor de Brasília: ali o tomador é o remetente (toma3, código 0).
		self.assertEqual(do_xml, [("GO", "SP", "3275.21", CIOT, None), ("DF", "MG", "2724.79", CIOT, "0")])

	def test_sem_documento_nenhum_o_app_so_lembra_e_a_viagem_termina(self):
		v = self.na_parada(self.em_viagem(**duas_entregas(), ciot=None), 0)
		v = self.entregar(self.entregar(self.seguir(v), 1), 2)
		self.assertEqual((v["situacao"], self.situacao("Frete", v["frete"])), ("Entregue", "Concluído"))

	def test_a_divisao_que_nao_fecha_nao_registra(self):
		dados = duas_entregas()
		so_uma = [peso(1, 2, 10000)]
		tudo_na_primeira = [peso(1, 2, 10000, valor=VALOR, ajuste_motivo="Combinado"), peso(1, 3, 15000)]
		nao_soma = [peso(1, 2, 10000, valor=1000, ajuste_motivo="Combinado"), peso(1, 3, 15000, valor=2000, ajuste_motivo="Combinado")]
		sem_motivo = [peso(1, 2, 10000, valor=1000), peso(1, 3, 15000)]
		for linhas, texto in ((None, "Informe o peso"), (so_uma, "Informe o peso"), (tudo_na_primeira, "precisa somar R\\$ 6.000,00"), (nao_soma, "precisa somar"), (sem_motivo, "Escreva o motivo")):
			with self.subTest(texto):
				self.recusa(texto, self.eu, externo.registrar, **self.do_externo(**{**dados, "divisao": linhas}))
		muitas = [*dados["paradas"][:1], *[local("Entrega", "Campinas", 3, 6)] * carga.MAXIMO_DE_PARADAS]
		self.recusa("até 20 Paradas", self.eu, externo.registrar, **self.do_externo(**{**dados, "paradas": muitas}))
		self.assertEqual(frappe.db.count("Frete"), 0)

	def test_sem_servidor_de_rota_nao_ha_como_dividir_e_nada_se_registra(self):
		adaptadores.escolher_resposta("rota_de_caminhao", "Servidor de rota fora do ar")
		self.recusa("Tente de novo", self.eu, externo.registrar, **self.do_externo(**duas_entregas()))
		self.assertEqual(frappe.db.count("Frete"), 0)

	def test_confere_a_divisao_antes_e_registra_com_o_ajuste(self):
		dados = duas_entregas()
		conta = self.como(self.eu, externo.registrar, **self.do_externo(**{**dados, "valor": 3000}), conferir=1)
		self.assertEqual([x["valor"] for x in conta["divisao"]], [872.59, 2127.41])
		self.assertIn("abaixo do piso", " ".join(conta["avisos"]))
		self.assertEqual(frappe.db.count("Frete"), 0)
		ajuste = [peso(1, 2, 10000, valor=2500, ajuste_motivo="Descarga demorada"), peso(1, 3, 15000)]
		v = self.na_parada(self.em_viagem(**{**dados, "divisao": ajuste}), 0)
		self.assertEqual([c.findtext(".//{*}vTPrest") for c in self.xmls(self.emitida(v, percurso="MG"), "CT-e")], ["2500.00", "3500.00"])

	def test_cada_parada_tem_a_sua_estadia(self):
		v = self.em_viagem(**duas_entregas())
		for i, tipos in enumerate((("Saída",), ("Canhoto", "Saída"), ("Canhoto", "Saída"))):
			v = self.na_parada(v, i, tipos=("Chegada",))
			self.chegou_ha(v, 9, i)
			v = self.na_parada(v, i, tipos=tipos)
			if not i:
				(nota,) = self.notas_da(v["frete"])
				self.assertEqual(flt(sum(e.valor_estadia for e in nota.entregas), 2), 300)
				v = self.seguir(v)
		das_paradas = frappe.get_all("Estadia", {"frete": v["frete"]}, ["parada", "contestavel"], order_by="creation asc")
		self.assertEqual([(e.parada, e.contestavel) for e in das_paradas], [(p["parada"], 0) for p in v["paradas"]])

	def test_a_estadia_de_cada_entrega_sai_no_complementar_do_cte_dela(self):
		v = self.na_parada(self.em_viagem(**duas_entregas()), 0)
		ctes = [d.chave for d in self.emitida(v, percurso="MG").documentos if d.tipo == "CT-e"]
		v = self.seguir(self.ver(v["frete"]))
		for i in (1, 2):
			v = self.na_parada(v, i, tipos=("Chegada",))
			self.chegou_ha(v, 7, i)
			v = self.na_parada(v, i, tipos=("Canhoto", "Saída"))
		das_entregas = frappe.get_all("Estadia", {"viagem": v["name"], "tipo": "Entrega"}, ["parada", "nota_referencia"], order_by="creation asc")
		self.assertEqual([e.parada for e in das_entregas], [p["parada"] for p in v["paradas"][1:]])
		for i, e in enumerate(das_entregas):
			complementar = self.sair(frappe.db.get_value("Nota", {"referencia": e.nota_referencia}), self.eu)
			self.assertEqual(complementar.situacao, "Autorizada", complementar.motivo_situacao)
			(cte,) = self.xmls(complementar, "CT-e")
			self.assertEqual((cte.findtext(".//{*}infCteComp/{*}chCTe"), cte.findtext(".//{*}vTPrest")), (ctes[i], "150.00"))
			parcela = self.parcela(v, f"Estadia da entrega {i + 1}")
			self.assertEqual((parcela["valor"], parcela["pode_nao_recebi"]), (150, False))

	def test_cancelar_depois_da_primeira_entrega_paga_ela_inteira(self):
		v = self.entregar(self.seguir(self.na_parada(self.em_viagem(**duas_entregas()), 0)), 1)
		self.mandar(v, self.ponto({**A_390_KM, **dict(zip(("latitude", "longitude"), LOCAIS["Uberlândia"][3:]))}))
		c = self.como(self.eu, cancelamento.cancelar, v["frete"], "Dados da carga errados")
		# 1.745,17 da entrega feita, e 406 dos 709,9 km sobre os 4.254,83 que faltavam: a mesma conta da Carga publicada.
		self.assertEqual((c["situacao"], c["cancelamento"]["conta"]["valor_do_trecho"]), ("Cancelado", 4178.56))

	def test_a_tela_de_quem_registrou_tem_as_cidades_e_a_divisao(self):
		frete = self.externo(**duas_entregas())["frete"]
		tela = self.como(self.eu, externo.abrir, frete["name"])["frete"]
		self.assertEqual([p["municipio"] for p in tela["paradas"]], ["Goiânia", "Uberlândia", "Campinas"])
		self.assertEqual(tela["divisao"], frete["divisao"])
		# Quem lê a Carga lê a mesma divisão no externo.
		self.assertEqual([x["valor"] for x in divisao.visao(carga.do_frete(frete["name"]))], [1745.17, 4254.83])

	def test_a_divisao_e_de_quem_registrou_e_quem_contratou_nao_vaza(self):
		desde = {"creation": [">=", now_datetime()]}
		v = self.na_parada(self.em_viagem(**duas_entregas()), 0)
		self.entregar(self.entregar(self.seguir(v), 1), 2)
		for ator in (self.outro_tac(), self.empresa):
			self.assertEqual(self.pela_api(ator, "/api/resource/Entrega da Carga?parent=Frete&limit=100").json.get("data") or [], [])
		for d in ("Aviso", "E-mail Simulado", "Error Log", "Evento de Auditoria", "Version"):
			texto = str(frappe.get_all(d, desde, ["*"]))
			self.assertNotIn("Madeireira", texto)
			self.assertNotIn(SO_NUMEROS, texto)


class TestNoExternoNaEstrada(ComVarias, ComRecusa):
	"""O que dá errado no Frete externo com mais de uma entrega: quem o registrou decide sozinho, entrega por entrega."""

	do_externo, externo, em_viagem = ComExterno.do_externo, ComExterno.externo, ComExterno.em_viagem

	def test_a_entrega_feita_vale_inteira_e_ele_conclui_sozinho_sem_aviso(self):
		v = self.entregar(self.seguir(self.na_parada(self.em_viagem(**duas_entregas()), 0)), 1)
		self.limpar_emails()
		tela = self.ocorrer(v, posicao={**dict(zip(("latitude", "longitude"), LOCAIS["Uberlândia"][3:])), "precisao": 12, "simulada": False})
		self.assertEqual((tela["situacao"], tela["decide"], tela["externo"]), ("Interrompida", True, True))
		nome = tela["ocorrencias"][0]["name"]
		self.assertIn("não tem Transbordo", self.como(self.eu, ocorrencia.restante, nome)["impedimento"])
		tela = self.concluir(nome, self.eu)
		self.assertEqual((tela["situacao"], tela["situacao_do_frete"], tela["recurso"]), ("Entregue", "Concluído", None))
		# 1.745,17 da entrega feita, e 406 dos 709,9 km sobre os 4.254,83 que faltavam: a mesma conta da Carga publicada.
		self.assertEqual(tela["ocorrencias"][0]["conta"]["valor_devido"], 4178.56)
		self.assertEqual((self.avisos_por_email(self.eu), self.avisos_por_email(self.empresa)), ([], []))

	def recusada_em_sao_paulo(self):
		"""(Viagem, Ocorrência, as chaves dos CT-e de São Paulo e de Campinas), com o MDF-e das duas aberto e o caminhão na primeira entrega."""
		dados = duas_entregas()
		dados["paradas"][1] = local("Entrega", "São Paulo", 2, 4)
		v = self.na_parada(self.em_viagem(**dados), 0)
		(nota,) = self.notas_da(v["frete"])
		feita = self.emitir_a(nota, percurso="MG")
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1, tipos=("Chegada",))
		return v, self.recusar(v), [d.chave for d in feita.documentos if d.tipo == "CT-e"]

	def descargas_do_mdfe_novo(self, v, vez=0):
		"""{UF de fim: {município de descarga: os CT-e}} dos MDF-e que valem, lidos do XML depois do Emitir."""
		mdfes = self.xmls(self.sair(self.notas_da(v["frete"])[vez].name, self.eu), "MDF-e")
		return {m.findtext(".//{*}UFFim"): {d.findtext("{*}cMunDescarga"): [x.text for x in d.iterfind(".//{*}chCTe")] for d in m.iterfind(".//{*}infMunDescarga")} for m in mdfes}

	def test_a_carga_recusada_numa_entrega_so_mexe_nela_e_ele_diz_onde_deixou(self):
		v, nome, _ctes = self.recusada_em_sao_paulo()
		caso = self.caso(v, self.eu)
		self.assertEqual((caso["responder_ate"], caso["pode_devolver"], caso["pode_indicar"]), (None, False, True))
		(nota,) = self.notas_da(v["frete"])
		self.assertEqual([bool(d.tentativa_hash) for d in nota.documentos if d.tipo == "CT-e"], [True, False])  # o insucesso é só do CT-e desta entrega
		self.preso(v)
		self.onde_deixar(nome, NO_MESMO_MUNICIPIO, self.eu)
		v = self.na_parada(self.ver(v["frete"]), 1, tipos=("Saída",))
		self.assertEqual(([p["situacao"] for p in v["paradas"][1:]], v["situacao"]), (["Recusada", "Pendente"], "Em trânsito"))
		(mdfe,) = self.xmls(self.notas_da(v["frete"])[0], "MDF-e")
		self.assertEqual(len(mdfe.findall(".//{*}chCTe")), 2)  # o mesmo MDF-e leva o caminhão até a outra entrega
		self.assertEqual((self.entregar(v, 2)["situacao"], self.situacao("Frete", v["frete"])), ("Entregue", "Concluído"))

	def test_a_recusada_que_vai_para_outra_cidade_pede_o_mdfe_novo_com_as_duas_descargas(self):
		v, nome, (de_sao_paulo, de_campinas) = self.recusada_em_sao_paulo()
		self.onde_deixar(nome, RIBEIRAO_PRETO, self.eu)
		self.assertRegex(self.caso(v, self.eu)["falta"], "Ribeirão Preto/SP.*encerra o MDF-e antigo no município desta entrega.*antes do Liberado")
		self.assertEqual(len(self.xmls(self.notas_da(v["frete"])[0], "MDF-e")), 1)  # com o antigo aberto, nada muda
		self.limpar_emails()
		self.evento(v, "Encerrar", local=EM_SAO_PAULO)
		self.assertIn("Emita o MDF-e do novo destino", self.avisos_por_email(self.eu))
		self.assertEqual(self.descargas_do_mdfe_novo(v), {"SP": {"3543402": [de_sao_paulo], "3509502": [de_campinas]}})
		self.assertIsNone(self.caso(v, self.eu)["falta"])
		v = self.na_parada(self.ver(v["frete"]), 1, tipos=("Saída",))
		self.assertEqual((v["paradas"][1]["situacao"], v["situacao"]), ("Recusada", "Em trânsito"))
		self.assertEqual((self.entregar(v, 2)["situacao"], self.situacao("Frete", v["frete"])), ("Entregue", "Concluído"))

	def saiu_sem_o_mdfe_novo(self, encerrou_em):
		"""(as descargas do MDF-e novo, a chave do CT-e de São Paulo, a de Campinas): o caminhão saiu antes, e o antigo só encerrou depois."""
		v, nome, ctes = self.recusada_em_sao_paulo()
		self.onde_deixar(nome, RIBEIRAO_PRETO, self.eu)
		v = self.na_parada(self.ver(v["frete"]), 1, tipos=("Saída",))
		self.assertEqual((v["paradas"][1]["situacao"], v["situacao"]), ("Recusada", "Em trânsito"))
		self.assertIn("encerra o MDF-e antigo", v["paradas"][1]["recusa"]["falta"])  # o app não prende, e continua lembrando
		self.evento(v, "Encerrar", local=encerrou_em)
		novas = self.descargas_do_mdfe_novo(v)
		self.assertIsNone(self.ver(v["frete"])["paradas"][1]["recusa"]["falta"])
		return novas, *ctes

	def test_o_caminhao_que_saiu_antes_do_mdfe_novo_ainda_leva_a_carga_recusada(self):
		novas, de_sao_paulo, de_campinas = self.saiu_sem_o_mdfe_novo(EM_SAO_PAULO)
		self.assertEqual(novas, {"SP": {"3543402": [de_sao_paulo], "3509502": [de_campinas]}})

	def test_quem_encerrou_no_destino_novo_ja_deixou_a_carga_recusada_la(self):
		novas, _de_sao_paulo, de_campinas = self.saiu_sem_o_mdfe_novo({"uf": "SP", "cod_mun": "3543402"})
		self.assertEqual(novas, {"SP": {"3509502": [de_campinas]}})

	def test_a_recusada_que_volta_a_quem_mandou_vai_no_mdfe_do_estado_dele(self):
		v, nome, (de_sao_paulo, de_campinas) = self.recusada_em_sao_paulo()
		self.onde_deixar(nome, DE_VOLTA, self.eu)
		self.evento(v, "Encerrar", local=EM_SAO_PAULO)
		self.assertEqual(self.descargas_do_mdfe_novo(v), {"GO": {"5208707": [de_sao_paulo]}, "SP": {"3509502": [de_campinas]}})

	def test_com_outra_nota_aberta_para_o_mesmo_estado_o_mdfe_novo_espera_ela_encerrar(self):
		dados = duas_coletas()
		dados["paradas"] = [dados["paradas"][0], local("Coleta", "Brasília", 1, 3), local("Entrega", "Uberlândia", 2, 5), dados["paradas"][2]]
		dados["divisao"] = [peso(1, 4, 10000), peso(2, 3, 15000)]
		v = self.na_parada(self.em_viagem(**dados), 0)
		self.emitir_a(self.notas_da(v["frete"])[0], percurso="MG")
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 1)
		segunda = self.emitir_a(self.notas_da(v["frete"])[1], percurso="GO")
		self.assertEqual(segunda.situacao, "Autorizada", segunda.motivo_situacao)
		v = self.na_parada(self.seguir(self.ver(v["frete"])), 2, tipos=("Chegada",))
		self.onde_deixar(self.recusar(v, parada=v["paradas"][2]["parada"]), NOUTRO_MUNICIPIO, self.eu)
		with patch.object(self, "nota", return_value=segunda):
			self.evento(v, "Encerrar", local={"uf": "MG", "cod_mun": "3170206"})
		with self.assertRaisesRegex(frappe.ValidationError, "encerrar a viagem de Goiânia para Campinas"):
			self.emitir(segunda.name)
		frappe.db.rollback()
		v = self.entregar(self.na_parada(self.ver(v["frete"]), 2, tipos=("Saída",)), 3)
		self.evento(v, "Encerrar")
		self.assertEqual(self.descargas_do_mdfe_novo(v, 1), {"SP": {"3509502": [d.chave for d in segunda.documentos if d.tipo == "CT-e"]}})
		self.assertEqual([x.text for x in self.xmls(segunda.reload(), "MDF-e")[0].iterfind(".//{*}UFPer")], ["MG"])  # de DF a SP, e não mais por GO
