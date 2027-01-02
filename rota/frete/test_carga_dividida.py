"""A Carga dividida entre duas Empresas (#117), como as pessoas logadas dos três lados.

MariaDB de verdade; o autorizador, o servidor de rota e a ANTT são os simulados, com o piso fictício de test_publicar_carga
(R$ 5,00 por km mais R$ 500,00, com 3 eixos). A primeira Empresa leva 10 t de Goiânia a São Paulo: 780 km, piso de R$ 4.400,00.
A segunda leva 8 t de Anápolis a Campinas: 669,9 km. O caminhão com as duas roda Goiânia, Anápolis, Campinas e São Paulo:
60 + 669,9 + 170,1 = 900 km, piso de R$ 5.000,00.
"""

import base64
import hashlib
from unittest import TestCase

import frappe
from frappe.utils import add_days, add_to_date, now_datetime

from rota.emissor import dacte
from rota.frete import agenda, atribuicao, cancelamento, carga, ciot, contratacao, dividida, divisao, guarda, localizacao, ocorrencia, pagamento, viagem
from rota.frete.test_cancelamento import A_390_KM, ComTrecho
from rota.frete.test_carga_recusada import EM_SAO_PAULO, NO_MESMO_MUNICIPIO, ComRecusa
from rota.frete.test_ciot import CIOT
from rota.frete.test_guarda import ComGuarda
from rota.frete.test_periodo import ComPeriodo
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_varias_paradas import ComVarias, local, nfe_de
from rota.frete.test_viagem import jpeg, onde_aparece, relogios
from rota.nucleo import cadastro, produtor

DA_PRIMEIRA, DA_SEGUNDA = 2600, 1900
SOMA = DA_PRIMEIRA + DA_SEGUNDA


def da_primeira(**mudancas):
	return {
		"paradas": [local("Coleta", "Goiânia", 1, 2), local("Entrega", "São Paulo", 4, 6)], "peso_kg": 10000, "valor": DA_PRIMEIRA, "adiantamento": 500,
		"produto": "Arroz em sacas", "modalidade": "Aceite imediato", "aceita_dividir": 1, **mudancas,
	}  # fmt: skip


def da_segunda(**mudancas):
	return {
		"paradas": [local("Coleta", "Anápolis", 1, 3), local("Entrega", "Campinas", 3, 5)], "peso_kg": 8000, "valor": DA_SEGUNDA, "adiantamento": 0,
		"produto": "Telha colonial", "modalidade": "Aceite imediato", "aceita_dividir": 1, **mudancas,
	}  # fmt: skip


class ComDividida(ComVarias):
	"""A chave ligada, a primeira Empresa (`empresa`), a segunda (`segunda`) e o Caminhoneiro (`eu`)."""

	def setUp(self):
		super().setUp()
		self.ligar(1)
		self.segunda = self.gestor()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Singles", {"doctype": "Parametros do Frete"})
		frappe.clear_document_cache("Parametros do Frete", "Parametros do Frete")
		super().tearDown()

	def ligar(self, sim):
		"""A equipe, no formulário do Desk."""
		frappe.get_doc("Parametros do Frete").update({"carga_dividida": sim}).save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição

	def primeira(self, **dados):
		dados = da_primeira(**dados)
		return self.aceitar(self.publicar(**dados)["name"], valor=dados["valor"])["name"]

	def juntar(self, junto, ator=None, **dados):
		"""A segunda Carga entra no caminhão do Frete `junto`."""
		dados = da_segunda(**dados)
		return self.aceitar(self.publicar(ator or self.segunda, **dados)["name"], valor=dados["valor"], junto=junto)["name"]

	def duas(self):
		um = self.primeira()
		return um, self.juntar(um)

	def fechar_o_caminhao(self, frete, soma=SOMA, pedagio=0):
		tela = self.como(self.eu, dividida.fechar, frete, soma, pedagio)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return tela

	def nao_registra(self, texto, frete):
		"""A chegada na coleta do Frete é recusada."""
		with self.assertRaisesRegex(frappe.ValidationError, texto):
			self.enviar(self.ver(frete))
		frappe.db.rollback()

	def prontas(self, pedagio=200):
		"""As duas no caminhão fechado, com o CIOT da primeira."""
		um, dois = self.duas()
		self.fechar_o_caminhao(um, pedagio=pedagio)
		self.registrar(um)
		self.limpar_emails()
		return um, dois

	def carregadas(self, um, dois, **campos):
		"""Coleta a primeira, emite e segue; coleta a segunda, emite de novo e segue."""
		v = self.na_parada(self.ver(um), 0)
		self.emitir_a(self.notas_da(um)[0], percurso="MG")
		self.seguir(self.ver(um))
		self.na_parada(self.ver(dois), 0)
		feita = self.emitir_a(self.notas_da(dois)[0], **campos)
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		self.seguir(self.ver(dois))
		return v, feita

	def textos_de(self, ator):
		return " ".join(f"{e.assunto} {e.texto}" for e in frappe.get_all("E-mail Simulado", {"destino": ator.email}, ["assunto", "texto"]))

	def cancelar(self, v, *args, **dados):
		saida = super().cancelar(v, *args, **dados)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição: o que corre depois dele, corre agora
		return saida

	def marca(self, frete):
		return frappe.db.get_value("Frete", frete, "dividida")


class TestChave(ComDividida):
	def test_nasce_desligada_e_diz_por_que(self):
		campo = frappe.get_meta("Parametros do Frete").get_field("carga_dividida")
		self.assertEqual(campo.default, "0")
		self.assertRegex(campo.description, "Jurídico")
		self.assertRegex(campo.description, "Parceiro do CIOT")

	def test_desligada_nada_muda(self):
		self.ligar(0)
		with self.assertRaisesRegex(frappe.ValidationError, "ainda não está liberada"):
			self.publicar(**da_primeira())
		with self.assertRaisesRegex(frappe.ValidationError, "piso"):  # sem a marca, o piso barra como sempre
			self.publicar(**da_primeira(aceita_dividir=0))
		frete = self.primeira(aceita_dividir=0, valor=PISO)
		self.assertIsNone(self.marca(frete))
		self.assertIsNone(self.ver(frete)["dividida"])
		self.registrar(frete)
		self.assertEqual(self.ver(frete)["faltam"], ["Vale-Pedágio"])

	def test_desligar_nao_mexe_no_caminhao_que_ja_vai_com_duas(self):
		um, dois = self.prontas()
		self.ligar(0)
		v = self.na_parada(self.ver(um), 0)
		self.assertEqual((v["situacao"], self.situacao("Viagem", self.ver(dois)["name"])), ("Carregado", "A caminho da coleta"))


