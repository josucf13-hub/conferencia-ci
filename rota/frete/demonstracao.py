"""Dados de demonstração do Frete (#93, #127), por cima do seed do Emissor: o Frete ligado, a tabela oficial do piso, e
cada login com as telas cheias (docs/como-testar.md, seção do Frete). Só no ambiente Simulado e em site de teste;
`dev/wt semear` chama este em vez do do Emissor.

Tudo é montado pelos métodos do app, como a pessoa logada faria, e os jobs que o app põe na fila rodam aqui mesmo depois
de cada passo, como o worker rodaria. Só o tempo é feito à mão: quando uma hora precisa ser antiga, recua a hora gravada,
como os testes fazem. Nada sai pela rede: e-mail, SMS, WhatsApp, rota, CNH e notificação são os simuladores.

As Cargas são inventadas (empresas, rotas, produtos e valores). As tabelas do piso são as oficiais da ANTT (piso.py) e
a distância é a do simulador da rota, que é FICTÍCIA. Os pontos dos CEPs também são inventados, e só entram se a tabela
estiver vazia, para não trocar a do Ipea. A Tabela do RNTRC, só se não tiver as linhas daqui, é trocada por uma fictícia.
"""

import base64
import hashlib
import re
from contextlib import contextmanager
from math import ceil
from pathlib import Path
from types import SimpleNamespace

import frappe
from frappe.utils import add_days, add_to_date, getdate, now_datetime

from rota.emissor import demonstracao as emissor
from rota.emissor import emissao, eventos
from rota.emissor.test_emissao import endereco, nota_completa
from rota.frete import (
	atribuicao,
	avaliacao,
	cadastro,
	cancelamento,
	carga,
	ciot,
	contratacao,
	despesa,
	entidade,
	externo,
	filas,
	moderacao,
	ocorrencia,
	pagamento,
	patrocinio,
	periodo,
	piso,
	ponto,
	recebedor,
	repasse,
	sem_movimento,
	viagem,
)  # fmt: skip
from rota.frete.test_entrar_no_frete import CNH
from rota.frete.test_entrega import CHAVE, nfe
from rota.frete.test_viagem import COLETA, jpeg, relogios
from rota.nucleo import adaptadores, certificado, contador, empresa, produtor
from rota.nucleo import cadastro as cadastro_do_nucleo
from rota.nucleo import motorista as motoristas
from rota.nucleo.doctype.tabela_do_rntrc import tabela_do_rntrc
from rota.nucleo.documentos import completar_cnpj
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.entrar import pessoa_do_cpf
from rota.nucleo.test_tabela_do_rntrc import csv, linha
from rota.tests.certificados import gerar_a1

GOIANIA = ("74000-000", "Goiânia", "GO", -16.68, -49.26)
ARAGUARI = ("38440-000", "Araguari", "MG", -18.6475, -48.1933)  # não é Uberlândia, que o e2e do Emissor já usa nas Notas do João
ENTREGA = {"latitude": -18.6475, "longitude": -48.1933, "precisao": 12, "simulada": False}  # o ponto de ARAGUARI
NO_CAMINHO = {"latitude": -17.6, "longitude": -48.9, "precisao": 12, "simulada": False}  # entre as duas
CIOTS = 120000000000  # os números dos CIOT fictícios de cada Frete, em ordem
NOME_DO_PRODUTOR_RURAL = emissor.NOVOS["produtor_rural"]["nome"]
RECEBEDOR = "recebimento-demonstracao@example.com"  # quem recebe a carga e abre o link


