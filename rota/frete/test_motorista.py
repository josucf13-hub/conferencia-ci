"""Motorista com login e atribuição da Viagem (#112).

Rodar: bench --site rota.localhost run-tests --app rota --module rota.frete.test_motorista
"""

import json
import re
from unittest.mock import patch
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import add_to_date, get_datetime, get_test_client, get_url, getdate, now_datetime
from lxml import etree

from rota.emissor import emissao, viagens
from rota.emissor.test_emissao import nota_completa
from rota.frete import atribuicao, cadastro, ciot, contratacao, empregado, localizacao, nota as notas, pagamento, papel, viagem
from rota.frete.test_agenda import ComAgenda
from rota.frete.test_ciot import CIOT
from rota.frete.test_contratar import CNH
from rota.frete.test_entrar_no_frete import DO_FRETE
from rota.frete.test_localizacao import UBERLANDIA, ComTrajeto
from rota.frete.test_publicar_carga import PISO
from rota.frete.test_viagem import ENTREGA, ComViagem, onde_aparece
from rota.nucleo import aparelho, avisos, cadastro as cadastro_do_nucleo, conta, empresa, motorista
from rota.nucleo.doctype.emitente.emitente import do_cpf
from rota.nucleo.test_aparelho import PIN
from rota.nucleo.test_auditoria import eventos_com
from rota.nucleo.test_entrar import gerar_cpf


