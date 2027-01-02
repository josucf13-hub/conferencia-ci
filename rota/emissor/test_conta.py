"""Exclusão de conta (#72) no Simulado: MariaDB de verdade, Nota autorizada pelos simuladores dos autorizadores,
XML nos XSD oficiais e o A1 fictício. O que a pessoa percebe: a recusa com o que falta resolver, o ZIP, a conta
apagada e a guarda legal que fica sem acesso pelo perfil.
"""

import base64
import io
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import get_test_client, get_url, now_datetime

from rota.emissor import emissao, notas, subcontratacao, test_eventos
from rota.emissor.test_emissao import Emissao, pango
from rota.emissor.test_empresa import ComEmpresa
from rota.emissor.test_subcontratacao import pdf_com, subcontratada
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import auditoria, cadastro, certificado as certificado_do_titular, conta, correio, modelos_de_email, parceiro
from rota.nucleo.documentos import completar_cpf
from rota.nucleo.test_certificado import SENHA
from rota.tests.certificados import gerar_a1


class TestExclusaoDeConta(Emissao):
	autorizada = test_eventos.TestEventos.autorizada
	pedir = test_eventos.TestEventos.pedir

	def pessoa(self):
		return frappe.db.get_value("Pessoa", {"usuario": self.eu.usuario})

	def excluir(self):
		pessoa = self.pessoa()
		resultado = self.como(self.eu, conta.excluir)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		self.assertEqual(frappe.db.get_value("Pessoa", pessoa, ["cpf", "email"]), (None, None))
		self.assertFalse(frappe.db.exists("Caminhoneiro", {"cpf": self.eu.cpf}))
		self.cpf_de_volta(pessoa)
		return resultado

	def o_mesmo_pdf_de_dois(self):
		"""O PDF do MDF-e sem a chave legível: o nome do arquivo leva o da Nota. Volta [(Nota, o que o app respondeu)]."""
		if not pango():
			self.skipTest("sem o Pango, o WeasyPrint não gera o PDF")
		self.outro, arquivo = self.tac_cnpj(), pdf_com(f"ilegível {frappe.generate_hash()}")
		return [
			(nota := self.nova_nota(ator, **subcontratada()), self.como(ator, subcontratacao.guardar_mdfe, nota, arquivo=arquivo))
			for ator in (self.eu, self.outro)
		]

	def test_o_pdf_igual_nao_diz_a_nota_do_outro(self):
		(nota_de_um, _lida), (nota_do_outro, lida) = self.o_mesmo_pdf_de_dois()
		self.assertIn(nota_do_outro, lida["mdfes_da_transportadora"][0]["pdf"])
		self.assertNotIn(nota_de_um, frappe.as_json(lida))

	def test_o_pdf_igual_do_outro_fica_quando_um_exclui_a_conta(self):
		dois = self.o_mesmo_pdf_de_dois()
		caminhos = [Path(frappe.get_site_path(lida["mdfes_da_transportadora"][0]["pdf"].lstrip("/"))) for _nota, lida in dois]
		self.assertTrue(all(c.exists() for c in caminhos))
		self.excluir()
		self.como(self.outro, subcontratacao.baixar_mdfe, dois[1][0])
		self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF"))
		with self.subTest("o de quem saiu não fica no disco"):
			self.assertEqual([c.exists() for c in caminhos], [False, True])
		self.eu = self.outro
		self.excluir()
		self.assertEqual([c.exists() for c in caminhos], [False, False])

	def cte_fora_do_prazo_de_cancelar(self, nota):
		cte = next(d for d in frappe.get_doc("Nota", nota).documentos if d.tipo == "CT-e")
		frappe.db.set_value("Documento da Nota", cte.name, "autorizado_em", now_datetime() - timedelta(days=8))
		frappe.db.commit()  # nosemgrep

	def baixar_zip(self):
		"""Numa requisição de verdade: o GET, que o Frappe desfaz no fim, precisa gravar que o ZIP saiu."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a requisição lê do banco
		url = urljoin(get_url(), "/api/method/rota.emissor.notas.zip_da_conta")
		resposta = make_request(self.eu.cliente.get, (url,), {"headers": {"X-Forwarded-For": self.eu.ip}})
		self.assertEqual(resposta.status_code, 200)
		frappe.db.rollback()  # vê o que a requisição gravou
		return resposta.headers["Content-Disposition"], zipfile.ZipFile(io.BytesIO(resposta.data))

	def test_exclusao_recusada_com_mdfe_aberto_e_cte_cancelavel(self):
		nota = self.autorizada()

		pendencias = self.como(self.eu, conta.antes_de_excluir)["pendencias"]

		self.assertEqual(len(pendencias), 3, pendencias)
		self.assertIn("1 MDF-e aberto", pendencias[0])
		self.assertIn("1 CT-e", pendencias[1])
		self.assertIn("Baixe o ZIP", pendencias[2])
		with self.assertRaisesRegex(frappe.ValidationError, "MDF-e aberto"):
			self.como(self.eu, conta.excluir)
		frappe.db.rollback()
		self.assertTrue(frappe.db.get_value("Pessoa", self.pessoa(), "cpf"))

		# Encerrado na coleta, porque o caminhão não saiu, o CT-e ainda cancela por 168 horas: segue recusada.
		origem = frappe.db.get_value("Nota", nota, ["origem_uf as uf", "origem_cod_mun as cod_mun"], as_dict=True)
		self.pedir(nota, "Encerrar", local=dict(origem))
		pendencias = self.como(self.eu, conta.antes_de_excluir)["pendencias"]
		self.assertEqual(len(pendencias), 2, pendencias)
		self.assertIn("ainda pode ser cancelado", pendencias[0])

		# Com carta de correção o CT-e não cancela mais: deixa de pesar.
		self.pedir(nota, "Carta de correção", grupo="compl", campo="xObs", valor="Observacao corrigida")
		pendencias = self.como(self.eu, conta.antes_de_excluir)["pendencias"]
		self.assertEqual(len(pendencias), 1, pendencias)
		self.assertIn("Baixe o ZIP", pendencias[0])

	def test_exclusao_espera_a_resposta_da_sefaz(self):
		nota = self.nova_nota()
		self.assertEqual(self.emitir(nota)["situacao"], "Emitindo")
		with self.assertRaisesRegex(frappe.ValidationError, "espera a resposta da SEFAZ"):
			self.como(self.eu, conta.excluir)
		frappe.db.rollback()
		self.assertTrue(frappe.db.get_value("Pessoa", self.pessoa(), "cpf"))

	def test_emissao_que_comeca_no_meio_da_exclusao_segura_o_certificado(self):
		nota = self.nova_nota()
		frappe.db.commit()  # nosemgrep

		def emitindo(_emitentes):
			frappe.db.set_value("Nota", nota, "situacao", "Emitindo")

		with patch.object(conta, "_encerrar_plano", emitindo), self.assertRaisesRegex(frappe.ValidationError, "espera a resposta da SEFAZ"):
			self.como(self.eu, conta.excluir)
		frappe.db.rollback()
		self.assertTrue(frappe.db.exists("Certificado", {"emitente": self.emitente().name, "situacao": "Ativo"}))

	def test_viagem_encerrada_nao_espera_o_prazo_de_cancelar(self):
		self.pedir(self.autorizada(), "Encerrar")
		pendencias = self.como(self.eu, conta.antes_de_excluir)["pendencias"]
		self.assertEqual(len(pendencias), 1, pendencias)
		self.assertIn("Baixe o ZIP", pendencias[0])

	def test_mostra_o_que_fica_entrega_o_zip_e_apaga_a_conta_com_a_guarda_legal_sem_acesso_pelo_perfil(self):
		nota = self.pedir(self.autorizada(), "Encerrar")
		self.cte_fora_do_prazo_de_cancelar(nota.name)
		antes = self.como(self.eu, conta.antes_de_excluir)
		self.assertTrue(any("6º ano" in item for item in antes["fica"]), antes["fica"])
		self.assertTrue(any("certificado" in item for item in antes["apaga"]), antes["apaga"])
		with self.assertRaisesRegex(frappe.ValidationError, "Baixe o ZIP"):
			self.como(self.eu, conta.excluir)
		frappe.db.rollback()

		# O ZIP traz os XML com protocolo e, com o Pango, o DACTE e o DAMDFE.
		nome, pacote = self.baixar_zip()
		self.assertIn("minhas-notas.zip", nome)
		cte, mdfe = self.documento(nota, "CT-e"), self.documento(nota, "MDF-e")
		esperados = {f"CTe-{cte.chave}.xml", f"MDFe-{mdfe.chave}.xml", f"procEvento-110112-{mdfe.chave}-1.xml"}
		if pango():
			esperados |= {f"DACTE-{cte.chave}.pdf", f"DAMDFE-{mdfe.chave}.pdf"}
		self.assertEqual(set(pacote.namelist()), esperados)
		validar_xml(pacote.read(f"CTe-{cte.chave}.xml"), emissao.TIPOS["CT-e"]["proc"])
		self.assertEqual(self.como(self.eu, conta.antes_de_excluir)["pendencias"], [])
		rascunho = self.nova_nota()  # nunca foi ao autorizador: sem guarda fiscal, com dados de terceiros
		anexo = frappe.get_doc({
			"doctype": "File", "file_name": "anexo-da-nota.txt", "content": b"anexo ficticio", "is_private": 1,
			"attached_to_doctype": "Nota", "attached_to_name": rascunho,
		}).insert(ignore_permissions=True)  # fmt: skip
		frappe.db.commit()  # nosemgrep

		pessoa = self.pessoa()
		emitente = self.emitente()
		certificado = emitente.certificado
		caminhoneiro = frappe.db.get_value("Caminhoneiro", {"pessoa": pessoa})
		email = frappe.db.get_value("Pessoa", pessoa, "email")
		self.assertTrue(frappe.db.exists("E-mail Simulado", {"destino": email}))
		outro = f"aviso-{frappe.generate_hash(length=8)}@exemplo.com"  # o do aviso de abertura da CNTA, se ela deu outro
		self.como(self.eu, cadastro.mudar_aviso_email, outro)
		correio.enviar(outro, modelos_de_email.CNTA_ABRIU, {})
		frappe.db.commit()  # nosemgrep

		# Sobra de um teste anterior no mesmo processo: o Frappe não agenda o logout depois do commit.
		frappe.flags.users_to_log_out = {"outro@pessoa.localhost"}
		self.excluir()

		# Apagados: a chave e o certificado, o perfil e os e-mails. O usuário não entra mais.
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": "Certificado", "name": certificado}))
		guardado = frappe.db.get_value("Certificado", certificado, ["cnpj", "titular", "certificado_pem", "cpf_titular"])
		self.assertEqual(guardado, (None, None, None, None))
		self.assertEqual(frappe.db.get_value("Pessoa", pessoa, "situacao"), conta.EXCLUIDA)
		self.assertIsNone(frappe.db.get_value("Pessoa", pessoa, "email"))
		self.assertEqual(
			frappe.db.get_value("Caminhoneiro", caminhoneiro, ["nome", "celular", "rntrc", "cpf"]), (None, None, None, None)
		)
		self.assertIsNone(frappe.db.get_value("Veiculo", {"caminhoneiro": caminhoneiro}, "placa"))
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": ["in", [email, outro]]}))
		self.assertIsNone(frappe.db.get_value("Caminhoneiro", caminhoneiro, "aviso_email"))
		self.assertFalse(frappe.db.get_value("User", self.eu.usuario, "enabled"))
		self.assertEqual(frappe.db.get_value("Aparelho", {"pessoa": pessoa}, "chave_publica"), None)
		self.assertEqual(frappe.db.get_value("Assinatura", {"emitente": emitente.name}, "situacao"), "Cancelada")

		self.assertFalse(frappe.db.exists("Nota", rascunho))
		self.assertFalse(frappe.db.exists("Participante da Nota", {"parent": rascunho}))
		self.assertFalse(frappe.db.exists("File", anexo.name))
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": "Nota", "deleted_name": rascunho}))

		# Fica a guarda legal: a Nota, o XML e o protocolo, sem acesso pelo perfil apagado.
		guardada = frappe.get_doc("Nota", nota.name)
		self.assertEqual({d.situacao for d in guardada.documentos}, {"Autorizado", "Encerrado"})
		self.assertTrue(all(d.xml and d.protocolo for d in guardada.documentos))
		url = urljoin(get_url(), "/api/method/rota.emissor.notas.listar")
		resposta = make_request(self.eu.cliente.get, (url,), {"headers": {"X-Forwarded-For": self.eu.ip}})
		self.assertEqual(resposta.status_code, 401, resposta.text)  # a sessão acabou com a conta

		# Quem entra de novo com o mesmo CPF começa do zero e não vê nada da conta excluída.
		de_novo = self.entrar_com(self.eu.cpf)
		self.assertNotEqual(de_novo.usuario, self.eu.usuario)
		self.assertFalse(frappe.db.exists("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"usuario": de_novo.usuario})}))
		vistas = self.como(de_novo, notas.listar)
		self.assertEqual((vistas["notas"], vistas["quantas"]), ([], 0))

		# Com o mesmo CNPJ, a numeração segue de onde parou: do 1, a SEFAZ recusaria por duplicidade.
		pfx = base64.b64encode(gerar_a1(emitente.cnpj, SENHA, cpf=de_novo.cpf)).decode()
		self.como(de_novo, certificado_do_titular.enviar, pfx, SENHA, aceite_do_termo=True)
		voltou = frappe.get_doc("Emitente", {"cnpj": emitente.cnpj})
		self.assertFalse(frappe.db.exists("E-mail Simulado", {"destino": ["is", "not set"]}))  # a conta excluída não tem e-mail para avisar
		self.assertEqual(voltou.name, emitente.name)
		self.assertEqual(voltou.pessoa, frappe.db.get_value("Pessoa", {"usuario": de_novo.usuario}))
		self.assertEqual((voltou.ultimo_numero_cte, voltou.ultimo_numero_mdfe), (1, 1))
		frappe.set_user("Administrator")

		acoes = frappe.get_all("Evento de Auditoria", {"referencia_nome": pessoa}, pluck="acao", order_by="name")
		self.assertIn("ZIP da conta entregue", acoes)
		self.assertEqual(acoes[-1], "Conta excluída")
		self.assertEqual(auditoria.verificar_cadeia(), [])

	def test_excluir_nao_mexe_no_certificado_que_outra_pessoa_ainda_nao_confirmou(self):
		de_outro = frappe.get_doc({"doctype": "Certificado", "situacao": "Aguardando o titular", "cpf_titular": "52998224725", "titular": "OUTRA PESSOA"}).insert(ignore_permissions=True)
		self.excluir()
		self.assertEqual(frappe.db.get_value("Certificado", de_outro.name, ["situacao", "cpf_titular"]), ("Aguardando o titular", "52998224725"))
		frappe.db.delete("Certificado", {"name": de_outro.name})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def test_excluir_encerra_as_sessoes_de_todos_os_aparelhos(self):
		aparelhos = []
		for _aparelho in range(2):
			self.cliente = get_test_client()
			self.assertEqual(self.chamar("pedir_codigo", cpf=self.cpf, email=self.email).status_code, 200)
			self.assertEqual(self.chamar("entrar", cpf=self.cpf, codigo=self.codigo_recebido()).status_code, 200)
			aparelhos.append(self.cliente)
		pessoa = frappe.db.get_value("Pessoa", {"cpf": self.cpf})

		def pedir(metodo, caminho):
			url = urljoin(get_url(), f"/api/method/{caminho}")
			return make_request(metodo, (url,), {"headers": {"X-Forwarded-For": self.ip}}).status_code

		listar = "rota.emissor.notas.listar"
		self.assertNotIn(401, [pedir(a.get, listar) for a in aparelhos])
		self.assertEqual(pedir(aparelhos[1].post, "rota.nucleo.conta.excluir"), 200)
		frappe.db.rollback()
		self.cpf_de_volta(pessoa)
		self.assertEqual([pedir(a.get, listar) for a in aparelhos], [401, 401])
	def test_excluir_a_conta_nao_mexe_no_certificado_que_outro_titular_ainda_nao_confirmou(self):
		"""O certificado que veio de parceiro espera sem Emitente: não é de quem está excluindo a conta."""
		de_outro = frappe.get_doc(
			{"doctype": "Certificado", "situacao": parceiro.AGUARDANDO, "cpf_titular": completar_cpf("123456780"), "titular": "OUTRO TITULAR"}
		).insert(ignore_permissions=True, ignore_mandatory=True)
		frappe.db.commit()  # nosemgrep
		self.addCleanup(frappe.db.delete, "Certificado", {"name": de_outro.name})

		self.excluir()

		depois = frappe.db.get_value("Certificado", de_outro.name, ["situacao", "titular"])
		self.assertEqual(depois, (parceiro.AGUARDANDO, "OUTRO TITULAR"))

	def entrar_com(self, cpf):
		"""Login com um CPF que já teve conta, como a pessoa faz no app."""
		from types import SimpleNamespace

		ator = SimpleNamespace(cliente=get_test_client(), cpf=cpf, email=f"novo-{frappe.generate_hash(length=8)}@exemplo.com")
		self.emails.append(ator.email)
		self.cliente = ator.cliente
		self.chamar("pedir_codigo", cpf=cpf, email=ator.email)
		self.assertEqual(self.chamar("entrar", cpf=cpf, codigo=self.codigo_recebido(ator.email)).status_code, 200)
		frappe.db.rollback()
		ator.usuario = frappe.db.get_value("Pessoa", {"cpf": cpf}, "usuario")
		return ator


class TestExclusaoNaEmpresa(ComEmpresa):
	def test_gestor_que_enviou_o_a1_e_exclui_a_conta_deixa_o_cnpj_com_outro_gestor(self):
		gestor = self.gestor()
		outro = self.convidado(gestor, papel="Gestor")
		pessoa = frappe.db.get_value("Pessoa", {"usuario": gestor.usuario})
		self.como(gestor, conta.excluir)
		frappe.db.commit()  # nosemgrep
		self.cpf_de_volta(pessoa)
		emitente = frappe.db.get_value("Empresa", gestor.empresa, "emitente")
		self.assertEqual(frappe.db.get_value("Emitente", emitente, "pessoa"), frappe.db.get_value("Pessoa", {"usuario": outro.usuario}))

	def test_gestor_unico_nao_exclui_e_quem_e_da_equipe_sai_dela_sem_tocar_no_certificado_da_empresa(self):
		gestor = self.gestor()
		operador = self.convidado(gestor)

		with self.assertRaisesRegex(frappe.ValidationError, "único Gestor"):
			self.como(gestor, conta.excluir)
		frappe.db.rollback()
		self.assertIn("único Gestor", self.como(gestor, conta.antes_de_excluir)["pendencias"][0])

		pessoa = frappe.db.get_value("Pessoa", {"usuario": operador.usuario})
		self.como(operador, conta.excluir)
		frappe.db.commit()  # nosemgrep
		self.cpf_de_volta(pessoa)

		membro = frappe.db.get_value("Membro da Empresa", operador.membro, ["situacao", "cpf", "email"], as_dict=True)
		self.assertEqual(membro, {"situacao": "Removido", "cpf": None, "email": None})
		self.assertFalse(frappe.db.exists("User Permission", {"user": operador.usuario}))
		self.assertFalse(frappe.db.get_value("User", operador.usuario, "enabled"))
		emitente = frappe.db.get_value("Empresa", gestor.empresa, "emitente")
		certificado = frappe.db.get_value("Emitente", emitente, "certificado")
		self.assertEqual(frappe.db.get_value("Certificado", certificado, "situacao"), "Ativo")
		self.assertEqual(auditoria.verificar_cadeia(), [])
