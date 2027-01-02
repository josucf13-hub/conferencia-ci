"""Dados de demonstração do site local de teste (#77): caminhoneiro com CNPJ, autônomo, Empresas, Notas e o Desk.

	dev/wt semear
	bench --site <site> execute rota.emissor.demonstracao.semear

Cria e recria: apaga o que ele mesmo criou (pelos CPFs, CNPJs e e-mails abaixo) e cria de novo, pelos caminhos
do app, como a pessoa logada, com os simuladores do ambiente Simulado (#75): A1 fictício da cadeia de teste, cifra
local, autorizadores, PES e Asaas falsos. Os jobs que o app põe na fila rodam aqui mesmo, depois do commit, como o
worker rodaria. Só roda no Simulado de um site de teste (developer_mode e allow_tests). Liga na Configuração do
Emissor o PAA e a cobrança (com preço fictício, se não houver) e confia na raiz fictícia do A1.

No app, cada pessoa entra com o CPF e o código que chega no E-mail Simulado (Desk). Aparelho novo emite com um
toque logo depois de entrar, ou com o código do aparelho; ninguém nasce com a proteção por PIN ligada. No Desk, os três usuários entram com e-mail e SENHA_DESK.

O Admin da CNTA tem segundo fator (papel do Painel) e o seed já o deixa configurado com o segredo fictício
SEGREDO_OTP: o login pede o código do app sem mandar e-mail (o site local não tem conta de saída). Gere o código
com o env do bench, onde está o pyotp, trocando <SEGREDO_OTP> pelo valor da constante deste arquivo:

	python -c "import pyotp;print(pyotp.TOTP('<SEGREDO_OTP>').now())"

O seed também conclui o setup wizard do site (pt-BR, Brasil, America/Sao_Paulo, BRL) quando ainda não está
concluído; sem isso o Desk manda quem não é Administrator para /desk/setup-wizard.

Os testes contam com o PAA e a cobrança desligados: depois de semear, rode `dev/wt testar` num site recriado.
"""

import base64
from types import SimpleNamespace

import frappe
from frappe import _
from frappe.desk.page.setup_wizard.setup_wizard import setup_complete
from frappe.twofactor import set_default
from frappe.utils import add_days, getdate, now, now_datetime
from frappe.utils.password import encrypt

from rota.emissor import dfe, emissao, eventos, preparada, viagens, visao_geral
from rota.emissor.test_emissao import nota_completa
from rota.emissor.test_varias_coletas import goiania_e_depois_anapolis_para_campinas
from rota.nucleo import adaptadores, aparelho, cadastro, certificado, empresa, entrar, plano, vinculo_paa
from rota.nucleo.doctype.configuracao_do_emissor.configuracao_do_emissor import enviar_a1
from rota.nucleo.documentos import completar_cnpj, completar_cpf
from rota.nucleo.doctype.texto_legal import texto_legal
from rota.nucleo.entrar import pessoa_do_cpf
from rota.nucleo.test_aparelho import Navegador
from rota.nucleo.test_vinculo_paa import arquivo_de_chaves, gerar_chaves
from rota.tests.certificados import gerar_a1


# --- dados fictícios, só para o site local de teste: nenhum é de pessoa ou empresa real ---

