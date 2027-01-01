"""Cheguei e Liberado (#100), como as pessoas logadas dos dois lados.

MariaDB de verdade. As Paradas são as de test_publicar_carga: Goiânia em (-16.68, -49.26) e São Paulo em (-23.55, -46.63).
"""

import base64
import hashlib
import io
from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import add_to_date, get_datetime, get_url, now_datetime
from PIL import Image

from rota.emissor import emissao
from rota.emissor.test_emissao import nota_completa
from rota.frete import complementar, contratacao, nota as notas, ponto, viagem
from rota.frete.test_agenda import ComAgenda
from rota.frete.test_ciot import ComFrete
from rota.frete.test_entrar_no_frete import DO_FRETE
from rota.frete.test_ponto import DE_GOIANIA, VERSAO, ceps_gz
from rota.nucleo import produtor

COLETA = {"latitude": -16.68, "longitude": -49.26, "precisao": 12, "simulada": False}
ENTREGA = {"latitude": -23.55, "longitude": -46.63, "precisao": 12, "simulada": False}
A_1_KM = {**COLETA, "latitude": -16.689}  # 0,009 grau de latitude: 1.002 m ao sul


def jpeg(cor="red"):
	"""Com EXIF, como a da câmera do celular."""
	exif = Image.Exif()
	exif[0x010F] = "Camera Ficticia"
	saida = io.BytesIO()
	Image.new("RGB", (64, 48), cor).save(saida, "JPEG", exif=exif)
	return saida.getvalue()


def relogios(atras=0):
	"""O registro feito há `atras` minutos, no mesmo uso do app: o aparelho e o corrido andam juntos."""
	agora = now_datetime().timestamp() * 1000
	return {
		"registro": {"relogio": agora - atras * 60_000, "corrido": 0, "execucao": "a"},
		"envio": {"relogio": agora, "corrido": atras * 60_000, "execucao": "a"},
	}


def onde_aparece(*valores):
	"""Os DocTypes do Frete, e as versões deles, em que algum destes valores está gravado."""
	achou = set()
	doctypes = frappe.get_all("DocType", {"module": "Frete", "issingle": 0}, pluck="name")
	for doctype in doctypes:
		for linha in frappe.db.sql(f"select * from `tab{doctype}`", as_dict=True):
			achou |= {f"{doctype}.{c}" for c, x in linha.items() if isinstance(x, str) and any(y in x for y in valores)}
	for x in frappe.get_all("Version", {"ref_doctype": ["in", doctypes]}, ["ref_doctype", "data"]):
		achou |= {f"Version de {x.ref_doctype}"} if any(y in x.data for y in valores) else set()
	return achou