class TestEntrar(ComDividida):
	def test_segunda_carga_entra_antes_da_saida_e_o_ciot_sai_como_fracionada(self):
		um = self.primeira()
		nome = self.publicar(self.segunda, **da_segunda())["name"]
		antes = self.como(self.eu, contratacao.condicoes, nome, junto=um)["dividir"]
		self.assertEqual([f["frete"] for f in antes["fretes"]], [um])
		self.assertEqual((antes["soma"], antes["km"], antes["piso"]), (SOMA, 900, 5000))
		self.assertIn("Faltam R$ 500,00", antes["aviso"].replace("\xa0", " "))  # avisa, e quem decide é ele
		cavalo = frappe.db.get_value("Veiculo", self.eu.veiculo, "tp_rod")
		frappe.db.set_value("Veiculo", self.eu.veiculo, "tp_rod", "03")  # ainda falta marcar o reboque: a tela abre, sem o piso
		sem_reboque = self.como(self.eu, contratacao.condicoes, nome, veiculo=self.eu.veiculo, junto=um)["dividir"]
		self.assertEqual((sem_reboque["soma"], sem_reboque["piso"], sem_reboque["junto"]), (SOMA, None, um))
		frappe.db.set_value("Veiculo", self.eu.veiculo, "tp_rod", cavalo)

		dois = self.aceitar(nome, valor=DA_SEGUNDA, junto=um)["name"]
		self.assertTrue(self.marca(um))
		self.assertEqual(self.marca(um), self.marca(dois))
		self.recusa("ainda não fechou", self.empresa, ciot.registrar, um, CIOT, frappe.db.get_value("Frete", um, "placas"))
		self.nao_registra("Fechar o caminhão", um)
		self.limpar_emails()

		tela = self.fechar_o_caminhao(um)
		self.assertEqual((tela["aberta"], len(tela["cargas"]), tela["soma"]), (False, 2, SOMA))
		self.assertEqual([p["municipio"] for p in tela["paradas"]], ["Goiânia", "Anápolis", "Campinas", "São Paulo"])
		self.assertIn("fracionada", self.textos_de(self.empresa))  # só agora, e só a quem contratou primeiro
		self.assertNotIn("Frete:", self.textos_de(self.segunda))
		self.recusa("quem contratou primeiro", self.segunda, ciot.registrar, dois, CIOT, frappe.db.get_value("Frete", dois, "placas"))
		self.registrar(um)
		self.assertEqual((self.ver(um)["faltam"], self.ver(dois)["faltam"]), ([], []))

	def test_segunda_carga_nao_entra_depois_que_o_caminhao_saiu_para_a_primeira_coleta(self):
		um = self.primeira()
		self.fechar_o_caminhao(um, soma=DA_PRIMEIRA)
		self.como(self.empresa, ciot.completar, um, PISO)
		self.registrar(um)
		nome = self.publicar(self.segunda, **da_segunda())["name"]
		self.recusa("já foi fechado", self.eu, contratacao.aceitar, nome, valor=DA_SEGUNDA, junto=um)
		self.pedagio(um)
		self.na_parada(self.ver(um), 0, tipos=("Chegada",))
		self.recusa("já foi fechado", self.eu, contratacao.aceitar, nome, valor=DA_SEGUNDA, junto=um)
		self.assertEqual(self.como(self.eu, contratacao.condicoes, nome)["dividir"]["fretes"], [])
		self.assertEqual(self.situacao("Carga", nome), "Publicada")

	def test_no_maximo_duas_empresas_e_so_se_as_duas_aceitaram_dividir(self):
		terceira = self.gestor()
		sozinha = self.publicar(self.segunda, **da_segunda(aceita_dividir=0, valor=PISO))["name"]
		um = self.primeira()
		self.recusa("não aceita ir com a de outra", self.eu, contratacao.aceitar, sozinha, valor=PISO, junto=um)
		da_mesma = self.publicar(**da_segunda())["name"]
		self.recusa("mesma Empresa", self.eu, contratacao.aceitar, da_mesma, valor=DA_SEGUNDA, junto=um)
		pesada = self.publicar(self.segunda, **da_segunda(peso_kg=25000))["name"]
		self.recusa("somam", self.eu, contratacao.aceitar, pesada, valor=DA_SEGUNDA, junto=um)
		self.juntar(um)
		outra = self.publicar(terceira, **da_segunda())["name"]
		self.recusa("duas Empresas", self.eu, contratacao.aceitar, outra, valor=DA_SEGUNDA, junto=um)

	def test_quem_nao_leva_nao_junta_carga_no_caminhao_dos_outros(self):
		um, outro = self.primeira(), self.outro_tac()
		nome = self.publicar(self.segunda, **da_segunda())["name"]
		self.recusa("Escolha um Frete seu", outro, contratacao.aceitar, nome, valor=DA_SEGUNDA, junto=um)
		for ator in (outro, self.empresa, self.segunda):
			self.recusa("", ator, dividida.ver, um, erro=frappe.PermissionError)
			self.recusa("", ator, dividida.fechar, um, DA_PRIMEIRA, erro=frappe.PermissionError)

	def test_os_horarios_da_primeira_sao_conferidos_de_novo(self):
		"""A segunda entrega tarde demais: o caminhão com as duas não chega a São Paulo dentro da janela da primeira."""
		um = self.primeira(paradas=[local("Coleta", "Goiânia", 1, 2), local("Entrega", "São Paulo", 3, 4)])
		tarde = [local("Coleta", "Anápolis", 9, 10), local("Entrega", "Campinas", 12, 13)]
		nome = self.publicar(self.segunda, **da_segunda(paradas=tarde))["name"]
		self.recusa("agenda|janela|horário", self.eu, contratacao.aceitar, nome, valor=DA_SEGUNDA, junto=um)
		self.assertEqual(self.situacao("Carga", nome), "Publicada")
		pedida = self.como(self.eu, agenda.pedir_revisao, nome, "Entrego antes", junto=um)  # uma pessoa confere a mesma conta
		self.assertEqual(pedida["revisao"]["situacao"], "Aberta")

	def test_pela_candidatura_a_empresa_escolhe_sem_saber_da_outra_carga(self):
		um = self.primeira()
		nome = self.publicar(self.segunda, **da_segunda(modalidade="Candidatura"))["name"]
		minha = self.como(self.eu, contratacao.candidatar, nome, valor=DA_SEGUNDA, junto=um)["name"]
		vistos = frappe.as_json(self.como(self.segunda, contratacao.candidatos, nome))
		for segredo in (um, "Rua de Goiânia", "Arroz"):
			self.nao_vaza(segredo, vistos)
		self.fechar_o_caminhao(um, soma=DA_PRIMEIRA)  # ele fechou sem esperar a escolha
		with self.assertRaises(frappe.ValidationError) as erro:
			self.como(self.segunda, contratacao.escolher, minha)
		self.nao_vaza("outra carga", str(erro.exception))
		self.nao_vaza("fechado", str(erro.exception))
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("Frete", {"carga": nome}))

	def test_o_caminhao_da_dividida_nao_troca_de_motorista_nem_de_placa(self):
		um, dois = self.duas()
		self.como(self.eu, cadastro.salvar_veiculo, nome=self.eu.veiculo, placa="TST2B22")  # o TAC tem um caminhão só: outro é outra placa
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		for frete in (um, dois):
			self.recusa("duas Empresas", self.eu, ciot.trocar_caminhao, frete, self.eu.veiculo)
			self.recusa("Carga dividida", self.eu, atribuicao.atribuir, self.ver(frete)["name"], None, self.eu.veiculo)


