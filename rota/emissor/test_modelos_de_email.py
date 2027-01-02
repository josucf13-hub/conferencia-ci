"""Todo e-mail do app sai por um Email Template do Desk, com o padrão de reserva (rota.nucleo.correio)."""

import re
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date
from frappe.utils.jinja import get_email_from_template

from rota.emissor import modelos_de_email as do_emissor
from rota.nucleo import correio
from rota.nucleo import modelos_de_email as do_nucleo
from rota.nucleo.patches import nome_nota_facil_caminhoneiro

DESTINO = "modelos-de-email@exemplo.com"
QUANDO = "26/12/2026, às 14h40"
VIAGEM = {"origem": "Goiânia", "destino": "Uberlândia", "de": "Goiânia, GO", "para": "Uberlândia, MG"}
CNPJ = "00.000.000/0001-00"
SUSPENSAO = {
	"quem": "A plataforma", "motivo": "dados do cadastro não conferem", "descricao": "O endereço não bate com o da Receita.",
	"suspensa_em": "26/12/2026", "recurso_ate": "02/01/2027", "vinculo_desfeito": False, "certificado_apagado": True,
	"liberados": "Encerrar MDF-e, cancelar, fazer carta de correção e incluir condutor continuam liberados.",
}  # fmt: skip
APARELHO = {"aparelho": "Android, Chrome", "quando": QUANDO}
DO_FRETE = {"marca": "frete", "assunto": "O caminhão chegou à coleta", "texto": "O caminhão do Frete de Goiânia, GO para São Paulo, SP chegou à coleta.", "botao": "Abrir a Viagem", "tela": "frete/viagem?f=FRETE-00012"}
# Dados fictícios de cada modelo, com os ramos que mudam o texto. Também servem para as imagens de conferência.
EXEMPLOS = {
	do_nucleo.AVISO: [{"assunto": "O valor mudou", "texto": "Abra o app.\n\nhttps://exemplo.com/emissor"}],
	do_nucleo.TAREFA: [
		{**DO_FRETE, "assunto": "Candidatura nova", "texto": "Há uma candidatura nova para a Carga de Goiânia, GO para São Paulo, SP. Veja os candidatos em Minhas Cargas.", "botao": "Abrir Minhas Cargas", "tela": "frete/minhas"},
		{**DO_FRETE, "convidado": True, "assunto": "Confirme o recebimento da carga", "texto": "A carga de Goiânia, GO para São Paulo, SP está a caminho. Confirme o recebimento pelo botão.", "botao": "Abrir Entregas para receber", "tela": "frete/entrega?c=codigo-ficticio"},
	],
	do_nucleo.ANDAMENTO: [DO_FRETE],
	do_nucleo.DINHEIRO: [
		{**DO_FRETE, "assunto": "Pagamento não recebido", "texto": "O Contratado marcou o Pagamento final do Frete de Goiânia, GO para São Paulo, SP como não recebido. Envie o comprovante no app.", "botao": "Abrir Pagamentos", "tela": "frete/pagamentos"},
		{**DO_FRETE, "marca": "nota", "assunto": "Cobrança do patrocínio do plano", "texto": "Há uma cobrança de R$ 600,00 do patrocínio do plano, com vencimento em 01/03/2027. Ela cobre 2 pessoas, e a cobertura vale quando for paga.", "botao": "Abrir a tela Patrocínio", "tela": "frete/patrocinio"},
	],
	do_nucleo.SEGURANCA: [{**DO_FRETE, "fixo": True, "assunto": "A sua conta para receber mudou", "texto": "A conta para receber os seus Fretes mudou agora no app. Se não foi você, abra um chamado.", "botao": "Abrir um chamado", "tela": "chamados"}],
	do_nucleo.DECISAO: [{**DO_FRETE, "fixo": True, "assunto": "Decisão do seu recurso", "texto": "A plataforma decidiu o seu recurso. A resposta está no app, em Avisos.", "botao": "Ler no app, em Avisos", "tela": "frete/avisos"}],
	do_nucleo.CODIGO: [{"codigo": "482913", "minutos": 10}],
	do_nucleo.CODIGO_APARELHO: [{"codigo": "750264", "minutos": 10}],
	do_nucleo.CONVITE: [{"codigo": "318204", "dias": 7, "empresa": "Fábrica Lima", "regra": "Nesta primeira versão do app, a mesma pessoa não pode ser caminhoneiro e estar na equipe de uma Empresa."}],
	do_nucleo.CONVITE_DO_MOTORISTA: [{"codigo": "318204", "dias": 7, "empresa": "Fábrica Lima", "motorista": "João"}],
	do_nucleo.CNTA_ABRIU: [{}],
	do_nucleo.CONFIRMAR_A1: [{"certificadora": "Certificadora Fictícia", "cnpj": CNPJ, "ate": "02/01/2027"}],
	do_nucleo.A1_VENCENDO: [{"dias": 7, "validade": "02/01/2027"}],
	do_nucleo.A1_VENCIDO: [{"validade": "25/12/2026"}],
	do_nucleo.A1_REVOGADO: [{"validade": "25/12/2027"}],
	do_nucleo.TESTE_ACABANDO: [{"ate": "29/12/2026"}],
	do_nucleo.PLANO_ATRASADO: [{"vencimento": "20/12/2026", "ate": "27/12/2026"}],
	do_nucleo.COBRANCA_NOVA: [{"valor": "R$ 1.234,56", "vencimento": "05/01/2027"}],
	do_nucleo.DEVOLUCAO_DO_BOLETO: [{"valor": "R$ 1.234,56", "link": "https://exemplo.com/solicitar-estorno/1"}],
	do_nucleo.PAGAMENTO_RECEBIDO: [{"valor": "R$ 1.234,56", "vencimento": "05/01/2027", "pago_em": "04/01/2027", "cobre_ate": "04/02/2027"}],
	do_nucleo.PRIMEIRO_APARELHO: [{**APARELHO, "prova": "certificado"}],
	do_nucleo.OUTRO_APARELHO: [
		{**APARELHO, "prova": "código e PIN"},
		*({**APARELHO, "prova": p, "trocou": True} for p in ("código e PIN", "certificado", "arquivo de chaves")),
	],
	do_nucleo.CNPJ_EM_OUTRA_CONTA: [{"cnpj": CNPJ, "quando": QUANDO}],
	do_nucleo.CONTA_RETOMADA: [{"prova": "certificado", "quando": QUANDO}],
	do_nucleo.VINCULO_ATIVO: [{}],
	do_nucleo.VINCULO_DESFEITO: [{}],
	do_nucleo.CHAVES_NAO_CONFEREM: [{}],
	do_nucleo.ALERTA: [{"alvo": "Autorizadores do CT-e", "motivo": "SVRS: sem resposta\nSVSP: sem resposta", "quando": QUANDO}],
	do_nucleo.ALERTA_RESOLVIDO: [{"alvo": "Autorizadores do CT-e", "quando": QUANDO}],
	do_nucleo.USO_ACIMA: [{"notas": 412, "veiculos": 1, "assinatura": "ficticia"}],
	do_emissor.NOTA_PREPARADA: [{**VIAGEM, "empresa": "Fábrica Lima", "url": "https://exemplo.invalid/emissor/preparada?c=abc"}],
	do_emissor.NOTA_DEVOLVIDA: [{**VIAGEM, "motivo": "O valor combinado foi R$ 1.800"}],
	do_emissor.TAC_TROCOU_A_CONTA: [{**VIAGEM, "antes": "o PIX f***@exemplo.com", "agora": "o banco 001, agência final 01"}],
	do_emissor.ENCERRAR_MDFE: [
		{**VIAGEM, "placa": "ABC1D23", "nota": "ficticia", "chave_nff": None},
		{**VIAGEM, "placa": "ABC1D23", "nota": "ficticia", "chave_nff": "5226" + "0" * 40},
		{**VIAGEM, "placa": "ABC1D23", "nota": "ficticia", "chave_nff": None, "onde": "viagem", "da_empresa": True},
	],
	do_emissor.MOTORISTA_DESCARREGOU: [
		{**VIAGEM, "placa": "ABC1D23", "nota": "ficticia", "motorista": "João", "faltam": faltam} for faltam in (0, 1)
	],
	do_emissor.AVISO_DA_ANTT: [{**VIAGEM, "placa": "ABC1D23", "nota": "ficticia", "avisos": ["A ANTT não achou o CIOT 123456789012."], "multa": "Pode dar multa."}],
	do_emissor.DOCUMENTOS: [{**VIAGEM, "motorista": "João", "documentos": [["DACTE", "PDF em anexo. É o papel do CT-e."], ["DAMDFE", "PDF em anexo. É o papel do MDF-e."]]}],
	do_emissor.SUSPENSA: [SUSPENSAO, {**SUSPENSAO, "quem": "A CNTA", "descricao": None, "vinculo_desfeito": True, "certificado_apagado": False}],
	do_emissor.VOLTOU: [{"vinculo_desfeito": False, "certificado_apagado": True}, {"vinculo_desfeito": True, "certificado_apagado": False}],
	do_emissor.RECURSO_NEGADO: [{"decisao": "Os documentos enviados não batem.", "liberados": SUSPENSAO["liberados"]}],
	do_emissor.CERTIDOES: [{"certidoes": [["Estadual", "10/01/2027 (vence em 15 dias)"], ["Federal", "20/12/2026 (venceu há 6 dias)"]]}],
	do_emissor.RASCUNHO_ANPD: [{"rascunho": "Rascunho da comunicação de incidente de segurança à ANPD.\n\nI. Natureza dos dados afetados: chaves privadas do PAA."}],
}  # fmt: skip


