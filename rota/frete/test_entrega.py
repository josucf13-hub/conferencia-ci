"""Entrega, Recebedor e conclusão (#102), como as pessoas logadas: o Caminhoneiro, a Empresa e quem recebe.

MariaDB de verdade. O XML da NF-e é fictício, com o resumo (digest) calculado como na norma.
"""

import base64
import hashlib
import json
import re

import frappe
from frappe.utils import add_days, add_to_date, get_datetime, now_datetime
from lxml import etree

from rota.emissor import eventos, prontidao
from rota.emissor.assinatura import c14n
from rota.emissor.test_danfe import chave_nfe, xml_nfe
from rota.frete import ciot, recebedor
from rota.frete.test_viagem import ENTREGA, ComViagem
from rota.nucleo import aparelho
from rota.nucleo.documentos import completar_cnpj

FALTA = "comprovante"
CHAVE = chave_nfe()
DESTINATARIO = completar_cnpj("445556660001")


def nfe(chave=CHAVE, documento=DESTINATARIO, email="recebimento@exemplo.com", mexida=False, autorizada=True):
	"""O XML da NF-e fictícia, em base64, com o destinatário e o e-mail dele e o resumo que a SEFAZ devolve no protocolo."""
	tipo = "CNPJ" if len(documento) == 14 else "CPF"
	xml = xml_nfe(chave).replace("<CNPJ>44555666000181</CNPJ>", f"<{tipo}>{documento}</{tipo}>")
	xml = xml.replace("</IE></dest>", f"</IE>{f'<email>{email}</email>' if email else ''}</dest>")
	resumo = base64.b64encode(hashlib.sha1(c14n(etree.fromstring(xml.encode())[0][0])).digest()).decode()  # noqa: S324
	xml = xml.replace("<digVal>x</digVal>", f"<digVal>{resumo}</digVal>")
	if mexida:
		xml = xml.replace(f"<email>{email}</email>", "<email>outro@exemplo.com</email>")
	if not autorizada:
		xml = xml.replace("<cStat>100</cStat>", "<cStat>110</cStat>")
	return "data:text/xml;base64," + base64.b64encode(xml.encode()).decode()


class ComEntrega(ComViagem):
	"""O caminhão no portão da entrega; os próximos tickets usam também."""

	def em_transito(self, v=None):
		return self.seguir(self.autorizar(self.carregar(v)))

	def na_entrega(self, v=None):
		v = self.enviar(self.em_transito(v), 1, posicao=ENTREGA)
		self.limpar_emails()
		return v

	def liberar(self, v, **dados):
		return self.enviar(v, 1, "Saída", posicao=ENTREGA, **dados)

	def encerrar(self, nota):
		"""Descarreguei, na tela da Nota: o toque do Emitente, assinado no aparelho dele, e o worker."""

		def assinado():
			return eventos.pedir_assinado(nota, "Encerrar", {}, self.eu.navegador.assinar(aparelho.desafio()["desafio"], "Encerrar", nota))

		self.como(self.eu, assinado)
		job = {k: v for k, v in self.enfileirar.call_args.kwargs.items() if k not in ("queue", "job_id", "deduplicate", "enqueue_after_commit")}
		self.como(self.eu, eventos.processar_evento, **job)

	def do_frete(self, v, *campos):
		return frappe.db.get_value("Frete", v["frete"], campos)


