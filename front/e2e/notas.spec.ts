import { capturar, digitar, emitirPorEsteAparelho, entrarNoApp, esquecerTodos, expect, mandarFoto, receberPdf, responder, semSinal, semViagemAberta, test } from './apoio';
import semear from './semear';

const abrir = async (page: import('@playwright/test').Page, situacao: string) => {
  await page.goto('/emissor/notas');
  await page.getByRole('link', { name: `Goiânia para Uberlândia: ${situacao}` }).first().click();
};

test('o caminhoneiro com CNPJ vê a rejeição, corrige, emite entre cidades, baixa o PDF e o XML, encerra e coleta em duas cidades', async ({ page }) => {
  test.slow(); // três emissões e dois encerramentos no worker
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await capturar(page, 'aparelho-emite');
  await semViagemAberta(page);
  await abrir(page, 'Recusada');
  await expect(page.getByText(/^Resposta da SEFAZ: 746/)).toBeVisible();
  await capturar(page, 'rejeitada');
  // A correção é no tomador: o frete é pago pelo remetente.
  await page.getByRole('button', { name: 'Corrigir os dados' }).click();
  await page.getByRole('radio', { name: 'Remetente', exact: true }).first().click();
  await page.getByRole('button', { name: 'Conferir' }).click();
  await page.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
  await page.getByRole('button', { name: 'Abrir a Nota' }).click();
  await expect(page.getByRole('button', { name: 'PDF do frete' })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole('button', { name: 'Criar outra igual' })).toBeVisible();
  await capturar(page, 'emitida');
  for (const botao of ['PDF do frete', 'PDF da viagem']) {
    await receberPdf(page, botao);
  }
  // O XML abre fora do app (Linking); o mesmo endereço, com a sessão do navegador.
  const xml = await page.request.get(page.url().replace(/\/emissor\/nota\?nome=/, '/api/method/rota.emissor.emissao.baixar?formato=xml&tipo=CT-e&nota='));
  expect(xml.status()).toBe(200);
  expect(await xml.text()).toContain('<protCTe');

  // Descarregou: encerra o MDF-e.
  await page.getByRole('button', { name: 'Descarreguei' }).click({ delay: 1100 }); // segurar 1 s
  await expect(page.getByText(/^MDF-e.* encerrado$/).first()).toBeVisible({ timeout: 30_000 });
  await capturar(page, 'encerrada');

  // Coleta em duas cidades (#57): em Anápolis, Coletei encerra o MDF-e de Goiânia e emite outro com os 2 CT-e.
  // Na mesma sessão: cada aparelho novo gasta um dos 5 códigos por CPF (rota/nucleo/entrar.py, LIMITES).
  await page.goto('/emissor/notas');
  await page.getByRole('link', { name: 'Goiânia para Campinas: Autorizada' }).click();
  await expect(page.getByText(/^Falta a coleta em Anápolis/).first()).toBeVisible();
  // Descarreguei antes da última coleta pergunta antes de encerrar; Voltar não encerra nada.
  await page.getByRole('button', { name: 'Descarreguei' }).click({ delay: 1100 }); // segurar 1 s
  await expect(page.getByText('Falta a coleta em Anápolis. Encerrar a viagem sem ela?')).toBeVisible();
  await page.getByRole('button', { name: 'Voltar' }).click();
  await expect(page.getByText(/^MDF-e.* encerrado$/)).toHaveCount(0);
  await page.getByRole('button', { name: 'Coletei em Anápolis: emitir' }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
  await page.getByRole('button', { name: 'Abrir a Nota' }).click();
  await expect(page.getByText(/^MDF-e.* encerrado$/)).toHaveCount(1, { timeout: 30_000 });
  // A linha do tempo guarda os 2 MDF-e e os 2 CT-e autorizados; só o de Goiânia está encerrado.
  await expect(page.getByText(/^MDF-e.* autorizado$/)).toHaveCount(2);
  await expect(page.getByText(/^CT-e.* autorizado$/)).toHaveCount(2);
  await expect(page.getByRole('button', { name: /^Coletei/ })).toHaveCount(0);
  await capturar(page, 'coletei');
  await page.getByRole('button', { name: 'Descarreguei' }).click({ delay: 1100 }); // segurar 1 s
  await expect(page.getByText(/^MDF-e.* encerrado$/)).toHaveCount(2, { timeout: 30_000 });
});

test('o caminhoneiro com CNPJ emite dentro da cidade: sai a NFS-e', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await abrir(page, 'Pronta para emitir'); // a Nota guardada abre no Conferir
  await page.getByRole('button', { name: /^Corrigir / }).first().click();
  await expect(page.getByRole('button', { name: 'Cidade de destino: Uberlândia (MG). Trocar' })).toBeVisible(); // a Nota carregou; antes disso o carregamento sobrescreve
  await digitar(page, 'Cidade de destino', 'Goiânia');
  await expect(page.getByText(/^Frete dentro da cidade: sai a NFS-e/).first()).toBeVisible();
  await capturar(page, 'na-cidade');
  await page.getByRole('button', { name: 'Conferir' }).click();
  await page.getByRole('button', { name: 'Emitir', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeVisible({ timeout: 30_000 });
  await page.getByRole('button', { name: 'Abrir a Nota' }).click();
  await expect(page.getByText(/^NFS-e.* autorizada$/).first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^(CT-e|MDF-e)/).filter({ visible: true })).toHaveCount(0); // a lista montada atrás também escreve CT-e
  await capturar(page, 'na-cidade-emitida');
});

test('Descarreguei: segurar além de 1 segundo encerra uma viagem só, a que a tela mostra', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  const pedidos = await responder(page, {
    'eventos.mdfe_abertos': ['Uberlândia', 'Uberaba'].map((c, i) => ({ name: `VIAGEM-${i}`, origem_municipio: 'Goiânia', destino_municipio: c })),
    'eventos.encerrar': {},
  });
  await page.goto('/emissor/nota');
  await expect(page.getByText('Já descarregou em Uberlândia?')).toBeVisible();
  // O servidor responde com o dedo ainda na tela; soltar não vale como toque na viagem seguinte.
  await page.getByRole('button', { name: 'Descarreguei' }).click({ delay: 2000 });
  await expect(page.getByText('Já descarregou em Uberaba?')).toBeVisible();
  await page.waitForTimeout(500);
  expect((await pedidos('eventos.encerrar')).map((p) => p.nota)).toEqual(['VIAGEM-0']);
});