SENHA_DESK = "Demonstracao-Local-2026!"  # senha fictícia dos três usuários do Desk
SENHA_A1 = "senha-ficticia-do-a1-demonstracao"  # senha fictícia dos A1 gerados aqui (descartada no envio)
SEGREDO_OTP = "MFRGGZDFMZTWQ2LK"  # segredo TOTP fictício (base32) do Admin da CNTA, só para o site local de teste
PIN = "418273"  # PIN fictício, para quem ligar a proteção em Eu
ADMIN_CNTA = "admin-cnta@example.com"
CONTADOR = "contador-plataforma@example.com"
OPERADORA = "operadora-do-app@example.com"
PESSOAS = {
	chave: {"cpf": completar_cpf(base), "email": f"{chave.replace('_', '-')}@example.com", "nome": nome}
	for chave, base, nome in (
		("tac_cnpj", "907310452", "JOAO DA ESTRADA DEMONSTRACAO"),
		("tac_cnpj_atrasado", "907310461", "TONHO ATRASADO DEMONSTRACAO"),
		("tac_cpf", "907310470", "MARIA DO PAA DEMONSTRACAO"),
		("tac_cpf_conferindo", "907310489", "JOAO CONFERINDO DEMONSTRACAO"),
		("tac_cpf_nao_confere", "907310497", "ANA NAO CONFERE DEMONSTRACAO"),
		("tac_cpf_desfeito", "907310500", "PEDRO DESFEITO DEMONSTRACAO"),
		("gestor_frota", "907310519", "GESTORA DA FROTA DEMONSTRACAO"),
		("operador_frota", "907310527", "OPERADOR DA FROTA DEMONSTRACAO"),
		("motorista_no_app", "907310608", "LUIZA MOTORISTA DEMONSTRACAO"),
		("motorista_sem_convite", "907310616", "PAULO MOTORISTA DEMONSTRACAO"),
		("gestor_sem_frota", "907310535", "GESTOR SEM FROTA DEMONSTRACAO"),
		("operador_sem_frota", "907310543", "OPERADORA SEM FROTA DEMONSTRACAO"),
	)
}  # fmt: skip
MOTORISTA = {"cpf": completar_cpf("907310551"), "email": "motorista-frota@example.com", "celular": "61977770000"}
# Quem se cadastra do zero nos testes do navegador (front/e2e), com o A1 de a1_do_novo: o seed não cria, só apaga.
NOVOS = {
	"tac": {"cpf": completar_cpf("907310560"), "email": "tac-cnpj-novo@example.com", "cnpj": completar_cnpj("907310560001"),
		"razao_social": "TAC NOVO DEMONSTRACAO TRANSPORTES"},
	"empresa": {"cpf": completar_cpf("907310578"), "email": "gestor-novo@example.com", "cnpj": completar_cnpj("907310570001"),
		"razao_social": "EMPRESA NOVA DEMONSTRACAO LTDA"},
	"cpf": {"cpf": completar_cpf("907310586"), "email": "tac-cpf-novo@example.com"},
	# O produtor rural (#123) entra com o e-CPF, sem CNPJ; só com a chave dele ligada, no seed do Frete.
	"produtor": {"cpf": completar_cpf("907310667"), "email": "produtor-novo@example.com", "cnpj": None,
		"razao_social": "PRODUTORA RURAL DEMONSTRACAO"},
	# Só o seed do Frete (#127) cria estes três (quem administra a Entidade, o produtor rural e o contador convidado):
	# o seed do Emissor não os conhece, por isso ficam aqui e não em PESSOAS.
	"admin_entidade": {"cpf": completar_cpf("907310675"), "email": "admin-entidade@example.com", "cnpj": None,
		"razao_social": None, "nome": "ADMIN DA ENTIDADE DEMONSTRACAO"},
	"produtor_rural": {"cpf": completar_cpf("907310683"), "email": "produtor-rural@example.com", "cnpj": None,
		"razao_social": None, "nome": "MARIA DO MILHO DEMONSTRACAO"},
	"contador_convidado": {"cpf": completar_cpf("907310691"), "email": "contador-convidado@example.com", "cnpj": None,
		"razao_social": None, "nome": "CONTADOR CONVIDADO DEMONSTRACAO"},
	"direto": {"cpf": completar_cpf("907310594"), "email": "tac-direto-novo@example.com", "cnpj": completar_cnpj("907310590001"),
		"razao_social": "TAC DIRETO DEMONSTRACAO TRANSPORTES"},
	"transportadora": {"cpf": completar_cpf("907310624"), "email": "transportadora-nova@example.com", "cnpj": completar_cnpj("907310620001"),
		"razao_social": "TRANSPORTADORA NOVA DEMONSTRACAO LTDA"},
	"mei": {"cpf": completar_cpf("907310632"), "email": "mei-novo@example.com", "cnpj": completar_cnpj("907310630001"),
		"razao_social": "MEI NOVO DEMONSTRACAO TRANSPORTES"},
	"dono": {"cpf": completar_cpf("907310640"), "email": "dono-so-novo@example.com", "cnpj": completar_cnpj("907310640001"),
		"razao_social": "DONO SO DEMONSTRACAO TRANSPORTES"},
}  # fmt: skip
CNPJS = {
	"tac_cnpj": completar_cnpj("907310450001"),
	"tac_cnpj_atrasado": completar_cnpj("907310460001"),
	"empresa_frota": completar_cnpj("907310510001"),
	"empresa_sem_frota": completar_cnpj("907310530001"),
}
ENTIDADE = "Entidade de demonstração"
PARADO = "DEM6F06"  # o caminhão que o seed do Frete deixa parado na estrada, só dele
CNTA = {"cnta_cnpj": completar_cnpj("907310990001"), "cnta_razao_social": "CNTA FICTICIA DEMONSTRACAO"}  # só se vazios
PRECOS = {"plano_preco_veiculo": 11.11, "plano_preco_fixo": 33.33}  # fictícios, só se a Configuração não tiver
ENDERECO = {
	"logradouro": "Rua Fictícia", "numero": "10", "bairro": "Centro", "codigo_municipio": "5208707",
	"municipio": "Goiânia", "uf": "GO", "cep": "74000000",
}  # fmt: skip
EMITENTE = {"regime": "1", "inscricao_estadual": "101234562", **ENDERECO}
OPERADORA_DO_APP = {
	"razao_social": "OPERADORA FICTICIA DE DEMONSTRACAO LTDA", "cnpj": completar_cnpj("907310990001"),
	**{c: v for c, v in ENDERECO.items() if c != "codigo_municipio"}, "email": "atendimento-demonstracao@example.com",
	"telefone": "+55 61 0000-0000", "empresa_erp": "Empresa fictícia de demonstração", "contato_tecnico": "Pessoa Ficticia",
}  # fmt: skip
DA_FILA = ("queue", "job_id", "deduplicate", "enqueue_after_commit", "timeout", "now", "at_front")  # do enqueue, não do job


