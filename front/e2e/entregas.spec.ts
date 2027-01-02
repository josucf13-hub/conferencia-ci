import type { Page } from '@playwright/test';

import { capturar, DA_PRIMEIRA_NOTA, daFotoAoConferir, digitar, emitirPorEsteAparelho, entrarNoApp, expect, preencherDaFoto, recusarCte, semViagemAberta, test } from './apoio';

const SEGUNDA = {
  'Chaves das NF-e da entrega 2 (uma por linha)': '52261233444555000181550010000012351000012355',
  'Valor da carga da entrega 2': '30000', 'Peso em kg da entrega 2': '8000', 'Distância em km da entrega 2': '440',
  'Nome do destinatário da entrega 2': 'LOJA FICTICIA', 'CPF ou CNPJ do destinatário da entrega 2': '55666777000181',
  'Rua do destinatário da entrega 2': 'RUA C', 'Número do destinatário da entrega 2': '3', 'Bairro do destinatário da entrega 2': 'CENTRO',
  'Cidade do destinatário da entrega 2': 'Uberaba', 'CEP do destinatário da entrega 2': '38010000',
};

const QUEM_PAGA = { 'Quem paga o frete': 'VENDEDOR FICTICIO', 'CPF ou CNPJ de quem paga': '33444555000181', 'Sua chave PIX, onde você recebe o frete': 'pix@exemplo.test' };

