// Mesmo aparelho, duas pessoas: A usa, sai (ou a sessão dela vence) e B entra no mesmo navegador. Nada de A pode
// aparecer para B: nem na tela, nem pelo rascunho guardado sem sinal, nem pelo PDF guardado, nem pelo botão voltar.
import { documento } from '../src/formatos';
import { emitirPorEsteAparelho, entrarNoApp, esquecer, expect, logins, semSinal, semViagemAberta, test } from './apoio';
import type { Page } from '@playwright/test';

const RASCUNHO_DE_A = 'Pirenópolis';

/** A abre uma Nota autorizada, guarda o PDF dela no aparelho e deixa um rascunho sem sinal. Devolve o que é só dela. */
async function usarComoA(page: Page) {
  await entrarNoApp(page, 'tac_cnpj');
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload(); // o service worker só atende as páginas abertas depois dele
  const { nota, pdf } = await page.evaluate(async () => {
    const ler = async (caminho: string) => (await (await fetch(`/api/method/${caminho}`)).json()).message;
    const lista = await ler('rota.emissor.notas.listar');
    const nota = (lista.notas ?? lista).find((n: { situacao: string }) => /^(Autorizada|Encerrada)/.test(n.situacao)).name as string;
    const pdf = `/api/method/rota.emissor.emissao.baixar?nota=${nota}&tipo=CT-e&formato=pdf`;
    return { nota, pdf: (await fetch(pdf)).ok ? pdf : '' };
  });
  expect(pdf).not.toBe('');
  await page.goto(`/emissor/nota?nome=${nota}`);
  await expect(page.getByRole('heading', { name: 'Dados da Nota' })).toBeVisible();
  await page.goto('/emissor/eu');
  await expect(page.getByText(logins().pessoas.tac_cnpj.nome).first()).toBeVisible();
  return { nota, pdf };
}

/** Voltar às telas de A: sem sessão o servidor responde 403; com a de B, 404, como se a Nota não existisse. O navegador escreve os dois no console. */
const semAsRecusas = (erros: string[]) => void erros.splice(0, erros.length, ...erros.filter((x) => !/status of 40[34]/.test(x)));

/** Um rascunho de A guardado sem sinal, pelo mesmo caminho da tela. */
async function deixarRascunho(page: Page) {
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  await page.getByRole('button', { name: 'Preencher à mão' }).click();
  await page.getByLabel('Cidade de origem').fill(RASCUNHO_DE_A);
  await semSinal(page.context(), true);
  await page.getByRole('button', { name: 'Conferir' }).click();
  await expect(page.getByText(/^Sem sinal: o rascunho está guardado neste aparelho/).first()).toBeVisible();
}

async function nadaDeA(page: Page, a: { nota: string; pdf: string }) {
  const { nome, cpf } = logins().pessoas.tac_cnpj;
  const semRastro = async () => {
    await page.waitForLoadState('networkidle');
    for (const texto of [nome, cpf, documento(cpf), a.nota, RASCUNHO_DE_A]) await expect(page.locator('body')).not.toContainText(texto);
    await expect(page.getByRole('link', { name: 'Sua nota está pronta, confira e toque em Emitir.' })).toHaveCount(0);
  };
  await semRastro();
  for (const tela of ['inicio', 'notas', 'eu', 'documentos']) {
    await page.goto(`/emissor/${tela}`);
    await semRastro();
  }
  const guardado = await page.evaluate(async (pdf) => {
    const abrir = indexedDB.open('rota-rascunhos');
    const banco = await new Promise<IDBDatabase>((ok) => (abrir.onsuccess = () => ok(abrir.result)));
    const contar = banco.transaction('notas').objectStore('notas').count();
    const rascunhos = await new Promise<number>((ok) => (contar.onsuccess = () => ok(contar.result)));
    return { rascunhos, pdf: Boolean(await caches.match(pdf)), servidor: (await fetch(pdf)).ok };
  }, a.pdf);
  expect(guardado).toEqual({ rascunhos: 0, pdf: false, servidor: false });
  // O rascunho de A não subiu na conta de B.
  const doB = await page.evaluate(async () => JSON.stringify(await (await fetch('/api/method/rota.emissor.notas.listar')).json()));
  expect(doB).not.toContain(RASCUNHO_DE_A);
}

async function voltarNaoMostraA(page: Page, vezes: number) {
  const { nome, cpf } = logins().pessoas.tac_cnpj;
  for (let i = 0; i < vezes; i++) {
    if (!(await page.goBack().catch(() => null)) && page.url() === 'about:blank') return;
    await page.waitForLoadState('networkidle');
    for (const texto of [nome, cpf, documento(cpf)]) await expect(page.locator('body')).not.toContainText(texto);
  }
}

test('mesmo aparelho, duas pessoas: A sai e B entra', async ({ page, erros }) => {
  const a = await usarComoA(page);
  await page.getByRole('button', { name: 'Sair', exact: true }).click();
  await page.getByRole('button', { name: 'Sim, sair' }).click();
  await expect(page.getByRole('heading', { name: 'Entrar', exact: true })).toBeVisible();
  esquecer('tac_cnpj', 'tac_cnpj_atrasado');
  await voltarNaoMostraA(page, 2);

  await entrarNoApp(page, 'tac_cnpj_atrasado');

  await nadaDeA(page, a);
  await voltarNaoMostraA(page, 6);
  semAsRecusas(erros);
});

test('mesmo aparelho, duas pessoas: a sessão de A vence e B entra sem A ter saído', async ({ page, erros }) => {
  const a = await usarComoA(page);
  await deixarRascunho(page);
  await page.context().clearCookies();
  await semSinal(page.context(), false);
  esquecer('tac_cnpj_atrasado');

  await entrarNoApp(page, 'tac_cnpj_atrasado');

  await nadaDeA(page, a);
  await voltarNaoMostraA(page, 6);
  semAsRecusas(erros);
});