class TestCanhoto(ComEntrega):
	def test_sem_comprovante_o_caminhao_nao_e_liberado_na_entrega(self):
		v = self.na_entrega()
		with self.assertRaisesRegex(frappe.ValidationError, FALTA):
			self.liberar(v)
		frappe.db.rollback()
		v = self.canhoto(v)
		self.assertEqual((v["situacao"], v["paradas"][1]["situacao"]), ("Na entrega", "Chegou"))
		canhoto = v["paradas"][1]["canhoto"]
		self.assertEqual((canhoto.recebedor_nome, canhoto.recebedor_cpf), ("Maria da Doca", "123"))
		self.assertEqual(self.liberar(v)["situacao"], "Entregue")

	def test_o_canhoto_pede_o_nome_e_so_os_3_primeiros_digitos_do_cpf(self):
		v = self.na_entrega()
		for errado in ({"nome": ""}, {"nome": "12"}, {"cpf_inicio": "12"}, {"cpf_inicio": "12345678909"}, {"cpf_inicio": None}):
			with self.subTest(errado), self.assertRaisesRegex(frappe.ValidationError, "nome|3 primeiros"):
				self.canhoto(v, **errado)
			frappe.db.rollback()
		self.assertNotIn("Canhoto", [r.tipo for r in self.registros(v)])

	def test_o_canhoto_e_da_entrega_e_vem_depois_do_cheguei(self):
		v = self.enviar(self.iniciar())
		with self.assertRaisesRegex(frappe.ValidationError, "entrega"):
			self.enviar(v, 0, "Canhoto", nome="Maria da Doca", cpf_inicio="123")
		frappe.db.rollback()
		v = self.seguir(self.autorizar(self.enviar(v, tipo="Saída")))
		with self.assertRaisesRegex(frappe.ValidationError, "chegada"):
			self.canhoto(v)

	def test_canhoto_feito_sem_sinal_sobe_na_ordem_e_repetido_conta_um(self):
		v = self.em_transito()
		for r in (v["paradas"][0]["chegada"], v["paradas"][0]["saida"]):  # a estrada levou 3 horas
			frappe.db.set_value("Registro da Parada", r.name, "hora", get_datetime(r.hora))
		frappe.db.sql("update `tabParada da Viagem` set chegou_em = chegou_em - interval 3 hour, saiu_em = saiu_em - interval 3 hour where parent = %s and saiu_em is not null", v["name"])
		frappe.db.sql("update `tabViagem` set iniciada_em = iniciada_em - interval 3 hour, trajeto_em = trajeto_em - interval 3 hour where name = %s", v["name"])
		frappe.db.sql("update `tabFrete` set contratado_em = contratado_em - interval 3 hour where name = %s", v["frete"])
		v = self.enviar(v, 1, posicao=ENTREGA, atras=60)
		v = self.canhoto(v, atras=50, id_local="canhoto-1")
		v = self.liberar(v, atras=40)
		self.canhoto(v, atras=50, id_local="canhoto-1")
		self.canhoto(v, id_local="canhoto-2")
		(canhoto,) = [r for r in self.registros(v) if r.tipo == "Canhoto"]
		self.assertEqual((canhoto.offline, "Sem sinal" in canhoto.motivos), (1, True))
		self.assertEqual(self.do_frete(v, "situacao"), "Concluído")


class TestConclusao(ComEntrega):
	def test_o_frete_conclui_com_a_viagem_entregue_o_comprovante_e_os_documentos(self):
		v = self.canhoto(self.na_entrega())
		self.assertEqual(self.do_frete(v, "situacao", "concluido_em"), ("Em execução", None))
		self.liberar(v)
		situacao, quando = self.do_frete(v, "situacao", "concluido_em")
		self.assertEqual((situacao, bool(quando)), ("Concluído", True))

	def test_conclui_uma_vez_so_mesmo_com_o_registro_repetido(self):
		v = self.canhoto(self.na_entrega())
		self.liberar(v, id_local="saida-1")
		antes, emails = self.do_frete(v, "concluido_em", "modified"), len(self.avisos_do_frete())
		self.liberar(v, id_local="saida-1")
		self.liberar(v, id_local="saida-2")
		self.assertEqual((self.do_frete(v, "concluido_em", "modified"), len(self.avisos_do_frete())), (antes, emails))
		self.assertEqual(frappe.db.count("Evento de Auditoria", {"acao": "Frete concluído", "referencia_nome": v["frete"]}), 1)

	def test_a_entrega_pede_o_encerramento_do_mdfe_e_nunca_encerra_sozinha(self):
		v = self.liberar(self.canhoto(self.na_entrega()))
		self.assertTrue(v["nota"]["mdfe_aberto"])
		nota = frappe.get_doc("Nota", v["nota"]["nome"])
		self.assertEqual(self.documento(nota, "MDF-e").situacao, "Autorizado")
		self.assertNotIn("mdfe_aberto", self.ver(v["frete"], self.empresa)["nota"])
		self.encerrar(nota.name)
		self.assertFalse(self.ver(v["frete"])["nota"]["mdfe_aberto"])
		self.assertEqual(self.do_frete(v, "situacao"), "Concluído")


