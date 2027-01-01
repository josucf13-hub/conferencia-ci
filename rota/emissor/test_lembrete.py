"""Lembrete de encerrar o MDF-e (#61), no Simulado: MariaDB de verdade, A1 fictício, os simuladores dos
autorizadores e a caixa do E-mail Simulado (o mesmo falso do Simulado).
"""

import frappe
from frappe.utils import add_days, now_datetime

from rota.emissor import eventos, test_eventos
from rota.emissor.test_varias_coletas import goiania_para_uberlandia_e_campinas
from rota.emissor.test_empresa import ComEmpresa
from rota.nucleo import adaptadores, cadastro

ASSUNTO = ["like", "Encerre o MDF-e:%"]
SEGURO_DA_EMPRESA = {"seguro_responsavel": "1", "seguradora": None, "seguradora_cnpj": None, "apolice": None}


class TestLembrete(ComEmpresa):
	pedir = test_eventos.TestEventos.pedir

	def autorizada(self, dias):
		"""Nota do Caminhoneiro com o MDF-e autorizado há `dias` dias."""
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.autorizado_ha(nota, dias)
		return nota

	def autorizado_ha(self, nota, dias):
		mdfe = self.documento(nota, "MDF-e")
		frappe.db.set_value("Documento da Nota", mdfe.name, "autorizado_em", add_days(now_datetime(), -dias))
		frappe.db.commit()  # nosemgrep

	def lembretes(self):
		eventos.lembrar_encerrar()
		return frappe.get_all("E-mail Simulado", {"destino": self.eu.email, "assunto": ASSUNTO}, pluck="texto")

	def test_lembra_por_email_no_dia_seguinte_e_no_terceiro_dia_uma_vez_por_dia(self):
		nota = self.autorizada(dias=1)

		textos = self.lembretes()
		self.assertEqual(len(textos), 1)
		self.assertIn("ABC1D23", textos[0])  # a placa que trava
		self.assertIn(nota.destino_municipio, textos[0])
		self.assertEqual(len(self.lembretes()), 1)  # o job de novo no mesmo dia não repete

		frappe.db.delete("E-mail Simulado", {"destino": self.eu.email})
		self.autorizado_ha(nota, 2)
		self.assertEqual(self.lembretes(), [])
		self.autorizado_ha(nota, 3)
		self.assertEqual(len(self.lembretes()), 1)
		self.autorizado_ha(nota, 4)
		frappe.db.delete("E-mail Simulado", {"destino": self.eu.email})
		self.assertEqual(self.lembretes(), [])

	def test_um_lembrete_por_mdfe_aberto_com_o_percurso_dele(self):
		"""Nota com um MDF-e por UF de descarga (#57): cada MDF-e aberto lembra, com a sua origem e o seu destino."""
		nota = self.emitir_e_processar(self.nova_nota(**goiania_para_uberlandia_e_campinas()))
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		for mdfe in (d for d in nota.documentos if d.tipo == "MDF-e"):
			frappe.db.set_value("Documento da Nota", mdfe.name, "autorizado_em", add_days(now_datetime(), -1))
		frappe.db.commit()  # nosemgrep

		textos = sorted(self.lembretes())
		self.assertEqual(len(textos), 2)
		self.assertIn("Goiânia a Campinas", textos[0])
		self.assertIn("Goiânia a Uberlândia", textos[1])
		self.assertEqual(len(self.lembretes()), 2)  # o job de novo no mesmo dia não repete

	def test_mdfe_encerrado_nao_lembra(self):
		nota = self.autorizada(dias=1)
		self.enfileirar.reset_mock()
		self.assertEqual(self.pedir(nota.name, "Encerrar").situacao, "Encerrada")

		self.assertEqual(self.lembretes(), [])

	def test_email_que_nao_sai_nao_conta_como_enviado(self):
		self.autorizada(dias=1)
		adaptadores.escolher_resposta("email", "Falha no envio")
		frappe.db.commit()  # nosemgrep

		self.assertEqual(self.lembretes(), [])
		self.assertEqual(len(self.lembretes()), 1)  # a próxima rodada tenta de novo

	def test_liga_e_desliga_em_eu_ligado_de_inicio(self):
		self.assertEqual(self.como(self.eu, cadastro.meu_cadastro)["caminhoneiro"]["lembrete_mdfe"], 1)
		self.autorizada(dias=1)

		lido = self.como(self.eu, cadastro.mudar_lembrete, 0)
		self.assertEqual(lido["caminhoneiro"]["lembrete_mdfe"], 0)
		self.assertEqual(self.lembretes(), [])

		self.como(self.eu, cadastro.mudar_lembrete, 1)
		self.assertEqual(len(self.lembretes()), 1)

	def test_na_frota_o_caminhao_escolhido_mostra_so_a_viagem_dele_e_os_outros_seguem(self):
		gestor = self.gestor(caminhoes=2)
		um, outro = frappe.get_all("Veiculo", {"empresa": gestor.empresa}, order_by="creation", pluck="name")
		gestor.veiculo = um
		aberta = self.processar(self.nota_da_empresa(gestor, **SEGURO_DA_EMPRESA), gestor)
		self.assertEqual(aberta.situacao, "Autorizada", aberta.motivo_situacao)

		self.assertEqual([n.name for n in self.como(gestor, eventos.mdfe_abertos, veiculo=um)], [aberta.name])
		self.assertEqual(self.como(gestor, eventos.mdfe_abertos, veiculo=outro), [])
		gestor.veiculo = outro
		self.assertEqual(self.processar(self.nota_da_empresa(gestor, **SEGURO_DA_EMPRESA), gestor).situacao, "Autorizada")
		self.assertEqual([n.name for n in self.como(gestor, eventos.mdfe_abertos, veiculo=um)], [aberta.name])
		self.assertEqual(self.como(self.eu, eventos.mdfe_abertos, veiculo=um), [])  # a frota de outro não aparece


