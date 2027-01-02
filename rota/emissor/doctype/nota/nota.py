import re
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

import frappe
from frappe import _
from frappe.model import no_value_fields, table_fields
from frappe.utils import getdate, now_datetime

from rota.emissor import caminho, ciot, dfe, nfse, simplificado
from rota.emissor.situacao import AUTORIZADA, AUTORIZADO, SAIU, SO_CTE, Falta
from rota.emissor.suspensao import dias_uteis
from rota.nucleo import adaptadores, certificado, empresa, formatos, inscricao, municipios
from rota.nucleo.doctype.apolice import apolice
from rota.nucleo.doctype.pessoa.pessoa import logada
from rota.nucleo.doctype.veiculo.veiculo import CONTA
from rota.nucleo.documentos import cnpj_valido, documento_valido, so_digitos, so_documento
from rota.nucleo.isolamento import Isolado

# Onde o tomador não vai como isento de inscrição (MOC do CT-e, regra G024, lida em 30/12/2026).
SEM_ISENTO = ("AM", "BA", "CE", "GO", "MG", "MS", "MT", "PE", "RN", "SE", "SP", "PI", "PA", "RJ")
PRAZO_DO_SUBSTITUTO = timedelta(days=60)  # Ajuste SINIEF 09/07; MOC do CT-e, regra G065 do Simplificado e a do comum
FRETE_MAXIMO = 9_999_999.99  # MOC do CT-e, regra G046
EDITAVEL = ("Rascunho", "Pronta para emitir", "Rejeitada")
EMITIVEL = (*EDITAVEL, SO_CTE)
# O que vai só no MDF-e (dfe.montar_mdfe) e muda depois do CT-e autorizado (#85): a averbação que chega depois, e o que a
# SEFAZ recusou no MDF-e (301 a 303, 663, 684, 698, 699, 731 a 734). A frota, só até o primeiro MDF-e da Nota sair.
VALE_PEDAGIO = (
	"vale_pedagio_fornecedor", "vale_pedagio_comprovante", "vale_pedagio_valor", "vale_pedagio_pagador",
	"vale_pedagio_categoria",
)  # fmt: skip
# O MDF-e da transportadora (#86) chega depois do CT-e: busca, código de barras ou PDF.
MDFE_DA_TRANSPORTADORA = ("mdfe_transportadora",)
DO_SEGURO_E_PEDAGIO = ("seguro_responsavel", "seguro_documento", *apolice.CAMPOS, "averbacao", *VALE_PEDAGIO, *MDFE_DA_TRANSPORTADORA)
DA_VIAGEM = (
	"percurso", "ncm", "tipo_carga", "ciot", "ciot_documento", "pagamento_nome", "pagamento_documento", "pagamento_pix",
	"pagamento_banco", "pagamento_agencia", "pagamento_a_prazo", "pagamento_adiantamento", "parcelas",
)  # fmt: skip
DA_FROTA = ("veiculo", "reboques", "motorista", "condutor_nome", "condutor_cpf")
# Saiu o primeiro MDF-e: os outros da viagem repetem o caminhão, quem paga e a conta. O vencimento, não: a parcela pode vencer.
JA_NO_MDFE = (*DA_FROTA, "pagamento_nome", "pagamento_documento", "pagamento_pix", "pagamento_banco", "pagamento_agencia")
CIOT_DEPOIS = ("ciot", "ciot_documento")  # a NFS-e sai sem o CIOT; o número vem depois (#66)
# Nota preparada (#88, spec #51): o TAC muda só isto; o resto é o combinado com a Empresa, que só corrige a devolvida.
CONTA_DO_TAC = ("pagamento_pix", "pagamento_banco", "pagamento_agencia")  # onde ele recebe (infBanc do MDF-e)
DO_TAC = ("veiculo", "reboques", "percurso", *CONTA_DO_TAC)
COM_O_TAC = ("Enviada", "Aceita")
COM_A_EMPRESA = ("Preparada", "Devolvida")
SO_O_TAC = "Na Nota preparada você muda só o veículo, o percurso e a conta ou o PIX em que recebe. Se o valor, o CIOT ou quem paga estiver errado, devolva à Empresa com o motivo."
TRANSPORTADORA_FEZ_O_MDFE = "Sim"
PRAZO_MAXIMO = 30  # dias úteis para quitar o frete (Lei 13.703/2018, art. 7º, § 12), contados por suspensao.dias_uteis
CTE_NO_MDFE = re.compile(r"<chCTe>(\w{44})</chCTe>")  # o CNPJ na chave pode ter letras
CAVALO = "03"  # tpRod do cavalo mecânico (mdfeModalRodoviario_v3.00.xsd)
# Documento que já saiu para o autorizador: a entrega dele não muda mais (#57).
NAO_SEI = "Não sei"
# Vira True quando o MDF-e com CT-e iniciado em outra UF passar no teste em homologação (#57): o MOC não diz se a
# SVRS aceita (só a F08 prende o município de carregamento à UFIni). Até lá, a produção não oferece.
MDFE_COM_CTE_DE_OUTRA_UF = False


# O que o CT-e 4.00 e o MDF-e 3.00 aceitam em cada texto (maxLength dos XSD em rota/emissor/xsd). O app não corta sozinho:
# avisa antes de emitir e marca o campo.
LETRAS = {"produto": 60, "pagamento_nome": 60, "pagamento_pix": 60, "pagamento_agencia": 10}
LETRAS_DA_PARTE = {"nome": 60, "numero": 60, "complemento": 60, "bairro": 60}
RUA_DO_EMITENTE = ("logradouro", "numero", "complemento", "bairro")  # a rua dele tem limite menor que o do campo (TEndeEmi)
PONTAS = {"Expedidor": ("origem", "cep_carga"), "Recebedor": ("destino", "cep_descarga")}  # de quem pega e a quem entrega no redespacho
DA_ENTREGA = {"Expedidor": ("coleta", "cep_coleta"), "Recebedor": ("descarga", "cep_descarga")}


def _comprido(texto, limite):
	"""Passa do limite como o Montador escreve: com os espaços seguidos juntos num só."""
	return len(" ".join(str(texto or "").split())) > limite


def _so_ie(texto):
	"""Sem pontuação, ou o literal ISENTO, como a SEFAZ quer (MOC do CT-e, G023). Texto sem número nenhum é "não tem"; com letra no
	meio fica como veio, e a pendência pede para corrigir: apagar faria quem paga sair como não contribuinte."""
	ie = _so_chave(texto) or ""
	return "ISENTO" if ie.startswith("ISENT") else ie if re.search(r"\d", ie) else None


def _so_chave(texto):
	return re.sub(r"[^0-9A-Z]", "", (texto or "").upper()) or None


def chaves(texto):
	"""As chaves de NF-e de um texto separado por vírgula, espaço ou linha, com o CNPJ alfanumérico."""
	return [so_documento(c) for c in re.split(r"[,;\s]+", texto or "") if c.strip()]


def _falta_no_participante(p):
	"""Os campos que faltam no participante do que o CT-e pede: documento, nome e endereço."""
	p = p or frappe._dict()
	faltam = [c for c in ("nome", "logradouro", "numero", "bairro") if not p.get(c)]
	return ([] if len(p.documento or "") in (11, 14) else ["documento"]) + faltam + _falta_na_cidade(p)


def _da_parte(campos, parte, subcontratado=False):
	"""O que falta de quem está na Nota, com o nome que a pessoa usa: 'o endereço da transportadora'."""
	if parte == "Tomador":
		quem, dele = (_("a transportadora"), _("da transportadora")) if subcontratado else (_("quem paga o frete"), _("de quem paga o frete"))
	else:
		quem, dele = _("o {0}").format(_(parte).lower()), _("do {0}").format(_(parte).lower())
	if {"documento", "nome"} & set(campos):
		return _("{0} (documento, nome e endereço)").format(quem)
	return _("o endereço {0}").format(dele)


def _falta_na_cidade(local, ponta=""):
	"""A cidade e a UF que faltam; com as duas e sem o código IBGE, a cidade não é daquela UF."""
	faltam = [c for c in (f"{ponta}municipio", f"{ponta}uf") if not local.get(c)]
	return faltam or ([] if len(local.get(f"{ponta}cod_mun") or "") == 7 else [f"{ponta}municipio"])


def _menor_percurso(nota):
	"""Os estados entre a origem e o destino, passando por cada coleta e depois por cada descarga, na ordem das entregas."""
	if not (nota.origem_uf and nota.destino_uf):
		return None
	paradas = [e.get(uf) for uf in ("coleta_uf", "descarga_uf") for e in nota.entregas]
	rota = [nota.origem_uf.upper()]
	for uf in [*(p.upper() for p in paradas if p), nota.destino_uf.upper()]:
		if uf != rota[-1]:
			rota += [*dfe.menor_percurso(rota[-1], uf), uf]
	return ", ".join(rota[1:-1])


# O que falta numa entrega, com o nome que a pessoa usa. A distância não entra: sem ela, o frete se divide só pelo peso.
DADOS_DA_ENTREGA = {
	"coleta_municipio": "a cidade da coleta", "coleta_uf": "o estado da coleta", "cep_coleta": "o CEP da coleta",
	"descarga_municipio": "a cidade da descarga", "descarga_uf": "o estado da descarga", "cep_descarga": "o CEP da descarga",
	"nfes": "a chave da NF-e", "peso": "o peso", "valor_carga": "o valor da carga", "valor_frete": "o valor do frete",
}  # fmt: skip


def _falta_na_entrega(grupo, campos):
	return Falta(_("na entrega {0}, {1}").format(grupo, ", ".join(_(DADOS_DA_ENTREGA[c]) for c in campos)), *(f"entregas.{grupo}.{c}" for c in campos))


