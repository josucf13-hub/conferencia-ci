"""Uma chave de emissão por app (#126), com Notas de verdade no Simulado: a mesma pessoa emite pelo app do Frete e
pelo da Nota, e sair da equipe ou perder o celular derruba os dois. Tudo pelo HTTP, com o
token de cada app; os falsos são os do Simulado.
"""

from urllib.parse import urljoin

import frappe
from frappe.tests.test_api import make_request
from frappe.utils import get_url

from rota.emissor import emissao
from rota.emissor.test_empresa import ComEmpresa
from rota.nucleo import aparelho, empresa
from rota.nucleo.test_aparelho import PIN
from rota.nucleo.test_app_nativo import NoApp


class NosDoisApps:
	no_app, autorizar, codigo, token, com_token = NoApp.no_app, NoApp.autorizar, NoApp.codigo, NoApp.token, NoApp.com_token
	no_celular_novo, renovar, ativas = NoApp.no_celular_novo, NoApp.renovar, NoApp.ativas

	def post(self, ator, metodo, assinatura=None, **dados):
		cabecalhos = {"X-Forwarded-For": ator.ip, **({aparelho.CABECALHO: assinatura} if assinatura else {})}
		url = urljoin(get_url(), f"/api/method/rota.{metodo}")
		resposta = make_request(ator.cliente.post, (url,), {"json": dados, "headers": cabecalhos})
		frappe.db.rollback()  # nova leitura: enxerga o que a requisição gravou
		return resposta

	def nos_dois(self, ator):
		"""A pessoa entra em cada app e registra a chave de cada um com o código do e-mail."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		apps = [self.no_app(ator, qual) for qual in ("frete", "nota")]
		for app in apps:
			app.usuario = ator.usuario
			chave = app.navegador.publica()
			self.assertEqual(self.post(app, "nucleo.aparelho.pedir_codigo", chave_aparelho=chave).status_code, 200)
			resposta = self.post(
				app, "nucleo.aparelho.emitir_por_este", codigo=self.codigo_recebido(ator.email), chave_aparelho=chave, pin_secret=PIN
			)
			self.assertEqual(resposta.status_code, 200, resposta.text)
		self.assertEqual([qual for qual, _chave in self.ativas(ator)], ["frete", "nota"])
		return apps

	def tocar_em_emitir(self, app, nota):
		desafio = self.post(app, "nucleo.aparelho.desafio").json["message"]["desafio"]
		return self.post(app, "emissor.emissao.emitir", app.navegador.assinar(desafio, "Emitir", nota), nota=nota)

	def assertFora(self, ator, apps):
		self.assertEqual(self.ativas(ator), [])
		for app in apps:
			self.assertEqual(self.post(app, "nucleo.aparelho.desafio").status_code, 401, app.app)
			self.assertNotIn("access_token", self.renovar(app).json, app.app)


class TestDoisAppsNaEmissao(NosDoisApps, ComEmpresa):
	def test_a_mesma_pessoa_emite_pelo_app_do_frete_e_pelo_da_nota(self):
		for app in self.nos_dois(self.eu):
			with self.subTest(app.app):
				nota = self.nova_nota()
				resposta = self.tocar_em_emitir(app, nota)
				self.assertEqual(resposta.status_code, 200, resposta.text)
				self.como(self.eu, emissao.processar, nota)
				self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Autorizada")
				self.encerrada(nota)

	def test_quem_sai_da_equipe_para_de_emitir_e_sai_dos_dois_apps(self):
		gestor = self.gestor()
		operador = self.convidado(gestor, pode_emitir=1)
		apps = self.nos_dois(operador)
		nota = self.nota_da_empresa(operador, gestor)

		self.como(gestor, empresa.remover, operador.membro)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		self.assertFora(operador, apps)
		self.assertEqual(frappe.db.get_value("Nota", nota, "situacao"), "Pronta para emitir")
		self.assertTrue(self.ativas(gestor))  # quem removeu segue como estava

	def test_o_gestor_que_remove_o_aparelho_perdido_derruba_os_dois(self):
		gestor = self.gestor()
		operador = self.convidado(gestor, pode_emitir=1)
		apps = self.nos_dois(operador)
		dela = [a for a in self.como(gestor, empresa.minha)["aparelhos"] if a["cpf"] == operador.cpf]
		self.assertEqual(sorted(a["app"] for a in dela), ["frete", "nota"])

		self.como(gestor, empresa.remover_aparelho, dela[0]["name"])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		self.assertFora(operador, apps)
