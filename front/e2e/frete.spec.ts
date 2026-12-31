import type { Page } from '@playwright/test';

import { capturar, comoAdministrador, emitirPorEsteAparelho, entrarNoApp, expect, semSinal, semViagemAberta, test } from './apoio';

// O caminho do Frete com as duas pessoas ao mesmo tempo, cada uma no navegador dela, tudo por toque na tela (#127).
// Os lugares são os do seed (rota/frete/demonstracao.py): coleta em Goiânia e entrega em Araguari.
const COLETA = { latitude: -16.68, longitude: -49.26, accuracy: 12 };
const ENTREGA = { latitude: -18.6475, longitude: -48.1933, accuracy: 12 };
const ROTA = 'Goiânia/GO para Araguari/MG';
const GUARDADO = /^Sem sinal: o que você registrou na Viagem está guardado neste aparelho/;

const dia = (daqui: number) => {
  const d = new Date();
  d.setDate(d.getDate() + daqui);
  return d.toLocaleDateString('pt-BR');
};

/** No computador o menu do lado tem o mesmo link, e vem antes. */
const atalho = (page: Page, nome: string) => page.getByRole('link', { name: nome, exact: true }).last();

/** Entra no Frete e abre a tela pelo link. As telas do Frete leem ao abrir e nenhuma atualiza quando a outra pessoa age:
 * para ver o que mudou, a pessoa abre a tela de novo, e o teste também. */
async function abrirNoFrete(page: Page, link: string) {
  await page.goto('/emissor/frete');
  await atalho(page, link).click();
}

const segurar = (page: Page, botao: string) => page.getByRole('button', { name: botao, exact: true }).click({ delay: 1200 }); // 1 s e uma folga
const situacao = (page: Page, qual: string) => expect(page.getByRole('status').filter({ hasText: new RegExp(`^${qual}\\. `) })).toBeVisible({ timeout: 15_000 });

/** Quem dirige está neste ponto, com a câmera e a localização liberadas. */
async function estarEm(page: Page, ponto: typeof COLETA) {
  await page.context().grantPermissions(['camera', 'geolocation']);
  await page.context().setGeolocation(ponto);
}

async function fotografar(page: Page) {
  const tirar = page.getByRole('button', { name: 'Tirar a foto e registrar' });
  await expect(tirar).toBeEnabled({ timeout: 15_000 }); // só libera com a câmera pronta
  await tirar.click();
}

async function digitar(page: Page, campos: Record<string, string>) {
  for (const [rotulo, valor] of Object.entries(campos)) await page.getByLabel(rotulo, { exact: true }).fill(valor);
}

async function digitarOCiot(empresa: Page, numero: string) {
  await expect(empresa.getByLabel('CPF ou CNPJ de quem gerou')).not.toHaveValue(''); // o app sugere quem gerou e a data
  await empresa.getByLabel('Número do CIOT (12 números)').fill(numero);
  await empresa.getByRole('button', { name: 'Guardar o CIOT' }).click();
  await expect(empresa.getByText(`${numero}, do caminhão`)).toBeVisible();
}