def apagar():
	emissor._so_no_site_de_teste()
	empresas = emissor._nomes("Empresa", {"cnpj": ["in", list(emissor.CNPJS.values())]})
	empresas += emissor._nomes("Empresa", {"cpf": ["in", [emissor.NOVOS["produtor"]["cpf"], emissor.NOVOS["produtor_rural"]["cpf"]]]})  # #123
	documentos = [p["cpf"] for p in emissor.PESSOAS.values()] + list(emissor.CNPJS.values())
	frappe.db.delete("E-mail Simulado", {"destino": RECEBEDOR})
	caminhoneiros = emissor._nomes("Caminhoneiro", {"cpf": ["in", documentos]})
	externo.apagar_de(caminhoneiros)  # #107
	cargas = emissor._nomes("Carga", {"empresa": ["in", empresas]})
	viagens = emissor._nomes("Viagem", {"carga": ["in", cargas]})
	for com_foto in ("Registro da Parada", "Ocorrencia", "Estadia"):
		for foto in emissor._nomes("File", {"attached_to_doctype": com_foto, "attached_to_name": ["in", emissor._nomes(com_foto, {"viagem": ["in", viagens]})]}):
			frappe.delete_doc("File", foto, force=True)  # apaga também o arquivo no disco
	for doctype in ("Ocorrencia", "Registro da Parada", "Ponto do Trajeto", "Consulta de Posicao", "Estadia", "Recusa da Viagem", "Abertura do DACTE", "Carga Recusada", "Convite do Recebedor", "Despesa da Viagem"):
		frappe.db.delete(doctype, {"viagem": ["in", viagens]})
	for filho in ("Parada da Viagem", "Nota da Viagem"):
		frappe.db.delete(filho, {"parent": ["in", viagens]})
	frappe.db.delete("Viagem", {"name": ["in", viagens]})
	for filho in ("CIOT do Frete", "Entrega da Carga"):
		frappe.db.delete(filho, {"parent": ["in", emissor._nomes("Frete", {"carga": ["in", cargas]})]})
	frappe.db.delete("Recebedor", {"contratante": ["in", empresas]})  # quem abriu o link do seed anterior
	for doctype in ("Suspensao da Entidade", "Admin da Entidade"):  # o que foi feito na tela com o seed anterior (#118)
		frappe.db.delete(doctype, {"entidade": emissor.ENTIDADE})
	quem_paga = emissor._nomes("Patrocinador", {"entidade": emissor.ENTIDADE}) + emissor._nomes("Patrocinador", {"empresa": ["in", empresas]})
	frappe.db.delete("Cobranca da Assinatura", {"parent": ["in", emissor._nomes("Assinatura", {"patrocinador": ["in", quem_paga]})]})
	for doctype in ("Assinatura", "Cobertura"):
		frappe.db.delete(doctype, {"patrocinador": ["in", quem_paga]})
	frappe.db.delete("Patrocinador", {"name": ["in", quem_paga]})
	fretes = emissor._nomes("Frete", {"carga": ["in", cargas]})
	frappe.db.delete("Ocorrencia sem Movimento", {"frete": ["in", fretes]})  # a fila nova (#127)
	# E o caso cuja Ocorrência já não existe: o `apagar` de antes a tirou na frente dele.
	for orfao in frappe.db.sql("select c.name from `tabOcorrencia sem Movimento` c left join `tabOcorrencia` o on o.name = c.ocorrencia where o.name is null", pluck=True):
		frappe.db.delete("Ocorrencia sem Movimento", {"name": orfao})
	for doctype in ("Contestacao da Reputacao", "Contestacao do Pagamento", "Pagamento do Frete", "Avaliacao do Frete", "Candidatura", "Recurso do Frete", "Cancelamento do Frete", "Revisao da Agenda", "Frete", "Denuncia"):
		frappe.db.delete(doctype, {"carga": ["in", cargas]})
	contratos = emissor._nomes("Contrato por Periodo", {"contratante": ["in", empresas]})  # #116
	frappe.db.delete("Rota do Contrato", {"parent": ["in", contratos]})
	frappe.db.delete("Contrato por Periodo", {"name": ["in", contratos]})
	for filho in ("Parada da Carga", "Entrega da Carga"):
		frappe.db.delete(filho, {"parent": ["in", cargas]})
	frappe.db.delete("Carga", {"name": ["in", cargas]})
	frappe.db.delete("Revisao do Vinculo", {"empresa": ["in", empresas]})  # #112
	frappe.db.delete("Motorista", {"caminhoneiro": ["in", caminhoneiros]})
	frappe.db.delete("Validacao do Caminhoneiro", {"caminhoneiro": ["in", caminhoneiros]})
	cpfs = [*documentos, emissor.MOTORISTA["cpf"]]
	frappe.db.delete("Validacao do Caminhoneiro", {"pessoa": ["in", emissor._nomes("Pessoa", {"cpf": ["in", cpfs]})]})  # a CNH do Motorista
	frappe.db.delete("Conta do Contratado", {"caminhoneiro": ["in", caminhoneiros]})
	frappe.db.delete("Conta do Contratado", {"transportadora": ["in", empresas]})
	bloqueios = emissor._nomes("Bloqueio do Frete", {"documento": ["in", documentos]})
	frappe.db.delete("Recurso do Bloqueio", {"bloqueio": ["in", bloqueios]})
	frappe.db.delete("Bloqueio do Frete", {"name": ["in", bloqueios]})
	# As tabelas de referência que o seed trouxe: só saem se ainda são as fictícias dele (a do Ipea e a da ANTT ficam).
	if (frappe.db.get_single_value("Fonte dos Pontos", "versao") or "").startswith("FICTÍCIA"):
		frappe.db.delete("Ponto do CEP")
		frappe.db.delete("Singles", {"doctype": "Fonte dos Pontos"})
	documentos_do_rntrc = emissor._nomes("RNTRC da ANTT", {}, "documento")
	if documentos_do_rntrc and set(documentos_do_rntrc) <= set(emissor.CNPJS.values()):
		frappe.db.delete("RNTRC da ANTT")
		frappe.db.delete("File", {"attached_to_doctype": "Tabela do RNTRC"})
		frappe.db.delete("Singles", {"doctype": "Tabela do RNTRC"})
	emissor.apagar()  # as Pessoas, Empresas, Notas e o resto do Emissor