class TestReservado(ComPeriodo, ComDividida):
	def test_caminhao_reservado_por_contrato_nao_entra(self):
		self.ativo()
		frete = self.primeira(valor=PISO)  # da mesma Empresa do contrato, que pode usar o caminhão
		self.assertIsNone(self.marca(frete))
		nome = self.publicar(self.segunda, **da_segunda())["name"]
		self.recusa("reservado", self.eu, contratacao.aceitar, nome, valor=DA_SEGUNDA, junto=frete)


class TestAoMesmoTempo(ComDividida):
	def pessoa(self):
		return [("Pessoa", frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}))]

	def test_duas_segundas_empresas_ao_mesmo_tempo_so_uma_entra(self):
		terceira = self.gestor()
		um = self.primeira()
		nomes = [self.publicar(ator, **da_segunda())["name"] for ator in (self.segunda, terceira)]
		aparelhos = (self.eu, frappe._dict(vars(self.eu)))
		respostas = self.ao_mesmo_tempo([(a, "aceitar", {"carga": n, "valor": DA_SEGUNDA, "junto": um}) for a, n in zip(aparelhos, nomes)], self.pessoa())
		self.assertEqual(sorted(r.status_code for r in respostas), [200, 417], [r.get_data(as_text=True)[:600] for r in respostas])
		self.assertEqual(frappe.db.count("Frete", {"dividida": self.marca(um)}), 2)
		self.assertEqual(sorted(self.situacao("Carga", n) for n in nomes), ["Contratada", "Publicada"])

	def test_entrar_junto_com_o_fechar_o_caminhao(self):
		"""Quem chega depois é recusado: ele nunca fecha com uma soma que não viu, e ninguém entra no caminhão fechado."""
		um = self.primeira()
		nome = self.publicar(self.segunda, **da_segunda())["name"]
		respostas = self.ao_mesmo_tempo([
			(self.eu, "aceitar", {"carga": nome, "valor": DA_SEGUNDA, "junto": um}),
			(frappe._dict(vars(self.eu)), "rota.frete.dividida.fechar", {"frete": um, "soma": DA_PRIMEIRA}),
		], self.pessoa())  # fmt: skip
		textos = [r.get_data(as_text=True) for r in respostas]
		self.assertEqual(sorted(r.status_code for r in respostas), [200, 417], [t[:600] for t in textos])
		entrou, fechou = (r.status_code == 200 for r in respostas)
		self.assertEqual(frappe.db.count("Frete", {"dividida": self.marca(um)}), 2 if entrou else 1)
		self.assertEqual(bool(frappe.db.get_value("Frete", um, "dividida_fechada_em")), fechou)

	def test_fechar_de_novo_nao_muda_nada(self):
		um, dois = self.duas()
		self.recusa("mudaram agora", self.eu, dividida.fechar, um, DA_PRIMEIRA)  # a soma de antes de a segunda entrar
		for errado in ("cem", "1.500.50", "", "nan", -1):
			self.recusa("valor do pedágio", self.eu, dividida.fechar, um, SOMA, errado)
		self.assertIsNone(frappe.db.get_value("Frete", um, "dividida_fechada_em"))
		self.fechar_o_caminhao(um, pedagio=200)
		quando = frappe.db.get_value("Frete", um, "dividida_fechada_em")
		self.assertEqual(self.fechar_o_caminhao(dois, pedagio=900)["pedagio"], 200)
		self.assertEqual(frappe.db.get_value("Frete", um, "dividida_fechada_em"), quando)


class TestComUmaSo(ComDividida):
	def test_carga_dividida_com_uma_empresa_so_e_abaixo_do_piso_pede_complemento_ou_cancela_sem_culpa(self):
		daqui_a_dias = [local("Coleta", "Goiânia", 5, 6), local("Entrega", "São Paulo", 8, 10)]
		um = self.primeira(paradas=daqui_a_dias)
		self.recusa("ainda pode ir com outra carga", self.eu, ciot.desistir, um)  # ainda há tempo de outra entrar
		ciot.avisar_na_vespera()
		self.assertNotIn("Complete o valor até o piso da ANTT", self.avisos_por_email(self.empresa))
		with self.no_dia(4, "08:00:00"):  # a véspera
			ciot.avisar_na_vespera()
			self.assertIn("Complete o valor até o piso da ANTT", self.avisos_por_email(self.empresa))
			self.assertIn("Feche o caminhão", self.avisos_por_email(self.eu))
			tela = self.abrir(um)
			self.assertEqual(tela["falta_para_o_piso"], PISO - DA_PRIMEIRA)
			self.fechar_o_caminhao(um, soma=DA_PRIMEIRA)
			self.recusa("piso", self.empresa, ciot.registrar, um, CIOT, frappe.db.get_value("Frete", um, "placas"))
			self.como(self.empresa, ciot.completar, um, PISO)
			self.registrar(um)
			self.assertEqual(self.ver(um)["faltam"], ["Vale-Pedágio"])  # lotação, com a regra de sempre

	def test_sem_o_complemento_o_frete_cancela_sem_culpa(self):
		um = self.primeira()
		self.fechar_o_caminhao(um, soma=DA_PRIMEIRA)
		self.como(self.eu, ciot.desistir, um)
		self.assertEqual(frappe.db.get_value("Frete", um, ["situacao", "culpa"]), ("Cancelado", "Ninguém"))
		self.assertEqual(self.situacao("Carga", frappe.db.get_value("Frete", um, "carga")), "Publicada")  # aceita dividir: volta ao Mural


