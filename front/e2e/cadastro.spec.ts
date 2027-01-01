import { a1DoNovo, capturar, entrarNoApp, escolherArquivo, expect, logins, mandarFoto, percorrerTelas, preencherDaFoto, test } from './apoio';
const pontuar = (c: string) => c.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, '$1.$2.$3/$4-$5'); // o CNPJ na tela vai pontuado

test('o caminhoneiro com CNPJ novo entra com código, se cadastra, envia o A1, emite a primeira Nota, ganha o teste grátis e assina', async ({ page, erros }) => {
  test.slow(); // o caminho inteiro de quem chega, com todas as telas abertas antes, no meio e depois do cadastro
  const novo = logins().novos.tac;
  await entrarNoApp(page, 'novo', novo);
  await percorrerTelas(page);
  await page.goto('/emissor/documentos');
  await page.getByRole('radio', { name: 'Tenho CNPJ' }).click();
  const a1 = a1DoNovo('tac');
  await escolherArquivo(page, 'Escolher o arquivo', 'a1-ficticio.pfx', a1.pfx);
  await page.getByLabel('Senha do certificado').fill(a1.senha);
  await expect(page.getByText(/PIN/)).toHaveCount(0); // a proteção é desligada por padrão
  await page.getByRole('checkbox', { name: /uso do certificado A1/ }).click();
  await page.getByRole('button', { name: 'Enviar certificado' }).click();
  await expect(page.getByText(new RegExp(`^${novo.razao_social}, CNPJ ${pontuar(novo.cnpj!).replace(/[./]/g, '\\$&')}$`))).toBeVisible({ timeout: 15_000 });
  await capturar(page, 'cadastro-voce');
  // Parou no meio e voltou: nada quebra, e Documentos abre no passo seguinte, sem perguntar de novo como emite.
  await percorrerTelas(page, ['inicio', 'notas', 'plano', 'eu', 'empresa', 'nota', 'documentos']);
  await expect(page.getByRole('heading', { name: 'Passo 2 de 4: Você' })).toBeVisible();

  await expect(page.getByRole('radio', { name: 'MEI', exact: true })).toBeChecked(); // o regime e o endereço vêm da Receita
  await page.getByLabel('Inscrição estadual').fill('123456789');
  await page.getByRole('radio', { name: 'Não, este é o primeiro' }).click();
  await page.getByLabel('Celular').fill('61988887777');
  await page.getByLabel('Nome', { exact: true }).fill('TAC NOVO DEMONSTRACAO');
  await page.getByRole('textbox', { name: 'RNTRC' }).fill('12345678');
  await page.getByRole('radio', { name: 'Sim, é o da empresa' }).click();
  await page.getByLabel('Chave PIX onde recebe o frete').fill(novo.email);
  await page.getByRole('button', { name: 'Vim por uma associação ou sindicato' }).click();
  await page.getByRole('radio', { name: 'Entidade de demonstração' }).click();
  await page.getByRole('checkbox', { name: /^Autorizo o Fechou Frete a guardar/ }).click(); // sem a autorização, a Entidade não é gravada (#118)
  await page.getByRole('button', { name: 'Salvar e continuar' }).click();
  await expect(page.getByRole('heading', { name: 'Passo 3 de 4: Caminhão' })).toBeVisible();
  // Fechou o app no passo 3: Documentos e a falta do caminhão no Início voltam a ele.
  await page.goto('/emissor/documentos');
  await expect(page.getByRole('heading', { name: 'Passo 3 de 4: Caminhão' })).toBeVisible();
  await page.goto('/emissor/inicio');
  await page.getByRole('link', { name: /Falta cadastrar um/ }).filter({ visible: true }).first().click();
  await expect(page.getByRole('heading', { name: 'Passo 3 de 4: Caminhão' })).toBeVisible();

  await page.getByRole('radio', { name: 'Truck' }).click();
  await page.getByRole('radio', { name: 'Baú' }).click();
  await page.getByLabel(/tara/).fill('8500');
  await page.getByLabel('Placa', { exact: true }).fill('NOV1');
  await page.getByRole('button', { name: 'Salvar veículo' }).click();
  await expect(page.getByText('Placa inválida.')).toBeInViewport(); // junto do botão, sem rolar
  await capturar(page, 'cadastro-placa-invalida');
  expect(erros.splice(0)).toEqual([expect.stringMatching(/status of 417/)]); // a recusa da placa, e só ela
  await page.getByLabel('Placa', { exact: true }).fill('NOV1A23');
  await expect(page.getByRole('button', { name: 'Estado da placa: Goiás (GO). Trocar' })).toBeVisible();
  await capturar(page, 'cadastro-caminhao');
  await page.getByRole('button', { name: 'Salvar veículo' }).click();
  await expect(page.getByRole('heading', { name: 'Passo 4 de 4: Seguro' })).toBeVisible();
  await page.goto('/emissor/documentos');
  await page.getByRole('button', { name: 'Não tenho apólice, terminar' }).click();
  await expect(page).toHaveURL(/\/inicio$/);

  await percorrerTelas(page);
  await preencherDaFoto(page);
  await expect(page.getByRole('heading', { name: 'Confira a sua Nota' })).toBeVisible();
  await page.getByRole('button', { name: 'Emitir', exact: true }).click();
  // Sem averbação ainda: o CT-e sai, e a tela diz o que falta para o MDF-e.
  await expect(page.getByText(/Você ainda não pode sair/).first()).toBeVisible({ timeout: 30_000 });
  await capturar(page, 'primeira-nota-averbacao');
  await page.getByLabel('Número da averbação').fill('12345');
  await page.getByRole('button', { name: 'Emitir o MDF-e' }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
  await capturar(page, 'primeira-nota');

  await page.goto('/emissor/plano');
  await expect(page.getByText(/^Acaba em \d{2}\/\d{2}\/\d{4}$/)).toBeVisible();
  await capturar(page, 'plano-teste');
  await page.getByRole('button', { name: 'Assinar', exact: true }).click(); // a página do Asaas não abre: o teste bloqueia hosts de fora
  await expect(page.getByRole('heading', { name: /^(Plano assinado|Seu plano está em dia)$/ })).toBeVisible();
  await capturar(page, 'plano-assinado');
});

test('do certificado direto à DANFE, sem caminhão: o app pede só o que falta do cadastro e volta para Falta só isto', async ({ page }) => {
  test.slow();
  const novo = logins().novos.direto;
  await entrarNoApp(page, 'direto', novo);
  await page.getByRole('link', { name: 'Enviar o certificado' }).click();
  const a1 = a1DoNovo('direto');
  await escolherArquivo(page, 'Escolher o arquivo', 'a1-ficticio.pfx', a1.pfx);
  await page.getByLabel('Senha do certificado').fill(a1.senha);
  await page.getByRole('checkbox', { name: /uso do certificado A1/ }).click();
  await page.getByRole('button', { name: 'Enviar certificado' }).click();
  await expect(page.getByRole('heading', { name: 'Certificado recebido' })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole('link', { name: 'Continuar o cadastro' })).toBeVisible();
  await capturar(page, 'certificado-recebido');

  // Em vez de continuar o cadastro, vai ao Início e manda a DANFE.
  await page.goto('/emissor/inicio');
  await page.getByRole('link', { name: 'Mandar de outro jeito' }).click();
  await mandarFoto(page);
  await expect(page.getByText(/^Falta isto do seu cadastro/)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Passo 2 de 4: Você' })).toBeVisible();
  await capturar(page, 'falta-o-cadastro');
  await page.getByLabel('Inscrição estadual').fill('123456789');
  await page.getByRole('radio', { name: 'Não, este é o primeiro' }).click();
  await page.getByLabel('Celular').fill('61988886666');
  await page.getByLabel('Nome', { exact: true }).fill('TAC DIRETO DEMONSTRACAO');
  await page.getByRole('textbox', { name: 'RNTRC' }).fill('12345679');
  await page.getByRole('radio', { name: 'Sim, é o da empresa' }).click();
  await page.getByRole('button', { name: 'Salvar e continuar' }).click();

  await expect(page.getByRole('heading', { name: 'Caminhão', exact: true })).toBeVisible();
  await page.getByRole('radio', { name: 'Truck' }).click();
  await page.getByRole('radio', { name: 'Baú' }).click();
  await page.getByLabel('Placa', { exact: true }).fill('DIR1E23');
  await page.getByLabel(/tara/).fill('8500');
  await page.getByRole('button', { name: 'Salvar veículo' }).click();

  // De volta à Nota, a mesma foto é lida, sem pedir outra.
  await page.getByRole('button', { name: 'Continuar' }).click({ timeout: 30_000 });
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeVisible();
  await expect(page.getByLabel('Produto', { exact: true })).toHaveCount(0); // veio da DANFE
  await expect(page.getByText(/Faça o seu cadastro/)).toHaveCount(0);
  await capturar(page, 'falta-so-isto-depois-do-cadastro');
});