test('Descarreguei no Início: soltar o dedo depois de encerrar não aciona o que apareceu embaixo, e o toque seguinte vale', async ({ page, browserName }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  const mdfe = { tipo: 'MDF-e', situacao: 'Autorizado', cstat: '100', chave: '5226'.padEnd(44, '2'), pdf_pronto: false }; // sem PDF: a Nota é fictícia
  const nota = {
    name: 'VIAGEM-0', situacao: 'Autorizada', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia', marca: null,
    participantes: [], nfes: [], pendencias: [], eventos: [], documentos: [mdfe], acoes: { Encerrar: { pode: true } },
  };
  const pedidos = await responder(page, {
    'eventos.mdfe_abertos': [{ name: nota.name }],
    'emissao.ler': nota,
    'eventos.encerrar': { ...nota, situacao: 'Encerrada', documentos: [{ ...mdfe, situacao: 'Encerrado' }], acoes: {} },
    'notas.listar': { notas: [], meses: [], quantas: 0 },
  });
  const camera: unknown[] = [];
  page.on('filechooser', (c) => camera.push(c));
  const outroJeito = page.getByRole('link', { name: 'Mandar de outro jeito' });
  const cdp = browserName === 'chromium' ? await page.context().newCDPSession(page) : null; // só o Chromium deixa mandar o dedo segurando
  const dedo = (type: 'touchStart' | 'touchEnd' | 'touchCancel', touchPoints: { x: number; y: number }[] = []) => cdp!.send('Input.dispatchTouchEvent', { type, touchPoints });

  for (const jeito of [...(cdp ? ['dedo', 'sistema corta'] : []), 'mouse', 'mouse que sai do botão', 'teclado']) {
    await page.goto('/emissor/inicio');
    const botao = page.getByRole('button', { name: 'Descarreguei' });
    await expect(botao, jeito).toBeVisible({ timeout: 30_000 });
    await botao.hover(); // espera a tela parar
    const { x, y, width, height } = (await botao.boundingBox())!;
    let ponto = { x: x + width / 2, y: y + height / 2 };
    const ehDedo = jeito === 'dedo' || jeito === 'sistema corta';
    if (ehDedo) await dedo('touchStart', [ponto]);
    else if (jeito === 'teclado') await botao.focus().then(() => page.keyboard.down('Enter'));
    else await page.mouse.move(ponto.x, ponto.y).then(() => page.mouse.down());
    await expect(outroJeito, `${jeito}: o cartão troca com o dedo ainda na tela`).toBeVisible();
    await page.waitForTimeout(800);
    // O link vai para baixo do dedo, para o teste não depender da altura dos cartões.
    await outroJeito.evaluate((el, { x, y }) => {
      const r = el.getBoundingClientRect();
      (el as HTMLElement).style.cssText += `;position:relative;z-index:9;transform:translate(${x - r.x - r.width / 2}px,${y - r.y - r.height / 2}px)`;
    }, ponto);
    if (jeito === 'mouse que sai do botão') await page.mouse.move((ponto = { x: ponto.x + 60, y: ponto.y }).x, ponto.y);
    expect(await outroJeito.evaluate((el, { x, y }) => el.contains(document.elementFromPoint(x, y)), ponto), jeito).toBe(true);
    if (jeito === 'teclado') {
      await outroJeito.focus(); // o foco no que apareceu, com a tecla ainda presa e repetindo
      await page.keyboard.down('Enter');
      await page.keyboard.up('Enter');
    } else if (ehDedo) await dedo(jeito === 'dedo' ? 'touchEnd' : 'touchCancel');
    else await page.mouse.up();
    await page.waitForTimeout(600);
    expect(new URL(page.url()).pathname, `${jeito}: soltar não abre nada`).toBe('/emissor/inicio');
    expect((await pedidos('eventos.encerrar')).length, `${jeito}: encerra uma vez só`).toBe(1);
    // O toque seguinte já vale, no primeiro.
    if (jeito === 'teclado') await page.keyboard.press('Enter');
    else if (ehDedo) await dedo('touchStart', [ponto]).then(() => dedo('touchEnd'));
    else await page.mouse.click(ponto.x, ponto.y);
    await expect(page, `${jeito}: o toque seguinte vale`).toHaveURL(/\/emissor\/nota/);
  }
  expect(camera).toEqual([]);
});

