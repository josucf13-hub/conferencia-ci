// A mesma pessoa em dois aparelhos: emitir pelo segundo encerra a sessão do primeiro. O primeiro diz que é preciso entrar
// de novo e volta à mesma tela, com o que estava preenchido.
import type { Page } from '@playwright/test';

import { digitar, emitirPorEsteAparelho, entrarNoApp, esquecer, expect, logins, passarPeloCodigo, semViagemAberta, test } from './apoio';

const SAIU = 'Você saiu deste aparelho.';

async function entrarPeloAviso(page: Page) {
  await expect(page.getByText(SAIU, { exact: true })).toBeVisible();
  await expect(page.getByText(/outro aparelho passou a emitir as suas Notas/)).toBeVisible();
  await expect(page.getByText('Não deu certo. Tente de novo.')).toHaveCount(0);
  await page.getByRole('button', { name: 'Entrar', exact: true }).click();
  await passarPeloCodigo(page, logins().pessoas.tac_cnpj);
}

test('outro aparelho passou a emitir: o primeiro avisa, pede o código e volta à mesma tela com tudo preenchido', async ({ page, outraPagina, erros }) => {
  test.setTimeout(180_000);
  esquecer('tac_cnpj');
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  await page.getByRole('button', { name: 'Preencher à mão' }).click();
  await digitar(page, 'Cidade de origem', 'Pirenópolis');

  const outro = await outraPagina();
  esquecer('tac_cnpj');
  await entrarNoApp(outro, 'tac_cnpj');
  await emitirPorEsteAparelho(outro, 'tac_cnpj');

  // A ação, no primeiro.
  await page.getByRole('button', { name: 'Conferir' }).click();
  await entrarPeloAviso(page);
  await page.waitForURL(/\/emissor\/nota(\?|$)/);
  await expect(page.getByRole('button', { name: /^Cidade de origem: Pirenópolis/ })).toBeVisible();
  await expect(page.getByText(SAIU, { exact: true })).toHaveCount(0);

  // A leitura, no segundo: agora foi o primeiro que tomou a vez.
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await outro.goto('/emissor/notas');
  await entrarPeloAviso(outro);
  await outro.waitForURL('**/emissor/notas');
  await expect(outro.locator('a[href*="nota?nome="]').first()).toBeVisible();
  await expect(outro.getByText(SAIU, { exact: true })).toHaveCount(0);

  esquecer('tac_cnpj');
  erros.splice(0, erros.length, ...erros.filter((x) => !/status of 40[13]/.test(x))); // o navegador escreve a recusa no console
});
