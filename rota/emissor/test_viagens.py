"""O motorista da frota no app: o Gestor convida, ele entra, vê só as viagens que dirige, sem dinheiro nem nada do escritório, e
encerra o MDF-e com o A1 da Empresa. No Simulado, como a pessoa logada."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime

from rota.emissor import emissao, eventos, notas, prontidao, viagens
from rota.emissor.doctype.nota.nota import TRANSPORTADORA_FEZ_O_MDFE
from rota.emissor.situacao import Codigo
from rota.emissor.test_emissao import pango
from rota.emissor.test_empresa import ComEmpresa
from rota.nucleo import aparelho, cadastro, certificado, conta, empresa, plano
from rota.nucleo.test_aparelho import PIN
from rota.nucleo.test_entrar import gerar_cpf


class ComMotorista(ComEmpresa):
	def convidado_a_dirigir(self, gestor, nome="PEDRO DA FROTA"):
		"""O motorista cadastrado na frota e convidado, que ainda não aceitou."""
		ator = self.logado()
		minha = self.como(gestor, empresa.salvar_motorista, nome=nome, cpf=ator.cpf, email=ator.email)
		ator.motorista = next(m["name"] for m in minha["motoristas"] if m["cpf"] == ator.cpf)
		self.como(gestor, empresa.convidar_motorista, ator.motorista)
		frappe.db.commit()  # nosemgrep
		return ator

	def dirige(self, gestor, nome="PEDRO DA FROTA"):
		ator = self.convidado_a_dirigir(gestor, nome)
		self.como(ator, empresa.aceitar, ator.motorista, self.codigo_do_convite(ator.email), ator.navegador.publica())
		frappe.db.commit()  # nosemgrep
		return ator

	def viagem(self, gestor, motorista, **mudancas):
		"""Uma Nota da Empresa com o motorista, já autorizada."""
		com_ele = SimpleNamespace(veiculo=gestor.veiculo, motorista=motorista.motorista)
		nota = self.processar(self.nota_da_empresa(gestor, com_ele, **mudancas), gestor)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		return nota

	def descarregar(self, ator, nota, chave=None, navegador=None):
		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return viagens.encerrar_assinado(nota, chave, (navegador or ator.navegador).assinar(desafio, "Encerrar", nota))

		return self.como(ator, assinado)


class TestViagens(ComMotorista):
	def processar_encerrar(self, ator, nota):
		"""O que o worker faz: o evento e, depois do commit, o aviso ao escritório, que é outro trabalho da fila."""
		frappe.enqueue.reset_mock()
		self.como(ator, eventos.processar_evento, nota, "Encerrar", "Autorizada", {})
		self.assertEqual(self.avisos(ator, "Descarregou%"), [])
		for pedido in frappe.enqueue.call_args_list:
			if pedido.args[0] is eventos.avisar_o_escritorio:
				self.assertTrue(pedido.kwargs["enqueue_after_commit"])
				self.como(ator, eventos.avisar_o_escritorio, pedido.kwargs["nota"])

	def avisos(self, ator, assunto):
		return frappe.get_all("E-mail Simulado", {"destino": ator.email, "assunto": ["like", assunto]}, pluck="texto")

	# --- o convite ---

	def test_o_gestor_convida_e_o_motorista_entra_com_o_codigo_sem_papel_nenhum(self):
		gestor = self.gestor()
		joao = self.convidado_a_dirigir(gestor)
		self.assertEqual(self.como(joao, viagens.listar), [])
		self.assertEqual([(c["papel"], c["name"]) for c in self.como(joao, empresa.convites)], [("Motorista", joao.motorista)])
		# O convite foi ao e-mail com que ele entrou: o código do login já provou o mesmo, e não se pede outro.
		self.assertFalse(self.como(joao, empresa.convites)[0]["pede_codigo"])
		self.como(joao, empresa.aceitar, joao.motorista, "", joao.navegador.publica())

		acesso = {m["name"]: m["acesso"] or None for m in self.como(gestor, empresa.minha)["motoristas"]}
		self.assertEqual(acesso, {joao.motorista: "Ativo", gestor.motorista: None})
		self.assertTrue(self.como(joao, prontidao.posso_emitir)["viagens"])
		self.assertFalse(self.como(gestor, prontidao.posso_emitir)["viagens"])
		self.assertNotIn(empresa.PAPEL, frappe.get_roles(joao.usuario))
		self.assertFalse(frappe.db.exists("User Permission", {"user": joao.usuario}))
		self.assertEqual(self.como(joao, empresa.convites), [])

	def test_so_o_gestor_convida_e_outro_cpf_nao_aceita(self):
		gestor, outro = self.gestor(), self.gestor()
		operador = self.convidado(gestor)
		joao = self.convidado_a_dirigir(gestor)
		with self.assertRaises(frappe.PermissionError):
			self.como(operador, empresa.convidar_motorista, joao.motorista)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(outro, empresa.convidar_motorista, joao.motorista)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(outro, empresa.tirar_acesso, joao.motorista)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(self.logado(), empresa.aceitar, joao.motorista, self.codigo_do_convite(joao.email), joao.navegador.publica())

	def test_sem_email_o_convite_pede_e_o_email_digitado_fica_no_cadastro(self):
		gestor = self.gestor()
		minha = self.como(gestor, empresa.salvar_motorista, nome="SEM EMAIL", cpf=gerar_cpf())
		nome = next(m["name"] for m in minha["motoristas"] if m["nome"] == "SEM EMAIL")
		with self.assertRaisesRegex(frappe.ValidationError, "e-mail"):
			self.como(gestor, empresa.convidar_motorista, nome)
		email = f"novo-{frappe.generate_hash(length=8)}@exemplo.com"
		self.emails.append(email)
		self.como(gestor, empresa.convidar_motorista, nome, email)
		self.assertEqual(frappe.db.get_value("Motorista", nome, ["email", "acesso"]), (email, "Convidado"))
		self.assertEqual(len(self.codigo_do_convite(email)), 6)

	def test_email_apagado_na_tela_nao_manda_o_codigo_ao_endereco_antigo(self):
		gestor = self.gestor()
		frappe.db.set_value("Motorista", gestor.motorista, "email", "errado@exemplo.com")
		with self.assertRaisesRegex(frappe.ValidationError, "Informe o e-mail do motorista"):
			self.como(gestor, empresa.convidar_motorista, gestor.motorista, "")

	def com_cadastro_proprio(self, gestor):
		"""O caminhoneiro com A1 e frota dele (`self.eu`), que aceita o convite para dirigir pela Empresa."""
		self.como(gestor, empresa.salvar_motorista, nome="ZE", cpf=self.eu.cpf, email=self.eu.email)
		self.eu.motorista = frappe.db.get_value("Motorista", {"empresa": gestor.empresa, "cpf": self.eu.cpf})
		self.como(gestor, empresa.convidar_motorista, self.eu.motorista)
		aceito = self.como(self.eu, empresa.aceitar, self.eu.motorista, self.codigo_do_convite(self.eu.email), self.eu.navegador.publica(), PIN)
		self.assertNotIn("erro", aceito)
		frappe.db.commit()  # nosemgrep
		return self.eu

	def test_o_gestor_que_dirige_so_tem_suas_viagens_quando_ha_viagem_dele(self):
		gestor = self.gestor()
		self.como(gestor, empresa.eu_dirijo)
		gestor.motorista = frappe.db.get_value("Motorista", {"cpf": gestor.cpf, "acesso": "Ativo"})
		self.assertTrue(gestor.motorista)
		self.assertFalse(self.como(gestor, prontidao.posso_emitir)["viagens"])
		nota = self.viagem(gestor, gestor)
		self.assertTrue(self.como(gestor, prontidao.posso_emitir)["viagens"])
		self.assertEqual([v["name"] for v in self.como(gestor, viagens.listar)], [nota.name])

	def test_o_caminhoneiro_aceita_dirigir_pela_empresa_e_cada_nota_sai_com_o_certificado_do_seu_dono(self):
		gestor = self.gestor()
		minha = self.emitir_e_processar(self.nova_nota())
		ze = self.com_cadastro_proprio(gestor)
		dela = self.viagem(gestor, ze)

		self.assertEqual([v["name"] for v in self.como(ze, viagens.listar)], [dela.name])
		pode = self.como(ze, prontidao.posso_emitir)
		self.assertEqual((pode["pode"], pode["viagens"], pode["da_empresa"]), (True, True, False))
		self.assertFalse(frappe.db.exists("User Permission", {"user": ze.usuario, "allow": "Empresa"}))

		# A Nota dele continua dele, mesmo aberta depois do convite; a da Empresa, dela.
		self.encerrada(minha.name)
		outra = self.emitir_e_processar(self.nova_nota())
		da_empresa = frappe.db.get_value("Empresa", gestor.empresa, "emitente")
		self.assertEqual((outra.empresa, outra.emitente), (None, minha.emitente))
		self.assertEqual((dela.empresa, dela.emitente), (gestor.empresa, da_empresa))
		self.assertNotEqual(minha.emitente, da_empresa)

		# O Descarreguei dele na viagem da Empresa abre só o A1 dela.
		with patch.object(certificado, "carregar", wraps=certificado.carregar) as carregar:
			self.descarregar(ze, dela.name)
			self.como(ze, eventos.processar_evento, dela.name, "Encerrar", "Autorizada", {})
		self.assertEqual({c.args[0] for c in carregar.call_args_list}, {da_empresa})

		# Um não entra na Nota do outro pelas portas do escritório nem pelas do dono.
		for ator, nota in ((gestor, outra.name), (ze, dela.name)):
			with self.subTest(nota), self.assertRaises(frappe.DoesNotExistError):
				self.como(ator, emissao.ler, nota)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(gestor, viagens.ler, outra.name)

	def test_quem_dirige_pela_empresa_faz_depois_o_proprio_cadastro(self):
		joao = self.dirige(self.gestor())
		meu = self.como(joao, cadastro.salvar_caminhoneiro, nome="PEDRO", celular="61988887777", caminho="Certificado próprio", rntrc="12345678")
		self.assertEqual(meu["caminhoneiro"]["cpf"], joao.cpf)
		self.assertTrue(self.como(joao, prontidao.posso_emitir)["viagens"])

	def test_gestor_e_operador_continuam_sem_cadastro_de_caminhoneiro(self):
		gestor = self.gestor()
		for ator in (gestor, self.convidado(gestor)):
			with self.assertRaisesRegex(frappe.ValidationError, "equipe de uma Empresa"):
				self.como(ator, cadastro.salvar_caminhoneiro, nome="X", celular="61988887777", caminho="Certificado próprio", rntrc="12345678")
		self.como(gestor, empresa.convidar, self.eu.cpf, self.eu.email, "Operador", 0)
		convite = self.como(self.eu, empresa.convites)[0]["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "cadastro de caminhoneiro"):
			self.como(self.eu, empresa.aceitar, convite, self.codigo_do_convite(self.eu.email), self.eu.navegador.publica(), PIN)

	def test_dirige_por_duas_empresas_e_uma_o_remove_sem_tocar_na_conta_dele(self):
		uma, outra = self.gestor(), self.gestor()
		ze = self.com_cadastro_proprio(uma)
		da_uma = self.viagem(uma, ze).name
		numa = ze.motorista
		da_outra = self.viagem(outra, self.com_cadastro_proprio(outra)).name
		self.assertEqual({v["name"] for v in self.como(ze, viagens.listar)}, {da_uma, da_outra})
		with self.assertRaises(frappe.DoesNotExistError):  # a frota de uma não enxerga o cadastro na outra
			self.como(uma, empresa.tirar_acesso, ze.motorista)

		with self.assertRaisesRegex(frappe.ValidationError, "viagem que não terminou"):
			self.como(uma, empresa.remover_da_frota, "Motorista", numa)
		self.descarregar(ze, da_uma)
		self.processar_encerrar(ze, da_uma)
		self.como(uma, empresa.remover_da_frota, "Motorista", numa)
		self.assertEqual([v["name"] for v in self.como(ze, viagens.listar)], [da_outra])
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(ze, viagens.ler, da_uma)
		pode = self.como(ze, prontidao.posso_emitir)
		self.assertEqual((pode["pode"], pode["viagens"]), (True, True))
		self.assertEqual(self.emitir_e_processar(self.nova_nota()).situacao, "Autorizada")

	def test_trocar_o_cpf_do_motorista_acaba_com_o_acesso(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		self.viagem(gestor, joao)
		self.como(gestor, empresa.salvar_motorista, motorista=joao.motorista, cpf=gerar_cpf())
		self.assertEqual(self.como(joao, viagens.listar), [])
		self.assertEqual(frappe.db.get_value("Motorista", joao.motorista, ["acesso", "pessoa"]), (None, None))

	def test_convite_a_outro_email_so_se_aceita_com_o_codigo_dele(self):
		"""Quem registrou o CPF antes do dono entra com o próprio e-mail: sem o código, ele tomaria o lugar do motorista."""
		gestor = self.gestor()
		joao = self.convidado_a_dirigir(gestor)
		self.como(gestor, empresa.salvar_motorista, motorista=joao.motorista, email="certo@exemplo.com")
		self.como(gestor, empresa.convidar_motorista, motorista=joao.motorista)
		self.assertTrue(self.como(joao, empresa.convites)[0]["pede_codigo"])
		for codigo in ("", "000000"):
			self.assertEqual(self.como(joao, empresa.aceitar, joao.motorista, codigo, joao.navegador.publica())["erro"], "Código errado.")
		self.como(joao, empresa.aceitar, joao.motorista, self.codigo_do_convite("certo@exemplo.com"), joao.navegador.publica())
		self.assertEqual(frappe.db.get_value("Motorista", joao.motorista, "acesso"), "Ativo")

	def test_convite_vencido_nao_entra_nem_sem_o_codigo(self):
		joao = self.convidado_a_dirigir(self.gestor())
		frappe.db.set_value("Codigo de Acesso", {"convite": joao.motorista}, "expira_em", "2026-01-01")
		self.assertIn("Peça ao Gestor", self.como(joao, empresa.aceitar, joao.motorista, "", joao.navegador.publica())["erro"])
		self.assertEqual(frappe.db.get_value("Motorista", joao.motorista, "acesso"), "Convidado")

	def test_trocar_o_email_de_quem_ainda_nao_aceitou_mata_o_codigo_que_foi_ao_email_errado(self):
		gestor = self.gestor()
		joao = self.convidado_a_dirigir(gestor)
		codigo = self.codigo_do_convite(joao.email)
		self.como(gestor, empresa.salvar_motorista, motorista=joao.motorista, email="certo@exemplo.com")
		self.assertEqual(self.como(joao, empresa.convites), [])
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(joao, empresa.aceitar, joao.motorista, codigo, joao.navegador.publica())

	# --- o que ele vê ---

	def test_ve_so_a_viagem_dele_e_nada_do_escritorio(self):
		gestor = self.gestor()
		joao, maria = self.dirige(gestor), self.dirige(gestor, "MARIA DA FROTA")
		dele = self.viagem(gestor, joao, valor_frete=4321.98, pix="pix-da-empresa@exemplo.com")
		rascunho = self.nota_da_empresa(gestor, SimpleNamespace(veiculo=gestor.veiculo, motorista=joao.motorista))

		lista = self.como(joao, viagens.listar)
		self.assertEqual([v["name"] for v in lista], [dele.name])
		self.assertTrue(lista[0]["mdfe_aberto"])
		lida = self.como(joao, viagens.ler, dele.name)
		self.assertEqual(
			(lida["situacao"], lida["origem_municipio"], lida["empresa"]), ("Autorizada", dele.origem_municipio, "TRANSPORTADORA FICTICIA LTDA")
		)
		self.assertEqual(lida["entregas"][0]["entrega"]["nome"], dele.participante("Destinatário").nome)
		self.assertEqual([d["tipo"] for d in lida["documentos"]], ["CT-e", "MDF-e"])
		tudo = json.dumps([lista, lida], default=str, ensure_ascii=False)
		for segredo in ("4321", "pix-da-empresa", "frete", "pix", "valor", "certificado", "APOL-EMP", "xml"):
			self.assertNotIn(segredo, tudo)

		for nota in (dele.name, rascunho):
			for funcao, args in ((viagens.ler, ()), (viagens.baixar, ("CT-e",)), (viagens.encerrar, ())):
				if (nota, funcao) != (dele.name, None):
					with self.subTest(nota=nota, funcao=funcao.__name__), self.assertRaises(frappe.DoesNotExistError):
						self.como(maria, funcao, nota, *args)
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(joao, viagens.ler, rascunho)
		self.assertEqual(self.como(maria, viagens.listar), [])

	def test_as_portas_do_escritorio_seguem_fechadas_para_ele(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao).name
		for funcao, args in (
			(emissao.ler, (nota,)), (emissao.baixar, (nota, "CT-e")), (emissao.enviar_ao_motorista, (nota,)), (emissao.copiar, (nota,)),
			(eventos.encerrar, (nota,)), (eventos.cancelar, (nota, "Motivo com quinze letras", 0)), (eventos.corrigir, (nota, "compl", "xObs", "x")),
			(empresa.salvar, ()), (empresa.convidar, (gerar_cpf(), "a@exemplo.com")), (empresa.tirar_acesso, (joao.motorista,)),
			(empresa.salvar_motorista, ()), (empresa.remover_da_frota, ("Motorista", joao.motorista)), (plano.assinar, ("Mensal",)),
		):  # fmt: skip
			with self.subTest(funcao=f"{funcao.__module__}.{funcao.__name__}"), self.assertRaises(
				(frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError)
			):
				self.como(joao, funcao, *args)
			frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Autorizada")
		self.assertEqual(self.como(joao, notas.listar)["notas"], [])
		self.assertIsNone(self.como(joao, empresa.minha)["empresa"])
		self.assertIsNone(self.como(joao, certificado.meu_certificado)["certificado"])

	def test_baixa_os_pdfs_da_viagem_dele(self):
		if not pango():
			self.skipTest("WeasyPrint sem o Pango neste sistema")
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao).name
		for tipo, nome in (("CT-e", "DACTE"), ("MDF-e", "DAMDFE")):
			self.como(joao, viagens.baixar, nota, tipo)
			self.assertEqual(frappe.local.response.type, "pdf")
			self.assertTrue(frappe.local.response.filename.startswith(nome))

	# --- o Descarreguei ---

	def test_descarrega_com_o_a1_da_empresa_e_o_escritorio_recebe_o_aviso(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao).name

		pedida = self.descarregar(joao, nota)
		self.assertEqual(pedida["situacao"], "Emitindo")
		self.assertNotIn("valor_frete", pedida)
		self.assertEqual(self.avisos(gestor, "Descarregou%"), [])  # só quando a SEFAZ registra
		self.processar_encerrar(joao, nota)

		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Encerrada")
		self.assertEqual(self.como(gestor, emissao.ler, nota)["situacao"], "Encerrada")
		self.assertFalse(self.como(joao, viagens.listar)[0]["mdfe_aberto"])
		avisos = self.avisos(gestor, "Descarregou%")
		self.assertEqual(len(avisos), 1)
		self.assertIn("PEDRO DA FROTA", avisos[0])

	def test_a_tela_so_diz_encerrando_e_so_mostra_a_recusa_do_proprio_encerramento(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao)
		recusa = {"motivo_codigo": Codigo.RECUSADO, "motivo_situacao": "220: Rejeição do pedido"}
		for pedido, dele in (("Encerrar", True), ("Cancelar", False), (None, False)):
			nota.db_set({"situacao": "Emitindo", "evento_pedido": pedido})
			self.assertIs(self.como(joao, viagens.ler, nota.name)["encerrando"], dele)
			nota.db_set({"situacao": "Autorizada", **recusa})
			lida = self.como(joao, viagens.ler, nota.name)
			self.assertEqual((lida["encerrando"], lida["aviso"]), (False, recusa["motivo_situacao"] if dele else None))

	def test_com_o_mdfe_da_transportadora_a_viagem_diz_de_quem_ele_e(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao)
		self.assertIs(self.como(joao, viagens.ler, nota.name)["mdfe_da_transportadora"], False)
		nota.db_set({"subcontratacao": 1, "mdfe_transportadora": TRANSPORTADORA_FEZ_O_MDFE})
		self.assertIs(self.como(joao, viagens.ler, nota.name)["mdfe_da_transportadora"], True)

	def test_com_outro_mdfe_aberto_o_aviso_nao_diz_que_a_placa_esta_livre(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao)
		mdfe = next(d for d in nota.documentos if d.tipo == "MDF-e")
		self.descarregar(joao, nota.name)
		self.processar_encerrar(joao, nota.name)
		self.assertIn("A placa está livre", self.avisos(gestor, "Descarregou%")[0])
		frappe.db.set_value("Documento da Nota", mdfe.name, "situacao", "Autorizado")  # o de outro estado, que segue aberto
		frappe.db.delete("E-mail Simulado", {"destino": gestor.email})
		self.como(joao, eventos.avisar_o_escritorio, nota.name)
		[aviso] = self.avisos(gestor, "Descarregou%")
		self.assertNotIn("A placa está livre", aviso)
		self.assertIn("Ainda falta encerrar 1 MDF-e", aviso)

	def test_quando_o_escritorio_encerra_ninguem_recebe_aviso_de_motorista(self):
		gestor = self.gestor()
		nota = self.viagem(gestor, self.dirige(gestor)).name
		self.processar_encerrar(gestor, nota)
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Encerrada")
		self.assertEqual(self.avisos(gestor, "Descarregou%"), [])

	def test_sem_o_aparelho_registrado_nao_encerra(self):
		gestor = self.gestor()
		joao, outro = self.dirige(gestor), self.logado()
		nota = self.viagem(gestor, joao).name
		with self.assertRaises(frappe.PermissionError):
			self.descarregar(joao, nota, navegador=outro.navegador)
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Autorizada")

	def test_tirado_pelo_gestor_perde_tudo_na_hora_tambem_as_viagens_antigas(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao).name
		self.como(gestor, empresa.tirar_acesso, joao.motorista)
		self.assertEqual(self.como(joao, viagens.listar), [])
		self.assertFalse(self.como(joao, prontidao.posso_emitir)["viagens"])
		with self.assertRaises(frappe.DoesNotExistError):
			self.como(joao, viagens.ler, nota)
		with self.assertRaises(frappe.DoesNotExistError):
			self.descarregar(joao, nota)
		self.assertEqual(frappe.db.get_value("Nota", nota, "motorista"), joao.motorista)  # a Nota segue com ele

	def test_excluir_a_conta_tira_o_acesso_e_o_cadastro_da_frota_fica(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		pessoa = frappe.db.get_value("Pessoa", {"usuario": joao.usuario})
		self.como(joao, conta.excluir)
		frappe.db.commit()  # nosemgrep
		frappe.db.set_value("Pessoa", pessoa, "cpf", joao.cpf)  # para o tearDown achar
		self.assertEqual(frappe.db.get_value("Motorista", joao.motorista, ["nome", "acesso", "pessoa"]), ("PEDRO DA FROTA", None, None))

	# --- o lembrete ---

	def test_mdfe_aberto_da_empresa_lembra_o_gestor_e_o_motorista_com_acesso(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao)
		mdfe = next(d.name for d in nota.documentos if d.tipo == "MDF-e")
		frappe.db.set_value("Documento da Nota", mdfe, "autorizado_em", add_days(now_datetime(), -1))
		frappe.db.commit()  # nosemgrep
		for _vez in range(2):  # o job de novo no mesmo dia não repete
			eventos.lembrar_encerrar()
		[do_gestor], [do_motorista] = self.avisos(gestor, "Encerre o MDF-e%"), self.avisos(joao, "Encerre o MDF-e%")
		self.assertIn(f"/emissor/nota?nome={nota.name}", do_gestor)
		self.assertIn(f"/emissor/viagem?nome={nota.name}", do_motorista)

	def test_o_gestor_que_dirige_recebe_um_lembrete_so_e_quem_nao_e_o_condutor_nenhum(self):
		gestor = self.gestor()
		joao = self.dirige(gestor)
		nota = self.viagem(gestor, joao)
		mdfe = next(d.name for d in nota.documentos if d.tipo == "MDF-e")
		frappe.db.set_value("Documento da Nota", mdfe, "autorizado_em", add_days(now_datetime(), -1))
		pessoa = frappe.db.get_value("Pessoa", {"usuario": gestor.usuario})
		frappe.db.set_value("Motorista", joao.motorista, "pessoa", pessoa)
		quem = frappe._dict(caminhoneiro=None, empresa=nota.empresa, motorista=joao.motorista, condutor_cpf=joao.cpf)
		self.assertEqual(eventos._a_quem_lembrar(quem), [(pessoa, "nota")])
		outra = frappe.db.get_value("Pessoa", {"usuario": joao.usuario})
		frappe.db.set_value("Motorista", joao.motorista, "pessoa", outra)
		self.assertEqual(eventos._a_quem_lembrar(quem), [(pessoa, "nota"), (outra, "viagem")])
		quem.condutor_cpf = "00000000000"  # o cadastro passou a outra pessoa depois da viagem
		self.assertEqual(eventos._a_quem_lembrar(quem), [(pessoa, "nota")])