class TestCiotDigitado(ComEntrega):
	def a_encerrar(self, v, ator=None):
		return [c.numero for c in self.abrir(v["frete"], ator)["a_encerrar"]]

	def pedidos(self, ator=None):
		return [e for e in self.avisos_do_frete(ator) if e.assunto == "Encerre o CIOT"]

	def test_entrega_concluida_avisa_a_empresa_para_encerrar_o_ciot_digitado(self):
		v = self.canhoto(self.na_entrega())
		self.assertEqual((self.a_encerrar(v), self.pedidos()), ([], []))
		self.liberar(v)
		(numero,) = self.a_encerrar(v)
		(aviso,) = self.pedidos()
		self.assertIn(numero, aviso.texto)
		self.assertEqual((self.a_encerrar(v, self.eu), self.pedidos(self.eu)), ([], []))

	def test_lembra_no_1o_e_no_3o_dia_ate_a_empresa_marcar_e_para(self):
		v = self.liberar(self.canhoto(self.na_entrega()))
		self.limpar_emails()
		hoje = now_datetime()
		for dia, total in ((0, 0), (1, 1), (1, 1), (2, 1), (3, 2), (4, 2), (30, 2)):
			with self.subTest(dia), self.freeze_time(add_days(hoje, dia)):
				ciot.lembrar_a_encerrar()
				self.assertEqual(len(self.pedidos()), total)
		self.assertEqual(len(self.a_encerrar(v)), 1)  # a pendência fica na tela até ela marcar

	def test_marcado_como_encerrado_nao_lembra_mais(self):
		v = self.liberar(self.canhoto(self.na_entrega()))
		self.como(self.empresa, ciot.encerrei, v["frete"], self.a_encerrar(v)[0])
		self.limpar_emails()
		with self.freeze_time(add_days(now_datetime(), 1)):
			ciot.lembrar_a_encerrar()
		self.assertEqual((self.a_encerrar(v), self.pedidos()), ([], []))


class ComRecebedor(ComEntrega):
	"""A Empresa mandou o XML da NF-e; quem recebe abre o link do e-mail. Os próximos tickets usam também."""

	def setUp(self):
		super().setUp()
		self.email = f"recebimento-{frappe.generate_hash(length=8)}@exemplo.com"
		self.emails.append(self.email)

	def logado(self):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login é uma requisição de verdade, e esperaria esta transação
		return super().logado()

	def completar(self, v, ator=None, **mudancas):
		return super().completar(v, ator, **{"nfes": [{"chave": CHAVE}], **mudancas})

	def mandar_nfe(self, v, ator=None, parada=1, **dados):
		dados.setdefault("email", self.email)
		return self.como(ator or self.empresa, recebedor.enviar_nfe, v["name"], v["paradas"][parada]["parada"], nfe(**dados))

	def links(self, email=None):
		"""Os códigos dos links que chegaram, do mais velho ao mais novo."""
		textos = frappe.get_all("E-mail Simulado", {"destino": email or self.email}, pluck="texto", order_by="creation, name")
		return [m.group(1) for t in textos if (m := re.search(r"/emissor/frete/entrega\?c=([\w-]+)", t))]

	def abrir_link(self, ator, codigo=None, nome="Maria da Doca"):
		return self.como(ator, recebedor.abrir, codigo or self.links()[-1], nome)

	def pronta(self, v=None, **dados):
		"""A entrega com o XML enviado e o caminhão no portão."""
		v = self.carregar(v)
		self.mandar_nfe(v, **dados)
		v = self.enviar(self.seguir(self.autorizar(v)), 1, posicao=ENTREGA)
		return v

	def recebe(self, v):
		"""Alguém do destinatário, já cadastrado pelo link."""
		ator = self.logado()
		self.assertEqual(self.abrir_link(ator)["cadastros"][0]["situacao"], "Ativo")
		return ator

	def confirmar(self, ator, ressalva=None):
		return self.como(ator, recebedor.confirmar, self.como(ator, recebedor.minhas)["entregas"][0]["entrega"], ressalva)


