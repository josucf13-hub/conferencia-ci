"""Baixar meus dados (LGPD, art. 18, II, "acesso aos dados", e art. 19, § 2º, I, "por meio eletrônico").

Um arquivo HTML, que abre em qualquer celular, com o que o app guarda da pessoa logada e só dela. Fora daqui, por
regra: certificado, senha, PIN e chaves, que o app não mostra a ninguém, e dado de terceiro (o proprietário do
veículo, quem a pessoa convidou, as partes das Notas). A Nota entra pelo resumo: o XML e o PDF saem em Notas.
O Emissor e o Frete acrescentam as seções deles pelo hook `rota_meus_dados`:
função(caminhoneiros, emitentes), com os nomes dos registros da pessoa, devolve [secao(...)].
"""

import re

import frappe
from frappe import _
from frappe.utils import escape_html, now_datetime

from rota.nucleo import auditoria, cadastro, formatos
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.isolamento import NINGUEM

# O que nunca sai, em nenhuma seção: a lista é conferida em `secao`, então um campo novo destes quebra na hora.
PROIBIDOS = ("chave", "pem", "senha", "pin", "secret", "hmac", "token", "impressao", "proprietario", "sal")


def secao(titulo, doctype, filtros, campos):
	"""Os registros de um DocType, com os rótulos dele. Quem chama garante que `filtros` só acha o que é da pessoa."""
	for campo in campos:
		if set(re.split(r"[\W_]+", campo)) & set(PROIBIDOS):
			raise ValueError(f"{doctype}.{campo} não pode sair em Baixar meus dados")
	meta = frappe.get_meta(doctype)
	nomes = [campo.split(" as ")[-1] for campo in campos]
	rotulos = [_("Desde") if nome == "creation" else _(meta.get_label(nome)) for nome in nomes]
	tipos = ["Datetime" if nome == "creation" else getattr(meta.get_field(nome), "fieldtype", "Data") for nome in nomes]
	linhas = frappe.get_all(doctype, filters=filtros, fields=list(campos), order_by="creation", as_list=True)
	return titulo, rotulos, [
		[formatos.do_campo(nome, tipo, valor) for nome, tipo, valor in zip(nomes, tipos, linha, strict=True)] for linha in linhas
	]


@frappe.whitelist(methods=["GET"])
def baixar():
	"""O arquivo com os dados de quem está logado. O pedido fica no histórico de segurança da conta."""
	pessoa = frappe.get_doc("Pessoa", exigir_logada("cpf").name)
	da_empresa = frappe.get_all("Empresa", pluck="emitente", filters={"emitente": ["is", "set"]})
	caminhoneiros = frappe.get_all("Caminhoneiro", {"pessoa": pessoa.name}, pluck="name")
	emitentes = frappe.get_all("Emitente", {"pessoa": pessoa.name, "name": ["not in", [*da_empresa, ""]]}, pluck="name")
	secoes = _do_nucleo(pessoa, caminhoneiros, emitentes)
	for funcao in frappe.get_hooks("rota_meus_dados"):
		secoes += frappe.get_attr(funcao)(caminhoneiros, emitentes)
	auditoria.registrar("Dados pessoais baixados", documento=pessoa)
	frappe.local.response.filename = "meus-dados.html"
	frappe.local.response.filecontent = _html(secoes).encode()
	frappe.local.response.type = "download"


