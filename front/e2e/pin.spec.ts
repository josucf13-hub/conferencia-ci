import { capturar, emitirPorEsteAparelho, entrarNoApp, esquecer, expect, logins, test } from './apoio';

// A proteção por PIN é desligada por padrão; quem emite por este aparelho liga e desliga em Eu.
test('liga o PIN em Eu, o outro celular só emite com ele, e o PIN errado não desliga', async ({ page, outraPagina, erros }) => {
  const chave = 'tac_cnpj';
  const rotulo = 'Pedir PIN para emitir em outro celular';
  esquecer(chave);
  await entrarNoApp(page, chave);
  await emitirPorEsteAparelho(page, chave);
  await page.goto('/emissor/eu');
  const ligada = page.getByRole('switch', { name: rotulo });
  await expect(ligada).not.toBeChecked();
  await ligada.click();
  await capturar(page, 'eu-pin');
  await page.getByLabel('Crie um PIN de 6 números').fill(logins().pin);
  await page.getByRole('button', { name: 'Ligar o PIN' }).click();
  await expect(ligada).toBeChecked();

  esquecer(chave);
  const outro = await outraPagina();
  await entrarNoApp(outro, chave);
  await outro.goto('/emissor/eu');
  await expect(outro.getByText('Mude pelo aparelho que emite')).toBeVisible();
  await outro.goto('/emissor/documentos');
  await expect(outro.getByRole('button', { name: 'Mandar código ao e-mail' })).toBeVisible(); // acabar de entrar não basta
  await capturar(outro, 'aparelho-novo-com-pin');
  await emitirPorEsteAparelho(outro, chave);

  await outro.goto('/emissor/eu');
  const daqui = outro.getByRole('switch', { name: rotulo });
  await daqui.click();
  await outro.getByLabel('Seu PIN').fill('730418');
  await outro.getByRole('button', { name: 'Desligar o PIN' }).click();
  await expect(outro.getByText(/PIN errado/)).toBeVisible();
  await expect.poll(() => erros.length).toBe(1);
  expect(erros.pop()).toMatch(/status of 401/); // a recusa do PIN errado, e só ela
  await expect(daqui).toBeChecked();
  await outro.getByLabel('Seu PIN').fill(logins().pin);
  await outro.getByRole('button', { name: 'Desligar o PIN' }).click();
  await expect(daqui).not.toBeChecked();
});
