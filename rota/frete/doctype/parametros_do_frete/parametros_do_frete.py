import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, get_time

from rota.nucleo import formatos, parecer

# Só dá para apertar além da lei, nunca afrouxar: (menor, maior) de cada campo.
LIMITES = {
	"direcao_em_24h": (1, 12),  # 24 h menos 11 h de descanso e as duas pausas de 30 min
	"direcao_continua": (1, 5.5),  # CTB, art. 67-C
	"jornada_do_empregado": (1, 12),  # CLT, art. 235-C: 8 h mais 2, ou mais 4 com convenção ou acordo coletivo
	"pausa_minutos": (30, 120),  # CTB, art. 67-C, § 1º
	"pausa_a_cada": (3, 6),
	"descanso": (11, 14),  # CTB, art. 67-C, § 3º, depois da ADI 5.322; acima de 14 não sobraria dia para o resto
	"prazo_da_revisao": (0.5, 40),
	"prazo_do_cancelamento": (3, 72),  # antes da saída, o prazo da lei para cancelar o MDF-e corta por cima
	"prazo_do_recurso": (1, 72),
	"prazo_da_carga_recusada": (1, 24),
	"dias_sem_movimento": (30, 365),  # padrão inicial, 90; menos que isso apressa quem ainda negocia
	"dias_para_responder": (15, 90),
	"dias_dos_pontos": (1, 90),  # LGPD: o menor tempo que ainda serve a uma contestação; mais que isso, só `guardar_pontos`
	"aviso_do_contrato": (1, 30),
	"raio_da_parada": (100, 5000),  # menos que isso, o erro normal do GPS já tira do raio quem está no portão
}


class ParametrosdoFrete(Document):
	def validate(self):
		for campo, (menor, maior) in LIMITES.items():
			if not menor <= flt(self.get(campo)) <= maior:
				frappe.throw(_("{0}: escolha de {1} a {2}.").format(_(self.meta.get_label(campo)), formatos.numero(menor), formatos.numero(maior)))
		if get_time(self.expediente_inicio) >= get_time(self.expediente_fim):
			frappe.throw(_("O expediente precisa terminar depois de começar."))
		# Antes de registrar este parecer: cada Empresa precisa aceitar a parte dela do pedágio antes de o valor entrar na
		# cobrança, e a conta da ida e da volta (`cancelamento.conta_do_vazio`) precisa saber de duas Empresas.
		if cint(self.carga_dividida):
			parecer.exigir(parecer.CARGA_DIVIDIDA)
