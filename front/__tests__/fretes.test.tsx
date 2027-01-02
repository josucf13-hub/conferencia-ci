import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';
import { StyleSheet } from 'react-native';

import { oQuePede } from '../src/pendencias';
import type { FreteFechado } from '../src/frete';

// Meus Fretes (#95, #127). Formato de rota.frete.contratacao.meus. Valores FICTÍCIOS.
const frete = {
  name: 'F1', carga: 'C1', situacao: 'Em execução', rota: 'Goiânia/GO para Araguari/MG', lado: 'Contratado', coleta_inicio: '2099-01-10 08:00:00', coleta_fim: '2099-01-10 14:00:00', viagem: 'Na coleta',
  contratante_nome: 'LIMA FICTICIA', contratado: { nome: 'JOAO FICTICIO' }, faltam: [], a_encerrar: [], valor: 6000, piso: 5000, eixos: 5, adiantamento: 0, prazo_dias_uteis: 10,
};
const convite = { ...frete, name: 'F2', carga: 'C2', situacao: 'Convidado', convite_vence_em: '2099-01-09 08:00:00' };
const concluido = { ...frete, name: 'F3', carga: 'C3', situacao: 'Concluído' };
const candidatura = { name: 'K1', carga: 'C4', situacao: 'Recusada', rota: 'Goiânia/GO para Santos/SP', valor: 9000, aberta: false };

// O `online` da janela é um EventTarget, como em viagem.test.tsx.
const janela = new EventTarget();
Object.assign(globalThis, {
  addEventListener: janela.addEventListener.bind(janela), removeEventListener: janela.removeEventListener.bind(janela), dispatchEvent: janela.dispatchEvent.bind(janela),
});

let lidas = 0;
let meus: unknown;
let segurada: Promise<unknown> | undefined; // a leitura que o servidor demora a responder
beforeEach(() => {
  lidas = 0;
  segurada = undefined;
  globalThis.fetch = jest.fn(async (url: string) => {
    if (url.endsWith('contratacao.meus')) {
      lidas++;
      if (segurada) return { json: async () => ({ message: await segurada }) };
    }
    return { json: async () => (meus instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: meus.message })]) } : { message: url.endsWith('contratacao.meus') ? meus : [] }) };
  }) as unknown as typeof fetch;
});
const abrir = async (r: unknown) => {
  meus = r;
  await renderRouter('./src/app', { initialUrl: '/frete/fretes' });
};

test('o que pede ação vem primeiro; o que terminou e as Candidaturas ficam recolhidos', async () => {
  await abrir({ fretes: [concluido, frete, convite], candidaturas: [candidatura] });
  expect(await screen.findByText('Precisa de você')).toBeTruthy();
  const artigos = () => screen.getAllByLabelText(/^(Frete|Candidatura) \w+$/).map((a) => a.props['aria-label'] ?? a.props.accessibilityLabel);
  expect(artigos()).toEqual(['Frete F2', 'Frete F1']);
  const pede = within(screen.getByLabelText('Frete F2'));
  expect(pede.getByText('Responda ao convite até 09/01/2099 08:00.')).toBeTruthy();
  expect(pede.getByText('Responder ao convite')).toBeTruthy();
  const anda = within(screen.getByLabelText('Frete F1'));
  expect(anda.getByText('De LIMA FICTICIA. Coleta até 10/01/2099 14:00.')).toBeTruthy();
  expect(anda.getByText('Em execução')).toBeTruthy();
  expect(anda.getByLabelText('Goiânia/GO para Araguari/MG: Em execução')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Terminados (1)' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Minhas candidaturas (1)' }));
  expect(artigos()).toEqual(['Frete F2', 'Frete F1', 'Frete F3', 'Candidatura K1']);
});

test('sem Frete, a tela leva ao Mural', async () => {
  await abrir({ fretes: [], candidaturas: [] });
  expect(await screen.findByText('Você ainda não tem Frete nem convite')).toBeTruthy();
  expect(screen.getAllByText('Abrir o Mural')).toHaveLength(1);
});

test('ao voltar para a tela ela lê de novo, sem fechar o que estava aberto', async () => {
  await abrir({ fretes: [concluido], candidaturas: [] });
  await fireEvent.press(await screen.findByRole('button', { name: 'Terminados (1)' }));
  const antes = lidas;
  await act(async () => router.push('/frete/mural'));
  meus = { fretes: [concluido, { ...concluido, name: 'F9' }], candidaturas: [] };
  await act(async () => router.back());
  await waitFor(() => expect(lidas).toBeGreaterThan(antes));
  expect(await screen.findByLabelText('Frete F9')).toBeTruthy();
});

