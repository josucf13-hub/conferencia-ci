import { a1DoNovo, capturar, ciotDoApp, codigoDoConvite, emitirPorEsteAparelho, entrarNoApp, escolherArquivo, expect, linkDoEmail, logins, mandarFoto, pedidos, receberPdf, semViagemAberta, test } from './apoio';
import { FRETE, pelaApi } from './frete';
const pontuar = (c: string) => c.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, '$1.$2.$3/$4-$5'); // o CNPJ na tela vai pontuado

test('a Empresa manda a Nota preparada; o TAC devolve, depois aceita, emite e baixa os documentos', async ({ page, outraPagina }) => {
  await entrarNoApp(page, 'gestor_sem_frota');
  await page.goto('/emissor/preparadas');
  const link = page.getByRole('link', { name: /Goiânia/ }).first();
  await expect(link).toBeVisible();
  await capturar(page, 'preparadas');
  const endereco = await link.getAttribute('href');

  const tac = await outraPagina();
  await entrarNoApp(tac, 'tac_cnpj');
  const doEmail = await linkDoEmail(logins().pessoas.tac_cnpj.email, '/emissor/preparada?c=');
  await tac.goto(doEmail);
  await tac.getByLabel('O que está errado').fill('O valor do frete combinado foi outro.');
  await tac.getByRole('button', { name: 'Devolver à Empresa' }).click();
  await expect(tac.getByText(/Devolvida/).first()).toBeVisible();
  await capturar(tac, 'preparada-devolvida');

  await page.goto(endereco!);
  await page.getByRole('button', { name: 'Mandar de novo ao TAC' }).click();
  await expect(page.getByText(/Mandada ao TAC, esperando ele conferir/)).toBeVisible();

  await emitirPorEsteAparelho(tac, 'tac_cnpj');
  await semViagemAberta(tac); // antes do link: ele vale uma vez só, e isto recarrega a tela
  await tac.goto(await linkDoEmail(logins().pessoas.tac_cnpj.email, '/emissor/preparada?c='));
  await tac.getByRole('button', { name: 'Aceitar' }).click();
  await tac.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(tac.getByText(/^De .*\. Aceita pelo TAC\./)).toBeVisible({ timeout: 30_000 });
  await expect(tac.getByText('Autorizada', { exact: true })).toBeVisible({ timeout: 30_000 }); // antes disso a tela da Empresa troca os botões no meio
  await capturar(tac, 'preparada-emitida');

  // A Empresa acompanha a Nota e baixa o PDF e o XML para a contabilidade.
  await page.goto(endereco!);
  await page.getByRole('link', { name: 'Situação, DACTE, DAMDFE e XML' }).click();
  for (const botao of ['Mandar o PDF do frete', 'Mandar o PDF da viagem']) {
    await receberPdf(page, botao);
  }
  const xml = await page.request.get(page.url().replace(/\/emissor\/nota\?nome=/, '/api/method/rota.emissor.emissao.baixar?formato=xml&tipo=CT-e&nota='));
  expect(await xml.text()).toContain('<protCTe');
  await capturar(page, 'preparada-pela-empresa');
});

test('a pessoa nova cadastra a Empresa com o A1 dela', async ({ page }) => {
  const nova = logins().novos.empresa;
  await entrarNoApp(page, 'nova empresa', nova);
  await page.goto('/emissor/empresa');
  const a1 = a1DoNovo('empresa');
  await escolherArquivo(page, 'Escolher arquivo .pfx', 'a1-empresa-ficticia.pfx', a1.pfx);
  await page.getByLabel('Senha do certificado').fill(a1.senha);
  await page.getByRole('checkbox', { name: /uso do certificado A1/ }).click();
  await page.getByRole('button', { name: 'Cadastrar Empresa' }).click();
  await expect(page.getByRole('heading', { name: nova.razao_social })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(`CNPJ ${pontuar(nova.cnpj)}. Você é Gestor e pode emitir.`)).toBeVisible();
  await capturar(page, 'empresa-cadastrada');
});

test('a Empresa começa a Nota pela foto da DANFE e digita só o que não está em lugar nenhum', async ({ page }) => {
  await entrarNoApp(page, 'gestor_frota');
  await page.goto('/emissor/nota');
  await mandarFoto(page);
  await page.getByRole('button', { name: 'Continuar', exact: true }).click({ timeout: 30_000 });
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeVisible();
  expect(await pedidos(page)).toEqual(['Valor do frete que você recebe (R$)', 'CIOT']); // o seguro é o da Empresa, e a chave PIX, a da última Nota dela
  await capturar(page, 'frota-falta-so-isto');
});

