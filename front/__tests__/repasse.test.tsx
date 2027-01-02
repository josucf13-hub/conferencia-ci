import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { falta, type Viagem } from '../src/viagem';

jest.mock('expo-crypto', () => ({ randomUUID: () => jest.requireActual('node:crypto').randomUUID() }));
jest.mock('../src/rascunho-guardado', () => ({ guardar: async () => {}, listar: async () => [], remover: async () => {}, apagarTudo: async () => {} }));

// Formatos de rota.frete.repasse, carga, contratacao e viagem (rota/frete/test_repasse.py). Valores FICTÍCIOS.
const tela = {
  frete: 'F1', rota: 'Goiânia/GO para São Paulo/SP', impedimento: null, avisos: ['Você paga o TAC no prazo combinado com ele, mesmo que o Embarcador ainda não tenha pago você.'],
  tipo_carga: 'Carga Geral', produto: 'Arroz em sacas', peso_kg: 25000, eixos: 3, veiculo_exigido: 'Carreta 3 eixos', coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00',
  distancia_km: 780, carga: null,
};
const carga = {
  name: 'CARGA-2', empresa_nome: 'TRANSPORTADORA FICTICIA', modalidade: 'Candidatura', origem: 'Goiânia/GO', destino: 'São Paulo/SP', coleta_inicio: tela.coleta_inicio, coleta_fim: tela.coleta_fim,
  tipo_carga: 'Carga Geral', eixos: 3, veiculo_exigido: 'Carreta 3 eixos', produto: 'Arroz em sacas', peso_kg: 25000, valor: 4611.33, valor_anuncio: 'R$ 4.611,33, mais IBS e CBS, se houver',
  distancia_km: 780, piso: 4400, situacao: 'Publicada', motivo_da_pausa: null, minha: true, paradas: [], ncm: '10063021', seguro_proprio: 1, quem_paga: 'Outro', adiantamento: 1000,
  forma_de_pagamento: 'PIX', prazo_dias_uteis: 5, repasse: true, repasse_do_frete: 'F1',
};
const perfil = { nome: 'TRANSPORTADORA FICTICIA', tipo: 'Transportadora', documento: '11222333000181', rntrc: '12345678', seguro: true };
const frete = {
  name: 'F1', carga: 'CARGA-1', situacao: 'Contratado', rota: tela.rota, lado: 'Contratado', coleta_inicio: tela.coleta_inicio, coleta_fim: tela.coleta_fim, contratante_nome: 'EMBARCADORA FICTICIA',
  contratado: perfil, placas: 'ABC1D23', eixos: 3, valor: 7317.71, adiantamento: 0, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10, faltam: [], a_encerrar: [],
};
const ciot = {
  situacao: 'Contratado', lado: 'Contratado', placas: 'ABC1D23', faltam: [], quem_gera: 'Contratado', sou_eu: true, ciot: null, fim_sugerido: null, a_encerrar: [], valor: 7317.71, piso: 4400,
  falta_para_o_piso: 0, pode_desistir: false, vale_pedagio: { valor: 0 }, veiculos: [], veiculo: 'V1', reboques: [], repassado: true,
};
const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
beforeEach(() => {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].replace('/api/method/', '').split('.').slice(-2).join('.');
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = respostas[metodo];
    if (r instanceof Error) return { ok: false, json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) }) };
    return { json: async () => ({ message: r ?? {} }) };
  }) as unknown as typeof fetch;
});
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;