test('a Empresa publica, o Caminhoneiro leva, emite, entrega e marca que recebeu', async ({ page: joao, outraPagina }) => {
  test.setTimeout(300_000); // duas pessoas, a Viagem inteira e a emissão no worker
  const empresa = await outraPagina();
  await entrarNoApp(joao, 'tac_cnpj');
  await emitirPorEsteAparelho(joao, 'tac_cnpj');
  await entrarNoApp(empresa, 'gestor_sem_frota');
  await semViagemAberta(joao); // com o MDF-e do seed aberto na mesma placa, a próxima não sai

  // A Empresa entra no Frete pelo Início e publica a Carga.
  await empresa.goto('/emissor/inicio');
  await empresa.getByRole('link', { name: 'Abrir o Frete' }).last().click();
  await expect(empresa.getByText('Seu cadastro está em ordem para o Frete.')).toBeVisible();
  await capturar(empresa, 'frete-inicio-empresa');
  await atalho(empresa, 'Publicar uma Carga').click();
  for (const [parada, cep, municipio, uf, ponto, quando, internet] of [
    ['coleta', '74000-000', 'Goiânia', 'GO', COLETA, dia(47), 'Sim'],
    ['entrega', '38440-000', 'Araguari', 'MG', ENTREGA, dia(49), 'Não'],
  ] as const) {
    await digitar(empresa, {
      [`CEP da ${parada}`]: cep, [`Município da ${parada}`]: municipio, [`UF da ${parada}`]: uf, [`Endereço da ${parada}`]: 'Rua Fictícia, 100',
      [`Janela da ${parada}: início (dia/mês/ano hora:minuto)`]: `${quando} 08:00`, [`Janela da ${parada}: fim (dia/mês/ano hora:minuto)`]: `${quando} 18:00`,
      [`Localização da ${parada} copiada do mapa`]: `${ponto.latitude}, ${ponto.longitude}`,
    });
    await empresa.getByRole('button', { name: `Usar a localização colada na ${parada}` }).click();
    await expect(empresa.getByText(`Local da ${parada} confirmado: ${ponto.latitude}, ${ponto.longitude}`)).toBeVisible();
    await empresa.getByRole('radiogroup', { name: `Tem internet na ${parada}` }).getByRole('radio', { name: internet, exact: true }).click();
  }
  await digitar(empresa, { 'Eixos do veículo': '3', 'Veículo exigido': 'Carreta de 3 eixos', Produto: 'Arroz em sacas', NCM: '10063021', 'Peso (kg)': '30000' });
  await empresa.getByRole('button', { name: 'Ver o piso da ANTT' }).click();
  await expect(empresa.getByText(/^Piso da ANTT para esta rota: R\$/)).toBeVisible();
  await digitar(empresa, { 'Valor do frete (R$)': '6000', 'Adiantamento (R$)': '1800', 'Prazo para pagar (dias úteis, no máximo 30)': '10' });
  await capturar(empresa, 'frete-publicar');
  await empresa.getByRole('button', { name: 'Publicar no Mural' }).click();
  const publicada = empresa.getByText(/^A Carga CARGA-\d+ já está no Mural\.$/);
  await expect(publicada).toBeVisible({ timeout: 15_000 });
  const carga = (await publicada.innerText()).match(/CARGA-\d+/)![0];

  // O Caminhoneiro acha a Carga no Mural e se candidata.
  await joao.goto('/emissor/frete');
  await expect(joao.getByText('Seu cadastro está em ordem para o Frete.')).toBeVisible();
  await capturar(joao, 'frete-inicio-caminhoneiro');
  await atalho(joao, 'Mural de Cargas').click();
  const noMural = joao.getByRole('link').and(joao.locator(`a[href$="c=${carga}"]`));
  await expect(noMural).toHaveAccessibleName(new RegExp(`${ROTA}.*Empresa escolhe\\.$`));
  await expect(noMural).toContainText(ROTA);
  await capturar(joao, 'frete-mural');
  await noMural.click();
  await joao.getByRole('button', { name: 'Candidatar-me' }).click();
  await expect(joao.getByText('Candidatura enviada. A Empresa vai ver o seu perfil e escolher.')).toBeVisible();
  await capturar(joao, 'frete-candidatura');

  // A Empresa vê o candidato, contrata e informa o CIOT e o Vale-Pedágio.
  await empresa.getByRole('link', { name: 'Ver Minhas Cargas' }).click();
  const minha = empresa.getByRole('article', { name: `Carga ${carga}`, exact: true }).getByRole('link', { name: `${ROTA}: Publicada` });
  await expect(minha).toBeVisible();
  await capturar(empresa, 'frete-minhas-cargas');
  await minha.click();
  await expect(empresa.getByRole('article', { name: /^Candidato / })).toHaveCount(1);
  await capturar(empresa, 'frete-candidatos');
  await empresa.getByRole('button', { name: /^Contratar / }).click();
  await expect(empresa.getByText('Frete contratado', { exact: true })).toBeVisible({ timeout: 15_000 });
  await digitarOCiot(empresa, '700000000127');
  await digitar(empresa, { 'CNPJ da fornecedora do Vale-Pedágio': '11.222.333/0001-81', 'Número do comprovante': '555000127', 'Valor do Vale-Pedágio (R$)': '210,50' });
  await empresa.getByRole('button', { name: 'Guardar o Vale-Pedágio' }).click();
  await expect(empresa.getByText(/comprovante 555000127/)).toBeVisible();
  await capturar(empresa, 'frete-contratado');

  // Cada um acha o Frete desta Carga em Meus Fretes: o seed deixa outros na mesma rota.
  const oFrete = (page: Page) => page.getByRole('article', { name: /^Frete / }).filter({ has: page.locator(`a[href$="c=${carga}"]`) });
  const abrirAViagem = async (page: Page) => {
    await abrirNoFrete(page, 'Meus Fretes');
    await oFrete(page).getByRole('link', { name: 'Abrir a Viagem' }).click();
  };
  const naEmpresa = async (parada: 1 | 2, ...textos: (string | RegExp)[]) => {
    await abrirAViagem(empresa);
    for (const texto of textos) await expect(empresa.getByRole('article', { name: `Parada ${parada}` })).toContainText(texto);
  };

  // Check-in na coleta, com a foto e a localização.
  await estarEm(joao, COLETA);
  await abrirNoFrete(joao, 'Meus Fretes');
  await expect(oFrete(joao).getByRole('link', { name: `${ROTA}: Contratado` })).toBeVisible();
  await capturar(joao, 'frete-meus-fretes-caminhoneiro');
  const frete = (await oFrete(joao).getAttribute('aria-label'))!;
  await oFrete(joao).getByRole('link', { name: 'Abrir a Viagem' }).click();
  await situacao(joao, 'Atribuída');
  await expect(joao.getByText(/Você está no local\.$/)).toBeVisible();
  await capturar(joao, 'frete-viagem');
  await segurar(joao, 'Sair para a coleta');
  await situacao(joao, 'A caminho da coleta');
  await segurar(joao, 'Cheguei');
  await expect(joao.getByRole('button', { name: 'Tirar a foto e registrar' })).toBeEnabled({ timeout: 15_000 });
  await capturar(joao, 'frete-camera');
  await fotografar(joao);
  await situacao(joao, 'Na coleta');
  await expect(joao.getByText(/^Chegada: .*Vale sempre: foto e GPS dentro do raio\.$/)).toBeVisible();
  await naEmpresa(1, '1. Coleta em Goiânia/GO: Chegou', 'Vale sempre: foto e GPS dentro do raio.');

  // Carregado, o app monta a Nota; sem ela autorizada o caminhão não sai.
  await segurar(joao, 'Liberado');
  await fotografar(joao);
  await situacao(joao, 'Carregado');
  await expect(joao.getByText('Não saia ainda: aguardando documentos.', { exact: false })).toBeVisible();
  await expect(joao.getByRole('button', { name: 'Iniciar trajeto' })).toHaveCount(0);
  await capturar(joao, 'frete-carregado');
  await joao.getByRole('link', { name: 'Abrir a Nota', exact: true }).click();
  await joao.getByRole('button', { name: 'Preencher o que falta' }).click();
  await expect(joao.getByLabel('Nome do remetente')).not.toHaveValue(''); // quem contratou já vem preenchido
  await digitar(joao, {
    'Inscrição estadual do remetente': '102233445', 'Rua do remetente': 'Rua Fictícia', 'Número do remetente': '10', 'Bairro do remetente': 'Centro',
    'Cidade do remetente': 'Goiânia', 'UF do remetente': 'GO', 'CEP do remetente': '74000000',
    'Nome do destinatário': 'DESTINATARIO FICTICIO', 'CPF ou CNPJ do destinatário': '44555666000181', 'Inscrição estadual do destinatário': '0012345670011',
    'Rua do destinatário': 'Rua Fictícia', 'Número do destinatário': '10', 'Bairro do destinatário': 'Centro',
    'Cidade do destinatário': 'Araguari', 'UF do destinatário': 'MG', 'CEP do destinatário': '38440000',
    'Chaves das NF-e (uma por linha)': '52261233444555000181550010000012341000012340', 'Valor da carga (R$)': '48000,50',
    'Sua chave PIX, onde você recebe o frete': 'joao@example.com',
    'CPF ou CNPJ do responsável pelo seguro': '33444555000181', Seguradora: 'SEGURADORA FICTICIA', 'CNPJ da seguradora': '55666777000181',
    'Número da apólice': 'APOL123', 'Número da averbação': 'AVERB456',
  });
  await joao.getByRole('radiogroup', { name: 'Quem fez o seguro' }).getByRole('radio', { name: 'Quem contratou o frete' }).click();
  await joao.getByRole('button', { name: 'Conferir', exact: true }).click();
  await expect(joao.getByRole('heading', { name: 'Confira a sua Nota' })).toBeVisible();
  await expect(joao.getByRole('heading', { name: 'Antes de emitir, falta:' })).toHaveCount(0);
  await capturar(joao, 'frete-nota');
  await joao.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(joao.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });

  // De volta à Viagem, a tela relê sozinha e o trajeto é liberado.
  await joao.goBack();
  await segurar(joao, 'Iniciar trajeto');
  await situacao(joao, 'Em trânsito');
  await naEmpresa(1, '1. Coleta em Goiânia/GO: Concluída');
  await expect(empresa.getByText('Documentos autorizados.', { exact: false })).toBeVisible();
  await capturar(empresa, 'frete-acompanhar');

  // Check-in na entrega, o canhoto e a saída.
  await estarEm(joao, ENTREGA);
  await segurar(joao, 'Cheguei');
  await fotografar(joao);
  await situacao(joao, 'Na entrega');
  await segurar(joao, 'Comprovar a entrega');
  await digitar(joao, { 'Nome de quem recebeu': 'Maria da Doca', '3 primeiros números do CPF': '123' });
  await joao.getByRole('button', { name: 'Fotografar o canhoto' }).click();
  await fotografar(joao);
  await expect(joao.getByText(/^Canhoto: .*Recebido por Maria da Doca, CPF que começa com 123\.$/)).toBeVisible({ timeout: 15_000 });
  await segurar(joao, 'Liberado');
  await fotografar(joao);
  await situacao(joao, 'Entregue');
  await capturar(joao, 'frete-entregue');
  await naEmpresa(2, '2. Entrega em Araguari/MG: Concluída', 'Recebido por Maria da Doca');

  // O app lembra o MDF-e aberto, e ele o encerra na Nota.
  await expect(joao.getByText(/^A entrega terminou e o MDF-e ainda está aberto\./)).toBeVisible();
  await joao.getByRole('link', { name: 'Abrir a Nota', exact: true }).click();
  await segurar(joao, 'Descarreguei');
  await expect(joao.getByText(/^MDF-e.* encerrado$/)).toBeVisible({ timeout: 30_000 });

  // O pagamento é por fora do app: a Empresa vê onde pagar, e quem recebe é que marca.
  const parcela = (page: Page, qual: string) => page.getByRole('article', { name: frete, exact: true }).getByRole('group', { name: qual, exact: true });
  await abrirNoFrete(empresa, 'Pagamentos');
  await expect(parcela(empresa, 'Onde pagar')).toBeVisible();
  for (const qual of ['Adiantamento', 'Pagamento final']) await expect(parcela(empresa, qual).getByRole('status')).toHaveText('A pagar.');
  await capturar(empresa, 'frete-a-pagar');
  await abrirNoFrete(joao, 'Pagamentos');
  for (const qual of ['Adiantamento', 'Pagamento final']) {
    await parcela(joao, qual).getByRole('button', { name: `Recebi o ${qual.toLowerCase()}, ${ROTA}`, exact: true }).click();
    await parcela(joao, qual).getByRole('button', { name: 'Confirmar que recebi' }).click();
    await expect(parcela(joao, qual).getByRole('status')).toHaveText(/^Recebido, informado por você em /);
  }
  await capturar(joao, 'frete-recebido');
  await abrirNoFrete(empresa, 'Pagamentos');
  await empresa.getByRole('button', { name: /^Já recebidos/ }).click(); // o que já foi recebido fica recolhido
  for (const qual of ['Adiantamento', 'Pagamento final']) await expect(parcela(empresa, qual).getByRole('status')).toHaveText(/^Recebido, informado por quem recebe em /);
  await abrirNoFrete(empresa, 'Meus Fretes');
  await expect(empresa.getByRole('link', { name: 'Ver os pagamentos' })).toBeVisible(); // a lista chegou
  if (!(await oFrete(empresa).count())) await empresa.getByRole('button', { name: /^Terminados/ }).click(); // sem CIOT a encerrar, o que terminou fica recolhido
  await expect(oFrete(empresa).getByRole('link', { name: `${ROTA}: Concluído` })).toBeVisible();
  await capturar(empresa, 'frete-meus-fretes-empresa');
});

