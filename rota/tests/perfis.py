"""As pessoas da varredura de vazamento (test_vazamento.py), prontas e com o que é de cada uma.

Junta as bases dos outros testes: o caminhoneiro com CNPJ, o autônomo com o vínculo da CNTA, as Empresas com equipe, o parceiro de
certificado e o Admin da CNTA. Tudo fictício, no Simulado. Sem `test_` no nome do arquivo: nada daqui roda sozinho.

`Perfil`: quem chama. `vitima`: de quem são os registros, com os ids em atributos (nota, veiculo, foto...) e o que
não pode aparecer para mais ninguém em `segredos`.
"""

import secrets
from ipaddress import ip_address
from types import SimpleNamespace
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import get_test_client, get_url

from rota.emissor import emissao, eventos, fila, ocr, preparada, test_empresa, test_paa, test_painel
from rota.emissor.test_emissao import endereco, nota_completa
from rota.nucleo import cadastro, chamado, empresa, parceiro, test_parceiro
from rota.nucleo.test_aparelho import PIN
from rota.nucleo.test_entrar import gerar_cpf

ANEXO = b"documento da vitima "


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
		self.cpf_de = {p.usuario: p.cpf for p in self.perfis.values() if getattr(p, "cpf", None)}
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return self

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


def pedir(perfil, caminho, verbo="get", dados=None, **opcoes):
	"""Uma requisição HTTP de verdade como o `perfil`. `caminho` começa em /."""
	# Um IP por requisição: os limites por IP contam os eventos da última hora, inclusive os da rodada anterior.
	ip = str(ip_address(0x0A000000 + secrets.randbelow(1 << 24)))  # 10.0.0.0/8
	cabecalhos = {"X-Forwarded-For": ip, "User-Agent": "Varredura/1.0"}
	if token := getattr(perfil, "token", None):
		cabecalhos["Authorization"] = token
	corpo = {"query_string": dados} if verbo == "get" else {"json": dados or {}}
	return make_request(getattr(perfil.cliente, verbo), (urljoin(get_url(), caminho),), {**corpo, "headers": cabecalhos, **opcoes})
