"""Só um trecho da viagem: o redespacho e o intermediário, com Expedidor e Recebedor, do salvar ao XML no XSD oficial."""

import frappe
from lxml import etree

from rota.emissor import correcao, dfe, emissao
from rota.emissor.test_emissao import Emissao, endereco, nota_completa
from rota.emissor.test_subcontratacao import cte_da_transportadora, transportadora
from rota.emissor.test_varias_coletas import goiania_para_uberlandia_e_campinas


CTE_DELA = cte_da_transportadora()


class TestRedespacho(Emissao):
	def nota(self, *pontas, de=None, **mudancas):
		partes = de or nota_completa()["participantes"]
		quem = {
			"Expedidor": {**transportadora(), "papel": "Expedidor", **endereco("5201108", "Anápolis", "GO", "75000000")},
			"Recebedor": {"papel": "Recebedor", "documento": "77888999000181", "nome": "DEPOSITO FICTICIO", **endereco("3106200", "Belo Horizonte", "MG", "30110000")},
		}  # fmt: skip
		return self.nova_nota(**{
			"participantes": [*partes, transportadora(), *(quem[p] for p in pontas)],
			"subcontratacao": 1, "trecho": 1, "cte_transportadora": CTE_DELA, "mdfe_transportadora": "Não, eu gerencio a viagem", **mudancas,
		})  # fmt: skip

	def cte(self, nota):
		return etree.fromstring(self.documento(nota, "CT-e").xml.encode())

	def test_quem_entrega_o_trecho_final_sai_como_redespacho_e_a_viagem_comeca_no_expedidor(self):
		nota = self.emitir_e_processar(self.nota("Expedidor"))
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		raiz = self.cte(nota)
		self.assertEqual([raiz.findtext(f".//{{*}}{c}") for c in ("tpServ", "xMunIni", "xMunFim", "CFOP")], ["2", "Anápolis", "Uberlândia", "6351"])
		# Quem paga é a mesma transportadora que entrega a carga: vai no papel dela, e não como "outro" (rejeição 799).
		self.assertEqual((raiz.findtext(".//{*}toma3/{*}toma"), raiz.find(".//{*}toma4")), ("1", None))
		self.assertEqual(raiz.findtext(".//{*}docAnt//{*}chCTe"), CTE_DELA)
		self.assertIsNotNone(raiz.find(".//{*}infDoc"))
		self.assertEqual(nota.cep_carga, "75000000")

	def test_do_deposito_da_transportadora_para_dois_estados_sai_um_redespacho_por_entrega(self):
		viagem = goiania_para_uberlandia_e_campinas()
		um, outro = CTE_DELA, cte_da_transportadora(778)
		nota = self.emitir_e_processar(self.nota("Expedidor", **{
			**{c: v for c, v in viagem.items() if c != "participantes"}, "valor_frete": 900,
			"entregas": [{**e, "cte_transportadora": c} for e, c in zip(viagem["entregas"], (um, outro), strict=True)],
		}, de=viagem["participantes"]))  # fmt: skip

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		vistos = []
		for d in nota.documentos:
			raiz = etree.fromstring(d.xml.encode())
			if d.tipo == "CT-e":
				dfe.validar(raiz, dfe.CTE)
				vistos.append([raiz.findtext(f".//{{*}}{c}") for c in ("tpServ", "xMunIni", "xMunFim")] + [raiz.findtext(".//{*}docAnt//{*}chCTe")])
				self.assertIsNotNone(raiz.find(".//{*}exped"))
			else:
				self.assertEqual([m.text for m in raiz.findall(".//{*}cMunCarrega")], ["5201108"])
		self.assertEqual(vistos, [["2", "Anápolis", "Uberlândia", um], ["2", "Anápolis", "Campinas", outro]])
		self.assertEqual(sorted(d.grupo for d in nota.documentos if d.tipo == "MDF-e"), ["MG", "SP"])

	def test_o_trecho_do_meio_e_redespacho_intermediario_sem_os_documentos_da_carga(self):
		nota = self.emitir_e_processar(self.nota("Expedidor", "Recebedor"))
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		raiz = self.cte(nota)
		self.assertEqual((raiz.findtext(".//{*}tpServ"), raiz.findtext(".//{*}xMunFim"), raiz.find(".//{*}infDoc")), ("3", "Belo Horizonte", None))
		self.assertEqual(raiz.findtext(".//{*}receb/{*}CNPJ"), "77888999000181")

	def test_sem_dizer_a_ponta_nao_emite_e_o_trajeto_todo_segue_subcontratacao(self):
		nota = self.nota()
		self.assertIn("só um trecho", " ".join(self.como(self.eu, emissao.ler, nota)["pendencias"]))
		toda = self.emitir_e_processar(self.nota("Expedidor", trecho=0))
		self.assertEqual((self.cte(toda).findtext(".//{*}tpServ"), self.cte(toda).findtext(".//{*}xMunIni")), ("1", "Goiânia"))
		self.assertFalse(toda.participante("Expedidor"))
		sem_transportadora = self.nota("Expedidor", subcontratacao=0)
		self.assertEqual(frappe.db.get_value("Nota", sem_transportadora, "trecho"), 0)

	def test_o_substituto_de_um_redespacho_repete_o_servico_e_as_pontas(self):
		nota = self.emitir_e_processar(self.nota("Expedidor"))
		nome = self.pela_fila(self.eu, correcao.preparar, nota.name, "valor_a_mais", valor=1000)
		frappe.db.commit()  # nosemgrep
		nova = self.emitir_e_processar(nome)
		self.assertEqual(nova.situacao, "Autorizada", nova.motivo_situacao)
		raiz = self.cte(nova)
		self.assertEqual([raiz.findtext(f".//{{*}}{c}") for c in ("tpCTe", "tpServ", "xMunIni")], ["3", "2", "Anápolis"])
		self.assertIsNotNone(raiz.find(".//{*}exped"))