class ComViagem(ComFrete):
	"""Uma Viagem Atribuída ao Caminhoneiro, com CIOT e Vale-Pedágio; os próximos tickets usam também."""

	def iniciar(self, ciot=True, pedagio=True, carga=None):
		frete = self.aceitar(carga or self.imediato())["name"]
		if ciot:
			self.registrar(frete)
		if pedagio:
			self.pedagio(frete)
		self.limpar_emails()
		return self.ver(frete)

	def ver(self, frete, ator=None):
		return self.como(ator or self.eu, viagem.abrir, frete)["viagem"]

	def enviar(self, v, i=0, tipo="Chegada", ator=None, posicao=COLETA, atras=0, id_local=None, **dados):
		foto = dados.pop("imagem", None) or jpeg()
		corpo = {
			"foto": base64.b64encode(foto).decode(), "foto_hash": hashlib.sha256(foto).hexdigest(), "relogios": relogios(atras),
			"id_local": id_local or frappe.generate_hash(), **dados,
		}  # fmt: skip
		return self.como(ator or self.eu, viagem.registrar, v["name"], v["paradas"][i]["parada"], tipo, posicao=posicao, **corpo)["viagem"]

	def registros(self, v):
		return frappe.get_all("Registro da Parada", {"viagem": v["name"]}, ["*"], order_by="creation")

	def avisos_do_frete(self, ator=None):
		return frappe.get_all("E-mail Simulado", {"destino": (ator or self.empresa).email, **DO_FRETE}, ["assunto", "texto"], order_by="creation")

	def carregar(self, v=None):
		"""Cheguei e Liberado na coleta: a Nota fica pronta (#101)."""
		v = self.enviar(v or self.iniciar())
		return self.enviar(v, tipo="Saída")

	def completar(self, v, ator=None, **mudancas):
		"""O que a contratação não sabe, como a pessoa informa na tela da Nota."""
		completa, documento = nota_completa(), produtor.documento(self.empresa.empresa)
		remetente, destinatario = completa["participantes"]
		campos = {
			**{c: completa[c] for c in ("nfes", "valor_carga", "seguradora", "seguradora_cnpj", "apolice", "averbacao")},
			"participantes": [{**remetente, "documento": documento}, destinatario], "pagamento_pix": "ze@exemplo.com", "percurso": "MG",
			"origem_cod_mun": "5208707", "destino_cod_mun": "3550308", **mudancas,
		}  # fmt: skip
		nota = frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		salva = self.como(ator or self.eu, emissao.salvar, nota=nota, **campos)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da requisição
		return salva

	def autorizar(self, v, ator=None, **mudancas):
		"""Quem emite completa a Nota e toca em Emitir; o worker fala com o autorizador simulado e a fila entrega os avisos."""
		nota = self.completar(v, ator, **mudancas)
		self.assertEqual(nota["pendencias"], [])
		self.emitir(nota["name"], ator)
		self.como(ator or self.eu, emissao.processar, nota["name"])
		self.entregar_avisos()
		return self.ver(v["frete"], ator)

	def entregar_avisos(self):
		"""O que o worker faria com os avisos do Emissor até aqui, na ordem."""
		pedidos = [c for c in self.enfileirar.call_args_list if c.args and c.args[0] in (notas.reler, complementar.reler)]
		self.enfileirar.reset_mock()
		for c in pedidos:
			c.args[0](c.kwargs["referencia"])

	def seguir(self, v, ator=None, **dados):
		return self.como(ator or self.eu, viagem.iniciar_trajeto, v["name"], **dados)["viagem"]

	def ate_o_fim(self, v):
		v = self.seguir(self.autorizar(self.carregar(v)))
		v = self.canhoto(self.enviar(v, 1, posicao=ENTREGA))
		return self.enviar(v, 1, "Saída", posicao=ENTREGA)

	def canhoto(self, v, **dados):
		"""O comprovante de quem não tem Recebedor no app (#102)."""
		return self.enviar(v, 1, "Canhoto", **{"posicao": ENTREGA, "nome": "Maria da Doca", "cpf_inicio": "123", **dados})


class TestSaida(ComViagem):
	def test_a_viagem_nasce_atribuida_e_so_sai_para_a_coleta_com_o_ciot(self):
		v = self.iniciar(ciot=False)
		self.assertEqual((v["situacao"], v["dirijo"], v["faltam"]), ("Atribuída", True, ["CIOT"]))
		self.assertEqual([(p["tipo"], p["situacao"]) for p in v["paradas"]], [("Coleta", "Pendente"), ("Entrega", "Pendente")])
		for tentar in (lambda: self.como(self.eu, viagem.sair, v["name"]), lambda: self.enviar(v)):
			with self.assertRaisesRegex(frappe.ValidationError, "Fale com ela|Empresa"):
				tentar()
			frappe.db.rollback()
		self.assertEqual((self.situacao("Viagem", v["name"]), self.registros(v)), ("Atribuída", []))
		self.registrar(v["frete"])
		for _vez in range(2):  # o segundo toque não muda nada
			self.assertEqual(self.como(self.eu, viagem.sair, v["name"])["viagem"]["situacao"], "A caminho da coleta")
		self.assertEqual(self.situacao("Frete", v["frete"]), "Em execução")

	def test_a_da_transportadora_nasce_a_atribuir_e_ninguem_registra_ate_haver_motorista(self):
		gestor = self.transportadora(1)
		frete = self.aceitar(self.imediato(), gestor)["name"]
		v = self.ver(frete, gestor)
		self.assertEqual((v["situacao"], v["dirijo"]), ("A atribuir", False))
		with self.assertRaises(frappe.PermissionError):
			self.enviar(v, ator=gestor)

	def test_sem_dizer_o_frete_abre_a_viagem_em_andamento_ou_a_proxima(self):
		self.assertIsNone(self.como(self.eu, viagem.abrir)["viagem"])
		v = self.iniciar()
		self.assertEqual(self.como(self.eu, viagem.abrir)["viagem"]["name"], v["name"])
		self.assertIsNone(self.como(self.empresa, viagem.abrir)["viagem"])


