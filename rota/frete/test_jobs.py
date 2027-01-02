"""Um item com erro não prende os outros, em cada job do Frete que percorre uma lista (P3).

Os registros entram direto no banco, dois por job, com o mínimo para o job achar cada um. O passo que o job dá em cada item
falha sempre: o segundo só é visto se o primeiro não parou o job.
"""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, getdate, now_datetime

from rota.frete import avaliacao, cancelamento, carga, ciot, ciot_gerado, contratacao, entidade, filas, pagamento, periodo, recebedor
from rota.frete.test_publicar_carga import ComCarga
from rota.nucleo import avisos


class TestUmComErro(ComCarga):
	def dois(self, doctype, **campos):
		nomes = [frappe.generate_hash(length=10) for _ in range(2)]
		for nome in nomes:
			frappe.get_doc({"doctype": doctype, "name": nome, **campos}).db_insert()
			self.addCleanup(self._apagar, doctype, nome)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return nomes

	def _apagar(self, doctype, nome):
		frappe.db.delete(doctype, {"name": nome})
		frappe.db.delete("Error Log", {"method": ["like", f"%{nome}%"]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def todos(self, nomes, onde, passo, job, *args):
		vistos = set()

		def falha(*recebidos):
			vistos.update(x if isinstance(x, str) else getattr(x, "name", None) for x in recebidos)
			raise ValueError("este item tem problema")

		with patch.object(onde, passo, side_effect=falha):
			job(*args)
		self.assertLessEqual(set(nomes), vistos)

	def test_a_carga_que_vence(self):
		nomes = self.dois("Carga", situacao="Publicada", coleta_fim=add_to_date(now_datetime(), hours=-1))
		self.todos(nomes, carga, "_gravar", carga.vencer)

	def test_o_piso_que_mudou_e_a_tabela_nova_fica(self):
		nomes = self.dois("Carga", situacao="Publicada", coleta_fim=add_to_date(now_datetime(), hours=9))
		self.todos(nomes, carga, "_refazer_o_piso", carga.recalcular_pisos)
		with patch.object(carga, "_refazer_o_piso", side_effect=ValueError("esta Carga tem problema")):
			tabela = self.tabela_ficticia(aumento=1)
		self.assertTrue(frappe.db.exists("Tabela do Piso", tabela.name))

	def test_o_convite_e_a_candidatura_que_vencem(self):
		self.todos(self.dois("Frete", situacao="Convidado", convite_vence_em=add_to_date(now_datetime(), hours=-1)), contratacao, "_travado", contratacao.vencer)
		vencida = self.dois("Carga", situacao="Vencida")[0]
		self.todos(self.dois(contratacao.CANDIDATURA, situacao="Enviada", carga=vencida), contratacao, "_gravar", contratacao.vencer)

	def test_o_contrato_por_periodo_que_acaba(self):
		nomes = self.dois(periodo.DOCTYPE, situacao=periodo.PROPOSTO, termina_em=add_to_date(now_datetime(), hours=-1))
		self.todos(nomes, contratacao, "_travado", periodo.vencer)

	def test_a_avaliacao_que_apareceu(self):
		nomes = self.dois(avaliacao.AVALIACAO, aparece_em=add_to_date(now_datetime(), hours=-1))
		self.todos(nomes, avaliacao, "_avisar_o_avaliado", avaliacao.avisar)

	def test_o_pedido_de_entrada_sem_resposta(self):
		antes = add_to_date(now_datetime(), days=-5)
		nomes = self.dois("Caminhoneiro", entidade_origem="Entidade de teste", entidade_aceite_em=antes, entidade_desde=antes)
		self.todos(nomes, entidade, "_situacao", entidade.aprovar_sozinho)

	def test_a_contestacao_que_vai_para_a_equipe(self):
		nomes = self.dois(pagamento.CONTESTACAO, situacao=pagamento.COM_A_EMPRESA, responder_ate=add_to_date(now_datetime(), hours=-1))
		self.todos(nomes, pagamento, "_travado", pagamento.levar_a_equipe)

	def test_a_vespera_da_coleta_e_o_ciot_a_encerrar(self):
		de_amanha = self.dois("Carga", situacao="Contratada", coleta_inicio=f"{add_days(getdate(), 1)} 08:00:00")[0]
		self.todos(self.dois("Frete", situacao="Contratado", carga=de_amanha), ciot, "_conferir", ciot.avisar_na_vespera)
		self.todos(self.dois("Frete", situacao="Concluído", concluido_em=add_days(now_datetime(), -1)), ciot, "pedir_o_encerramento", ciot.lembrar_a_encerrar)

	def test_o_caminhao_perto_das_24_horas_na_coleta(self):
		nomes = self.dois("Viagem", situacao="Na coleta", carga="Carga de teste")
		self.todos(nomes, cancelamento, "_coleta", cancelamento.acompanhar)

	def test_o_ciot_da_empresa_equiparada(self):
		nomes = self.dois("Frete", situacao="Contratado", transportadora="Empresa de teste")
		self.todos(nomes, ciot_gerado, "acertar", ciot_gerado.reconferir, "Empresa de teste")

	def test_o_link_de_cada_destinatario(self):
		nomes = self.dois(recebedor.CONVITE, viagem="Viagem de teste", parada="Entrega de teste", email="recebimento@exemplo.com")
		with patch.object(recebedor, "_a_caminho", return_value=True):
			self.todos(nomes, recebedor, "_mandar_link", recebedor.avisar, frappe._dict(name="Viagem de teste"))

	def test_as_filas_da_equipe(self):
		self.todos(filas.FILAS.values(), filas.alertas, "fechar", filas.conferir)

	def test_o_aviso_que_a_fila_perdeu(self):
		nomes = self.dois(avisos.DOCTYPE, situacao=avisos.A_ENVIAR, creation=add_to_date(now_datetime(), minutes=-6))
		self.todos(nomes, avisos, "enviar", avisos.conferir)

	def test_o_que_o_job_de_cinco_minutos_procura_tem_indice(self):
		procurados = {
			"Cancelamento do Frete": ("situacao", "conta", "contratante", "caminhoneiro", "transportadora"), "Ocorrencia": ("conta",), "Carga Recusada": ("situacao",),
			"Admin da Entidade": ("cpf", "pessoa"), "Suspensao da Entidade": ("caminhoneiro",),
		}  # fmt: skip
		sem = [f"{d}.{c}" for d, campos in procurados.items() for c in campos if not frappe.db.get_column_index(f"tab{d}", c, unique=False)]
		self.assertEqual(sem, [])