test('Descarreguei com o dedo: o toque longo não seleciona o texto nem abre o menu, e encerra; o aperto cortado avisa', async ({ page, browserName }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  const pedidos = await responder(page, {
    'eventos.mdfe_abertos': [{ name: 'VIAGEM-0', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia' }],
    'eventos.encerrar': {},
  });
  await page.goto('/emissor/nota');
  const botao = page.getByRole('button', { name: 'Descarreguei' });
  await botao.scrollIntoViewIfNeeded();
  // O toque longo do iPhone seleciona o texto no meio do aperto, e a seleção cortava o toque. O Playwright não abre a
  // seleção do sistema: o teste a faz no meio do aperto, e o botão não deixa o texto entrar nela.
  const selecionar = () => botao.evaluate((el) => {
    const texto = document.createTreeWalker(el, NodeFilter.SHOW_TEXT).nextNode()!;
    getSelection()!.setBaseAndExtent(texto, 0, texto, texto.textContent!.length);
  });
  const semSelecao = await botao.evaluate((el) => [el, ...el.querySelectorAll('*')].map((x) => getComputedStyle(x).webkitUserSelect)); // a que vale no Safari
  expect(new Set(semSelecao)).toEqual(new Set(['none']));
  expect(await botao.evaluate((el) => getComputedStyle(el).touchAction)).toBe('none');
  await botao.hover();

  // O sistema corta o aperto: nada sai, e a tela diz para tentar de novo.
  await page.mouse.down();
  await expect(page.getByText('Continue segurando')).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event('blur')));
  await expect(page.getByText('O aperto foi cortado. Segure de novo.')).toBeVisible();
  await page.mouse.up();
  await page.waitForTimeout(500); // o clique que chega ao soltar não encerra
  expect(await pedidos('eventos.encerrar')).toEqual([]);

  await page.mouse.down();
  await page.waitForTimeout(500);
  await selecionar();
  await page.waitForTimeout(800);
  await page.mouse.up();
  await expect.poll(async () => (await pedidos('eventos.encerrar')).length).toBe(1);

  if (browserName !== 'chromium') return; // só o Chromium deixa mandar o dedo segurando
  await page.goto('/emissor/nota'); // a viagem de cima já encerrou
  await botao.scrollIntoViewIfNeeded();
  const cdp = await page.context().newCDPSession(page);
  const { x, y, width, height } = (await botao.boundingBox())!;
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: x + width / 2, y: y + height / 3 }] });
  await page.waitForTimeout(500);
  const abriu = await botao.evaluate((el) => el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))); // o menu do toque longo no Android
  await page.waitForTimeout(800);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  expect(abriu).toBe(false);
  await expect.poll(async () => (await pedidos('eventos.encerrar')).length).toBe(1);
});