test('com duas entregas do mesmo pagador, sai um CT-e só e o caminhão comprova uma de cada vez', async ({ page: joao, outraPagina }) => {
  test.setTimeout(300_000);
  const empresa = await outraPagina();
  for (const pagina of [joao, empresa]) pagina.setDefaultTimeout(30_000); // o clique que não acha o botão falha logo
  await entrarNoApp(joao, 'tac_cnpj');
  await emitirPorEsteAparelho(joao, 'tac_cnpj');
  await entrarNoApp(empresa, 'gestor_sem_frota');
  await semViagemAberta(joao); // com o MDF-e do seed aberto na mesma placa, a próxima não sai

  // As duas na mesma cidade: de um estado para outro, o CT-e único só serve assim.
  await abrirNoFrete(empresa, 'Publicar uma Carga');
  await empresa.getByRole('button', { name: 'Incluir outra entrega' }).click();
  for (const [parada, cep, municipio, uf, ponto, quando] of [
    ['coleta', '74000-000', 'Goiânia', 'GO', COLETA, dia(67)], ['entrega 1', '38440-000', 'Araguari', 'MG', ENTREGA, dia(69)], ['entrega 2', '38440-000', 'Araguari', 'MG', ENTREGA, dia(69)],
  ] as const) {
    await digitar(empresa, {
      [`CEP da ${parada}`]: cep, [`Município da ${parada}`]: municipio, [`UF da ${parada}`]: uf, [`Endereço da ${parada}`]: 'Rua Fictícia, 100',
      [`Janela da ${parada}: início (dia/mês/ano hora:minuto)`]: `${quando} 08:00`, [`Janela da ${parada}: fim (dia/mês/ano hora:minuto)`]: `${quando} 18:00`,
      [`Localização da ${parada} copiada do mapa`]: `${ponto.latitude}, ${ponto.longitude}`,
    });
    await empresa.getByRole('button', { name: `Usar a localização colada na ${parada}` }).click();
    await empresa.getByRole('radiogroup', { name: `Tem internet na ${parada}` }).getByRole('radio', { name: 'Sim', exact: true }).click();
  }
  await digitar(empresa, {
    'Peso (kg) para a entrega 1': '10000', 'Peso (kg) para a entrega 2': '20000', 'Eixos do veículo': '3', 'Veículo exigido': 'Carreta de 3 eixos', Produto: 'Arroz em sacas', NCM: '10063021',
    'Valor do frete (R$)': '6000', 'Adiantamento (R$)': '1800', 'Prazo para pagar (dias úteis, no máximo 30)': '10',
  });
  await empresa.getByRole('radiogroup', { name: 'Modalidade' }).getByRole('radio', { name: 'Aceite imediato', exact: true }).click();
  await capturar(empresa, 'frete-publicar-duas-entregas');
  await empresa.getByRole('button', { name: 'Publicar no Mural' }).click();
  const publicada = empresa.getByText(/^A Carga CARGA-\d+ já está no Mural\.$/);
  await expect(publicada).toBeVisible({ timeout: 15_000 });
  const carga = (await publicada.innerText()).match(/CARGA-\d+/)![0];

  await abrirNoFrete(joao, 'Mural de Cargas');
  await joao.locator(`a[href$="c=${carga}"]`).last().click();
  await joao.getByRole('button', { name: /^Aceitar o Frete por R\$\s6\.000,00$/ }).click();
  await expect(joao.getByText('Frete contratado', { exact: true })).toBeVisible({ timeout: 15_000 });
  await empresa.goto(`/emissor/frete/carga?c=${carga}`);
  await digitarOCiot(empresa, '700000000129');
  await digitar(empresa, { 'CNPJ da fornecedora do Vale-Pedágio': '11.222.333/0001-81', 'Número do comprovante': '555000129', 'Valor do Vale-Pedágio (R$)': '210,50' });
  await empresa.getByRole('button', { name: 'Guardar o Vale-Pedágio' }).click();
  await expect(empresa.getByText(/comprovante 555000129/)).toBeVisible();

  await estarEm(joao, COLETA);
  await abrirNoFrete(joao, 'Meus Fretes');
  await joao.getByRole('article', { name: /^Frete / }).filter({ has: joao.locator(`a[href$="c=${carga}"]`) }).getByRole('link', { name: 'Abrir a Viagem' }).click();
  await segurar(joao, 'Sair para a coleta');
  await segurar(joao, 'Cheguei');
  await fotografar(joao);
  await situacao(joao, 'Na coleta');
  await segurar(joao, 'Liberado');
  await fotografar(joao);
  await situacao(joao, 'Carregado');

  // Cada entrega tem quem recebe e a NF-e dela; o combinado só aparece.
  await joao.getByRole('link', { name: 'Abrir a Nota', exact: true }).click();
  await joao.getByRole('button', { name: 'Preencher o que falta' }).click();
  await expect(joao.getByLabel('Nome do remetente da entrega 1')).not.toHaveValue('');
  await digitar(joao, {
    'Inscrição estadual do remetente da entrega 1': '102233445', 'Rua do remetente da entrega 1': 'Rua Fictícia', 'Número do remetente da entrega 1': '10',
    'Bairro do remetente da entrega 1': 'Centro', 'CEP do remetente da entrega 1': '74000000',
  });
  await joao.getByRole('button', { name: 'Entrega 2: mesmo remetente da entrega 1' }).click();
  for (const [n, documento, chave] of [[1, '44555666000181', '35261211222333000181550010000012341876543218'], [2, '22333444000181', '35261211222333000181550010000012351876543215']] as const) {
    await digitar(joao, {
      [`Nome do destinatário da entrega ${n}`]: `DESTINATARIO ${n}`, [`CPF ou CNPJ do destinatário da entrega ${n}`]: documento, [`Inscrição estadual do destinatário da entrega ${n}`]: '0012345670011',
      [`Rua do destinatário da entrega ${n}`]: 'Rua Fictícia', [`Número do destinatário da entrega ${n}`]: '10', [`Bairro do destinatário da entrega ${n}`]: 'Centro',
      [`CEP do destinatário da entrega ${n}`]: '38440000', [`Chaves das NF-e da entrega ${n} (uma por linha)`]: chave, [`Valor da carga da entrega ${n} (R$)`]: '20000',
    });
  }
  await digitar(joao, {
    'Sua chave PIX, onde você recebe o frete': 'joao@example.com', 'CPF ou CNPJ do responsável pelo seguro': '33444555000181', Seguradora: 'SEGURADORA FICTICIA',
    'CNPJ da seguradora': '55666777000181', 'Número da apólice': 'APOL123', 'Número da averbação': 'AVERB456',
  });
  await joao.getByRole('radiogroup', { name: 'Quem fez o seguro' }).getByRole('radio', { name: 'Quem contratou o frete' }).click();
  await joao.getByRole('button', { name: 'Conferir', exact: true }).click();
  await expect(joao.getByRole('heading', { name: 'Confira a sua Nota' })).toBeVisible();
  await expect(joao.getByRole('heading', { name: 'Antes de emitir, falta:' })).toHaveCount(0);
  await expect(joao.getByText('Vão sair 2 CT-e e 1 MDF-e.')).toBeVisible(); // o padrão é um por entrega
  await expect(joao.getByText('Sem a Estadia da entrega')).toBeVisible(); // avisa antes da escolha
  await joao.getByRole('button', { name: 'Usar um CT-e só' }).click();
  await joao.getByRole('button', { name: 'Nenhuma tem: usar um CT-e só' }).click();
  await expect(joao.getByText('Vai sair 1 CT-e Simplificado e 1 MDF-e.')).toBeVisible();
  await capturar(joao, 'frete-nota-duas-entregas');
  await joao.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(joao.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });

  await joao.goBack();
  await segurar(joao, 'Iniciar trajeto');
  await situacao(joao, 'Em trânsito');
  await estarEm(joao, ENTREGA);
  for (const n of [1, 2]) {
    await segurar(joao, 'Cheguei');
    await fotografar(joao);
    await situacao(joao, 'Na entrega');
    await segurar(joao, 'Comprovar a entrega');
    await digitar(joao, { 'Nome de quem recebeu': `Maria ${n}`, '3 primeiros números do CPF': '123' });
    await joao.getByRole('button', { name: 'Fotografar o canhoto' }).click();
    await fotografar(joao);
    await expect(joao.getByText(new RegExp(`Recebido por Maria ${n}, CPF que começa com 123\\.$`))).toBeVisible({ timeout: 15_000 });
    await segurar(joao, 'Liberado');
    await fotografar(joao);
    await expect(joao.getByRole('listitem').filter({ hasText: 'Concluída, saída em' })).toHaveCount(n + 1, { timeout: 15_000 }); // a coleta e as que já fez
  }
  await situacao(joao, 'Entregue');
  await capturar(joao, 'frete-duas-entregas-feitas');
});