def html(email):
	return get_email_from_template(correio.MOLDURA, email)[0]


class TestModelosDeEmail(IntegrationTestCase):
	def setUp(self):
		correio.semear()
		self.addCleanup(frappe.db.rollback)  # cada teste muda ou apaga modelos do Desk

	def recebido(self):
		return frappe.get_last_doc("E-mail Simulado", {"destino": DESTINO})

	def test_todo_modelo_tem_exemplo_e_sai_inteiro_pelo_do_desk(self):
		self.assertEqual(set(EXEMPLOS), set(correio.modelos()))
		for modelo, casos in EXEMPLOS.items():
			for dados in casos:
				with self.subTest(modelo), patch("frappe.log_error") as erro:
					assunto, email = correio.montar(modelo, dados)
					erro.assert_not_called()  # o padrão gravado no Desk serve como está
					tudo = assunto + email["texto_puro"] + html(email)
					for ruim in ("{{", "None", "\x00", "\u2014"):
						self.assertNotIn(ruim, tudo)
					self.assertTrue(email["previa"] and email["rodape"])

	def test_a_marca_do_cabecalho_existe_e_tem_o_nome_do_app_para_a_imagem_bloqueada(self):
		email = correio.montar(do_nucleo.CODIGO, {"codigo": "482913", "minutos": 10})[1]
		for marca, arquivo, nome in (("nota", "nota.gif", "Nota Fácil Caminhoneiro"), ("frete", "frete.png", "Fechou Frete")):
			src, alt = re.search(r'<img src="([^"]+)"[^>]* alt="([^"]*)"', html({**email, "marca": marca})).groups()
			self.assertEqual((src, alt), (f"{email['imagens']}/{arquivo}", nome))
			self.assertTrue(Path(frappe.get_app_path("rota", "public", "email", arquivo)).is_file())

	def test_com_a_cnta_fechada_o_email_de_outro_aparelho_nao_fala_do_arquivo_de_chaves(self):
		for cnta in (False, True):
			_assunto, email = correio.montar(do_nucleo.OUTRO_APARELHO, {**APARELHO, "prova": "código e PIN", "cnta": cnta})
			self.assertEqual("arquivo de chaves" in email["texto_puro"], cnta)

	def test_dado_de_pessoa_ou_empresa_sai_escapado(self):
		ruim = '<b onclick="x">Lima</b> & Cia'
		dados = {**EXEMPLOS[do_emissor.NOTA_PREPARADA][0], "empresa": ruim, "origem": ruim, "de": ruim}
		_assunto, email = correio.montar(do_emissor.NOTA_PREPARADA, dados)
		self.assertNotIn("<b", html(email).replace("<body", ""))
		self.assertIn("&lt;b onclick=", html(email))
		self.assertIn(ruim, email["texto_puro"])

	def test_nome_com_chaves_sai_literal_e_nao_troca_o_modelo_do_desk(self):
		ruim = "Lima {{ 7*7 }} {{ d.origem }} {% for x in d %}"
		frappe.db.set_value("Email Template", do_emissor.NOTA_PREPARADA, {
			"subject": "Editado para {{ d.empresa }}", "response_html": '{{ titulo("Do Desk") }}{{ texto(d.empresa) }}',
		})  # fmt: skip
		with patch("frappe.log_error") as erro:
			correio.enviar(DESTINO, do_emissor.NOTA_PREPARADA, {**EXEMPLOS[do_emissor.NOTA_PREPARADA][0], "empresa": ruim})
		erro.assert_not_called()
		email = self.recebido()
		self.assertEqual(email.assunto, f"Editado para {ruim}")
		self.assertTrue(email.texto.startswith(f"Do Desk\n\n{ruim}"), email.texto)
		self.assertIn("{{ 7*7 }}", email.html)

	def test_o_editado_no_desk_sai_e_a_atualizacao_nao_apaga(self):
		frappe.db.set_value("Email Template", do_nucleo.CNTA_ABRIU, {
			"subject": "Texto do Josué", "response_html": '{{ titulo("Editado") }} Solto fora das peças {{ depois("Fim") }}',
		})  # fmt: skip
		correio.semear()
		correio.enviar(DESTINO, do_nucleo.CNTA_ABRIU, {})
		email = self.recebido()
		self.assertEqual(email.assunto, "Texto do Josué")
		self.assertTrue(email.texto.startswith("Editado\n\nSolto fora das peças\n\nFim"), email.texto)
		self.assertIn("Solto fora das peças", email.html)

	def test_o_nome_antigo_do_app_sai_do_desk_sem_perder_o_editado(self):
		novo = do_nucleo.PRIMEIRO_APARELHO
		antigo = novo.replace("Nota Fácil Caminhoneiro", "Fechou Nota")
		frappe.delete_doc("Email Template", novo, force=True)
		editado = frappe.get_doc({
			"doctype": "Email Template", "name": antigo, "subject": "Texto do Josué", "use_html": 1,
			"response_html": '{{ titulo("Editado") }}{{ texto("Emite no Fechou Nota.") }}',
		}).insert()  # fmt: skip
		editado.db_set("modified", add_to_date(editado.creation, minutes=1), update_modified=False)  # salvo no Desk depois
		nome_nota_facil_caminhoneiro.execute()
		correio.semear()
		self.assertFalse(frappe.get_all("Email Template", {"name": ["like", "Fechou Nota%"]}))
		correio.enviar(DESTINO, novo, {**APARELHO, "prova": "certificado"})
		email = self.recebido()
		self.assertEqual(email.assunto, "Texto do Josué")
		self.assertTrue(email.texto.startswith("Editado\n\nEmite no Nota Fácil Caminhoneiro."), email.texto)

	def test_o_modelo_que_ninguem_editou_acompanha_a_versao_nova(self):
		assunto, corpo = correio.modelos()[do_nucleo.CODIGO_APARELHO]
		frappe.db.set_value("Email Template", do_nucleo.CODIGO_APARELHO, {"subject": "Velho", "response_html": "velho"}, update_modified=False)
		correio.semear()
		novo = frappe.db.get_value("Email Template", do_nucleo.CODIGO_APARELHO, ["subject", "response_html"])
		self.assertEqual(novo, (assunto, corpo))

	def test_modelo_apagado_ou_quebrado_ainda_entrega_o_codigo(self):
		quebrados = (
			'{{ titulo("Sem fechar" }}', '{{ titulo("Sem o código") }}', "{{ codigo(d.codgo) }}", "",
			'{{ estado("roxo", "x") }}{{ codigo(d.codigo) }}', '{{ marca("outra") }}{{ codigo(d.codigo) }}', None,
		)  # fmt: skip
		for corpo in quebrados:
			with self.subTest(corpo):
				if corpo is None:
					frappe.delete_doc("Email Template", do_nucleo.CODIGO, force=True)
				else:
					frappe.db.set_value("Email Template", do_nucleo.CODIGO, "response_html", corpo)
				with patch("frappe.log_error") as erro:
					correio.enviar(DESTINO, do_nucleo.CODIGO, {"codigo": "482913", "minutos": 10})
				erro.assert_called_once()
				self.assertIn("482913", self.recebido().texto)
				self.assertIn("482913", self.recebido().html)
				frappe.db.delete("E-mail Simulado", {"destino": DESTINO})

	def test_nenhum_envio_sem_modelo(self):
		self.assertRaises(KeyError, correio.enviar, DESTINO, "Assunto solto", {})
		raiz = Path(frappe.get_app_path("rota"))
		envio = re.compile(r"sendmail\(|QueueBuilder|smtplib|make_email|\.adaptador\(\"email\"\)\.enviar")
		fora = [
			str(p.relative_to(raiz)) for p in raiz.rglob("*.py")
			if not p.name.startswith("test_") and p.name != "correio.py" and envio.search(p.read_text())
		]  # fmt: skip
		self.assertEqual(fora, [], "todo e-mail sai por correio.enviar, com um modelo")

	def test_o_de_verdade_vai_sem_a_moldura_do_frappe_e_com_o_texto(self):
		assunto, email = correio.montar(do_nucleo.CODIGO, {"codigo": "482913", "minutos": 10})
		with patch("frappe.sendmail") as sendmail:
			correio.EmailFrappe("email").enviar(DESTINO, assunto, email)
		pedido = sendmail.call_args.kwargs
		self.assertEqual((pedido["raw_html"], pedido["add_css"], pedido["template"]), (True, False, correio.MOLDURA))
		corpo, texto = get_email_from_template(pedido["template"], pedido["args"])
		self.assertIn("482913", corpo)
		self.assertIn("482913", texto)