def logins():
	"""Os logins fictícios desta demonstração, para os testes no navegador (front/e2e): `dev/wt bench execute`."""
	_so_no_site_de_teste()
	return {
		"pessoas": PESSOAS, "motorista": MOTORISTA, "cnpjs": CNPJS, "pin": PIN, "senha_desk": SENHA_DESK,
		"admin_cnta": ADMIN_CNTA, "segredo_otp": SEGREDO_OTP, "contador": CONTADOR, "operadora": OPERADORA,
		"novos": NOVOS,
	}  # fmt: skip


def refazer_no_pes():
	"""O autônomo "Não confere" refaz o vínculo no PES (o Simulado) e baixa o arquivo de chaves: os testes do navegador o
	enviam pelo app. Devolve o arquivo em base64."""
	_so_no_site_de_teste()
	cpf, chave = PESSOAS["tac_cpf_nao_confere"]["cpf"], gerar_chaves()
	vinculo_paa.Simulado.vincular(cpf, chave.public_key())
	frappe.db.set_single_value(vinculo_paa.CURSOR, "proxima_leitura", None)
	vinculo_paa.ler_dfedistpaa()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
	return {"arquivo": arquivo_de_chaves(chave)[0]}


def a1_do_novo(qual="tac"):
	"""O A1 fictício de NOVOS[qual], em base64, para os testes do navegador enviarem pelo app."""
	_so_no_site_de_teste()
	novo = NOVOS[qual]
	pfx = gerar_a1(novo["cnpj"], SENHA_A1, razao_social=novo["razao_social"], cpf=novo["cpf"])
	return {"pfx": base64.b64encode(pfx).decode(), "senha": SENHA_A1}


def chaves_da_nff(cpf):
	"""As chaves do CT-e e do MDF-e, como as que a Nota Fiscal Fácil dá a quem emite com o `cpf`."""
	return [dfe.chave("GO", now_datetime(), cpf, modelo, 920, 7, 12345678) for modelo in ("57", "58")]


def so_cpf(fechada=1):
	"""Fecha a CNTA (30/12/2026) e devolve uma Nota pronta de quem só tem CPF, com chaves como as da Nota Fiscal Fácil;
	`fechada=0` reabre. Direto no banco: abrir pela Configuração avisa por e-mail quem deixou o contato."""
	_so_no_site_de_teste()
	frappe.db.set_single_value(adaptadores.CONFIG, {"paa_ativo": 0 if fechada else 1, "nfse_ecpf_ativa": fechada})
	frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
	if not fechada:
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
		return {}
	p = PESSOAS["tac_cpf"]
	nota = _como(SimpleNamespace(usuario=pessoa_do_cpf(p["cpf"], p["email"]).usuario), emissao.salvar, **nota_completa())["name"]
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
	cte, mdfe = chaves_da_nff(p["cpf"])
	return {"nota": nota, "cte": cte, "mdfe": mdfe}


def um_trecho():
	"""Uma Nota pronta de quem a transportadora contratou para o trecho final: sai como redespacho (#57)."""
	_so_no_site_de_teste()
	from rota.emissor.test_emissao import endereco
	from rota.emissor.test_subcontratacao import subcontratada, transportadora

	p = PESSOAS["tac_cnpj"]
	dados = nota_completa(**subcontratada(trecho=1, mdfe_transportadora="Não, eu gerencio a viagem"))
	dados["participantes"].append({**transportadora(), "papel": "Expedidor", **endereco("5201108", "Anápolis", "GO", "75000000")})
	nota = _como(SimpleNamespace(usuario=pessoa_do_cpf(p["cpf"], p["email"]).usuario), emissao.salvar, **dados)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
	return {"nota": nota["name"], "pendencias": nota["pendencias"]}