class ComMotorista(ComViagem, ComAgenda):
	"""Quem tem os caminhões convida; a pessoa entra com o CPF dela e aceita. Os próximos tickets usam também."""

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("Revisao do Vinculo")
		frappe.db.delete("Motorista", {"cpf": ["in", self.cpfs]})
		frappe.db.delete("Validacao do Caminhoneiro", {"pessoa": ["is", "set"]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a limpeza de cima começa desfazendo o que não foi gravado
		super().tearDown()

	def logado(self):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o login é uma requisição de verdade
		return super().logado()

	def segundo_caminhao(self, ator=None):
		ator = ator or self.eu
		dados = {"tipo": "Tração", "placa": "TST2B22", "tara": 9000, "cap_kg": 27000, "eixos": 3, "tp_rod": "01", "tp_car": "02", "uf": "GO", "proprietario_sou_eu": 1}
		self.como(ator, cadastro_do_nucleo.salvar_veiculo, **dados)
		ator.segundo = frappe.db.get_value("Veiculo", {"placa": "TST2B22"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return ator.segundo

	def convite(self, dono, ator, **dados):
		"""O dono cadastra a pessoa e manda o link; volta (Motorista, código)."""
		lista = self.como(dono, motorista.salvar, nome="JOSE DO VOLANTE", cpf=ator.cpf, celular="(61) 98888-7777", email=ator.email, **dados)
		nome = next(m.name for m in lista["motoristas"] if m.cpf == ator.cpf)
		self.como(dono, motorista.convidar, nome)
		return nome, self.codigo(ator)

	def codigo(self, ator):
		texto = frappe.get_all("E-mail Simulado", {"destino": ator.email, "assunto": "Convite para dirigir"}, pluck="texto", order_by="creation desc")[0]
		return re.search(r"convite=([\w-]+)", texto)[1]

	def motorista(self, dono, ator=None, cnh=True, **dados):
		"""Alguém que dirige para o `dono`, com login e CNH conferida."""
		ator = ator or self.logado()
		ator.motorista, codigo = self.convite(dono, ator, **dados)
		self.como(ator, motorista.aceitar, codigo)
		if cnh:
			self.como(ator, cadastro.salvar_cnh, **CNH)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return ator

	def do_segundo(self):
		"""O Caminhoneiro com 2 caminhões e motorista, com um Frete fechado no segundo; a Viagem está "A atribuir"."""
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		return ator, self.fechado(veiculo=self.eu.segundo)

	def fechado(self, dono=None, carga=None, **dados):
		frete = self.aceitar(carga or self.imediato(), dono, **dados)["name"]
		self.registrar(frete, ator=dono if dono and self.como(dono, ciot.abrir, frete)["sou_eu"] else None)
		self.pedagio(frete)
		self.limpar_emails()
		return self.ver(frete, dono)

	def atribuir(self, v, ator, dono=None, **dados):
		return self.como(dono or self.eu, atribuicao.atribuir, v["name"], ator and ator.motorista, **dados)

	def responder(self, v, ator, aceita=1):
		return self.como(ator, atribuicao.responder, v["name"], aceita)

	def assumir(self, v, ator, dono=None):
		self.atribuir(v, ator, dono)
		self.responder(v, ator)
		return self.ver(v["frete"], ator)

	def do_banco(self, v, *campos):
		return frappe.db.get_value("Viagem", v["name"], campos or ["situacao", "motorista", "condutor"])

	def pela_api(self, ator, caminho, dados=None):
		return make_request(ator.cliente.get if dados is None else ator.cliente.post, (urljoin(get_url(), caminho),), {"headers": {"X-Forwarded-For": ator.ip}, "json": dados})

	def le_pela_api(self, ator, doctype, nome):
		return self.pela_api(ator, f"/api/resource/{doctype}/{nome}").status_code == 200

	def recusa(self, *args, texto=None, erro=frappe.ValidationError, **dados):
		"""`como(*args)` é recusado, e nada fica gravado."""
		with self.assertRaisesRegex(erro, texto or ""):
			self.como(*args, **dados)
		frappe.db.rollback()

	def empregado_da_empresa(self, ator=None):
		"""A Empresa que publica marca a pessoa (o Caminhoneiro) como empregada."""
		ator = ator or self.eu
		lista = self.como(self.empresa, motorista.salvar, nome="ZE EMPREGADO", cpf=ator.cpf, email=ator.email, empregado=1)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return next(m.name for m in lista["motoristas"] if m.cpf == ator.cpf)


class TestDoTicket(ComMotorista):
	def test_motorista_do_segundo_caminhao_dirige_a_dona_emite_e_ele_inicia_o_trajeto(self):
		ator, v = self.do_segundo()
		self.assertEqual((v["situacao"], v["dirijo"], v["placas"]), ("A atribuir", False, "TST2B22"))
		self.assertEqual(self.como(self.eu, contratacao.meus)["fretes"][0]["viagem"], "A atribuir")
		tela = self.atribuir(v, ator)
		self.assertEqual((tela["situacao"], tela["atual"]), ("Aguardando Motorista", "JOSE DO VOLANTE"))
		self.assertEqual(self.avisos_por_email(ator), ["Você tem uma Viagem para aceitar"])
		self.assertEqual([x["name"] for x in self.como(ator, atribuicao.minhas)["viagens"]], [v["name"]])

		self.responder(v, ator)
		self.assertEqual(self.avisos_por_email(self.eu), ["O motorista aceitou"])
		dele = self.ver(v["frete"], ator)
		self.assertEqual((dele["situacao"], dele["dirijo"]), ("Atribuída", True))
		self.assertFalse(self.ver(v["frete"])["dirijo"])  # a dona não registra a parada no lugar dele
		with self.assertRaises(frappe.PermissionError):
			self.enviar(dele)
		frappe.db.rollback()

		dele = self.enviar(self.enviar(dele, ator=ator), tipo="Saída", ator=ator)
		self.assertEqual(dele["nota"], {"autorizada": False})  # aguardando documentos
		with self.assertRaises(frappe.ValidationError):
			self.seguir(dele, ator)
		frappe.db.rollback()
		nota = frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		self.assertEqual((nota.condutor_nome, nota.condutor_cpf, nota.veiculo), ("JOSE DO VOLANTE", ator.cpf, self.eu.segundo))

		self.limpar_emails()
		self.autorizar(v)  # a dona
		self.assertEqual(self.avisos_por_email(ator), ["Documentos autorizados"])
		mdfe = frappe.db.get_value("Documento da Nota", {"parent": nota.name, "tipo": "MDF-e"}, "xml")
		self.assertIn(ator.cpf, mdfe)
		with self.assertRaises(frappe.PermissionError):
			self.seguir(v)
		frappe.db.rollback()
		dele = self.seguir(self.ver(v["frete"], ator), ator)
		self.assertEqual(dele["situacao"], "Em trânsito")

	def sai_pelo_cnpj(self, com_motorista):
		"""Quem escolheu a CNTA e depois enviou o A1 tem dois Emitentes, e o do CPF é o que mudou por último: vale o caminho do cadastro."""
		pessoa = frappe.get_doc("Pessoa", {"cpf": self.eu.cpf})
		cnpj = frappe.db.get_value("Emitente", {"pessoa": pessoa.name}, ["name", "cnpj"], as_dict=True)
		cpf = do_cpf(pessoa, criar=True).name
		frappe.db.set_value("Emitente", cpf, "modified", add_to_date(now_datetime(), minutes=1), update_modified=False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # a tela lê em outra transação
		self.segundo_caminhao()
		outro = self.motorista(self.eu) if com_motorista else None
		v = self.fechado(veiculo=self.eu.segundo)
		self.atribuir(v, outro)
		if outro:
			self.responder(v, outro)
		v = self.enviar(self.enviar(self.ver(v["frete"], outro), ator=outro), tipo="Saída", ator=outro)
		self.autorizar(v, self.eu)
		nota = frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		self.assertEqual((nota.emitente, nota.situacao), (cnpj.name, "Autorizada"), nota.motivo_situacao)
		self.assertEqual(nota.condutor_cpf, (outro or self.eu).cpf)
		for d in nota.documentos:
			self.assertEqual(etree.fromstring(d.xml.encode()).findtext(".//{*}emit/{*}CNPJ"), cnpj.cnpj, d.tipo)

	def test_quem_tem_cpf_e_cnpj_emite_o_frete_pelo_cnpj(self):
		self.sai_pelo_cnpj(com_motorista=False)

	def test_quem_tem_cpf_e_cnpj_emite_pelo_cnpj_tambem_com_outro_motorista(self):
		self.sai_pelo_cnpj(com_motorista=True)

	def test_o_motorista_le_os_avisos_dele_sem_papel_no_frete_e_sem_valor(self):
		ator, v = self.do_segundo()
		dono = frappe.db.get_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})}, "nome")
		self.assumir(v, ator)
		v = self.enviar(self.enviar(self.ver(v["frete"], ator), ator=ator), tipo="Saída", ator=ator)
		self.autorizar(v)

		dele, da_dona = (self.como(x, avisos.meus)["avisos"] for x in (ator, self.eu))
		self.assertEqual([a["assunto"] for a in dele], ["Documentos autorizados", "Você tem uma Viagem para aceitar"])
		self.assertIn(dono, dele[-1]["texto"])  # no app, quem escolheu; fora, não (#121)
		self.assertIn("JOSE DO VOLANTE aceitou", " ".join(a["texto"] for a in da_dona))
		fora = str(frappe.get_all("E-mail Simulado", {"destino": ["in", (ator.email, self.eu.email)], **DO_FRETE}, ["assunto", "texto"]))
		self.assertIn("Quem tem o caminhão escolheu você", fora)
		self.assertIn("O motorista aceitou dirigir", fora)
		for nome in (dono, "JOSE DO VOLANTE"):
			self.assertNotIn(nome, fora)
		for valor in ("4400", "4.400", "R$"):
			self.nao_vaza(valor, str(dele) + fora)

	def test_motorista_empregado_nao_fecha_frete_com_a_propria_transportadora(self):
		carga, com_candidatura = self.imediato(), self.publicar(modalidade="Candidatura")["name"]
		self.empregado_da_empresa()
		tela = self.condicoes(carga)
		self.assertIn("marcou você como motorista empregado", tela["empregado"]["motivo"])
		self.assertTrue(tela["empregado"]["pode_pedir"])
		for fechar in (lambda: self.aceitar(carga), lambda: self.como(self.eu, contratacao.candidatar, com_candidatura, PISO)):
			with self.assertRaisesRegex(frappe.ValidationError, "motorista empregado"):
				fechar()
			frappe.db.rollback()
		self.assertFalse(frappe.db.exists("Frete", {"carga": ["in", (carga, com_candidatura)]}))

		pedida = self.como(self.eu, empregado.pedir_revisao, carga, "Saí de lá em março")
		self.assertEqual(pedida["revisao"].situacao, "Aberta")
		with self.assertRaisesRegex(frappe.ValidationError, "já pediu"):
			self.como(self.eu, empregado.pedir_revisao, carga)
		self.limpar_emails()
		doc = frappe.get_doc("Revisao do Vinculo", {"empresa": self.empresa.empresa})
		doc.update({"situacao": "Liberada", "resposta": "Carteira baixada."}).save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for quem in (self.eu, self.empresa):
			self.assertEqual(len(self.avisos_por_email(quem)), 1)
			self.assertIn("Carteira baixada.", self.como(quem, avisos.meus)["avisos"][0]["texto"])
			fora = frappe.get_last_doc("E-mail Simulado", {"destino": quem.email}).texto
			self.assertNotIn("Carteira baixada.", fora)  # quem é empregado de quem fica no app (#121)
			self.assertIn("a marca de empregado de um motorista em uma Empresa", fora)
		self.assertIsNone(self.condicoes(carga)["empregado"])
		self.assertEqual(self.aceitar(carga)["situacao"], "Contratado")

	def test_quem_e_so_condutor_da_transportadora_nao_e_barrado(self):
		self.como(self.empresa, motorista.salvar, nome="ZE AVULSO", cpf=self.eu.cpf, email=self.eu.email, empregado=0)
		self.assertIsNone(self.condicoes(carga := self.imediato())["empregado"])
		self.assertEqual(self.aceitar(carga)["situacao"], "Contratado")


class TestEmpregado(ComMotorista):
	def test_a_transportadora_nao_convida_nem_escolhe_quem_marcou_e_so_a_equipe_ou_ela_tira_a_marca(self):
		carga = self.publicar(modalidade="Candidatura")["name"]
		self.como(self.eu, contratacao.candidatar, carga, PISO)
		self.empregado_da_empresa()  # depois da candidatura
		candidatura = frappe.db.get_value("Candidatura", {"carga": carga})
		with self.assertRaisesRegex(frappe.ValidationError, "marcada como motorista empregado da sua Empresa"):
			self.como(self.empresa, contratacao.escolher, candidatura)

	def test_a_marca_so_aparece_para_ela_e_para_ele(self):
		self.empregado_da_empresa()
		outro = self.outro_tac()
		self.assertIsNone(self.condicoes(carga := self.imediato(), outro)["empregado"])
		with self.assertRaisesRegex(frappe.ValidationError, "Não há marca"):
			self.como(outro, empregado.pedir_revisao, carga)
		for ator in (outro, self.eu):  # nem a pessoa lê o cadastro pela API genérica
			self.assertFalse(self.le_pela_api(ator, "Motorista", frappe.db.get_value("Motorista", {"cpf": self.eu.cpf})))

	def test_tirar_a_marca_pede_a_confirmacao_e_a_auditoria_guarda_quem_e_quando(self):
		nome = self.empregado_da_empresa()
		dados = {"motorista": nome, "nome": "ZE EMPREGADO", "cpf": self.eu.cpf}
		self.recusa(self.empresa, motorista.salvar, texto="não é mais empregado", **dados, empregado=0)
		self.assertEqual(frappe.db.get_value("Motorista", nome, "empregado"), 1)
		self.como(self.empresa, motorista.salvar, **dados, empregado=1)  # sem mexer na marca, nada a confirmar
		self.como(self.empresa, motorista.salvar, **dados, empregado=0, nao_e_mais_empregado=1)
		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Marca de empregado mudou", "referencia_nome": nome})
		self.assertEqual(evento.pessoa, frappe.db.get_value("Pessoa", {"cpf": self.empresa.cpf}))
		self.assertEqual(json.loads(evento.mudanca), {"empregado": 0, "confirmou": "não é mais empregado"})
		self.assertTrue(evento.momento)
		self.como(self.empresa, motorista.salvar, **dados, empregado=1)  # marcar de novo não espera
		self.assertEqual(frappe.db.get_value("Motorista", nome, "empregado"), 1)

	def test_remover_ou_por_outro_cpf_tambem_tira_a_marca_e_pede_a_confirmacao(self):
		nome, novo = self.empregado_da_empresa(), self.outro_tac()
		dados = {"motorista": nome, "nome": "OUTRO EMPREGADO", "cpf": novo.cpf, "empregado": 1}
		self.recusa(self.empresa, motorista.remover, nome, texto="não é mais empregado")
		self.recusa(self.empresa, motorista.salvar, texto="não é mais empregado", **dados)
		frappe.db.set_value("Motorista", nome, "empregado_desde", "2020-01-01 00:00:00")
		self.como(self.empresa, motorista.salvar, **dados, nao_e_mais_empregado=1)
		self.assertGreater(frappe.db.get_value("Motorista", nome, "empregado_desde"), get_datetime("2020-01-02"))  # a marca é da pessoa nova
		self.como(self.empresa, motorista.remover, nome, nao_e_mais_empregado=1)
		saidas = eventos_com(acoes=["Marca de empregado mudou"], mudanca="%não é mais empregado%")
		self.assertEqual([e.cpf for e in saidas[-2:]], [self.eu.cpf, novo.cpf])


class TestNaoPossoIr(ComMotorista):
	"""O empregado confirma, ou diz que não pode ir e por quê. Saúde é dado sensível (LGPD, art. 5º, II)."""

	def oferecida(self, **dados):
		self.gestor_, ator = self.transportadora(1), self.logado()
		self.motorista(self.gestor_, ator, **{"empregado": 1, **dados})
		v = self.fechado(self.gestor_, veiculo=self.gestor_.veiculo)
		self.atribuir(v, ator, self.gestor_)
		self.limpar_emails()
		return ator, v

	def nao_vai(self, v, ator, motivo="Saúde"):
		return self.como(ator, atribuicao.responder, v["name"], 0, motivo)

	def recusas(self, v, ator=None):
		return self.como(ator or self.gestor_, atribuicao.opcoes, v["name"])["recusas"]

	def test_ele_diz_o_motivo_e_so_o_gestor_e_ele_leem(self):
		ator, v = self.oferecida()
		self.assertTrue(self.como(ator, atribuicao.minhas)["viagens"][0]["empregado"])
		for motivo in (None, "Dor nas costas"):
			self.recusa(ator, atribuicao.responder, v["name"], 0, motivo, texto="Escolha o motivo")
		dele = self.nao_vai(v, ator)["recusas"]
		self.assertEqual(self.do_banco(v), ("A atribuir", None, None))
		self.assertEqual([(r["motivo"], r["rota"]) for r in dele], [("Saúde", "Goiânia/GO para São Paulo/SP")])
		self.assertEqual([(r["motivo"], r["nome"]) for r in self.recusas(v)], [("Saúde", "JOSE DO VOLANTE")])

		(aviso,) = self.avisos_do_frete(self.gestor_)
		self.assertEqual(aviso.assunto, "O motorista não pode ir")
		guardado = json.dumps([
			aviso, frappe.get_all("Aviso", fields=["*"]), frappe.get_all("Evento de Auditoria", {"referencia_nome": v["name"]}, ["*"]), frappe.get_all("Version", {"docname": v["name"]}, ["data"]),
			frappe.get_doc("Viagem", v["name"]).as_dict(), frappe.get_doc("Frete", v["frete"]).as_dict(), self.ver(v["frete"], self.empresa), self.ver(v["frete"], self.gestor_),
		], default=str, ensure_ascii=False).lower()  # fmt: skip
		self.assertNotIn("saúde", guardado)

		frappe.db.set_value("Membro da Empresa", {"empresa": self.gestor_.empresa}, "papel", "Operador")
		self.assertEqual([r["motivo"] for r in self.recusas(v)], [None])  # escolhe outra pessoa, sem ler o motivo

	def test_nem_a_equipe_no_desk_nem_a_api_generica_leem_o_motivo(self):
		ator, v = self.oferecida()
		self.nao_vai(v, ator)
		equipe = frappe.get_doc({"doctype": "User", "email": "equipe-recusa@exemplo.com", "first_name": "Equipe", "send_welcome_email": 0, "roles": [{"role": "System Manager"}]}).insert(ignore_if_duplicate=True)
		nome, guardado = frappe.db.get_value("Recusa da Viagem", {"viagem": v["name"]}, ["name", "motivo"])
		for texto in (guardado, json.dumps(self.como(frappe._dict(usuario=equipe.name), frappe.client.get, "Recusa da Viagem", nome), default=str, ensure_ascii=False)):
			for motivo in atribuicao.MOTIVOS:
				self.assertNotIn(motivo, texto)  # a equipe vê a linha com o motivo cifrado
		for usuario in (self.gestor_.usuario, ator.usuario, self.empresa.usuario):
			with self.subTest(usuario):
				pessoa = frappe._dict(usuario=usuario)
				self.recusa(pessoa, frappe.client.get_list, "Recusa da Viagem", erro=frappe.PermissionError)
				self.recusa(pessoa, frappe.client.get, "Recusa da Viagem", nome, erro=frappe.PermissionError)

	def test_o_motivo_some_no_prazo_com_a_saida_da_frota_e_com_a_conta(self):
		ator, v = self.oferecida()
		self.nao_vai(v, ator)
		self.como(self.gestor_, motorista.remover, ator.motorista, nao_e_mais_empregado=1)
		self.assertEqual(frappe.db.count("Recusa da Viagem"), 0)
		for sair in (True, False):
			outro = self.motorista(self.gestor_, empregado=1)
			self.atribuir(v, outro, self.gestor_)
			self.nao_vai(v, outro)
			self.assertEqual(len(self.recusas(v)), 1)
			if sair:
				self.como(outro, conta.excluir)
				self.assertEqual(frappe.db.count("Recusa da Viagem"), 0)
				frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for dias, ficam in ((6.9, 1), (7.1, 0)):
			with self.freeze_time(add_to_date(now_datetime(), hours=round(dias * 24))):
				atribuicao.apagar_recusas()
				self.assertEqual(frappe.db.count("Recusa da Viagem"), ficam)

	def test_quem_nao_e_empregado_aceita_ou_recusa_como_antes_e_nada_se_guarda(self):
		ator, v = self.oferecida(empregado=0)
		self.assertFalse(self.como(ator, atribuicao.minhas)["viagens"][0]["empregado"])
		self.nao_vai(v, ator)
		self.assertEqual(self.avisos_por_email(self.gestor_), ["O motorista recusou"])
		self.assertEqual((frappe.db.count("Recusa da Viagem"), self.recusas(v)), (0, []))


class TestVirouEmpresa(ComMotorista):
	"""O Caminhoneiro cujo CNPJ vira Empresa no Emissor: o que é do Frete não fica preso no cadastro que ele deixa de usar."""

	def test_com_frete_ou_candidatura_em_aberto_a_conta_espera(self):
		_ator, v = self.do_segundo()
		self.recusa(self.eu, empresa.criar, texto="em aberto como caminhoneiro")
		frappe.db.set_value("Frete", v["frete"], "situacao", "Cancelado")
		aberta = self.publicar()["name"]
		self.como(self.eu, contratacao.candidatar, aberta, valor=PISO, veiculo=self.eu.veiculo)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusa(self.eu, empresa.criar, texto="em aberto como caminhoneiro")
		self.assertEqual(papel.quem(self.eu.usuario).papel, "Caminhoneiro")
		self.assertTrue(frappe.db.get_value("Veiculo", self.eu.segundo, "caminhoneiro"))

	def test_a_mudanca_sozinha_que_espera_o_frete_avisa_uma_vez_e_acontece_depois(self):
		_ator, v = self.do_segundo()
		emitente = frappe.get_doc("Emitente", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})})
		emitente.db_set("mei", "Não")
		self.limpar_emails()
		for _vez in range(2):  # o job tenta de novo a cada 10 minutos
			empresa.decidir(emitente)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertFalse(frappe.db.exists("Empresa", {"emitente": emitente.name}))
		(aviso,) = frappe.get_all("Aviso", {"pessoa": emitente.pessoa, "assunto": "A mudança para Empresa está esperando"}, ["texto"])
		self.assertIn("Termine antes de passar a conta para a Empresa.", aviso.texto)
		self.assertEqual(self.avisos_por_email(self.eu), ["A mudança para Empresa está esperando"])
		frappe.db.set_value("Frete", v["frete"], "situacao", "Cancelado")
		empresa.decidir(emitente)
		self.assertEqual(papel.quem(self.eu.usuario).papel, "Gestor")

	def test_sem_nada_em_aberto_os_caminhoes_e_os_motoristas_vao_juntos(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		minha = self.como(self.eu, empresa.criar)
		nome = minha["empresa"]["name"]
		self.assertEqual({m["cpf"] for m in minha["motoristas"]}, {self.eu.cpf, ator.cpf})
		self.assertEqual(frappe.db.get_value("Motorista", ator.motorista, ["empresa", "caminhoneiro", "acesso"]), (nome, None, "Ativo"))
		self.assertEqual(frappe.db.get_value("Veiculo", self.eu.segundo, ["empresa", "caminhoneiro"]), (nome, None))
		self.assertEqual((papel.quem(self.eu.usuario).papel, papel.quem(self.eu.usuario).empresa), ("Gestor", nome))


class TestConvite(ComMotorista):
	def setUp(self):
		super().setUp()
		self.segundo_caminhao()
		self.jose = self.logado()

	def test_o_convite_e_de_uma_pessoa_vale_uma_vez_e_o_reenvio_derruba_o_anterior(self):
		nome, codigo = self.convite(self.eu, self.jose)
		curioso = self.logado()
		self.recusa(curioso, motorista.abrir_convite, codigo, texto="outra pessoa")
		self.recusa(curioso, motorista.aceitar, codigo, texto="outra pessoa")
		self.recusa(self.eu, motorista.convidar, nome, texto="acabou de sair")
		frappe.db.set_value("Motorista", nome, "convite_enviado_em", add_to_date(now_datetime(), minutes=-11))
		self.como(self.eu, motorista.convidar, nome)
		novo = self.codigo(self.jose)
		self.recusa(self.jose, motorista.aceitar, codigo, texto="não vale mais")
		# a recusa desfez a transação do teste, então o convite novo sai de novo
		frappe.db.set_value("Motorista", nome, "convite_enviado_em", add_to_date(now_datetime(), minutes=-11))
		self.como(self.eu, motorista.convidar, nome)
		novo = self.codigo(self.jose)
		self.assertEqual(self.como(self.jose, motorista.abrir_convite, novo)["dono"], frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf}, "nome"))
		self.assertEqual(len(self.como(self.jose, motorista.aceitar, novo)), 1)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusa(self.jose, motorista.aceitar, novo, texto="não vale mais")

	def test_convite_vencido_nao_entra_e_o_codigo_nao_fica_no_banco(self):
		nome, codigo = self.convite(self.eu, self.jose)
		doc = frappe.get_doc("Motorista", nome)
		self.assertNotIn(codigo, json.dumps(doc.as_dict(), default=str))
		doc.db_set("convite_vence_em", add_to_date(now_datetime(), minutes=-1))
		self.recusa(self.jose, motorista.aceitar, codigo, texto="não vale mais")

	def test_quem_convida_nao_descobre_se_o_cpf_tem_conta(self):
		listas = []
		for cpf, email in ((self.jose.cpf, self.jose.email), (self.cpf_sem_conta(), "ninguem@exemplo.com")):
			lista = self.como(self.eu, motorista.salvar, nome="JOSE DO VOLANTE", cpf=cpf, email=email)
			nome = next(m.name for m in lista["motoristas"] if m.cpf == cpf)
			lista = self.como(self.eu, motorista.convidar, nome)["motoristas"]
			listas.append({k: v for k, v in next(m for m in lista if m.name == nome).items() if k not in ("name", "cpf", "email")})
		self.assertEqual(*listas)

	def cpf_sem_conta(self):
		self.cpfs.append(cpf := gerar_cpf())
		return cpf

	def test_so_convida_quem_tem_2_caminhoes_ou_o_gestor(self):
		frappe.db.delete("Veiculo", {"name": self.eu.segundo})
		nome = self.como(self.eu, motorista.salvar, nome="JOSE", cpf=self.jose.cpf, email=self.jose.email)["motoristas"][0].name
		self.recusa(self.eu, motorista.convidar, nome, texto="Cadastre o segundo caminhão")
		gestor = self.transportadora(1)
		operador = self.convidado(gestor)
		self.recusa(operador, motorista.convidar, gestor.motorista, erro=frappe.PermissionError)
		self.recusa(self.jose, motorista.da_frota, erro=Exception)
		self.recusa(self.eu, motorista.convidar, gestor.motorista, texto="não encontrado", erro=frappe.DoesNotExistError)
		self.recusa(self.eu, motorista.remover, gestor.motorista, erro=frappe.DoesNotExistError)

	def test_a_mesma_pessoa_dirige_para_mais_de_um(self):
		self.motorista(self.eu, self.jose)
		do_caminhoneiro = self.jose.motorista
		self.motorista(self.transportadora(1), self.jose, cnh=False)
		self.assertEqual(len(self.como(self.jose, motorista.onde_dirijo)), 2)
		self.como(self.jose, motorista.deixar, do_caminhoneiro)
		self.assertEqual(len(self.como(self.jose, motorista.onde_dirijo)), 1)


