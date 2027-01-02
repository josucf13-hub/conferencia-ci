import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';
import { ESPERA_DO_CODIGO } from '../src/leitor';
import { chave as daChave } from '../src/formatos';
import { botoes } from '../src/pecas';

// O código de barras é um dos outros jeitos de mandar a DANFE. O código lido fica, e a foto da folha só completa o resto.
const CHAVE = '35261211222333000181550010000012341876543218';
let mockMostrar: (texto: string) => void; // o código de barras que aparece na frente da câmera
let mockCamera: () => Promise<{ stop: () => void }>;
const parar = jest.fn();
jest.mock('@zxing/browser', () => ({
  BrowserMultiFormatReader: class {
    decodeFromConstraints(_: unknown, __: unknown, aoLer: (r: { getText: () => string }) => void) {
      mockMostrar = (texto) => aoLer({ getText: () => texto });
      return mockCamera();
    }
  },
}));
jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'danfe.jpg', uri: 'blob:x', mimeType: 'image/jpeg', file: { type: 'image/jpeg', size: 4 } }] }),
}));
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}), chavePublica: async () => 'x' }));

const conferencia = { chave: CHAVE, erro: null };
const lida = {
  foto: 'FOTO-1', situacao: 'Lida', origem: 'ocr', marca: null, chave: CHAVE, remetente: { nome: 'ARMAZEM FICTICIO' }, destinatario: {}, transportador: {},
  valor_carga: 3060, peso: 512.5, itens: [], conferencia, sugestao: { subcontratacao: false, toma: null, motivo: 'Quem paga o frete?' },
};
const pedidos: { url: string; init?: RequestInit }[] = [];
function servidor(respostas: Record<string, unknown>) {
  pedidos.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    pedidos.push({ url, init });
    if (url === 'https://envio.test/x') return { ok: true, status: 200 };
    const metodo = Object.keys(respostas).find((m) => url.split('?')[0].endsWith(m));
    return { json: async () => ({ message: metodo ? respostas[metodo] : null }) };
  }) as unknown as typeof fetch;
}
const envio = { pedir_envio: { foto: 'FOTO-1', url: 'https://envio.test/x', metodo: 'PUT', cabecalhos: {} } };
const botao = (name: string) => screen.getByRole('button', { name });
const lerCodigo = async (texto = CHAVE) => act(async () => mockMostrar(texto));

beforeEach(() => {
  parar.mockClear();
  mockCamera = async () => ({ stop: parar });
});

it('lê o código, pede a foto da folha na mesma tela e a foto leva a chave lida', async () => {
  servidor({ conferir_chave: conferencia, ...envio, 'ocr.ler': lida });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(botao('Ler código de barras da DANFE'));
  await lerCodigo();
  expect(await screen.findByRole('heading', { name: 'Código lido' })).toBeTruthy();
  expect(screen.getByText('Agora tire uma foto da folha inteira.')).toBeTruthy();
  expect(parar).toHaveBeenCalled(); // a câmera do código fecha antes da foto
  await fireEvent.press(botao('Tirar foto da folha inteira'));
  expect(await screen.findByText('ARMAZEM FICTICIO')).toBeTruthy();
  const pedido = pedidos.find((p) => p.url.endsWith('ocr.ler'));
  expect(JSON.parse(String(pedido?.init?.body))).toEqual({ foto: 'FOTO-1', chave: CHAVE });
});

it('quem não quer tirar a foto segue só com o código', async () => {
  servidor({ conferir_chave: conferencia });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(botao('Ler código de barras da DANFE'));
  await lerCodigo();
  await fireEvent.press(await screen.findByRole('button', { name: 'Seguir só com o código' }));
  expect(await screen.findByText('1 chave lida')).toBeTruthy();
});

it('com as barras e o número impresso diferentes, a pessoa escolhe a chave antes de algo entrar na Nota', async () => {
  const IMPRESSA = `${CHAVE.slice(0, 33)}59876543210`;
  const divergencia = 'Na folha, a série é 2, diferente do que está na chave. Confira a chave no papel.';
  servidor({
    conferir_chave: conferencia, ...envio, 'ocr.ler': { foto: 'FOTO-1', situacao: 'Lida', duvida: [conferencia, { chave: IMPRESSA, erro: null }] },
    'ocr.resultado': { ...lida, conferencia: { ...conferencia, divergencia } },
  });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(botao('Tirar foto da DANFE'));
  expect(await screen.findByRole('heading', { name: 'Confira a chave' })).toBeTruthy();
  expect(botao(daChave(IMPRESSA))).toBeTruthy();
  await fireEvent.press(botao(daChave(CHAVE)));
  expect(await screen.findByText('ARMAZEM FICTICIO')).toBeTruthy();
  expect(screen.getByText(divergencia)).toBeTruthy();
  const pedido = new URL(pedidos.find((p) => p.url.includes('ocr.resultado'))!.url, 'https://x.test').searchParams;
  expect(Object.fromEntries(pedido)).toEqual({ foto: 'FOTO-1', chave: CHAVE, conferida: '1' });
});

it('a foto que falhou não perde o código lido', async () => {
  servidor({ conferir_chave: conferencia, ...envio, 'ocr.ler': { foto: 'FOTO-1', situacao: 'Lida', erro: 'Esta foto é de outra NF-e.' } });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(botao('Ler código de barras da DANFE'));
  await lerCodigo();
  await fireEvent.press(await screen.findByRole('button', { name: 'Tirar foto da folha inteira' }));
  expect(await screen.findByText('Esta foto é de outra NF-e.')).toBeTruthy();
  await fireEvent.press(botao('Seguir só com o código'));
  expect(await screen.findByText('1 chave lida')).toBeTruthy();
});

it('a foto é o botão principal; o código de barras fica nos outros jeitos', async () => {
  servidor({});
  await renderRouter('./src/app', { initialUrl: '/nota' });
  expect(botao('Tirar foto da DANFE')).toHaveStyle({ backgroundColor: botoes.botao.backgroundColor });
  await fireEvent.press(botao('Preencher à mão'));
  expect(await screen.findByRole('button', { name: 'Tirar foto da DANFE' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Ler código de barras da DANFE' })).toBeNull();
  await fireEvent.press(botao('Mandar de outro jeito'));
  expect(botao('Ler código de barras da DANFE')).toBeTruthy();
});

it('sem permissão da câmera, a tela oferece a foto, o PDF e os 44 números', async () => {
  mockCamera = async () => Promise.reject(new Error('NotAllowedError'));
  servidor({});
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(botao('Ler código de barras da DANFE'));
  expect(await screen.findByText('Não conseguimos abrir a câmera. Tire uma foto da DANFE, envie o arquivo da nota ou digite os 44 números.')).toBeTruthy();
  expect(botao('Tirar foto da DANFE')).toBeTruthy();
});

// Por último: depois dos relógios falsos, a tela não monta de novo no mesmo arquivo.
it('sem ler em 10 segundos, a tela oferece os outros jeitos e continua lendo', async () => {
  servidor({ conferir_chave: conferencia });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  jest.useFakeTimers();
  await fireEvent.press(botao('Ler código de barras da DANFE'));
  await act(async () => jest.advanceTimersByTime(ESPERA_DO_CODIGO - 1));
  expect(screen.queryByText(/Não deu para ler o código/)).toBeNull();
  await act(async () => jest.advanceTimersByTime(1));
  expect(screen.getByText('Não deu para ler o código até agora. Tire uma foto da DANFE, envie o arquivo da nota ou digite os 44 números.')).toBeTruthy();
  expect(parar).not.toHaveBeenCalled();
  jest.useRealTimers();
});
