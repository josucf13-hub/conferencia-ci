"""A página pública que as lojas pedem (#126), em /excluir-conta, sem login. É HTML do servidor, e não tela do app, para
abrir sem JavaScript e sem o app instalado. A política de privacidade, que elas também pedem, é a do Texto Legal (rota/web.py).

A exclusão não ganha caminho novo: a página leva ao Eu do app, e as listas do que sai e do que fica são as de `conta.py`.
"""

from pathlib import Path

import frappe
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.wrappers import Response

from rota.nucleo import conta
from rota.nucleo.doctype.operadora_do_app.operadora_do_app import identificacao

PASTA = Path(__file__).parent / "paginas"
TITULOS = {"excluir-conta": "Excluir a conta"}


def pagina(nome: str) -> str:
	config = frappe.get_cached_doc("Configuracao do Emissor")
	corpo = frappe.render_template(  # nosemgrep: frappe-ssti  # o modelo é arquivo do app, e `nome` vem de TITULOS
		(PASTA / f"{nome}.html").read_text(),
		{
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
