"""Privacidade e exclusão de conta (#72, spec #51, docs/fluxos.md seção 18).

A pessoa vê o que é apagado e o que fica guardado por lei, resolve o que falta (MDF-e aberto, CT-e ainda
cancelável, o ZIP das notas: o Emissor diz pelo hook `rota_pendencias_da_exclusao`) e exclui. Na hora: desfaz o
vínculo na SVRS, apaga chaves e certificado, encerra o plano, tira a pessoa da equipe, apaga as Notas nunca
autorizadas (hook `rota_ao_excluir_conta`), os dados do perfil e os do Emitente do autônomo, e desliga o usuário. Fica a guarda legal (Nota, XML, protocolo, eventos, vínculo PAA sem chaves e o Evento de
Auditoria, que não muda), sem acesso pelo perfil: quem entra de novo com o CPF começa uma conta nova.

Os registros ficam (as Notas apontam para eles), só sem os campos pessoais: o nome do registro é o identificador
que substitui a pessoa. Textos legais: rascunho até a revisão jurídica.
"""

import frappe
from frappe import _
from frappe.sessions import clear_sessions
from frappe.utils import now_datetime

from rota.nucleo import aparelho, auditoria, cadastro, certificado, correio, empresa, parceiro, plano, vinculo_paa
from rota.nucleo.doctype.pessoa.pessoa import exigir_logada
from rota.nucleo.isolamento import NINGUEM

EXCLUIDA = "Excluída"
GESTOR_UNICO = (
	"Você é o único Gestor da Empresa {0}. Antes de excluir a conta, torne Gestor outra pessoa da equipe, na tela "
	"Empresa. Para encerrar a Empresa, abra um chamado."
)
# Rascunho, sujeito à revisão jurídica. LGPD, art. 18, VI: "eliminação dos dados pessoais tratados com o
# consentimento do titular, exceto nas hipóteses previstas no art. 16 desta Lei".
APAGA = (
	"O seu cadastro: CPF, e-mail, nome, celular, RNTRC, veículos e apólice.",
	"O certificado A1 e a chave dele e os aparelhos registrados.",
	"Os e-mails que o app enviou para você.",
	"As Notas que nunca foram autorizadas, como rascunhos e rejeitadas.",
	"O plano: a assinatura é cancelada na hora.",
)
# Só aparecem com o caminho da CNTA aberto.
APAGA_DO_PAA = "As chaves do vínculo PAA."
FICA_DO_PAA = "O registro do vínculo PAA com a CNTA, sem as chaves, pelo mesmo prazo dos XML."
FICA = (
	# LGPD, art. 16, I: conservação para "cumprimento de obrigação legal ou regulatória pelo controlador".
	# CTN, art. 195, parágrafo único: os comprovantes "serão conservados até que ocorra a prescrição dos
	# créditos tributários decorrentes das operações a que se refiram"; o prazo está em rota.emissor.guarda.
	"Os XML dos documentos fiscais que você emitiu, com protocolo e eventos, até 31/12 do 6º ano depois da emissão "
	"(ou até o fim de processo pendente), porque a lei manda guardar. Ninguém os abre pelo app depois da exclusão.",
	# Lei 12.965/2014, art. 15: registros de acesso "pelo prazo de 6 (seis) meses".
	"O histórico de segurança do que foi feito na conta (ação, data, hora e IP), que não se altera. Os registros "
	"de acesso ficam no mínimo 6 meses, como manda o Marco Civil da Internet.",
)
# Do registro da pessoa fica só o que liga as Notas guardadas ao identificador.
FICA_DA_PESSOA = ("usuario", "situacao", "termos_versao", "termos_aceitos_em", "termos_hash")  # o aceite prova o contrato
FICA_DO_CAMINHONEIRO = ("pessoa", "caminho")
FICA_DO_VEICULO = ("caminhoneiro", "tipo")
FICA_DO_APARELHO = ("pessoa", "situacao", "registrado_em", "desconectado_em")
FICA_DO_CERTIFICADO = (*parceiro.FICA_DO_APAGADO, "emitente")


