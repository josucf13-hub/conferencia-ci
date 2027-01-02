import { capturar, emitirPorEsteAparelho, entrarNoApp, expect, semViagemAberta, test, umTrecho } from './apoio';

test('depois da viagem: a tela leva ao que cabe, e o CT-e complementar sai autorizado', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await page.goto('/emissor/notas');
  await page.getByRole('link', { name: /: Encerrada\./ }).last().click(); // a mais antiga é a do Emissor: na do frete fechado, o valor não muda por aqui
  await page.getByRole('button', { name: /^O CT-e saiu com dado errado/ }).click();

  // Frete a mais: substituto, com o pedido a quem paga.
  await page.getByRole('radio').first().click();
  await expect(page.getByText(/^Sai um CT-e substituto/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Pedir pelo WhatsApp' })).toBeVisible();
  await capturar(page, 'correcao-substituto');

  // Frete a menos: complementar, só com a diferença.
  await page.getByRole('radio').nth(1).click();
  await expect(page.getByText(/^Sai um CT-e complementar/)).toBeVisible();
  await page.getByLabel(/^Valor certo do frete inteiro/).fill('99.000,00');
  await capturar(page, 'correcao-complementar');
  await page.getByRole('button', { name: 'Preparar o complementar' }).click();
  await capturar(page, 'correcao-conferir');
  await page.getByRole('button', { name: /^Emitir/ }).click();
  await expect(page.getByRole('heading', { name: 'O CT-e complementar saiu' })).toBeVisible({ timeout: 30_000 });
  await capturar(page, 'correcao-emitida');
});

test('não consegui entregar: registra com a foto e cancela o registro', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await page.goto('/emissor/notas');
  await page.getByRole('link', { name: /: Encerrada\./ }).first().click();
  await page.getByRole('button', { name: /^Não consegui entregar/ }).click();
  await page.getByRole('radio', { name: 'Recusaram a carga' }).click();
  await capturar(page, 'insucesso');
  const [seletor] = await Promise.all([page.waitForEvent('filechooser'), page.getByRole('button', { name: 'Tirar a foto e registrar' }).click()]);
  await seletor.setFiles({ name: 'recusa.png', mimeType: 'image/png', buffer: await page.screenshot() });
  const cancelar = page.getByRole('button', { name: /^Cancelar o registro da entrega/ });
  await expect(cancelar).toBeVisible({ timeout: 30_000 });
  await capturar(page, 'insucesso-registrado');
  await cancelar.click();
  await page.getByRole('button', { name: 'Cancelar o registro', exact: true }).click();
  await expect(page.getByRole('button', { name: /^Não consegui entregar/ })).toBeVisible({ timeout: 30_000 });
});

test('contratado por transportadora: o app pergunta se é o trajeto todo ou só um trecho', async ({ page }) => {
  await semViagemAberta(page);
  await entrarNoApp(page, 'tac_cnpj');
  await page.goto('/emissor/nota');
  await page.getByRole('button', { name: 'Preencher à mão' }).click();
  await page.getByRole('radio', { name: 'Sim', exact: true }).first().click();
  await expect(page.getByText('Você faz o trajeto todo ou só um trecho?')).toBeVisible();
  await expect(page.getByText('Onde você pega a carga?')).toHaveCount(0);
  await page.getByRole('radio', { name: 'Só um trecho' }).click();
  await page.getByRole('radio', { name: 'Em outro lugar' }).first().click();
  await expect(page.getByText('Local onde você pega').first()).toBeVisible();
  await capturar(page, 'redespacho');
});

test('contratado só para o trecho final: sai o redespacho e, cobrado a mais, o substituto depois do desacordo', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  const { nota, pendencias } = umTrecho();
  expect(pendencias).toEqual([]);
  await page.goto(`/emissor/nota?nome=${nota}`);
  await page.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
  await capturar(page, 'redespacho-emitido');
  await semViagemAberta(page); // encerra a viagem, que não fica aberta para o próximo teste

  await page.goto(`/emissor/nota?nome=${nota}`);
  await page.getByRole('button', { name: /^O CT-e saiu com dado errado/ }).click();
  await page.getByRole('radio', { name: 'O frete, cobrei a mais' }).click();
  await page.getByLabel(/^Valor certo do frete/).fill('800,00'); // saiu com R$ 900,00
  await page.getByRole('button', { name: 'Quem paga já registrou: preparar' }).click();
  await page.getByRole('button', { name: /^Emitir/ }).click();
  await expect(page.getByRole('heading', { name: 'O CT-e substituto saiu' })).toBeVisible({ timeout: 30_000 });
  await capturar(page, 'correcao-substituto-emitido');
});