async function comDuasEntregas(page: Page, segunda: Record<string, string> = SEGUNDA, outraColeta = false) {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await preencherDaFoto(page);
  await page.getByRole('button', { name: 'Corrigir Valor do frete' }).click();
  for (const [rotulo, valor] of Object.entries({ 'Distância da viagem (km)': '330', ...QUEM_PAGA })) await page.getByLabel(rotulo, { exact: true }).fill(valor);
  await page.getByRole('button', { name: 'Pôr outra entrega' }).click();
  if (outraColeta) await page.getByRole('radiogroup', { name: 'A carga da entrega 2 sai do mesmo lugar da primeira?' }).getByRole('radio', { name: 'Não' }).click();
  for (const [rotulo, valor] of Object.entries(segunda)) await digitar(page, rotulo, valor);
  await expect(page.getByRole('button', { name: `Cidade da entrega 2: ${segunda['Cidade do destinatário da entrega 2']} (` })).toBeVisible(); // é a de quem recebe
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

// As duas entregas vêm dos XML das NF-e (fictícias, assinadas com A1 fictício): nenhum dado delas se digita.
async function spMgRj(page: Page, onde = '') {
  test.slow();
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  const mandarXml = async (botao: RegExp, arquivo: string) => {
    const [seletor] = await Promise.all([page.waitForEvent('filechooser'), page.getByRole('button', { name: botao }).click()]);
    await seletor.setFiles(`e2e/${arquivo}`);
  };
  await mandarXml(/^(Enviar o arquivo da nota|Escolher o arquivo$)/, 'nfe-sp-bh.xml'); // no celular e no computador
  await page.getByRole('button', { name: 'Continuar', exact: true }).click({ timeout: 30_000 });
  await daFotoAoConferir(page, DA_PRIMEIRA_NOTA, true); // só o que a NF-e não traz: o valor do frete e o que a tela pedir
  await page.getByRole('button', { name: 'Corrigir Valor do frete' }).click();
  for (const [rotulo, valor] of Object.entries(QUEM_PAGA)) await page.getByLabel(rotulo, { exact: true }).fill(valor);
  await page.getByRole('button', { name: 'Pôr outra entrega' }).click();
  await page.getByRole('button', { name: 'Mandar de outro jeito da entrega 2' }).click();
  await mandarXml(/^Enviar o arquivo da nota \(XML ou PDF\) da entrega 2/, 'nfe-sp-rio.xml');
  await expect(page.getByRole('button', { name: 'Cidade da entrega 2: Rio de Janeiro (' })).toBeVisible();
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();
  await expect(page.getByText(/Vão sair 2 CT-e e 2 MDF-e/)).toBeVisible();
  await expect(page.getByText(/passando por MG|distância/)).toHaveCount(0);
  await page.getByText(/Vão sair 2 CT-e e 2 MDF-e/).evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await capturar(page, `entregas-sp-mg-rj${onde}`);

  // Mudar à mão: cada toque põe um estado, e o Rio fecha o caminho.
  await page.getByRole('button', { name: 'Corrigir Valor do frete' }).first().click();
  await expect(page.getByText('SP, MG, RJ')).toBeVisible();
  await page.getByRole('button', { name: 'Mudar o caminho' }).click();
  await page.getByRole('radio', { name: 'Minas Gerais' }).click();
  await page.getByRole('radio', { name: 'Rio de Janeiro' }).click();
  await expect(page.getByText('SP, MG, RJ')).toBeVisible();
  await page.getByRole('button', { name: 'Conferir', exact: true }).click();

  await page.getByRole('button', { name: /^Emitir/ }).click();
  await page.getByLabel('Números da averbação (um por linha)').fill('AVB123\nAVB456', { timeout: 60_000 });
  await page.getByRole('button', { name: 'Emitir o MDF-e' }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('img', { name: '2 CT-e, do frete: Autorizado. 2 MDF-e, da viagem: Autorizado.' })).toBeVisible();
  await capturar(page, `entregas-sp-mg-rj-autorizada${onde}`);

  // Um MDF-e por estado: cada arquivo diz de qual é, e quem entra na viagem aparece com a hora.
  await page.getByRole('button', { name: 'Abrir a Nota' }).click();
  for (const uf of ['MG', 'RJ']) {
    await expect(page.getByRole('button', { name: `Mandar o PDF da viagem de ${uf}` })).toBeVisible();
    await expect(page.getByRole('button', { name: `Mandar o XML do MDF-e de ${uf}` })).toBeVisible();
  }
  await page.getByRole('button', { name: 'Incluir condutor' }).click();
  await page.getByLabel('Nome do condutor').fill('MARIA DO VOLANTE');
  await page.getByLabel('CPF do condutor').fill('98765432100');
  await page.getByRole('button', { name: 'Incluir o condutor' }).click();
  await expect(page.getByText(/^Condutor incluído: MARIA DO VOLANTE, .*\d{1,2}[:h]\d{2}/)).toBeVisible({ timeout: 60_000 });
  await page.getByText(/^Condutor incluído: MARIA/).evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await capturar(page, `entregas-sp-mg-rj-condutor${onde}`);
  await page.getByRole('button', { name: 'Mandar o PDF da viagem de RJ' }).evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await capturar(page, `entregas-sp-mg-rj-arquivos${onde}`);
}

const SP_MG_RJ = 'coleta em São Paulo, entregas em Belo Horizonte e no Rio: o app monta o caminho, não pede distância e saem os 2 CT-e e os 2 MDF-e';

test(SP_MG_RJ, ({ page }) => spMgRj(page));

test.describe('no computador', () => {
  test.use({ viewport: { width: 1280, height: 800 }, isMobile: false, hasTouch: false });
  test(SP_MG_RJ, ({ page }) => spMgRj(page, '-computador'));
});

test('com 30 motoristas na frota, a Nota mostra 8 e acha os outros pelo nome', async ({ page }) => {
  await page.route(/rota\.nucleo\.empresa\.minha/, async (rota) => {
    const resposta = await rota.fetch();
    const corpo = await resposta.json();
    const nomes = ['ANTONIO', 'BRUNA', 'CARLOS', 'DENISE', 'EDSON', 'FATIMA', 'GERALDO', 'HELENA', 'IVAN', 'JOANA'];
    corpo.message.motoristas = nomes.flatMap((nome) => ['DA SERRA', 'DO PORTO', 'DA ESTRADA'].map((resto, i) => ({ name: `${nome}-${i}`, nome: `${nome} ${resto} FICTICIO`, cpf: '', celular: '' })));
    await rota.fulfill({ response: resposta, json: corpo });
  });
  await entrarNoApp(page, 'gestor_frota');
  await page.goto('/emissor/nota?mao=1');
  const motoristas = page.getByRole('radiogroup', { name: 'Qual motorista da frota dirige' });
  await expect(motoristas.getByRole('radio')).toHaveCount(8);
  await motoristas.scrollIntoViewIfNeeded();
  await capturar(page, 'nota-30-motoristas');
  await page.getByLabel('Procurar motorista').fill('joana do');
  await expect(motoristas.getByRole('radio')).toHaveCount(1);
  await motoristas.getByRole('radio', { name: /Joana do Porto/i }).click();
  await capturar(page, 'nota-30-motoristas-busca');
});
