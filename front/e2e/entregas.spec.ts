import type { Page } from '@playwright/test';

import { capturar, digitar, emitirPorEsteAparelho, entrarNoApp, expect, preencherDaFoto, recusarCte, semViagemAberta, test } from './apoio';

const SEGUNDA = {
  'Chaves das NF-e da entrega 2 (uma por linha)': '52261233444555000181550010000012351000012355',
  'Valor da carga da entrega 2': '30000', 'Peso em kg da entrega 2': '8000', 'Distância em km da entrega 2': '440',
  'Nome do destinatário da entrega 2': 'LOJA FICTICIA', 'CPF ou CNPJ do destinatário da entrega 2': '55666777000181',
  'Rua do destinatário da entrega 2': 'RUA C', 'Número do destinatário da entrega 2': '3', 'Bairro do destinatário da entrega 2': 'CENTRO',
  'Cidade do destinatário da entrega 2': 'Uberaba', 'CEP do destinatário da entrega 2': '38010000',
};

async function comDuasEntregas(page: Page, segunda: Record<string, string> = SEGUNDA, outraColeta = false) {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await preencherDaFoto(page);
  await page.getByRole('button', { name: 'Corrigir Valor do frete' }).click();
  const daViagem = { 'Distância da viagem (km)': '330', 'Quem paga o frete': 'VENDEDOR FICTICIO', 'CPF ou CNPJ de quem paga': '33444555000181', 'Sua chave PIX, onde você recebe o frete': 'pix@exemplo.test' };
  for (const [rotulo, valor] of Object.entries(daViagem)) await page.getByLabel(rotulo, { exact: true }).fill(valor);
  await page.getByRole('button', { name: 'Pôr outra entrega' }).click();
  if (outraColeta) await page.getByRole('radiogroup', { name: 'A carga da entrega 2 sai do mesmo lugar da primeira?' }).getByRole('radio', { name: 'Não' }).click();
  for (const [rotulo, valor] of Object.entries(segunda)) await digitar(page, rotulo, valor);
  await expect(page.getByRole('button', { name: 'Cidade da entrega 2: Uberaba (MG). Trocar' })).toBeVisible(); // é a de quem recebe
}

test('dois CT-e e um número de averbação: o app pergunta, aceita o outro e emite', async ({ page }) => {
  test.slow();
  await comDuasEntregas(page);
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();
  await expect(page.getByText(/Vão sair 2 CT-e/)).toBeVisible();
  await page.getByRole('button', { name: /^Emitir/ }).click();

  const numeros = page.getByLabel('Números da averbação (um por linha)');
  await numeros.fill('AVB123', { timeout: 60_000 });
  await page.getByRole('button', { name: 'Emitir o MDF-e' }).click();
  await expect(page.getByText('São 2 CT-e e você digitou 1 número.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Sim, um número vale para os dois' })).toBeVisible();
  await capturar(page, 'entregas-pergunta-da-averbacao');
  await page.getByRole('button', { name: 'Vou digitar o outro' }).click();
  await numeros.fill('AVB123\nAVB456');
  await page.getByRole('button', { name: 'Emitir o MDF-e' }).click(); // a quantidade certa segue sem pergunta
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 60_000 });
});

test('duas entregas na mesma viagem: um CT-e só para as duas, e a carga que voltou é a que a pessoa marca', async ({ page }) => {
  test.slow();
  await comDuasEntregas(page);
  await capturar(page, 'entregas-formulario');
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();

  await expect(page.getByRole('heading', { name: '2 entregas' })).toBeVisible();
  await expect(page.getByText(/Vão sair 2 CT-e/)).toBeVisible();
  // De um estado para outro, com duas cidades de descarga, fica o CT-e comum, e a tela diz por quê.
  await page.getByRole('button', { name: 'Por que não sai um CT-e só?' }).click();
  await expect(page.getByText(/tudo descarrega na mesma cidade/)).toBeVisible();
  await capturar(page, 'entregas-por-que-nao');
  await page.getByRole('button', { name: 'Corrigir Valor do frete' }).click();
  for (const campo of ['Cidade do destinatário da entrega 2', 'Cidade da entrega 2']) await digitar(page, campo, 'Uberlândia');
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();
  await page.getByRole('button', { name: 'Usar um CT-e só' }).click();
  await capturar(page, 'entregas-pergunta-do-imposto');
  await page.getByRole('button', { name: 'Nenhuma tem: usar um CT-e só' }).click();
  await expect(page.getByText(/Vai sair 1 CT-e Simplificado/)).toBeVisible();
  await capturar(page, 'entregas-um-cte-so');
  await page.getByRole('button', { name: /^Emitir/ }).click();

  const insucesso = page.getByRole('button', { name: /^Não consegui entregar/ });
  await page.getByLabel('Número da averbação').fill('AVB123', { timeout: 60_000 }); // o MDF-e espera a seguradora
  await page.getByRole('button', { name: 'Emitir o MDF-e' }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 60_000 });
  await capturar(page, 'entregas-emitida');
  await page.getByRole('button', { name: 'Abrir a Nota' }).click();
  await insucesso.click();
  await page.getByRole('radio', { name: 'Recusaram a carga' }).click();
  await page.getByRole('checkbox', { name: 'LOJA FICTICIA, Uberlândia (MG)' }).click();
  await capturar(page, 'entregas-insucesso');
  const [seletor] = await Promise.all([page.waitForEvent('filechooser'), page.getByRole('button', { name: 'Tirar a foto e registrar' }).click()]);
  await seletor.setFiles({ name: 'recusa.png', mimeType: 'image/png', buffer: await page.screenshot() });
  await expect(page.getByRole('button', { name: /^Cancelar o registro da entrega/ })).toBeVisible({ timeout: 30_000 });
});