test('o check-in sem sinal fica no aparelho e sobe sozinho quando a conexão volta', async ({ page: joao, outraPagina }) => {
  test.slow();
  const empresa = await outraPagina();
  await entrarNoApp(joao, 'tac_cnpj');
  await entrarNoApp(empresa, 'gestor_sem_frota');
  // O Frete que o seed deixa fechado, só à espera do CIOT, com a coleta daqui a 54 dias.
  const oFrete = (page: Page) => page.getByRole('article', { name: /^Frete / }).filter({ has: page.getByRole('link', { name: `${ROTA}: Contratado` }) }).filter({ hasText: `Coleta até ${dia(54)}` });
  await abrirNoFrete(empresa, 'Meus Fretes');
  await oFrete(empresa).getByRole('link', { name: `${ROTA}: Contratado` }).click();
  await digitarOCiot(empresa, '700000000128');

  await estarEm(joao, COLETA);
  await abrirNoFrete(joao, 'Meus Fretes');
  await oFrete(joao).getByRole('link', { name: 'Abrir a Viagem' }).click();
  await situacao(joao, 'Atribuída');
  await semSinal(joao.context(), true);
  await segurar(joao, 'Cheguei');
  await fotografar(joao);
  await situacao(joao, 'Na coleta');
  await expect(joao.getByText(GUARDADO).filter({ visible: true }).first()).toBeVisible();
  await expect(joao.getByText(/^Chegada: .*guardado neste aparelho\. Vai quando o sinal voltar\.$/)).toBeVisible();
  await capturar(joao, 'frete-sem-sinal');

  // Ninguém toca em nada: a volta do sinal manda o registro e a tela troca o recado.
  await semSinal(joao.context(), false);
  await expect(joao.getByText(/^Chegada: .*Vale sempre: foto e GPS dentro do raio\.$/)).toBeVisible({ timeout: 30_000 });
  await expect(joao.getByText(GUARDADO).filter({ visible: true })).toHaveCount(0);
  await abrirNoFrete(empresa, 'Meus Fretes');
  await empresa.getByRole('article', { name: /^Frete / }).filter({ has: empresa.getByRole('link', { name: `${ROTA}: Em execução` }) }).filter({ hasText: `Coleta até ${dia(54)}` }).getByRole('link', { name: 'Abrir a Viagem' }).click();
  await expect(empresa.getByRole('article', { name: 'Parada 1' })).toContainText('1. Coleta em Goiânia/GO: Chegou');
});