class TestCancelar(ComDividida):
	def test_uma_empresa_cancela_antes_da_primeira_coleta(self):
		um, dois = self.prontas()
		self.cancelar({"frete": um})
		self.assertEqual((self.situacao("Frete", um), self.situacao("Frete", dois)), ("Cancelado", "Contratado"))
		self.assertEqual([x.situacao for x in frappe.get_doc("Frete", um).ciots], ["A cancelar"])
		f = frappe.get_doc("Frete", dois)
		self.assertEqual((f.valor, f.pedagio, self.ver(dois)["faltam"]), (DA_SEGUNDA, 0, ["CIOT", "Vale-Pedágio"]))
		self.assertIn("lotação", self.textos_de(self.segunda))
		self.recusa("piso", self.segunda, ciot.registrar, dois, CIOT, f.placas)
		self.como(self.segunda, ciot.completar, dois, PISO)
		self.registrar(dois, "210987654321", ator=self.segunda)
		self.pedagio(dois, ator=self.segunda)
		self.assertEqual(self.ver(dois)["faltam"], [])
		outra = self.publicar(self.gestor(), **da_segunda())["name"]  # fechado, continua fechado
		self.recusa("já foi fechado", self.eu, contratacao.aceitar, outra, valor=DA_SEGUNDA, junto=dois)

	def test_uma_empresa_cancela_depois_da_primeira_coleta(self):
		um, dois = self.prontas()
		self.na_parada(self.ver(um), 0)
		self.cancelar({"frete": dois}, ator=self.segunda)
		self.assertEqual(self.situacao("Frete", dois), "Cancelado")
		f = frappe.get_doc("Frete", um)
		self.assertEqual((f.situacao, f.valor, [x.situacao for x in f.ciots]), ("Em execução", DA_PRIMEIRA, ["Registrado"]))  # o mesmo CIOT e o mesmo valor
		self.assertGreater(f.pedagio, 0)
		feita = self.emitir_a(self.notas_da(um)[0], percurso="MG")
		self.assertEqual(feita.situacao, "Autorizada", feita.motivo_situacao)
		v = self.entregar(self.seguir(self.ver(um)), 1)
		self.assertEqual(self.situacao("Frete", um), "Concluído")
		self.assertEqual((v["situacao"], [x.situacao for x in frappe.get_doc("Frete", um).ciots]), ("Entregue", ["A encerrar"]))

	def test_a_carga_cancelada_deixa_a_nota_que_ainda_nao_saiu(self):
		um, dois = self.prontas()
		self.na_parada(self.ver(um), 0)
		self.emitir_a(self.notas_da(um)[0], percurso="MG")
		self.seguir(self.ver(um))
		self.na_parada(self.ver(dois), 0)
		(nota,) = self.notas_da(dois)
		self.assertEqual(len(nota.entregas), 2)
		self.cancelar({"frete": dois}, ator=self.segunda)
		nota.reload()
		self.assertEqual((len(nota.entregas), len(nota.contratantes), nota.situacao), (1, 1, "Autorizada"))
		self.assertEqual(self.situacao("Frete", dois), "Cancelado")
		self.assertEqual(self.situacao("Frete", um), "Em execução")


class TestViagem(ComDividida):
	def test_inicia_o_trajeto_sem_numero_de_vale_pedagio_com_o_rateio_no_cte(self):
		um, dois = self.prontas(pedagio=200)
		self.recusa("rateado", self.empresa, ciot.informar_pedagio, um, frappe.db.get_value("Frete", um, "placas"), "11222333000181", "1", 100)
		_v, feita = self.carregadas(um, dois)
		self.assertEqual([self.situacao("Viagem", self.ver(f)["name"]) for f in (um, dois)], ["Em trânsito"] * 2)
		self.assertEqual([d.situacao for d in feita.documentos if d.tipo == "MDF-e"], ["Encerrado", "Autorizado"])  # um só aberto (F85)
		ctes, (mdfe,) = self.xmls(feita, "CT-e"), self.xmls(feita, "MDF-e")
		# 10.000 x 780 e 8.000 x 669,9: 59,2741% e 40,7259% de R$ 200,00
		self.assertEqual([frappe.db.get_value("Frete", f, "pedagio") for f in (um, dois)], [118.55, 81.45])
		self.assertEqual([[(c.findtext("{*}xNome"), c.findtext("{*}vComp")) for c in x.iterfind(".//{*}vPrest/{*}Comp")] for x in ctes], [
			[("FRETE", "2600.00"), ("PEDAGIO", "118.55")], [("FRETE", "1900.00"), ("PEDAGIO", "81.45")],
		])  # fmt: skip
		self.assertEqual([x.findtext(".//{*}vTPrest") for x in ctes], ["2718.55", "1981.45"])
		empresas = [produtor.documento(e.empresa) for e in (self.empresa, self.segunda)]
		self.assertEqual([c.text for c in mdfe.iterfind(".//{*}infContratante/{*}CNPJ")], empresas)
		self.assertEqual([(p.findtext("{*}CNPJ"), p.findtext("{*}vContrato")) for p in mdfe.iterfind(".//{*}infPag")], [*zip(empresas, ("2718.55", "1981.45"))])
		self.assertEqual(mdfe.findtext(".//{*}infCIOT/{*}CIOT"), CIOT)
		self.assertIsNone(mdfe.find(".//{*}valePed"))
		totais = [sum(p.valor for p in pagamento._parcelas(frappe.get_doc("Frete", f))) for f in (um, dois)]
		self.assertEqual(totais, [2718.55, 1981.45])  # o pedágio soma no valor a pagar

	def test_todas_as_coletas_antes_das_entregas_e_cada_frete_termina_no_seu(self):
		um, dois = self.prontas()
		v = self.na_parada(self.ver(um), 0)
		segunda = self.ver(dois)
		self.assertEqual(segunda["situacao"], "A caminho da coleta")  # o caminhão é um só
		self.nao_registra("Iniciar trajeto", dois)
		self.emitir_a(self.notas_da(um)[0], percurso="MG")
		v = self.seguir(self.ver(um))
		with self.assertRaisesRegex(frappe.ValidationError, "termine a coleta"):
			self.na_parada(v, 1, tipos=("Chegada",))
		frappe.db.rollback()
		self.na_parada(self.ver(dois), 0)
		self.emitir_a(self.notas_da(dois)[0])
		self.seguir(self.ver(dois))
		self.entregar(self.ver(dois), 1)
		self.assertEqual((self.situacao("Frete", dois), self.situacao("Frete", um)), ("Concluído", "Em execução"))
		self.assertEqual([x.situacao for x in frappe.get_doc("Frete", um).ciots], ["Registrado"])  # o CIOT vale até a última entrega
		self.entregar(self.ver(um), 1)
		self.assertEqual(self.situacao("Frete", um), "Concluído")
		self.assertEqual([x.situacao for x in frappe.get_doc("Frete", um).ciots], ["A encerrar"])

	def test_o_lembrete_do_ciot_conta_da_ultima_entrega_do_caminhao(self):
		um, dois = self.prontas()
		self.carregadas(um, dois)
		self.entregar(self.ver(dois), 1)
		self.entregar(self.ver(um), 1)
		frappe.db.set_value("Frete", um, "concluido_em", add_days(now_datetime(), -9))  # o que tem o CIOT terminou bem antes
		self.limpar_emails()
		with self.freeze_time(add_days(now_datetime(), 1)):
			for _vez in range(2):  # um lembrete por dia
				ciot.lembrar_a_encerrar()
		self.assertEqual(self.avisos_por_email(self.empresa), ["Encerre o CIOT"])

	def test_cada_empresa_paga_na_forma_que_combinou(self):
		"""A segunda paga por transferência: a conta se informa na coleta dela, e o PIX da primeira fica."""
		um = self.primeira()
		dois = self.juntar(um, forma_de_pagamento="Transferência bancária")
		self.fechar_o_caminhao(um)
		self.registrar(um)
		_v, feita = self.carregadas(um, dois, pagamento_banco="001", pagamento_agencia="1234")
		(mdfe,) = self.xmls(feita, "MDF-e")
		contas = [{x.tag.rpartition("}")[2]: x.text for x in p.find("{*}infBanc")} for p in mdfe.iterfind(".//{*}infPag")]
		self.assertEqual(contas, [{"PIX": "ze@exemplo.com"}, {"codBanco": "001", "codAgencia": "1234"}])

	def test_cada_mdfe_leva_o_percurso_da_estrada_e_nao_o_da_ordem_em_que_as_cargas_entraram(self):
		"""A segunda carga fica em Uberlândia, no caminho de Campinas: a estrada é GO, MG e SP."""
		um = self.primeira(paradas=[local("Coleta", "Goiânia", 1, 2), local("Entrega", "Campinas", 4, 6)])
		dois = self.juntar(um, paradas=[local("Coleta", "Anápolis", 1, 3), local("Entrega", "Uberlândia", 2, 4)])
		self.fechar_o_caminhao(um)
		self.registrar(um)
		_v, feita = self.carregadas(um, dois)
		mdfes = [(x.findtext(".//{*}UFFim"), [p.text for p in x.iterfind(".//{*}infPercurso/{*}UFPer")]) for x in self.xmls(feita, "MDF-e")]
		self.assertEqual(mdfes, [("SP", ["MG"]), ("MG", [])])

	def test_as_duas_na_mesma_cidade_saem_numa_nota_so(self):
		um = self.primeira()
		dois = self.juntar(um, paradas=[local("Coleta", "Goiânia", 1, 3), local("Entrega", "Campinas", 3, 5)])
		self.fechar_o_caminhao(um)
		self.registrar(um)
		self.na_parada(self.ver(um), 0)
		self.assertIsNone(frappe.db.get_value("Viagem", {"frete": um}, "nota_referencia"))  # espera a outra, que carrega na mesma cidade
		self.na_parada(self.ver(dois), 0)
		(nota,), (mesma,) = self.notas_da(um), self.notas_da(dois)
		self.assertEqual((nota.name, len(nota.entregas), len(nota.contratantes)), (mesma.name, 2, 2))

	def test_o_atraso_causado_por_uma_empresa_nao_conta_contra_quem_leva(self):
		um, dois = self.prontas()
		self.na_parada(self.ver(um), 0)
		self.emitir_a(self.notas_da(um)[0], percurso="MG")
		self.seguir(self.ver(um))
		self.na_parada(self.ver(dois), 0, tipos=("Chegada",))
		outra = frappe.get_doc("Viagem", {"frete": um})
		self.assertFalse(dividida.segurou(outra))
		parada = frappe.get_doc("Viagem", {"frete": dois}).paradas[0]
		frappe.db.set_value("Parada da Carga", parada.parada, "janela_fim", add_to_date(now_datetime(), minutes=1))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		with self.freeze_time(add_to_date(now_datetime(), hours=6)):
			self.na_parada(self.ver(dois), 0, tipos=("Saída",))
			self.assertTrue(dividida.segurou(outra))


