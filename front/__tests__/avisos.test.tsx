import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// O `online` da janela, um EventTarget, como em viagem.test.tsx.
const janela = new EventTarget();
Object.assign(globalThis, {
  addEventListener: janela.addEventListener.bind(janela), removeEventListener: janela.removeEventListener.bind(janela), dispatchEvent: janela.dispatchEvent.bind(janela),
});

// A central de avisos (#121). O que o aparelho faz está em nativo/notificacao.test.ts.
const mockCelular = { TEM: true, ligada: jest.fn(async () => false), ligar: jest.fn(async () => {}) };
jest.mock('../src/notificacao', () => ({
  get TEM() { return mockCelular.TEM; },
  ligada: () => mockCelular.ligada(),
  ligar: () => mockCelular.ligar(),
  registrar: async () => {},
  useToque: () => {},
}));
// O armazém vazio, sem o IndexedDB, que trava o `act` (o porquê está em nota-sem-sinal.test.tsx).
jest.mock('../src/rascunho-guardado', () => ({ guardar: async () => {}, listar: async () => [], remover: async () => {}, apagarTudo: async () => {} }));

// Formato de rota/nucleo/avisos.py (rota/nucleo/test_avisos.py). Valores FICTÍCIOS.
const aviso = (n: number, lido = false) => ({ name: `A${n}`, assunto: `Assunto ${n}`, texto: `Texto ${n}`, quando: `2026-12-30 10:0${n}:00.123456`, lido });
const preferencias = (canais = ['app', 'celular', 'email'], whatsapp = true) => ({
  tipos: [
    { tipo: 'viagem', rotulo: 'Chegadas, saídas e atraso', fixo: false, canais },
    { tipo: 'cancelamento', rotulo: 'Cancelamento', fixo: true, canais: ['app', 'celular', 'email'] },
  ],
  whatsapp,
});
let respostas: Record<string, any>;
let pedidos: { metodo: string; url: string; corpo?: any }[];
beforeEach(() => {
  mockCelular.TEM = true;
  mockCelular.ligada.mockResolvedValue(false);
  mockCelular.ligar.mockReset().mockResolvedValue(undefined);
  pedidos = [];
  respostas = { meus: { avisos: [aviso(2), aviso(1, true)], tem_mais: false, nao_lidos: 1 }, preferencias: preferencias(), lidos: { nao_lidos: 0 } };
  globalThis.fetch = jest.fn(async (url: string, init: RequestInit) => {
    const metodo = url.split('?')[0].split('.').pop()!;
    pedidos.push({ metodo, url, corpo: init.body && JSON.parse(init.body as string) });
    const r = respostas[metodo];
    if (r instanceof Error) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) }) };
    return { json: async () => ({ message: (await (typeof r === 'function' ? r(url) : r)) ?? {} }) };
  }) as unknown as typeof fetch;
});
const abrir = () => renderRouter('./src/app', { initialUrl: '/frete/avisos' });
const feitos = (metodo: string) => pedidos.filter((p) => p.metodo === metodo);
const canais = async () => fireEvent.press(await screen.findByRole('button', { name: 'Por onde você recebe' }));
const caixa = (name: string) => screen.findByRole('checkbox', { name });

test('mostra os avisos, diz qual é novo e marca como lido só até o que apareceu', async () => {
  await abrir();
  expect(await screen.findByText('Novo: Assunto 2')).toBeTruthy();
  expect(screen.getByText('Assunto 1')).toBeTruthy();
  expect(screen.getByText('Texto 2')).toBeTruthy();
  expect(screen.getByText('30/12/2026 10:02')).toBeTruthy();
  await waitFor(() => expect(feitos('lidos').map((p) => p.corpo)).toEqual([{ ate: '2026-12-30 10:02:00.123456' }]));
});

test('sem aviso, diz isso e não marca nada', async () => {
  respostas.meus = { avisos: [], tem_mais: false, nao_lidos: 0 };
  await abrir();
  expect(await screen.findByText('Nenhum aviso ainda.')).toBeTruthy();
  await screen.findByRole('button', { name: 'Por onde você recebe' });
  expect(feitos('lidos')).toEqual([]);
});

test('ver mais antigos soma à lista, sem repetir o que um aviso novo empurrou', async () => {
  respostas.meus = (url: string) => (url.endsWith('=0') ? { avisos: [aviso(3, true), aviso(2, true)], tem_mais: true, nao_lidos: 0 } : { avisos: [aviso(2, true), aviso(1, true)], tem_mais: false, nao_lidos: 0 });
  await abrir();
  await fireEvent.press(await screen.findByRole('button', { name: 'Ver mais antigos' }));
  expect(await screen.findByText('Assunto 1')).toBeTruthy();
  expect(screen.getAllByText(/^Assunto/)).toHaveLength(3);
  expect(feitos('meus').at(-1)!.url).toContain('inicio=2');
});

test('escolhe por onde recebe um tipo, inclusive os quatro juntos', async () => {
  respostas.escolher = preferencias(['app', 'celular', 'email', 'whatsapp']);
  await abrir();
  await canais();
  await fireEvent.press(await screen.findByRole('radio', { name: 'Chegadas, saídas e atraso' }));
  await fireEvent.press(await caixa('WhatsApp'));
  await waitFor(() => expect(feitos('escolher').map((p) => p.corpo)).toEqual([{ tipo: 'viagem', canal: 'whatsapp', ligado: true }]));
  await waitFor(() => expect(screen.getAllByRole('checkbox', { checked: true })).toHaveLength(4));
  await fireEvent.press(await caixa('E-mail'));
  await waitFor(() => expect(feitos('escolher').at(-1)!.corpo).toEqual({ tipo: 'viagem', canal: 'email', ligado: false }));
});

