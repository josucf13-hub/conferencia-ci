import { createServer, request, type Server } from 'node:http';

import type { Page } from '@playwright/test';
import { BASE, emitirPorEsteAparelho, entrarNoApp, esquecerTodos, expect, semViagemAberta, test } from './apoio';
import semear from './semear';

// História 102 da spec #51: emitir, não abrir PDF nenhum, fechar o app e, na estrada, sem internet, mostrar o QR e o
// PDF. A rede passa por este servidor no meio do caminho, que o teste desliga: vale igual nos dois navegadores e
// também para o service worker, que o setOffline do Playwright não garante no WebKit.
const alvo = new URL(BASE);
const PORTA = 8192;
test.use({ baseURL: `http://${alvo.hostname}:${PORTA}` });

let meio: Server;
const ligar = () =>
  new Promise<void>((pronto) => {
    meio = createServer((entra, sai) => {
      const vai = request({ host: '127.0.0.1', port: alvo.port, path: entra.url, method: entra.method, headers: { ...entra.headers, host: alvo.host } }, (volta) => {
        sai.writeHead(volta.statusCode ?? 502, volta.headers);
        volta.pipe(sai);
      });
      vai.on('error', () => sai.destroy());
      entra.pipe(vai);
    }).listen(PORTA, '127.0.0.1', pronto);
  });
const desligar = () => new Promise<void>((pronto) => (meio.close(() => pronto()), meio.closeAllConnections()));

test.beforeEach(ligar);
test.afterEach(async () => {
  if (meio.listening) await desligar();
});

/** Daqui em diante ninguém abre PDF: o app guarda sozinho. Fecha, corta a rede, reabre e confere o QR e os PDF. */
async function naEstradaSemInternet(page: Page, erros: string[], tipos: string[], qr: string) {
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
  const nome = new URL(page.url()).searchParams.get('nome')!;
  await expect.poll(() => page.evaluate(async (n) => Boolean(await caches.match(`/emissor/guardada/${n}`)), nome), { timeout: 30_000 }).toBe(true);
  const context = page.context();
  await page.close();

  await desligar();
  const naEstrada = await context.newPage();
  await naEstrada.goto('/emissor/');
  await expect(naEstrada.getByText('Guardadas neste aparelho')).toBeVisible();
  await naEstrada.goto('/emissor/notas');
  await expect(naEstrada.getByText('Guardadas neste aparelho')).toBeVisible();
  await naEstrada.locator(`a[href*="${nome}"]`).click();
  await expect(naEstrada.getByRole('img', { name: qr })).toBeVisible();
  for (const tipo of tipos) {
    const inicio = await naEstrada.evaluate(async ([n, t]) => (await (await fetch(`/api/method/rota.emissor.emissao.baixar?nota=${n}&tipo=${t}`)).text()).slice(0, 5), [nome, tipo]);
    expect(inicio).toBe('%PDF-');
  }

  // A internet volta: a mesma página serve o app de agora.
  await ligar();
  await naEstrada.goto('/emissor/notas');
  await expect(naEstrada.locator(`a[href*="${nome}"]`)).toBeVisible();
  await expect(naEstrada.getByText('Guardadas neste aparelho')).toHaveCount(0);
  erros.splice(0, erros.length, ...erros.filter((x) => !/Failed to load resource|ERR_CONNECTION|Could not connect/.test(x)));
}

// No conjunto, notas.spec já usou a única Nota recusada e a pronta do seed.
test.beforeAll(() => {
  test.setTimeout(180_000);
  semear();
  esquecerTodos(); // o seed novo derruba as sessões guardadas
});

test('emite o CT-e e o MDF-e, fecha o app e, sem internet, reabre e vê o QR e os PDF', async ({ page, erros }) => {
  test.slow();
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/notas');
  await page.getByRole('link', { name: 'Goiânia para Uberlândia: Recusada' }).first().click();
  await page.getByRole('button', { name: 'Corrigir os dados' }).click();
  await page.getByRole('radio', { name: 'Remetente', exact: true }).first().click();
  await page.getByRole('button', { name: 'Conferir' }).click();
  await page.getByRole('button', { name: 'Emitir', exact: true }).click();
  await naEstradaSemInternet(page, erros, ['CT-e', 'MDF-e'], 'QR do MDF-e para a fiscalização');
});

test('emite a NFS-e, fecha o app e, sem internet, reabre e vê o QR e o PDF', async ({ page, erros }) => {
  test.slow();
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await page.goto('/emissor/notas');
  await page.getByRole('link', { name: 'Goiânia para Uberlândia: Pronta para emitir' }).first().click();
  await page.getByRole('button', { name: /^Corrigir / }).first().click();
  await expect(page.getByLabel('Cidade de destino')).toHaveValue('Uberlândia');
  await page.getByLabel('Cidade de destino').fill('Goiânia');
  await page.getByLabel('UF de destino').fill('GO');
  await expect(page.getByText(/^Frete dentro da cidade: sai a NFS-e/).first()).toBeVisible();
  await page.getByRole('button', { name: 'Conferir' }).click();
  await page.getByRole('button', { name: 'Emitir', exact: true }).click();
  await naEstradaSemInternet(page, erros, ['NFS-e'], 'QR da NFS-e para a fiscalização');
});
