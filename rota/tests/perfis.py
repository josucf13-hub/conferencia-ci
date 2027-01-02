"""As pessoas da varredura de vazamento (test_vazamento.py), prontas e com o que é de cada uma.

Junta as bases dos outros testes: o caminhoneiro com CNPJ, o autônomo com o vínculo da CNTA, as Empresas com equipe, o parceiro de
certificado e o Admin da CNTA; e, em `CenarioDoFrete`, quem publica, leva, dirige e recebe a carga. Tudo fictício, no
Simulado. Sem `test_` no nome do arquivo: nada daqui roda sozinho.

`Perfil`: quem chama. `vitima`: de quem são os registros, com os ids em atributos (nota, veiculo, foto...) e o que
não pode aparecer para mais ninguém em `segredos`.
"""

import secrets
from ipaddress import ip_address
from types import SimpleNamespace
from urllib.parse import urljoin
from unittest.mock import patch

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import add_days, add_to_date, get_test_client, get_url, getdate, now_datetime

from rota.emissor import emissao, eventos, fila, ocr, preparada, test_empresa, test_paa, test_painel
from rota.emissor.test_contador import ComContador
from rota.emissor.test_emissao import endereco, nota_completa
from rota.frete import atribuicao, avaliacao, ciot, complementar, contratacao, entidade, fiscalizacao, localizacao, moderacao, ocorrencia, pagamento, patrocinio, recebedor, sem_movimento, viagem
from rota.frete.test_carga_dividida import ComDividida
from rota.frete.test_entrega import ComRecebedor
from rota.frete.test_externo import ComExterno
from rota.frete.test_moderacao import ComModeracao
from rota.frete.test_ocorrencia import ComOcorrencia
from rota.frete.test_outro_caminhao import ComOutroCaminhao
from rota.frete.test_pagamento import ADIANTAMENTO, PIX, anexo
from rota.frete.test_patrocinio import ComPatrocinio
from rota.frete.test_periodo import ComPeriodo
from rota.frete.test_produtor_rural import ComProdutor
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_repasse import CIOT_DO_TAC, VALOR_PAI, formas
from rota.frete.test_reputacao import BOA, RUIM
from rota.frete.test_resumo import ComDespesa
from rota.frete.test_varias_paradas import local
from rota.frete.test_varios_papeis import ComPapeis
from rota.frete.test_viagem import jpeg, relogios
from rota.nucleo import adaptadores, cadastro, chamado, empresa, motorista, papel_ativo, parceiro, test_parceiro
from rota.nucleo.test_certificado import gerar_cnpj
from rota.nucleo.test_aparelho import PIN
from rota.nucleo.test_entrar import gerar_cpf
from rota.nucleo.test_parecer import registrar as registrar_parecer

ANEXO = b"documento da vitima "
# Do Frete da Transportadora, diferentes dos valores de todo outro teste: o que não pode aparecer precisa ser só dele.
VALOR, ADIANTADO, VALOR_FILHO = 6543.21, 1234.56, 4611.33
COMPLEMENTO, COMPLEMENTO_DO_TAC = 1357.91, 3210.98  # o que o Frete subiu depois do CT-e autorizado
PONTO = {"latitude": -16.6812, "longitude": -49.2634}
POSICAO = {"latitude": -16.3512, "longitude": -48.9378, "precisao": 30, "simulada": False}
MOTIVO_DA_RECUSA = "Saúde"
AJUSTES = (adaptadores.CONFIG, "Parametros do Frete")  # o que a equipe liga no Desk, e a montagem muda


