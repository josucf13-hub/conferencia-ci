"""O seed do Frete (#127): roda, roda de novo sem duplicar, cada login vê o que o guia promete e `apagar` limpa.

MariaDB de verdade e os simuladores de sempre. O teste mexe no site de teste inteiro (o seed apaga e cria o que é dele),
então devolve a Configuração, as tabelas de referência e o resto como achou.
"""

import frappe
from frappe.tests import IntegrationTestCase

from rota.emissor import demonstracao as emissor
from rota.frete import atribuicao, carga, contratacao, demonstracao, filas, pagamento
from rota.nucleo import adaptadores, contador

CONFIG = adaptadores.CONFIG
LIGADOS = (
	"ambiente", "cobranca_ativa", "paa_ativo", "plano_preco_veiculo", "plano_preco_fixo", "raizes_icp_brasil", "cnta_cnpj",
	"cnta_razao_social", "cnta_a1_cnpj", "cnta_a1_validade", "cnta_a1_titular", "frete_ligado", "produtor_rural_ligado",
)  # fmt: skip
REFERENCIAS = ("Coeficiente do Piso", "Tabela do Piso", "Ponto do CEP", "RNTRC da ANTT")  # o seed enche, se estiverem vazias
PAGAMENTO_FINAL = "Pagamento final"
SENTINELA = "Entidade que não é da demonstração"  # não é da demonstração: o `apagar` não pode tirar


# Os doctypes de referência: o seed enche e o `apagar` deixa (a tabela do Ipea, a da ANTT e a do piso são dados oficiais).
DE_REFERENCIA = ("Tabela do Piso", "Coeficiente do Piso", "Ponto do CEP", "RNTRC da ANTT", "Valor da Estadia")


def do_frete():
	"""Todo DocType do módulo Frete que guarda registro (as tabelas filhas contam junto, pelo pai)."""
	nomes = frappe.get_all("DocType", {"module": "Frete", "issingle": 0, "istable": 0}, pluck="name")
	return [n for n in nomes if n not in DE_REFERENCIA]


