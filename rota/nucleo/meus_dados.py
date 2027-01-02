"""Baixar meus dados (LGPD, art. 18, II, "acesso aos dados", e art. 19, § 2º, I, "por meio eletrônico").

Um arquivo HTML, que abre em qualquer celular, com o que o app guarda da pessoa logada e só dela. Fora daqui, por
regra: certificado, senha, PIN e chaves, que o app não mostra a ninguém, e dado de terceiro (o proprietário do
veículo, quem a pessoa convidou, as partes das Notas). A Nota entra pelo resumo: o XML e o PDF saem em Notas.
O que fica de fora vai no fim do arquivo, com o motivo (`fora`). Essa lista é a mesma para todo mundo: o que muda de uma
pessoa para outra diria que existe algo guardado (uma denúncia, por exemplo).
O Emissor e o Frete acrescentam as seções deles pelo hook `rota_meus_dados`:
função(caminhoneiros, emitentes), com os nomes dos registros da pessoa, devolve [secao(...), fora(...)].

Texto livre: sai o que a pessoa escreveu e o que o app já mostra a ela. DocType ou campo novo sem decisão escrita reprova
em `rota/tests/test_meus_dados.py`.
"""

import re
from collections import namedtuple

import frappe
from frappe import _
from frappe.utils import escape_html, now_datetime

from rota.nucleo import auditoria, cadastro, formatos
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.isolamento import NINGUEM

# O que nunca sai, em nenhuma seção: a lista é conferida em `secao`, então um campo novo destes quebra na hora.
PROIBIDOS = ("chave", "pem", "senha", "pin", "secret", "hmac", "token", "impressao", "proprietario", "sal")

Secao = namedtuple("Secao", "titulo rotulos linhas doctype campos")
Fora = namedtuple("Fora", "titulo motivo doctypes")


def secao(titulo, doctype, filtros, campos, ler=None):
	"""Os registros de um DocType, com os rótulos dele. Quem chama garante que `filtros` só acha o que é da pessoa.
	`ler`: {campo: função}, para o que o banco guarda cifrado."""
	for campo in campos:
		if set(re.split(r"[\W_]+", campo)) & set(PROIBIDOS):
			raise ValueError(f"{doctype}.{campo} não pode sair em Baixar meus dados")
	nomes = [campo.split(" as ")[-1] for campo in campos]
	rotulos, tipos = zip(*(_rotulo_e_tipo(doctype, campo) for campo in campos), strict=True)
	linhas = frappe.get_all(doctype, filters=filtros, fields=list(campos), order_by="creation", as_list=True)
	linhas = [
		[formatos.do_campo(nome, tipo, ler[nome](valor) if ler and nome in ler else valor) for nome, tipo, valor in zip(nomes, tipos, linha, strict=True)]
		for linha in linhas
	]
	return Secao(titulo, list(rotulos), linhas, doctype, tuple(campos))


def fora(titulo, motivo, *doctypes):
	"""O que o app guarda e o arquivo não traz, com o motivo. Nunca depende de quem pediu nem do que há no banco."""
	return Fora(titulo, motivo, doctypes)


def _rotulo_e_tipo(doctype, campo):
	origem, _as, nome = campo.partition(" as ")
	meta, nome = frappe.get_meta(doctype), nome or origem
	if nome == "creation":
		return _("Desde"), "Datetime"
	if origem in ("name", "parent"):  # o código do registro, com o nome do que ele é
		return _(nome.capitalize()), "Data"
	if "." in origem and not meta.has_field(nome):  # o campo de outro DocType, pela ligação
		ligacao, nome = origem.split(".")
		meta = frappe.get_meta(meta.get_field(ligacao).options)
	return _(meta.get_label(nome)), getattr(meta.get_field(nome), "fieldtype", "Data")


@frappe.whitelist(methods=["GET"])
def baixar():
	"""O arquivo com os dados de quem está logado. O pedido fica no histórico de segurança da conta."""
	pessoa = frappe.get_doc("Pessoa", exigir_logada("cpf").name)
	partes = juntar(pessoa)
	auditoria.registrar("Dados pessoais baixados", documento=pessoa)
	frappe.local.response.filename = "meus-dados.html"
	frappe.local.response.filecontent = _html(partes).encode()
	frappe.local.response.type = "download"


def juntar(pessoa):
	"""[Secao ou Fora] do Núcleo e dos módulos, na ordem do arquivo."""
	caminhoneiros = frappe.get_all("Caminhoneiro", {"pessoa": pessoa.name}, pluck="name")
	emitentes = frappe.get_all("Emitente", {"pessoa": pessoa.name}, pluck="name")
	# O da Empresa é dela, e não da pessoa; menos o do produtor rural, que é a própria pessoa, com o CPF (#123).
	empresas = frappe.get_all("Empresa", {"emitente": ["in", [*emitentes, NINGUEM]]}, ["emitente", "cpf"])
	da_empresa = {e.emitente for e in empresas if e.cpf != pessoa.cpf}
	emitentes = [e for e in emitentes if e not in da_empresa]
	partes = _do_nucleo(pessoa, caminhoneiros, emitentes)
	for funcao in frappe.get_hooks("rota_meus_dados"):
		partes += frappe.get_attr(funcao)(caminhoneiros, emitentes)
	return partes


