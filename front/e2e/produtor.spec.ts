import { a1DoNovo, capturar, comoAdministrador, digitar, entrarNoApp, escolherArquivo, expect, logins, test } from './apoio';

test('o produtor rural entra com o e-CPF, sem CNPJ, e vê o aviso com a chave desligada no Desk', async ({ page }) => {
  const novo = logins().novos.produtor;
  await entrarNoApp(page, 'novo produtor', novo);
  await page.goto('/emissor/empresa');
  await page.getByRole('radio', { name: 'Produtor rural com CPF' }).click();
  await capturar(page, 'produtor-entrar');
  const a1 = a1DoNovo('produtor');
  await escolherArquivo(page, 'Escolher o e-CPF (.pfx)', 'e-cpf-ficticio.pfx', a1.pfx);
  await page.getByLabel('Senha do e-CPF').fill(a1.senha);
  await page.getByRole('checkbox', { name: /uso do certificado A1/ }).click();
  await page.getByRole('button', { name: 'Entrar como produtor rural' }).click();
  await expect(page.getByRole('heading', { name: novo.razao_social })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/CNPJ/)).toHaveCount(0);

  const endereco = {
    Rua: 'Fazenda Fictícia', 'Número': 'S/N', Bairro: 'Zona Rural', Cidade: 'Goiânia',
    CEP: '74000000',
  };
  for (const [rotulo, valor] of Object.entries(endereco)) await digitar(page, rotulo, valor); // a cidade escolhida traz a UF
  await page.getByRole('button', { name: 'Salvar endereço' }).click();
  await expect(page.getByText('Dados salvos.')).toBeVisible();
  await capturar(page, 'produtor-cadastrado');
  await page.getByRole('link', { name: 'Abrir o Frete' }).click();
  await expect(page.getByRole('link', { name: 'Publicar uma Carga' })).toBeVisible();
  await capturar(page, 'produtor-frete');

  const admin = await comoAdministrador();
  const chave = (ligado: number) => admin.put('/api/resource/Configuracao do Emissor/Configuracao do Emissor', { data: { produtor_rural_ligado: ligado } });
  expect((await chave(0)).ok()).toBeTruthy();
  try {
    await page.goto('/emissor/empresa');
    await expect(page.getByText(/está desligado\. O que você já contratou segue até o fim/)).toBeVisible();
    await capturar(page, 'produtor-desligado');
    await page.getByRole('link', { name: 'Abrir o Frete' }).click();
    // A tela Empresa continua montada, escondida, com o mesmo aviso.
    await expect(page.getByText(/está desligado\. O que você já contratou segue até o fim/).filter({ visible: true })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Meus Fretes' })).toBeVisible(); // o que foi contratado não fica preso
    await capturar(page, 'produtor-desligado-frete');
  } finally {
    await chave(1);
  }
});
