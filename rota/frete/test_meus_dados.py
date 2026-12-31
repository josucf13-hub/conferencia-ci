"""O Frete em Baixar meus dados (#127): o que sai para cada um. O arquivo por HTTP, de todos os perfis e contra os segredos
dos outros, é da varredura (`rota/tests/test_vazamento.py`); que nenhum DocType ficou esquecido, `rota/tests/test_meus_dados.py`."""

import frappe
from frappe.utils import add_to_date, now_datetime

from rota.frete import moderacao, pagamento
from rota.frete.reputacao import AVALIACAO
from rota.frete.test_moderacao import ComModeracao
from rota.frete.test_motorista import ComMotorista
from rota.frete.test_produtor_rural import ComProdutor
from rota.frete.test_reputacao import ComReputacao
from rota.nucleo import formatos, meus_dados
from rota.tests.escritas import aparece


class ComArquivo:
	def arquivo(self, ator):
		"""{título: linhas} das seções com registro e {título: motivo} do que ficou de fora."""
		partes = self.como(ator, lambda: meus_dados.juntar(frappe.get_doc("Pessoa", {"cpf": ator.cpf})))
		secoes = [x for x in partes if isinstance(x, meus_dados.Secao)]
		return {s.titulo: [dict(zip(s.rotulos, linha, strict=True)) for linha in s.linhas] for s in secoes if s.linhas}, {x.titulo: x.motivo for x in partes if isinstance(x, meus_dados.Fora)}


class TestTAC(ComArquivo, ComReputacao):
	bloquear = ComModeracao.bloquear

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for doctype in (moderacao.RECURSO, moderacao.BLOQUEIO, moderacao.DENUNCIA):
			frappe.db.delete(doctype)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		super().tearDown()

	def test_o_frete_o_pagamento_e_a_posicao_de_quem_leva_saem_e_a_avaliacao_so_depois_de_aparecer(self):
		v = self.concluido()
		self.avaliar(v, {"pontualidade": 2, "cuidado_com_a_carga": 3, "comunicacao": 4})
		meus, _fora = self.arquivo(self.eu)
		self.assertEqual([x["Frete"] for x in meus["Fretes"]], [v["frete"]])
		self.assertRegex(meus["Fretes"][0]["Valor do frete (R$)"], r"^R\$ \d[\d.]*,\d{2}$")
		for titulo in ("Pagamentos", "Viagens que você dirigiu", "Cheguei, Liberado e canhoto que você registrou", "RNTRC e CNH conferidos"):
			self.assertIn(titulo, meus)
		recebidas = "Avaliações que você recebeu levando carga"
		self.assertNotIn(recebidas, meus)

		frappe.db.set_value(AVALIACAO, {"frete": v["frete"]}, "aparece_em", add_to_date(now_datetime(), minutes=-1))
		meus, _fora = self.arquivo(self.eu)
		self.assertEqual([x["Pontualidade"] for x in meus[recebidas]], ["2"])
		da_empresa, _fora = self.arquivo(self.empresa)
		self.assertEqual({"Fretes", "Pagamentos", recebidas, "Quem emite as Notas"} & {*da_empresa}, set())  # são da Empresa
		self.assertIn("Cargas que você publicou", da_empresa)

	def test_a_conta_de_outra_pessoa_sai_sem_o_nome_nem_a_chave(self):
		propria = "Conta para receber, no seu nome"
		self.como(self.eu, pagamento.salvar_conta, parentesco=pagamento.PROPRIA, pix="joao@exemplo.com")
		self.assertEqual(self.arquivo(self.eu)[0][propria][0]["Chave PIX"], "joao@exemplo.com")
		self.como(self.eu, pagamento.salvar_conta, parentesco="Irmão ou irmã", titular="Maria Souza", pix="maria@exemplo.com")
		meus, _fora = self.arquivo(self.eu)
		self.assertNotIn(propria, meus)
		self.assertEqual(meus["Conta para receber, no nome de outra pessoa"][0]["De quem é a conta"], "Irmão ou irmã")
		self.assertNotRegex(str(meus), "Maria Souza|maria@exemplo.com")

	def test_a_denuncia_so_aparece_para_quem_fez(self):
		antes = self.arquivo(self.empresa)
		nome = self.publicar()["name"]
		com_a_carga = self.arquivo(self.empresa)
		self.como(self.eu, moderacao.denunciar, nome, "Golpe ou Empresa falsa", "Pediram PIX antes da coleta.")
		self.assertEqual([x["Relato"] for x in self.arquivo(self.eu)[0]["Denúncias que você fez"]], ["Pediram PIX antes da coleta."])
		self.assertEqual(self.arquivo(self.empresa), com_a_carga)  # nem a lista do que ficou de fora muda
		self.assertEqual(antes[1], com_a_carga[1])

	def test_o_bloqueio_sai_com_o_motivo_e_sem_a_anotacao_da_equipe(self):
		b = self.bloquear(self.eu.cpf, descricao="Documento fictício não confere.")
		frappe.db.set_value(moderacao.BLOQUEIO, b.name, "liberacao", "Anotação fictícia da equipe")
		meus, _fora = self.arquivo(self.eu)
		self.assertEqual([(x["Motivo"], x["O que aconteceu"]) for x in meus["Bloqueios"]], [("Fraude", "Documento fictício não confere.")])
		self.assertNotIn("Anotação fictícia", str(meus))

	def test_quem_so_usa_o_emissor_com_o_frete_desligado_nao_ve_nada_do_frete(self):
		ator = self.logado()
		com_o_frete = self.arquivo(ator)
		self.configurar(frete_ligado=0)
		sem_o_frete = self.arquivo(ator)
		self.assertIn("Denúncias feitas por outras pessoas", com_o_frete[1])
		self.assertNotIn("Denúncias feitas por outras pessoas", sem_o_frete[1])
		self.assertEqual(com_o_frete[0], sem_o_frete[0])


class TestMotorista(ComArquivo, ComMotorista):
	def test_a_posicao_e_do_motorista_e_o_valor_e_do_dono(self):
		ator, v = self.do_segundo()
		self.atribuir(v, ator)
		self.responder(v, ator)
		self.enviar(self.ver(v["frete"], ator), ator=ator)
		registros = "Cheguei, Liberado e canhoto que você registrou"
		dele, do_dono = self.arquivo(ator)[0], self.arquivo(self.eu)[0]
		self.assertEqual(len(dele[registros]), 1)
		self.assertTrue(float(dele[registros][0]["Latitude"].replace(",", ".")))
		self.assertNotIn("Fretes", dele)
		self.assertNotIn(registros, do_dono)
		self.assertIn("Fretes", do_dono)
		self.assertFalse(aparece(ator.cpf, str(do_dono)))  # nem cru, nem com os pontos


class TestProdutorRural(ComArquivo, ComProdutor):
	def test_a_empresa_dele_e_ele_mesmo(self):
		ator = self.produtor()
		nome = self.publicar(ator)["name"]
		dele = self.arquivo(ator)[0]
		self.assertEqual([x["Carga"] for x in dele["Cargas do produtor rural"]], [nome])
		self.assertEqual(dele["Produtor rural com o seu CPF"][0]["CPF"], formatos.documento(ator.cpf))
		self.assertIn("Quem emite as Notas", dele)  # o endereço da fazenda e a inscrição estadual
		self.assertNotIn("Cargas do produtor rural", self.arquivo(self.empresa)[0])