test('quando o sinal volta ela lê de novo', async () => {
  await abrir({ fretes: [frete], candidaturas: [] });
  await screen.findByLabelText('Frete F1');
  const antes = lidas;
  meus = { fretes: [frete, { ...frete, name: 'F9' }], candidaturas: [] };
  await act(async () => void janela.dispatchEvent(new Event('online')));
  expect(await screen.findByLabelText('Frete F9')).toBeTruthy();
  expect(lidas).toBe(antes + 1);
});

test('a leitura velha que chega depois não passa por cima da nova', async () => {
  await abrir({ fretes: [frete], candidaturas: [] });
  await screen.findByLabelText('Frete F1');
  let soltar!: (r: unknown) => void;
  segurada = new Promise((pronto) => (soltar = pronto));
  await act(async () => void janela.dispatchEvent(new Event('online')));
  segurada = undefined;
  meus = { fretes: [{ ...frete, name: 'F9' }], candidaturas: [] };
  await act(async () => void janela.dispatchEvent(new Event('online')));
  await screen.findByLabelText('Frete F9');
  await act(async () => soltar({ fretes: [frete], candidaturas: [] }));
  expect(screen.queryByLabelText('Frete F1')).toBeNull();
  expect(screen.getByLabelText('Frete F9')).toBeTruthy();
});

test('os links que se repetem dizem de qual Frete são, e só o primeiro convite tem o botão cheio', async () => {
  const outro = { ...convite, name: 'F7', carga: 'C7', rota: 'Goiânia/GO para Santos/SP' };
  const aEscolher = { ...frete, name: 'F8', situacao: 'Contratado', viagem: 'A atribuir', rota: 'Anápolis/GO para Santos/SP' };
  await abrir({ fretes: [frete, convite, outro, aEscolher, { ...frete, name: 'F6', situacao: 'Cancelamento pendente', cancelamento: true, rota: 'Jataí/GO para Santos/SP' }], candidaturas: [] });
  await screen.findByLabelText('Frete F1');
  for (const nome of [
    'Abrir a Viagem, Goiânia/GO para Araguari/MG', 'Cancelar o Frete, Goiânia/GO para Araguari/MG', 'Escolher quem dirige, Anápolis/GO para Santos/SP', 'Ver o cancelamento, Jataí/GO para Santos/SP',
  ]) expect(screen.getByRole('link', { name: nome })).toBeTruthy();
  const cheio = (nome: string) => StyleSheet.flatten(screen.getByRole('link', { name: nome }).props.style).backgroundColor !== undefined;
  expect(cheio('Responder ao convite, Goiânia/GO para Araguari/MG')).toBe(true);
  expect(cheio('Responder ao convite, Goiânia/GO para Santos/SP')).toBe(false);
});

test('quem navega por títulos acha os terminados e as candidaturas', async () => {
  await abrir({ fretes: [frete, concluido], candidaturas: [candidatura] });
  for (const nome of ['Terminados (1)', 'Minhas candidaturas (1)']) expect((await screen.findByRole('button', { name: nome })).parent!.props).toMatchObject({ role: 'heading', 'aria-level': 2 });
});

test('desligado com a tela já aberta, sobra só o aviso; um erro do servidor não apaga nada', async () => {
  await abrir({ fretes: [frete], candidaturas: [] });
  await screen.findByLabelText('Frete F1');
  meus = new Error('O servidor não respondeu.');
  await act(async () => void janela.dispatchEvent(new Event('online')));
  expect(await screen.findByText('O servidor não respondeu.')).toBeTruthy();
  expect(screen.getByLabelText('Frete F1')).toBeTruthy();
  meus = new Error('O Frete ainda não está aberto.');
  await act(async () => void janela.dispatchEvent(new Event('online')));
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
});

test('com o Frete desligado, só o aviso', async () => {
  await abrir(new Error('O Frete ainda não está aberto.'));
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
  expect(screen.queryAllByLabelText(/^Frete /)).toEqual([]);
});