def encerrar_viagens():
	"""Fecha o MDF-e das viagens abertas para MG e RJ: com ele aberto, a próxima com a mesma placa não sai (MOC do MDF-e, F85).
	A da motorista que usa o app fica: o caminhão dela é só dela, e o Descarreguei é dela. A do caminhão parado do Frete também:
	sem o MDF-e dele, a Viagem não pode seguir, e outro teste conta com ela."""
	_so_no_site_de_teste()
	ficam = {*_nomes("Nota", {"condutor_cpf": PESSOAS["motorista_no_app"]["cpf"]}), *_nomes("Nota", {"veiculo": ["in", _nomes("Veiculo", {"placa": PARADO}) or [""]]})}
	for nota in {*_nomes("Nota", {"destino_uf": ["in", ["MG", "RJ"]]})} - ficam:
		frappe.db.set_value("Documento da Nota", {"parent": nota, "tipo": "MDF-e", "situacao": "Autorizado"}, "situacao", "Encerrado")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
	return {}


def ciot(ativo=1):
	"""Liga ou desliga o CIOT gerado pelo app."""
	_so_no_site_de_teste()
	frappe.db.set_single_value(adaptadores.CONFIG, "ciot_ativo", ativo)
	frappe.clear_document_cache(adaptadores.CONFIG, adaptadores.CONFIG)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
	return {}


def recusar_cte():
	"""A SEFAZ simulada recusa o próximo CT-e."""
	_so_no_site_de_teste()
	adaptadores.escolher_resposta("autorizador_cte", "Rejeição 746")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
	return {}


def semear():
	"""Apaga os dados de demonstração e cria de novo."""
	_so_no_site_de_teste()
	apagar()
	frappe.set_user("Administrator")  # nosemgrep: frappe-setuser  # seed do site de teste (_so_no_site_de_teste), que age como cada pessoa
	_setup_concluido()
	fila = []
	enfileirar, frappe.enqueue = frappe.enqueue, lambda metodo, **kwargs: fila.append((metodo, kwargs))
	try:
		_configurar()
		_desk()
		_operadora()
		frappe.get_doc({"doctype": "Entidade", "nome": ENTIDADE, "convite": frappe.generate_hash(length=12)}).insert()
		tac = _tac_cnpj("tac_cnpj", fila, "DEM1A01")
		atrasado = _tac_cnpj("tac_cnpj_atrasado", fila, "DEM2B02")
		_tacs_cpf(fila)
		frota = _empresa("empresa_frota", "gestor_frota", "operador_frota", ["DEM3C03", "DEM4D04"], fila)
		sem_frota = _empresa("empresa_sem_frota", "gestor_sem_frota", "operador_sem_frota", [], fila)
		for ator in (tac, frota, sem_frota):
			_em_dia(ator)
		_atrasada(atrasado)
		_notas(tac, fila)
		_motoristas(frota, fila)
		_preparada(sem_frota, tac, fila)
		atores = {"tac_cnpj": tac, "tac_cnpj_atrasado": atrasado, "gestor_frota": frota, "gestor_sem_frota": sem_frota}
	finally:
		frappe.enqueue = enfileirar
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser  # seed do site de teste (_so_no_site_de_teste), que age como cada pessoa
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição
	return atores  # com o aparelho já registrado de cada um: o seed do Frete assina como eles