class TestAtribuir(ComMotorista):
	def test_sem_resposta_em_2_horas_volta_a_atribuir_e_avisa_quem_atribuiu(self):
		ator, v = self.do_segundo()
		ate = get_datetime(self.atribuir(v, ator)["responder_ate"])
		self.assertAlmostEqual((ate - now_datetime()).total_seconds(), 7200, delta=60)
		self.limpar_emails()
		atribuicao.vencer()
		self.assertEqual(self.do_banco(v)[0], "Aguardando Motorista")
		frappe.db.set_value("Viagem", v["name"], "responder_ate", add_to_date(now_datetime(), seconds=-1))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.recusa(ator, atribuicao.responder, v["name"], 1, erro=frappe.PermissionError)  # o job ainda não passou
		atribuicao.vencer()
		self.assertEqual(self.do_banco(v), ("A atribuir", None, None))
		self.assertEqual(self.avisos_por_email(self.eu), ["O motorista não respondeu"])
		self.assertEqual(self.como(ator, atribuicao.minhas)["viagens"], [])

	def test_recusar_devolve_e_o_dono_pode_dirigir_ele_mesmo(self):
		ator, v = self.do_segundo()
		self.atribuir(v, ator)
		self.responder(v, ator, 0)
		self.assertEqual(self.do_banco(v), ("A atribuir", None, None))
		self.assertEqual(self.avisos_por_email(self.eu), ["O motorista recusou"])
		self.assertEqual(self.atribuir(v, None)["situacao"], "Atribuída")
		self.assertTrue(self.ver(v["frete"])["dirijo"])
		self.assertEqual(frappe.db.get_value("Frete", v["frete"], "condutor_cpf"), self.eu.cpf)
		self.enviar(v)

	def test_trocar_tira_o_anterior_na_hora_e_o_avisa(self):
		ator, v = self.do_segundo()
		self.assumir(v, ator)
		self.assertEqual(self.atribuir(v, ator)["situacao"], "Atribuída")  # o mesmo toque de novo não derruba o aceite
		outra = self.motorista(self.eu)
		self.limpar_emails()
		self.atribuir(v, outra)
		self.assertEqual(self.avisos_por_email(ator), ["A Viagem não é mais sua"])
		self.assertIsNone(frappe.db.get_value("Frete", v["frete"], "condutor_cpf"))  # a agenda do anterior já está livre
		self.recusa(ator, viagem.abrir, v["frete"], erro=frappe.PermissionError)
		self.recusa(ator, atribuicao.responder, v["name"], 1, erro=frappe.PermissionError)
		self.responder(v, outra)
		dela = self.enviar(self.ver(v["frete"], outra), ator=outra)
		self.recusa(self.eu, atribuicao.atribuir, v["name"], ator.motorista, texto="caminhão já saiu")
		self.assertEqual(self.do_banco(dela, "condutor"), frappe.db.get_value("Pessoa", {"cpf": outra.cpf}))

	def test_so_quem_tem_o_caminhao_atribui_e_so_a_motorista_dele(self):
		ator, v = self.do_segundo()
		alheio = self.motorista(self.transportadora(1), cnh=False)
		for quem in (self.empresa, ator, alheio):
			self.recusa(quem, atribuicao.atribuir, v["name"], ator.motorista, erro=frappe.PermissionError)
			self.recusa(quem, atribuicao.opcoes, v["name"], erro=frappe.PermissionError)
		self.recusa(self.eu, atribuicao.atribuir, v["name"], alheio.motorista, texto="Escolha um motorista seu")

	def test_sem_a_cnh_conferida_nao_dirige_e_quem_atribui_nao_le_o_motivo(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu, cnh=False)
		v = self.fechado(veiculo=self.eu.segundo)
		self.recusa(self.eu, atribuicao.atribuir, v["name"], ator.motorista, texto="pendência no cadastro")
		self.assertIn("CNH", self.como(ator, atribuicao.minhas)["cnh"]["texto"])
		dele, = [m for m in self.como(self.eu, atribuicao.opcoes, v["name"])["motoristas"] if m["name"] == ator.motorista]
		self.assertEqual(dele["situacao"], "Ativo")
		self.assertIn("pendência no cadastro", dele["aviso"])  # quem atribui sabe antes de tentar
		self.assertNotIn("CNH", json.dumps(dele, default=str))

	def test_o_caminhao_muda_junto_com_quem_dirige_e_a_empresa_fica_sabendo(self):
		ator, v = self.do_segundo()
		self.limpar_emails()
		tela = self.atribuir(v, ator, veiculo=self.eu.veiculo)
		self.assertEqual((tela["placas"], frappe.db.get_value("Frete", v["frete"], "veiculo")), ("ABC1D23", self.eu.veiculo))
		self.assertEqual(self.avisos_por_email(self.empresa), ["O caminhão mudou"])

	def test_duas_atribuicoes_ao_mesmo_tempo_deixam_uma_pessoa_so(self):
		ator, v = self.do_segundo()
		outra = self.motorista(self.eu)
		self.ao_mesmo_tempo(
			[(self.eu, "rota.frete.atribuicao.atribuir", {"viagem": v["name"], "motorista": x.motorista}) for x in (ator, outra)],
			segurar=[("Carga", v["carga"])],
		)  # fmt: skip
		situacao, dela, condutor = self.do_banco(v)
		self.assertEqual(situacao, "Aguardando Motorista")
		self.assertEqual(frappe.db.get_value("Motorista", dela, "pessoa"), condutor)
		ganhou, perdeu = (ator, outra) if dela == ator.motorista else (outra, ator)
		self.recusa(perdeu, atribuicao.responder, v["name"], 1, erro=frappe.PermissionError)
		self.responder(v, ganhou)
		self.assertEqual(frappe.db.get_value("Frete", v["frete"], "condutor_cpf"), ganhou.cpf)

	def test_aceitar_e_trocar_ao_mesmo_tempo_nao_deixam_dois_condutores(self):
		ator, v = self.do_segundo()
		outra = self.motorista(self.eu)
		self.atribuir(v, ator)
		self.ao_mesmo_tempo(
			[(ator, "rota.frete.atribuicao.responder", {"viagem": v["name"], "aceita": 1}), (self.eu, "rota.frete.atribuicao.atribuir", {"viagem": v["name"], "motorista": outra.motorista})],
			segurar=[("Carga", v["carga"])],
		)  # fmt: skip
		self.assertEqual(self.do_banco(v)[:2], ("Aguardando Motorista", outra.motorista))  # a troca vale nas duas ordens
		self.assertIsNone(frappe.db.get_value("Frete", v["frete"], "condutor_cpf"))
		self.recusa(ator, viagem.abrir, v["frete"], erro=frappe.PermissionError)

	def test_cancelar_o_frete_avisa_o_motorista(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		v = self.ver(self.aceitar(self.imediato(), veiculo=self.eu.segundo)["name"])  # sem CIOT: o Contratado ainda pode desistir pelo piso
		self.assumir(v, ator)
		self.tabela_ficticia(aumento=1)
		self.limpar_emails()
		self.como(self.eu, ciot.desistir, v["frete"])
		self.assertEqual(self.avisos_por_email(ator), ["Viagem cancelada"])
		self.recusa(ator, atribuicao.responder, v["name"], 1, erro=frappe.PermissionError)


class TestAgendaDeQuemDirige(ComMotorista):
	def test_a_transportadora_fecha_sem_agenda_e_a_atribuicao_confere(self):
		gestor = self.transportadora(4)
		ator = self.motorista(gestor, empregado=1)
		primeira = self.fechado(gestor, veiculo=gestor.veiculo)
		self.assertEqual(primeira["situacao"], "A atribuir")
		self.assumir(primeira, ator, gestor)
		segunda = self.fechado(gestor, veiculo=gestor.veiculo)  # a mesma janela: a Transportadora tem outros motoristas
		tela = self.atribuir(segunda, ator, gestor)
		self.assertIn("agenda de quem dirige", tela["agenda"]["motivo"])
		self.assertEqual(self.do_banco(segunda), ("A atribuir", None, None))

		self.como(gestor, atribuicao.pedir_revisao, segunda["name"], ator.motorista, "Ele troca de turno")
		self.limpar_emails()
		doc = frappe.get_doc("Revisao da Agenda", {"carga": segunda["carga"], "motorista": ator.motorista})
		doc.update({"situacao": "Liberada", "resposta": "Conferido."}).save()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual([self.avisos_por_email(x) for x in (gestor, ator)], [["Revisão da agenda do motorista"]] * 2)
		self.assertEqual(self.atribuir(segunda, ator, gestor)["situacao"], "Aguardando Motorista")

	def test_o_motivo_nao_conta_o_frete_que_ele_leva_para_outra_transportadora(self):
		uma, ator = self.transportadora(1), self.logado()
		self.motorista(uma, ator)
		self.assumir(self.fechado(uma, veiculo=uma.veiculo), ator, uma)
		self.segundo_caminhao()
		self.motorista(self.eu, ator, cnh=False)
		v = self.fechado(veiculo=self.eu.segundo)
		texto = self.atribuir(v, ator)["agenda"]["motivo"]
		self.assertIn("outro compromisso", texto)
		for segredo in ("Goiânia", "TRANSPORTADORA FICTICIA", "São Paulo", "FRT"):
			self.nao_vaza(segredo, texto)

	def test_a_agenda_dele_como_caminhoneiro_tambem_conta(self):
		"""Quem é Caminhoneiro com Frete fechado não recebe outra Viagem na mesma hora."""
		gestor = self.transportadora(1)
		self.fechado()
		self.motorista(gestor, self.eu, cnh=False)
		v = self.fechado(gestor, veiculo=gestor.veiculo)
		self.assertIn("outro compromisso", self.atribuir(v, self.eu, gestor)["agenda"]["motivo"])


class TestVazamentoDoMotorista(ComMotorista):
	def test_o_motorista_nao_ve_valor_conta_nem_a_nota_por_dentro(self):
		self.como(self.eu, pagamento.salvar_conta, pagamento.PROPRIA, pix="joao@exemplo.com", banco="77001", agencia="88002", conta="990033-4")
		self.addCleanup(frappe.db.delete, pagamento.CONTA, {"caminhoneiro": frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})})
		ator, v = self.do_segundo()
		visto = [self.atribuir(v, ator) and self.como(ator, atribuicao.minhas), self.responder(v, ator), self.ver(v["frete"], ator)]
		dele = self.enviar(self.enviar(visto[-1], ator=ator), tipo="Saída", ator=ator)
		visto += [dele, self.como(ator, notas.montar, v["name"])]
		self.autorizar(v)
		visto += [self.ver(v["frete"], ator), self.seguir(self.ver(v["frete"], ator), ator)]
		nota = frappe.get_doc("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		emails = frappe.get_all("E-mail Simulado", {"destino": ator.email}, ["assunto", "texto"])
		segredos = (
			"4400", "4.400", "1800", "1.800", "210", "555444333", CIOT, "ze@exemplo.com", "valor", "pix", "adiantamento", "pagamento",
			"joao@exemplo.com", "77001", "88002", "990033-4",
			self.eu.cpf, self.empresa.cpf, nota.name, nota.referencia, *(d.chave for d in nota.documentos if d.chave),
		)  # fmt: skip
		texto = json.dumps([visto, emails], default=str, ensure_ascii=False)
		for segredo in segredos:
			with self.subTest(segredo):
				self.nao_vaza(segredo, texto)
		self.nao_vaza("conta", json.dumps(visto, default=str, ensure_ascii=False))  # no e-mail, o rodapé diz "tem conta no app"

		registro = frappe.db.get_value("Registro da Parada", {"viagem": v["name"]})
		self.como(ator, viagem.foto, registro)  # a foto é dele
		for doctype, nome in (
			("Frete", v["frete"]), ("Viagem", v["name"]), ("Carga", v["carga"]), ("Nota", nota.name), ("Motorista", ator.motorista), ("Registro da Parada", registro),
			("Veiculo", self.eu.segundo), ("Caminhoneiro", frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})),
		):  # fmt: skip
			with self.subTest(doctype):
				self.assertTrue(nome)
				self.assertFalse(self.le_pela_api(ator, doctype, nome))
				lista = self.pela_api(ator, f"/api/resource/{doctype}")
				self.assertFalse(lista.status_code == 200 and lista.json["data"])
		for metodo, dados in (
			("frete.contratacao.condicoes", {"carga": v["carga"]}), ("frete.contratacao.da_carga", {"carga": v["carga"]}), ("frete.contratacao.meus", {}), ("frete.ciot.abrir", {"frete": v["frete"]}), ("frete.carga.ler", {"carga": v["carga"]}),
			(f"emissor.emissao.ler?nota={nota.name}", None), ("frete.atribuicao.opcoes", {"viagem": v["name"]}), ("nucleo.motorista.da_frota", None),
		):  # fmt: skip
			with self.subTest(metodo):
				resposta = self.pela_api(ator, f"/api/method/rota.{metodo}", dados)
				self.assertIn((resposta.status_code, resposta.json.get("exc_type")), ((403, "PermissionError"), (404, "DoesNotExistError")), resposta.json)

	def test_o_caminhoneiro_que_dirige_para_a_transportadora_nao_le_os_registros_dela_pela_api(self):
		"""O Frappe preenche o Link vazio com o dono de quem está logado: o registro feito por ele não pode virar dele."""
		gestor = self.transportadora(1)
		self.motorista(gestor, self.eu, cnh=False)
		v = self.fechado(gestor, veiculo=gestor.veiculo)
		self.enviar(self.assumir(v, self.eu, gestor), ator=self.eu)
		registro, *donos = frappe.db.get_value("Registro da Parada", {"viagem": v["name"]}, ["name", "caminhoneiro", "transportadora"])
		self.assertEqual(donos, [None, gestor.empresa])
		self.assertTrue(self.le_pela_api(gestor, "Registro da Parada", registro))
		self.assertFalse(self.le_pela_api(self.eu, "Registro da Parada", registro))
		self.como(self.eu, viagem.foto, registro)  # no app, a foto que ele tirou continua dele

	def test_nada_do_que_ele_registra_para_a_transportadora_sai_no_cadastro_dele(self):
		"""A Viagem inteira, com ele ao volante: nenhum DocType com Caminhoneiro ganha uma linha dele."""
		gestor, dele = self.transportadora(1), frappe.db.get_value("Caminhoneiro", {"cpf": self.eu.cpf})
		self.motorista(gestor, self.eu, cnh=False)
		campos = frappe.get_all("DocField", {"fieldtype": "Link", "options": "Caminhoneiro", "parent": ["not in", ("Veiculo", "Validacao do Caminhoneiro")]}, ["parent", "fieldname"])
		antes = {c.parent: frappe.db.count(c.parent, {c.fieldname: dele}) for c in campos}
		v = self.assumir(self.fechado(gestor, veiculo=gestor.veiculo), self.eu, gestor)
		self.enviar(self.enviar(v, ator=self.eu), tipo="Saída", ator=self.eu)
		self.autorizar(v, gestor)
		v = self.enviar(self.seguir(v), 1, posicao=ENTREGA)
		self.assertEqual(self.enviar(self.canhoto(v), 1, "Saída", posicao=ENTREGA)["situacao"], "Entregue")
		self.assertEqual({c.parent: frappe.db.count(c.parent, {c.fieldname: dele}) for c in campos}, antes)
		self.assertTrue({"Nota", "Viagem", "Frete", "Registro da Parada", "Revisao da Agenda", "Estadia"} <= set(antes))

	def test_a_nota_do_frete_nao_abre_nas_viagens_do_emissor_que_entregam_o_dacte_sem_registro(self):
		"""Lá o DACTE sai com o valor e ninguém fica sabendo: no Frete ele só abre pela fiscalização, com o registro para o dono."""
		gestor = self.transportadora(1)
		self.motorista(gestor, self.eu, cnh=False)
		v = self.assumir(self.fechado(gestor, veiculo=gestor.veiculo), self.eu, gestor)
		self.enviar(self.enviar(v, ator=self.eu), tipo="Saída", ator=self.eu)
		self.autorizar(v, gestor)
		nota = frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		self.assertEqual(self.como(self.eu, viagens.listar), [])
		for funcao, dados in ((viagens.ler, {}), (viagens.baixar, {"tipo": "CT-e"}), (viagens.encerrar, {})):
			self.recusa(self.eu, funcao, nota, erro=frappe.DoesNotExistError, **dados)

	def test_a_tela_da_empresa_nao_tira_a_marca_de_empregado_sem_a_confirmacao(self):
		"""A tela do Emissor mexe no mesmo cadastro: trocar o CPF ou remover ali pularia a confirmação e o registro dela."""
		gestor = self.transportadora(1)
		self.motorista(gestor, self.eu, empregado=1, cnh=False)
		dele = frappe.db.get_value("Motorista", {"cpf": self.eu.cpf, "empresa": gestor.empresa})
		for funcao, dados in ((empresa.salvar_motorista, {"motorista": dele, "cpf": gerar_cpf()}), (empresa.remover_da_frota, {"doctype": "Motorista", "nome": dele})):
			with self.assertRaisesRegex(frappe.ValidationError, "marcado como empregado"):
				self.como(gestor, funcao, **dados)
			frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Motorista", dele, ["cpf", "empregado"]), (self.eu.cpf, 1))
		self.como(gestor, empresa.salvar_motorista, motorista=dele, nome="OUTRO NOME")  # o resto continua livre
		self.assertEqual(frappe.db.get_value("Motorista", dele, "nome"), "OUTRO NOME")

	def test_a_revisao_pedida_pelo_motorista_nao_vira_do_cadastro_dele_de_caminhoneiro(self):
		gestor = self.transportadora(1)
		self.motorista(gestor, self.eu, cnh=False)
		v = self.fechado(gestor, veiculo=gestor.veiculo)
		self.atribuir(v, self.eu, gestor)
		self.fechado()  # o Frete dele, na mesma hora, entrou antes do aceite
		self.assertIn("agenda", self.responder(v, self.eu))
		self.como(self.eu, atribuicao.pedir_revisao, v["name"])
		revisao, *dono = frappe.db.get_value("Revisao da Agenda", {"carga": v["carga"]}, ["name", "caminhoneiro", "motorista"])
		self.assertEqual(dono, [None, self.eu.motorista])
		self.assertFalse(self.le_pela_api(self.eu, "Revisao da Agenda", revisao))

	def test_o_aparelho_registrado_nao_lhe_da_emissao(self):
		ator, v = self.do_segundo()
		self.enviar(self.enviar(self.assumir(v, ator), ator=ator), tipo="Saída", ator=ator)
		nota = self.completar(v)
		self.assertEqual(nota["pendencias"], [])
		aparelho.registrar(frappe.db.get_value("Pessoa", {"cpf": ator.cpf}), ator.navegador.publica(), pin_secret=PIN)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		for tentar in (
			lambda: self.emitir(nota["name"], ator), lambda: self.como(ator, emissao.salvar, nota=nota["name"], pagamento_pix="ladrao@exemplo.com"),
			lambda: self.como(ator, emissao.salvar, **nota_completa()), lambda: self.como(ator, emissao.enviar_ao_motorista, nota["name"]),
		):  # fmt: skip
			with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
				tentar()
			frappe.db.rollback()
		doc = frappe.get_doc("Nota", nota["name"])
		self.assertEqual((doc.situacao, doc.pagamento_pix), ("Pronta para emitir", "ze@exemplo.com"))
		self.assertFalse(set(frappe.get_roles(ator.usuario)) & set(frappe.get_roles(self.eu.usuario)) - {"All", "Guest"})

	def test_o_email_da_nota_do_frete_leva_so_o_damdfe(self):
		ator, v = self.do_segundo()
		self.enviar(self.enviar(self.assumir(v, ator), ator=ator), tipo="Saída", ator=ator)
		self.autorizar(v)
		nota = frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		with patch("rota.nucleo.correio.enviar") as enviar:
			self.como(self.eu, emissao.enviar_ao_motorista, nota)
		self.assertEqual([nome.split("-")[0] for nome, _pdf in enviar.call_args.args[3]], ["DAMDFE"])

	def test_frete_desligado_nao_responde(self):
		ator, v = self.do_segundo()
		self.atribuir(v, ator)
		self.configurar(frete_ligado=0)
		for chamada in ((atribuicao.minhas,), (atribuicao.responder, v["name"], 1), (viagem.abrir, v["frete"])):
			self.recusa(ator, *chamada, erro=frappe.PermissionError)