test('movimento: Descarreguei enche da esquerda, soltar antes esvazia e não encerra, e quem pede menos movimento não vê animação', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await responder(page, { 'eventos.mdfe_abertos': [{ name: 'VIAGEM-0', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia' }] });
  await page.goto('/emissor/nota');
  const botao = page.getByRole('button', { name: 'Descarreguei' });
  const caixa = (el: Element) => { const { left, width } = el.getBoundingClientRect(); return { left, width }; };
  await botao.scrollIntoViewIfNeeded();
  const enchimento = botao.locator('> *').first();
  expect((await enchimento.evaluate(caixa)).width).toBe(0);
  await botao.hover();
  await page.mouse.down();
  await expect(page.getByText('Continue segurando')).toBeVisible();
  await expect.poll(async () => (await enchimento.evaluate(caixa)).width, { intervals: [50] }).toBeGreaterThan(20);
  const [cheio, inteiro] = [await enchimento.evaluate(caixa), await botao.evaluate(caixa)];
  await page.mouse.up();
  expect(cheio.width).toBeLessThan(inteiro.width);
  expect(Math.abs(cheio.left - inteiro.left)).toBeLessThan(6); // cresce da esquerda, não do meio
  await expect(page.getByText('Segure por 1 segundo para encerrar')).toBeVisible();
  expect((await enchimento.evaluate(caixa)).width).toBe(0);
  await abrir(page, 'Autorizada'); // qualquer uma serve: a animação é da faixa de cima da Nota
  const faixa = page.getByRole('status').filter({ hasText: /autorizad/ }).first(); // antes dela, "Abrindo a Nota..." também é status, sem animação
  const tempo = () => faixa.evaluate((el) => { const c = getComputedStyle(el); return [c.animationName !== 'none', c.animationDuration]; });
  expect(await tempo()).toEqual([true, '0.2s']);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  expect((await tempo())[1]).toBe('0.001s');
});

test('Preencher o que falta pergunta só isso; Ver tudo e o lápis abrem o formulário, o lápis no campo da linha', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  await page.getByRole('button', { name: 'Preencher à mão' }).click();
  for (const [rotulo, valor] of [['Cidade de origem', 'Goiânia'], ['Cidade de destino', 'Uberlândia']]) await digitar(page, rotulo, valor);
  await page.getByRole('button', { name: 'Conferir' }).filter({ visible: true }).click();
  await page.getByRole('button', { name: 'Preencher o que falta' }).click();
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeInViewport();
  await expect(page.getByLabel('Produto', { exact: true })).toBeVisible();
  await expect(page.getByLabel('Cidade de origem').filter({ visible: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Ver tudo' }).click();
  await expect(page.getByLabel('Cidade de origem').filter({ visible: true })).toBeVisible();
  await page.getByRole('button', { name: 'Conferir' }).filter({ visible: true }).click();
  await page.getByRole('button', { name: 'Corrigir Para' }).click();
  const destino = page.getByLabel('Cidade de destino').filter({ visible: true });
  await expect(destino).toBeFocused();
  await expect(destino).toBeInViewport();
});

test('frete a prazo: cada parcela tem o calendário do aparelho e o valor', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  await page.getByRole('button', { name: 'Preencher à mão' }).click();
  await page.getByRole('radio', { name: 'A prazo' }).click();
  await page.getByLabel('Vencimento da 1ª parcela').fill('2027-01-20');
  await page.getByLabel('Valor da 1ª parcela (R$)').fill('4.200,00');
  await page.getByRole('button', { name: 'Mais uma parcela' }).click();
  await expect(page.getByLabel('Vencimento da 1ª parcela')).toHaveValue('2027-01-20');
  await expect(page.getByLabel('Vencimento da 1ª parcela')).toHaveAttribute('type', 'date');
  const [data, valor] = await Promise.all(['Vencimento da 1ª parcela', 'Valor da 1ª parcela (R$)'].map((r) => page.getByLabel(r).boundingBox()));
  expect(Math.abs(data!.height - valor!.height)).toBeLessThan(8); // do tamanho dos outros campos
  await capturar(page, 'parcelas');
});

test('Tirar foto abre a câmera de trás; Escolher uma foto abre a galeria', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  for (const [botao, camera] of [['Tirar foto da DANFE', 'environment'], ['Escolher uma foto', null]] as const) {
    const seletor = page.waitForEvent('filechooser');
    await page.getByText(botao).first().click();
    expect(await (await seletor).element().getAttribute('capture')).toBe(camera);
  }
});

test('depois da DANFE, a tela pergunta só o que falta, e o resto fica em Ver tudo', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  const chave = '35261211222333000181550010000012341876543218';
  const parte = (nome: string, documento: string, municipio: string, uf: string, cep: string) => ({ nome, documento, ie: null, logradouro: 'RUA DAS FLORES', numero: '100', bairro: 'CENTRO', municipio, uf, cep });
  await responder(page, {
    'danfe.ler_arquivo': {
      chave, remetente: parte('ATACADO FICTICIO LTDA', '11222333000181', 'Goiânia', 'GO', '74000000'), destinatario: parte('MERCADO DESTINO LTDA', '44555666000181', 'Uberlândia', 'MG', '38400000'),
      transportador: {}, modalidade: '0', valor_carga: 3030, peso: 1500.5, produto: 'ARROZ TIPO 2 SACO 50KG', ncm: '10063021', itens: [], origem: 'texto',
      conferencia: { chave, erro: null }, sugestao: { subcontratacao: false, toma: '0', motivo: 'Pela DANFE, quem paga o frete é o remetente.' },
    },
  });
  await page.goto('/emissor/nota');
  const escolher = page.waitForEvent('filechooser');
  await page.getByText('Enviar o arquivo da nota (XML ou PDF)').click();
  await (await escolher).setFiles({ name: 'danfe.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 ficticio') });
  await page.getByRole('button', { name: 'Continuar', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeInViewport(); // abre no topo, sem herdar a rolagem
  await capturar(page, 'falta-so-isto');
  // Confere sem preencher, sai e reabre o rascunho pela lista: o app continua perguntando só o que falta.
  await page.getByRole('button', { name: 'Conferir' }).click();
  await expect(page.getByRole('button', { name: 'Preencher o que falta' })).toBeVisible();
  await page.goto('/emissor/notas');
  await page.getByRole('link', { name: 'Goiânia para Uberlândia: Rascunho' }).first().click();
  await page.getByRole('button', { name: 'Preencher o que falta' }).click();
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeInViewport();
  await capturar(page, 'falta-so-isto-reaberto');
  await expect(page.getByLabel('Valor do frete que você recebe (R$)')).toBeVisible();
  for (const veioDaDanfe of ['Produto', 'Peso (kg)', 'Nome do remetente', 'Cidade de origem']) await expect(page.getByLabel(veioDaDanfe, { exact: true })).toHaveCount(0);
  await page.getByLabel('Valor do frete que você recebe (R$)').fill('4500');
  await capturar(page, 'falta-so-isto-fim');
  await page.getByRole('button', { name: 'Ver tudo' }).click();
  await expect(page.getByLabel('Peso (kg)')).toHaveValue('1.500,5');
  await expect(page.getByLabel('Valor do frete que você recebe (R$)')).toHaveValue('4.500,00');
  await page.getByRole('button', { name: 'Conferir' }).click();
  await expect(page.getByRole('heading', { name: 'Confira a sua Nota' })).toBeVisible();
});

test('subcontratado: depois da DANFE, a tela pergunta só o que falta, na ordem, e o CT-e da transportadora traz os dados dela', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  const chave = '35261211222333000181550010000012341876543218';
  const parte = (nome: string, documento: string, municipio: string, uf: string, cep: string) => ({ nome, documento, ie: null, logradouro: 'RUA DAS FLORES', numero: '100', bairro: 'CENTRO', municipio, uf, cep });
  const dela = '99888777000100';
  await responder(page, {
    'danfe.ler_arquivo': {
      chave, remetente: parte('ATACADO FICTICIO LTDA', '11222333000181', 'Goiânia', 'GO', '74000000'), destinatario: parte('MERCADO DESTINO LTDA', '44555666000181', 'Uberlândia', 'MG', '38400000'),
      transportador: { nome: 'TRANSPORTADORA FICTICIA', documento: dela }, modalidade: '0', valor_carga: 3030, peso: 1500.5, produto: 'ARROZ TIPO 2 SACO 50KG', ncm: '10063021', itens: [], origem: 'texto',
      conferencia: { chave, erro: null }, sugestao: { subcontratacao: true, toma: null, tomador: { nome: 'TRANSPORTADORA FICTICIA', documento: dela }, motivo: 'A DANFE traz uma transportadora: você foi subcontratado por ela, e ela paga o frete.' },
    },
  });
  await page.goto('/emissor/nota');
  const escolher = page.waitForEvent('filechooser');
  await page.getByText('Enviar o arquivo da nota (XML ou PDF)').click();
  await (await escolher).setFiles({ name: 'danfe.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 ficticio') });
  await page.getByRole('button', { name: 'Continuar', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeInViewport();
  await capturar(page, 'falta-so-isto-subcontratado');
  const cte = page.getByRole('button', { name: 'Enviar o XML ou o PDF do CT-e da transportadora' });
  const [doCte, doMdfe, dosDados, doFrete] = await Promise.all([cte, page.getByText('A transportadora já fez o MDF-e desta viagem?'), page.getByLabel('Rua da transportadora'), page.getByLabel('Valor do frete que você recebe (R$)')].map((x) => x.boundingBox()));
  expect([doCte!.y, doMdfe!.y, dosDados!.y, doFrete!.y]).toEqual([doCte!.y, doMdfe!.y, dosDados!.y, doFrete!.y].sort((a, b) => a - b));
  for (const jaVeio of ['Produto', 'Nome da transportadora', 'Nome do remetente', 'CIOT', 'Seguradora']) await expect(page.getByLabel(jaVeio, { exact: true })).toHaveCount(0);

  // O XML dela responde o resto dos dados da transportadora.
  const mes = new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Sao_Paulo' }).slice(2, 7).replace('-', ''); // o servidor confere a chave na hora de Brasília
  const sem = `52${mes}${dela}57001000000777112345678`;
  const soma = [...sem].reverse().reduce((t, d, i) => t + Number(d) * (2 + (i % 8)), 0) % 11;
  const chaveDela = sem + (soma < 2 ? 0 : 11 - soma);
  const xml = `<cteProc xmlns="http://www.portalfiscal.inf.br/cte"><CTe><infCte Id="CTe${chaveDela}"><emit><CNPJ>${dela}</CNPJ><IE>103344551</IE><xNome>TRANSPORTADORA FICTICIA</xNome><enderEmit><xLgr>RUA C</xLgr><nro>3</nro><xBairro>CENTRO</xBairro><cMun>5208707</cMun><xMun>Goiânia</xMun><CEP>74000000</CEP><UF>GO</UF></enderEmit></emit></infCte></CTe></cteProc>`;
  const doXml = page.waitForEvent('filechooser');
  await cte.click();
  await (await doXml).setFiles({ name: 'cte.xml', mimeType: 'text/xml', buffer: Buffer.from(xml) });
  await expect(page.getByLabel('Rua da transportadora')).toHaveCount(0);
  await expect(page.getByLabel('Chave do CT-e da transportadora')).not.toHaveValue('');

  // Só quem gerencia a viagem responde pelo CIOT. A apólice ele já usou numa Nota: entra sozinha.
  await page.getByRole('radio', { name: 'Não, e quem gerencia a viagem sou eu' }).click();
  await expect(page.getByLabel('CIOT', { exact: true })).toBeVisible();
  await capturar(page, 'falta-so-isto-subcontratado-gerencia');
  await page.getByRole('radio', { name: 'Sim, ela já fez' }).click();
  await expect(page.getByLabel('CIOT', { exact: true })).toHaveCount(0);
  await page.getByLabel('Valor do frete que você recebe (R$)').fill('900');
  await page.getByRole('button', { name: 'Conferir' }).click();
  await expect(page.getByRole('heading', { name: 'Confira a sua Nota' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Preencher o que falta' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Emitir', exact: true })).toBeEnabled();
});

test('sem sinal, a Nota fica no aparelho, reabre pelo Início e sobe uma vez só', async ({ page, context }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  await page.getByRole('button', { name: 'Preencher à mão' }).click();
  await page.getByLabel('Cidade de origem').fill('Goiânia');
  await semSinal(context, true);
  await page.getByRole('button', { name: 'Conferir' }).click();
  await expect(page.getByText(/^Sem sinal: o rascunho está guardado neste aparelho/).first()).toBeVisible();
  await capturar(page, 'sem-sinal');
  // Quem parou no meio volta ao rascunho pelo Início e continua, ainda sem sinal.
  await page.getByRole('link', { name: 'Início', exact: true }).first().click();
  await expect(page.getByText('Sem conexão', { exact: false })).toHaveCount(0);
  await expect(page.getByText('Tirar foto da DANFE')).toHaveCount(0);
  await capturar(page, 'inicio-sem-sinal');
  await page.getByRole('link', { name: 'Continuar preenchendo' }).click();
  // A tela da Nota anterior continua montada, escondida: vale a que a pessoa vê, aberta pelo id do rascunho.
  await expect(page).toHaveURL(/\/nota\?rascunho=/);
  await expect(page.getByText(/^Rascunho guardado neste aparelho/).filter({ visible: true })).toHaveCount(0);
  const origem = page.getByLabel('Cidade de origem').filter({ visible: true });
  await expect(origem).toHaveAccessibleName('Cidade de origem: Goiânia (GO). Trocar');
  await digitar(page, 'Cidade de origem', 'Anápolis');
  // O sinal volta com o rascunho aberto: a cópia velha não sobe por baixo; a nova sobe no Conferir, numa Nota só.
  const subidas: any[] = [];
  page.on('request', (r) => r.url().includes('emissao.salvar') && subidas.push(r.postDataJSON()));
  await semSinal(context, false);
  await expect(page.getByText(/^Este rascunho ainda não é documento/)).toBeVisible();
  expect(subidas).toEqual([]);
  await page.getByRole('button', { name: 'Conferir' }).filter({ visible: true }).click();
  await expect(page.getByRole('heading', { name: 'Confira a sua Nota' })).toBeVisible({ timeout: 30_000 });
  expect(subidas.map((c) => c.origem_municipio)).toEqual(['Anápolis']);
  await expect(page.getByText(/ainda não é documento e a carga/)).toHaveCount(0);
  // Voltar até a primeira tela, que tinha "Goiânia": ela não pode mandar a versão antiga por cima.
  await page.goBack();
  await expect(page).toHaveURL(/\/inicio/);
  await page.goBack();
  await expect(page.getByText(/^Este rascunho não está mais neste aparelho/).filter({ visible: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Conferir' }).filter({ visible: true })).toHaveCount(0);
  expect(subidas).toHaveLength(1);
});

test('sem sinal, o rascunho parado no Conferir sobe sozinho quando o sinal volta', async ({ page, context }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  await page.getByRole('button', { name: 'Preencher à mão' }).click();
  await page.getByLabel('Cidade de origem').fill('Goiânia');
  await semSinal(context, true);
  await page.getByRole('button', { name: 'Conferir' }).click();
  await expect(page.getByText(/^Rascunho guardado neste aparelho/)).toBeVisible();
  await semSinal(context, false);
  await expect(page.getByRole('link', { name: 'Sua nota está pronta, confira e toque em Emitir.' })).toBeVisible({ timeout: 30_000 });
});

test('o caminhoneiro com CNPJ cancela a Nota autorizada antes da viagem', async ({ page }) => {
  test.slow();
  semear(); // a Nota autorizada do seed, com a viagem ainda aberta: os testes de cima a encerram
  esquecerTodos();
  await entrarNoApp(page, 'tac_cnpj');
  await emitirPorEsteAparelho(page, 'tac_cnpj');
  await abrir(page, 'Autorizada');
  await page.waitForLoadState('networkidle'); // o app guarda os PDFs por trás: o do MDF-e pedido depois de cancelado volta 417
  await page.getByRole('button', { name: 'Cancelar', exact: true }).click();
  await page.getByRole('button', { name: 'Não, o caminhão não saiu' }).click();
  await capturar(page, 'cancelar-motivos');
  await page.getByRole('radio', { name: 'O frete não aconteceu' }).click();
  await page.getByRole('button', { name: 'Confirmar o cancelamento' }).click();
  await expect(page.getByText(/^CT-e.* cancelado$/).first()).toBeVisible({ timeout: 30_000 });
  await capturar(page, 'cancelada');
});

test('a foto tremida diz o motivo, mostra os outros jeitos e, mandada de novo, segue', async ({ page }) => {
  await entrarNoApp(page, 'tac_cnpj');
  await semViagemAberta(page);
  await page.goto('/emissor/nota');
  await mandarFoto(page, { tremida: true });
  await expect(page.getByText(/A foto saiu tremida/).first()).toBeVisible();
  for (const jeito of ['Tirar outra foto', 'Ler código de barras da DANFE', 'Digitar os 44 números', 'A carga não tem NF-e', 'Preencher à mão'])
    await expect(page.getByRole('button', { name: jeito, exact: true })).toBeVisible();
  await mandarFoto(page, { tremida: true });
  await expect(page.getByRole('button', { name: 'Continuar', exact: true })).toBeVisible({ timeout: 30_000 });
});