test('com o Frete desligado no Desk, as telas dele não abrem e o Emissor segue', async ({ page, erros }) => {
  await semViagemAberta(page); // a dos testes de cima, na mesma placa, prenderia o Emitir
  await entrarNoApp(page, 'tac_cnpj');
  await page.goto('/emissor/inicio');
  await expect(page.getByRole('link', { name: 'Abrir o Frete' }).last()).toBeVisible();

  const admin = await comoAdministrador();
  const chave = (ligado: number) => admin.put('/api/resource/Configuracao do Emissor/Configuracao do Emissor', { data: { frete_ligado: ligado } });
  try {
    expect((await chave(0)).ok()).toBeTruthy();
    await page.goto('/emissor/inicio');
    await expect(page.getByRole('link', { name: 'Notas', exact: true })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Abrir o Frete' })).toHaveCount(0);
    await capturar(page, 'frete-desligado');
    await page.goto('/emissor/notas');
    await page.getByRole('link', { name: 'Goiânia para Uberlândia: Pronta para emitir' }).first().click();
    await expect(page.getByRole('heading', { name: 'Confira a sua Nota' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Emitir', exact: true })).toBeEnabled();
    expect(erros, 'o Emissor não chama o Frete desligado').toEqual([]);

    // Quem digita o endereço recebe a recusa do servidor, sem nenhum dado.
    for (const tela of ['frete', 'frete/mural', 'frete/fretes', 'frete/pagamentos']) {
      await page.goto(`/emissor/${tela}`);
      await expect(page.getByRole('alert').filter({ hasText: 'O Frete ainda não está aberto.' }).first()).toBeVisible();
      await expect(page.getByRole('article')).toHaveCount(0);
      await expect(page.getByRole('link', { name: 'Meus Fretes' })).toHaveCount(0);
    }
    // O navegador põe cada recusa (403) no console: aqui ela é o esperado, e só ela.
    expect(erros.splice(0).filter((e) => !/status of 403/.test(e))).toEqual([]);
  } finally {
    const voltou = (await chave(1)).ok(); // os outros specs precisam dele ligado, também se este falhar
    await admin.dispose();
    expect(voltou, 'o Frete voltou a ficar ligado').toBeTruthy();
  }
});