class TestRegistro(ComViagem):
	def test_cheguei_e_liberado_nas_duas_paradas_ate_entregue(self):
		v = self.iniciar()
		situacoes = []
		for i, tipo, posicao in ((0, "Chegada", COLETA), (0, "Saída", COLETA), (1, "Chegada", ENTREGA), (1, "Saída", ENTREGA)):
			if (i, tipo) == (1, "Chegada"):
				v = self.seguir(self.autorizar(v))
				self.assertEqual(v["situacao"], "Em trânsito")
			if (i, tipo) == (1, "Saída"):
				v = self.canhoto(v)
			v = self.enviar(v, i, tipo, posicao=posicao)
			situacoes.append((v["situacao"], v["paradas"][i]["situacao"]))
		self.assertEqual(situacoes, [("Na coleta", "Chegou"), ("Carregado", "Concluída"), ("Na entrega", "Chegou"), ("Entregue", "Concluída")])
		self.assertTrue(frappe.db.get_value("Viagem", v["name"], "entregue_em"))
		self.assertEqual([e.assunto for e in self.avisos_do_frete()], [
			"O caminhão chegou à coleta", "Caminhão liberado na coleta", "Documentos autorizados", "O caminhão chegou à entrega", "Caminhão liberado na entrega", "Encerre o CIOT",
		])  # fmt: skip

	def test_dentro_do_raio_com_foto_e_gps_o_registro_vale_sempre_com_a_hora_do_servidor(self):
		v = self.iniciar()
		antes = now_datetime()
		c = self.enviar(v, posicao={**COLETA, "latitude": -16.6839})["paradas"][0]["chegada"]  # 434 m
		self.assertEqual((c.contestavel, c.motivos, c.offline, c.distancia_m), (0, "", 0, 434))
		self.assertTrue(antes <= get_datetime(c.hora) <= now_datetime())
		r = self.registros(v)[0]
		self.assertEqual((r.raio_m, r.foto_hash), (500, hashlib.sha256(jpeg()).hexdigest()))

	def test_fazenda_a_12_km_do_ponto_do_cep_com_ponto_confirmado_aceita_o_check_in_no_portao(self):
		do_cep, portao = {"latitude": -16.68, "longitude": -49.26}, {"latitude": -16.7878, "longitude": -49.26}
		self.addCleanup(frappe.db.commit)  # o último a rodar: carregar() também grava de vez
		self.addCleanup(frappe.db.delete, "Singles", {"doctype": ponto.FONTE})
		self.addCleanup(frappe.db.delete, ponto.TABELA)
		ponto.carregar(ceps_gz(self, f"74000000,-16.680000,-49.260000,900,10,{DE_GOIANIA}"), *VERSAO)
		self.assertEqual(ponto.tamanho(ponto.metros(frappe._dict(do_cep), frappe._dict(portao))), "12 km")
		v = self.iniciar(carga=self.imediato(paradas=self.paradas(endereco="Fazenda Fictícia, portão 2", **portao)))
		v = self.enviar(v, posicao={**COLETA, **portao})
		c = v["paradas"][0]["chegada"]
		self.assertEqual((c.distancia_m, c.contestavel), (0, 0))
		c = self.enviar(v, tipo="Saída", posicao={**COLETA, **do_cep})["paradas"][0]["saida"]  # no ponto do CEP, não vale
		self.assertEqual((c.distancia_m, c.motivos), (12000, "Fora do raio"))

	def test_o_raio_ajustado_pela_equipe_vale_nos_proximos_registros(self):
		self.addCleanup(frappe.clear_document_cache, "Parametros do Frete", "Parametros do Frete")
		self.addCleanup(frappe.db.delete, "Singles", {"doctype": "Parametros do Frete"})
		v = self.iniciar()
		frappe.get_doc("Parametros do Frete").update({"raio_da_parada": 1100}).save()
		c = self.enviar(v, posicao=A_1_KM)["paradas"][0]["chegada"]
		self.assertEqual((c.distancia_m, c.contestavel), (1002, 0))
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("Parametros do Frete").update({"raio_da_parada": 20}).save()

	def test_o_que_sai_do_combinado_entra_com_o_motivo_e_pode_ser_contestado(self):
		casos = (
			(A_1_KM, "Fora do raio"), (None, "Sem localização"), ({**COLETA, "precisao": 900}, "Localização imprecisa"),
			({**COLETA, "simulada": True}, "Localização simulada no aparelho"), ({**COLETA, "latitude": "nan"}, "Sem localização"),
		)  # fmt: skip
		v = self.iniciar()
		for posicao, motivo in casos:
			with self.subTest(motivo):
				c = self.enviar(v, posicao=posicao)["paradas"][0]["chegada"]
				self.assertEqual((c.contestavel, c.motivos), (1, motivo))
			frappe.db.delete("Registro da Parada")
			doc = frappe.get_doc("Viagem", v["name"])
			doc.situacao = "A caminho da coleta"
			doc.paradas[0].update({"situacao": "Pendente", "chegou_em": None})
			doc.save()

	def test_a_distancia_e_o_raio_que_o_aparelho_manda_nao_contam(self):
		v = self.iniciar()
		c = self.enviar(v, posicao={**A_1_KM, "distancia_m": 0, "raio_m": 9000})["paradas"][0]["chegada"]
		self.assertEqual((c.distancia_m, c.motivos), (1002, "Fora do raio"))

	def test_parada_sem_o_local_confirmado_nao_prova_distancia(self):
		v = self.iniciar()
		frappe.db.set_value("Parada da Carga", v["paradas"][0]["parada"], {"latitude": 0, "longitude": 0})
		c = self.enviar(v)["paradas"][0]["chegada"]
		self.assertEqual((c.distancia_m, c.motivos), (None, "Local da Parada sem confirmação"))

	def test_foto_trocada_ou_que_nao_e_foto_e_recusada(self):
		v = self.iniciar()
		for mudanca in ({"foto_hash": "0" * 64}, {"imagem": b"%PDF-1.4"}, {"foto": "isto nao e base64"}, {"foto": ""}):
			with self.subTest(mudanca), self.assertRaisesRegex(frappe.ValidationError, "foto"):
				self.enviar(v, **mudanca)
		self.assertEqual(self.registros(v), [])

	def test_fora_da_ordem_e_recusado(self):
		v = self.iniciar()
		for i, tipo in ((0, "Saída"), (1, "Chegada"), (1, "Saída")):
			with self.subTest((i, tipo)), self.assertRaises(frappe.ValidationError):
				self.enviar(v, i, tipo)
			frappe.db.rollback()
		self.assertEqual(self.registros(v), [])

	def test_chegou_a_coleta_sem_vale_pedagio_a_empresa_e_avisada_antes_do_carregamento(self):
		v = self.enviar(self.iniciar(pedagio=False))
		self.assertEqual((v["situacao"], v["faltam"]), ("Na coleta", ["Vale-Pedágio"]))
		(aviso,) = self.avisos_do_frete()
		self.assertEqual(aviso.assunto, "O caminhão chegou à coleta e falta o Vale-Pedágio")
		self.assertIn("não carregar antes disso", aviso.texto)
		self.pedagio(v["frete"])  # ainda dá para informar com o caminhão na coleta
		self.assertEqual(self.ver(v["frete"])["faltam"], [])