test('o Gestor convida, a pessoa nova entra com código, aceita e emite pela frota com o CIOT', async ({ page, outraPagina }) => {
  const motorista = logins().motorista;
  await entrarNoApp(page, 'gestor_frota');
  await page.goto('/emissor/empresa');
  await page.getByRole('link', { name: /^Equipe do escritório/ }).click();
  await page.getByRole('link', { name: 'Adicionar pessoa' }).click();
  await page.getByLabel('CPF de quem você convida').fill(motorista.cpf);
  await page.getByLabel('E-mail de quem você convida').fill(motorista.email);
  await page.getByRole('radio', { name: 'Operador', exact: true }).click();
  await page.getByRole('checkbox', { name: 'Pode emitir' }).click();
  await page.getByRole('button', { name: 'Mandar convite', exact: true }).click();
  await expect(page.getByText('Convite enviado por e-mail.')).toBeVisible();
  await capturar(page, 'empresa-convite');

  const novo = await outraPagina();
  await entrarNoApp(novo, 'motorista', motorista);
  await novo.goto('/emissor/empresa');
  await novo.getByLabel(/^Código do convite da /).fill(await codigoDoConvite(motorista.email));
  await novo.getByRole('button', { name: /^Aceitar o convite da / }).click();
  await expect(novo.getByText('Você entrou na equipe.')).toBeVisible();

  await novo.goto('/emissor/nota');
  await novo.getByRole('button', { name: 'Preencher à mão' }).click();
  await novo.getByRole('radio', { name: 'DEM3C03' }).click();
  await novo.getByRole('radio', { name: 'JOAO MOTORISTA DEMONSTRACAO' }).click();
  await capturar(novo, 'frota-nova');
  // O resto do frete vai pela mesma API que o formulário chama ao salvar, com o caminhão e o motorista escolhidos.
  const daFrota = async () => {
    const { veiculos, motoristas } = await pelaApi(novo, 'nucleo.empresa.minha');
    return { ...FRETE, veiculo: veiculos.find((v: { placa: string }) => v.placa === 'DEM3C03').name, motorista: motoristas[0].name };
  };
  await semViagemAberta(novo);
  const { name: nome } = await pelaApi(novo, 'emissor.emissao.salvar', await daFrota());
  await novo.goto(`/emissor/nota?nome=${nome}`);
  await novo.getByRole('button', { name: /^Corrigir / }).first().click(); // a Nota guardada abre no Conferir
  await expect(novo.getByRole('textbox', { name: 'CIOT', exact: true })).toHaveValue('123456789012');
  await novo.getByRole('button', { name: 'Conferir' }).click();
  await novo.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(novo.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
  await novo.getByRole('button', { name: 'Abrir a Nota' }).click();
  await expect(novo.getByText(/^CT-e.* autorizado$/)).toBeVisible({ timeout: 30_000 });
  await capturar(novo, 'frota-emitida');

  // Com mais de 3 caminhões, a Empresa não digita CIOT: o app gera e declara na ANTT (#89).
  for (const placa of ['QUA4R44', 'CIN5C55']) {
    await pelaApi(page, 'nucleo.empresa.salvar_veiculo', { tipo: 'Tração', placa, tara: 9000, tp_rod: '01', tp_car: '02', uf: 'GO', proprietario_sou_eu: 1 });
  }
  ciotDoApp(true);
  await semViagemAberta(novo); // a da Nota de cima
  try {
    const { name: gerada } = await pelaApi(novo, 'emissor.emissao.salvar', { ...(await daFrota()), ciot: '', ciot_documento: '', distancia_km: 880 });
    await novo.goto(`/emissor/nota?nome=${gerada}`);
    await novo.getByRole('button', { name: 'Emitir', exact: true }).click();
    await expect(novo.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
    const lida = await pelaApi(novo, `emissor.emissao.ler?nota=${gerada}`);
    expect([lida.ciot_gerado, lida.ciot_situacao]).toEqual([1, 'Declarado']);
    await novo.getByRole('button', { name: 'Abrir a Nota' }).click();
    await expect(novo.getByText(lida.ciot).first()).toBeVisible();
    await capturar(novo, 'frota-ciot-gerado');
  } finally {
    ciotDoApp(false);
  }
});
