"""Ponto da Parada (#94b): a tabela de CEP para ponto, o ponto sugerido, o que a pessoa cola e a confirmação ao publicar.

MariaDB de verdade. CEPs, endereços e coordenadas são FICTÍCIOS: nada aqui é dado do Ipea nem do IBGE.
"""

import gzip
import tempfile
from pathlib import Path

import frappe

from rota.frete import carga, contratacao, ponto
from rota.frete.test_contratar import ComContrato
from rota.frete.test_publicar_carga import ComCarga

CABECALHO = "cep,latitude,longitude,raio_m,enderecos,municipio,uf,cod_mun"
DE_GOIANIA = "GOIANIA,GO,5208707"
VERSAO = ("v0.0.0-ficticia", "2026-09-15")
# O CEP da coleta dos testes cobre uma cidade inteira; o da entrega, uma rua.
PARADAS = "/api/resource/Parada%20da%20Carga?parent=Carga&limit=100"
GOIANIA = f"74000000,-16.680000,-49.260000,35000,900,{DE_GOIANIA}"
SAO_PAULO = "01000000,-23.550000,-46.630000,120,40,SAO PAULO,SP,3550308"


def ceps_gz(teste, *linhas, cabecalho=CABECALHO):
	"""O caminho de um ceps.csv.gz fictício, apagado no fim do teste."""
	pasta = tempfile.TemporaryDirectory()
	teste.addCleanup(pasta.cleanup)
	caminho = Path(pasta.name) / "ceps.csv.gz"
	caminho.write_bytes(gzip.compress("\n".join([cabecalho, *linhas, ""]).encode()))
	return str(caminho)


class ComPontos(ComCarga):
	def setUp(self):
		super().setUp()
		ponto.carregar(ceps_gz(self, GOIANIA, SAO_PAULO), *VERSAO)

	def tearDown(self):
		super().tearDown()
		frappe.db.delete("Ponto do CEP")
		frappe.db.delete("Singles", {"doctype": "Fonte dos Pontos"})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit


class TestCarregar(ComPontos):
	def test_carregar_de_novo_troca_a_tabela_inteira(self):
		self.assertEqual(ponto.do_cep("01000000"), {"latitude": -23.55, "longitude": -46.63, "raio_m": 120, "municipio": "SAO PAULO", "uf": "SP"})
		novo = ceps_gz(self, f"74000000,-16.700000,-49.300000,900,10,{DE_GOIANIA}")
		for _vez in range(2):
			self.assertEqual(ponto.carregar(novo, "v0.0.1-ficticia", "2026-10-01"), {"ceps": 1, "recusadas": 0})
		self.assertEqual(ponto.do_cep("74000000")["latitude"], -16.7)
		self.assertIsNone(ponto.do_cep("01000000"))
		fonte = frappe.get_doc("Fonte dos Pontos")  # o que a equipe vê no Desk
		self.assertEqual((fonte.versao, str(fonte.publicada_em), fonte.ceps), ("v0.0.1-ficticia", "2026-10-01", 1))
		licenca = fonte.meta.get_field("licenca").options
		for parte in ("IBGE", "Copyright (c) 2026 Instituto de Pesquisa Econômica Aplicada (Ipea)", "Permission is hereby granted", "AS IS"):
			self.assertIn(parte, licenca)

	def test_o_meio_do_municipio_sai_do_indice_e_nao_da_tabela_inteira(self):
		self.assertEqual(ponto.do_municipio("5208707").municipio, "GOIANIA")
		[plano] = frappe.db.sql("explain select avg(latitude) from `tabPonto do CEP` where cod_mun = '5208707'", as_dict=True)
		self.assertIn("cod_mun", plano.key or "")

	def test_linha_invalida_e_recusada_e_o_resto_entra(self):
		ruins = (
			"7400000,-16.68,-49.26,10,1", "abcdefgh,-16.68,-49.26,10,1", "74000001,norte,-49.26,10,1", "74000002,-16.68,-49.26,10",
			"74000003,48.85,2.35,10,1", "74000004,nan,-49.26,10,1", "74000005,-16.68,-49.26,-1,1", "74000006,-16.68,-49.26,10,0", "",
			"74000007,-16.68,-49.26,99999999999,1",
		)  # fmt: skip
		ruins = [f"{linha},{DE_GOIANIA}" if linha else linha for linha in ruins]
		ruins += [f"74000008,-16.68,-49.26,10,1,{de}" for de in (",GO,5208707", "GOIANIA,XX,5208707", "GOIANIA,GO,52")]
		r = ponto.carregar(ceps_gz(self, "70000000,-15.79,-47.88,10,1,BRASILIA,DF,5300108", *ruins, "70000000,-15.00,-47.00,10,1,BRASILIA,DF,5300108"), *VERSAO)
		self.assertEqual(r, {"ceps": 1, "recusadas": 14})  # a última repete um CEP que já entrou
		self.assertEqual(ponto.do_cep("70000000")["latitude"], -15.79)

	def test_arquivo_errado_nao_apaga_a_tabela_em_uso(self):
		cortado = ceps_gz(self, *[f"7{i:07d},-16.68,-49.26,10,1,{DE_GOIANIA}" for i in range(3000)])
		Path(cortado).write_bytes(Path(cortado).read_bytes()[:-2000])
		for caminho in (cortado, ceps_gz(self, "1,2,3"), ceps_gz(self), ceps_gz(self, GOIANIA, cabecalho="cep;latitude;longitude")):
			with self.assertRaises((frappe.ValidationError, EOFError)):
				ponto.carregar(caminho, "v9", "2027-01-01")
			self.assertEqual(ponto.do_cep("01000000")["raio_m"], 120)
			self.assertEqual(frappe.db.get_single_value("Fonte dos Pontos", "versao"), VERSAO[0])


