import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

import { comPendentes, falta, podeSeguir, type Viagem } from '../src/viagem';

// Formatos de rota.frete.externo, despesa e resumo (rota/frete/test_externo.py e test_resumo.py). Valores FICTÍCIOS.
jest.mock('expo-camera', () => {
  const { useEffect, useImperativeHandle } = jest.requireActual('react');
  return {
    useCameraPermissions: () => [{ granted: true }, async () => ({ granted: true })],
    CameraView: ({ ref, onCameraReady }: any) => {
      useImperativeHandle(ref, () => ({ takePictureAsync: async () => ({ base64: 'data:image/jpeg;base64,Zm90bw==' }), getAvailablePictureSizesAsync: async () => [] })); // "foto"
      useEffect(() => onCameraReady(), []);
      return null;
    },
  };
});
jest.mock('expo-crypto', () => ({
  CryptoDigestAlgorithm: { SHA256: 'SHA-256' },
  digest: (a: string, b: Uint8Array<ArrayBuffer>) => jest.requireActual('node:crypto').webcrypto.subtle.digest(a, b),
  randomUUID: () => jest.requireActual('node:crypto').randomUUID(),
}));

const frete = {
  name: 'F1', carga: '', situacao: 'Contratado', rota: 'Goiânia/GO para São Paulo/SP', lado: 'Contratado', valor: 1500, piso: 4400, contratante_nome: 'Madeireira Fictícia',
  contratante_documento: '11222333000181', contratado: { nome: 'ZE' }, adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, faltam: ['CIOT'], a_encerrar: [],
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', viagem: 'Atribuída', eixos: 3,
};
const doCiot = {
  situacao: 'Contratado', lado: 'Contratante', externo: true, placas: 'ABC1D23', faltam: ['CIOT'], quem_gera: 'Contratante', sou_eu: true, ciot: null, fim_sugerido: '2027-01-02',
  documento: '11222333000181', a_encerrar: [], valor: 1500, piso: 4400, falta_para_o_piso: 0, pode_desistir: false, vale_pedagio: { valor: 0 }, veiculos: [], veiculo: 'V1', reboques: [],
};
const chamadas: { url: string; metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
beforeEach(() => {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].replace('/api/method/', '');
    chamadas.push({ url, metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = await respostas[metodo.split('.').slice(-2).join('.')];
    if (r instanceof Error) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) }) };
    return { json: async () => ({ message: r ?? {} }) };
  }) as unknown as typeof fetch;
});
const FECHADO = new Error('O Frete ainda não está aberto.');
const soOAviso = async () => {
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
  expect(screen.queryAllByRole('button')).toEqual([]);
};
const sairEVoltar = async (r: Record<string, unknown>) => {
  await act(async () => router.push('/frete/fretes'));
  Object.assign(respostas, r);
  await act(async () => router.back());
};
const semFretes = { 'contratacao.meus': { fretes: [], candidaturas: [] } };
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === `rota.frete.${metodo}`)?.corpo;