class TestCNHVencendo(ComMotorista):
	"""Uma vez a 30 dias do fim e uma no dia, para o Caminhoneiro e para o Motorista (B3)."""

	def test_os_dois_sao_avisados_a_30_dias_e_no_dia(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		frappe.db.set_value("Validacao do Caminhoneiro", {"tipo": "CNH"}, "validade", "2030-05-10")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		vistos = []
		for dia in ("2030-04-09", "2030-04-10", "2030-04-11", "2030-05-09", "2030-05-10", "2030-05-11"):
			self.limpar_emails()
			with self.freeze_time(f"{dia} 07:00:00"):
				cadastro.avisar_cnh()
			vistos.append([[a for a in self.avisos_por_email(x) if "CNH" in a] for x in (self.eu, ator)])
		perto, hoje = ["A sua CNH está para vencer"], ["A sua CNH vence hoje"]
		self.assertEqual(vistos, [[[], []], [perto, perto], [[], []], [[], []], [hoje, hoje], [[], []]])

	def test_quem_nao_dirige_mais_para_ninguem_nao_e_avisado(self):
		self.segundo_caminhao()
		ator = self.motorista(self.eu)
		self.como(self.eu, motorista.remover, ator.motorista)
		frappe.db.set_value("Validacao do Caminhoneiro", {"tipo": "CNH"}, "validade", getdate())
		self.limpar_emails()
		cadastro.avisar_cnh()
		self.assertEqual([a for a in self.avisos_por_email(ator) if "CNH" in a], [])


class TestSaidaDoMotorista(ComMotorista):
	def test_tirar_da_frota_devolve_a_viagem_que_nao_saiu_e_corta_o_acesso(self):
		ator, v = self.do_segundo()
		self.assumir(v, ator)
		self.limpar_emails()
		self.como(self.eu, motorista.remover, ator.motorista)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.do_banco(v), ("A atribuir", None, None))
		self.assertEqual(self.avisos_por_email(self.eu), ["Escolha outro motorista"])
		self.recusa(ator, viagem.abrir, v["frete"], erro=frappe.PermissionError)
		self.recusa(ator, atribuicao.minhas, erro=frappe.PermissionError)

	def test_a_saida_que_falha_no_meio_nao_deixa_registro_de_removido(self):
		ator, v = self.do_segundo()
		self.assumir(v, ator)
		with patch("rota.frete.empregado.ao_sair", side_effect=ValueError("caiu no meio")):
			with self.assertRaises(ValueError):
				self.como(self.eu, motorista.remover, ator.motorista)
		frappe.db.rollback()  # como no fim da requisição com erro
		self.assertTrue(frappe.db.exists("Motorista", ator.motorista))
		self.assertFalse(frappe.db.exists("Evento de Auditoria", {"acao": "Motorista removido da frota", "referencia_nome": ator.motorista}))

	def test_na_estrada_ele_nao_sai_nem_exclui_a_conta(self):
		ator, v = self.do_segundo()
		self.como(ator, viagem.sair, self.assumir(v, ator)["name"])
		self.recusa(self.eu, motorista.remover, ator.motorista, texto="Viagem em andamento")
		self.recusa(ator, motorista.deixar, ator.motorista, texto="Viagem em andamento")
		self.recusa(ator, conta.excluir, texto="Viagem em andamento como motorista")
		self.recusa(self.eu, conta.excluir, texto="motorista seu está com uma Viagem")

	def test_excluir_a_conta_devolve_a_viagem_e_tira_o_acesso(self):
		ator, v = self.do_segundo()
		self.assumir(v, ator)
		quem, nome = frappe.db.get_value("Viagem", v["name"], ["condutor", "condutor_nome"])
		# O Frappe não grava versões nos testes: esta é como a que a atribuição deixa.
		frappe.get_doc({"doctype": "Version", "ref_doctype": "Viagem", "docname": v["name"], "data": frappe.as_json({"changed": [["condutor", None, quem], ["condutor_nome", None, nome]]})}).insert(ignore_permissions=True)
		self.assertIn("Version de Viagem", onde_aparece(ator.cpf, nome))
		self.como(ator, conta.excluir)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(onde_aparece(ator.cpf, nome), set())  # nem na versão antiga do Frete e da Viagem (#124)
		self.assertEqual(self.do_banco(v), ("A atribuir", None, None))
		self.assertEqual(frappe.db.get_value("Motorista", ator.motorista, ["acesso", "pessoa"]), (None, None))

	def test_perder_o_aparelho_encerra_o_acesso_e_a_viagem_fica_com_ele(self):
		ator, v = self.do_segundo()
		self.assumir(v, ator)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		minhas, entrar = "/api/method/rota.frete.atribuicao.minhas", "/api/method/rota.nucleo.entrar."
		novo = frappe._dict(cliente=get_test_client(), ip=ator.ip)  # o celular novo, de onde ele avisa
		self.assertEqual(self.pela_api(novo, f"{entrar}pedir_codigo", {"cpf": ator.cpf}).status_code, 200)
		self.assertEqual(self.pela_api(novo, f"{entrar}entrar", {"cpf": ator.cpf, "codigo": self.codigo_recebido(ator.email)}).status_code, 200)
		for aparelho_dele in (ator, novo):
			self.assertEqual(self.pela_api(aparelho_dele, minhas).status_code, 200)
		self.assertEqual(self.pela_api(novo, "/api/method/rota.nucleo.aparelho.perdi", {}).status_code, 200)
		self.assertEqual(self.pela_api(ator, minhas).status_code, 401)
		self.assertEqual(self.pela_api(novo, minhas).status_code, 200)
		self.assertEqual(self.do_banco(v)[0], "Atribuída")