class TestXmlDaNfe(ComRecebedor):
	def test_o_link_vai_so_para_o_email_do_destinatario_no_xml_quando_o_caminhao_sai(self):
		v = self.carregar()
		visto = self.mandar_nfe(v)
		self.assertEqual((visto["email"], visto["enviado_em"], self.links()), (self.email, None, []))
		v = self.seguir(self.autorizar(v))
		self.assertEqual(len(self.links()), 1)
		(aviso,) = frappe.get_all("E-mail Simulado", {"destino": self.email}, ["assunto", "texto"])
		self.assertIn("Goiânia/GO para São Paulo/SP", aviso.texto)
		self.assertNotRegex(aviso.texto, r"R\$|\d{11}|ZE DA ESTRADA|TRANSPORTADORA")
		self.assertNotIn(self.links()[0], json.dumps(frappe.get_all("Convite do Recebedor", fields=["*"]), default=str))

	def test_so_a_empresa_que_contratou_manda_o_xml_e_o_email_nao_se_digita(self):
		v = self.carregar()
		for ator in (self.eu, self.outro_tac()):
			with self.subTest(ator.email), self.assertRaises(frappe.PermissionError):
				self.mandar_nfe(v, ator)
			frappe.db.rollback()
		self.assertNotIn("email", v["paradas"][1]["recebedor"] or {})

	def test_xml_que_nao_e_a_nfe_autorizada_deste_frete_e_recusado(self):
		v = self.autorizar(self.carregar())
		outra = chave_nfe(numero=99)
		for erro, dados in (("autorizada", {"autorizada": False}), ("mudado", {"mexida": True}), ("não é a deste Frete", {"chave": outra})):
			with self.subTest(erro), self.assertRaisesRegex(frappe.ValidationError, erro):
				self.mandar_nfe(v, **dados)
			frappe.db.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "XML"):
			self.como(self.empresa, recebedor.enviar_nfe, v["name"], v["paradas"][1]["parada"], base64.b64encode(b"%PDF-1.4").decode())

	def test_xml_sem_email_nao_convida_ninguem_e_o_canhoto_resolve(self):
		v = self.pronta(email=None)
		visto = v["paradas"][1]["recebedor"]
		self.assertEqual((visto["tem_email"], visto["enviado_em"], self.links()), (False, None, []))
		with self.assertRaisesRegex(frappe.ValidationError, "canhoto"):
			self.como(self.eu, recebedor.reenviar, v["name"], v["paradas"][1]["parada"])
		frappe.db.rollback()
		self.assertEqual(self.liberar(self.canhoto(v))["situacao"], "Entregue")

	def test_sem_o_xml_a_entrega_se_prova_com_o_canhoto(self):
		v = self.na_entrega()
		self.assertIsNone(v["paradas"][1]["recebedor"])
		self.liberar(self.canhoto(v))
		self.assertEqual(self.do_frete(v, "situacao"), "Concluído")


class TestConvite(ComRecebedor):
	def test_sem_entrar_o_link_so_manda_entrar(self):
		self.pronta()
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertEqual(recebedor.abrir(self.links()[-1]), {"entrar": True})

	def test_o_link_vale_uma_vez_e_por_72_horas(self):
		self.pronta()
		codigo = self.links()[-1]
		primeiro, outro = self.logado(), self.logado()
		with self.freeze_time(add_to_date(now_datetime(), hours=73)), self.assertRaisesRegex(frappe.ValidationError, "não vale mais"):
			self.abrir_link(primeiro, codigo)
		frappe.db.rollback()
		self.assertEqual(self.abrir_link(primeiro, codigo, None)["precisa_nome"], True)
		self.abrir_link(primeiro, codigo)
		self.assertEqual(len(self.abrir_link(primeiro, codigo)["cadastros"]), 1)  # quem usou pode voltar pelo mesmo link
		for errado in (codigo, "inventado", ""):
			with self.subTest(errado), self.assertRaisesRegex(frappe.ValidationError, "não vale mais"):
				self.abrir_link(outro, errado)
			frappe.db.rollback()

	def test_reenviar_troca_o_link_espera_10_minutos_e_para_no_quinto(self):
		v = self.pronta()
		parada, velho, agora = v["paradas"][1]["parada"], self.links()[-1], now_datetime()
		with self.assertRaisesRegex(frappe.ValidationError, "10 minutos"):
			self.como(self.eu, recebedor.reenviar, v["name"], parada)
		frappe.db.rollback()
		for vez in range(1, 5):
			with self.freeze_time(add_to_date(agora, minutes=11 * vez)):
				self.como(self.eu if vez % 2 else self.empresa, recebedor.reenviar, v["name"], parada)
		self.assertEqual(len(set(self.links())), 5)
		with self.assertRaisesRegex(frappe.ValidationError, "não vale mais"):
			self.abrir_link(self.logado(), velho)
		frappe.db.rollback()
		with self.freeze_time(add_to_date(agora, minutes=60)):
			self.mandar_nfe(v)  # mandar o XML de novo não zera a conta
			with self.assertRaisesRegex(frappe.ValidationError, "5 vezes"):
				self.como(self.empresa, recebedor.reenviar, v["name"], parada)
		frappe.db.rollback()
		self.assertEqual(len(self.links()), 5)

	def test_quem_nao_e_do_frete_nao_reenvia(self):
		v = self.pronta()
		with self.assertRaises(frappe.PermissionError):
			self.como(self.outro_tac(), recebedor.reenviar, v["name"], v["paradas"][1]["parada"])


