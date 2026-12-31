import { capturar, entrarNoApp, entrarNoDesk, expect, logins, test } from './apoio';

// O Desktop do Frappe (/desk) mostra o ícone do Nota Fácil Caminhoneiro; ele abre o primeiro grupo que a pessoa pode ver.
async function abrirBomTrecho(page: import('@playwright/test').Page, email: string) {
  await entrarNoDesk(page, email);
  await page.goto('/desk');
  await page.getByText('Nota Fácil Caminhoneiro', { exact: true }).first().click();
}

test('o Admin da CNTA entra com o segundo fator e cai no Painel da CNTA', async ({ page }) => {
  await abrirBomTrecho(page, logins().admin_cnta);
  await expect(page).toHaveURL(/\/desk\/emissor\/painel-da-cnta/);
  await expect(page.getByText('Emitentes ativos no PAA').first()).toBeVisible();
  await capturar(page, 'desk-painel-da-cnta');
});

test('a Operadora vê a Visão geral com o que falta para produção', async ({ page }) => {
  await abrirBomTrecho(page, logins().operadora);
  await expect(page).toHaveURL(/\/desk\/emissor\/visao-geral/);
  await expect(page.getByText('O que falta para produção').first()).toBeVisible();
  for (const grupo of ['Operação', 'Notas', 'Empresas', 'Tributos', 'Configurações']) {
    await expect(page.getByText(grupo, { exact: true }).first()).toBeVisible();
  }
  await capturar(page, 'desk-visao-geral');
});

test('o Contador só vê a tabela de ICMS', async ({ page }) => {
  await abrirBomTrecho(page, logins().contador);
  await expect(page).toHaveURL(/\/desk\/emissor\/aliquota-de-icms/);
  await capturar(page, 'desk-contador');
  await expect(page.getByText('Tributos', { exact: true }).first()).toBeVisible();
  for (const grupo of ['Notas', 'Empresas', 'Configurações']) await expect(page.getByText(grupo, { exact: true })).toHaveCount(0);
  expect((await page.request.get('/api/resource/Nota')).status()).toBe(403);
});

test('a CNTA suspende o autônomo, que recorre pelo app', async ({ page, outraPagina }) => {
  const tac = logins().pessoas.tac_cpf;
  await entrarNoDesk(page, logins().admin_cnta);
  await page.goto('/desk/suspensao-do-emitente/new');
  await page.locator('[data-fieldname="documento"] input').fill(tac.cpf);
  await page.locator('[data-fieldname="motivo"] select').selectOption({ index: 1 });
  await page.locator('[data-fieldname="descricao"] textarea').fill('Teste de ponta a ponta: suspensão fictícia.');
  await page.keyboard.press('Control+s');
  await expect(page.getByText('Recurso até').first()).toBeVisible();
  await capturar(page, 'desk-suspensao');
  const suspensao = page.url();

  const app = await outraPagina();
  await entrarNoApp(app, 'tac_cpf');
  await app.goto('/emissor/documentos');
  await expect(app.getByText('Emissão suspensa')).toBeVisible();
  await app.getByLabel('Seu recurso').fill('Não houve fraude: a nota foi emitida por mim, no meu caminhão.');
  await app.getByRole('button', { name: 'Enviar recurso' }).click();
  await expect(app.getByText(/^Recurso enviado/)).toBeVisible();
  await capturar(app, 'app-recurso');

  // O recurso é decidido pela equipe da plataforma: a Operadora reativa com o fundamento.
  const operadora = await outraPagina();
  await entrarNoDesk(operadora, logins().operadora);
  await operadora.goto(suspensao);
  await operadora.locator('[data-fieldname="situacao"] select').selectOption('Reativado');
  await operadora.locator('[data-fieldname="decisao"] textarea').fill('Recurso aceito: emissão conferida com o TAC.');
  await operadora.keyboard.press('Control+s');
  await expect(operadora.getByText('Reativado em').first()).toBeVisible();
  await app.reload();
  await expect(app.getByText('Documentos', { exact: true }).first()).toBeVisible();
  await expect(app.getByText('Emissão suspensa')).toHaveCount(0);
});
