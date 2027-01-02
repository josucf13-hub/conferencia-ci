// De Criar conta à Nota emitida, só com toques, nos três caminhos: transportadora, empresa de um dono só e MEI. Aqui não entra
// `goto` para área interna: se um caminho some da tela, o teste tem de parar (defeito 38: ninguém chegava a /empresa, e os
// testes abriam o endereço direto). O CNPJ do certificado decide a conta: nenhuma tela pergunta quem dirige.
import type { Page } from '@playwright/test';

import { capturar, daFotoAoConferir, DA_PRIMEIRA_NOTA, entrarNoApp, enviarCertificado, expect, fotografarCaminhao, logins, mandarFoto, pedidos, test } from './apoio';

const CPF_DO_MOTORISTA = '52998224725'; // fictício

/** Conta os toques e os campos que a pessoa preencheu (o código do login conta como um campo). */
async function contar(page: Page) {
  await page.addInitScript(() => {
    const soma = (que: string) => sessionStorage.setItem(que, String(Number(sessionStorage.getItem(que) ?? 0) + 1));
    addEventListener('click', (e) => e.isTrusted && soma('toques'), true);
    let ultimo: EventTarget | null = null; // cada letra do mesmo campo não conta de novo
    addEventListener('input', (e) => {
      const campo = e.target as HTMLInputElement;
      if (campo === ultimo || campo.type === 'file') return;
      soma('campos');
      ultimo = campo;
    }, true);
  });
  return async (ate: string) => {
    const [toques, campos] = await page.evaluate(() => [sessionStorage.getItem('toques') ?? '0', sessionStorage.getItem('campos') ?? '0']);
    console.log(`CONTAGEM ${test.info().title.slice(0, 40)} | ${ate}: ${toques} toques, ${campos} campos`);
  };
}

async function cadastrarCaminhao(page: Page) {
  await fotografarCaminhao(page);
  await expect(page.getByText(/dados de exemplo/)).toBeVisible({ timeout: 20_000 });
  const pediu = await pedidos(page);
  await page.getByLabel(/tara/).fill('8500');
  await page.getByLabel('Capacidade (kg)').fill('14000');
  return pediu;
}

/** Do Conferir até o MDF-e autorizado. */
async function emitir(page: Page, motorista: RegExp, foto: string) {
  await expect(page.getByRole('heading', { name: 'Está tudo certo?' })).toBeVisible(); // a foto espera a tela carregar
  await expect(page.getByText(motorista).filter({ visible: true }).first()).toBeVisible();
  await capturar(page, `${foto}-conferir`);
  await page.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(page.getByText(/Você ainda não pode sair/).first()).toBeVisible({ timeout: 30_000 });
  await page.getByLabel('Número da averbação').fill('12345');
  await page.getByRole('button', { name: 'Emitir o MDF-e' }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
  await capturar(page, `${foto}-emitida`);
}

/** Certificado, dados e caminhão. A conta já é de Empresa, e o dono já é motorista: o app vai direto para Criar nota. */
async function empresaNova(page: Page, qual: 'empresa' | 'transportadora' | 'dono', foto: string) {
  const conta = await contar(page);
  await entrarNoApp(page, qual, logins().novos[qual]);
  await enviarCertificado(page, qual);

  // Dados: o endereço e o regime vêm da Receita, e a inscrição, da SEFAZ.
  await expect(page.getByRole('heading', { name: 'Dados da Empresa' })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Inscrição estadual: \d+\. Trocar$/ }).or(page.getByLabel('Inscrição estadual', { exact: true }))).toBeVisible({ timeout: 20_000 });
  // shortcut: a tabela da ANTT não está neste site, e o RNTRC conta como campo; com ela carregada, é só o toque na chave PIX.
  expect(await pedidos(page)).toEqual(['RNTRC', 'Chave PIX onde recebe o frete']);
  await capturar(page, `${foto}-dados`);
  await page.getByRole('textbox', { name: 'RNTRC' }).fill('12345678');
  await page.getByText('O CNPJ da Empresa é a chave PIX').click();
  await page.getByRole('button', { name: 'Salvar', exact: true }).click();

  await page.getByRole('link', { name: 'Cadastrar o caminhão' }).click();
  expect(await cadastrarCaminhao(page)).toEqual(['Peso vazio (tara), em kg', 'Capacidade (kg)']); // a capacidade só é pedida com o Frete ligado: a Estadia sai dela
  await page.getByRole('button', { name: /^Salvar/ }).filter({ visible: true }).click();
  await expect(page.getByRole('link', { name: 'Criar nota', exact: true }).filter({ visible: true }).last()).toBeVisible();
  await capturar(page, `${foto}-caminhao`);
  await conta('cadastro pronto');
  return conta;
}

