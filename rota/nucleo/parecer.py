"""Função que nasce desligada à espera de um parecer (#127): em Produção, só funciona com o Parecer registrado no Desk.

São duas conferências. Ao salvar, a Configuração e os Parâmetros do Frete recusam a chave e dizem o que falta. Ao usar, quem lê a
chave pergunta a `falta` também: a que entrou no banco sem passar pelo formulário (`frappe.db.set_value`, SQL) não abre nada.
No Simulado e na Homologação, tudo liga livre.
"""

import frappe
from frappe import _

from rota.nucleo import adaptadores

DOCTYPE = "Parecer"
# As opções de `Parecer.funcao`.
CARGA_DIVIDIDA, PRIORIDADE, VARIOS_PAPEIS = "Carga dividida", "Janela de prioridade", "Vários papéis"
CADEIA_DA_CNTA, TERMO_DA_REDE = "Repasse na cadeia da CNTA", "Termo da rede"
# Os três que o Frete inteiro espera: sem um deles, não liga em Produção.
RIPD_DO_FRETE, CONTADOR_DO_FRETE, TEXTOS_DO_FRETE = "RIPD do Frete", "Contador no Frete", "Textos do advogado no Frete"
DO_FRETE = (RIPD_DO_FRETE, CONTADOR_DO_FRETE, TEXTOS_DO_FRETE)


def registrado(funcao):
	return bool(frappe.db.exists(DOCTYPE, {"funcao": funcao}))


def falta(funcao, ambiente=None):
	"""`ambiente`: o que se quer ligar; sem ele, o de agora."""
	return (ambiente or adaptadores.ambiente()) == "Produção" and not registrado(funcao)


def frete_ligado():
	"""Em Produção, só com os três pareceres do Frete: a chave gravada direto no banco não abre nada."""
	return bool(frappe.db.get_single_value(adaptadores.CONFIG, "frete_ligado")) and not any(falta(f) for f in DO_FRETE)


def exigir(funcao):
	if falta(funcao):
		frappe.throw(o_que_falta(funcao), title=_("Falta o parecer"))


def o_que_falta(funcao):
	return _("{0}: em Produção, só com o parecer registrado. Desligue a função ou registre em Parecer, no Desk, quem deu, a data e o arquivo.").format(_(funcao))