it('registra o Frete externo abaixo do piso: avisa, segue e abre o CIOT para digitar', async () => {
  respostas = {
    'externo.abrir': { veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23' }], frete: null },
    'externo.registrar': { frete, avisos: ['O piso da ANTT é R$ 4.400,00, e o combinado é R$ 1.500,00.'] },
    'carga.sugerir_ponto': { sugerido: null, guardados: [] },
    'ciot.abrir': doCiot,
    'ciot.registrar': { ...doCiot, faltam: [], ciot: { numero: '123456789012', documento: '11222333000181', placas: 'ABC1D23', gerado_por: 'Contratante', fim_previsto: '2027-01-02' } },
  };
  await renderRouter('./src/app', { initialUrl: '/frete/externo' });
  await fireEvent.changeText(await screen.findByLabelText('Nome de quem contratou'), 'Madeireira Fictícia');
  await fireEvent.changeText(screen.getByLabelText('CPF ou CNPJ de quem contratou'), '11222333000181');
  await fireEvent.changeText(screen.getByLabelText('Janela da coleta: início (dia/mês/ano hora:minuto)'), '30/12/2026 08:00');
  await fireEvent.changeText(screen.getByLabelText('Valor do frete (R$)'), '1500,50');
  respostas['externo.abrir'] = { veiculos: [], frete };
  await fireEvent.press(screen.getByRole('button', { name: 'Registrar o Frete externo' }));

  expect(await screen.findByText(/Abaixo do piso da ANTT, que é R\$\s4\.400,00/)).toBeTruthy();
  expect(screen.getByText('O piso da ANTT é R$ 4.400,00, e o combinado é R$ 1.500,00.')).toBeTruthy();
  const corpo = enviado('externo.registrar');
  expect(corpo).toMatchObject({ nome: 'Madeireira Fictícia', documento: '11222333000181', valor: '1500.50', veiculo: 'V1', reboques: [], prazo_dias_uteis: 0 });
  expect(corpo.paradas[0]).toMatchObject({ tipo: 'Coleta', janela_inicio: '2026-12-30 08:00', tem_internet: 0 });
  expect(await screen.findByText(/Quem gera o CIOT é quem contratou/)).toBeTruthy();
  expect(screen.queryByText(/Gere o CIOT no seu parceiro/)).toBeNull();
  expect(screen.queryByText(/a Empresa/)).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Número do CIOT (12 números)'), '123456789012');
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar o CIOT' }));
  await waitFor(() => expect(enviado('ciot.registrar')).toMatchObject({ frete: 'F1', numero: '123456789012', documento: '11222333000181', fim: '2027-01-02' }));
  expect(await screen.findByText(/123456789012, do caminhão ABC1D23/)).toBeTruthy();
});

it('cancelar o externo pede motivo e confirmação, sem falar de culpa nem de outro lado', async () => {
  const tela = { frete: 'F1', situacao: 'Contratado', lado: 'Contratado', externo: true, rota: frete.rota, motivos: { 'Força maior': 'Ninguém' }, a_encerrar: [], a_cancelar: [] };
  respostas = { 'cancelamento.abrir': tela, 'cancelamento.cancelar': { ...tela, situacao: 'Cancelado', cancelamento: { lado: 'Contratado', motivo: 'Força maior', culpa: 'Ninguém', situacao: 'Concluído', pedido_em: '2026-12-29 10:00:00', estadias: [] } } };
  await renderRouter('./src/app', { initialUrl: '/frete/cancelar?f=F1' });
  await fireEvent.press(await screen.findByText('Força maior'));
  await fireEvent.press(screen.getByRole('button', { name: 'Cancelar o Frete' }));
  expect(screen.getByRole('alert')).toHaveTextContent(/O app não avisa quem contratou/);
  expect(enviado('cancelamento.cancelar')).toBeUndefined();
  await fireEvent.press(screen.getByText('Sim, cancelar'));
  await waitFor(() => expect(enviado('cancelamento.cancelar')).toEqual({ frete: 'F1', motivo: 'Força maior' }));
  expect(await screen.findByText('Cancelamento do Frete')).toBeTruthy();
  expect(screen.queryByText(/culpa/i)).toBeNull();
});

it('Meus Fretes diz que é externo e que está abaixo do piso', async () => {
  respostas = { 'contratacao.meus': { fretes: [frete], candidaturas: [] } };
  await renderRouter('./src/app', { initialUrl: '/frete/fretes' });
  expect(await screen.findByText(/De Madeireira Fictícia \(Frete externo\)/)).toBeTruthy();
  expect(screen.getByText(/Abaixo do piso da ANTT, de R\$\s4\.400,00/)).toBeTruthy();
});

it('no externo o trajeto sai sem documento, com o aviso; no Frete do app, não', () => {
  const v = { name: 'V1', carga: '', situacao: 'Carregado', faltam: ['CIOT'], nota: null, paradas: [{ parada: 'P1', tipo: 'Coleta', situacao: 'Concluída' }, { parada: 'P2', tipo: 'Entrega', situacao: 'Pendente' }] } as unknown as Viagem;
  expect(podeSeguir(v)).toBe(true);
  expect(falta(v, v.paradas[1])).toBe('Frete externo. O app só avisa: falta CIOT e CT-e e MDF-e autorizados pelo app. Rode com os documentos da viagem.');
  expect(comPendentes(v, [{ metodo: 'rota.frete.viagem.iniciar_trajeto', corpo: { viagem: 'V1' } } as any]).situacao).toBe('Em trânsito');
  expect(podeSeguir({ ...v, carga: 'C1' })).toBe(false);
});

it('lança a despesa com a foto e o SHA-256 dela', async () => {
  const vazia = { viagem: 'V1', tipos: ['Diesel', 'Pedágio'], hoje: '2026-12-25', despesas: [], total: 0 };
  respostas = { 'despesa.da_viagem': vazia, 'despesa.lancar': { ...vazia, despesas: [{ name: 'D1', tipo: 'Diesel', valor: 812.4, data: '2026-12-25', descricao: null, foto: true }], total: 812.4 } };
  await renderRouter('./src/app', { initialUrl: '/frete/despesas?v=V1' });
  await fireEvent.press(await screen.findByRole('radio', { name: 'Diesel' }));
  await fireEvent.changeText(screen.getByLabelText('Valor (R$)'), '812,40');
  await fireEvent.press(screen.getByRole('button', { name: 'Fotografar o comprovante, se quiser' }));
  await act(async () => { await fireEvent.press(screen.getByRole('button', { name: 'Tirar a foto e registrar' })); });
  expect(await screen.findByText('Foto pronta para enviar.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Lançar despesa' }));
  const total = within(await screen.findByLabelText('Total das despesas'));
  expect(total.getByText(/^R\$\s812,40$/)).toBeTruthy();
  expect(screen.getByText(/^Despesa lançada: Diesel, R\$\s812,40\.$/)).toBeTruthy();
  // SHA-256 de "foto", calculado com shasum -a 256
  expect(enviado('despesa.lancar')).toEqual({ viagem: 'V1', tipo: 'Diesel', valor: '812.40', data: '2026-12-25', descricao: '', foto: 'Zm90bw==', foto_hash: '6187eb884a2243dbed3a648d69e5a1a538be022abc7d72d596fc0b1024fa3dab' });
});

