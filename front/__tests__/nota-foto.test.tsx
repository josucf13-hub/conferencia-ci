import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';
import { ESPERA_OCR } from '../src/danfe';

// Foto da DANFE na tela Criar nota (#69): sobe direto para o Object Storage pela URL pré-assinada, o OCR sugere
// os campos e a Nota salva leva a foto, que o servidor apaga ao confirmar.
const arquivo = { type: 'image/jpeg', size: 4 };
jest.mock('expo-document-picker', () => ({
  // Como o seletor da web devolve a imagem: o File junto do asset.
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'danfe.jpg', uri: 'blob:x', mimeType: 'image/jpeg', file: arquivo }] }),
}));
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}) }));

const CHAVE = '35261211222333000181550010000012341876543218';
const URL_DE_ENVIO = 'https://objectstorage.sa-saopaulo-1.oraclecloud.com/p/abc/n/ns/b/ocr/o/ocr/x.jpg';
// Formato de rota.emissor.ocr.resultado (rota/emissor/test_ocr.py).
const lida = {
  foto: 'FOTO-1', situacao: 'Lida', origem: 'ocr', marca: null,
  chave: CHAVE, remetente: { nome: 'ARMAZEM GRAOS DO SUL LTDA', documento: '11222333000181', ie: null },
  destinatario: { nome: 'MERCADO BOM PRECO LTDA', documento: '44555666000181' }, transportador: {},
  modalidade: '0', valor_carga: 3060, peso: 512.5, produto: 'ARROZ TIPO 3 SACO 50KG', ncm: '10063021', itens: [],
  conferencia: { chave: CHAVE, erro: null },
  sugestao: { subcontratacao: false, toma: '0', motivo: 'Pela DANFE, quem paga o frete é o remetente.' },
};

const pedidos: { url: string; init?: RequestInit }[] = [];
function servidor(respostas: Record<string, unknown[]>) {
  pedidos.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    pedidos.push({ url, init });
    if (url === URL_DE_ENVIO) return { ok: true, status: 200 };
    const metodo = url.split('?')[0].split('.').pop() as string;
    return { json: async () => ({ message: respostas[metodo].shift() }) };
  }) as unknown as typeof fetch;
}
const corpo = (metodo: string) => {
  const pedido = pedidos.find((p) => p.url.split('?')[0].endsWith(`.${metodo}`));
  return pedido?.init?.body ? JSON.parse(pedido.init.body as string) : pedido?.url;
};

it('foto que o OCR não leu pede outra', async () => {
  servidor({
    pedir_envio: [{ foto: 'FOTO-2', url: URL_DE_ENVIO, metodo: 'PUT', cabecalhos: { 'Content-Type': 'image/jpeg' } }],
    ler: [{ foto: 'FOTO-2', situacao: 'Não leu', erro: 'Não achamos a chave da NF-e nesta foto. Tire outra.' }],
  });
  await renderRouter('./src/app', { initialUrl: '/nota' });

  await fireEvent.press(screen.getByRole('button', { name: 'Tirar foto da DANFE' }));
  expect(await screen.findByText('Não achamos a chave da NF-e nesta foto. Tire outra.')).toBeTruthy();
});

it('foto que não subiu com o servidor respondendo não vira "Sem sinal", e tentar de novo manda a mesma foto', async () => {
  const pedir = { foto: 'FOTO-3', url: URL_DE_ENVIO, metodo: 'PUT', cabecalhos: { 'Content-Type': 'image/jpeg' } };
  servidor({ pedir_envio: [pedir, pedir], ping: ['pong'], ler: [lida] });
  const responde = globalThis.fetch;
  let falhas = 1;
  globalThis.fetch = jest.fn((url: string, init?: RequestInit) =>
    url === URL_DE_ENVIO && falhas-- > 0 ? Promise.reject(new TypeError('Failed to fetch')) : responde(url, init)) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/nota' });

  await fireEvent.press(screen.getByRole('button', { name: 'Tirar foto da DANFE' }));
  expect(await screen.findByText('A foto não subiu')).toBeTruthy();
  expect(screen.queryByText('Sem sinal, preencha à mão')).toBeNull();
  expect(screen.getByRole('button', { name: /Ler código de barras da DANFE/ })).toBeTruthy();
  expect(screen.getByRole('button', { name: /Digitar os 44 números/ })).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: 'Tentar de novo' }));
  expect(await screen.findByText(/^Achamos \d+ informações$/)).toBeTruthy();
});

// Por último: depois dos relógios falsos, a tela não monta de novo no mesmo arquivo.
it('a foto sobe pela URL pré-assinada, o OCR sugere os campos e a Nota salva leva a foto', async () => {
  servidor({
    pedir_envio: [{ foto: 'FOTO-1', url: URL_DE_ENVIO, metodo: 'PUT', cabecalhos: { 'Content-Type': 'image/jpeg' } }],
    ler: [{ foto: 'FOTO-1', situacao: 'Na fila', origem: 'ocr' }],
    resultado: [lida],
    salvar: [{ name: 'NOTA-1', situacao: 'Rascunho', pendencias: [], documentos: [], participantes: [], nfes: [] }],
  });
  await renderRouter('./src/app', { initialUrl: '/nota' });

  jest.useFakeTimers();
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar foto da DANFE' }));
  await act(async () => {
    await jest.advanceTimersByTimeAsync(ESPERA_OCR - 1);
  });
  expect(corpo('resultado')).toBeUndefined(); // ainda na fila: a tela espera antes de perguntar
  await act(async () => {
    await jest.advanceTimersByTimeAsync(1);
  });
  jest.useRealTimers();
  expect(await screen.findByText(/quem paga o frete é o remetente.*Confira os campos/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Continuar' }));
  expect(corpo('pedir_envio')).toEqual({ tipo: 'image/jpeg' });
  const envio = pedidos.find((p) => p.url === URL_DE_ENVIO)!;
  expect(envio.init).toMatchObject({ method: 'PUT', body: arquivo, credentials: 'omit', headers: { 'Content-Type': 'image/jpeg' } });
  expect(corpo('ler')).toEqual({ foto: 'FOTO-1' });
  expect(corpo('resultado')).toContain('resultado?foto=FOTO-1');
  // Sem nada faltando, vai direto ao Conferir, com a Nota já guardada.
  expect(await screen.findByRole('heading', { name: 'Confira a sua Nota' })).toBeTruthy();
  expect(corpo('salvar')).toMatchObject({ foto: 'FOTO-1', nfes: [{ chave: CHAVE }], valor_carga: 3060, peso: 512.5 });
});
