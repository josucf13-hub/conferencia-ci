"""A Nota de ponta a ponta no Simulado (#55): MariaDB de verdade, XML nos XSD oficiais, assinatura de
verdade com o A1 fictício e os simuladores dos autorizadores, que são o mesmo falso do ambiente Simulado.
"""

import base64
import copy
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe
from cryptography import x509
from frappe.tests.test_api import make_request
from frappe.utils import now, now_datetime
from lxml import etree

from rota.emissor import autorizadores, dacte, dfe, emissao, fila, guarda, notas, recusas, rejeicoes
from rota.emissor.test_dfe import verificar
from rota.emissor.validacao_xml import validar_xml
from rota.nucleo import adaptadores, aparelho, armazenamento, cadastro, certificado, formatos, test_cadastro
from rota.nucleo.doctype.operadora_do_app import test_operadora_do_app as operadora
from rota.nucleo.documentos import completar_cnpj
from rota.nucleo.test_aparelho import PIN, Navegador
from rota.nucleo.test_certificado import SENHA, gerar_cnpj
from rota.nucleo.test_entrar import Login
from rota.tests.certificados import CONFIG, gerar_a1


def pango():
	"""O PDF sai pelo WeasyPrint, que precisa do Pango. No CI ele é instalado e o teste não pula."""
	try:
		import weasyprint  # noqa: F401
	except OSError:
		if os.environ.get("CI"):
			raise
		return False
	return True


def endereco(cod_mun="5208707", municipio="Goiânia", uf="GO", cep="74000000"):
	return {
		"logradouro": "Rua Fictícia", "numero": "10", "bairro": "Centro",
		"cod_mun": cod_mun, "municipio": municipio, "uf": uf, "cep": cep,
	}  # fmt: skip


def nota_completa(**mudancas):
	"""Um frete de Goiânia (GO) a Uberlândia (MG), com tudo o que o CT-e e o MDF-e pedem."""
	return {
		"origem_cod_mun": "5208707", "origem_municipio": "Goiânia", "origem_uf": "GO",
		"destino_cod_mun": "3170206", "destino_municipio": "Uberlândia", "destino_uf": "MG",
		"participantes": [
			{"papel": "Remetente", "documento": "33444555000181", "ie": "102233446", "nome": "REMETENTE FICTICIO",
			 **endereco()},
			{"papel": "Destinatário", "documento": "44555666000181", "ie": "0012345670053",
			 "nome": "DESTINATARIO FICTICIO", **endereco("3170206", "Uberlândia", "MG", "38400000")},
		],
		"nfes": [{"chave": "52261233444555000181550010000012371000012376"}],
		"produto": "Soja em grãos", "ncm": "12019000", "tipo_carga": "01",
		"valor_carga": 48000.5, "peso": 32000, "valor_frete": 1500,
		"cep_carga": "74000-000", "cep_descarga": "38400-000",
		"ciot": "123456789012", "ciot_documento": "33444555000181",
		"pagamento_nome": "REMETENTE FICTICIO", "pagamento_documento": "33444555000181",
		"pagamento_pix": "33444555000181",
		"seguro_responsavel": "2", "seguro_documento": "33444555000181",
		"seguradora": "SEGURADORA FICTICIA", "seguradora_cnpj": "55666777000181",
		"apolice": "APOL123", "averbacao": "AVERB456",
		**mudancas,
	}  # fmt: skip