def semear():
	apagar()
	atores = emissor.semear()
	frappe.db.set_single_value(adaptadores.CONFIG, {"frete_ligado": 1, "produtor_rural_ligado": 1})
	piso.carregar_oficiais()
	if not frappe.db.count(ponto.TABELA):
		ponto.carregar(Path(__file__).parent / "dados/ceps_de_demonstracao.csv.gz", "FICTÍCIA, da demonstração", getdate())
	_carregar_o_rntrc(atores)
	with _na_fila() as fila:
		cena = Cena(atores, fila)
		cena.cargas_no_mural()
		_registrar_externo()
		_repassar()
		_contratar_por_periodo()
		cena.trabalhar()
		with _sem_mdfe_aberto():
			cena.viagens_do_joao()
		cena.viagens_da_transportadora()
		cena.entidade()
		cena.produtor_rural()
		cena.contador_convidado()
		cena.filas_da_equipe()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição


@contextmanager
def _sem_mdfe_aberto():
	"""A Nota que o Emissor deixa Autorizada tem o MDF-e aberto na placa do João, e com ele a próxima não sai (MOC do MDF-e, F85). As viagens
	dele terminam encerradas; depois, a do Emissor volta a ser a única aberta."""
	abertos = emissor._nomes("Documento da Nota", {"tipo": "MDF-e", "situacao": "Autorizado"})
	frappe.db.set_value("Documento da Nota", {"name": ["in", abertos]}, "situacao", "Encerrado")
	yield
	frappe.db.set_value("Documento da Nota", {"name": ["in", abertos]}, "situacao", "Autorizado")


@contextmanager
def _na_fila():
	"""O que o app põe na fila fica numa lista, e `Cena.trabalhar` roda cada job com o usuário de quem pediu, como o worker."""
	fila = []
	enfileirar, frappe.enqueue = frappe.enqueue, lambda metodo, **kwargs: fila.append((metodo, kwargs, frappe.session.user))
	try:
		yield fila
	finally:
		frappe.enqueue = enfileirar


def _carregar_o_rntrc(atores):
	"""O RNTRC do João e o da Transportadora na Tabela do RNTRC, como a equipe anexa o CSV da ANTT no Desk. Só quando faltam."""
	linhas = [linha("12345678", emissor.CNPJS["tac_cnpj"]), linha("87654321", emissor.CNPJS["empresa_frota"])]
	if all((achada := tabela_do_rntrc.consultar(l["numero_rntrc"])) and achada.documento == l["cpfcnpjtransportador"] for l in linhas):
		return
	arquivo = frappe.get_doc({
		"doctype": "File", "file_name": "transportadores_rntrc_12_2026.csv", "content": csv(linhas), "is_private": 1,
		"attached_to_doctype": "Tabela do RNTRC", "attached_to_name": "Tabela do RNTRC",
	}).insert()  # fmt: skip
	tabela_do_rntrc.importar(arquivo.file_url, "Administrator")


def _paradas(rota, dias):
	return [
		{
			"tipo": tipo_parada, "cep": cep, "municipio": municipio, "uf": uf, "endereco": "Rua Fictícia, 100",
			"latitude": latitude, "longitude": longitude,
			"janela_inicio": f"{add_days(getdate(), dia)} 08:00", "janela_fim": f"{add_days(getdate(), dia)} 18:00",
			"tem_internet": int(tipo_parada == "Coleta"),
		}
		for (cep, municipio, uf, latitude, longitude), tipo_parada, dia in zip(rota, ("Coleta", "Entrega"), dias)
	]  # fmt: skip


def _registrar_externo():
	"""Um Frete fechado fora do app, abaixo do piso, com duas despesas: para as telas de Frete externo e Resumo do mês (#107)."""
	ator = emissor._pessoa_logada("tac_cnpj")
	rota = (("74000-000", "Goiânia", "GO", -16.68, -49.26), ("30000-000", "Belo Horizonte", "MG", -19.92, -43.94))
	for veiculo in emissor._nomes("Veiculo", {"caminhoneiro": ["in", emissor._nomes("Caminhoneiro", {"cpf": ator.cpf})], "tipo": ["!=", "Reboque"], "eixos": ["is", "not set"]}):
		frappe.db.set_value("Veiculo", veiculo, "eixos", 3)  # o Emissor não pede, e o piso da ANTT depende disso
	frete = emissor._como(
		ator, externo.registrar,
		nome="MADEIREIRA FICTICIA DEMONSTRACAO", documento=emissor.CNPJS["empresa_sem_frota"], paradas=_paradas(rota, (10, 12)), tipo_carga="Carga Geral",
		produto="Madeira serrada", peso_kg=20000, valor=1500, quem_paga="Remetente", forma_de_pagamento="PIX", prazo_dias_uteis=10,
	)["frete"]["name"]  # fmt: skip
	viagem = frappe.db.get_value("Viagem", {"frete": frete})
	for tipo, valor, descricao in (("Diesel", 640.5, "Posto fictício, 100 litros"), ("Pedágio", 38.1, None)):
		emissor._como(ator, despesa.lancar, viagem, tipo, valor, str(getdate()), descricao)