test('o aviso que não se desliga explica e só deixa escolher o WhatsApp', async () => {
  await abrir();
  await canais();
  await fireEvent.press(await screen.findByRole('radio', { name: 'Cancelamento' }));
  expect(await screen.findByText(/não se desliga/)).toBeTruthy();
  expect(screen.getAllByRole('checkbox')).toHaveLength(1);
  await caixa('WhatsApp');
});

test('no app instalado, explica quem entrega antes de pedir ao sistema', async () => {
  await abrir();
  const ligar = await screen.findByRole('button', { name: 'Ligar a notificação' });
  expect(screen.getByText(/Google, no Android, ou a Apple/)).toBeTruthy();
  expect(mockCelular.ligar).not.toHaveBeenCalled(); // abrir a tela não pede nada
  await fireEvent.press(ligar);
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Ligar a notificação' })).toBeNull());
});

test('o aparelho não deixou: diz o que fazer e o botão continua', async () => {
  mockCelular.ligar.mockRejectedValue(new Error('Libere as notificações nos ajustes.'));
  await abrir();
  await fireEvent.press(await screen.findByRole('button', { name: 'Ligar a notificação' }));
  expect(await screen.findByText('Libere as notificações nos ajustes.')).toBeTruthy();
  expect(await screen.findByRole('button', { name: 'Ligar a notificação' })).toBeTruthy();
});

test('no navegador não oferece a notificação do celular', async () => {
  mockCelular.TEM = false;
  await abrir();
  await screen.findByRole('button', { name: 'Por onde você recebe' });
  expect(screen.queryByRole('button', { name: 'Ligar a notificação' })).toBeNull();
});

test('a entrada do Frete leva à tela e conta os que faltam ler', async () => {
  Object.assign(respostas, { meus_bloqueios: [], minhas_denuncias: [] });
  respostas.entrar = { papel: 'Gestor', apto: true, validacoes: [], nao_lidos: 2 };
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await fireEvent.press(await screen.findByText('Avisos (2 por ler)'));
  expect(await screen.findByText('Novo: Assunto 2')).toBeTruthy();
});

const assuntos = () => screen.getAllByText(/^(Novo: )?Assunto \d$/).map((t) => t.props.children);

test('os por ler vêm primeiro, com a palavra, e os canais ficam recolhidos', async () => {
  respostas.meus = { avisos: [aviso(3, true), aviso(2), aviso(1, true)], tem_mais: false, nao_lidos: 1 };
  await abrir();
  expect(await screen.findByRole('heading', { name: 'Por ler (1)' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Já lidos' })).toBeTruthy();
  expect(assuntos()).toEqual(['Novo: Assunto 2', 'Assunto 3', 'Assunto 1']);
  await screen.findByRole('button', { name: 'Por onde você recebe' });
  expect(screen.queryByRole('radio')).toBeNull();
});

test('quando o sinal volta, o que a pessoa está lendo fica no lugar; ao voltar para a tela, já é lido', async () => {
  let servidor = [aviso(3), aviso(2, true)];
  respostas.meus = (url: string) => (url.includes('contratacao') ? { fretes: [], candidaturas: [] } : url.endsWith('=0') ? { avisos: servidor, tem_mais: true, nao_lidos: servidor.filter((a) => !a.lido).length } : { avisos: [aviso(1, true)], tem_mais: false, nao_lidos: 0 });
  await abrir();
  await fireEvent.press(await screen.findByRole('button', { name: 'Ver mais antigos' }));
  await screen.findByText('Assunto 1');
  servidor = [aviso(4), aviso(3, true)];
  await act(async () => void janela.dispatchEvent(new Event('online')));
  await waitFor(() => expect(assuntos()).toEqual(['Novo: Assunto 4', 'Novo: Assunto 3', 'Assunto 2', 'Assunto 1']));
  expect(screen.queryByRole('button', { name: 'Ver mais antigos' })).toBeNull();

  servidor = [aviso(4, true), aviso(3, true)];
  await act(async () => router.push('/frete/fretes'));
  await act(async () => router.back());
  await waitFor(() => expect(assuntos()).toEqual(['Assunto 4', 'Assunto 3', 'Assunto 2', 'Assunto 1']));
});

test('com o Frete desligado, só o aviso', async () => {
  respostas.meus = new Error('O Frete ainda não está aberto.');
  await abrir();
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
  expect(screen.queryAllByRole('button')).toEqual([]);
});

test('a leitura que ficou para trás não desfaz o canal escolhido', async () => {
  await abrir();
  await canais();
  await fireEvent.press(await screen.findByRole('radio', { name: 'Chegadas, saídas e atraso' }));
  let chegou = (_: unknown) => {};
  respostas.preferencias = new Promise((ok) => { chegou = ok; });
  respostas.escolher = preferencias(['app', 'celular']);
  await act(async () => void janela.dispatchEvent(new Event('online')));
  await waitFor(() => expect(feitos('preferencias')).toHaveLength(2));
  await fireEvent.press(await caixa('E-mail'));
  await waitFor(() => expect(screen.getAllByRole('checkbox', { checked: true })).toHaveLength(2));
  await act(async () => chegou(preferencias()));
  expect(screen.getAllByRole('checkbox', { checked: true })).toHaveLength(2);
});