class Cenario(test_empresa.ComEmpresa, test_paa.TestPAA, test_parceiro.TestApiDeParceiros, test_painel.ComAdmin):
	"""Uma instância por classe de teste: `montar()` no setUpClass, `desmontar()` no tearDownClass."""

	def runTest(self):
		"""Só para poder criar a instância fora do unittest."""

	def montar(self):
		self.cpf_de = {}
		self.tac_vitima = self.empresa_vitima = None
		self.setUp()
		tac_a, tac_b, tac_cpf = self.eu, self.tac_cnpj(), self.tac
		gestor_1, gestor_2 = self.gestor(), self.gestor()
		operador_1 = self.convidado(gestor_1, pode_emitir=1)
		sem_emitir_1 = self.convidado(gestor_1)
		operador_2 = self.convidado(gestor_2, pode_emitir=1)
		saiu_1 = self.convidado(gestor_1, pode_emitir=1)
		conta_nova = self.logado()  # entrou com o código e ainda não se cadastrou: nenhum papel
		self.nota_de_quem_saiu = self.nota_da_empresa(saiu_1, gestor_1)
		self.como(gestor_1, empresa.remover, saiu_1.membro)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login de teste do próximo perfil faz rollback
		self.entrar_de_novo(saiu_1)  # a remoção encerrou as sessões dela (#99): a varredura é com quem voltou, já sem a Empresa
		self.papel_sem_chave = self.sem_user_permission()
		self.convidado_1 = self.logado()
		self.como(gestor_1, empresa.convidar, self.convidado_1.cpf, self.convidado_1.email, "Operador", 0)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o HTTP lê de outra conexão

		self.tac_vitima = self.vitima(tac_b)
		self.empresa_vitima = self.vitima(gestor_1)
		self.empresa_vitima.membro, self.empresa_vitima.motorista = sem_emitir_1.membro, gestor_1.motorista
		self.empresa_vitima.aparelho_da_equipe = self._aparelho(sem_emitir_1)
		self.empresa_vitima.convite = frappe.db.get_value("Membro da Empresa", {"cpf": self.convidado_1.cpf})
		self.preparar_para(self.tac_cnpj(), gestor_1)

		cliente_admin, _r = self.entrar_admin()
		contador = self.novo_usuario("Contador")
		cliente_contador, _r = self.entrar_admin(contador)
		self.assertEqual(frappe.db.get_value("Membro da Empresa", saiu_1.membro, "situacao"), "Removido")
		# Dirige a Nota da vítima: as viagens são dele, e todo o resto da Empresa segue fechado.
		dirige = self.logado()
		self.como(gestor_1, empresa.salvar_motorista, motorista=gestor_1.motorista, cpf=dirige.cpf, email=dirige.email)
		self.como(gestor_1, empresa.convidar_motorista, gestor_1.motorista)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.como(dirige, empresa.aceitar, gestor_1.motorista, self.codigo_do_convite(dirige.email), dirige.navegador.publica())
		frappe.db.set_value("Nota", self.empresa_vitima.nota, "condutor_cpf", dirige.cpf)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o próximo login é por HTTP, em outra conexão
		self.nao_dirige = self.logado()  # outro motorista da mesma Empresa
		minha = self.como(gestor_1, empresa.salvar_motorista, nome="OUTRO MOTORISTA", cpf=self.nao_dirige.cpf, email=self.nao_dirige.email)
		outro = next(m["name"] for m in minha["motoristas"] if m["cpf"] == self.nao_dirige.cpf)
		self.como(gestor_1, empresa.convidar_motorista, outro)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.como(self.nao_dirige, empresa.aceitar, outro, self.codigo_do_convite(self.nao_dirige.email), self.nao_dirige.navegador.publica())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		# O caminhoneiro vítima também dirige pela frota da Empresa vítima, com a mesma conta: nem ele entra na Nota dela, nem ela na dele.
		minha = self.como(gestor_1, empresa.salvar_motorista, nome="DOS DOIS LADOS", cpf=tac_b.cpf, email=tac_b.email)
		dos_dois = next(m["name"] for m in minha["motoristas"] if m["cpf"] == tac_b.cpf)
		self.como(gestor_1, empresa.convidar_motorista, dos_dois)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertNotIn("erro", self.como(tac_b, empresa.aceitar, dos_dois, self.codigo_do_convite(tac_b.email), tac_b.navegador.publica(), PIN))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.perfis = {
			"sem login": SimpleNamespace(cliente=get_test_client(), usuario="Guest"),
			"Caminhoneiro com CNPJ A": tac_a,
			"Caminhoneiro com CNPJ B": tac_b,
			"Autônomo": tac_cpf,
			"Gestor 1": gestor_1,
			"Operador 1": operador_1,
			"Operador 1 sem emitir": sem_emitir_1,
			"Gestor 2": gestor_2,
			"Operador 2": operador_2,
			"Saiu da Empresa 1": saiu_1,
			"Conta nova": conta_nova,
			"Dirige a viagem da Empresa 1": dirige,
			"Outro motorista da Empresa 1": self.nao_dirige,
			"Caminhoneiro sem User Permission": self.papel_sem_chave["Caminhoneiro"],
			"Equipe sem User Permission": self.papel_sem_chave["Equipe da Empresa"],
			"Parceiro": SimpleNamespace(
				cliente=self.parceiro.cliente, usuario=self.parceiro.usuario, token=self.parceiro.token
			),
			"Admin da CNTA": SimpleNamespace(cliente=cliente_admin, usuario=self.admin),
			"Contador": SimpleNamespace(cliente=cliente_contador, usuario=contador),
		}
		self.vitimas = {"tac": self.tac_vitima, "empresa": self.empresa_vitima}
		self.cpf_de = {p.usuario: p.cpf for p in self.perfis.values() if getattr(p, "cpf", None)}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return self

	def entrar_de_novo(self, ator):
		self.cliente = ator.cliente = get_test_client()
		self.chamar("pedir_codigo", cpf=ator.cpf)
		resposta = self.chamar("entrar", cpf=ator.cpf, codigo=self.codigo_recebido(ator.email))
		self.assertEqual(resposta.status_code, 200, resposta.text)

	def desmontar(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()  # leitura nova: o HTTP gravou de outra conexão
		for usuario, cpf in self.cpf_de.items():  # quem excluiu a conta na varredura perdeu o CPF, e a limpeza é por ele
			frappe.db.set_value("Pessoa", {"usuario": usuario}, "cpf", cpf)
		# A montagem que quebrou no meio também se desfaz: senão a CNTA fictícia fica ligada no site.
		notas = [nota for v in (self.tac_vitima, self.empresa_vitima) if v for nota in (v.nota, v.rascunho)]
		for arquivo in frappe.get_all("File", {"attached_to_doctype": "Nota", "attached_to_name": ["in", notas]}, pluck="name"):
			frappe.delete_doc("File", arquivo, force=True)
		usuarios = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="usuario")
		frappe.db.delete("Foto da DANFE", {"owner": ["in", usuarios]})
		frappe.db.delete("Chamado", {"pessoa": ["in", frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown começa com rollback
		self.tearDown()
		self.doCleanups()

	# --- quem não devia existir, mas o Frappe deixa criar ---

	def sem_user_permission(self):
		"""O papel sem a User Permission: um erro de suporte no Desk ou uma falha no meio do cadastro."""
		achados = {}
		for papel in ("Caminhoneiro", "Equipe da Empresa"):
			ator = self.logado()
			usuario = empresa.usuario_da_equipe(ator.usuario)
			usuario.add_roles(papel)
			achados[papel] = ator
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return achados

	# --- a vítima ---

	def vitima(self, ator):
		"""O `ator` com um registro de cada tipo que algum método aceita pelo nome."""
		marca = frappe.generate_hash(length=8).upper()
		da_empresa = bool(getattr(ator, "empresa", None))
		if not da_empresa:
			self.como(ator, cadastro.salvar_caminhoneiro, nome=f"NOME {marca}", pix=f"pix-{marca}@exemplo.com")
			ator.veiculo = self.como(ator, cadastro.meu_cadastro)["veiculos"][0]["name"]
			self.como(ator, cadastro.salvar_veiculo, nome=ator.veiculo, placa=test_empresa.placa())
		dados = self.dados_da_nota(marca)
		if da_empresa:
			dados.update(veiculo=ator.veiculo, motorista=ator.motorista)
		v = SimpleNamespace(ator=ator, marca=marca, da_empresa=da_empresa, veiculo=ator.veiculo)
		v.nota = self.nova_nota(ator, **dados)
		self.emitir(v.nota, ator)
		self.como(ator, emissao.processar, v.nota)
		self.como(ator, eventos.anotar_evento, frappe.get_doc("Nota", v.nota), self.documento(frappe.get_doc("Nota", v.nota), "CT-e"),
			"Carta de correção", {"grupo": "compl", "campo": "xObs", "valor": f"obs {marca}"})  # fmt: skip
		doc = frappe.get_doc("Nota", v.nota)
		v.evento = doc.eventos[0].name
		v.chave = self.documento(doc, "CT-e").chave
		v.nfe = doc.nfes[0].chave
		v.linha_nfe, v.linha_participante = doc.nfes[0].name, doc.participantes[0].name
		# O rascunho é de um trecho só: Expedidor e Recebedor (#57) também são dados de terceiro.
		pontas = [
			{"papel": "Expedidor", "documento": "11222333000181", "ie": "102233446", "nome": f"EXPEDIDOR {marca}", **endereco("5201108", "Anápolis", "GO", "75000000")},
			{"papel": "Recebedor", "documento": "77888999000181", "nome": f"RECEBEDOR {marca}", **endereco("3106200", "Belo Horizonte", "MG", "30110000")},
		]  # fmt: skip
		v.rascunho = self.nova_nota(ator, **self.dados_da_nota(
			marca, participantes=[*dados["participantes"], *pontas], subcontratacao=1, trecho=1,
			**{k: dados[k] for k in ("veiculo", "motorista") if k in dados}))  # fmt: skip
		self.assertEqual(frappe.db.count("Participante da Nota", {"parent": v.rascunho, "nome": ["in", [x["nome"] for x in pontas]]}), 2)
		v.emitente = doc.emitente
		self.como(ator, chamado.abrir, f"chamado {marca}", nota=v.nota)
		# O chamado novo não tem número; o antigo, que tem, ainda abre só para quem o abriu.
		v.ticket = frappe.get_doc({"doctype": "Chamado Simulado", "assunto": f"chamado {marca}"}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Chamado", "pessoa": frappe.db.get_value("Pessoa", {"usuario": ator.usuario}), "ticket": v.ticket, "assunto": f"chamado {marca}"}).insert(ignore_permissions=True)
		v.foto = self.como(ator, ocr.pedir_envio, "image/jpeg")["foto"]
		self.como(ator, ocr.ler, v.foto)
		with patch.object(fila, "GUARDA", 3 * 3600):  # a varredura inteira demora mais que os 10 minutos do app
			v.pedido = self.como(ator, fila.pedir, "rota.emissor.fila.pedir")["pedido"]
		v.arquivo = frappe.get_doc({
			"doctype": "File", "file_name": f"anexo-{marca}.txt", "content": ANEXO + marca.encode(), "is_private": 1,
			"attached_to_doctype": "Nota", "attached_to_name": v.nota,
		}).insert(ignore_permissions=True)  # fmt: skip
		frappe.db.set_value("File", v.arquivo.name, "owner", ator.usuario)
		frappe.get_doc({
			"doctype": "MDF-e da Transportadora", "parent": v.nota, "parenttype": "Nota", "parentfield": "mdfes_da_transportadora", "idx": 1,
			"pdf": v.arquivo.file_url,
		}).db_insert()  # fmt: skip
		# Informados na tela Certificado e em Eu; levam a marca, que não pode aparecer para mais ninguém.
		frappe.db.set_value("Certificado", {"emitente": v.emitente}, "arquivo", f"certificado {marca}.pfx")
		if not da_empresa:
			frappe.db.set_value("Caminhoneiro", doc.caminhoneiro, "aviso_email", f"aviso-{marca}@exemplo.com")
		# O A1 que o parceiro enviou e a pessoa ainda não confirmou: um certificado sem Emitente.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		enviado = self.parceiro_envia(cpf=ator.cpf)
		self.assertEqual(enviado.status_code, 200, enviado.text)
		v.pendente = frappe.db.get_value("Certificado", {"cpf_titular": ator.cpf, "situacao": parceiro.AGUARDANDO})
		frappe.db.set_value("Certificado", v.pendente, "titular", f"TITULAR {marca}")
		v.cpf_livre = gerar_cpf()
		v.aparelho = self._aparelho(ator)
		v.caminhoneiro = doc.caminhoneiro
		v.empresa = doc.empresa
		v.pessoa = frappe.db.get_value("Pessoa", {"cpf": ator.cpf})
		v.cpf, v.cnpj = ator.cpf, frappe.db.get_value("Emitente", v.emitente, "cnpj")
		v.placa = frappe.db.get_value("Veiculo", v.veiculo, "placa")
		# O celular do cadastro é o mesmo em todos os perfis; o da vítima é só dela.
		v.celular = "62" + str(900000000 + secrets.randbelow(10**8))
		frappe.db.set_value("Motorista" if da_empresa else "Caminhoneiro", ator.motorista if da_empresa else v.caminhoneiro, "celular", v.celular)
		v.segredos = {
			marca, v.cpf, v.cnpj, v.placa, v.celular, ator.email, v.chave, v.nfe, v.caminhoneiro or v.empresa,
			v.nota, v.rascunho, v.veiculo, v.evento, v.foto, v.aparelho, v.pessoa, v.arquivo.name, ator.usuario,
		}  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return v

	def dados_da_nota(self, marca, **mudancas):
		return nota_completa(**{
			"nfes": [{"chave": self.chave_de_nfe()}],
			"produto": f"PRODUTO {marca}",
			"participantes": [
				{"papel": "Remetente", "documento": "33444555000181", "ie": "102233446", "nome": f"REMETENTE {marca}", **endereco()},
				{"papel": "Destinatário", "documento": "44555666000181", "ie": "0012345670053", "nome": f"DESTINATARIO {marca}",
				 **endereco("3170206", "Uberlândia", "MG", "38400000")},
			],
			**mudancas,
		})  # fmt: skip

	def chave_de_nfe(self):
		from rota.emissor import dfe

		# O CNPJ de dentro da chave tem os dígitos certos: a leitura da foto no celular recusa a chave que não tem.
		corpo = "5226123344455500018155001" + f"{int(frappe.generate_hash(length=8), 16) % 10**9:09d}1{int(frappe.generate_hash(length=8), 16) % 10**8:08d}"
		return corpo + dfe.digito(corpo)

	def preparar_para(self, tac, gestor):
		"""Uma Nota preparada da Empresa 1 enviada a um TAC de fora dos perfis, com o link ainda por abrir."""
		dados = self.dados_da_nota(self.empresa_vitima.marca, tac_documento=self.emitente(tac).cnpj, tac_email=tac.email, ciot_placa="ABC1D23")
		nome = self.como(gestor, emissao.salvar, **dados)["name"]
		self.como(gestor, preparada.enviar, nome)
		texto = frappe.db.get_value("E-mail Simulado", {"destino": tac.email}, "texto", order_by="creation desc")
		self.empresa_vitima.preparada, self.empresa_vitima.codigo = nome, texto.split("preparada?c=")[1].split()[0].strip(".")
		self.empresa_vitima.segredos.add(nome)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def _aparelho(self, ator):
		return frappe.db.get_value("Aparelho", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": ator.cpf}), "situacao": "Ativo"})


class CenarioDoFrete(ComDividida, ComPeriodo, ComRecebedor, ComPatrocinio, ComOcorrencia, ComProdutor, ComPapeis, ComContador):
	"""O Frete, por cima do `Cenario`: monta depois dele e desmonta antes. As pessoas agem pelas ações do app.

	Um Frete tem vários donos, e cada um vê uma parte. Por isso os registros ficam todos em `self.i`, e cada item de
	`self.vitimas` é um recorte deles, com os segredos que só os donos daquele recorte (DONOS, em test_vazamento.py) veem.
	"""

	# As bases destas não cabem na ordem das de cima; só as funções interessam.
	do_externo, externo = ComExterno.do_externo, ComExterno.externo
	lancar, bloquear, outra_placa = ComDespesa.lancar, ComModeracao.bloquear, ComOutroCaminhao.outra_placa

	def runTest(self):
		"""Só para poder criar a instância fora do unittest."""

	def montar(self):
		self.cpf_de, self.perfis, self.vitimas = {}, {}, {}
		self.i, self.segredos, self.marca_de = SimpleNamespace(), {}, {}
		self.guardar_os_ajustes()
		self.setUp()
		frappe.db.set_value("Assinatura", {"cnpj": self.cnpj()}, "teste_ate", add_days(getdate(), 30))  # a base vence o teste do TAC
		self.outro, self.rural = self.outro_tac(), self.produtor()
		self.convidado_ = self.logado()
		self.frete_da_transportadora()
		self.frete_concluido()
		self.completados()  # antes das Cargas abertas: a tabela mais cara do piso pausaria todas
		self.da_segunda_empresa()
		self.repassado()
		self.so_do_tac()
		self.so_da_equipe()
		self.convites_e_entidade()
		self.perfis = {
			"Embarcador": self.empresa,
			"Segunda Empresa": self.segunda,
			"Patrocinador": self.outra,
			"Transportadora": self.dona,
			"Operador da Transportadora": self.operador,
			"TAC do Frete": self.eu,
			"Outro TAC": self.outro,
			"Motorista": self.dirige,
			"Motorista que recusou": self.recusou,
			"Motorista que saiu": self.saiu,
			"Recebedor": self.recebe_,
			"Recebedor que saiu": self.recebia,
			"Produtor rural": self.rural,
			"Admin da Entidade": self.admin,
			"Contador convidado": self.contador,
			"Convidado": self.convidado_,
		}
		self.cpf_de = {p.usuario: p.cpf for p in self.perfis.values()}
		for alvo, segredos in self.segredos.items():
			self.vitimas[alvo] = SimpleNamespace(**vars(self.i), segredos={str(s) for s in segredos if s}, marca=self.marca_de.get(alvo))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o HTTP lê de outra conexão
		return self

	def desmontar(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()  # leitura nova: o HTTP gravou de outra conexão
		for usuario, cpf in self.cpf_de.items():  # quem excluiu a conta perdeu o CPF, e a limpeza é por ele
			frappe.db.set_value("Pessoa", {"usuario": usuario}, "cpf", cpf)
		for arquivo in frappe.get_all("File", {"attached_to_doctype": ["in", ("Despesa da Viagem", "Parecer")]}, pluck="name"):
			frappe.delete_doc("File", arquivo, force=True)
		# O que as funções emprestadas criam: as bases delas é que limpariam.
		for doctype in (
			"Despesa da Viagem", moderacao.RECURSO, moderacao.BLOQUEIO, moderacao.DENUNCIA, "Avaliacao do Frete", "Contestacao da Reputacao",
			sem_movimento.DOCTYPE, "Parecer",
		):  # fmt: skip
			frappe.db.delete(doctype)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown começa com rollback
		try:
			self.tearDown()
			self.doCleanups()
		finally:
			self.devolver_os_ajustes()

	def guardar_os_ajustes(self):
		self.ajustes = {doctype: frappe.db.get_singles_dict(doctype) for doctype in AJUSTES}
		self.respostas = frappe.get_all("Resposta do Simulador", {"parent": adaptadores.CONFIG}, ["*"])

	def devolver_os_ajustes(self):
		"""Como estavam antes da montagem. As bases põem o valor de um site novo, que pode não ser o de antes."""
		frappe.db.rollback()
		for doctype, antes in self.ajustes.items():
			frappe.db.delete("Singles", {"doctype": doctype})
			if antes:
				frappe.db.set_single_value(doctype, antes, update_modified=False)
			frappe.clear_document_cache(doctype, doctype)
		frappe.db.delete("Resposta do Simulador", {"parent": adaptadores.CONFIG})
		for linha in self.respostas:
			frappe.get_doc({"doctype": "Resposta do Simulador", **linha}).db_insert()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def marcar_como(self, alvo):
		"""Uma marca nos textos que a pessoa escreve: não pode aparecer para quem não é dono do `alvo`."""
		self.marca_de[alvo] = frappe.generate_hash(length=8).upper()
		return self.marca_de[alvo]

	def ids(self, prefixo, frete):
		"""{frete, viagem, carga} no nome certo de `self.i`. Volta os três."""
		viagem_, carga_ = frappe.db.get_value("Viagem", {"frete": frete}), frappe.db.get_value("Frete", frete, "carga")
		vars(self.i).update({f"{prefixo}frete": frete, f"{prefixo}viagem": viagem_, f"{prefixo}carga": carga_})
		return [frete, viagem_, carga_]

	# --- o que é de quem ---

	def frete_da_transportadora(self):
		"""Embarcador e Transportadora, na estrada, com o Motorista empregado dela. Antes dele, um recusou por saúde, e outro
		aceitou, foi trocado e saiu da frota."""
		i, m = self.i, self.marcar_como("frete")
		self.operador = self.convidado(self.dona, pode_emitir=1)
		# Só do empregado o app pergunta e guarda o motivo.
		self.recusou, self.saiu, self.dirige = self.motorista(self.dona, empregado=1), self.motorista(self.dona), self.motorista(self.dona, empregado=1)
		self.valor_da_antt()
		self.capacidade(30000, self.dona)
		self.como(self.dona, pagamento.salvar_conta, **{**PIX, "pix": f"pix-{m.lower()}@exemplo.com"})
		paradas = self.paradas(endereco=f"RUA {m}, 10", **PONTO)
		carga_ = self.imediato(valor=VALOR, adiantamento=ADIANTADO, produto=f"PRODUTO {self.marcar_como('mercadoria')}", paradas=paradas)
		v = self.fechado(self.dona, carga_, valor=VALOR, veiculo=self.dona.veiculo)
		nomes = self.ids("", v["frete"])
		self.atribuir(v, self.recusou, self.dona)
		self.como(self.recusou, atribuicao.responder, v["name"], 0, MOTIVO_DA_RECUSA)
		self.assumir(v, self.saiu, self.dona)
		v = self.assumir(v, self.dirige, self.dona)
		self.como(self.dona, motorista.remover, self.saiu.motorista)
		self.como(self.dirige, localizacao.escolher, True, localizacao.TEXTO_DO_EMPREGADO)
		i.motorista, i.parada, i.parada_da_entrega = self.dirige.motorista, v["paradas"][0]["parada"], v["paradas"][1]["parada"]

		v = self.enviar(v, ator=self.dirige)
		self.chegou_ha(v, 9)  # a espera passa das 5 horas e vira Estadia
		v = self.enviar(v, tipo="Saída", ator=self.dirige)
		i.estadia = frappe.db.get_value("Estadia", {"frete": i.frete})
		i.registro = frappe.db.get_value("Registro da Parada", {"viagem": i.viagem, "tipo": "Chegada"})
		self.assertTrue(i.estadia and i.registro)
		self.mandar_nfe(v)
		self.autorizar(v, self.dona)
		i.nota = self.nota(v).name
		v = self.seguir(self.ver(i.frete, self.dirige), self.dirige)
		self.mandar(v, self.ponto(POSICAO), ator=self.dirige)
		self.como(self.dirige, fiscalizacao.abriu, i.viagem, "abertura-1", relogios())
		i.ocorrencia = self.ocorrer(v, "Avaria", self.dirige, descricao=f"OCORRENCIA {m}")["ocorrencias"][0]["name"]
		self.como(self.empresa, ocorrencia.propor, i.ocorrencia, 432.1)

		self.como(self.dona, pagamento.marcar, i.frete, ADIANTAMENTO, 0)  # venceu quando o caminhão saiu carregado
		self.como(self.empresa, pagamento.comprovar, i.frete, ADIANTAMENTO, anexo())
		i.contestacao = self.contestacao(v, ADIANTAMENTO).name
		self.segredos["mercadoria"] = {self.marca_de["mercadoria"]}  # o Recebedor confere o que chega
		self.segredos["frete"] = {m, *nomes, i.registro, i.ocorrencia, *(PONTO[c] for c in PONTO), POSICAO["latitude"], POSICAO["longitude"]}
		self.segredos["valores"] = {VALOR, "6.543,21", ADIANTADO, "1.234,56", f"pix-{m.lower()}@exemplo.com", i.contestacao, i.estadia}
		# Quem dirige sem login e a Nota por dentro são só da Transportadora.
		self.segredos["frota"] = {i.nota, self.dona.motorista, self.dona.cpf_motorista}

		self.recebe_, self.recebia = self.recebe(v), self.logado()
		convite = frappe.db.get_value("Convite do Recebedor", {"viagem": i.viagem})
		frappe.db.set_value("Convite do Recebedor", convite, "enviado_em", add_to_date(now_datetime(), hours=-1))  # entre dois links há uma espera
		self.como(self.empresa, recebedor.reenviar, i.viagem, i.parada_da_entrega)
		self.abrir_link(self.recebia, nome="JOSE DA DOCA")
		de = lambda ator: frappe.db.get_value("Recebedor", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": ator.cpf})})  # noqa: E731
		i.colega, i.recebedor = de(self.recebia), de(self.recebe_)
		self.como(self.recebe_, recebedor.aprovar, i.colega)
		self.como(self.recebe_, recebedor.remover, i.colega)
		i.link, i.entrega = self.links()[-1], self.como(self.recebe_, recebedor.minhas)["entregas"][0]["entrega"]
		self.segredos["entrega"] = {i.entrega, i.recebedor, self.recebe_.cpf, i.link}

		# Outro Frete dos mesmos, que ainda espera a resposta do Motorista.
		outro = self.fechado(self.dona, self.imediato(paradas=self.noutra_semana(1)), veiculo=self.dona.veiculo)
		self.atribuir(outro, self.dirige, self.dona)
		self.segredos["frete"] |= {*self.ids("por_aceitar_", outro["frete"])}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def frete_concluido(self):
		"""Embarcador e TAC: entregue, pago e avaliado pelos dois, com o contador do TAC convidado."""
		i, m = self.i, self.marcar_como("concluido")
		v = self.ate_o_fim(self.contratado(produto=f"PRODUTO {m}"))
		self.marcar(v)
		self.como(self.eu, avaliacao.avaliar, v["frete"], BOA)
		self.como(self.empresa, avaliacao.avaliar, v["frete"], RUIM)
		i.avaliacao = self.como(self.eu, avaliacao.minha)["recebidas"][0]
		nomes = self.ids("feito_", v["frete"])
		i.cte = next(d.chave for d in self.nota(v).documentos if d.tipo == "CT-e")
		self.contador, i.emitente = self.contador_de(self.eu), self.emitente().name
		chave = self.por_chave(self.contador, i.emitente)
		i.acesso, i.chave, i.valor_da_chave = self.acesso(self.contador, i.emitente)["name"], chave.name, chave.chave
		self.segredos["concluido"] = {m, *nomes, i.cte, i.avaliacao["name"]}
		self.segredos["contador"] = {i.acesso, i.chave, i.valor_da_chave}
		self.segredos["quem_convidou"] = {i.emitente}
		# A despesa é só do TAC, mesmo neste Frete.
		m = self.marcar_como("proprio")
		self.lancar(v, valor=812.43, descricao=f"DESPESA {m}", imagem=jpeg())
		i.despesa = frappe.db.get_value("Despesa da Viagem", {"viagem": i.feito_viagem})
		self.segredos["proprio"] = {m, i.despesa, 812.43}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def completados(self):
		"""Os dois lados de um repasse (#114) com o valor completado depois do CT-e, cada um com a sua Nota complementar (#106).

		O caminhão do TAC quebra, ele segue com outro, o piso sobe e a Transportadora completa o `completado_filho_`. O TAC para
		ali, o `completado_pai_` volta para ela, que põe o Motorista, e o Embarcador completa o dele."""
		i, do_filho = self.i, 4822.17
		novo, novo_do_tac = round(VALOR_PAI + COMPLEMENTO, 2), round(do_filho + COMPLEMENTO_DO_TAC, 2)
		pai = self.do_pai(paradas=self.noutra_semana(5))
		filho = self.aceitar(self.repassar(pai, valor=do_filho)["name"], valor=do_filho)["name"]
		self.registrar(filho, CIOT_DO_TAC, ator=self.dona)
		self.pedagio(filho, ator=self.dona)
		self.carregar(self.ver(filho))
		dela = self.emitir_a_dela(pai)
		self.emitir_a_dele(self.ver(filho))
		self.sair(dela.name, self.dona)  # o MDF-e, que esperava o CT-e do TAC
		parou = self.ocorrer(self.seguir(self.ver(filho)))["ocorrencias"][0]["name"]
		self.outra_placa(placa="TST8H88")  # a de costume é a do segundo caminhão, que vem depois
		self.como(self.eu, ciot.trocar_caminhao, filho, self.eu.veiculo)
		self.tabela_ficticia(aumento=4)  # CCD de 5 para 9: 780 x 9 + 500 = R$ 7.520,00, acima dos dois valores
		self.como(self.dona, ciot.completar, filho, novo_do_tac)
		i.nota_do_complemento_do_tac, i.cte_do_complemento_do_tac = self.emitir_o_complemento(filho, self.eu, COMPLEMENTO_DO_TAC)

		self.concluir(parou, self.dona)
		self.assumir(self.ver(pai, self.dona), self.dirige, self.dona)
		self.como(self.empresa, ciot.completar, pai, novo)
		i.nota_do_complemento, i.cte_do_complemento = self.emitir_o_complemento(pai, self.dona, COMPLEMENTO)
		self.tabela_ficticia()  # a de antes, para os próximos Fretes

		self.segredos["frete"] |= {*self.ids("completado_pai_", pai)}
		self.segredos["valores"] |= {*formas(COMPLEMENTO), *formas(novo), i.cte_do_complemento}
		self.segredos["frota"] |= {i.nota_do_complemento}  # quem contratou vê o documento; a Nota por dentro é de quem emite
		self.segredos["repasse"] = {*self.ids("completado_filho_", filho), *formas(novo_do_tac)}
		self.segredos["complemento"] = {*formas(COMPLEMENTO_DO_TAC), i.cte_do_complemento_do_tac}  # o contador do TAC também lê
		self.segredos["proprio"] |= {i.nota_do_complemento_do_tac}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def emitir_o_complemento(self, frete, ator, valor):
		"""(Nota, chave do CT-e) do complemento que o app deixou pronto; quem emite só toca em Emitir."""
		(referencia,) = complementar.referencias_do_frete(frappe._dict(name=frete))
		nota = self.sair(frappe.db.get_value("Nota", {"referencia": referencia}), ator)
		self.assertEqual((nota.situacao, nota.valor_frete), ("Autorizada", valor), nota.motivo_situacao)
		return nota.name, next(d.chave for d in nota.documentos if d.tipo == "CT-e")

	def da_segunda_empresa(self):
		"""O caminhão dividido (#117): `um_` é do Embarcador e `dois_`, da Segunda Empresa. E o que ela combina com o TAC."""
		i = self.i
		um = self.primeira(paradas=[local("Coleta", "Goiânia", 8, 9), local("Entrega", "São Paulo", 11, 13)])
		dois = self.juntar(um, paradas=[local("Coleta", "Anápolis", 8, 10), local("Entrega", "Campinas", 10, 12)])
		self.segredos["concluido"] |= {*self.ids("um_", um)}
		nomes = self.ids("dois_", dois)
		i.no_mural = self.publicar(self.segunda, paradas=self.noutra_semana(4))["name"]
		self.como(self.eu, contratacao.candidatar, i.no_mural, valor=PISO)
		i.candidatura = frappe.db.get_value("Candidatura", {"carga": i.no_mural})
		i.por_convite = self.publicar(self.segunda, modalidade="Convite", paradas=self.noutra_semana(4))["name"]
		i.convite_de_frete = self.como(self.segunda, contratacao.convidar, i.por_convite, self.eu.cpf)["name"]
		i.contrato = self.propor(self.segunda)["name"]
		self.segredos["acordo"] = {*nomes, i.candidatura, i.por_convite, i.convite_de_frete, i.contrato}
		self.como(self.eu, moderacao.denunciar, i.no_mural, "Outro", f"RELATO {self.marca_de['proprio']}")  # a Empresa não sabe quem denunciou

	def repassado(self):
		"""O Frete da Transportadora que o TAC leva (#114): o Embarcador só vê o `pai_`, e o TAC, só o `filho_`."""
		pai = self.do_pai(paradas=self.noutra_semana(2))
		filho = self.aceitar(self.repassar(pai)["name"], valor=VALOR_FILHO)["name"]
		self.segredos["pai"] = {*self.ids("pai_", pai)}  # o TAC não sabe de que Frete o dele veio
		self.segredos["repasse"] |= {*self.ids("filho_", filho), VALOR_FILHO, "4.611,33"}

	def so_do_tac(self):
		i = self.i
		frete = self.externo(paradas=self.noutra_semana(3), valor=5123.45, produto=f"PRODUTO {self.marca_de['proprio']}")["frete"]["name"]
		self.segredos["proprio"] |= {*self.ids("externo_", frete), 5123.45}
		self.como(self.eu, viagem.sair, i.externo_viagem)
		i.ocorrencia_do_externo = self.ocorrer(self.ver(frete), "Atraso")["ocorrencias"][0]["name"]
		self.segredos["proprio"] |= {i.ocorrencia_do_externo}
		i.cnpj, i.cpf, i.veiculo_do_tac = self.cnpj(), self.eu.cpf, self.eu.veiculo

	def so_da_equipe(self):
		"""O parecer e a fila das Ocorrências paradas há 90 dias. A do externo, a equipe encerra, e o TAC pode reabrir."""
		i, m, fila = self.i, self.marcar_como("equipe"), sem_movimento.DOCTYPE
		frappe.set_user("Administrator")
		paradas = [i.ocorrencia, i.ocorrencia_do_externo]
		frappe.db.set_value("Ocorrencia", {"name": ["in", paradas]}, "modified", add_days(now_datetime(), -91), update_modified=False)
		sem_movimento.procurar()
		casos = [frappe.get_last_doc(fila, {"ocorrencia": x}) for x in paradas]
		frappe.db.set_value(fila, casos[1].name, "decidir_ate", add_days(now_datetime(), -1))
		frappe.get_doc(fila, casos[1].name).update({"situacao": sem_movimento.SEM_SOLUCAO, "resposta": "Ninguém respondeu."}).save()
		parecer = registrar_parecer("Termo da rede", quem_deu=f"PARECER {m}")
		self.segredos["equipe"] = {m, *(c.name for c in casos), parecer.name, parecer.arquivo}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def convites_e_entidade(self):
		"""Os convites que uma pessoa sem papel nenhum ainda não respondeu, o patrocínio, a suspensão e o bloqueio."""
		i, quem = self.i, self.convidado_
		i.raiz, i.membro = self.raiz, self.membro(self.eu)
		i.abaixo = f"Entidade de teste {frappe.generate_hash(length=6)}"
		self.redes.append(i.abaixo)
		cnpj = gerar_cnpj()
		self.como(self.admin, entidade.criar_abaixo, self.raiz, i.abaixo, cnpj, quem.cpf, quem.email)
		i.convite_da_entidade = self.como(quem, entidade.minhas)["convites"][0]["name"]
		self.segredos["entidade"] = {cnpj, i.convite_da_entidade}
		self.ok(self.eu, "rota.nucleo.contador.convidar", {"cpf": quem.cpf, "email": quem.email})
		i.convite_de_contador = self.ok(quem, "rota.nucleo.contador.meus")["convites"][0]["name"]
		self.segundo_caminhao()  # só quem tem dois chama Motorista; daqui para a frente a Viagem dele nasceria "A atribuir"
		i.motorista_do_tac, i.codigo_do_motorista = self.convite(self.eu, quem)
		self.segredos["convite"] = {quem.cpf, i.convite_de_contador, i.motorista_do_tac, i.codigo_do_motorista}

		self.como(self.outra, patrocinio.convidar, cnpj=self.cnpj())
		i.patrocinio = self.meu()["convites"][0]["name"]
		m = self.marcar_como("suspensao")
		i.suspensao = self.suspender(descricao=f"SUSPENSAO {m}")
		self.segredos["suspensao"] = {m, i.suspensao}
		m = self.marcar_como("patrocinio")
		i.bloqueio = self.bloquear(frappe.db.get_value("Empresa", self.outra.empresa, "cnpj"), descricao=f"BLOQUEIO {m}").name
		self.segredos["patrocinio"] = {m, i.patrocinio, i.bloqueio}


def pedir(perfil, caminho, verbo="get", dados=None, **opcoes):
	"""Uma requisição HTTP de verdade como o `perfil`. `caminho` começa em /.

	A sessão que caiu no meio (Empresa que removeu a pessoa, aparelho novo, celular perdido) quebra aqui: o Frappe seguiria
	como visitante, e a recusa do visitante passaria por proteção."""
	# Um IP por requisição: os limites por IP contam os eventos da última hora, inclusive os da rodada anterior.
	ip = str(ip_address(0x0A000000 + secrets.randbelow(1 << 24)))  # 10.0.0.0/8
	cabecalhos = {"X-Forwarded-For": ip, "User-Agent": "Varredura/1.0"}
	if token := getattr(perfil, "token", None):
		cabecalhos["Authorization"] = token
	if papel := getattr(perfil, "papel", None):  # quem tem vários papéis diz em qual a tela está (#122)
		cabecalhos[papel_ativo.CABECALHO] = papel
	corpo = {"query_string": dados} if verbo == "get" else {"json": dados or {}}
	cookies = dict(perfil.cliente._cookies)
	resposta = make_request(getattr(perfil.cliente, verbo), (urljoin(get_url(), caminho),), {**corpo, "headers": cabecalhos, **opcoes})
	perfil.cliente._cookies = cookies  # o 401 do webhook apaga o cookie, e o resto passaria sem sessão nenhuma
	if b"session_expired" in resposta.get_data():
		raise AssertionError(f"{caminho}: a sessão de {perfil.usuario} caiu, e o caso não prova nada")
	return resposta
