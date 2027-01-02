import contextlib
import datetime
import io
import tempfile
import unittest
from unittest.mock import patch

from lxml import etree

from rota.emissor import comparar_xml, dfe, nfse
from rota.emissor.test_dfe import dados

CTE = f"52{datetime.datetime.now(dfe.BRASILIA):%y%m}11222333000181570010000000011123456780"  # do mês: a 518 recusa CT-e de mais de 6 meses
CTE = CTE[:43] + dfe.digito(CTE[:43])


def agora():
	"""A hora do teste, e não a de quando o arquivo carregou: a suíte leva mais tempo que a folga das regras."""
	return datetime.datetime.now(dfe.BRASILIA).replace(microsecond=0)


def documentos():
	"""Um de cada, com o que o app sabe escrever, no arquivo que o emitente guarda: dentro do proc e com espaços."""
	d = dados(emissao=agora())
	com_tudo = {
		"reboques": [{"placa": "DEF4G56", "tara": 7000, "cap_kg": 30000, "tp_car": "02", "uf": "GO"}],
		"vale_pedagio": {"fornecedor": "11222333000181", "pagador": "33444555000181", "comprovante": "123", "valor": "80", "categoria": "02"},
		"pagamento": {**d["pagamento"], "prazo": {"adiantamento": "500", "parcelas": [{"vencimento": "2027-01-10", "valor": "1000"}]}},
		"percurso": ["SP"], "observacoes": "Portaria 2",
	}  # fmt: skip
	itens = [{"origem": d["origem"], "destino": d["destino"], "valor_frete": "1500", "nfes": d["nfes"]}]
	yield "cteProc", dfe.montar_cte(d)[1]
	yield "cteProc", dfe.montar_cte(dados(emissao=agora(), nfes=[], declaracao="Mudança"))[1]
	yield "cteSimpProc", dfe.montar_cte(dados(emissao=agora(), itens=itens, pagador=d["remetente"], toma="4"))[1]
	yield "mdfeProc", dfe.montar_mdfe(dados(emissao=agora(), ctes=[CTE], **com_tudo))[1]
	with patch.object(nfse, "_", str):
		yield "NFSe", nfse.montar_dps(dados(emissao=agora(), total_tributos={"pTotTribSN": 6}))[1]


def arquivo(proc, documento):
	raiz = etree.Element(proc)
	raiz.append(documento)
	return etree.tostring(raiz, pretty_print=True, xml_declaration=True, encoding="UTF-8")


class TestComparar(unittest.TestCase):
	def test_o_documento_do_proprio_app_sai_igual(self):
		for proc, documento in documentos():
			with self.subTest(proc), patch.object(nfse, "_", str):
				_codigos, diferencas = comparar_xml.comparar(arquivo(proc, documento))
				# da NFS-e, o texto do serviço e o do CIOT são livres e o app escreve os dele
				self.assertEqual([x for x in diferencas if not x[1].endswith(("xDescServ", "xInfComp"))], [])

	def test_mostra_o_que_so_um_dos_dois_tem_e_o_que_mudou(self):
		documento = next(documentos())[1]
		inf = documento[0]
		etree.SubElement(inf.find("{*}emit"), f"{{{dfe.NS_CTE}}}xFant").text = "NOME FANTASIA"
		inf.find("{*}ide/{*}retira").text = "0"
		inf.remove(inf.find("{*}imp"))
		_codigos, diferencas = comparar_xml.comparar(arquivo("cteProc", documento))
		achado = {campo.rsplit("/", 1)[-1]: o_que for o_que, campo, _a, _b in diferencas}
		self.assertEqual((achado["xFant"], achado["retira"], achado["ICMS"]), ("só no real", "diferente", "só no app"))

	def test_a_saida_nao_mostra_dado_de_terceiro_sem_pedir(self):
		documento = next(documentos())[1]
		etree.SubElement(documento[0].find("{*}emit"), f"{{{dfe.NS_CTE}}}xFant").text = "NOME FANTASIA"
		with tempfile.NamedTemporaryFile(suffix=".xml") as real:
			real.write(arquivo("cteProc", documento))
			real.flush()
			for opcoes, mostra in (([], False), (["--valores"], True)):
				with contextlib.redirect_stdout(io.StringIO()) as saida:
					comparar_xml.main([real.name, *opcoes])
				self.assertIn("só no real: CTe/infCte/emit/xFant", saida.getvalue())
				self.assertEqual("NOME FANTASIA" in saida.getvalue(), mostra)

	def test_documento_que_o_app_nao_emite_e_dito(self):
		with self.assertRaises(comparar_xml.NaoCompara):
			comparar_xml.comparar(b"<nfeProc><NFe/></nfeProc>")