class TestQuemRecebe(ComRecebedor):
	def test_o_primeiro_do_cnpj_aprova_os_proximos(self):
		v = self.pronta()
		primeiro, agora = self.recebe(v), now_datetime()
		with self.freeze_time(add_to_date(agora, minutes=11)):
			self.como(self.eu, recebedor.reenviar, v["name"], v["paradas"][1]["parada"])
			segundo = self.logado()
			visto = self.abrir_link(segundo, nome="João da Portaria")
		self.assertEqual((visto["cadastros"][0]["situacao"], visto["entregas"]), ("Pendente", []))
		self.assertIn("Aprove quem recebe", self.avisos_por_email(primeiro))
		[no_app] = frappe.get_all("Aviso", {"assunto": "Aprove quem recebe", "pessoa": frappe.db.get_value("Pessoa", {"cpf": primeiro.cpf})}, pluck="texto")
		self.assertIn("João da Portaria", no_app)
		fora = frappe.get_all("E-mail Simulado", {"destino": primeiro.email, "assunto": "Aprove quem recebe"}, pluck="texto")
		self.assertNotIn("João da Portaria", " ".join(fora))  # o nome fica no app (#121)
		(pedido,) = [r for r in self.como(primeiro, recebedor.minhas)["equipe"] if r["situacao"] == "Pendente"]
		with self.assertRaises(frappe.PermissionError):
			self.como(segundo, recebedor.aprovar, pedido["recebedor"])
		frappe.db.rollback()
		self.como(primeiro, recebedor.aprovar, pedido["recebedor"])
		self.assertEqual(len(self.como(segundo, recebedor.minhas)["entregas"]), 1)
		self.assertEqual(self.como(segundo, recebedor.minhas)["equipe"], [])
		self.como(primeiro, recebedor.remover, pedido["recebedor"])
		self.assertEqual(self.como(segundo, recebedor.minhas)["entregas"], [])

	def test_o_xml_de_uma_empresa_nao_abre_as_entregas_de_outra(self):
		"""O XML não prova quem assinou: quem forja um com o CNPJ alheio só chega às entregas que ele mesmo contratou."""
		vitima = self.pronta()
		entrega = frappe.db.get_value("Convite do Recebedor", {"viagem": vitima["name"]})
		link = self.links()[-1]
		self.empresa, self.eu, self.email = self.gestor(), self.outro_tac(), f"forjado-{frappe.generate_hash(length=8)}@exemplo.com"
		self.emails.append(self.email)
		forjada = self.pronta()
		intruso = self.recebe(forjada)
		self.assertEqual([e["entrega"] for e in self.como(intruso, recebedor.minhas)["entregas"]], [frappe.db.get_value("Convite do Recebedor", {"viagem": forjada["name"]})])
		with self.assertRaises(frappe.PermissionError):
			self.como(intruso, recebedor.confirmar, entrega)
		frappe.db.rollback()
		de_verdade = self.logado()  # e quem é do destinatário não depende da aprovação do intruso
		self.assertEqual(self.abrir_link(de_verdade, link)["cadastros"][0]["situacao"], "Ativo")
		self.assertEqual([e["entrega"] for e in self.como(de_verdade, recebedor.minhas)["entregas"]], [entrega])
		self.assertEqual(len(self.como(intruso, recebedor.minhas)["equipe"]), 1)

	def test_quem_recebe_de_duas_empresas_se_ve_uma_vez_so(self):
		doca = self.recebe(self.pronta())
		self.empresa, self.eu = self.gestor(), self.outro_tac()
		self.pronta()
		self.abrir_link(doca, self.links()[-1])
		visto = self.como(doca, recebedor.minhas)
		self.assertEqual((len(visto["entregas"]), [r["sou_eu"] for r in visto["equipe"]]), (2, [True]))

	def test_de_quem_so_recebe_o_menu_nao_cobra_certificado_nem_caminhao(self):
		novo = self.logado()
		self.assertTrue(self.como(novo, prontidao.posso_emitir)["emite"])
		doca = self.recebe(self.pronta())
		self.assertFalse(self.como(doca, prontidao.posso_emitir)["emite"])

	def test_dois_ao_mesmo_tempo_so_um_e_o_primeiro(self):
		v = self.pronta()
		um, dois = self.logado(), self.logado()
		convite = frappe.db.get_value("Convite do Recebedor", {"viagem": v["name"]})
		pedidos = [(a, "rota.frete.recebedor.abrir", {"codigo": self.links()[-1], "nome": "Quem Recebe"}) for a in (um, dois)]
		respostas = self.ao_mesmo_tempo(pedidos, [("Convite do Recebedor", convite)])
		self.assertEqual(sorted(r.status_code for r in respostas), [200, 417])
		self.assertEqual(frappe.get_all("Recebedor", pluck="situacao"), ["Ativo"])

	def test_dois_links_da_mesma_empresa_ao_mesmo_tempo_so_um_e_o_primeiro(self):
		"""Duas entregas ao mesmo destinatário, um link de cada: os cadastros disputam a vez, e o segundo espera o primeiro."""
		um, v = self.logado(), self.pronta()
		codigos = [self.links()[-1]]
		self.eu = self.outro_tac()
		outra = self.pronta()
		codigos.append(self.links()[-1])
		self.assertNotEqual(*codigos)
		convites = [frappe.db.get_value("Convite do Recebedor", {"viagem": x["name"]}) for x in (v, outra)]
		pedidos = [(a, "rota.frete.recebedor.abrir", {"codigo": c, "nome": "Quem Recebe"}) for a, c in zip((um, self.logado()), codigos)]
		respostas = self.ao_mesmo_tempo(pedidos, [("Convite do Recebedor", c) for c in convites])
		self.assertEqual([r.status_code for r in respostas], [200, 200])
		self.assertEqual(sorted(frappe.get_all("Recebedor", fields=["situacao", "aprova"], as_list=True)), [("Ativo", 1), ("Pendente", 0)])

	def test_cnpj_que_ja_e_empresa_quem_administra_e_o_gestor(self):
		gestor = self.gestor()
		self.pronta(documento=frappe.db.get_value("Empresa", gestor.empresa, "cnpj"))
		doca = self.logado()
		self.assertEqual(self.abrir_link(doca)["cadastros"][0]["situacao"], "Pendente")
		self.assertIn("Aprove quem recebe", self.avisos_por_email(gestor))
		(pedido,) = self.como(gestor, recebedor.minhas)["equipe"]
		self.como(gestor, recebedor.aprovar, pedido["recebedor"])
		visto = self.como(doca, recebedor.minhas)
		self.assertEqual((len(visto["entregas"]), visto["equipe"]), (1, []))

	def test_a_conta_excluida_sai_e_o_mais_antigo_passa_a_aprovar(self):
		v = self.pronta()
		primeiro, agora, outros = self.recebe(v), now_datetime(), []
		for minutos in (11, 22):
			with self.freeze_time(add_to_date(agora, minutes=minutos)):
				self.como(self.eu, recebedor.reenviar, v["name"], v["paradas"][1]["parada"])
				outros.append(self.logado())
				self.abrir_link(outros[-1])
		for r in self.como(primeiro, recebedor.minhas)["equipe"]:
			if r["situacao"] == "Pendente":
				self.como(primeiro, recebedor.aprovar, r["recebedor"])
		recebedor.ao_excluir_conta(frappe.db.get_value("Pessoa", {"cpf": primeiro.cpf}), [])
		self.assertEqual(self.como(primeiro, recebedor.minhas)["cadastros"], [])
		segundo, terceiro = outros
		self.assertEqual(len(self.como(segundo, recebedor.minhas)["equipe"]), 2)
		self.assertEqual(self.como(terceiro, recebedor.minhas)["equipe"], [])


