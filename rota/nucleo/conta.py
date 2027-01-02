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
from frappe.utils import now_datetime

from rota.nucleo import aparelho, app_nativo, auditoria, avisos, cadastro, certificado, contador, correio, empresa, motorista, parceiro, plano, produtor, vinculo_paa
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
	"O seu cadastro: CPF, e-mail, nome, celular, RNTRC, CNH, veículos, apólice e a conta em que recebe.",
	"O certificado A1 e a chave dele e os aparelhos registrados.",
	"Os avisos da tela Avisos, o que você escolheu receber, o endereço de notificação do seu celular e os e-mails que o app enviou para você.",
	"Os acessos de contador que você deu ou recebeu, com as chaves de API.",
	"O trajeto que o celular mandou nas suas Viagens e a sua escolha sobre a localização.",
	"As suas Candidaturas que não viraram Frete e os convites que você não respondeu.",
	"A sua ligação com uma Entidade e o que você autorizou a ela.",
	"A sua Reputação no Frete: as avaliações que você recebeu e o que escreveu para contestar ou recorrer.",
	"O seu acesso como motorista de outra pessoa ou Empresa, e o cadastro dos seus motoristas.",
	"As Notas que nunca foram autorizadas, como rascunhos, rejeitadas e a da Estadia que você ainda não emitiu.",
	"Os Fretes que você fechou fora do app e as despesas que lançou nas Viagens, com as fotos.",
	"O plano: a assinatura é cancelada na hora. Se outra pessoa paga o seu plano, isso acaba no mesmo dia.",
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
	# Código Civil, art. 206, § 5º, I: cinco anos para "a pretensão de cobrança de dívidas líquidas". [ABERTO] o jurídico confirma.
	"Os Fretes contratados pelo app, sem o seu nome nem o seu CPF, até 5 anos depois da conclusão: valor, pagamento, placas, "
	"Cheguei, Liberado, Ocorrências, fotos e comprovantes. Eles são prova também para o outro lado.",
	"O que foi escrito nesses Fretes, do jeito que foi escrito, mesmo se citar um nome: o relato de uma Ocorrência, uma decisão da "
	"equipe, o lugar onde a carga recusada ficou e quem a recebeu. Mudar o texto estragaria a prova. Sai junto com o Frete.",
	"Quem viu a sua posição numa Viagem, e as vezes em que você abriu o DACTE para a fiscalização, por 6 meses.",
	"O seu CPF, sem o nome, se a plataforma bloqueou você e o bloqueio ainda vale.",
	"As avaliações que você deu no Frete, sem o seu nome: elas são a Reputação de quem as recebeu.",
	"O cadastro de motorista (nome, CPF e contato) que uma Empresa ou outro Caminhoneiro fez de você: ele é de quem tem os "
	"caminhões. Para apagar, fale com eles.",
	# Lei 12.965/2014, art. 15: registros de acesso "pelo prazo de 6 (seis) meses".
	"O histórico do que foi feito na conta (ação, data e hora), ligado a um código. IP e CPF saem em 6 meses, como no Marco "
	"Civil da Internet, menos no que se refere a uma Nota. O resto dos dados sai 5 anos depois da conclusão do Frete ou do plano, "
	"e até 31/12 do 6º ano nos outros casos.",
	"Se houver processo em andamento sobre algum destes registros, ele fica até o processo acabar.",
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
	motorista.ao_excluir_conta(pessoa)
	_sair_da_equipe(pessoa)
	emitentes = certificado.emitentes_da_pessoa(pessoa.name)
	_encerrar_plano(emitentes)  # primeiro o que sai para a rede: se falhar, nada daqui foi apagado
	plano.patrocinio.ao_excluir_conta(pessoa)  # quem outro patrocina, ou quem convidou por uma Entidade ou Empresa (#119)
	for emitente in emitentes:
		vinculo_paa.desfazer(emitente)
	if pendencias := _pendencias(pessoa.name):  # de novo, com a trava: sem o certificado, a emissão no ar ficaria sem dono
		frappe.throw(" ".join(pendencias))
	_apagar_certificados(pessoa, emitentes)
	_apagar_emitente_sem_cnpj(emitentes)
	contador.ao_excluir_conta(pessoa, emitentes)
	for funcao in frappe.get_hooks("rota_ao_excluir_conta"):
		frappe.get_attr(funcao)(pessoa.name, emitentes)
	_apagar_perfil(pessoa)
	auditoria.registrar("Conta excluída", mudanca={"emitentes": len(emitentes)}, documento=pessoa)
	frappe.db.delete("User Permission", {"user": pessoa.usuario})
	usuario = empresa.usuario_da_equipe(pessoa.usuario)
	usuario.set("roles", [p for p in usuario.roles if p.role != empresa.PAPEL])
	usuario.enabled = 0
	usuario.save()
	app_nativo.encerrar_sessoes(usuario.name)  # na requisição, o Frappe só encerra a atual; aqui, as de todos os aparelhos
	return {"excluida": True}


def _pendencias(pessoa):
	pendencias = []
	for membro in frappe.get_all("Membro da Empresa", {"pessoa": pessoa, "situacao": "Ativo"}, ["name", "empresa", "papel", "cpf"], order_by="creation asc"):
		gestores = frappe.db.count(
			"Membro da Empresa", {"empresa": membro.empresa, "papel": "Gestor", "situacao": "Ativo", "name": ["!=", membro.name]}
		)
		if membro.papel == "Gestor" and not gestores and not produtor.empresa_do_cpf(membro.cpf):  # o produtor é ele mesmo (#123)
			razao = frappe.db.get_value("Empresa", membro.empresa, "razao_social")
			pendencias.append(_(GESTOR_UNICO).format(razao))
	for funcao in frappe.get_hooks("rota_pendencias_da_exclusao"):
		pendencias += frappe.get_attr(funcao)(pessoa, certificado.emitentes_da_pessoa(pessoa))
	return pendencias


def _sair_da_equipe(pessoa):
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


def _apagar_emitente_sem_cnpj(emitentes):
	"""O autônomo e o produtor rural são pessoa física: CPF, nome e endereço saem do Emitente (o XML guardado já os
	traz) e, no produtor, da Empresa. Quem volta com o CPF ganha outros, sem as Notas, o vínculo e a suspensão da conta
	excluída."""
	sem_cnpj = frappe.get_all("Emitente", {"name": ["in", [*emitentes, NINGUEM]], "cnpj": ["is", "not set"]}, pluck="name")
	for nome in sem_cnpj:
		frappe.db.set_value("Emitente", nome, {"cpf": None, "razao_social": None, **dict.fromkeys(certificado.ENDERECO)})
		if do_produtor := frappe.db.get_value("Empresa", {"emitente": nome}):
			frappe.db.set_value("Emitente", nome, "inscricao_estadual", None)
			frappe.db.set_value("Empresa", do_produtor, {"cpf": None, "razao_social": None, "telefone": None})


def _apagar_perfil(pessoa):
	avisos.ao_excluir_conta(pessoa.name)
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