def _do_nucleo(pessoa, caminhoneiros, emitentes):
	da_pessoa = {"pessoa": pessoa.name}
	dos_caminhoneiros = {"caminhoneiro": ["in", [*caminhoneiros, NINGUEM]]}
	dos_emitentes = {"emitente": ["in", [*emitentes, NINGUEM]]}
	assinaturas = frappe.get_all("Assinatura", dos_emitentes, pluck="name")
	vinculo = secao(_("Vínculo com a CNTA"), "Vinculo PAA", dos_emitentes, ("cpf", "situacao", "enviado_em", "ativo_em", "encerrado_em"))
	return [
		secao(_("Conta"), "Pessoa", {"name": pessoa.name}, ("cpf", "email", "situacao", "creation", "termos_versao", "termos_aceitos_em")),
		secao(
			_("Cadastro"), "Caminhoneiro", da_pessoa,
			("cpf", "nome", "celular", "entidade_origem", "rntrc", "rntrc_do_cnpj", "pix", "banco", "agencia", "caminho",
			 "aviso_cnta", "aviso_email", "avisado_em", "lembrete_mdfe", "whatsapp_aceito"),
		),
		secao(_("Veículos"), "Veiculo", dos_caminhoneiros, ("tipo", "placa", "tara", "cap_kg", "eixos", "tp_rod", "tp_car", "uf")),
		secao(_("Apólices"), "Apolice", dos_caminhoneiros, ("seguradora", "seguradora_cnpj", "apolice")),
		secao(
			_("Quem emite as Notas"), "Emitente", {"name": ["in", [*emitentes, NINGUEM]]},
			("cnpj", "cpf", "razao_social", "regime", "inscricao_estadual", "logradouro", "numero", "complemento", "bairro",
			 "municipio", "uf", "cep"),
		),
		secao(_("Certificados (só a situação)"), "Certificado", dos_emitentes, ("titular", "situacao", "validade", "emissor", "arquivo", "creation", "removido_em")),
		*([vinculo] if cadastro.cnta_ativa() or vinculo[2] else []),  # fechado, só para quem já teve um
		secao(_("Aparelhos"), "Aparelho", da_pessoa, ("descricao", "situacao", "registrado_em", "desconectado_em")),
		secao(_("Plano"), "Assinatura", dos_emitentes, ("cnpj", "situacao", "teste_ate", "ciclo", "valor", "preco_veiculo", "preco_fixo", "desconto_anual", "assinada_em", "cancelada_em")),
		secao(_("Cobranças"), "Cobranca da Assinatura", {"parent": ["in", [*assinaturas, NINGUEM]]}, ("vencimento", "valor", "situacao", "forma")),
		secao(_("Empresas de que você participa"), "Membro da Empresa", {"cpf": pessoa.cpf}, ("empresa.razao_social as empresa", "papel", "pode_emitir", "situacao", "email", "creation")),
		secao(_("Empresas que têm você como motorista"), "Motorista", {"cpf": pessoa.cpf}, ("empresa.razao_social as empresa", "nome", "cpf", "celular", "email")),
		secao(_("Pedidos de ajuda"), "Chamado", da_pessoa, ("ticket", "assunto", "tipo", "creation", "enviado_em", "prazo")),
		secao(_("Histórico de segurança"), "Evento de Auditoria", da_pessoa, ("momento", "acao", "dados.ip as ip")),
	]  # fmt: skip


def _html(secoes):
	partes = []
	for titulo, rotulos, linhas in secoes:
		if not linhas:
			continue
		partes.append(f"<h2>{escape_html(titulo)}</h2>")
		if len(linhas) == 1:
			partes.append("<dl>" + "".join(f"<dt>{escape_html(r)}</dt><dd>{escape_html(v) or '-'}</dd>" for r, v in zip(rotulos, linhas[0], strict=True)) + "</dl>")
			continue
		corpo = "".join("<tr>" + "".join(f"<td>{escape_html(v)}</td>" for v in linha) + "</tr>" for linha in linhas)
		partes.append("<div><table><tr>" + "".join(f"<th>{escape_html(r)}</th>" for r in rotulos) + f"</tr>{corpo}</table></div>")
	vazias = ", ".join(titulo for titulo, _rotulos, linhas in secoes if not linhas)
	return f"""<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{_("Meus dados")}</title>
<style>body{{font:17px/1.5 sans-serif;max-width:60rem;margin:auto;padding:16px}}dt{{font-weight:700}}dd{{margin:0 0 8px}}div{{overflow:auto}}
table{{border-collapse:collapse}}td,th{{border:1px solid #999;padding:6px;text-align:left}}</style>
<h1>{_("Meus dados")}</h1>
<p>{_("Cópia do que o app guarda sobre você, feita em {0}.").format(formatos.data_hora(now_datetime()))}</p>
<p>{_("O XML e o PDF das suas Notas você baixa em Notas. O texto dos pedidos de ajuda fica no nosso sistema de atendimento: peça a cópia em Ajuda. Certificado, senha, PIN e chaves não saem do app nem para você.")}</p>
{"".join(partes)}
<p>{_("Sem registro: {0}.").format(escape_html(vazias)) if vazias else ""}</p></html>"""