class TestNaEstrada(ComDividida, ComTrecho):
	"""O caminhão com as duas cargas a bordo, que para ou é cancelado no caminho."""

	def a_bordo(self):
		um, dois = self.prontas()
		self.carregadas(um, dois)
		self.limpar_emails()
		return um, dois

	def test_a_conta_do_trecho_e_da_volta_nao_usa_o_piso_da_lotacao(self):
		um, dois = self.a_bordo()
		for frete, valor in ((um, DA_PRIMEIRA), (dois, DA_SEGUNDA)):
			f = frappe.get_doc("Frete", frete)
			metade = f.distancia_km / 2
			conta = cancelamento.valor_do_trecho(f, metade)
			self.assertEqual((conta["valor_do_trecho"], conta["piso_do_trecho"], conta["valor_devido"]), (valor / 2, 0, valor / 2))
			self.assertEqual(cancelamento.valor_da_volta(f, metade), valor / 2)

	def test_as_duas_empresas_sabem_que_o_caminhao_parou_e_que_seguiu(self):
		um, dois = self.a_bordo()
		v = self.ver(um)
		self.como(
			self.eu, ocorrencia.abrir, v["name"], "Pane", "Quebrou perto da fábrica da Lima", "id-da-pane", foto=base64.b64encode(jpeg()).decode(),
			foto_hash=hashlib.sha256(jpeg()).hexdigest(), relogios=relogios(), posicao=A_390_KM,
		)  # fmt: skip
		self.assertEqual(self.avisos_por_email(self.segunda), ["A Viagem parou"])
		self.assertNotIn("Lima", self.textos_de(self.segunda))
		with self.assertRaisesRegex(frappe.ValidationError, "nem depois de uma delas ser cancelada"):
			self.como(self.eu, cadastro.salvar_veiculo, nome=self.eu.veiculo, placa="TST2B22")
			self.como(self.eu, ciot.trocar_caminhao, um, self.eu.veiculo)
		frappe.db.rollback()
		self.como(self.eu, ocorrencia.retomar, v["name"], relogios=relogios())
		self.assertIn("A Viagem seguiu", self.avisos_por_email(self.segunda))

	def parar(self, frete, descricao="Quebrou perto da fábrica da Lima"):
		"""Quem leva abre a Ocorrência de pane neste Frete."""
		return self.como(
			self.eu, ocorrencia.abrir, self.ver(frete)["name"], "Pane", descricao, frappe.generate_hash(),
			foto=base64.b64encode(jpeg()).decode(), foto_hash=hashlib.sha256(jpeg()).hexdigest(), relogios=relogios(), posicao=A_390_KM,
		)  # fmt: skip

	def test_o_caminhao_com_duas_cargas_quebra_e_cada_um_le_com_quem_falar_e_o_que_fazer_com_os_documentos(self):
		um, dois = self.a_bordo()
		self.parar(um)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		fim = f"{self.como(self.empresa, ciot.abrir, um)['ciot']['fim_previsto']:%d/%m/%Y}"
		sozinha = f"Se ninguém encerrar, a ANTT encerra sozinha 5 dias depois do término previsto ({fim}). Se a parada for passar disso, "
		de_quem_leva = [
			"Este caminhão saiu para levar a carga de duas Empresas, e o app não troca o caminhão na estrada. Antes de mexer na carga, fale com cada Empresa que tem carga nele.",
			"Cada carga tem a sua Viagem no app. Se nenhuma das duas puder seguir, abra uma Ocorrência em cada Viagem: a Empresa só escolhe o que fazer na que está parada.",
			f"O CIOT é um só para as duas cargas e continua aberto: parar a Viagem não o encerra. Quem encerra é a Empresa que o gerou, e só depois que os dois Fretes terminarem. {sozinha}a Empresa que o gerou vê a retificação com o parceiro antes.",
			"O MDF-e também continua aberto. Quem emitiu só o encerra se o caminhão não for mais seguir, no município onde ele parou. Se ele seguir, o mesmo MDF-e vale. Encerrar vale para todas as cargas que estão nele.",
		]
		da_empresa = "Este caminhão saiu para levar a carga de duas Empresas, e o app não troca o caminhão na estrada. Antes de mexer na sua carga, fale com quem leva."
		do_ciot = f"O CIOT é um só para as duas cargas e continua aberto: parar a Viagem não o encerra. Quem encerra é você, que o gerou, e só depois que os dois Fretes terminarem. {sozinha}veja a retificação com o parceiro antes."
		peca = "A sua Viagem não está parada no app. Se a sua carga não puder seguir, peça a quem leva para abrir uma Ocorrência nela: aí você escolhe o que fazer."
		de_quem_leva_tela, da_outra_carga = (self.como(self.eu, ocorrencia.ver, x) for x in (um, dois))
		primeira, segunda = self.como(self.empresa, ocorrencia.ver, um), self.como(self.segunda, ocorrencia.ver, dois)
		self.assertEqual([x["pode_trocar"] for x in (de_quem_leva_tela, da_outra_carga, primeira, segunda)], [False] * 4)
		self.assertEqual((de_quem_leva_tela["o_que_fazer"], da_outra_carga["o_que_fazer"]), (de_quem_leva, de_quem_leva))
		self.assertEqual(primeira["o_que_fazer"], [da_empresa, do_ciot, de_quem_leva[3]])
		self.assertEqual(segunda["o_que_fazer"], [da_empresa, peca, de_quem_leva[2], de_quem_leva[3]])
		self.assertIn("Antes de mexer na sua carga, fale com quem leva", self.textos_de(self.segunda))
		self.nada_da_outra(um, dois)

		self.parar(dois, "O motor não pega")  # nenhuma das duas segue: a outra Empresa também escolhe
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		segunda = self.como(self.segunda, ocorrencia.ver, dois)
		self.assertEqual((segunda["o_que_fazer"], segunda["ocorrencias"][0]["pode_escolher"]), ([da_empresa, *de_quem_leva[2:]], True))
		self.assertEqual(self.como(self.eu, ocorrencia.ver, um)["o_que_fazer"], [de_quem_leva[0], *de_quem_leva[2:]])

		self.como(self.empresa, ocorrencia.concluir_parcial, primeira["ocorrencias"][0]["name"])  # uma termina no caminho
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		nao_encerre = "Não encerre agora, por causa deste Frete, o CIOT nem o MDF-e que também leva a outra carga: os dois ainda valem para ela."
		self.assertEqual([self.como(ator, ocorrencia.ver, um)["o_que_fazer"] for ator in (self.eu, self.empresa)], [["A outra carga deste caminhão continua na Viagem dela. " + nao_encerre], [nao_encerre]])
		self.assertEqual([x.situacao for x in frappe.get_doc("Frete", um).ciots], ["Registrado"])
		self.assertFalse(self.como(self.eu, ocorrencia.ver, dois)["pode_trocar"])
		self.nada_da_outra(um, dois)

		self.como(self.segunda, ocorrencia.concluir_parcial, segunda["ocorrencias"][0]["name"])  # e a outra: agora se encerra
		self.assertEqual([x.situacao for x in frappe.get_doc("Frete", um).ciots], ["A encerrar"])
		texto = " ".join(self.como(self.eu, ocorrencia.ver, um)["o_que_fazer"])
		self.assertIn("encerra o MDF-e no município onde o caminhão parou", texto)
		self.assertIn("O CIOT ainda precisa ser encerrado por quem o gerou", texto)

	def test_sem_a_data_de_fim_do_ciot_a_frase_das_duas_cargas_sai_sem_ela(self):
		um, dois = self.a_bordo()
		self.parar(um)
		frappe.db.set_value("CIOT do Frete", {"parent": um}, "fim_previsto", None)
		for ator, frete, quem in ((self.empresa, um, "veja a"), (self.segunda, dois, "a Empresa que o gerou vê a"), (self.eu, um, "a Empresa que o gerou vê a")):
			texto = " ".join(self.como(ator, ocorrencia.ver, frete)["o_que_fazer"])
			self.assertIn(f"a ANTT encerra sozinha 5 dias depois do término previsto. Se a parada for passar disso, {quem} retificação com o parceiro antes.", texto)

	def nada_da_outra(self, um, dois):
		"""Nem a tela nem os avisos de uma Empresa dizem nome, valor, lugar ou carga da outra."""
		for ator, frete, da_outra in (
			(self.empresa, um, (self.segunda.empresa, dois, "Anápolis", "Campinas", "Telha", "1900")),
			(self.segunda, dois, (self.empresa.empresa, um, "Rua de Goiânia", "São Paulo", "Arroz", "2600", "Lima")),
		):
			texto = frappe.as_json(self.como(ator, ocorrencia.ver, frete)) + self.textos_de(ator)
			for segredo in da_outra:
				with self.subTest(segredo=segredo):
					self.nao_vaza(segredo, texto)

	def test_uma_cancela_na_estrada_e_o_caminhao_quebra_depois_sem_oferecer_a_troca(self):
		um, dois = self.a_bordo()
		self.cancelar({"frete": dois}, ator=self.segunda)
		self.parar(um)
		tela = self.como(self.eu, ocorrencia.ver, um)
		self.assertFalse(tela["pode_trocar"])
		self.assertIn("fale com cada Empresa que tem carga nele", tela["o_que_fazer"][0])
		self.assertNotIn("em cada Viagem", " ".join(tela["o_que_fazer"]))