class TestSemSinal(ComViagem):
	def test_check_in_sem_sinal_enviado_duas_vezes_conta_uma(self):
		v = self.iniciar()
		frappe.db.set_value("Frete", v["frete"], "contratado_em", add_to_date(now_datetime(), days=-1))
		for _vez in range(2):
			v = self.enviar(v, atras=120, id_local="celular-1")
		(r,) = self.registros(v)
		self.assertAlmostEqual((now_datetime() - r.hora).total_seconds(), 7200, delta=60)
		self.assertEqual((r.offline, r.contestavel, r.motivos), (1, 1, "Sem sinal"))
		self.assertEqual(len(self.avisos_do_frete()), 1)

	def test_a_mesma_chegada_de_novo_com_outro_id_fica_com_a_primeira(self):
		v = self.enviar(self.iniciar(), id_local="celular-1")
		self.enviar(v, id_local="celular-2", posicao=A_1_KM)
		self.assertEqual([r.id_local for r in self.registros(v)], ["celular-1"])

	def test_chegada_e_saida_guardadas_sobem_na_ordem_com_a_hora_de_cada_uma(self):
		v = self.iniciar()
		frappe.db.set_value("Frete", v["frete"], "contratado_em", add_to_date(now_datetime(), days=-1))
		v = self.enviar(v, atras=180)
		v = self.enviar(v, tipo="Saída", atras=60)
		p = v["paradas"][0]
		self.assertAlmostEqual((get_datetime(p["saida"].hora) - get_datetime(p["chegada"].hora)).total_seconds(), 7200, delta=60)

	def test_a_hora_nao_fica_antes_do_frete_fechado(self):
		v = self.enviar(self.iniciar(), atras=600)
		self.assertGreaterEqual(self.registros(v)[0].hora, get_datetime(frappe.db.get_value("Frete", v["frete"], "contratado_em")).replace(microsecond=0))

	def test_registro_sem_os_relogios_e_recusado(self):
		v = self.iniciar()
		with self.assertRaisesRegex(frappe.ValidationError, "incompleto"):
			self.enviar(v, relogios={})