class TestQuemDirige(ComRecebedor):
	def test_quem_dirige_nao_confirma_a_propria_entrega(self):
		v = self.pronta()
		with self.assertRaisesRegex(frappe.PermissionError, "leva a carga"):
			self.abrir_link(self.eu)
		frappe.db.rollback()
		# Mesmo já cadastrado como Recebedor deste CNPJ, por uma entrega de outro caminhão.
		ele = self.recebe(v)
		frappe.db.set_value("Recebedor", {"documento": DESTINATARIO}, "pessoa", frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf}))
		entrega = frappe.db.get_value("Convite do Recebedor", {"viagem": v["name"]})
		with self.assertRaisesRegex(frappe.PermissionError, "leva a carga"):
			self.como(self.eu, recebedor.confirmar, entrega)
		frappe.db.rollback()
		self.assertEqual(self.como(self.eu, recebedor.minhas)["entregas"], [])
		with self.assertRaises(frappe.PermissionError):
			self.como(ele, recebedor.confirmar, entrega)

	def test_ninguem_da_transportadora_que_leva_recebe_a_carga(self):
		v = self.pronta()
		gestor = self.gestor()
		operador = self.convidado(gestor)
		motorista = self.logado()
		frappe.db.set_value("Motorista", gestor.motorista, "cpf", motorista.cpf)
		frappe.db.set_value("Frete", v["frete"], {"caminhoneiro": None, "transportadora": gestor.empresa, "condutor_cpf": None})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o rollback de cada recusa não desfaz a troca
		for ator in (gestor, operador, motorista):
			with self.subTest(ator.email), self.assertRaisesRegex(frappe.PermissionError, "leva a carga"):
				self.abrir_link(ator)
			frappe.db.rollback()

	def test_o_destinatario_que_e_o_proprio_contratado_nao_e_convidado(self):
		v = self.carregar()
		for documento in (self.cnpj(), self.eu.cpf):
			with self.subTest(documento), self.assertRaisesRegex(frappe.ValidationError, "leva a carga"):
				self.mandar_nfe(v, documento=documento)
			frappe.db.rollback()