/** A transportadora ainda cadastra um motorista e escolhe na Nota qual dos dois dirige. */
async function transportadora(page: Page, qual: 'empresa' | 'transportadora', foto: string, irAosMotoristas: () => Promise<void>) {
  const conta = await empresaNova(page, qual, foto);
  await irAosMotoristas();
  await expect(page.getByRole('button', { name: 'Eu também dirijo' })).toHaveCount(0); // o dono já está na lista
  await capturar(page, `${foto}-motoristas`);
  await page.getByRole('link', { name: 'Adicionar motorista' }).click();
  await expect(page.getByLabel('Nome do motorista')).toBeVisible();
  expect(await pedidos(page)).toEqual(['Nome do motorista', 'CPF do motorista']);
  await page.getByLabel('Nome do motorista').fill('JOSE MOTORISTA FICTICIO');
  await page.getByLabel('CPF do motorista').fill(CPF_DO_MOTORISTA);
  await page.getByRole('button', { name: 'Salvar motorista' }).click();
  await page.getByRole('link', { name: 'Criar nota', exact: true }).filter({ visible: true }).last().click();

  await mandarFoto(page);
  await page.getByRole('button', { name: 'Continuar', exact: true }).click({ timeout: 30_000 });
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeVisible();
  await capturar(page, `${foto}-falta`);
  await page.getByRole('radio', { name: 'JOSE MOTORISTA FICTICIO' }).click();
  await daFotoAoConferir(page, DA_PRIMEIRA_NOTA, true);
  await emitir(page, /JOSE MOTORISTA/i, foto);
  await conta('primeira Nota emitida');
}

test('a transportadora nova vai de Criar conta à Nota emitida com o motorista escolhido, no celular', async ({ page }) => {
  test.slow();
  await transportadora(page, 'empresa', 'zero-celular', async () => {
    await page.getByRole('link', { name: 'Eu', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'O que entra em toda Nota' })).toBeVisible(); // a tela anterior também tem um link Empresa
    await page.getByRole('link', { name: /^Empresa/ }).filter({ visible: true }).click();
    await page.getByRole('link', { name: /^Motoristas/ }).filter({ visible: true }).click();
  });
});

test.describe('no computador', () => {
  test.use({ viewport: { width: 1280, height: 800 }, isMobile: false, hasTouch: false });

  test('a transportadora nova vai de Criar conta à Nota emitida com o motorista escolhido', async ({ page }) => {
    test.slow();
    await transportadora(page, 'transportadora', 'zero-computador', () => page.getByRole('link', { name: 'Motoristas', exact: true }).first().click());
  });
});

test('a empresa de um dono só emite sem escolher caminhão nem motorista', async ({ page }) => {
  test.slow();
  const conta = await empresaNova(page, 'dono', 'zero-dono');
  await page.getByRole('link', { name: 'Criar nota', exact: true }).filter({ visible: true }).last().click();
  const pediu = await daFotoAoConferir(page);
  expect(pediu.filter((c) => /caminhão|motorista/i.test(c))).toEqual([]);
  await expect(page.getByText('Qual motorista da frota dirige')).toHaveCount(0);
  await emitir(page, /./, 'zero-dono');
  await conta('primeira Nota emitida');
});

test('o MEI não vê motoristas no cadastro; se um dia tiver, o link em Eu leva tudo para a Empresa', async ({ page }) => {
  test.slow();
  const conta = await contar(page);
  await entrarNoApp(page, 'mei', logins().novos.mei);
  await enviarCertificado(page, 'mei');
  await expect(page.getByRole('heading', { name: /^Passo 2 de 3/ })).toBeVisible();
  await expect(page.getByText(/motorista/i)).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^Inscrição estadual: \d+\. Trocar$/ })).toBeVisible({ timeout: 20_000 });
  await page.getByLabel('Celular').fill('61988885555');
  await page.getByRole('textbox', { name: 'RNTRC' }).fill('12345678');
  await page.getByText('O meu CNPJ é a minha chave PIX').click();
  await page.getByRole('button', { name: 'Salvar e continuar' }).click();
  await cadastrarCaminhao(page);
  await page.getByRole('button', { name: 'Salvar veículo' }).click();
  await expect(page).toHaveURL(/\/inicio$/);
  await expect(page.getByText(/motorista/i)).toHaveCount(0);
  await conta('cadastro pronto');

  await page.getByRole('link', { name: 'Eu', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Tenho motoristas' })).toBeVisible();
  await capturar(page, 'eu-tenho-motoristas');
  await page.getByRole('button', { name: 'Tenho motoristas' }).click();
  await page.getByRole('button', { name: 'Passar a ter motoristas' }).click();
  await capturar(page, 'eu-vira-empresa');
  await page.getByRole('button', { name: 'Sim, confirmar' }).click();

  // O cadastro e o caminhão vieram junto, e quem dirigia já é motorista: nada para digitar de novo.
  await expect(page.getByRole('heading', { name: 'Motoristas' })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole('link', { name: /Usa o app/ }).first()).toBeVisible();
  await expect(page.getByRole('button', { name: 'Eu também dirijo' })).toHaveCount(0);
  await capturar(page, 'virou-empresa');
  await page.getByRole('link', { name: 'Início', exact: true }).click();
  await page.getByRole('link', { name: 'Mandar de outro jeito' }).click();
  await daFotoAoConferir(page);
  await emitir(page, /./, 'virou-empresa');
});
