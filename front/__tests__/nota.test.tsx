import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

// O par do aparelho (src/aparelho.ts, com teste próprio): aqui a assinatura que vai no cabeçalho.
jest.mock('../src/aparelho', () => ({
  assinatura: async (acao: string, referencia: string) => ({ 'X-Rota-Aparelho': `desafio.${acao}-${referencia}` }),
}));

// Formato de rota.emissor.emissao.ler (rota/emissor/test_emissao.py): a Nota com pendências e documentos.
const base = {
  name: 'NOTA-1', doctype: 'Nota', owner: 'ze@exemplo.test', situacao: 'Pronta para emitir', motivo_situacao: null,
  origem_municipio: 'Goiânia', origem_uf: 'GO', destino_municipio: 'Uberlândia', destino_uf: 'MG',
  produto: 'Soja em grãos', peso: 32000, valor_frete: 1500, ciot: '123456789012', apolice: 'APOL123', averbacao: 'AVERB456',
  toma: '0', tipo_carga: '05', seguro_responsavel: '1',
  participantes: [{ papel: 'Remetente', nome: 'REMETENTE FICTICIO', documento: '33444555000181', name: 'p1' }],
  nfes: [{ chave: '52261233444555000181550010000012371000012376' }],
  pendencias: [] as string[], documentos: [] as object[], marca: 'SIMULADO, SEM VALOR FISCAL',
};
const cte = { tipo: 'CT-e', situacao: 'Autorizado', cstat: '100', qrcode: 'https://exemplo.test/cte', chave: '5226'.padEnd(44, '1') };
const mdfe = { tipo: 'MDF-e', situacao: 'Autorizado', cstat: '100', qrcode: 'https://exemplo.test/mdfe', chave: '5226'.padEnd(44, '2') };

// O DACTE e o DAMDFE vão pelo fetch, que o service worker guarda para abrir sem sinal (#67, public/sw.js).
jest.mock('../src/compartilhar', () => ({ ...jest.requireActual('../src/compartilhar'), compartilhar: jest.fn(async () => 'compartilhado') }));
const { compartilhar } = jest.requireMock('../src/compartilhar') as { compartilhar: jest.Mock };

type Chamada = { url: string; corpo?: Record<string, unknown>; cabecalhos?: Record<string, string> };
const chamadas: Chamada[] = [];
function servidor(respostas: Record<string, unknown[]>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string; headers?: Record<string, string> }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined, cabecalhos: init?.headers });
    const metodo = url.split('?')[0].split('.').pop() as string;
    const fila = respostas[metodo];
    return { json: async () => ({ message: fila.length > 1 ? fila.shift() : fila[0] }) };
  }) as unknown as typeof fetch;
}

beforeEach(() => jest.useRealTimers());