class TestLembretePorWhatsApp(ComEmpresa):
	"""Com o canal ligado (#76), o lembrete vai pelo WhatsApp de quem aceitou em Eu, com e-mail de reserva."""

	pedir = test_eventos.TestEventos.pedir
	autorizada, autorizado_ha, lembretes = TestLembrete.autorizada, TestLembrete.autorizado_ha, TestLembrete.lembretes

	CELULAR = "61999990000"  # o do Caminhoneiro do tac_cnpj()

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(adaptadores.CONFIG, "whatsapp_ativo", 1)
		frappe.db.commit()  # nosemgrep
		self.addCleanup(self.desligar)

	def desligar(self):
		frappe.db.rollback()
		frappe.db.set_single_value(adaptadores.CONFIG, "whatsapp_ativo", 0)
		frappe.db.delete("WhatsApp Simulado", {"numero": self.CELULAR})
		frappe.db.commit()  # nosemgrep

	def whatsapps(self):
		return frappe.get_all("WhatsApp Simulado", {"numero": self.CELULAR}, pluck="texto")

	def test_ligado_e_aceito_vai_por_whatsapp(self):
		self.como(self.eu, cadastro.mudar_whatsapp, 1)
		self.autorizada(dias=1)

		self.assertEqual(self.lembretes(), [])
		(texto,) = self.whatsapps()
		self.assertIn("ABC1D23", texto)
		self.assertEqual(len(self.lembretes()), 0)  # o job de novo no mesmo dia não repete
		self.assertEqual(len(self.whatsapps()), 1)

	def test_falha_no_whatsapp_cai_no_email(self):
		self.como(self.eu, cadastro.mudar_whatsapp, 1)
		self.autorizada(dias=1)
		adaptadores.escolher_resposta("whatsapp", "Falha no envio")
		frappe.db.commit()  # nosemgrep

		self.assertEqual(len(self.lembretes()), 1)
		self.assertEqual(self.whatsapps(), [])

	def test_sem_aceite_vai_por_email(self):
		self.autorizada(dias=1)
		self.assertEqual(len(self.lembretes()), 1)
		self.assertEqual(self.whatsapps(), [])