def apagar():
	"""Apaga o que `semear` criou, achado pelos CPFs, CNPJs e e-mails fictícios deste arquivo."""
	_so_no_site_de_teste()
	cpfs = [p["cpf"] for p in PESSOAS.values()] + [MOTORISTA["cpf"]] + [n["cpf"] for n in NOVOS.values()]  # entram no navegador
	cnpjs = [*CNPJS.values(), *(n["cnpj"] for n in NOVOS.values() if n.get("cnpj"))]
	pessoas = _nomes("Pessoa", {"cpf": ["in", cpfs]})
	usuarios = _nomes("Pessoa", {"cpf": ["in", cpfs]}, "usuario")
	caminhoneiros = _nomes("Caminhoneiro", {"pessoa": ["in", pessoas]})
	emitentes = list(
		{*_nomes("Emitente", {"pessoa": ["in", pessoas]}), *_nomes("Emitente", {"cnpj": ["in", cnpjs]})}
	)
	empresas = _nomes("Empresa", {"emitente": ["in", emitentes]})
	notas = list({
		*_nomes("Nota", {"emitente": ["in", emitentes]}), *_nomes("Nota", {"caminhoneiro": ["in", caminhoneiros]}),
		*_nomes("Nota", {"empresa": ["in", empresas]}),
	})  # fmt: skip
	certificados = _nomes("Certificado", {"emitente": ["in", emitentes]})
	vinculos = _nomes("Vinculo PAA", {"cpf": ["in", cpfs]})
	assinaturas = _nomes("Assinatura", {"cnpj": ["in", cnpjs]})
	no_asaas = _nomes("Assinatura", {"name": ["in", assinaturas]}, "asaas_assinatura")
	emails = [p["email"] for p in PESSOAS.values()] + [MOTORISTA["email"], *(n["email"] for n in NOVOS.values()), ADMIN_CNTA, CONTADOR, OPERADORA]

	frappe.db.delete("Envio Simulado", {"chave": ["in", _nomes("Documento da Nota", {"parent": ["in", notas]}, "chave")]})
	for tabela in (
		"Documento da Nota", "Evento da Nota", "NF-e da Nota", "Participante da Nota", "Reboque da Nota",
		"Entrega da Nota", "Parcela da Nota", "MDF-e da Transportadora",
	):  # fmt: skip
		frappe.db.delete(tabela, {"parent": ["in", notas]})
	frappe.db.delete("Nota", {"name": ["in", notas]})
	ciots = _nomes("CIOT da Viagem", {"empresa": ["in", empresas]})
	for tabela in ("Reboque da Nota", "Parcela da Nota"):
		frappe.db.delete(tabela, {"parent": ["in", ciots]})
	frappe.db.delete("CIOT da Viagem", {"name": ["in", ciots]})
	for doctype in ("Veiculo", "Motorista", "Membro da Empresa", "Apolice"):
		frappe.db.delete(doctype, {"empresa": ["in", empresas]})
	frappe.db.delete("Membro da Empresa", {"cpf": ["in", cpfs]})
	frappe.db.delete("Codigo de Acesso", {"cpf": ["in", cpfs]})  # senão o limite por hora (entrar.py) passa de uma rodada do e2e à outra
	frappe.db.delete("Empresa", {"name": ["in", empresas]})
	for doctype in ("Veiculo", "Apolice"):
		frappe.db.delete(doctype, {"caminhoneiro": ["in", caminhoneiros]})
	frappe.db.delete("Caminhoneiro", {"name": ["in", caminhoneiros]})
	frappe.db.delete("Evento Asaas", {"assinatura": ["in", no_asaas]})
	frappe.db.delete("Cobranca da Assinatura", {"parent": ["in", assinaturas]})
	frappe.db.delete("Assinatura", {"name": ["in", assinaturas]})
	frappe.db.delete("Suspensao do Emitente", {"emitente": ["in", emitentes]})
	frappe.db.delete("Chave do Contador", {"acesso": ["in", _nomes("Acesso do Contador", {"emitente": ["in", emitentes]})]})
	frappe.db.delete("Acesso do Contador", {"emitente": ["in", emitentes]})
	for doctype, nomes in (("Certificado", certificados), ("Vinculo PAA", vinculos), ("Pessoa", pessoas)):
		frappe.db.delete("__Auth", {"doctype": doctype, "name": ["in", nomes]})  # o envelope, as chaves e o PIN
		frappe.db.delete(doctype, {"name": ["in", nomes]})
	frappe.db.delete("Vinculo Simulado", {"cpf": ["in", cpfs]})
	frappe.db.delete("Espelho PAA", {"name": ["in", cpfs]})
	frappe.db.delete("Emitente", {"name": ["in", emitentes]})
	frappe.db.delete("Aparelho", {"pessoa": ["in", pessoas]})
	frappe.db.delete("Codigo de Acesso", {"cpf": ["in", cpfs]})
	frappe.db.delete("E-mail Simulado", {"destino": ["in", emails]})
	frappe.db.delete("WhatsApp Simulado", {"numero": MOTORISTA["celular"]})
	frappe.db.delete("User Permission", {"user": ["in", usuarios]})
	for usuario in [u for u in usuarios if u] + [ADMIN_CNTA, CONTADOR, OPERADORA]:
		if frappe.db.exists("User", usuario):
			frappe.delete_doc("User", usuario, force=True)
	frappe.db.delete("Entidade", {"name": ENTIDADE})
	if frappe.db.get_single_value("Operadora do App", "cnpj") == OPERADORA_DO_APP["cnpj"]:  # só a fictícia daqui
		frappe.db.delete("Singles", {"doctype": "Operadora do App"})
		frappe.clear_document_cache("Operadora do App", "Operadora do App")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit  # comando de terminal, não requisição


def _so_no_site_de_teste():
	ambiente = adaptadores.ambiente()
	if ambiente != "Simulado":
		frappe.throw(_("Os dados de demonstração só entram no ambiente Simulado. Este site está em {0}.").format(ambiente))
	if frappe.db.get_single_value(adaptadores.CONFIG, "asaas_chave"):
		frappe.throw(_("Apague antes a chave de API do Asaas: com ela, os planos de demonstração iriam para o Asaas de testes."))
	if not (frappe.conf.developer_mode and frappe.conf.allow_tests):
		frappe.throw(_("Os dados de demonstração só entram em site de teste, com developer_mode e allow_tests ligados."))


def _nomes(doctype, filtros, campo="name"):
	return frappe.db.get_values(doctype, filtros, campo, pluck=True)