it('preenche, confere, emite assinado pelo aparelho e mostra o autorizado com o DACTE e o DAMDFE', async () => {
  servidor({
    salvar: [base],
    emitir: [{ ...base, situacao: 'Emitindo' }],
    ler: [{ ...base, situacao: 'Emitindo' }, { ...base, situacao: 'Autorizada', documentos: [cte, mdfe] }],
  });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  await fireEvent.changeText(screen.getByLabelText('Cidade de origem'), 'Goiânia');
  await fireEvent.changeText(screen.getByLabelText('Nome do remetente'), 'REMETENTE FICTICIO');
  await fireEvent.changeText(screen.getByLabelText('CPF ou CNPJ do remetente'), '33444555000181');
  await fireEvent.changeText(screen.getByLabelText('Chaves das NF-e (uma por linha)'), `${base.nfes[0].chave}\n`);
  await fireEvent.changeText(screen.getByLabelText('Peso (kg)'), '32000,5');
  await fireEvent.press(screen.getByRole('radio', { name: 'Destinatário' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));

  const salvar = chamadas.find((c) => c.url.endsWith('emissao.salvar'))!;
  expect(salvar.corpo).toMatchObject({
    origem_municipio: 'Goiânia', peso: 32000.5, toma: '3',
    nfes: [{ chave: base.nfes[0].chave }],
    participantes: [{ papel: 'Remetente', nome: 'REMETENTE FICTICIO', documento: '33444555000181' }],
  });
  expect(await screen.findByText('32.000')).toBeTruthy();

  jest.useFakeTimers();
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir' }));
  const emitir = chamadas.find((c) => c.url.endsWith('emissao.emitir'))!;
  expect(emitir.corpo).toEqual({ nota: 'NOTA-1' });
  expect(emitir.cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Emitir-NOTA-1' });
  expect(await screen.findByText(/Enviando para a SEFAZ/)).toBeTruthy();

  await act(async () => {
    jest.advanceTimersByTime(3000);
  });
  await act(async () => {
    jest.advanceTimersByTime(3000);
  });
  // Acabou de sair: pode rodar, o que vem agora, e a Nota de sempre fica a um toque.
  expect(await screen.findByRole('heading', { name: 'Autorizada. O caminhão pode sair.' })).toBeTruthy();
  expect(screen.getByText('Rodar até Uberlândia')).toBeTruthy();
  expect(screen.queryByRole('tab', { name: 'MDF-e' })).toBeNull();
  expect(chamadas.filter((c) => c.url.includes('emissao.ler?nota=NOTA-1'))).toHaveLength(2);
  await fireEvent.press(screen.getByRole('button', { name: 'Abrir a Nota' }));
  expect(screen.getByText(/CT-e e MDF-e autorizados/)).toBeTruthy();

  await fireEvent.press(screen.getByRole('tab', { name: 'MDF-e' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Mandar o PDF' }));
  expect(compartilhar).toHaveBeenCalledWith('/api/method/rota.emissor.emissao.baixar?nota=NOTA-1&tipo=MDF-e', 'DAMDFE-NOTA-1.pdf', 'application/pdf');
});

it('com pendência não mostra Emitir e diz o que falta', async () => {
  servidor({ salvar: [{ ...base, participantes: [], pendencias: ['CIOT', 'Remetente'], campos_com_erro: [{ campo: 'ciot', texto: 'CIOT' }, { campo: 'remetente.nome', texto: 'Remetente' }] }] });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  await fireEvent.changeText(screen.getByLabelText('Nome do remetente'), 'REMETENTE SEM CNPJ');
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));

  expect(await screen.findByText('Antes de emitir, falta:')).toBeTruthy();
  expect(screen.getByText('• CIOT')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Emitir' })).toBeDisabled();
  expect(screen.getByText('Faltam 2 dados para emitir.')).toBeTruthy();
  // Sem documento a linha não vai (o servidor recusaria com erro técnico), e o que foi digitado continua.
  expect(chamadas.find((c) => c.url.endsWith('emissao.salvar'))?.corpo?.participantes).toEqual([]);
  await fireEvent.press(screen.getByRole('button', { name: 'Preencher o que falta' }));
  expect(screen.getByLabelText('Nome do remetente').props.value).toBe('REMETENTE SEM CNPJ');
});

it('Caminhoneiro com CNPJ que informa o RNTRC do CPF vê o aviso antes de emitir, e o Emitir continua (#54)', async () => {
  // rntrc_aviso como em rota/emissor/test_emissao.py: só aviso, a Nota segue pronta para emitir.
  const aviso = 'Para emitir com o CNPJ, use o RNTRC da sua empresa, com o caminhão vinculado a ela.';
  servidor({ salvar: [{ ...base, rntrc_aviso: aviso }] });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));

  expect(await screen.findByText(aviso)).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Emitir' })).toBeTruthy();
});

const rntrc = { campo: 'rntrc', situacao: 'Confirmado', texto: 'RNTRC ativo.', em: '2027-01-01 10:00:00' };
const semResposta = { itens: [{ ...rntrc, situacao: 'Ainda não conferido', texto: null }, { campo: 'ciot', situacao: 'Ainda não conferido', texto: null, em: null }], multa: null };
const comAntt = async (antt: unknown) => {
  servidor({ salvar: [{ ...base, antt: semResposta }], conferir_nota: [{ pedido: 'p1' }], resposta: [{ resultado: antt }], emitir: [{ ...base, situacao: 'Emitindo' }], ler: [{ ...base, situacao: 'Emitindo' }] });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
};
const emitiu = () => chamadas.some((c) => c.url.endsWith('emissao.emitir'));

it('a ANTT não acha o CIOT: o Conferir avisa, Corrigir vem na frente, e emitir assim mesmo pede dois toques', async () => {
  const multa = 'A multa da ANTT vai de R$ 550,00 a R$ 10.500,00.';
  await comAntt({ itens: [rntrc, { campo: 'ciot', situacao: 'Problema', texto: 'A ANTT não achou este CIOT. Pergunte a quem gerou.', em: '2027-01-01 10:00:00' }], multa });

  expect(await screen.findByText(`A ANTT não achou este CIOT. Pergunte a quem gerou. ${multa}`)).toBeTruthy();
  expect(screen.getByText('RNTRC: a ANTT confirmou.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Emitir' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir assim mesmo' }));
  expect(emitiu()).toBe(false);
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, emitir com o aviso' }));
  expect(emitiu()).toBe(true);
});

it('com a ANTT avisando, Corrigir o CIOT abre o campo dele', async () => {
  await comAntt({ itens: [{ campo: 'ciot', situacao: 'Problema', texto: 'A ANTT não achou este CIOT.', em: null }], multa: 'Multa.' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir o CIOT' }));
  expect(await screen.findByLabelText('CIOT')).toBeTruthy();
});

it('sem resposta da ANTT, a tela diz que não conferiu e deixa emitir', async () => {
  await comAntt(semResposta);
  expect(await screen.findByText('RNTRC e CIOT: ainda não conferido')).toBeTruthy();
  expect(screen.queryByText(/a ANTT confirmou/)).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir' }));
  expect(emitiu()).toBe(true);
});

it('com o CNPJ fora do RNTRC, a tela não diz que a ANTT não respondeu, e deixa emitir', async () => {
  const texto = 'A ANTT respondeu que o CNPJ deste certificado não está no RNTRC.';
  await comAntt({ itens: [{ campo: 'rntrc', situacao: 'Problema', texto, em: null }, { campo: 'ciot', situacao: 'Ainda não conferido', texto, em: null }], multa: 'Multa.' });
  expect(await screen.findByText('CIOT: ainda não conferido')).toBeTruthy();
  expect(screen.getAllByText(/não está no RNTRC/)).toHaveLength(1);
  expect(screen.queryByText(/não respondeu/)).toBeNull();
  expect(screen.getByRole('button', { name: 'Emitir assim mesmo' })).toBeTruthy();
});

it('o autônomo pela CNTA vê quem paga o ICMS antes de emitir, e a prévia não mostra ICMS zero', async () => {
  // icms_avisos como em rota/emissor/doctype/icms_do_autonomo: um por UF onde a viagem começa.
  const texto = 'Quem paga é você, antes de sair, pela guia do estado.';
  servidor({ salvar: [{ ...base, icms_avisos: [{ uf: 'GO', texto }], tributos: [{ grupo: null, cfop: '6352', icms: null }] }] });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));

  expect(await screen.findByText(texto)).toBeTruthy();
  expect(screen.getByText(/^ICMS do frete que começa/)).toBeTruthy();
  expect(screen.getByText(/Tributos previstos/)).not.toHaveTextContent(/ICMS/);
  expect(screen.getByRole('button', { name: 'Emitir' })).toBeTruthy(); // é aviso, não trava
});

it.each<[string, { valor: number; recebe: number; linhas: [string, number][]; por_conta: boolean; textos: string[] }, RegExp, string | RegExp]>([
  ['a empresa desconta', { valor: 5000, recebe: 4865, linhas: [['INSS', 110], ['SEST/SENAT', 25], ['Imposto de renda', 0]], por_conta: false, textos: ['Quem paga desconta.'] }, /^menos R\$\s110,00$/, /^R\$\s4\.865,00$/],
  ['de pessoa física, ele recolhe depois', { valor: 5000, recebe: 5000, linhas: [['INSS', 200], ['SEST/SENAT', 25]], por_conta: true, textos: ['Quem recolhe é você.'] }, /^R\$\s200,00$/, 'Depois, você recolhe:'],
])('o autônomo vê quanto cai na conta: %s', async (_caso, descontos, umTexto, outroTexto) => {
  servidor({ salvar: [{ ...base, descontos }] }); // como em rota/emissor/doctype/descontos_do_autonomo
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));

  expect(await screen.findByText('Quanto cai na conta')).toBeTruthy();
  for (const texto of [umTexto, outroTexto, descontos.textos[0]]) expect(screen.getByText(texto)).toBeTruthy();
});

it('MDF-e recusado mostra a resposta da SEFAZ e deixa corrigir com os dados lidos', async () => {
  const recusada = {
    ...base, situacao: 'Só CT-e autorizado', documentos: [cte],
    motivo_codigo: 'Recusado', motivo_cstat: '611',
    motivo_situacao: '611: Rejeição: Existe MDFe não encerrado para esta placa, tipo de emitente e UF descarregamento',
  };
  servidor({ ler: [recusada] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText('A SEFAZ recusou o MDF-e. Não saia ainda.')).toBeTruthy();
  expect(screen.getByText(/Resposta da SEFAZ: 611/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'PDF da viagem' })).toBeNull();
  expect(screen.queryByLabelText('Nome do remetente')).toBeNull(); // o formulário só abre no toque
  // A SEFAZ não disse qual campo: a tela mostra os dados, e o lápis abre o formulário.
  await fireEvent.press(screen.getByRole('button', { name: 'Corrigir os dados' }));
  expect(screen.queryByLabelText('Nome do remetente')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Corrigir De' }));
  expect(screen.getByLabelText('Nome do remetente').props.value).toBe('REMETENTE FICTICIO');
});

it('a Nota guardada não mostra zero no número vazio e lista a categoria na ordem dos eixos', async () => {
  servidor({ ler: [{ ...base, situacao: 'Rascunho', vale_pedagio_valor: 0 }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  // Guardada, ela abre no Conferir; o lápis leva ao formulário.
  expect(await screen.findByText('Confira a sua Nota')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Corrigir De' }));
  expect((await screen.findByLabelText('Valor do vale-pedágio (R$)')).props.value).toBe('');
  expect(screen.getByLabelText('Peso (kg)').props.value).toBe('32.000');
  const eixos = screen.getAllByRole('radio', { name: / eixos$/ });
  expect(eixos[0]).toBe(screen.getByRole('radio', { name: '2 eixos' }));
  expect(eixos.at(-1)).toBe(screen.getByRole('radio', { name: 'Mais de 10 eixos' }));
});

it('erro do servidor aparece em texto simples', async () => {
  globalThis.fetch = jest.fn(async () => ({
    json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: 'Esta Nota já está autorizada.' })]) }),
  })) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(await screen.findByRole('alert')).toBeTruthy();
  expect(screen.getByText('Esta Nota já está autorizada.')).toBeTruthy();
});

it('diz quem deve contratar o seguro conforme quem fez a apólice (#85)', async () => {
  servidor({});
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  expect(screen.getByText(/Quem transporta é quem contrata o seguro da carga \(Lei 11.442\/2007, art. 13\)/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'Quem contratou o frete' }));
  expect(screen.getByText(/art. 13, § 4º, I/)).toBeTruthy();
  expect(screen.getByText(/Lei 10.209\/2001, art. 1º/)).toBeTruthy();
  expect(screen.getByLabelText('CNPJ da fornecedora do vale-pedágio')).toBeTruthy();
});