def _repassar():
	"""Um Frete que a Transportadora fechou e repassa a um TAC pelo Mural (#114)."""
	dona = emissor._pessoa_logada("gestor_frota")
	empresa = frappe.db.get_value("Empresa", {"cnpj": emissor.CNPJS["empresa_frota"]})
	veiculo = frappe.db.get_value("Veiculo", {"empresa": empresa, "tipo": ["!=", "Reboque"]})
	frappe.db.set_value("Veiculo", veiculo, "eixos", 3)
	rota = (("74000-000", "Goiânia", "GO", -16.68, -49.26), ("80000-000", "Curitiba", "PR", -25.43, -49.27))
	pai = _publicar("gestor_sem_frota", rota, "Carga Geral", 3, "Aceite imediato")
	frete = emissor._como(dona, contratacao.aceitar, pai["name"], valor=pai["valor"], veiculo=veiculo)["name"]
	emissor._como(dona, repasse.publicar, frete, valor=pai["piso"], forma_de_pagamento="PIX", prazo_dias_uteis=5, adiantamento=500, modalidade="Aceite imediato")


def _contratar_por_periodo():
	"""Com a Transportadora: um contrato Ativo, já com um Frete direto, e uma proposta esperando a resposta (#116)."""
	empresa, dona = emissor._pessoa_logada("gestor_sem_frota"), emissor._pessoa_logada("gestor_frota")
	termos = {
		"inicio": str(getdate()), "fim": str(add_days(getdate(), 60)), "eixos": 3, "veiculo_exigido": "Truck",
		"forma_de_pagamento": "PIX", "prazo_dias_uteis": 5, "adiantamento": 40,
	}  # fmt: skip
	rota = {"municipio_origem": "Goiânia", "uf_origem": "GO", "municipio_destino": "Belo Horizonte", "uf_destino": "MG", "valor": 7500}
	contrato = emissor._como(empresa, periodo.propor, emissor.CNPJS["empresa_frota"], preco_por="Rota", rotas=[rota], **termos)["name"]
	caminhao = emissor._nomes("Veiculo", {"empresa": frappe.db.get_value("Empresa", {"cnpj": emissor.CNPJS["empresa_frota"]}), "tipo": ["!=", "Reboque"]})[-1]
	frappe.db.set_value("Veiculo", caminhao, "eixos", 3)
	emissor._como(dona, periodo.aceitar, contrato, caminhao)
	paradas = _paradas((("74000-000", "Goiânia", "GO", -16.68, -49.26), ("30000-000", "Belo Horizonte", "MG", -19.92, -43.94)), (20, 22))
	emissor._como(empresa, periodo.publicar, contrato, paradas, "Carga Geral", "Carga de demonstração", "10063021", 12000, "Remetente", volta_vazia="Não")
	emissor._como(empresa, periodo.propor, emissor.CNPJS["empresa_frota"], preco_por="Km", valor_km=6.5, **termos)


def _publicar(chave, rota, tipo, eixos, modalidade):
	paradas = _paradas(rota, (30, 32))
	ator = emissor._pessoa_logada(chave)
	piso_ = emissor._como(ator, carga.calcular_piso, paradas, tipo, eixos)["piso"]
	return emissor._como(
		ator, carga.publicar,
		paradas=paradas, tipo_carga=tipo, eixos=eixos, veiculo_exigido=f"Carreta de {eixos} eixos", produto="Carga de demonstração",
		ncm="10063021", peso_kg=25000, valor=ceil(piso_ / 100) * 100 + 100, quem_paga="Remetente", forma_de_pagamento="PIX",
		prazo_dias_uteis=10, adiantamento=500, modalidade=modalidade, volta_vazia="Não",
	)  # fmt: skip