class Nota(Isolado):
	def _codigos_das_cidades(self):
		"""O caminhoneiro só escolhe a cidade: o estado e o código IBGE de cada uma vêm da lista oficial."""
		for ponta in ("origem", "destino"):
			municipios.preencher(self, f"{ponta}_municipio", f"{ponta}_uf", f"{ponta}_cod_mun")
		for p in self.participantes:
			municipios.preencher(p, "municipio", "uf", "cod_mun")
		for e in self.entregas:
			for ponta in ("coleta", "descarga"):
				municipios.preencher(e, f"{ponta}_municipio", f"{ponta}_uf", f"{ponta}_cod_mun")

	def get_invalid_links(self, *args, **kwargs):
		"""O dono do veículo e do motorista é conferido no `validate`. O Frappe conferiria antes se eles existem, e a
		recusa do que não existe seria outra: diria que o de outra pessoa está cadastrado."""
		veiculo, motorista = self.veiculo, self.motorista
		invalidos, cancelados = super().get_invalid_links(*args, **kwargs)
		self.veiculo, self.motorista = veiculo, motorista  # o Frappe apaga do campo o nome que não existe
		return [i for i in invalidos if i[0] not in ("veiculo", "motorista")], cancelados

	def validate(self):
		correcao = self.flags.pop("correcao", None)
		self.update(correcao or {})  # só rota.emissor.correcao preenche: pela API os campos ficam de fora
		self._fix_numeric_types()  # o app manda os Check como texto, e "0" é verdadeiro no Python
		anterior = self.get_doc_before_save()
		if anterior and anterior.situacao not in EDITAVEL:
			livres = {SO_CTE: anterior.so_do_mdfe(), AUTORIZADA: nfse.na_cidade(anterior) and CIOT_DEPOIS}.get(anterior.situacao)
			fixos = [f.fieldname for f in self.meta.fields if f.fieldtype not in ("Table", "Section Break") and f.fieldname not in (livres or ())]
			if not livres or any(self.get(c) != anterior.get(c) for c in fixos):
				frappe.throw(_("Esta Nota já foi para o autorizador e não muda mais."))
		if self.so_estadia and anterior and not correcao and self._mudancas(anterior):
			frappe.throw(_("Esta Nota corrige um CT-e já autorizado e não muda. Se algo saiu errado, comece a correção de novo."))
		if self.tac_documento:
			self._preparada(anterior)
		elif bool(self.caminhoneiro) == bool(self.empresa):
			frappe.throw(_("A Nota é do Caminhoneiro ou da Empresa."))
		elif self.situacao == AUTORIZADA:
			pass  # só falta o CIOT da NFS-e (#66), e o caminhão já pode ter saído do cadastro
		elif self.empresa:
			self._da_empresa()
		else:
			self._do_caminhoneiro()
		if not anterior or anterior.situacao in EDITAVEL:
			for p in self.participantes:
				p.ie = _so_ie(p.ie)
			self._codigos_das_cidades()  # antes das entregas, que copiam a primeira coleta e a última descarga
		self._so_um_trecho()  # antes das somas e do percurso: as pontas do redespacho mandam na cidade
		self._entregas(anterior)
		if not anterior or anterior.situacao in EDITAVEL:
			self._percurso_sugerido(anterior)
			if self.simplificado and not simplificado.cabe(self) and not any(d.situacao in SAIU for d in self.documentos):
				self.simplificado = 0  # tirou a segunda entrega: sem isto a Nota pediria o comum sem dar o botão de voltar
		if anterior and anterior.averbacoes() != self.averbacoes():
			self.averbacao_ctes = 0  # números novos: o "vale para todos" era dos antigos
		for campo in (
			"origem_cod_mun", "destino_cod_mun", "ncm", "cep_carga", "cep_descarga", "ciot", "condutor_cpf",
			"vale_pedagio_comprovante",
		):  # fmt: skip
			self.set(campo, so_digitos(self.get(campo)) or None)
		for campo in ("cte_transportadora", "ciot_placa"):
			self.set(campo, _so_chave(self.get(campo)))
		for campo in (
			"ciot_documento", "pagamento_documento", "seguro_documento", "seguradora_cnpj", "vale_pedagio_fornecedor", "vale_pedagio_pagador",
		):  # fmt: skip
			self.set(campo, so_documento(self.get(campo)) or None)  # o CNPJ pode ter letras
		# O PDF é lido sem olhar o File: só vale o que rota.emissor.subcontratacao gravou. O permlevel não basta: o Frappe não o
		# aplica às linhas de uma Nota nova.
		guardados = {m.name: m for m in (anterior.mdfes_da_transportadora if anterior else [])}
		for m in self.mdfes_da_transportadora:
			antes = guardados.get(m.name) or frappe._dict()
			m.chave, m.pdf, m.xml = _so_chave(m.chave), antes.pdf, antes.xml
		if self.subcontratacao:
			self.toma = "4"  # quem paga é a transportadora que contratou (spec #51)
			if self.mdfes_da_transportadora:
				self.mdfe_transportadora = TRANSPORTADORA_FEZ_O_MDFE  # trava do app: com o MDF-e dela guardado, não sai outro
		if not anterior or anterior.situacao in EDITAVEL:
			self._pagamento_sugerido(anterior)
			self._ciot_de_quem_paga(anterior)
		elif anterior.situacao == SO_CTE and not self.mdfe_saiu():
			self._conta_do_cadastro()  # a retomada da conta tirou o PIX, e o dono já informou o dele
		for linha in self.nfes:
			linha.chave = so_documento(linha.chave)  # CNPJ alfanumérico na chave
		for linha in self.participantes:
			linha.documento, linha.cep = so_documento(linha.documento), so_digitos(linha.cep) or None
		if self.situacao != AUTORIZADA:
			self._conferir_reboques()
		if anterior and self.tac_documento and anterior.situacao in EDITAVEL:
			self._so_quem_pode(anterior)
		ciot.datas_previstas(self)
		self._recalcular()

	def before_save(self):
		pontas = [m for m in (self.origem_municipio, self.destino_municipio) if m]
		self.titulo = _("{0} a {1}").format(*pontas) if len(pontas) == 2 else _("Nota sem o trajeto")

	def on_update(self):
		antes = self.flags.pop("conta_antes", None)
		if antes is not None:
			from rota.emissor import preparada  # preparada importa emissao, que importa esta Nota

			preparada.avisar_conta(self, antes)

	def _recalcular(self):
		if self.situacao in ("Rascunho", "Pronta para emitir"):
			self.situacao = "Rascunho" if self.pendencias() else "Pronta para emitir"

	def so_do_mdfe(self):
		"""Os campos que ainda mudam com um CT-e autorizado: os que vão só no MDF-e. Na preparada, os que o TAC já mudava."""
		da_viagem = self.do_tac() if self.tac_documento else (*DA_VIAGEM, *DA_FROTA)
		return (*DO_SEGURO_E_PEDAGIO, *(c for c in da_viagem if not (self.mdfe_saiu() and c in JA_NO_MDFE)))

	def mdfe_saiu(self):
		"""Um MDF-e da Nota já foi: os das outras UFs repetem JA_NO_MDFE. Cancelado, ele sai de novo, e pode ser com outro."""
		return any(d.tipo == "MDF-e" and d.situacao in SAIU and d.situacao != "Cancelado" for d in self.documentos)

	# --- Nota preparada (#88) ---

	def da_frota(self):
		"""A Nota da frota própria da Empresa (#87). A preparada também tem `empresa`, mas o emitente é o TAC."""
		return bool(self.empresa) and not self.tac_documento

	def _preparada(self, anterior):
		documento = so_documento(self.tac_documento)
		if not (self.empresa and documento_valido(documento)):
			frappe.throw(_("Confira o CPF ou o CNPJ do TAC."))
		self.tac_documento = documento
		if not anterior:
			self.preparo = "Preparada"
		if self.recebida():  # só o link aberto por quem foi contratado põe o caminhoneiro ou a Empresa contratada (vincular)
			if self.situacao != AUTORIZADA:
				self._de_quem_recebeu()
		else:
			self.emitente = self.veiculo = self.motorista = None
			self.set("reboques", [])

	def recebida(self):
		"""Quem foi contratado já abriu o link da Nota preparada."""
		return bool(self.caminhoneiro or self.contratada)

	def dono(self):
		"""(DocType, nome) de quem transporta e emite: o cadastro de onde saem o RNTRC, o caminhão e a conta."""
		if self.contratada or self.da_frota():
			return "Empresa", self.contratada or self.empresa
		return "Caminhoneiro", self.caminhoneiro

	def do_tac(self):
		"""O que quem recebeu a Nota preparada muda nela. A Empresa contratada escolhe também quem dirige."""
		return (*DO_TAC, *DA_FROTA) if self.contratada else DO_TAC

	def _de_quem_recebeu(self):
		if self.contratada:
			self._da_empresa()
		else:
			self._do_caminhoneiro()

	def vincular(self, caminhoneiro=None, contratada=None):
		"""Quem foi contratado abriu o link: a Nota passa a ser dele também, com o emitente e o veículo dele."""
		self.caminhoneiro, self.contratada = caminhoneiro, contratada
		self.frota_do_cadastro()

	def frota_do_cadastro(self):
		"""O caminhão e os reboques que estão no cadastro de quem emite agora."""
		if self.veiculo and not frappe.db.exists("Veiculo", self.veiculo):
			self.veiculo = None
		self._de_quem_recebeu()
		self._gravar_a_frota()

	def largar(self, *removidos):
		"""Os Veículos e o Motorista que saíram do cadastro saem também da Nota aberta, e ela pede outros."""
		if self.veiculo in removidos:
			self.veiculo = None
		if self.motorista in removidos:
			self.motorista = self.condutor_nome = self.condutor_cpf = None
		self.set("reboques", [r for r in self.reboques if r.reboque not in removidos])
		self._gravar_a_frota()

	def _gravar_a_frota(self):
		self.travar()  # o db_update grava a linha toda: por cima de quem acabou de emitir, desfaria o Emitindo
		self._recalcular()
		self.db_update()  # sem o save: o caminhoneiro é set_only_once, e quem chama já conferiu de quem é a Nota
		self.update_child_table("reboques")

	def eh_o_tac(self):
		"""Se a pessoa logada é quem recebeu a Nota preparada: o caminhoneiro, ou quem está na equipe da Empresa contratada."""
		if self.contratada:
			equipe = {"empresa": self.contratada, "pessoa": logada() or "", "situacao": "Ativo"}
			return bool(frappe.db.exists("Membro da Empresa", equipe))
		pessoa = self.caminhoneiro and frappe.db.get_value("Caminhoneiro", self.caminhoneiro, "pessoa")
		return bool(pessoa) and frappe.db.get_value("Pessoa", pessoa, "usuario") == frappe.session.user

	def travar(self):
		"""Trava a linha até o commit e recusa se outra pessoa mudou a Nota desde a leitura: cancelar e emitir no mesmo
		instante deixavam documento autorizado numa Nota cancelada."""
		campos = ("situacao", "preparo", "etapa")
		atual = frappe.db.get_value("Nota", self.name, campos, as_dict=True, for_update=True)
		if any((atual[campo] or None) != (self.get(campo) or None) for campo in campos):
			frappe.throw(_("Esta Nota acabou de mudar. Abra de novo e confira antes de emitir."))

	def exigir_tac(self, emitir=True):
		"""Emitir e os eventos da Nota preparada: só o TAC. Emitir, só depois de aceitar; o evento do documento já
		autorizado não depende do preparo."""
		if not self.eh_o_tac():
			frappe.throw(_("Quem emite a Nota preparada é o TAC, no aparelho dele."), frappe.PermissionError)
		if self.contratada:
			empresa.exigir_emissao(self.contratada)
		if emitir and self.preparo != "Aceita":
			frappe.throw(_("Aceite a Nota preparada antes de emitir."))

	def _so_quem_pode(self, anterior):
		mudou = self._mudancas(anterior)
		if self.flags.condutor_do_cadastro:
			mudou.discard("condutor_nome")  # quem trocou foi o app, com o nome do cadastro
		if self.eh_o_tac():
			if mudou - set(self.do_tac()) or (mudou and anterior.preparo not in COM_O_TAC):
				frappe.throw(_(SO_O_TAC))
			if mudou & set(CONTA_DO_TAC):
				self.flags.conta_antes = {c: anterior.get(c) for c in CONTA_DO_TAC}  # a Empresa é avisada (on_update)
		elif mudou <= {"tac_email", "tac_celular"} and anterior.preparo == "Enviada" and not anterior.recebida():
			pass  # o link foi ao endereço errado: ninguém o abriu
		elif mudou and anterior.preparo not in COM_A_EMPRESA:
			frappe.throw(_("A Nota preparada está com o TAC. Ela só muda quando ele devolver."))

	def _mudancas(self, anterior):
		"""Os campos do formulário (permlevel 0, tabelas inclusive) que mudaram neste save."""

		def linhas(doc, f):
			campos = [c.fieldname for c in frappe.get_meta(f.options).fields if c.fieldtype not in no_value_fields]
			return [tuple(r.get(c) or None for c in campos) for r in doc.get(f.fieldname)]

		mudou = set()
		for f in self.meta.fields:
			if f.permlevel or (f.fieldtype in no_value_fields and f.fieldtype not in table_fields):
				continue
			if f.fieldtype in table_fields:
				diferente = linhas(self, f) != linhas(anterior, f)
			else:
				diferente = (self.get(f.fieldname) or None) != (anterior.get(f.fieldname) or None)
			if diferente:
				mudou.add(f.fieldname)
		return mudou

	def _do_caminhoneiro(self):
		caminhoneiro = frappe.get_doc("Caminhoneiro", self.caminhoneiro)
		if self.situacao in EDITAVEL or not self.emitente:  # com o CT-e autorizado, o MDF-e é do mesmo
			self.emitente = certificado.emitente_do(caminhoneiro, criar=True)
		if not self.veiculo:
			self.veiculo = frappe.db.get_value("Veiculo", {"caminhoneiro": self.caminhoneiro, "tipo": "Tração"})
		elif frappe.db.get_value("Veiculo", self.veiculo, "caminhoneiro") != self.caminhoneiro:
			frappe.throw(_("Escolha um veículo do seu cadastro."))
		if self.situacao in EMITIVEL and not self.mdfe_saiu():  # os reboques são os do cadastro (até 3), sem digitar de novo (história 5)
			reboques = frappe.db.get_values("Veiculo", {"caminhoneiro": self.caminhoneiro, "tipo": "Reboque"}, "name", order_by="creation asc, placa asc", pluck=True)
			self.set("reboques", [{"reboque": r} for r in reboques])
		if not self.condutor_cpf or (self.condutor_cpf == caminhoneiro.cpf and self.situacao in EDITAVEL):
			self.condutor_nome, self.condutor_cpf = caminhoneiro.nome, caminhoneiro.cpf  # o nome corrigido no cadastro vale
			self.flags.condutor_do_cadastro = True
		self.motorista = None  # é da frota de uma Empresa: o nome, o e-mail e o celular dele não são daqui
		self._apolice_propria("caminhoneiro", self.caminhoneiro)

	def _da_empresa(self):
		"""Frota própria (#87): veículo e motorista escolhidos na frota; a apólice da Empresa, se faltar (#85)."""
		dona = self.dono()[1]
		self.emitente = frappe.db.get_value("Empresa", dona, "emitente")
		for campo, doctype, filtro in (("veiculo", "Veiculo", {"tipo": "Tração"}), ("motorista", "Motorista", {})):
			if self.situacao in EDITAVEL and not self.get(campo):  # com um só, não há o que escolher
				unico = frappe.db.get_values(doctype, {"empresa": dona, **filtro}, "name", limit=2, pluck=True)
				self.set(campo, unico[0] if len(unico) == 1 else None)
		veiculo = self.veiculo and frappe.db.get_value("Veiculo", self.veiculo, ["empresa", "tipo"], as_dict=True)
		if self.veiculo and not (veiculo and veiculo.empresa == dona and veiculo.tipo == "Tração"):
			frappe.throw(_("Escolha um veículo de tração da frota da Empresa."))
		self.condutor_nome = self.condutor_cpf = None
		if self.motorista:
			motorista = frappe.db.get_value("Motorista", self.motorista, ["empresa", "nome", "cpf"], as_dict=True)
			if not motorista or motorista.empresa != dona:
				frappe.throw(_("Escolha um motorista da Empresa."))
			self.condutor_nome, self.condutor_cpf = motorista.nome, motorista.cpf
		self._apolice_propria("empresa", dona)

	def _conferir_reboques(self):
		"""Até 3 reboques (veicReboque do MDF-e), sem repetir, do mesmo dono do veículo de tração."""
		nomes = [r.reboque for r in self.reboques]
		if len(nomes) > 3 or len(set(nomes)) != len(nomes):
			frappe.throw(_("Escolha até 3 reboques diferentes."))
		doctype, quem = self.dono()
		dono = (doctype.lower(), quem)
		for nome in nomes:
			reboque = frappe.db.get_value("Veiculo", nome, ["tipo", dono[0]], as_dict=True)
			if not reboque or reboque.tipo != "Reboque" or reboque.get(dono[0]) != dono[1]:
				frappe.throw(_("Escolha um reboque da frota da Empresa.") if doctype == "Empresa" else _("Escolha um reboque do seu cadastro."))

	def reboques_da_viagem(self):
		return [frappe.get_doc("Veiculo", r.reboque) for r in self.reboques]

	def _apolice_propria(self, dono, nome):
		"""A apólice guardada em Documentos (ou na Empresa) entra quando o seguro é do emitente e nada foi digitado."""
		propria = self.seguro_responsavel == "1" and apolice.da(dono, nome)
		if propria and not any(self.get(c) for c in apolice.CAMPOS):
			self.update({c: propria[c] for c in apolice.CAMPOS})

	def mdfe_da_transportadora(self):
		"""Subcontratado e a transportadora já fez o MDF-e da viagem: sai só o CT-e (#86)."""
		return bool(self.subcontratacao) and self.mdfe_transportadora == TRANSPORTADORA_FEZ_O_MDFE

	def _so_um_trecho(self):
		"""No redespacho, a viagem começa no Expedidor e termina no Recebedor: a cidade e o CEP são os deles."""
		self.trecho = 1 if self.trecho and self.subcontratacao else 0
		if not self.trecho:
			self.participantes = [p for p in self.participantes if p.papel not in PONTAS]
		for papel, (ponta, cep) in PONTAS.items():
			if quem := self.participante(papel):
				self.update({f"{ponta}_{c}": quem.get(c) for c in ("cod_mun", "municipio", "uf") if quem.get(c)})
				self.set(cep, quem.cep or self.get(cep))
				for e in self.entregas:  # todas saem do mesmo Expedidor, ou vão ao mesmo Recebedor (Ajuste SINIEF 09/07, cl. 3ª)
					local, seu_cep = DA_ENTREGA[papel]
					e.update({f"{local}_{c}": quem.get(c) for c in ("cod_mun", "municipio", "uf") if quem.get(c)})
					e.set(seu_cep, quem.cep or e.get(seu_cep))

	def _percurso_sugerido(self, anterior):
		"""Em branco, o caminho com menos estados por todas as paradas. Mudou uma parada e o percurso era o sugerido, sugere de novo:
		o antigo iria para o MDF-e."""
		if anterior and self.percurso == anterior.percurso == _menor_percurso(anterior):
			self.percurso = None
		if not self.percurso:
			self.percurso = _menor_percurso(self) or self.percurso

	def pagador(self):
		"""(nome, documento) do tomador da Nota, que é quem paga o frete se ninguém disser outro."""
		papel = {"0": "Remetente", "3": "Destinatário", "4": "Tomador"}.get(self.toma)
		quem = papel and self.participante(papel)
		return (quem.nome or None, so_documento(quem.documento) or None) if quem else (None, None)

	def _pagamento_sugerido(self, anterior):
		"""Em branco, quem paga é o tomador da Nota e o PIX é o do cadastro do caminhoneiro; a tela mostra e ele corrige.
		Trocou o tomador e o pagador era o anterior, o pagador acompanha: vai no MDF-e e no CIOT."""
		atual = (self.pagamento_nome or None, self.pagamento_documento or None)
		era_o_tomador = anterior and not self.ciot_gerado and atual == anterior.pagador()
		if any(self.pagador()) and (era_o_tomador or not any(atual)):
			self.pagamento_nome, self.pagamento_documento = self.pagador()
		self._conta_do_cadastro()

	def _conta_do_cadastro(self):
		if self.caminhoneiro and not self.tac_documento and not (self.pagamento_pix or self.pagamento_banco):
			conta = frappe.db.get_value("Caminhoneiro", self.caminhoneiro, ["pix", "banco", "agencia"], as_dict=True) or {}
			self.update({"pagamento_pix": conta.get("pix"), "pagamento_banco": conta.get("banco"), "pagamento_agencia": conta.get("agencia")})
		if self.da_frota() and not (self.pagamento_pix or self.pagamento_banco):
			self.update(dict(zip(CONTA_DO_TAC, frappe.db.get_value("Empresa", self.empresa, CONTA), strict=True)))
		if self.da_frota() and not (self.pagamento_pix or self.pagamento_banco):  # a Empresa antiga não tem conta no cadastro: vale a da última Nota que saiu
			equipe = frappe.db.get_values("Membro da Empresa", {"empresa": self.empresa}, "pessoa", pluck=True)
			retomada = frappe.db.get_value(  # antes dela, a conta pode ser a de quem tomou o acesso
				"Evento de Auditoria", {"acao": "Conta retomada", "referencia_nome": ["in", [p for p in equipe if p]]}, "creation", order_by="creation desc"
			)
			ultima = frappe.get_list(
				"Nota", {"empresa": self.empresa, "creation": [">", retomada or "2000-01-01"], "tac_documento": ["is", "not set"], "situacao": ["not in", [*EDITAVEL, "Emitindo"]]},
				list(CONTA_DO_TAC), or_filters={"pagamento_pix": ["is", "set"], "pagamento_banco": ["is", "set"]}, order_by="creation desc", limit=1,
			)  # fmt: skip
			self.update(ultima[0] if ultima else {})

	def _ciot_de_quem_paga(self, anterior):
		"""Quem paga o frete costuma ser quem gerou o CIOT: entra sozinho, acompanha a troca do pagador, e a pessoa corrige."""
		era_ele = anterior and anterior.ciot_documento and self.ciot_documento == anterior.ciot_documento == anterior.pagamento_documento
		if self.ciot and not self.ciot_gerado and (era_ele or not self.ciot_documento):
			self.ciot_documento = self.pagamento_documento

	def participante(self, papel, documento=None):
		return next((p for p in self.participantes if p.papel == papel and (not documento or p.documento == documento)), None)

	def averbacoes(self):
		"""Os números que a seguradora deu, um por linha: com vários CT-e, ela averba cada um."""
		return list(dict.fromkeys(a.strip() for a in re.split(r"[\n,;]", self.averbacao or "") if a.strip()))

	def ctes_ate(self, etapa):
		"""Os `ctes` das coletas até esta."""
		return [(grupo, gs) for grupo, gs in self.ctes() if gs[0].etapa <= etapa]

	def ctes_que_faltam(self):
		"""As entregas sem CT-e autorizado até a coleta de agora, quando outra já tem: a viagem saiu pela metade."""
		sairam = {d.grupo or None for d in self.autorizados("CT-e")}
		return [grupo for grupo, _gs in self.ctes_ate(self.etapa or 1) if grupo not in sairam] if sairam else []

	def averbacao_em_duvida(self, etapa=None):
		"""{ctes, numeros} quando há menos números de averbação do que CT-e. A seguradora pode dar um só para todos, então o app
		pergunta; `averbacao_ctes` guarda para quantos CT-e a pessoa disse que valem. Outra coleta pergunta de novo."""
		numeros = len(self.averbacoes())
		if not (numeros and self.entregas) or self.so_estadia or self.mdfe_da_transportadora() or nfse.na_cidade(self) or self.na_nff():
			return None
		ctes = len(self.ctes_ate(etapa or self.etapa or 1))
		return {"ctes": ctes, "numeros": numeros} if max(numeros, self.averbacao_ctes or 0) < ctes else None

	# --- várias coletas e entregas (#57) ---

	def grupos(self):
		"""Um CT-e por grupo de remetente e destinatário. Sem linhas em `entregas`, a Nota é o grupo único."""
		if not self.entregas:
			return [frappe._dict(
				grupo=None, etapa=1, remetente=self.participante("Remetente"), destinatario=self.participante("Destinatário"),
				origem={"cod_mun": self.origem_cod_mun, "municipio": self.origem_municipio, "uf": self.origem_uf},
				destino={"cod_mun": self.destino_cod_mun, "municipio": self.destino_municipio, "uf": self.destino_uf},
				peso=self.peso, valor_carga=self.valor_carga, valor_frete=self.valor_frete,
				nfes=[n.chave for n in self.nfes], cep_carga=self.cep_carga, cep_descarga=self.cep_descarga,
				cte_complementado=self.cte_complementado, cte_transportadora=self.cte_transportadora, **self._no_icms(self.participante("Remetente"), self.participante("Destinatário")),
			)]  # fmt: skip
		coletas = self.coletas()
		return [frappe._dict(
			grupo=str(e.idx), etapa=coletas.index(e.coleta_cod_mun) + 1, remetente=self.participante("Remetente", e.remetente),
			destinatario=self.participante("Destinatário", e.destinatario),
			origem={"cod_mun": e.coleta_cod_mun, "municipio": e.coleta_municipio, "uf": e.coleta_uf},
			destino={"cod_mun": e.descarga_cod_mun, "municipio": e.descarga_municipio, "uf": e.descarga_uf},
			peso=e.peso, valor_carga=e.valor_carga, valor_frete=e.valor_frete, nfes=chaves(e.nfes),
			cep_carga=e.cep_coleta, cep_descarga=e.cep_descarga, distancia_km=e.distancia_km, cte_transportadora=e.cte_transportadora,
			**self._no_icms(self.participante("Remetente", e.remetente), self.participante("Destinatário", e.destinatario)),
		) for e in self.entregas]  # fmt: skip

	def _no_icms(self, remetente, destinatario):
		"""A situação no ICMS de quem paga este CT-e. A SEFAZ recusa contribuinte sem IE e isento com IE (MOC do CT-e, regras G022 a
		G024): sem IE, ele vai como não contribuinte."""
		tomador = {"0": remetente, "3": destinatario, "4": self.participante("Tomador")}.get(self.toma) or frappe._dict()
		ie = (tomador.ie or "").strip().upper()
		if self.ind_ie_toma != "9" and ie == "ISENTO" and tomador.uf not in SEM_ISENTO:
			return {"ind_ie_toma": "2"}
		return {"ind_ie_toma": "1" if self.ind_ie_toma != "9" and re.search(r"\d", ie) else "9"}

	def ctes(self):
		"""[(grupo do CT-e, as entregas dele)]: um por entrega ou, no Simplificado, um só para todas (Ajuste SINIEF 09/07, cl. 3ª-B)."""
		grupos = self.grupos()
		return [(None, grupos)] if self.simplificado else [(g.grupo, [g]) for g in grupos]

	def _velha(self, chave):
		# shortcut: no Simulado a carga é inventada e pode ter qualquer data; a regra vale onde há SEFAZ do outro lado.
		return dfe.meses_da_chave(chave) > 6 and (self.ambiente or certificado.ambiente_do(self.emitente)) != "Simulado"

	def _nfes_por_sair(self):
		"""As chaves de NF-e das entregas cujo CT-e ainda não foi para o autorizador."""
		sairam = self._entregas_que_sairam()
		return [c for g in self.grupos() if g.grupo not in sairam for c in g.nfes]

	def _entregas_que_sairam(self):
		"""Os números das entregas cujo CT-e já foi para o autorizador."""
		saiu = {d.grupo or None for d in self.documentos if d.tipo == "CT-e" and d.situacao in SAIU}
		return {g.grupo for grupo, gs in self.ctes() if grupo in saiu for g in gs}

	def coletas(self):
		"""As cidades de coleta na ordem das entregas. Cada uma é uma etapa: Emitir na primeira, Coletei nas outras (#57, 25/12)."""
		return list(dict.fromkeys(e.coleta_cod_mun for e in self.entregas))

	def coleta(self, etapa):
		e = next(e for e in self.entregas if e.coleta_cod_mun == self.coletas()[etapa - 1])
		return {"cod_mun": e.coleta_cod_mun, "municipio": e.coleta_municipio, "uf": e.coleta_uf}

	def proxima_coleta(self):
		"""Depois da primeira emissão, a coleta que ainda não saiu; None se todas saíram e na correção, que não leva carga."""
		etapa = self.etapa or 0
		return self.coleta(etapa + 1) if self.entregas and not self.so_estadia and etapa and etapa < len(self.coletas()) else None

	def ufs_de_descarga(self):
		"""Um MDF-e por UF de descarga (Ajuste SINIEF 21/10, cl. 3ª, § 2º): [(grupo do MDF-e, grupos dos CT-e)].
		Com coletas em cidades diferentes, cada coleta com carga para a UF refaz o MDF-e dela com todos os CT-e
		até ali (cl. 3ª, § 1º, inclusão de novas mercadorias): o grupo vira `UF/etapa`, como `SP/2`."""
		grupos = self.grupos()
		if self.so_estadia:  # a correção não leva carga: o MDF-e é o da Nota corrigida
			return []
		if not self.entregas:
			return [(None, grupos)]
		uma = len(self.coletas()) == 1
		pares = []
		for uf in dict.fromkeys(g.destino["uf"] for g in grupos):
			da_uf = [g for g in grupos if g.destino["uf"] == uf]
			for etapa in sorted({g.etapa for g in da_uf}):
				pares.append((uf if uma else f"{uf}/{etapa}", [g for g in da_uf if g.etapa <= etapa]))
		return pares

	def autorizados(self, tipo=None, chave=None):
		"""Os documentos autorizados agora (não cancelados nem encerrados), do `tipo` e da `chave`, se dados."""
		return [
			d for d in self.documentos
			if d.situacao == AUTORIZADO and (not tipo or d.tipo == tipo) and (not chave or d.chave == chave)
		]  # fmt: skip

	def mdfes_ate(self, etapa):
		"""Os grupos dos MDF-e de pé depois da coleta `etapa`: o mais novo de cada UF de descarga."""
		de_pe = {}
		for grupo, gs in self.ufs_de_descarga():
			if max(g.etapa for g in gs) <= etapa:
				de_pe[gs[0].destino["uf"]] = grupo
		return list(de_pe.values())

	def ja_leva(self, grupo):
		"""Um MDF-e aberto daquela UF já leva os mesmos CT-e: tirar uma entrega muda o nome do grupo (`SP/1` vira `SP`), e não a
		carga. No Simplificado, o CT-e é o mesmo em todas as coletas, e isso não diz nada."""
		ctes = {d.grupo or None: d.chave for d in self.autorizados("CT-e")}
		carga = {ctes.get(g.grupo) for nome, gs in self.ufs_de_descarga() if nome == grupo for g in gs}
		uf = (grupo or "").partition("/")[0]
		return not self.simplificado and any(
			(d.grupo or "").partition("/")[0] == uf and set(CTE_NO_MDFE.findall(d.xml or "")) == carga for d in self.autorizados("MDF-e")
		)

	def descargas_sem_mdfe(self):
		"""As UF de descarga da carga com CT-e autorizado que não esteve em nenhum MDF-e do app, até a coleta de agora. Pelas
		chaves no XML do MDF-e: trocar a coleta de uma entrega muda o nome do grupo (`SP/1` vira `SP`). No Simplificado, um CT-e só está
		em todos, e vale a UF com a coleta."""
		if self.mdfe_da_transportadora() or not self.ufs_de_descarga():
			return []
		feitos = [  # o que a SEFAZ já tinha encerrado (132) não levou a carga: sai outro
			d for d in self.documentos
			if d.tipo == "MDF-e" and (d.situacao == AUTORIZADO or (d.situacao == "Encerrado" and d.cstat != "132"))
		]  # fmt: skip
		levados = {c for d in feitos for c in CTE_NO_MDFE.findall(d.xml or "")}
		ate = {}
		for d in feitos:
			uf, _barra, etapa = (d.grupo or "").partition("/")
			ate[uf] = max(ate.get(uf, 0), int(etapa or 1))
		chaves_dos_ctes = {d.grupo or None: d.chave for d in self.autorizados("CT-e")}
		faltam = []
		for cte, gs in self.ctes():
			for g in gs if cte in chaves_dos_ctes else ():
				levada = ate.get(g.destino["uf"], 0) >= g.etapa if self.simplificado else chaves_dos_ctes[cte] in levados
				if g.etapa <= (self.etapa or 1) and not levada:
					faltam.append(g.destino["uf"])
		return list(dict.fromkeys(faltam))

	def previstos(self):
		"""O aviso antes de emitir: quantos CT-e e MDF-e vão sair."""
		if not self.entregas or self.so_estadia or nfse.na_cidade(self) or self.na_nff():
			return None
		faltam = self.ctes_que_faltam() if self.situacao == "Rejeitada" else []
		if faltam:
			return _("Falta sair o CT-e da entrega {0}. O que já saiu não é reenviado.").format(" e ".join(faltam))
		ctes, mdfes, coletas = len(self.entregas), len(self.ufs_de_descarga()), len(self.coletas())
		if self.mdfe_da_transportadora():
			saem = _("Vai sair 1 CT-e Simplificado.") if self.simplificado else _("Vão sair {0} CT-e.").format(ctes)
			return saem + " " + _("O MDF-e é o da transportadora.") + (" " + _(
				"Coletas em {0} cidades: na primeira, toque em Emitir; em cada uma das outras, com a carga dela já no caminhão, toque em Coletei."
			).format(coletas) if coletas > 1 and not self.simplificado else "")  # fmt: skip
		saem = _("Vai sair 1 CT-e Simplificado e {1} MDF-e.") if self.simplificado else _("Vão sair {0} CT-e e {1} MDF-e.")
		return saem.format(ctes, mdfes) + (
			" " + _("O mesmo CIOT vai em todos os MDF-e.") if mdfes > 1 else ""
		) + (" " + _(
			"Coletas em {0} cidades: na primeira, toque em Emitir; em cada uma das outras, com a carga dela já no"
			" caminhão, toque em Coletei. O MDF-e aberto encerra e sai outro com todos os CT-e e o mesmo CIOT."
		).format(coletas) if coletas > 1 else "")  # fmt: skip

	def rota(self):
		"""As UFs da viagem, na ordem: a da coleta, as do percurso e a da última descarga."""
		percurso = [uf for uf in (self.percurso or "").replace(" ", "").upper().split(",") if uf]
		return [self.origem_uf, *percurso, self.destino_uf]

	def percurso_ate(self, grupo):
		"""O infPercurso do MDF-e do grupo (`UF` ou `UF/etapa`): as UFs da rota entre a coleta da etapa e a UF de
		descarga, sem as duas."""
		uf, _barra, etapa = (grupo or "").partition("/")
		rota = self.rota()
		inicio = self.coleta(int(etapa))["uf"] if etapa else None
		rota = rota[rota.index(inicio):] if inicio in rota else rota
		if not uf or uf == rota[-1]:
			return rota[1:-1]
		return [] if uf == rota[0] or uf not in rota[1:] else rota[1 : rota.index(uf, 1)]

	def _entregas(self, anterior):
		"""Com entregas, a Nota soma e resume: a origem é a primeira coleta e o destino, a última descarga."""
		if not self.entregas and anterior and anterior.entregas and anterior._entregas_que_sairam():
			self.set("entregas", [anterior.entregas[0].as_dict()])  # sobrou uma, e a tela não manda a tabela: o CT-e dela já saiu
		if not self.entregas:
			return
		for e in self.entregas:
			for campo in ("remetente", "destinatario"):
				e.set(campo, so_documento(e.get(campo)) or None)
			for campo in ("coleta_cod_mun", "descarga_cod_mun", "cep_coleta", "cep_descarga"):
				e.set(campo, so_digitos(e.get(campo)) or None)
			e.nfes = ",".join(chaves(e.nfes)) or None
			e.cte_transportadora = _so_chave(e.cte_transportadora) if self.subcontratacao else None
		primeira, ultima = self.entregas[0], self.entregas[-1]
		self.update({
			"origem_cod_mun": primeira.coleta_cod_mun, "origem_municipio": primeira.coleta_municipio,
			"origem_uf": primeira.coleta_uf, "cep_carga": primeira.cep_coleta,
			"destino_cod_mun": ultima.descarga_cod_mun, "destino_municipio": ultima.descarga_municipio,
			"destino_uf": ultima.descarga_uf, "cep_descarga": ultima.cep_descarga,
			"peso": sum(e.peso or 0 for e in self.entregas),
			"valor_carga": sum(e.valor_carga or 0 for e in self.entregas),
			# shortcut: o término previsto do CIOT sai pela entrega mais longe; a pessoa corrige a data se precisar.
			"distancia_km": max(e.distancia_km or 0 for e in self.entregas) or None,
			"cte_transportadora": primeira.cte_transportadora,  # na subcontratação, cada entrega tem o seu
		})  # fmt: skip
		todas = [c for e in self.entregas for c in chaves(e.nfes)]
		if todas != [n.chave for n in self.nfes]:
			self.set("nfes", [{"chave": c} for c in todas])
		if self.etapa:  # tirar ou trocar a coleta que não saiu: a etapa dela deixa de existir
			self.etapa = min(self.etapa, len(self.coletas()))
		self._dividir_frete(anterior)
		self._sem_mudar_as_que_sairam(anterior)

	def _dividir_frete(self, anterior):
		"""O frete combinado entre os CT-e por peso vezes distância ou, sem a distância de todas, só por peso. Quem preenche ajusta deixando o motivo; a soma
		fecha com o total e os centavos vão no último CT-e calculado. Nenhuma norma lida fixa o critério: ele fica
		gravado, e o contador confirma antes do piloto (pesquisa/varias-coletas.md)."""
		if self.situacao not in EDITAVEL:
			return
		antes = {e.idx: e.valor_frete for e in (anterior.entregas if anterior else [])}
		ajustadas = [e for e in self.entregas if (e.ajuste_motivo or "").strip()]
		saiu = self._entregas_que_sairam()
		if anterior and len(self.entregas) < len(anterior.entregas) and all(str(e.idx) in saiu for e in self.entregas):
			self.valor_frete = sum(e.valor_frete or 0 for e in self.entregas)  # a entrega tirada leva o frete dela
		total = Decimal(str(self.valor_frete or 0))
		fixas = [e for e in self.entregas if e in ajustadas or str(e.idx) in saiu]  # a que saiu num CT-e (#57 c)
		livres = [e for e in self.entregas if e not in fixas]
		resto = total - sum(Decimal(str(e.valor_frete or 0)) for e in fixas)
		com_km = all(e.distancia_km for e in livres)
		pesos = [Decimal(str(e.peso or 0)) * (e.distancia_km if com_km else 1) for e in livres]
		calculado = [
			(resto * p / sum(pesos)).quantize(Decimal("0.01"), ROUND_HALF_UP) if sum(pesos) else Decimal(0) for p in pesos
		]
		if livres:
			calculado[-1] = resto - sum(calculado[:-1])
		for e, valor in zip(livres, calculado):
			if e.valor_frete and Decimal(str(e.valor_frete)) != valor and e.valor_frete != antes.get(e.idx):
				frappe.throw(_("Para mudar o valor do frete da entrega {0}, escreva o motivo do ajuste.").format(e.idx))
			e.valor_frete = float(valor)
		soma = sum(Decimal(str(e.valor_frete or 0)) for e in self.entregas)
		if resto < 0 or soma != total:
			frappe.throw(_("A soma do frete das entregas ({0}) tem de fechar com o valor combinado ({1}).").format(formatos.reais(soma), formatos.reais(total)))
		self.criterio_frete = "; ".join([
			_("Peso (kg) vezes distância (km) de cada entrega; os centavos vão no último CT-e calculado") if com_km
			else _("Peso (kg) de cada entrega; os centavos vão no último CT-e calculado"),
			*(_("entrega {0} ajustada: {1}").format(e.idx, e.ajuste_motivo.strip()) for e in ajustadas),
		])  # fmt: skip

	def _sem_mudar_as_que_sairam(self, anterior):
		"""A entrega cujo CT-e já saiu para o autorizador não muda mais; a rejeitada, sim (reenviar não duplica).
		Fora de edição, nenhuma muda: a Nota resume as entregas nos campos que já estão travados."""
		if not anterior:
			return
		campos = [c.fieldname for c in frappe.get_meta("Entrega da Nota").fields if c.fieldtype not in no_value_fields]
		linha = {str(e.idx): tuple(e.get(c) or None for c in campos) for e in anterior.entregas}
		agora = {str(e.idx): tuple(e.get(c) or None for c in campos) for e in self.entregas}
		mudou = sorted(g for g in linha.keys() | agora.keys() if linha.get(g) != agora.get(g))
		if mudou and anterior.situacao not in EDITAVEL:
			frappe.throw(_("Esta Nota já foi para o autorizador e não muda mais."))
		saiu = self._entregas_que_sairam() | anterior._entregas_que_sairam()  # a tirada só está no anterior
		for grupo in mudou:
			if grupo in saiu:
				frappe.throw(_("A entrega {0} já tem CT-e enviado ao autorizador e não muda mais.").format(grupo))

	def _pendencias_das_entregas(self):
		faltam = []
		grupos = self.grupos()
		for g in grupos:
			campos = [f"coleta_{c}" for c in _falta_na_cidade(g.origem)] + [f"descarga_{c}" for c in _falta_na_cidade(g.destino)]
			campos += [c for c, cep in (("cep_coleta", g.cep_carga), ("cep_descarga", g.cep_descarga)) if len(cep or "") != 8]
			campos += [c for c in ("peso", "valor_carga") if not g[c]]
			if not (g.nfes or (self.declaracao or "").strip()):
				faltam.append(Falta(_("na entrega {0}, a NF-e ou a descrição do que vai na carga").format(g.grupo), f"entregas.{g.grupo}.nfes"))
			if campos:
				faltam.append(_falta_na_entrega(g.grupo, campos))
			for campo, papel, p in (("remetente", "Remetente", g.remetente), ("destinatario", "Destinatário", g.destinatario)):
				if campos := _falta_no_participante(p):
					faltam.append(Falta(_("na entrega {0}, {1}").format(g.grupo, _da_parte(campos, papel)), f"entregas.{g.grupo}.{campo}"))
			if not (g.valor_frete or 0) > 0:
				faltam.append(Falta(_("na entrega {0}, o valor do frete maior que zero").format(g.grupo), f"entregas.{g.grupo}.valor_frete"))
		pares = [(e.remetente, e.destinatario) for e in self.entregas]
		if len(set(pares)) < len(pares):
			faltam.append(Falta(
				_("uma entrega só para cada remetente e destinatário: junte as NF-e do mesmo par na mesma linha"), "entregas"
			))  # fmt: skip
		if len({g.origem["uf"] for g in grupos}) > 1 and adaptadores.ambiente() == "Produção" and not MDFE_COM_CTE_DE_OUTRA_UF:
			faltam.append(Falta(_(
				"as coletas num estado só: o MDF-e refeito na coleta em outro estado leva CT-e iniciado fora da UF de"
				" carregamento dele, e o app só oferece isso depois do teste na homologação. Faça uma Nota para cada"
				" estado de coleta"
			), "entregas"))  # fmt: skip
		na_cidade = {g.origem["cod_mun"] == g.destino["cod_mun"] for g in grupos}
		if na_cidade == {True, False}:  # [RECOMENDADO] do #57: uma pede NFS-e e a outra, CT-e
			faltam.append(Falta(_(
				"a entrega dentro da cidade da coleta numa Nota e as de fora em outra: dentro da cidade sai NFS-e, fora sai CT-e"
			), "entregas"))  # fmt: skip
		elif na_cidade == {True}:
			faltam.append(Falta(_("uma Nota para cada entrega dentro da cidade: a NFS-e sai uma por Nota"), "entregas"))
		return faltam

	def _pendencias_do_percurso(self):
		rota = self.rota()
		if not all(rota):
			return []  # sem origem ou destino: a pendência deles já aparece
		faltam = []
		par = dfe.sem_divisa(rota)
		if par:
			faltam.append(Falta(_(
				"o percurso de {0} a {1}, na ordem dos estados por onde o caminhão passa: {2} não faz divisa com {3}"
			).format(rota[0], rota[-1], *par), "percurso"))  # fmt: skip
		for uf in dict.fromkeys((grupo or "").partition("/")[0] for grupo, _grupos in self.ufs_de_descarga()):
			if uf and uf != rota[0] and uf not in rota[1:]:
				faltam.append(Falta(_("o percurso passando por {0}, onde há descarga").format(uf), "percurso"))
		for uf in dict.fromkeys(g.origem["uf"] for g in self.grupos()):
			if uf not in rota:
				faltam.append(Falta(_("o percurso passando por {0}, onde há coleta").format(uf), "percurso"))
		return faltam

	def pendencias(self):
		"""O que falta para emitir, em textos para a pessoa (Falta, se o campo é da Nota). Vazio: pode emitir."""
		faltam = []
		if not self.emitente and self.tac_documento and not self.caminhoneiro:
			faltam.append(_("o TAC abrir o link com o CPF ou o CNPJ dele"))
		elif not self.emitente:
			return [Falta(_("Envie o seu certificado A1 em Certificado."), "cadastro")]
		elif self.na_nff():
			return self._pendencias_da_nff()
		elif not (via := caminho.do(self.emitente)).cadastro_completo():
			faltam.append(Falta(_(via.falta_no_cadastro), "cadastro"))
		if self.so_estadia:  # o resto já passou no CT-e corrigido
			return faltam + self._pendencias_da_correcao()
		doctype, quem = self.dono()
		if doctype == "Empresa":
			if not frappe.db.get_value("Empresa", quem, "rntrc"):
				faltam.append(_("o RNTRC da Empresa, na tela Empresa"))
		elif self.caminhoneiro and not frappe.db.get_value("Caminhoneiro", self.caminhoneiro, "rntrc"):
			faltam.append(Falta(_("o seu RNTRC"), "cadastro"))
		for ponta, nome in (("origem", _("a origem")), ("destino", _("o destino"))):
			if campos := _falta_na_cidade(self, f"{ponta}_"):
				faltam.append(Falta(_("{0} (cidade e UF)").format(nome), *campos))
		for papel in ("Remetente", "Destinatário", *(["Tomador"] if self.toma == "4" else [])):
			if campos := _falta_no_participante(self.participante(papel)):
				parte = papel.lower().replace("á", "a")  # remetente, destinatario ou tomador, como na leitura da DANFE
				faltam.append(Falta(_da_parte(campos, papel, self.subcontratacao), *(f"{parte}.{c}" for c in campos)))
		if self.toma in ("1", "2"):  # só o Desk oferece; quem coleta ou recebe no caminho paga como "outro" (MOC do CT-e, 461 e 462)
			faltam.append(Falta(_("quem paga o frete: o remetente, o destinatário ou outro"), "toma"))
		if self.subcontratacao:
			faltam += self._pendencias_da_subcontratacao()
		sem_carga = not self.entregas and not (self.nfes or self.declaracao)  # com entregas, cada uma responde pela carga dela
		if sem_carga or any(len(n.chave) != 44 for n in self.nfes):
			faltam.append(Falta(_("a chave de 44 números de cada NF-e da carga, ou a descrição da carga sem NF-e"), "nfes"))
		chaves_ = [n.chave for n in self.nfes]
		if erradas := [c for c in chaves_ if len(c) == 44 and not dfe.chave_valida(c, "55")]:
			faltam.append(Falta(_("a chave certa da NF-e {0} (um dos números está errado)").format(", ".join(erradas)), "nfes"))
		# A idade conta na autorização do CT-e (G040a): a NF-e do que já saiu não prende a averbação nem a próxima coleta.
		elif velhas := [c for c in self._nfes_por_sair() if len(c) == 44 and self._velha(c)]:
			faltam.append(Falta(_("NF-e de até 6 meses: a SEFAZ não aceita mais a {0}").format(", ".join(velhas)), "nfes"))
		if len(chaves_) > 2000:
			faltam.append(Falta(_("até 2.000 NF-e na mesma Nota"), "nfes"))
		if repetidas := sorted({c for c in chaves_ if chaves_.count(c) > 1}):
			faltam.append(Falta(_("cada NF-e uma vez só (a {0} está repetida)").format(", ".join(repetidas)), "nfes"))
		for campo, nome in (
			("valor_frete", _("o valor do frete")), ("valor_carga", _("o valor da carga")),
			("peso", _("o peso da carga")), ("produto", _("o produto")),
		):  # fmt: skip
			if not self.get(campo):
				faltam.append(Falta(nome, campo))
		if (self.valor_frete or 0) > FRETE_MAXIMO:
			faltam.append(Falta(_("o valor do frete de até R$ 9.999.999,99, o máximo que a SEFAZ aceita"), "valor_frete"))
		if self.entregas:
			faltam += self._pendencias_das_entregas()
		faltam += simplificado.pendencias(self)
		if nfse.na_cidade(self):  # dentro da cidade sai só a NFS-e: nada do MDF-e, e o CIOT pode vir depois (#66)
			emitente = self.emitente and frappe.db.get_value("Emitente", self.emitente, ["cnpj", "cpf"])  # a preparada ainda não tem
			if emitente and self.pagador()[1] and self.pagador()[1] in emitente:
				faltam.append(Falta(_("outra pessoa como quem paga o frete: a NFS-e não aceita o próprio emitente"), "toma"))  # Anexo I, E0202
			return faltam + self._documentos_errados(com_mdfe=False)
		com_mdfe = not self.mdfe_da_transportadora()
		faltam += self._documentos_errados(com_mdfe) + self._textos_compridos(com_mdfe)
		if self.mdfe_da_transportadora():  # o resto vai só no MDF-e, que é o da transportadora
			faltam += ciot.pendencias(self) if ciot.gera(self) else []
			return faltam + self._pendencias_do_veiculo()
		# O MDF-e: o que o app pede antes de enviar (spec #51). O CIOT da frota própria o app gera (#89).
		if ciot.gera(self):
			faltam += ciot.pendencias(self)
		else:
			campos = [] if len(self.ciot or "") == 12 else ["ciot"]
			campos += [] if len(self.ciot_documento or self.pagamento_documento or "") in (11, 14) else ["ciot_documento"]
			if campos:
				faltam.append(Falta(_("o CIOT (12 números) e o CPF ou CNPJ de quem o gerou"), *campos))
		um_so = any(len(gs) == 1 or self.simplificado for _uf, gs in self.ufs_de_descarga())  # F55a (301): só o MDF-e de um documento
		if um_so and len(self.ncm or "") != 8 and not (ciot.gera(self) and len(self.ncm or "") < 4):  # o CIOT já pediu
			faltam.append(Falta(_("o NCM da carga, com 8 números (está na DANFE, na linha do produto)"), "ncm"))
		faltam += self._pendencias_do_mdfe_aberto()
		campos = [] if self.pagamento_nome else ["pagamento_nome"]
		campos += [] if len(self.pagamento_documento or "") in (11, 14) else ["pagamento_documento"]
		# codBanco do MDF-e. Banco que saiu da lista do Banco Central continua no registro e não trava a Nota antiga.
		banco_vale = re.fullmatch(r"\d{3,5}", banco := (self.pagamento_banco or "").strip()) and frappe.db.exists("Banco", banco)
		if not (self.pagamento_pix or (banco_vale and self.pagamento_agencia)):
			sem_conta = not (self.pagamento_banco or self.pagamento_agencia)
			campos.append("pagamento_pix" if sem_conta else "pagamento_agencia" if banco_vale else "pagamento_banco")
		if campos:
			faltam.append(Falta(_("a forma de pagamento do frete (quem paga, CPF ou CNPJ e PIX ou banco, de 3 a 5 números, e agência)"), *campos))
		faltam += self._pendencias_do_prazo()
		# Regras F91 a F93 do MDF-e. A averbação pode faltar: sai só o CT-e e o MDF-e espera o número (#85).
		campos = [c for c in ("seguradora", "apolice") if not self.get(c)]
		campos += [] if len(self.seguradora_cnpj or "") == 14 else ["seguradora_cnpj"]
		compridos = [c for c, limite in (("seguradora", 30), ("apolice", 20)) if len(self.get(c) or "") > limite]
		compridos += ["averbacao"] if any(len(a) > 40 for a in self.averbacoes()) else []
		if campos:
			faltam.append(Falta(_("o seguro da carga (seguradora, CNPJ da seguradora e número da apólice)"), *campos))
		elif compridos:
			faltam.append(Falta(_("o seguro da carga com até 30 letras na seguradora, 20 na apólice e 40 na averbação"), *compridos))
		if self.situacao == SO_CTE and not self.averbacoes():
			faltam.append(Falta(_("o número da averbação, que a seguradora deu para este CT-e"), "averbacao"))
		if self.seguro_responsavel == "2" and len(self.seguro_documento or "") not in (11, 14):
			faltam.append(Falta(_("o CPF ou CNPJ do contratante responsável pelo seguro"), "seguro_documento"))
		faltam += self._pendencias_do_vale_pedagio()
		if campos := [c for c in ("cep_carga", "cep_descarga") if len(self.get(c) or "") != 8]:
			faltam.append(Falta(_("o CEP do local de carga e o de descarga"), *campos))
		if self.entregas and ciot.gera(self) and self.toma in ("0", "3"):
			quem = "remetente" if self.toma == "0" else "destinatario"
			if len({e.get(quem) for e in self.entregas}) > 1:  # Portaria SUROC 6/2026, art. 7º, § 2º
				faltam.append(Falta(_(
					"o CIOT digitado: com um tomador em cada CT-e a contratação é fracionada, e o app só declara a de lotação"
				), "ciot"))  # fmt: skip
		return faltam + self._pendencias_do_percurso() + self._pendencias_do_veiculo()

	def na_nff(self):
		"""Quem só tem CPF, com a CNTA fechada, faz o frete entre cidades na Nota Fiscal Fácil: aqui só monta a Nota."""
		return bool(self.emitente) and not nfse.na_cidade(self) and caminho.do(self.emitente).so_cpf

	def _pendencias_da_correcao(self):
		"""O resto já passou no CT-e corrigido; entre preparar e emitir, ele pode ter sido cancelado, o prazo pode ter acabado e o
		emitente pode ter mudado de CNPJ ou de inscrição (MOC do CT-e, G160 e G173; no Simplificado, G058, G059 e G065)."""
		original = self.cte_substituido or self.cte_complementado
		valendo = {"tipo": "CT-e", "chave": original, "situacao": AUTORIZADO}
		cte = original and frappe.db.get_value("Documento da Nota", valendo, ["autorizado_em", "xml"], as_dict=True)
		if not cte:
			return [_("o CT-e corrigido valendo: a correção só sai com ele autorizado")]
		if self.cte_substituido and cte.autorizado_em and cte.autorizado_em + PRAZO_DO_SUBSTITUTO < now_datetime():
			return [_("o CT-e substituto no prazo: ele sai até 60 dias depois da autorização do CT-e errado, e esse prazo acabou")]
		emit = re.search(r"<emit>\s*<C(?:NPJ|PF)>(\w+)</C(?:NPJ|PF)>(?:\s*<IE>(\w+)</IE>)?", cte.xml or "")
		agora = frappe.db.get_value("Emitente", self.emitente, ["cnpj", "cpf", "inscricao_estadual"], as_dict=True)
		if emit and emit[1] != (agora.cnpj or agora.cpf):
			return [_("o mesmo emitente do CT-e corrigido, que saiu por {0}").format(formatos.documento(emit[1]))]
		sem_ie = "inscricao_estadual" in caminho.do(self.emitente).fora_do_cadastro  # o CT-e deste caminho sai sem ela
		if emit and not sem_ie and (emit[2] or "") != (agora.inscricao_estadual or ""):
			return [_("a mesma inscrição estadual do CT-e corrigido, que saiu com {0}, em Eu, Dados do emitente").format(emit[2] or _("nenhuma"))]
		return []

	def _pendencias_da_nff(self):
		"""Só o que o aplicativo do governo pergunta (Manual da NFF, Módulo Caminhoneiro, v1.0, p. 19 a 23)."""
		faltam = []
		if self.caminhoneiro and not frappe.db.get_value("Caminhoneiro", self.caminhoneiro, "rntrc"):
			faltam.append(Falta(_("o seu RNTRC"), "cadastro"))
		if not self.nfes or any(len(n.chave) != 44 for n in self.nfes):
			faltam.append(Falta(_("a chave de 44 números de cada NF-e da carga"), "nfes"))
		for ponta, nome in (("origem", _("a origem")), ("destino", _("o destino"))):
			if campos := _falta_na_cidade(self, f"{ponta}_"):
				faltam.append(Falta(_("{0} (cidade e UF)").format(nome), *campos))
		for campo, nome in (("peso", _("o peso da carga")), ("valor_frete", _("o valor do frete"))):
			if not self.get(campo):
				faltam.append(Falta(nome, campo))
		for g in self.grupos() if self.entregas else ():  # lá, cada entrega é uma emissão
			campos = [f"coleta_{c}" for c in _falta_na_cidade(g.origem)] + [f"descarga_{c}" for c in _falta_na_cidade(g.destino)]
			campos += [c for c in ("nfes", "peso", "valor_frete") if not g[c]]
			if campos:
				faltam.append(_falta_na_entrega(g.grupo, campos))
		if not all(self.pagador()):
			quem = {"3": "destinatario", "4": "tomador"}.get(self.toma, "remetente")
			falta_nele = [c for c, v in zip(("nome", "documento"), self.pagador()) if not v]
			faltam.append(Falta(_("quem contratou o frete (nome e CPF ou CNPJ)"), *(f"{quem}.{c}" for c in falta_nele)))
		if not self.veiculo:
			faltam.append(Falta(_("o caminhão, em Eu"), "veiculo"))
		return faltam + self._documentos_errados(com_mdfe=False)

	def ncm_a_conferir(self):
		"""O NCM que saiu da tabela oficial, ou nunca esteve nela. Só avisa: o MDF-e recusa a falta do NCM (F55a, rejeição 301), e as
		regras de validação não têm nenhuma para NCM vencido (docs/regras-de-recusa.csv)."""
		if len(self.ncm or "") != 8 or frappe.db.get_value("NCM", self.ncm, "ativo"):
			return []
		return [_("O NCM {0} não está na tabela oficial de hoje. Confira na DANFE ou procure pelo nome da carga.").format(self.ncm)]

	def inscricoes_a_conferir(self):
		"""A inscrição estadual que não fecha com o roteiro do estado: a SEFAZ recusa (MOC do CT-e, G106, G118, G126, G136, G144 e
		G152). É aviso e não trava, porque há inscrição antiga com regra própria."""
		if self.na_nff() or nfse.na_cidade(self):
			return []
		partes = [(p.papel.lower(), p.uf, p.ie) for p in self.participantes]
		emitente = frappe.db.get_value("Emitente", self.emitente or "", ["uf", "inscricao_estadual"])
		if emitente:
			partes.insert(0, ("emitente", *emitente))
		return [
			{
				"texto": _("Confira a inscrição estadual do {0} ({1}): {2} não fecha com a regra do estado. Com o número errado, a SEFAZ recusa o CT-e.").format(
					quem, uf, ie
				),
				"de": quem,  # a tela leva a quem corrige: o emitente no cadastro, os outros no formulário
			}
			for quem, uf, ie in dict.fromkeys(partes)
			if inscricao.confere(uf, ie) is False
		]

	def _documentos_errados(self, com_mdfe):
		"""CPF ou CNPJ com o tamanho certo e o dígito errado, com o campo dele. A SEFAZ recusa cada um (MOC do CT-e, G114 a G149;
		do MDF-e, F56, F96, F98 e F100 a F104). O vale-pedágio e o dono do veículo já são conferidos na pendência deles."""
		faltam = []
		for p in self.participantes:
			parte = p.papel.lower().replace("á", "a")
			linhas = [f"entregas.{e.idx}.{parte}" for e in self.entregas if e.get(parte) == p.documento]
			faltam += self._documento_errado(p.documento, _("do {0}").format(p.papel.lower()), *(linhas or [f"{parte}.documento"]))
			if p.ie and p.ie != "ISENTO" and not p.ie.isdigit() and not nfse.na_cidade(self):  # a NFS-e não leva a inscrição
				faltam.append(Falta(
					_("a inscrição estadual do {0} só com números, ou em branco se ele não tem (está {1})").format(p.papel.lower(), p.ie),
					*(linhas or [f"{parte}.ie"]),
				))  # fmt: skip
		if com_mdfe:
			faltam += self._documento_errado(self.ciot_documento, _("de quem gerou o CIOT"), "ciot_documento")
			faltam += self._documento_errado(self.pagamento_documento, _("de quem paga o frete"), "pagamento_documento")
			faltam += self._documento_errado(self.seguradora_cnpj, _("da seguradora"), "seguradora_cnpj")
			if self.seguro_responsavel == "2":
				faltam += self._documento_errado(self.seguro_documento, _("do responsável pelo seguro"), "seguro_documento")
			faltam += self._documento_errado(self.condutor_cpf, _("do condutor"), "condutor_cpf")
		return faltam

	def _documento_errado(self, documento, de_quem, *campos):
		if len(documento or "") not in (11, 14) or documento_valido(documento):  # em branco ou curto já é outra pendência
			return []
		nome = "CNPJ" if len(documento) == 14 else "CPF"
		return [Falta(_("o {0} certo {1} (em {2}, um dos números não bate)").format(nome, de_quem, formatos.documento(documento)), *campos)]

	def _textos_compridos(self, com_mdfe):
		"""O texto que não cabe no CT-e ou, se ele sai daqui, no MDF-e, com o campo onde encurtar."""
		nomes = {
			"produto": _("o produto"), "pagamento_nome": _("o nome de quem paga o frete"),
			"pagamento_pix": _("a chave PIX"), "pagamento_agencia": _("a agência"),
			"nome": _("o nome"), "numero": _("o número"), "complemento": _("o complemento"),
			"bairro": _("o bairro"),
			"logradouro": _("a rua"), "razao_social": _("o nome"),
		}  # fmt: skip
		faltam = [
			Falta(_("{0} com até {1} letras").format(nomes[campo], limite), campo)
			for campo, limite in LETRAS.items()
			if (com_mdfe or campo == "produto") and _comprido(self.get(campo), limite)
			and not (campo == "pagamento_agencia" and self.pagamento_pix)  # com PIX, a agência não vai no XML
		]  # fmt: skip
		for p in self.participantes:
			parte = p.papel.lower()
			for campo, limite in LETRAS_DA_PARTE.items():
				if _comprido(p.get(campo), limite):
					texto = _("{0} do {1} com até {2} letras").format(nomes[campo], parte, limite)
					faltam.append(Falta(texto, f"{parte.replace('á', 'a')}.{campo}"))
		do_emitente = frappe.db.get_value("Emitente", self.emitente or "", ["razao_social", *RUA_DO_EMITENTE], as_dict=True) or {}
		for campo, texto in do_emitente.items():
			if _comprido(texto, 60):
				faltam.append(Falta(_("{0} do emitente com até 60 letras, em Eu, Dados do emitente").format(nomes[campo]), "cadastro"))
		if not com_mdfe:
			return faltam
		if _comprido(self.condutor_nome, 60):
			faltam.append(Falta(_("o nome do condutor com até 60 letras, no cadastro"), "cadastro"))
		tracao = [frappe.get_doc("Veiculo", self.veiculo)] if self.veiculo else []
		for veiculo in tracao + self.reboques_da_viagem():
			if not veiculo.proprietario_sou_eu and _comprido(veiculo.proprietario_nome, 60):
				faltam.append(Falta(_("o nome do dono do veículo {0} com até 60 letras, no cadastro").format(formatos.placa(veiculo.placa)), "cadastro"))
		return faltam

	def viagens_abertas(self):
		"""O MDF-e aberto de outra viagem que faria a SEFAZ recusar este, com o CT-e já autorizado (MOC do MDF-e, F85 a F88)."""
		# shortcut: só o mesmo CNPJ e o que saiu por este app; o de filial ou de outro sistema, quem responde é a SEFAZ.
		mdfe, nota, veiculo = frappe.qb.DocType("Documento da Nota"), frappe.qb.DocType("Nota"), frappe.qb.DocType("Veiculo")
		abertos = (
			frappe.qb.from_(mdfe).join(nota).on(nota.name == mdfe.parent).left_join(veiculo).on(veiculo.name == nota.veiculo)
			.select(
				nota.name.as_("nota"), nota.origem_municipio, nota.destino_municipio, nota.origem_uf, nota.destino_uf, nota.percurso, veiculo.placa,
				mdfe.grupo, mdfe.autorizado_em, mdfe.xml,
			)
			.where((mdfe.tipo == "MDF-e") & (mdfe.situacao == AUTORIZADO) & (nota.emitente == self.emitente) & (nota.name != (self.name or "")))
			.orderby(mdfe.autorizado_em)
		).run(as_dict=True)  # fmt: skip
		placa = self.veiculo and frappe.db.get_value("Veiculo", self.veiculo, "placa")
		descargas = {e.descarga_uf or self.destino_uf for e in self.entregas} or {self.destino_uf}
		seguram = []
		for aberto in abertos:
			uf = (aberto.grupo or "").partition("/")[0] or aberto.destino_uf
			dias = (now_datetime() - aberto.autorizado_em).days if aberto.autorizado_em else 0
			no_caminho = len([p for p in (aberto.percurso or "").split(",") if p.strip()])
			volta = aberto.origem_uf in descargas and uf == self.origem_uf
			no_xml = re.search("<veicTracao>.*?<placa>([^<]+)", aberto.xml or "", re.S)  # a do cadastro pode ter mudado depois
			if dias >= 30 or (placa and (no_xml[1] if no_xml else aberto.placa) == placa and (uf in descargas or volta or (dias >= 5 and no_caminho <= 2))):
				seguram.append(aberto)
		return seguram

	def _pendencias_do_mdfe_aberto(self):
		de_outro = self.tac_documento and not self.eh_o_tac()  # a Empresa não fica sabendo dos fretes que o TAC faz para outros
		faltam = []
		for aberto in self.viagens_abertas():
			faltam.append(_("o TAC encerrar a viagem anterior dele: com o MDF-e aberto, a SEFAZ não aceita outro") if de_outro else
				_("encerrar a viagem de {0} para {1} (toque em Descarreguei, na Nota dela): com o MDF-e aberto, a SEFAZ não aceita outro")
				.format(aberto.origem_municipio, aberto.destino_municipio)
			)  # fmt: skip
		return list(dict.fromkeys(faltam))

	def _pendencias_do_prazo(self):
		"""Frete a prazo (#55): MOC do MDF-e 3.00b, regras F59 a F62, e Lei 13.703/2018, art. 7º, § 12 (Lei 15.485/2026)."""
		if not self.pagamento_a_prazo:
			return []  # à vista o MDF-e não leva adiantamento nem parcelas (F53 e F63)
		faltam = []
		vencimentos = [getdate(p.vencimento) for p in self.parcelas if p.vencimento]
		if not self.parcelas or len(vencimentos) < len(self.parcelas) or any((p.valor or 0) <= 0 for p in self.parcelas):
			faltam.append(Falta(_("as parcelas do frete a prazo, cada uma com vencimento e valor"), "parcelas"))
		if vencimentos != sorted(set(vencimentos)) or (vencimentos and vencimentos[0] < getdate()):
			faltam.append(Falta(_("cada parcela com vencimento depois da anterior, a primeira de hoje em diante"), "parcelas"))
		limite = dias_uteis(getdate(), PRAZO_MAXIMO)
		if vencimentos and max(vencimentos) > limite:
			faltam.append(Falta(_(
				"o último vencimento até {0}: o frete se paga em até 30 dias úteis (Lei 13.703/2018, art. 7º, § 12)"
			).format(formatos.data(limite)), "parcelas"))  # fmt: skip
		soma = (self.pagamento_adiantamento or 0) + sum(p.valor or 0 for p in self.parcelas)
		if abs(soma - (self.valor_frete or 0)) > 0.01:  # a tolerância da F62
			faltam.append(Falta(_("o adiantamento e as parcelas a fechar com o valor do frete ({0}; hoje somam {1})").format(
				formatos.reais(self.valor_frete), formatos.reais(soma)
			), "pagamento_adiantamento", "parcelas"))
		return faltam

	def _pendencias_do_veiculo(self):
		faltam, da_empresa = [], self.dono()[0] == "Empresa"
		if not self.veiculo:
			faltam.append(Falta(_("o veículo de tração da frota") if da_empresa else _("o veículo de tração, no seu cadastro"), "veiculo"))
		if da_empresa and not self.motorista:
			faltam.append(Falta(_("o motorista"), "motorista"))
		reboques = self.reboques_da_viagem()
		if self.veiculo and not reboques and frappe.db.get_value("Veiculo", self.veiculo, "tp_rod") == CAVALO:
			faltam.append(Falta(_("o reboque: cavalo mecânico sem reboque não sai no MDF-e (rejeição 523 da SEFAZ)"), "reboques"))
		for reboque in reboques:  # reboque cadastrado antes do campo
			if not reboque.cap_kg:
				faltam.append(Falta(_("a capacidade em kg do reboque {0}, no cadastro").format(formatos.placa(reboque.placa)), "cadastro"))
		return faltam

	def _pendencias_da_subcontratacao(self):
		"""O CT-e da transportadora (docAnt) e a resposta sobre o MDF-e dela (spec #51, Subcontratação)."""
		faltam = []
		if self.trecho:
			pontas = [p for p in PONTAS if self.participante(p)]
			if not pontas:
				faltam.append(Falta(_("de quem você pega a carga ou para quem entrega, já que faz só um trecho"), "trecho"))
			for papel in pontas:
				if campos := _falta_no_participante(self.participante(papel)):
					faltam.append(Falta(_da_parte(campos, papel), *(f"{papel.lower()}.{c}" for c in campos)))
		tomador = self.participante("Tomador")
		sairam = self._entregas_que_sairam()
		for g in self.grupos():
			chave = g.cte_transportadora or ""
			na_entrega = _("na entrega {0},").format(g.grupo) + " " if g.grupo else ""
			if not dfe.chave_valida(chave, "57"):
				faltam.append(Falta(na_entrega + _(
					"o CT-e da transportadora (XML, PDF ou código de barras): o seu CT-e sai ligado ao dela, então só "
					"pode ser emitido depois que o dela existir"
				), f"entregas.{g.grupo}.cte_transportadora" if g.grupo else "cte_transportadora"))  # fmt: skip
			elif tomador and tomador.documento and chave[6:20] != tomador.documento.zfill(14):  # CPF vem com zeros
				faltam.append(Falta(na_entrega + _("a transportadora que paga o frete: o CT-e dela é do CNPJ {0}, e quem paga está com {1}").format(
					formatos.documento(chave[6:20]), formatos.documento(tomador.documento)
				), "tomador.documento"))
			elif g.grupo not in sairam and self._velha(chave):
				faltam.append(Falta(
					na_entrega + _("um CT-e da transportadora de até 6 meses: a SEFAZ não aceita mais este"),
					f"entregas.{g.grupo}.cte_transportadora" if g.grupo else "cte_transportadora",
				))  # fmt: skip
		if not self.mdfe_transportadora:
			faltam.append(Falta(_("se a transportadora já fez o MDF-e desta viagem"), "mdfe_transportadora"))
		elif self.mdfe_transportadora == NAO_SEI:
			faltam.append(Falta(_(
				"pergunte à transportadora se ela já fez o MDF-e desta viagem: se fez, o MDF-e é o dela e você não "
				"emite outro; se não fez e é você quem gerencia a viagem, saem os dois"
			), "mdfe_transportadora"))  # fmt: skip
		return faltam

	def _pendencias_do_vale_pedagio(self):
		"""Opcional; se algum campo veio, o MDF-e pede o resto (regras F95, F96 e F98 do MOC do MDF-e)."""
		if not any(self.get(c) for c in VALE_PEDAGIO):
			return []
		faltam = []
		if not cnpj_valido(self.vale_pedagio_fornecedor or ""):
			faltam.append(Falta(_("o CNPJ da fornecedora do vale-pedágio (confira os números)"), "vale_pedagio_fornecedor"))
		if not documento_valido(self.vale_pedagio_pagador):
			faltam.append(Falta(_("o CPF ou CNPJ de quem pagou o vale-pedágio (confira os números)"), "vale_pedagio_pagador"))
		if not (self.vale_pedagio_valor or 0) > 0:
			faltam.append(Falta(_("o valor do vale-pedágio"), "vale_pedagio_valor"))
		if len(self.vale_pedagio_comprovante or "") > 20:
			faltam.append(Falta(_("o número do comprovante do vale-pedágio, com até 20 números"), "vale_pedagio_comprovante"))
		if not self.vale_pedagio_categoria:
			faltam.append(Falta(_("a categoria do veículo (número de eixos) para o vale-pedágio"), "vale_pedagio_categoria"))
		return faltam