class TestPontoDaParada(ComPontos):
	def marcar(self, cep="74000-000", ator=None, **ponto_):
		return self.como(ator or self.empresa, carga.marcar_ponto, cep, **ponto_)

	def test_o_ponto_sugerido_vem_do_cep_com_o_tamanho_da_area(self):
		r = self.como(self.empresa, carga.sugerir_ponto, "74000-000")
		self.assertEqual(r, {"sugerido": {"latitude": -16.68, "longitude": -49.26, "raio_m": 35000, "municipio": "GOIANIA", "uf": "GO", "area": "35 km"}, "guardados": []})
		self.assertEqual(self.como(self.empresa, carga.sugerir_ponto, "01000000")["sugerido"]["area"], "150 m")
		self.assertIsNone(self.como(self.empresa, carga.sugerir_ponto, "99999999")["sugerido"])  # a Empresa marca o local

	def test_colar_aceita_a_coordenada_e_o_link_comprido_do_mapa(self):
		aqui = "-16.68, -49.26"
		for colado in (
			aqui, "-16.68,-49.26", "(-16.680000, -49.260000)", " -16.68 , -49.26\n",
			"https://www.google.com/maps?q=-16.68,-49.26&z=17", "https://www.google.com/maps/search/?api=1&query=-16.68%2C-49.26",
			"https://www.google.com/maps/search/-16.68,+-49.26?entry=tts", "https://www.google.com.br/maps/@-16.68,-49.26,17z",
			# no link de um lugar, o `@` é o meio da tela e o par !3d !4d é o lugar
			"https://www.google.com/maps/place/Galp%C3%A3o/@-16.7,-49.3,15z/data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d-16.68!4d-49.26!16s",
			"https://www.openstreetmap.org/?mlat=-16.68&mlon=-49.26#map=17/-16.7/-49.3", "https://www.openstreetmap.org/#map=17/-16.68/-49.26",
			"https://maps.apple.com/?ll=-16.68,-49.26&q=Galp%C3%A3o", "https://waze.com/ul?ll=-16.68%2C-49.26&navigate=yes",
			"geo:-16.68,-49.26?z=17", "geo:0,0?q=-16.68,-49.26(Galp%C3%A3o)",
		):  # fmt: skip
			with self.subTest(colado):
				self.assertEqual(self.marcar(colado=colado), {"latitude": -16.68, "longitude": -49.26, "aviso": None})

	def test_link_encurtado_ou_sem_o_ponto_e_recusado_com_o_que_fazer(self):
		for colado in ("https://maps.app.goo.gl/AbCdEf123", "https://goo.gl/maps/x", "maps.app.goo.gl/AbC", "https://www.google.com/maps/place/Galp%C3%A3o"):
			with self.subTest(colado), self.assertRaisesRegex(frappe.ValidationError, "encurtado.*Abra o link.*copie o endereço comprido"):
				self.marcar(colado=colado)
		for colado in ("Rua Fictícia, 10", "16", "-16, -49", "x" * 5000):
			with self.subTest(colado[:20]), self.assertRaisesRegex(frappe.ValidationError, r"Não achamos a localização.*-16\.68, -49\.26"):
				self.marcar(colado=colado)
		with self.assertRaisesRegex(frappe.ValidationError, "mais de um lugar"):
			self.marcar(colado="https://www.google.com/maps/dir/-16.68,-49.26/-23.55,-46.63/@-20.1,-47.9,7z")

	def test_ponto_fora_do_brasil_e_recusado(self):
		for ponto_ in ({"latitude": 48.85, "longitude": 2.35}, {"colado": "16.68, 49.26"}, {"latitude": "nan", "longitude": -49}, {}):
			with self.subTest(ponto_), self.assertRaisesRegex(frappe.ValidationError, "fora do Brasil"):
				self.marcar(**ponto_)

	def test_ponto_longe_do_cep_avisa_e_nao_impede(self):
		perto = {"latitude": -16.9, "longitude": -49.3}  # 25 km, dentro da área de 35 km deste CEP
		self.assertIsNone(self.marcar(**perto)["aviso"])
		# A mesma folga de 25 km é longe num CEP de uma rua: 25 km a norte do ponto de 01000-000.
		longe = {"latitude": -23.325, "longitude": -46.63}
		self.assertRegex(self.marcar("01000-000", **longe)["aviso"], "fica a 25 km do CEP 01000-000.*Confira")
		self.assertIsNone(self.marcar("99999-999", **longe)["aviso"])  # sem ponto na tabela não há o que comparar
		paradas = self.paradas()
		paradas[1].update(longe)
		self.assertEqual(self.publicar(paradas=paradas)["situacao"], "Publicada")

	def test_o_caminhoneiro_marca_o_ponto_do_frete_externo_sem_ver_os_locais_da_empresa(self):
		self.publicar()
		self.assertEqual(self.como(self.eu, carga.sugerir_ponto, "74000-000")["guardados"], [])
		self.assertIsNone(self.como(self.eu, carga.marcar_ponto, "74000-000", -16.68, -49.26)["aviso"])

	def test_sem_cadastro_ninguem_pede_o_ponto(self):
		for acao, args in ((carga.sugerir_ponto, ["74000-000"]), (carga.marcar_ponto, ["74000-000", -16.68, -49.26])):
			with self.assertRaisesRegex(frappe.PermissionError, "Faça primeiro o seu cadastro"):
				self.como(self.logado(), acao, *args)