@frappe.whitelist(methods=["GET"])
def antes_de_excluir():
	"""O que é apagado, o que fica guardado por lei e o que falta resolver antes."""
	pessoa = exigir_logada("cpf")
	do_paa = cadastro.cnta_ativa()
	apaga = (*APAGA, APAGA_DO_PAA) if do_paa else APAGA
	fica = (*FICA, FICA_DO_PAA) if do_paa else FICA
	return {"apaga": [_(t) for t in apaga], "fica": [_(t) for t in fica], "pendencias": _pendencias(pessoa.name)}


@frappe.whitelist(methods=["POST"])
def excluir():
	"""Exclui a conta de quem está logado. Recusa com o que falta resolver; cada passo pode ser repetido."""
	pessoa = frappe.get_doc("Pessoa", exigir_logada("cpf").name)
	if pendencias := _pendencias(pessoa.name):
		frappe.throw(" ".join(pendencias))
	_sair_da_equipe(pessoa)
	emitentes = _emitentes(pessoa.name)
	_encerrar_plano(emitentes)  # primeiro o que sai para a rede: se falhar, nada daqui foi apagado
	for emitente in emitentes:
		vinculo_paa.desfazer(emitente)
	if pendencias := _pendencias(pessoa.name):  # de novo, com a trava: sem o certificado, a emissão no ar ficaria sem dono
		frappe.throw(" ".join(pendencias))
	_apagar_certificados(pessoa, emitentes)
	_apagar_emitente_paa(emitentes)
	for funcao in frappe.get_hooks("rota_ao_excluir_conta"):
		frappe.get_attr(funcao)(pessoa.name, emitentes)
	_apagar_perfil(pessoa)
	auditoria.registrar("Conta excluída", mudanca={"emitentes": len(emitentes)}, documento=pessoa)
	frappe.db.delete("User Permission", {"user": pessoa.usuario})
	usuario = empresa.usuario_da_equipe(pessoa.usuario)
	usuario.set("roles", [p for p in usuario.roles if p.role != empresa.PAPEL])
	usuario.enabled = 0
	usuario.save()
	clear_sessions(pessoa.usuario, force=True)  # na hora: o logout do Frappe depois do commit pode não ser agendado
	return {"excluida": True}


def _pendencias(pessoa):
	pendencias = []
	if membro := _membro(pessoa):
		gestores = frappe.db.count(
			"Membro da Empresa", {"empresa": membro.empresa, "papel": "Gestor", "situacao": "Ativo", "name": ["!=", membro.name]}
		)
		if membro.papel == "Gestor" and not gestores:
			razao = frappe.db.get_value("Empresa", membro.empresa, "razao_social")
			pendencias.append(_(GESTOR_UNICO).format(razao))
	for funcao in frappe.get_hooks("rota_pendencias_da_exclusao"):
		pendencias += frappe.get_attr(funcao)(pessoa, _emitentes(pessoa))
	return pendencias


def _emitentes(pessoa):
	"""Os Emitentes da própria pessoa. O da Empresa é da Empresa e fica com ela."""
	da_empresa = frappe.get_all("Empresa", pluck="emitente", filters={"emitente": ["is", "set"]})
	return frappe.get_all("Emitente", {"pessoa": pessoa, "name": ["not in", [*da_empresa, ""]]}, pluck="name")


def _membro(pessoa):
	nome = frappe.db.get_value("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo"})
	return nome and frappe.get_doc("Membro da Empresa", nome)