class TestQuemVe(ComViagem):
	def baixar(self, ator, url):
		return make_request(ator.cliente.get, (url,), {"headers": {"X-Forwarded-For": ator.ip}})

	def test_a_foto_e_privada_e_so_os_dois_lados_abrem_com_os_mesmos_bytes(self):
		outro = self.outro_tac()
		outra_empresa = self.gestor()
		v = self.enviar(self.iniciar())
		r = self.registros(v)[0]
		self.assertTrue(r.foto.startswith("/private/files/"))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # as requisições de baixo usam outra conexão
		foto = urljoin(get_url(), f"/api/method/rota.frete.viagem.foto?registro={r.name}")
		for ator in (self.eu, self.empresa):
			resposta = self.baixar(ator, foto)
			self.assertEqual((resposta.status_code, resposta.data == jpeg(), resposta.headers["Content-Type"]), (200, True, "image/jpeg"))
		for ator in (outro, outra_empresa):
			for url in (foto, urljoin(get_url(), r.foto)):
				self.assertEqual(self.baixar(ator, url).status_code, 403, url)
			with self.assertRaises(frappe.PermissionError):
				self.ver(v["frete"], ator)

	def test_a_empresa_ve_a_distancia_mas_nao_a_posicao_e_nao_registra(self):
		v = self.enviar(self.iniciar())
		c = self.ver(v["frete"], self.empresa)["paradas"][0]["chegada"]
		self.assertEqual((c.distancia_m, "latitude" in c), (0, False))
		doc = self.como(self.empresa, frappe.client.get, "Registro da Parada", c.name)
		self.assertFalse([k for k in ("latitude", "longitude", "precisao_m", "relogios") if doc.get(k)])
		with self.assertRaises(frappe.PermissionError):
			self.enviar(v, tipo="Saída", ator=self.empresa)

	def test_pela_api_generica_ninguem_de_fora_le_nem_quem_e_parte_escreve(self):
		outro = self.outro_tac()
		v = self.enviar(self.iniciar())
		for doctype in ("Viagem", "Registro da Parada"):
			self.assertEqual(self.como(outro, frappe.client.get_list, doctype), [])
			self.assertEqual(len(self.como(self.empresa, frappe.client.get_list, doctype)), 1)
		with self.assertRaises(frappe.PermissionError):
			self.como(self.eu, frappe.client.set_value, "Viagem", v["name"], "situacao", "Entregue")

	def test_a_auditoria_registra_o_que_o_servidor_concluiu_sem_a_posicao(self):
		v = self.enviar(self.iniciar(), posicao=A_1_KM)
		registro = frappe.db.get_value("Registro da Parada", {"viagem": v["name"]})  # outro módulo pode ter deixado evento com o relógio adiantado
		evento = frappe.get_last_doc("Evento de Auditoria", {"acao": "Check-in na coleta", "referencia_nome": registro})
		self.assertIn("1002", evento.as_json())
		self.assertNotIn("16.689", evento.as_json())


class TestAgendaComRegistros(ComAgenda, ComViagem):
	"""O que o Caminhoneiro registrou vale no lugar das janelas (#96)."""

	def test_a_entrega_registrada_mais_cedo_libera_a_carga_que_a_janela_bloqueava(self):
		v = self.iniciar(carga=self.imediato())
		volta = self.volta("18:59")  # a ida termina às 08:00 do dia 4; com 11 h de descanso, só às 19:00
		self.assertIsNotNone(self.condicoes(volta)["agenda"])
		self.ate_o_fim(v)
		self.assertIsNone(self.condicoes(volta)["agenda"])

	def test_o_frete_entregue_ha_mais_de_um_dia_sai_da_conta(self):
		v = self.ate_o_fim(self.iniciar())
		fechados = lambda: contratacao.agenda._fechados(self.eu.cpf, frappe.get_doc("Carga", self.imediato()))  # noqa: E731
		self.assertEqual([f.name for f in fechados()], [v["frete"]])
		frappe.db.set_value("Viagem", v["name"], "entregue_em", add_to_date(now_datetime(), hours=-25))
		self.assertEqual(fechados(), [])