def _do_nucleo(pessoa, caminhoneiros, emitentes):
	da_pessoa = {"pessoa": pessoa.name}
	dos_caminhoneiros = {"caminhoneiro": ["in", [*caminhoneiros, NINGUEM]]}
	dos_emitentes = {"emitente": ["in", [*emitentes, NINGUEM]]}
	assinaturas = frappe.get_all("Assinatura", dos_emitentes, pluck="name")
	acessos = frappe.get_all("Acesso do Contador", da_pessoa, pluck="name")
	vinculo = secao(_("Vínculo com a CNTA"), "Vinculo PAA", dos_emitentes, ("cpf", "situacao", "enviado_em", "ativo_em", "encerrado_em"))
	return [
		secao(_("Conta"), "Pessoa", {"name": pessoa.name}, ("cpf", "email", "situacao", "creation", "papel_ativo", "avisos", "localizacao_texto", "termos_versao", "termos_aceitos_em")),
		secao(
			_("Cadastro"), "Caminhoneiro", da_pessoa,
			("cpf", "nome", "celular", "entidade_origem", "entidade_situacao", "entidade_desde", "entidade_aceite_em", "rntrc",
			 "rntrc_do_cnpj", "pix", "banco", "agencia", "caminho", "aviso_cnta", "aviso_email", "avisado_em", "lembrete_mdfe",
			 "whatsapp_aceito"),
		),
		secao(_("Produtor rural com o seu CPF"), "Empresa", {"cpf": pessoa.cpf}, ("cpf", "razao_social", "rntrc", "telefone", "pix", "banco", "agencia", "entidade_origem", "creation")),
		secao(_("Veículos"), "Veiculo", dos_caminhoneiros, ("tipo", "placa", "tara", "cap_kg", "eixos", "tp_rod", "tp_car", "uf")),
		secao(_("Apólices"), "Apolice", dos_caminhoneiros, ("seguradora", "seguradora_cnpj", "apolice")),
		secao(
			_("Quem emite as Notas"), "Emitente", {"name": ["in", [*emitentes, NINGUEM]]},
			("cnpj", "cpf", "razao_social", "mei", "mei_buscado_em", "regime", "inscricao_estadual", "inscricao_municipal", "credito_presumido_icms",
			 "logradouro", "numero", "complemento", "bairro", "municipio", "uf", "cep",
			 "regime_regular_ibscbs", "aliquota_simples", "aliquota_ibs_simples", "aliquota_cbs_simples", "suspenso", "motivo_suspensao", "liberacao_cte", "liberacao_uf", "liberacao_testada_em", "liberacao_confirmada_em"),
		),
		secao(_("Certificados (só a situação)"), "Certificado", dos_emitentes, ("titular", "situacao", "validade", "emissor", "arquivo", "creation", "removido_em")),
		*([vinculo] if cadastro.cnta_ativa() or vinculo[2] else []),  # fechado, só para quem já teve um
		secao(_("O seu vínculo na SVRS"), "Espelho PAA", {"cpf": pessoa.cpf}, ("cpf", "situacao", "serie", "atualizado_em")),
		secao(_("Aparelhos"), "Aparelho", da_pessoa, ("app", "descricao", "situacao", "registrado_em", "desconectado_em")),
		secao(_("Celulares que recebem avisos"), "Celular do Aviso", da_pessoa, ("sistema", "creation")),
		secao(_("Avisos"), "Aviso", da_pessoa, ("creation", "papel", "tipo", "assunto", "texto", "situacao", "canais", "lido_em")),
		secao(_("Plano"), "Assinatura", dos_emitentes, ("cnpj", "situacao", "teste_ate", "emite_ate", "pausada_em", "ciclo", "valor", "preco_veiculo", "preco_fixo", "desconto_anual", "assinada_em", "cancelada_em")),
		secao(_("Cobranças"), "Cobranca da Assinatura", {"parent": ["in", [*assinaturas, NINGUEM]]}, ("vencimento", "valor", "situacao", "forma", "paga_em")),
		secao(
			_("Plano pago por outra pessoa"), "Cobertura", dos_caminhoneiros,
			("cnpj", "situacao", "inicio", "entra_em", "pago_desde", "pago_ate", "fim", "motivo", "creation"),
		),
		secao(_("Empresas de que você participa"), "Membro da Empresa", {"cpf": pessoa.cpf}, ("empresa.razao_social as empresa", "papel", "pode_emitir", "situacao", "email", "creation", "removido_em")),
		secao(
			_("Empresas que têm você como motorista"), "Motorista", {"cpf": pessoa.cpf},
			("empresa.razao_social as empresa", "nome", "cpf", "celular", "email", "empregado", "empregado_desde", "acesso",
			 "convite_enviado_em", "convite_vence_em", "aceito_em"),
		),
		secao(_("Convites que você recebeu como contador"), "Acesso do Contador", da_pessoa, ("cpf", "email", "situacao", "creation", "aceito_em", "retirado_em")),
		secao(_("Chaves de contador que você criou"), "Chave do Contador", {"acesso": ["in", [*acessos, NINGUEM]]}, ("final", "creation", "vence_em", "revogada_em")),
		secao(_("Parceiros a que você tirou a permissão"), "Permissao Retirada", da_pessoa, ("parceiro.nome as parceiro", "creation")),
		secao(_("Pedidos de ajuda"), "Chamado", da_pessoa, ("ticket", "assunto", "tipo", "creation", "enviado_em", "prazo")),
		secao(_("Códigos para entrar"), "Codigo de Acesso", {"cpf": pessoa.cpf}, ("creation", "canal", "usado", "expira_em", "tentativas")),
		secao(_("Histórico de segurança"), "Evento de Auditoria", da_pessoa, ("momento", "acao", "papel", "dados.ip as ip", "dados.aparelho as aparelho")),
		fora(_("Certificado, senha, PIN e chaves"), _("São segredos. Não saem do app nem para você.")),
		fora(
			_("Dados de outras pessoas"),
			_("Proprietário do veículo, contador e motorista que você cadastrou, e as partes das Notas. Os dados são delas, e cada uma pede os seus."),
		),
		fora(_("O que é de uma Empresa ou de uma Entidade"), _("O cadastro, a frota, as Notas e o plano são dela. Quem cuida dela vê no app."), "Entidade", "Patrocinador"),
		fora(
			_("O detalhe de cada ação do histórico, e o que outra pessoa fez no app citando o seu CPF"),
			_("O detalhe pode citar outra pessoa, e o histórico de cada conta é de quem fez a ação."), "Dados do Evento",
		),
		fora(_("De onde alguém tentou entrar com o seu CPF"), _("O e-mail e o endereço de internet podem ser de outra pessoa. Se desconfiar de algo, fale com a gente em Ajuda.")),
		fora(_("Códigos que o app usa por dentro"), _("Servem para ligar um registro ao outro, cobrar e conferir arquivos.")),
		fora(_("A tabela pública do RNTRC, da ANTT"), _("O app guarda a tabela inteira, que é pública e traz o CPF com partes escondidas."), "RNTRC da ANTT"),
	]  # fmt: skip