class TestRecusaNaEntrega(ComDividida, ComRecusa):
	def test_a_carga_recusada_de_uma_empresa_nao_mexe_na_da_outra(self):
		um, dois = self.prontas()
		self.carregadas(um, dois)
		da_outra = self.ver(um)
		self.limpar_emails()
		v = self.na_parada(self.ver(dois), 1, tipos=("Chegada",))
		nome = self.recusar(v)
		self.recusa("", self.empresa, ocorrencia.onde_deixar, nome, **NO_MESMO_MUNICIPIO, erro=(frappe.PermissionError, frappe.ValidationError))  # quem decide é só a Empresa daquela carga
		volta = self.como(self.segunda, ocorrencia.restante, nome)
		self.assertEqual((volta["peso_kg"], volta["coleta"]["municipio"], volta["entrega"]["municipio"]), (8000, "Campinas", "Anápolis"))
		(nota,) = self.notas_da(dois)
		self.assertEqual([bool(d.tentativa_hash) for d in nota.documentos if d.tipo == "CT-e"], [False, True])  # o insucesso é só do CT-e dela

		self.onde_deixar(nome, NO_MESMO_MUNICIPIO, self.segunda)
		self.evento(v, "Encerrar", local={"uf": "SP", "cod_mun": "3509502"})
		feita = self.sair(nota.name, self.eu)
		mdfe = self.xmls(feita, "MDF-e")[-1]
		self.assertEqual({x.text for x in mdfe.iterfind(".//{*}cMunDescarga")}, {EM_SAO_PAULO["cod_mun"]})
		self.assertEqual(len(mdfe.findall(".//{*}chCTe")), 2)  # a carga da outra continua no MDF-e novo
		self.assertEqual([d.situacao for d in feita.documentos if d.tipo == "MDF-e"][-1], "Autorizado")

		v = self.na_parada(self.ver(dois), 1, tipos=("Saída",))
		self.assertEqual((v["paradas"][1]["situacao"], v["situacao"], self.situacao("Frete", dois)), ("Recusada", "Entregue", "Concluído"))
		self.assertEqual(self.ver(um)["paradas"], da_outra["paradas"])
		vista = frappe.as_json([self.como(self.empresa, viagem.abrir, um), self.como(self.empresa, ocorrencia.ver, um)]) + self.textos_de(self.empresa)
		for segredo in (nome, "ecusad", "ecusou", "Armazém Fictício", dois):
			self.nao_vaza(segredo, vista)
		self.entregar(self.ver(um), 1)
		self.assertEqual((self.situacao("Frete", um), self.situacao("Viagem", self.ver(um)["name"])), ("Concluído", "Entregue"))
		self.assertEqual([x.situacao for x in frappe.get_doc("Frete", um).ciots], ["A encerrar"])

	def test_a_carga_recusada_nao_vai_para_o_estado_da_outra_e_a_empresa_nao_sabe_por_que(self):
		"""A outra vai para São Paulo com outro MDF-e: a SEFAZ não aceita dois da mesma placa para o mesmo estado (611)."""
		um = self.primeira()
		dois = self.juntar(um, paradas=[local("Coleta", "Brasília", 1, 3), local("Entrega", "Uberlândia", 2, 4)])  # coleta em outro estado: outra Nota
		self.fechar_o_caminhao(um)
		self.registrar(um)
		self.carregadas(um, dois, percurso="GO")
		nome = self.recusar(self.na_parada(self.ver(dois), 1, tipos=("Chegada",)))
		with self.assertRaisesRegex(frappe.ValidationError, "não pode levar a carga para SP agora") as erro:
			self.onde_deixar(nome, NO_MESMO_MUNICIPIO, self.segunda)
		self.nao_vaza("outra entrega", str(erro.exception))
		frappe.db.rollback()