class TestConfirmacao(ComRecebedor):
	def test_o_recebedor_confirma_e_o_caminhao_e_liberado(self):
		v = self.pronta()
		ator = self.recebe(v)
		self.limpar_emails()
		visto = self.confirmar(ator)
		self.assertEqual((visto["entregas"][0]["situacao"], visto["entregas"][0]["ressalva"]), ("Confirmada", None))
		self.assertEqual(self.avisos_por_email(self.eu), ["A entrega foi confirmada"])
		v = self.ver(v["frete"])
		self.assertEqual((v["situacao"], v["paradas"][1]["confirmacao"].recebedor_nome), ("Na entrega", "Maria da Doca"))
		v = self.liberar(v)
		self.assertEqual((v["situacao"], v["paradas"][1]["situacao"], self.do_frete(v, "situacao")), ("Entregue", "Concluída", "Concluído"))

	def test_a_ressalva_marca_a_parada_e_a_empresa_e_avisada_sem_o_texto(self):
		v = self.pronta()
		ator = self.recebe(v)
		self.confirmar(ator, "Dois sacos rasgados")
		v = self.liberar(v)
		self.assertEqual(v["paradas"][1]["situacao"], "Concluída com ressalva")
		self.assertEqual(self.ver(v["frete"], self.empresa)["paradas"][1]["confirmacao"].ressalva, "Dois sacos rasgados")
		(aviso,) = [e for e in self.avisos_do_frete() if e.assunto == "Caminhão liberado na entrega"]
		self.assertIn("ressalva", aviso.texto)
		self.assertNotIn("sacos", aviso.texto)

	def test_confirmacao_repetida_ou_depois_do_liberado_nao_muda_nada(self):
		v = self.pronta()
		ator = self.recebe(v)
		self.confirmar(ator)
		self.confirmar(ator, "Mudei de ideia")
		self.assertIsNone(self.ver(v["frete"])["paradas"][1]["confirmacao"].ressalva)
		self.liberar(v)
		antes = self.do_frete(v, "concluido_em", "modified")
		entrega = frappe.db.get_value("Convite do Recebedor", {"viagem": v["name"]})
		self.como(ator, recebedor.confirmar, entrega)
		self.assertEqual(self.do_frete(v, "concluido_em", "modified"), antes)

	def test_dois_recebedores_ao_mesmo_tempo_contam_um(self):
		v = self.pronta()
		um, dois = self.recebe(v), self.logado()
		frappe.get_doc({
			"doctype": "Recebedor", "documento": DESTINATARIO, "pessoa": frappe.db.get_value("Pessoa", {"cpf": dois.cpf}), "nome": "João", "situacao": "Ativo",
		}).insert()  # fmt: skip
		entrega = frappe.db.get_value("Convite do Recebedor", {"viagem": v["name"]})
		pedidos = [(a, "rota.frete.recebedor.confirmar", {"entrega": entrega}) for a in (um, dois)]
		respostas = self.ao_mesmo_tempo(pedidos, [("Carga", v["carga"])])
		self.assertEqual([r.status_code for r in respostas], [200, 200])
		self.assertEqual([r.tipo for r in self.registros(v)].count("Confirmação"), 1)
		self.liberar(v)
		self.assertEqual(self.do_frete(v, "situacao"), "Concluído")

	def test_confirma_antes_de_o_registro_da_chegada_subir(self):
		v = self.carregar()
		self.mandar_nfe(v)
		v = self.seguir(self.autorizar(v))
		self.confirmar(self.recebe(v))  # quem dirige está sem sinal
		v = self.liberar(self.enviar(v, 1, posicao=ENTREGA))
		self.assertEqual(self.do_frete(v, "situacao"), "Concluído")

	def test_antes_do_trajeto_nao_ha_entrega_para_confirmar(self):
		v = self.pronta()
		ator = self.recebe(v)
		outra = self.iniciar(carga=self.imediato(paradas=self.noutra_semana()))
		self.assertEqual(len(self.como(ator, recebedor.minhas)["entregas"]), 1)
		self.assertNotEqual(outra["name"], v["name"])