def _configurar():
	config = frappe.get_doc(adaptadores.CONFIG)
	fixos = {**PRECOS, **CNTA}
	config.update({"paa_ativo": 1, "cobranca_ativa": 1, **{c: config.get(c) or v for c, v in fixos.items()}})
	config.save()
	if not config.cnta_a1_cnpj:  # o e-CNPJ fictício da CNTA, para o autônomo emitir pelo PAA
		pfx = gerar_a1(config.cnta_cnpj, SENHA_A1, razao_social=config.cnta_razao_social, cpf=PESSOAS["tac_cpf"]["cpf"])
		enviar_a1("cnta", base64.b64encode(pfx).decode(), SENHA_A1)


def _operadora():
	doc = frappe.get_doc("Operadora do App")
	if all((doc.get(c) or v) == v for c, v in OPERADORA_DO_APP.items()):  # a empresa de verdade, já preenchida, fica
		doc.update(OPERADORA_DO_APP).save()
	frappe.db.set_value("User", OPERADORA, "default_workspace", visao_geral.WORKSPACE)  # a Visão geral abre o Desk


def _setup_concluido():
	"""Sem o setup wizard concluído, o Desk manda todo usuário do seed para /desk/setup-wizard (e só o Administrator entra)."""
	if not frappe.is_setup_complete():
		setup_complete({"language": "Português (Brasil)", "country": "Brazil", "timezone": "America/Sao_Paulo", "currency": "BRL"})


def _desk():
	for email, nome, papel in (
		(ADMIN_CNTA, "Admin da CNTA", "Admin da CNTA"), (CONTADOR, "Contador da plataforma", "Contador"),
		(OPERADORA, "Operadora do app", "System Manager"),
	):  # fmt: skip
		frappe.get_doc({
			"doctype": "User", "email": email, "first_name": nome, "send_welcome_email": 0,
			"new_password": SENHA_DESK, "roles": [{"role": papel}], "language": "pt-BR",
		}).insert()  # fmt: skip
	frappe.db.set_single_value("System Settings", "language", "pt-BR")  # o Desk em português para todos
	# Como o Frappe grava ao configurar o app autenticador: o login pede o código sem mandar o QR Code por e-mail.
	set_default(ADMIN_CNTA + "_otpsecret", encrypt(SEGREDO_OTP))
	set_default(ADMIN_CNTA + "_otplogin", 1)


# --- como a pessoa logada, pelos caminhos do app ---


def _como(ator, funcao, *args, **kwargs):
	frappe.set_user(ator.usuario)  # nosemgrep: frappe-setuser  # seed do site de teste (_so_no_site_de_teste), que age como cada pessoa
	frappe.session.data.creation = now()  # acabou de entrar com o código do e-mail
	try:
		return funcao(*args, **kwargs)
	finally:
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser  # seed do site de teste (_so_no_site_de_teste), que age como cada pessoa


def _trabalhar(ator, fila):
	"""O que o worker RQ faria: cada job, depois do commit, com o usuário de quem pediu."""
	while fila:
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # o job roda depois do commit da requisição
		metodo, kwargs = fila.pop(0)
		metodo = frappe.get_attr(metodo) if isinstance(metodo, str) else metodo
		_como(ator, metodo, **{c: v for c, v in kwargs.items() if c not in DA_FILA})
	frappe.db.commit()  # nosemgrep


def _assinado(ator, acao, nota, funcao, *args):
	"""A ação assinada pelo aparelho registrado, como o app faz."""

	def assinar():
		desafio = aparelho.desafio()["desafio"]
		return funcao(nota, *args, ator.navegador.assinar(desafio, acao, nota))

	return _como(ator, assinar)


def _pessoa_logada(chave):
	"""A Pessoa e o User que o primeiro login cria (CPF e código), e o aparelho dela."""
	p = PESSOAS.get(chave) or NOVOS[chave]
	pessoa = pessoa_do_cpf(p["cpf"], p["email"])
	ator = SimpleNamespace(**p, chave=chave, usuario=pessoa.usuario, navegador=Navegador())
	if termos := _como(ator, texto_legal.falta_aceitar):
		_como(ator, texto_legal.aceitar, versao=termos["versao"])
	return ator


def _caminhoneiro(ator, caminho):
	_como(
		ator, cadastro.salvar_caminhoneiro,
		caminho=caminho, nome=ator.nome, celular="61999990000", rntrc="12345678", entidade_origem=ENTIDADE, entidade_aceite=1,
	)  # fmt: skip


def _a1(ator, cnpj, razao_social):
	pfx = base64.b64encode(gerar_a1(cnpj, SENHA_A1, razao_social=razao_social, cpf=ator.cpf)).decode()
	_como(ator, certificado.enviar, pfx, SENHA_A1, ator.navegador.publica(), aceite_do_termo=True)
	_como(ator, certificado.salvar_emitente, **EMITENTE)