class TestGuarda(ComDividida, ComGuarda):
	"""O fim do prazo e a exclusão de conta (#124): cada Frete tem o prazo e o processo dele."""

	def entregues(self):
		"""As duas entregues, com um ponto do trajeto meia hora antes da entrega da segunda e outro meia hora depois, os dois
		mandados pela Viagem da primeira."""
		um, dois = self.prontas()
		self.carregadas(um, dois)
		v = self.ver(um)
		self.assertEqual(self.mandar(v, self.ponto(), self.ponto())["recebidos"], 2)
		self.entregar(self.ver(dois), 1)
		self.entregar(self.ver(um), 1)
		fim = frappe.get_doc("Viagem", {"frete": dois}).paradas[-1].chegou_em
		for p, minutos in zip(self.pontos(v), (-30, 30)):
			frappe.db.set_value("Ponto do Trajeto", p.name, "hora", add_to_date(fim, minutes=minutos))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return self.ver(um), self.ver(dois)

	def test_o_processo_de_uma_nao_perde_nem_guarda_os_dados_da_outra(self):
		um, dois = self.entregues()
		candidatura = frappe.get_doc({
			"doctype": "Candidatura", "carga": dois["carga"], "situacao": "Escolhida", "junto": um["frete"],
			"caminhoneiro": frappe.db.get_value("Frete", dois["frete"], "caminhoneiro"),
		}).insert(ignore_permissions=True, ignore_mandatory=True).name  # fmt: skip
		self.processo(dois, 1)
		with self.daqui_a(days=40):
			localizacao.apagar()
		self.assertEqual((len(self.pontos(um)), len(self.pontos(dois))), (0, 1))  # o de depois da entrega dela é só da outra
		with self.no_fim(um, 1):
			guarda.diario()
			self.assertEqual((self.existe(um), self.existe(dois)), (False, True))
			self.assertEqual((len(self.pontos(dois)), self.eventos(um)[1]), (1, 0))
			self.assertGreater(self.eventos(dois)[1], 0)
			self.assertEqual(onde_aparece(um["frete"], um["name"], um["carga"]) - {"Carga.name", "Parada da Carga.parent", "Version de Carga"}, set())
			self.assertEqual(frappe.db.get_value("Frete", dois["frete"], ["dividida", "condutor_cpf"]), (None, self.eu.cpf))
			self.assertIsNone(frappe.db.get_value("Candidatura", candidatura, "junto"))
			self.assertIsNone(dividida.retrato(frappe.get_doc("Frete", dois["frete"]), True))
			self.processo(dois, 0)
			guarda.diario()
			self.assertEqual((self.existe(dois), len(self.pontos(dois))), (False, 0))

	def test_excluida_a_conta_so_a_que_tem_processo_guarda_quem_dirigiu(self):
		um, dois = self.entregues()
		self.processo(dois, 1)
		self.excluir()
		self.assertEqual([frappe.db.get_value("Frete", v["frete"], "condutor_cpf") for v in (um, dois)], [None, self.eu.cpf])
		self.assertEqual((len(self.pontos(um)), len(self.pontos(dois))), (0, 1))

	def test_sem_processo_a_conta_leva_todos_os_pontos(self):
		um, dois = self.entregues()
		self.excluir()
		self.assertEqual((self.pontos(um), self.pontos(dois)), ([], []))

	def test_a_nota_que_nunca_saiu_vai_com_as_duas_contratantes(self):
		um = self.primeira()
		dois = self.juntar(um, paradas=[local("Coleta", "Goiânia", 1, 3), local("Entrega", "Campinas", 3, 5)])
		self.fechar_o_caminhao(um)
		self.registrar(um)
		self.na_parada(self.ver(um), 0)
		self.na_parada(self.ver(dois), 0)
		(nota,) = self.notas_da(um)
		self.assertEqual(frappe.db.count("Contratante da Nota", {"parent": nota.name}), 2)
		self.excluir()
		self.assertFalse(frappe.db.exists("Nota", nota.name))
		self.assertEqual(frappe.db.count("Contratante da Nota", {"parent": nota.name}), 0)