class Emissao(Login):
	"""Um caminhoneiro com CNPJ pronto para emitir e os passos do app como a pessoa logada; o #87 usa também."""

	entrar = test_cadastro.TestCadastro.entrar

	def setUp(self):
		super().setUp()
		self.entidade = f"Entidade de teste {frappe.generate_hash(length=6)}"
		frappe.get_doc({"doctype": "Entidade", "nome": self.entidade, "convite": frappe.generate_hash(length=12)}).insert()
		frappe.db.commit()  # nosemgrep
		self.eu = self.tac_cnpj()
		patcher = patch.object(emissao.frappe, "enqueue")
		self.enfileirar = patcher.start()
		self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		pessoas = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="name")
		usuarios = frappe.get_all("Pessoa", {"cpf": ["in", self.cpfs]}, pluck="usuario")
		caminhoneiros = frappe.get_all("Caminhoneiro", {"pessoa": ["in", pessoas]}, pluck="name")
		emitentes = frappe.get_all("Emitente", {"pessoa": ["in", pessoas]}, pluck="name")
		certificados = frappe.get_all("Certificado", {"emitente": ["in", emitentes]}, pluck="name")
		# Também pelo emitente: a Nota de quem excluiu a conta já não tem o caminhoneiro.
		notas = frappe.get_all("Nota", or_filters={"caminhoneiro": ["in", caminhoneiros], "emitente": ["in", emitentes]}, pluck="name")
		chaves = frappe.get_all("Documento da Nota", {"parent": ["in", notas]}, pluck="chave")
		frappe.db.delete("Envio Simulado", {"chave": ["in", chaves]})
		for tabela in ("Documento da Nota", "Evento da Nota", "NF-e da Nota", "Participante da Nota", "Reboque da Nota", "MDF-e da Transportadora", "Entrega da Nota", "Parcela da Nota"):
			frappe.db.delete(tabela, {"parent": ["in", notas]})
		frappe.db.delete("Nota", {"name": ["in", notas]})
		frappe.db.delete("User Permission", {"user": ["in", usuarios]})
		frappe.db.delete("Veiculo", {"caminhoneiro": ["in", caminhoneiros]})
		frappe.db.delete("Apolice", {"caminhoneiro": ["in", caminhoneiros]})
		frappe.db.delete("Caminhoneiro", {"name": ["in", caminhoneiros]})
		frappe.db.delete("__Auth", {"doctype": "Certificado", "name": ["in", certificados]})
		frappe.db.delete("Certificado", {"name": ["in", certificados]})
		frappe.db.delete("Emitente", {"name": ["in", emitentes]})
		frappe.db.delete("Aparelho", {"pessoa": ["in", pessoas]})
		assinaturas = frappe.get_all("Assinatura", {"emitente": ["in", emitentes]}, pluck="name")
		frappe.db.delete("Cobranca da Assinatura", {"parent": ["in", assinaturas]})
		frappe.db.delete("Assinatura", {"name": ["in", assinaturas]})
		frappe.db.delete("Entidade", {"name": self.entidade})
		frappe.db.set_single_value(CONFIG, "raizes_icp_brasil", None)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o tearDown do Login começa com rollback
		super().tearDown()

	# --- o que o app faz, como a pessoa logada ---

	def como(self, ator, funcao, *args, **kwargs):
		frappe.set_user(ator.usuario)
		frappe.session.data.creation = now()  # acabou de entrar com o código do e-mail
		try:
			return funcao(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def tac_cnpj(self, com_certificado=True):
		"""Um caminhoneiro com CNPJ com cadastro, veículo, A1 fictício, aparelho registrado e dados do emitente."""
		ator = self.entrar()
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição do login gravou
		ator.usuario = frappe.db.get_value("Pessoa", {"cpf": ator.cpf}, "usuario")
		ator.navegador = Navegador()
		self.como(
			ator, cadastro.salvar_caminhoneiro,
			caminho="Certificado próprio", nome="ZE DA ESTRADA", celular="61999990000", rntrc="12345678",
			entidade_origem=self.entidade, entidade_aceite=1,
		)  # fmt: skip
		self.como(
			ator, cadastro.salvar_veiculo,
			tipo="Tração", placa="ABC1D23", tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		if com_certificado:
			pfx = base64.b64encode(gerar_a1(gerar_cnpj(), SENHA, cpf=ator.cpf)).decode()
			self.como(ator, certificado.enviar, pfx, SENHA, ator.navegador.publica(), PIN)
			self.como(
				ator, certificado.salvar_emitente,
				regime="1", inscricao_estadual="101234562", logradouro="Rua Fictícia", numero="10", bairro="Centro",
				codigo_municipio="5208707", municipio="Goiânia", uf="GO", cep="74000000",
			)  # fmt: skip
		frappe.db.commit()  # nosemgrep
		return ator

	def nova_nota(self, ator=None, **mudancas):
		nome = self.como(ator or self.eu, emissao.salvar, **nota_completa(**mudancas))["name"]
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return nome

	def encerrada(self, nota):
		"""Fecha a viagem: com o MDF-e aberto, a próxima com a mesma placa e o mesmo destino não sai."""
		frappe.db.set_value("Documento da Nota", {"parent": nota, "tipo": "MDF-e"}, "situacao", "Encerrado")
		frappe.db.commit()  # nosemgrep

	def emitir(self, nota, ator=None, navegador=None):
		ator = ator or self.eu

		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return emissao.emitir_assinado(nota, (navegador or ator.navegador).assinar(desafio, "Emitir", nota))

		return self.como(ator, assinado)

	def emitir_e_processar(self, nota):
		self.assertEqual(self.emitir(nota)["situacao"], "Emitindo")
		self.enfileirar.assert_called_with(
			emissao.processar, queue="short", nota=nota, job_id=f"nota-{nota}", deduplicate=True,
			enqueue_after_commit=True,
		)  # fmt: skip
		self.como(self.eu, emissao.processar, nota)  # o que o worker RQ roda, com o usuário de quem pediu
		return frappe.get_doc("Nota", nota)

	def pela_fila(self, ator, funcao, *args, **kwargs):
		"""O que abre o A1 fora da emissão (ADR 0007): a requisição só enfileira, sem decifrar nem auditar; o job
		roda como o worker, com o usuário de quem pediu. Devolve o resultado do job; a recusa vira ValidationError.
		`self.a1_no_job`: quantas vezes o job decifrou o A1."""
		eventos = frappe.db.count("Evento de Auditoria", {"acao": "Certificado usado"})
		with patch.object(certificado, "carregar", wraps=certificado.carregar) as carregar:
			pedido = self.como(ator, funcao, *args, **kwargs)["pedido"]
			self.assertEqual(carregar.call_count, 0, "a requisição decifrou o A1")
			self.assertEqual(frappe.db.count("Evento de Auditoria", {"acao": "Certificado usado"}), eventos)
			job = self.enfileirar.call_args
			self.assertIs(job.args[0], fila.rodar)
			self.como(ator, fila.rodar, pedido=pedido, metodo=job.kwargs["metodo"], kwargs=job.kwargs["kwargs"])
			self.a1_no_job = carregar.call_count
		resposta = self.como(ator, fila.resposta, pedido)
		if "erro" in resposta:
			raise frappe.ValidationError(resposta["erro"])
		return resposta["resultado"]

	def viagem_acabou(self, nota):
		"""Tira o MDF-e da Nota do caminho da próxima, sem passar pelo evento."""
		frappe.db.set_value("Documento da Nota", {"parent": nota, "tipo": "MDF-e"}, "situacao", "Encerrado")
		frappe.db.set_value("Nota", nota, "situacao", "Encerrada")
		frappe.db.commit()  # nosemgrep

	def documento(self, nota, tipo):
		return next(d for d in nota.documentos if d.tipo == tipo)

	def emitente(self, ator=None):
		pessoa = frappe.db.get_value("Pessoa", {"cpf": (ator or self.eu).cpf})
		return frappe.get_doc("Emitente", {"pessoa": pessoa})

	def baixar_pelo_http(self, nota, tipo):
		"""O XML como o app pede. Na requisição ninguém consulta o autorizador nem abre o A1 (ADR 0007)."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o cliente HTTP lê em outra conexão
		url = f"/api/method/rota.emissor.emissao.baixar?nota={nota}&tipo={tipo}&formato=xml"
		adaptador = patch.object(adaptadores, "adaptador", wraps=adaptadores.adaptador)
		with patch.object(certificado, "carregar") as carregar, adaptador as consultado:
			resposta = make_request(self.eu.cliente.get, (url,), {"headers": {"X-Forwarded-For": self.eu.ip}})
		carregar.assert_not_called()
		consultado.assert_not_called()
		frappe.db.rollback()
		return resposta


class TestEmissao(Emissao):
	def linha_de_icms(self, uf_inicio, uf_fim=None, **campos):
		doc = frappe.get_doc({"doctype": "Aliquota de ICMS", "uf_inicio": uf_inicio, "uf_fim": uf_fim, "aliquota": 12, "inicio_vigencia": "2026-01-01",
			"fonte": "https://teste-beneficio.invalid", **campos}).insert(ignore_permissions=True)  # fmt: skip
		self.addCleanup(frappe.db.commit)  # nosemgrep: frappe-manual-commit
		self.addCleanup(frappe.db.delete, "Aliquota de ICMS", doc.name)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return doc

	def test_beneficio_da_linha_interna_avisa_a_equipe_uma_vez_por_par_de_estados(self):
		frappe.db.set_value("Emitente", frappe.db.get_value("Nota", self.nova_nota(), "emitente"), "regime", "3")
		beneficio = {"cst": "40", "codigo_beneficio": "XX123456", "percentual_desonerado": 12}
		es = {"origem_cod_mun": "3205309", "origem_municipio": "Vitória", "origem_uf": "ES"}
		destino = nota_completa()["destino_uf"]
		for uf, origem, saiu in (("GO", {}, True), ("ES", es, False)):
			with self.subTest(uf=uf):
				alvo = {"alvo": f"ICMS de {uf} para {destino}: falta a linha própria"}
				self.addCleanup(frappe.db.delete, "Alerta", alvo)
				self.linha_de_icms(uf, **beneficio)
				nota = self.nova_nota(**origem)
				self.como(self.eu, emissao.ler, nota)
				self.assertEqual(frappe.db.count("Alerta", alvo), 0)  # a prévia não avisa
				for n in (nota, self.nova_nota(**origem)):
					doc = self.emitir_e_processar(n)
					self.encerrada(n)
					ctes = [d for d in doc.documentos if d.tipo == "CT-e" and d.situacao == "Autorizado"]
					self.assertEqual(bool(ctes), saiu, doc.motivo_situacao)  # o ES condiciona a autorização ao código
					if saiu:
						self.assertNotIn("cBenef", ctes[0].xml)
					else:
						self.assertIn(f"a linha de {uf} para {destino}", doc.motivo_situacao)
				self.assertEqual(frappe.db.count("Alerta", alvo), 1)
				self.assertNotIn("linha interna", str(self.como(self.eu, emissao.ler, nota)))  # o caminhoneiro não vê
				self.linha_de_icms(uf, destino, **beneficio)
				self.assertTrue(frappe.db.get_value("Alerta", alvo, "resolvido_em"))
				ultima = self.emitir_e_processar(self.nova_nota(**origem))
				self.encerrada(ultima.name)
				self.assertIn("XX123456", next(d.xml for d in ultima.documentos if d.tipo == "CT-e"))
				self.assertEqual(frappe.db.count("Alerta", alvo), 1)

	def test_emite_com_cnpj_com_letras_de_quem_transporta_de_quem_paga_e_do_seguro(self):
		letras = [completar_cnpj(f"{n}ABC34501DE") for n in ("12", "13", "14")]
		meu, remetente, seguradora = letras
		with patch(f"{__name__}.gerar_cnpj", return_value=meu):
			self.eu = self.tac_cnpj()
		pontuado = formatos.documento(remetente)
		campos = nota_completa()
		campos["participantes"][0]["documento"] = pontuado.lower()
		doc = self.emitir_e_processar(self.nova_nota(
			participantes=campos["participantes"], ciot_documento=pontuado, pagamento_documento=pontuado,
			seguro_documento=pontuado, seguradora_cnpj=formatos.documento(seguradora),
			nfes=[{"chave": dfe.chave("GO", now_datetime(), remetente, "55", 1, 1, 1)}],
		))  # fmt: skip
		self.assertEqual([(d.situacao, d.motivo) for d in doc.documentos if d.situacao != "Autorizado"], [], (doc.situacao, doc.motivo_situacao))
		cte, mdfe = self.documento(doc, "CT-e"), self.documento(doc, "MDF-e")
		self.assertEqual((cte.chave[6:20], mdfe.chave[6:20]), (meu, meu))
		self.assertIn(f"<rem><CNPJ>{remetente}</CNPJ>", cte.xml)
		self.assertIn(f"<CNPJ>{seguradora}</CNPJ>", mdfe.xml)
		with self.assertRaisesRegex(ValueError, "Id"):  # o Id com letra fora do CNPJ continua recusado
			validar_xml(mdfe.xml.replace(f"MDFe{mdfe.chave}", f"MDFe{mdfe.chave[:43]}A"), "mdfe-300b-nt2025001-1.04/mdfe_v3.00.xsd")

	def test_emite_cte_e_mdfe_autorizados_assinados_com_o_a1_do_emitente(self):
		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		emitente = self.emitente()
		pem = frappe.db.get_value("Certificado", emitente.certificado, "certificado_pem")
		a1 = x509.load_pem_x509_certificate(pem.encode())
		cte, mdfe = self.documento(nota, "CT-e"), self.documento(nota, "MDF-e")
		for documento, tipo in ((cte, dfe.CTE), (mdfe, dfe.MDFE)):
			self.assertEqual((documento.situacao, documento.cstat, documento.serie, documento.numero), ("Autorizado", "100", 700, 1))  # a série é só do app
			self.assertTrue(documento.protocolo)
			raiz = etree.fromstring(documento.xml.encode())
			dfe.validar(raiz, tipo)  # XSD oficial
			verificar(documento.xml.encode(), a1)  # a assinatura confere com o certificado do emitente
			self.assertIn(emitente.cnpj, documento.chave)
		self.assertIn(cte.chave, mdfe.xml)  # o MDF-e leva a chave do CT-e
		self.assertEqual((emitente.ultimo_numero_cte, emitente.ultimo_numero_mdfe), (1, 1))
		self.assertEqual(certificado.mdfe_abertos(emitente.name), 1)  # o hook do #82

	def test_a_hora_do_documento_e_a_de_brasilia_mesmo_com_o_site_em_outro_fuso(self):
		# Só os dados do documento, sem emitir: emitir gravaria eventos com hora no futuro, e o último evento dos outros
		# testes seria um deles.
		nota = frappe.get_doc("Nota", self.nova_nota())
		self.addCleanup(frappe.clear_document_cache, "System Settings", "System Settings")
		self.addCleanup(frappe.db.rollback)
		frappe.db.set_single_value("System Settings", "time_zone", "Asia/Kolkata")  # o do Frappe num site sem fuso
		frappe.clear_document_cache("System Settings", "System Settings")
		self.assertGreater(now_datetime() - datetime.now(emissao.BRASILIA).replace(tzinfo=None), timedelta(hours=8))

		for tipo in ("CT-e", "MDF-e"):
			hora = emissao.dados_da_nota(nota, frappe._dict(tipo=tipo, serie=1, numero=1, codigo="1"))["emissao"]
			self.assertEqual(hora.utcoffset(), timedelta(hours=-3))
			self.assertLess(abs(datetime.now(UTC) - hora), timedelta(minutes=2))

	def test_a_operadora_do_app_vai_como_responsavel_tecnica_no_cte_e_no_mdfe(self):
		self.addCleanup(lambda: (operadora.limpar(), frappe.db.commit()))  # nosemgrep
		operadora.preencher(telefone="+55 61 90000-0000")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		for tipo, xsd in (("CT-e", dfe.CTE), ("MDF-e", dfe.MDFE)):
			raiz = etree.fromstring(self.documento(nota, tipo).xml.encode())
			dfe.validar(raiz, xsd)
			campos = {etree.QName(c).localname: c.text for c in raiz.find(".//{*}infRespTec")}
			self.assertEqual(campos, {
				"CNPJ": operadora.FICTICIA["cnpj"], "xContato": operadora.FICTICIA["contato_tecnico"],
				"email": operadora.FICTICIA["email"], "fone": "61900000000",
			})  # fmt: skip

	def test_os_reboques_do_cadastro_vao_no_mdfe(self):
		# História 5 da spec #51: até 3 reboques no cadastro, e o MDF-e sai sem digitar de novo.
		self.como(self.eu, cadastro.salvar_veiculo, tipo="Reboque", placa="RBQ1A11", tara=7000, cap_kg=30000, tp_car="02", uf="GO", proprietario_sou_eu=1)
		self.como(
			self.eu, cadastro.salvar_veiculo, tipo="Reboque", placa="RBQ2B22", tara=6500, cap_kg=28000, tp_car="02", uf="MG",
			proprietario_sou_eu=0, proprietario_nome="JOAO DO REBOQUE", proprietario_documento="11144477735", proprietario_rntrc="87654321",
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		mdfe = self.documento(nota, "MDF-e")
		raiz = etree.fromstring(mdfe.xml.encode())
		dfe.validar(raiz, dfe.MDFE)  # XSD oficial, mdfeModalRodoviario_v3.00 inclusive
		ns = {"m": dfe.MDFE["ns"]}
		reboques = raiz.findall(".//m:rodo/m:veicReboque", ns)
		self.assertEqual([r.findtext("m:placa", namespaces=ns) for r in reboques], ["RBQ1A11", "RBQ2B22"])
		self.assertEqual([r.findtext("m:capKG", namespaces=ns) for r in reboques], ["30000", "28000"])
		self.assertIsNone(reboques[0].find("m:prop", ns))
		self.assertEqual(reboques[1].findtext("m:prop/m:CPF", namespaces=ns), "11144477735")
		self.assertEqual(raiz.findtext(".//m:veicTracao/m:placa", namespaces=ns), "ABC1D23")

	def test_reboque_sem_capacidade_pede_antes_de_emitir(self):
		reboque = frappe.get_doc({
			"doctype": "Veiculo", "caminhoneiro": frappe.db.get_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.eu.cpf})}),
			"tipo": "Reboque", "placa": "RBQ3C33", "tara": 6000, "cap_kg": 1, "tp_car": "02", "uf": "GO", "proprietario_sou_eu": 1,
		}).insert()  # fmt: skip
		reboque.db_set("cap_kg", 0)  # cadastrado antes de a capacidade ser pedida
		frappe.db.commit()  # nosemgrep

		lida = self.como(self.eu, emissao.ler, self.nova_nota())
		self.assertIn("a capacidade em kg do reboque RBQ3C33, no cadastro", lida["pendencias"])

	def test_timeout_mais_consulta_autorizado_a_nota_fica_autorizada_sem_segundo_envio(self):
		adaptadores.escolher_resposta("autorizador_cte", "Sem resposta, mas autorizou")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		cte = self.documento(nota, "CT-e")
		self.assertEqual((cte.situacao, cte.envios), ("Autorizado", 1))
		self.assertEqual(frappe.db.get_value("Envio Simulado", cte.chave, "envios"), 1)

	def test_consulta_com_o_servico_paralisado_nao_abre_a_nota_nem_refaz_o_xml(self):
		for integracao, tipo in (("autorizador_cte", "CT-e"), ("autorizador_mdfe", "MDF-e")):
			self.addCleanup(adaptadores.escolher_resposta, integracao, "Autorizar")
			for codigo in ("108", "109"):
				with self.subTest(tipo=tipo, codigo=codigo):
					adaptadores.escolher_resposta(integracao, f"Autorizou, e a consulta responde {codigo}")
					frappe.db.commit()  # nosemgrep
					nota = self.emitir_e_processar(self.nova_nota())
					documento = self.documento(nota, tipo)
					self.assertEqual((nota.situacao, documento.situacao), ("Emitindo", "Enviado"), nota.motivo_situacao)

					adaptadores.escolher_resposta(integracao, "Autorizar")
					frappe.db.commit()  # nosemgrep
					self.como(self.eu, emissao.processar, nota.name)
					nota.reload()
					depois = self.documento(nota, tipo)
					self.assertEqual((nota.situacao, depois.xml, depois.envios), ("Autorizada", documento.xml, 1), nota.motivo_situacao)
					self.viagem_acabou(nota.name)

	def test_documento_ja_cancelado_na_sefaz_nao_volta_com_o_mesmo_numero(self):
		"""101 e 132 falam do documento: ele existe lá. Emitir de novo pede outro número."""
		for integracao, tipo, codigo, situacao in (
			("autorizador_cte", "CT-e", "101", "Cancelado"), ("autorizador_mdfe", "MDF-e", "101", "Cancelado"), ("autorizador_mdfe", "MDF-e", "132", "Encerrado"),
		):  # fmt: skip
			self.addCleanup(adaptadores.escolher_resposta, integracao, "Autorizar")
			with self.subTest(tipo=tipo, codigo=codigo):
				adaptadores.escolher_resposta(integracao, "Autorizou, e a consulta responde 108")
				frappe.db.commit()  # nosemgrep
				nota = self.emitir_e_processar(self.nova_nota())
				antes = self.documento(nota, tipo)
				frappe.db.set_value("Envio Simulado", antes.chave, {"cstat": codigo, "motivo": "homologado"})
				adaptadores.escolher_resposta(integracao, "Autorizar")
				frappe.db.commit()  # nosemgrep
				self.como(self.eu, emissao.processar, nota.name)
				nota.reload()
				self.assertEqual(self.documento(nota, tipo).situacao, situacao)

				nota = self.emitir_e_processar(nota.name)
				novo = [d for d in nota.documentos if d.tipo == tipo][-1]
				self.assertEqual((nota.situacao, novo.situacao), ("Autorizada", "Autorizado"), nota.motivo_situacao)
				self.assertGreater(novo.numero, antes.numero)
				self.viagem_acabou(nota.name)

	def test_o_mdfe_que_o_app_encerrou_nao_sai_de_novo(self):
		"""Só o encerrado que a consulta achou pede outro: este já foi entregue."""
		nota = self.emitir_e_processar(self.nova_nota())
		self.viagem_acabou(nota.name)
		nota.reload()
		mdfe = self.documento(nota, "MDF-e")
		self.assertEqual((mdfe.situacao, emissao._documento(nota, "MDF-e", mdfe.grupo or None).name), ("Encerrado", mdfe.name))

	def test_timeout_sem_registro_no_autorizador_reenvia_o_mesmo_xml(self):
		adaptadores.escolher_resposta("autorizador_cte", "Sem resposta")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		cte = self.documento(nota, "CT-e")
		self.assertEqual((nota.situacao, cte.envios), ("Autorizada", 2))
		self.assertEqual(frappe.db.get_value("Envio Simulado", cte.chave, "envios"), 2)

	def test_numero_reservado_so_e_consumido_quando_autorizado(self):
		self.como(self.eu, certificado.salvar_emitente, serie_cte=3, ultimo_numero_cte=41)
		adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Rejeitada")
		self.assertIn("746", nota.motivo_situacao)
		cte = self.documento(nota, "CT-e")
		self.assertEqual((cte.serie, cte.numero, cte.situacao), (3, 42, "Rejeitado"))
		self.assertEqual(self.emitente().ultimo_numero_cte, 41)
		self.assertFalse([d for d in nota.documentos if d.tipo == "MDF-e"])

		outra = self.emitir_e_processar(self.nova_nota())  # outra Nota não pega o número reservado
		self.assertEqual(self.documento(outra, "CT-e").numero, 43)
		self.encerrada(outra.name)

		nota = self.emitir_e_processar(nota.name)  # corrigida, emite de novo com o mesmo número
		self.assertEqual((nota.situacao, self.documento(nota, "CT-e").numero), ("Autorizada", 42))
		self.assertEqual(self.emitente().ultimo_numero_cte, 43)

	def test_mdfe_rejeitado_deixa_so_o_cte_autorizado(self):
		adaptadores.escolher_resposta("autorizador_mdfe", "Rejeição 611")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Só CT-e autorizado")
		self.assertEqual(self.documento(nota, "CT-e").situacao, "Autorizado")
		nota = self.emitir_e_processar(nota.name)
		self.assertEqual(nota.situacao, "Autorizada")
		self.assertEqual(len(nota.documentos), 2)

	def test_tac_cnpj_que_informa_o_rntrc_do_cpf_ve_o_aviso_antes_de_emitir(self):
		# #54, revisão de 24/12/2026: o app pergunta se o RNTRC é o do CNPJ e só avisa, sem consultar a ANTT.
		self.como(self.eu, cadastro.salvar_caminhoneiro, rntrc_do_cnpj="Não")
		nota = self.nova_nota()

		lida = self.como(self.eu, emissao.ler, nota)
		self.assertIn("RNTRC da sua empresa", lida["rntrc_aviso"])
		self.assertIn("arrendamento", lida["rntrc_aviso"])
		self.assertEqual(lida["situacao"], "Pronta para emitir")  # aviso, não pendência

		self.como(self.eu, cadastro.salvar_caminhoneiro, rntrc_do_cnpj="Sim")
		frappe.db.commit()  # nosemgrep
		self.assertIsNone(self.como(self.eu, emissao.ler, nota)["rntrc_aviso"])

	def test_tabela_da_antt_com_o_rntrc_de_um_cpf_avisa_na_nota_mesmo_com_sim(self):
		# #54, decisão de 24/12/2026: a Nota usa a mesma conferência da tela Documentos.
		self.como(self.eu, cadastro.salvar_caminhoneiro, rntrc_do_cnpj="Sim")
		rntrc = frappe.db.get_value("Caminhoneiro", self.como(self.eu, emissao._meu_caminhoneiro), "rntrc")
		linha = frappe.get_doc({"doctype": "RNTRC da ANTT", "rntrc": rntrc, "documento": "515.***.***-72", "situacao": "ATIVO"}).insert()
		self.addCleanup(frappe.db.delete, "RNTRC da ANTT", {"name": linha.name})
		frappe.db.commit()  # nosemgrep

		lida = self.como(self.eu, emissao.ler, self.nova_nota())
		self.assertIn("Pela tabela da ANTT", lida["rntrc_aviso"])
		self.assertEqual(lida["situacao"], "Pronta para emitir")  # aviso, não pendência

	def test_caminhao_so_no_cpf_do_tac_cnpj_explica_o_arrendamento(self):
		self.como(self.eu, cadastro.salvar_caminhoneiro, rntrc_do_cnpj="Sim")
		tracao = frappe.get_doc("Veiculo", {"placa": "ABC1D23", "caminhoneiro": self.como(self.eu, emissao._meu_caminhoneiro)})
		self.como(
			self.eu, cadastro.salvar_veiculo, nome=tracao.name, proprietario_sou_eu=0, proprietario_nome="ZE DA ESTRADA",
			proprietario_documento=self.eu.cpf,
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep

		aviso = self.como(self.eu, emissao.ler, self.nova_nota())["rntrc_aviso"]
		self.assertIn("ABC1D23 está no seu CPF", aviso)
		self.assertIn("arrendamento registrado no RNTRC", aviso)

	def test_o_app_manda_os_checks_como_texto_e_a_nota_sem_subcontratacao_nao_pede_tomador(self):
		lida = self.como(self.eu, emissao.ler, self.nova_nota(subcontratacao="0", ciot_digitado="0"))

		self.assertEqual(lida["situacao"], "Pronta para emitir", lida["pendencias"])
		self.assertEqual(lida["toma"], "0")

	def test_faltando_ciot_seguro_pagamento_ou_cep_o_app_pede_antes_de_enviar(self):
		nota = self.nova_nota(ciot=None, seguradora=None, pagamento_pix=None, cep_descarga=None)

		lida = self.como(self.eu, emissao.ler, nota)
		self.assertEqual(lida["situacao"], "Rascunho")
		pendencias = " ".join(lida["pendencias"])
		for texto in ("CIOT", "seguro", "pagamento", "CEP"):
			self.assertIn(texto, pendencias)
		with self.assertRaisesRegex(frappe.ValidationError, "CIOT"):
			self.emitir(nota)
		self.enfileirar.assert_not_called()
		# Cada erro diz o campo em que a tela marca, com o mesmo texto da pendência.
		com_erro = {e["campo"]: e["texto"] for e in lida["campos_com_erro"]}
		self.assertLessEqual({"ciot", "seguradora", "cep_descarga"}, set(com_erro))
		self.assertLessEqual(set(com_erro.values()), set(lida["pendencias"]))
		self.assertTrue(all(type(p) is str for p in lida["pendencias"]))

	def test_texto_maior_que_o_leiaute_e_pendencia_no_campo_e_no_limite_a_nota_sai(self):
		# O CT-e e o MDF-e aceitam até 60 letras nestes campos. O app não corta sozinho: avisa e marca onde encurtar.
		longo = "PRODUTO FICTICIO COM NOME COMPRIDO DEMAIS PARA O CT-E E MDF-E"  # 61 letras
		self.assertEqual(len(longo), 61)
		dados = nota_completa(produto=longo, pagamento_nome=longo)
		dados["participantes"][0].update(nome=longo, bairro=longo)
		nota = self.como(self.eu, emissao.salvar, **dados)["name"]

		lida = self.como(self.eu, emissao.ler, nota)
		self.assertEqual(lida["situacao"], "Rascunho")
		com_erro = {e["campo"]: e["texto"] for e in lida["campos_com_erro"]}
		self.assertEqual(set(com_erro), {"produto", "pagamento_nome", "remetente.nome", "remetente.bairro"})
		self.assertIn("60 letras", com_erro["produto"])
		with self.assertRaisesRegex(frappe.ValidationError, "60 letras"):
			self.emitir(nota)
		self.enfileirar.assert_not_called()

		dados = nota_completa(produto=longo[:60], pagamento_nome=f"  {longo[:30]}   {longo[30:58]} ")  # o espaço a mais não conta
		dados["participantes"][0].update(nome=longo[:60], bairro=longo[:60])
		self.como(self.eu, emissao.salvar, nota=nota, **dados)
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(nota)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)

	def test_banco_fora_do_leiaute_e_pendencia_e_a_agencia_so_conta_sem_pix(self):
		# O MDF-e pede de 3 a 5 números no banco. Sem o aviso, o CT-e sairia e o MDF-e não.
		nota = self.nova_nota(pagamento_pix="", pagamento_banco="1", pagamento_agencia="1234-5")
		self.assertEqual([e["campo"] for e in self.como(self.eu, emissao.ler, nota)["campos_com_erro"]], ["pagamento_banco"])
		lida = self.como(self.eu, emissao.salvar, nota=nota, pagamento_banco="001", pagamento_agencia="AGENCIA CENTRO")
		self.assertEqual([e["campo"] for e in lida["campos_com_erro"]], ["pagamento_agencia"])
		lida = self.como(self.eu, emissao.salvar, nota=nota, pagamento_pix="ze.ficticio@exemplo.com")  # com PIX, ela não vai no XML
		self.assertEqual(lida["pendencias"], [])

	def test_aspa_e_traco_do_teclado_do_celular_nao_barram_a_nota(self):
		nota = self.nova_nota(produto="CAIXA D\u2019AGUA \u201cFICTICIA\u201d \u2013 AZUL")
		nota = self.emitir_e_processar(nota)
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertIn("CAIXA D'AGUA \"FICTICIA\" - AZUL", self.baixar_pelo_http(nota.name, "CT-e").get_data(as_text=True))

	def test_nome_comprido_no_cadastro_diz_onde_encurtar_e_a_nota_pega_o_corrigido(self):
		longo = "JOSE FICTICIO DOS SANTOS PEREIRA DE ALBUQUERQUE CAVALCANTI NETO"
		self.assertGreater(len(longo), 60)
		self.como(self.eu, cadastro.salvar_caminhoneiro, nome=longo)
		nota = self.nova_nota()
		self.assertIn("o nome do condutor com até 60 letras, no cadastro", self.como(self.eu, emissao.ler, nota)["pendencias"])

		self.como(self.eu, cadastro.salvar_caminhoneiro, nome=longo[:30])
		lida = self.como(self.eu, emissao.salvar, nota=nota)
		self.assertEqual((lida["pendencias"], lida["condutor_nome"]), ([], longo[:30]))

	def test_endereco_do_emitente_e_dono_do_caminhao_compridos_sao_pedidos_antes_de_emitir(self):
		longo = "RODOVIA FICTICIA DOS BANDEIRANTES DO PLANALTO CENTRAL SENTIDO NORTE"
		nota = self.nova_nota()
		self.emitente().db_set("logradouro", longo)
		tracao = frappe.db.get_value("Nota", nota, "veiculo")
		frappe.db.set_value("Veiculo", tracao, {
			"proprietario_sou_eu": 0, "proprietario_nome": longo, "proprietario_documento": "11144477735", "proprietario_rntrc": "87654321",
		})  # fmt: skip
		frappe.db.commit()  # nosemgrep

		pendencias = self.como(self.eu, emissao.ler, nota)["pendencias"]
		self.assertIn("a rua do emitente com até 60 letras, em Eu, Dados do emitente", pendencias)
		self.assertIn("o nome do dono do veículo ABC1D23 com até 60 letras, no cadastro", pendencias)

	def test_o_erro_na_parte_e_na_entrega_diz_qual_delas(self):
		dados = nota_completa()
		dados["participantes"] = [{**p, "documento": "123"} if p["papel"] == "Destinatário" else p for p in dados["participantes"]]
		nota = self.como(self.eu, emissao.salvar, **dados)["name"]
		campos = {e["campo"] for e in self.como(self.eu, emissao.ler, nota)["campos_com_erro"]}
		self.assertIn("destinatario.documento", campos)
		self.assertNotIn("remetente.documento", campos)

	def test_documento_com_digito_errado_segura_a_emissao_e_diz_o_campo(self):
		# Os quatorze números estão lá, mas a SEFAZ confere o módulo 11 de cada um (MOC do CT-e, G114 a G149; do MDF-e, F56, F101...).
		errado = "33444555000172"
		partes = nota_completa()["participantes"]
		campos = {
			"remetente.documento": {"participantes": [{**partes[0], "documento": errado}, partes[1]]},
			"destinatario.documento": {"participantes": [partes[0], {**partes[1], "documento": "52998224726"}]},
			"tomador.documento": {"toma": "4", "participantes": [*partes, {**partes[0], "papel": "Tomador", "documento": errado}]},
			**{c: {c: errado} for c in ("ciot_documento", "pagamento_documento", "seguradora_cnpj", "seguro_documento")},
			"vale_pedagio_pagador": {
				"vale_pedagio_fornecedor": "33444555000181", "vale_pedagio_comprovante": "123", "vale_pedagio_valor": 10,
				"vale_pedagio_pagador": errado,
			},
		}  # fmt: skip
		for campo, mudanca in campos.items():
			with self.subTest(campo=campo):
				nota = self.como(self.eu, emissao.salvar, **nota_completa(**mudanca))["name"]
				lida = self.como(self.eu, emissao.ler, nota)
				self.assertEqual(lida["situacao"], "Rascunho")
				self.assertIn(campo, {e["campo"] for e in lida["campos_com_erro"]})
				with self.assertRaisesRegex(frappe.ValidationError, "não bate|confira os números"):
					self.emitir(nota)
		textos = str(self.como(self.eu, emissao.ler, nota)["pendencias"])
		self.assertNotIn("não bate", textos)  # o vale-pedágio tem o texto dele

	def test_o_que_a_sefaz_recusaria_na_carga_e_no_frete_vira_pendencia(self):
		# MOC do CT-e: G040 (843, chave da NF-e), G040a (930, mais de 6 meses), G046 (650, teto do frete).
		def pendencias(**mudanca):
			nome = self.como(self.eu, emissao.salvar, **nota_completa(**mudanca))["name"]
			return str(frappe.get_doc("Nota", nome).pendencias())

		certa = "52261233444555000181550010000012371000012376"
		self.assertIn("um dos números está errado", pendencias(nfes=[{"chave": certa[:-1] + "5"}]))
		self.assertIn("9.999.999,99", pendencias(valor_frete=10_000_000))
		self.assertIn("quem paga o frete", pendencias(toma="2"))  # G020 (462): o recebedor não vai nesta Nota
		velha = "5226013344455500018155001000001237100001237"
		velha += dfe.digito(velha)
		self.assertNotIn("6 meses", pendencias(nfes=[{"chave": velha}]))  # no Simulado a carga é inventada
		doc = frappe.get_doc("Nota", self.nova_nota(nfes=[{"chave": velha}]))
		with patch("rota.emissor.dfe.meses_da_chave", return_value=7), patch.object(adaptadores, "ambiente", return_value="Produção"):
			self.assertIn("até 6 meses", str(doc.pendencias()))
			# A idade conta na autorização do CT-e: depois dela, a NF-e não prende a averbação que chega tarde.
			doc.append("documentos", {"tipo": "CT-e", "situacao": "Autorizado"})
			self.assertNotIn("até 6 meses", str(doc.pendencias()))
		doc.set("nfes", [{"chave": certa}] * 2001)  # G038 (601), sem gravar as 2001 linhas
		self.assertIn("2.000", str(doc.pendencias()))

	def test_mdfe_aberto_que_faria_a_sefaz_recusar_segura_antes_do_cte(self):
		# MOC do MDF-e: F85 (611, mesma placa e estado de descarga), F88 (662, sentido oposto), F87 (462, 5 dias), F86 (686, 30 dias).
		aberta = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(aberta.situacao, "Autorizada", aberta.motivo_situacao)
		mg, sp, ba = nota_completa(), endereco("3509502", "Campinas", "SP", "13010000"), endereco("2927408", "Salvador", "BA", "40000000")
		volta = {
			**{f"origem_{c}": mg[f"destino_{c}"] for c in ("cod_mun", "municipio", "uf")},
			**{f"destino_{c}": mg[f"origem_{c}"] for c in ("cod_mun", "municipio", "uf")},
		}
		para = lambda e: {"destino_cod_mun": e["cod_mun"], "destino_municipio": e["municipio"], "destino_uf": e["uf"]}

		def presa(dias=0, **mudancas):
			autorizado = {"parent": aberta.name, "tipo": "MDF-e"}
			frappe.db.set_value("Documento da Nota", autorizado, "autorizado_em", now_datetime() - timedelta(days=dias))
			return "a viagem de Goiânia para Uberlândia" in str(frappe.get_doc("Nota", self.nova_nota(**mudancas)).pendencias())

		self.assertTrue(presa())
		self.assertTrue(presa(**volta))
		self.assertFalse(presa(4, **para(sp)))
		self.assertTrue(presa(6, **para(sp)))
		frappe.db.set_value("Nota", aberta.name, "percurso", "MG,ES,RJ")
		self.assertFalse(presa(6, **para(ba)))
		self.assertTrue(presa(31, **para(ba)))
		self.assertTrue(presa())
		frappe.db.set_value("Veiculo", aberta.veiculo, "placa", "ZZZ9Z99")  # trocou de caminhão: a SEFAZ compara a placa do MDF-e
		self.assertFalse(presa())
		frappe.db.set_value("Documento da Nota", {"parent": aberta.name, "tipo": "MDF-e"}, "situacao", "Encerrado")
		self.assertFalse(presa(31))

	def test_mdfe_parado_ha_quase_um_dia_sai_com_hora_nova_e_o_mesmo_numero(self):
		# MOC do MDF-e, F80 (228): emissão com mais de 24 horas é recusada.
		adaptadores.escolher_resposta("autorizador_mdfe", rejeicoes.FORA_DO_AR)
		frappe.db.commit()  # nosemgrep
		nota = self.emitir_e_processar(self.nova_nota())
		antes = self.documento(nota, "MDF-e")
		self.assertEqual(antes.situacao, "Enviado")
		adaptadores.escolher_resposta("autorizador_mdfe", "Autorizar")
		frappe.db.set_value("Documento da Nota", antes.name, "emissao", now_datetime() - timedelta(hours=21))
		frappe.db.commit()  # nosemgrep
		self.como(self.eu, emissao.processar, nota.name)
		depois = self.documento(frappe.get_doc("Nota", nota.name), "MDF-e")
		self.assertEqual((depois.situacao, depois.numero), ("Autorizado", antes.numero))
		self.assertGreater(depois.emissao, now_datetime() - timedelta(hours=1))
		self.assertIn(f"<dhEmi>{depois.emissao:%Y-%m-%dT%H:%M}", depois.xml)

	def test_cte_parado_so_ganha_hora_nova_perto_das_168_horas(self):
		# MOC do CT-e, G103 (228): a SEFAZ aceita até 168 horas, então o prazo do MDF-e não vale para ele.
		for horas, hora_nova in ((21, False), (161, True)):
			adaptadores.escolher_resposta("autorizador_cte", rejeicoes.FORA_DO_AR)
			frappe.db.commit()  # nosemgrep
			antes = self.documento(self.emitir_e_processar(self.nova_nota()), "CT-e")
			self.assertEqual(antes.situacao, "Enviado")
			adaptadores.escolher_resposta("autorizador_cte", "Autorizar")
			frappe.db.set_value("Documento da Nota", antes.name, "emissao", now_datetime() - timedelta(hours=horas))
			frappe.db.commit()  # nosemgrep
			self.como(self.eu, emissao.processar, antes.parent)
			depois = self.documento(frappe.get_doc("Nota", antes.parent), "CT-e")
			with self.subTest(horas=horas):
				self.assertEqual((depois.situacao, depois.numero), ("Autorizado", antes.numero))
				self.assertEqual(depois.emissao > now_datetime() - timedelta(hours=1), hora_nova)
			self.encerrada(antes.parent)

	def test_o_simulado_recusa_o_segundo_mdfe_aberto_como_a_sefaz(self):
		# MOC do MDF-e, F85 a F88. O app segura antes; aqui é o que o autorizador responderia.
		nota = self.emitir_e_processar(self.nova_nota())
		aberto = self.documento(nota, "MDF-e")
		raiz = etree.fromstring(aberto.xml.encode())
		raiz[0].set("Id", "MDFe" + "0" * 44)  # outro MDF-e, com a mesma placa

		def codigos(dias=0, inverte=False):
			frappe.db.set_value("Documento da Nota", aberto.name, "autorizado_em", now_datetime() - timedelta(days=dias))
			novo = copy.deepcopy(raiz)
			if inverte:
				de, para = novo.find(".//{*}UFIni"), novo.find(".//{*}UFFim")
				de.text, para.text = para.text, de.text
			return list(recusas._outro_aberto(recusas._Doc(novo)))

		self.assertEqual((codigos(), codigos(inverte=True)), (["611"], ["662"]))
		self.assertEqual((codigos(dias=6), codigos(dias=31)), (["611", "462"], ["686", "611", "462"]))
		self.assertEqual((codigos(dias=4.95), codigos(dias=29.95)), (["611"], ["611", "462"]))  # no servidor em UTC, também
		self.encerrada(nota.name)
		self.assertEqual(codigos(dias=31), [])

	def test_sem_o_ncm_o_mdfe_de_um_documento_so_nao_sai(self):
		pendencias = str(frappe.get_doc("Nota", self.nova_nota(ncm="")).pendencias())
		self.assertIn("o NCM da carga, com 8 números", pendencias)  # MOC do MDF-e, F55a (301)

	def test_isento_vai_escrito_como_a_sefaz_quer(self):
		dados = nota_completa()
		dados["participantes"][0]["ie"], dados["participantes"][1]["ie"] = " Isenta ", "001.234.567/0053"
		doc = frappe.get_doc("Nota", self.como(self.eu, emissao.salvar, **dados)["name"])
		self.assertEqual([p.ie for p in doc.participantes], ["ISENTO", "0012345670053"])

	def test_inscricao_estadual_que_nao_fecha_avisa_e_nao_trava(self):
		certa = self.como(self.eu, emissao.ler, self.como(self.eu, emissao.salvar, **nota_completa())["name"])
		self.assertEqual(certa["ie_avisos"], [])
		dados = nota_completa()
		dados["participantes"][0]["ie"] = "102233445"
		lida = self.como(self.eu, emissao.ler, self.como(self.eu, emissao.salvar, **dados)["name"])
		self.assertEqual(lida["situacao"], "Pronta para emitir")
		self.assertEqual([("remetente (GO)" in a["texto"], "102233445" in a["texto"], a["de"]) for a in lida["ie_avisos"]], [(True, True, "remetente")])

	def test_ncm_fora_da_tabela_oficial_avisa_e_nao_trava(self):
		lida = self.como(self.eu, emissao.ler, self.como(self.eu, emissao.salvar, **{**nota_completa(), "ncm": "99999999"})["name"])
		self.assertEqual(lida["situacao"], "Pronta para emitir")
		self.assertEqual([("99999999" in a["texto"], a["de"]) for a in lida["ie_avisos"]], [(True, None)])

	def test_banco_que_nao_existe_e_pendencia(self):
		nota = self.nova_nota(pagamento_pix="", pagamento_banco="999", pagamento_agencia="1234-5")
		self.assertEqual([e["campo"] for e in self.como(self.eu, emissao.ler, nota)["campos_com_erro"]], ["pagamento_banco"])

	def test_em_branco_quem_paga_e_o_tomador_e_o_pix_vem_do_cadastro(self):
		nota = self.nova_nota(toma="3", pagamento_nome=None, pagamento_documento=None, pagamento_pix=None)
		caminhoneiro = frappe.db.get_value("Nota", nota, "caminhoneiro")
		frappe.db.set_value("Caminhoneiro", caminhoneiro, "pix", "pix-ficticio@exemplo.test")
		frappe.db.commit()  # nosemgrep
		try:
			lida = self.como(self.eu, emissao.salvar, nota=nota)
		finally:
			frappe.db.set_value("Caminhoneiro", caminhoneiro, "pix", None)
			frappe.db.commit()  # nosemgrep
		self.assertEqual((lida["pagamento_nome"], lida["pagamento_documento"]), ("DESTINATARIO FICTICIO", "44555666000181"))
		self.assertEqual(lida["pagamento_pix"], "pix-ficticio@exemplo.test")

	def test_trocar_o_pix_do_cadastro_troca_o_das_notas_que_o_copiaram_e_nao_o_digitado(self):
		nota = self.nova_nota()
		caminhoneiro = frappe.db.get_value("Nota", nota, "caminhoneiro")
		sem_conta = dict.fromkeys(("pix", "banco", "agencia"))
		self.addCleanup(lambda: (frappe.db.set_value("Caminhoneiro", caminhoneiro, sem_conta), frappe.db.commit()))  # nosemgrep
		self.como(self.eu, cadastro.salvar_caminhoneiro, pix="antigo@exemplo.test")
		copiou, digitou = self.nova_nota(pagamento_pix=None), self.nova_nota(pagamento_pix="outro@exemplo.test")
		emitida = self.emitir_e_processar(self.nova_nota(pagamento_pix=None))

		self.como(self.eu, cadastro.salvar_caminhoneiro, pix="novo@exemplo.test")

		pix = lambda nome: frappe.db.get_value("Nota", nome, "pagamento_pix")  # noqa: E731
		self.assertEqual([pix(n) for n in (copiou, digitou, emitida.name)], ["novo@exemplo.test", "outro@exemplo.test", "antigo@exemplo.test"])
		copia = self.como(self.eu, emissao.copiar, emitida.name)
		self.assertEqual(pix(copia), "novo@exemplo.test")  # Criar outra igual recebe na conta de hoje

	def test_sem_certificado_ativo_a_nota_nao_emite_e_explica(self):
		nota = self.nova_nota()
		frappe.db.set_value("Certificado", self.emitente().certificado, "situacao", "Revogado")
		frappe.db.commit()  # nosemgrep

		with self.assertRaisesRegex(frappe.ValidationError, "revogado"):
			self.emitir(nota)
		self.enfileirar.assert_not_called()

	def test_cnpj_que_passou_para_outra_conta_nao_assina_a_nota_antiga(self):
		nota = self.nova_nota()
		outro = self.tac_cnpj(com_certificado=False)
		novo_dono = frappe.db.get_value("Pessoa", {"cpf": outro.cpf})
		frappe.db.set_value("Emitente", self.emitente().name, "pessoa", novo_dono)  # o que certificado.py faz (#82 c)
		frappe.db.commit()  # nosemgrep
		self.enfileirar.reset_mock()  # o login do outro enfileirou o contato do User

		with self.assertRaisesRegex(frappe.ValidationError, "passou para outra conta"):
			self.emitir(nota)
		self.enfileirar.assert_not_called()

	def test_sem_certificado_enviado_a_nota_pede_o_a1(self):
		sem = self.tac_cnpj(com_certificado=False)
		lida = self.como(sem, emissao.ler, self.nova_nota(sem))
		self.assertIn("certificado A1", " ".join(lida["pendencias"]))

	def test_aparelho_nao_registrado_nao_emite(self):
		nota = self.nova_nota()
		with self.assertRaises(frappe.PermissionError):
			self.emitir(nota, navegador=Navegador())
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Pronta para emitir")
		self.enfileirar.assert_not_called()

	def test_outro_caminhoneiro_nao_ve_nem_emite_a_nota(self):
		nota = self.nova_nota()
		outro = self.tac_cnpj()
		escondida = frappe.DoesNotExistError
		with self.assertRaises(escondida):
			self.como(outro, emissao.ler, nota)
		with self.assertRaises(escondida):
			self.como(outro, emissao.salvar, nota=nota, produto="Milho")
		with self.assertRaises(escondida):
			self.emitir(nota, ator=outro)
		self.assertEqual(frappe.db.get_value("Nota", nota, "produto"), "Soja em grãos")
		self.assertEqual(self.como(outro, frappe.get_list, "Nota", pluck="name"), [])

	def test_dacte_e_damdfe_em_pdf_com_o_qr_code_do_xml(self):
		nota = self.emitir_e_processar(self.nova_nota())
		for tipo in ("CT-e", "MDF-e"):
			documento = self.documento(nota, tipo)
			self.assertIn(f"?ch{tipo.replace('-', '')}={documento.chave}&tpAmb=2", dacte.qrcode(documento))
			html = dacte.html(nota, documento)
			self.assertIn("<svg", html)
			self.assertIn(adaptadores.MARCA, html)
			if pango():
				self.assertTrue(dacte.pdf(nota, documento).startswith(b"%PDF"))


class TestHoraDaAutorizacao(Emissao):
	def test_o_prazo_conta_da_hora_da_sefaz_e_nao_de_quando_o_app_soube(self):
		"""A resposta se perdeu e a consulta só trouxe o protocolo depois: vale o dhRecbto dele."""
		recebido = datetime.now(dfe.BRASILIA).replace(microsecond=0) - timedelta(minutes=50)
		with patch.object(autorizadores, "_agora", return_value=recebido.isoformat()):
			nota = self.emitir_e_processar(self.nova_nota())
		no_site = recebido.astimezone(ZoneInfo(frappe.utils.get_system_timezone())).replace(tzinfo=None)
		for tipo in ("CT-e", "MDF-e"):
			self.assertEqual(self.documento(nota, tipo).autorizado_em, no_site)

	def test_sem_a_hora_no_protocolo_vale_a_de_agora(self):
		for xml in (None, "<protCTe/>", "<protCTe><infProt><dhRecbto>ontem</dhRecbto></infProt></protCTe>"):
			self.assertAlmostEqual(autorizadores.recebido_em(xml), now_datetime(), delta=timedelta(seconds=5))


class TestNumeroDoDocumento(Emissao):
	def test_quem_leu_antes_da_reserva_do_outro_pega_o_numero_seguinte(self):
		"""Dois jobs do mesmo Emitente: a foto do banco aberta antes não pode esconder o número que o outro acabou de reservar."""
		primeira, segunda = self.nova_nota(), self.nova_nota()
		with self.primary_connection():
			nota = frappe.get_doc("Nota", segunda)  # abre a foto desta conexão
		with self.secondary_connection():
			reservado = emissao._documento(frappe.get_doc("Nota", primeira), "CT-e").numero
		with self.primary_connection():
			self.assertEqual(emissao._documento(nota, "CT-e").numero, reservado + 1)
		frappe.local.db = self._primary_connection  # o secondary_connection do Frappe deixa a segunda no lugar


class TestQuemPagaSemInscricao(Emissao):
	def test_o_indicador_do_tomador_acompanha_a_inscricao_estadual(self):
		"""Regras G022 a G024 do MOC: contribuinte sem IE, ou isento onde o estado não aceita, a SEFAZ recusa (481, 482 e 617)."""
		for ie, uf, esperado in (("102233446", "GO", "1"), ("", "GO", "9"), ("ISENTO", "GO", "9"), ("isento", "PR", "2")):
			doc = frappe.new_doc("Nota").update(nota_completa())
			doc.participantes[0].update({"ie": ie, "uf": uf})
			with self.subTest(ie=ie, uf=uf):
				self.assertEqual(doc.grupos()[0].ind_ie_toma, esperado)
		doc.ind_ie_toma = "9"  # informado: não contribuinte vai com 9 mesmo com inscrição (observação da regra G064)
		doc.participantes[0].ie = "102233446"
		self.assertEqual(doc.grupos()[0].ind_ie_toma, "9")

	def test_a_inscricao_com_letra_pede_correcao_e_nao_some(self):
		"""Apagada em silêncio, quem paga sairia como não contribuinte, com outro CFOP e outro ICMS."""
		dados = nota_completa()
		for digitada, gravada, pede in (("110.042.490.11O", "11004249011O", True), ("102.233.446", "102233446", False), ("não tem", None, False)):
			dados["participantes"][0]["ie"] = digitada
			doc = frappe.get_doc("Nota", self.nova_nota(participantes=dados["participantes"]))
			with self.subTest(ie=digitada):
				self.assertEqual(doc.participantes[0].ie, gravada)
				self.assertEqual("remetente.ie" in str([f.campos for f in doc.pendencias() if hasattr(f, "campos")]), pede)

	def test_o_cte_de_quem_nao_tem_inscricao_sai_com_9(self):
		dados = nota_completa()
		dados["participantes"][0]["ie"] = ""
		nota = self.emitir_e_processar(self.nova_nota(**dados))
		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertIn("<indIEToma>9</indIEToma>", self.documento(nota, "CT-e").xml)


class TestXMLComProtocolo(Emissao):
	"""O XML baixado é o cteProc/mdfeProc: o documento assinado e o protocolo de autorização como vieram
	(Ajuste SINIEF 09/07, cl. 8ª § 9º)."""

	def baixar_xml(self, nota, tipo):
		self.como(self.eu, emissao.baixar, nota, tipo, "xml")
		return frappe.local.response.filecontent

	def conferir_proc(self, nota, tipo):
		documento = self.documento(frappe.get_doc("Nota", nota), tipo)
		xml = self.baixar_xml(nota, tipo)
		leiaute = emissao.TIPOS[tipo]
		validar_xml(xml, leiaute["proc"])  # procCTe_v4.00.xsd ou procMDFe_v3.00.xsd
		raiz = etree.fromstring(xml)
		ns = {"d": leiaute["ns"]}
		self.assertEqual(raiz.xpath(f"d:prot{leiaute['prefixo']}/d:infProt/d:nProt/text()", namespaces=ns), [documento.protocolo])
		self.assertEqual(raiz.xpath(f"d:prot{leiaute['prefixo']}/d:infProt/d:ch{leiaute['prefixo']}/text()", namespaces=ns), [documento.chave])
		# O documento dentro do proc é o mesmo assinado: a assinatura continua valendo.
		pem = frappe.db.get_value("Certificado", self.emitente().certificado, "certificado_pem")
		verificar(etree.tostring(raiz[0]), x509.load_pem_x509_certificate(pem.encode()))
		self.assertEqual(frappe.local.response.filename, f"{tipo.replace('-', '')}-{documento.chave}.xml")
		return raiz

	def test_xml_baixado_e_o_proc_com_o_mesmo_nprot(self):
		nota = self.emitir_e_processar(self.nova_nota()).name
		for tipo in ("CT-e", "MDF-e"):
			raiz = self.conferir_proc(nota, tipo)
			# digVal do protocolo é o DigestValue da assinatura do documento, como no autorizador.
			ns = {"d": emissao.TIPOS[tipo]["ns"], "ds": "http://www.w3.org/2000/09/xmldsig#"}
			self.assertEqual(raiz.xpath("//d:digVal/text()", namespaces=ns), raiz.xpath("//ds:DigestValue/text()", namespaces=ns))

	def test_timeout_e_consulta_pela_chave_guardam_o_protocolo(self):
		adaptadores.escolher_resposta("autorizador_cte", "Sem resposta, mas autorizou")
		frappe.db.commit()  # nosemgrep

		nota = self.emitir_e_processar(self.nova_nota())

		self.assertEqual(nota.situacao, "Autorizada", nota.motivo_situacao)
		self.assertTrue(self.documento(nota, "CT-e").protocolo_xml)  # veio da consulta, não do envio
		self.conferir_proc(nota.name, "CT-e")
		self.assertEqual(frappe.db.get_value("Envio Simulado", self.documento(nota, "CT-e").chave, "envios"), 1)

	def test_sem_o_protocolo_o_clique_avisa_e_o_job_busca_mesmo_com_o_armazenamento_fora(self):
		nota = self.emitir_e_processar(self.nova_nota())
		cte = self.documento(nota, "CT-e")
		# Como ficaram os documentos autorizados antes desta mudança, na Nota e no simulador.
		frappe.db.set_value("Documento da Nota", cte.name, "protocolo_xml", None)
		frappe.db.set_value("Envio Simulado", cte.chave, "protocolo_xml", None)

		resposta = self.baixar_pelo_http(nota.name, "CT-e")
		self.assertEqual(resposta.status_code, 417)
		self.assertIn("ainda est", resposta.get_data(as_text=True))
		self.assertIn("buscando o arquivo", resposta.get_data(as_text=True))

		with patch.object(armazenamento, "guardar", side_effect=frappe.ValidationError("armazenamento fora")):
			guarda.guardar_pendentes()
		frappe.db.rollback()  # o que ficou gravado, ficou antes de o armazenamento falhar
		protocolo, guardado = frappe.db.get_value("Documento da Nota", cte.name, ["protocolo_xml", "guardado_em"])
		self.assertTrue(protocolo)
		self.assertIsNone(guardado)
		self.assertEqual(self.baixar_pelo_http(nota.name, "CT-e").status_code, 200)
		self.conferir_proc(nota.name, "CT-e")

	def test_ler_nao_leva_xml_nem_protocolo(self):
		nota = self.emitir_e_processar(self.nova_nota()).name
		dados = self.como(self.eu, emissao.ler, nota)
		self.assertFalse({"xml", "protocolo_xml"} & set(dados["documentos"][0]))
		cte = dados["documentos"][0]  # o texto do QR do XML assinado, para a tela da Nota mostrar
		self.assertIn(f"chCTe={cte['chave']}", cte["qrcode"])

	def test_a_placa_e_a_do_mdfe_emitido_e_antes_dele_a_do_cadastro(self):
		nota = self.nova_nota()
		self.assertEqual(self.como(self.eu, emissao.ler, nota)["placa"], "ABC1D23")
		self.emitir_e_processar(nota)
		frappe.db.set_value("Veiculo", frappe.db.get_value("Nota", nota, "veiculo"), "placa", "XYZ9A87")  # corrigida depois
		frappe.db.commit()  # nosemgrep
		self.assertEqual(self.como(self.eu, emissao.ler, nota)["placa"], "ABC1D23")
		lista = {n["name"]: n for n in self.como(self.eu, notas.listar)["notas"]}
		self.assertEqual(lista[nota]["placa"], "ABC1D23")
		self.assertNotIn("xml", str(lista[nota]).lower().replace("xmls", ""))
		self.assertEqual(self.como(self.eu, emissao.ler, self.nova_nota())["placa"], "XYZ9A87")

	# --- criar outra igual ---

	DA_VIAGEM = (
		"ciot", "ciot_documento", "ciot_placa", "averbacao", "vale_pedagio_fornecedor", "vale_pedagio_comprovante",
		"vale_pedagio_valor", "viagem_inicio", "viagem_fim", "id_local", "cte_transportadora", "motivo_situacao",
		"motivo_codigo", "motivo_cstat", "trava_legal", "enviado_motorista_em",
	)  # fmt: skip

	def test_copiar_leva_o_que_se_repete_e_nada_daquela_viagem(self):
		nota = self.emitir_e_processar(self.nova_nota())
		self.assertEqual(nota.situacao, "Autorizada")
		nome = self.como(self.eu, emissao.copiar, nota.name)

		self.assertIsInstance(nome, str)
		copia = frappe.get_doc("Nota", nome)
		self.assertNotEqual(copia.name, nota.name)
		self.assertEqual((copia.situacao, copia.caminhoneiro, copia.owner), ("Rascunho", nota.caminhoneiro, self.eu.usuario))
		for campo in ("origem_cod_mun", "destino_cod_mun", "produto", "ncm", "valor_carga", "peso", "valor_frete", "distancia_km",
					  "seguradora", "apolice", "pagamento_pix", "veiculo", "toma"):  # fmt: skip
			self.assertTrue(nota.get(campo) is not None, campo)
			self.assertEqual(copia.get(campo), nota.get(campo), campo)
		self.assertEqual([(p.papel, p.documento, p.nome) for p in copia.participantes], [(p.papel, p.documento, p.nome) for p in nota.participantes])
		for campo in self.DA_VIAGEM:
			self.assertFalse(copia.get(campo), campo)
		self.assertEqual((copia.nfes, copia.documentos, copia.eventos), ([], [], []))

	def test_quem_gerou_o_ciot_ja_vem_com_quem_paga_o_frete_e_respeita_o_digitado(self):
		nota = self.nova_nota(ciot_documento=None, pagamento_nome=None, pagamento_documento=None)
		doc = frappe.get_doc("Nota", nota)
		self.assertEqual(doc.ciot_documento, doc.pagador()[1])
		self.assertEqual(self.como(self.eu, emissao.ler, nota)["pendencias"], [])

		self.como(self.eu, emissao.salvar, nota=nota, pagamento_nome="OUTRO PAGADOR", pagamento_documento="55666777000181")
		self.assertEqual(frappe.db.get_value("Nota", nota, "ciot_documento"), "55666777000181")  # acompanha quem paga

		self.como(self.eu, emissao.salvar, nota=nota, ciot_documento="33444555000181")
		self.como(self.eu, emissao.salvar, nota=nota, pagamento_documento="11222333000181")
		self.assertEqual(frappe.db.get_value("Nota", nota, "ciot_documento"), "33444555000181")  # o digitado fica

	def test_trocar_quem_paga_o_frete_troca_o_pagador_sugerido_e_respeita_o_digitado(self):
		sem = {"pagamento_nome": None, "pagamento_documento": None}
		nota = self.nova_nota(toma="0", **sem)
		self.assertEqual(frappe.db.get_value("Nota", nota, "pagamento_documento"), "33444555000181")
		# A tela devolve o formulário inteiro, com o pagador que o app sugeriu.
		volta = {"pagamento_nome": "REMETENTE FICTICIO", "pagamento_documento": "33444555000181"}
		self.como(self.eu, emissao.salvar, nota=nota, toma="3", **volta)
		self.assertEqual(
			frappe.db.get_value("Nota", nota, ["pagamento_nome", "pagamento_documento"]), ("DESTINATARIO FICTICIO", "44555666000181")
		)
		self.como(self.eu, emissao.salvar, nota=nota, pagamento_nome="OUTRO PAGADOR", pagamento_documento="55666777000181")
		self.como(self.eu, emissao.salvar, nota=nota, toma="0")
		self.assertEqual(frappe.db.get_value("Nota", nota, "pagamento_nome"), "OUTRO PAGADOR")

	def test_mudar_o_destino_refaz_o_percurso_sugerido_e_respeita_o_digitado(self):
		sao_paulo = {"origem_cod_mun": None, "origem_municipio": "São Paulo", "origem_uf": "SP"}
		salvador = {"destino_cod_mun": None, "destino_municipio": "Salvador", "destino_uf": "BA"}
		rio = {"destino_cod_mun": None, "destino_municipio": "Rio de Janeiro", "destino_uf": "RJ"}
		nota = self.nova_nota(**sao_paulo, **salvador)
		self.assertEqual(frappe.db.get_value("Nota", nota, "percurso"), "MG")
		self.como(self.eu, emissao.salvar, nota=nota, percurso="MG", **rio)
		self.assertFalse(frappe.db.get_value("Nota", nota, "percurso"))  # SP e RJ fazem divisa
		self.como(self.eu, emissao.salvar, nota=nota, percurso="RJ, ES", **salvador)
		self.como(self.eu, emissao.salvar, nota=nota, destino_cod_mun=None, destino_municipio="Aracaju", destino_uf="SE")
		self.assertEqual(frappe.db.get_value("Nota", nota, "percurso"), "RJ, ES")

	def test_a_cidade_da_danfe_fica_com_o_nome_oficial(self):
		da_danfe = {"destino_municipio": "BELO HORIZONTE", "destino_uf": "MG"}
		nota = self.nova_nota(**da_danfe, destino_cod_mun=None)
		self.assertEqual(frappe.db.get_value("Nota", nota, "destino_municipio"), "Belo Horizonte")
		self.como(self.eu, emissao.salvar, nota=nota, **da_danfe)  # a tela manda de novo o que leu, já com o código guardado
		self.assertEqual(frappe.db.get_value("Nota", nota, ["destino_municipio", "destino_cod_mun"]), ("Belo Horizonte", "3106200"))

	def test_copiar_a_nota_de_outra_pessoa_e_negado(self):
		nota, outra = self.nova_nota(), self.tac_cnpj()
		antes = frappe.db.count("Nota")
		with self.assertRaises(frappe.DoesNotExistError):  # a de outra pessoa responde como a que não existe
			self.como(outra, emissao.copiar, nota)
		self.assertEqual(frappe.db.count("Nota"), antes)
