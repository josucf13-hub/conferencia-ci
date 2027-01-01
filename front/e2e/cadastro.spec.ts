import { a1DoNovo, capturar, entrarNoApp, pedidos, fotografarCaminhao, escolherArquivo, expect, logins, mandarFoto, percorrerTelas, preencherDaFoto, test } from './apoio';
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
  await expect(page.getByText(new RegExp(`^${novo.razao_social}, CNPJ ${pontuar(novo.cnpj).replace(/[./]/g, '\\$&')}$`))).toBeVisible({ timeout: 15_000 });
  await capturar(page, 'cadastro-voce');
  // Parou no meio e voltou: nada quebra, e Documentos abre no passo seguinte, sem perguntar de novo como emite.
  await percorrerTelas(page, ['inicio', 'notas', 'plano', 'eu', 'empresa', 'nota', 'documentos']);
  await expect(page.getByRole('heading', { name: 'Passo 2 de 3: Confira os seus dados' })).toBeVisible();

  // O regime e o endereço vêm da Receita, a inscrição da SEFAZ e o nome do certificado: é só conferir.
  await expect(page.getByRole('button', { name: 'Regime da empresa: MEI, segundo a Receita. Trocar' })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Inscrição estadual: \d+\. Trocar$/ })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('button', { name: /^Nome: .+\. Trocar$/ })).toBeVisible();
  // shortcut: a tabela da ANTT não está neste site, e o RNTRC conta como campo; com ela carregada, são dois.
  expect(await pedidos(page)).toEqual(['Celular', 'RNTRC', 'Chave PIX onde recebe o frete']);
  await capturar(page, 'cadastro-confira');
  await page.getByLabel('Celular').fill('61988887777');
  await page.getByRole('textbox', { name: 'RNTRC' }).fill('12345678');
  await page.getByRole('button', { name: pontuar(novo.cnpj) }).click(); // o CNPJ é a chave PIX, com um toque
  await expect(page.getByRole('button', { name: /^Chave PIX onde recebe o frete: / })).toBeVisible(); // a conferência do RNTRC não empurra a tela embaixo do toque
  await expect(page.getByText(/Confirmado na ANTT/)).toBeVisible({ timeout: 20_000 });
  // O toque no valor abre a edição ali mesmo.
  await page.getByRole('button', { name: /^Nome: / }).click();
  await page.getByLabel('Nome', { exact: true }).fill('TAC NOVO DEMONSTRACAO');
  await page.getByRole('button', { name: 'Vim por uma associação ou sindicato' }).click();
  await page.getByRole('radio', { name: 'Entidade de demonstração' }).click();
  await page.getByRole('button', { name: 'Salvar e continuar' }).click();
  await expect(page.getByRole('heading', { name: 'Passo 3 de 3: Caminhão' })).toBeVisible();
  // Fechou o app no passo 3: Documentos e a falta do caminhão no Início voltam a ele.
  await page.goto('/emissor/documentos');
  await expect(page.getByRole('heading', { name: 'Passo 3 de 3: Caminhão' })).toBeVisible();
  await page.goto('/emissor/inicio');
  await page.getByRole('link', { name: /Falta cadastrar um/ }).filter({ visible: true }).first().click();
  await expect(page.getByRole('heading', { name: 'Passo 3 de 3: Caminhão' })).toBeVisible();

  // O documento do caminhão preenche tudo menos o peso vazio, que não está nele.
  await fotografarCaminhao(page);
  await expect(page.getByText(/dados de exemplo/)).toBeVisible({ timeout: 20_000 });
  expect(await pedidos(page)).toEqual(['Peso do caminhão vazio (tara), em kg']);
  await capturar(page, 'cadastro-caminhao-lido');
  await page.getByLabel(/tara/).fill('8500');
  await page.getByRole('button', { name: /^Placa: / }).click();
  await page.getByLabel('Placa', { exact: true }).fill('NOV1');
  await page.getByRole('button', { name: 'Salvar veículo' }).click();
  await expect(page.getByText('Placa inválida.')).toBeInViewport(); // junto do botão, sem rolar
  await capturar(page, 'cadastro-placa-invalida');
  expect(erros.splice(0)).toEqual([expect.stringMatching(/status of 417/)]); // a recusa da placa, e só ela
  await page.getByLabel('Placa', { exact: true }).fill('NOV1A23');
  await expect(page.getByRole('button', { name: 'Estado da placa: Goiás (GO). Trocar' })).toBeVisible();
  await capturar(page, 'cadastro-caminhao');
  await page.getByRole('button', { name: 'Salvar veículo' }).click();
  await expect(page).toHaveURL(/\/inicio$/);

  await percorrerTelas(page);
  // A viagem: o frete, o CIOT e o seguro, que só a primeira Nota pede. Quem gerou o CIOT já vem com quem paga o frete.
  expect(await preencherDaFoto(page)).toEqual(['Valor do frete que você recebe (R$)', 'CIOT', 'Seguradora', 'Número da apólice']);
  await expect(page.getByRole('heading', { name: 'Confira a sua Nota' })).toBeVisible();
  await expect(page.getByText('RNTRC e CIOT: a ANTT confirmou.')).toBeVisible({ timeout: 20_000 });
  await capturar(page, 'primeira-nota-conferir');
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
  await expect(page.getByRole('heading', { name: 'Passo 2 de 3: Confira os seus dados' })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Inscrição estadual: \d+\. Trocar$/ })).toBeVisible({ timeout: 20_000 });
  await capturar(page, 'falta-o-cadastro');
  await page.getByLabel('Celular').fill('61988886666');
  await page.getByRole('textbox', { name: 'RNTRC' }).fill('12345679');
  await page.getByRole('button', { name: 'Salvar e continuar' }).click();

  await expect(page.getByRole('heading', { name: 'Caminhão', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Preencher à mão' }).click();
  await page.getByRole('button', { name: 'Tipo do caminhão: escolher' }).click();
  await page.getByRole('radio', { name: 'Truck' }).click();
  await page.getByRole('button', { name: 'Tipo da carroceria: escolher' }).click();
  await page.getByRole('radio', { name: 'Baú' }).click();
  await page.getByLabel('Placa', { exact: true }).fill('DIR1E23');
  await page.getByLabel(/tara/).fill('8500');
  await page.getByRole('button', { name: 'Salvar veículo' }).click();

  // De volta à Nota, a mesma foto é lida, sem pedir outra.
  await page.getByRole('button', { name: 'Continuar', exact: true }).click({ timeout: 30_000 });
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeVisible();
  await expect(page.getByLabel('Produto', { exact: true })).toHaveCount(0); // veio da DANFE
  await expect(page.getByText(/Faça o seu cadastro/)).toHaveCount(0);
  await capturar(page, 'falta-so-isto-depois-do-cadastro');
});