class TestConfirmarAoPublicar(ComPontos):
	def test_sem_confirmar_o_ponto_de_cada_parada_nao_publica(self):
		for i, nome in enumerate(("coleta", "entrega")):
			paradas = self.paradas()
			del paradas[i]["latitude"], paradas[i]["longitude"]
			with self.subTest(nome), self.assertRaisesRegex(frappe.ValidationError, f"Confirme o local exato da {nome}"):
				self.publicar(paradas=paradas)
		with self.assertRaisesRegex(frappe.ValidationError, "fora do Brasil"):
			self.publicar(paradas=self.paradas(latitude=48.85, longitude=2.35))
		self.assertEqual(frappe.db.count("Carga"), 0)

	def test_o_ponto_confirmado_fica_na_parada(self):
		minha = self.publicar(paradas=self.paradas(latitude="-16.7012346", longitude="-49.3"))
		self.assertEqual([(p["latitude"], p["longitude"]) for p in minha["paradas"]], [(-16.701235, -49.3), (-23.55, -46.63)])

	def test_mudou_o_cep_a_confirmacao_cai(self):
		doc = frappe.get_doc("Carga", self.publicar()["name"])  # a equipe corrige a Carga no Desk
		doc.paradas[0].cep = "75000000"
		doc.paradas[1].update({"cep": "05000000", "latitude": -23.5, "longitude": -46.7})
		doc.save()
		doc.reload()
		self.assertEqual([(p.latitude, p.longitude) for p in doc.paradas], [(0, 0), (-23.5, -46.7)])

	def test_o_local_fica_guardado_para_a_proxima_carga_da_empresa(self):
		portao = {"latitude": -16.7, "longitude": -49.3}
		self.publicar(paradas=self.paradas(**portao))
		self.publicar(paradas=self.paradas(endereco="Rodovia Fictícia, km 5", latitude=-16.8, longitude=-49.4))
		corrigido = {"latitude": -16.71, "longitude": -49.31}
		self.publicar(paradas=self.paradas(**corrigido))  # o mesmo endereço, com o ponto corrigido: vale o último
		guardados = self.como(self.empresa, carga.sugerir_ponto, "74000-000")["guardados"]
		self.assertEqual(guardados, [
			{"endereco": "Rua Fictícia, 10", "municipio": "Goiânia", "uf": "GO", **corrigido},
			{"endereco": "Rodovia Fictícia, km 5", "municipio": "Goiânia", "uf": "GO", "latitude": -16.8, "longitude": -49.4},
		])  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(self.como(self.gestor(), carga.sugerir_ponto, "74000-000")["guardados"], [])


