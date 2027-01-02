"""O CIOT que sai antes da Nota (#113), visto de dentro do Emissor, sem o Frete: a referência aqui é um texto qualquer.

MariaDB de verdade, A1 fictício e o falso da ANTT e do gerador, o mesmo de test_ciot. Quem ouve os hooks é um duplo.
"""

import threading
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, getdate, now_datetime, today

from rota.emissor import ciot, ciot_da_viagem as viagem, emissao, eventos, por_referencia
from rota.emissor.test_emissao import nota_completa
from rota.emissor.test_empresa import ComEmpresa
from rota.emissor.test_por_referencia import dados as dados_da_nota
from rota.emissor.test_varias_coletas import COMPRADOR_SP, goiania_para_uberlandia_e_campinas, parte
from rota.nucleo import adaptadores, aparelho, empresa
from rota.tests.certificados import CONFIG


class ComCiot(ComEmpresa):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(CONFIG, "ciot_ativo", 1)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.referencia = f"teste-{frappe.generate_hash(length=8)}/ciot"
		self.avisos, self.equiparadas = [], []
		hooks, chamar = frappe.get_hooks, frappe.call
		ouvintes = {viagem.HOOK: ["teste.ciot"], ciot.HOOK_EQUIPARADA: ["teste.equiparada"], por_referencia.HOOK: []}
		duplos = {"teste.ciot": lambda aviso: self.avisos.append(aviso["referencia"]), "teste.equiparada": lambda empresa: self.equiparadas.append(empresa)}
		for nome, duplo in (
			("get_hooks", lambda hook=None, *a, **k: ouvintes[hook] if hook in ouvintes else hooks(hook, *a, **k)),
			("call", lambda fn, *a, **k: duplos[fn](**k) if fn in duplos else chamar(fn, *a, **k)),
		):  # fmt: skip
			p = patch.object(frappe, nome, duplo)
			p.start()
			self.addCleanup(p.stop)

	def tearDown(self):
		frappe.db.rollback()
		frappe.db.set_single_value(CONFIG, "ciot_ativo", 0)
		nomes = frappe.get_all(viagem.DOCTYPE, {"referencia": ["like", "teste-%"]}, pluck="name")
		for filha in ("Reboque da Nota", "Parcela da Nota"):
			frappe.db.delete(filha, {"parent": ["in", nomes]})
		frappe.db.delete(viagem.DOCTYPE, {"name": ["in", nomes]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		super().tearDown()

	def dados(self, gestor, **mudancas):
		return {
			"veiculo": gestor.veiculo, "reboques": [], "origem_cod_mun": "5208707", "destino_cod_mun": "3170206", "cep_carga": "74000-000",
			"cep_descarga": "38400-000", "distancia_km": 880, "viagem_inicio": today(), "viagem_fim": add_days(today(), 2), "ncm": "12019000",
			"tipo_carga": "01", "peso": 32000, "valor_frete": 1500, "pagamento_documento": "33444555000172", "pagamento_pix": "33444555000172",
			"destinatario_documento": "11222333000181", **mudancas,
		}  # fmt: skip

	def pedir(self, gestor, referencia=None, **mudancas):
		self.como(gestor, viagem.pedir, referencia or self.referencia, gestor.empresa, self.dados(gestor, **mudancas))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # como no fim da transação de quem chama

	def worker(self, referencia=None):
		"""O job que o pedido deixou na fila, com quem o Frappe roda no worker."""
		nome = frappe.db.get_value(viagem.DOCTYPE, {"referencia": referencia or self.referencia})
		viagem.trabalhar(nome)
		frappe.db.rollback()
		return self.ler(referencia)

	def ler(self, referencia=None):
		return viagem.ler(referencia or self.referencia)

	def declarado(self, gestor, **mudancas):
		self.pedir(gestor, **mudancas)
		lido = self.worker()
		self.assertEqual(lido["situacao"], "Declarado", lido["motivo"])
		return lido

	def antt(self, resposta):
		adaptadores.escolher_resposta("ciot", resposta)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def espiar(self, metodo):
		p = patch.object(ciot.Simulado, metodo, autospec=True, side_effect=getattr(ciot.Simulado, metodo))
		self.addCleanup(p.stop)
		return p.start()

	def nota(self, gestor, sufixo="1", **mudancas):
		nome = por_referencia.criar(
			f"{self.referencia}/{sufixo}", self.emitente(gestor).name,
			{**dados_da_nota(veiculo=gestor.veiculo, reboques=[], motorista=gestor.motorista, ciot="", ciot_documento="", ciot_digitado=0, **mudancas), "ciot_referencia": self.referencia},
			empresa=gestor.empresa,
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return nome

	def evento(self, gestor, nota, acao, **dados):
		def assinado():
			desafio = aparelho.desafio()["desafio"]
			return eventos.pedir_assinado(nota, acao, dados, gestor.navegador.assinar(desafio, acao, nota))

		self.como(gestor, assinado)
		job = {k: v for k, v in self.enfileirar.call_args.kwargs.items() if k in ("nota", "acao", "antes", "dados")}
		self.como(gestor, eventos.processar_evento, **job)
		return frappe.get_doc("Nota", nota)


class TestPedir(ComCiot):
	def test_o_ciot_sai_com_caminhao_eixos_rota_valor_e_datas_e_o_repetido_e_o_mesmo(self):
		gestor = self.gestor(caminhoes=4)
		declarar = self.espiar("declarar")
		self.pedir(gestor)
		self.assertEqual((self.ler()["situacao"], self.ler()["numero"]), ("", None))  # nada foi à ANTT no toque
		declarar.assert_not_called()

		lido = self.worker()

		self.assertEqual((lido["situacao"], len(lido["numero"])), ("Declarado", 12))
		mensagem = declarar.call_args.args[1]
		self.assertEqual(mensagem["Veiculos"], [{"Placa": frappe.db.get_value("Veiculo", gestor.veiculo, "placa"), "NumeroEixos": "3"}])
		self.assertEqual((mensagem["ValorFrete"], mensagem["DataInicioViagem"], mensagem["DataFimViagem"]), (1500, today(), add_days(today(), 2)))
		self.assertEqual((mensagem["CpfCnpjContratante"], mensagem["CpfCnpjDestinatario"]), ("33444555000172", "11222333000181"))
		self.assertEqual(mensagem["OrigemDestino"], [{
			"Origem": {"CodigoMunicipioOrigem": 5208707, "CepOrigem": "74000000"}, "Destino": {"CodigoMunicipioDestino": 3170206, "CepDestino": "38400000"},
			"DistanciaPercorrida": 880,
		}])  # fmt: skip
		self.assertIn(self.referencia, self.avisos)
		self.pedir(gestor)
		self.assertEqual(self.worker()["numero"], lido["numero"])
		self.assertEqual(declarar.call_count, 1)

	def test_os_reboques_vao_na_declaracao(self):
		gestor = self.gestor(caminhoes=4)
		self.como(gestor, empresa.salvar_veiculo, tipo="Reboque", placa="RBQ1A11", tara=7000, cap_kg=30000, eixos=3, tp_car="02", uf="GO", proprietario_sou_eu=1)
		reboque = frappe.db.get_value("Veiculo", {"empresa": gestor.empresa, "tipo": "Reboque"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		declarar = self.espiar("declarar")
		self.declarado(gestor, reboques=[{"reboque": reboque}])
		self.assertEqual([v["Placa"] for v in declarar.call_args.args[1]["Veiculos"]][1:], ["RBQ1A11"])

	def test_sem_permissao_de_emitir_nao_pede_e_nao_encerra(self):
		gestor = self.gestor(caminhoes=4)
		operador, emissor = self.convidado(gestor), self.convidado(gestor, pode_emitir=1)
		operador.empresa, operador.veiculo = emissor.empresa, emissor.veiculo = gestor.empresa, gestor.veiculo
		with self.assertRaisesRegex(frappe.PermissionError, "permissão"):
			self.pedir(operador)
		self.pedir(emissor)
		with self.assertRaises(frappe.PermissionError):
			self.como(operador, viagem.encerrar, self.referencia)
		self.assertEqual(self.worker()["situacao"], "Declarado")

	def test_diz_o_que_falta_e_nao_grava_nada(self):
		gestor = self.gestor(caminhoes=4)
		faltam = viagem.faltam(gestor.empresa, self.dados(gestor, pagamento_pix="", destinatario_documento="", ncm="", origem_cod_mun=""))
		self.assertEqual(len(faltam), 4, faltam)
		self.assertIn(viagem.PIX, faltam)
		with self.assertRaisesRegex(frappe.ValidationError, "chave PIX"):
			self.pedir(gestor, pagamento_pix="")
		self.assertIsNone(self.ler())

	def test_o_doctype_nao_aparece_para_a_equipe_da_empresa(self):
		gestor = self.gestor(caminhoes=4)
		self.declarado(gestor)
		with self.assertRaises(frappe.PermissionError):
			self.como(gestor, frappe.client.get_list, viagem.DOCTYPE)


class TestRespostaPerdida(ComCiot):
	def test_a_queda_entre_o_pedido_e_a_gravacao_nao_gera_outro_ciot(self):
		"""O processo morre logo depois de a declaração sair: ninguém grava a resposta."""
		gestor = self.gestor(caminhoes=4)
		self.pedir(gestor)
		gerar, original = self.espiar("gerar"), ciot.Simulado.declarar

		def morre(simulado, mensagem, emitente):
			original(simulado, mensagem, emitente)
			raise KeyboardInterrupt  # nem os `except Exception` pegam, como num processo morto

		with patch.object(ciot.Simulado, "declarar", autospec=True, side_effect=morre), self.assertRaises(KeyboardInterrupt):
			self.worker()
		frappe.db.rollback()
		perdido = self.ler()
		self.assertEqual((perdido["situacao"], len(perdido["numero"])), ("Declarando", 12))  # o número de verdade ficou registrado

		# A ANTT tinha recebido: a consulta responde, e nada é declarado de novo.
		conhece = adaptadores.adaptador("ciot").declarar  # a resposta de aceite do Simulado
		aceite = conhece(ciot.declaracao(frappe.get_doc(viagem.DOCTYPE, {"referencia": self.referencia})), None)
		with patch.object(ciot.Simulado, "consultar", return_value=aceite) as consultar, patch.object(ciot.Simulado, "declarar") as declarar:
			lido = self.worker()
		self.assertEqual(consultar.call_args.args[0]["CodigoIdentificacaoOperacao"], perdido["numero"])
		declarar.assert_not_called()
		self.assertEqual((lido["situacao"], lido["numero"], gerar.call_count), ("Declarado", perdido["numero"], 1))

	def test_se_a_antt_nao_recebeu_o_app_declara_o_mesmo_numero(self):
		gestor = self.gestor(caminhoes=4)
		self.pedir(gestor)
		gerar = self.espiar("gerar")
		with patch.object(ciot.Simulado, "declarar", autospec=True, side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
			self.worker()
		frappe.db.rollback()
		numero, declarar = self.ler()["numero"], self.espiar("declarar")
		frappe.db.set_value(viagem.DOCTYPE, {"referencia": self.referencia}, "modified", add_to_date(now_datetime(), minutes=-10), update_modified=False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		viagem.retomar()  # o job de 5 minutos pega o que ficou no meio
		frappe.db.rollback()
		self.assertEqual((self.ler()["situacao"], self.ler()["numero"], gerar.call_count), ("Declarado", numero, 1))
		self.assertEqual(declarar.call_args.args[1]["IdOperacaoTransporte"], numero)

	def test_dois_pedidos_e_dois_workers_ao_mesmo_tempo_geram_um_ciot_so(self):
		gestor = self.gestor(caminhoes=4)
		site, juntas, erros = frappe.local.site, threading.Barrier(2, timeout=30), []
		gerar = self.espiar("gerar")

		def em_dois(fazer):
			def rodar():
				frappe.init(site)
				frappe.connect()
				try:
					fazer()
				except Exception as erro:
					erros.append(repr(erro))
				finally:
					frappe.destroy()

			threads = [threading.Thread(target=rodar) for _ in range(2)]
			[t.start() for t in threads]
			[t.join() for t in threads]
			frappe.db.rollback()

		def pedir():
			frappe.set_user(gestor.usuario)
			frappe.db.get_value(viagem.DOCTYPE, {"referencia": self.referencia})  # os dois leem "não existe" antes
			juntas.wait()
			for _ in (1, 2):
				try:
					viagem.pedir(self.referencia, gestor.empresa, self.dados(gestor))
					return frappe.db.commit()
				except frappe.QueryDeadlockError:  # quem chama repete em outra transação
					frappe.db.rollback()

		em_dois(pedir)
		self.assertEqual((erros, frappe.db.count(viagem.DOCTYPE, {"referencia": self.referencia})), ([], 1))
		nome = frappe.db.get_value(viagem.DOCTYPE, {"referencia": self.referencia})

		def trabalhar():
			juntas.wait()
			viagem.trabalhar(nome)

		em_dois(trabalhar)
		self.assertEqual((erros, self.ler()["situacao"], gerar.call_count), ([], "Declarado", 1))

	def test_o_pedido_que_a_fila_perdeu_sai_pelo_job(self):
		gestor = self.gestor(caminhoes=4)
		self.pedir(gestor)
		viagem.retomar()
		self.assertEqual(self.ler()["situacao"], "")  # acabou de entrar: ainda é da fila
		frappe.db.set_value(viagem.DOCTYPE, {"referencia": self.referencia}, "modified", add_to_date(now_datetime(), minutes=-10), update_modified=False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		viagem.retomar()
		self.assertEqual(self.ler()["situacao"], "Declarado")

	def test_sem_resposta_o_numero_serve_em_contingencia_e_a_transmissao_e_do_mesmo(self):
		gestor = self.gestor(caminhoes=4)
		self.pedir(gestor)
		self.antt("Sem resposta")
		lido = self.worker()
		self.assertEqual(lido["situacao"], "Contingência")
		viagem.transmitir()
		frappe.db.rollback()
		self.assertEqual((self.ler()["situacao"], self.ler()["numero"]), ("Declarado", lido["numero"]))

	def test_gerador_fora_nao_deixa_ciot_e_diz_o_motivo(self):
		gestor = self.gestor(caminhoes=4)
		self.pedir(gestor)
		self.antt("Gerador fora")
		lido = self.worker()
		self.assertEqual((lido["situacao"], lido["numero"]), ("Recusado", None))
		self.assertIn("gerador do CIOT não respondeu", lido["motivo"])


class TestEquiparada(ComCiot):
	def test_a_314_marca_a_empresa_e_avisa_quem_ouve(self):
		gestor = self.gestor(caminhoes=4)
		self.pedir(gestor)
		self.antt("Rejeição 314")
		lido = self.worker()
		self.assertEqual((lido["situacao"], self.equiparadas), ("Recusado", [gestor.empresa]))
		self.assertIn("é de quem contratou a sua empresa", lido["motivo"])
		self.assertEqual(frappe.db.get_value("Empresa", gestor.empresa, "ciot_equiparada"), 1)

	def test_a_314_na_transmissao_da_contingencia_tambem(self):
		gestor = self.gestor(caminhoes=4)
		self.pedir(gestor)
		self.antt("Sem resposta")
		self.worker()
		self.antt("Rejeição 314")
		viagem.transmitir()
		frappe.db.rollback()
		self.assertEqual((self.ler()["situacao"], self.equiparadas), ("Recusado", [gestor.empresa]))


class TestCancelar(ComCiot):
	def test_cancela_na_antt_com_o_motivo(self):
		gestor = self.gestor(caminhoes=4)
		self.declarado(gestor)
		cancelar = self.espiar("cancelar")
		self.como(gestor, viagem.cancelar, self.referencia, "Troca do caminhão da viagem")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.worker()["situacao"], "Cancelado")
		self.assertEqual(cancelar.call_args.args[1]["MotivoCancelamento"], "Troca do caminhão da viagem")

	def test_recusado_o_cancelamento_o_ciot_continua_declarado_e_encerra_depois(self):
		gestor = self.gestor(caminhoes=4)
		self.declarado(gestor)
		self.como(gestor, viagem.cancelar, self.referencia, "Troca do caminhão da viagem")
		self.antt("Rejeição 221")
		lido = self.worker()
		self.assertEqual((lido["situacao"], lido["pendente"]), ("Declarado", None))
		self.assertIn("221", lido["motivo"])
		self.como(gestor, viagem.encerrar, self.referencia)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.worker()["situacao"], "Encerrado")

	def test_desistir_antes_de_o_numero_existir_nao_leva_nada_a_antt(self):
		gestor = self.gestor(caminhoes=4)
		gerar = self.espiar("gerar")
		self.pedir(gestor)
		self.como(gestor, viagem.cancelar, self.referencia, "Troca do caminhão da viagem")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.worker()["situacao"], "Cancelado")
		gerar.assert_not_called()

	def test_sem_resposta_ao_cancelar_o_app_tenta_de_novo(self):
		gestor = self.gestor(caminhoes=4)
		self.declarado(gestor)
		self.como(gestor, viagem.cancelar, self.referencia, "Troca do caminhão da viagem")
		self.antt("Sem resposta")
		self.assertEqual((self.worker()["situacao"], self.ler()["pendente"]), ("Declarado", "Cancelar"))
		viagem.transmitir()
		frappe.db.rollback()
		self.assertEqual(self.ler()["situacao"], "Cancelado")


class TestNaNota(ComCiot):
	def test_a_nota_recebe_o_ciot_como_gerado_pelo_app_e_nao_gera_outro(self):
		gestor = self.gestor(caminhoes=4)
		lido, gerar = self.declarado(gestor), self.espiar("gerar")
		nota = self.nota(gestor)
		lida = self.como(gestor, emissao.ler, nota)
		self.assertEqual((lida["pendencias"], lida["ciot_gera"]), ([], False))
		doc = self.processar(nota, gestor)
		self.assertEqual((doc.situacao, doc.ciot, doc.ciot_gerado), ("Autorizada", lido["numero"], 1), doc.motivo_situacao)
		self.assertIn(lido["numero"], next(d for d in doc.documentos if d.tipo == "MDF-e").xml)
		gerar.assert_not_called()

	def test_o_mesmo_ciot_serve_a_duas_notas_e_so_encerra_no_ultimo_mdfe_com_as_entregas_terminadas(self):
		gestor = self.gestor(caminhoes=4)
		numero = self.declarado(gestor)["numero"]
		encerrar = self.espiar("encerrar")
		uma = self.processar(self.nota(gestor), gestor)
		# O mesmo caminhão, com descarga em outro estado: no mesmo, a SEFAZ recusa o segundo MDF-e com o primeiro aberto (F85, 611).
		em_campinas = {
			"destino_cod_mun": "3509502", "destino_municipio": "Campinas", "destino_uf": "SP", "cep_descarga": "13010-000",
			"participantes": [nota_completa()["participantes"][0], parte("Destinatário", COMPRADOR_SP, "COMPRADOR SP", "3509502", "Campinas", "SP", "13010000")],
		}  # fmt: skip
		outra = self.processar(self.nota(gestor, "2", nfes=[{"chave": "52261233444555000181550010000012351000012355"}], **em_campinas), gestor)
		self.assertEqual([(n.situacao, n.ciot) for n in (uma, outra)], [("Autorizada", numero)] * 2, outra.motivo_situacao)

		self.evento(gestor, uma.name, "Encerrar")
		viagem.entregas_terminadas(self.referencia)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual((self.worker()["situacao"], self.ler()["mdfe_aberto"]), ("Declarado", True))  # há MDF-e aberto na outra
		encerrar.assert_not_called()

		self.evento(gestor, outra.name, "Encerrar")
		self.assertEqual((self.ler()["situacao"], self.ler()["mdfe_aberto"]), ("Encerrado", False))
		self.assertEqual(encerrar.call_args.args[1]["DadosCarga"], {"PesoCarga": 64000.0})  # o peso das duas

	def test_descarregar_em_um_estado_nao_encerra_o_ciot_enquanto_houver_mdfe_aberto_em_outro(self):
		gestor = self.gestor(caminhoes=4)
		numero = self.declarado(gestor)["numero"]
		encerrar = self.espiar("encerrar")
		nota = self.processar(self.nota(gestor, nfes=[], **goiania_para_uberlandia_e_campinas()), gestor)
		mg, sp = (d for d in nota.documentos if d.tipo == "MDF-e")
		self.assertEqual((nota.situacao, nota.ciot), ("Autorizada", numero), nota.motivo_situacao)
		viagem.entregas_terminadas(self.referencia)  # nem com todas as entregas feitas
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		self.evento(gestor, nota.name, "Encerrar", chave=mg.chave)
		self.assertEqual((self.worker()["situacao"], self.ler()["mdfe_aberto"]), ("Declarado", True))
		encerrar.assert_not_called()
		self.evento(gestor, nota.name, "Encerrar", chave=sp.chave)
		self.assertEqual((self.ler()["situacao"], self.ler()["mdfe_aberto"]), ("Encerrado", False))

	def test_com_entrega_pendente_o_mdfe_encerrado_nao_encerra_o_ciot(self):
		gestor = self.gestor(caminhoes=4)
		self.declarado(gestor)
		nota = self.processar(self.nota(gestor), gestor)
		self.evento(gestor, nota.name, "Encerrar")
		self.assertEqual((self.ler()["situacao"], self.ler()["pendente"]), ("Declarado", "Encerrar"))
		viagem.entregas_terminadas(self.referencia)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.worker()["situacao"], "Encerrado")

	def test_cancelar_a_nota_nao_cancela_o_ciot_da_viagem(self):
		gestor = self.gestor(caminhoes=4)
		numero = self.declarado(gestor)["numero"]
		nota = self.processar(self.nota(gestor), gestor)
		self.evento(gestor, nota.name, "Cancelar", justificativa="Erro na emissão da nota")
		self.assertEqual((self.ler()["situacao"], self.ler()["numero"]), ("Declarado", numero))

	def test_nota_com_o_ciot_que_ja_nao_vale_nao_sai(self):
		gestor = self.gestor(caminhoes=4)
		self.declarado(gestor)
		nota = self.nota(gestor)
		self.como(gestor, viagem.cancelar, self.referencia, "Troca do caminhão da viagem")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.worker()
		doc = self.processar(nota, gestor)
		self.assertFalse(doc.documentos)
		self.assertIn("não vale mais na ANTT", doc.motivo_situacao)

	def test_o_peso_da_balanca_muda_na_nota_e_o_resto_do_declarado_nao(self):
		gestor = self.gestor(caminhoes=4)
		self.declarado(gestor)
		nota = self.nota(gestor)
		self.como(gestor, emissao.salvar, nota=nota, peso=31000, ncm="12019000")  # a tela manda a Nota toda de volta
		for campo, outro in (("ncm", "10059010"), ("viagem_fim", add_days(today(), 9))):
			with self.subTest(campo=campo), self.assertRaisesRegex(frappe.ValidationError, "já foi no CIOT"):
				self.como(gestor, emissao.salvar, nota=nota, **{campo: outro})
		self.assertEqual(frappe.db.get_value("Nota", nota, ["peso", "ncm", "viagem_fim"]), (31000, "12019000", getdate(add_days(today(), 2))))