def _sair_da_equipe(pessoa):
	empresa.deixar_de_dirigir(pessoa.name)
	for nome in frappe.get_all("Membro da Empresa", {"pessoa": pessoa.name}, pluck="name"):
		membro = frappe.get_doc("Membro da Empresa", nome)
		gestores = {"empresa": membro.empresa, "papel": "Gestor", "situacao": "Ativo", "name": ["!=", nome]}
		if outro := frappe.db.get_value("Membro da Empresa", gestores, "pessoa", order_by="creation"):
			empresa.assumir_o_cnpj(membro, outro)
		frappe.db.set_value(
			"Membro da Empresa", nome, {"situacao": "Removido", "removido_em": now_datetime(), "cpf": None, "email": None}
		)
		auditoria.registrar("Pessoa saiu da equipe ao excluir a conta", documento=frappe.get_doc("Membro da Empresa", nome))


def _encerrar_plano(emitentes):
	for nome in frappe.get_all("Assinatura", {"emitente": ["in", [*emitentes, NINGUEM]]}, pluck="name"):
		situacao = frappe.db.get_value("Assinatura", nome, "situacao")
		if situacao == "Assinada":
			plano.encerrar(nome)  # cancela no Asaas e devolve no prazo de desistência, como o botão Cancelar
		elif situacao == "Em teste":
			frappe.db.set_value("Assinatura", nome, {"situacao": "Cancelada", "cancelada_em": now_datetime()})
			auditoria.registrar("Plano cancelado", documento=frappe.get_doc("Assinatura", nome))


def _apagar_certificados(pessoa, emitentes):
	"""O certificado e a chave saem; o XML assinado já leva o certificado público, então nada disto é guarda."""
	for nome in frappe.get_all("Certificado", {"emitente": ["in", [*emitentes, NINGUEM]]}, pluck="name"):
		certificado.apagar_chave(nome, "Removido")
		parceiro.apagar_campos("Certificado", nome, FICA_DO_CERTIFICADO)
		auditoria.registrar("Certificado removido com a conta", documento=frappe.get_doc("Certificado", nome))
	for nome in parceiro.aguardando_o_cpf(pessoa.cpf):
		parceiro.descartar(nome, "Removido")


def _apagar_emitente_paa(emitentes):
	"""O autônomo é pessoa física: CPF, nome e endereço saem do Emitente (o XML guardado já os traz), e quem volta
	com o CPF ganha um Emitente novo, sem as Notas, o vínculo e a suspensão da conta excluída."""
	paa = frappe.get_all("Emitente", {"name": ["in", [*emitentes, NINGUEM]], "cpf": ["is", "set"], "cnpj": ["is", "not set"]}, pluck="name")
	for nome in paa:
		frappe.db.set_value("Emitente", nome, {"cpf": None, "razao_social": None, **dict.fromkeys(certificado.ENDERECO)})


def _apagar_perfil(pessoa):
	aparelho.desconectar(pessoa.name)
	for nome in frappe.get_all("Aparelho", {"pessoa": pessoa.name}, pluck="name"):
		parceiro.apagar_campos("Aparelho", nome, FICA_DO_APARELHO)
	for caminhoneiro, aviso_email in frappe.get_all(
		"Caminhoneiro", {"pessoa": pessoa.name}, ["name", "aviso_email"], as_list=True
	):
		if aviso_email and not frappe.db.exists("Pessoa", {"email": aviso_email}):  # o do login de outra pessoa é dela
			correio.apagar(aviso_email)
		parceiro.apagar_campos("Caminhoneiro", caminhoneiro, FICA_DO_CAMINHONEIRO)
		for doctype, fica in (("Veiculo", FICA_DO_VEICULO), ("Apolice", ("caminhoneiro",))):
			for nome in frappe.get_all(doctype, {"caminhoneiro": caminhoneiro}, pluck="name"):
				parceiro.apagar_campos(doctype, nome, fica)
	if pessoa.email:
		correio.apagar(pessoa.email)
	parceiro.apagar_campos("Pessoa", pessoa.name, FICA_DA_PESSOA)
	frappe.db.set_value("Pessoa", pessoa.name, "situacao", EXCLUIDA)