def _tac_cnpj(chave, fila, placa):
	ator = _pessoa_logada(chave)
	_caminhoneiro(ator, adaptadores.CERTIFICADO_PROPRIO)
	_como(
		ator, cadastro.salvar_veiculo,
		tipo="Tração", placa=placa, tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
	)  # fmt: skip
	_a1(ator, CNPJS[chave], f"{ator.nome} TRANSPORTES")
	ator.placa = placa
	_trabalhar(ator, fila)
	return ator


def _tacs_cpf(fila):
	"""Um autônomo em cada situação do Vínculo com o PAA. O PES (SVRS) é o simulador, lido pelo job do feed."""

	def enviar(ator, chave):
		_como(ator, vinculo_paa.enviar, arquivo_de_chaves(chave)[0], ator.navegador.publica())

	def pes(ator, chave, cod_sit="1"):
		vinculo_paa.Simulado.vincular(ator.cpf, chave.public_key(), cod_sit=cod_sit)
		frappe.db.set_single_value(vinculo_paa.CURSOR, "proxima_leitura", None)  # o minuto do agendador
		vinculo_paa.ler_dfedistpaa()

	atores = {}
	for chave in ("tac_cpf", "tac_cpf_conferindo", "tac_cpf_nao_confere", "tac_cpf_desfeito"):
		atores[chave] = _pessoa_logada(chave)
		_caminhoneiro(atores[chave], adaptadores.CNTA)
	ativo, primeira, nova = atores["tac_cpf"], gerar_chaves(), gerar_chaves()
	pes(ativo, primeira)
	enviar(ativo, primeira)
	pes(ativo, nova)  # refez o vínculo no PES: o primeiro fica Substituído
	enviar(ativo, nova)
	_como(ativo, certificado.salvar_emitente, **ENDERECO)
	nao_confere, chave = atores["tac_cpf_nao_confere"], gerar_chaves()
	enviar(nao_confere, chave)
	pes(nao_confere, gerar_chaves())  # a SVRS tem outra chave para este CPF
	desfeito, chave = atores["tac_cpf_desfeito"], gerar_chaves()
	pes(desfeito, chave)
	enviar(desfeito, chave)
	pes(desfeito, chave, cod_sit="2")
	enviar(atores["tac_cpf_conferindo"], gerar_chaves())  # o PES ainda não mandou este CPF no feed
	_trabalhar(ativo, fila)
	# Uma Nota autorizada pelo PAA, para o Painel da CNTA ter o que contar.
	_como(
		ativo, cadastro.salvar_veiculo,
		tipo="Tração", placa="DEM5E05", tara=9000, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
	)  # fmt: skip
	nota = _como(ativo, emissao.salvar, **nota_completa())["name"]
	_assinado(ativo, "Emitir", nota, emissao.emitir_assinado)
	_trabalhar(ativo, fila)


def _empresa(chave, chave_gestor, chave_operador, placas, fila):
	"""A Empresa do A1 do Gestor, com a frota (ou sem) e um Operador que aceitou o convite."""
	gestor = _pessoa_logada(chave_gestor)
	_a1(gestor, CNPJS[chave], "TRANSPORTADORA EXEMPLO DEMONSTRACAO LTDA" if placas else "FABRICA LIMA DEMONSTRACAO LTDA")
	_como(gestor, empresa.criar)
	_como(
		gestor, empresa.salvar,
		rntrc="87654321", pix="frota@exemplo.com", seguradora="SEGURADORA FICTICIA", seguradora_cnpj="55666777000181", apolice="APOL-DEMO",
	)  # fmt: skip
	for placa in placas:
		_como(
			gestor, empresa.salvar_veiculo,
			tipo="Tração", placa=placa, tara=9000, eixos=3, tp_rod="01", tp_car="02", uf="GO", proprietario_sou_eu=1,
		)  # fmt: skip
	if placas:
		_como(gestor, empresa.salvar_motorista, nome="JOAO MOTORISTA DEMONSTRACAO", **MOTORISTA)
	operador = _pessoa_logada(chave_operador)
	_como(gestor, empresa.convidar, operador.cpf, operador.email, "Operador", 0)
	convite = _como(operador, empresa.convites)[0]
	_como(operador, empresa.aceitar, convite["name"], entrar.codigo_do_convite(operador.cpf, operador.email, convite["name"]), operador.navegador.publica())
	_trabalhar(gestor, fila)
	return gestor


