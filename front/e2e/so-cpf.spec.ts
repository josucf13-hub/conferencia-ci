// Quem só tem CPF, com a CNTA fechada (30/12/2026): entre cidades, a Nota sai na Nota Fiscal Fácil, e o app guarda as chaves.
import { chave } from '../src/formatos';
import { capturar, chavesDaNff, entrarNoApp, expect, fotografarCaminhao, logins, pedidos, percorrerTelas, preencherDaFoto, soCpf, test } from './apoio';

let dados: ReturnType<typeof soCpf>;
test.beforeAll(() => {
  dados = soCpf(true);
});
test.afterAll(() => {
  soCpf(false); // os outros testes contam com a CNTA aberta
});

test('só com CPF: copia os dados para a Nota Fiscal Fácil, guarda as duas chaves e encerra', async ({ page }) => {
  await page.addInitScript(() => {
    const copiados: string[] = ((window as any).copiados = []);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (t: string) => void copiados.push(t) } });
  });
  await entrarNoApp(page, 'tac_cpf');
  await page.goto('/emissor/documentos');
  await expect(page.getByText('O que dá para fazer hoje')).toBeVisible();
  await expect(page.getByText('NFS-e na sua cidade')).toBeVisible(); // o e-CPF ligado no Desk
  await capturar(page, 'so-cpf-documentos');

  await page.goto(`/emissor/nota?nome=${dados.nota}`);
  await expect(page.getByText('Esta Nota ainda não vale')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Emitir', exact: true })).toHaveCount(0);
  await capturar(page, 'so-cpf-na-nff');
  // A tela mostra com pontos; para a NFF vai o valor cru.
  for (const rotulo of ['Chave da NF-e', 'Peso da carga (kg)', 'CPF do motorista', 'Valor do frete'])
    await page.getByRole('button').filter({ has: page.getByText(rotulo, { exact: true }) }).click();
  const copiados: string[] = await page.evaluate(() => (window as any).copiados);
  expect(copiados).toHaveLength(4);
  for (const [i, forma] of [/^[0-9A-Z]{44}$/, /^\d+,\d{2}$/, /^\d{11}$/, /^\d+,\d{2}$/].entries()) expect(copiados[i]).toMatch(forma);

  await page.getByLabel('Os 44 números da chave do CT-e').fill(dados.cte);
  await page.getByLabel('Os 44 números da chave do MDF-e').fill(dados.mdfe);
  await page.getByRole('button', { name: 'Guardar as chaves' }).click();
  await expect(page.getByText(`CT-e: ${chave(dados.cte)}.`)).toBeVisible();
  await capturar(page, 'so-cpf-guardada');

  await page.getByRole('button', { name: 'Já encerrei na NFF' }).click();
  await expect(page.getByText('Viagem encerrada').first()).toBeVisible();
});

test('só com CPF, do zero: cria a conta, se cadastra, monta a primeira Nota, emite na NFF e guarda as chaves', async ({ page }) => {
  test.slow();
  const novo = logins().novos.cpf;
  await entrarNoApp(page, 'novo-cpf', novo);
  await percorrerTelas(page);

  // Do pedido do certificado ao caminho de quem não tem CNPJ, sem voltar nem procurar.
  await page.goto('/emissor/inicio');
  await page.getByRole('link', { name: 'Ainda não tenho certificado' }).click();
  await capturar(page, 'certificado-nao-tenho');
  await page.getByRole('link', { name: /^Não tenho CNPJ/ }).filter({ visible: true }).click();
  await expect(page.getByRole('radio', { name: 'Só tenho CPF' })).toBeChecked();
  expect(await pedidos(page)).toEqual(['Celular', 'Nome', 'RNTRC', 'Chave PIX onde recebe o frete']); // sem certificado, o nome não tem de onde vir
  await page.getByLabel('Celular').fill('61988886666');
  await page.getByLabel('Nome', { exact: true }).fill('TAC CPF NOVO DEMONSTRACAO');
  await page.getByRole('textbox', { name: 'RNTRC' }).fill('87654321');
  await page.getByLabel('Chave PIX onde recebe o frete').fill(novo.email);
  await page.getByRole('button', { name: 'Salvar cadastro' }).click();
  await expect(page.getByText(/^Cadastro salvo/)).toBeVisible();
  await page.goto('/emissor/inicio');
  await expect(page.getByRole('link', { name: /Ajuda e chamados/ }).first()).toBeVisible();
  await expect(page.getByText('Falta o certificado para a primeira Nota')).toHaveCount(0);
  await page.goto('/emissor/documentos');
  await fotografarCaminhao(page);
  await expect(page.getByText(/dados de exemplo/)).toBeVisible({ timeout: 20_000 });
  const pedido = await pedidos(page); // a tela solta mostra também o que é opcional: o e-CPF da NFS-e e o seguro
  expect(pedido.filter((c) => /Placa|placa|caminhão|carroceria|Eixos/.test(c))).toEqual(['Peso do caminhão vazio (tara), em kg']);
  await page.getByLabel(/^Peso do caminhão vazio/).fill('8000');
  await page.getByRole('button', { name: 'Salvar veículo' }).click();
  await expect(page.getByText(/^QA[A-Z]/).first()).toBeVisible(); // a placa de exemplo que a foto trouxe
  await percorrerTelas(page);
  expect(await preencherDaFoto(page)).toEqual(['Valor do frete que você recebe (R$)']); // quem emite é a Nota Fiscal Fácil: o app só pede o que se copia para lá (_pendencias_da_nff)
  await expect(page.getByText('Esta Nota ainda não vale')).toBeVisible();
  await capturar(page, 'so-cpf-primeira-nota');
  const [cte, mdfe] = chavesDaNff(novo.cpf);
  await page.getByLabel('Os 44 números da chave do CT-e').fill(cte);
  await page.getByLabel('Os 44 números da chave do MDF-e').fill(mdfe);
  await page.getByRole('button', { name: 'Guardar as chaves' }).click();
  await expect(page.getByText(`CT-e: ${chave(cte)}.`)).toBeVisible();
});

test('pela CNTA, o autônomo vê no Conferir quanto cai na conta', async ({ page }) => {
  const { nota } = soCpf(true);
  soCpf(false); // a CNTA aberta: a mesma Nota agora sai pelo app
  await entrarNoApp(page, 'tac_cpf');
  await page.goto(`/emissor/nota?nome=${nota}`);
  await expect(page.getByRole('heading', { name: 'Quanto cai na conta' })).toBeVisible({ timeout: 30_000 });
  // Frete de R$ 1.500,00 pago por empresa: 11% e 2,5% sobre 20% dele, e nada de imposto de renda nesta faixa.
  for (const valor of [/^menos R\$\s33,00$/, /^menos R\$\s7,50$/, /^R\$\s1\.459,50$/]) await expect(page.getByText(valor)).toBeVisible();
  await expect(page.getByText('Quem paga desconta estes valores e recolhe por você.', { exact: false })).toBeVisible();
  await capturar(page, 'cnta-quanto-cai-na-conta');
});