class TestLocalizacaoDoMotorista(ComMotorista, ComTrajeto):
	def test_o_empregado_le_e_aceita_o_texto_dele(self):
		"""A empresa pode perceber que a posição não aparece: quem é empregado aceita a explicação que diz isso."""
		ator, v = self.do_segundo()
		dele = self.enviar(self.enviar(self.assumir(v, ator), ator=ator), tipo="Saída", ator=ator)
		self.assertFalse(self.como(ator, localizacao.tela)["empregado"])
		self.como(ator, localizacao.escolher, True, localizacao.TEXTO)
		gestor = self.transportadora(1)
		self.motorista(gestor, ator, cnh=False, empregado=1)  # marcado depois do aceite
		self.assertTrue(self.como(ator, localizacao.tela)["empregado"])
		with self.freeze_time(add_to_date(now_datetime(), hours=1)):
			self.assertEqual(self.mandar(dele, self.ponto(UBERLANDIA), ator=ator), {"recebidos": 0, "continua": False, "aceitar": True})
			self.recusa(ator, localizacao.escolher, True, localizacao.TEXTO, texto="leia a nova")
			self.como(ator, localizacao.escolher, True, localizacao.TEXTO_DO_EMPREGADO)
			self.assertEqual(self.mandar(dele, self.ponto(UBERLANDIA), ator=ator), {"recebidos": 1, "continua": True})
			frappe.db.set_value("Motorista", {"cpf": ator.cpf, "empresa": gestor.empresa}, "empregado", 0)  # o texto dele diz tudo o que o outro diz
			self.assertEqual(self.mandar(dele, self.ponto(UBERLANDIA), ator=ator), {"recebidos": 1, "continua": True})

	def test_o_ponto_a_escolha_e_quem_consultou_sao_de_quem_dirige(self):
		ator, v = self.do_segundo()
		self.assertEqual(self.como(ator, localizacao.escolher, True, localizacao.TEXTO), {"ligada": 1})
		dele = self.enviar(self.enviar(self.assumir(v, ator), ator=ator), tipo="Saída", ator=ator)
		self.recusa(self.eu, localizacao.enviar, v["name"], [self.ponto(UBERLANDIA)], {}, erro=frappe.PermissionError)  # o dono não dirige esta
		self.assertEqual(self.mandar(dele, self.ponto(UBERLANDIA), ator=ator), {"recebidos": 1, "continua": True})
		self.assertTrue(self.posicao(v))
		self.assertEqual(len(self.como(ator, localizacao.tela)["consultas"]), 1)
		self.assertEqual(self.como(self.eu, localizacao.tela)["consultas"], [])
		self.recusa(ator, localizacao.ver, v["name"], erro=frappe.PermissionError)
		localizacao.prever()
		self.assertTrue(self.entrega(v)["previsao"])
		self.assertNotIn("previsao", self.ver(v["frete"], ator)["paradas"][1])