class TestVazamentoDoRecebedor(ComRecebedor):
	def test_o_recebedor_nao_ve_valor_nem_cpf_em_tela_nem_na_api(self):
		v = self.pronta()
		ator = self.recebe(v)
		visto = json.dumps(self.confirmar(ator), default=str, ensure_ascii=False)
		for segredo in ("4400", "4.400", self.eu.cpf, self.empresa.cpf, self.cnpj(), CHAVE, self.email, "ZE DA ESTRADA", "valor", "pix"):
			self.nao_vaza(segredo, visto)
		for doctype, nome in (
			("Frete", v["frete"]), ("Viagem", v["name"]), ("Carga", v["carga"]), ("Registro da Parada", v["paradas"][1]["chegada"].name),
			("Convite do Recebedor", frappe.db.get_value("Convite do Recebedor", {"viagem": v["name"]})), ("Recebedor", frappe.db.get_value("Recebedor", {})),
		):  # fmt: skip
			with self.subTest(doctype):
				self.assertNotEqual(self.pela_api(ator, f"/api/resource/{doctype}/{nome}").status_code, 200)
				lista = self.pela_api(ator, f"/api/resource/{doctype}")
				self.assertFalse(lista.status_code == 200 and lista.json["data"])
		for metodo, dados in (("viagem.abrir", {"frete": v["frete"]}), ("contratacao.da_carga", {"carga": v["carga"]})):
			resposta = self.pela_api(ator, f"/api/method/rota.frete.{metodo}", dados)
			self.assertNotEqual(resposta.status_code, 200, metodo)

	def test_quem_nao_recebe_neste_cnpj_nao_ve_nem_confirma(self):
		v = self.pronta()
		self.recebe(v)
		curioso = self.logado()
		self.assertEqual(self.como(curioso, recebedor.minhas), {"cadastros": [], "entregas": [], "equipe": []})
		with self.assertRaises(frappe.PermissionError):
			self.como(curioso, recebedor.confirmar, frappe.db.get_value("Convite do Recebedor", {"viagem": v["name"]}))

	def test_frete_desligado_nao_responde(self):
		self.configurar(frete_ligado=0)
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, recebedor.minhas)