test('a segunda entrega sem NF-e pede a descrição antes de emitir, e o CT-e dela recusado se corrige sem mexer no primeiro', async ({ page, erros }) => {
  test.slow();
  const semNfe: Record<string, string> = {
    ...SEGUNDA, 'Nome do remetente da entrega 2': 'OUTRO VENDEDOR FICTICIO', 'CPF ou CNPJ do remetente da entrega 2': '11222333000181', 'Rua do remetente da entrega 2': 'RUA D',
    'Número do remetente da entrega 2': '4', 'Bairro do remetente da entrega 2': 'CENTRO', 'Cidade do remetente da entrega 2': 'Anápolis', 'CEP do remetente da entrega 2': '75000000',
  };
  delete semNfe['Chaves das NF-e da entrega 2 (uma por linha)'];
  await comDuasEntregas(page, semNfe, true);
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();
  await expect(page.getByText(/na entrega 2, a NF-e ou a descrição do que vai na carga/)).toBeVisible();
  await expect(page.getByRole('button', { name: /^Emitir/ })).toBeDisabled();
  await capturar(page, 'entregas-falta-a-carga-da-segunda');
  await page.getByRole('button', { name: 'Preencher o que falta' }).click();
  await page.getByLabel('Sem NF-e? O que vai na carga da entrega 2').fill('Mudança residencial');
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();
  await page.getByRole('button', { name: /^Emitir/ }).click();

  await page.getByLabel('Número da averbação').fill('AVB123', { timeout: 60_000 });
  await page.getByRole('button', { name: 'Emitir o MDF-e' }).click();
  await expect(page.getByRole('button', { name: 'Coletei em Anápolis: emitir' })).toBeVisible({ timeout: 60_000 });
  recusarCte();
  await page.getByRole('button', { name: 'Coletei em Anápolis: emitir' }).click();
  await expect(page.getByRole('heading', { name: 'A SEFAZ recusou o CT-e da entrega 2. Não saia ainda.' })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/O CT-e da entrega 1 saiu e está guardado: ele não é reenviado/)).toBeVisible();
  await expect(page.getByText(/Falta a averbação/)).toHaveCount(0);
  await capturar(page, 'entregas-recusou-a-segunda');
  await page.getByRole('button', { name: 'Corrigir os dados' }).click();
  // Quem paga já foi no CT-e que saiu: a troca é recusada com o motivo, e desfeita a Nota segue.
  await page.getByRole('radio', { name: 'Destinatário', exact: true }).click();
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();
  await expect(page.getByText(/Quem paga o frete já foi no CT-e da entrega que saiu/).first()).toBeVisible();
  expect(erros.splice(0)).toEqual([expect.stringMatching(/status of 417/)]); // essa recusa, e só ela
  await page.getByRole('radio', { name: 'Remetente', exact: true }).click();
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();
  await expect(page.getByText('Falta sair o CT-e da entrega 2. O que já saiu não é reenviado.')).toBeVisible({ timeout: 30_000 });
  await page.getByRole('button', { name: /^Emitir/ }).click();
  await page.getByRole('button', { name: 'Sim, um número vale para os dois' }).click();
  await expect(page.getByRole('button', { name: 'Emitir o MDF-e' }).or(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' }))).toBeVisible({ timeout: 60_000 });
});