it('o resumo mostra a origem de cada valor, muda de mês na virada do ano e baixa o CSV', async () => {
  const tela = (mes: string) => ({
    mes, totais: { Recebido: 5000, 'A receber': 0, Estadias: 0, Despesas: 0.3 }, aviso: 'Ele não calcula imposto.', sobre_estadias: 'Não some as duas.',
    linhas: [{ grupo: 'Recebido', data: '2027-01-02', o_que: 'Pagamento final', rota: 'A para B', externo: true, contratante: 'Madeireira Fictícia', valor: 5000, origem: 'Você marcou Recebi', nota: null }],
  });
  respostas = { 'resumo.do_mes': tela('2027-01') };
  await renderRouter('./src/app', { initialUrl: '/frete/resumo' });
  const recebido = within(await screen.findByLabelText('Recebido em janeiro de 2027'));
  expect(recebido.getByText(/^R\$\s5\.000,00$/)).toBeTruthy(); // o número que a pessoa veio ver, antes de tudo
  expect(screen.getByLabelText(/^Despesas: R\$\s0,30$/)).toBeTruthy();
  expect(screen.getByText('Origem: Você marcou Recebi.')).toBeTruthy();
  expect(screen.getByText(/02\/01\/2027\. A para B \(Frete externo\)\. Madeireira Fictícia/)).toBeTruthy();
  expect(screen.getByText('Ele não calcula imposto.')).toBeTruthy();
  respostas = { 'resumo.do_mes': tela('2026-12') };
  await fireEvent.press(screen.getByRole('button', { name: 'Mês anterior' }));
  await waitFor(() => expect(enviado('resumo.do_mes')).toEqual({ mes: '2026-12' }));
  expect(await screen.findByText('dezembro de 2026')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Baixar em CSV, para planilha' }));
  await waitFor(() => expect(chamadas.at(-1)!.url).toMatch(/rota\.frete\.resumo\.baixar\?mes=2026-12&formato=csv$/));
});

it('sem caminhão, leva ao cadastro; na volta, o que foi digitado continua e o caminhão novo já vai no registro', async () => {
  respostas = { ...semFretes, 'externo.abrir': { veiculos: [], frete: null }, 'externo.registrar': new Error('Informe o produto.') };
  await renderRouter('./src/app', { initialUrl: '/frete/externo' });
  await fireEvent.changeText(await screen.findByLabelText('Nome de quem contratou'), 'Madeireira Fictícia');
  expect(screen.getByRole('link', { name: 'Cadastrar o caminhão' })).toBeTruthy();
  await sairEVoltar({ 'externo.abrir': { veiculos: [{ name: 'V9', tipo: 'Tração', placa: 'XYZ9A87' }], frete: null } });
  expect(await screen.findByText('XYZ9A87')).toBeTruthy();
  expect(screen.getByLabelText('Nome de quem contratou').props.value).toBe('Madeireira Fictícia');
  await fireEvent.press(screen.getByRole('button', { name: 'Registrar o Frete externo' }));
  expect(await screen.findByText('Informe o produto.')).toBeTruthy();
  expect(enviado('externo.registrar')).toMatchObject({ nome: 'Madeireira Fictícia', veiculo: 'V9' });
});

const despesa = (name: string, tipo: string, valor: number, mais = {}) => ({ name, tipo, valor, data: '2026-12-25', descricao: null, foto: false, ...mais });
const comDuas = { viagem: 'V1', tipos: ['Diesel', 'Pedágio'], hoje: '2026-12-26', despesas: [despesa('D1', 'Diesel', 812.4, { foto: true }), despesa('D2', 'Pedágio', 40)], total: 852.4 };

it('apagar a despesa diz qual é, pede confirmação e não limpa o que está digitado', async () => {
  respostas = { 'despesa.da_viagem': comDuas, 'despesa.apagar': { ...comDuas, despesas: [comDuas.despesas[0]], total: 812.4 } };
  await renderRouter('./src/app', { initialUrl: '/frete/despesas?v=V1' });
  await fireEvent.changeText(await screen.findByLabelText('Valor (R$)'), '15');
  const apagar = await screen.findByRole('button', { name: /^Apagar, Pedágio, R\$\s40,00, 25\/12\/2026$/ });
  await fireEvent.press(apagar);
  await fireEvent.press(screen.getByRole('button', { name: 'Não apagar' }));
  expect(screen.queryByRole('button', { name: /^Confirmar/ })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: /^Apagar, Pedágio/ }));
  expect(enviado('despesa.apagar')).toBeUndefined();
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar: apagar a despesa' }));
  await waitFor(() => expect(screen.queryByLabelText(/^Pedágio, /)).toBeNull());
  expect(enviado('despesa.apagar')).toEqual({ despesa: 'D2' });
  expect(screen.getByLabelText('Valor (R$)').props.value).toBe('15');
});