def _motoristas(gestor, fila):
	"""Os outros dois da frota: uma usa o app, com uma viagem encerrada e outra na estrada; um ainda não foi convidado. O
	terceiro, JOAO, recebe só os PDFs."""
	dirige, fora = _pessoa_logada("motorista_no_app"), _pessoa_logada("motorista_sem_convite")
	for p in (dirige, fora):
		_como(gestor, empresa.salvar_motorista, nome=p.nome, cpf=p.cpf, email=p.email)
	cadastro_dela = frappe.db.get_value("Motorista", {"cpf": dirige.cpf})
	_como(gestor, empresa.convidar_motorista, cadastro_dela)
	_como(dirige, empresa.aceitar, cadastro_dela, entrar.codigo_do_convite(dirige.cpf, dirige.email, cadastro_dela), dirige.navegador.publica())
	veiculo = frappe.db.get_value("Veiculo", {"placa": "DEM4D04"})
	for descarregou in (True, False):
		nota = _como(gestor, emissao.salvar, **nota_completa(veiculo=veiculo, motorista=cadastro_dela))["name"]
		_assinado(gestor, "Emitir", nota, emissao.emitir_assinado)
		_trabalhar(gestor, fila)
		if descarregou:
			_assinado(dirige, "Encerrar", nota, lambda n, assinatura: viagens.encerrar_assinado(n, None, assinatura))
			_trabalhar(dirige, fila)


def _em_dia(ator):
	_como(ator, plano.assinar, "Mensal")
	plano.simular_pagamento(frappe.db.get_value("Assinatura", {"cnpj": CNPJS[_cnpj_de(ator)]}))


def _atrasada(ator):
	"""Assinada e com a mensalidade vencida há 10 dias: passou dos 7 de prazo, não emite."""
	_como(ator, plano.assinar, "Mensal")
	a = frappe.get_doc("Assinatura", {"cnpj": CNPJS[_cnpj_de(ator)]})
	cobranca = a.cobrancas[0]
	plano.processar_evento({
		"id": f"evt_demonstracao_{frappe.generate_hash(length=10)}", "event": "PAYMENT_OVERDUE",
		"payment": {
			"id": cobranca.cobranca, "subscription": a.asaas_assinatura, "status": "OVERDUE",
			"dueDate": str(add_days(getdate(), -10)), "value": cobranca.valor, "invoiceUrl": cobranca.link,
		},
	})  # fmt: skip
	frappe.db.commit()  # nosemgrep


def _cnpj_de(ator):
	return {"gestor_frota": "empresa_frota", "gestor_sem_frota": "empresa_sem_frota"}.get(ator.chave, ator.chave)


def _notas(ator, fila):
	"""Uma Nota do caminhoneiro com CNPJ em cada situação, pelo Simulado dos autorizadores."""

	def nota(**mudancas):
		return _como(ator, emissao.salvar, **nota_completa(**mudancas))["name"]

	def emitir(nome, resposta=None):
		if resposta:
			adaptadores.escolher_resposta("autorizador_cte", resposta)  # a próxima resposta, como no Desk
		_assinado(ator, "Emitir", nome, emissao.emitir_assinado)
		_trabalhar(ator, fila)
		return nome

	def evento(nome, acao, **dados):
		_assinado(ator, acao, nome, lambda n, assinatura: eventos.pedir_assinado(n, acao, dados, assinatura))
		_trabalhar(ator, fila)

	# Criadas na ordem em que a lista mostra e emitidas na ordem que a SEFAZ aceita: um MDF-e aberto por placa e estado.
	nota(participantes=[])  # Rascunho: falta quem envia e quem recebe
	nota()  # Pronta para emitir
	autorizada = nota()
	em_duas_coletas = nota(**goiania_e_depois_anapolis_para_campinas(), destino_cod_mun="3509502", destino_municipio="Campinas", destino_uf="SP")
	so_cte, rejeitada, cancelada, encerrada, emitindo = nota(averbacao=""), nota(), nota(), nota(), nota()
	emitir(so_cte)  # Só CT-e autorizado: o MDF-e espera a averbação
	emitir(rejeitada, "Rejeição 746")
	evento(emitir(cancelada), "Cancelar", justificativa="Frete desfeito pelo contratante antes da viagem")
	evento(emitir(encerrada), "Encerrar")
	emitir(emitindo, "Fora do ar")  # a SVRS não respondeu nem à consulta; espera o reenvio
	adaptadores.escolher_resposta("autorizador_cte", "Autorizar")  # fora do ar vale até trocar: volta ao normal
	emitir(autorizada)
	emitir(em_duas_coletas)  # Autorizada na coleta de Goiânia; falta a de Anápolis, que sai no toque em Coletei (#57)


def _preparada(gestor, tac, fila):
	"""A Empresa sem frota prepara a Nota para o caminhoneiro com CNPJ e manda o link (Enviada)."""
	dados = nota_completa(tac_documento=CNPJS[tac.chave], tac_email=tac.email, ciot_placa=tac.placa)
	nome = _como(gestor, emissao.salvar, **dados)["name"]
	_como(gestor, preparada.enviar, nome)
	_trabalhar(gestor, fila)
