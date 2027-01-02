"""A Viagem (#100): o Caminhoneiro registra Cheguei e Liberado em cada Parada, com foto ao vivo, posição e hora.

A Viagem nasce com o Frete Contratado (`contratacao._contratar`), Atribuída quando quem dirige é o próprio Caminhoneiro;
nos outros casos, a atribuição e o aceite do Motorista ficam em `rota.frete.atribuicao` (#112).
Sem o CIOT ela não sai para a coleta. A falta do Vale-Pedágio não impede registrar a chegada: a prova da espera fica, a
Empresa é avisada na hora e a tela diz para não carregar.

O servidor não confia na conta do aparelho: a distância e o raio são daqui, o hash da foto é refeito, e a hora é a do
servidor ou a de `hora.reconstruir`. O registro repetido (mesmo `id_local`, ou a mesma Parada de novo) conta uma vez.

O caminhão só é liberado na entrega com o comprovante (#102): o canhoto fotografado aqui, ou a confirmação do Recebedor
(`recebedor.confirmar`). Com a última Parada liberada, o Frete conclui.
"""

import base64
import hashlib
import hmac
import io
import re

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime
from PIL import Image

from rota.emissor import por_referencia
from rota.frete import atribuicao, carga as cargas, carga_recusada, ciot, complementar, contratacao, contratado, dividida, divisao, empresa_de_teste, estadia, fiscalizacao, hora as horas, interrupcao, nota as notas, papel, ponto, recebedor, repassado, repasse
from rota.frete.contratacao import _avisar, _gravar, _rota, _travado, _travar, faltam
from rota.frete.doctype.viagem.viagem import ENCERRADAS
from rota.nucleo import auditoria, formatos, municipios, papel_ativo
from rota.nucleo.doctype.pessoa.pessoa import logada

DOCTYPE = "Viagem"
REGISTRO = "Registro da Parada"
RAIO = 500  # metros, até a equipe mudar em Parâmetros do Frete
SAIDA_VAGA = 5000  # metros de erro: acima disso a saída para a coleta não serve à conta dos km
FOTO_MAXIMA = 6 * 1024 * 1024  # bytes: a foto já sai reduzida do aparelho
# De onde a Viagem pode chegar a cada Parada. À entrega, só depois do "Iniciar trajeto", com os documentos (#101).
# A outra coleta, na mesma cidade, sai do "Carregado"; em outra, do "Em trânsito", já com os documentos do que está a bordo (#115).
CHEGA_DE = {"Coleta": ("Atribuída", "A caminho da coleta", "Carregado", "Em trânsito"), "Entrega": ("Em trânsito",)}
RELOGIO_MUDADO = "Relógio do aparelho não conferido"
SEM_POSICAO, SEM_LOCAL = "Sem localização", "Local da Parada sem confirmação"  # com um deles, não há distância
SEM_DOCUMENTO = "O caminhão só segue com o CT-e e o MDF-e autorizados, ou com a NFS-e quando o frete é dentro da cidade. Abra a Nota, confira e emita. Se a SEFAZ estiver fora do ar, espere: o app avisa quando autorizar."
COMPROVANTE = ("Canhoto", "Confirmação")
FALTA_O_COMPROVANTE = "Falta o comprovante da entrega. Fotografe o canhoto assinado, ou peça a quem recebeu para confirmar no app. Se ninguém assina, abra uma Ocorrência nesta Parada e conte por quê."
FALTA_O_CIOT = "O CIOT deste Frete ainda não foi registrado. Sem ele o caminhão não sai para a coleta. {0}"


# --- os dois lados ---


@frappe.whitelist(methods=["POST"])
def abrir(frete: str | None = None):
	"""A Viagem do `frete`, para os dois lados e quem dirige. Sem `frete`, a que a pessoa está dirigindo, ou a próxima.

	`agora` é a hora do servidor: o aparelho guarda, e com ela o registro feito sem sinal tem de onde contar.
	"""
	eu = papel.ativo_ou_motorista()
	nome = None if frete else _a_de_agora()
	v = do_frete(frete) if frete else nome and frappe.get_doc(DOCTYPE, nome)
	if v and not atribuicao.dirige_agora(v) and not frappe.has_permission(DOCTYPE, "read", v):
		papel.recusar()
	return {"agora": str(now_datetime()), "viagem": _visao(v, eu) if v else None}


def do_frete(frete):
	"""A Viagem deste Frete; sem ela, só quem pode ler o Frete fica sabendo que ele existe."""
	papel.ativo_ou_motorista()  # antes de procurar: a recusa de quem não tem cadastro não diz se o Frete existe
	nome = frappe.db.get_value(DOCTYPE, {"frete": frete})
	if not nome:
		papel.abrir(contratacao.DOCTYPE, frete)
		frappe.throw(_("Este Frete ainda não tem Viagem."))
	return frappe.get_doc(DOCTYPE, nome)


