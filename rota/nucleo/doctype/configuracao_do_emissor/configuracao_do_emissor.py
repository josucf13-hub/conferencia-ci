"""Configuração do Emissor (#75): o que ainda não temos entra aqui, sem mudar código."""

import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.model.document import Document
from frappe.utils import cint, getdate
from frappe.utils.password import get_decrypted_password, set_encrypted_password

from rota.nucleo import adaptadores, auditoria, cadastro, certificado, correio, formatos, papel_ativo, parecer, plano, vinculo_paa
from rota.nucleo.adaptadores import CERTIFICADO_PROPRIO, CNTA, FRETE, FUNCAO, PRODUTOR
from rota.nucleo.documentos import so_documento

HOMOLOGACAO_E_PRODUCAO = ("Homologação", "Produção")
PRODUCAO = ("Produção",)

# (campo, trava, ambientes que ele trava). O rótulo vem do DocType.
CAMPOS_OBRIGATORIOS = (
	("emissor_nacional_url_homologacao", CERTIFICADO_PROPRIO, ("Homologação",)),
	("emissor_nacional_url_producao", CERTIFICADO_PROPRIO, PRODUCAO),
	("emissor_nacional_parametros_url_homologacao", CERTIFICADO_PROPRIO, ("Homologação",)),
	("emissor_nacional_parametros_url_producao", CERTIFICADO_PROPRIO, PRODUCAO),
	("calculadora_url", CERTIFICADO_PROPRIO, HOMOLOGACAO_E_PRODUCAO),
	("raizes_icp_brasil", CERTIFICADO_PROPRIO, HOMOLOGACAO_E_PRODUCAO),
	("vault_chave_ocid", CERTIFICADO_PROPRIO, HOMOLOGACAO_E_PRODUCAO),
	("vault_endpoint_cripto", CERTIFICADO_PROPRIO, HOMOLOGACAO_E_PRODUCAO),
	("storage_namespace", CERTIFICADO_PROPRIO, HOMOLOGACAO_E_PRODUCAO),  # guarda legal (#67)
	("storage_bucket", CERTIFICADO_PROPRIO, HOMOLOGACAO_E_PRODUCAO),
	("trilha_bucket", CERTIFICADO_PROPRIO, PRODUCAO),  # trilha do Marco Civil (#73)
	("trilha_pasta", CERTIFICADO_PROPRIO, PRODUCAO),
	("alertas_destino", CERTIFICADO_PROPRIO, PRODUCAO),
	("dpo_nome", CERTIFICADO_PROPRIO, PRODUCAO),
	("dpo_email", CERTIFICADO_PROPRIO, PRODUCAO),
	("icms_revisado", CERTIFICADO_PROPRIO, PRODUCAO),
	("cnta_razao_social", CNTA, PRODUCAO),
	("cnta_cnpj", CNTA, PRODUCAO),
	("svrs_grupo_icms", CNTA, PRODUCAO),
	("produtor_rural_parceiro", PRODUTOR, PRODUCAO),  # #123
)
# (chave, função do Parecer): ligada, trava a Produção até registrar o Parecer (#127).
CHAVES_COM_PARECER = (("prioridade_ligada", parecer.PRIORIDADE), ("varios_papeis_ligado", parecer.VARIOS_PAPEIS))
# Certificados enviados por `enviar_a1`: (qual, rótulo, trava, ambientes).
CERTIFICADOS = (
	("plataforma", "A1 do Emitente de teste (plataforma)", CERTIFICADO_PROPRIO, HOMOLOGACAO_E_PRODUCAO),
	("cnta", "e-CNPJ A1 da CNTA", CNTA, PRODUCAO),
	("operadora", "e-CNPJ A1 da operadora (NFS-e por procuração)", CERTIFICADO_PROPRIO, HOMOLOGACAO_E_PRODUCAO),
)


