import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_to_date, get_datetime, now_datetime

from rota.frete import carga as cargas, contratacao, contratado, filas, moderacao
from rota.nucleo import auditoria, avisos, formatos


class Denuncia(Document):
	def validate(self):
		"""A equipe registra a notificação da ANTT e decide pelo formulário do Desk; a denúncia entra por rota.frete.moderacao."""
		if self.is_new():
			self.recebida_em = get_datetime(self.recebida_em or now_datetime())
			if self.recebida_em > now_datetime():
				frappe.throw(_("Esta hora ainda não chegou. Informe quando a notificação foi recebida."))
			self.update({"situacao": "Aberta", "decidir_ate": add_to_date(self.recebida_em, hours=moderacao.HORAS_DA_DENUNCIA)})
		elif self.has_value_changed("situacao"):
			filas.decidir(self)

	def after_insert(self):
		acao = "Denúncia recebida" if self.origem == "App" else "Notificação da ANTT recebida"
		auditoria.registrar(acao, {"motivo": self.motivo}, documento=self)
		# Decreto 8.771/2016, art. 16-E, I (Decreto 12.975/2026): "confirmar ao notificante o recebimento da notificação".
		texto = _("Recebemos a sua denúncia do anúncio de {0}. A plataforma decide até {1}. O resultado chega por e-mail e na tela Frete.")
		self._a_quem_denunciou("recebida", _("Denúncia recebida"), texto.format(contratacao._rota(self._anuncio()), formatos.data_hora(self.decidir_ate)))

	def on_update(self):
		if self.flags.in_insert or not self.has_value_changed("situacao"):
			return
		auditoria.registrar("Denúncia decidida", {"situacao": self.situacao}, documento=self)
		procede, revista = self.situacao == "Procedente", self.get_doc_before_save().situacao == "Procedente"
		if procede:
			cargas.retirar_do_mural(self.carga, self.resposta)
		elif revista and not moderacao.retirada(self.carga):  # outra denúncia aceita ainda segura o anúncio
			cargas.devolver_ao_mural(self.carga)
		self._avisar(procede, revista)

	def _avisar(self, procede, revista):
		"""O fundamento e como contestar vão aos dois lados (Decreto 8.771/2016, art. 16-E, II)."""
		carga = self._anuncio()
		rota, ocasiao = contratacao._rota(carga), f"{self.name}:{self.decidido_em}"
		fim, fora = (f"{fundamento}\n\n{_(moderacao.CONTESTAR)}" for fundamento in (self.resposta, _(filas.LEIA_NO_APP)))
		decisao = _("Aceitamos a sua denúncia do anúncio de {0}, e ele não está mais no Mural.") if procede else _("Conferimos a sua denúncia do anúncio de {0}, e ele foi mantido.")
		self._a_quem_denunciou(self.decidido_em, _("Resultado da sua denúncia"), f"{decisao.format(rota)}\n\n{fim}", f"{decisao.format(rota)}\n\n{fora}")
		if procede or revista:  # à Empresa, só o fundamento: nunca quem denunciou nem o relato
			decisao = _("A plataforma retirou do Mural o seu anúncio de {0}. Motivo: {1}. Frete já fechado continua.") if procede else _("A plataforma reviu a decisão sobre o seu anúncio de {0} e não o retém mais.")
			decisao, pessoas = decisao.format(rota, _(self.motivo)), contratado.pessoas_da_empresa(carga.empresa, carga.publicado_por)
			avisos.avisar(pessoas, "plataforma", f"anuncio:{ocasiao}", _("Decisão sobre o seu anúncio"), f"{decisao}\n\n{fim}", f"{decisao}\n\n{fora}", tela="frete/avisos")

	def _a_quem_denunciou(self, ocasiao, assunto, texto, fora=None):
		avisos.avisar([self.denunciante], "plataforma", f"{self.name}:{ocasiao}", assunto, texto, fora, tela="frete/avisos" if fora else "frete")

	def _anuncio(self):
		return frappe.get_doc(cargas.DOCTYPE, self.carga)