class Cena:
	"""Os cenários das telas cheias. Cada método age como a pessoa logada, pelos métodos do app, e roda os jobs que ela deixou."""

	def __init__(self, atores, fila):
		self.fila, self.atores, self.n = fila, atores, 0
		self.ze, self.frota, self.lima = atores["tac_cnpj"], atores["gestor_frota"], atores["gestor_sem_frota"]
		self.empresa_lima = frappe.db.get_value("Empresa", {"cnpj": emissor.CNPJS["empresa_sem_frota"]})
		self.empresa_frota = frappe.db.get_value("Empresa", {"cnpj": emissor.CNPJS["empresa_frota"]})

	# --- o que o app e o worker fazem ---

	def como(self, ator, funcao, *args, **kwargs):
		resultado = emissor._como(ator, funcao, *args, **kwargs)
		self.trabalhar()
		return resultado

	def trabalhar(self):
		while self.fila:
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o job roda depois do commit da requisição
			metodo, kwargs, usuario = self.fila.pop(0)
			metodo = frappe.get_attr(metodo) if isinstance(metodo, str) else metodo
			frappe.set_user(usuario)  # nosemgrep: frappe-setuser  # seed do site de teste (_so_no_site_de_teste), que age como cada pessoa
			try:
				metodo(**{c: v for c, v in kwargs.items() if c not in emissor.DA_FILA})
			finally:
				frappe.set_user("Administrator")  # nosemgrep: frappe-setuser  # seed do site de teste (_so_no_site_de_teste)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição

	def pessoa(self, chave):
		return emissor._pessoa_logada(chave)

	# --- Cargas e contratação ---

	def publicar(self, quem, dias, rota=(GOIANIA, ARAGUARI), modalidade="Aceite imediato", valor=6000, peso_kg=30000, **mudar):
		"""O exemplo da spec: 30 t de Goiânia a Araguari por R$ 6.000, com R$ 1.800 de adiantamento."""
		ator, paradas = self.atores[quem], _paradas(rota, dias)
		minimo = self.como(ator, carga.calcular_piso, paradas, "Carga Geral", 3)["piso"]
		if valor < minimo:
			frappe.throw(f"O valor de demonstração ({valor}) ficou abaixo do piso ({minimo}) de {rota[0][1]} a {rota[1][1]}.")
		dados = {
			"paradas": paradas, "tipo_carga": "Carga Geral", "eixos": 3, "veiculo_exigido": "Carreta de 3 eixos",
			"produto": "Arroz em sacas", "ncm": "10063021", "peso_kg": peso_kg, "valor": valor, "quem_paga": "Remetente", "volta_vazia": "Não",
			"forma_de_pagamento": "PIX", "prazo_dias_uteis": 10, "adiantamento": 1800, "modalidade": modalidade,
		}  # fmt: skip
		return self.como(ator, carga.publicar, **{**dados, **mudar})

	def contratar(self, nome_da_carga, ator, valor=6000, **dados):
		return self.como(ator, contratacao.aceitar, nome_da_carga, valor=valor, **dados)["name"]

	def fechar(self, frete, ator=None):
		"""O CIOT e o Vale-Pedágio: a Empresa informa. Só quem gera o próprio CIOT (Transportadora grande) digita o dele."""
		self.n += 1
		placas = frappe.db.get_value("Frete", frete, "placas")
		quem = ator if ator and self.como(ator, ciot.abrir, frete)["sou_eu"] else self.lima
		self.como(quem, ciot.registrar, frete, str(CIOTS + self.n), placas=placas)
		self.como(
			self.lima, ciot.informar_pedagio, frete, placas=placas, fornecedor="11.222.333/0001-81",
			comprovante=str(555000000 + self.n), valor=210.5,
		)  # fmt: skip

	def contratado(self, dias, ator=None, com_ciot=True, **mudar):
		"""Uma Carga da Fábrica Lima e o Frete fechado com `ator` (o João, sem dizer)."""
		nome = self.publicar("gestor_sem_frota", dias, **mudar)["name"]
		frete = self.contratar(nome, ator or self.ze)
		if com_ciot:
			self.fechar(frete, ator)
		return frete

	# --- a Viagem ---

	def ver(self, frete, ator=None):
		return self.como(ator or self.ze, viagem.abrir, frete)["viagem"]

	def registrar(self, v, i, tipo, ator=None, posicao=COLETA, **dados):
		foto = jpeg()
		corpo = {
			"foto": base64.b64encode(foto).decode(), "foto_hash": hashlib.sha256(foto).hexdigest(), "relogios": relogios(),
			"id_local": frappe.generate_hash(), **dados,
		}  # fmt: skip
		return self.como(ator or self.ze, viagem.registrar, v["name"], v["paradas"][i]["parada"], tipo, posicao=posicao, **corpo)["viagem"]

	def carregado(self, frete, ator=None):
		"""Cheguei e Liberado na coleta: a Nota fica pronta."""
		v = self.registrar(self.ver(frete, ator), 0, "Chegada", ator)
		return self.registrar(v, 0, "Saída", ator)

	def nota_emitida(self, v, ator=None, **mudancas):
		"""A pessoa completa a Nota na tela dela e toca em Emitir, assinando no aparelho; o worker fala com o autorizador."""
		ator = ator or self.ze
		completa = nota_completa()
		remetente, destinatario = completa["participantes"]
		campos = {
			**{c: completa[c] for c in ("nfes", "valor_carga", "seguradora", "seguradora_cnpj", "apolice", "averbacao")},
			"participantes": [{**remetente, "documento": produtor.documento(self.empresa_lima)}, {**destinatario, **endereco("3103504", "Araguari", "MG", "38440000")}],
			"origem_cod_mun": "5208707", "destino_cod_mun": "3103504", "pagamento_pix": "joao@example.com", **mudancas,
		}  # fmt: skip
		nota = frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		salva = self.como(ator, emissao.salvar, nota=nota, **campos)
		if salva["pendencias"]:
			frappe.throw(f"A Nota da demonstração ficou com pendências: {salva['pendencias']}")
		emissor._assinado(ator, "Emitir", salva["name"], emissao.emitir_assinado)
		self.trabalhar()
		if (situacao := frappe.db.get_value("Nota", salva["name"], "situacao")) != "Autorizada":
			frappe.throw(f"A Nota da demonstração ficou {situacao}.")

	def na_estrada(self, frete, ator=None, emite=None, **mudancas):
		"""`ator` dirige; quem emite a Nota é `emite` (a Transportadora, quando dirige o Motorista dela)."""
		v = self.carregado(frete, ator)
		self.nota_emitida(v, emite or ator, **mudancas)
		return self.como(ator or self.ze, viagem.iniciar_trajeto, v["name"])["viagem"]

	def encerrar(self, v, ator=None):
		"""Descarreguei: o toque de quem emite, assinado no aparelho dele; o MDF-e não fica aberto (a SEFAZ rejeita dois para a mesma placa)."""
		nota = frappe.db.get_value("Nota", {"referencia": frappe.db.get_value("Viagem", v["name"], "nota_referencia")})
		emissor._assinado(ator or self.ze, "Encerrar", nota, lambda n, assinatura: eventos.pedir_assinado(n, "Encerrar", {}, assinatura))
		self.trabalhar()

	def entregue(self, frete, ator=None, **mudancas):
		v = self.registrar(self.na_estrada(frete, ator, **mudancas), 1, "Chegada", ator, ENTREGA)
		v = self.registrar(v, 1, "Canhoto", ator, ENTREGA, nome="Maria da Doca", cpf_inicio="123")
		v = self.registrar(v, 1, "Saída", ator, ENTREGA)
		self.encerrar(v, ator)
		return v

	def recebi(self, frete, parcela, recebi=1):
		return self.como(self.ze, pagamento.marcar, frete, parcela, recebi)

	def vencer(self, frete, dias):
		"""Como se o Frete tivesse concluído há `dias`: o tempo, gravado para trás, como os testes fazem."""
		frappe.db.set_value("Frete", frete, "concluido_em", add_days(now_datetime(), -dias))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição

	# --- os cenários, um por tela cheia ---

	def preparar_o_joao(self):
		"""A CNH conferida e o caminhão de 30 t com 3 eixos: sem isso ele não fecha Frete (o Emissor não pede)."""
		self.veiculo_do_joao = self.como(self.ze, cadastro_do_nucleo.meu_cadastro)["veiculos"][0]["name"]
		self.como(self.ze, cadastro_do_nucleo.salvar_veiculo, nome=self.veiculo_do_joao, cap_kg=30000, eixos=3)
		self.como(self.ze, cadastro.salvar_cnh, **CNH)

	def cargas_no_mural(self):
		"""Uma Carga de cada modalidade no Mural; a que escolhe candidato tem dois, o João e a Transportadora Exemplo."""
		self.preparar_o_joao()
		cargas = [
			_publicar(chave, rota, tipo, eixos, modalidade)
			for chave, rota, tipo, eixos, modalidade in (
				("gestor_sem_frota", (("74000-000", "Goiânia", "GO", -16.68, -49.26), ("01000-000", "São Paulo", "SP", -23.55, -46.63)), "Carga Geral", 3, "Aceite imediato"),
				("gestor_sem_frota", (("30000-000", "Belo Horizonte", "MG", -19.92, -43.94), ("80000-000", "Curitiba", "PR", -25.43, -49.27)), "Granel sólido", 3, "Candidatura"),
				("gestor_frota", (("70000-000", "Brasília", "DF", -15.79, -47.88), ("40000-000", "Salvador", "BA", -12.97, -38.5)), "Carga Geral", 3, "Convite"),
			)
		]  # fmt: skip
		self.mural = cargas
		self.trabalhar()
		com_candidatos, convite = cargas[1], cargas[2]
		self.como(self.ze, contratacao.candidatar, com_candidatos["name"], valor=com_candidatos["valor"])
		self.como(self.frota, contratacao.candidatar, com_candidatos["name"], valor=com_candidatos["valor"], veiculo=self.caminhoes_da_frota()[0])
		self.como(self.frota, contratacao.convidar, convite["name"], self.ze.cpf)

	def caminhoes_da_frota(self):
		return frappe.db.get_values(
			"Veiculo", {"empresa": self.empresa_frota, "tipo": ["!=", "Reboque"]}, "name", pluck=True, order_by="creation desc"
		)

	def viagens_do_joao(self):
		"""Cada Viagem em uma semana, porque a agenda de quem dirige não deixa duas na mesma, e longe do Frete externo (dias 10 a 12)."""
		# A história da spec: a Lima publica, o João aceita, a Lima digita o CIOT, ele emite, entrega e marca o Pix de R$ 1.800.
		entregue = self.contratado((1, 3))
		self.entregue(entregue)
		self.recebi(entregue, "Adiantamento")
		# Entregue com o pagamento final atrasado.
		atrasado = self.contratado((15, 17))
		self.entregue(atrasado)
		self.recebi(atrasado, "Adiantamento")
		self.vencer(atrasado, 20)
		# Entregue, passou o prazo e ele marcou "Não recebi": a Empresa tem 2 dias úteis, e sem resposta a fila é da equipe.
		nao_recebi = self.contratado((22, 24))
		self.entregue(nao_recebi)
		self.vencer(nao_recebi, 60)
		self.recebi(nao_recebi, "Pagamento final", 0)
		doc = frappe.get_doc(pagamento.CONTESTACAO, {"frete": nao_recebi, "parcela": "Pagamento final"})
		frappe.db.set_value(pagamento.CONTESTACAO, doc.name, "responder_ate", add_days(now_datetime(), -1))
		pagamento.levar_a_equipe()
		# Concluído, com a avaliação dos dois lados.
		concluido = self.contratado((36, 38))
		self.entregue(concluido)
		self.recebi(concluido, "Adiantamento")
		self.recebi(concluido, "Pagamento final")
		self.como(self.ze, avaliacao.avaliar, concluido, {"pagamento_em_dia": 5, "espera": 4, "informacao_correta": 5})
		self.como(self.lima, avaliacao.avaliar, concluido, {"pontualidade": 5, "cuidado_com_a_carga": 4, "comunicacao": 5})
		# As Viagens na estrada são da Transportadora, com o Motorista: o João não deixa MDF-e aberto na placa dele.
		# Fechado, esperando o CIOT.
		self.contratado((54, 56), com_ciot=False)
		# O caminhão chegou à coleta há 9 horas e ainda não saiu: a Estadia está contando.
		v = self.registrar(self.ver(self.contratado((61, 63))), 0, "Chegada")
		quando = add_to_date(now_datetime(), hours=-9)
		frappe.db.set_value("Parada da Viagem", {"parent": v["name"], "parada": v["paradas"][0]["parada"]}, "chegou_em", quando)
		frappe.db.set_value("Registro da Parada", {"viagem": v["name"], "parada": v["paradas"][0]["parada"], "tipo": "Chegada"}, "hora", quando)
		# Parado na coleta por uma pane, antes de carregar: sem Nota, e sem MDF-e aberto.
		v = self.registrar(self.ver(self.contratado((80, 82))), 0, "Chegada")
		foto = jpeg()
		self.como(
			self.ze, ocorrencia.abrir, v["name"], "Pane", descricao="O caminhão não pegou na coleta.", id_local=frappe.generate_hash(),
			foto=base64.b64encode(foto).decode(), foto_hash=hashlib.sha256(foto).hexdigest(), relogios=relogios(), posicao=COLETA,
		)  # fmt: skip
		# Cancelado pela Empresa antes de carregar.
		cancelado = self.contratado((68, 70), com_ciot=False)
		self.como(self.lima, cancelamento.cancelar, cancelado, "Carga cancelada")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição

	def viagens_da_transportadora(self):
		"""Com o Motorista dirigindo uma só Viagem na estrada: o XML da NF-e já foi a quem recebe e o caminhão parou por uma pane (um
		MDF-e aberto, no caminhão 1). Mais dois Fretes a atribuir, um que o Motorista aceitou e um esperando a resposta."""
		# Um caminhão só daqui: no DEM4D04 a Luiza já está na estrada, e o DEM3C03 fica livre para quem testa emitir.
		self.como(
			self.frota, empresa.salvar_veiculo,
			tipo="Tração", placa=emissor.PARADO, tara=9000, eixos=3, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
		caminhoes = self.caminhoes_da_frota()  # o mais novo primeiro
		dono = frappe.db.get_value("Motorista", {"empresa": self.empresa_frota, "cpf": emissor.MOTORISTA["cpf"]})
		self.como(self.frota, motoristas.convidar, dono)
		texto = frappe.db.get_value(
			"E-mail Simulado", {"destino": emissor.MOTORISTA["email"], "assunto": "Convite para dirigir"},
			"texto", order_by="creation desc",
		)  # fmt: skip
		pessoa = pessoa_do_cpf(emissor.MOTORISTA["cpf"], emissor.MOTORISTA["email"])
		jose = SimpleNamespace(**emissor.MOTORISTA, usuario=pessoa.usuario, nome="JOAO MOTORISTA DEMONSTRACAO")
		if termos := self.como(jose, texto_legal.falta_aceitar):
			self.como(jose, texto_legal.aceitar, versao=termos["versao"])
		self.como(jose, motoristas.aceitar, re.search(r"convite=([\w-]+)", texto)[1])
		self.como(jose, cadastro.salvar_cnh, **CNH)
		fretes = []
		for dias, caminhao in (((40, 42), caminhoes[0]), ((75, 77), caminhoes[0]), ((82, 84), caminhoes[1]), ((89, 91), caminhoes[0]), ((96, 98), caminhoes[1])):
			frete = self.contratar(self.publicar("gestor_sem_frota", dias)["name"], self.frota, veiculo=caminhao)
			self.fechar(frete, self.frota)
			fretes.append(frete)
		na_estrada, _a_atribuir, _outro, aceito, esperando = fretes
		for frete in (na_estrada, aceito, esperando):
			self.como(self.frota, atribuicao.atribuir, self.ver(frete, self.frota)["name"], dono)
		for frete in (na_estrada, aceito):
			self.como(jose, atribuicao.responder, self.ver(frete, self.frota)["name"], 1)
		# Na estrada: o XML da NF-e já foi para quem recebe (o link está no E-mail Simulado) e, depois da saída, o caminhão parou.
		v = self.carregado(na_estrada, jose)
		self.como(self.lima, recebedor.enviar_nfe, v["name"], v["paradas"][1]["parada"], nfe(email=RECEBEDOR))
		self.nota_emitida(v, self.frota, nfes=[{"chave": CHAVE}])
		self.como(jose, viagem.iniciar_trajeto, v["name"])
		foto = jpeg()
		self.como(
			jose, ocorrencia.abrir, v["name"], "Pane", descricao="O motor aqueceu na subida.", id_local=frappe.generate_hash(),
			foto=base64.b64encode(foto).decode(), foto_hash=hashlib.sha256(foto).hexdigest(), relogios=relogios(), posicao=NO_CAMINHO,
		)  # fmt: skip
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição

	def entidade(self):
		"""A Entidade com quem a administra, o João aprovado com um convite de patrocínio esperando, e a Maria (só com CPF) com o pedido esperando."""
		nome = emissor.ENTIDADE
		doc = frappe.get_doc("Entidade", nome)
		doc.update({"cnpj": completar_cnpj("907310980001"), "teto_da_rede": 10})
		doc.save()
		admin = self.pessoa("admin_entidade")
		frappe.get_doc({"doctype": "Admin da Entidade", "entidade": nome, "cpf": admin.cpf, "email": admin.email}).insert()
		self.como(admin, entidade.aceitar, self.como(admin, entidade.minhas)["convites"][0]["name"])
		joao = frappe.db.get_value("Caminhoneiro", {"pessoa": frappe.db.get_value("Pessoa", {"cpf": self.ze.cpf})})
		self.como(admin, entidade.responder, nome, joao, 1)
		self.como(admin, patrocinio.convidar, nome, joao, ciclo="Mensal")
		# O convite fica esperando: quem já tem assinatura em dia não aceita (ver nucleo/plano/patrocinio.py, JA_ASSINADO).
		self.atores["admin_entidade"] = admin

	def produtor_rural(self):
		"""A Maria do Milho entra com o e-CPF, sem CNPJ, e publica uma Carga para candidatura."""
		ator = self.pessoa("produtor_rural")
		pfx = base64.b64encode(gerar_a1(None, emissor.SENHA_A1, NOME_DO_PRODUTOR_RURAL, cpf=ator.cpf)).decode()
		self.como(ator, certificado.enviar, pfx, emissor.SENHA_A1, ator.navegador.publica(), emissor.PIN, aceite_do_termo=1)
		self.como(ator, certificado.salvar_emitente, **{**emissor.EMITENTE, "logradouro": "Fazenda Fictícia", "numero": "SN", "bairro": "Zona Rural"})
		self.atores["produtor_rural"] = ator
		self.publicar("produtor_rural", (110, 112), modalidade="Candidatura", produto="Milho em grãos", ncm="10059010")

	def contador_convidado(self):
		"""Um contador que a Fábrica Lima e o João convidaram e que aceitou."""
		ator = self.pessoa("contador_convidado")
		for emitente in (self.lima, self.ze):
			self.como(emitente, contador.convidar, ator.cpf, ator.email)
		for convite in self.como(ator, contador.meus)["convites"]:
			self.como(ator, contador.aceitar, convite["name"])

	def filas_da_equipe(self):
		"""Uma fila no prazo (o "Não recebi" do João) e uma vencida: uma denúncia que ninguém decidiu há mais de um dia."""
		self._ocorrencias_sem_movimento()
		self.como(self.ze, moderacao.denunciar, self.mural[0]["name"], "Outro", "Relato fictício da demonstração: o anúncio não confere.")
		denuncia = frappe.get_last_doc("Denuncia")
		frappe.db.set_value("Denuncia", denuncia.name, "decidir_ate", add_days(now_datetime(), -1))
		filas.conferir()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição

	def _ocorrencias_sem_movimento(self):
		"""As duas Ocorrências abertas da demonstração ficam 100 dias sem mexer (a hora gravada para trás) e o job diário as põe na fila: uma espera
		as partes, e na outra o prazo delas já passou, então a equipe pode encerrar no Desk."""
		fretes = emissor._nomes("Frete", {"carga": ["in", emissor._nomes("Carga", {"empresa": self.empresa_lima})]})
		for nome in emissor._nomes("Ocorrencia", {"situacao": "Aberta", "frete": ["in", fretes]}):
			frappe.db.set_value("Ocorrencia", nome, "modified", add_days(now_datetime(), -100), update_modified=False)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
		sem_movimento.procurar()
		casos = emissor._nomes("Ocorrencia sem Movimento", {"situacao": "Aberta", "frete": ["in", fretes]})
		if len(casos) != 2:
			frappe.throw(f"A fila de Ocorrências sem movimento devia ter 2 casos e tem {len(casos)}.")
		frappe.db.set_value("Ocorrencia sem Movimento", casos[0], "decidir_ate", add_days(now_datetime(), -1))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