# Quem preenche cada campo, dito no campo vazio e na lista da Visão geral. O resto é da operadora.
TECNICA, CONTADOR, ADVOGADO, DA_CNTA = "a equipe técnica", "o contador", "o advogado", "a CNTA"
OPERADORA = "a operadora"
PARECERES = "/desk/parecer"
QUEM_PREENCHE = {
	**dict.fromkeys((
		"calculadora_url", "raizes_icp_brasil", "vault_chave_ocid", "vault_endpoint_cripto", "oci_regiao", "storage_namespace",
		"storage_bucket", "trilha_bucket", "trilha_pasta", "trilha_roteador", "ocr_bucket",
		"emissor_nacional_url_homologacao", "emissor_nacional_url_producao", "emissor_nacional_parametros_url_homologacao",
		"emissor_nacional_parametros_url_producao", "paa_url_homologacao", "paa_url_producao", "ciot_gerador_url",
		"helpdesk_email", "helpdesk_url", "helpdesk_chave_api", "helpdesk_segredo_api",
		"ciot_antt_url_homologacao", "ciot_antt_url_producao",
	), TECNICA),
	**dict.fromkeys(("icms_revisado", "nfse_servico_codigo", "nfse_servico_nome", "nfse_impostos"), CONTADOR),
	"termo_procuracao_revisto": ADVOGADO,
	**dict.fromkeys(("cnta_razao_social", "cnta_cnpj", "svrs_grupo_icms"), DA_CNTA),
	**dict.fromkeys((
		"plano_preco_veiculo", "plano_preco_fixo", "asaas_chave",
		"alertas_destino", "dpo_nome", "dpo_email", "operadora_cnpj", "whatsapp_numero_id", "whatsapp_token",
		"link_certificadora_url",
	), OPERADORA),
}  # fmt: skip


class ConfiguracaodoEmissor(Document):
	def get_password(self, fieldname="password", raise_exception=True):
		# Nem o System Manager baixa o envelope do A1 (frappe.client.get_password): só carregar_a1 abre.
		if fieldname.endswith("_a1_envelope"):
			frappe.throw(_("O certificado A1 não sai do servidor."), frappe.PermissionError)
		return super().get_password(fieldname, raise_exception)

	def onload(self):
		self.set_onload(
			"respostas",
			{nome: list(adaptadores.simulador(nome).respostas) for nome in adaptadores.integracoes()},
		)
		self.set_onload("integracoes", {n: adaptadores.simulador(n).nome for n in adaptadores.integracoes()})
		self.set_onload("quem_atende", adaptadores.quem_atende())
		self.set_onload("quem_preenche", QUEM_PREENCHE)

	def validate(self):
		self._conferir_respostas()
		for campo in ("valhalla_url", "mapa_url"):  # serviços do Frete (#94, #94b)
			if self.get(campo):
				self.set(campo, adaptadores.endereco_de_servico(self.get(campo), _(self.meta.get_label(campo))))
		plano.conferir_configuracao(self)
		self._conferir_procuracao()
		self.flags.mudanca = self._mudanca()
		if self.ambiente != "Simulado" and (falta := bloqueios(self, self.ambiente)):
			frappe.throw(
				_("O ambiente {0} não liga enquanto faltar:").format(self.ambiente)
				+ "<ul>"
				+ "".join(f"<li>{frappe.utils.escape_html(p['item'])}</li>" for p in falta)
				+ "</ul>",
				title=_("Falta configurar"),
			)

	def on_update(self):
		if self.flags.mudanca:
			auditoria.registrar("Configuração do Emissor alterada", mudanca=self.flags.mudanca, documento=self)
		antes = self.get_doc_before_save()
		if antes and antes.ambiente == "Simulado" and self.ambiente != "Simulado":
			correio.ao_sair_do_simulado()
			vinculo_paa.ao_sair_do_simulado()
		if antes and any(antes.get(c) != self.get(c) for c in ("frete_ligado", "varios_papeis_ligado")):
			papel_ativo.ao_mudar_a_chave()
		if antes and antes.ambiente != "Produção" and self.ambiente == "Produção":
			plano.ao_entrar_em_producao()
		if self.paa_ativo and not (antes and antes.paa_ativo):
			frappe.enqueue(cadastro.avisar_abertura, enqueue_after_commit=True, now=frappe.in_test)

	def _mudanca(self):
		"""{campo: {"de", "para"}}; segredo entra só como "alterado", sem o valor."""
		antes = self.get_doc_before_save() or frappe._dict()
		mudanca = {}
		for df in self.meta.fields:
			if df.fieldtype in no_value_fields:
				continue
			if df.fieldtype == "Password":
				if self.get(df.fieldname) != antes.get(df.fieldname) and not self.is_dummy_password(
					self.get(df.fieldname) or ""
				):
					mudanca[df.fieldname] = "alterado"
			elif df.fieldtype == "Table":
				de = [(r.integracao, r.resposta) for r in antes.get(df.fieldname) or []]
				para = [(r.integracao, r.resposta) for r in self.get(df.fieldname)]
				if de != para:
					mudanca[df.fieldname] = {"de": de, "para": para}
			elif str(antes.get(df.fieldname) or "") != str(self.get(df.fieldname) or ""):
				mudanca[df.fieldname] = {"de": antes.get(df.fieldname), "para": self.get(df.fieldname)}
		return mudanca

	def _conferir_procuracao(self):
		"""A NFS-e por procuração à operadora só liga com tudo no lugar, em qualquer ambiente."""
		self.operadora_cnpj = so_documento(self.operadora_cnpj) or None
		if not self.nfse_procuracao_ativa:
			return
		falta = []
		if len(self.operadora_cnpj or "") != 14:
			falta.append(_("o CNPJ da operadora"))
		if not self.termo_procuracao_revisto:
			falta.append(_("o termo da procuração revisto por advogado"))
		if not self.operadora_a1_validade or getdate(self.operadora_a1_validade) < getdate():
			falta.append(_("o e-CNPJ A1 da operadora, dentro da validade"))
		elif self.operadora_a1_cnpj != self.operadora_cnpj:
			falta.append(_("o e-CNPJ A1 do mesmo CNPJ da operadora"))
		if falta:
			frappe.throw(_("A NFS-e por procuração não liga enquanto faltar: {0}.").format("; ".join(falta)), title=_("Falta configurar"))

	def _conferir_respostas(self):
		for linha in self.respostas_simulador:
			possiveis = adaptadores.simulador(linha.integracao).respostas
			if linha.resposta and linha.resposta not in possiveis:
				frappe.throw(
					_("O simulador de {0} responde só: {1}.").format(linha.integracao, ", ".join(possiveis))
				)