class TestDemonstracao(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		antes = frappe.db.get_singles_dict(CONFIG)  # sem cast: data vazia voltaria como 0001-01-01
		cls.config = {campo: antes.get(campo) for campo in LIGADOS}
		cls.idioma = frappe.db.get_single_value("System Settings", "language")
		cls.vazias = [d for d in REFERENCIAS if not frappe.db.count(d)]
		cls.sem_respostas = not frappe.db.count("Resposta do Simulador")  # o seed escolhe e devolve a do autorizador

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		demonstracao.apagar()
		frappe.db.delete("Entidade", {"name": SENTINELA})
		for doctype in self.vazias:
			frappe.db.delete(doctype)
		frappe.db.delete("Singles", {"doctype": ["in", ["Tabela do RNTRC", "Fonte dos Pontos"]]})
		if self.sem_respostas:
			frappe.db.delete("Resposta do Simulador", {"parent": CONFIG})
		frappe.db.set_single_value(CONFIG, {k: v for k, v in self.config.items() if v})
		vazios = [k for k, v in self.config.items() if not v]
		frappe.db.delete("Singles", {"doctype": CONFIG, "field": ("in", vazios)})
		if not self.config["cnta_a1_cnpj"]:  # o A1 fictício que o seed enviou
			frappe.db.delete("__Auth", {"doctype": CONFIG, "fieldname": "cnta_a1_envelope"})
		frappe.clear_document_cache(CONFIG, CONFIG)
		frappe.db.set_single_value("System Settings", "language", self.idioma)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o seed faz commit; o teste devolve o site como achou

	def contagem(self):
		return {d: frappe.db.count(d) for d in (*do_frete(), "Empresa", "Caminhoneiro", "Pessoa", "Nota", "Entidade")}

	def como(self, chave, funcao, *args, **kwargs):
		"""Como a pessoa logada: `chave` de PESSOAS, ou "motorista"."""
		pessoa = emissor.MOTORISTA if chave == "motorista" else (emissor.PESSOAS.get(chave) or emissor.NOVOS[chave])
		ator = frappe._dict(usuario=frappe.db.get_value("Pessoa", {"cpf": pessoa["cpf"]}, "usuario"))
		return emissor._como(ator, funcao, *args, **kwargs)

	def test_semear_de_novo_nao_duplica_e_apagar_deixa_o_site_como_estava(self):
		frappe.db.delete("Entidade", {"name": SENTINELA})  # sobra de uma rodada que parou no meio
		sentinela = frappe.get_doc({"doctype": "Entidade", "nome": SENTINELA, "convite": "x" * 12}).insert()
		antes = self.contagem()
		demonstracao.semear()
		primeira = self.contagem()
		demonstracao.semear()
		self.assertEqual(self.contagem(), primeira)
		self.assertGreater(sum(primeira.values()), sum(antes.values()))
		demonstracao.apagar()
		self.assertEqual(self.contagem(), antes)
		self.assertTrue(frappe.db.exists("Entidade", sentinela.name))

	def test_nao_roda_em_producao_e_nao_cria_nada(self):
		frappe.db.set_single_value(CONFIG, "ambiente", "Produção")
		antes = self.contagem()
		for funcao in (demonstracao.semear, demonstracao.apagar):
			with self.assertRaisesRegex(frappe.ValidationError, "Produção"):
				funcao()
		self.assertEqual(self.contagem(), antes)

	def test_cada_login_ve_o_que_o_guia_promete(self):
		demonstracao.semear()
		# O João: Mural, convite, e Fretes em cada situação, com o pagamento final a receber.
		mural = self.como("tac_cnpj", carga.mural)
		self.assertGreaterEqual(len(mural), 2)
		fretes = self.como("tac_cnpj", contratacao.meus)["fretes"]
		situacoes = {f["situacao"] for f in fretes}
		self.assertTrue({"Convidado", "Contratado", "Em execução", "Cancelado"} <= situacoes, situacoes)
		dinheiro = self.como("tac_cnpj", pagamento.meus)
		parcelas = {(p["parcela"], p["situacao"]) for f in dinheiro["a_receber"] for p in f["parcelas"]}
		self.assertIn((PAGAMENTO_FINAL, "A pagar"), parcelas)  # ainda sem o Recebi, do lado de quem recebe
		self.assertTrue(frappe.db.exists("Contestacao do Pagamento", {"parcela": PAGAMENTO_FINAL}))  # o "Não recebi"
		self.assertGreaterEqual(frappe.db.count("Avaliacao do Frete"), 2)  # os dois lados
		self.assertTrue(frappe.db.exists("Ocorrencia", {"tipo": "Pane"}))
		self.assertTrue(frappe.db.exists("Estadia") or frappe.db.exists("Parada da Viagem", {"chegou_em": ["<", frappe.utils.add_to_date(None, hours=-8)], "saiu_em": ["is", "not set"]}))
		# A Fábrica Lima: as Cargas com candidatos, e o Frete cancelado e o que espera o CIOT.
		self.assertGreaterEqual(len(self.como("gestor_sem_frota", carga.minhas)), 5)
		self.assertEqual(frappe.db.count("Candidatura"), 2)
		self.assertTrue(frappe.db.exists("Frete", {"situacao": "Cancelado"}))
		# A Transportadora: dois Fretes a atribuir, e o Motorista com uma Viagem esperando e outra que aceitou.
		self.assertGreaterEqual(frappe.db.count("Viagem", {"situacao": "A atribuir"}), 2)
		do_jose = self.como("motorista", atribuicao.minhas)["viagens"]
		self.assertEqual(len(do_jose), 3)  # a na estrada, a que aceitou e a que espera
		# A Entidade: admin, membro aprovado, pedido da Maria e convite de patrocínio.
		self.assertTrue(frappe.db.exists("Admin da Entidade", {"entidade": emissor.ENTIDADE, "cpf": emissor.NOVOS["admin_entidade"]["cpf"]}))
		self.assertTrue(frappe.db.exists("Cobertura", {"situacao": "Convidada"}))
		# O produtor rural publicou, e o contador convidado aceitou os dois convites.
		self.assertTrue(frappe.db.exists("Carga", {"empresa": frappe.db.get_value("Empresa", {"cpf": emissor.NOVOS["produtor_rural"]["cpf"]}), "modalidade": "Candidatura"}))
		self.assertEqual(len(self.como("contador_convidado", contador.meus)["emitentes"]), 2)

	def abertos_por_placa(self):
		"""{placa: MDF-e autorizados e ainda não encerrados}: a SEFAZ rejeita dois para a mesma placa e o mesmo estado."""
		linhas = frappe.db.sql(
			"""select v.placa, count(*) from `tabNota` n join `tabDocumento da Nota` d on d.parent = n.name
			join `tabVeiculo` v on v.name = n.veiculo
			where d.tipo = 'MDF-e' and d.situacao = 'Autorizado' group by v.placa""",
		)  # fmt: skip
		return dict(linhas)

	def abertos_do_joao(self):
		joao = frappe.db.get_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": emissor.PESSOAS["tac_cnpj"]["cpf"]})})
		return frappe.db.sql(
			"""select count(*) from `tabNota` n join `tabDocumento da Nota` d on d.parent = n.name
			where d.tipo = 'MDF-e' and d.situacao = 'Autorizado' and n.caminhoneiro = %s""",
			joao,
		)[0][0]

	def test_cada_pessoa_da_demonstracao_tem_o_seu_cpf(self):
		cpfs = [p["cpf"] for p in (*emissor.PESSOAS.values(), *emissor.NOVOS.values(), emissor.MOTORISTA)]
		self.assertEqual(sorted(cpfs), sorted(set(cpfs)))

	def test_nenhuma_placa_fica_com_mais_MDFe_aberto_que_no_seed_do_emissor_e_o_joao_fica_como_nele(self):
		emissor.semear()
		antes, do_emissor = self.abertos_por_placa(), self.abertos_do_joao()
		demonstracao.semear()
		depois = self.abertos_por_placa()
		# A placa que só o Frete usa tem no máximo um; a do Emissor não passa do que o seed dele já deixava.
		self.assertEqual([v for v, n in depois.items() if n > max(1, antes.get(v, 0))], [], depois)
		self.assertEqual(self.abertos_do_joao(), do_emissor)

	def test_ninguem_dirige_mais_de_uma_viagem_na_estrada(self):
		demonstracao.semear()
		na_estrada = frappe.db.get_values("Viagem", {"situacao": ["in", ["Em trânsito", "Interrompida"]]}, "condutor", pluck=True)
		self.assertTrue(na_estrada)  # a do Motorista
		self.assertEqual(len(na_estrada), len(set(na_estrada)), na_estrada)

	def test_a_equipe_ve_uma_fila_no_prazo_e_uma_vencida_nos_cartoes_da_visao_geral(self):
		demonstracao.semear()
		contagens = {
			(doctype, vencidos): filas.cartao({"fila": doctype, "vencidos": vencidos})["value"]
			for doctype in filas.FILAS for vencidos in (0, 1)
		}  # fmt: skip
		self.assertGreaterEqual(contagens["Denuncia", 1], 1)
		self.assertGreaterEqual(contagens["Contestacao do Pagamento", 0], 1)
		self.assertEqual(contagens["Contestacao do Pagamento", 1], 0)
		self.assertTrue(frappe.db.exists("Alerta", {"alvo": "Denúncias"}))
		# A fila de Ocorrências sem movimento: um caso esperando as partes e um que a equipe já pode encerrar.
		self.assertEqual((contagens["Ocorrencia sem Movimento", 0], contagens["Ocorrencia sem Movimento", 1]), (2, 1))
