"""Páginas públicas que as lojas pedem (#126): política de privacidade e pedido de exclusão de conta, em /privacidade e
/excluir-conta, sem login. São HTML do servidor, e não telas do app, para abrir sem JavaScript e sem o app instalado.

O texto da privacidade é o do jurídico, de Configuracao do Emissor (o mesmo que `operadora_do_app.termos` devolve). Sem
ele, sai o rascunho de `paginas/privacidade.html`, que só descreve o que o código faz. A exclusão não ganha caminho
novo: a página leva ao Eu do app, e as listas do que sai e do que fica são as de `conta.py`.
"""

from pathlib import Path

import frappe
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.wrappers import Response

from rota.nucleo import conta
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import identificacao

PASTA = Path(__file__).parent / "paginas"
TITULOS = {"privacidade": "Política de privacidade", "excluir-conta": "Excluir a conta"}


def pagina(nome: str) -> str:
	config = frappe.get_cached_doc("Configuracao do Emissor")
	corpo = frappe.render_template(  # nosemgrep: frappe-ssti  # o modelo é arquivo do app, e `nome` vem de TITULOS
		(PASTA / f"{nome}.html").read_text(),
		{
			"texto": config.texto_privacidade if nome == "privacidade" else None,
			"dpo_nome": config.dpo_nome,
			"dpo_email": config.dpo_email,
			"apaga": conta.APAGA,
			"fica": conta.FICA,
		},
	)
	quem = identificacao()
	return (
		(PASTA / "base.html")
		.read_text()
		.replace("@@TITULO@@", TITULOS[nome])
		.replace("@@OPERADORA@@", f"<p>{frappe.utils.escape_html(quem)}</p>" if quem else "")
		.replace("@@CORPO@@", corpo)
	)


class PaginaPublica(BaseRenderer):
	def can_render(self):
		return self.path in TITULOS

	def render(self):
		return Response(pagina(self.path), content_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