class TestVazamento(ComDividida):
	"""Nenhuma Empresa vê nome, endereço, produto, documento ou valor da outra."""

	def tudo_que_ve(self, ator, frete):
		nome, v = frappe.db.get_value("Frete", frete, "carga"), frappe.db.get_value("Viagem", {"frete": frete})
		telas = [
			(viagem.abrir, frete), (ciot.abrir, frete), (contratacao.meus,), (contratacao.da_carga, nome), (pagamento.meus,), (cancelamento.abrir, frete),
			(localizacao.ver, v), (ocorrencia.ver, frete), (carga.minhas,), (carga.ler, nome),
		]  # fmt: skip
		textos = [frappe.as_json(self.como(ator, *t)) for t in telas]
		for doctype, um_deles in (("Frete", frete), ("Viagem", v), ("Carga", nome)):
			textos += [self.pela_api(ator, f"/api/resource/{doctype}{fim}").get_data(as_text=True) for fim in (f"/{um_deles}", '?limit=100&fields=["*"]')]
		return " ".join([*textos, self.textos_de(ator)])

	def segredos(self, ator, frete, *mais):
		nome, v = frappe.db.get_value("Frete", frete, "carga"), frappe.db.get_value("Viagem", {"frete": frete})
		return [produtor.documento(ator.empresa), ator.empresa, frete, nome, v, *mais]

	def dos_dois_lados(self, um, dois):
		return (
			(self.empresa, um, self.segredos(self.segunda, dois, "Anápolis", "Campinas", "Telha", "1900", "1981.45", "81.45")),
			(self.segunda, dois, self.segredos(self.empresa, um, "Rua de Goiânia", "São Paulo", "Arroz", "2600", "2718.55", "118.55")),
		)  # fmt: skip

	def test_da_entrada_ate_o_trajeto_nada_da_outra_aparece(self):
		um, dois = self.duas()
		for ator, frete, segredos in self.dos_dois_lados(um, dois):
			texto = self.tudo_que_ve(ator, frete)
			for segredo in segredos:
				with self.subTest("aberto", segredo=segredo):
					self.nao_vaza(segredo, texto)
		self.fechar_o_caminhao(um, pedagio=200)
		self.registrar(um)
		_v, nota = self.carregadas(um, dois)
		da_primeira_, da_segunda_ = (d.chave for d in nota.documentos if d.tipo == "CT-e")
		for (ator, frete, segredos), cte_da_outra in zip(self.dos_dois_lados(um, dois), (da_segunda_, da_primeira_)):
			texto = self.tudo_que_ve(ator, frete)
			for segredo in [*segredos, nota.name, cte_da_outra]:
				with self.subTest("em trânsito", segredo=segredo):
					self.nao_vaza(segredo, texto)
			visto = self.ver(frete, ator)["dividida"]  # só que há mais uma carga, e o horário ocupado
			self.assertEqual(set(visto), {"aberta", "mais_uma", "com_duas", "gera_o_ciot", "ocupado"})
			self.assertEqual(set(visto["ocupado"]), {"inicio", "fim"})

	def test_a_api_por_doctype_nega_o_que_e_da_outra(self):
		um, dois = self.prontas()
		self.carregadas(um, dois)
		(nota,) = self.notas_da(um)
		for ator, alheio in ((self.empresa, dois), (self.segunda, um)):
			nomes = {"Frete": alheio, "Viagem": frappe.db.get_value("Viagem", {"frete": alheio}), "Carga": frappe.db.get_value("Frete", alheio, "carga"), "Nota": nota.name}
			for doctype, nome in nomes.items():
				with self.subTest(doctype):
					self.assertEqual(self.pela_api(ator, f"/api/resource/{doctype}/{nome}").status_code, 404 if doctype == "Nota" else 403)  # a Nota responde como a que não existe
					self.nao_vaza(nome, self.pela_api(ator, f"/api/resource/{doctype}?limit=100").get_data(as_text=True))
			for tabela, pai in (("Entrega%20da%20Nota", "Nota"), ("Contratante%20da%20Nota", "Nota"), ("Documento%20da%20Nota", "Nota"), ("CIOT%20do%20Frete", "Frete")):
				lido = self.pela_api(ator, f'/api/resource/{tabela}?parent={pai}&limit=100&fields=["*"]').get_data(as_text=True)
				self.nao_vaza(nomes[pai], lido)
			self.assertEqual(self.pela_api(ator, "/api/resource/Evento%20de%20Auditoria?limit=1").status_code, 403)
			proprio = um if alheio == dois else dois
			self.nao_vaza(self.marca(proprio), self.pela_api(ator, f"/api/resource/Frete/{proprio}").get_data(as_text=True))  # a marca liga os dois

	def test_nenhuma_das_duas_baixa_os_documentos_e_o_cte_de_uma_nao_traz_a_outra(self):
		um, dois = self.prontas()
		_v, nota = self.carregadas(um, dois)
		for ator in (self.empresa, self.segunda):
			for d in nota.documentos:
				for formato in ("pdf", "xml"):
					caminho = f"/api/method/rota.emissor.emissao.baixar?nota={nota.name}&tipo={d.tipo}&formato={formato}&chave={d.chave}"
					self.assertEqual(self.pela_api(ator, caminho).status_code, 404)  # como a Nota que não existe
		ctes = [d for d in nota.documentos if d.tipo == "CT-e"]
		do_xml = (
			(ctes[0], [produtor.documento(self.segunda.empresa), "Campinas", nfe_de("Anápolis", "Campinas"), "1900.00", "81.45", "1981.45"]),
			(ctes[1], [produtor.documento(self.empresa.empresa), "São Paulo", nfe_de("Goiânia", "São Paulo"), "2600.00", "118.55", "2718.55"]),
		)  # fmt: skip
		for documento, segredos in do_xml:
			for segredo in segredos:
				with self.subTest(grupo=documento.grupo, segredo=segredo):
					self.nao_vaza(segredo, documento.xml)
					self.nao_vaza(segredo, dacte.html(nota, documento))  # o PDF sai deste HTML

	def test_quem_leva_ve_as_duas(self):
		um, dois = self.duas()
		self.assertEqual((self.ver(um)["dividida"]["outro"]["frete"], self.ver(dois)["dividida"]["outro"]["frete"]), (dois, um))
		self.assertEqual([c["frete"] for c in self.como(self.eu, dividida.ver, dois)["cargas"]], [dois, um])


class TestContas(TestCase):
	def test_o_rateio_do_pedagio_fecha_no_centavo(self):
		self.assertEqual(divisao.partes(100, [1, 1, 1]), [33.33, 33.33, 33.34])