def _html(tudo):
	partes, secoes, de_fora = [], [x for x in tudo if isinstance(x, Secao)], [x for x in tudo if isinstance(x, Fora)]
	for titulo, rotulos, linhas, *_resto in secoes:
		if not linhas:
			continue
		partes.append(f"<h2>{escape_html(titulo)}</h2>")
		if len(linhas) == 1:
			partes.append("<dl>" + "".join(f"<dt>{escape_html(r)}</dt><dd>{escape_html(v) or '-'}</dd>" for r, v in zip(rotulos, linhas[0], strict=True)) + "</dl>")
			continue
		corpo = "".join("<tr>" + "".join(f"<td>{escape_html(v)}</td>" for v in linha) + "</tr>" for linha in linhas)
		partes.append("<div><table><tr>" + "".join(f"<th>{escape_html(r)}</th>" for r in rotulos) + f"</tr>{corpo}</table></div>")
	vazias = ", ".join(titulo for titulo, _rotulos, linhas, *_resto in secoes if not linhas)
	lista = "".join(f"<dt>{escape_html(x.titulo)}</dt><dd>{escape_html(x.motivo)}</dd>" for x in de_fora)
	return f"""<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{_("Meus dados")}</title>
<style>body{{font:17px/1.5 sans-serif;max-width:60rem;margin:auto;padding:16px}}dt{{font-weight:700}}dd{{margin:0 0 8px}}div{{overflow:auto}}
table{{border-collapse:collapse}}td,th{{border:1px solid #999;padding:6px;text-align:left}}</style>
<h1>{_("Meus dados")}</h1>
<p>{_("Cópia do que o app guarda sobre você, feita em {0}.").format(formatos.data_hora(now_datetime()))}</p>
<p>{_("O XML e o PDF das suas Notas você baixa em Notas. O texto dos pedidos de ajuda fica no nosso sistema de atendimento: peça a cópia em Ajuda.")}</p>
{"".join(partes)}
<p>{_("Sem registro: {0}.").format(escape_html(vazias)) if vazias else ""}</p>
<h2>{_("O que ficou de fora, e por quê")}</h2>
<p>{_("Esta lista é a mesma para todo mundo: não quer dizer que exista algo assim sobre você.")}</p>
<dl>{lista}</dl></html>"""