def pendencias(config, ambiente):
	"""Cada item que falta para ligar o ambiente: [{"item", "trava"}], com trava "Certificado próprio", "CNTA", "Frete" ou vazia."""
	faltas = []
	meta = frappe.get_meta(config.doctype)
	for campo, trava, ambientes in CAMPOS_OBRIGATORIOS:
		if ambiente in ambientes and not config.get(campo):
			faltas.append({"item": _(meta.get_label(campo)), "trava": trava, "campo": campo})
	faltas += [{"item": parecer.o_que_falta(f), "trava": FUNCAO, "quem": ADVOGADO, "link": PARECERES} for chave, f in CHAVES_COM_PARECER if cint(config.get(chave)) and parecer.falta(f, ambiente)]
	for qual, rotulo, trava, ambientes in CERTIFICADOS:
		if ambiente not in ambientes or (qual == "operadora" and not config.nfse_procuracao_ativa):
			continue
		validade = config.get(f"{qual}_a1_validade")
		if not validade:
			faltas.append({"item": _("{0}: envie pelo botão Enviar A1").format(rotulo), "trava": trava})
		elif getdate(validade) < getdate():
			faltas.append({"item": _("{0}: vencido, envie outro").format(rotulo), "trava": trava})
	if ambiente in PRODUCAO:
		for metodo in frappe.get_hooks("rota_pendencias_de_producao"):
			faltas += frappe.get_attr(metodo)()
	if config.link_certificadora_ativo and not config.link_certificadora_url:
		faltas.append({"item": _(meta.get_label("link_certificadora_url")), "trava": CERTIFICADO_PROPRIO, "campo": "link_certificadora_url"})
	for integracao in adaptadores.integracoes():
		simulador = adaptadores.simulador(integracao)
		if simulador.chave and not config.get(simulador.chave):
			continue
		classe = adaptadores.classe(integracao, ambiente)
		if not classe:
			faltas.append(
				{
					"item": _("{0}: falta o adaptador para {1}").format(simulador.nome, ambiente),
					"trava": simulador.trava,
				}
			)
			continue
		for p in classe.pendencias(config):
			campo = next((c for c in QUEM_PREENCHE if p == _(meta.get_label(c))), None)
			# O nome do campo que já diz o serviço ("Asaas: chave de API") não repete o serviço na frente.
			item = p if campo and (": " in p or simulador.nome in p) else f"{simulador.nome}: {p}"
			faltas.append({"item": item, "trava": simulador.trava, **({"campo": campo} if campo else {})})
	return faltas