// Um caso por motivo: o que pede, e a tela em que dá para resolver (quem abre a Carga: rota/frete/carga.py, pode).
const ciot = { numero: '123456789012', documento: '11222333000181', placas: 'ABC1D23', gerado_por: 'Contratado', fim_previsto: '2099-01-12' };
const carga = { pathname: '/frete/carga', params: { c: 'C1' } };
test.each<[string, object, string | undefined, unknown]>([
  ['convite', { situacao: 'Convidado', convite_vence_em: '2099-01-09 08:00:00' }, 'Responda ao convite até 09/01/2099 08:00.', carga],
  ['convite, para a Empresa que convidou', { situacao: 'Convidado', convite_vence_em: '2099-01-09 08:00:00', lado: 'Contratante' }, undefined, undefined],
  ['CIOT e Vale-Pedágio', { faltam: ['CIOT', 'Vale-Pedágio'] }, 'Falta: CIOT e Vale-Pedágio.', carga],
  ['CIOT no Frete externo', { carga: '', faltam: ['CIOT'] }, 'Falta: CIOT.', { pathname: '/frete/externo', params: { f: 'F1' } }],
  ['quem dirige', { situacao: 'Contratado', viagem: 'A atribuir' }, 'Escolha quem dirige.', { pathname: '/frete/atribuir', params: { f: 'F1' } }],
  ['quem dirige, com o TAC que parou na estrada', { situacao: 'Em execução', viagem: 'A atribuir' }, 'Escolha quem dirige.', { pathname: '/frete/atribuir', params: { f: 'F1' } }],
  ['o repasse sem TAC, no Mural ou pausado', { situacao: 'Contratado', viagem: 'A atribuir', repasse: { carga: 'C9' } }, 'Nenhum TAC fechou o repasse ainda.', { pathname: '/frete/carga', params: { c: 'C9' } }],
  ['quem dirige, para a Empresa', { situacao: 'Contratado', viagem: 'A atribuir', lado: 'Contratante' }, undefined, undefined],
  ['cancelamento pendente', { situacao: 'Cancelamento pendente' }, 'O cancelamento ainda não terminou.', { pathname: '/frete/cancelar', params: { f: 'F1' } }],
  ['CIOT a cancelar', { situacao: 'Cancelado', a_cancelar: [ciot] }, 'Falta cancelar o CIOT.', '/frete/fretes'],
  ['CIOT que o app já cancela', { situacao: 'Cancelado', a_cancelar: [{ ...ciot, referencia: 'R1' }] }, undefined, undefined],
  ['CIOT a encerrar', { situacao: 'Concluído', a_encerrar: [ciot] }, 'Falta encerrar o CIOT.', '/frete/fretes'],
  ['CIOT com o encerramento já pedido à ANTT', { situacao: 'Concluído', a_encerrar: [{ ...ciot, referencia: 'R1', pendente: 'Encerramento' }] }, undefined, undefined],
  ['Estadia', { situacao: 'Concluído', estadias_a_emitir: [{ tipo: 'Coleta', valor: 500, emitir_ate: '2099-01-15 08:00:00', nota: 'N1' }] }, 'Falta emitir a Estadia.', '/frete/fretes'],
  ['nada', {}, undefined, undefined],
])('o que o Frete pede: %s', (_motivo, mudancas, texto, destino) => {
  expect(oQuePede({ ...frete, ...mudancas } as unknown as FreteFechado)).toEqual(texto ? { texto, destino } : undefined);
});

test('os terminados antigos só vêm quando a pessoa pede', async () => {
  await abrir({ fretes: [frete], candidaturas: [], antigos: 12 });
  const ver = await screen.findByRole('button', { name: 'Ver os mais antigos (12)' });
  meus = { fretes: [frete, concluido], candidaturas: [], antigos: 0 };
  await fireEvent.press(ver);
  expect(await screen.findByText('Terminados (1)')).toBeTruthy();
  const [, pedido] = (globalThis.fetch as jest.Mock).mock.calls.findLast(([url]) => url.endsWith('contratacao.meus'));
  expect(JSON.parse(pedido.body)).toEqual({ todos: 1 });
});

test('no app instalado, a espera que passa de 10 segundos oferece Tentar de novo, e o toque busca outra vez', async () => {
  jest.useFakeTimers();
  try {
    let responder = (_: unknown) => {};
    segurada = new Promise((ok) => (responder = ok));
    await abrir({ fretes: [frete], candidaturas: [] });
    expect(screen.getByLabelText('Buscando os seus Fretes')).toBeTruthy();
    await act(async () => void (await jest.advanceTimersByTimeAsync(10_000)));
    expect(screen.queryByLabelText('Buscando os seus Fretes')).toBeNull();
    const antes = lidas;
    segurada = undefined; // a primeira resposta nunca chega; a do toque, sim
    await fireEvent.press(screen.getByRole('button', { name: 'Tentar de novo' }));
    await act(async () => void (await jest.advanceTimersByTimeAsync(0)));
    expect(lidas).toBe(antes + 1);
    expect(screen.getByLabelText('Frete F1')).toBeTruthy();
    responder({ fretes: [], candidaturas: [] });
  } finally {
    jest.useRealTimers();
  }
});
