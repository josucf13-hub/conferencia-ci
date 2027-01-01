"""O que falta para o Frete ir à Produção e não é campo, tabela nem adaptador (#127): decisões e papéis fora do código.

`rota_pendencias_de_producao`: cada item aparece na lista "O que falta para produção" da Visão geral. O RIPD, a resposta do
contador e os textos do advogado travam o Frete em Produção até a equipe registrar o Parecer de cada um no Desk; no Simulado
e na Homologação, não. Os outros só avisam.
"""

import frappe
from frappe import _
from frappe.utils import cint

from rota.nucleo import parecer
from rota.nucleo.adaptadores import FRETE

ESPERAM = (
	(parecer.RIPD_DO_FRETE, "RIPD do Frete: falta a controladora assinar o relatório de impacto", "a operadora"),
	(parecer.CONTADOR_DO_FRETE, "Contador: a divisão do valor, a Estadia por estado, IBS e CBS e a viagem mista esperam a resposta dele", "o contador"),
	(parecer.TEXTOS_DO_FRETE, "Textos do Frete: os termos, a privacidade e os avisos da tela esperam a revisão do advogado", "o advogado"),
)


def pendencias():
	itens = [
		*({"item": _(item), "trava": FRETE, "quem": quem, "link": "/desk/parecer"} for funcao, item, quem in ESPERAM if not parecer.registrado(funcao)),
		{"item": _("Lojas: contas da Apple e do Google, revisão, localização e cobrança alternativa ainda não existem"), "trava": "", "quem": "a operadora"},
	]
	# Ligada, quem cobra é `carga.pendencias`; desligada e com o parecer já registrado, não há o que cobrar.
	if not cint(frappe.db.get_single_value("Parametros do Frete", "carga_dividida")) and not parecer.registrado(parecer.CARGA_DIVIDIDA):
		itens.append({"item": _("Carga dividida: desligada até o parecer sobre a meia carga abaixo do piso e o aceite de dois contratantes pelo parceiro de CIOT"), "trava": "", "quem": "o advogado", "link": "/desk/parecer"})
	return itens