def bloqueios(config, ambiente):
	"""As pendências que impedem o ambiente. As da CNTA só contam com o PAA ligado, as do Frete, com o Frete ligado, e
	as do produtor rural, com os dois ligados: o Frete e ele. A da função sem parecer só existe com ela ligada.
	Sem `trava`, o item só aparece na lista: espera uma decisão (#118). A do app instalado também não segura o ambiente."""
	contam = {
		CERTIFICADO_PROPRIO: True, FUNCAO: True, CNTA: config.paa_ativo, FRETE: config.frete_ligado,
		PRODUTOR: config.frete_ligado and config.produtor_rural_ligado,
	}  # fmt: skip
	return [p for p in pendencias(config, ambiente) if contam.get(p["trava"])]


@frappe.whitelist(methods=["POST"])
def enviar_a1(qual: str, pfx_secret: str, password: str):
	"""Recebe o A1 da plataforma ou da CNTA: lido em memória, conferido, cifrado e descartado.

	O arquivo chega em base64 no corpo, nunca como File; não vai para log nem argumento de job.
	"""
	frappe.only_for("System Manager")
	for campo in ("pfx_secret", "password"):
		frappe.local.form_dict.pop(campo, None)
	rotulo = {q: r for q, r, _t, _a in CERTIFICADOS}.get(qual)
	if not rotulo:
		frappe.throw(_("Certificado desconhecido: {0}.").format(qual))
	a1 = certificado.ler_a1(pfx_secret, password)
	del pfx_secret, password
	config = frappe.get_doc(adaptadores.CONFIG)
	if qual == "cnta" and config.cnta_cnpj and a1.cnpj != config.cnta_cnpj:
		frappe.throw(_("Este certificado é do CNPJ {0} e não é da CNTA ({1}).").format(formatos.documento(a1.cnpj), formatos.documento(config.cnta_cnpj)))
	if qual == "operadora" and config.operadora_cnpj and a1.cnpj != config.operadora_cnpj:
		frappe.throw(_("Este certificado é do CNPJ {0} e não é da operadora ({1}).").format(formatos.documento(a1.cnpj), formatos.documento(config.operadora_cnpj)))
	# O envelope fica no __Auth do Frappe: nenhuma API de documento devolve esse valor.
	set_encrypted_password(config.doctype, config.name, certificado.envelope(a1), f"{qual}_a1_envelope")
	config.update(
		{
			f"{qual}_a1_titular": a1.titular,
			f"{qual}_a1_cnpj": a1.cnpj,
			f"{qual}_a1_validade": certificado.dia_de_brasilia(a1.certificado.not_valid_after_utc),
		}
	)
	del a1
	config.save(ignore_permissions=True)
	return {
		"titular": config.get(f"{qual}_a1_titular"),
		"cnpj": config.get(f"{qual}_a1_cnpj"),
		"validade": config.get(f"{qual}_a1_validade"),
	}


def carregar_a1(qual):
	"""Chave e certificado decifrados, em memória, para quem assina. Nunca sai por API."""
	return certificado.abrir(get_decrypted_password(adaptadores.CONFIG, adaptadores.CONFIG, f"{qual}_a1_envelope"))


@frappe.whitelist(methods=["POST"])
def testar_conexao(integracao: str):
	"""O botão Testar conexão: resposta em linguagem simples, sem detalhe técnico."""
	frappe.only_for("System Manager")
	try:
		return adaptadores.adaptador(integracao, adaptadores.ambiente() if integracao in adaptadores.DO_EMITENTE else None).testar()
	except frappe.ValidationError as erro:
		return str(erro)
	except Exception:
		frappe.log_error(f"Testar conexão: {integracao}")
		return _("Não conectou. O detalhe ficou no Error Log para a equipe técnica.")


def linhas_dos_simuladores():
	"""Uma linha de resposta por simulador registrado. Roda no install e no migrate."""
	tem = set(frappe.get_all("Resposta do Simulador", {"parent": adaptadores.CONFIG}, pluck="integracao"))
	for integracao in adaptadores.integracoes():
		if integracao not in tem:
			frappe.get_doc(
				{
					"doctype": "Resposta do Simulador",
					"parent": adaptadores.CONFIG,
					"parenttype": adaptadores.CONFIG,
					"parentfield": "respostas_simulador",
					"idx": len(tem) + 1,
					"integracao": integracao,
					"resposta": adaptadores.simulador(integracao).respostas[0],
				}
			).db_insert()
			tem.add(integracao)