class TestQuemVeOPonto(ComContrato):
	"""Antes do aceite, só a Empresa dona vê o ponto; o Mural e o convite continuam com o endereço que já mostravam."""

	def pontos(self, ator, nome):
		return [(p.get("latitude"), p.get("longitude")) for p in self.como(ator, carga.ler, nome)["paradas"]]

	def test_o_ponto_so_aparece_para_o_contratado_depois_do_aceite(self):
		confirmados, nada = [(-16.68, -49.26), (-23.55, -46.63)], [(None, None)] * 2
		outro = self.outro_tac()
		no_mural, nome, convite = self.publicar()["name"], self.imediato(), self.publicar(modalidade="Convite")["name"]
		self.como(self.empresa, contratacao.convidar, convite, self.eu.cpf)
		self.assertEqual(self.pontos(self.empresa, nome), confirmados)
		self.assertEqual((self.pontos(self.eu, nome), self.pontos(self.eu, convite)), (nada, nada))
		self.assertEqual(self.como(self.eu, carga.ler, nome)["paradas"][0]["endereco"], "Rua Fictícia, 10")
		self.assertNotIn("latitude", frappe.as_json([self.como(self.eu, carga.mural), self.como(self.eu, contratacao.meus)]))

		self.aceitar(nome)
		self.assertEqual(self.pontos(self.eu, nome), confirmados)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		# A API genérica do Frappe não mostra o ponto nem à Empresa dona: ele sai só por carga.ler.
		for ator, dele in ((self.eu, nome), (outro, no_mural), (self.empresa, no_mural)):
			self.assertNotIn("-16.68", self.pela_api(ator, f"/api/resource/Carga/{dele}").get_data(as_text=True))
			r = self.pela_api(ator, f'{PARADAS}&fields=["name","latitude","longitude"]')
			self.assertNotIn("-16.68", r.get_data(as_text=True))

	def test_pelo_nome_a_api_generica_continua_respondendo(self):
		nome = self.publicar()["name"]
		r = self.pela_api(self.eu, f"/api/method/frappe.client.get?doctype=Carga&name={nome}")
		self.assertEqual((r.status_code, r.json["message"]["paradas"][0]["cep"]), (200, "74000000"))
		self.assertNotIn("-16.68", r.get_data(as_text=True))

	def test_a_api_generica_nao_deixa_descobrir_o_ponto_por_tentativa(self):
		"""Filtrar ou ordenar pela latitude, uma faixa por vez, acharia o ponto sem ele aparecer na resposta. A Parada da
		Carga declara permissão própria só por isto: sem ela, o Frappe não confere o campo do filtro na tabela filha."""
		self.publicar()
		filtro, parada = '[["latitude","<",-16]]', "doctype=Parada%20da%20Carga&parent=Carga"
		for caminho in (
			f"{PARADAS}&filters={filtro}", f"{PARADAS}&or_filters={filtro}", f"{PARADAS}&order_by=latitude asc", f"{PARADAS}&group_by=latitude",
			f'{PARADAS}&filters=[["Parada da Carga","latitude","<",-16]]', f"{PARADAS}&fields=[{{\"MAX\":\"latitude\"}}]",
			'/api/resource/Carga?filters=[["Parada da Carga","latitude","<",-16]]', '/api/resource/Carga?filters=[["paradas.latitude","<",-16]]',
			"/api/resource/Carga?order_by=paradas.latitude asc",
			f"/api/method/frappe.client.get_list?{parada}&filters={filtro}", f"/api/method/frappe.client.get_count?{parada}&filters={filtro}",
			f"/api/method/frappe.client.get_value?{parada}&fieldname=name&filters={filtro}",
			f"/api/method/frappe.desk.reportview.get?{parada}&parent_doctype=Carga&fields=[\"name\"]&filters={filtro}",
			f"/api/method/frappe.desk.reportview.get_count?{parada}&parent_doctype=Carga&fields=[]&filters={filtro}",
			f"/api/v2/document/Parada%20da%20Carga?parent=Carga&filters={filtro}",
			f"/api/method/frappe.client.get?{parada}&filters={filtro}", f"/api/v2/method/frappe.client.get?{parada}&filters={filtro}",
			'/api/method/frappe.client.get?doctype=Carga&filters=[["Parada da Carga","latitude","<",-16]]',
		):  # fmt: skip
			with self.subTest(caminho):
				r = self.pela_api(self.eu, caminho)
				self.assertNotIn(r.status_code, (200, 404), r.get_data(as_text=True)[:300])