it('a Transportadora repassa: vê o que é dela, dá o valor do TAC, deixa o MDF-e com ele e cai na Carga publicada', async () => {
  respostas = { 'repasse.abrir': tela, 'repasse.publicar': carga, 'carga.ler': carga, 'contratacao.da_carga': [], 'contratacao.candidatos': [] };
  await renderRouter('./src/app', { initialUrl: '/frete/repasse?f=F1' });
  expect(await screen.findByText(/mesmo que o Embarcador ainda não tenha pago você/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Valor que você paga ao TAC (R$)'), '4611,33');
  await fireEvent.changeText(screen.getByLabelText('Adiantamento (R$)'), '1000');
  await fireEvent.changeText(screen.getByLabelText('Prazo para pagar (dias úteis, no máximo 30)'), '5');
  await fireEvent.press(screen.getByRole('radio', { name: 'O TAC que leva' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Publicar o repasse' }));
  await waitFor(() => expect(enviado('repasse.publicar')).toMatchObject({ frete: 'F1', valor: '4611.33', adiantamento: '1000', prazo_dias_uteis: '5', eixos: '3', mdfe_de_quem_leva: 1, modalidade: 'Candidatura' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Retirar o repasse' }));
  await waitFor(() => expect(enviado('repasse.retirar')).toEqual({ frete: 'F1' }));
});

it('com impedimento, a tela diz o motivo e não deixa publicar', async () => {
  respostas = { 'repasse.abrir': { ...tela, impedimento: 'Informe primeiro o seguro da carga (RCTR-C e RC-DC), na tela Empresa.' } };
  await renderRouter('./src/app', { initialUrl: '/frete/repasse?f=F1' });
  expect(await screen.findByText(/Informe primeiro o seguro da carga/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Publicar o repasse' })).toBeNull();
});

it('o que a Transportadora assume vem antes do que preencher, e a volta para a tela não apaga o que foi digitado', async () => {
  const avisos = [...tela.avisos, 'O CIOT e o Vale-Pedágio do TAC são seus, e o que você já gerou para este Frete é cancelado quando ele fechar.'];
  respostas = { 'repasse.abrir': { ...tela, avisos }, 'atribuicao.minhas': new Error('Só para o teste.') };
  await renderRouter('./src/app', { initialUrl: '/frete/repasse?f=F1' });
  const titulos = (await screen.findAllByRole('heading')).map((h) => h.props.children);
  expect(titulos).toEqual(['Repassar a um TAC', tela.rota, 'O que você assume', 'Valor e pagamento do TAC', 'Caminhão e documentos']);
  for (const a of avisos) expect(screen.getByText(a)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Eixos do conjunto'), '6');
  await fireEvent.changeText(screen.getByLabelText('Valor que você paga ao TAC (R$)'), '5100');
  const lidas = chamadas.filter((c) => c.metodo === 'repasse.abrir').length;
  await act(async () => router.push('/frete/motorista'));
  await act(async () => router.back());
  await waitFor(() => expect(chamadas.filter((c) => c.metodo === 'repasse.abrir').length).toBeGreaterThan(lidas));
  expect(screen.getByLabelText('Eixos do conjunto').props.value).toBe('6');
  expect(screen.getByLabelText('Valor que você paga ao TAC (R$)').props.value).toBe('5.100');
});

it('já repassado, a tela leva ao repasse publicado', async () => {
  respostas = { 'repasse.abrir': { ...tela, impedimento: 'Este Frete já está repassado. Acompanhe em Minhas Cargas.', carga: 'CARGA-2' } };
  await renderRouter('./src/app', { initialUrl: '/frete/repasse?f=F1' });
  expect(await screen.findByText(/Este Frete já está repassado/)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Ver o repasse publicado' })).toBeTruthy();
});

it('com o Frete desligado, só o aviso', async () => {
  respostas = { 'repasse.abrir': new Error('O Frete ainda não está aberto.') };
  await renderRouter('./src/app', { initialUrl: '/frete/repasse?f=F1' });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('button')).toEqual([]);
  expect(screen.queryAllByRole('link')).toEqual([]);
});

it('com a carga parada no caminho, a Transportadora diz onde ela está ao repassar o restante (#110)', async () => {
  const entrega = { cep: '01000000', municipio: 'São Paulo', uf: 'SP', endereco: 'Av. Fictícia, 20', janela_inicio: '2026-12-31 08:00:00', janela_fim: '2027-01-01 08:00:00', tem_internet: 0 };
  respostas = { 'repasse.abrir': { ...tela, na_estrada: true, entregas: [entrega], feitas: [] }, 'carga.sugerir_ponto': { sugerido: null, guardados: [] }, 'repasse.publicar': carga, 'carga.ler': carga, 'contratacao.da_carga': [], 'contratacao.candidatos': [] };
  await renderRouter('./src/app', { initialUrl: '/frete/repasse?f=F1' });
  expect(await screen.findByText(/O caminhão anterior parou no caminho/)).toBeTruthy();
  expect(screen.getByLabelText('CEP da entrega').props.value).toBe('01000-000');
  await fireEvent.changeText(screen.getByLabelText('CEP da coleta'), '38400000');
  await fireEvent.press(screen.getByLabelText('Publicar o repasse'));
  await waitFor(() => expect(enviado('repasse.publicar')?.paradas).toMatchObject([{ tipo: 'Coleta', cep: '38400000' }, { tipo: 'Entrega', cep: '01000000', janela_fim: '2027-01-01 08:00' }]));
});

it('com várias entregas, mostra as que vão com o outro TAC e as que já foram feitas (#110)', async () => {
  const entrega = (cep: string, municipio: string) => ({ cep, municipio, uf: 'SP', endereco: `Rua de ${municipio}, 1`, latitude: -23, longitude: -46, janela_inicio: '2026-12-31 08:00:00', janela_fim: '2027-01-02 08:00:00', tem_internet: 0 });
  respostas = {
    'repasse.abrir': { ...tela, peso_kg: 15000, na_estrada: true, entregas: [entrega('01000000', 'São Paulo'), entrega('13010000', 'Campinas')], feitas: [{ municipio: 'Uberlândia', uf: 'MG', entregue_em: '2026-12-29 14:30:00' }] },
    'carga.sugerir_ponto': { sugerido: null, guardados: [] }, 'repasse.publicar': carga, 'carga.ler': carga, 'contratacao.da_carga': [], 'contratacao.candidatos': [],
  };
  await renderRouter('./src/app', { initialUrl: '/frete/repasse?f=F1' });
  expect(await screen.findByText('Já entregue')).toBeTruthy();
  expect(screen.getByText('Uberlândia/MG')).toBeTruthy();
  expect(screen.getByText('29/12/2026 14:30')).toBeTruthy();
  expect(screen.getByText(/ficam no seu Frete, com o canhoto e o CT-e/)).toBeTruthy();
  expect(screen.getByText('15.000 kg')).toBeTruthy();
  expect(screen.queryByText('Distância')).toBeNull(); // a do Frete inteiro, e não a do que falta
  expect(screen.getByLabelText('CEP da entrega 1').props.value).toBe('01000-000');
  expect(screen.getByLabelText('CEP da entrega 2').props.value).toBe('13010-000');
  await fireEvent.changeText(screen.getByLabelText('CEP da coleta'), '73850000');
  await fireEvent.changeText(screen.getByLabelText('Endereço da entrega 2'), 'Rua Nova, 2');
  await fireEvent.press(screen.getByLabelText('Publicar o repasse'));
  await waitFor(() => expect(enviado('repasse.publicar')?.paradas).toMatchObject([
    { tipo: 'Coleta', cep: '73850000' }, { tipo: 'Entrega', cep: '01000000', endereco: 'Rua de São Paulo, 1' }, { tipo: 'Entrega', cep: '13010000', endereco: 'Rua Nova, 2' },
  ]));
});

it('sem o Frete no endereço, diz que falta escolher e não chama o servidor', async () => {
  await renderRouter('./src/app', { initialUrl: '/frete/repasse' });
  expect(await screen.findByText(/Falta escolher o Frete/)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Voltar a Meus Fretes' })).toBeTruthy();
  expect(screen.queryByLabelText('Abrindo o Frete')).toBeNull();
  expect(screen.queryByText('Tentar de novo')).toBeNull();
  expect(enviado('repasse.abrir')).toBeUndefined();
});

it('no Frete fechado, o Embarcador vê quem leva, e o CIOT do repasse não se pede a ele', async () => {
  respostas = {
    'carga.ler': { ...carga, name: 'CARGA-1', repasse: false, repasse_do_frete: null, situacao: 'Contratada' }, 'ciot.abrir': { ...ciot, lado: 'Contratante', sou_eu: false },
    'contratacao.da_carga': [{ ...frete, lado: 'Contratante', repasse: { quem_leva: 'ZE DA ESTRADA', placas: 'TAC1D23' } }],
  };
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-1' });
  expect(await screen.findByText(/Quem leva: ZE DA ESTRADA, TAC1D23/)).toBeTruthy();
  expect(await screen.findByText(/O CIOT e o Vale-Pedágio são entre a Transportadora e ele/)).toBeTruthy();
  expect(screen.queryByText('Repassar a um TAC')).toBeNull();
  expect(screen.queryByText('Trocar o caminhão')).toBeNull();
});

it('na Viagem, cada um sabe de quem é a vez de emitir', async () => {
  const parada = (ordem: number, tipo: 'Coleta' | 'Entrega') => ({
    parada: `P${ordem}`, ordem, tipo, situacao: 'Pendente', cep: '74000-000', endereco: 'Rua Fictícia, 10', municipio: 'Goiânia', uf: 'GO', janela_inicio: tela.coleta_inicio, janela_fim: tela.coleta_fim,
    chegada: null, saida: null,
  });
  const v = {
    name: 'V1', frete: 'F1', carga: 'CARGA-1', situacao: 'Carregado', rota: tela.rota, faltam: [], dirijo: false, atribuo: false, empresa: true, contratante_nome: 'EMBARCADORA FICTICIA',
    contratado: { nome: 'TRANSPORTADORA FICTICIA' }, placas: 'TAC1D23', paradas: [parada(1, 'Coleta'), parada(2, 'Entrega')],
    nota: { situacao: 'Só CT-e autorizado', autorizada: false, nome: 'NOTA-1', vez: 'Aguardando quem leva', falta: 'CT-e' }, repasse: { quem_leva: 'ZE DA ESTRADA', placas: 'TAC1D23' },
  } as unknown as Viagem;
  respostas = { 'viagem.abrir': { agora: '2026-12-30 09:00:00', viagem: v } };
  await renderRouter('./src/app', { initialUrl: '/frete/viagem?f=F1' });
  expect(await screen.findByText('Aguardando quem leva: falta CT-e. O app avisa quando sair.')).toBeTruthy();
  expect(screen.getByText(/Quem leva: ZE DA ESTRADA/)).toBeTruthy();
  await act(async () => {});
  const doTac = { ...v, nota: { ...v.nota, vez: 'Aguardando a Transportadora' } } as Viagem;
  expect(falta(doTac, v.paradas[1])).toBe('Não saia ainda. Aguardando a Transportadora: falta CT-e. O app avisa quando sair.');
  expect(falta({ ...v, nota: { ...v.nota, vez: 'Sua vez' } } as Viagem, v.paradas[1])).toContain('Sua vez: falta CT-e. Abra a Nota');
  // O MDF-e do caminhão que parou na estrada (#110): o toque é em Encerrar, não em Emitir.
  const encerrar = falta({ ...v, nota: { ...v.nota, vez: 'Sua vez', falta: 'o encerramento do MDF-e do caminhão que parou' } } as Viagem, v.paradas[1]);
  expect(encerrar).toContain('Abra a Nota e toque em Encerrar.');
  expect(encerrar).not.toContain('Emitir');
});
