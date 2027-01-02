"""Os textos montados fora de `_()` que a revisão final achou: cada um passa pela tradução."""

import re
from contextlib import nullcontext
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from frappe import _dict

from rota.emissor import contador
from rota.frete import agenda, cancelamento, carga, ciot, contratacao, contratado, divisao, dividida, ocorrencia, pagamento, periodo, resumo


class TestTextos(TestCase):
	def test_os_textos_montados_a_mao_passam_pela_traducao(self):
		c = _dict(municipio_origem="Goiânia", uf_origem="GO", municipio_destino="São Paulo", uf_destino="SP")
		paradas = [_dict(name="a", ordem=1, municipio="Goiânia", uf="GO"), _dict(name="b", ordem=2, municipio="São Paulo", uf="SP")]
		casos = (
			(agenda, lambda: agenda._rota(c), "Goiânia/GO para São Paulo/SP"),
			(contratacao, lambda: contratacao._rota(c), "Goiânia/GO para São Paulo/SP"),
			(divisao, lambda: divisao.rota_da_entrega(_dict(paradas=paradas, divisao=[]), "b"), "Goiânia/GO para São Paulo/SP"),
			(carga, lambda: carga._conta(780.5, _dict(ccd=5, cc=500)), "780,5 km x R$ 5,0000 por km + R$ 500,00"),
			(pagamento, lambda: pagamento._final_da_conta({"pix": "12345", "conta": None}), "Pix com final 345"),
			(resumo, lambda: resumo._csv({"linhas": []}).decode("utf-8-sig").split(";")[0], "Grupo"),
		)
		for modulo, texto, esperado in casos:
			with self.subTest(modulo.__name__):
				self.assertEqual(texto(), esperado)
				with patch.object(modulo, "_", lambda t: "[en] " + t):
					self.assertIn("[en] ", texto())
		with patch.object(contador, "_", lambda t: "[en] " + t), patch.object(contador, "_do_mes", return_value=[1]), patch.object(contador, "_linha", return_value=[]):
			with patch.object(contador.contador, "exigir_acesso"), patch.object(contador, "_entregar"), patch.object(contador, "make_xlsx") as xlsx:
				contador.relacao_do_mes("2026-12")
		self.assertEqual(xlsx.call_args.args[0][0][0], "[en] Tipo")

	def test_a_frase_diz_a_placa_antiga_com_traco_e_a_mercosul_sem(self):
		crua, lida = "ABC1234, DEF1D23", "ABC-1234, DEF1D23"
		carreta = _dict(placas=crua, eixos=5, veiculo="v", capacidade_kg=30000)
		outra = _dict(carreta, placas="DEF1D23")
		cavalo = [_dict(name=p, tipo="Tração", placa=p, eixos=0, cap_kg=0, tp_rod="01") for p in crua.split(", ")]
		f = _dict(name="f", carga="a", caminhoneiro="c", dividida=1, situacao="Contratado", placas=crua, eixos=5)
		carga_, c = _dict(peso_kg=28000), _dict(caminhoneiro="c")
		casos = (
			("mudou", ciot, {}, lambda: ciot._mesmo_caminhao(carreta, "ABC-1234"), lida),
			("sem eixos, antiga", contratado, {"veiculos": lambda _c: cavalo}, lambda: contratado.conjunto(c, "ABC1234"), "ABC-1234"),
			("sem eixos, Mercosul", contratado, {"veiculos": lambda _c: cavalo}, lambda: contratado.conjunto(c, "DEF1D23"), "DEF1D23"),
			("outro caminhão", dividida, {"_outro": lambda _f: None}, lambda: dividida._juntar(carga_, c, outra, "f"), lida),
			("peso", dividida, {"_outro": lambda _f: None}, lambda: dividida._juntar(carga_, c, carreta, "f"), "56.000 kg, e o caminhão leva 30.000 kg"),
			("reservado", periodo, {"_reserva": lambda _v: _dict(contratante="x", termina_em=datetime(2026, 12, 30, 8, 5))}, lambda: periodo.exigir_livre(carreta, "y"), "ABC-1234 está"),
			("do contrato", periodo, {"_reserva": lambda _v: None, "_ativo": lambda _n: carreta}, lambda: periodo.exigir_livre(outra, "y", "contrato"), lida),
			("CEP", cancelamento, {}, lambda: cancelamento._cep("74000000"), "74000-000"),
		)
		for nome, modulo, trocas, acao, esperado in casos:
			with self.subTest(nome), patch.object(modulo, "frappe") as falso:
				falso.throw.side_effect = lambda texto, *_a, **_k: (_ for _ in ()).throw(ValueError(texto))
				falso.parse_json.side_effect = lambda valor: valor
				falso.get_doc.return_value, falso.db.get_value.return_value = f, "Atribuída"
				with patch.multiple(modulo, **trocas) if trocas else nullcontext(), patch.object(dividida.cargas, "do_frete", return_value=carga_):
					with patch.object(dividida, "pode", return_value=True), patch.object(dividida.produtor, "documento", side_effect="ab"):
						with patch.object(periodo, "reservado", return_value=None), patch.object(cancelamento.ponto, "do_cep", return_value=None):
							with self.assertRaisesRegex(ValueError, re.escape(esperado)):
								acao()

	def test_o_que_falta_na_estrada_e_no_seguro_diz_a_placa_formatada(self):
		f = _dict(placas="ABC1234, DEF1D23")
		with patch.object(ocorrencia, "frappe") as falso, patch.object(ocorrencia, "faltam", return_value=["CIOT"]), patch.object(ocorrencia.notas, "todos_os_documentos", return_value=True):
			falso.get_doc.return_value = f
			self.assertEqual(ocorrencia._falta_para_seguir(_dict(frete="f")), ["Falta o CIOT do caminhão novo (ABC-1234, DEF1D23)."])
		sem_kg = [_dict(placa=p, tp_rod="01", cap_kg=0) for p in f.placas.split(", ")]
		with patch.object(contratado, "veiculos", return_value=sem_kg), patch.object(contratado.apolice, "da", return_value="apolice"):
			self.assertIn("ABC-1234, DEF1D23", contratado.avisos(_dict(caminhoneiro="c"))[0])
