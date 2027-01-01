import { capturar, entrarNoApp, escolherArquivo, expect, logins, refazerNoPes, test } from './apoio';

test('o autônomo refaz o vínculo no PES, envia o arquivo de chaves e o vínculo fica ativo', async ({ page }) => {
  await entrarNoApp(page, 'tac_cpf_nao_confere');
  await page.goto('/emissor/documentos');
  await expect(page.getByText(/^Situação: /)).toBeVisible();
  await capturar(page, 'vinculo-nao-confere');
  const { arquivo } = refazerNoPes();
  await escolherArquivo(page, 'Escolher o arquivo de chaves', 'chaves-pes.txt', arquivo);
  await page.getByRole('button', { name: 'Enviar arquivo de chaves' }).click();
  await expect(page.getByText(/^Vínculo ativo, série \d+\.$/)).toBeVisible({ timeout: 15_000 });
  await capturar(page, 'vinculo-ativo');
});
