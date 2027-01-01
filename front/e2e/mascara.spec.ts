import type { Locator } from '@playwright/test';

import { capturar, emitirPorEsteAparelho, entrarNoApp, expect, responder, semViagemAberta, test } from './apoio';

/** Põe o cursor depois de `antes`, como o dedo no meio do número. */
const tocarDepoisDe = (campo: Locator, antes: string) =>
  campo.evaluate((el, t) => (el as HTMLInputElement).setSelectionRange(t.length, t.length), antes);
/** O que está à esquerda do cursor. */
const ateOCursor = (campo: Locator) => campo.evaluate((el) => (el as HTMLInputElement).value.slice(0, (el as HTMLInputElement).selectionStart!));

test('o CPF ganha os pontos enquanto digita, corrige no meio, cola de qualquer jeito e só vai ao servidor certo', async ({ page }) => {
  const pedidos = await responder(page, { 'entrar.pedir_codigo': { enviado: true } });
  await page.goto('/emissor/entrar');
  const cpf = page.getByLabel('CPF', { exact: true });
  await expect(cpf).toHaveAttribute('inputmode', 'numeric');
  await capturar(page, 'mascara-cpf-vazio');
  await cpf.pressSequentially('5299822472');
  await expect(cpf).toHaveValue('529.982.247-2');

  // Falta um número: o aviso fica junto do campo e nada sai do aparelho.
  await page.getByRole('button', { name: 'Já tenho conta' }).click();
  await expect(page.getByRole('alert').filter({ hasNotText: 'SIMULADO' })).toHaveText('Falta 1 número no CPF.');
  await capturar(page, 'mascara-cpf-falta');
  await cpf.focus();
  await tocarDepoisDe(cpf, '529.982.247-2');
  await cpf.pressSequentially('6');
  await expect(page.getByRole('alert').filter({ hasNotText: 'SIMULADO' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Já tenho conta' }).click();
  await expect(page.getByRole('alert').filter({ hasNotText: 'SIMULADO' })).toHaveText('Confira o CPF: um dos números não bate.');
  await capturar(page, 'mascara-cpf-errado');
  expect(await pedidos('pedir_codigo')).toHaveLength(0);

  // Apagar e digitar no meio: o cursor fica onde a pessoa está.
  await cpf.focus();
  await tocarDepoisDe(cpf, '529.98');
  await cpf.press('Backspace');
  await expect(cpf).toHaveValue('529.922.472-6');
  expect(await ateOCursor(cpf)).toBe('529.9');
  await cpf.pressSequentially('8');
  await expect(cpf).toHaveValue('529.982.247-26');
  expect((await ateOCursor(cpf)).replace(/\D/g, '')).toBe('52998');
  // Logo depois do ponto, apagar tira o número de antes dele, e não fica preso no ponto.
  await tocarDepoisDe(cpf, '529.');
  await cpf.press('Backspace');
  await expect(cpf).toHaveValue('529.822.472-6');
});

test('colar com ou sem pontos dá o mesmo CPF, e o servidor recebe só os números', async ({ page }) => {
  const pedidos = await responder(page, { 'entrar.pedir_codigo': { enviado: true } });
  await page.goto('/emissor/entrar');
  const cpf = page.getByLabel('CPF', { exact: true });
  for (const colado of ['52998224725', ' 529.982.247-25 ', '529 982 247 25']) {
    await cpf.fill('');
    await cpf.focus();
    await page.keyboard.insertText(colado);
    await expect(cpf).toHaveValue('529.982.247-25');
  }
  await cpf.fill('529.982.247-25'); // como o preenchimento automático do aparelho
  await expect(cpf).toHaveValue('529.982.247-25');
  await page.getByRole('button', { name: 'Já tenho conta' }).click();
  await expect.poll(() => pedidos('pedir_codigo')).toEqual([expect.objectContaining({ cpf: '52998224725' })]);
});

test('dinheiro e peso: 8.500 é oito mil e quinhentos, digitado, colado ou corrigido no meio', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  await page.getByRole('button', { name: 'A carga não tem NF-e' }).click();
  const peso = page.getByLabel('Peso aproximado, em kg');
  await peso.pressSequentially('8500');
  await expect(peso).toHaveValue('8.500');
  await page.getByLabel('O que você vai levar').fill('MUDANCA');
  const salvar = page.waitForRequest((r) => r.url().includes('emissao.salvar'));
  await page.getByRole('button', { name: 'Seguir com a Nota' }).click();
  expect(Number((await salvar).postDataJSON().peso)).toBe(8500);
  // A tela pergunta só o que falta; o peso informado fica em Ver tudo.
  await page.getByRole('button', { name: 'Ver tudo' }).click();
  await expect(page.getByLabel('Peso (kg)')).toHaveValue('8.500');

  const frete = page.getByLabel(/^Valor do frete/).first();
  await expect(frete).toHaveAttribute('inputmode', 'decimal');
  for (const [digitado, noCampo, fora] of [['4500', '4.500', '4.500,00'], ['4500,5', '4.500,5', '4.500,50'], ['1234567,89', '1.234.567,89', '1.234.567,89']]) {
    await frete.fill('');
    await frete.pressSequentially(digitado);
    await expect(frete).toHaveValue(noCampo);
    await frete.blur();
    await expect(frete).toHaveValue(fora);
  }
  for (const [colado, fora] of [['R$ 4.500,00', '4.500,00'], ['4500.00', '4.500,00'], ['8.500', '8.500,00']]) {
    await frete.fill('');
    await frete.focus();
    await page.keyboard.insertText(colado);
    await frete.blur();
    await expect(frete).toHaveValue(fora);
  }
  await frete.fill('12345');
  await tocarDepoisDe(frete, '12.3');
  await frete.press('Backspace');
  await expect(frete).toHaveValue('1.245');
  expect(await ateOCursor(frete)).toBe('1.2');
  await frete.pressSequentially('9');
  await expect(frete).toHaveValue('12.945');
  await capturar(page, 'mascara-dinheiro');
});