it('nas despesas, a leitura nova não apaga o que está digitado, e a que ficou para trás não traz de volta a apagada', async () => {
  respostas = { ...semFretes, 'despesa.da_viagem': comDuas, 'despesa.apagar': { ...comDuas, despesas: [comDuas.despesas[0]], total: 812.4 } };
  await renderRouter('./src/app', { initialUrl: '/frete/despesas?v=V1' });
  await fireEvent.changeText(await screen.findByLabelText('Valor (R$)'), '15');
  await fireEvent.changeText(screen.getByLabelText('Data (dia/mês/ano)'), '24/12/2026');
  let chegou = (_: unknown) => {};
  await sairEVoltar({ 'despesa.da_viagem': new Promise((ok) => { chegou = ok; }) });
  await fireEvent.press(screen.getByRole('button', { name: /^Apagar, Pedágio/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar: apagar a despesa' }));
  await waitFor(() => expect(screen.queryByLabelText(/^Pedágio, /)).toBeNull());
  await act(async () => chegou(comDuas));
  expect(screen.queryByLabelText(/^Pedágio, /)).toBeNull();
  await sairEVoltar({ 'despesa.da_viagem': { ...comDuas, hoje: '2026-12-27' } });
  expect(await screen.findByLabelText(/^Pedágio, /)).toBeTruthy();
  expect(screen.getByLabelText('Valor (R$)').props.value).toBe('15');
  expect(screen.getByLabelText('Data (dia/mês/ano)').props.value).toBe('24/12/2026');
});

it.each(['/frete/externo', '/frete/externo?f=F1', '/frete/despesas?v=V1', '/frete/resumo'])('com o Frete desligado, %s mostra só o aviso', async (url) => {
  respostas = { 'externo.abrir': FECHADO, 'despesa.da_viagem': FECHADO, 'resumo.do_mes': FECHADO };
  await renderRouter('./src/app', { initialUrl: url });
  await soOAviso();
});

it('no resumo, na volta para a tela lê o mês que estava aberto, e o mês velho que chega depois não passa por cima', async () => {
  const mes = (m: string) => ({ mes: m, totais: { Recebido: 0, 'A receber': 0, Estadias: 0, Despesas: 0 }, linhas: [], aviso: 'Ele não calcula imposto.', sobre_estadias: 'Não some as duas.' });
  respostas = { ...semFretes, 'resumo.do_mes': mes('2026-12') };
  await renderRouter('./src/app', { initialUrl: '/frete/resumo' });
  await screen.findByText('dezembro de 2026');
  let chegou = (_: unknown) => {};
  await sairEVoltar({ 'resumo.do_mes': new Promise((ok) => { chegou = ok; }) });
  await waitFor(() => expect(enviado('resumo.do_mes')).toEqual({ mes: '2026-12' }));
  respostas['resumo.do_mes'] = mes('2026-11');
  await fireEvent.press(screen.getByRole('button', { name: 'Mês anterior' }));
  await screen.findByText('novembro de 2026');
  await act(async () => chegou(mes('2026-12')));
  expect(screen.getByText('novembro de 2026')).toBeTruthy();
});

it('no externo, com um formulário do CIOT aberto, abrir a Viagem deixa de ser o botão cheio', async () => {
  respostas = { 'externo.abrir': { veiculos: [], frete: { ...frete, faltam: [] } }, 'ciot.abrir': { ...doCiot, faltam: [], ciot: { numero: '123456789012', documento: '11222333000181', placas: 'ABC1D23', gerado_por: 'Contratante', fim_previsto: '2027-01-02' } } };
  await renderRouter('./src/app', { initialUrl: '/frete/externo?f=F1' });
  const cheio = (nome: string) => [screen.getByRole('link', { name: nome }).props.style].flat(5).some((x) => x?.backgroundColor);
  await screen.findByText(/123456789012, do caminhão ABC1D23/);
  expect(cheio('Abrir a Viagem')).toBe(true);
  await fireEvent.press(screen.getAllByRole('button', { name: /CIOT/ })[0]);
  expect(screen.getByLabelText('Número do CIOT (12 números)')).toBeTruthy();
  expect(cheio('Abrir a Viagem')).toBe(false);
});

it('com várias entregas, pede o peso de cada uma, mostra a divisão do valor antes de registrar e aceita o ajuste com motivo', async () => {
  const divisao = [
    { coleta: 1, entrega: 2, peso_kg: 10000, distancia_km: 406, valor: 1745.17, ajuste_motivo: null },
    { coleta: 1, entrega: 3, peso_kg: 15000.5, distancia_km: 659.9, valor: 4254.83, ajuste_motivo: null },
  ];
  const conta = 'O valor de R$ 6.000,00 está abaixo do piso mínimo da ANTT.';
  respostas = {
    'externo.abrir': { veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23' }], frete: null },
    'externo.registrar': { divisao, avisos: [conta] },
    'carga.sugerir_ponto': { sugerido: null, guardados: [] },
    'ciot.abrir': doCiot,
  };
  await renderRouter('./src/app', { initialUrl: '/frete/externo' });
  const tocar = async (name: string) => fireEvent.press(await screen.findByRole('button', { name }));
  const escrever = (rotulo: string, texto: string) => fireEvent.changeText(screen.getByLabelText(rotulo), texto);
  expect(await screen.findByLabelText('Peso (kg)')).toBeTruthy(); // com uma entrega, a tela é a de sempre
  expect(screen.queryByRole('button', { name: 'Conferir a divisão do valor' })).toBeNull();

  await tocar('Incluir outra entrega');
  expect(screen.queryByLabelText('Peso (kg)')).toBeNull();
  await escrever('Município da coleta', 'Goiânia');
  await escrever('UF da coleta', 'GO');
  await escrever('Município da entrega 1', 'Uberlândia');
  await escrever('UF da entrega 1', 'MG');
  await escrever('Município da entrega 2', 'Campinas');
  await escrever('UF da entrega 2', 'SP');
  await escrever('Peso (kg) para a entrega 1', '10000');
  await escrever('Peso (kg) para a entrega 2', '15000,5');
  await escrever('Valor do frete (R$)', '6000,00');
  const botaoDeRegistrar = () => screen.queryByRole('button', { name: 'Registrar o Frete externo' });
  expect(botaoDeRegistrar()).toBeNull(); // a divisão não muda depois de registrada: primeiro se confere
  await tocar('Conferir a divisão do valor');

  expect(await screen.findByText(/Goiânia\/GO \(Parada 1\) para Campinas\/SP \(Parada 3\): 15\.000,5\skg, 659,9\skm, R\$\s4\.254,83\./)).toBeTruthy();
  expect(screen.getByText(conta)).toBeTruthy();
  const pesos = [{ coleta: 1, entrega: 2, peso_kg: '10000' }, { coleta: 1, entrega: 3, peso_kg: '15000.5' }];
  expect(enviado('externo.registrar')).toMatchObject({ conferir: 1, valor: '6000.00', peso_kg: 0, divisao: pesos });
  expect(enviado('externo.registrar').paradas.map((p: { tipo: string }) => p.tipo)).toEqual(['Coleta', 'Entrega', 'Entrega']);

  await escrever('Valor ajustado da Parada 1 para a 2 (R$)', '2500,00');
  await escrever('Motivo do ajuste da Parada 1 para a 2', 'Descarga demorada');
  expect(screen.getByText('Algo mudou depois desta conta. Confira a divisão de novo.')).toBeTruthy();
  expect(botaoDeRegistrar()).toBeNull();
  await tocar('Conferir a divisão do valor');
  await waitFor(() => expect(botaoDeRegistrar()).toBeTruthy());
  const dividido = { ...frete, valor: 6000, divisao: [{ ...divisao[0], valor: 2500, ajuste_motivo: 'Descarga demorada' }, { ...divisao[1], valor: 3500 }] };
  respostas['externo.registrar'] = { frete: dividido, avisos: [] };
  respostas['externo.abrir'] = { veiculos: [], frete: { ...dividido, paradas: [{ municipio: 'Goiânia', uf: 'GO' }, { municipio: 'Uberlândia', uf: 'MG' }, { municipio: 'Campinas', uf: 'SP' }] } };
  await tocar('Registrar o Frete externo');
  expect(await screen.findByText(/para Uberlândia\/MG \(Parada 2\): 10\.000\skg, 406(,0)?\skm, R\$\s2\.500,00\. Ajustado: Descarga demorada\./)).toBeTruthy();
  const corpo = enviado('externo.registrar');
  expect(corpo.divisao).toEqual([{ ...pesos[0], valor: '2500.00', ajuste_motivo: 'Descarga demorada' }, pesos[1]]);
  expect(corpo).not.toHaveProperty('conferir');
  expect(screen.queryByLabelText(/Valor ajustado/)).toBeNull(); // depois de registrar, só se lê
});
