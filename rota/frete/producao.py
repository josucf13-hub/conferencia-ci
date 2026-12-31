"""O que falta para o Frete ir à Produção e não é campo, tabela nem adaptador (#127): decisões e papéis fora do código.

`rota_pendencias_de_producao`: cada item aparece na lista "O que falta para produção" da Visão geral, sem `trava`. Quem
liga o Frete em Produção é o responsável pelo produto, e é ele que decide quais destes passam a travar (#127).
"""

import frappe
from frappe import _
from frappe.utils import cint

from rota.nucleo import parecer


def pendencias():
	itens = [
		{"item": _("RIPD do Frete (docs/ripd.md): falta a assinatura da controladora antes do piloto"), "trava": ""},
		{"item": _("Contador: a divisão do valor, a Estadia por estado, IBS e CBS e a viagem mista esperam a resposta dele"), "trava": ""},
		{"item": _("Lojas: contas da Apple e do Google, revisão, localização e cobrança alternativa ainda não existem"), "trava": ""},
	]
	# Ligada, quem cobra é `carga.pendencias`; desligada e com o parecer já registrado, não há o que cobrar.
	if not cint(frappe.db.get_single_value("Parametros do Frete", "carga_dividida")) and not parecer.registrado(parecer.CARGA_DIVIDIDA):
		itens.append({"item": _("Carga dividida: desligada até o parecer sobre a meia carga abaixo do piso e o aceite de dois contratantes pelo parceiro de CIOT"), "trava": ""})
	return itens