@frappe.whitelist(methods=["GET"])
def foto(registro: str):
	"""A foto do registro, só para os dois lados do Frete e quem dirige."""
	papel.ativo_ou_motorista()
	doc = papel.achar(REGISTRO, registro) or papel.recusar()
	v = frappe.get_doc(DOCTYPE, doc.viagem)
	if not atribuicao.dirige_agora(v) and not _do_embarcador(v, doc.parada) and not frappe.has_permission(REGISTRO, "read", doc):
		papel.recusar()
	mostrar_foto(doc)


def mostrar_foto(doc):
	"""Os bytes da prova, no lugar do JSON. Quem chama já conferiu quem pede."""
	arquivo = frappe.get_doc("File", {"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "attached_to_field": "foto"})
	frappe.local.response.update({"type": "download", "display_content_as": "inline", "filename": arquivo.file_name, "filecontent": arquivo.get_content()})


def _do_embarcador(v, parada=None):
	"""True se quem está logado é a Empresa do Frete pai (#114): ela vê os registros de quem leva a Carga dela e, de quem saiu no
	caminho (#110), os da `parada` que ele deixou feita."""
	eu, pai = papel.ativo_ou_motorista(), repassado.pai_de(v.frete)
	if not pai or not eu.empresa or frappe.db.get_value("Frete", pai, "contratante") != eu.empresa:
		return False
	filho = repassado.viagem_do_filho(frappe._dict(frete=pai))
	if filho and filho.name == v.name:
		return True
	return bool(parada) and any((d.name, q.parada) == (v.name, parada) for _p, d, q in repassado.onde_se_fez(frappe.get_doc(DOCTYPE, {"frete": pai}), filho))


# --- quem dirige ---


@frappe.whitelist(methods=["POST"])
def sair(viagem: str, posicao: dict | str | None = None, municipio: str | None = None, uf: str | None = None):
	"""Atribuída vira "A caminho da coleta", com o CIOT registrado. `posicao`: de onde o caminhão sai, que só serve à conta de quem
	cancela antes da estrada (`cancelamento.conta_do_vazio`). A Empresa não vê o ponto. Sem posição que sirva, vale a cidade que
	quem dirige informa, e essa a Empresa vê."""
	v, eu = _de_quem_dirige(viagem)
	cidade = municipios.codigo(municipio, uf) if municipio else None
	v = _travado(_sair, v.name, cargas.chave(v), _cpf(v), _posicao(frappe.parse_json(posicao)), cidade)
	return {"agora": str(now_datetime()), "viagem": _visao(v, eu)}


def _sair(viagem, carga, cpf, posicao, cidade):
	_travar(carga, cpf)
	v = frappe.get_doc(DOCTYPE, viagem)
	if v.situacao == "Atribuída":
		_partir(v, now_datetime())
		serve = posicao and not posicao.simulada and posicao.precisao <= SAIDA_VAGA
		v.saida_cod_mun = None if serve else cidade
		_gravar(v)
		if serve:
			_guardar_a_saida(v, posicao)
	elif v.situacao in ENCERRADAS:
		frappe.throw(_("Esta Viagem já terminou."))
	return v


@frappe.whitelist(methods=["POST"])
def registrar(
	viagem: str, parada: str, tipo: str, foto: str, foto_hash: str, id_local: str, relogios: dict | str, posicao: dict | str | None = None,
	nome: str | None = None, cpf_inicio: str | None = None,
):  # fmt: skip
	"""Cheguei (Chegada), Liberado (Saída) ou o Canhoto da entrega, com o `nome` de quem recebeu e os 3 primeiros
	números do CPF dele. `foto` em base64, com o SHA-256 que o aparelho calculou.

	Pode chegar horas depois, e mais de uma vez: a hora sai dos `relogios`, e o `id_local` repetido devolve o que já está.
	"""
	recebido = now_datetime()
	v, eu = _de_quem_dirige(viagem)
	if tipo not in ("Chegada", "Saída", "Canhoto"):
		frappe.throw(_("Registro inválido."))
	dados = frappe._dict(
		parada=parada, tipo=tipo, id_local=id_local, recebido_em=recebido, imagem=_imagem(foto, foto_hash),
		relogios=frappe.parse_json(relogios), posicao=_posicao(frappe.parse_json(posicao)),
		**(_de_quem_recebeu(nome, cpf_inicio) if tipo == "Canhoto" else {}),
	)  # fmt: skip
	v, novo = _travado(_registrar, v.name, cargas.chave(v), _cpf(v), dados)
	if novo and tipo != "Canhoto":
		_avisar_a_empresa(v, novo)
		if tipo == "Saída":
			estadia.avisar(v, parada)
			complementar.preparar_as_do(v.frete)
		if tipo == "Chegada" and v.situacao == "Na entrega":
			recebedor.avisar(v, chegou=parada)
		if v.situacao == "Entregue":
			ciot.pedir_o_encerramento(frappe.get_doc("Frete", dividida.do_ciot(frappe._dict(name=v.frete))))
		if v.situacao == "Na coleta":
			notas.avisar_na_chegada(frappe.get_doc("Frete", v.frete), cargas.do_frete(cargas.chave(v)))
	if v.situacao == "Carregado":
		notas.montar_se_der(v.frete)  # fora da transação do registro: se a Nota falhar, a prova fica
		v.reload()
	return {"agora": str(now_datetime()), "viagem": _visao(v, eu)}


def _registrar(viagem, carga, cpf, dados):
	_travar(carga, cpf)
	v = frappe.get_doc(DOCTYPE, viagem)
	if frappe.db.exists(REGISTRO, {"id_local": dados.id_local, "viagem": viagem}):
		return v, None
	linha = next((p for p in v.paradas if p.parada == dados.parada), None)
	if not linha:
		frappe.throw(_("Esta Parada não é desta Viagem."))
	if linha.saiu_em or (linha.chegou_em and dados.tipo == "Chegada") or (dados.tipo == "Canhoto" and _comprovantes(v, linha, "Canhoto")):
		return v, None  # já registrada: vale a primeira que chegou aqui
	_na_ordem(v, linha, dados.tipo)
	h = hora_do_registro(v, dados.recebido_em, dados.relogios)
	if v.situacao == "Atribuída":
		_partir(v, h.hora)
	r = _novo_registro(v, dados, h, _local(carga, dados.parada))
	if dados.tipo != "Canhoto":
		_mudar(v, linha, dados.tipo, h.hora)
		_gravar(v)
	if dados.tipo == "Saída":
		estadia.medir(v, linha, r)
	if v.situacao == "Entregue":
		concluir(v)
	auditoria.registrar(
		{"Chegada": "Check-in na {0}", "Saída": "Check-out na {0}", "Canhoto": "Canhoto da {0}"}[dados.tipo].format(linha.tipo.lower()),
		{"hora": str(r.hora), "offline": r.offline, "distancia_m": r.distancia_m, "motivos": r.motivos}, documento=r,
	)  # fmt: skip
	return v, r


def hora_do_registro(v, recebido, relogios, *antes):
	"""A Hora, nunca antes do último fato da Viagem que o servidor já conhecia (nem dos de `antes`)."""
	antes = [*antes, frappe.db.get_value("Frete", v.frete, "contratado_em"), v.iniciada_em, v.trajeto_em, *(q for p in v.paradas for q in (p.chegou_em, p.saiu_em))]
	try:
		return horas.reconstruir(recebido, max(get_datetime(q) for q in antes if q), relogios)
	except ValueError:
		frappe.throw(_("O registro chegou incompleto. Tente de novo."))


@frappe.whitelist(methods=["POST"])
def iniciar_trajeto(viagem: str, relogios: dict | str | None = None, id_local: str | None = None):
	"""Carregado vira "Em trânsito", com tudo informado no Frete e os documentos autorizados. De novo, não muda nada.

	Feito sem sinal, chega depois com os `relogios`, na ordem dos registros. `id_local` vem da fila do aparelho e não faz
	falta aqui: a situação da Viagem já impede contar duas vezes.
	"""
	recebido = now_datetime()
	v, eu = _de_quem_dirige(viagem)
	v = _travado(_iniciar_trajeto, v.name, cargas.chave(v), _cpf(v), recebido, frappe.parse_json(relogios))
	recebedor.avisar(v)  # o link ao destinatário (#102); o que já saiu não sai de novo
	if (o := dividida.outra_viagem(v, andando=True)) and o.situacao == "Em trânsito":  # as duas cargas saíram juntas (#117)
		recebedor.avisar(o)
	return {"agora": str(now_datetime()), "viagem": _visao(v, eu)}


def _iniciar_trajeto(viagem, carga, cpf, recebido, relogios):
	_travar(carga, cpf)
	v = frappe.get_doc(DOCTYPE, viagem)
	if v.trajeto_em and v.situacao != "Carregado":
		return v
	if v.situacao != "Carregado":
		frappe.throw(_("O trajeto começa depois do Liberado na coleta. A Viagem está em \"{0}\".").format(v.situacao))
	f, externo = frappe.get_doc("Frete", v.frete), not v.carga  # sem documento o app só lembra (#107)
	if f.situacao == "Cancelamento pendente":
		frappe.throw(_("Este Frete está com o cancelamento pendente. O trajeto só começa se ele for desfeito."))
	if not externo and (falta := faltam(f)):
		frappe.throw(_("Falta {0} deste Frete. Fale com a Empresa que contratou.").format(" e ".join(falta)))
	juntas = [x for x in (v, dividida.outra_viagem(v, andando=True)) if x and x.situacao == "Carregado"]  # as duas cargas do caminhão (#117)
	if any(frappe.db.get_value("Frete", x.frete, "situacao") == "Cancelamento pendente" for x in juntas):
		frappe.throw(_("A outra carga deste caminhão está com o cancelamento pendente. Espere ele terminar para seguir."))
	lados = [x for x in (*juntas, repassado.outra_viagem(v)) if x]  # o repasse (#114) só sai com os documentos dos dois
	autorizada = all(notas.documentos(x) for x in lados) and all(por_referencia.iniciar_viagem(r) for x in lados for r in notas.por_sair(x))
	if not autorizada and not externo:
		frappe.throw(repasse.falta_encerrar(v) or _(SEM_DOCUMENTO))
	quando = recebido
	if relogios:
		try:
			quando = horas.reconstruir(recebido, max(get_datetime(p.saiu_em) for p in v.paradas if p.saiu_em), relogios).hora
		except ValueError:
			frappe.throw(_("O registro chegou incompleto. Tente de novo."))
	for x in juntas:
		notas._retratar(x)
		x.update({"situacao": "Em trânsito", "trajeto_em": x.trajeto_em or quando, "documentos_autorizados": int(autorizada)})
		_gravar(x)
		auditoria.registrar("Trajeto iniciado", {"hora": str(quando), "nota": x.nota_referencia}, documento=x)
	return v


# --- as regras ---


def concluir(v, parcial=False):
	"""Viagem Entregue, com os documentos (sem eles não há trajeto) e o comprovante de cada entrega: o Frete conclui, uma
	vez só. Quem chama já travou a Carga. Com o cancelamento pendente não conclui: quem recusar o pedido chama isto.
	`parcial`: a Empresa encerrou no caminho a Viagem que parou, e as entregas que faltam não acontecem (#109)."""
	f, filho = frappe.get_doc("Frete", v.frete), repassado.viagem_do_filho(v)
	feita = filho or v  # o pai conclui quando o filho conclui (#114)
	entregue = v.situacao == "Entregue" and v.trajeto_em and (parcial or all(_provada(feita, p) for p in feita.paradas if p.tipo == "Entrega"))
	if f.situacao != "Em execução" or not entregue or (filho and frappe.db.get_value("Frete", filho.frete, "situacao") != "Concluído"):
		return
	f.update({"situacao": "Concluído", "concluido_em": now_datetime()})
	if f.carga and not dividida.largar_o_ciot(f, v):  # o do externo (#107) é de quem contratou, que encerra fora do app
		ciot.a_encerrar(f)
	_gravar(f)
	auditoria.registrar("Frete concluído", {"viagem": v.name, "entregue_em": str(v.entregue_em), "parcial": parcial}, documento=f)
	if not parcial and (pai := repassado.pai_de(f.name)):  # terminou no caminho: o Frete do pai continua, com outro caminhão (#110)
		concluir(frappe.get_doc(DOCTYPE, {"frete": pai}))


def _comprovantes(v, linha, *tipos):
	filtros = {"viagem": v.name, "parada": linha.parada, "tipo": ["in", tipos or COMPROVANTE]}
	return frappe.db.get_values(REGISTRO, filtros, ["name", "tipo", "ressalva"], as_dict=True)


def _provada(v, linha):
	"""A entrega tem comprovante, ou a Ocorrência que conta por que ele falta (#109)."""
	if linha.saiu_em and not frappe.db.exists(REGISTRO, {"viagem": v.name, "parada": linha.parada, "tipo": "Saída"}):
		return True  # entregue pelo caminhão que terminou no caminho, com o comprovante na Viagem dele (#115)
	return bool(_comprovantes(v, linha)) or carga_recusada.ninguem_recebeu(v, linha) or interrupcao.no_lugar_do_comprovante(v, linha)


def _na_ordem(v, linha, tipo):
	aberta = next((p for p in v.paradas if p.situacao in ("Pendente", "Chegou")), None)
	if tipo != "Chegada" and not linha.chegou_em:
		frappe.throw(_("Registre primeiro a chegada nesta Parada."))
	if tipo == "Canhoto" and linha.tipo != "Entrega":
		frappe.throw(_("O canhoto é da entrega."))
	if aberta is not linha:
		frappe.throw(_("Termine primeiro a Parada {0}, de {1}.").format(aberta.ordem, aberta.tipo.lower()))
	if tipo == "Chegada" and v.situacao == "Carregado" and not _na_mesma_cidade(v, linha):
		frappe.throw(_("Toque antes em Iniciar trajeto, com os documentos autorizados."))
	if tipo == "Chegada" and (o := dividida.outra_viagem(v, andando=True)):
		_na_ordem_das_duas(v, linha, o)
	if tipo == "Chegada" and v.situacao not in CHEGA_DE[linha.tipo] or v.situacao in ("Interrompida", *ENCERRADAS):
		frappe.throw(_("Com a Viagem em \"{0}\", não dá para fazer este registro.").format(v.situacao))
	if tipo != "Chegada" and linha.tipo == "Entrega":
		carga_recusada.conferir_a_parada(v, linha, tipo)
	if tipo == "Saída" and linha.tipo == "Entrega" and not _provada(v, linha):
		frappe.throw(_(FALTA_O_COMPROVANTE))


def _na_ordem_das_duas(v, linha, o):
	"""O caminhão da Carga dividida (#117): todas as coletas antes da primeira entrega, e ninguém roda com a carga da outra
	Empresa sem os documentos dela. `o`: a Viagem da outra."""
	if linha.tipo == "Entrega" and any(p.tipo == "Coleta" and not p.saiu_em for p in o.paradas):
		frappe.throw(_("Antes das entregas, termine a coleta da outra carga deste caminhão."))
	if o.situacao == "Carregado" and not _na_mesma_cidade(v, linha, o):
		frappe.throw(_("Toque antes em Iniciar trajeto na outra carga deste caminhão, com os documentos autorizados."))


def _na_mesma_cidade(v, linha, onde=None):
	"""Outra coleta na cidade em que o caminhão já está (#115): ele vai sem documento novo. `onde`: a Viagem em que ele carregou por último."""
	locais = {p.name: p for x in (v, onde) if x for p in cargas.do_frete(cargas.chave(x)).paradas}
	return linha.tipo == "Coleta" and divisao.mesma_cidade(locais[linha.parada], locais[next(p.parada for p in reversed((onde or v).paradas) if p.saiu_em)])


def _partir(v, quando):
	"""Só sai para a coleta com o CIOT, quando exigido; daí em diante o Frete está em execução."""
	carga_recusada.esperar_o_liberado(v)
	f = frappe.get_doc("Frete", v.frete)
	if "CIOT" in faltam(f) and f.carga:  # no externo (#107) o app só lembra
		if dividida.aberta(f):
			frappe.throw(_("Toque antes em Fechar o caminhão. Só depois disso a Empresa gera o CIOT, e sem ele o caminhão não sai para a coleta."))
		quem = _("Quem gera é a Empresa que contratou. Fale com ela.") if f.ciot_quem_gera == "Contratante" else _("Quem gera é a Transportadora.")
		frappe.throw(_(FALTA_O_CIOT).format(quem))
	v.update({"situacao": "A caminho da coleta", "iniciada_em": quando})
	f.situacao = "Em execução"
	_gravar(f)
	auditoria.registrar("Viagem saiu para a coleta", {"hora": str(quando)}, documento=v)
	if (o := dividida.outra_viagem(v)) and o.situacao == "Atribuída":  # o caminhão é um só: a da outra Empresa sai junto (#117)
		of = frappe.get_doc("Frete", o.frete)
		o.update({"situacao": "A caminho da coleta", "iniciada_em": quando})
		of.situacao = "Em execução"
		_gravar(of)
		_gravar(o)
		auditoria.registrar("Viagem saiu para a coleta", {"hora": str(quando)}, documento=o)


def _guardar_a_saida(v, p):
	"""Fica com os pontos do trajeto e some no prazo deles. A posição simulada ou vaga não entra: dela sairia um valor errado."""
	_gravar(frappe.get_doc({
		"doctype": "Ponto do Trajeto", "viagem": v.name, "hora": v.iniciada_em, "hora_do_aparelho": v.iniciada_em, "recebido_em": v.iniciada_em,
		"latitude": round(p.latitude, 6), "longitude": round(p.longitude, 6), "precisao_m": p.precisao, "id_local": frappe.generate_hash(),
	}))  # fmt: skip


def _mudar(v, linha, tipo, quando):
	if tipo == "Chegada":
		linha.update({"situacao": "Chegou", "chegou_em": quando})
		v.situacao = "Na coleta" if linha.tipo == "Coleta" else "Na entrega"
		return
	ressalva = linha.tipo == "Entrega" and any(c.ressalva for c in _comprovantes(v, linha))
	recusada = carga_recusada.ao_liberar(v, linha)
	linha.update({"situacao": recusada or ("Concluída com ressalva" if ressalva else "Concluída"), "saiu_em": quando})
	proxima = next((p for p in v.paradas if p.situacao == "Pendente"), None)
	if not proxima:
		v.update({"situacao": "Entregue", "entregue_em": quando})
	elif linha.tipo == "Coleta":
		v.update({"situacao": "Carregado", "documentos_autorizados": 0})
	else:
		v.situacao = "Em trânsito"


def _novo_registro(v, dados, h, local):
	"""O que o servidor recebeu e o que concluiu. Com foto e posição dentro do raio, com sinal, vale sempre."""
	p, raio = dados.posicao, cint(frappe.get_cached_doc("Parametros do Frete").raio_da_parada) or RAIO
	distancia = round(ponto.metros(p, local)) if p and local else None
	motivos = [motivo for motivo, vale in (
		("Sem sinal", h.offline), (RELOGIO_MUDADO, h.alterado), (SEM_POSICAO, not p),
		("Localização imprecisa", p and p.precisao > raio), ("Localização simulada no aparelho", p and p.simulada),
		(SEM_LOCAL, not local), ("Fora do raio", distancia is not None and distancia > raio),
	) if vale]  # fmt: skip
	r = frappe.get_doc({
		"doctype": REGISTRO, "viagem": v.name, "parada": dados.parada, "tipo": dados.tipo, "contratante": v.contratante,
		"caminhoneiro": v.caminhoneiro, "transportadora": v.transportadora, "hora": h.hora, "offline": h.offline,
		"contestavel": bool(motivos), "motivos": "; ".join(motivos), "foto_hash": hashlib.sha256(dados.imagem).hexdigest(),
		"distancia_m": distancia, "raio_m": raio, "recebido_em": dados.recebido_em, "relogios": frappe.as_json(dados.relogios),
		"id_local": dados.id_local, "recebedor_nome": dados.recebedor_nome, "recebedor_cpf": dados.recebedor_cpf,
		**({"latitude": p.latitude, "longitude": p.longitude, "precisao_m": p.precisao} if p else {}),
	})  # fmt: skip
	_gravar(r)
	guardar_foto(r, dados.imagem, dados.tipo.lower().replace("í", "i"))
	return r


def guardar_foto(doc, imagem, nome):
	"""A foto da prova, privada e com os bytes que chegaram: é deles o hash gravado."""
	arquivo = frappe.get_doc({
		"doctype": "File", "file_name": f"{nome}-{doc.name}.jpg", "content": imagem, "is_private": 1,
		"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "attached_to_field": "foto",
	})  # fmt: skip
	_gravar(arquivo)
	# O Frappe regrava o JPEG para tirar o EXIF, e o hash deixaria de bater com a prova: volta a foto como chegou.
	arquivo._content = imagem
	arquivo.write_file()
	doc.db_set("foto", arquivo.file_url, update_modified=False)


def _imagem(foto, foto_hash):
	"""Os bytes do JPEG, se o SHA-256 bate com o do aparelho: a foto que chegou é a que ele tirou."""
	try:
		imagem = base64.b64decode(foto, validate=True)
		formato = Image.open(io.BytesIO(imagem)).format
	except (ValueError, OSError, Image.DecompressionBombError):  # o erro do base64 é ValueError
		formato = None
	if formato != "JPEG" or len(imagem) > FOTO_MAXIMA:
		frappe.throw(_("A foto não é uma imagem da câmera do app. Tire outra."))
	if not hmac.compare_digest(hashlib.sha256(imagem).hexdigest().encode(), str(foto_hash).lower().encode()):
		frappe.throw(_("A foto chegou diferente da que o aparelho tirou. Tente de novo."))
	return imagem


def _de_quem_recebeu(nome, cpf_inicio):
	"""O que o canhoto traz escrito. Do CPF, só os 3 primeiros números: o app não pede nem guarda o resto."""
	nome = " ".join(str(nome or "").split())
	if len(nome) < 3 or len(nome) > 140:
		frappe.throw(_("Escreva o nome de quem recebeu, como está no canhoto."))
	if not re.fullmatch(r"[0-9]{3}", str(cpf_inicio or "")):
		frappe.throw(_("Escreva só os 3 primeiros números do CPF de quem recebeu."))
	return {"recebedor_nome": nome, "recebedor_cpf": cpf_inicio}


def _posicao(p):
	"""{latitude, longitude, precisao, simulada}, ou None: sem posição o registro entra e pode ser contestado."""
	try:
		p = frappe._dict(latitude=float(p["latitude"]), longitude=float(p["longitude"]), precisao=float(p["precisao"]), simulada=cint(p.get("simulada")))
	except (KeyError, TypeError, ValueError, AttributeError):
		return None
	return p if abs(p.latitude) <= 90 and abs(p.longitude) <= 180 and 0 <= p.precisao < 1e6 else None


def _local(carga, parada):
	"""O ponto que a Empresa confirmou ao publicar (#94b), ou None nas Cargas de antes."""
	p = frappe.db.get_value("Parada da Carga", {"name": parada, "parent": carga}, ["latitude", "longitude"], as_dict=True)
	return p if p and p.longitude else None


# --- gancho (hooks.py) ---


def consulta_das_paradas(user=None, doctype=None):
	"""permission_query_conditions da Parada da Viagem: as de quem pode ler a Viagem, também pela API genérica."""
	condicao = contratacao.consulta(user, DOCTYPE)
	return f"`tabParada da Viagem`.`parent` in (select `name` from `tabViagem` where {condicao})" if condicao else ""


# --- por dentro ---


def _de_quem_dirige(viagem, em_qualquer_papel=False):
	"""Só a pessoa ao volante, seja o Caminhoneiro ou o Motorista que aceitou a Viagem (#112). `eu` vem vazio para quem só dirige."""
	eu = frappe._dict() if em_qualquer_papel and papel_ativo.ligado() else papel.ativo_ou_motorista()
	v = papel.achar(DOCTYPE, viagem)
	if not v or not atribuicao.dirige_agora(v, em_qualquer_papel):
		frappe.throw(_("Só quem dirige esta Viagem faz isto."), frappe.PermissionError)
	return v, eu


def _a_de_agora():
	pessoa = logada()
	eu = papel_ativo.caminhoneiro()
	campos = ["name", "carga", "frete", "iniciada_em", "situacao", "condutor", "motorista", "caminhoneiro"]
	abertas = [
		v for filtro in ({"condutor": pessoa}, *([{"caminhoneiro": eu, "condutor": ["is", "not set"]}] if eu else []))
		for v in frappe.db.get_values(DOCTYPE, {**filtro, "situacao": ["not in", ENCERRADAS]}, campos, as_dict=True)
		if atribuicao.dirige_agora(v)
	]  # fmt: skip
	for v in abertas:
		v.coleta = contratacao._da_carga(cargas.chave(v))["coleta_inicio"]
	if not abertas:
		return None
	v = min(abertas, key=lambda v: (not v.iniciada_em, v.coleta))
	return _da_vez(v) if v.iniciada_em else v.name


def _da_vez(v):
	"""Das duas Viagens da Carga dividida (#117), a da próxima Parada; antes dela, a que espera os documentos para seguir."""
	o = dividida.outra_viagem(v, andando=True)
	if not o:
		return v.name
	viagens = [frappe.get_doc(DOCTYPE, v.name), o]
	donas = {p.parada: (x, p) for x in viagens for p in x.paradas}
	paradas = dividida.num_so([cargas.do_frete(cargas.chave(x)) for x in viagens]).paradas
	dona, linha = next(donas[p.name] for p in paradas if not donas[p.name][1].saiu_em)
	carregada = next((x for x in viagens if x.situacao == "Carregado"), None)
	return dona.name if not carregada or _na_mesma_cidade(dona, linha, carregada) else carregada.name


def _cpf(v):
	return frappe.db.get_value("Frete", v.frete, "condutor_cpf")


def _avisar_a_empresa(v, r):
	"""O Gestor e quem publicou sabem de cada chegada e saída; na coleta sem o Vale-Pedágio, antes de carregar."""
	if not v.carga:  # no externo (#107) não há quem avisar
		return
	if pai := repassado.no_pai(v, r.parada):  # o Embarcador acompanha como se a Transportadora levasse (#114)
		_avisar_a_empresa(pai[0], frappe._dict({**r.as_dict(), "parada": pai[1].parada}))
	doc, f = cargas.do_frete(cargas.chave(v)), frappe.get_doc("Frete", v.frete)
	onde = next(p.tipo for p in v.paradas if p.parada == r.parada).lower()
	chegou = r.tipo == "Chegada"
	texto = _("Frete de {0}. O caminhão {1} em {2}.").format(
		_rota(doc), _("chegou à {0}").format(onde) if chegou else _("foi liberado na {0}").format(onde), formatos.data_hora(r.hora)
	)
	feita, parada = repassado.execucao(v, r.parada)
	if any(c.ressalva for c in _comprovantes(feita, frappe._dict(parada=parada))):
		texto += " " + _("Quem recebeu anotou uma ressalva. Leia no app, na Viagem.")
	if r.motivos:
		texto += " " + _("Atenção neste registro: {0}.").format(r.motivos)
	tela = f"frete/viagem?f={f.name}"
	if chegou and onde == "coleta" and "Vale-Pedágio" in faltam(f):
		tela = f"frete/carga?c={doc.name}"
		assunto = _("O caminhão chegou à coleta e falta o Vale-Pedágio")
		texto += " " + _("Informe agora o Vale-Pedágio, ou declare que a rota não tem pedágio, no Detalhe da Carga. O app pediu a quem dirige para não carregar antes disso.")
	else:
		assunto = _("O caminhão chegou à {0}").format(onde) if chegou else _("Caminhão liberado na {0}").format(onde)
	_avisar(contratado.pessoas_da_empresa(doc.empresa, doc.publicado_por), "viagem", f"registro:{r.name}", assunto, texto, tela=tela)


def chegada_prevista(p):
	"""A hora em que a chegada aconteceu ou deve acontecer: a previsão que já passou vira agora (#103)."""
	return get_datetime(p.chegou_em) if p.chegou_em else max(now_datetime(), get_datetime(p.previsao or now_datetime()))


def _previsao(v, p, local):
	"""A previsão e o atraso da Parada, para a Empresa. Quem calcula é o job de `rota.frete.localizacao`."""
	correndo = v.situacao not in ("Interrompida", *ENCERRADAS)
	return {
		"previsao": p.previsao if correndo and not p.chegou_em else None,
		"atrasada": (correndo or bool(p.chegou_em)) and chegada_prevista(p) > get_datetime(local.janela_fim),
	}


def _estadia(f, p, eu, emito):
	e = estadia.visao(f, p, eu)
	return e and {**e, "nota": complementar.visao(e["name"], emito) if e.get("name") else None}


def _visao(v, eu):
	f, doc = frappe.get_doc("Frete", v.frete), cargas.do_frete(cargas.chave(v))
	filho = repassado.viagem_do_filho(v)  # no Frete repassado (#114), os registros, a previsão e quem dirige vêm de lá
	feita = filho or v
	feitas = repassado.onde_se_fez(v, filho)
	registros = {(r.parada, r.tipo): r for r in frappe.db.get_values(
		REGISTRO, {"viagem": ["in", list({d.name for _p, d, _q in feitas})]}, ["name", "parada", "tipo", "hora", "offline", "recebido_em", "distancia_m", "contestavel", "motivos", "recebedor_nome", "recebedor_cpf", "ressalva"], as_dict=True
	)}  # fmt: skip
	for r in registros.values():
		if SEM_POSICAO in (r.motivos or "") or SEM_LOCAL in (r.motivos or ""):
			r.distancia_m = None  # o banco guarda 0
	locais = {p.name: p for p in doc.paradas}
	contratante = bool(eu.empresa) and v.contratante == eu.empresa
	dirijo = atribuicao.dirige_agora(v)
	emito = v.caminhoneiro == eu.caminhoneiro if eu.caminhoneiro else bool(eu.empresa) and v.transportadora == eu.empresa
	so_dirijo = not (contratante or emito)  # o Motorista (#112): sem o cadastro de quem contrata nem a Nota por dentro
	ponto_exato = ("latitude", "longitude") if dirijo or cargas._ve_o_ponto(doc, eu) else ()
	do_local = ("cep", "municipio", "uf", "endereco", "janela_inicio", "janela_fim", *ponto_exato)
	return {
		"name": v.name, "frete": v.frete, "carga": v.carga, "situacao": v.situacao, "ocorrencias": interrupcao.abertas(v, filho), "rota": _rota(doc), "faltam": faltam(f),
		"dividida": dividida.retrato(f, contratante), "teste": empresa_de_teste.selo(v.carga),
		"dirijo": dirijo, "so_dirijo": so_dirijo, "nota": notas.retrato(v, emito) if not so_dirijo else notas.para_o_motorista(v),
		"condutor": feita.condutor_nome if feita.situacao != "Aguardando Motorista" or emito else None, "atribuo": emito and not filho, "empresa": bool(eu.empresa),
		"aberturas": fiscalizacao.aberturas(v) if emito else None,
		"contratante_nome": contratacao.contratante_nome(f) if v.carga or not so_dirijo else None, "contratado": None if so_dirijo else contratado.perfil(f), "repasse": None if so_dirijo else repasse.visao(f, eu),
		"placas": frappe.db.get_value("Frete", filho.frete, "placas") if filho else f.placas,
		"paradas": [
			{
				"parada": p.parada, "ordem": p.ordem, "tipo": p.tipo, "situacao": p.situacao,
				**{k: locais[p.parada].get(k) for k in do_local},
				"chegada": registros.get((q.parada, "Chegada")), "saida": registros.get((q.parada, "Saída")),
				"canhoto": registros.get((q.parada, "Canhoto")), "confirmacao": registros.get((q.parada, "Confirmação")),
				"estadia": None if so_dirijo else _estadia(f, p, eu, emito), "capacidade": None if so_dirijo else estadia.capacidade(v, f, p, eu),
				# O convite do que outro caminhão já entregou (#110) voltou para esta Viagem.
				"recebedor": recebedor.resumo(*((d, q.parada) if d is filho else (v, p.parada)), contratante) if p.tipo == "Entrega" else None,
				"sem_comprovante": p.tipo == "Entrega" and (carga_recusada.ninguem_recebeu(d, q) or interrupcao.no_lugar_do_comprovante(d, q)),
				"recusa": carga_recusada.da_viagem(d, q),
				**({} if dirijo else _previsao(d, q, locais[p.parada])),
			}
			for p, d, q in feitas
		],
	}  # fmt: skip