it.each([
  ['esperando a averbação', { situacao: 'Só CT-e autorizado', documentos: [cte], averbacao: null, motivo_situacao: 'CT-e autorizado, esperando a averbação.' }, /Você ainda não pode sair/],
  ['recusada', { situacao: 'Rejeitada', motivo_codigo: 'Recusado', motivo_cstat: '611', motivo_situacao: '611: Rejeição: teste' }, /Resposta da SEFAZ: 611/],
])('emitida daqui e %s, a tela sai do Conferir e diz o que falta', async (_, volta, texto) => {
  const pronta = { ...base, situacao: 'Pronta para emitir' };
  servidor({ salvar: [pronta], ler: [pronta, { ...base, ...volta }], emitir: [{ ...base, situacao: 'Emitindo' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir De' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Conferir' })); // volta ao Conferir pelo botão, como quem preencheu agora
  await fireEvent.press(await screen.findByRole('button', { name: 'Emitir' }));
  expect(await screen.findByText(texto, {}, { timeout: 8000 })).toBeTruthy();
  expect(screen.queryByText('Confira a sua Nota')).toBeNull();
}, 15_000);

it('sem averbação mostra o XML do CT-e para a seguradora e emite o MDF-e com o número (#85)', async () => {
  const esperando = {
    ...base, situacao: 'Só CT-e autorizado', documentos: [cte], averbacao: null,
    motivo_situacao: 'CT-e autorizado, esperando a averbação.',
  };
  servidor({ ler: [esperando], completar_averbacao: [{ ...esperando, situacao: 'Emitindo', averbacao: 'AVERB789' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(/Você ainda não pode sair/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Baixar o XML' }));
  expect(compartilhar).toHaveBeenLastCalledWith('/api/method/rota.emissor.emissao.baixar?nota=NOTA-1&tipo=CT-e&formato=xml', 'CTe-NOTA-1.xml', 'application/xml', true);

  await fireEvent.changeText(screen.getByLabelText('Número da averbação'), 'AVERB789');
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir o MDF-e' }));
  const completar = chamadas.find((c) => c.url.endsWith('emissao.completar_averbacao'))!;
  expect(completar.corpo).toEqual({ nota: 'NOTA-1', averbacao: 'AVERB789' });
  expect(completar.cabecalhos).toMatchObject({ 'X-Rota-Aparelho': 'desafio.Emitir-NOTA-1' });
  expect(await screen.findByText(/Enviando para a SEFAZ/)).toBeTruthy();
});

it.each([
  ['SIMULADO, SEM VALOR FISCAL', true], ['HOMOLOGAÇÃO DA SEFAZ, SEM VALOR FISCAL', false], [null, false],
])('a averbação diz de onde vem o número; o de teste só aparece no Simulado (%s)', async (marca, noTeste) => {
  const esperando = { ...base, marca, situacao: 'Só CT-e autorizado', documentos: [cte], averbacao: null };
  servidor({ ler: [esperando], completar_averbacao: [{ ...esperando, situacao: 'Emitindo' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByText(/Quem dá o número da averbação é a seguradora da carga, depois que recebe o CT-e\. Ele não vem na nota da carga \(DANFE\)/)).toBeTruthy();
  expect(screen.getByText(/para o corretor ou no site que ela indicou/)).toBeTruthy();
  expect(screen.getByText('De 1 a 40 letras ou números.')).toBeTruthy();
  expect(!!screen.queryByText(/No teste, use/)).toBe(noTeste); // o CIOT fictício também tem 123456789
  if (!noTeste) return;
  await fireEvent.press(screen.getByRole('button', { name: 'No teste, use 123456789' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir o MDF-e' }));
  expect(chamadas.find((c) => c.url.endsWith('emissao.completar_averbacao'))!.corpo).toEqual({ nota: 'NOTA-1', averbacao: '123456789' });
});

it('com o seguro de quem contratou, a tela manda pedir o número a ele', async () => {
  servidor({ ler: [{ ...base, situacao: 'Só CT-e autorizado', documentos: [cte], averbacao: null, seguro_responsavel: '2' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('Mande o XML do CT-e para quem contratou você')).toBeTruthy();
});

it('frete a prazo vai com o adiantamento e as parcelas, as mesmas do MDF-e e do CIOT (#55, #89)', async () => {
  const parcelas = [{ vencimento: '2027-01-04', valor: 4200 }];
  servidor({ salvar: [{ ...base, valor_frete: 6000, pagamento_a_prazo: 1, pagamento_adiantamento: 1800, parcelas }] });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  expect(screen.queryByLabelText('Adiantamento (R$)')).toBeNull(); // à vista, sem adiantamento (regra F63 do MDF-e)
  await fireEvent.press(screen.getByRole('radio', { name: 'A prazo' }));
  expect(screen.getByText(/até 30 dias úteis \(Lei 13\.703\/2018, art\. 7º, § 12\)/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Adiantamento (R$)'), '1800');
  await fireEvent.changeText(screen.getByLabelText('Vencimento da 1ª parcela'), '04012027');
  await fireEvent.changeText(screen.getByLabelText('Valor da 1ª parcela (R$)'), '4200,00');
  await fireEvent.press(screen.getByRole('button', { name: 'Mais uma parcela' }));
  expect(screen.getByLabelText('Vencimento da 2ª parcela')).toBeTruthy(); // em branco, não vai
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));

  expect(chamadas.find((c) => c.url.endsWith('emissao.salvar'))?.corpo).toMatchObject({
    pagamento_a_prazo: '1', pagamento_adiantamento: 1800, parcelas,
  });
  await fireEvent.press(await screen.findByRole('button', { name: /^Ver os outros|^Ver o outro/ }));
  expect(await screen.findByText(/A prazo: R\$\s1\.800,00 de adiantamento e 1 parcela, a última em 04\/01\/2027/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Corrigir Pagamento' }));
  expect(screen.getByLabelText('Vencimento da 1ª parcela').props.value).toBe('04/01/2027');
  expect(screen.getByLabelText('Valor da 1ª parcela (R$)').props.value).toBe('4.200,00');
});

it('enquanto a Nota não carrega não há formulário nem Conferir, e se falhar dá para tentar de novo', async () => {
  let responder = (_: unknown) => {};
  globalThis.fetch = jest.fn(async (url: string) => {
    if (!url.includes('emissao.ler')) throw new Error('não é a Nota');
    return new Promise((ok) => (responder = ok));
  }) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByLabelText('Abrindo a nota')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Conferir' })).toBeNull(); // criaria outra Nota, vazia
  expect(screen.queryByLabelText('Produto')).toBeNull(); // o que fosse digitado aqui a carga apagaria

  await act(async () => responder({ json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: 'Fora do ar.' })]) }) }));
  const denovo = await screen.findByRole('button', { name: 'Tentar de novo' });
  servidor({ ler: [{ ...base, situacao: 'Rascunho' }] });
  await fireEvent.press(denovo);
  await fireEvent.press((await screen.findAllByRole('button', { name: /^Corrigir/ }))[0]); // a Nota salva abre no Conferir
  expect((await screen.findByLabelText('Nome do remetente')).props.value).toBe('REMETENTE FICTICIO');
  servidor({ salvar: [base] });
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(chamadas.find((c) => c.url.endsWith('emissao.salvar'))?.corpo).toMatchObject({ nota: 'NOTA-1' });
});

it('na Nota do Frete o combinado só aparece, não volta ao servidor, e a conta de quem recebe continua livre', async () => {
  const travados = ['valor_frete', 'toma', 'pagamento_nome', 'pagamento_documento', 'pagamento_a_prazo', 'pagamento_adiantamento', 'parcelas', 'ciot', 'ciot_documento', 'ciot_placa', 'ciot_digitado', 'veiculo', 'reboques', 'entregas'];
  const doFrete = {
    ...base, situacao: 'Rascunho', travados, referencia: 'F1/1', tipo_carga: '04', toma: '4', pagamento_forma: 'Transferência bancária', pagamento_a_prazo: 1,
    pagamento_adiantamento: 500, parcelas: [{ vencimento: '2027-01-04', valor: 1000 }], pagamento_banco: '001', pagamento_nome: 'EMBARCADORA FICTICIA',
    participantes: [...base.participantes, { papel: 'Tomador', nome: 'EMBARCADORA FICTICIA', documento: '22333444000181', name: 'p2' }],
  };
  servidor({ ler: [doFrete], salvar: [doFrete] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press((await screen.findAllByRole('button', { name: /^Corrigir/ }))[0]); // a Nota salva abre no Conferir
  expect(await screen.findByText(/Esta Nota veio do Frete fechado/)).toBeTruthy();
  for (const rotulo of ['Valor do frete que você recebe (R$)', 'CIOT', 'Quem paga o frete', 'Chave PIX do pagamento']) expect(screen.queryByLabelText(rotulo)).toBeNull();
  expect(screen.queryByRole('radio', { name: 'Remetente' })).toBeNull();
  expect(screen.getByText(/Quem contratou o Frete/)).toBeTruthy();
  expect(screen.getByRole('radio', { name: 'O da Carga do Frete' })).toBeTruthy(); // tipo que o formulário não lista
  expect(screen.getByText(/A prazo: R\$ 500,00 de adiantamento e 1 parcela/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Agência onde você recebe'), '1234');
  await fireEvent.press(screen.getByRole('button', { name: 'Mudar o caminho' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Distrito Federal' })); // sem ele, a Nota entre estados sem divisa não sai
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));

  const { corpo } = chamadas.find((c) => c.url.endsWith('emissao.salvar'))!;
  expect(Object.keys(corpo!).filter((k) => travados.includes(k))).toEqual([]);
  expect(corpo).toMatchObject({ nota: 'NOTA-1', pagamento_banco: '001', pagamento_agencia: '1234', percurso: 'DF' });
  expect((corpo!.participantes as { papel: string }[]).map((p) => p.papel)).toEqual(['Remetente', 'Tomador']);
});

// Formato de rota.nucleo.consulta.cnpj e .cep (rota/nucleo/test_consulta.py): só o que a consulta achou.
it('o CNPJ preenche nome e endereço, o CEP preenche a rua, e o que a pessoa digitou fica', async () => {
  servidor({
    cnpj: [{ nome: 'EMPRESA FICTICIA LTDA', logradouro: 'Rua A', numero: '1', bairro: 'Centro', municipio: 'Goiânia', uf: 'GO', cep: '74000000', aviso: 'Na Receita, este CNPJ está baixada. Confira antes de emitir.' }],
    cep: [{ logradouro: 'Rua B', bairro: 'Setor Sul', municipio: 'Goiânia', uf: 'GO' }],
  });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE

  await fireEvent.changeText(screen.getByLabelText('Bairro do remetente'), 'Meu bairro');
  await fireEvent.changeText(screen.getByLabelText('CPF ou CNPJ do remetente'), '33.444.555/0001-81');
  expect(await screen.findByDisplayValue('EMPRESA FICTICIA LTDA')).toBeTruthy();
  expect(screen.getByLabelText('Bairro do remetente').props.value).toBe('Meu bairro');
  expect(screen.getByRole('button', { name: 'Cidade do remetente: Goiânia (GO). Trocar' })).toBeTruthy();
  expect(screen.getByText(/este CNPJ está baixada/)).toBeTruthy();

  await fireEvent.changeText(screen.getByLabelText('CEP do destinatário'), '74000-000');
  expect(await screen.findByDisplayValue('Rua B')).toBeTruthy();
  expect(chamadas.some((c) => c.url.includes('consulta.cep?cep=74000000'))).toBe(true);
});

it('com a SEFAZ sem responder, a Nota diz que espera, sem tratar o aviso do app como resposta dela', async () => {
  const aviso = 'O autorizador do CT-e não respondeu. A Nota fica pendente e o app tenta de novo sozinho.';
  servidor({ ler: [{ ...base, situacao: 'Emitindo', motivo_situacao: aviso, motivo_codigo: 'Sem resposta' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('A SEFAZ está fora do ar')).toBeTruthy();
  expect(screen.getByText(aviso)).toBeTruthy();
});

it('com a emissão parada no meio, a Nota diz que o app tenta sozinho e que a carga não sai', async () => {
  const aviso = 'A emissão parou no meio. O app tenta de novo sozinho, e consulta antes de reenviar o mesmo documento. Nossa equipe já foi avisada.';
  servidor({ ler: [{ ...base, situacao: 'Emitindo', motivo_situacao: aviso, motivo_codigo: 'Parou no meio' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText(aviso)).toBeTruthy();
  expect(screen.getByText(/^Não saia com a carga/)).toBeTruthy();
  expect(screen.queryByText(/Enviando para/)).toBeNull();
});

it('a Nota que não saiu e voltou diz por quê antes do Emitir', async () => {
  const motivo = 'O certificado venceu. Envie o novo para voltar a emitir.';
  servidor({ ler: [{ ...base, motivo_situacao: motivo, motivo_codigo: 'Não saiu' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('Da última vez, a Nota não saiu')).toBeTruthy();
  expect(screen.getByText(motivo)).toBeTruthy();
});

it('o MDF-e que não saiu por causa do app não aparece como recusa da SEFAZ', async () => {
  const motivo = 'O MDF-e aberto da descarga em SP não encerrou, e o novo só sai depois dele: O autorizador não respondeu.';
  servidor({ ler: [{ ...base, situacao: 'Só CT-e autorizado', averbacao: '123', motivo_situacao: motivo, motivo_codigo: 'MDF-e anterior aberto', documentos: [{ tipo: 'CT-e', situacao: 'Autorizado' }] }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('O CT-e saiu. Falta o MDF-e.')).toBeTruthy();
  expect(screen.getByText(motivo)).toBeTruthy();
  expect(screen.queryByText(/SEFAZ recusou/)).toBeNull();
});

it('reaberta, Preencher o que falta pergunta só isso; Ver tudo marca o campo no formulário até a pessoa mexer nele', async () => {
  servidor({
    ler: [{
      ...base, situacao: 'Rascunho', valor_frete: 0,
      pendencias: ['o valor do frete', 'o remetente (documento, nome e endereço)'],
      campos_com_erro: [
        { campo: 'valor_frete', texto: 'o valor do frete' },
        { campo: 'remetente.cep', texto: 'o remetente (documento, nome e endereço)' },
        { campo: 'remetente.bairro', texto: 'o remetente (documento, nome e endereço)' },
      ],
    }],
  });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher o que falta' }));

  expect(await screen.findByRole('heading', { name: 'Falta só isto' })).toBeTruthy();
  for (const rotulo of ['Valor do frete que você recebe (R$)', 'CEP do remetente', 'Bairro do remetente']) expect(screen.getByLabelText(rotulo)).toBeTruthy();
  for (const rotulo of ['Produto', 'Cidade de origem', 'Rua do remetente']) expect(screen.queryByLabelText(rotulo)).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Ver tudo' }));
  expect(screen.getByText('Falta o valor do frete.')).toBeTruthy();
  expect(screen.getAllByText('Falta este dado.')).toHaveLength(2);
  await fireEvent.changeText(screen.getByLabelText('Valor do frete que você recebe (R$)'), '1500');
  await fireEvent.changeText(screen.getByLabelText('Bairro do remetente'), 'Centro');
  expect(screen.queryByText('Falta o valor do frete.')).toBeNull();
  expect(screen.getAllByText('Falta este dado.')).toHaveLength(1);
});

it('da viagem encerrada, Criar outra igual abre o rascunho novo; a cancelada mostra a placa e o motivo', async () => {
  servidor({
    ler: [{ ...base, situacao: 'Encerrada', documentos: [cte, mdfe] }, { ...base, name: 'NOTA-2', situacao: 'Rascunho' }],
    copiar: ['NOTA-2'],
  });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Criar outra igual' }));
  expect(await screen.findByText('Confira a sua Nota')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('emissao.copiar'))?.corpo).toEqual({ nota: 'NOTA-1' });
  expect(chamadas.some((c) => c.url.includes('emissao.ler?nota=NOTA-2'))).toBe(true);

  servidor({ ler: [{ ...base, situacao: 'Cancelada', placa: 'ABC1D23', motivo_do_cancelamento: 'A Empresa mudou a data da coleta.' }] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('A Empresa mudou a data da coleta.')).toBeTruthy();
  expect(screen.getByText('ABC1D23')).toBeTruthy();
});

it('o aviso da inscrição estadual leva a onde se corrige: o cadastro do emitente ou o campo do cliente', async () => {
  const rascunho = { ...base, situacao: 'Rascunho', ie_avisos: [{ texto: 'IE do emitente não fecha.', de: 'emitente' }, { texto: 'IE do remetente não fecha.', de: 'remetente' }, { texto: 'O NCM não está na tabela.', de: null }] };
  servidor({ ler: [rascunho] });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('O NCM não está na tabela.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Corrigir a inscrição do remetente' }));
  expect(await screen.findByLabelText('Inscrição estadual do remetente')).toBeTruthy();

  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir no seu cadastro' }));
  expect(screen).toHavePathname('/documentos');
});
